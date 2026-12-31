"""claude_md.py（適用されている CLAUDE.md の検索・Git の管理の判定・書き換えの検知）の単体テスト。"""

from __future__ import annotations

import hashlib
import logging
import os
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mindstella.features.claude_md import claude_md

from claude_md_helpers import claude_md_file
from mindstella.shared import state

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# ワークスペースルールの原本の、mindstella のリポジトリの作業ツリーからのパス
SOURCE = "plugins/mindstella/content/workspace-rules.md"

WORKSPACE_ID = "ws-1"


def _write(path: Path, text: str = "本文\n") -> Path:
    """フォルダを作り、ファイルへ書き込んで、そのパスを返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def managed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """組織の設定の CLAUDE.md の場所を、テストごとの一時フォルダに向ける。"""
    path = tmp_path / "etc" / "CLAUDE.md"
    monkeypatch.setattr(claude_md, "MANAGED_FILE", path)
    return path


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    """Claude Code の設定のフォルダ。"""
    path = tmp_path / "claude"
    path.mkdir()
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """上のフォルダを持つ、空のワークスペースのフォルダ。"""
    path = tmp_path / "up" / "ws"
    path.mkdir(parents=True)
    return path


@pytest.fixture
def restore_modes(tmp_path: Path) -> Iterator[None]:
    """権限を外したフォルダを、テストの後に削除できる権限へ戻す。"""
    yield
    for folder in (tmp_path / "up", tmp_path / "up" / ".claude", tmp_path / "up" / "ws", tmp_path / "up" / "ws" / ".claude"):
        if folder.is_dir():
            folder.chmod(0o755)


def _ids(files: tuple[claude_md.ClaudeMdFile, ...]) -> list[str]:
    """一覧の id の並び。"""
    return [file.id for file in files]


def _by_path(scan: claude_md.ClaudeMdScan, path: Path) -> claude_md.ClaudeMdFile:
    """見つけた場所が一致する 1 件を返却する。"""
    return next(file for file in scan.files if file.path == str(path))


def test_scan_claude_md(tmp_path: Path, managed: Path, config_dir: Path, root: Path) -> None:
    """読み込みの順に、適用範囲を付けて返却する（正常系）。"""
    # 準備
    paths = [
        _write(managed),
        _write(config_dir / "CLAUDE.md"),
        _write(tmp_path / "CLAUDE.md"),
        _write(tmp_path / "up" / "CLAUDE.md"),
        _write(root / "CLAUDE.md"),
        _write(root / ".claude" / "CLAUDE.md"),
        _write(root / "CLAUDE.local.md"),
    ]
    # 実行
    result = claude_md.scan_claude_md(root, config_dir)
    # 検証
    assert [file.path for file in result.files] == [str(path) for path in paths]
    assert [file.scope for file in result.files] == [
        "managed",
        "user",
        "ancestor",
        "ancestor",
        "workspace",
        "workspace",
        "workspace",
    ]
    assert _ids(result.files) == [
        *(hashlib.sha256(str(path).encode()).hexdigest()[:12] for path in paths[:4]),
        "workspace",
        hashlib.sha256(str(paths[5]).encode()).hexdigest()[:12],
        "local",
    ]
    assert [file.target for file in result.files][3:] == [
        f"claude-md:{paths[3]}",
        "workspace-rule",
        f"claude-md:{paths[5]}",
        "local-rule",
    ]


def test_scan_claude_md_when_direct_missing(managed: Path, config_dir: Path, root: Path) -> None:
    """直下の 2 つは無くても返却する（正常系）。"""
    # 実行
    result = claude_md.scan_claude_md(root, config_dir)
    # 検証
    assert [(file.id, file.status, file.text) for file in result.files] == [
        ("workspace", "missing", None),
        ("local", "missing", None),
    ]
    assert list(root.iterdir()) == []
    assert {
        str(managed),
        str(config_dir / "CLAUDE.md"),
        str(root.parent / "CLAUDE.md"),
        str(root.parent / ".claude" / "CLAUDE.md"),
        str(root.parent / "CLAUDE.local.md"),
        str(root / "CLAUDE.md"),
        str(root / ".claude" / "CLAUDE.md"),
        str(root / "CLAUDE.local.md"),
    } <= set(result.marks)


def _broken_link(path: Path) -> None:
    """向け先の無いリンクにする。"""
    path.symlink_to(path.parent / "none.md")


def _loop_link(path: Path) -> None:
    """自身を指す、循環したリンクにする。"""
    path.symlink_to(path)


def _no_read(path: Path) -> None:
    """参照の権限が無いファイルにする。"""
    _write(path).chmod(0)


def _not_utf8(path: Path) -> None:
    """UTF-8 でないファイルにする。"""
    path.write_bytes(b"\xff\xfe\x00broken")


def _folder(path: Path) -> None:
    """フォルダにする。"""
    path.mkdir()


def _fifo(path: Path) -> None:
    """FIFO にする。"""
    os.mkfifo(path)


def _no_search(path: Path) -> None:
    """検索の権限が無いフォルダの中のファイルにする。"""
    _write(path)
    path.parent.chmod(0o600)


@pytest.mark.usefixtures("managed", "restore_modes")
@pytest.mark.parametrize(
    ("name", "prepare", "reason"),
    [
        pytest.param("CLAUDE.md", _broken_link, "broken_link", id="broken_link"),
        pytest.param("CLAUDE.md", _loop_link, "broken_link", id="loop_link"),
        pytest.param("CLAUDE.md", _no_read, "permission", id="no_read"),
        pytest.param(".claude/CLAUDE.md", _no_search, "permission", id="no_search"),
        pytest.param("CLAUDE.md", _not_utf8, "not_utf8", id="not_utf8"),
        pytest.param("CLAUDE.md", _folder, "not_file", id="folder"),
        pytest.param("CLAUDE.md", _fifo, "not_file", id="fifo"),
    ],
)
def test_scan_claude_md_when_unreadable(
    config_dir: Path, root: Path, name: str, prepare: Callable[[Path], None], reason: str
) -> None:
    """参照できない理由を区別する（異常系）。"""
    # 準備
    path = root.parent / name
    prepare(path)
    # 実行
    file = _by_path(claude_md.scan_claude_md(root, config_dir), path)
    # 検証
    assert (file.status, file.reason, file.text) == ("unreadable", reason, None)


@pytest.mark.usefixtures("managed")
def test_scan_claude_md_when_imports(config_dir: Path, root: Path) -> None:
    """取り込みを取り込み元の直後に加える（正常系）。"""
    # 準備
    up = root.parent
    _write(up / "CLAUDE.md", "@a.md\n@b.md\n")
    _write(up / "a.md", "@c.md\n")
    _write(up / "b.md")
    _write(up / "c.md")
    # 実行
    files = claude_md.scan_claude_md(root, config_dir).files[:4]
    # 検証
    assert [Path(file.path).name for file in files] == ["CLAUDE.md", "a.md", "c.md", "b.md"]
    assert [file.imported_by for file in files] == [None, files[0].id, files[1].id, files[0].id]
    assert [file.scope for file in files] == ["ancestor"] * 4


@pytest.mark.usefixtures("managed")
def test_scan_claude_md_when_import_depth(config_dir: Path, root: Path) -> None:
    """取り込みは深さの上限まで確認する（正常系）。"""
    # 準備
    _write(root / "CLAUDE.md", "@1.md")
    _write(root / "1.md", "@2.md")
    _write(root / "2.md", "@3.md")
    _write(root / "3.md", "@4.md")
    _write(root / "4.md", "@5.md")
    _write(root / "5.md")
    # 実行
    result = claude_md.scan_claude_md(root, config_dir)
    # 検証
    assert [Path(file.path).name for file in result.files] == [
        "CLAUDE.md",
        "1.md",
        "2.md",
        "3.md",
        "4.md",
        "CLAUDE.local.md",
    ]


def _none(_path: Path) -> None:
    """何も配置しない。"""


def _plain(path: Path) -> None:
    """通常のファイルを配置する。"""
    _write(path)


def _no_search_folder(path: Path) -> None:
    """検索の権限が無い、隣のフォルダの中のファイルにする。"""
    _no_search(path.parent / "secret" / path.name)


@pytest.mark.usefixtures("managed", "restore_modes")
@pytest.mark.parametrize(
    ("imported", "prepare", "expected"),
    [
        pytest.param("a.md", _none, [], id="missing"),
        pytest.param("a.md", _folder, [], id="folder"),
        pytest.param("a.md", _not_utf8, [], id="not_utf8"),
        pytest.param("a.md", _broken_link, [("a.md", "broken_link")], id="broken_link"),
        pytest.param("a.md", _no_read, [("a.md", "permission")], id="no_read"),
        pytest.param("secret/a.md", _no_search_folder, [("a.md", "permission")], id="no_search"),
        pytest.param("a.md.", _plain, [("a.md", None)], id="trailing_dot"),
    ],
)
def test_scan_claude_md_when_import_skipped(
    config_dir: Path, root: Path, imported: str, prepare: Callable[[Path], None], expected: list[tuple[str, str | None]]
) -> None:
    """無い取り込みは含めず、権限の無いものは含める（正常系）。"""
    # 準備
    _write(root / "CLAUDE.md", f"@{imported}\n")
    prepare(root / "a.md")
    # 実行
    result = claude_md.scan_claude_md(root, config_dir)
    # 検証
    assert [(Path(file.path).name, file.reason) for file in result.files if file.imported_by] == expected
    assert str(root / imported) in result.marks


def _import_each_other(root: Path) -> None:
    """互いに取り込む 2 つのファイルを、直下の CLAUDE.md から取り込む。"""
    _write(root / "CLAUDE.md", "@a.md\n")
    _write(root / "a.md", "@b.md\n")
    _write(root / "b.md", "@a.md\n")


def _link_from_ancestor(root: Path) -> None:
    """上のフォルダの CLAUDE.md を、直下の CLAUDE.md へのリンクにする。"""
    (root.parent / "CLAUDE.md").symlink_to(_write(root / "CLAUDE.md"))


def _same_link(root: Path) -> None:
    """直下の 2 つを、同じファイルへのリンクにする。"""
    shared = _write(root.parent / "shared.md")
    (root / "CLAUDE.md").symlink_to(shared)
    (root / "CLAUDE.local.md").symlink_to(shared)


@pytest.mark.usefixtures("managed")
@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        pytest.param(_import_each_other, ["CLAUDE.md", "a.md", "b.md", "CLAUDE.local.md"], id="each_other"),
        pytest.param(_link_from_ancestor, ["CLAUDE.md", "CLAUDE.local.md"], id="ancestor_link"),
        pytest.param(_same_link, ["CLAUDE.md", "CLAUDE.local.md"], id="same_link"),
    ],
)
def test_scan_claude_md_when_same_file(
    config_dir: Path, root: Path, prepare: Callable[[Path], None], expected: list[str]
) -> None:
    """同じ実体は 1 件にし、直下の 2 つを優先する（正常系）。"""
    # 準備
    prepare(root)
    # 実行
    result = claude_md.scan_claude_md(root, config_dir)
    # 検証
    assert [Path(file.path).name for file in result.files] == expected
    assert (_by_path(result, root / "CLAUDE.md").id, _by_path(result, root / "CLAUDE.local.md").id) == (
        "workspace",
        "local",
    )


def _read_only_file(path: Path) -> None:
    """書き込む権限が無いファイルにする。"""
    _write(path).chmod(0o444)


def _read_only_folder(path: Path) -> None:
    """書き込む権限が無いフォルダの中のファイルにする。"""
    _write(path)
    path.parent.chmod(0o555)


@pytest.mark.usefixtures("managed", "restore_modes")
@pytest.mark.parametrize(
    ("name", "prepare", "writable"),
    [
        pytest.param("CLAUDE.md", _plain, True, id="file"),
        pytest.param("CLAUDE.md", _read_only_file, False, id="read_only_file"),
        pytest.param("CLAUDE.md", _read_only_folder, False, id="read_only_folder"),
        pytest.param("CLAUDE.local.md", _none, True, id="local_missing"),
        pytest.param("CLAUDE.md", _none, False, id="workspace_missing"),
        pytest.param("CLAUDE.md", _not_utf8, False, id="unreadable"),
    ],
)
def test_scan_claude_md_when_writable(
    config_dir: Path, root: Path, name: str, prepare: Callable[[Path], None], *, writable: bool
) -> None:
    """編集できるかを、実体とそのフォルダの権限で決める（正常系）。"""
    # 準備
    prepare(root / name)
    # 実行
    file = _by_path(claude_md.scan_claude_md(root, config_dir), root / name)
    # 検証
    assert file.writable is writable


@pytest.mark.usefixtures("managed")
@pytest.mark.parametrize(
    ("link", "shared_original", "outside"),
    [
        pytest.param(SOURCE, True, True, id="original"),
        pytest.param("other.md", False, True, id="other"),
        pytest.param(None, False, False, id="file"),
    ],
)
def test_scan_claude_md_when_linked(
    tmp_path: Path, config_dir: Path, root: Path, link: str | None, *, shared_original: bool, outside: bool
) -> None:
    """リンクの実体と原本を区別する（正常系）。"""
    # 準備
    path = root / "CLAUDE.md"
    linked = None if link is None else _write(tmp_path / "ms" / link)
    if linked is None:
        _write(path)
    else:
        path.symlink_to(linked)
    # 実行
    file = _by_path(claude_md.scan_claude_md(root, config_dir), path)
    # 検証
    assert (file.shared_original, file.outside_workspace) == (shared_original, outside)
    assert file.real_path == (None if linked is None else str(linked))


def _record_session(state_root: Path, config: str | None) -> None:
    """ワークスペースの session.json に、設定のフォルダを記録する。"""
    session = state.SessionState(
        session="mindstella-ws-1", status="running", started_at="2026-12-28T00:00:00+00:00", claude_config_dir=config
    )
    state.update_session(state_root, WORKSPACE_ID, lambda _current: session)


@pytest.mark.parametrize(
    ("recorded", "config", "expected"),
    [
        pytest.param(True, "/c/claude", "/c/claude", id="recorded"),
        pytest.param(True, None, "{home}/.claude", id="no_value"),
        pytest.param(False, None, "{home}/.claude", id="no_record"),
    ],
)
def test_config_dir_of(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str | None, expected: str, *, recorded: bool
) -> None:
    """記録の値を使用し、無ければ既定にする（正常系）。"""
    # 準備
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    state_root = tmp_path / "state"
    if recorded:
        _record_session(state_root, config)
    # 実行
    result = claude_md.config_dir_of(state_root, WORKSPACE_ID)
    # 検証
    assert str(result) == expected.format(home=tmp_path / "home")


def _change_nothing(_base: Path) -> None:
    """変更しない。"""


def _rewrite_ancestor(base: Path) -> None:
    """上のフォルダの CLAUDE.md を書き換える。"""
    _write(base / "up" / "CLAUDE.md", "@new.md\n書き換えた本文\n")


def _add_local(base: Path) -> None:
    """無かった CLAUDE.local.md を作る。"""
    _write(base / "up" / "ws" / "CLAUDE.local.md")


def _add_import(base: Path) -> None:
    """無かった取り込みのファイルを作る。"""
    _write(base / "up" / "new.md")


def _change_link(base: Path) -> None:
    """リンクの向け先を変える。"""
    link = base / "up" / "ws" / "CLAUDE.md"
    link.unlink()
    link.symlink_to(base / "b.md")


def _change_mode(base: Path) -> None:
    """権限を変える。"""
    (base / "up" / "CLAUDE.md").chmod(0o400)


def _change_config(base: Path) -> None:
    """session.json の設定のフォルダを変える。"""
    _record_session(base / "state", str(base / "claude-2"))


@pytest.fixture
def watch(tmp_path: Path, managed: Path, config_dir: Path, root: Path) -> claude_md.ClaudeMdWatch:
    """取り込みとリンクを持つワークスペースの検知。"""
    assert not managed.exists()
    _write(root.parent / "CLAUDE.md", "@new.md\n")
    _write(tmp_path / "b.md")
    (root / "CLAUDE.md").symlink_to(_write(tmp_path / "a.md"))
    _record_session(tmp_path / "state", str(config_dir))
    return claude_md.ClaudeMdWatch(root, tmp_path / "state", WORKSPACE_ID)


@pytest.mark.parametrize(
    ("change", "same"),
    [
        pytest.param(_change_nothing, True, id="nothing"),
        pytest.param(_rewrite_ancestor, False, id="rewrite"),
        pytest.param(_add_local, False, id="add_local"),
        pytest.param(_add_import, False, id="add_import"),
        pytest.param(_change_link, False, id="link"),
        pytest.param(_change_mode, False, id="mode"),
        pytest.param(_change_config, False, id="config"),
    ],
)
def test_claude_md_watch_signature(
    tmp_path: Path, watch: claude_md.ClaudeMdWatch, change: Callable[[Path], None], *, same: bool
) -> None:
    """適用されている場所の変更で値が変わる（正常系）。"""
    # 準備
    before = watch.signature()
    change(tmp_path)
    # 実行
    after = watch.signature()
    # 検証
    assert (before == after) is same


def test_claude_md_watch_signature_when_unchanged(
    watch: claude_md.ClaudeMdWatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """変わらない間は検索し直さない（正常系）。"""
    # 準備
    real = claude_md.scan_claude_md
    calls: list[Path] = []

    def _scan(root: Path, config_dir: Path) -> claude_md.ClaudeMdScan:
        """回数を数えて、元の関数を呼ぶ。"""
        calls.append(root)
        return real(root, config_dir)

    monkeypatch.setattr(claude_md, "scan_claude_md", _scan)
    # 実行
    values = {watch.signature(), watch.signature(), watch.signature()}
    # 検証
    assert (len(values), len(calls)) == (1, 1)


def _missing_key(path: Path) -> None:
    """必須のキーが無い記録にする。"""
    _write(path, '{"status": "restarting"}')


def _not_json(path: Path) -> None:
    """JSON として参照できない記録にする。"""
    _write(path, '{"status": ')


def _not_object(path: Path) -> None:
    """オブジェクトでない記録にする。"""
    _write(path, "[]")


def _session_folder(path: Path) -> None:
    """記録をフォルダに置き換え、参照すると OSError になるようにする。"""
    path.unlink()
    path.mkdir()


@pytest.mark.parametrize(
    "break_session",
    [
        pytest.param(_missing_key, id="missing_key"),
        pytest.param(_not_json, id="not_json"),
        pytest.param(_not_object, id="not_object"),
        pytest.param(_session_folder, id="folder"),
    ],
)
def test_claude_md_watch_signature_when_session_broken(
    tmp_path: Path, watch: claude_md.ClaudeMdWatch, caplog: pytest.LogCaptureFixture, break_session: Callable[[Path], None]
) -> None:
    """session.json を参照できない間は前回の設定のフォルダのまま返却し、記録は 1 回のみにする（異常系）。"""
    # 準備
    before = watch.signature()
    break_session(state.workspace_dir(tmp_path / "state", WORKSPACE_ID) / state.SESSION_FILE)
    # 実行
    with caplog.at_level(logging.WARNING, logger=claude_md.logger.name):
        results = [watch.signature(), watch.signature()]
    # 検証
    assert results == [before, before]
    assert sum("mindstella.claude_md.session_unreadable" in record.message for record in caplog.records) == 1


def test_claude_md_watch_signature_when_written_while_scan(
    tmp_path: Path, watch: claude_md.ClaudeMdWatch, monkeypatch: pytest.MonkeyPatch
) -> None:
    """検索の途中の書き換えを、次の呼び出しで検出する（正常系）。"""
    # 準備
    target = tmp_path / "up" / "CLAUDE.md"
    real = Path.read_bytes
    pending = ["書き換えた、長さの違う本文\n"]

    def _read(self: Path) -> bytes:
        """1 回目のみ、参照した直後にファイルを書き換える。"""
        data = real(self)
        if self == target and pending:
            _write(target, pending.pop())
        return data

    monkeypatch.setattr(Path, "read_bytes", _read)
    first = watch.signature()
    # 実行
    second = watch.signature()
    # 検証
    assert pending == []
    assert first != second


def test_with_git_tracked(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """追跡しているファイルのみを真にする（正常系）。"""
    # 準備
    repo = tmp_path / "repo"
    names = ["CLAUDE.md", "ignored.md", "*.md"]
    paths = [*(_write(repo / name) for name in names), _write(tmp_path / "outside" / "CLAUDE.md")]
    _write(repo / ".gitignore", "ignored.md\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "CLAUDE.md"], check=True)
    # 実行
    with caplog.at_level(logging.WARNING, logger="mindstella.claude_md"):
        result = claude_md.with_git_tracked([claude_md_file(path) for path in paths], timeout=30)
    # 検証
    assert [file.git_tracked for file in result] == [True, False, False, False]
    assert caplog.records == []


def _raise_missing(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
    """git が無い。"""
    raise FileNotFoundError(command[0])


def _raise_timeout(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
    """git が時間切れになる。"""
    raise subprocess.TimeoutExpired(command, 1)


def _return_dubious(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
    """所有者の違うリポジトリを git が断る。"""
    return subprocess.CompletedProcess(command, 128, b"", b"fatal: detected dubious ownership in repository\n")


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(_raise_missing, id="missing"),
        pytest.param(_raise_timeout, id="timeout"),
        pytest.param(_return_dubious, id="dubious"),
    ],
)
def test_with_git_tracked_when_failed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, run: Callable[..., subprocess.CompletedProcess[bytes]]
) -> None:
    """判定できなければ偽にして記録する（異常系）。"""
    # 準備
    files = [claude_md_file(_write(tmp_path / "CLAUDE.md"))]
    # 実行
    with caplog.at_level(logging.WARNING, logger="mindstella.claude_md"):
        result = claude_md.with_git_tracked(files, run=run, timeout=5)
    # 検証
    assert [file.git_tracked for file in result] == [False]
    [record] = caplog.records
    assert "mindstella.claude_md.git_failed" in record.getMessage()


def test_with_git_tracked_when_deadline(tmp_path: Path) -> None:
    """全体の上限を超えたら残りを呼ばない（異常系）。"""
    # 準備
    files = [claude_md_file(_write(tmp_path / name / "CLAUDE.md")) for name in ("a", "b", "c")]
    now = [0.0]
    calls: list[list[str]] = []

    def _run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[bytes]:
        """追跡していると返却し、時刻を上限の後にする。"""
        calls.append(command)
        now[0] = 6.0
        return subprocess.CompletedProcess(command, 0, b"CLAUDE.md\0", b"")

    # 実行
    result = claude_md.with_git_tracked(files, run=_run, clock=lambda: now[0], timeout=5)
    # 検証
    assert len(calls) == 1
    assert [file.git_tracked for file in result] == [True, False, False]


def test_claude_md_record(tmp_path: Path) -> None:
    """内部の値を含めない（正常系）。"""
    # 実行
    result = claude_md.claude_md_record(claude_md_file(tmp_path / "CLAUDE.md"))
    # 検証
    assert set(result) == {
        "id",
        "target",
        "scope",
        "path",
        "real_path",
        "imported_by",
        "status",
        "reason",
        "writable",
        "outside_workspace",
        "git_tracked",
        "shared_original",
    }


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        pytest.param("claude-md:/b/CLAUDE.md", ("/b/CLAUDE.md", "/b/CLAUDE.md", "ok", False), id="ok"),
        pytest.param("local-rule", ("/w/CLAUDE.local.md", "/w/CLAUDE.local.md", "missing", False), id="missing"),
        pytest.param("claude-md:/a/CLAUDE.md", ("/a/CLAUDE.md", "/a/CLAUDE.md", "not_applied", False), id="not_applied"),
    ],
)
def test_target_file_of(target: str, expected: tuple[str, str, str, bool]) -> None:
    """一覧の値か、適用されていない状態を返却する（正常系）。"""
    # 準備
    files = [
        claude_md_file(Path("/b/CLAUDE.md")),
        claude_md_file(Path("/w/CLAUDE.local.md"), status="missing", target="local-rule"),
    ]
    # 実行
    result = claude_md.target_file_of(files, target)
    # 検証
    assert result == dict(zip(("path", "real_path", "status", "git_tracked"), expected, strict=True))
