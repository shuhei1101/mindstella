"""部品設計『枠線つきの札.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import expect

from json_values import as_dict, as_float

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-outlinebadge--icon-and-text",
    "shared-outlinebadge--text-only",
    "shared-outlinebadge--icon-only",
    "shared-outlinebadge--pill",
    "shared-outlinebadge--pill-icon-only",
    "shared-outlinebadge--plain-icon-only",
    "shared-outlinebadge--medium",
    "shared-outlinebadge--custom-properties",
)

# ストーリーの札
BADGE = "#storybook-root > [data-shape]"

# 読み上げにのみ残す文字
SPOKEN = ".mantine-VisuallyHidden-root"

# 札の大きさ・枠線・余白・角の丸み・文字と、アイコンの幅を返却する
_BADGE_JS = """(badge) => {
    const style = getComputedStyle(badge);
    const box = badge.getBoundingClientRect();
    return {
        width: box.width,
        height: box.height,
        line: style.borderTopStyle,
        border: style.borderTopWidth,
        inheritsColor: style.borderTopColor === style.color,
        padding: style.paddingLeft,
        radius: parseFloat(style.borderTopLeftRadius),
        font: style.fontSize,
        wrap: style.whiteSpace,
        shrink: style.flexShrink,
        icon: badge.querySelector('svg')?.getBoundingClientRect().width ?? null,
    };
}"""


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_icon_and_text(open_story: OpenStory) -> None:
    """アイコンと文字を、角の小さい枠に入れて並べる。文字は折り返さず、札の幅を縮めない。アイコンは読み上げに出さず、フォーカスも受けない（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--icon-and-text").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_text("取り下げ")
    assert badge.get_attribute("title") is None
    assert badge.locator("svg").get_attribute("aria-hidden") == "true"
    assert cast("object", badge.evaluate("e => e.tabIndex")) == -1
    assert (shape["line"], shape["border"], shape["inheritsColor"]) == ("solid", "1px", True)
    assert (shape["padding"], shape["radius"], shape["icon"]) == ("4px", 4, 12)
    assert (shape["wrap"], shape["shrink"]) == ("nowrap", "0")


def test_text_only(open_story: OpenStory) -> None:
    """文字のみを枠に入れ、アイコンを出さない（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--text-only").locator(BADGE)
    # 検証
    expect(badge).to_have_text("外部の変更")
    expect(badge.locator("svg")).to_have_count(0)
    assert as_dict(cast("object", badge.evaluate(_BADGE_JS)))["border"] == "1px"


def test_icon_only(open_story: OpenStory) -> None:
    """アイコンのみの角の札は幅 20px・高さ 18px で、文字は読み上げと `title` に残す（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--icon-only").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_attribute("title", "保存待ち")
    expect(badge.locator(SPOKEN)).to_have_text("保存待ち")
    assert (shape["width"], shape["height"], shape["icon"]) == (20, 18, 12)


def test_pill(open_story: OpenStory) -> None:
    """丸い札は高さ 18px で、画面の文字「99+」を読み上げに出さず、読み上げと `title` は「コメント 128 件」にする（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--pill").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge.locator("[aria-hidden=true]:not(svg)")).to_have_text("99+")
    expect(badge.locator(SPOKEN)).to_have_text("コメント 128 件")
    expect(badge).to_have_attribute("title", "コメント 128 件")
    assert (shape["height"], shape["padding"]) == (18, "6px")
    assert as_float(shape["radius"]) >= 9


def test_pill_icon_only(open_story: OpenStory) -> None:
    """アイコンのみの丸い札は、文字のある丸い札と高さがそろう（正常系）。"""
    # 準備
    pill = as_dict(cast("object", open_story("shared-outlinebadge--pill").locator(BADGE).evaluate(_BADGE_JS)))
    # 実行
    badge = open_story("shared-outlinebadge--pill-icon-only").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_attribute("title", "案を選択済み")
    expect(badge.locator(SPOKEN)).to_have_text("案を選択済み")
    assert shape["height"] == pill["height"]
    assert as_float(shape["radius"]) >= 9


def test_plain_icon_only(open_story: OpenStory) -> None:
    """枠と余白を持たないアイコンのみを出し、文字は読み上げと `title` に残す（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--plain-icon-only").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_attribute("title", "変更")
    expect(badge.locator(SPOKEN)).to_have_text("変更")
    assert (shape["border"], shape["padding"], shape["width"], shape["icon"]) == ("0px", "0px", 12, 12)


def test_medium(open_story: OpenStory) -> None:
    """詳細パネルのタイトルの横の大きさは、一覧の大きさより文字と高さが大きい（正常系）。"""
    # 準備
    small = as_dict(cast("object", open_story("shared-outlinebadge--icon-and-text").locator(BADGE).evaluate(_BADGE_JS)))
    # 実行
    badge = open_story("shared-outlinebadge--medium").locator(BADGE)
    medium = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_text("取り下げ")
    assert (small["font"], medium["font"]) == ("12px", "13px")
    assert as_float(medium["height"]) > as_float(small["height"])


def test_custom_properties(open_story: OpenStory) -> None:
    """CSS カスタムプロパティで、枠を破線、高さを 20px、余白を 6px、アイコンを 11px に変える（正常系）。"""
    # 準備・実行
    badge = open_story("shared-outlinebadge--custom-properties").locator(BADGE)
    shape = as_dict(cast("object", badge.evaluate(_BADGE_JS)))
    # 検証
    expect(badge).to_have_text("レビュー中")
    assert (shape["line"], shape["height"], shape["padding"], shape["icon"]) == ("dashed", 20, "6px", 11)
