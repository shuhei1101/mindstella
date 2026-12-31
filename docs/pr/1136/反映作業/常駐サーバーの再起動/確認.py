"""常駐サーバーの再起動の確認: 変更を含むコードで動き、起点と配信元の設定が移動後のパスを指すことを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1136/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

import common
from mindstella.launch import ensure_server
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT

# 移動後の、常駐サーバーの起点とエージェントフローの配信元の設定（プラグインのフォルダからのパス）
SERVER_ENTRY = "entrypoints/server.py"
FLOWS_CONFIG = "content/agent-flows/project-index.yaml"

# エージェントフローの配信元の ID と、端末の設定の行を取得する URL
FLOWS_SOURCE = "mindstella-agent-flows"
SOURCES_URL = f"http://127.0.0.1:{os.environ.get('PROJECT_INDEX_PORT') or 8786}/settings/sources"

# 要求 1 回を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0

# 起動した後に行が書き換わるまで待つ上限と、確認の間隔の秒数
ROW_WAIT_SEC = 30.0
ROW_POLL_SEC = 2.0


def read_flows_config() -> list[str]:
    """配信元 `mindstella-agent-flows` の行の config を返却する。行が無ければ空。"""
    with urllib.request.urlopen(SOURCES_URL, timeout=REQUEST_TIMEOUT_SEC) as response:
        body = json.loads(response.read().decode("utf-8"))
    for row in body["sources"] if isinstance(body, dict) else body:
        if row["id"] == FLOWS_SOURCE:
            return [row["config"]] if isinstance(row["config"], str) else list(row["config"])
    return []


def running_root() -> Path | None:
    """稼働中の常駐サーバーのプラグインのフォルダを返却する。待ち受けていなければ None。"""
    unit = ensure_server.read_unit(os.environ)
    port = int((unit.env.get("MINDSTELLA_PORT") if unit else None) or MINDSTELLA_DEFAULT_PORT)
    status = ensure_server.fetch_status(port)
    return Path(str(status["plugin_root"])) if isinstance(status, dict) else None


def check_entry(root: Path) -> int:
    """ユニットの ExecStart が、稼働中のプラグインの移動後の起点を指すかを確認する。"""
    text = ensure_server.unit_path(os.environ).read_text(encoding="utf-8")
    started = next((line for line in text.splitlines() if line.startswith("ExecStart=")), "")
    if started.rstrip('"').endswith(f"{root}/{SERVER_ENTRY}"):
        print("ユニットの起点: ok", flush=True)
        return 0
    print(f"ユニットの起点: failed（{started}）", flush=True)
    return 1


def check_flows_config(root: Path) -> int:
    """配信元の行の config が、稼働中のプラグインの移動後の設定を指すかを、上限まで待って確認する。"""
    expected = [str(root / FLOWS_CONFIG)]
    # 稼働中のプラグインが移動後の設定を持たない: 待っても書き換わらない
    if not (root / FLOWS_CONFIG).is_file():
        print(f"配信元の設定: failed（{read_flows_config()}。{root.name} に {FLOWS_CONFIG} が無い）", flush=True)
        return 1
    deadline = time.monotonic() + ROW_WAIT_SEC
    while (config := read_flows_config()) != expected and time.monotonic() < deadline:
        time.sleep(ROW_POLL_SEC)
    print(f"配信元の設定: {'ok' if config == expected else 'failed'}（{config}）", flush=True)
    return int(config != expected)


def main() -> int:
    """共通処理の confirm の後、結果によらず、起点と配信元の設定を確認する。"""
    common.enter_venv()
    code = common.reflection_restart.confirm(common.load_work())
    root = running_root()
    if root is None:
        print("ユニットの起点: missing（未実行: 常駐サーバーが待ち受けていないため）")
        print("配信元の設定: missing（未実行: 常駐サーバーが待ち受けていないため）")
        return 1
    code |= check_entry(root)
    try:
        code |= check_flows_config(root)
    except (OSError, ValueError, KeyError) as error:
        print(f"配信元の設定: failed（{type(error).__name__}: {error}）")
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
