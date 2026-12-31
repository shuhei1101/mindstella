"""workspace_rule.py（ワークスペースの直下の 2 つのルールの参照・取り込みの行の追加・リンクの配置）の単体テスト。"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from mindstella.shared import workspace_rule
from mindstella.shared.errors import RuleUnreadableError

if TYPE_CHECKING:
    from collections.abc import Callable


# 改行が CRLF で日本語を含む本文
CRLF_BODY = "# ローカルルール\r\n\r\n| 区分 | ルール |\r\n| --- | --- |\r\n| 記録 | 案は 3 つまで |\r\n"

# 原本の、mindstella のリポジトリの作業ツリーからのパス
SOURCE = "plugins/mindstella/content/workspace-rules.md"

# リンクを配置しなかった場合のイベント名
SKIPPED_EVENT = "mindstella.workspace.workspace_rule_link_skipped"


def _write(path: Path, text: str) -> Path:
    """フォルダを作り、改行を変えずにファイルへ書き込んで、そのパスを返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())
    return path


def _root(tmp_path: Path) -> Path:
    """空のワークスペースのフォルダを作る。"""
    root = tmp_path / "ws"
    root.mkdir()
    return root


def _snapshot(root: Path) -> dict[str, tuple[str, str | bytes | None]]:
    """直下の名前ごとに、種類（link・folder・file）と、リンクの向き先かファイルの中身を返却する。"""
    return {path.name: _entry(path) for path in sorted(root.iterdir())}


def _entry(path: Path) -> tuple[str, str | bytes | None]:
    """リンクをたどらずに、種類と中身を返却する。"""
    if path.is_symlink():
        return ("link", os.readlink(path))
    if path.is_dir():
        return ("folder", None)
    return ("file", path.read_bytes())


def _write_invalid_bytes(root: Path) -> None:
    """直下の CLAUDE.local.md に UTF-8 でないバイト列を書き込む。"""
    (root / "CLAUDE.local.md").write_bytes(b"\xff\xfe\x00broken")


def _make_folder(root: Path) -> None:
    """直下に CLAUDE.local.md という名前のフォルダを作る。"""
    (root / "CLAUDE.local.md").mkdir()


def _local_file(root: Path) -> None:
    """CLAUDE.local.md を通常のファイルにする。"""
    _write(root / "CLAUDE.local.md", CRLF_BODY)


def _workspace_link(root: Path) -> None:
    """CLAUDE.md を、別のフォルダのファイルを指すリンクにする。"""
    (root / "CLAUDE.md").symlink_to(_write(root.parent / "other" / "a.md", CRLF_BODY))


@pytest.mark.parametrize(
    ("target", "prepare"),
    [
        pytest.param("local-rule", _local_file, id="local_file"),
        pytest.param("workspace-rule", _workspace_link, id="workspace_link"),
    ],
)
def test_read_rule(tmp_path: Path, target: str, prepare: Callable[[Path], None]) -> None:
    """向け先のファイルの本文を一字一句そのまま返却する（正常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    # 実行
    result = workspace_rule.read_rule(root, target)
    # 検証
    assert result == CRLF_BODY


def _nothing(_root: Path) -> None:
    """何も配置しない。"""


def _broken_link(root: Path) -> None:
    """CLAUDE.local.md を、向き先の無いリンクにする。"""
    (root / "CLAUDE.local.md").symlink_to(root.parent / "none.md")


@pytest.mark.parametrize("prepare", [pytest.param(_nothing, id="missing"), pytest.param(_broken_link, id="broken_link")])
def test_read_rule_when_missing(tmp_path: Path, prepare: Callable[[Path], None]) -> None:
    """無ければ None で、ファイルを作らない（正常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    before = _snapshot(root)
    # 実行
    result = workspace_rule.read_rule(root, "local-rule")
    # 検証
    assert result is None
    assert _snapshot(root) == before


@pytest.mark.parametrize(
    "prepare", [pytest.param(_write_invalid_bytes, id="not_utf8"), pytest.param(_make_folder, id="folder")]
)
def test_read_rule_when_unreadable(tmp_path: Path, prepare: Callable[[Path], None]) -> None:
    """読み込めないファイルは返却しない（異常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    # 実行・検証
    with pytest.raises(RuleUnreadableError, match=r"ws/CLAUDE\.local\.md"):
        workspace_rule.read_rule(root, "local-rule")


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        pytest.param("local-rule", True, id="local"),
        pytest.param("workspace-rule", True, id="workspace"),
        pytest.param("claude-md:/a/CLAUDE.md", True, id="other"),
        pytest.param("D-1", False, id="item"),
        pytest.param("settings", False, id="settings"),
        pytest.param(None, False, id="none"),
    ],
)
def test_is_claude_md_target(target: str | None, *, expected: bool) -> None:
    """CLAUDE.md の向け先のみを真にする（正常系）。"""
    # 実行
    result = workspace_rule.is_claude_md_target(target)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("target", "expected"),
    [
        pytest.param("local-rule", "CLAUDE.local.md", id="local"),
        pytest.param("workspace-rule", "CLAUDE.md", id="workspace"),
        pytest.param("claude-md:/a/b/rules.md", "rules.md", id="other"),
    ],
)
def test_claude_md_name(target: str, expected: str) -> None:
    """向け先ごとのファイル名を返却する（正常系）。"""
    # 実行
    result = workspace_rule.claude_md_name(target)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("link", "body", "expected"),
    [
        pytest.param("{base}/ms/" + SOURCE, "原本", True, id="original"),
        pytest.param("{base}/ms/" + SOURCE, None, True, id="broken"),
        pytest.param("../ms/" + SOURCE, "原本", True, id="relative"),
        pytest.param("{base}/ms/a.md", "ほか", False, id="other"),
        pytest.param(None, "本文", False, id="file"),
        pytest.param(None, None, False, id="missing"),
    ],
)
def test_is_workspace_rule_link(tmp_path: Path, link: str | None, body: str | None, *, expected: bool) -> None:
    """原本を指すリンクのみを真にする（正常系）。"""
    # 準備
    path = _root(tmp_path) / "CLAUDE.md"
    if link is not None:
        path.symlink_to(link.format(base=tmp_path))
    if body is not None:
        _write(Path(os.path.normpath(path.parent / os.readlink(path))) if link else path, body)
    # 実行
    result = workspace_rule.is_workspace_rule_link(path)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("links", "with_target", "expected"),
    [
        pytest.param({}, True, "ws/CLAUDE.local.md", id="file"),
        pytest.param({}, False, "ws/CLAUDE.local.md", id="missing"),
        pytest.param({"ws/CLAUDE.local.md": "{base}/o/a.md"}, True, "o/a.md", id="absolute"),
        pytest.param({"ws/CLAUDE.local.md": "../o/a.md"}, True, "o/a.md", id="relative"),
        pytest.param({"ws/CLAUDE.local.md": "{base}/o/a.md"}, False, "o/a.md", id="broken"),
        pytest.param(
            {"ws/CLAUDE.local.md": "{base}/middle.md", "middle.md": "{base}/o/a.md"}, True, "o/a.md", id="chained"
        ),
    ],
)
def test_rule_write_path(tmp_path: Path, links: dict[str, str], expected: str, *, with_target: bool) -> None:
    """リンクは向き先に解決する（正常系）。"""
    # 準備
    root = _root(tmp_path)
    for name, link_to in links.items():
        (tmp_path / name).symlink_to(link_to.format(base=tmp_path))
    if with_target:
        _write(tmp_path / expected, "本文")
    # 実行
    result = workspace_rule.rule_write_path(root, "local-rule")
    # 検証
    assert result == tmp_path / expected


def test_update_local_rule_imports_when_missing(tmp_path: Path) -> None:
    """CLAUDE.local.md が無ければ、指定の順の行だけを持つファイルを作る（正常系）。"""
    # 準備
    root = _root(tmp_path)
    # 実行
    result = workspace_rule.update_local_rule_imports(root, ["~/a.md", "/b.md", "~/a.md"])
    # 検証
    assert result == ["~/a.md", "/b.md"]
    assert _snapshot(root) == {"CLAUDE.local.md": ("file", b"@~/a.md\n@/b.md\n")}


def test_update_local_rule_imports_prepends_missing(tmp_path: Path) -> None:
    """無い行だけを先頭へ追加し、ほかの行は変えない（正常系）。"""
    # 準備
    root = _root(tmp_path)
    path = _write(root / "CLAUDE.local.md", "# 決まり\r\n  @/b.md  \r\n本文\r\n")
    # 実行
    result = workspace_rule.update_local_rule_imports(root, ["/a.md", "/b.md"])
    # 検証
    assert result == ["/a.md"]
    assert path.read_bytes() == "@/a.md\r\n# 決まり\r\n  @/b.md  \r\n本文\r\n".encode()


def test_update_local_rule_imports_when_all_present(tmp_path: Path) -> None:
    """全ての行が既にあれば書き換えない（正常系）。"""
    # 準備
    root = _root(tmp_path)
    path = _write(root / "CLAUDE.local.md", "@/a.md\n本文\n")
    os.utime(path, (1_000_000_000, 1_000_000_000))
    # 実行
    result = workspace_rule.update_local_rule_imports(root, ["/a.md"])
    # 検証
    assert result == []
    assert path.read_bytes() == "@/a.md\n本文\n".encode()
    assert path.stat().st_mtime == 1_000_000_000


@pytest.mark.parametrize("body", [pytest.param("本文\n", id="file"), pytest.param(None, id="missing_file")])
def test_update_local_rule_imports_when_linked(tmp_path: Path, body: str | None) -> None:
    """リンクの場合は向き先に書き込み、リンクを残す（正常系）。"""
    # 準備
    root = _root(tmp_path)
    folder = tmp_path / "other"
    folder.mkdir()
    if body is not None:
        _write(folder / "a.md", body)
    (root / "CLAUDE.local.md").symlink_to(folder / "a.md")
    # 実行
    result = workspace_rule.update_local_rule_imports(root, ["/a.md"])
    # 検証
    assert result == ["/a.md"]
    assert _snapshot(root) == {"CLAUDE.local.md": ("link", str(folder / "a.md"))}
    assert _snapshot(folder) == {"a.md": ("file", f"@/a.md\n{body or ''}".encode())}


def test_update_local_rule_imports_when_link_folder_missing(tmp_path: Path) -> None:
    """リンクの向き先のフォルダが無ければ失敗にする（異常系）。"""
    # 準備
    root = _root(tmp_path)
    (root / "CLAUDE.local.md").symlink_to(tmp_path / "none" / "a.md")
    before = _snapshot(root)
    # 実行・検証
    with pytest.raises(OSError, match="none"):
        workspace_rule.update_local_rule_imports(root, ["/a.md"])
    assert _snapshot(root) == before
    assert not (tmp_path / "none").exists()


def test_update_local_rule_imports_when_unreadable(tmp_path: Path) -> None:
    """読み込めない CLAUDE.local.md は書き換えない（異常系）。"""
    # 準備
    root = _root(tmp_path)
    _write_invalid_bytes(root)
    # 実行・検証
    with pytest.raises(RuleUnreadableError, match=r"CLAUDE\.local\.md"):
        workspace_rule.update_local_rule_imports(root, ["/a.md"])
    assert (root / "CLAUDE.local.md").read_bytes() == b"\xff\xfe\x00broken"


def _failing(error: OSError) -> Callable[..., None]:
    """呼ばれたら決めた例外を送出する関数を作る。"""

    def fail(*_args: object, **_kwargs: object) -> None:
        """決めた例外を送出する。"""
        raise error

    return fail


def test_update_local_rule_imports_replace_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """差し替えに失敗したら一時ファイルを残さない（異常系）。"""
    # 準備
    root = _root(tmp_path)
    _write(root / "CLAUDE.local.md", "本文\n")
    before = _snapshot(root)
    monkeypatch.setattr(os, "replace", _failing(OSError("差し替えの失敗")))
    # 実行・検証
    with pytest.raises(OSError, match="差し替えの失敗"):
        workspace_rule.update_local_rule_imports(root, ["/a.md"])
    assert _snapshot(root) == before


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("/a/b.md", True, id="absolute"),
        pytest.param("~/a.md", True, id="home"),
        pytest.param("a.md", False, id="relative"),
        pytest.param("", False, id="empty"),
        pytest.param("/a b.md", False, id="blank"),
        pytest.param("/a\nb.md", False, id="newline"),
        pytest.param("/a\u3000b.md", False, id="full_width_blank"),
        pytest.param("/a\\b.md", False, id="backslash"),
    ],
)
def test_is_import_path(path: str, *, expected: bool) -> None:
    """先頭と、使用できない文字で判定する（正常系）。"""
    # 実行
    result = workspace_rule.is_import_path(path)
    # 検証
    assert result is expected


@pytest.mark.parametrize("local", [pytest.param(False, id="no_local"), pytest.param(True, id="with_local")])
def test_link_workspace_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, *, local: bool
) -> None:
    """CLAUDE.md が無ければ、展開した絶対パスの原本へのリンクを作る（正常系）。"""
    # 準備
    root = _root(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    original = _write(tmp_path / "home" / "ms" / SOURCE, "原本")
    if local:
        _write(root / "CLAUDE.local.md", "本文")
    before = _snapshot(root)
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository="~/ms")
    # 検証
    assert _snapshot(root) == {**before, "CLAUDE.md": ("link", str(original))}
    assert caplog.records == []


@pytest.mark.parametrize("remains", [pytest.param(True, id="remains"), pytest.param(False, id="removed")])
def test_link_workspace_rule_when_moved(tmp_path: Path, *, remains: bool) -> None:
    """変更前の場所の原本を指すリンクを差し替える（正常系）。"""
    # 準備
    root = _root(tmp_path)
    original = _write(tmp_path / "new" / SOURCE, "新")
    old = tmp_path / "old" / SOURCE
    if remains:
        _write(old, "旧")
    (root / "CLAUDE.md").symlink_to(old)
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=str(tmp_path / "new"))
    # 検証
    assert _snapshot(root) == {"CLAUDE.md": ("link", str(original))}
    assert old.exists() is remains


@pytest.mark.parametrize("repository", [pytest.param("ms", id="same"), pytest.param("ms/../ms", id="dots")])
def test_link_workspace_rule_when_same(tmp_path: Path, caplog: pytest.LogCaptureFixture, repository: str) -> None:
    """同じ原本を指すリンクは変えない（正常系）。"""
    # 準備
    root = _root(tmp_path)
    _write(tmp_path / "ms" / SOURCE, "原本")
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=str(tmp_path / "ms"))
    before = (_snapshot(root), os.lstat(root / "CLAUDE.md").st_mtime_ns)
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=f"{tmp_path}/{repository}")
    # 検証
    assert (_snapshot(root), os.lstat(root / "CLAUDE.md").st_mtime_ns) == before
    assert caplog.records == []


def _user_file(root: Path) -> None:
    """CLAUDE.md を通常のファイルにする。"""
    _write(root / "CLAUDE.md", "利用者の文")


@pytest.mark.parametrize("prepare", [pytest.param(_nothing, id="missing"), pytest.param(_user_file, id="file")])
def test_link_workspace_rule_when_not_configured(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, prepare: Callable[[Path], None]
) -> None:
    """設定が無ければ CLAUDE.md を参照しない（正常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    before = _snapshot(root)
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=None)
    # 検証
    assert _snapshot(root) == before
    assert caplog.records == []


def _user_folder(root: Path) -> None:
    """CLAUDE.md という名前のフォルダを作る。"""
    (root / "CLAUDE.md").mkdir()


def _other_broken_link(root: Path) -> None:
    """CLAUDE.md を、ほかの無いファイルへのリンクにする。"""
    (root / "CLAUDE.md").symlink_to(root.parent / "none.md")


def _old_source_link(root: Path) -> None:
    """CLAUDE.md を、変更前の場所の原本を指すリンクにする。"""
    (root / "CLAUDE.md").symlink_to(root.parent / "old" / SOURCE)


@pytest.mark.parametrize(
    ("prepare", "with_original", "reason"),
    [
        pytest.param(_user_file, True, "user_file", id="file"),
        pytest.param(_user_folder, True, "user_file", id="folder"),
        pytest.param(_workspace_link, True, "other_link", id="other_link"),
        pytest.param(_other_broken_link, True, "other_link", id="other_broken_link"),
        pytest.param(_nothing, False, "original_missing", id="no_original"),
        pytest.param(_user_file, False, "original_missing", id="no_original_file"),
        pytest.param(_old_source_link, False, "original_missing", id="no_original_old_link"),
    ],
)
def test_link_workspace_rule_when_skipped(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    prepare: Callable[[Path], None],
    reason: str,
    *,
    with_original: bool,
) -> None:
    """利用者のファイルは変えずに、理由を記録する（正常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    if with_original:
        _write(tmp_path / "ms" / SOURCE, "原本")
    before = _snapshot(root)
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=str(tmp_path / "ms"))
    # 検証
    assert _snapshot(root) == before
    [record] = caplog.records
    message = record.getMessage()
    assert (record.levelno, message.split(" ")[0]) == (logging.WARNING, SKIPPED_EVENT)
    assert [word in message for word in ("ws-1", str(tmp_path / "ms" / SOURCE), reason)] == [True] * 3


@pytest.mark.parametrize(
    ("prepare", "function", "error"),
    [
        pytest.param(_nothing, "symlink", PermissionError(13, "権限がありません"), id="permission"),
        pytest.param(_nothing, "symlink", FileExistsError(17, "既にあります"), id="exists"),
        pytest.param(_old_source_link, "replace", OSError("差し替えの失敗"), id="replace"),
    ],
)
def test_link_workspace_rule_when_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    prepare: Callable[[Path], None],
    function: str,
    error: OSError,
) -> None:
    """リンクを作れなければ、変えずに記録して続ける（異常系）。"""
    # 準備
    root = _root(tmp_path)
    prepare(root)
    _write(tmp_path / "ms" / SOURCE, "原本")
    before = _snapshot(root)
    monkeypatch.setattr(os, function, _failing(error))
    # 実行
    workspace_rule.link_workspace_rule(root, workspace_id="ws-1", repository=str(tmp_path / "ms"))
    # 検証
    assert _snapshot(root) == before
    [record] = caplog.records
    assert record.getMessage().startswith(SKIPPED_EVENT)
    assert "link_failed" in record.getMessage()
