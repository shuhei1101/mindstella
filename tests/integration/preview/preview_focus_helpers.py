"""パネルとドロワーを閉じた後のフォーカスの結合テストが共有する、閉じる操作と検証。"""

from __future__ import annotations

import re
from typing import Literal

import pytest
from playwright.sync_api import Locator, Page, expect

# 左のパネルとドロワーを閉じる方法（閉じるボタン・Esc・グレーアウトした所の押下）
type CloseWay = Literal["button", "escape", "scrim"]

CLOSE_WAYS = [pytest.param("button", id="button"), pytest.param("escape", id="escape"), pytest.param("scrim", id="scrim")]

# ツールチップが出ないことを確認するまで待つミリ秒（ホバーで出すまでの 500 ミリ秒を超える時間）
TOOLTIP_WAIT_MS = 1_000

# 出しているボタンのツールチップと、本文のマーカー・ID のツールチップ
_TOOLTIP = "[data-tooltip-layer]:popover-open, #term-tip:popover-open"


def close_left_layer(page: Page, way: CloseWay, close_name: str) -> None:
    """開いている左のパネルかドロワーを、引き渡した方法で閉じる。"""
    match way:
        case "button":
            page.get_by_role("button", name=close_name).click()
            # 閉じた後にポインターの下へ来た別のボタンが、ホバーでツールチップを出さないようにする
            page.mouse.move(0, 0)
        case "escape":
            page.keyboard.press("Escape")
        case "scrim":
            page.locator("[data-scrim]").click()
            page.mouse.move(0, 0)


def topbar_button(page: Page, name: str) -> Locator:
    """トップバーの、読み上げの名前が name で始まるボタンを返却する（件数と未読が名前の後ろに付く）。"""
    return page.get_by_role("banner").get_by_role("button", name=re.compile(f"^{name}"))


def assert_focused_without_tooltip(page: Page, target: Locator) -> None:
    """フォーカスが target にあり、ツールチップを出していないことを確認する。"""
    expect(target).to_be_focused()
    page.wait_for_timeout(TOOLTIP_WAIT_MS)
    expect(page.locator(_TOOLTIP)).to_have_count(0)
    expect(target).to_be_focused()


def assert_filter_focus_returns(page: Page, way: CloseWay) -> None:
    """トップバーのボタンで絞り込みのドロワーを開いて閉じると、ボタンへフォーカスが戻ることを確認する。"""
    opener = topbar_button(page, "絞り込み")
    # 実行
    opener.click()
    expect(page.get_by_role("dialog", name="絞り込み")).to_be_visible()
    close_left_layer(page, way, "絞り込みを閉じる")
    # 検証
    expect(page.get_by_role("dialog", name="絞り込み")).to_have_count(0)
    assert_focused_without_tooltip(page, opener)


def assert_add_focus_returns(page: Page, label: str) -> None:
    """「項目追加」のボタンで種類 label の項目を追加する入力を開き、閉じるボタンと Esc で閉じると、どちらもボタンへフォーカスが戻ることを確認する。"""
    opener = page.get_by_role("button", name=f"{label}の項目を追加")
    adding = page.get_by_role("complementary", name=f"{label}を追加")
    # 実行・検証（閉じるボタン）
    opener.click()
    adding.get_by_role("button", name="追加の入力を閉じる").click()
    expect(adding).to_have_count(0)
    expect(opener).to_be_focused()
    # 実行・検証（Esc）
    page.keyboard.press("Enter")
    expect(adding).to_be_visible()
    page.keyboard.press("Escape")
    expect(adding).to_have_count(0)
    assert_focused_without_tooltip(page, opener)
