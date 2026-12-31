"""ユーザー自身の gh の認証で、Actions の workflow を参照でき、起動に必要な権限があるかを確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/ランナーでの全件実行の確認/疎通確認.py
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
        exists = common.workflow_exists()
        push = common.gh("api", f"repos/{common.REPO}", "--jq", ".permissions.push")
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    print("GitHub の API: ok")
    print(f"workflow の登録: {'ok' if exists else 'missing（マージで満たされる）'}")
    if push != "true":
        return common.fail("起動の権限", f"permissions.push が {push} です")
    print("起動の権限: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
