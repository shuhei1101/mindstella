"""ワークスペースの記録の書き換えのうち、Git の操作によるものを判別する。"""

from __future__ import annotations

import os
import subprocess
from typing import TYPE_CHECKING

from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Collection
    from pathlib import Path

# 作業ツリーのファイルを書き換えない、reflog の操作の種類
COMMIT_ACTIONS = frozenset({"commit", "commit (initial)", "commit (amend)"})

# 競合などで止まった操作の間のみ、Git のフォルダにあるファイルとフォルダ
STOPPED_MARKERS = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")

# 競合が未解決のファイルの、`git status` の状態
_UNMERGED_STATES = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})


def head_commit(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> str | None:
    """今の HEAD のコミットを返却する（Git の作業ツリーでないか、コミットが無ければ None）。"""
    result = _run_git(root, ["rev-parse", "HEAD"], run)
    return None if result is None else result.strip()


def find_index_lock(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> Path | None:
    """インデックスのロックのファイルがあれば、その場所を返却する。"""
    return next((path for path in _git_paths(root, ["index.lock"], run) if path.exists()), None)


def has_stopped_operation(
    root: Path, *, run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
) -> bool:
    """競合などで止まった Git の操作があるかを返却する。"""
    return any(path.exists() for path in _git_paths(root, STOPPED_MARKERS, run))


def files_changed_by_git(
    root: Path,
    paths: Collection[str],
    *,
    before_head: str | None,
    after_head: str | None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> frozenset[str]:
    """変わったファイル（ワークスペースの直下からのパス）のうち、Git の操作で変わったものを返却する。"""
    # Git の作業ツリーでないか、コミットが無い・変わったファイルが無い: Git の操作によるものは無い
    if after_head is None or not paths:
        return frozenset()
    # 止まった操作が無く、HEAD が同じか、コミットのみで進んだ: 作業ツリーは書き換わらない
    if not has_stopped_operation(root, run=run) and (
        before_head == after_head or _only_commits_since(root, before_head, run)
    ):
        return frozenset()
    written = _paths_unlike_index(root, paths, run)
    # インデックスと比べられない: 書き込みを漏らさないよう、全て書き込みとする
    if written is None:
        return frozenset()
    return frozenset(paths) - written


def _only_commits_since(
    root: Path, before_head: str | None, run: Callable[..., subprocess.CompletedProcess[str]]
) -> bool:
    """前回の HEAD より後の reflog の操作が、全てコミットかを返却する（前回の HEAD が無ければ全ての操作）。"""
    # HEAD の reflog が無いと、`git log -g` は代わりにブランチの reflog を返却し、checkout が分からない
    if _run_git(root, ["reflog", "exists", "HEAD"], run) is None:
        return False
    result = _run_git(root, ["log", "-g", "--format=%H%x09%gs", "HEAD", "--"], run)
    entries = [line.partition("\t") for line in (result or "").splitlines()]
    for commit, _, subject in entries:
        # 前回の HEAD まで、コミットのみだった
        if commit == before_head:
            return True
        # 件名は `{操作の種類}: {説明}` の構造を持つ
        if subject.partition(":")[0] not in COMMIT_ACTIONS:
            return False
    # 前回の HEAD が見つからない場合と、reflog を読み込めない場合は、判定できない
    return before_head is None and bool(entries)


def _paths_unlike_index(
    root: Path, paths: Collection[str], run: Callable[..., subprocess.CompletedProcess[str]]
) -> frozenset[str] | None:
    """中身がインデックスと違うか、Git で管理していないファイルを返却する（git に失敗したら None）。"""
    prefix = _run_git(root, ["rev-parse", "--show-prefix"], run)
    status = _run_git(
        root,
        [
            # ほかの Git の操作を妨げないよう、インデックスのロックを取らない
            "--no-optional-locks",
            "--literal-pathspecs",
            "status",
            "--porcelain=v1",
            "-z",
            "--no-renames",
            "--untracked-files=all",
            # フォルダごと ignore した場合も、ファイルのパスを出す
            "--ignored=traditional",
            "--",
            *paths,
        ],
        run,
    )
    if prefix is None or status is None:
        return None
    # 1 件は `{インデックスの状態}{作業ツリーの状態} {リポジトリの最上位からのパス}`
    entries = [(entry[:2], entry[3:]) for entry in status.split("\0") if entry]
    return frozenset(
        path.removeprefix(prefix.rstrip("\n"))
        for state, path in entries
        if state not in _UNMERGED_STATES and state[1] != " "
    )


def _git_paths(
    root: Path, names: Collection[str], run: Callable[..., subprocess.CompletedProcess[str]]
) -> list[Path]:
    """Git のフォルダの中のファイルの場所を返却する（worktree ごとの場所を含む。git に失敗したら空）。"""
    result = _run_git(root, ["rev-parse", *(arg for name in names for arg in ("--git-path", name))], run)
    return [root / line for line in (result or "").splitlines()]


def _run_git(
    root: Path, args: list[str], run: Callable[..., subprocess.CompletedProcess[str]]
) -> str | None:
    """ワークスペースで git を呼び、標準出力をそのまま返却する（失敗・時間切れなら None）。"""
    # ほかのリポジトリを指す環境変数を引き継がない
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    try:
        result = run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            check=False,
            timeout=wait_limits.sec("workspace.git"),
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None
