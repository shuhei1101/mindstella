"""部品設計『通知のバーの本文の折りたたみ.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from json_values import as_dict, as_float

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-bandfold--wide",
    "shared-bandfold--folded",
    "shared-bandfold--expanded",
    "shared-bandfold--short",
    "shared-bandfold--long-word",
)

# 幅 390px の画面の大きさ
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 幅 1280px の画面の大きさ
WIDE_SIZE: ViewportSize = {"width": 1280, "height": 800}

# 本文の要素
TEXT = "[data-part=band-text]"

# 本文の 1 行に切っているか・中身が見えている高さを超えているか・末尾の省略・行の数を返却する
_TEXT_JS = """e => {
  const style = getComputedStyle(e);
  return {
    clamped: style.webkitLineClamp === '1',
    overflows: e.scrollHeight > e.clientHeight,
    lines: Math.round(e.getBoundingClientRect().height / parseFloat(style.lineHeight)),
  };
}"""


def _open(open_story: OpenStory, state: str, size: ViewportSize) -> Page:
    """ストーリーを指定の大きさで開く。"""
    page = open_story(f"shared-bandfold--{state}")
    page.set_viewport_size(size)
    page.wait_for_function(f"innerWidth === {size['width']}")
    return page


def _inside(page: Page, name: str) -> bool:
    """名前のボタンが本文の右にあり、画面の幅に収まっているかを返却する。"""
    text = page.locator(TEXT).bounding_box()
    button = page.get_by_role("button", name=name).bounding_box()
    assert text is not None
    assert button is not None
    return button["x"] >= text["x"] + text["width"] - 1 and button["x"] + button["width"] <= NARROW_SIZE["width"]


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_wide(open_story: OpenStory) -> None:
    """幅 1280px で長い本文。折りたたまずに折り返し、開閉のボタンを出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "wide", WIDE_SIZE)
    measured = as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))
    # 検証
    assert measured["clamped"] is False
    assert measured["overflows"] is False
    expect(page.get_by_role("button")).to_have_count(0)


def test_folded(open_story: OpenStory) -> None:
    """幅 390px で 1 行に収まらない本文。1 行にして末尾を省略し、本文の右に「通知の全文を表示」の開閉のボタンを出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "folded", NARROW_SIZE)
    toggle = page.get_by_role("button", name="通知の全文を表示")
    expect(toggle).to_be_visible()
    measured = as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))
    # 検証
    assert measured["clamped"] is True
    assert measured["overflows"] is True
    assert measured["lines"] == 1
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(toggle).to_have_attribute("data-tooltip", "通知の全文を表示")
    assert _inside(page, "通知の全文を表示")


def test_expanded(open_story: OpenStory) -> None:
    """幅 390px で開閉のボタンを押した後。全文を折り返し、ボタンは「通知を折りたたむ」で aria-expanded を真にし、もう一度押すと 1 行に戻す（正常系）。"""
    # 準備（iframe.html を直に開くとストーリーの画面幅を当てないため、幅を 390px にしてから開閉のボタンを押す）
    page = _open(open_story, "expanded", NARROW_SIZE)
    page.get_by_role("button", name="通知の全文を表示").click()
    collapse = page.get_by_role("button", name="通知を折りたたむ")
    expect(collapse).to_have_attribute("aria-expanded", "true")
    # 検証
    measured = as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))
    assert measured["clamped"] is False
    assert measured["overflows"] is False
    assert as_float(measured["lines"]) > 1
    # 実行
    collapse.click()
    # 検証
    expect(page.get_by_role("button", name="通知の全文を表示")).to_have_attribute("aria-expanded", "false")
    assert as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))["clamped"] is True


def test_short(open_story: OpenStory) -> None:
    """幅 390px で 1 行に収まる本文。省略せず、開閉のボタンを出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "short", NARROW_SIZE)
    measured = as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))
    # 検証
    assert measured["overflows"] is False
    expect(page.get_by_role("button")).to_have_count(0)


def test_long_word(open_story: OpenStory) -> None:
    """幅 390px で切れ目の無い長い英字の本文。1 行にして末尾を省略し、開閉のボタンを押し出さず、横にはみ出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "long-word", NARROW_SIZE)
    expect(page.get_by_role("button", name="通知の全文を表示")).to_be_visible()
    measured = as_dict(cast("object", page.locator(TEXT).evaluate(_TEXT_JS)))
    # 検証
    assert measured["clamped"] is True
    assert measured["lines"] == 1
    assert _inside(page, "通知の全文を表示")
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_accessibility(open_story: OpenStory) -> None:
    """開閉のボタンの aria-controls が本文を指し、折りたたんだ間も全文を DOM に持つ（正常系）。"""
    # 準備・実行
    page = _open(open_story, "folded", NARROW_SIZE)
    toggle = page.get_by_role("button", name="通知の全文を表示")
    controls = toggle.get_attribute("aria-controls")
    # 検証
    assert controls is not None
    text = page.locator(TEXT)
    assert text.get_attribute("id") == controls
    assert text.get_attribute("role") == "status"
    assert text.text_content() == "D-022 へのコメントの録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。"
