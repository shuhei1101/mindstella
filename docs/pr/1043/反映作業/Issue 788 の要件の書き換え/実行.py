"""Issue 788 の要件の書き換えの実行: 要件 No 2 の「送信」の文を、レビュー中への追加に書き換える。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 "docs/pr/1043/反映作業/Issue 788 の要件の書き換え/実行.py" [--dry-run]
"""

from __future__ import annotations

import difflib
import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """前提確認・計画・適用の順に進める。"""
    args = sys.argv[1:]
    if args not in ([], ["--dry-run"]):
        print(f"前提確認: failed\n受け付けない引数です: {args}")
        return 1
    try:
        body = common.read_body()
        state = common.state_of(body)
        if state == "unknown":
            print("前提確認: failed\n変更前と変更後のどちらの文も 1 か所に決まりません")
            return 1
        print("前提確認: ok")
        # 既に書き換え済み: 何もしない
        if state == "after":
            print("要件 No 2 の書き換え: skipped")
            return 0
        changed = body.replace(common.OLD_TEXT, common.NEW_TEXT)
        name = f"Issue #{common.ISSUE_NUMBER} の本文"
        print("\n".join(difflib.unified_diff(body.split("\n"), changed.split("\n"), name, name, lineterm="", n=0)))
        if not args:
            common.write_body(changed)
        print("要件 No 2 の書き換え: changed")
    except common.WorkFailedError as error:
        print(f"要件 No 2 の書き換え: failed\n{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
