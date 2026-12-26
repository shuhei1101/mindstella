"""workspace_rule.py（ワークスペースの直下の CLAUDE.md の参照）の単体テスト。"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

import workspace_rule
from errors import WorkspaceRuleUnreadableError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import MakeWorkspace


def _write_invalid_bytes(root: Path) -> None:
    """直下の CLAUDE.md に UTF-8 でないバイト列を書き込む。"""
    (root / "CLAUDE.md").write_bytes(b"\xff\xfe\x00broken")


def _make_folder(root: Path) -> None:
    """直下に CLAUDE.md という名前のフォルダを作る。"""
    (root / "CLAUDE.md").mkdir()


def test_read_workspace_rule(make_workspace: MakeWorkspace) -> None:
    """本文を一字一句そのまま返却する（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_bytes(
        "# ワークスペースルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n| 検討事項 | 案は 3 つまで | D-1 |\r\n".encode()
    )
    # 実行
    result = workspace_rule.read_workspace_rule(root)
    # 検証
    assert result == (
        "# ワークスペースルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n| 検討事項 | 案は 3 つまで | D-1 |\r\n"
    )


def test_read_workspace_rule_when_missing(make_workspace: MakeWorkspace) -> None:
    """無ければ None を返却し、ファイルを作らない（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    result = workspace_rule.read_workspace_rule(root)
    # 検証
    assert result is None
    assert not (root / "CLAUDE.md").exists()


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_write_invalid_bytes, id="not_utf8"),
        pytest.param(_make_folder, id="folder"),
    ],
)
def test_read_workspace_rule_when_unreadable(
    make_workspace: MakeWorkspace, prepare: Callable[[Path], None]
) -> None:
    """参照できない CLAUDE.md は WorkspaceRuleUnreadableError にする（異常系）。"""
    # 準備
    root = make_workspace()
    prepare(root)
    # 実行・検証
    with pytest.raises(WorkspaceRuleUnreadableError, match=r"CLAUDE\.md"):
        workspace_rule.read_workspace_rule(root)


def test_update_workspace_rule_imports_when_missing(make_workspace: MakeWorkspace) -> None:
    """CLAUDE.md が無ければ、指定の順の行だけを持つファイルを作る（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    result = workspace_rule.update_workspace_rule_imports(root, ["~/a.md", "/b.md", "~/a.md"])
    # 検証
    assert result == ["~/a.md", "/b.md"]
    assert (root / "CLAUDE.md").read_bytes() == b"@~/a.md\n@/b.md\n"


def test_update_workspace_rule_imports_prepends_missing(make_workspace: MakeWorkspace) -> None:
    """無い行だけを先頭へ追加し、ほかの行は変えない（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_bytes("# 決まり\r\n  @/b.md  \r\n本文\r\n".encode())
    # 実行
    result = workspace_rule.update_workspace_rule_imports(root, ["/a.md", "/b.md"])
    # 検証
    assert result == ["/a.md"]
    assert (root / "CLAUDE.md").read_bytes() == "@/a.md\r\n# 決まり\r\n  @/b.md  \r\n本文\r\n".encode()


def test_update_workspace_rule_imports_when_all_present(make_workspace: MakeWorkspace) -> None:
    """全ての行が既にあれば書き換えない（正常系）。"""
    # 準備
    root = make_workspace()
    path = root / "CLAUDE.md"
    path.write_bytes("@/a.md\n本文\n".encode())
    os.utime(path, (1_000_000_000, 1_000_000_000))
    # 実行
    result = workspace_rule.update_workspace_rule_imports(root, ["/a.md"])
    # 検証
    assert result == []
    assert path.read_bytes() == "@/a.md\n本文\n".encode()
    assert path.stat().st_mtime == 1_000_000_000


def test_update_workspace_rule_imports_when_unreadable(make_workspace: MakeWorkspace) -> None:
    """読めない CLAUDE.md は書き換えない（異常系）。"""
    # 準備
    root = make_workspace()
    _write_invalid_bytes(root)
    # 実行・検証
    with pytest.raises(WorkspaceRuleUnreadableError, match=r"CLAUDE\.md"):
        workspace_rule.update_workspace_rule_imports(root, ["/a.md"])
    assert (root / "CLAUDE.md").read_bytes() == b"\xff\xfe\x00broken"


def test_update_workspace_rule_imports_replace_failed(
    make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """差し替えに失敗したら一時ファイルを残さない（異常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_bytes("本文\n".encode())
    before = sorted(path.name for path in root.iterdir())

    def fail_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        msg = "差し替えの失敗"
        raise OSError(msg)

    monkeypatch.setattr(os, "replace", fail_replace)
    # 実行・検証
    with pytest.raises(OSError, match="差し替えの失敗"):
        workspace_rule.update_workspace_rule_imports(root, ["/a.md"])
    assert sorted(path.name for path in root.iterdir()) == before
    assert (root / "CLAUDE.md").read_bytes() == "本文\n".encode()
