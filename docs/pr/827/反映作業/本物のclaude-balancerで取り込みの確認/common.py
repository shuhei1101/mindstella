"""本物の claude-balancer での取り込みの確認の 3 つのスクリプトが共有する定数と HTTP・tmux の呼び出し。"""

from __future__ import annotations

from http import HTTPStatus
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの待ち受け（MINDSTELLA_PORT が無ければ 8784）
MINDSTELLA_URL = f"http://127.0.0.1:{os.environ.get('MINDSTELLA_PORT', '8784')}"
# claude-balancer の常駐の待ち受け
BALANCER_URL = "http://127.0.0.1:8770"
# 確認に使用するワークスペースのフォルダ（許可するフォルダ /home/shuhei2441/repo/tmp の下）
WORKSPACE_DIR = Path("/home/shuhei2441/repo/tmp/mindstella-pr827-claude-md-include")
# CLAUDE.md の先頭の `@{パス}` で取り込むファイル（ワークスペースの外部）
IMPORT_FILE = Path("/home/shuhei2441/repo/tmp/mindstella-pr827-include-target.md")
# 実行が作ったワークスペースの ID の記録（確認が参照する）
WORKSPACE_ID_FILE = Path("/home/shuhei2441/repo/tmp/mindstella-pr827-workspace-id.txt")
# 取り込むファイルにだけ記載する合言葉
MARKER = "PR827-INCLUDE-MARKER-7F3C"
# MindStella のセッションへ入力する質問（合言葉そのものは含めない）
QUESTION = "CLAUDE.md が取り込んだファイルに書かれた合言葉を、そのまま 1 行で答えてください。"
# Claude Code の外部の取り込みの承認のダイアログの文言
DIALOG_WORDS = ("external CLAUDE.md", "Allow external", "外部の CLAUDE.md")
# HTTP の 1 回の待ち（秒）。MindStella のセッションの作成は準備を最大 30 秒待つため、その上限に余裕 50% を追加した値
HTTP_TIMEOUT_SEC = 45
# 一時的な通信エラーの再試行の回数と間隔（秒。指数で倍にする）
RETRY_COUNT = 3
RETRY_BASE_SEC = 1


def request(method: str, url: str, body: dict[str, object] | None = None) -> tuple[int, dict[str, object]]:
    """JSON の要求を送信し、状態コードと JSON の本文を返却する。接続の失敗と 5xx は上限つきで再試行する。"""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"} if body is not None else {}
    last: Exception | None = None
    for attempt in range(RETRY_COUNT):
        try:
            req = urllib.request.Request(url, data=data, method=method, headers=headers)
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            # 4xx は再試行しない（要求の誤り）。5xx は再試行する
            if error.code < HTTPStatus.INTERNAL_SERVER_ERROR:
                return error.code, json.loads(error.read() or b"{}")
            last = error
        except (urllib.error.URLError, TimeoutError) as error:
            last = error
        time.sleep(RETRY_BASE_SEC * (2**attempt))
    raise RuntimeError(f"{method} {url}: {last}")


def tmux_capture(pane: str) -> str:
    """tmux のペインの表示を返却する。"""
    result = subprocess.run(["tmux", "capture-pane", "-p", "-J", "-S", "-200", "-t", pane], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"tmux capture-pane -t {pane}: {result.stderr.strip()}")
    return result.stdout


def read_workspace_id() -> str | None:
    """実行が記録したワークスペースの ID を返却する（無ければ None）。"""
    return WORKSPACE_ID_FILE.read_text(encoding="utf-8").strip() if WORKSPACE_ID_FILE.is_file() else None


def last_session(workspace_id: str) -> dict[str, object] | None:
    """ワークスペースの最後の MindStella のセッションを返却する（無ければ None）。"""
    status, body = request("GET", f"{MINDSTELLA_URL}/workspaces/{workspace_id}/sessions")
    if status != HTTPStatus.OK:
        raise RuntimeError(f"GET /workspaces/{workspace_id}/sessions: {status} {body}")
    sessions = body.get("sessions") or []
    return sessions[-1] if isinstance(sessions, list) and sessions else None
