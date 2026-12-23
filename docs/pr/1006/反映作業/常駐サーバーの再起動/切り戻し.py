"""常駐サーバーの再起動の切り戻し: 実行が記録した前のプラグインのフォルダを指定して、常駐サーバーを再起動し、控えた文字起こし後の挙動をワークスペースへ書き戻す。

前のプラグインは文字起こし後の挙動が無い設定も受け付けるため、再起動してから書き戻す。今のユニットの環境変数を維持する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1006/反映作業/常駐サーバーの再起動/切り戻し.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import common

# 起動を待つ上限の秒数（再起動のコマンドが待ち受けまで待つため、確認と同じ値）
WAIT_SEC = 30.0


def main() -> int:
    """前提確認の後、前のプラグインで再起動し、控えた値を書き戻す。"""
    common.enter_venv()
    if not common.BACKUP_FILE.is_file():
        return common.fail("前提確認", f"{common.BACKUP_FILE} がありません")
    record = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))
    previous, installed = Path(record["plugin_root"]), Path(record["installed"])
    if not common.is_fixed(installed):
        return common.fail("前提確認", f"起動のコマンドを持つプラグイン {installed} がありません")
    common.use_plugin(installed)
    import ensure_server

    if missing := ensure_server.missing_plugin_files(previous):
        return common.fail("前提確認", f"前のプラグイン {previous} に {', '.join(missing)} がありません")
    unit = ensure_server.read_unit(os.environ)
    if unit is None:
        return common.fail("前提確認", f"{ensure_server.unit_path(os.environ)} がありません")
    print("前提確認: ok")
    status = common.read_status()
    if status is not None and status.get("plugin_root") == str(previous):
        print("常駐サーバーの切り戻し: skipped")
        return _restore(record["workspaces"])

    command = [str(installed / "bin" / "mindstella"), "server", "restart", "--plugin-dir", str(previous)]
    try:
        restarted = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=False,
            timeout=common.RESTART_TIMEOUT_SEC,
            env=ensure_server.restart_environ(unit, os.environ),
        )
    except subprocess.TimeoutExpired as error:
        return common.fail("常駐サーバーの切り戻し", str(error))
    print(restarted.stdout, end="")
    if restarted.returncode != 0:
        return common.fail("常駐サーバーの切り戻し", f"{' '.join(command)}: {restarted.returncode}\n{restarted.stderr}")
    status = common.wait_status(WAIT_SEC)
    if status is None or status.get("plugin_root") != str(previous):
        return common.fail("待ち受け", f"GET {common.STATUS_URL}: {None if status is None else status.get('plugin_root')}")
    print("常駐サーバーの切り戻し: changed")
    return _restore(record["workspaces"])


def _restore(workspaces: dict[str, dict]) -> int:
    """控えた値をワークスペースへ書き戻す。"""
    for name, kept in workspaces.items():
        workspace = Path(name)
        # 再起動の後に削除されたワークスペースは飛ばす
        if not (workspace / common.CONFIG_FILE).is_file():
            print(f"ワークスペースの書き戻し（{workspace.name}）: skipped（設定がありません）")
            continue
        changed = common.restore(workspace, kept)
        print(f"ワークスペースの書き戻し（{workspace.name}）: {'changed（' + ', '.join(changed) + '）' if changed else 'skipped'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
