"""端末の設定の追加の確認: repository.path と、その下の原本を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1076/反映作業/端末の設定の追加/確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """値と原本を確認する。"""
    common.enter_venv()
    try:
        value = common.repository_of(common.load(common.TARGET.read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        return common.fail("repository.path", str(error))
    if value != common.REPOSITORY:
        return common.fail("repository.path", f"値が {value} です")
    print(f"repository.path: ok（{value}）")
    if not common.ORIGINAL.is_file():
        return common.fail("ワークスペースルールの原本", f"{common.ORIGINAL} がありません")
    print("ワークスペースルールの原本: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
