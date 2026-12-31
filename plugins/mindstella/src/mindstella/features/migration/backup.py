"""移し替える前のコピーの取り方と戻し方（git のコミットか、フォルダの複製）。"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.shared import wait_limits
from mindstella.shared.errors import WriteFailedError
from mindstella.shared.store import write_failed

if TYPE_CHECKING:
    from mindstella.shared.versions import Version

# git のコピーのコミットのメッセージ（`{version}` は移し替える先のバージョン）
BACKUP_COMMIT_MESSAGE = "mindstella: {version} へ移し替える前のコピー"

# 複製のコピーの範囲（移し替えの手順が書き換える直下の名前。.mindstella・docs・CLAUDE.md・CLAUDE.local.md と、v0.6.0 の手順が改名・移動・削除する直下のファイル・フォルダ）
# 直下の files/ を書き換える手順を追加する場合は、ここに files を加える
BACKUP_TARGETS = (
    ".mindstella",
    "docs",
    "CLAUDE.md",
    "CLAUDE.local.md",
    "mindmap.yaml",
    "config.yaml",
    "decisions.yaml",
    "tasks.yaml",
    "research.yaml",
    "docs.yaml",
    "terms.yaml",
    "notes.yaml",
    "logs.yaml",
    "changes.yaml",
    "comments.yaml",
    "drafts.yaml",
    "submissions.yaml",
    "mindstella-version.ini",
    ".mindstella-opened",
    "release",
    "preview.html",
    ".mindstella.lock",
)

# コピーを取った時点で無ければ、戻す際に削除する直下のファイル・フォルダ
# （v0.14.0 の手順 move_bodies_to_root が .mindstella/ から移す先と、move_workspace_rule_to_local が改名する先）
CREATED_BY_STEPS = ("docs", "files", "CLAUDE.local.md")

# 上限を過ぎた git に SIGTERM を送信してから、ロックのファイルを削除して終わるのを待つ秒数
TERMINATE_WAIT_SEC = 10.0

# git リポジトリの最上位フォルダごとの鍵（同じリポジトリの別のワークスペースの git 操作と .git/index.lock を取り合わない）
_REPOSITORY_LOCKS: dict[Path, threading.Lock] = {}

# _REPOSITORY_LOCKS を守る鍵
_REPOSITORY_LOCKS_GUARD = threading.Lock()

# 同じ名前のコピーがあるときに、複製のフォルダ名の末尾へ追加する日時の形式
_COPY_SUFFIX_FORMAT = "%Y%m%d%H%M%S"


@dataclass(frozen=True, slots=True, kw_only=True)
class Backup:
    """取ったコピー。`kind` は git のコミットか、フォルダの複製か。`ref` はコミットの ID か、複製したフォルダの絶対パス。"""

    kind: Literal["git", "copy"]
    ref: str
    # コピーを取った時点で無かった CREATED_BY_STEPS の名前（戻す際に削除する）
    absent: tuple[str, ...] = ()


def take_backup(root: Path, version: Version) -> Backup:
    """git の作業ツリーの中で ignore されたファイルが無ければワークスペースのパスだけをコミットし、そうでなければ隣のフォルダへ複製する。"""
    # 向き先の無いリンクも、あるものとして扱う
    absent = tuple(name for name in CREATED_BY_STEPS if not os.path.lexists(root / name))
    try:
        committed = _commit_workspace(root, version)
    except TimeoutError as error:
        # git が途中で止まった作業ツリーに、続けて書き込まない
        raise write_failed(root, error) from error
    if committed is not None:
        return Backup(kind="git", ref=committed, absent=absent)
    return Backup(kind="copy", ref=_copy_workspace(root, version), absent=absent)


def restore_backup(root: Path, backup: Backup) -> None:
    """ワークスペースをコピーの中身に戻す。戻せなければ OSError を、git が上限までに終わらなければ WriteFailedError を送出する。"""
    if backup.kind == "git":
        # コミットの中身に戻し、コミットに無いファイルを削除する（同じリポジトリの git 操作と直列にする）
        try:
            with _repository_lock(Path(_run_git(root, "rev-parse", "--show-toplevel").strip()).resolve()):
                _run_git(root, "checkout", backup.ref, "--", ".")
                _run_git(root, "clean", "-fdq", "--", ".")
        except TimeoutError as error:
            msg = (
                f"復元が完了していません: {root}（{error}）。"
                f"コピーのコミットは {backup.ref} で、{root} で git checkout {backup.ref} -- . を実行すると復元できます"
            )
            raise WriteFailedError(msg) from error
        # ignore の対象は git clean が削除しないため、手順が作ったものを削除する
        _remove_children(root, backup.absent)
        return
    # 複製の範囲と、手順が作った直下のファイル・フォルダのみを削除してから、複製の中身を書き戻す
    _remove_children(root, (*BACKUP_TARGETS, *backup.absent))
    shutil.copytree(backup.ref, root, dirs_exist_ok=True, symlinks=True)


def _remove_children(root: Path, names: tuple[str, ...]) -> None:
    """直下のファイル・フォルダ・リンクを削除する（無い名前は飛ばし、リンクの向き先には触れない）。"""
    for name in names:
        child = root / name
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        elif os.path.lexists(child):
            child.unlink()


def _commit_workspace(root: Path, version: Version) -> str | None:
    """ワークスペースのパスだけをコミットし、そのコミットの ID を返却する。コミットできない条件のときは None。"""
    # git の作業ツリーの外（git が無い場合も含む）
    toplevel = _git(root, "rev-parse", "--show-toplevel")
    if toplevel is None or toplevel.returncode != 0:
        return None
    # 同じリポジトリの別のワークスペースの git 操作と直列にする
    with _repository_lock(Path(toplevel.stdout.strip()).resolve()):
        return _commit_inside(root, version)


def _commit_inside(root: Path, version: Version) -> str | None:
    """リポジトリの鍵を取った中で、ワークスペースのパスだけをコミットする。コミットできない条件のときは None。"""
    # ignore されたファイルがあると、コミットではコピーできない
    ignored = _git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "--", ".")
    if ignored is None or ignored.returncode != 0 or ignored.stdout.strip():
        return None
    staged = _git(root, "add", "-A", "--", ".")
    if staged is None or staged.returncode != 0:
        return None
    # 変更が無ければ、コミットを増やさず今の HEAD をコピーにする
    unchanged = _git(root, "diff", "--cached", "--quiet", "--", ".")
    if unchanged is not None and unchanged.returncode == 0:
        head = _git(root, "rev-parse", "--verify", "HEAD")
        return head.stdout.strip() if head is not None and head.returncode == 0 else None
    message = BACKUP_COMMIT_MESSAGE.format(version=version)
    commit = _git(root, "commit", "-q", "-m", message, "--", ".")
    # コミットできなかった（作者の名前が無い等）: ステージを戻して複製に回す
    if commit is None or commit.returncode != 0:
        _git(root, "reset", "-q", "--", ".")
        return None
    return _run_git(root, "rev-parse", "HEAD").strip()


def _copy_workspace(root: Path, version: Version) -> str:
    """ワークスペースの隣のフォルダへ複製し、その絶対パスを返却する。同じ名前があれば末尾に日時を追加する。"""
    destination = root.parent / f"{root.name}.before-{version}"
    # 同じ名前のコピーがある
    if destination.exists():
        stamp = datetime.now(UTC).strftime(_COPY_SUFFIX_FORMAT)
        destination = root.parent / f"{root.name}.before-{version}-{stamp}"
    try:
        destination.mkdir()
        # 手順が書き換える範囲のみを複製する（直下の files/ と記録でないファイル・フォルダは複製しない）
        for name in BACKUP_TARGETS:
            source = root / name
            # フォルダを指すリンクも、向き先を複製せずにリンクのまま複製する
            if source.is_dir() and not source.is_symlink():
                shutil.copytree(source, destination / name, symlinks=True)
            elif os.path.lexists(source):
                shutil.copy2(source, destination / name, follow_symlinks=False)
    except OSError as error:
        # 作りかけの複製は残さない
        shutil.rmtree(destination, ignore_errors=True)
        raise write_failed(destination, error) from error
    return str(destination.absolute())


def _repository_lock(toplevel: Path) -> threading.Lock:
    """git リポジトリの最上位フォルダごとに 1 つの鍵を返却する（初めて参照した際に作る）。"""
    with _REPOSITORY_LOCKS_GUARD:
        lock = _REPOSITORY_LOCKS.get(toplevel)
        if lock is None:
            lock = threading.Lock()
            _REPOSITORY_LOCKS[toplevel] = lock
        return lock


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """root で git を呼び、終了コードが 0 以外でも結果を返却する。git が無ければ None、上限までに終わらなければ TimeoutError。"""
    try:
        process = subprocess.Popen(
            ["git", *args],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
    except OSError:
        return None
    with process:
        try:
            stdout, stderr = process.communicate(timeout=wait_limits.sec("workspace.backup"))
        except subprocess.TimeoutExpired as error:
            _terminate(process)
            msg = f"git {args[0]} が終わりません。時間切れ: {wait_limits.describe('workspace.backup')}"
            raise TimeoutError(msg) from error
        except BaseException:
            process.kill()
            raise
    return subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)


def _terminate(process: subprocess.Popen[str]) -> None:
    """SIGTERM で終わらせ、ロックのファイルを削除して終わるのを待つ。終わらなければ SIGKILL を送信する。"""
    process.terminate()
    try:
        process.wait(timeout=TERMINATE_WAIT_SEC)
    except subprocess.TimeoutExpired:
        process.kill()


def _run_git(root: Path, *args: str) -> str:
    """root で git を呼び、標準出力を返却する。失敗したら OSError を送出する。"""
    result = _git(root, *args)
    if result is None:
        msg = "git を起動できません"
        raise OSError(msg)
    # 終了コードが 0 以外
    if result.returncode != 0:
        msg = f"git {args[0]} が失敗しました: {result.stderr.strip()}"
        raise OSError(msg)
    return result.stdout
