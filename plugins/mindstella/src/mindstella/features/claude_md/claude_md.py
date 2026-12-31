"""MindStella のセッションに適用されている CLAUDE.md を検索し、一覧・本文・編集の可否と、書き換えの検知の値を返却する。"""

from __future__ import annotations

import dataclasses
import hashlib
import logging
import os
import stat
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from mindstella.features.claude_md.claude_md_imports import import_paths
from mindstella.shared.state import SESSION_FILE, read_session, workspace_dir
from mindstella.shared.workspace_rule import (
    CLAUDE_MD_TARGET_PREFIX,
    LOCAL_RULE_FILE,
    LOCAL_RULE_TARGET,
    WORKSPACE_RULE_FILE,
    WORKSPACE_RULE_TARGET,
    is_workspace_rule_link,
)

logger = logging.getLogger("mindstella.claude_md")

# 組織の設定の CLAUDE.md の場所
MANAGED_FILE = Path("/etc/claude-code/CLAUDE.md")

# 最も上のフォルダからワークスペースまでの各フォルダで確認する、フォルダからの相対パス（Claude Code が読み込む順）
CLAUDE_MD_NAMES = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md")

# 取り込みを連続してたどる回数（Claude Code と同じ値）
MAX_IMPORT_DEPTH = 4

type _Scope = Literal["managed", "user", "ancestor", "workspace"]
type _Status = Literal["ok", "missing", "unreadable"]
type _Reason = Literal["broken_link", "permission", "not_utf8", "not_file"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ClaudeMdFile:
    """適用されている CLAUDE.md の 1 件。"""

    # 直下の CLAUDE.local.md は `local`、直下の CLAUDE.md は `workspace`、ほかは `real` の SHA-256 の先頭 12 桁
    id: str
    # コメントと編集の向け先
    target: str
    # 適用範囲（取り込んだファイルは、取り込み元の値）
    scope: _Scope
    # 見つけた場所の絶対パス（リンクを解決しない）
    path: str
    # `path` がリンクの場合の実体の絶対パス。リンクでなければ None
    real_path: str | None
    # 取り込み元の `id`。取り込みでなければ None
    imported_by: str | None
    status: _Status
    # `unreadable` の理由
    reason: _Reason | None
    # 画面から編集できるか
    writable: bool
    # 実体がワークスペースのフォルダの外部にあるか
    outside_workspace: bool
    # 実体が Git で管理されているか（`with_git_tracked` が決める）
    git_tracked: bool = False
    # 直下の CLAUDE.md が、ワークスペースルールの原本を指すリンクか
    shared_original: bool
    # リンクを全て解決した実体の絶対パス（応答に含めない）
    real: Path
    # 検索時に参照した本文。`ok` 以外は None（応答と記録に含めない）
    text: str | None = field(repr=False)


# 適用されている CLAUDE.md を検索する関数（受けた側が、検索が必要な場合のみ呼ぶ）
type FindClaudeMd = Callable[[], Sequence[ClaudeMdFile]]

# 応答に含めない項目
_INTERNAL_FIELDS = frozenset({"real", "text"})


@dataclass(frozen=True, slots=True, kw_only=True)
class ClaudeMdScan:
    """1 回の検索の結果。"""

    # 読み込みの順の一覧
    files: tuple[ClaudeMdFile, ...]
    # 確認した全ての場所（ファイルが無い場所と、取り込みの候補を含む）→ 本文を参照する前に取得したマーカー
    marks: Mapping[str, str]


@dataclass(frozen=True, slots=True, kw_only=True)
class _Found:
    """1 つの場所を確認した結果。"""

    real: Path
    reason: _Reason | None
    text: str | None


class _Scanner:
    """1 回の検索の途中の状態（見つけた一覧・確認した場所・見つけ終えた実体）を持つ。"""

    def __init__(self, root: Path) -> None:
        """直下の 2 つの実体を先に求め、ほかの場所で同じ実体を見つけた場合に除外できるようにする。"""
        self.root: Path = root
        self.home: Path = Path.home()
        self.files: list[ClaudeMdFile] = []
        self.marks: dict[str, str] = {}
        self.direct: dict[Path, str] = {
            root / WORKSPACE_RULE_FILE: WORKSPACE_RULE_TARGET,
            root / LOCAL_RULE_FILE: LOCAL_RULE_TARGET,
        }
        self.seen: set[Path] = {_real_of(path) for path in self.direct}

    def add_location(self, path: Path, scope: _Scope) -> None:
        """決まった場所を確認し、ファイルがあれば取り込みと一緒に一覧へ加える。直下の 2 つは無くても加える。"""
        found = _inspect(path, self.marks)
        direct = self.direct.get(path)
        if direct is None and (found is None or found.real in self.seen):
            return
        file = self._file_of(path, found, scope=scope, target=direct)
        self._add(file, depth=0)

    def _add(self, file: ClaudeMdFile, *, depth: int) -> None:
        """一覧へ 1 件加え、その取り込みを取り込み元の直後に、記載の順で加える。"""
        self.files.append(file)
        self.seen.add(file.real)
        if file.text is None or depth >= MAX_IMPORT_DEPTH:
            return
        for written in import_paths(file.text, folder=file.real.parent, home=self.home):
            imported = self._find_import(written)
            if imported is None:
                continue
            path, found = imported
            # 同じ実体は 1 件にする（循環した取り込みもここで終わる）
            if found.real in self.seen:
                continue
            self._add(self._file_of(path, found, scope=file.scope, imported_by=file.id), depth=depth + 1)

    def _find_import(self, written: Path) -> tuple[Path, _Found] | None:
        """取り込みの記載が指すファイルを確認する。無いもの・通常のファイルでないもの・UTF-8 でないものは None。"""
        text = str(written)
        # ファイルのパスにできない文字を含む記載
        if "\0" in text:
            return None
        # 末尾の `.` は、文の終わりの可能性があるため、除いたパスも確認する
        candidates = [text, text[:-1]] if text.endswith(".") else [text]
        for candidate in candidates:
            path = _normalized(candidate)
            found = _inspect(path, self.marks)
            if found is not None:
                return None if found.reason in ("not_file", "not_utf8") else (path, found)
        return None

    def _file_of(
        self, path: Path, found: _Found | None, *, scope: _Scope, target: str | None = None, imported_by: str | None = None
    ) -> ClaudeMdFile:
        """確認した結果から一覧の 1 件を作る。"""
        real = _real_of(path) if found is None else found.real
        reason = None if found is None else found.reason
        status: _Status = "missing" if found is None else "ok" if reason is None else "unreadable"
        return ClaudeMdFile(
            id=_DIRECT_IDS.get(target or "") or hashlib.sha256(os.fsencode(real)).hexdigest()[:_ID_LENGTH],
            target=target or f"{CLAUDE_MD_TARGET_PREFIX}{real}",
            scope=scope,
            path=str(path),
            # 検索の権限が無いフォルダの中でも送出しない `os.path.islink` で判定する（`Path.is_symlink` は Python 3.12 で送出する）
            real_path=str(real) if os.path.islink(path) else None,
            imported_by=imported_by,
            status=status,
            reason=reason,
            writable=_is_writable(real, status=status, target=target),
            outside_workspace=not real.is_relative_to(self.root),
            shared_original=target == WORKSPACE_RULE_TARGET and is_workspace_rule_link(path),
            real=real,
            text=None if found is None else found.text,
        )


# 直下の 2 つの向け先 → `id`
_DIRECT_IDS = {LOCAL_RULE_TARGET: "local", WORKSPACE_RULE_TARGET: "workspace"}

# ほかのファイルの `id` の桁数
_ID_LENGTH = 12


def scan_claude_md(root: Path, config_dir: Path) -> ClaudeMdScan:
    """Claude Code と同じ規則で CLAUDE.md を検索し、一覧と、確認した場所のマーカーを返却する。ファイルを変更しない。"""
    scanner = _Scanner(root)
    scanner.add_location(MANAGED_FILE, "managed")
    scanner.add_location(config_dir / "CLAUDE.md", "user")
    # `/` を除く、最も上のフォルダからワークスペースまで
    folders = [folder for folder in reversed([root, *root.parents]) if folder != folder.parent]
    for folder in folders:
        for name in CLAUDE_MD_NAMES:
            scanner.add_location(folder / name, "workspace" if folder == root else "ancestor")
    return ClaudeMdScan(files=tuple(scanner.files), marks=scanner.marks)


def _inspect(path: Path, marks: dict[str, str]) -> _Found | None:
    """場所のマーカーを取得してから、実体・理由・本文を求める。ファイルもリンクも無ければ None。"""
    # 検索の途中の書き換えを次の確認で検出するため、本文を参照する前に取得する
    marks[str(path)] = _mark_of(path)
    real = _real_of(path)
    try:
        path.lstat()
    except PermissionError:
        # 上のフォルダを検索する権限が無い
        return _Found(real=real, reason="permission", text=None)
    except OSError:
        # 無い・途中がフォルダでない・名前が長過ぎる
        return None
    try:
        mode = path.stat().st_mode
    except PermissionError:
        return _Found(real=real, reason="permission", text=None)
    except OSError:
        # リンクの向け先が無いか、リンクが循環している
        return _Found(real=real, reason="broken_link", text=None)
    # 通常のファイルでない: 開かない（FIFO を開くと停止するため）
    if not stat.S_ISREG(mode):
        return _Found(real=real, reason="not_file", text=None)
    try:
        return _Found(real=real, reason=None, text=path.read_bytes().decode("utf-8"))
    except UnicodeDecodeError:
        return _Found(real=real, reason="not_utf8", text=None)
    except OSError:
        return _Found(real=real, reason="permission", text=None)


def _mark_of(path: Path) -> str:
    """場所の実体のパス・更新日時・大きさ・権限をつないだマーカーを返却する。参照できなければ、実体のパスと `-`。"""
    real = _real_of(path)
    try:
        current = path.stat()
    except OSError:
        return f"{real}:-"
    return f"{real}:{current.st_mtime_ns}:{current.st_size}:{current.st_mode}"


def _real_of(path: Path) -> Path:
    """リンクを全て解決した絶対パスを返却する（無いファイルと循環したリンクでも送出しない）。"""
    return Path(os.path.realpath(path))


def _normalized(path: str) -> Path:
    """`..` を除いたパスを返却する。途中のリンクのために別の実体を指すことになる場合は、元のパスのまま返却する。"""
    normalized = os.path.normpath(path)
    return Path(normalized if os.path.realpath(normalized) == os.path.realpath(path) else path)


def _is_writable(real: Path, *, status: _Status, target: str | None) -> bool:
    """画面から編集できるか（一時ファイルから差し替えるため、実体のフォルダにも書き込む権限が必要）を返却する。"""
    if not os.access(real.parent, os.W_OK):
        return False
    # 無いファイルは、直下の CLAUDE.local.md のみ作成できる
    if status == "missing":
        return target == LOCAL_RULE_TARGET
    return status == "ok" and os.access(real, os.W_OK)


def config_dir_of(state_root: Path | None, workspace_id: str) -> Path:
    """セッションが使用する Claude Code の設定のフォルダを返却する。記録か値が無ければ `~/.claude`。"""
    session = None if state_root is None else read_session(state_root, workspace_id)
    if session is None or session.claude_config_dir is None:
        return Path.home() / ".claude"
    return Path(session.claude_config_dir)


def claude_md_finder(*, root: Path, state_root: Path | None, workspace_id: str) -> FindClaudeMd:
    """適用されている CLAUDE.md を検索する関数を作る。作る時点では検索しない。"""
    return lambda: scan_claude_md(root, config_dir_of(state_root, workspace_id)).files


class ClaudeMdWatch:
    """前回の検索で確認した場所のマーカーを保持し、適用されている CLAUDE.md の書き換えを検知する。"""

    def __init__(self, root: Path, state_root: Path | None, workspace_id: str) -> None:
        """検索の対象を受け取る。検索はしない。"""
        self._root: Path = root
        self._state_root: Path | None = state_root
        self._workspace_id: str = workspace_id
        self._scan: ClaudeMdScan | None = None
        # 前回の検索に使用した設定のフォルダ
        self._scanned_dir: Path | None = None
        # 最後に参照できた設定のフォルダと、参照した時点の `session.json` のマーカー
        self._config_dir: Path = Path.home() / ".claude"
        self._session_mark: str | None = None

    def signature(self) -> str:
        """適用されている CLAUDE.md のどれかが変わると変わる文字列を返却する。変わらない間は検索し直さない。"""
        config_dir = self._current_config_dir()
        scan = self._scan
        if (
            scan is None
            or config_dir != self._scanned_dir
            or any(_mark_of(Path(path)) != mark for path, mark in scan.marks.items())
        ):
            scan = scan_claude_md(self._root, config_dir)
            self._scan, self._scanned_dir = scan, config_dir
        return "|".join([str(config_dir), *(f"{path}:{mark}" for path, mark in scan.marks.items())])

    def _current_config_dir(self) -> Path:
        """設定のフォルダを返却する。`session.json` が変わった場合のみ参照し直し、参照できなければ前回の値のままにする。"""
        if self._state_root is None:
            return self._config_dir
        mark = _mark_of(workspace_dir(self._state_root, self._workspace_id) / SESSION_FILE)
        if mark == self._session_mark:
            return self._config_dir
        self._session_mark = mark
        try:
            self._config_dir = config_dir_of(self._state_root, self._workspace_id)
        except (KeyError, OSError, TypeError, ValueError) as error:
            # 記録が壊れているか、参照できない: 送出すると接続中の書き換えの通知が全て止まるため、記録して続ける
            logger.warning(
                "mindstella.claude_md.session_unreadable workspace=%s reason=%r",
                self._workspace_id,
                error,
                extra={"workspace": self._workspace_id, "reason": repr(error)},
            )
        return self._config_dir


def with_git_tracked(
    files: Sequence[ClaudeMdFile],
    *,
    timeout: float,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[ClaudeMdFile, ...]:
    """一覧の `ok` のファイルに、実体が Git で管理されているかを付けて返却する。判定できなければ偽にする。"""
    names: dict[Path, list[str]] = {}
    for file in files:
        if file.status == "ok":
            names.setdefault(file.real.parent, []).append(file.real.name)
    deadline = clock() + timeout
    tracked: set[Path] = set()
    for folder, group in names.items():
        remaining = deadline - clock()
        # 全体の上限を超えた: 残りのフォルダは呼ばない
        if remaining <= 0:
            _warn_git_failed(folder, f"時間切れ: {timeout:g} 秒（設定のキー: claude_md.git.timeout_sec）")
            continue
        tracked.update(folder / name for name in _tracked_names(folder, group, timeout=remaining, run=run))
    return tuple(dataclasses.replace(file, git_tracked=file.real in tracked) for file in files)


def _tracked_names(
    folder: Path, names: list[str], *, timeout: float, run: Callable[..., subprocess.CompletedProcess[bytes]]
) -> list[str]:
    """フォルダのファイルのうち、Git が追跡しているファイルの名前を返却する。"""
    # ほかのリポジトリを指す環境変数を引き継がず、標準エラーの文を英語に固定する
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {"LC_ALL": "C"}
    command = ["git", "--literal-pathspecs", "-C", str(folder), "ls-files", "-z", "--", *dict.fromkeys(names)]
    try:
        completed = run(command, capture_output=True, check=False, timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as error:
        # 時間切れの文は待った秒数を含むため、上限を変えるキーのみを添える
        guide = "（設定のキー: claude_md.git.timeout_sec）" if isinstance(error, subprocess.TimeoutExpired) else ""
        _warn_git_failed(folder, f"{error}{guide}")
        return []
    if completed.returncode != 0:
        reason = completed.stderr.decode("utf-8", "replace").strip()
        # Git のリポジトリの外部は、失敗ではない
        if not reason.startswith("fatal: not a git repository"):
            _warn_git_failed(folder, reason)
        return []
    return [os.fsdecode(name) for name in completed.stdout.split(b"\0") if name]


def _warn_git_failed(folder: Path, reason: str) -> None:
    """Git の管理を判定できなかったことを記録する。"""
    logger.warning(
        "mindstella.claude_md.git_failed folder=%s reason=%s",
        folder,
        reason,
        extra={"folder": str(folder), "reason": reason},
    )


def find_target(files: Sequence[ClaudeMdFile], target: str) -> ClaudeMdFile | None:
    """一覧から向け先が一致する 1 件を返却する。無ければ None。"""
    return next((file for file in files if file.target == target), None)


def claude_md_record(file: ClaudeMdFile) -> dict[str, object]:
    """応答の 1 件（内部でのみ使用する実体のパスと本文を除いた値）を返却する。"""
    return {
        item.name: getattr(file, item.name) for item in dataclasses.fields(file) if item.name not in _INTERNAL_FIELDS
    }


def target_file_of(files: Sequence[ClaudeMdFile], target: str) -> dict[str, object]:
    """CLAUDE.md へのスレッドの向け先から、修正するファイルのパスと状態を返却する。"""
    file = find_target(files, target)
    # 適用されていない: 向け先が持つパスを返却する
    if file is None:
        path = target.removeprefix(CLAUDE_MD_TARGET_PREFIX)
        return {"path": path, "real_path": path, "status": "not_applied", "git_tracked": False}
    return {
        "path": file.path,
        "real_path": file.real_path or file.path,
        "status": file.status,
        "git_tracked": file.git_tracked,
    }
