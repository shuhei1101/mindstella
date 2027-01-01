"""共有の Git フックの再生成の確認: 指定したコマンドが、実行ファイルの探索より前にあることを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1161/反映作業/共有の Git フックの再生成/確認.py"
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """コマンドと探索の位置を出力する。"""
    text = common.HOOK.read_text(encoding="utf-8")
    note = f"コマンドの位置 {text.find(common.COMMAND)}、探索の位置 {text.find(common.SEARCH)}"
    passed = common.is_applied(text) and common.is_executable(common.HOOK)
    common.show("共有のフック", "ok" if passed else "failed", note)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
