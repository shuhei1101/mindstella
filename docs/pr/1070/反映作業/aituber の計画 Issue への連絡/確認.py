"""aituber の計画 Issue への連絡の確認: コメントと確認ラベルを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1070/反映作業/aituber の計画 Issue への連絡/確認.py"
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """コメントがあり、確認ラベルが付いているか、コメントの後に付けた記録があることを確認する。"""
    step = "コメント"
    try:
        url = common.find_comment()
        if url is None:
            return common.fail(step, ValueError(f"{common.REPO}#{common.ISSUE} にコメントがありません"))
        print(f"コメント: ok（{url}）")
        step = "確認ラベル"
        if not common.is_labeled(url):
            return common.fail(step, ValueError(f"{common.LABEL} を付けた記録がありません"))
        print("確認ラベル: ok")
    except common.GhError as error:
        return common.fail(step, error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
