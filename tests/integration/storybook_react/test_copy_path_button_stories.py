"""部品設計『パスのコピーのボタン.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import ViewportSize, expect

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-copypathbutton--idle",
    "shared-copypathbutton--copied",
    "shared-copypathbutton--failed",
    "shared-copypathbutton--failed-long-path",
    "shared-copypathbutton--focused",
)

# ボタンの読み上げ名（ストーリーの label）
BUTTON_NAME = "パスをコピー"

# ストーリーの既定のパス
STORY_PATH = "/home/user/ws/.mindstella/docs/A-1.mark.md"

# 書き込めなかったときの文
FAILED_MESSAGE = "パスをコピーできませんでした。下のパスを選んでコピーしてください。"

# ポップオーバーの右端が画面の幅に収まっているか
DIALOG_WITHIN_VIEWPORT_JS = "() => document.querySelector('[role=dialog]').getBoundingClientRect().right <= innerWidth"


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_idle(open_story: OpenStory) -> None:
    """待機は、読み上げの名前と title を label にし、アイコンを読み上げから除く（正常系）。"""
    # 準備・実行
    page = open_story("shared-copypathbutton--idle")
    # 検証
    button = page.get_by_role("button", name=BUTTON_NAME)
    expect(button).to_have_attribute("data-tooltip", BUTTON_NAME)
    expect(button.locator("svg")).to_have_attribute("aria-hidden", "true")
    box = button.bounding_box()
    assert box is not None
    assert box["width"] >= 24
    assert box["height"] >= 24


def test_copied(open_story: OpenStory) -> None:
    """コピーできたら、title を「コピーしました」にして読み上げ、文字の通知とポップオーバーは出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-copypathbutton--copied")
    # 検証
    button = page.get_by_role("button", name=BUTTON_NAME)
    expect(button).to_have_attribute("data-tooltip", "コピーしました")
    expect(page.get_by_role("status")).to_have_text("コピーしました")
    expect(page.get_by_role("alert")).to_have_count(0)


def test_failed(open_story: OpenStory) -> None:
    """書き込めなかったら、警告の文と全文を選んだ状態のパスの入力欄をポップオーバーに出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-copypathbutton--failed")
    # 検証
    expect(page.get_by_role("alert")).to_have_text(FAILED_MESSAGE)
    dialog = page.get_by_role("dialog", name=FAILED_MESSAGE)
    field = dialog.get_by_role("textbox", name=BUTTON_NAME)
    expect(field).to_have_value(STORY_PATH)
    expect(field).to_be_focused()
    expect(field).to_have_attribute("readonly", "")
    selected = cast("object", field.evaluate("(el) => [el.selectionStart, el.selectionEnd]"))
    assert selected == [0, len(STORY_PATH)]


def test_failed_when_escape(open_story: OpenStory) -> None:
    """ポップオーバーの間に Esc を押すと閉じて、フォーカスがボタンへ戻る（正常系）。"""
    # 準備
    page = open_story("shared-copypathbutton--failed")
    expect(page.get_by_role("alert")).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.get_by_role("alert")).to_have_count(0)
    expect(page.get_by_role("button", name=BUTTON_NAME)).to_be_focused()


@pytest.mark.parametrize(
    "viewport",
    [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_failed_long_path(open_story: OpenStory, viewport: ViewportSize) -> None:
    """長いパスでも、ポップオーバーは画面の幅を超えない（正常系）。"""
    # 準備
    page = open_story("shared-copypathbutton--failed-long-path")
    # 実行
    page.set_viewport_size(viewport)
    # 検証
    dialog = page.get_by_role("dialog", name=FAILED_MESSAGE)
    expect(dialog).to_be_visible()
    # 幅を変えた直後は変える前の位置に残るため、位置を求め直すまで待ってから測る
    page.wait_for_function(DIALOG_WITHIN_VIEWPORT_JS)
    box = dialog.bounding_box()
    assert box is not None
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= viewport["width"]


def test_focused(open_story: OpenStory) -> None:
    """キーボードで移ると、ボタンにフォーカスが移り、フォーカスの輪を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-copypathbutton--focused")
    # 検証
    button = page.get_by_role("button", name=BUTTON_NAME)
    expect(button).to_be_focused()
    assert cast("object", button.evaluate("(el) => getComputedStyle(el).outlineStyle")) != "none"
