"""GitHub のリポジトリの説明文を、README.md の一言と同じ文に変更する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1131/反映作業/リポジトリの説明文の変更/実行.py [--dry-run]
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    if common.NEW not in Path(common.README).read_text(encoding="utf-8").splitlines():
        return common.fail("前提確認", f"{common.README} に、変更後の説明文と同じ行がありません")
    try:
        current = common.description()
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    if current not in {common.OLD, common.NEW}:
        return common.fail("前提確認", f"説明文が、変更前とも変更後とも異なります: {current}")
    print("前提確認: ok")

    step = "説明文の変更"
    if current == common.NEW:
        print(f"{step}: skipped")
        return 0
    print(f"-{current}\n+{common.NEW}")
    if argv:
        print(f"{step}: changed")
        return 0
    try:
        common.set_description(common.NEW)
    except RuntimeError as error:
        return common.fail(step, str(error))
    print(f"{step}: changed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
