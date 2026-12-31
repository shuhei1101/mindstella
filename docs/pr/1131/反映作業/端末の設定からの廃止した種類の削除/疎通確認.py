"""配信元の設定・端末の設定のファイルと、端末の設定の API に、読み取りのみでつながるかを確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/端末の設定からの廃止した種類の削除/疎通確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    failed = 0
    for name, path in (("配信元の設定のファイル", common.CONFIG), ("端末の設定のファイル", common.SETTINGS)):
        if path.is_file():
            print(f"{name}: ok")
        else:
            failed |= common.fail(name, f"{path} がありません")
    try:
        common.fetch()
        print("端末の設定の API: ok")
    except RuntimeError as error:
        failed |= common.fail("端末の設定の API", str(error))
    return failed


if __name__ == "__main__":
    sys.exit(main())
