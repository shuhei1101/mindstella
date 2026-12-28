"""横幅の確認（モジュール構成『React』の補足「横幅」）の結合テストが使用する場面と検証。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from integration.layout_settle_helpers import wait_layout_settled

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page, ViewportSize

# 動作環境の最も狭い画面の幅
NARROWEST_SIZE: ViewportSize = {"width": 360, "height": 800}

# 左のパネルを下限まで狭めて開く広い幅
WIDE_SIZE: ViewportSize = {"width": 1440, "height": 800}

# 左のパネルの下限の幅（px）
LEFT_PANEL_MIN_PX = 320

# 3000 文字を超える、改行の無い長い URL を含む書き込みの本文
LONG_POST_BODY = f"{'長い書き込みの文です。' * 320}\nhttps://example.com/{'very-long-path-segment-without-breaks-' * 12}end"

# 改行の無い長いタイトル（長い URL を含む）
LONG_TITLE = f"{'改行の無い長いタイトル' * 8}https://example.com/{'segment' * 20}"

# 左のパネルの幅を残す localStorage のキー（ワークスペースの配信ではワークスペースの ID を付ける）
_LEFT_WIDTH_KEY_JS = "'mindmap-left-panel-width' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')"

# 要素が自分の幅の中に収まっているか（横にスクロールしない）
_FITS_JS = "(e) => e.scrollWidth <= e.clientWidth + 1"


def narrow_left_panel(page: Page) -> None:
    """端末に残す左のパネルの幅を下限にして、開き直す。"""
    page.evaluate(f"localStorage.setItem({_LEFT_WIDTH_KEY_JS}, '{LEFT_PANEL_MIN_PX}')")
    page.reload()


def assert_no_horizontal_scroll(page: Page, panel: Locator) -> None:
    """ページとパネルが横にスクロールしないことを確認する。"""
    wait_layout_settled(page)
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), page.evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    )
    assert panel.evaluate(_FITS_JS), panel.evaluate("(e) => [e.scrollWidth, e.clientWidth]")


# 要素の文字が 2 行以上に折り返され、全ての文字が領域の左右の端の中にあるか
_TEXT_WRAPPED_JS = """(target, area) => {
  const range = document.createRange();
  range.selectNodeContents(target);
  const rects = [...range.getClientRects()].filter((rect) => rect.width > 0);
  const { left, right } = area.getBoundingClientRect();
  const inside = rects.every((rect) => rect.left >= left - 1 && rect.right <= right + 1);
  return inside && new Set(rects.map((rect) => Math.round(rect.top))).size > 1;
}"""


def assert_text_wrapped(area: Locator, target: Locator) -> None:
    """target の文字が領域 area の幅で折り返されて全て見え、area が横にスクロールしないことを確認する。"""
    assert area.evaluate(_FITS_JS), area.evaluate("(e) => [e.scrollWidth, e.clientWidth]")
    handle = area.element_handle()
    assert target.evaluate(_TEXT_WRAPPED_JS, handle)
