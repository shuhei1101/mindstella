"""部品設計『詳細の履歴の戻る・進む.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, expect

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 2 つのボタンの読み上げの名前
BACK = "前の項目へ戻る"
FORWARD = "次の項目へ進む"

# 押せない理由
NO_BACK = "前の項目はありません"
NO_FORWARD = "次の項目はありません"

# 2 つのボタンが、ストーリーの根の直下に並んでいるか（囲む要素を持たないか）
DIRECT_CHILDREN_JS = "(buttons) => buttons.map((button) => button.parentElement.id)"


def _assert_button(page: Page, *, name: str, reason: str | None) -> None:
    """ボタンが、理由があれば押せない見た目で理由を伝え、無ければ押せる見た目であることを確認する。"""
    button = page.get_by_role("button", name=name)
    assert button.get_attribute("aria-disabled") == (None if reason is None else "true")
    expect(button).to_have_attribute("data-tooltip", reason or name)
    expect(button).to_have_accessible_description(reason or "")


@pytest.mark.parametrize(
    ("state", "back_reason", "forward_reason"),
    [
        pytest.param("shared-historynav--both", None, None, id="both"),
        pytest.param("shared-historynav--first", NO_BACK, None, id="first"),
        pytest.param("shared-historynav--last", None, NO_FORWARD, id="last"),
        pytest.param("shared-historynav--single", NO_BACK, NO_FORWARD, id="single"),
    ],
)
def test_state(open_story: OpenStory, state: str, back_reason: str | None, forward_reason: str | None) -> None:
    """履歴の途中・先頭・末尾・1 件のみで、移れない向きのボタンのみを押せない見た目にし、理由を出す（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    _assert_button(page, name=BACK, reason=back_reason)
    _assert_button(page, name=FORWARD, reason=forward_reason)


def test_both_when_layout(open_story: OpenStory) -> None:
    """`←` と `→` をこの順に並べ、2 つのボタンを囲む要素を持たない（正常系）。"""
    # 準備・実行
    page = open_story("shared-historynav--both")
    buttons = page.get_by_role("button")
    # 検証
    expect(buttons).to_have_text(["←", "→"])
    assert cast("object", buttons.evaluate_all(DIRECT_CHILDREN_JS)) == ["storybook-root", "storybook-root"]


def test_single_when_keyboard(open_story: OpenStory) -> None:
    """押せない間も、Tab で 2 つのボタンに順に移れる（正常系）。"""
    # 準備
    page = open_story("shared-historynav--single")
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.get_by_role("button", name=BACK)).to_be_focused()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.get_by_role("button", name=FORWARD)).to_be_focused()
