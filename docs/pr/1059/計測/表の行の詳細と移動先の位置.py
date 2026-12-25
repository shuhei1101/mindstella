"""v0.17.2 の配布物を読み込む実際の画面で、行の詳細の中の見出し行と、表の中への移動先の位置を測る。

Usage:
# tests/integration/preview/ へ test_ で始まる名前でコピーし、リポジトリの直下で実行する
pytest tests/integration/preview/{コピーした名前} -v -s
# 別のバージョンの配布物で測る場合は、環境変数 MDMARK_COMMIT に mdmark の commit を指定する
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

import mdmark_cdn_fixtures
from preview_spa_helpers import open_spa

# 環境変数 MDMARK_COMMIT を指定した場合は、その commit の配布物に差し替える
if commit := os.environ.get("MDMARK_COMMIT"):
    mdmark_cdn_fixtures.UPSTREAM_URL = mdmark_cdn_fixtures.UPSTREAM_URL.replace(mdmark_cdn_fixtures.MDMARK_DIST_COMMIT, commit)

if TYPE_CHECKING:
    from playwright.sync_api import Page

INNER = "| 内の列 | 内の値 |\n| --- | --- |\n" + "".join(f"| 内{i} | [内のリンク{i}](https://example.com/in{i}) |\n" for i in range(1, 61))
BODY = (
    "[詳細へ移る](#詳細の中の見出し)\n\n| 名前 | 値 |\n| --- | --- |\n"
    + "".join(f"| 行{i} | [リンク{i}](https://example.com/{i}) |\n" for i in range(1, 81))
    + f'\n<!-- row-detail: {{"at": 40}} -->\n\n### 詳細の中の見出し\n\n{INNER}\n<!-- /row-detail -->\n\n'
    + "段落。\n\n" * 60
)

# 表の要素の上端・下端を返却する（本文の外の表と、行の詳細の中の表）
MEASURE = """(body) => {
  const outer = body.querySelector("table"); const inner = outer.querySelector("table");
  const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.top), Math.round(r.bottom)]; };
  const heading = outer.querySelector("h1,h2,h3,h4,h5");
  return { 詳細: outer.querySelector(".mdmark-row-detail").hidden ? "閉" : "開", 外の見出し行: box(outer.tHead.rows[0].cells[0]), 内の見出し行: box(inner.tHead.rows[0].cells[0]), 内の表: box(inner),
    内の1行目: box(inner.tBodies[0].rows[0]), 詳細の見出し: box(heading), 画面の高さ: innerHeight };
}"""


def test_table_display(page: Page, make_item, make_workspace, start_server) -> None:
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": BODY})
    result = start_server().call("preview_url", workspace=str(root))
    page.set_viewport_size({"width": 1280, "height": 800})
    open_spa(page, str(result.data["url"]), "?tab=docs&id=A-1")
    body = page.get_by_role("complementary", name="詳細").locator(".md:not(.md-value)")
    body.locator("table table").first.wait_for(state="attached", timeout=20000)
    page.wait_for_timeout(1000)

    def show(name: str) -> None:
        page.wait_for_timeout(1000)
        print(f"\n{name}: {json.dumps(body.evaluate(MEASURE), ensure_ascii=False)}")

    print("\nversion():", page.evaluate("import(performance.getEntriesByType('resource').map((r) => r.name).find((n) => n.includes('mdmark') && n.endsWith('index.js'))).then((m) => m.version())"))
    print("\nmdmark:", page.evaluate("[...performance.getEntriesByType('resource')].map((r) => r.name).filter((n) => n.includes('mdmark') && n.endsWith('.js'))[0]"))
    def shift_tab(start: str, times: int, header: str) -> None:
        """start のリンクから Shift + Tab で上へ移り、各移動先が見出し行に隠れないかを測る。"""
        body.get_by_role("link", name=start, exact=True).focus()
        rows = []
        for _ in range(times):
            page.keyboard.press("Shift+Tab")
            page.wait_for_timeout(50)
            rows.append(page.evaluate(
                "(h) => { const a = document.activeElement.getBoundingClientRect(); const outer = document.querySelector('table:has(table)');"
                " const head = (h === '内' ? outer.querySelector('table') : outer).tHead.getBoundingClientRect();"
                " return [document.activeElement.textContent, Math.round(a.top - head.bottom)]; }", header))
        print(f"\n{header}の表: {start} から Shift + Tab で {times} 回移動: 最後の移動先 {rows[-1][0]}・移動先の上端と見出し行の下端の差の最小 {min(r[1] for r in rows)}px")

    shift_tab("リンク35", 30, "外")
    toc = page.get_by_role("complementary", name="詳細").get_by_role("button", name="目次")
    print("目次のボタン:", toc.count(), [b.get_attribute("aria-label") for b in toc.all()])
    toc.first.click()
    page.wait_for_timeout(500)
    page.get_by_role("complementary", name="詳細").get_by_role("link", name="詳細の中の見出し").last.click()
    show("目次で、閉じた詳細の中の見出しへ移った後")
    if body.locator("button[aria-controls='mdmark-detail-1']").get_attribute("aria-expanded") != "true":
        body.locator("button[aria-controls='mdmark-detail-1']").click()
    show("行の詳細を開いた状態")
    body.evaluate("(b) => b.querySelector('table table').tBodies[0].rows[30].scrollIntoView({ block: 'center' })")
    show("詳細の中の表の 31 行目までスクロールした後")
    shift_tab("内のリンク45", 40, "内")
    body.evaluate("(b) => b.querySelector('table').tBodies[0].rows[0].scrollIntoView({ block: 'center' })")
    link = page.get_by_role("complementary", name="詳細").get_by_role("link", name="詳細の中の見出し").last
    if not link.is_visible():
        toc.first.click()
    link.click()
    show("目次で、開いた詳細の中の見出しへ移った後")
