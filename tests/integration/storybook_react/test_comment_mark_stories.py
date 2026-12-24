"""部品設計『コメントのマーカー.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import expect

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-commentmark--one",
    "shared-commentmark--two-digits",
    "shared-commentmark--overflow",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


@pytest.mark.parametrize(
    ("state", "shown", "spoken"),
    [
        pytest.param("one", "1", "コメント 1 件", id="one"),
        pytest.param("two-digits", "12", "コメント 12 件", id="two-digits"),
        pytest.param("overflow", "99+", "コメント 128 件", id="overflow"),
    ],
)
def test_count(open_story: OpenStory, state: str, shown: str, spoken: str) -> None:
    """吹き出しと件数を画面に出し、99 を超えると「99+」にする。読み上げと `title` は実数（正常系）。"""
    # 準備・実行
    page = open_story(f"shared-commentmark--{state}")
    mark = page.locator("#storybook-root > span")
    # 検証
    expect(mark.locator("[aria-hidden=true]:not(svg)")).to_have_text(shown)
    expect(mark.locator(".mantine-VisuallyHidden-root")).to_have_text(spoken)
    expect(mark).to_have_attribute("title", spoken)
    assert mark.locator("svg").get_attribute("aria-hidden") == "true"
    assert cast("object", mark.evaluate("e => e.tabIndex")) == -1


def test_one_pill(open_story: OpenStory) -> None:
    """ピルは --mantine-color-mark-line の縁と --mantine-color-mark-weak の面で描く（正常系）。"""
    # 準備・実行
    page = open_story("shared-commentmark--one")
    pill = page.get_by_title("コメント 1 件")
    style = cast("object", pill.evaluate("e => ({border: getComputedStyle(e).borderTopColor, background: getComputedStyle(e).backgroundColor})"))
    # 検証
    assert style == {"border": resolve_color(page, "--mantine-color-mark-line"), "background": resolve_color(page, "--mantine-color-mark-weak")}
