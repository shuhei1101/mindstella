"""詳細パネルと詳細の全画面の、本文のスクロール領域の結合テストが共有する値。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from playwright.sync_api import Page

__all__ = [
    "HANGING_LINES_JS",
    "LONG_BODY",
    "LONG_LINE",
    "LONG_LINES_BODY",
    "NEW_DECISION",
    "SCROLLABLE_REGION_RULE",
    "SETTLED_SCROLL_TOP_JS",
    "TALL_DIAGRAM_BODY",
    "block_web_fonts",
    "overflows_horizontally",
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
