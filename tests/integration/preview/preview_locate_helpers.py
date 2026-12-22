"""「一覧で場所を表示する」の後のフォーカスと、↑・↓ での移動の結合テストが共有する操作と検証。"""

from __future__ import annotations

import re

from playwright.sync_api import Locator, Page, ViewportSize, expect

# 詳細パネルの見出しの「一覧で場所を表示する」の読み上げの名前
LOCATE_NAME = "一覧で場所を表示する"

# 詳細パネルが一覧を覆わない画面
WIDE_SIZE: ViewportSize = {"width": 1280, "height": 720}

# 一覧の高さに収まらない項目の件数
LOCATE_ITEMS = 30

# 場所を表示する項目の連番（開いた直後は画面の外にある）と、その前後
LOCATED_NUMBER = 20


def located_row(page: Page, item_id: str) -> Locator:
    """表・カードの、開いている項目のタイトルのボタンを返却する。"""
    return page.locator(f'main button[data-id="{item_id}"][aria-current="true"]')


def located_card(page: Page, item_id: str) -> Locator:
    """ボードの、開いている項目のカードを返却する。"""
    return page.locator(f'main mdmark-view [data-key="{item_id}"][aria-current="true"]')


def _assert_moved(page: Page, prefix: str, view: str, number: int) -> None:
    """URL の `id`・フォーカス・並びの位置が項目 number を指し、行・カードが画面に入っていることを確認する。"""
    item_id = f"{prefix}-{number}"
    target = located_card(page, item_id) if view == "board" else located_row(page, item_id)
    expect(page).to_have_url(re.compile(rf"[?&]id={item_id}(&|$)"))
    expect(target).to_be_focused()
    expect(target).to_be_in_viewport()
    expect(page.get_by_role("group", name="一覧の並び")).to_have_text(f"{number} / {LOCATE_ITEMS}")


def assert_moves_from_located(page: Page, prefix: str, view: str) -> None:
    """開いてある項目の場所を一覧で表示すると、その行・カードへフォーカスが移り、↓・↑ で前後の項目へ移ることを確認する。"""
    # 実行
    page.get_by_role("complementary", name="詳細").get_by_role("button", name=LOCATE_NAME).click()
    # 検証
    _assert_moved(page, prefix, view, LOCATED_NUMBER)
    # 実行・検証
    page.keyboard.press("ArrowDown")
    _assert_moved(page, prefix, view, LOCATED_NUMBER + 1)
    page.keyboard.press("ArrowUp")
    _assert_moved(page, prefix, view, LOCATED_NUMBER)
