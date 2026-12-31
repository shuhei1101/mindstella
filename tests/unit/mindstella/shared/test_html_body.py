"""html_body.py（HTML の本文の行のマーカーと、行の範囲の描いた文）の単体テスト。"""

from __future__ import annotations

import re
from typing import cast

import pytest

from mindstella.shared import html_body

# 文書の外枠と描いた文を持たない要素を並べ、段落が 9 行目にある文書
DOCUMENT_WITH_FRAME = (
    "<!doctype html>\n"
    "<html>\n"
    "<head>\n"
    '<meta charset="utf-8">\n'
    "<title>t</title>\n"
    "<style>p{}</style>\n"
    "</head>\n"
    "<body>\n"
    "<p>a</p>\n"
    "<script>x()</script>\n"
    "</body>\n"
    "</html>\n"
)

# 1 行目が style、2 行目がコメント、4 行目が段落の文書
STYLE_COMMENT_PARAGRAPH = "<style>p{}</style>\n<!-- メモ -->\n\n<p>言い<b>換え</b>たい文</p>\n"

# 開きタグの名前と、そこに追加した末尾の行のマーカー
END_MARK = re.compile(r'<(\w+) data-line="\d+" data-line-end="(\d+)"')

# 段落を 1 行ずつ持つ文書
THREE_PARAGRAPHS = "<p>一</p>\n<p>二</p>\n<p>三</p>\n"


def _squash(text: str) -> str:
    """空白と改行を全て除外した文を返却する（断片のつなぎ方に依らず、文の中身だけを比べる）。"""
    return "".join(text.split())


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("<p>a</p>", '<p data-line="1" data-line-end="1">a</p>', id="single_line"),
        pytest.param(
            '<p\n class="a">b</p>',
            '<p data-line="2" data-line-end="2"\n class="a">b</p>',
            id="multi_line_tag",
        ),
        pytest.param("<!-- <p>x</p> -->", "<!-- <p>x</p> -->", id="in_comment"),
        pytest.param("<style>a > b {}</style>", "<style>a > b {}</style>", id="in_style"),
        pytest.param(
            '<a title="x>y">t</a>',
            '<a data-line="1" data-line-end="1" title="x>y">t</a>',
            id="gt_in_attribute",
        ),
        pytest.param("a<br/>b", 'a<br data-line="1" data-line-end="1"/>b', id="void_element"),
        pytest.param(
            "<ul>\n<li>a\n<li>b\n</ul>",
            '<ul data-line="1" data-line-end="4">\n'
            '<li data-line="2" data-line-end="4">a\n'
            '<li data-line="3" data-line-end="4">b\n</ul>',
            id="omitted_end_tag",
        ),
    ],
)
def test_mark_lines(source: str, expected: str) -> None:
    """開きタグに中身が始まる行のマーカーを追加する（正常系）。"""
    # 実行
    marked = html_body.mark_lines(source)
    # 検証
    assert marked == expected


def test_mark_lines_when_unmarked() -> None:
    """文書の外枠と描いた文を持たない要素には追加せず、マーカーを削除すると原文に戻る（正常系）。"""
    # 実行
    marked = html_body.mark_lines(DOCUMENT_WITH_FRAME)
    # 検証
    assert marked.count("data-line=") == 1
    assert marked.count("data-line-end=") == 1
    assert '<p data-line="9" data-line-end="9">a</p>' in marked
    assert marked.replace(' data-line="9" data-line-end="9"', "") == DOCUMENT_WITH_FRAME


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "<section>\n<h2>見出し</h2>\n節の文\n</section>",
            {"section": 4, "h2": 2},
            id="closed_element",
        ),
        pytest.param("<ul>\n<li>a\n<li>b\n</ul>", {"li": 4}, id="omitted_end_tag"),
        pytest.param("<p>a<br>\nb</p>", {"br": 1, "p": 2}, id="void_element"),
        pytest.param("<div>\n<p>a", {"div": 2, "p": 2}, id="unclosed_element"),
    ],
)
def test_mark_lines_when_end_line(source: str, expected: dict[str, int]) -> None:
    """要素が閉じる行のマーカーを追加する（正常系）。"""
    # 実行
    marked = html_body.mark_lines(source)
    # 検証
    ends = {
        tag: {int(end) for name, end in cast("list[tuple[str, str]]", END_MARK.findall(marked)) if name == tag} for tag in expected
    }
    assert ends == {tag: {end} for tag, end in expected.items()}


@pytest.mark.parametrize(
    ("source", "start", "end", "expected"),
    [
        pytest.param(STYLE_COMMENT_PARAGRAPH, 4, 4, "言い換えたい文", id="across_tags"),
        pytest.param(STYLE_COMMENT_PARAGRAPH, 1, 1, "", id="style_line"),
        pytest.param(STYLE_COMMENT_PARAGRAPH, 2, 2, "", id="comment_line"),
        pytest.param("<p>A &amp; B</p>", 1, 1, "A&B", id="char_reference"),
        pytest.param(THREE_PARAGRAPHS, 2, 2, "二", id="outside_range"),
    ],
)
def test_text_of_lines(source: str, start: int, end: int, expected: str) -> None:
    """タグをまたぐ文をつなぎ、隠れた中身と範囲の外を除外する（正常系）。"""
    # 実行
    text = html_body.text_of_lines(source, start, end)
    # 検証
    assert _squash(text) == expected


@pytest.mark.parametrize(
    ("exclude_code", "expected"),
    [
        pytest.param(False, "値はtimeoutで決まるa=1", id="keep_code"),
        pytest.param(True, "値はで決まる", id="exclude_code"),
    ],
)
def test_text_of_lines_when_code(*, exclude_code: bool, expected: str) -> None:
    """`exclude_code` が真のときだけ、行内のコードとコードブロックの文を除外する（正常系）。"""
    # 準備
    source = "<p>値は <code>timeout</code> で決まる</p>\n<pre>a = 1</pre>\n"
    # 実行
    text = html_body.text_of_lines(source, 1, 2, exclude_code=exclude_code)
    # 検証
    assert _squash(text) == expected
