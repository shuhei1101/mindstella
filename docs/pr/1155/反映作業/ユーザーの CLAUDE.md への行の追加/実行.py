"""ユーザーの CLAUDE.md の開発ルールの表に、ユーザーが了承した行を 1 行追加する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1155/反映作業/ユーザーの CLAUDE.md への行の追加/実行.py" [--dry-run]
"""

from __future__ import annotations

import difflib
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    try:
        before = common.read_target()
        count = common.count_rows(before)
        after = common.with_row(before)
    except (OSError, ValueError, RuntimeError) as error:
        return common.fail("前提確認", f"{type(error).__name__}: {error}")
    if count > 1:
        return common.fail("前提確認", f"対象の行が {count} 件あります")
    print("前提確認: ok", flush=True)

    # 計画
    step = "行の追加"
    if count == 1:
        print(f"{step}: skipped", flush=True)
        return 0
    path = str(common.TARGET)
    # 前後の行は反映作業の対象ではないため、変更する行のみを出す
    print("".join(difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), path, path, n=0)), end="")
    if argv:
        print(f"{step}: changed", flush=True)
        return 0

    # 適用（検証 → 退避 → 置き換え）
    try:
        if common.count_rows(after) != 1 or common.without_row(after) != before:
            return common.fail("検証", "追加した行のほかに変更があります")
        print("検証: ok", flush=True)
        print(f"バックアップ: ok（{common.back_up()}）", flush=True)
        common.replace_target(before, after)
    except (OSError, ValueError, RuntimeError) as error:
        return common.fail(step, f"{type(error).__name__}: {error}")
    print(f"{step}: changed", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
