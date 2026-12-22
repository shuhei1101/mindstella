"""AI Monitor の設定の mindstella の rule_indexes が、直下の rules.yaml だけを指すかを観測する。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """観測した値を出し、想定と違えば 1 を返却する。"""
    try:
        indexes = common.rule_indexes(common.SETTINGS.read_text(encoding="utf-8"))
    except (OSError, RuntimeError) as error:
        return common.fail("AI Monitor の設定", str(error))
    matched = indexes == [common.KEPT]
    print(f"{common.PROJECT} の rule_indexes: {'ok' if matched else 'failed'}（{indexes}）")
    return 0 if matched else 1


if __name__ == "__main__":
    sys.exit(main())
