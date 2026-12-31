"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、再起動の後に、ユニットの起点と配信元の設定が移動後のパスを指すことの確認（`verify`）のみ。
どちらも端末に 1 つの値のため、配信中のワークスペースごとに同じ結果になる。
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "src"))

from mindstella.launch import ensure_server
from mindstella.reflection import reflection_restart

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 移動後の、常駐サーバーの起点とエージェントフローの配信元の設定（プラグインのフォルダからのパス）
SERVER_ENTRY = "entrypoints/server.py"
FLOWS_CONFIG = "content/agent-flows/project-index.yaml"

# エージェントフローの配信元の ID と、端末の設定の行を取得する URL
FLOWS_SOURCE = "mindstella-agent-flows"
SOURCES_URL = f"http://127.0.0.1:{os.environ.get('PROJECT_INDEX_PORT') or 8786}/settings/sources"

# 端末の設定の取得 1 回を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def read_flows_config() -> list[str]:
    """配信元 `mindstella-agent-flows` の行の config を返却する。行が無ければ空。"""
    with urllib.request.urlopen(SOURCES_URL, timeout=REQUEST_TIMEOUT_SEC) as response:
        rows = json.loads(response.read().decode("utf-8"))["sources"]
    return next((list(row["config"]) for row in rows if row["id"] == FLOWS_SOURCE), [])


def verify_paths(_workspace: Path) -> str | None:
    """ユニットの起点と配信元の設定が、移動後のパスを指さない理由を返却する。どちらも指せば None。"""
    unit = ensure_server.read_unit(os.environ)
    if unit is None or unit.server_root is None:
        return "ユニットから、起動するプラグインのフォルダを取得できない"
    text = ensure_server.unit_path(os.environ).read_text(encoding="utf-8")
    started = next(line for line in text.splitlines() if line.startswith("ExecStart="))
    if not started.rstrip('"').endswith(f"/{SERVER_ENTRY}"):
        return f"ユニットの起点が {SERVER_ENTRY} でない: {started}"
    config = read_flows_config()
    if config != [str(unit.server_root / FLOWS_CONFIG)]:
        return f"配信元の設定が {unit.server_root.name} の {FLOWS_CONFIG} でない: {config}"
    return None


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=1136, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=None, restore=None, verify=verify_paths)
