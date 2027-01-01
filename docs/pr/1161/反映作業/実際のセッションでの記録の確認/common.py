"""確認用のワークスペースの作成・確認・削除の共通処理: 対象の場所・記録・HTTP の要求。

後の作業「確認用のワークスペースの削除」も、このファイルを読み込む。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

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


class RequestError(Exception):
    """要求の失敗。"""

    def __init__(self, method: str, url: str, status: int, detail: str) -> None:
        super().__init__(f"{method} {url}: {status} {detail}")
        self.status = status


def request(method: str, url: str, body: dict[str, object] | None = None, *, timeout: float = REQUEST_TIMEOUT_SEC) -> dict[str, object]:
    """JSON の応答を返却する。2xx 以外は RequestError。"""
    data = None if body is None else json.dumps(body).encode()
    sent = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(sent, timeout=timeout) as response:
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


def list_ids() -> list[str]:
    """クローズ済みを含む、全てのワークスペースの ID を返却する。"""
    rows = request("GET", f"{SERVER_URL}/workspaces?include_closed=true")["workspaces"]
    return sorted(str(row["id"]) for row in rows)


def has_change() -> bool:
    """稼働中の常駐サーバーのプラグインが、この作業 PR の変更を含むか。"""
    root = Path(str(request("GET", f"{SERVER_URL}/_admin/status")["plugin_root"]))
    return "def borrowed_account(" in (root / "src" / "mindstella" / "launch" / "session_hook.py").read_text(encoding="utf-8")


def preview_path(record: dict[str, object]) -> str:
    """画面の API の、ワークスペースごとの経路（/w/{...}）を返却する。"""
    return f"/w/{str(record['url']).rstrip('/').rpartition('/')[2]}"


def show(step: str, result: str, note: object = "") -> None:
    """結果の行を直ちに出力する。"""
    print(f"{step}: {result}{f'（{note}）' if note != '' else ''}", flush=True)
