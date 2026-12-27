"""端末の設定の追加の切り戻し: 追加した repository のみを削除する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1076/反映作業/端末の設定の追加/切り戻し.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """追加した行を削除する。"""
    common.enter_venv()
    try:
        current = common.TARGET.read_text(encoding="utf-8")
        data = common.load(current)
    except (OSError, ValueError) as error:
        return common.fail("前提確認", str(error))
    if "repository" not in data:
        print("設定の書き戻し: skipped")
        return 0
    backup = common.find_backup()
    if backup is None:
        return common.fail("バックアップ", f"{common.BACKUP_DIR} に、この作業のバックアップがありません")
    print(f"バックアップ: ok（{backup}）")
    if current.count(common.ADDED) != 1:
        return common.fail("設定の書き戻し", "追加した行が書き換わっているため、自動では戻せません")
    common.TARGET.write_text(current.replace(common.ADDED, ""), encoding="utf-8")
    print("設定の書き戻し: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
