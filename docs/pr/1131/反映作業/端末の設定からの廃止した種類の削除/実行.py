"""配信元 mindstella の行の write_api_kinds から、廃止した種類 module と er を削除する。

ほかの種類は変えず、バックアップを取ってから 1 行の変更（PATCH）を送信し、配信元を再読み込みさせる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/端末の設定からの廃止した種類の削除/実行.py [--dry-run]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    for path in (common.CONFIG, common.SETTINGS):
        if not path.is_file():
            return common.fail("前提確認", f"{path} がありません")
    # 配信元の設定に残っていれば、マージした変更が develop の worktree に入っていない
    left = [kind for kind in common.REMOVED if kind in common.config_kinds()]
    if left and not argv:
        return common.fail("前提確認", f"{common.CONFIG} の direct_commit.kinds に {left} が残っています")
    try:
        version, row = common.fetch()
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    if left:
        print(f"配信元の設定からの削除: missing（{left} が残っている。マージで満たされる）")
    print("前提確認: ok")

    # 計画
    step = "廃止した種類の削除"
    current = common.write_api_kinds(row)
    planned = common.without_removed(current)
    if planned == current:
        print(f"{step}: skipped")
        return 0
    print(f"{common.TARGET} の write_api_kinds: {current} → {planned}")
    if argv:
        print(f"{step}: changed")
        return 0

    # 適用
    try:
        print(f"バックアップ: ok（{common.back_up()}）")
        common.apply_kinds(version, row, common.without_removed)
    except (OSError, RuntimeError) as error:
        return common.fail(step, str(error))
    print(f"{step}: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
