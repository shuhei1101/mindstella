"""ユーザーの CLAUDE.md の開発ルールの表に、ユーザーが了承した行が 1 行のみあることを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1155/反映作業/ユーザーの CLAUDE.md への行の追加/確認.py"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象の行の数を観測する。"""
    step = "追加した行"
    try:
        count = common.count_rows(common.read_target())
    except (OSError, ValueError, RuntimeError) as error:
        return common.fail(step, f"{type(error).__name__}: {error}")
    if count != 1:
        return common.fail(step, f"{count} 件")
    print(f"{step}: ok（{count} 件）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
