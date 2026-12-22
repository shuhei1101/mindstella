"""AI Monitor の設定と稼働中のモニターに、読み取りだけでつながるかを確認する。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象ごとに 1 行の結果を出し、`failed` があれば 1 を返却する。"""
    failed = 0
    try:
        common.rule_indexes(common.SETTINGS.read_text(encoding="utf-8"))
        print("AI Monitor の設定: ok")
    except (OSError, RuntimeError) as error:
        failed |= common.fail("AI Monitor の設定", str(error))
    try:
        common.request("GET", "/openapi.json")
        print("モニター: ok")
    except RuntimeError as error:
        failed |= common.fail("モニター", str(error))
    return failed


if __name__ == "__main__":
    sys.exit(main())
