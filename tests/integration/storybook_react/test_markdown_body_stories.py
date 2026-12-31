"""部品設計『Markdownの本文.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from json_values import as_dict, as_dicts, as_float, as_list

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（動作環境の最も狭い画面の幅 320px）
NARROW_SIZE: ViewportSize = {"width": 320, "height": 844}

# 位置の比べで許可する差（px）
TOLERANCE_PX = 2

# 見せ方を適用し終わり、操作の後の描き直しが済むまで待つミリ秒
SETTLE_MS = 500

# mdmark の表の入れ物・横のスクロールの区画・本文の区画の状態と、ピン止めした列の見出しを返却する
_TABLE_JS = """() => {
    const scroll = document.querySelector('.mdmark .mdmark-table .mdmark-table-scroll');
    const md = document.querySelector('.mdmark');
    const edge = scroll.getBoundingClientRect().left;
    return {
        scrolls: scroll.scrollWidth > scroll.clientWidth,
        scrolled: scroll.scrollLeft > 0,
        mdScrolls: md.scrollWidth > md.clientWidth,
        pinned: [...scroll.querySelectorAll('thead th.is-pinned-col')].map((cell) => cell.textContent.trim()),
        pinnedLefts: [...scroll.querySelectorAll('thead th.is-pinned-col')].map((cell) => cell.getBoundingClientRect().left - edge),
    };
}"""

# 本文の区画・表の入れ物・セルのうち、画面の CSS が適用した見た目の規則（MindStella の表の見せ方のマーカー）の数を返却する
_OVERRIDES_JS = """() => document.querySelectorAll(
    '.mdmark [data-col-size], .mdmark [data-fade], .mdmark .md-table-wrap, .mdmark .md-table-frame, .mdmark button.md-pin, .mdmark .md-pinned, .mdmark table.md-head-stick, .mdmark table.md-stripes'
).length"""


def _open(open_story: OpenStory, state: str) -> Page:
    """ストーリーを開き、見せ方を適用し終わるまで少し待つ。"""
    page = open_story(f"shared-markdownbody--{state}")
    page.wait_for_selector(".md > *", state="attached", timeout=STORY_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    return page


def _pin_pressed(page: Page) -> dict[str, str | None]:
    """ピン止めのボタンの読み上げの名前ごとの aria-pressed を返却する。"""
    return cast("dict[str, str | None]", cast("object", page.evaluate(
        "() => Object.fromEntries([...document.querySelectorAll('.mdmark button.mdmark-pin')].map((b) => [b.getAttribute('aria-label'), b.getAttribute('aria-pressed')]))"
    )))


def test_mdmark_table(open_story: OpenStory) -> None:
    """8 列の表を mdmark の表で描く。並べ替え・ピン止め・列の幅の変更のボタンは mdmark のまま。表の中だけが横にスクロールし、描いた直後はどの列も左端に留まらない。画面の CSS の見せ方は無い（正常系）。"""
    # 準備・実行
    page = _open(open_story, "mdmark-table")
    table = as_dict(cast("object", page.evaluate(_TABLE_JS)))
    pressed = _pin_pressed(page)
    # 検証（mdmark の表の部品で描き、列ごとのピン止めと列の幅の変更、並べ替えのボタンを持つ）
    assert page.locator(".mdmark .mdmark-table").count() == 1
    assert len(pressed) == 8
    assert page.locator(".mdmark .mdmark-table .mdmark-col-resize").count() == 8
    assert page.locator(".mdmark .mdmark-table button.mdmark-sort").count() >= 1
    # 検証（描いた直後はどの列もピン止めしない。mdmark の既定）
    assert [label for label, value in pressed.items() if value == "true"] == []
    assert table["pinned"] == []
    # 検証（表の中だけが横にスクロールし、本文の区画はスクロールしない）
    assert table["scrolls"] is True
    assert table["mdScrolls"] is False
    # 検証（画面の CSS の列の幅・フェード・固定・しま模様は無い）
    assert cast("object", page.evaluate(_OVERRIDES_JS)) == 0


def test_pinned_columns(open_story: OpenStory) -> None:
    """「ID」と「名前」のピン止めのボタンを押して右へスクロールした。ID と名前の 2 列が左端に留まり、状態の列は留まらない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "pinned-columns")
    table = as_dict(cast("object", page.evaluate(_TABLE_JS)))
    pressed = _pin_pressed(page)
    # 検証（ID と名前のピン止めのボタンが押された状態）
    assert [label for label, value in pressed.items() if value == "true"] == ["「ID」の列をピン止め", "「名前」の列をピン止め"]
    assert table["pinned"] == ["ID", "名前"]
    # 検証（右へスクロールしても、2 列は表の左端から並んで見えている）
    assert table["scrolled"] is True
    assert abs(as_float(as_list(table["pinnedLefts"])[0])) <= TOLERANCE_PX
    assert table["pinnedLefts"] == sorted(as_float(left) for left in as_list(table["pinnedLefts"]))
    status_left = as_float(cast("object", page.evaluate(
        "() => { const s = document.querySelector('.mdmark .mdmark-table-scroll'); return [...s.querySelectorAll('thead th')][1].getBoundingClientRect().left - s.getBoundingClientRect().left; }"
    )))
    assert status_left < 0


def test_opaque_background(open_story: OpenStory) -> None:
    """本文の背景は透明で、ピン止めのボタンで留めた列は周りの面の色（`--mantine-color-default` を指定した `--mdmark-color-bg-opaque`）で塗られる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "opaque-background")
    colors = as_dict(cast("object", page.evaluate(
        """() => {
            const md = document.querySelector('.mdmark');
            const probe = document.createElement('div');
            probe.style.backgroundColor = 'var(--mantine-color-default)';
            md.appendChild(probe);
            const surface = getComputedStyle(probe).backgroundColor;
            probe.remove();
            return {
                md: getComputedStyle(md).backgroundColor,
                pinned: getComputedStyle(document.querySelector('.mdmark td.is-pinned-col')).backgroundColor,
                surface,
            };
        }"""
    )))
    # 検証
    assert colors["md"] == "rgba(0, 0, 0, 0)"
    assert colors["pinned"] == colors["surface"]
    assert as_dict(cast("object", page.evaluate(_TABLE_JS)))["scrolled"] is True


def test_sections(open_story: OpenStory) -> None:
    """上位 2 つの階層の見出しの頭に開閉の矢印を配置し、開いた状態で描く。中身の無い見出しには配置しない。見出しの文言は選べる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "sections")
    labels = cast("object", page.evaluate(
        "() => [...document.querySelectorAll('button.md-fold')].map((b) => b.getAttribute('aria-label'))"
    ))
    box = page.locator("button.md-fold").first.bounding_box()
    # 検証（候補・料金・まとめに矢印があり、内訳・付録には無い。全て開いている）
    assert labels == ["候補を開閉", "料金を開閉", "まとめを開閉"]
    assert page.locator("button.md-fold[aria-expanded=true]").count() == 3
    assert page.locator(".md-section-body[hidden]").count() == 0
    # 検証（矢印は 24px 以上。見出しの文言は矢印の外にあり、選べる）
    assert box is not None
    assert box["width"] >= 24
    assert box["height"] >= 24
    assert (
        cast("object", page.eval_on_selector(
            "h2:has(> button.md-fold[aria-label=候補を開閉])", "e => getComputedStyle(e).userSelect"
        ))
        != "none"
    )
    assert "候補" not in page.inner_text("button.md-fold[aria-label=候補を開閉]")


def test_folded(open_story: OpenStory) -> None:
    """「料金」の矢印を押して畳んだ。次の同じか上の階層の見出しまでを隠し、下の階層の見出しも一緒に隠す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "folded")
    opened = cast("object", page.eval_on_selector(
        "button.md-fold[aria-label=候補を開閉] svg", "e => getComputedStyle(e).transform"
    ))
    closed = cast("object", page.eval_on_selector(
        "button.md-fold[aria-label=料金を開閉] svg", "e => getComputedStyle(e).transform"
    ))
    # 検証
    assert page.get_attribute("button.md-fold[aria-label=料金を開閉]", "aria-expanded") == "false"
    assert page.get_attribute("button.md-fold[aria-label=候補を開閉]", "aria-expanded") == "true"
    assert (
        page.get_attribute(
            "h3:has(> button.md-fold[aria-label=料金を開閉]) + .md-section-body", "hidden"
        )
        == "until-found"
    )
    assert page.locator("h4:text-is('内訳')").is_visible() is False
    assert page.locator("h2:has(> button.md-fold[aria-label=まとめを開閉])").is_visible() is True
    # 検証（矢印の向きが変わる）
    assert opened != closed


def test_fold_off(open_story: OpenStory) -> None:
    """表示の設定でセクションの折りたたみをオフにした。見出しに開閉を配置しない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "fold-off")
    # 検証
    assert page.locator("button.md-fold").count() == 0
    assert page.locator(".md-section-body").count() == 0


def test_code_block(open_story: OpenStory) -> None:
    """言語を書き込んだコードブロックは mdmark のコードブロックのバー（言語の札・コピー）と行の部品と色分けで描き、画面の言語の札とコピーのボタンを重ねない。長い行は折り返さず、コードブロックの中だけで横にスクロールできる。言語の札とコピーのボタンは横にスクロールしても同じ位置に残る（正常系）。"""
    # 準備・実行
    page = _open(open_story, "code-block")
    blocks = page.locator(".md .mdmark-code")
    # 検証（札は言語を書き込んだものだけ。コピーのボタンはコードブロック 1 つに 1 つ。画面の札とボタンは無い）
    assert blocks.count() == 2
    assert blocks.nth(0).locator(".mdmark-code-lang").inner_text() == "bash"
    assert blocks.nth(1).locator(".mdmark-code-lang").count() == 0
    assert [blocks.nth(i).locator("button.mdmark-code-copy").count() for i in range(2)] == [1, 1]
    assert page.locator(".md .md-code, .md .code-lang, .md button.code-copy").count() == 0
    # 検証（長い行は折り返さず、コードブロックの中で横にスクロールする。札とボタンはスクロールしても動かない）
    pre = blocks.nth(0).locator("pre")
    before = cast("object", blocks.nth(0).evaluate(LABEL_AND_BUTTON_POSITIONS_JS))
    pre.evaluate("e => { e.scrollLeft = e.scrollWidth; }")
    after = cast("object", blocks.nth(0).evaluate(LABEL_AND_BUTTON_POSITIONS_JS))
    assert cast("object", pre.evaluate("e => e.scrollWidth > e.clientWidth && e.scrollLeft > 0"))
    assert pre.get_attribute("tabindex") == "0"
    assert before == after


# 言語の札とコピーのボタンの位置（コードブロックの枠からの距離）を読み込む
LABEL_AND_BUTTON_POSITIONS_JS = """(block) => {
    const box = block.getBoundingClientRect();
    return [".mdmark-code-lang", "button.mdmark-code-copy"].map((selector) => {
        const rect = block.querySelector(selector).getBoundingClientRect();
        return [rect.left - box.left, rect.top - box.top];
    });
}"""


def test_code_copied(open_story: OpenStory) -> None:
    """mdmark のコピーのボタンを押した直後。ボタンの見た目は mdmark のままで、コピーしたことを伝える領域がある（正常系）。"""
    # 準備・実行
    page = _open(open_story, "code-copied")
    first = page.locator(".md .mdmark-code").nth(0)
    # 検証（mdmark のボタンと状態の領域がある。画面のボタンは無い）
    assert first.locator("button.mdmark-code-copy").count() == 1
    assert first.locator("[role=status]").count() == 1
    assert page.locator(".md button.code-copy").count() == 0


def test_code_markdown_raw(open_story: OpenStory) -> None:
    """言語 markdown のコードブロック。描いた結果で出し、バーの「Raw」を押すと元の Markdown のコードに切り替わる（正常系）。"""
    # 準備・実行（ストーリーの play で「Raw」を押す）
    page = _open(open_story, "code-markdown-raw")
    raw = page.locator(".md .mdmark-code button.mdmark-code-raw")
    raw.wait_for(timeout=STORY_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    # 検証
    assert raw.get_attribute("aria-pressed") == "true"
    assert "## 見出し" in page.locator(".md .mdmark-code pre").first.inner_text()


def test_code_indent_guides(open_story: OpenStory) -> None:
    """言語 python の 2 階層の字下げを持つコードブロック。字下げの縦線と行の開閉のボタンがあり、キーワードが色分けされる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "code-indent-guides")
    block = page.locator(".md .mdmark-code").first
    block.locator(".mdmark-code-line").first.wait_for(timeout=STORY_TIMEOUT_MS)
    # 検証（字下げの行と縦線の背景・開閉のボタン・色分け）
    assert block.locator('.mdmark-code-line[data-indent="2"]').count() >= 1
    assert cast("object", block.locator('.mdmark-code-line[data-indent="1"]').first.evaluate("e => getComputedStyle(e).backgroundImage")) != "none"
    assert block.locator("button.mdmark-code-fold").count() >= 1
    assert block.locator(".hljs-keyword").count() >= 1


# 見出しごとに包む要素の直下の子の要素名と上の間（px）を読み込む
SECTION_GAPS_JS = """() => {
    const body = document.querySelector('.md .md-section-body');
    const space = parseFloat(getComputedStyle(document.querySelector('.mdmark')).getPropertyValue('--mdmark-space')) * parseFloat(getComputedStyle(document.documentElement).fontSize);
    return { space, children: [...body.children].map((e) => [e.tagName, parseFloat(getComputedStyle(e).marginBlockStart)]) };
}"""


def test_section_spacing(open_story: OpenStory) -> None:
    """見出しの下に段落・表・map の図・リストと小見出しを並べた本文。見出しごとに包む要素の直下のブロック同士に mdmark の本文と同じ間が空き、小見出しの上の間は mdmark の見出しの間のまま（正常系）。"""
    # 準備・実行
    page = _open(open_story, "section-spacing")
    page.wait_for_selector(".md .md-section-body h3", timeout=STORY_TIMEOUT_MS)
    gaps = as_dict(cast("object", page.evaluate(SECTION_GAPS_JS)))
    # 検証（先頭の後のブロックは mdmark の間。h3 は mdmark の h3 の 1.75 倍）
    children = cast("list[tuple[str, float]]", gaps["children"])
    blocks = [(tag, gap) for tag, gap in children[1:] if tag != "H3"]
    heading = [gap for tag, gap in children if tag == "H3"]
    assert len(blocks) >= 4
    assert all(abs(gap - as_float(gaps["space"])) <= TOLERANCE_PX for _, gap in blocks)
    assert len(heading) == 1
    assert abs(heading[0] - as_float(gaps["space"]) * 1.75) <= TOLERANCE_PX


def test_external_link(open_story: OpenStory) -> None:
    """本文に外部の URL へのリンクと、同じオリジン・# で始まるリンクを持つ。外部の URL へのリンクだけが target="_blank" と rel="noopener noreferrer" を持つ（正常系）。"""
    # 準備・実行
    page = _open(open_story, "external-link")
    links = as_dict(cast("object", page.evaluate("() => Object.fromEntries([...document.querySelectorAll('.md a[href]')].map((a) => [a.getAttribute('href'), [a.getAttribute('target'), a.getAttribute('rel')]]))")))
    # 検証
    assert links["https://example.com/"] == ["_blank", "noopener noreferrer"]
    assert links["/w/sample/"] == [None, None]
    assert links["#id=D-1"] == [None, None]


def test_callouts(open_story: OpenStory) -> None:
    """Alert の 5 種類の引用は、mdmark が種類の色の薄い面と細い枠の囲みと見出しで描き、見出しの頭に種類のアイコンを追加する。マーカーの無い引用は囲みにならない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "callouts")
    titles = cast("object", page.evaluate("() => [...document.querySelectorAll('.md .markdown-alert .markdown-alert-title')].map((e) => e.textContent.trim())"))
    kinds = cast("object", page.evaluate("() => [...document.querySelectorAll('.md .markdown-alert')].map((e) => e.className)"))
    borders = as_list(cast("object", page.evaluate("() => [...document.querySelectorAll('.md .markdown-alert')].map((e) => getComputedStyle(e).borderTopColor)")))
    fills = as_list(cast("object", page.evaluate("() => [...document.querySelectorAll('.md .markdown-alert')].map((e) => getComputedStyle(e).backgroundColor)")))
    plain = page.locator(".md blockquote")
    # 検証（種類ごとの見出しとアイコン。マーカーの文字は残らない）
    assert titles == ["補足", "ヒント", "重要", "警告", "注意"]
    assert kinds == [f"markdown-alert markdown-alert-{kind}" for kind in ("note", "tip", "important", "warning", "caution")]
    assert page.locator(".md .markdown-alert .markdown-alert-title svg.icon").count() == 5
    assert "[!" not in page.inner_text(".md")
    # 検証（種類ごとに枠と面の色が違い、枠は細い）
    assert len(set(borders)) == 5
    assert len(set(fills)) == 5
    assert cast("object", page.eval_on_selector(".md .markdown-alert", "e => getComputedStyle(e).borderTopWidth")) == "1px"
    # 検証（マーカーの無い引用は囲みにならず、引用のまま残る）
    assert plain.count() == 1
    assert cast("object", plain.evaluate("e => e.closest('.markdown-alert') === null"))


def test_narrow(open_story: OpenStory) -> None:
    """画面の幅 320px。表は mdmark の表のまま表の中だけで横にスクロールし、本文の区画もページも横にスクロールしない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_timeout(SETTLE_MS)
    table = as_dict(cast("object", page.evaluate(_TABLE_JS)))
    # 検証
    assert page.locator(".mdmark .mdmark-table").count() == 1
    assert table["scrolls"] is True
    assert table["mdScrolls"] is False
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def _line_rights(page: Page, selector: str) -> list[float]:
    """要素を折り返した行ごとの、右端の位置を返却する。"""
    return cast("list[float]", cast("object", page.locator(selector).evaluate("e => [...e.getClientRects()].map((r) => r.right)")))


def test_long_unbroken_text(open_story: OpenStory) -> None:
    """画面の幅 320px。切れ目の無い長い URL とインラインコードを本文の幅で折り返し、本文の区画もページも横にスクロールしない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "long-unbroken-text")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_timeout(SETTLE_MS)
    # 検証（URL とインラインコードを 2 行以上に折り返し、画面の幅に収める）
    link, code = _line_rights(page, ".md a"), _line_rights(page, ".md code")
    assert (len(link) > 1, len(code) > 1) == (True, True)
    assert max(*link, *code) <= NARROW_SIZE["width"]
    # 検証
    assert cast("object", page.locator(".md").evaluate("e => e.scrollWidth <= e.clientWidth")) is True
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")) is True


def test_in_thread_post(open_story: OpenStory) -> None:
    """スレッドの書き込みの本文。コードブロックは mdmark のバー・行の部品・色分けのまま描き、Alert の見出しのアイコンを適用し、表は mdmark の表の機能をオフにした共通のスタイルのまま描き、セクションの開閉は適用しない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "in-thread-post")
    # 検証（コードブロックは mdmark のバーのまま。画面の札とボタンは無い）
    assert page.locator(".md .mdmark-code .mdmark-code-lang").count() == 1
    assert page.locator(".md .mdmark-code button.mdmark-code-copy").count() == 2
    assert page.locator(".md .md-code, .md button.code-copy").count() == 0
    # 検証（Alert の見出しのアイコンは適用する）
    assert page.locator(".md .markdown-alert .markdown-alert-title svg.icon").count() == 5
    # 検証（表は mdmark の表の部品にせず、ピン止め・並べ替えを持たない。画面の CSS の見せ方も無い）
    assert page.locator(".md table").count() >= 1
    assert page.locator(".md .mdmark-table").count() == 0
    assert page.locator(".md button.mdmark-pin").count() == 0
    assert cast("object", page.evaluate(_OVERRIDES_JS)) == 0
    # 検証（セクションの開閉は配置しない）
    assert page.locator(".md button.md-fold").count() == 0
    assert page.locator(".md .md-section-body").count() == 0


def test_embedded_html(open_story: OpenStory) -> None:
    """本文の `<!-- html -->` の範囲の中の見出しには開閉を適用せず、書き込んだ HTML と mdmark の部品の見た目のまま描く。範囲の前後の見出しには開閉を適用する（正常系）。"""
    # 準備・実行
    page = _open(open_story, "embedded-html")
    page.wait_for_selector(".md .mdmark-html figure", timeout=STORY_TIMEOUT_MS)
    folds = as_list(cast("object", page.evaluate(
        "() => [...document.querySelectorAll('.md button.md-fold')].map((e) => e.closest('.mdmark-html') !== null)"
    )))
    # 検証（範囲の中には、表・見出し・チャート・スライダーがある）
    assert page.locator(".md .mdmark-html table").count() >= 1
    assert page.locator(".md .mdmark-html :is(h1, h2, h3, h4)").count() >= 1
    assert page.locator(".md .mdmark-html figure.mdmark-diagram").count() >= 1
    assert page.locator(".md .mdmark-html input[type=range]").count() == 1
    # 検証（開閉は範囲の外部の見出しにだけ配置し、画面の CSS の表の見せ方はどこにも無い）
    assert folds != []
    assert all(inside is False for inside in folds)
    assert cast("object", page.evaluate(_OVERRIDES_JS)) == 0


def test_table_in_diff(open_story: OpenStory) -> None:
    """本文の差分の中の表。追加した行・削除した行の面の色と削除した行の取り消し線が、ピン止めのボタンで留めた列のセルにも付き、開閉を配置しない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "table-in-diff")
    cells = as_dict(cast("object", page.evaluate(
        """() => {
            const style = (selector) => {
                const cell = document.querySelector(selector);
                return [getComputedStyle(cell).backgroundColor, getComputedStyle(cell).textDecorationLine];
            };
            return {
                plain: style('.mdmark tbody tr:not(.df-row) td.is-pinned-col'),
                added: style('.mdmark tr.df-add td.is-pinned-col'),
                removed: style('.mdmark tr.df-del td.is-pinned-col'),
            };
        }"""
    )))
    # 検証（ピン止めした列のセルにも、追加した行・削除した行の面の色が付き、削除した行は取り消し線を持つ）
    assert as_list(cells["added"])[0] != as_list(cells["plain"])[0]
    assert as_list(cells["removed"])[0] != as_list(cells["plain"])[0]
    assert as_list(cells["added"])[0] != as_list(cells["removed"])[0]
    assert as_list(cells["removed"])[1] == "line-through"
    assert as_list(cells["plain"])[1] == "none"
    # 検証（開閉を配置しない）
    assert page.locator(".md button.md-fold").count() == 0


def test_diff_rendered(open_story: OpenStory) -> None:
    """差分の表示で「描いた結果」。書き換えた段落と追加した箇条書きの項目は追加、削除した段落は削除の差分のブロックで出し、変わった単語は出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "diff-rendered")
    page.wait_for_selector(".md .mdmark-diff-block", timeout=STORY_TIMEOUT_MS)
    # 検証（追加と削除のブロックがあり、削除した段落は変更前の位置に出る）
    added = page.locator('.md .mdmark-diff-block[data-kind="add"]')
    removed = page.locator('.md .mdmark-diff-block[data-kind="del"]')
    assert added.count() >= 2
    assert removed.count() >= 1
    assert "保持する回数を超えたものから削除する" in removed.first.inner_text()
    assert page.locator(".md .mdmark-diff-word").count() == 0
    # 検証（記号は本文の区画の中に見える）
    sign = page.locator(".md .mdmark-diff-block-sign").first.bounding_box()
    body = page.locator(".md").first.bounding_box()
    assert sign is not None
    assert body is not None
    assert sign["x"] >= body["x"] - TOLERANCE_PX


def test_diff_source(open_story: OpenStory) -> None:
    """差分の表示で「原文の差分」。mdmark の「変更表示」のボタンとリビジョンの欄を配置せず（`diffControls: false`）、選んだ時点と今の行の差分を出し、書き換えた行の変わった単語を濃い色にする（正常系）。"""
    # 準備・実行
    page = _open(open_story, "diff-source")
    page.wait_for_selector(".mdmark-diff-line", timeout=STORY_TIMEOUT_MS)
    # 検証（削除した行と追加した行）
    assert page.locator('.mdmark-diff-line[data-kind="del"]').count() >= 1
    assert page.locator('.mdmark-diff-line[data-kind="add"]').count() >= 1
    assert page.locator(".mdmark-diff-word").count() >= 1
    # 検証（前と後のリビジョンの欄を配置しない）
    assert page.locator(".mdmark-diff-picker").count() == 0


def test_diff_unchanged(open_story: OpenStory) -> None:
    """差分の表示で、選んだ時点から変わっていない本文。色を付けずに今の本文だけを出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "diff-unchanged")
    # 検証
    assert page.locator(".md .mdmark-diff-block").count() == 0
    assert page.locator(".mdmark-diff-line").count() == 0
    assert "まとめて配置する" in page.inner_text(".md")


# 部品設計の状態
STATES = (
    "mdmark-table",
    "pinned-columns",
    "opaque-background",
    "sections",
    "folded",
    "fold-off",
    "code-block",
    "code-copied",
    "code-markdown-raw",
    "code-indent-guides",
    "section-spacing",
    "external-link",
    "callouts",
    "narrow",
    "in-thread-post",
    "embedded-html",
    "table-in-diff",
    "diff-rendered",
    "diff-source",
    "diff-unchanged",
    "wide-table-in-narrow-pane",
    "audio-embed",
    "audio-embed-narrow",
    "side-toc",
    "media-blocked",
    "media-blocked-narrow",
    "section-closed-by-default",
    "section-closed-fold-off",
    "state-restored",
    "media-max-height",
    "media-max-height-by-page",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = _open(open_story, state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


# 音声の再生バーの高さと、上下を切る祖先の有無を読み込む
AUDIO_JS = """() => {
  const audio = document.querySelector('.md audio');
  const box = audio.getBoundingClientRect();
  let clipped = false;
  for (let e = audio.parentElement; e && e !== document.body; e = e.parentElement) {
    const r = e.getBoundingClientRect();
    if (getComputedStyle(e).overflowY !== 'visible' && (r.top > box.top + 0.5 || r.bottom < box.bottom - 0.5)) clipped = true;
  }
  return { height: box.height, clipped, controls: audio.controls };
}"""


def test_audio_embed(open_story: OpenStory) -> None:
    """本文に埋め込んだ音声。再生バーを、祖先の高さ・overflow で上下を切らずに全体を表示する（正常系）。"""
    # 準備・実行
    page = _open(open_story, "audio-embed")
    page.wait_for_selector(".md audio", timeout=STORY_TIMEOUT_MS)
    measured = as_dict(cast("object", page.evaluate(AUDIO_JS)))
    # 検証
    assert measured["controls"] is True
    assert as_float(measured["height"]) > 0
    assert measured["clipped"] is False


def test_audio_embed_narrow(open_story: OpenStory) -> None:
    """幅 390px で埋め込んだ音声。再生バーを本文の幅に収め、上下を切らず、本文の区画を横にスクロールさせない（正常系）。"""
    # 準備
    page = _open(open_story, "audio-embed-narrow")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_selector(".md audio", timeout=STORY_TIMEOUT_MS)
    # 実行
    measured = as_dict(cast("object", page.evaluate(AUDIO_JS)))
    audio_right = as_float(cast("object", page.locator(".md audio").evaluate("e => e.getBoundingClientRect().right")))
    body_right = as_float(cast("object", page.locator(".md").evaluate("e => e.getBoundingClientRect().right")))
    # 検証
    assert measured["clipped"] is False
    assert audio_right <= body_right + 0.5
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


# 埋め込みの警告の要素
EMBED_WARNING = ".md .embed-warning"


def test_embed_missing(open_story: OpenStory) -> None:
    """ファイルの配置先に無い動画。動画の後ろに「ファイルが見つかりません。」と本文のパスの警告を出し、ほかの段落は描く（正常系）。"""
    # 準備・実行
    page = _open(open_story, "embed-missing")
    page.wait_for_selector(EMBED_WARNING, timeout=STORY_TIMEOUT_MS)
    warning = page.locator(EMBED_WARNING)
    # 検証
    assert warning.count() == 1
    assert warning.get_attribute("role") == "alert"
    assert warning.text_content() == "ファイルが見つかりません。本文のパス: ../files/missing.mp4"
    assert page.get_by_text("録画の後ろの段落。").is_visible()


def test_embed_unsupported(open_story: OpenStory) -> None:
    """ファイルはあるが再生・表示できない動画と画像。それぞれの後ろに、表示できない形式であることと本文のパスの警告を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "embed-unsupported")
    page.wait_for_function(f"() => document.querySelectorAll('{EMBED_WARNING}').length === 2", timeout=STORY_TIMEOUT_MS)
    texts = page.locator(EMBED_WARNING).all_text_contents()
    # 検証
    assert texts == [
        "このファイルはブラウザで再生・表示できない形式です。本文のパス: ../files/broken.mp4",
        "このファイルはブラウザで再生・表示できない形式です。本文のパス: ../files/broken.png",
    ]


def test_embed_missing_long_path(open_story: OpenStory) -> None:
    """幅 390px で長いパス。警告の中でパスを折り返し、本文の区画を横にスクロールさせない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "embed-missing-long-path")
    page.wait_for_selector(EMBED_WARNING, timeout=STORY_TIMEOUT_MS)
    # 検証
    assert cast("object", page.locator(EMBED_WARNING).evaluate("e => e.scrollWidth <= e.clientWidth")) is True
    assert cast("object", page.locator(".md").evaluate("e => e.scrollWidth <= e.clientWidth")) is True


def test_embed_missing_many(open_story: OpenStory) -> None:
    """読み込めないファイルが 8 件。ファイルごとに警告を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "embed-missing-many")
    page.wait_for_function(f"() => document.querySelectorAll('{EMBED_WARNING}').length === 8", timeout=STORY_TIMEOUT_MS)
    # 検証
    assert page.locator(EMBED_WARNING).count() == 8


def test_side_toc(open_story: OpenStory) -> None:
    """右側の目次をオンにした本文。mdmark の目次のボタンを押すと h1〜h3 の見出しを並べた目次を開き、項目を押すとその見出しへ移る（正常系）。"""
    # 準備
    page = _open(open_story, "side-toc")
    toc = page.locator("aside.mdmark-side-toc")
    expect(toc).to_have_count(1)
    # 実行
    toc.get_by_role("button", name="目次を表示").click()
    nav = page.get_by_role("navigation", name="右側の目次")
    # 検証
    expect(nav.locator("a[data-heading-id]")).to_have_text(["目的", "保存先", "決め方"])
    # 実行
    nav.get_by_role("link", name="決め方").click()
    # 検証
    expect(page.get_by_role("heading", name="決め方")).to_be_in_viewport()


def test_side_toc_when_off(open_story: OpenStory) -> None:
    """右側の目次を指定しない本文には目次を出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "sections")
    # 検証
    expect(page.locator("aside.mdmark-side-toc")).to_have_count(0)


# 録音中のマーカー
BLOCKED_MARK = '.md button[aria-label="録音中のため再生できません"]'

# 録音中のバー（マーカーと再生位置のスライダー）ごとに、マーカーの大きさ・スライダーの有無・動画・音声が再生バーを出しているか・動画の下端に重なるか・本文の幅に収まるかを返却する
_BARS_JS = """() => [...document.querySelectorAll('.md button[aria-label="録音中のため再生できません"]')].map((mark) => {
  const bar = mark.parentElement;
  const media = bar.parentElement.querySelector('video, audio');
  const m = mark.getBoundingClientRect();
  const b = bar.getBoundingClientRect();
  const v = media.getBoundingClientRect();
  const body = document.querySelector('.md').getBoundingClientRect();
  return {
    width: m.width,
    height: m.height,
    seek: bar.querySelector('input[type="range"][aria-label="再生位置"]') !== null,
    controls: media.hasAttribute('controls') && getComputedStyle(media).visibility !== 'hidden',
    bottom: media.tagName !== 'VIDEO' || Math.abs(b.bottom - v.bottom) < 1,
    inside: b.right <= body.right + 0.5,
  };
})"""


def test_media_blocked(open_story: OpenStory) -> None:
    """録音中の動画と音声。動画の再生バーを削除し、音声の再生バーを見えなくして、動画の下端と音声の位置にマーカーと再生位置のスライダーのバーを配置し、表のセルの再生のボタンで開いたダイアログの動画にも配置する（正常系）。"""
    # 準備・実行（ストーリーの play がマーカーを押す）
    page = _open(open_story, "media-blocked")
    page.wait_for_selector(BLOCKED_MARK, timeout=STORY_TIMEOUT_MS)
    bars = as_dicts(cast("object", page.evaluate(_BARS_JS)))
    # 検証
    assert len(bars) == 2
    for bar in bars:
        assert bar["controls"] is False
        assert bar["seek"] is True
        assert bar["bottom"] is True
        assert as_float(bar["width"]) >= 24
        assert as_float(bar["height"]) >= 24
    assert cast("object", page.evaluate("[...document.querySelectorAll('.md video, .md audio')].every((m) => m.paused)")) is True
    # 実行（表のセルの再生のボタンでダイアログを開く）
    page.locator(".md button.mdmark-media-open").click()
    # 検証（ダイアログの動画も再生バーを削除し、同じバーを持つ）
    dialog = page.locator("dialog.mdmark-media-modal[open]")
    expect(dialog).to_be_visible()
    expect(dialog.locator('button[aria-label="録音中のため再生できません"]')).to_be_visible()
    assert cast("object", dialog.locator("video, audio").first.evaluate("(m) => !m.hasAttribute('controls') && m.paused")) is True


def test_media_blocked_narrow(open_story: OpenStory) -> None:
    """幅 390px で録音中の動画と音声。マーカーとスライダーのバーを本文の幅に収め、本文の区画を横にスクロールさせない（正常系）。"""
    # 準備
    page = _open(open_story, "media-blocked-narrow")
    page.set_viewport_size({"width": 390, "height": 844})
    page.wait_for_selector(BLOCKED_MARK, timeout=STORY_TIMEOUT_MS)
    # 実行
    bars = as_dicts(cast("object", page.evaluate(_BARS_JS)))
    # 検証
    assert len(bars) == 2
    assert all(bar["inside"] and bar["seek"] for bar in bars)
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def test_includes(open_story: OpenStory) -> None:
    """取り込みのマーカーの場所に取り込み先の本文を描き、取り込んだ Markdown の中のマーカーも描いて、記載の警告を出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "includes")
    # 検証
    expect(page.get_by_text("ほかの資料の見出し「決め方」の中身です。")).to_be_visible(timeout=STORY_TIMEOUT_MS)
    expect(page.get_by_text("部品の Markdown の本文です。")).to_be_visible()
    expect(page.get_by_text("あなたは話し合いの記録係です。")).to_have_count(1)
    expect(page.get_by_text("決めたことを短く書き留めます。")).to_have_count(2)
    expect(page.get_by_text("取り込まない段落です。")).to_have_count(0)
    expect(page.get_by_text("記載の警告")).to_have_count(0)


def test_include_unavailable(open_story: OpenStory) -> None:
    """取得できない取り込み先とワークスペースの外部を指す取り込み先の場所に記載の警告を出し、ほかの段落は描く（異常系）。"""
    # 準備・実行
    page = _open(open_story, "include-unavailable")
    # 検証
    expect(page.get_by_text("記載の警告")).to_have_count(2, timeout=STORY_TIMEOUT_MS)
    expect(page.get_by_text("前の段落。")).to_be_visible()
    expect(page.get_by_text("後ろの段落。")).to_be_visible()


def test_file_tree(open_story: OpenStory) -> None:
    """ファイルツリーは mdmark のファイルツリーのまま描いて箇条書きの黒丸を付けず、mermaid の図は SVG で描く（正常系）。"""
    # 準備・実行
    page = _open(open_story, "file-tree")
    # 検証
    expect(page.locator(".md .mermaid svg")).to_have_count(1, timeout=STORY_TIMEOUT_MS)
    expect(page.locator(".md .mdmark-tree")).to_have_count(1)
    expect(page.get_by_text("この図は表示できませんでした")).to_have_count(0)
    expect(page.locator(".md .mdmark-tree li").first).to_have_css("list-style-type", "none")


def test_diff_rendered_folded(open_story: OpenStory) -> None:
    """「描いた結果」の差分は全ての見出しに開閉の矢印を配置する。変更を含む「目的」は閉じる指定でも開き、変更の無い「保存先」は開き、閉じる指定の「決め方」は閉じて描く。畳んだ後も変更の色は残る（正常系）。"""
    # 準備
    page = _open(open_story, "diff-rendered-folded")
    folds = page.locator(".md button.md-fold")
    expect(folds).to_have_count(3)
    expect(folds.nth(0)).to_have_attribute("aria-expanded", "true")
    expect(folds.nth(1)).to_have_attribute("aria-expanded", "true")
    expect(folds.nth(2)).to_have_attribute("aria-expanded", "false")
    # 実行
    folds.nth(1).click()
    # 検証
    expect(folds.nth(1)).to_have_attribute("aria-expanded", "false")
    expect(page.locator(".md .mdmark-diff-block").first).to_be_visible()


# 要素の中心の位置で一番上にある要素が、その要素自身（か子孫）か
_HIT_SELF_JS = "(element) => { const r = element.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return hit !== null && element.contains(hit); }"


def test_side_toc_long_body(open_story: OpenStory) -> None:
    """長い本文を中ほどまでスクロールしても、右側の目次は本文の列の中にあり、入れ物の下端のボタンを塞がない（正常系）。"""
    # 準備
    page = _open(open_story, "side-toc-long-body")
    expect(page.locator(".md aside.mdmark-side-toc")).to_have_count(1)
    # 実行
    page.locator(".md aside.mdmark-side-toc").get_by_role("button", name="目次を表示").click()
    # 検証
    scroll = page.locator("[data-part='scroll']").bounding_box()
    toc = page.get_by_role("navigation", name="右側の目次").bounding_box()
    assert scroll is not None
    assert toc is not None
    assert toc["x"] + toc["width"] <= scroll["x"] + scroll["width"] + TOLERANCE_PX
    assert cast("object", page.locator("[data-part='bottom-button']").evaluate(_HIT_SELF_JS)) is True


def test_section_closed_by_default(open_story: OpenStory) -> None:
    """閉じる指定の見出しを上位 2 つの階層でも 3 階層目でも閉じて描き、3 階層目にも開閉の矢印を配置する。指定の無い見出しは開き、3 階層目には矢印を配置しない。コードブロックの中のマーカーは適用しない（正常系）。"""
    # 準備
    page = _open(open_story, "section-closed-by-default")
    folds = page.locator(".md button.md-fold")
    labels = cast("list[str]", folds.evaluate_all("(buttons) => buttons.map((b) => b.getAttribute('aria-label'))"))
    expanded = cast("list[str]", folds.evaluate_all("(buttons) => buttons.map((b) => b.getAttribute('aria-expanded'))"))
    # 検証
    assert labels == ["概要を開閉", "作成の記録を開閉", "台本を開閉", "補足を開閉"]
    assert expanded == ["true", "false", "true", "false"]
    expect(page.get_by_text("概要の段落です。")).to_be_visible()
    expect(page.get_by_text("作成の記録の段落です。")).to_be_hidden()
    # 実行
    page.locator("button.md-fold[aria-label=作成の記録を開閉]").click()
    # 検証（中の「補足」は閉じたまま）
    expect(page.get_by_text("台本の段落です。")).to_be_visible()
    expect(page.get_by_text("補足の段落です。")).to_be_hidden()
    expect(page.get_by_text("参考の段落です。")).to_be_visible()


def test_section_closed_fold_off(open_story: OpenStory) -> None:
    """セクションの折りたたみをオフにすると、閉じる指定の見出しにも開閉の矢印を配置せず、全て開く（正常系）。"""
    # 準備・実行
    page = _open(open_story, "section-closed-fold-off")
    # 検証
    expect(page.locator(".md button.md-fold")).to_have_count(0)
    expect(page.get_by_text("作成の記録の段落です。")).to_be_visible()
    expect(page.get_by_text("補足の段落です。")).to_be_visible()


def test_state_restored(open_story: OpenStory) -> None:
    """同じ `stateKey` で再描画すると、再描画の前に開いた見出しと `details`・並べ替えた表・選んだタブのまま描く（正常系）。"""
    # 準備・実行（ストーリーの play が、状態を変えて部品を再マウントする）
    page = _open(open_story, "state-restored")
    # 検証
    expect(page.locator("button.md-fold[aria-label=記録を開閉]")).to_have_attribute("aria-expanded", "true", timeout=STORY_TIMEOUT_MS)
    expect(page.locator(".md details.mdmark-collapsible")).to_have_js_property("open", value=True)
    expect(page.locator(".md .mdmark-table tbody tr > td:first-child")).to_have_text(["う", "い", "あ"])
    expect(page.locator('.md [role="tab"]').nth(1)).to_have_attribute("aria-selected", "true")


# 高さの上限を px で確認する画面の大きさ（1% が 10px になる高さ）
MEDIA_SIZE: ViewportSize = {"width": 1280, "height": 1000}

# 動画と画像を全て読み込み終えて、大きさを持ったか
MEDIA_READY_JS = """() => {
    const media = [...document.querySelectorAll('.md img, .md video')];
    return media.length === 2 && media.every((e) => (e.naturalHeight ?? e.videoHeight) > 0 && e.getBoundingClientRect().height > 0);
}"""

# 要素の表示の高さと、縦横比（幅 ÷ 高さ）を返却する
MEDIA_SIZE_JS = "(e) => { const r = e.getBoundingClientRect(); return { height: r.height, ratio: r.width / r.height }; }"


def test_media_max_height(page: Page, open_story: OpenStory) -> None:
    """設定が無い場合、縦長の画像と動画の高さを画面の高さの 40% に収め、縦横の比を保つ（正常系）。"""
    # 準備
    page.set_viewport_size(MEDIA_SIZE)
    # 実行
    _open(open_story, "media-max-height")
    page.wait_for_function(MEDIA_READY_JS, timeout=STORY_TIMEOUT_MS)
    image = cast("dict[str, float]", page.locator(".md img").evaluate(MEDIA_SIZE_JS))
    video = cast("dict[str, float]", page.locator(".md video").evaluate(MEDIA_SIZE_JS))
    # 検証
    assert image["height"] == pytest.approx(400, abs=TOLERANCE_PX)
    assert video["height"] == pytest.approx(400, abs=TOLERANCE_PX)
    assert image["ratio"] == pytest.approx(0.375, rel=0.02)
    assert video["ratio"] == pytest.approx(0.375, rel=0.02)


def test_media_max_height_by_page(page: Page, open_story: OpenStory) -> None:
    """`page` マーカーの上限を指定の無い画像に、画像ごとの指定をその画像に適用する（正常系）。"""
    # 準備
    page.set_viewport_size(MEDIA_SIZE)
    # 実行
    _open(open_story, "media-max-height-by-page")
    page.wait_for_function(MEDIA_READY_JS, timeout=STORY_TIMEOUT_MS)
    by_page = cast("dict[str, float]", page.locator(".md img").nth(0).evaluate(MEDIA_SIZE_JS))
    by_image = cast("dict[str, float]", page.locator(".md img").nth(1).evaluate(MEDIA_SIZE_JS))
    # 検証
    assert by_page["height"] == pytest.approx(200, abs=TOLERANCE_PX)
    assert by_image["height"] == pytest.approx(100, abs=TOLERANCE_PX)


def test_library_loading(open_story: OpenStory, page_errors: list[str]) -> None:
    """mdmark を待つ間は、本文の位置に読み込み中の表示を出し、原文と読み込めない旨を出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-markdownbody--library-loading")
    # 検証
    expect(page.get_by_role("status")).to_have_text("本文を読み込んでいます")
    expect(page.locator("#storybook-root")).not_to_contain_text("本文の段落です。")
    expect(page.locator("#storybook-root")).not_to_contain_text("mdmark を読み込めない")
    assert page_errors == []


def test_fold_tooltip(open_story: OpenStory) -> None:
    """見出しの開閉の矢印のツールチップは、読み上げの名前と同じ「{見出し}を開閉」（正常系）。"""
    # 準備・実行
    page = open_story("shared-markdownbody--sections")
    # 検証
    expect(page.get_by_role("button", name="料金を開閉")).to_have_attribute("data-tooltip", "料金を開閉")
