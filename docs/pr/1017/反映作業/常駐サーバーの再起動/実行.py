"""常駐サーバーの再起動の実行: 必要ならプラグインを更新し、変更を含むことを確認してから、更新後のプラグインで再起動する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1017/反映作業/常駐サーバーの再起動/実行.py [--dry-run]
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """共通処理の restart を呼ぶ。"""
    common.enter_venv()
    import reflection_restart

    return reflection_restart.restart(common.load_work(), sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
