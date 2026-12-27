"""部品設計『スレッドの行.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from playwright.sync_api import ViewportSize, expect

from json_values import as_dict, as_dicts, as_float, as_list, as_str

from .color_helpers import MIN_CONTRAST, contrast, resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 要約を出す行数の上限（超えたら末尾を省く）
TITLE_MAX_LINES = 2

# 行と、行の 1 行目のタイトル・2 行目・タグの札
ROW = "#storybook-root li"
STATE = "#storybook-root li [data-state]"
TITLE = "#storybook-root li [data-part=title]"
LINE2 = "#storybook-root li [data-part=line2]"
TAGS = "#storybook-root li [data-part=tags] button"

# 2 行目の先頭に出す未読の札と、行を開くボタン
UNREAD = f"{LINE2} [data-part=unread]"
OPEN_BUTTON = "#storybook-root li > button"

# 要素の中の文字（テキストノード）が並ぶ行の数（折り返していなければ 1）
TEXT_LINES_JS = "(e) => { const walker = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); const tops = new Set(); for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) { if (node.textContent.trim() === '') continue; const range = document.createRange(); range.selectNodeContents(node); for (const rect of range.getClientRects()) if (rect.width > 0) tops.add(Math.round(rect.top)); } return tops.size; }"

# 塗りが無いときの背景色
TRANSPARENT = "rgba(0, 0, 0, 0)"

# 一覧のストーリーの行の数（部品設計の List・Many）
LIST_ROWS = 5
MANY_ROWS = 100

# ページ全体が横にスクロールしない
NO_PAGE_SCROLL_JS = "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth"

# 行の角丸・背景色・上の線の幅・下の線の種類と幅を読み込む
ROW_STYLE_SCRIPT = "rows => rows.map((e) => { const s = getComputedStyle(e); return { radius: s.borderTopLeftRadius, background: s.backgroundColor, top: s.borderTopWidth, bottom: s.borderBottomStyle, bottomWidth: s.borderBottomWidth }; })"

# 要素の背景色と、枠の線の種類を読み込む
BACKGROUND_SCRIPT = "e => getComputedStyle(e).backgroundColor"
BORDER_STYLE_SCRIPT = "e => getComputedStyle(e).borderTopStyle"


def test_replied(open_story: OpenStory) -> None:
    """オープンで AI が返信した。1 行目に状態の札と要約、2 行目に向けた項目の ID・最後の作成者・日時、行の下にタグを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--replied")
    # 検証
    assert page.inner_text(STATE) == "オープン"
    assert page.inner_text(TITLE) == "D-12 の失敗時の扱いの相談。案 B（写しから戻す）で決まった"
    assert page.inner_text(f"{LINE2} [data-part=target]") == "D-12"
    assert page.inner_text(f"{LINE2} [data-part=author]") == "AI"
    assert page.get_attribute(f"{LINE2} time", "datetime") == "2026-10-12T01:24:00+00:00"
    assert page.inner_text(TAGS) == "画面"
    assert page.get_attribute(TAGS, "aria-label") == "タグ「画面」で絞る"
    assert page.get_attribute(TAGS, "aria-pressed") == "false"
    assert page.locator(f"{LINE2} [data-part=pending]").count() == 0


def test_pending_reply(open_story: OpenStory) -> None:
    """レビュー中の返信を持つ。2 行目の末尾に破線の枠線・鉛筆のマーカー・「レビュー中」のマーカーを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--pending-reply")
    # 検証
    assert page.inner_text(f"{LINE2} [data-part=pending]") == "レビュー中"
    assert page.locator(f"{LINE2} [data-part=pending] svg").count() == 1
    assert cast("object", page.eval_on_selector(f"{LINE2} [data-part=pending]", "e => getComputedStyle(e).borderTopStyle")) == "dashed"


def test_asking(open_story: OpenStory) -> None:
    """AI が起動したスレッド（利用者の返事待ち）。最後の作成者は「AI」（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--asking")
    # 検証
    assert page.inner_text(STATE) == "オープン"
    assert page.inner_text(f"{LINE2} [data-part=author]") == "AI"
    assert page.inner_text(f"{LINE2} [data-part=target]") == "D-16"


def test_no_summary(open_story: OpenStory) -> None:
    """要約がまだ無く、最後の作成者が利用者。タイトルは最初の書き込みの 1 行目を太さを落として出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--no-summary")
    # 検証
    assert page.inner_text(TITLE).startswith("A-1 の背景の節が長いので")
    assert cast("object", page.eval_on_selector(TITLE, "e => getComputedStyle(e).fontWeight")) == "400"
    assert page.inner_text(f"{LINE2} [data-part=author]") == "あなた"


def test_pending_new_to_item(open_story: OpenStory) -> None:
    """まだ送信していない、項目へ向けた新規のスレッド。状態の札の代わりに鉛筆のマーカーと「レビュー中」の札、行の下の区切りの線を破線にする。タグは出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--pending-new-to-item")
    # 検証
    assert page.inner_text(STATE) == "レビュー中"
    assert page.locator(f"{STATE} svg").count() == 1
    assert page.inner_text(TITLE) == "写しは git のコミットで取るほうが戻しやすいと思う"
    assert page.inner_text(f"{LINE2} [data-part=author]") == "あなた"
    assert page.inner_text(f"{LINE2} [data-part=target]") == "D-5"
    assert page.get_attribute(ROW, "data-pending") == "C-41"
    assert page.locator(TAGS).count() == 0
    assert cast("object", page.eval_on_selector(ROW, "e => getComputedStyle(e).borderBottomStyle")) == "dashed"


def test_pending_new_free(open_story: OpenStory) -> None:
    """まだ送信していない、項目を指さない新規のスレッド。2 行目に ID を出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--pending-new-free")
    # 検証
    assert page.inner_text(STATE) == "レビュー中"
    assert page.locator(f"{LINE2} [data-part=target]").count() == 0
    assert page.inner_text(f"{LINE2} [data-part=author]") == "あなた"


def test_closed(open_story: OpenStory) -> None:
    """クローズ。状態の札をチェックのマーカーと「クローズ」にし、薄い文字で出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--closed")
    # 検証
    assert page.inner_text(STATE) == "クローズ"
    assert page.get_attribute(STATE, "data-state") == "closed"
    assert page.locator(f"{STATE} svg").count() == 1


def test_long(open_story: OpenStory) -> None:
    """長い要約・タグが 2 つ・項目を指さない。要約は 2 行で末尾を省き、2 行目に ID を出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--long")
    # 検証
    assert page.locator(TAGS).count() == 2
    assert page.locator(f"{LINE2} [data-part=target]").count() == 0
    sizes = cast("object", page.eval_on_selector(
        TITLE,
        "e => ({ clamp: getComputedStyle(e).webkitLineClamp, overflow: getComputedStyle(e).overflow })",
    ))
    assert sizes == {"clamp": str(TITLE_MAX_LINES), "overflow": "hidden"}


def test_tagged(open_story: OpenStory) -> None:
    """タグ「画面」で絞っている。そのタグの札を押した状態として読み上げる（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--tagged")
    # 検証
    pressed = page.locator("#storybook-root li [data-part=tags] button[aria-pressed='true']")
    assert pressed.count() == 1
    assert pressed.inner_text() == "画面"
    assert page.locator("#storybook-root li [data-part=tags] button[aria-pressed='false']").inner_text() == "調査"


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。2 行目の値は折り返さず、タグは行の下で折り返す（正常系）。"""
    # 準備
    page = open_story("comments-threadrow--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    line2 = page.locator(LINE2).bounding_box()
    row = page.locator(ROW).bounding_box()
    tag = page.locator(TAGS).first.bounding_box()
    assert line2 is not None
    assert row is not None
    assert tag is not None
    assert row["width"] <= 390
    assert tag["y"] >= line2["y"] + line2["height"] - 1
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_unread(open_story: OpenStory) -> None:
    """オープンで AI の返信が利用者の未読。2 行目の先頭に塗りつぶしの札「未読」を出し、向けた項目の ID・最後の作成者・日時をその右に並べる（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--unread")
    # 検証
    assert page.inner_text(STATE) == "オープン"
    assert page.inner_text(UNREAD) == "未読"
    # 札は塗りつぶしで、点のマーカーを持つ（色だけに頼らない）
    assert cast("object", page.eval_on_selector(UNREAD, BACKGROUND_SCRIPT)) != TRANSPARENT
    assert page.locator(f"{UNREAD} [data-part=dot]").count() == 1
    # 2 行目の並びは 未読の札 → 向けた項目の ID → 最後の作成者 → 日時
    assert cast("object", page.evaluate(
        "(selector) => [...document.querySelector(selector).children].map((e) => e.dataset.part ?? e.tagName.toLowerCase())",
        LINE2,
    )) == ["unread", "target", "author", "time"]
    assert page.inner_text(f"{LINE2} [data-part=target]") == "D-16"
    assert page.inner_text(f"{LINE2} [data-part=author]") == "AI"
    # 行を開くボタンの読み上げの名前は、状態の次に「未読」を読み込む
    label = page.get_attribute(OPEN_BUTTON, "aria-label") or ""
    assert label.split("、")[:2] == ["オープン", "未読"]
    assert page.get_attribute(ROW, "data-unread") == ""


def test_unread_pending_reply(open_story: OpenStory) -> None:
    """未読で、レビュー中の返信も持つ。先頭に「未読」、末尾に破線の枠線の「レビュー中」を出し、形状で見分ける（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--unread-pending-reply")
    # 検証
    assert page.inner_text(UNREAD) == "未読"
    assert page.inner_text(f"{LINE2} [data-part=pending]") == "レビュー中"
    # 未読の札は枠を持たない（塗りつぶしの形状）
    assert cast("object", page.eval_on_selector(UNREAD, "e => getComputedStyle(e).borderTopWidth")) == "0px"
    assert cast("object", page.eval_on_selector(f"{LINE2} [data-part=pending]", BORDER_STYLE_SCRIPT)) == "dashed"
    # 未読の札が先頭、レビュー中のマーカーが末尾
    order = as_list(cast("object", page.evaluate(
        "(selector) => [...document.querySelector(selector).children].map((e) => e.dataset.part ?? e.tagName.toLowerCase())",
        LINE2,
    )))
    assert order[0] == "unread"
    assert order[-1] == "pending"
    label = page.get_attribute(OPEN_BUTTON, "aria-label") or ""
    assert "未読" in label
    assert label.endswith("レビュー中の返信あり")


def test_unread_closed(open_story: OpenStory) -> None:
    """AI が返信してからクローズにし、返信が利用者の未読。状態の札「クローズ」のまま、先頭に「未読」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--unread-closed")
    # 検証
    assert page.inner_text(STATE) == "クローズ"
    assert page.get_attribute(STATE, "data-state") == "closed"
    assert page.inner_text(UNREAD) == "未読"
    label = page.get_attribute(OPEN_BUTTON, "aria-label") or ""
    assert label.split("、")[:2] == ["クローズ", "未読"]


def test_no_unread_when_seen(open_story: OpenStory) -> None:
    """利用者の既読のスレッドの行には、未読の札を出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--replied")
    # 検証
    assert page.locator(UNREAD).count() == 0
    assert page.get_attribute(ROW, "data-unread") is None


def test_unread_fill(open_story: OpenStory) -> None:
    """未読の札はマーカーの色で塗りつぶし、行の面とのコントラスト比が 3:1 以上（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--unread")
    badge = as_str(cast("object", page.locator(UNREAD).evaluate("e => getComputedStyle(e).backgroundColor")))
    row = as_str(cast("object", page.locator(f"{LINE2}").evaluate(
        "e => { let node = e; while (node && getComputedStyle(node).backgroundColor === 'rgba(0, 0, 0, 0)') node = node.parentElement; return node ? getComputedStyle(node).backgroundColor : 'rgb(255, 255, 255)'; }"
    )))
    # 検証
    assert badge == resolve_color(page, "--mantine-color-mark")
    assert contrast(badge, row) >= MIN_CONTRAST


def test_long_values_narrow(open_story: OpenStory) -> None:
    """幅 390px で値を最大の長さにした行。札と作成者は折り返さず、要約は 2 行まで、2 行目は 1 行に収める（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--long-values-narrow")
    line2 = page.locator(LINE2)
    # 検証（札と作成者は 1 行の高さ）
    for selector in (STATE, UNREAD, f"{LINE2} [data-part=author]"):
        element = page.locator(selector).first
        assert cast("object", element.evaluate(TEXT_LINES_JS)) == 1, selector
    # 検証（要約は 2 行まで、2 行目は 1 行で行の幅を超えない）
    title_lines = as_float(cast("object", page.locator(TITLE).evaluate("(e) => e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)")))
    assert title_lines <= TITLE_MAX_LINES + 0.5
    assert cast("object", line2.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1"))
    assert page.locator(f"{LINE2} time").is_visible()


def test_title_id_markers(open_story: OpenStory, page_errors: list[str]) -> None:
    """要約の中の記録にある D-1・TH-1 をマーカーにし、D-99 は文字のまま、行を開くボタンの中にリンクを増やさない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--title-id-markers")
    root = page.locator("#storybook-root")
    # 検証
    assert page_errors == []
    expect(root.locator("[data-record-id='D-1']").first).to_be_visible()
    expect(root.locator("[data-record-id='TH-1']")).to_have_count(1)
    expect(root.locator("[data-record-id='D-99']")).to_have_count(0)
    expect(root.locator("button a")).to_have_count(0)


def test_title_id_marker_hover(open_story: OpenStory) -> None:
    """要約の D-1 のマーカーに乗せても、行を開くボタンにフォーカスしても、ツールチップを出さない。ボタンの読み上げの説明は残る（正常系）。"""
    # 準備
    page = open_story("comments-threadrow--title-id-markers")
    root = page.locator("#storybook-root")
    # 実行
    root.locator("[data-record-id='D-1']").first.hover()
    page.wait_for_timeout(300)
    hovered = page.locator(".term-tip").count()
    root.locator("button[aria-describedby]").first.focus()
    page.wait_for_timeout(300)
    # 検証
    assert hovered == 0
    expect(page.locator(".term-tip")).to_have_count(0)
    expect(root.locator("button[aria-describedby]").first).to_have_accessible_description(re.compile("保存先の決め方"))


# 最も狭めたパネルの幅（px）
PANE_WIDTH_PX = 320


def test_long_title_pending(open_story: OpenStory) -> None:
    """改行の無い長いタイトルと「レビュー中」の札を持つ行を最も狭めたパネルの幅で出す。タイトルは行の幅に収まるように省略し、札は折り返さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--long-title-pending")
    row = page.locator(ROW)
    # 検証
    box = row.bounding_box()
    assert box is not None
    assert box["width"] <= PANE_WIDTH_PX + 1
    assert cast("object", row.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1"))
    title_lines = as_float(cast("object", page.locator(TITLE).evaluate("(e) => e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)")))
    assert title_lines <= TITLE_MAX_LINES + 0.5
    pending = page.locator(LINE2).get_by_text("レビュー中")
    assert cast("object", pending.evaluate(TEXT_LINES_JS)) == 1
    assert cast("object", page.locator(LINE2).evaluate("(e) => e.scrollWidth <= e.clientWidth + 1"))
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def test_list(open_story: OpenStory) -> None:
    """状態の違う 5 件の行を、角丸のカードにせず背景を付けずに、行の下の区切りの線で分けて並べる。新規スレッドの線は破線（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--list")
    rows = page.locator(ROW)
    styles = as_dicts(cast("object", rows.evaluate_all(ROW_STYLE_SCRIPT)))
    # 検証
    expect(rows).to_have_count(LIST_ROWS)
    assert all(style["radius"] == "0px" and style["background"] == TRANSPARENT and style["top"] == "0px" and style["bottomWidth"] != "0px" for style in styles)
    assert [as_dict(style)["bottom"] for style in styles] == ["solid", "solid", "solid", "dashed", "solid"]
    assert cast("object", page.evaluate(NO_PAGE_SCROLL_JS))


def test_list_hover(open_story: OpenStory) -> None:
    """行に乗せると、行の全体に `--mantine-color-default-hover` の面を出す（正常系）。"""
    # 準備
    page = open_story("comments-threadrow--list")
    row = page.locator(ROW).first
    # 実行
    row.hover()
    # 検証
    assert cast("object", row.evaluate(BACKGROUND_SCRIPT)) == resolve_color(page, "--mantine-color-default-hover")


def test_many(open_story: OpenStory) -> None:
    """100 件の行を区切りの線で分けたまま並べ、横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("comments-threadrow--many")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    # 検証
    expect(page.locator(ROW)).to_have_count(MANY_ROWS)
    assert cast("object", page.evaluate(NO_PAGE_SCROLL_JS))


def test_to_workspace_rule(open_story: OpenStory) -> None:
    """ワークスペースルール（CLAUDE.md）へ向けたスレッド。2 行目の向けた先に「CLAUDE.md」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--to-workspace-rule")
    # 検証
    assert page.inner_text(f"{LINE2} [data-part=target]") == "CLAUDE.md"
    assert page.inner_text(TITLE) == "CLAUDE.md の資料の決まりに出典の書き方を足す相談"
    assert cast("object", page.evaluate(NO_PAGE_SCROLL_JS)) is True


def test_to_local_rule(open_story: OpenStory) -> None:
    """CLAUDE.local.md へ向けたスレッド。2 行目の向けた先に「CLAUDE.local.md」のみを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--to-local-rule")
    # 検証
    assert page.inner_text(f"{LINE2} [data-part=target]") == "CLAUDE.local.md"


def test_to_ancestor_claude_md(open_story: OpenStory) -> None:
    """上のフォルダの CLAUDE.md へ向けたスレッド。向けた先に「CLAUDE.md」と、直上のフォルダ名「video_creation」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--to-ancestor-claude-md")
    # 検証
    assert page.inner_text(f"{LINE2} [data-part=target]") == "CLAUDE.md video_creation"


def test_to_long_folder_claude_md(open_story: OpenStory) -> None:
    """直上のフォルダ名が長い。向けた先を 1 行で省略し、書き手と日時を残して、全文を `title` に持たせる（正常系）。"""
    # 準備
    page = open_story("comments-threadrow--to-long-folder-claude-md")
    target = page.locator(f"{LINE2} [data-part=target]")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    expect(target).to_have_attribute("title", re.compile(r"^CLAUDE\.md \S{246}$"))
    assert cast("object", target.evaluate("(element) => element.scrollWidth > element.clientWidth && element.getClientRects().length === 1")) is True
    expect(page.locator(f"{LINE2} [data-part=author]")).to_be_in_viewport(ratio=1)
    expect(page.locator(f"{LINE2} time")).to_be_in_viewport(ratio=1)
    assert cast("object", page.evaluate(NO_PAGE_SCROLL_JS)) is True


# 2 行目に出す保持中のマーカーとレビュー中のマーカー
KEEP = f"{LINE2} [data-part=keep]"
PENDING = f"{LINE2} [data-part=pending]"

# 2 行目に並ぶ要素の種類を、並びのまま返却する
LINE2_PARTS_JS = "(e) => [...e.children].map((child) => child.dataset.part ?? child.tagName.toLowerCase())"


def test_kept(open_story: OpenStory) -> None:
    """オープンで保持している。2 行目の日時の後ろに、塗ったアイコンと「保持中」を出し、読み上げの名前でも読む（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--kept")
    # 検証
    assert page.inner_text(STATE) == "オープン"
    assert page.inner_text(KEEP) == "保持中"
    fill = cast("object", page.locator(f"{KEEP} svg").evaluate("e => getComputedStyle(e).fill"))
    assert fill == resolve_color(page, "--mantine-color-mark")
    parts = as_list(cast("object", page.locator(LINE2).evaluate(LINE2_PARTS_JS)))
    assert parts[parts.index("time") + 1] == "keep"
    expect(page.locator(OPEN_BUTTON)).to_have_accessible_name(re.compile("保持中$"))


def test_kept_unread_pending_reply_narrow(open_story: OpenStory) -> None:
    """幅 390px で未読・保持中・レビュー中の返信ありを全て持つ行。マーカーの文字を折り返さず、「レビュー中」は次の行へ移り、行の外へはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadrow--kept-unread-pending-reply-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証（文字を折り返さない）
    lines = [cast("object", page.locator(selector).evaluate(TEXT_LINES_JS)) for selector in (UNREAD, KEEP, PENDING)]
    assert lines == [1, 1, 1]
    # 検証（レビュー中のマーカーだけが次の行へ移る）
    unread, keep, pending = (page.locator(selector).bounding_box() for selector in (UNREAD, KEEP, PENDING))
    assert unread is not None
    assert keep is not None
    assert pending is not None
    assert keep["y"] < unread["y"] + unread["height"]
    assert pending["y"] >= keep["y"] + keep["height"]
    # 検証（向けた項目の ID は全体を出し、行の外へはみ出さない）
    target = page.locator(f"{LINE2} [data-part=target]")
    assert target.inner_text() == "D-12345"
    assert cast("object", target.evaluate("(e) => e.scrollWidth <= e.clientWidth + 1"))
    assert cast("object", page.locator(LINE2).evaluate("(e) => e.scrollWidth <= e.clientWidth + 1"))
    assert cast("object", page.evaluate(NO_PAGE_SCROLL_JS))
