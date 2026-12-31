"""プロジェクトの範囲のプラグインの更新の切り戻し: バックアップから、プロジェクトの範囲の行のみを戻す。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1149/反映作業/プロジェクトの範囲のプラグインの更新/切り戻し.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import common

BACKUP_NAME = re.compile(rf"{re.escape(common.INSTALLED.name)}\.bak-\d{{8}}-\d{{6}}-pr1149")


def find_backup() -> tuple[Path, dict[str, object]] | None:
    """この作業のバックアップのうち、更新前の行を持つ最新のものと、その行を返却する。"""
    names = sorted((path for path in common.BACKUP_DIR.glob("*") if BACKUP_NAME.fullmatch(path.name)), reverse=True)
    for path in names:
        row = common.find_project_row(path)
        if row is not None and not common.has_entry(row):
            return path, row
    return None


def main() -> int:
    """バックアップを選び、行を書き戻す。"""
    found = find_backup()
    if found is None:
        common.show("バックアップ", "failed", f"{common.BACKUP_DIR} に、更新前の行を持つバックアップが無い")
        return 1
    backup, before = found
    common.show("バックアップ", "ok", backup)
    if not Path(str(before["installPath"])).is_dir():
        common.show("更新前のフォルダ", "failed", f"{before['installPath']} が無い")
        return 1
    if common.find_project_row() == before:
        common.show("行の書き戻し", "skipped")
        return 0
    data = json.loads(common.INSTALLED.read_text(encoding="utf-8"))
    rows = data["plugins"][common.PLUGIN_ID]
    kept = [row for row in rows if not common.is_project_row(row)]
    data["plugins"][common.PLUGIN_ID] = [*kept, before]
    temp = common.INSTALLED.with_name(f"{common.INSTALLED.name}.pr1149.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.copymode(common.INSTALLED, temp)
    os.replace(temp, common.INSTALLED)
    passed = common.find_project_row() == before
    common.show("行の書き戻し", "changed" if passed else "failed", before["version"])
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
