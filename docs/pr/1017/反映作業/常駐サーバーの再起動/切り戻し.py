"""常駐サーバーの再起動の切り戻し: 前のプラグインのフォルダで再起動し、記録した設定の値を書き戻す。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1017/反映作業/常駐サーバーの再起動/切り戻し.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """共通処理の rollback を呼ぶ。"""
    common.enter_venv()
    import reflection_restart

    return reflection_restart.rollback(common.load_work())


if __name__ == "__main__":
    sys.exit(main())
