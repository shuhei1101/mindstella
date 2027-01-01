"""ユーザーの CLAUDE.md から、追加した行のみを削除する。ほかの行の変更は維持する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1155/反映作業/ユーザーの CLAUDE.md への行の追加/切り戻し.py"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """バックアップを確認し、追加した行を除いた内容に置き換える。"""
    step = "追加した行の削除"
    try:
        backup = common.latest_backup()
        if backup is None:
            return common.fail("バックアップ", f"{common.BACKUP_DIR} に該当するファイルがありません")
        print(f"バックアップ: ok（{backup}）", flush=True)
        before = common.read_target()
        if common.count_rows(before) == 0:
            print(f"{step}: skipped", flush=True)
            return 0
        common.replace_target(before, common.without_row(before))
    except (OSError, ValueError, RuntimeError) as error:
        return common.fail(step, f"{type(error).__name__}: {error}")
    print(f"{step}: changed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
