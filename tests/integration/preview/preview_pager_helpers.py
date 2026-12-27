"""一覧・ボードの列・スレッドの一覧のページの切り替えの結合テストが共有する操作と検証。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_spa_helpers import open_spa

if TYPE_CHECKING:
    from workspace_fixtures import MakeItem

# 1 ページの件数と、2 ページになる最も少ない件数
PAGE_SIZE = 50
TWO_PAGES = 51

# 一覧の全体が画面の高さに収まらない画面
PAGER_SIZE: ViewportSize = {"width": 1280, "height": 700}

# 表の行と資料のカード
TABLE_ROWS = "main tbody tr[data-id]"
CARDS = "main [data-card]"

# URL の search params のうち、一覧とスレッドの一覧のページの値を持つキー
_PAGE_PARAMS_JS = """() => {
  const entries = [...new URLSearchParams(location.search)].filter(([key]) => key === 'page' || key === 'tpage' || key.startsWith('page.'));
  return JSON.stringify(Object.fromEntries(entries.sort(([a], [b]) => (a < b ? -1 : 1))));
}"""

# 要素の並びから、項目の ID を取り出す
_IDS_JS = "(nodes) => nodes.map((node) => node.dataset.id ?? node.dataset.card ?? node.dataset.thread)"

# 要素と、その祖先・子孫の縦のスクロールの位置の最大
_SCROLLED_TOP_JS = """(selector) => {
  const node = document.querySelector(selector);
  const tops = [];
  for (let parent = node; parent !== null; parent = parent.parentElement) tops.push(parent.scrollTop);
  return Math.max(...tops);
}"""

# 画面の領域（main の直下の要素）の、下の余白を除いた下端の位置。画面の下端まで広がっていなければ -1
_REGION_BOTTOM_JS = """() => {
  const region = document.querySelector("main#main > div");
  const { bottom } = region.getBoundingClientRect();
  return Math.round(bottom) === innerHeight ? bottom - Number.parseFloat(getComputedStyle(region).paddingBottom) : -1;
}"""

# 要素の下端の位置を比べるときに許可するずれ（px。小数の丸め）
_EDGE_TOLERANCE = 1


def numbered_ids(prefix: str, first: int, last: int) -> list[str]:
    """連番の ID を first から last まで、数の順（first が大きければ逆順）に並べて返却する。"""
    step = 1 if first <= last else -1
    return [f"{prefix}-{number}" for number in range(first, last + step, step)]


def many_items(make_item: MakeItem, prefix: str, count: int, **values: object) -> list[dict[str, object]]:
    """連番の項目を count 件作る。"""
    return [make_item(item_id, **values) for item_id in numbered_ids(prefix, 1, count)]


def pager(page: Page, label: str) -> Locator:
    """切り替える一覧の名前から、ページの切り替えを返却する。"""
    return page.get_by_role("navigation", name=f"{label}のページ", exact=True)


def expect_page_params(page: Page, expected: dict[str, str]) -> None:
    """URL の search params のページの値が expected と同じになるまで待つ。"""
    text = json.dumps(dict(sorted(expected.items())), ensure_ascii=False, separators=(",", ":"))
    page.wait_for_function(f"(expected) => ({_PAGE_PARAMS_JS})() === expected", arg=text)


def _id_attribute(rows: Locator) -> str:
    """一覧の要素が項目の ID を持つ属性の名前を返却する。"""
    return cast("str", rows.first.evaluate("(node) => ['data-id', 'data-card', 'data-thread'].find((name) => node.hasAttribute(name))"))


def expect_ids(rows: Locator, expected: list[str]) -> None:
    """一覧に並ぶ項目が、並びの順も含めて expected と同じになるまで待つ。"""
    expect(rows).to_have_count(len(expected))
    # 件数が同じまま並びのみが変わる場合があるため、先頭と末尾が一致するまで待ってから全体を比べる
    expect(rows.first).to_have_attribute(_id_attribute(rows), expected[0])
    expect(rows.last).to_have_attribute(_id_attribute(rows), expected[-1])
    assert cast("object", rows.evaluate_all(_IDS_JS)) == expected


def history_length(page: Page) -> int:
    """履歴の数を返却する。"""
    return cast("int", page.evaluate("history.length"))


def wait_scrolled_to_top(page: Page, selector: str) -> None:
    """要素とその祖先の縦のスクロールの位置が、全て 0 になるまで待つ。"""
    page.wait_for_function(f"(selector) => ({_SCROLLED_TOP_JS})(selector) === 0", arg=selector)


def assert_pager_turns(page: Page, label: str, rows_selector: str, area_selector: str, prefix: str) -> None:
    """51 件の一覧を最後までスクロールして 2 ページ目に切り替えると、先頭から 51 件目を並べ、履歴を 1 つ積み、フォーカスを保つことを確認する。"""
    # 準備
    nav = pager(page, label)
    rows = page.locator(rows_selector)
    area = page.locator(area_selector)
    expect_ids(rows, numbered_ids(prefix, 1, PAGE_SIZE))
    expect(nav.get_by_role("status")).to_have_text("51 件中 1〜50 件")
    area.evaluate("(node) => { node.scrollTop = node.scrollHeight; }")
    assert cast("int", area.evaluate("(node) => node.scrollTop")) > 0
    before = history_length(page)
    # 実行
    nav.get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect_ids(rows, [f"{prefix}-51"])
    expect(nav.get_by_role("status")).to_have_text("51 件中 51〜51 件")
    expect(nav.get_by_role("button", name="次のページ")).to_be_focused()
    expect(nav.get_by_role("button", name="2 ページ")).to_have_attribute("aria-current", "page")
    wait_scrolled_to_top(page, area_selector)
    assert history_length(page) == before + 1


def assert_pager_kept_at_bottom(page: Page, label: str) -> None:
    """行が 50 件のページでも 1 件のページでも、ページの切り替えが同じ位置にあり、下端が画面の領域の下端（余白の内側）にあることを確認する。"""
    nav = pager(page, label)
    full = nav.bounding_box()
    region_bottom = cast("float", page.evaluate(_REGION_BOTTOM_JS))
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    expect(nav.get_by_role("status")).to_have_text("51 件中 51〜51 件")
    few = nav.bounding_box()
    assert full is not None
    assert few is not None
    assert abs(full["y"] + full["height"] - region_bottom) <= _EDGE_TOLERANCE
    assert abs(few["y"] + few["height"] - region_bottom) <= _EDGE_TOLERANCE


def board_column(page: Page, status: str) -> Locator:
    """ボードの状態の列を返却する。"""
    return page.locator("main .mdmark-view-column").filter(has=page.get_by_role("list", name=status, exact=True))


def board_cards(page: Page, status: str) -> Locator:
    """ボードの状態の列のカードを返却する。"""
    return board_column(page, status).locator("[data-card]")


def board_count(page: Page, status: str) -> Locator:
    """ボードの状態の列の見出しの件数を返却する。"""
    return board_column(page, status).locator(".mdmark-view-column-count")


def assert_board_pager_turns(page: Page, url: str, tab: str, prefix: str, *, many: str, few: str) -> None:
    """51 件の列にのみページの切り替えを出し、切り替えるとその列のみを列の先頭から 51 件目にして、フォーカスを保つことを確認する。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, url, f"?tab={tab}&view=board&sort=id")
    nav = pager(page, f"{many}の列")
    expect(board_cards(page, many)).to_have_count(PAGE_SIZE)
    # 検証（件数は列の見出しが持ち、ページの切り替えは読み上げのみで持つ）
    expect(board_count(page, many)).to_have_text(str(TWO_PAGES))
    expect(board_count(page, few)).to_have_text("1")
    expect(nav.get_by_role("status")).to_have_text("51 件中 1〜50 件")
    expect(pager(page, f"{few}の列")).to_have_count(0)
    # 検証（列が画面の領域より長い間は、ボードの下端に留める）
    expect(nav).to_be_in_viewport(ratio=1)
    before = history_length(page)
    # 実行
    nav.get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {f"page.{many}": "2"})
    expect(board_cards(page, many)).to_have_count(1)
    expect(board_cards(page, many)).to_have_attribute("data-card", f"{prefix}-51")
    expect(board_cards(page, many)).to_be_in_viewport()
    expect(board_count(page, many)).to_have_text(str(TWO_PAGES))
    expect(board_cards(page, few)).to_have_count(1)
    expect(nav.get_by_role("button", name="次のページ")).to_be_focused()
    assert history_length(page) == before + 1


def assert_page_retained(page: Page, label: str, params: dict[str, str], *, tab: str, view: str | None) -> None:
    """2 ページ目に切り替えると、再読み込みしても、ほかのタブを開いて戻っても（view があれば表示形式を選び直しても）、同じページを開くことを確認する。"""
    tabs = page.get_by_role("navigation", name="項目の種類")
    current = pager(page, label).locator("[aria-current=page]")
    # 実行（切り替えて再読み込みする）
    pager(page, label).get_by_role("button", name="次のページ").click()
    expect_page_params(page, params)
    page.reload()
    # 検証
    expect(current).to_have_text("2")
    expect_page_params(page, params)
    # 実行（概要のタブを開いて戻る）
    tabs.locator("[data-tab=overview]").click()
    expect(page.locator("#tile-open")).to_be_visible()
    expect_page_params(page, {})
    tabs.locator(f"[data-tab={tab}]").click()
    if view is not None:
        page.get_by_role("group", name="表示形式").get_by_role("button", name=view, exact=True).click()
    # 検証
    expect(current).to_have_text("2")
    expect_page_params(page, params)
