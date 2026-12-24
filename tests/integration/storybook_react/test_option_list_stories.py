"""部品設計『案の一覧.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "features-detail-optionlist--not-chosen",
    "features-detail-optionlist--chosen",
    "features-detail-optionlist--sent",
    "features-detail-optionlist--long-text",
    "features-detail-optionlist--many",
    "features-detail-optionlist--in-diff",
    "features-detail-optionlist--in-diff-removed-later",
    "features-detail-optionlist--decided",
    "features-detail-optionlist--not-decided-rejected",
    "features-detail-optionlist--in-diff-decided",
    "features-detail-optionlist--narrow",
)

# 案のカード（案の中身の要素を子の行に持つ枠）
CARD = "div:has(> div > [data-key='options[{key}].content'])"

# 幅 390px の画面の大きさと、押す領域の縦横の下限・トグルと札の高さ（px）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}
TARGET_MIN_PX = 24
TOGGLE_HEIGHT_PX = 24


def _card(page: Page, key: str) -> Locator:
    """案の記号のカードを返却する。"""
    return page.locator(CARD.format(key=key))


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_not_chosen(open_story: OpenStory) -> None:
    """まだ選んでいない。どの案のカードの右上にも押していない「選択」のトグルを出し、推奨の案にはトグルと同じ高さの推奨の札と推奨理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--not-chosen")
    # 検証
    for key in ("A", "B"):
        toggle = page.get_by_role("button", name=f"案 {key} を選ぶ")
        expect(toggle).to_have_text("選択")
        expect(toggle).to_have_attribute("aria-pressed", "false")
    toggle_box = page.get_by_role("button", name="案 B を選ぶ").bounding_box()
    badge_box = _card(page, "B").get_by_text("推奨", exact=True).bounding_box()
    assert toggle_box is not None
    assert badge_box is not None
    assert abs(toggle_box["height"] - TOGGLE_HEIGHT_PX) <= 1
    assert abs(badge_box["height"] - toggle_box["height"]) <= 1
    expect(_card(page, "B").get_by_text("推奨理由", exact=True)).to_be_visible()
    expect(page.locator("[data-chosen]")).to_have_count(0)


def test_chosen(open_story: OpenStory) -> None:
    """案 B を選んだ（送信前）。トグルを押した状態にし、カードを破線の枠線で囲み、カードの高さは選ぶ前と同じ（正常系）。"""
    # 準備
    before = open_story("features-detail-optionlist--not-chosen")
    # 案の中身と利点・欠点の文字を描き終えてから測る
    expect(_card(before, "B").get_by_text("名前を付ける手間がかかる")).to_be_visible()
    height_before = _card(before, "B").bounding_box()
    # 実行
    page = open_story("features-detail-optionlist--chosen")
    card = _card(page, "B")
    expect(card.get_by_text("名前を付ける手間がかかる")).to_be_visible()
    # 検証
    toggle = page.get_by_role("button", name="案 B を選んでいます（未送信）")
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(toggle).to_be_enabled()
    expect(card).to_have_css("outline-style", "dashed")
    expect(page.get_by_role("button", name="案 A を選ぶ")).to_have_attribute("aria-pressed", "false")
    height_after = card.bounding_box()
    assert height_before is not None
    assert height_after is not None
    assert abs(height_after["height"] - height_before["height"]) <= 1


def test_chosen_toggle(open_story: OpenStory) -> None:
    """選んだ案のトグルをもう一度押すと選択を取り消し、別の案のトグルを押すと選び直す（正常系）。"""
    # 準備
    page = open_story("features-detail-optionlist--chosen")
    # 実行（選び直す）
    page.get_by_role("button", name="案 A を選ぶ").click()
    # 検証
    expect(page.get_by_role("button", name="案 A を選んでいます（未送信）")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-chosen]")).to_have_count(1)
    # 実行（取り消す）
    page.get_by_role("button", name="案 A を選んでいます（未送信）").click()
    # 検証
    expect(page.locator("[data-chosen]")).to_have_count(0)


def test_sent(open_story: OpenStory) -> None:
    """送信済み。カードを実線の枠線で囲み、トグルを押した状態のまま押せなくし、AI の採用の札と見分けられる（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--sent")
    card = _card(page, "B")
    # 検証
    toggle = page.get_by_role("button", name="案 B を選んでいます（送信済み）")
    expect(toggle).to_be_disabled()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(card).to_have_css("outline-style", "solid")
    expect(card.get_by_text("採用", exact=True)).to_have_count(0)
    expect(page.get_by_role("button", name="案 A を選ぶ")).to_be_enabled()


def test_long_text(open_story: OpenStory) -> None:
    """案の中身が長い。文字はトグルの左で折り返し、トグルを押し出さない（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--long-text")
    card = _card(page, "A")
    # 検証
    assert card.evaluate("e => e.scrollWidth <= e.clientWidth")
    toggle = page.get_by_role("button", name="案 A を選んでいます（未送信）")
    expect(toggle).to_be_in_viewport()
    toggle_box = toggle.bounding_box()
    card_box = card.bounding_box()
    assert toggle_box is not None
    assert card_box is not None
    assert toggle_box["x"] + toggle_box["width"] <= card_box["x"] + card_box["width"]


def test_many(open_story: OpenStory) -> None:
    """案が 5 つで案 C を選んだ。カードを縦に並べ、選んだカードだけを枠線で囲む（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--many")
    # 検証
    expect(page.locator("[data-chosen]")).to_have_count(1)
    expect(page.get_by_role("button", name="案 C を選んでいます（未送信）")).to_be_visible()
    top_a = _card(page, "A").bounding_box()
    top_e = _card(page, "E").bounding_box()
    assert top_a is not None
    assert top_e is not None
    assert top_a["y"] < top_e["y"]


def test_decided(open_story: OpenStory) -> None:
    """決定済み。採用・不採用の札を出し、「選択」のトグルを出さない（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--decided")
    # 検証
    expect(_card(page, "B").get_by_text("採用", exact=True)).to_be_visible()
    expect(_card(page, "A").get_by_text("不採用", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name=re.compile("^案 [AB] を選"))).to_have_count(0)


def test_not_decided_rejected(open_story: OpenStory) -> None:
    """未決定で、どの案の `adopted` も偽。どの案のカードにも「不採用」の札を出さず、「選択」のトグルを出す（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--not-decided-rejected")
    # 検証
    for key in ("A", "B"):
        expect(page.get_by_role("button", name=f"案 {key} を選ぶ")).to_be_visible()
    expect(page.get_by_text("不採用", exact=True)).to_have_count(0)


def test_in_diff_decided(open_story: OpenStory) -> None:
    """差分の表示の間で、未決定から決定済みに変わり、案 B を採用した。案ごとに、前の値の値なしと今の値「不採用」「採用」を並べ、「選択」のトグルを出さない（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--in-diff-decided")
    # 検証
    for key, result in (("A", "不採用"), ("B", "採用")):
        badge = _card(page, key).locator(".df-kv").filter(has=page.locator("ins.df-now", has_text=re.compile(f"^今の値: {result}$")))
        expect(badge).to_have_count(1)
        expect(badge.locator("del.df-was")).not_to_contain_text("採用")
    expect(page.get_by_role("button", name=re.compile("^案 [AB] を選"))).to_have_count(0)


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。画面を横にスクロールさせず、「選択」のトグルの押す領域を縦横 24px 以上に保つ（正常系）。"""
    # 準備
    page = open_story("features-detail-optionlist--narrow")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    # 検証
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
    for name in ("案 A を選ぶ", "案 B を選んでいます（未送信）"):
        box = page.get_by_role("button", name=name).bounding_box()
        assert box is not None
        assert min(box["width"], box["height"]) >= TARGET_MIN_PX


def test_in_diff(open_story: OpenStory) -> None:
    """差分の表示の間で、今も未決定。前の値と今の値を並べたまま、案のカードの右上に「選択」のトグルを出し、選べる（正常系）。"""
    # 準備
    page = open_story("features-detail-optionlist--in-diff")
    # 検証（前の値を並べたまま、どのカードにもトグルがある）
    expect(_card(page, "B").get_by_text("列の見出しで指す")).to_be_visible()
    for key in ("A", "B"):
        expect(page.get_by_role("button", name=f"案 {key} を選ぶ")).to_be_visible()
    # 実行
    page.get_by_role("button", name="案 B を選ぶ").click()
    # 検証
    expect(page.get_by_role("button", name=re.compile(r"^案 B を選んでいます"))).to_have_attribute("aria-pressed", "true")


def test_in_diff_removed_later(open_story: OpenStory) -> None:
    """差分の表示の間で、比べている時点の後に案 B を削除した。今の案にある A にだけ「選択」のトグルを出す（正常系）。"""
    # 準備・実行
    page = open_story("features-detail-optionlist--in-diff-removed-later")
    # 検証
    expect(page.get_by_role("button", name="案 A を選ぶ")).to_be_visible()
    expect(page.get_by_role("button", name=re.compile(r"^案 B を選"))).to_have_count(0)
