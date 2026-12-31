"""React のプレビュー（SPA）を開く結合テストの共通の関数。

`preview_url` が返却した URL のワークスペースの経路 `/w/{ワークスペース}/` を開き、本文の区画に中身が入るまで待つ。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import urlsplit

from playwright.sync_api import ConsoleMessage, Error, Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

if TYPE_CHECKING:
    from collections.abc import Callable

# 本文の区画の中身（タイルか、記録を読み込めなかった表示）
SPA_CONTENT_SELECTOR = "main#main > div > *"

# 画面を開いてから SPA が描き終わるまで待つ上限ミリ秒。
# 負荷が高い間（1 コアあたりの負荷 2.4）に実測した最大値 2.47 秒の 10 倍を切り上げた値
SPA_RENDER_TIMEOUT_MS = 30_000

# npm ci で入る axe-core の配布ファイル（リポジトリの直下からの位置）
AXE_SCRIPT = Path(__file__).resolve().parents[3] / "node_modules" / "axe-core" / "axe.min.js"

# 画面全体に WCAG 2.1 の A・AA の規則を適用し、違反した規則と要素の目印を返却する
AXE_WCAG_JS = """async () => {
  const result = await axe.run(document, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
  });
  return result.violations.flatMap((rule) => rule.nodes.map((node) => `${rule.id}: ${node.target.join(" ")}`));
}"""


@dataclass
class ConsoleErrors:
    """開いた画面のコンソールのエラーと、未処理の例外。"""

    messages: list[str] = field(default_factory=list)
    exceptions: list[str] = field(default_factory=list)


def spa_url(preview_url: str, search: str = "") -> str:
    """`preview_url` が返却した URL のワークスペースの経路 `/w/{ワークスペース}/` に search を付けた URL を返却する。"""
    parts = urlsplit(preview_url)
    workspace_base = parts.path.rsplit("/", 1)[0]
    return f"{parts.scheme}://{parts.netloc}{workspace_base}/{search}"


def watch_console(page: Page) -> ConsoleErrors:
    """画面のコンソールのエラーと未処理の例外を集め始め、集めた先を返却する。"""
    errors = ConsoleErrors()

    def _on_console(message: ConsoleMessage) -> None:
        """エラーのメッセージだけを残す。"""
        if message.type == "error":
            errors.messages.append(message.text)

    def _on_page_error(error: Error) -> None:
        """未処理の例外を残す。"""
        errors.exceptions.append(error.message)

    page.on("console", _on_console)
    page.on("pageerror", _on_page_error)
    return errors


def open_spa(page: Page, preview_url: str, search: str = "", *, wait_until: Literal["commit", "load"] = "load") -> Page:
    """SPA を開き、本文の区画に中身が入るのを待つ。書体の CSS を保留したまま開く場合は、`load` が届かないため `wait_until` を `commit` にする。"""
    page.goto(spa_url(preview_url, search), timeout=SPA_RENDER_TIMEOUT_MS, wait_until=wait_until)
    page.wait_for_selector(SPA_CONTENT_SELECTOR, state="attached", timeout=SPA_RENDER_TIMEOUT_MS)
    return page


def open_doc_loaded(page: Page, preview_url: str, item_id: str, text: str) -> None:
    """Markdown の本文に text を持つ資料 item_id の詳細を開き、本文を描き直す契機になるスレッドと mdmark を読み込み終えるのを待つ。"""
    with page.expect_response("**/api/threads"):
        open_spa(page, preview_url, f"?tab=docs&id={item_id}")
    page.locator(".md").get_by_text(text).wait_for(timeout=SPA_RENDER_TIMEOUT_MS)


def wcag_violations(page: Page) -> list[str]:
    """画面全体に WCAG 2.1 の A・AA の規則を適用し、違反を `{規則}: {要素}` の行で返却する。"""
    if not cast("object", page.evaluate("typeof axe !== 'undefined'")):
        page.add_script_tag(path=str(AXE_SCRIPT))
    violations = cast("list[str]", page.evaluate(AXE_WCAG_JS))
    return violations


# トップバーの下に並ぶタブのバーの読み上げの名前
TABS_NAME = "項目の種類"

# 要素の位置を比べるときに許可するずれ（px。小数の丸め）
BOX_TOLERANCE = 1


def assert_below_topbar(page: Page, element: Locator) -> None:
    """要素の上端がトップバーとタブの下端以上で、下端が画面の下端にあることを確認する。"""
    tabs = page.get_by_role("navigation", name=TABS_NAME).bounding_box()
    box = element.bounding_box()
    viewport = page.viewport_size
    assert tabs is not None
    assert box is not None
    assert viewport is not None
    assert box["y"] >= tabs["y"] + tabs["height"] - BOX_TOLERANCE
    assert abs(box["y"] + box["height"] - viewport["height"]) <= BOX_TOLERANCE


def assert_beside(main: Locator, panel: Locator, *, width: int) -> None:
    """パネルが width の幅で、左端を本文の右端に接して並ぶことを確認する。"""
    main_box = main.bounding_box()
    panel_box = panel.bounding_box()
    assert main_box is not None
    assert panel_box is not None
    assert abs(panel_box["width"] - width) <= BOX_TOLERANCE
    assert abs((main_box["x"] + main_box["width"]) - panel_box["x"]) <= BOX_TOLERANCE


def assert_bottom_aligned(inner: Locator, outer: Locator) -> None:
    """内側の要素の下端が外側の要素の下端と一致することを確認する。"""
    inner_box = inner.bounding_box()
    outer_box = outer.bounding_box()
    assert inner_box is not None
    assert outer_box is not None
    assert abs((inner_box["y"] + inner_box["height"]) - (outer_box["y"] + outer_box["height"])) <= BOX_TOLERANCE


# mdmark のコメントのボタンを押すまでに範囲を選び直す回数（描いた直後に mdmark が範囲の中身を描き直すと選択が外れるため）
COMMENT_ADD_ATTEMPTS = 3

# 1 回の選択で mdmark のコメントのボタンを押せるまで待つ時間（ms）
COMMENT_ADD_TIMEOUT_MS = 10_000


# 要素の中で、始めの語から終わりの語までを、行をまたいで選ぶ
SELECT_BETWEEN_JS = """([selector, from, to]) => {
  const holder = [...document.querySelectorAll(selector)].find((element) => element.textContent.includes(from));
  const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
  const texts = [];
  while (walker.nextNode() !== null) texts.push(walker.currentNode);
  const first = texts.find((node) => node.data.includes(from));
  const last = texts.find((node) => node.data.includes(to));
  const range = document.createRange();
  range.setStart(first, first.data.indexOf(from));
  range.setEnd(last, last.data.indexOf(to) + to.length);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  holder.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
}"""


def press_comment_add(scope: Locator, select: Callable[[], object]) -> None:
    """文字を選んで、scope の中の mdmark のコメントのボタンを押す。"""
    _press_selection_button(scope.locator("button.mdmark-comment-add"), select)


def press_selection_search(scope: Locator, select: Callable[[], object]) -> None:
    """文字を選んで、scope の中の、mdmark のコメントのボタンの右に並ぶ検索のボタンを押す。"""
    _press_selection_button(scope.locator("button.mdmark-comment-add ~ * button.mdmark-selection-action"), select)


def _press_selection_button(button: Locator, select: Callable[[], object]) -> None:
    """文字を選んで、選んだ箇所に出るボタンを押す。押す前に選択が外れたら選び直す。"""
    # 本文と値ごとにボタンの要素があるため、出ているものだけを押す
    button = button.filter(visible=True)
    for _ in range(COMMENT_ADD_ATTEMPTS - 1):
        select()
        try:
            button.click(timeout=COMMENT_ADD_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            continue
        return
    select()
    button.click()
