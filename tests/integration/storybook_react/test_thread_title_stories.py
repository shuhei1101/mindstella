"""部品設計『スレッドの見出しのタイトル.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Browser, Page, expect

from json_values import as_dict, as_float

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-threadtitle--truncated",
    "shared-threadtitle--expanded",
    "shared-threadtitle--long-text",
    "shared-threadtitle--long-text-expanded",
    "shared-threadtitle--short",
    "shared-threadtitle--long-word",
    "shared-threadtitle--long-word-expanded",
    "shared-threadtitle--title-id-links",
    "shared-threadtitle--title-id-links-truncated",
)

# 1 行に省略したとみなす行の数の上限（行の高さの 1 行ぶんに丸めの余裕を足す）
_ONE_LINE_LIMIT = 1.5

# 全文を開いた間の見出しの中の最大の高さ（px。部品設計『スレッドの見出しのタイトル』の LongTextExpanded）
_EXPANDED_MAX_HEIGHT_PX = 288

# 開閉のボタンの見た目の高さと、指の端末の押せる領域の下限・上下に広げる幅（px。部品設計のアクセシビリティ）
_BUTTON_HEIGHT_PX = 28
_TOUCH_TARGET_PX = 44
_TOUCH_EXTEND_PX = 8

# ページ全体が横にスクロールしない
_NO_PAGE_SCROLL_JS = "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"

# 開閉のボタンの高さと、::after の高さ・ボタンの上端からの位置を返却する
_AFTER_RECT_JS = """(element) => {
  const style = getComputedStyle(element, "::after");
  return { button: element.getBoundingClientRect().height, after: parseFloat(style.height) || (element.getBoundingClientRect().height - parseFloat(style.top) - parseFloat(style.bottom)), top: parseFloat(style.top) };
}"""

# 要素の高さと行の高さを返却する
_LINES_JS = """(element) => element.getBoundingClientRect().height / parseFloat(getComputedStyle(element).lineHeight)"""


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


# 開閉のボタンの上端が、タイトルの要素の下端以上にある（タイトルの下の行に並ぶ）
_BUTTON_BELOW_JS = """([text, button]) => button.getBoundingClientRect().top >= text.getBoundingClientRect().bottom - 1"""


@pytest.mark.parametrize("state", ["shared-threadtitle--truncated", "shared-threadtitle--long-text", "shared-threadtitle--long-word", "shared-threadtitle--title-id-links-truncated"])
def test_truncated(open_story: OpenStory, state: str) -> None:
    """1 行に収まらないタイトルは 1 行にして末尾を省き、`title` に全文を持ち、タイトルの下の行に「続きを表示」を出す。パネルの幅を超えない（正常系）。"""
    # 準備・実行
    page = open_story(state)
    title = page.locator("[data-part='thread-title']")
    text = title.locator("span[id]").first
    button = page.get_by_role("button", name="タイトルの続きを表示")
    # 検証
    expect(title).to_have_attribute("data-clamped", "")
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(button).to_have_text("続きを表示")
    assert text.get_attribute("title") == text.text_content()
    assert as_float(cast("object", text.evaluate(_LINES_JS))) < _ONE_LINE_LIMIT
    assert cast("object", page.evaluate(_BUTTON_BELOW_JS, [text.element_handle(), button.element_handle()]))
    assert cast("object", page.evaluate(_NO_PAGE_SCROLL_JS))


@pytest.mark.parametrize("state", ["shared-threadtitle--expanded", "shared-threadtitle--long-text-expanded", "shared-threadtitle--long-word-expanded"])
def test_expanded(open_story: OpenStory, state: str) -> None:
    """「続きを表示」を押すと全文をパネルの幅で折り返して出し、見出しの中で 288px までにしてスクロールさせ、下の行のボタンを「折りたたむ」にする（正常系）。"""
    # 準備・実行
    page = open_story(state)
    button = page.get_by_role("button", name="タイトルを折りたたむ")
    region = page.get_by_role("region", name="スレッドのタイトルの全文")
    # 検証
    expect(button).to_have_attribute("aria-expanded", "true")
    expect(button).to_have_text("折りたたむ")
    expect(region).to_have_attribute("tabindex", "0")
    expect(region).not_to_have_attribute("title", re.compile(".*"))
    expect(page.locator("[data-part='thread-title']")).not_to_have_attribute("data-clamped", "")
    assert as_float(cast("object", region.evaluate("(element) => element.getBoundingClientRect().height"))) <= _EXPANDED_MAX_HEIGHT_PX
    assert cast("object", region.evaluate("(element) => element.scrollWidth <= element.clientWidth"))
    assert cast("object", page.evaluate(_BUTTON_BELOW_JS, [region.element_handle(), button.element_handle()]))
    assert cast("object", page.evaluate(_NO_PAGE_SCROLL_JS))


def test_long_text_expanded_scroll(open_story: OpenStory) -> None:
    """3000 文字を超える全文は見出しの中でスクロールする（正常系）。"""
    # 準備・実行
    page = open_story("shared-threadtitle--long-text-expanded")
    region = page.get_by_role("region", name="スレッドのタイトルの全文")
    # 検証
    assert cast("object", region.evaluate("(element) => element.scrollHeight > element.clientHeight"))


def test_toggle_back(open_story: OpenStory) -> None:
    """「折りたたむ」を押すと 1 行の省略に戻す（正常系）。"""
    # 準備
    page = open_story("shared-threadtitle--expanded")
    # 実行
    page.get_by_role("button", name="タイトルを折りたたむ").click()
    # 検証
    title = page.locator("[data-part='thread-title']")
    expect(title).to_have_attribute("data-clamped", "")
    expect(page.get_by_role("button", name="タイトルの続きを表示")).to_have_attribute("aria-expanded", "false")
    expect(page.get_by_role("region")).to_have_count(0)
    assert as_float(cast("object", title.locator("span[id]").first.evaluate(_LINES_JS))) < _ONE_LINE_LIMIT


def test_short(open_story: OpenStory) -> None:
    """1 行に収まるタイトルは省略せず、開閉のボタンを出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-threadtitle--short")
    title = page.locator("[data-part='thread-title']")
    # 検証
    expect(title).not_to_have_attribute("data-clamped", "")
    expect(page.get_by_role("button")).to_have_count(0)
    assert as_float(cast("object", title.locator("span[id]").first.evaluate(_LINES_JS))) < _ONE_LINE_LIMIT


def test_touch_target(browser: Browser, storybook_react_url: str) -> None:
    """指の端末では開閉のボタンの押せる領域を、見た目の高さを変えずに上下 8px ずつ広げて 44px 以上にする（正常系）。"""
    # 準備
    context = browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 390, "height": 844})
    page = context.new_page()
    page.goto(f"{storybook_react_url}/iframe.html?id=shared-threadtitle--truncated&viewMode=story", timeout=STORY_TIMEOUT_MS)
    button = page.get_by_role("button", name="タイトルの続きを表示")
    # 実行
    rects = as_dict(cast("object", button.evaluate(_AFTER_RECT_JS)))
    context.close()
    # 検証
    assert rects["button"] == pytest.approx(_BUTTON_HEIGHT_PX, abs=1)
    assert as_float(rects["after"]) >= _TOUCH_TARGET_PX
    assert rects["top"] == pytest.approx(-_TOUCH_EXTEND_PX, abs=1)


@pytest.fixture
def touch_page(browser: Browser) -> Iterator[Page]:
    """指の端末（幅 390px）の画面を作り、テストの後で閉じる。"""
    context = browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 390, "height": 844})
    yield context.new_page()
    context.close()


@pytest.mark.parametrize("offset", [pytest.param(-7, id="above"), pytest.param(35, id="below")])
def test_touch_target_when_tapped_outside(touch_page: Page, storybook_react_url: str, offset: int) -> None:
    """指の端末では、開閉のボタンの上下の枠から 7px 外側をタップしても、全文を開く（正常系）。"""
    # 準備（offset は、ボタンの上端からの縦の位置。ボタンの高さは 28px）
    touch_page.goto(f"{storybook_react_url}/iframe.html?id=shared-threadtitle--truncated&viewMode=story", timeout=STORY_TIMEOUT_MS)
    box = touch_page.get_by_role("button", name="タイトルの続きを表示").bounding_box()
    assert box is not None
    # 実行
    touch_page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + offset)
    # 検証
    expect(touch_page.get_by_role("button", name="タイトルを折りたたむ")).to_have_attribute("aria-expanded", "true")


# タイトルの中のリンクのうち、下端の 1px 内側を押すと別の要素が受けるものの文字を返却する
_COVERED_LINKS_JS = """() => [...document.querySelectorAll("#storybook-root a")]
  .filter((link) => {
    const r = link.getBoundingClientRect();
    return document.elementFromPoint((r.left + r.right) / 2, r.bottom - 1) !== link;
  })
  .map((link) => link.textContent)"""


def test_touch_target_when_title_links(touch_page: Page, storybook_react_url: str) -> None:
    """指の端末で広げた開閉のボタンの範囲は、タイトルの中のリンクに重ならない（正常系）。"""
    # 準備
    touch_page.goto(f"{storybook_react_url}/iframe.html?id=shared-threadtitle--title-id-links-truncated&viewMode=story", timeout=STORY_TIMEOUT_MS)
    expect(touch_page.get_by_role("button", name="タイトルの続きを表示")).to_be_visible()
    # 実行
    covered = cast("object", touch_page.evaluate(_COVERED_LINKS_JS))
    # 検証
    expect(touch_page.locator("#storybook-root").get_by_role("link")).to_have_count(2)
    assert covered == []


@pytest.mark.parametrize("state", ["shared-threadtitle--title-id-links", "shared-threadtitle--title-id-links-truncated"])
def test_title_id_links(open_story: OpenStory, state: str) -> None:
    """記録にある D-1・TH-1 を本文のリンクと同じ #id= のリンクにし、D-99 は文字のまま出す。1 行に省略しても見えている ID はリンクのまま（正常系）。"""
    # 準備・実行
    page = open_story(state)
    root = page.locator("#storybook-root")
    # 検証
    expect(root.get_by_role("link")).to_have_count(2)
    expect(root.get_by_role("link", name="D-1")).to_have_attribute("href", "#id=D-1")
    expect(root.get_by_role("link", name="TH-1")).to_have_attribute("href", "#id=TH-1")
    expect(root.get_by_role("link", name="D-1")).to_be_visible()
