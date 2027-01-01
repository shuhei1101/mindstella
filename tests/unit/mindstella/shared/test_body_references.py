"""body_references.py（本文の Markdown が参照する対象の解析）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from mindstella.shared import body_references

if TYPE_CHECKING:
    from fixture_types import (
        MakeItem,
        MakeWorkspace,
    )


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param(
            '![a](../files/a.mp4) ![b](<../files/b c.png> "t")',
            ["../files/a.mp4", "../files/b c.png"],
            id="relative",
        ),
        pytest.param("```\n![x](../files/x.png)\n```\n", [], id="fence"),
        pytest.param("`![y](../files/y.png)`", [], id="inline_code"),
        pytest.param("前の段落\n\n    ![z](../files/z.png)\n", [], id="indented_code"),
        pytest.param(
            "![u](https://example.com/u.png) ![d](data:image/png;base64,AA) ![r](/r.png)",
            [],
            id="absolute",
        ),
    ],
)
def test_embedded_paths(markdown: str, expected: list[str]) -> None:
    """コードの外部の相対パスだけを取得する（正常系）。"""
    # 準備
    # 実行
    paths = body_references.embedded_paths(markdown)
    # 検証
    assert paths == expected


def test_include_marker_paths() -> None:
    """全体・見出し・行の範囲のマーカーのパスを、`#` 以降を除いて記載した順に重なりを除いて取得する（正常系）。"""
    # 準備
    markdown = (
        '<!-- include: {"path": "../files/prompt.txt"} -->\n\n'
        '<!-- include: {"path": "parts/a.mark.md#決め方"} -->\n\n'
        '<!-- include: {"path": "../files/prompt.txt", "lines": "2-4"} -->\n'
    )
    # 実行
    paths = body_references.include_marker_paths(markdown)
    # 検証
    assert paths == ["../files/prompt.txt", "parts/a.mark.md"]


def test_include_marker_paths_when_code() -> None:
    """コードの中のマーカーと JSON として読めないマーカーは検出しない（正常系）。"""
    # 準備
    markdown = (
        '```\n<!-- include: {"path": "../files/fence.txt"} -->\n```\n\n'
        '前の段落\n\n    <!-- include: {"path": "../files/indented.txt"} -->\n\n'
        '`<!-- include: {"path": "../files/inline.txt"} -->`\n\n'
        "<!-- include: {path} -->\n"
    )
    # 実行
    paths = body_references.include_marker_paths(markdown)
    # 検証
    assert paths == []

_MARKER = '<!-- include: {"path": "../files/a.txt"} -->'


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param(_MARKER, [(1, True)], id="only"),
        pytest.param(f"- {_MARKER}", [(1, True)], id="list"),
        pytest.param(f"> {_MARKER}", [(1, True)], id="quote"),
        pytest.param(f"段落\n{_MARKER}", [(2, True)], id="paragraph"),
        pytest.param(f"文 {_MARKER} 文", [(1, False)], id="inline"),
        pytest.param(f"{_MARKER} 文", [(1, False)], id="followed"),
        pytest.param(f"{_MARKER}{_MARKER}", [(1, False), (1, False)], id="two"),
        pytest.param(f"<div>\n{_MARKER}\n</div>", [(2, False)], id="html"),
        pytest.param(f"<div>\n\n{_MARKER}\n\n</div>", [(3, True)], id="html-blank"),
        pytest.param(f"| 列 |\n| --- |\n| {_MARKER} |", [(3, False)], id="table"),
        pytest.param(f"- `prompt` {_MARKER}", [(1, False)], id="after-code"),
    ],
)
def test_include_markers(markdown: str, expected: list[tuple[int, bool]]) -> None:
    """描いた結果に警告が出る位置のマーカーのみを単独とする（正常系）。"""
    # 実行
    markers = body_references.include_markers(markdown)
    # 検証
    assert [(marker.line, marker.sole) for marker in markers] == expected
    assert {marker.path for marker in markers} == {"../files/a.txt"}


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        pytest.param("<!-- a -->", True, id="only"),
        pytest.param("> 1. <!-- a -->  ", True, id="quote-list"),
        pytest.param("<!-- a --> b", False, id="followed"),
        pytest.param("<!-- a --><!-- b -->", False, id="two"),
        pytest.param("<!--", False, id="open"),
        pytest.param("", False, id="empty"),
    ],
)
def test_is_sole_marker_line(line: str, *, expected: bool) -> None:
    """コメント 1 つのみの行を見分ける（正常系）。"""
    # 実行
    sole = body_references.is_sole_marker_line(line)
    # 検証
    assert sole is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("docs/a.mark.md", True, id="md"),
        pytest.param("docs/a.MD", True, id="upper"),
        pytest.param("files/a.markdown", True, id="markdown"),
        pytest.param("files/md.txt", False, id="text"),
    ],
)
def test_is_markdown_path(path: str, *, expected: bool) -> None:
    """拡張子の大文字と小文字を区別しない（正常系）。"""
    # 実行
    result = body_references.is_markdown_path(path)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("marker_path", "path", "kind", "text"),
    [
        pytest.param("../files/a.txt", "files/a.txt", "ok", "文\n", id="files"),
        pytest.param("parts/b.mark.md", "docs/parts/b.mark.md", "ok", "部分\n", id="docs"),
        pytest.param("../evidence/a.md", "evidence/a.md", "missing", "", id="other-folder"),
        pytest.param("../../a.md", "../a.md", "missing", "", id="outside"),
        pytest.param("none.md", "docs/none.md", "missing", "", id="missing"),
        pytest.param("../files/a.png", "files/a.png", "not_text", "", id="image"),
    ],
)
def test_resolve_include(
    make_workspace: MakeWorkspace, make_item: MakeItem, marker_path: str, path: str, kind: str, text: str
) -> None:
    """プレビューと同じ範囲で取り込み先を解決する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    for folder in ("evidence", "files", "docs/parts"):
        (root / folder).mkdir()
    (root / "files/a.txt").write_text("文\n", encoding="utf-8")
    (root / "files/a.png").write_bytes(b"\x89PNG\r\n")
    (root / "docs/parts/b.mark.md").write_text("部分\n", encoding="utf-8")
    (root / "evidence/a.md").write_text("根拠\n", encoding="utf-8")
    (root.parent / "a.md").write_text("外部\n", encoding="utf-8")
    # 実行
    target = body_references.resolve_include(root, "docs/A-1.mark.md", marker_path)
    # 検証
    assert (target.path, target.kind, target.text) == (path, kind, text)
