"""部品設計『詳細の見出しのタブの切り替え.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, expect

from json_values import as_strs

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 位置を比べるときに許可する誤差（ピクセル。小数の丸め）
POSITION_TOLERANCE_PX = 1

# ボタンの読み上げの名前を、並びの順に返却する
NAMES_JS = "(buttons) => buttons.map((button) => button.getAttribute('aria-label'))"


def _group(page: Page) -> Locator:
    """切り替えのボタンの組を返却する。"""
    return page.get_by_role("group", name="詳細の表示")


def _names(page: Page) -> list[str]:
    """ボタンの読み上げの名前を、並びの順に返却する。"""
    return as_strs(cast("object", _group(page).get_by_role("button").evaluate_all(NAMES_JS)))


def _badge(page: Page) -> Locator:
    """件数のバッジ（読み上げから除外する要素）を返却する。"""
    return _group(page).locator("button span[aria-hidden='true']")


def _assert_pressed(page: Page, name: str) -> None:
    """指定した 1 つのボタンのみが押した状態であることを確認する。"""
    pressed = _group(page).get_by_role("button", pressed=True)
    expect(pressed).to_have_count(1)
    expect(pressed).to_have_accessible_name(name)


def test_main(open_story: OpenStory) -> None:
    """本文を選んでいる。本文・関連・コメントをアイコンのみで並べ、0 件のコメントにバッジを出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailtabswitch--main")
    # 検証
    assert _names(page) == ["本文", "関連", "コメント"]
    expect(_group(page).get_by_role("button")).to_have_text(["", "", ""])
    _assert_pressed(page, "本文")
    expect(_badge(page)).to_have_count(0)


def test_comment_count(open_story: OpenStory) -> None:
    """コメントを選んでいる。「3」のバッジをアイコンの右上の内側に重ね、ボタンの外へ広げない（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailtabswitch--comment-count")
    # 検証
    _assert_pressed(page, "コメント（3 件）")
    expect(_badge(page)).to_have_text("3")
    button, badge = _group(page).get_by_role("button", pressed=True).bounding_box(), _badge(page).bounding_box()
    assert button is not None
    assert badge is not None
    assert abs(badge["y"] - button["y"]) <= POSITION_TOLERANCE_PX
    assert abs((badge["x"] + badge["width"]) - (button["x"] + button["width"])) <= POSITION_TOLERANCE_PX
    assert badge["x"] >= button["x"] - POSITION_TOLERANCE_PX
    assert badge["y"] + badge["height"] <= button["y"] + button["height"] + POSITION_TOLERANCE_PX


@pytest.mark.parametrize(
    ("state", "name", "badge"),
    [
        pytest.param("shared-detailtabswitch--max-count", "コメント（99 件）", "99", id="max"),
        pytest.param("shared-detailtabswitch--over-count", "コメント（100 件）", "99+", id="over"),
    ],
)
def test_count_limit(open_story: OpenStory, state: str, name: str, badge: str) -> None:
    """バッジは 99 件まで数字を出し、100 件以上は「99+」にする。読み上げの名前は実数にする（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    expect(_badge(page)).to_have_text(badge)
    expect(_group(page).get_by_role("button", name=name, exact=True)).to_be_visible()


def test_without_comments(open_story: OpenStory) -> None:
    """配る書き出し。コメントのボタンを出さず、選んでいる関連を押した状態にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailtabswitch--without-comments")
    # 検証
    assert _names(page) == ["本文", "関連"]
    _assert_pressed(page, "関連")


def test_two_tabs(open_story: OpenStory) -> None:
    """CLAUDE.md のペイン。関連のボタンを出さず、本文とコメントを並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailtabswitch--two-tabs")
    # 検証
    assert _names(page) == ["本文", "コメント（1 件）"]
    _assert_pressed(page, "本文")
