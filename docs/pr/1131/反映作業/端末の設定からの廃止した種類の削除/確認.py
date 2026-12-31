"""配信元 mindstella の行が廃止した種類を持たず、違反が無く、配信を続けているかを観測する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/端末の設定からの廃止した種類の削除/確認.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """観測した値を出し、どれかが合わなければ 1 を返却する。"""
    try:
        _, row = common.fetch()
        found = common.violations()
    except (RuntimeError, common.TransientError) as error:
        return common.fail("端末の設定の API", str(error))
    failed = 0
    for name, kinds in (("API", common.write_api_kinds(row)), ("ファイル", common.file_kinds(common.SETTINGS))):
        left = [kind for kind in common.REMOVED if kind in kinds]
        print(f"端末の設定の{name}の write_api_kinds: {'failed' if left or not kinds else 'ok'}（{kinds}）")
        failed |= bool(left) or not kinds
    print(f"check_project の違反: {'failed' if found else 'ok'}（{found or 'なし'}）")
    failed |= bool(found)
    served = row.get("status")
    print(f"{common.TARGET} の状態: {'ok' if served == 'serving' else 'failed'}（{served}）")
    return 1 if failed or served != "serving" else 0


if __name__ == "__main__":
    sys.exit(main())
