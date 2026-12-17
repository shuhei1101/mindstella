"""常駐サーバーの再起動の確認: 動いているコードが修正を含み、配っているワークスペースの記録が今のバージョンの手順を全て当て終えているかを参照するだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/888/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの状態の URL
STATUS_URL = "http://127.0.0.1:8784/_admin/status"

# 1 回の取得を打ち切る秒数
STATUS_TIMEOUT_SEC = 5.0

# 取り直す間隔の秒数
RETRY_INTERVAL_SEC = 5.0

# 起動と全てのワークスペースの移し替えを待つ合計の上限の秒数（コマンドの待ちの上限 300 秒の内側）
TOTAL_WAIT_SEC = 240.0

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = "skills/mindmap/scripts/migration_gate.py"


def _status() -> dict[str, object] | None:
    """常駐サーバーの状態を返却する。取れなければ None。"""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=STATUS_TIMEOUT_SEC) as response:
            if response.status != 200:
                return None
            return json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _expected(plugin_root: Path) -> tuple[str, int]:
    """動いているプラグインのバージョンと、そのバージョンの手順の数を返却する。"""
    version = (plugin_root / "version.ini").read_text(encoding="utf-8").splitlines()[0].strip()
    steps = plugin_root / "skills" / "mindmap" / "migrations" / version / "steps.yaml"
    count = sum(1 for line in steps.read_text(encoding="utf-8").splitlines() if line.startswith("  - op:")) if steps.is_file() else 0
    return version, count


def _behind(workspaces: list[Path], version: str, count: int) -> list[str]:
    """バージョンのファイルが今のバージョンと手順の数でないワークスペースを返却する。"""
    behind: list[str] = []
    for folder in workspaces:
        path = folder / ".mindstella" / "mindstella-version.ini"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
        if lines[:2] != [version, str(count)]:
            behind.append(f"{folder}: {lines[:2]}")
    return behind


def main() -> int:
    """上限つきで取り直し、動いているコードと配っているワークスペースの記録を確かめる。"""
    deadline = time.monotonic() + TOTAL_WAIT_SEC
    last = "状態を取れません"
    while time.monotonic() < deadline:
        status = _status()
        if status is not None:
            plugin_root = Path(str(status.get("plugin_root") or ""))
            if not (plugin_root / FIXED_MARKER).is_file():
                last = f"動いているコード {plugin_root.name} が修正を含みません"
            else:
                version, count = _expected(plugin_root)
                previews = status.get("previews")
                folders = [Path(str(row.get("workspace"))) for row in previews] if isinstance(previews, list) else []
                behind = _behind(folders, version, count)
                if folders and not behind:
                    print(f"動いているコード: ok（{plugin_root.name}）")
                    print(f"ワークスペースの記録: ok（{len(folders)} 件が {version}・{count}）")
                    return 0
                last = f"配っているワークスペース {len(folders)} 件・今のバージョンでないもの {behind}"
        time.sleep(RETRY_INTERVAL_SEC)
    print("常駐サーバーの再起動の確認: failed")
    print(f"GET {STATUS_URL}（{TOTAL_WAIT_SEC} 秒）: {last}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
