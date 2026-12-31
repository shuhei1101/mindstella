"""claude_md_imports.py（CLAUDE.md の取り込みの記載の取得）の単体テスト。"""

from __future__ import annotations

from pathlib import Path

import pytest

from mindstella.features.claude_md import claude_md_imports

FOLDER = Path("/w/folder")
HOME = Path("/home/u")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("@/a/b.md", ["/a/b.md"], id="absolute"),
        pytest.param("@~/a.md", ["/home/u/a.md"], id="home"),
        pytest.param("@a.md と @../b.md", ["/w/folder/a.md", "/w/folder/../b.md"], id="relative"),
        pytest.param("**@a.md", ["/w/folder/a.md"], id="bold"),
        pytest.param("@a\\ b.md", ["/w/folder/a b.md"], id="escaped_space"),
        pytest.param("@a.md#見出し", ["/w/folder/a.md"], id="fragment"),
        pytest.param("@a.md\n\n@a.md", ["/w/folder/a.md"], id="twice"),
        pytest.param("@a.md.", ["/w/folder/a.md."], id="trailing_dot"),
    ],
)
def test_import_paths(text: str, expected: list[str]) -> None:
    """記載の順に絶対パスにする（正常系）。"""
    # 実行
    result = claude_md_imports.import_paths(text, folder=FOLDER, home=HOME)
    # 検証
    assert [str(path) for path in result] == expected


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("user@example.com", id="mail"),
        pytest.param("a ` @a.md ` b", id="inline_code"),
        pytest.param("a `` @a.md ` b `` c", id="inline_code_double"),
        pytest.param("a `b\n@a.md c` d", id="inline_code_two_lines"),
        pytest.param("```\n@a.md\n```", id="fence"),
        pytest.param("段落\n\n    @a.md", id="indented"),
        pytest.param("- a\n\n      @a.md", id="indented_in_bullet"),
        pytest.param("1. a\n\n       @a.md", id="indented_in_ordered"),
        pytest.param("<!--\na\n\n@a.md\n-->", id="html_comment"),
        pytest.param("@", id="only_mark"),
        pytest.param("- 決まり\n", id="no_mark"),
    ],
)
def test_import_paths_when_ignored(text: str) -> None:
    """取り込みにならない記載を除く（正常系）。"""
    # 実行
    result = claude_md_imports.import_paths(text, folder=FOLDER, home=HOME)
    # 検証
    assert result == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("- a\n    @a.md", id="continued"),
        pytest.param("- a\n\n    @a.md", id="bullet_paragraph"),
        pytest.param("1. a\n\n    @a.md", id="ordered_paragraph"),
    ],
)
def test_import_paths_when_list_continued(text: str) -> None:
    """リスト項目の中の段落は取り込みとして扱う（正常系）。"""
    # 実行
    result = claude_md_imports.import_paths(text, folder=FOLDER, home=HOME)
    # 検証
    assert result == [Path("/w/folder/a.md")]
