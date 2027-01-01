"""部品設計『押せない理由を出すボタン.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# ボタンの読み上げの名前
LABEL = "一覧で場所を表示する"

# 出しているツールチップ
SHOWN_TOOLTIP = "[data-tooltip-layer]:popover-open"


def test_enabled(open_story: OpenStory) -> None:
    """押せる。アイコンのみのボタンを `label` で読み上げ、キーボードで移ると、ツールチップに `label` を出す（正常系）。"""
    # 準備
    page = open_story("shared-reasonbutton--enabled")
    button = page.get_by_role("button", name=LABEL)
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(button).to_be_focused()
    expect(button).to_have_text("")
    expect(button).not_to_have_attribute("aria-disabled", "true")
    expect(button).to_have_accessible_description("")
    expect(button).to_have_css("opacity", "1")
    expect(page.locator(SHOWN_TOOLTIP)).to_have_text(LABEL)


def test_disabled(open_story: OpenStory) -> None:
    """押せない。`disabled` ではなく `aria-disabled` にして薄く・押せないカーソルで出し、理由を読み上げの説明で伝える（正常系）。"""
    # 準備・実行
    page = open_story("shared-reasonbutton--disabled")
    button = page.get_by_role("button", name=LABEL)
    # 検証
    expect(button).to_have_attribute("aria-disabled", "true")
    assert button.get_attribute("disabled") is None
    expect(button).to_have_accessible_description("表示しない種類のため、一覧で場所を表示できません。")
    expect(button).to_have_css("opacity", "0.5")
    expect(button).to_have_css("cursor", "not-allowed")


def test_disabled_focused(open_story: OpenStory) -> None:
    """押せない間もキーボードで移れ、フォーカスの輪と、理由のツールチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-reasonbutton--disabled-focused")
    assert_play_succeeded(page)
    button = page.get_by_role("button", name=LABEL)
    # 検証
    expect(button).to_be_focused()
    expect(button).to_have_css("outline-style", "solid")
    expect(page.locator(SHOWN_TOOLTIP)).to_have_text("絞り込みで一覧から除外されているため、一覧で場所を表示できません。")
