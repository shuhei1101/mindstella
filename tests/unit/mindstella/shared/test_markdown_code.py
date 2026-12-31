"""markdown_code.py（本文からコードを除いた行の取得）の単体テスト。"""

from __future__ import annotations

import pytest

from mindstella.shared import markdown_code


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param("前\n\n```\n中\n```\n\n後", [(1, "前"), (7, "後")], id="fence"),
        pytest.param("a `b` c ``d ` e`` f", [(1, "a  c  f")], id="inline"),
        pytest.param("a `b\nc` d", [(1, "a "), (2, " d")], id="inline_two_lines"),
        pytest.param("- a ` b\n- c ` d", [(1, "a ` b"), (2, "c ` d")], id="separate_items"),
        pytest.param("", [], id="empty"),
    ],
)
def test_lines_outside_code(markdown: str, expected: list[tuple[int, str]]) -> None:
    """コードを除き、元の行の番号を付ける（正常系）。"""
    # 実行
    result = [(number, line.removeprefix("- ")) for number, line in markdown_code.lines_outside_code(markdown)]
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("before", "last", "kept"),
    [
        pytest.param("段落\n\n", "    x", False, id="paragraph_blank"),
        pytest.param("# 見出し\n", "    x", False, id="heading"),
        pytest.param("段落\n", "    x", True, id="paragraph_continued"),
        pytest.param("- a\n\n", "  x", True, id="bullet_2"),
        pytest.param("- a\n\n", "    x", True, id="bullet_4"),
        pytest.param("- a\n\n", "      x", False, id="bullet_6"),
        pytest.param("1. a\n\n", "   x", True, id="ordered_3"),
        pytest.param("1. a\n\n", "    x", True, id="ordered_4"),
        pytest.param("1. a\n\n", "       x", False, id="ordered_7"),
        pytest.param("10. a\n\n", "    x", True, id="ordered_10_4"),
        pytest.param("10. a\n\n", "        x", False, id="ordered_10_8"),
        pytest.param("- a\n  - b\n\n", "    x", True, id="nested_4"),
        pytest.param("- a\n  - b\n\n", "      x", True, id="nested_6"),
        pytest.param("- a\n  - b\n\n", "        x", False, id="nested_8"),
        pytest.param("- a\n\n", "\tx", True, id="tab_1"),
        pytest.param("- a\n\n", "\t\tx", False, id="tab_2"),
        pytest.param("", "-     x", False, id="bullet_5_spaces"),
        pytest.param("", ">     x", False, id="quote_4_spaces"),
        pytest.param("- a\n\n段落\n\n", "    x", False, id="after_list"),
    ],
)
def test_lines_outside_code_when_indented(before: str, last: str, *, kept: bool) -> None:
    """字下げのコードブロックを、リスト項目の内容の開始位置から判定する（正常系）。"""
    # 準備
    markdown = before + last
    # 実行
    numbers = [number for number, _ in markdown_code.lines_outside_code(markdown)]
    # 検証
    assert (len(markdown.split("\n")) in numbers) is kept


@pytest.mark.parametrize(
    ("markdown", "expected"),
    [
        pytest.param("- a\n\n  ```\n  中\n  ```\n\n  後", [1, 7], id="list"),
        pytest.param("- a\n\n  ```\n  中\n段落", [1, 5], id="list_not_closed"),
        pytest.param("~~~\n```\n~~~\n後", [4], id="tilde"),
        pytest.param("<!--\n```\n-->\n\n段落", [1, 2, 3, 5], id="html_comment"),
        pytest.param("前\n\n```\n中\n\n後", [1], id="not_closed"),
    ],
)
def test_lines_outside_code_when_fence_in_block(markdown: str, expected: list[int]) -> None:
    """フェンスを開く行と閉じる行を、囲む要素に合わせて判定する（正常系）。"""
    # 実行
    result = [number for number, _ in markdown_code.lines_outside_code(markdown)]
    # 検証
    assert result == expected
