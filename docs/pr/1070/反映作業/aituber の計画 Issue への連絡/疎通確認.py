"""aituber の計画 Issue への連絡の疎通確認: gh の認証・計画 Issue・確認ラベルを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1070/反映作業/aituber の計画 Issue への連絡/疎通確認.py"
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """認証・計画 Issue・コメントの一覧を確認する。"""
    try:
        common.run_gh("api", "graphql", "-f", "query={viewer{login}}")
        print("gh の認証: ok")
        common.check_issue()
        print("計画 Issue と確認ラベル: ok")
        common.find_comment()
        print("コメントの一覧: ok")
    except common.GhError as error:
        return common.fail("疎通確認", error)
    return 0


if __name__ == "__main__":
    sys.exit(main())
