"""常駐サーバーの再起動の確認: 動いているコードが修正を含み、ID の一覧の全てのワークスペースの記録が今のバージョンの手順を全て当て終えて配られているかを参照するだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/888/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの状態の URL
STATUS_URL = "http://127.0.0.1:8784/_admin/status"

# project-index の配信元の行の URL
SOURCES_URL = "http://127.0.0.1:8786/settings/sources"

# 1 回の取得を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0

# 取り直す間隔の秒数
RETRY_INTERVAL_SEC = 5.0

# 起動と全てのワークスペースの移し替えを待つ合計の上限の秒数（コマンドの待ちの上限 300 秒の内側）
TOTAL_WAIT_SEC = 240.0

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = "skills/mindmap/scripts/migration_gate.py"

# 状態のフォルダの ID の一覧
IDS_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "workspaces.yaml"


def _get_json(url: str) -> dict[str, object] | None:
    """URL の JSON を返却する。HTTP 200 で取れなければ None。"""
    try:
        with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SEC) as response:
            if response.status != 200:
                return None
            return json.loads(response.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _read_ids() -> list[str]:
    """ID の一覧の ID を並びの順に返却する（`ids:` の下の `- {ID}` の行）。"""
    return [line[2:].strip() for line in IDS_FILE.read_text(encoding="utf-8").splitlines() if line.startswith("- ")]


def _folders(ids: list[str], sources: dict[str, object]) -> tuple[list[Path], list[str]]:
    """配信元の行から ID のフォルダを引く。行が無い ID と、フォルダに記録が無い ID は除いて理由を返却する。"""
    rows = {row.get("id"): row for row in sources.get("sources", []) if isinstance(row, dict)}
    folders: list[Path] = []
    excluded: list[str] = []
    for workspace_id in ids:
        row = rows.get(workspace_id)
        if row is None:
            excluded.append(f"{workspace_id}: 配信元の行が無い")
            continue
        config = row.get("config")
        first = config[0] if isinstance(config, list) and config else config
        folder = Path(str(first)).parent.parent
        if not (folder / ".mindstella").is_dir():
            excluded.append(f"{workspace_id}: 記録が無い（{folder}）")
            continue
        folders.append(folder)
    return folders, excluded


def _expected(plugin_root: Path) -> tuple[str, int]:
    """動いているプラグインのバージョンと、そのバージョンの手順の数を返却する。"""
    version = (plugin_root / "version.ini").read_text(encoding="utf-8").splitlines()[0].strip()
    steps = plugin_root / "skills" / "mindmap" / "migrations" / version / "steps.yaml"
    lines = steps.read_text(encoding="utf-8").splitlines() if steps.is_file() else []
    return version, sum(1 for line in lines if line.startswith("  - op:"))


def _unfinished(folders: list[Path], served: set[Path], version: str, count: int) -> list[str]:
    """バージョンのファイルが今のバージョンと手順の数でない・配られていないワークスペースを返却する。"""
    unfinished: list[str] = []
    for folder in folders:
        path = folder / ".mindstella" / "mindstella-version.ini"
        lines = path.read_text(encoding="utf-8").splitlines()[:2] if path.is_file() else []
        if lines != [version, str(count)] or folder.resolve() not in served:
            unfinished.append(f"{folder}: {lines}・配信 {folder.resolve() in served}")
    return unfinished


def main() -> int:
    """上限つきで取り直し、動いているコードと ID の一覧の全てのワークスペースの記録と配信を確かめる。"""
    deadline = time.monotonic() + TOTAL_WAIT_SEC
    last = "状態を取れません"
    while time.monotonic() < deadline:
        status = _get_json(STATUS_URL)
        sources = _get_json(SOURCES_URL)
        if status is None or sources is None:
            last = f"状態 {status is not None}・配信元の行 {sources is not None} を取れません"
        else:
            plugin_root = Path(str(status.get("plugin_root") or ""))
            if not (plugin_root / FIXED_MARKER).is_file():
                last = f"動いているコード {plugin_root.name} が修正を含みません"
            else:
                version, count = _expected(plugin_root)
                folders, excluded = _folders(_read_ids(), sources)
                previews = status.get("previews")
                served = {Path(str(row.get("workspace"))).resolve() for row in previews} if isinstance(previews, list) else set()
                unfinished = _unfinished(folders, served, version, count)
                if not unfinished:
                    print(f"動いているコード: ok（{plugin_root.name}）")
                    print(f"ワークスペースの記録と配信: ok（{len(folders)} 件が {version}・{count} で配られている）")
                    for line in excluded:
                        print(f"対象外: {line}")
                    return 0
                last = f"今のバージョンでない・配られていないワークスペース {unfinished}"
        time.sleep(RETRY_INTERVAL_SEC)
    print("常駐サーバーの再起動の確認: failed")
    print(f"GET {STATUS_URL}・{SOURCES_URL}（{TOTAL_WAIT_SEC} 秒）: {last}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
