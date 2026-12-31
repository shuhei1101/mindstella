"""常駐サーバーの再起動の確認: 変更を含むコードで動き、ユニットの環境変数が維持され、MCP のツールのタイトル・注釈が設計書と一致し、画面のファイルが同じプラグインの内容であることを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1146/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """共通処理の confirm を呼ぶ。"""
    return common.reflection_restart.confirm(common.load_work())


if __name__ == "__main__":
    sys.exit(main())
