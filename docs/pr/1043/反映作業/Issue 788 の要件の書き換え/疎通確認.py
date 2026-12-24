"""Issue 788 の要件の書き換えの疎通確認: 対象の Issue を読み取り、gh の認証と、変更する文の状態を確認する（書き込みの権限は確認しない）。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1043/反映作業/Issue 788 の要件の書き換え/疎通確認.py"
"""

from __future__ import annotations

import subprocess
import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """gh の認証と、Issue の本文の状態を確認する。"""
    auth = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, timeout=common.CALL_TIMEOUT_SEC, check=False)
    if auth.returncode != 0:
        print(f"gh の認証: failed\ngh auth status\n{auth.stderr.strip()}")
        return 1
    print("gh の認証: ok")
    try:
        state = common.state_of(common.read_body())
    except common.WorkFailedError as error:
        print(f"Issue #{common.ISSUE_NUMBER} の読み取り: failed\n{error}")
        return 1
    print(f"Issue #{common.ISSUE_NUMBER} の読み取り: ok")
    if state == "unknown":
        print("要件 No 2 の文: failed\n変更前と変更後のどちらの文も 1 か所に決まりません")
        return 1
    print(f"要件 No 2 の文: ok（{'変更前' if state == 'before' else '変更後'}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
