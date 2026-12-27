"""詳細パネルと詳細の全画面の本文と、画面の中のスクロール領域の位置の結合テストが共有する値と検証。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from playwright.sync_api import expect

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

__all__ = [
    "BODY_AREA",
    "HANGING_LINES_JS",
    "LONG_BODY",
    "LONG_LINE",
    "LONG_LINES_BODY",
    "MAIN_AREA",
    "NEW_DECISION",
    "SCROLLABLE_REGION_RULE",
    "SETTLED_SCROLL_TOP_JS",
    "TALL_DIAGRAM_BODY",
    "assert_focus_outline_inside",
    "assert_kept_at",
    "assert_scrollable_at_top",
    "assert_scrolls_to_end",
    "block_web_fonts",
    "open_settings_screen",
    "overflows_horizontally",
    "scroll_area_to",
    "tab_to",
    "wait_area_position",
    "wait_area_scrolled",
]

# 画面が読み込む Web フォントの配信元（CSS とフォントのファイル）
WEB_FONTS_URL_PATTERNS = ("https://fonts.googleapis.com/**", "https://fonts.gstatic.com/**")

# 本文のスクロール領域に違反が出る axe の規則
SCROLLABLE_REGION_RULE = "scrollable-region-focusable"

# スクロールが止まった（この間隔で 2 回続けて同じ位置）とみなして位置を返却する。
# 描き直しで要素が差し替わっても今の要素を読み込むよう、読み込むたびにセレクタで引き直す
SETTLED_SCROLL_TOP_JS = """async (selector) => {
  let last = -1;
  while (document.querySelector(selector).scrollTop !== last) {
    last = document.querySelector(selector).scrollTop;
    await new Promise((resolve) => setTimeout(resolve, 150));
  }
  return last;
}"""

# 縦にあふれる長さで、フォーカスできる要素を持たない本文（資料の項目 A-1 に適用する）
LONG_BODY = "\n\n".join(f"{n} 番目の段落" for n in range(1, 121)) + "\n"

# 本文にフォーカスしたまま描き直すために追加する検討事項
NEW_DECISION = {
    "title": "新しい問い",
    "status": "未決定",
    "options": [{"key": "A", "content": "案 A"}],
}

# 窓の幅より長い 1 行（空白を含まず、単語の途中でも折り返さないと収まらない）
LONG_LINE = "a" * 600

# 長い行を持つコードブロックと、記法に長い行を持つ図
LONG_LINES_BODY = f"""# 長い行

```text
{LONG_LINE}
```

```mermaid
flowchart LR
  %% {LONG_LINE}
  A --> B
```
"""

# 記法が縦にあふれる図（コメントの行を並べる）
TALL_DIAGRAM_BODY = (
    "# 縦に長い図\n\n```mermaid\nflowchart LR\n"
    + "".join(f"  %% {n} 行目の注記\n" for n in range(1, 121))
    + "  A --> B\n```\n"
)

# 差分の表示の Raw の追加した・削除した行ごとに、折り返した行の数と、全ての行の左端がマーカーの右端より右にあるかを返却する
HANGING_LINES_JS = """(selector) => {
  const raw = document.querySelector(selector);
  return [...raw.querySelectorAll(".df-line.df-add, .df-line.df-del")].map((line) => {
    const signRight = line.querySelector(".df-sign").getBoundingClientRect().right;
    const range = document.createRange();
    range.selectNodeContents(line.lastChild);
    const rects = [...range.getClientRects()];
    return {
      rows: new Set(rects.map((rect) => Math.round(rect.top))).size,
      clearOfSign: rects.every((rect) => rect.left >= signRight - 1),
    };
  });
}"""


def overflows_horizontally(page: Page, selector: str) -> bool:
    """`selector` の要素が横にあふれている（中身が枠より広い）か。"""
    overflowing = cast("bool", page.eval_on_selector(selector, "e => e.scrollWidth > e.clientWidth"))
    return overflowing


def block_web_fonts(page: Page) -> None:
    """Web フォントを読み込ませず、代わりのフォントで描かせる。

    スクロールの位置を決めた後に Web フォントが届くと本文の高さが変わり、
    ブラウザのスクロールの位置の補正で位置がずれるため、位置を数で比べるテストの前に呼ぶ。
    """
    for pattern in WEB_FONTS_URL_PATTERNS:
        page.route(pattern, lambda route: route.abort())


# 概要と設定の画面のスクロール領域
MAIN_AREA = "main#main"

# 詳細パネルの本文のスクロール領域
BODY_AREA = "aside .panel-body"

# スクロール領域の今の位置（縦・横）を返却する
_POSITION_JS = "(area) => [area.scrollTop, area.scrollLeft]"


def _wait_scrollable(page: Page, selector: str, top: int, left: int) -> None:
    """スクロール領域が、指定した位置までスクロールできる大きさになるのを待つ。"""
    page.wait_for_function(
        "([selector, top, left]) => { const area = document.querySelector(selector);"
        " return area && area.scrollHeight - area.clientHeight >= top && area.scrollWidth - area.clientWidth >= left; }",
        arg=[selector, top, left],
    )


def _settled_top(page: Page, selector: str) -> object:
    """スクロールが止まるのを待ち、縦の位置を返却する。"""
    return cast("object", page.evaluate(SETTLED_SCROLL_TOP_JS, selector))


def scroll_area_to(page: Page, selector: str, top: int, left: int = 0) -> None:
    """描き終えたスクロール領域を指定した位置へ動かし、止まるのを待つ（ルーターが位置を読み取る間隔より長く待つ）。"""
    _wait_scrollable(page, selector, top, left)
    _settled_top(page, selector)
    page.eval_on_selector(selector, "(area, [top, left]) => { area.scrollTop = top; area.scrollLeft = left; }", [top, left])
    _settled_top(page, selector)
    assert cast("object", page.eval_on_selector(selector, _POSITION_JS)) == [top, left]


def assert_scrollable_at_top(page: Page, selector: str, top: int, left: int = 0) -> None:
    """移動元の位置（top・left）までスクロールできる領域が、先頭から表示されていることを確認する。"""
    _wait_scrollable(page, selector, top, left)
    _settled_top(page, selector)
    assert cast("object", page.eval_on_selector(selector, _POSITION_JS)) == [0, 0]


def wait_area_scrolled(page: Page, selector: str, top: int) -> None:
    """スクロール領域が、指定した縦の位置に戻るのを待つ。"""
    page.wait_for_function("([selector, top]) => document.querySelector(selector)?.scrollTop === top", arg=[selector, top])


def wait_area_position(page: Page, selector: str, top: int, left: int) -> None:
    """スクロール領域が、指定した縦と横の位置に戻るのを待つ。"""
    page.wait_for_function(
        f"([selector, top, left]) => {{ const area = document.querySelector(selector); return area !== null && String(({_POSITION_JS})(area)) === `${{top}},${{left}}`; }}",
        arg=[selector, top, left],
    )


def assert_kept_at(page: Page, selector: str, top: int) -> None:
    """スクロールが止まった後も、縦の位置が変わっていないことを確認する。"""
    assert _settled_top(page, selector) == top


# 目当ての要素へ移るまでに押す Tab の上限の回数
_MAX_TABS = 80


def tab_to(page: Page, target: Locator) -> None:
    """今のフォーカスの位置から、フォーカスが target に移るまで Tab を押す。上限まで押しても移らなければテストを止める。"""
    expect(target).to_be_visible()
    for _ in range(_MAX_TABS):
        page.keyboard.press("Tab")
        if cast("bool", target.evaluate("(element) => element === document.activeElement")):
            return
    msg = "Tab でスクロール領域へ移れませんでした"
    raise AssertionError(msg)


def assert_focus_outline_inside(area: Locator) -> None:
    """キーボードで移ったフォーカスの輪郭を、全画面で共通の太さで領域の内側に描くことを確認する。"""
    expect(area).to_be_focused()
    expect(area).to_have_css("outline-style", "solid")
    expect(area).to_have_css("outline-width", "2px")
    expect(area).to_have_css("outline-offset", "-2px")


def assert_scrolls_to_end(page: Page, area: Locator) -> None:
    """フォーカスのあるスクロール領域の中身が高さに収まらず、先頭から End で末尾までスクロールすることを確認する。"""
    expect(area).to_be_focused()
    page.keyboard.press("Home")
    page.wait_for_function("(area) => area.scrollTop === 0 && area.scrollHeight > area.clientHeight", arg=area.element_handle())
    page.keyboard.press("End")
    page.wait_for_function("(area) => area.scrollTop > 0 && area.scrollTop + area.clientHeight >= area.scrollHeight - 1", arg=area.element_handle())


def open_settings_screen(page: Page) -> None:
    """表示の設定のパネルの「設定を編集する」で、設定の画面を開く。"""
    page.get_by_role("button", name=re.compile("^表示の設定")).first.click()
    page.get_by_role("button", name="設定を編集する").click()
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()
