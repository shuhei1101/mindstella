"""部品設計『案の選択のマーカー.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import expect

from json_values import as_list

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-choicemark--default",
    "shared-choicemark--with-comment-mark",
)

# マーカーの高さ（px。コメントのマーカーと同じ 18px）
MARK_HEIGHT_PX = 18


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_default(open_story: OpenStory) -> None:
    """チェックのアイコンだけのピルを出し、「案を選択済み」は読み上げと `title` にだけ持つ。押す操作とフォーカスを持たない（正常系）。"""
    # 準備・実行
    page = open_story("shared-choicemark--default")
    mark = page.locator("#storybook-root > span")
    # 検証
    expect(mark).to_have_attribute("title", "案を選択済み")
    expect(mark.locator(".mantine-VisuallyHidden-root")).to_have_text("案を選択済み")
    assert mark.locator("svg").get_attribute("aria-hidden") == "true"
    assert cast("object", mark.evaluate("e => e.tabIndex")) == -1
    expect(mark.get_by_role("button")).to_have_count(0)
    box = mark.bounding_box()
    assert box is not None
    assert abs(box["height"] - MARK_HEIGHT_PX) <= 1


def test_with_comment_mark(open_story: OpenStory) -> None:
    """コメントのマーカーの前に並べ、高さ・縁・面の色がそろう（正常系）。"""
    # 準備・実行
    page = open_story("shared-choicemark--with-comment-mark")
    choice = page.get_by_title("案を選択済み")
    comments = page.get_by_title("コメント 3 件")
    # 検証
    styles = as_list(cast("object", page.evaluate(
        """() => [...document.querySelectorAll('#storybook-root [title]')].map((mark) => {
            const style = getComputedStyle(mark);
            return {height: mark.getBoundingClientRect().height, border: style.borderTopColor, background: style.backgroundColor};
        })"""
    )))
    assert len(styles) == 2
    assert styles[0] == styles[1]
    choice_box = choice.bounding_box()
    comments_box = comments.bounding_box()
    assert choice_box is not None
    assert comments_box is not None
    assert choice_box["x"] + choice_box["width"] <= comments_box["x"]
