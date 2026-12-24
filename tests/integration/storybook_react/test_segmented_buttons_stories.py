"""部品設計『切り替えのボタンの組.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import expect

from json_values import as_str

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-segmentedbuttons--filled",
    "shared-segmentedbuttons--outline",
    "shared-segmentedbuttons--focus-on-other",
    "shared-segmentedbuttons--with-count",
)

# 要素の面の色を返却する
_BACKGROUND_JS = "e => getComputedStyle(e).backgroundColor"

# ボタンの幅と高さを返却する
_SIZES_JS = "items => items.map((e) => [e.getBoundingClientRect().width, e.getBoundingClientRect().height])"

# ボタンの文字の太さを返却する
_WEIGHTS_JS = "items => items.map((e) => getComputedStyle(e).fontWeight)"


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_filled(open_story: OpenStory) -> None:
    """アイコンつきの 3 つを幅 96px・高さ 24px で並べ、選んでいるボタンのみを `aria-pressed`・選択の面・太字で示す。組は `label` で読み上げる（正常系）。"""
    # 準備・実行
    page = open_story("shared-segmentedbuttons--filled")
    group = page.get_by_role("group", name="表示形式")
    buttons = group.get_by_role("button")
    # 検証
    expect(buttons).to_have_text(["カード", "ボード", "表"])
    expect(buttons.locator("svg[aria-hidden=true]")).to_have_count(3)
    assert cast("object", buttons.evaluate_all("items => items.map((e) => e.getAttribute('aria-pressed'))")) == ["true", "false", "false"]
    assert cast("object", buttons.evaluate_all("items => items.map((e) => e.dataset.view)")) == ["cards", "board", "table"]
    assert cast("object", buttons.evaluate_all(_SIZES_JS)) == [[96, 24], [96, 24], [96, 24]]
    assert cast("object", buttons.evaluate_all(_WEIGHTS_JS)) == ["500", "400", "400"]
    assert cast("object", group.evaluate(_BACKGROUND_JS)) == resolve_color(page, "--mantine-color-muted")
    assert cast("object", buttons.first.evaluate(_BACKGROUND_JS)) == resolve_color(page, "--mantine-color-tab-selected")


def test_filled_hover(open_story: OpenStory) -> None:
    """選んでいないボタンはホバーで面の色が変わり、選んでいるボタンは変わらない（正常系）。"""
    # 準備
    page = open_story("shared-segmentedbuttons--filled")
    group = page.get_by_role("group", name="表示形式")
    selected = group.get_by_role("button", name="カード")
    other = group.get_by_role("button", name="ボード")
    # 実行
    other.hover()
    other_hovered = cast("object", other.evaluate(_BACKGROUND_JS))
    selected.hover()
    selected_hovered = cast("object", selected.evaluate(_BACKGROUND_JS))
    # 検証
    assert other_hovered == resolve_color(page, "--mantine-color-default")
    assert selected_hovered == resolve_color(page, "--mantine-color-tab-selected")


def test_filled_keyboard(open_story: OpenStory) -> None:
    """Tab で各ボタンに順に届く（正常系）。"""
    # 準備
    page = open_story("shared-segmentedbuttons--filled")
    group = page.get_by_role("group", name="表示形式")
    # 実行・検証
    page.keyboard.press("Tab")
    expect(group.get_by_role("button", name="カード")).to_be_focused()
    page.keyboard.press("Tab")
    expect(group.get_by_role("button", name="ボード")).to_be_focused()
    page.keyboard.press("Tab")
    expect(group.get_by_role("button", name="表")).to_be_focused()


def test_outline(open_story: OpenStory) -> None:
    """`outline` は文字のみの 2 つを既定の面に並べ、選んでいるボタンをマーカーの色の薄い面と太字で示し、ホバーで変えない（正常系）。"""
    # 準備
    page = open_story("shared-segmentedbuttons--outline")
    group = page.get_by_role("group", name="本文の差分の見せ方")
    buttons = group.get_by_role("button")
    # 実行
    buttons.first.hover()
    # 検証
    expect(buttons).to_have_text(["描いた結果", "原文の差分"])
    expect(buttons.locator("svg")).to_have_count(0)
    expect(buttons.first).to_have_attribute("aria-pressed", "true")
    assert cast("object", buttons.evaluate_all(_WEIGHTS_JS)) == ["500", "400"]
    assert cast("object", buttons.evaluate_all("items => items.map((e) => e.getBoundingClientRect().height)")) == [28, 28]
    assert cast("object", group.evaluate(_BACKGROUND_JS)) == resolve_color(page, "--mantine-color-default")
    assert cast("object", buttons.first.evaluate(_BACKGROUND_JS)) == resolve_color(page, "--mantine-color-mark-weak")


def test_focus_on_other(open_story: OpenStory) -> None:
    """選んでいないボタンにキーボードのフォーカスがあるとき、マーカーの色の 2px の輪を出し、選んでいるボタンは変えない（正常系）。"""
    # 準備・実行
    page = open_story("shared-segmentedbuttons--focus-on-other")
    group = page.get_by_role("group", name="表示形式")
    other = group.get_by_role("button", name="ボード")
    # 検証
    expect(other).to_be_focused()
    expect(group.get_by_role("button", name="カード")).to_have_attribute("aria-pressed", "true")
    expect(other).to_have_css("outline-width", "2px")
    expect(other).to_have_css("outline-style", "solid")
    expect(other).to_have_css("outline-color", resolve_color(page, "--mantine-color-mark"))


def test_with_count(open_story: OpenStory) -> None:
    """文字の右に件数を等幅の文字で出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-segmentedbuttons--with-count")
    buttons = page.get_by_role("group", name="スレッドの状態で絞る").get_by_role("button")
    counts = buttons.locator("span")
    # 検証
    expect(buttons).to_have_text(["オープン128", "クローズ12", "すべて140"])
    expect(counts).to_have_text(["128", "12", "140"])
    assert "JetBrains Mono" in as_str(cast("object", counts.first.evaluate("e => getComputedStyle(e).fontFamily")))
