"""本文の状態（セクションの開閉・表の並べ替え・タブ・`details`）の結合テストが共有する、本文と、状態を変える・確認する関数。"""

from __future__ import annotations

from playwright.sync_api import Locator, expect

__all__ = [
    "CLOSED_MARKER",
    "assert_changed_state",
    "assert_initial_state",
    "change_state",
    "fold_button",
    "stateful_body",
]

# 見出しの直後に記載すると、そのセクションを閉じた状態で開くマーカー
CLOSED_MARKER = '<!-- section: {"open": false} -->'

# 本文を描き終えるまで待つ上限ミリ秒
BODY_TIMEOUT_MS = 15_000

# 表の行ごとの、1 列目のセル
FIRST_CELLS = ".md .mdmark-table tbody tr > td:first-child"

# 本文の中のタブと、`details` マーカーの範囲
BODY_TABS = '.md [role="tab"]'
BODY_DETAILS = ".md details.mdmark-collapsible"


def stateful_body(link: str) -> str:
    """表（3 行）・組の名前を持たないタブ（2 つ）・`details`・既定で閉じる「記録」と、別の資料 link への ID のリンクを持つ本文を返却する。"""
    return f"""## 一覧

{link} を見る。

| 名前 | 件数 |
| --- | --- |
| い | 3 |
| あ | 1 |
| う | 2 |

<!-- tabs -->

### 手順

手順の段落です。

### 例

例の段落です。

<!-- /tabs -->

<!-- details: {{"title": "内訳"}} -->

内訳の段落です。

<!-- /details -->

## 記録
{CLOSED_MARKER}

記録の段落です。
"""


def fold_button(area: Locator, heading: str) -> Locator:
    """見出し heading の開閉のボタンを返却する。"""
    return area.get_by_role("button", name=f"{heading}を開閉", exact=True)


def change_state(area: Locator) -> None:
    """`stateful_body` の表を名前の降順（1 回目の押下）に並べ替え、2 つ目のタブを選び、`details` と「記録」を開く。"""
    area.locator(".md button.mdmark-sort").first.click(timeout=BODY_TIMEOUT_MS)
    area.locator(BODY_TABS).nth(1).click()
    area.locator(f"{BODY_DETAILS} > summary").click()
    fold_button(area, "記録").click()


def assert_initial_state(area: Locator) -> None:
    """表が記載順、タブが 1 つ目で、`details` と「記録」が閉じていることを確認する。"""
    expect(area.locator(FIRST_CELLS)).to_have_text(["い", "あ", "う"], timeout=BODY_TIMEOUT_MS)
    expect(area.locator(BODY_TABS).nth(0)).to_have_attribute("aria-selected", "true")
    expect(area.locator(BODY_DETAILS)).to_have_js_property("open", value=False)
    expect(fold_button(area, "記録")).to_have_attribute("aria-expanded", "false")


def assert_changed_state(area: Locator) -> None:
    """表が名前の降順、タブが 2 つ目で、`details` と「記録」が開いていることを確認する。"""
    expect(area.locator(FIRST_CELLS)).to_have_text(["う", "い", "あ"], timeout=BODY_TIMEOUT_MS)
    expect(area.locator(BODY_TABS).nth(1)).to_have_attribute("aria-selected", "true")
    expect(area.locator(BODY_DETAILS)).to_have_js_property("open", value=True)
    expect(fold_button(area, "記録")).to_have_attribute("aria-expanded", "true")
