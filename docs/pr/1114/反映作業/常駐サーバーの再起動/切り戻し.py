"""常駐サーバーの再起動の切り戻し: 常駐サーバーを停止して input-watch.json を削除し、前のプラグインのフォルダで起動する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1114/反映作業/常駐サーバーの再起動/切り戻し.py
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import common


def main() -> int:
    """前のバージョンが読み込めない記録を削除してから、共通処理の rollback を呼ぶ。"""
    common.enter_venv()
    work = common.load_work()
    if not common.prepare_rollback(work):
        return 1
    return common.reflection_restart.rollback(work)


if __name__ == "__main__":
    sys.exit(main())
