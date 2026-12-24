"""一覧（カード・ボード・表）のスクロールの結合テストが使用する場面と検証。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

if TYPE_CHECKING:
    from collections.abc import Callable

# 一覧の高さに収まらない項目の件数
MANY_ITEMS = 40

# 並べた項目のうち 1 件のみが持つタグ
FEW_TAG = "少ない"

# ボードの列を横に並べ、列が幅に収まらない画面
BOARD_SIZE: ViewportSize = {"width": 800, "height": 700}

# ボードの列を縦に 1 列に並べる画面
STACKED_SIZE: ViewportSize = {"width": 600, "height": 900}

# ボードの列を横に並べる、`BOARD_SIZE` より広い画面とタブレットの縦の画面
LAPTOP_SIZE: ViewportSize = {"width": 1000, "height": 700}
TABLET_SIZE: ViewportSize = {"width": 768, "height": 1024}

# ボードの列を縦に 1 列に並べるスマホの画面
PHONE_SIZE: ViewportSize = {"width": 390, "height": 844}

# ボードのスクロール領域（mdmark が描く）
BOARD_AREA = "main .mdmark-view-board"

# 表のスクロール領域（表を子に持つ要素）
TABLE_AREA = "main div:has(> table)"

# 資料のカードのスクロール領域（カードを子に持つ要素）
CARDS_AREA = "main div:has(> [data-card])"

# 最後まで届く 1 回のホイールの量（px）
_WHEEL_TO_END = 20_000

# 横に動かす 1 回のホイールの量（px）
_WHEEL_SIDEWAYS = 100


def _wheel(page: Page, area: Locator, *, dx: int = 0, dy: int = 0) -> None:
    """スクロール領域の中央にポインターを置いてホイールを回す。"""
    box = area.bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(dx, dy)


def _assert_bottom_in_window(page: Page, area: Locator) -> None:
    """スクロール領域の下端（横のスクロールバーの位置）が画面の中にあることを確認する。"""
    box = area.bounding_box()
    assert box is not None
    assert box["y"] + box["height"] <= page.evaluate("innerHeight")


def assert_scrolls_to_last(page: Page, area_selector: str, last_selector: str) -> None:
    """一覧の上でホイールを回すと一覧の中だけが動いて最後の項目まで届き、下端が縦の位置によらず画面の中にあることを確認する。"""
    # 準備
    area = page.locator(area_selector)
    last = page.locator(last_selector)
    tabs = page.get_by_role("navigation", name="項目の種類")
    topbar = page.get_by_role("banner")
    expect(last).to_be_attached()
    expect(last).not_to_be_in_viewport()
    fixed = (topbar.bounding_box(), tabs.bounding_box())
    _assert_bottom_in_window(page, area)
    # 実行
    _wheel(page, area, dy=_WHEEL_TO_END)
    # 検証（最後の項目の全体が画面に入る。横にはみ出す表は、行の左端のセルを引き渡す）
    expect(last).to_be_in_viewport(ratio=1)
    _assert_bottom_in_window(page, area)
    # 検証（ページ全体と、トップバー・タブの帯は動かない）
    assert page.evaluate("document.scrollingElement.scrollTop") == 0
    assert (topbar.bounding_box(), tabs.bounding_box()) == fixed


def assert_scrolls_sideways(page: Page, area_selector: str) -> None:
    """一覧の上で横にホイールを回すと一覧の中だけが横に動き、ページ全体は横に動かないことを確認する。"""
    # 準備
    area = page.locator(area_selector)
    expect(area).to_be_visible()
    # 実行
    _wheel(page, area, dx=_WHEEL_SIDEWAYS)
    # 検証
    page.wait_for_function("(selector) => document.querySelector(selector).scrollLeft > 0", arg=area_selector)
    assert page.evaluate("document.scrollingElement.scrollLeft") == 0


def assert_same_board_bottom(page: Page, open_board: Callable[[str], Page], prefix: str) -> None:
    """カードが 40 件のボードと、タグ「少ない」で 1 件に絞ったボードで、ボードの下端の位置が同じことを確認する。"""
    bottoms: list[float] = []
    for search, count in (("", MANY_ITEMS), (f"&f.tags={FEW_TAG}", 1)):
        # 実行
        open_board(search)
        # 検証
        expect(page.locator(f"{BOARD_AREA} [data-card^='{prefix}-']")).to_have_count(count)
        box = page.locator(BOARD_AREA).bounding_box()
        assert box is not None
        bottoms.append(box["y"] + box["height"])
    many, few = bottoms
    assert few == pytest.approx(many, abs=1)


def assert_not_scrollable_sideways(page: Page, area_selector: str) -> None:
    """一覧の中身が幅に収まり、横にスクロールしないことを確認する。"""
    area = page.locator(area_selector)
    expect(area).to_be_visible()
    assert area.evaluate("(node) => node.scrollWidth <= node.clientWidth")
