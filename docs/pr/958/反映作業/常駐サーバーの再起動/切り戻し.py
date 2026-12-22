"""常駐サーバーの再起動の切り戻し: 常駐サーバーを止め、残す指定（keep）を threads.yaml から削除し、前のプラグインで起動する。

前のプラグインは keep を持つ threads.yaml を読み込めない。止めてから起動するまで 1 回の起動のロックを持ち、
途中でほかの会話が新しいプラグインを起動しないようにする。threads.yaml は書き換える前に同じフォルダへバックアップを取る。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/958/反映作業/常駐サーバーの再起動/切り戻し.py
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

import common


def main() -> int:
    """1 回のロックの中で、停止・keep の削除・前のプラグインの起動をする。"""
    common.enter_venv()
    if not common.BACKUP_FILE.is_file():
        return common.fail("前提確認", f"{common.BACKUP_FILE} がありません")
    record = json.loads(common.BACKUP_FILE.read_text(encoding="utf-8"))
    previous, installed = Path(record["plugin_root"]), Path(record["installed"])
    if not (installed / common.FIXED_MARKER).is_file():
        return common.fail("前提確認", f"起動の関数を持つプラグイン {installed} がありません")
    common.use_plugin(installed)
    import ensure_server

    if missing := ensure_server.missing_plugin_files(previous):
        return common.fail("前提確認", f"前のプラグイン {previous} に {', '.join(missing)} がありません")
    unit = ensure_server.read_unit(os.environ)
    if unit is None:
        return common.fail("前提確認", f"{ensure_server.unit_path(os.environ)} がありません")
    print("前提確認: ok")
    status = common.read_status()
    files = common.thread_files()
    if status is not None and status.get("plugin_root") == str(previous) and not any(map(common.kept_count, files)):
        print("常駐サーバーの切り戻し: skipped")
        return 0

    log_file = Path.home() / ".mindmap" / "server.log"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        with ensure_server.server_lock(log_file.with_name(ensure_server.LOCK_FILE_NAME)):
            code = ensure_server.run_systemctl(["stop", common.UNIT_NAME])
            if code != 0 or common.read_status() is not None:
                return common.fail("常駐サーバーの停止", f"systemctl --user stop {common.UNIT_NAME}: {code}")
            print("常駐サーバーの停止: changed")
            # 止めた後に数え、止める直前に付いた指定も削除する
            for path in files:
                count = common.kept_count(path)
                if count:
                    print(f"残す指定の削除: changed（{path}・{count} 件・バックアップ {common.remove_keep(path, stamp).name}）")
            _started, lines = ensure_server.launch_unit(
                common.PORT,
                restart=True,
                plugin_dir=previous,
                environ=ensure_server.restart_environ(unit, os.environ),
                log_file=log_file,
            )
    except Exception as error:  # noqa: BLE001
        return common.fail("常駐サーバーの切り戻し", f"{type(error).__name__}: {error}\n記録: {log_file}")
    print(*lines, sep="\n")
    status = common.read_status()
    if status is None or status.get("plugin_root") != str(previous):
        return common.fail("待ち受け", f"GET {common.STATUS_URL}: {None if status is None else status.get('plugin_root')}")
    print("常駐サーバーの切り戻し: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
