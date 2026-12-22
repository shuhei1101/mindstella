"""常駐サーバーの再起動の確認: 動いているコードが修正を含み、ID の一覧の全てのワークスペースが今のバージョンの手順を全て当て終えて配られ、確認用のフックがユニットの環境変数にあるかを参照するだけで確かめる。

ワークスペースの大きさで移し替えの時間は変わるため、固定の時間ではなく状態で待つ。
ワークスペースごとの状態（バージョンのファイルの行・配られているか）が変わり続ける間は取り直し、
STALL_SEC 秒のあいだ何も変わらないまま終わっていないワークスペースが残れば失敗にする。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/937/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
import os
import subprocess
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

# 状態が何も変わらないまま待つ上限の秒数（取り直しの 12 回分）
STALL_SEC = 60.0

# 待つ合計の上限の秒数（スクリプトを起動するコマンドの待ちの上限 300 秒の内側。状態が変わり続けても超えない）
COMMAND_LIMIT_SEC = 280.0

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = "skills/mindmap/scripts/preview_hooks.py"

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


def _first_config(row: dict[str, object]) -> str:
    """行の config（並びなら先頭の要素）を返却する。"""
    config = row.get("config")
    first = config[0] if isinstance(config, list) and config else config
    return str(first)


def _workspaces(ids: list[str], sources: dict[str, object]) -> tuple[dict[str, Path], list[str], list[str]]:
    """ID ごとのフォルダ・対象外の理由・無いファイルを指す行を返却する。"""
    rows = {row.get("id"): row for row in sources.get("sources", []) if isinstance(row, dict)}
    folders: dict[str, Path] = {}
    excluded: list[str] = []
    missing: list[str] = []
    for workspace_id in ids:
        row = rows.get(workspace_id)
        if row is None:
            excluded.append(f"{workspace_id}: 配信元の行が無い")
            continue
        config = Path(_first_config(row))
        folder = config.parent.parent
        if not (folder / ".mindstella").is_dir():
            excluded.append(f"{workspace_id}: 記録が無い（{folder}）")
            continue
        if not config.is_file():
            missing.append(f"{workspace_id}: {config}")
        folders[workspace_id] = folder
    return folders, excluded, missing


def _expected(plugin_root: Path) -> tuple[str, int]:
    """動いているプラグインのバージョンと、そのバージョンの手順の数を返却する。"""
    version = (plugin_root / "version.ini").read_text(encoding="utf-8").splitlines()[0].strip()
    steps = plugin_root / "skills" / "mindmap" / "migrations" / version / "steps.yaml"
    lines = steps.read_text(encoding="utf-8").splitlines() if steps.is_file() else []
    return version, sum(1 for line in lines if line.startswith("  - op:"))


def _states(folders: dict[str, Path], served: set[Path]) -> dict[str, tuple[list[str], bool]]:
    """ワークスペースごとの、バージョンのファイルの 2 行と配られているかを返却する。"""
    states: dict[str, tuple[list[str], bool]] = {}
    for workspace_id, folder in folders.items():
        path = folder / ".mindstella" / "mindstella-version.ini"
        lines = path.read_text(encoding="utf-8").splitlines()[:2] if path.is_file() else []
        states[workspace_id] = (lines, folder.resolve() in served)
    return states


def _has_check_hook() -> bool:
    """常駐サーバーのユニットの環境変数に、確認用のフックがあるかを返却する。"""
    shown = subprocess.run(
        ["systemctl", "--user", "show", "mindstella.service", "--property=Environment", "--value"],
        capture_output=True,
        text=True,
        check=False,
    )
    return "MINDSTELLA_PREVIEW_CHECK_HOOK=" in shown.stdout


def main() -> int:
    """状態が変わり続ける間は取り直し、全てのワークスペースが終わったかを確かめる。"""
    started = time.monotonic()
    changed_at = started
    previous: object = None
    last = "状態を取れません"
    while time.monotonic() - changed_at < STALL_SEC and time.monotonic() - started < COMMAND_LIMIT_SEC:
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
                folders, excluded, missing = _workspaces(_read_ids(), sources)
                previews = status.get("previews")
                served = {Path(str(row.get("workspace"))).resolve() for row in previews} if isinstance(previews, list) else set()
                states = _states(folders, served)
                unfinished = {
                    workspace_id: state for workspace_id, state in states.items() if state != ([version, str(count)], True)
                }
                if not unfinished and not missing:
                    if not _has_check_hook():
                        print("ユニットの確認用のフック: failed")
                        return 1
                    print("ユニットの確認用のフック: ok")
                    print(f"動いているコード: ok（{plugin_root.name}）")
                    print(f"ワークスペースの記録と配信: ok（{len(folders)} 件が {version}・{count} で配られている）")
                    print("配信元の行の config: ok（全て在るファイルを指す）")
                    for line in excluded:
                        print(f"対象外: {line}")
                    return 0
                snapshot = (states, missing)
                if snapshot != previous:
                    previous = snapshot
                    changed_at = time.monotonic()
                last = f"終わっていないワークスペース {unfinished}・無いファイルを指す行 {missing}"
        time.sleep(RETRY_INTERVAL_SEC)
    print("常駐サーバーの再起動の確認: failed")
    print(f"GET {STATUS_URL}・{SOURCES_URL}（状態が {STALL_SEC} 秒変わらない・合計 {COMMAND_LIMIT_SEC} 秒）: {last}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
