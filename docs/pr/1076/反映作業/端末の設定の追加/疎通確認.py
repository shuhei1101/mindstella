"""端末の設定の追加の疎通確認: 設定のファイルと、追加するパスの下の原本を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1076/反映作業/端末の設定の追加/疎通確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """設定と原本を読み込めるかを確認する。"""
    common.enter_venv()
    try:
        common.load(common.TARGET.read_text(encoding="utf-8") if common.TARGET.exists() else "")
    except (OSError, ValueError) as error:
        return common.fail("端末の設定", str(error))
    print(f"端末の設定: ok（{common.TARGET}）")
    if not common.ORIGINAL.is_file():
        return common.fail("ワークスペースルールの原本", f"{common.ORIGINAL} がありません")
    print("ワークスペースルールの原本: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
