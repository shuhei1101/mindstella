"""Issue 788 の要件の書き換えの切り戻し: 要件 No 2 の書き換えた文のみを、変更前の文に戻す。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1043/反映作業/Issue 788 の要件の書き換え/切り戻し.py"
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """変更後の文があれば、変更前の文に置き換える。"""
    try:
        body = common.read_body()
        state = common.state_of(body)
        if state == "unknown":
            print("要件 No 2 の書き戻し: failed\n変更前と変更後のどちらの文も 1 か所に決まりません")
            return 1
        # 変更前のまま: 何もしない
        if state == "before":
            print("要件 No 2 の書き戻し: skipped")
            return 0
        common.write_body(body.replace(common.NEW_TEXT, common.OLD_TEXT))
    except common.WorkFailedError as error:
        print(f"要件 No 2 の書き戻し: failed\n{error}")
        return 1
    print("要件 No 2 の書き戻し: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
