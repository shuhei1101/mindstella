"""backup.py（コピーの取り方と戻し方）の単体テスト。git は一時フォルダの作業ツリーで実際に呼ぶ。"""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from fixture_types import MakeItem, MakeWorkspace, SnapshotTree
from migration_helpers import init_git_repo, run_git
from mindstella.features.migration import backup
from mindstella.shared.errors import WriteFailedError
from mindstella.shared.versions import Version
from wait_helpers import set_waits
from workspace_fixtures import RECORD_DIR

# 移し替える先のバージョン
TARGET_VERSION = Version(0, 3, 0)


@pytest.fixture
def git_workspace(tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """git の作業ツリー（repo/）の中の ws/ にワークスペースを配置する。外部のファイルは other.txt と、add 済みの staged.txt。"""
    # ワークスペースを作ってから、その親を作業ツリーにする
    root = make_workspace(make_item("A-1"), name="repo/ws")
    repo = tmp_path / "repo"
    init_git_repo(repo)
    # ワークスペースの外部のファイルは、どちらもコミットしない
    (repo / "other.txt").write_text("外のファイル\n", encoding="utf-8")
    (repo / "staged.txt").write_text("ステージしたファイル\n", encoding="utf-8")
    run_git(repo, "add", "staged.txt")
    return root


@pytest.fixture
def ignored_workspace(tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """全てを ignore する tmp/.gitignore を持つ作業ツリーの、tmp/ws/ にワークスペースを配置する。"""
    root = make_workspace(make_item("A-1"), name="repo/tmp/ws")
    repo = tmp_path / "repo"
    init_git_repo(repo)
    (repo / "tmp" / ".gitignore").write_text("*\n", encoding="utf-8")
    return root


def test_take_backup_when_not_git(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """git の外ではフォルダを複製する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    # 実行
    result = backup.take_backup(root, TARGET_VERSION)
    # 検証
    assert result.kind == "copy"
    assert Path(result.ref) == root.parent / "workspace.before-v0.3.0"
    assert snapshot_tree(Path(result.ref) / RECORD_DIR) == snapshot_tree(root / RECORD_DIR)
    assert snapshot_tree(Path(result.ref) / "docs") == snapshot_tree(root / "docs")


def test_take_backup_when_git(git_workspace: Path) -> None:
    """ワークスペースのパスだけをコミットする（正常系）。"""
    # 準備
    repo = git_workspace.parent
    # 実行
    result = backup.take_backup(git_workspace, TARGET_VERSION)
    # 検証
    assert result.kind == "git"
    committed = run_git(repo, "show", "--name-only", "--pretty=format:", result.ref).split()
    assert committed != []
    assert all(name.startswith("ws/") for name in committed)
    assert run_git(repo, "log", "-1", "--pretty=%s").strip() == "mindstella: v0.3.0 へ移し替える前のコピー"
    # ワークスペースの外部のステージは、ステージされたまま残る
    assert run_git(repo, "diff", "--cached", "--name-only").split() == ["staged.txt"]


def test_take_backup_when_ignored(ignored_workspace: Path) -> None:
    """ignore されたファイルがあれば複製する（正常系）。"""
    # 準備
    repo = ignored_workspace.parents[1]
    # 実行
    result = backup.take_backup(ignored_workspace, TARGET_VERSION)
    # 検証
    assert result.kind == "copy"
    assert run_git(repo, "rev-list", "--all", "--count").strip() == "0"


def test_take_backup_when_copy_exists(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """同じ名前のコピーがあれば日時を追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    existing = root.parent / "workspace.before-v0.3.0"
    existing.mkdir()
    # 実行
    result = backup.take_backup(root, TARGET_VERSION)
    # 検証
    assert Path(result.ref) != existing
    assert Path(result.ref).name.startswith("workspace.before-v0.3.0-")
    assert Path(result.ref).is_dir()


def test_restore_backup_when_copy(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """複製から書き戻し、増えたファイルを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    before = snapshot_tree(root)
    taken = backup.take_backup(root, TARGET_VERSION)
    (root / RECORD_DIR / "docs.yaml").write_text("items: []\n", encoding="utf-8")
    (root / RECORD_DIR / "new.yaml").write_text("items: []\n", encoding="utf-8")
    # 実行
    backup.restore_backup(root, taken)
    # 検証
    assert snapshot_tree(root) == before
    assert not (root / RECORD_DIR / "new.yaml").exists()


def test_restore_backup_when_git(git_workspace: Path, snapshot_tree: SnapshotTree) -> None:
    """コミットの中身に戻し、増えたファイルを削除する（正常系）。"""
    # 準備
    before = snapshot_tree(git_workspace)
    taken = backup.take_backup(git_workspace, TARGET_VERSION)
    (git_workspace / RECORD_DIR / "docs.yaml").write_text("items: []\n", encoding="utf-8")
    (git_workspace / "new.yaml").write_text("items: []\n", encoding="utf-8")
    # 実行
    backup.restore_backup(git_workspace, taken)
    # 検証
    assert snapshot_tree(git_workspace) == before
    assert not (git_workspace / "new.yaml").exists()


def _place_outside_records(root: Path) -> None:
    """直下の files/ と、記録でないフォルダ poc/（10 個のファイル）を配置する。"""
    (root / "files").mkdir(exist_ok=True)
    (root / "files" / "clip.mp4").write_bytes(b"\x00\x01")
    (root / "poc").mkdir()
    for number in range(10):
        (root / "poc" / f"note-{number}.txt").write_text(f"メモ {number}\n", encoding="utf-8")


def test_take_backup_when_not_git_limited(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """複製のコピーは手順が書き換える範囲のみを持つ（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _place_outside_records(root)
    # 実行
    result = backup.take_backup(root, TARGET_VERSION)
    # 検証
    copied = Path(result.ref)
    assert (copied / RECORD_DIR).is_dir()
    assert (copied / "docs").is_dir()
    assert not (copied / "files").exists()
    assert not (copied / "poc").exists()
    assert result.absent == ("CLAUDE.local.md",)


def _restore_after_record_change(root: Path, snapshot_tree: SnapshotTree) -> tuple[backup.Backup, dict[str, bytes]]:
    """files/・poc/ を配置して複製を取り、.mindstella/decisions.yaml を書き換える。複製の時点の記録の中身も返却する。"""
    _place_outside_records(root)
    records = snapshot_tree(root / RECORD_DIR)
    taken = backup.take_backup(root, TARGET_VERSION)
    (root / RECORD_DIR / "decisions.yaml").write_text("items: []\n", encoding="utf-8")
    return taken, records


def _restore_after_files_moved(root: Path, snapshot_tree: SnapshotTree) -> tuple[backup.Backup, dict[str, bytes]]:
    """.mindstella/files/ を持ち直下の files/ を持たない状態で複製を取り、.mindstella/files/ を直下へ移す。"""
    (root / RECORD_DIR / "files").mkdir()
    (root / RECORD_DIR / "files" / "clip.mp4").write_bytes(b"\x00\x01")
    records = snapshot_tree(root / RECORD_DIR)
    taken = backup.take_backup(root, TARGET_VERSION)
    (root / RECORD_DIR / "files").rename(root / "files")
    return taken, records


# 複製を取って記録を書き換える準備（複製と、複製の時点の記録の中身を返却する）
type PrepareRestore = Callable[[Path, SnapshotTree], tuple[backup.Backup, dict[str, bytes]]]


@pytest.mark.parametrize(
    ("prepare", "kept", "files_after"),
    [
        pytest.param(_restore_after_record_change, ["files", "poc"], True, id="record_changed"),
        pytest.param(_restore_after_files_moved, [], False, id="files_moved_by_step"),
    ],
)
def test_restore_backup_when_copy_limited(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    prepare: PrepareRestore,
    kept: list[str],
    *,
    files_after: bool,
) -> None:
    """複製から戻す際に範囲の外を削除せず、手順が作った直下の files/ を削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    taken, records = prepare(root, snapshot_tree)
    outside_before = {name: snapshot_tree(root / name) for name in kept}
    # 実行
    backup.restore_backup(root, taken)
    # 検証
    assert snapshot_tree(root / RECORD_DIR) == records
    assert {name: snapshot_tree(root / name) for name in kept} == outside_before
    assert (root / "files").exists() is files_after


def _take_many(root: Path, results: list[backup.Backup], lock: threading.Lock) -> None:
    """ファイルを書き換えてはコピーを取る処理を 20 回繰り返し、取ったコピーを results に追加する。"""
    for number in range(20):
        (root / RECORD_DIR / "note.txt").write_text(f"{number}\n", encoding="utf-8")
        taken = backup.take_backup(root, TARGET_VERSION)
        with lock:
            results.append(taken)


def _run_parallel(roots: list[Path]) -> list[backup.Backup]:
    """ワークスペースごとのスレッドで `_take_many` を並行して動かし、全てのコピーを返却する。"""
    results: list[backup.Backup] = []
    lock = threading.Lock()
    threads = [threading.Thread(target=_take_many, args=(root, results, lock)) for root in roots]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_take_backup_when_same_repository_parallel(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """同じリポジトリの 2 つのワークスペースのコピーを並行で取っても、どちらも git のコミットになる（正常系）。"""
    # 準備
    first = make_workspace(make_item("A-1"), name="repo/a")
    second = make_workspace(make_item("A-1"), name="repo/b")
    repo = tmp_path / "repo"
    init_git_repo(repo)
    # 実行
    results = _run_parallel([first, second])
    # 検証
    assert len(results) == 40
    assert {taken.kind for taken in results} == {"git"}
    assert not list(repo.glob("*.before-*"))
    assert run_git(repo, "diff", "--cached", "--name-only").strip() == ""


def _rule_file(root: Path) -> None:
    """CLAUDE.md を通常のファイルにする。"""
    (root / "CLAUDE.md").write_text("# ワークスペースルール\n", encoding="utf-8")


def _rule_link(root: Path) -> None:
    """CLAUDE.md を、ほかのファイルを指すリンクにする。"""
    other = root.parent / "other.md"
    other.write_text("ほか\n", encoding="utf-8")
    (root / "CLAUDE.md").symlink_to(other)


def _rule_broken_link(root: Path) -> None:
    """CLAUDE.md を、向き先の無いリンクにする。"""
    (root / "CLAUDE.md").symlink_to(root.parent / "none.md")


def _entry(path: Path) -> tuple[str, str]:
    """リンクなら向き先、ファイルなら中身を、種類と一緒に返却する。"""
    if path.is_symlink():
        return ("link", str(path.readlink()))
    return ("file", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_rule_file, id="file"),
        pytest.param(_rule_link, id="link"),
        pytest.param(_rule_broken_link, id="broken_link"),
    ],
)
def test_take_backup_when_workspace_rule(
    make_workspace: MakeWorkspace, make_item: MakeItem, prepare: Callable[[Path], None]
) -> None:
    """直下のルールのファイルも複製し、リンクはリンクのまま複製する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    prepare(root)
    # 実行
    result = backup.take_backup(root, TARGET_VERSION)
    # 検証
    assert _entry(Path(result.ref) / "CLAUDE.md") == _entry(root / "CLAUDE.md")
    assert "CLAUDE.local.md" in result.absent


def _no_repository(_parent: Path) -> None:
    """git の作業ツリーにしない。"""


def _ignoring_repository(parent: Path) -> None:
    """CLAUDE.local.md を ignore する作業ツリーにする。"""
    init_git_repo(parent)
    (parent / ".gitignore").write_text("CLAUDE.local.md\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("prepare", "kind"),
    [
        pytest.param(_no_repository, "copy", id="copy"),
        pytest.param(init_git_repo, "git", id="git"),
        pytest.param(_ignoring_repository, "git", id="git_ignored"),
    ],
)
def test_restore_backup_when_rule_moved(
    make_workspace: MakeWorkspace, make_item: MakeItem, prepare: Callable[[Path], None], kind: str
) -> None:
    """改名したルールのファイルを元に戻す（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), name="repo/ws")
    prepare(root.parent)
    _rule_file(root)
    taken = backup.take_backup(root, TARGET_VERSION)
    (root / "CLAUDE.md").rename(root / "CLAUDE.local.md")
    # 実行
    backup.restore_backup(root, taken)
    # 検証
    assert taken.kind == kind
    assert (root / "CLAUDE.md").read_text(encoding="utf-8") == "# ワークスペースルール\n"
    assert not (root / "CLAUDE.local.md").exists()


def _slow_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, subcommand: str) -> None:
    """subcommand だけ 5 秒眠り、ほかは本物を呼ぶ git を、PATH の先頭に配置する。"""
    real = shutil.which("git")
    folder = tmp_path / "slow-bin"
    folder.mkdir()
    script = folder / "git"
    script.write_text(
        f'#!/bin/sh\nif [ "$1" = "{subcommand}" ]; then exec sleep 5; fi\nexec {real} "$@"\n', encoding="utf-8"
    )
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize("subcommand", ["rev-parse", "ls-files", "commit"])
def test_take_backup_when_git_timeout(
    git_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, subcommand: str
) -> None:
    """Git の時間切れでは、複製へ進まない（異常系）。"""
    # 準備
    _slow_git(tmp_path, monkeypatch, subcommand)
    set_waits(monkeypatch, {"workspace.backup": 0.5})
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"workspace\.backup\.timeout_sec"):
        backup.take_backup(git_workspace, TARGET_VERSION)
    assert list(git_workspace.parent.glob("*.before-*")) == []


def test_restore_backup_when_git_timeout(
    git_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """復元の時間切れでは、復元の方法を示す（異常系）。"""
    # 準備
    taken = backup.take_backup(git_workspace, TARGET_VERSION)
    _slow_git(tmp_path, monkeypatch, "checkout")
    set_waits(monkeypatch, {"workspace.backup": 0.5})
    # 実行・検証
    with pytest.raises(WriteFailedError, match=f"git checkout {taken.ref}"):
        backup.restore_backup(git_workspace, taken)


def test_git_when_timeout(git_workspace: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """上限までに終わらなければ、設定のキーを含む例外にする（異常系）。"""
    # 準備
    _slow_git(tmp_path, monkeypatch, "status")
    set_waits(monkeypatch, {"workspace.backup": 0.2})
    # 実行・検証
    with pytest.raises(TimeoutError, match=r"workspace\.backup\.timeout_sec"):
        backup._git(git_workspace, "status")


def test_git_when_timeout_releases_lock(git_workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """時間切れの後に、ロックのファイルを残さない（異常系）。"""
    # 準備（追加するときに 5 秒眠るフィルターを、1 つのファイルに適用する）
    repo = git_workspace.parent
    run_git(repo, "config", "filter.slow.clean", "sleep 5; cat")
    (git_workspace / ".gitattributes").write_text("slow.txt filter=slow\n", encoding="utf-8")
    (git_workspace / "slow.txt").write_text("x\n", encoding="utf-8")
    set_waits(monkeypatch, {"workspace.backup": 0.5})
    # 実行
    with pytest.raises(TimeoutError):
        backup._git(git_workspace, "add", "-A", "--", ".")
    lock_left = (repo / ".git" / "index.lock").exists()
    run_git(repo, "config", "filter.slow.clean", "cat")
    set_waits(monkeypatch, {"workspace.backup": 60.0})
    added = backup._git(git_workspace, "add", "-A", "--", ".")
    # 検証
    assert lock_left is False
    assert added is not None
    assert added.returncode == 0
