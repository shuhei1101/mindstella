"""リポジトリの説明文を、変更前の文に戻す。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/リポジトリの説明文の変更/切り戻し.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """変更後の文の場合のみ、変更前の文に戻す。"""
    step = "説明文の戻し"
    try:
        current = common.description()
        if current == common.OLD:
            print(f"{step}: skipped")
            return 0
        if current != common.NEW:
            return common.fail(step, f"説明文が、変更前とも変更後とも異なります: {current}")
        common.set_description(common.OLD)
    except RuntimeError as error:
        return common.fail(step, str(error))
    print(f"{step}: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
