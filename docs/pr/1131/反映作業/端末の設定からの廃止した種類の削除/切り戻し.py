"""バックアップにある廃止した種類を、配信元 mindstella の行の write_api_kinds に戻す。ほかの値は変えない。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/端末の設定からの廃止した種類の削除/切り戻し.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """削除した種類を元の位置に戻した write_api_kinds を送信する。"""
    backup = common.latest_backup()
    if backup is None:
        return common.fail("バックアップ", f"{common.BACKUP_DIR} に該当するファイルがありません")
    print(f"バックアップ: ok（{backup}）")
    before = common.file_kinds(backup)
    step = "廃止した種類の戻し"
    try:
        version, row = common.fetch()
        current = common.write_api_kinds(row)
        if common.restored(current, before) == current:
            print(f"{step}: skipped")
            return 0
        common.apply_kinds(version, row, lambda kinds: common.restored(kinds, before))
    except RuntimeError as error:
        return common.fail(step, str(error))
    print(f"{step}: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
