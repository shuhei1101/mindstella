"""共有の Git フックの再生成の疎通確認: lefthook の実行ファイル・lefthook.yml・共有のフックを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1161/反映作業/共有の Git フックの再生成/疎通確認.py"
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable

sys.dont_write_bytecode = True

import common


def judge_lefthook() -> str:
    """lefthook を実行できる。"""
    done = subprocess.run([str(common.LEFTHOOK), "version"], cwd=common.WORKTREE, capture_output=True, text=True, check=True, timeout=10)
    return done.stdout.strip()


def judge_setting() -> str:
    """lefthook.yml に、コマンドの指定がある。"""
    if not common.has_setting():
        raise LookupError(f"{common.WORKTREE}/lefthook.yml に lefthook の指定が無い")
    return "指定あり"


def judge_hook() -> str:
    """共有のフックを読み取れる。"""
    return "再生成済み" if common.is_applied(common.HOOK.read_text(encoding="utf-8")) else "再生成前"


def main() -> int:
    """全ての判定を続けて実行する。"""
    checks: dict[str, Callable[[], str]] = {
        "lefthook の実行ファイル": judge_lefthook,
        "lefthook.yml の指定": judge_setting,
        "共有のフック": judge_hook,
    }
    failed = False
    for step, judge in checks.items():
        try:
            common.show(step, "ok", judge())
        except Exception as error:
            failed = True
            common.show(step, "failed", f"{type(error).__name__}: {error}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
