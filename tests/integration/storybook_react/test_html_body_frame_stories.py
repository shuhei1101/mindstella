"""部品設計『HTMLの本文の枠.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

from integration.browser_tab_helpers import WINDOW_OPEN_RECORDER_JS, new_tab_after, opened_tabs
from integration.storybook_react.storybook_frame_helpers import (
    EXTERNAL_PAGE_TITLE,
    FRAME_SELECTOR,
    FRAME_SETTLE_MS,
    frame_fit,
    frame_of,
    serve_external_pages,
    wait_frame_rendered,
)
from json_values import as_dict, as_float, as_list

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from playwright.sync_api import Page, Route, ViewportSize

    from .storybook_react_fixture_types import OpenStory

# 部品が描き終わったとみなす要素（描画のライブラリを読み込んでから描く部品は、読み込み終わるまで待つ）
READY = "#storybook-root iframe"


def _open_ready(open_story: OpenStory, story_id: str) -> Page:
    """ストーリーを開き、部品が描き終わるまで待つ。"""
    page = open_story(story_id)
    page.wait_for_selector(READY, state="attached", timeout=STORY_TIMEOUT_MS)
    return page


# 描く前の枠の高さ
LOADING_HEIGHT = "120px"

# 描く前の枠の高さ（px の数値）
LOADING_HEIGHT_PX = 120

# 幅の狭い画面の幅と高さ
NARROW_VIEWPORT: ViewportSize = {"width": 390, "height": 844}

# 枠の中の文書が横にはみ出していないかを返却する
OVERFLOWS_X_SCRIPT = """() => {
    const doc = document.querySelector('iframe.html-frame').contentDocument.documentElement;
    return doc.scrollWidth > doc.clientWidth;
}"""

# 差分のマーカーを付けた要素の本文・マーカーの種類・輪郭の線の種類を返却する
MARKS_SCRIPT = """() => [...document.querySelector('iframe.html-frame').contentDocument.querySelectorAll('p')].map((p) => [
    p.textContent,
    p.getAttribute('data-df'),
    getComputedStyle(p).outlineStyle,
])"""

# 枠を 2 つ作り、選んだ文を通知する受け手が呼ばれた回数を返却する（selectable の真偽で比べる）
# 枠の中の段落を選び、選び終えた操作を通知し、ストーリーが数えた「選び終えた」の回数を返却する
SELECT_NOTICE_SCRIPT = """async () => {
    const frame = document.querySelector('iframe.html-frame');
    const doc = frame.contentDocument;
    const range = doc.createRange();
    range.selectNodeContents(doc.querySelector('p'));
    const selection = doc.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    doc.dispatchEvent(new Event('pointerup'));
    await new Promise((resolve) => setTimeout(resolve, 100));
    return Number(document.querySelector('[data-selects]').dataset.selects);
}"""


def test_rendered(open_story: OpenStory) -> None:
    """見出し・段落・表・図を描き、枠の高さが中身に合って、枠の中にスクロールのバーが出ない（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--rendered")
    wait_frame_rendered(page)
    frame = frame_of(page)
    # 検証
    assert page.get_attribute(FRAME_SELECTOR, "sandbox") == "allow-same-origin"
    assert frame.locator("h1").inner_text() == "画面の流れ"
    assert frame.locator("table").count() == 1
    assert frame.locator("svg").count() == 1
    fit = frame_fit(page)
    assert fit["bottom"] <= fit["height"]
    assert fit["later_height"] == fit["height"]
    assert cast("object", frame.evaluate("document.documentElement.style.overflowY")) == "hidden"
    # 背景は白で、資料の色のまま
    assert (
        cast("object", page.eval_on_selector(FRAME_SELECTOR, "e => getComputedStyle(e).backgroundColor"))
        == "rgb(255, 255, 255)"
    )


def test_style_isolated(open_story: OpenStory) -> None:
    """本文の `<style>` が `*`・`body`・`p` を塗っても、枠の外部の見出し・段落は変わらない（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--style-isolated")
    wait_frame_rendered(page)
    # 検証
    outside = as_dict(cast("object", page.evaluate(
        """() => {
            const p = document.querySelector('#storybook-root > div > p');
            const h2 = document.querySelector('#storybook-root > div > h2');
            const style = getComputedStyle(p);
            return {
                color: style.color,
                bodyColor: getComputedStyle(document.body).color,
                background: style.backgroundColor,
                pMargin: style.marginTop,
                h2Margin: getComputedStyle(h2).marginTop,
            };
        }"""
    )))
    assert outside["color"] == outside["bodyColor"]
    assert outside["background"] == "rgba(0, 0, 0, 0)"
    assert outside["pMargin"] != "40px"
    assert outside["h2Margin"] != "40px"
    # 枠の中では本文の CSS が有効になる
    inside = cast("object", frame_of(page).eval_on_selector("p", "e => getComputedStyle(e).color"))
    assert inside == "rgb(255, 0, 0)"


def test_loading(open_story: OpenStory) -> None:
    """描く前の枠は 120px の高さを取り、まだ描き終えていない（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--loading")
    # 検証
    assert page.locator(FRAME_SELECTOR).count() == 1
    assert (
        cast("object", page.eval_on_selector(FRAME_SELECTOR, "e => getComputedStyle(e).height")) == LOADING_HEIGHT
    )
    assert page.locator(f"{FRAME_SELECTOR}[data-rendered]").count() == 0


def test_with_scripts(open_story: OpenStory) -> None:
    """スクリプト・`onerror` の画像・`onclick` のボタンを持つ本文は、見出し・段落を描き、ボタンを押しても何も起きない（正常系）。"""
    # 準備
    page = _open_ready(open_story, "shared-htmlbodyframe--with-scripts")
    wait_frame_rendered(page)
    frame = frame_of(page)
    # 実行
    frame.click("button")
    page.wait_for_timeout(FRAME_SETTLE_MS)
    # 検証
    assert frame.locator("h1").inner_text() == "保存のボタンの見本"
    assert frame.locator("p").inner_text() == "下のボタンを押しても何も起きません。"
    body_text = frame.inner_text("body")
    assert "動きました" not in body_text


def test_code_block(open_story: OpenStory) -> None:
    """`html` のコードブロックは、枠の中で選んでも「選び終えた」を通知せず、短い本文では枠が縮む（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--code-block")
    wait_frame_rendered(page)
    # 検証
    assert page.get_attribute(FRAME_SELECTOR, "title") == "html のコードブロック"
    assert frame_of(page).locator("p").inner_text() == "コードブロックの HTML"
    # 描く前の 120px より短い本文なので、枠が縮み、中身が切れず、伸び続けない
    fit = frame_fit(page)
    assert fit["height"] < LOADING_HEIGHT_PX
    assert fit["bottom"] <= fit["height"]
    assert fit["later_height"] == fit["height"]
    assert cast("object", page.evaluate(SELECT_NOTICE_SCRIPT)) == 0
    # 選べる枠（本文の HTML）なら、同じ操作で通知する
    selectable = _open_ready(open_story, "shared-htmlbodyframe--rendered")
    wait_frame_rendered(selectable)
    assert as_float(cast("object", selectable.evaluate(SELECT_NOTICE_SCRIPT))) >= 1


def test_diff_marks(open_story: OpenStory) -> None:
    """変えた段落に破線、追加した段落に実線のマーカーを付け、ほかの段落には付けない（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--diff-marks")
    wait_frame_rendered(page)
    # 検証（段落の本文・マーカーの種類・輪郭の線）
    marks = as_list(cast("object", page.evaluate(MARKS_SCRIPT)))
    assert [as_list(mark)[0] for mark in marks] == [
        "一つ目の段落",
        "変えた二つ目の段落",
        "三つ目の段落",
        "足した四つ目の段落",
    ]
    assert [as_list(mark)[1] for mark in marks] == [None, "chg", None, "add"]
    assert [as_list(mark)[2] for mark in marks] == ["none", "dashed", "none", "solid"]


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px でも、本文の図・表が枠の幅に収まる（正常系）。"""
    # 準備
    page = _open_ready(open_story, "shared-htmlbodyframe--narrow")
    page.set_viewport_size(NARROW_VIEWPORT)
    page.wait_for_function("innerWidth === 390")
    wait_frame_rendered(page)
    # 検証
    assert cast("object", page.evaluate(OVERFLOWS_X_SCRIPT)) is False
    fit = frame_fit(page)
    assert fit["bottom"] <= fit["height"]
    assert fit["later_height"] == fit["height"]


def test_viewport_relative(open_story: OpenStory) -> None:
    """本文が枠の高さを基準にする CSS（`100%`・`vh`）を持っても、枠は伸び続けず、中身が切れない（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, "shared-htmlbodyframe--viewport-relative")
    wait_frame_rendered(page)
    # 検証
    fit = frame_fit(page)
    assert fit["bottom"] <= fit["height"]
    assert fit["later_height"] == fit["height"]


# 枠を縦にスクロールさせる領域（ストーリーの `AnchorLinks`）
STORY_SCROLLER = "#story-scroller"

# 領域のスクロールの位置
SCROLL_TOP_SCRIPT = "(selector) => document.querySelector(selector).scrollTop"

# 枠の中の `id` の要素が、領域の見える範囲に入っているかを返却する
ANCHOR_VISIBLE_SCRIPT = """([scroller, id]) => {
    const frame = document.querySelector('iframe.html-frame');
    const target = frame.contentDocument.getElementById(id);
    const box = document.querySelector(scroller).getBoundingClientRect();
    const top = frame.getBoundingClientRect().top + frame.clientTop + target.getBoundingClientRect().top;
    return top >= box.top - 1 && top + target.getBoundingClientRect().height <= box.bottom + 1;
}"""


def test_links(open_story: OpenStory) -> None:
    """外部のページへのリンクを押すと、枠の中の本文は残り、リンク先が新規のタブで開く。相対の URL と `javascript:` のリンクは、押しても何も起きない（正常系）。"""
    # 準備
    page = _open_ready(open_story, "shared-htmlbodyframe--links")
    serve_external_pages(page)
    wait_frame_rendered(page)
    frame = frame_of(page)
    tabs = opened_tabs(page)
    # 実行・検証（target を持たないリンク）
    tab = new_tab_after(page, lambda: frame.click("#link-https"))
    assert tab.url == "https://example.com/"
    assert tab.title() == EXTERNAL_PAGE_TITLE
    assert cast("object", tab.evaluate("window.opener")) is None
    assert opened_tabs(page) == tabs + 1
    # 実行・検証（target="_blank" のリンク）
    tab = new_tab_after(page, lambda: frame.click("#link-blank"))
    assert tab.url == "https://example.com/blank"
    assert opened_tabs(page) == tabs + 2
    # 実行・検証（mailto: のリンクは window.open で開く）
    page.evaluate(WINDOW_OPEN_RECORDER_JS)
    frame.click("#link-mailto")
    assert cast("object", page.evaluate("window.__opens")) == [
        ["mailto:a@example.com", "_blank", "noopener,noreferrer"]
    ]
    # 実行（相対の URL と javascript: のリンク）
    frame.click("#link-relative")
    frame.click("#link-javascript")
    page.wait_for_timeout(FRAME_SETTLE_MS)
    # 検証（開かず、枠の中の本文は残り、スクリプトは動かない）
    assert len(as_list(cast("object", page.evaluate("window.__opens")))) == 1
    assert opened_tabs(page) == tabs + 2
    assert frame.locator("h1").inner_text() == "リンクの見本"
    assert cast("object", frame.evaluate("location.href")) == "about:srcdoc"
    assert "動きました" not in frame.inner_text("body")


def test_anchor_links(open_story: OpenStory) -> None:
    """`#usage` のリンクを押すと、領域が見出しの位置までスクロールされ、新規のタブは開かない。`#none` のリンクは、押しても何も起きない（正常系）。"""
    # 準備
    page = _open_ready(open_story, "shared-htmlbodyframe--anchor-links")
    wait_frame_rendered(page)
    frame = frame_of(page)
    tabs = opened_tabs(page)
    assert cast("object", page.evaluate(ANCHOR_VISIBLE_SCRIPT, [STORY_SCROLLER, "usage"])) is False
    # 実行（#usage のリンク）
    frame.click("#link-usage")
    page.wait_for_function(ANCHOR_VISIBLE_SCRIPT, arg=[STORY_SCROLLER, "usage"])
    # 検証
    assert as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT, STORY_SCROLLER))) > 0
    assert opened_tabs(page) == tabs
    # 実行（#none のリンク。クリックが要素を見える位置へスクロールしないよう、先頭へ戻してから押す）
    page.evaluate(
        "(selector) => { document.querySelector(selector).scrollTop = 0; }", STORY_SCROLLER
    )
    frame.click("#link-none")
    page.wait_for_timeout(FRAME_SETTLE_MS)
    # 検証
    assert cast("object", page.evaluate(SCROLL_TOP_SCRIPT, STORY_SCROLLER)) == 0
    assert opened_tabs(page) == tabs
    assert cast("object", frame.evaluate("location.href")) == "about:srcdoc"


def test_links_while_loading(page: Page, storybook_react_url: str) -> None:
    """画像の応答を待っている間も、枠の高さが中身に合い、外部のページへのリンクは新規のタブを 1 つのみ開いて枠の中の本文を残し、`#usage` のリンクは領域を見出しまでスクロールする（正常系）。"""
    # 準備（画像の要求には応答しない。Storybook の Service Worker を通した要求も受けるため、context に付ける）
    held: list[Route] = []
    serve_external_pages(page)
    page.context.route("**/files/slow.png", lambda route: held.append(route))
    # 画像が画面の読み込みの完了を待たせることがあるため、完了を待たずに枠が描き終わるのを待つ
    page.goto(f"{storybook_react_url}/iframe.html?id=shared-htmlbodyframe--links-while-loading&viewMode=story", wait_until="commit", timeout=STORY_TIMEOUT_MS)
    wait_frame_rendered(page)
    frame = frame_of(page)
    tabs = opened_tabs(page)
    # 検証
    fit = frame_fit(page)
    assert fit["height"] > LOADING_HEIGHT_PX
    assert fit["bottom"] <= fit["height"]
    assert fit["later_height"] == fit["height"]
    # 実行（外部のページへのリンク）
    tab = new_tab_after(page, lambda: frame.click("#link-https"))
    # 検証
    assert tab.url == "https://example.com/"
    assert opened_tabs(page) == tabs + 1
    assert cast("object", frame.evaluate("location.href")) == "about:srcdoc"
    # 実行（#usage のリンク）
    assert cast("object", page.evaluate(ANCHOR_VISIBLE_SCRIPT, [STORY_SCROLLER, "usage"])) is False
    frame.click("#link-usage")
    # 検証
    page.wait_for_function(ANCHOR_VISIBLE_SCRIPT, arg=[STORY_SCROLLER, "usage"])
    assert opened_tabs(page) == tabs + 1
    # 検証（ここまでの間、画像の応答は終わっていない）
    assert len(held) == 1
    assert cast("object", frame.evaluate("document.querySelector('#slow-image').complete")) is False


# スクロールした後に返却する画像（幅 8px・高さ 400px）
LATE_IMAGE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="8" height="400"></svg>'

# 枠の中の画像を読み込み終え、枠の高さが中身の高さに合ったか
LATE_IMAGE_FITS_JS = """() => {
    const frame = document.querySelector('iframe.html-frame');
    const image = frame.contentDocument.getElementById('late-image');
    const height = frame.contentDocument.documentElement.getBoundingClientRect().height;
    return image.naturalHeight === 400 && Math.abs(frame.clientHeight - height) <= 1;
}"""


def test_keep_scroll_position(page: Page, storybook_react_url: str) -> None:
    """下までスクロールした後に画像の応答が届いて枠の高さが変わっても、領域のスクロール位置は変わらない（正常系）。"""
    # 準備（画像の要求は、スクロールした後に返却する）
    held: list[Route] = []
    page.context.route("**/files/late.png", lambda route: held.append(route))
    page.goto(f"{storybook_react_url}/iframe.html?id=shared-htmlbodyframe--keep-scroll-position&viewMode=story", wait_until="commit", timeout=STORY_TIMEOUT_MS)
    wait_frame_rendered(page)
    before_height = frame_fit(page)["height"]
    page.evaluate("(selector) => { const area = document.querySelector(selector); area.scrollTop = area.scrollHeight; }", STORY_SCROLLER)
    before = as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT, STORY_SCROLLER)))
    assert before > 0
    assert len(held) == 1
    # 実行
    held[0].fulfill(status=200, content_type="image/svg+xml", body=LATE_IMAGE_SVG)
    page.wait_for_function(LATE_IMAGE_FITS_JS)
    page.wait_for_timeout(FRAME_SETTLE_MS)
    # 検証
    assert frame_fit(page)["height"] > before_height
    assert cast("object", page.evaluate(SCROLL_TOP_SCRIPT, STORY_SCROLLER)) == before


# 部品設計の状態
STATES = (
    "shared-htmlbodyframe--rendered",
    "shared-htmlbodyframe--style-isolated",
    "shared-htmlbodyframe--loading",
    "shared-htmlbodyframe--with-scripts",
    "shared-htmlbodyframe--code-block",
    "shared-htmlbodyframe--diff-marks",
    "shared-htmlbodyframe--viewport-relative",
    "shared-htmlbodyframe--links",
    "shared-htmlbodyframe--anchor-links",
    "shared-htmlbodyframe--narrow",
    "shared-htmlbodyframe--links-while-loading",
    "shared-htmlbodyframe--keep-scroll-position",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []
