"""常駐サーバーの再起動の疎通確認: 常駐サーバーの状態・インストールしたプラグイン・ユニットの環境変数・記録のファイルを読み取るだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/938/反映作業/常駐サーバーの再起動/疎通確認.py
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

# 1 回の取得を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0

# インストールしたプラグインの ID
PLUGIN_ID = "mindstella@mindstella"

# 常駐サーバーの記録のファイル
LOG_FILE = Path.home() / ".mindmap" / "server.log"


def _read(name: str, url: str) -> bool:
    """URL の JSON を読み取れるかを 1 行で出し、読み取れたかを返却する。"""
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SEC) as response:
            json.loads(response.read().decode("utf-8"))
        print(f"{name}: ok")
        return True
    except Exception as error:  # noqa: BLE001
        print(f"{name}: failed")
        print(f"GET {url}: {error}", file=sys.stderr)
        return False


def main() -> int:
    """対象ごとに読み取れるかを確かめ、1 つでも失敗したら 1 を返却する。"""
    results = [_read("常駐サーバーの状態", STATUS_URL)]
    # インストールしたプラグイン
    listed = subprocess.run(["claude", "plugin", "list", "--json"], capture_output=True, text=True, check=False)
    paths = [
        plugin.get("installPath")
        for plugin in (json.loads(listed.stdout) if listed.returncode == 0 else [])
        if plugin.get("id") == PLUGIN_ID
    ]
    if paths and Path(str(paths[0])).is_dir():
        print(f"インストールしたプラグイン: ok（{paths[0]}）")
        results.append(True)
    else:
        print("インストールしたプラグイン: failed")
        print(f"claude plugin list --json: {listed.returncode} {listed.stderr}", file=sys.stderr)
        results.append(False)
    # ユニットの環境変数
    shown = subprocess.run(["systemctl", "--user", "show", "mindstella.service", "--property=Environment", "--value"], capture_output=True, text=True, check=False)
    if shown.returncode == 0 and "MINDSTELLA_" in shown.stdout:
        print("ユニットの環境変数: ok")
        results.append(True)
    else:
        print("ユニットの環境変数: failed")
        print(f"systemctl --user show mindstella.service: {shown.returncode} {shown.stderr}", file=sys.stderr)
        results.append(False)
    # 記録のファイル
    if LOG_FILE.is_file():
        print(f"記録のファイル: ok（{LOG_FILE}・{LOG_FILE.stat().st_size} バイト）")
        results.append(True)
    else:
        print("記録のファイル: failed")
        print(f"{LOG_FILE} がありません", file=sys.stderr)
        results.append(False)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
