"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、セッションの状態の API を読み取れることの確認（`read_check`。反映の前でも実行できる）と、この作業 PR で追加した項目を返却することの確認（`verify`）のみ。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインの共通処理は、更新するまで変更を含まない）
sys.path.insert(0, str(Path(__file__).resolve().parents[5] / "plugins" / "mindstella" / "src"))

from mindstella.reflection import reflection_restart

# 常駐サーバーの待ち受け
SERVER_URL = f"http://127.0.0.1:{os.environ.get('MINDSTELLA_PORT') or 8784}"

# この作業 PR で、セッションの状態の API に追加した項目
ADDED_KEYS = frozenset({"activity", "balancer_account", "context", "model", "current_work", "tmux"})

# 1 回の要求を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0


def _read(path: str) -> dict[str, object]:
    """常駐サーバーの JSON の応答を返却する。"""
    with urllib.request.urlopen(f"{SERVER_URL}{path}", timeout=REQUEST_TIMEOUT_SEC) as response:
        return json.loads(response.read())


def _read_session(workspace: Path) -> dict[str, object]:
    """ワークスペースのセッションの状態の API の応答を返却する。"""
    previews = _read("/_admin/status")["previews"]
    url = next(str(row["url"]) for row in previews if row["workspace"] == str(workspace))
    return _read(f"/w/{url.rstrip('/').rpartition('/')[2]}/api/session")


def check_readable(workspace: Path) -> str | None:
    """セッションの状態の API を読み取れない理由を返却する。読み取れれば None。"""
    return None if "status" in _read_session(workspace) else "応答に status が無い"


def verify_changes(workspace: Path) -> str | None:
    """セッションの状態の API に、追加した項目が無い理由を返却する。全てあれば None。"""
    missing = sorted(ADDED_KEYS - _read_session(workspace).keys())
    return f"応答に無い項目: {missing}" if missing else None


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(
        pr_number=1149,
        name="常駐サーバーの再起動",
        folder=Path(__file__).resolve().parent,
        snapshot=None,
        restore=None,
        verify=verify_changes,
        read_check=check_readable,
    )
