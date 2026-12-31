"""リポジトリの説明文が、README.md の一言と一致するかを観測する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/リポジトリの説明文の変更/確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """観測した値を出し、合わなければ 1 を返却する。"""
    try:
        current = common.description()
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    matched = current in Path(common.README).read_text(encoding="utf-8").splitlines()
    print(f"説明文と README.md の一言の一致: {'ok' if matched else 'failed'}（{current}）")
    return 0 if matched else 1


if __name__ == "__main__":
    sys.exit(main())
