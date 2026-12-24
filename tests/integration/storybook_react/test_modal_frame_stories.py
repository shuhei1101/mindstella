"""部品設計『モーダルの土台.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from collections.abc import Callable

    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-modalframe--with-title",
    "shared-modalframe--with-close-button",
    "shared-modalframe--title-hidden",
    "shared-modalframe--narrow",
    "shared-modalframe--with-description",
    "shared-modalframe--return-focus",
    "shared-modalframe--return-focus-to",
    "shared-modalframe--return-focus-missing",
)

# 幅 390px の画面の大きさ
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 見出しの太さと、見出しの行の下の間・余白・区切りの線を返却する
_HEADER_JS = """(heading) => {
    const row = getComputedStyle(heading.parentElement);
    return {
        weight: getComputedStyle(heading).fontWeight,
        below: row.marginBottom,
        padding: row.paddingTop,
        line: row.borderBottomWidth,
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


def test_with_title(open_story: OpenStory) -> None:
    """見出しと中身を出し、閉じるボタンを出さない。見出しはモーダルの名前になり、太さは 600、行の下を 8px 空ける（正常系）。"""
    # 準備・実行
    dialog = open_story("shared-modalframe--with-title").get_by_role("dialog", name="ワークスペースの既定を書き換えますか")
    heading = dialog.get_by_role("heading", name="ワークスペースの既定を書き換えますか")
    # 検証
    expect(dialog).to_have_attribute("aria-modal", "true")
    expect(dialog).to_contain_text("モーダルの中身")
    expect(dialog.get_by_role("button")).to_have_count(0)
    assert dialog.get_attribute("aria-describedby") is None
    assert heading.evaluate(_HEADER_JS) == {"weight": "600", "below": "8px", "padding": "0px", "line": "0px"}


def test_with_close_button(open_story: OpenStory) -> None:
    """見出しの右に閉じるボタンを出し、行の下に区切りの線を引く。見出しの太さは 500、行の余白は 12px（正常系）。"""
    # 準備・実行
    dialog = open_story("shared-modalframe--with-close-button").get_by_role("dialog", name="変更履歴")
    heading = dialog.get_by_role("heading", name="変更履歴")
    close = dialog.get_by_role("button", name="変更履歴を閉じる")
    heading_box = heading.bounding_box()
    close_box = close.bounding_box()
    # 検証
    assert heading_box is not None
    assert close_box is not None
    assert close_box["x"] > heading_box["x"] + heading_box["width"]
    assert close.locator("svg").get_attribute("aria-hidden") == "true"
    assert heading.evaluate(_HEADER_JS) == {"weight": "500", "below": "0px", "padding": "12px", "line": "1px"}


def test_with_close_button_keyboard(open_story: OpenStory) -> None:
    """Tab はモーダルの中を巡り、背面へ移らない（正常系）。"""
    # 準備
    page = open_story("shared-modalframe--with-close-button")
    close = page.get_by_role("dialog", name="変更履歴").get_by_role("button", name="変更履歴を閉じる")
    expect(close).to_be_focused()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(close).to_be_focused()


def test_title_hidden(open_story: OpenStory) -> None:
    """見出しを読み上げにのみ残して中身のみを出し、開いたら見出しへフォーカスを移す（正常系）。"""
    # 準備・実行
    dialog = open_story("shared-modalframe--title-hidden").get_by_role("dialog", name="図の拡大")
    heading = dialog.get_by_role("heading", name="図の拡大")
    box = heading.bounding_box()
    # 検証
    expect(heading).to_be_focused()
    expect(dialog.get_by_text("モーダルの中身")).to_be_visible()
    expect(dialog.get_by_role("button")).to_have_count(0)
    assert box is not None
    assert (box["width"], box["height"]) == (1, 1)


def test_narrow(page: Page, open_story: OpenStory) -> None:
    """幅 390px で、`contentClassName` で幅を指定すると、左右に同じ余白を保つ（正常系）。"""
    # 準備
    page.set_viewport_size(NARROW_SIZE)
    # 実行
    dialog = open_story("shared-modalframe--narrow").get_by_role("dialog", name="録音を取り消しますか")
    box = dialog.bounding_box()
    # 検証
    assert box is not None
    assert box["x"] == pytest.approx(16.25, abs=0.5)
    assert box["width"] == pytest.approx(357.5, abs=0.5)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_with_description(open_story: OpenStory) -> None:
    """見出しの下に薄い文字の説明を出して下を 16px 空け、その下にボタンを並べる。読み上げの説明は説明のみで、ボタンの文言を含まない（正常系）。"""
    # 準備・実行
    page = open_story("shared-modalframe--with-description")
    dialog = page.get_by_role("dialog", name="録音を取り消しますか")
    description = dialog.get_by_text("話した内容は文字起こしせずに破棄します。", exact=True)
    description_box = description.bounding_box()
    button_box = dialog.get_by_role("button", name="録音を取り消す").bounding_box()
    # 検証
    expect(dialog).to_have_accessible_description("話した内容は文字起こしせずに破棄します。")
    expect(description).to_have_css("margin-bottom", "16px")
    expect(description).to_have_css("color", resolve_color(page, "--mantine-color-dimmed"))
    assert description_box is not None
    assert button_box is not None
    assert button_box["y"] >= description_box["y"] + description_box["height"]


def _press_close(page: Page) -> None:
    """モーダルの閉じるボタンを押す。"""
    page.get_by_role("dialog").get_by_role("button", name=re.compile("閉じる$")).click()


def _press_escape(page: Page) -> None:
    """Esc を押す。"""
    page.keyboard.press("Escape")


def _press_outside(page: Page) -> None:
    """外側の幕を押す。"""
    page.mouse.click(5, 5)


# モーダルを閉じる操作
CLOSE_ACTIONS = [
    pytest.param(_press_close, id="button"),
    pytest.param(_press_escape, id="escape"),
    pytest.param(_press_outside, id="outside"),
]


def _open_dialog(open_story: OpenStory, story: str) -> Page:
    """ストーリーを開き、`play` が開いたモーダルの中へフォーカスが移るまで待つ。"""
    page = open_story(story)
    expect(page.get_by_role("dialog").locator(":focus")).to_have_count(1)
    return page


@pytest.mark.parametrize("close", CLOSE_ACTIONS)
def test_return_focus(open_story: OpenStory, close: Callable[[Page], None]) -> None:
    """どの操作で閉じても、開いた「開く」のボタンへフォーカスを戻す（正常系）。"""
    # 準備
    page = _open_dialog(open_story, "shared-modalframe--return-focus")
    # 実行
    close(page)
    # 検証
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("button", name="開く")).to_be_focused()


@pytest.mark.parametrize("close", CLOSE_ACTIONS)
def test_return_focus_to(open_story: OpenStory, close: Callable[[Page], None]) -> None:
    """開いている間に「開く」のボタンを描かない画面では、閉じた後に描き直した「開く」へフォーカスを移す（正常系）。"""
    # 準備
    page = _open_dialog(open_story, "shared-modalframe--return-focus-to")
    expect(page.get_by_role("button", name="開く", include_hidden=True)).to_have_count(0)
    # 実行
    close(page)
    # 検証
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("button", name="開く")).to_be_focused()


@pytest.mark.parametrize("close", CLOSE_ACTIONS)
def test_return_focus_missing(open_story: OpenStory, close: Callable[[Page], None]) -> None:
    """開いている間に「開く」のボタンが無くなった画面では、閉じた後に `main` へフォーカスを移す（正常系）。"""
    # 準備
    page = _open_dialog(open_story, "shared-modalframe--return-focus-missing")
    # 実行
    close(page)
    # 検証
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.get_by_role("button", name="開く")).to_have_count(0)
    expect(page.locator("main")).to_be_focused()


def test_close_tooltip(open_story: OpenStory) -> None:
    """閉じるボタンのツールチップは、読み上げの名前によらず「閉じる（Esc）」（正常系）。"""
    # 準備・実行
    page = open_story("shared-modalframe--with-close-button")
    # 検証
    expect(page.get_by_role("button", name="変更履歴を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")
