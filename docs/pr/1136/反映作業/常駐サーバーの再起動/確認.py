"""常駐サーバーの再起動の確認: 変更を含むコードで動き、ユニットの環境変数が維持され、起点と配信元の設定が移動後のパスを指すことを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1136/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """共通処理の confirm を呼ぶ。"""
    common.enter_venv()
    return common.reflection_restart.confirm(common.load_work())


if __name__ == "__main__":
    sys.exit(main())
