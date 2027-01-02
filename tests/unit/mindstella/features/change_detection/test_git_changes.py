"""git_changes.py（Git の操作による書き換えの判別）の単体テスト。git は一時フォルダの作業ツリーで実際に呼ぶ。"""

from __future__ import annotations

import subprocess
from typing import TYPE_CHECKING

import pytest

from migration_helpers import init_git_repo, run_git
from mindstella.features.change_detection import git_changes

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# 記録のファイルの、ワークスペースの直下からのパス
DECISIONS = ".mindstella/decisions.yaml"
TASKS = ".mindstella/tasks.yaml"
BODY = "docs/本文.mark.md"


def _write(root: Path, name: str, text: str) -> None:
    """ワークスペースの直下からのパスに書き込む。"""
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(root: Path, message: str) -> None:
    """ワークスペースを含むリポジトリの全ての変更をコミットする。"""
    run_git(root, "add", "-A")
    run_git(root, "commit", "-q", "--allow-empty", "-m", message)


def _head(root: Path) -> str:
    """今の HEAD のコミットを返却する。"""
    return run_git(root, "rev-parse", "HEAD").strip()


def _conflict(root: Path, *command: str) -> None:
    """競合で止まる git の操作を実行する（終了コードは 0 以外になる）。"""
    subprocess.run(["git", *command], cwd=root, check=False, capture_output=True)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """リポジトリの中のフォルダ ワークスペース/ に記録を持ち、記録が違うブランチ other を持つ作業ツリーを用意する。"""
    repo = tmp_path / "repo"
    init_git_repo(repo)
    run_git(repo, "checkout", "-q", "-b", "main")
    workspace = repo / "ワークスペース"
    _write(workspace, DECISIONS, "main\n")
    _write(workspace, TASKS, "tasks\n")
    _write(workspace, BODY, "body\n")
    _commit(workspace, "main")
    run_git(repo, "checkout", "-q", "-b", "other")
    _write(workspace, DECISIONS, "other\n")
    (workspace / BODY).unlink()
    _commit(workspace, "other")
    run_git(repo, "checkout", "-q", "main")
    return workspace


def _failing_git(subcommand: str) -> Callable[..., subprocess.CompletedProcess[str]]:
    """指定したサブコマンドのみ時間切れにし、ほかは実際に呼ぶ関数を作る。"""

    def _run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """サブコマンドが一致すれば TimeoutExpired を送出する。"""
        if subcommand in command:
            raise subprocess.TimeoutExpired(command, 10)
        return subprocess.run(command, check=False, capture_output=True, text=True, encoding="utf-8")

    return _run


def test_head_commit(root: Path) -> None:
    """今の HEAD のコミットを返却する（正常系）。"""
    # 準備
    expected = _head(root)
    # 実行
    result = git_changes.head_commit(root)
    # 検証
    assert result == expected


def test_head_commit_when_no_commit(tmp_path: Path) -> None:
    """コミットが 1 つも無ければ None を返却する（正常系）。"""
    # 準備
    init_git_repo(tmp_path / "repo")
    # 実行
    result = git_changes.head_commit(tmp_path / "repo")
    # 検証
    assert result is None


def test_head_commit_when_timeout(root: Path) -> None:
    """git が時間切れになれば None を返却する（異常系）。"""
    # 実行
    result = git_changes.head_commit(root, run=_failing_git("rev-parse"))
    # 検証
    assert result is None


def test_head_commit_when_other_repository_in_env(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ほかのリポジトリを指す環境変数があっても、ワークスペースのリポジトリを参照する（正常系）。"""
    # 準備
    expected = _head(root)
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "none"))
    # 実行
    result = git_changes.head_commit(root)
    # 検証
    assert result == expected


def _top(root: Path) -> Path:
    """リポジトリの最上位フォルダを返却する。"""
    return root.parent


def _nested(root: Path) -> Path:
    """リポジトリの中のフォルダを返却する。"""
    return root


def _worktree(root: Path) -> Path:
    """worktree の中のフォルダを返却する。"""
    folder = root.parent.parent / "wt"
    run_git(root, "worktree", "add", "-q", str(folder), "other")
    return folder / "ワークスペース"


def _git_dir(root: Path) -> Path:
    """Git のフォルダの絶対パスを返却する。"""
    return root.joinpath(run_git(root, "rev-parse", "--absolute-git-dir").strip())


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(_top, id="top"),
        pytest.param(_nested, id="nested"),
        pytest.param(_worktree, id="worktree"),
    ],
)
def test_find_index_lock_when_locked(root: Path, place: Callable[[Path], Path]) -> None:
    """ワークスペースの配置によらず、インデックスのロックの場所を返却する（正常系）。"""
    # 準備
    workspace = place(root)
    lock = _git_dir(workspace) / "index.lock"
    lock.write_text("", encoding="utf-8")
    # 実行
    result = git_changes.find_index_lock(workspace)
    # 検証
    assert result is not None
    assert result.resolve() == lock.resolve()


def test_find_index_lock_when_not_locked(root: Path) -> None:
    """ロックが無ければ None を返却する（正常系）。"""
    # 実行
    result = git_changes.find_index_lock(root)
    # 検証
    assert result is None


def test_find_index_lock_when_not_work_tree(tmp_path: Path) -> None:
    """Git の作業ツリーでなければ None を返却する（正常系）。"""
    # 準備
    (tmp_path / "index.lock").write_text("", encoding="utf-8")
    # 実行
    result = git_changes.find_index_lock(tmp_path)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "command",
    [
        pytest.param(("merge", "other"), id="merge"),
        pytest.param(("cherry-pick", "other"), id="cherry_pick"),
        pytest.param(("revert", "--no-edit", "HEAD~1"), id="revert"),
        pytest.param(("rebase", "other"), id="rebase"),
        pytest.param(("rebase", "--apply", "other"), id="rebase_apply"),
    ],
)
def test_has_stopped_operation_when_stopped(root: Path, command: tuple[str, ...]) -> None:
    """競合で止まった操作があれば真を返却する（正常系）。"""
    # 準備
    _write(root, DECISIONS, "main 2\n")
    _commit(root, "main 2")
    _write(root, DECISIONS, "main 3\n")
    _commit(root, "main 3")
    _conflict(root, *command)
    # 実行
    result = git_changes.has_stopped_operation(root)
    # 検証
    assert result is True


def test_has_stopped_operation_when_nothing(root: Path) -> None:
    """止まった操作が無ければ偽を返却する（正常系）。"""
    # 実行
    result = git_changes.has_stopped_operation(root)
    # 検証
    assert result is False


def test_has_stopped_operation_when_rebase_finished(root: Path) -> None:
    """rebase の完了後に REBASE_HEAD が残っていても、偽を返却する（正常系）。"""
    # 準備
    (_git_dir(root) / "REBASE_HEAD").write_text("", encoding="utf-8")
    # 実行
    result = git_changes.has_stopped_operation(root)
    # 検証
    assert result is False


def _write_after_commit(root: Path) -> None:
    """記録を変えずにコミットし、書き込む。"""
    _commit(root, "checkout: moving from main to other")
    _write(root, DECISIONS, "written\n")


def _commit_after_write(root: Path) -> None:
    """書き込みをコミットする。"""
    _write(root, DECISIONS, "written\n")
    _commit(root, "written")


def _amend_after_write(root: Path) -> None:
    """書き込みを直前のコミットに含める。"""
    _write(root, DECISIONS, "written\n")
    run_git(root, "commit", "-q", "-a", "--amend", "-m", "amended")


def _write_without_git(root: Path) -> None:
    """書き込みのみをする。"""
    _write(root, DECISIONS, "written\n")


def _switch_to_new_branch(root: Path) -> None:
    """同じコミットの新しいブランチに切り替え、書き込む。"""
    run_git(root, "checkout", "-q", "-b", "same")
    _write(root, DECISIONS, "written\n")


def _checkout(root: Path) -> None:
    """記録が違うブランチに切り替える。"""
    run_git(root, "checkout", "-q", "other")


def _checkout_and_write(root: Path) -> None:
    """ブランチを切り替え、切り替えで変わらないファイルに書き込む。"""
    _checkout(root)
    _write(root, TASKS, "written\n")


def _checkout_and_remove(root: Path) -> None:
    """ブランチを切り替え、切り替えで変わらないファイルを削除する。"""
    _checkout(root)
    (root / TASKS).unlink()


def _checkout_and_add(root: Path) -> None:
    """ブランチを切り替え、追跡していないファイルを追加する。"""
    _checkout(root)
    _write(root, "docs/new.md", "written\n")


def _checkout_and_write_ignored(root: Path) -> None:
    """ブランチを切り替え、フォルダごと ignore したファイルに書き込む。"""
    (_git_dir(root) / "info" / "exclude").write_text("docs/\n", encoding="utf-8")
    _checkout(root)
    _write(root, "docs/new.md", "written\n")


def _commit_then_checkout(root: Path) -> None:
    """コミットと、ブランチの切り替えをする。"""
    _commit(root, "commit: fake")
    _checkout(root)


def _stop_merge_and_write(root: Path) -> None:
    """マージが競合で止まった後に、競合していないファイルに書き込む。"""
    _write(root, DECISIONS, "main 2\n")
    _commit(root, "main 2")
    _conflict(root, "merge", "other")
    _write(root, TASKS, "written\n")


def _resolve_merge(root: Path) -> None:
    """マージの競合を解消してコミットする。"""
    _write(root, DECISIONS, "main 2\n")
    _commit(root, "main 2")
    _conflict(root, "merge", "other")
    _write(root, DECISIONS, "resolved\n")
    _commit(root, "resolved")


def _checkout_without_reflog(root: Path) -> None:
    """reflog を残さずにブランチを切り替え、書き込む。"""
    run_git(root, "config", "core.logAllRefUpdates", "false")
    (_git_dir(root) / "logs" / "HEAD").unlink()
    _checkout_and_write(root)


@pytest.mark.parametrize(
    ("operate", "expected"),
    [
        pytest.param(_write_after_commit, set[str](), id="write_after_commit"),
        pytest.param(_commit_after_write, set[str](), id="commit_after_write"),
        pytest.param(_amend_after_write, set[str](), id="amend_after_write"),
        pytest.param(_write_without_git, set[str](), id="same_head"),
        pytest.param(_switch_to_new_branch, set[str](), id="same_head_new_branch"),
        pytest.param(_checkout, {DECISIONS, TASKS, BODY, "docs/new.md"}, id="checkout"),
        pytest.param(_checkout_and_write, {DECISIONS, BODY, "docs/new.md"}, id="checkout_and_write"),
        pytest.param(_checkout_and_remove, {DECISIONS, BODY, "docs/new.md"}, id="checkout_and_remove"),
        pytest.param(_checkout_and_add, {DECISIONS, TASKS, BODY}, id="checkout_and_add_untracked"),
        pytest.param(_checkout_and_write_ignored, {DECISIONS, TASKS, BODY}, id="checkout_and_write_ignored"),
        pytest.param(_commit_then_checkout, {DECISIONS, TASKS, BODY, "docs/new.md"}, id="commit_then_checkout"),
        pytest.param(_stop_merge_and_write, {DECISIONS, BODY, "docs/new.md"}, id="stopped_merge"),
        pytest.param(_resolve_merge, {DECISIONS, TASKS, BODY, "docs/new.md"}, id="resolved_merge"),
        pytest.param(_checkout_without_reflog, {DECISIONS, BODY, "docs/new.md"}, id="no_reflog"),
    ],
)
def test_files_changed_by_git(root: Path, operate: Callable[[Path], None], expected: set[str]) -> None:
    """Git の操作の種類とインデックスとの違いから、Git の操作で変わったファイルを返却する（正常系）。"""
    # 準備
    before_head = _head(root)
    operate(root)
    # 実行
    result = git_changes.files_changed_by_git(
        root, [DECISIONS, TASKS, BODY, "docs/new.md"], before_head=before_head, after_head=_head(root)
    )
    # 検証
    assert result == expected


def test_files_changed_by_git_when_first_commit(tmp_path: Path) -> None:
    """前回の HEAD が無く、最初のコミットのみなら、書き込みとする（正常系）。"""
    # 準備
    init_git_repo(tmp_path / "repo")
    _write(tmp_path / "repo", DECISIONS, "written\n")
    _commit(tmp_path / "repo", "first")
    # 実行
    result = git_changes.files_changed_by_git(
        tmp_path / "repo", [DECISIONS], before_head=None, after_head=_head(tmp_path / "repo")
    )
    # 検証
    assert result == frozenset()


def test_files_changed_by_git_when_before_head_unknown(root: Path) -> None:
    """reflog に前回の HEAD が無ければ、インデックスとの違いで判定する（正常系）。"""
    # 準備
    _write(root, TASKS, "written\n")
    # 実行
    result = git_changes.files_changed_by_git(
        root, [DECISIONS, TASKS], before_head="0" * 40, after_head=_head(root)
    )
    # 検証
    assert result == {DECISIONS}


@pytest.mark.parametrize(
    ("subcommand", "expected"),
    [
        pytest.param("log", {DECISIONS}, id="reflog"),
        pytest.param("status", set[str](), id="status"),
    ],
)
def test_files_changed_by_git_when_command_fails(root: Path, subcommand: str, expected: set[str]) -> None:
    """reflog に失敗すればインデックスとの違いで判定し、status に失敗すれば全て書き込みとする（異常系）。"""
    # 準備
    before_head = _head(root)
    _checkout_and_write(root)
    # 実行
    result = git_changes.files_changed_by_git(
        root, [DECISIONS, TASKS], before_head=before_head, after_head=_head(root), run=_failing_git(subcommand)
    )
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("paths", "after_head"),
    [
        pytest.param([DECISIONS], None, id="no_head"),
        pytest.param([], "1" * 40, id="no_paths"),
    ],
)
def test_files_changed_by_git_when_not_judged(tmp_path: Path, paths: list[str], after_head: str | None) -> None:
    """今の HEAD が無いか、変わったファイルが無ければ、git を呼ばずに空を返却する（正常系）。"""
    # 準備
    calls: list[object] = []

    def _run(*args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """呼ばれたことを記録する。"""
        calls.append(args)
        return subprocess.CompletedProcess(args=[], returncode=0, stdout="", stderr="")

    # 実行
    result = git_changes.files_changed_by_git(
        tmp_path, paths, before_head="0" * 40, after_head=after_head, run=_run
    )
    # 検証
    assert result == frozenset()
    assert calls == []
