"""共有の Git フックの再生成の共通処理: 対象の場所と、フックの内容の判定。"""

from __future__ import annotations

import os
import re
from pathlib import Path

# 変更後の lefthook.yml を持つ worktree と、全ての worktree が共有するフック
WORKTREE = Path("/home/shuhei2441/repo/mindstella/.claude/worktrees/develop")
HOOK = Path("/home/shuhei2441/repo/mindstella/.git/hooks/pre-commit")

# バックアップの配置先と、この作業のバックアップの名前
BACKUP_DIR = Path("/home/shuhei2441/.config/mindstella/bk")
BACKUP_NAME = re.compile(r"pre-commit\.bak-\d{8}-\d{6}-pr1161")

# worktree の lefthook の実行ファイルと、lefthook.yml に指定したコマンド
LEFTHOOK = WORKTREE / "node_modules" / ".bin" / "lefthook"
COMMAND = "sh -c '[ ! -x node_modules/.bin/lefthook ] || exec node_modules/.bin/lefthook $0 $1'"

# フックが実行ファイルを探索する最初の行
SEARCH = "elif lefthook -h "


def has_setting() -> bool:
    """worktree の lefthook.yml に、コマンドの指定があるか。"""
    return f"lefthook: {COMMAND}" in (WORKTREE / "lefthook.yml").read_text(encoding="utf-8").splitlines()


def is_applied(text: str) -> bool:
    """フックで、指定したコマンドが実行ファイルの探索より前にあるか。"""
    command, search = text.find(COMMAND), text.find(SEARCH)
    return 0 <= command < search


def is_executable(path: Path) -> bool:
    """実行できるファイルか。"""
    return path.is_file() and os.access(path, os.X_OK)


def show(step: str, result: str, note: object = "") -> None:
    """結果の行を直ちに出力する。"""
    print(f"{step}: {result}{f'（{note}）' if note != '' else ''}", flush=True)
