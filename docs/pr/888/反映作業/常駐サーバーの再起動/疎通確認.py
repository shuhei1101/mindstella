"""常駐サーバーの再起動の疎通確認: 常駐サーバーの状態・インストールしたプラグイン・ID の一覧を読み取るだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/888/反映作業/常駐サーバーの再起動/疎通確認.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの状態の URL
STATUS_URL = "http://127.0.0.1:8784/_admin/status"

# 状態の取得を打ち切る秒数
STATUS_TIMEOUT_SEC = 5.0

# インストールしたプラグインの ID
PLUGIN_ID = "mindstella@mindstella"

# 状態のフォルダの ID の一覧
IDS_FILE = Path.home() / ".local" / "state" / "mindstella" / "workspaces.yaml"


def main() -> int:
    """対象ごとに読み取れるかを確かめ、1 つでも失敗したら 1 を返却する。"""
    failed = False
    # 常駐サーバーの状態
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=STATUS_TIMEOUT_SEC) as response:
            status = json.loads(response.read().decode("utf-8"))
        print(f"常駐サーバーの状態: ok（plugin_root {status.get('plugin_root')}）")
    except Exception as error:  # noqa: BLE001
        print("常駐サーバーの状態: failed")
        print(f"GET {STATUS_URL}: {error}", file=sys.stderr)
        failed = True
    # インストールしたプラグイン
    listed = subprocess.run(
        ["claude", "plugin", "list", "--json"], capture_output=True, text=True, check=False
    )
    paths = [
        plugin.get("installPath")
        for plugin in (json.loads(listed.stdout) if listed.returncode == 0 else [])
        if plugin.get("id") == PLUGIN_ID
    ]
    if paths and Path(str(paths[0])).is_dir():
        print(f"インストールしたプラグイン: ok（{paths[0]}）")
    else:
        print("インストールしたプラグイン: failed")
        print(f"claude plugin list --json: {listed.returncode} {listed.stderr}", file=sys.stderr)
        failed = True
    # ID の一覧
    if IDS_FILE.is_file():
        print(f"ID の一覧: ok（{IDS_FILE}）")
    else:
        print("ID の一覧: failed")
        print(f"{IDS_FILE} がありません", file=sys.stderr)
        failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
