"""ユーザー自身の gh の認証で、リポジトリの説明文を参照でき、管理者の権限があるかを確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/リポジトリの説明文の変更/疎通確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    try:
        print(f"説明文の参照: ok（{common.description()}）")
        admin = common.gh("api", f"repos/{common.REPO}", "--jq", ".permissions.admin")
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    if admin != "true":
        return common.fail("管理者の権限", f"permissions.admin が {admin} です")
    print("管理者の権限: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
