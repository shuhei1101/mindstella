"""ユーザーの CLAUDE.md を読み取れ、行を追加する位置が決まるかを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1155/反映作業/ユーザーの CLAUDE.md への行の追加/疎通確認.py"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402


def main() -> int:
    """対象のファイルと、追加する位置の結果の行を出す。"""
    step = "ユーザーの CLAUDE.md"
    try:
        text = common.read_target()
        print(f"{step}: ok（{common.TARGET}）", flush=True)
        step = "追加する位置"
        common.with_row(text)
    except (OSError, ValueError, RuntimeError) as error:
        return common.fail(step, f"{type(error).__name__}: {error}")
    print(f"{step}: ok（区分「作業の進め方」の最後）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
