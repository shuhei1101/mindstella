"""確認用の glob が残っている場合のみ、削除する直コミットを行う。"""

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """glob が残っていれば削除し、残っていなければ何もしない。"""
    step = "確認用の glob の削除の直コミット"
    try:
        written = common.write_probe(present=False)
    except RuntimeError as error:
        return common.fail(step, str(error))
    print(f"{step}: {'changed' if written else 'skipped'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
