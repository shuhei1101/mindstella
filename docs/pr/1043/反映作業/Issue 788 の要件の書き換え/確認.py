"""Issue 788 の要件の書き換えの確認: 要件 No 2 が変更後の文で、変更前の文を持たないことを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1043/反映作業/Issue 788 の要件の書き換え/確認.py"
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """本文の状態が変更後かを確認する。"""
    try:
        body = common.read_body()
    except common.WorkFailedError as error:
        print(f"要件 No 2 の文: failed\n{error}")
        return 1
    if common.state_of(body) == "after":
        print("要件 No 2 の文: ok（変更後）")
        return 0
    row = next((line for line in body.split("\n") if line.startswith("| 2 |")), "行がありません")
    print(f"要件 No 2 の文: failed\n{row}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
