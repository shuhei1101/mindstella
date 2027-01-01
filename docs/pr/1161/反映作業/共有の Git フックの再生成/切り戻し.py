"""共有の Git フックの再生成の切り戻し: バックアップから、再生成の前のフックへ戻す。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1161/反映作業/共有の Git フックの再生成/切り戻し.py"
"""

from __future__ import annotations

import os
import shutil
import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """再生成の前の内容を持つ、最新のバックアップを書き戻す。"""
    names = sorted((path for path in common.BACKUP_DIR.glob("*") if common.BACKUP_NAME.fullmatch(path.name)), reverse=True)
    backup = next((path for path in names if not common.is_applied(path.read_text(encoding="utf-8"))), None)
    if backup is None:
        common.show("バックアップ", "failed", f"{common.BACKUP_DIR} に、再生成の前の内容を持つバックアップが無い")
        return 1
    common.show("バックアップ", "ok", backup)
    # フックの全体が lefthook の生成物のため、再生成の後の内容である場合のみ、全体を書き戻す
    if not common.is_applied(common.HOOK.read_text(encoding="utf-8")):
        common.show("フックの書き戻し", "skipped")
        return 0
    temp = common.HOOK.with_name(f"{common.HOOK.name}.pr1161.tmp")
    shutil.copy2(backup, temp)
    os.replace(temp, common.HOOK)
    common.show("フックの書き戻し", "changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
