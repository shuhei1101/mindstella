"""ワークスペースの記録の書き換えのうち、Git の操作によるものを判別する。"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

# 作業ツリーのファイルを書き換えない、reflog の操作の種類
COMMIT_ACTIONS = frozenset({"commit", "commit (initial)", "commit (amend)"})

# 競合などで止まった操作の間のみ、Git のフォルダにあるファイルとフォルダ
STOPPED_MARKERS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")


def head_commit(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> str | None:
    """今の HEAD のコミットを返却する（Git の作業ツリーでないか、コミットが無ければ None）。"""
    raise NotImplementedError


def find_index_lock(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> Path | None:
    """インデックスのロックのファイルがあれば、その場所を返却する。"""
    raise NotImplementedError


def has_stopped_operation(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> bool:
    """競合などで止まった Git の操作があるかを返却する。"""
    raise NotImplementedError


def files_changed_by_git(
    root: Path,
    paths: Collection[str],
    *,
    before_head: str | None,
    after_head: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> frozenset[str]:
    """変わったファイル（ワークスペースの直下からのパス）のうち、Git の操作で変わったものを返却する。"""
    raise NotImplementedError
