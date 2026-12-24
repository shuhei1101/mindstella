"""部品設計『重なった ID の通知.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import ViewportSize, expect

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-duplicateidnotice--single",
    "shared-duplicateidnotice--multiple",
    "shared-duplicateidnotice--narrow",
    "shared-duplicateidnotice--narrow-expanded",
)

# 幅 390px の画面の大きさ
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_single(open_story: OpenStory) -> None:
    """重なった ID が 1 件。見出しと、種類・ID のリンク・片方の ID を変更する案内を出す（正常系）。"""
    # 準備・実行
    notice = open_story("shared-duplicateidnotice--single").get_by_role("alert")
    # 検証
    assert " ".join(notice.inner_text().split()) == (
        "同じ ID の項目が 2 件あります ほかのセッションの書き込みで、検討事項 D-12 が重なりました。片方の ID を変更してください。"
    )
    expect(notice.get_by_role("link", name="D-12")).to_have_attribute("href", "#id=D-12")
    expect(notice.get_by_role("button", name="通知を閉じる")).to_be_visible()


def test_multiple(open_story: OpenStory) -> None:
    """重なった ID が 3 件。ID のリンクを「、」で並べ、ID の途中で折り返さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-duplicateidnotice--multiple")
    notice = page.get_by_role("alert")
    # 検証
    assert notice.get_by_role("link").all_inner_texts() == ["D-12", "T-3", "N-8"]
    expect(notice).to_contain_text("検討事項 D-12、タスク T-3、メモ N-8")
    assert notice.get_by_role("link").evaluate_all("links => links.map((a) => a.getClientRects().length)") == [1, 1, 1]


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。本文を 1 行に折りたたみ、開閉のボタンと閉じるボタンを右に残し、横にはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-duplicateidnotice--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    notice = page.get_by_role("alert")
    # 検証
    notice_box = notice.bounding_box()
    close_box = notice.get_by_role("button", name="通知を閉じる").bounding_box()
    link_box = notice.get_by_role("link", name="D-12").bounding_box()
    assert notice_box is not None
    assert close_box is not None
    assert link_box is not None
    assert notice_box["x"] + notice_box["width"] <= NARROW_SIZE["width"]
    assert close_box["x"] > link_box["x"]
    assert close_box["y"] <= notice_box["y"] + notice_box["height"] / 2
    text = notice.locator("[data-part=band-text]")
    assert text.evaluate("e => getComputedStyle(e).webkitLineClamp === '1' && e.scrollHeight > e.clientHeight")
    toggle = notice.get_by_role("button", name="通知の全文を表示")
    expect(toggle).to_be_visible()
    toggle_box = toggle.bounding_box()
    assert toggle_box is not None
    assert toggle_box["x"] < close_box["x"]
    assert toggle_box["x"] + toggle_box["width"] <= NARROW_SIZE["width"]


def test_narrow_expanded(open_story: OpenStory) -> None:
    """幅 390px で本文の全文を開いた。本文を折り返し、開閉のボタンで 1 行に戻す（正常系）。"""
    # 準備
    page = open_story("shared-duplicateidnotice--narrow-expanded")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    notice = page.get_by_role("alert")
    text = notice.locator("[data-part=band-text]")
    notice.get_by_role("button", name="通知の全文を表示").click()
    collapse = notice.get_by_role("button", name="通知を折りたたむ")
    expect(collapse).to_have_attribute("aria-expanded", "true")
    # 検証
    assert text.evaluate("e => e.scrollHeight <= e.clientHeight")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    # 実行
    collapse.click()
    # 検証
    expect(notice.get_by_role("button", name="通知の全文を表示")).to_have_attribute("aria-expanded", "false")
    assert text.evaluate("e => getComputedStyle(e).webkitLineClamp === '1'")
