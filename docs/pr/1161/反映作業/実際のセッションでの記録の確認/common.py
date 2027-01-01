"""確認用のワークスペースの作成・確認・削除の共通処理: 対象の場所・記録・HTTP の要求。

後の作業「確認用のワークスペースの削除」も、このファイルを読み込む。
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from http.client import HTTPException
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")

# 確認用のワークスペースのフォルダ（作成と削除の対象は、このフォルダのワークスペースのみ）
FOLDER = Path("/home/shuhei2441/repo/tmp/mindstella-pr1161-check")

# 作成したワークスペースとセッションの記録
RECORD = Path("/home/shuhei2441/.local/state/mindstella/reflection/pr1161-確認用のワークスペース.json")

# 常駐サーバーの状態のフォルダと、常駐サーバー・claude-balancer の待ち受け
STATE_DIR = Path("/home/shuhei2441/.local/state/mindstella/workspaces")
SERVER_URL = "http://127.0.0.1:8784"
BALANCER_URL = "http://127.0.0.1:8770"

# ワークスペースの作成に加える指定
CREATE_OPTIONS: dict[str, object] = {}

# 1 回の要求を待つ上限の秒数（セッションの作成は、Claude Code の準備を待って応答する）
REQUEST_TIMEOUT_SEC = 60
CREATE_TIMEOUT_SEC = 300

# 一時的な通信エラーで要求を送信する回数と、間隔の基準の秒数（2 倍ずつ増やし、0〜50% のジッターを加える）
ATTEMPTS = 3
RETRY_BASE_SEC = 2.0
RETRY_JITTER = 0.5

# 再試行を含む、全ての要求の合計の上限の秒数（起動する側の上限の 600 秒に、後の処理の余裕の 60 秒を残す）
TOTAL_TIMEOUT_SEC = 540
DEADLINE = time.monotonic() + TOTAL_TIMEOUT_SEC

# HTTP のサーバーの側のエラーの下限
SERVER_ERROR = 500


class RequestError(Exception):
    """要求の失敗。"""

    def __init__(self, method: str, url: str, status: int, detail: str) -> None:
        super().__init__(f"{method} {url}: {status} {detail}")
        self.status = status


def is_transient(error: Exception) -> bool:
    """再試行で解消する可能性がある失敗（接続の失敗・タイムアウト・HTTP 5xx）か。"""
    if isinstance(error, RequestError):
        return error.status >= SERVER_ERROR
    return isinstance(error, (urllib.error.URLError, TimeoutError, ConnectionError, HTTPException))


def pause(attempt: int) -> None:
    """次の再試行までの間隔を空ける。"""
    time.sleep(RETRY_BASE_SEC * 2**attempt * (1 + random.uniform(0, RETRY_JITTER)))


def get(url: str) -> dict[str, object]:
    """読み取りの応答を返却する。一時的な通信エラーは上限まで再試行する。"""
    for attempt in range(ATTEMPTS - 1):
        try:
            return send("GET", url)
        except Exception as error:
            if not is_transient(error):
                raise
        pause(attempt)
    return send("GET", url)


def write_once(applied: Callable[[], T | None], write: Callable[[], T]) -> tuple[T, bool]:
    """書き込みの結果と、書き込みを送信したかを返却する。送信の前に毎回、適用済みかを判定する。"""
    for attempt in range(ATTEMPTS):
        found = applied()
        # 適用済み: 送信しない（2 回目以降は、応答を受け取れなかった書き込みが適用されている）
        if found is not None:
            return found, attempt > 0
        try:
            return write(), True
        except Exception as error:
            if not is_transient(error):
                raise
            last = error
        if attempt < ATTEMPTS - 1:
            pause(attempt)
    # 最後の送信も、応答を受け取れないまま適用された場合がある
    found = applied()
    if found is None:
        raise last
    return found, True


def send(method: str, url: str, body: dict[str, object] | None = None, *, timeout: float = REQUEST_TIMEOUT_SEC) -> dict[str, object]:
    """要求を 1 回送信し、JSON の応答を返却する。2xx 以外は RequestError。"""
    remaining = DEADLINE - time.monotonic()
    if remaining <= 0:
        raise RuntimeError(f"全ての要求の合計の上限 {TOTAL_TIMEOUT_SEC} 秒を超えた: {method} {url}")
    data = None if body is None else json.dumps(body).encode()
    sent = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(sent, timeout=min(timeout, remaining)) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise RequestError(method, url, error.code, error.read().decode("utf-8", errors="replace")[:500]) from error


def read_record() -> dict[str, object] | None:
    """作成の記録を返却する。無ければ None。"""
    return json.loads(RECORD.read_text(encoding="utf-8")) if RECORD.is_file() else None


def write_record(record: dict[str, object]) -> None:
    """作成の記録を書き込む。"""
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def read_session(workspace_id: str) -> dict[str, object]:
    """状態のフォルダのセッションの記録を返却する。無ければ空。"""
    path = STATE_DIR / workspace_id / "session.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def list_workspaces() -> dict[str, dict[str, object]]:
    """クローズ済みを含む、全てのワークスペースの一覧の行を、ID をキーにして返却する。"""
    rows = get(f"{SERVER_URL}/workspaces?include_closed=true")["workspaces"]
    return {str(row["id"]): row for row in rows}


def find_workspace(record: dict[str, object]) -> dict[str, object] | None:
    """確認用のワークスペースの一覧の行を返却する。無ければ None。

    記録に ID が無い場合は、確認用のフォルダの名前から作られる ID（mindstella-{フォルダ名}-{6 桁のハッシュ}）で検索し、作成の前からある ID を除外する。
    """
    rows = list_workspaces()
    if record.get("id"):
        return rows.get(str(record["id"]))
    pattern = re.compile(rf"mindstella-{re.escape(FOLDER.name)}-[0-9a-f]{{6}}")
    return next((row for name, row in rows.items() if pattern.fullmatch(name) and name not in record["others"]), None)


def has_change() -> bool:
    """稼働中の常駐サーバーのプラグインが、この作業 PR の変更を含むか。"""
    root = Path(str(get(f"{SERVER_URL}/_admin/status")["plugin_root"]))
    return "def borrowed_account(" in (root / "src" / "mindstella" / "launch" / "session_hook.py").read_text(encoding="utf-8")


def preview_path(record: dict[str, object]) -> str:
    """画面の API の、ワークスペースごとの経路（/w/{...}）を返却する。"""
    return f"/w/{str(record['url']).rstrip('/').rpartition('/')[2]}"


def show(step: str, result: str, note: object = "") -> None:
    """結果の行を直ちに出力する。"""
    print(f"{step}: {result}{f'（{note}）' if note != '' else ''}", flush=True)
