"""部品設計『スレッドの書き込み.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from integration.voice_button_helpers import (
    assert_buttons_blocked,
    assert_field_height,
    assert_voice_buttons,
    read_buttons,
    voice_buttons,
)
from integration.voice_wave_helpers import WAVE_SELECTOR, assert_wave_bars
from json_values import as_dict, as_dicts, as_float

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 狭い幅で書き込みが占める部品の幅の割合の下限
NARROW_POST_RATIO = 0.9

POST = "#storybook-root > article"

# 書き込みの線の太さと種類（左・上）と角丸を読み込む
LINES_JS = "e => { const s = getComputedStyle(e); return { left: s.borderLeftWidth !== '0px', leftStyle: s.borderLeftStyle, top: s.borderTopWidth, radius: s.borderTopLeftRadius }; }"

# 本文を mdmark で描き終えたか（本文を持たない記録の行は待たない。図の描画は待たない）
BODY_RENDERED_JS = "() => !document.querySelector('#storybook-root [data-part=body]') || document.querySelector('#storybook-root [data-part=body] .md') !== null"


@pytest.fixture
def open_story(open_story: OpenStory) -> OpenStory:
    """ストーリーを開き、本文を mdmark で描き終えるまで待つ関数を返却する。"""

    def _open(story_id: str) -> Page:
        """ストーリーを開いて、本文の描画の終了を待つ。"""
        page = open_story(story_id)
        page.wait_for_function(BODY_RENDERED_JS)
        return page

    return _open


def test_user_post(open_story: OpenStory) -> None:
    """利用者の書き込み。右寄せにし、左に線を引き、頭に「あなた」と日時を出し、カードの見た目を重ねない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--user-post")
    # 検証
    assert page.inner_text(f"{POST} [data-part=author]") == "あなた"
    assert page.get_attribute(f"{POST} time", "datetime") == "2026-10-12T01:20:00+00:00"
    assert page.get_attribute(POST, "data-author") == "user"
    assert page.inner_text(f"{POST} [data-part=body]").startswith("D-12 は案 B にしたい")
    # 本文の中の記録にある ID は、その項目を開くボタンにする
    assert page.get_attribute(f"{POST} button.idlink", "title") is None
    assert page.get_attribute(f"{POST} button.idlink", "aria-describedby") is None
    box = page.locator(POST).bounding_box()
    assert box is not None
    assert box["x"] + box["width"] >= as_float(cast("object", page.evaluate("innerWidth"))) * 0.5
    lines = as_dict(cast("object", page.eval_on_selector(POST, LINES_JS)))
    assert (lines["left"], lines["leftStyle"], lines["top"]) == (True, "solid", "0px")


def test_ai_post(open_story: OpenStory) -> None:
    """AI の書き込み。左寄せにし、頭に「AI」と日時を出し、記録にある項目の ID はその項目を開くボタン、段落の中の改行は改行（`br`）として出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--ai-post")
    # 検証
    assert page.inner_text(f"{POST} [data-part=author]") == "AI"
    assert page.get_attribute(POST, "data-author") == "ai"
    assert cast("object", page.eval_on_selector_all(
        f"{POST} button.idlink", "buttons => buttons.map(b => b.textContent)"
    )) == ["D-12", "T-14"]
    assert page.locator(f"{POST} [data-part=body] > .md > p").count() == 1
    assert page.locator(f"{POST} [data-part=body] > .md > p > br").count() == 1
    assert page.inner_text(f"{POST} [data-part=body]") == (
        "D-12 を案 B（写しから戻す）で決定にしました。\n戻す手順を書くタスクを T-14 に足しています。"
    )
    # 枠線は引かず、角丸は操作の部品と同じ小さい半径
    lines = as_dict(cast("object", page.eval_on_selector(POST, LINES_JS)))
    assert (lines["left"], lines["top"]) == (False, "0px")
    assert lines["radius"] != "0px"


def test_markdown_post(open_story: OpenStory) -> None:
    """AI の書き込みの Markdown。見出しは `h2`、表は `table`、`python` のコードは mdmark のバー（言語の札とコピーのボタン）を持つ `pre`、`mermaid` は図、`> [!NOTE]` は「補足」の囲みで描かれ、記法の文字は出ない。段落の中の D-1 は項目を開くボタン。生の HTML の `onerror` は取り除かれて動かない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--markdown-post")
    page.wait_for_selector(f"{POST} [data-part=body] figure.diagram .mermaid svg")
    body = f"{POST} [data-part=body]"
    # 検証（見出し・表・コードブロック・図・囲み）
    assert page.inner_text(f"{body} h2") == "比べた結果"
    assert page.locator(f"{body} table").count() == 1
    assert page.locator(f"{body} .mdmark-code .mdmark-code-lang").all_inner_texts() == ["python"]
    assert page.locator(f"{body} .mdmark-code button.mdmark-code-copy").count() == 1
    assert page.locator(f"{body} .mdmark-code pre").count() == 1
    assert page.locator(f"{body} figure.diagram .mermaid svg").count() == 1
    assert page.inner_text(f"{body} .markdown-alert .markdown-alert-title") == "補足"
    # 検証（記法の文字は出ない）
    text = page.inner_text(body)
    assert "##" not in text
    assert "| --- |" not in text
    assert "```" not in text
    assert "[!NOTE]" not in text
    # 検証（段落の中の D-1 は項目を開くボタン）
    assert page.get_attribute(f"{body} > .md > p button.idlink", "title") is None
    assert page.get_attribute(f"{body} > .md > p button.idlink", "aria-describedby") is None
    # 検証（生の HTML の `onerror` は取り除かれて動かない）
    assert page.locator(f"{body} [onerror]").count() == 0
    assert cast("object", page.evaluate("window.injected !== true"))


def test_pending_markdown(open_story: OpenStory) -> None:
    """レビュー中の返信の Markdown。破線の左の線の中で「起票してよい」を太字（`strong`）で描き、`**` は出ない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-markdown")
    # 検証
    assert page.get_attribute(POST, "data-comment") == "C-45"
    lines = as_dict(cast("object", page.eval_on_selector(POST, LINES_JS)))
    assert (lines["left"], lines["leftStyle"], lines["top"]) == (True, "dashed", "0px")
    assert page.inner_text(f"{POST} [data-part=body] strong") == "起票してよい"
    assert "**" not in page.inner_text(f"{POST} [data-part=body]")


def test_unknown_id(open_story: OpenStory) -> None:
    """本文の中の記録に無い ID は、ボタンにせず文字のまま出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--unknown-id")
    # 検証
    assert "D-99" in page.inner_text(f"{POST} [data-part=body]")
    assert cast("object", page.eval_on_selector_all(
        f"{POST} button.idlink", "buttons => buttons.map(b => b.textContent)"
    )) == ["D-12"]


def test_thread_id_links(open_story: OpenStory) -> None:
    """本文の記録にあるスレッドの ID（TH-2）と書き込みの ID（TH-2-3）はボタンにし、記録に無い TH-99 は文字のまま出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--thread-id-links")
    # 検証
    buttons = cast("object", page.eval_on_selector_all(
        f"{POST} button.idlink",
        "buttons => buttons.map(b => [b.textContent, b.dataset.thread, b.dataset.post ?? null, b.getAttribute('aria-describedby')])",
    ))
    assert buttons == [["TH-2", "TH-2", None, None], ["TH-2-3", "TH-2", "TH-2-3", None]]
    assert "TH-99 は存在しません" in page.inner_text(f"{POST} [data-part=body]")


def test_closed_event(open_story: OpenStory) -> None:
    """利用者がクローズにした記録。枠の無い 1 行にチェックのマーカー・「あなたがクローズにしました」・日時、次の行に理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--closed-event")
    # 検証
    assert page.get_attribute(POST, "data-event") == "closed"
    assert page.inner_text(f"{POST} [data-part=event-line] span") == "あなたがクローズにしました"
    assert page.locator(f"{POST} [data-part=event-line] svg").count() == 1
    assert page.locator(f"{POST} [data-part=event-line] time[datetime]").count() == 1
    assert page.locator(f"{POST} [data-part=reason]").count() == 1
    assert cast("object", page.eval_on_selector(POST, "e => getComputedStyle(e).borderTopWidth")) == "0px"


def test_reopened_event(open_story: OpenStory) -> None:
    """利用者が理由を書き込まずにオープンに戻した記録。戻すマーカーと「あなたがオープンに戻しました」・日時の 1 行だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--reopened-event")
    # 検証
    assert page.get_attribute(POST, "data-event") == "reopened"
    assert page.inner_text(f"{POST} [data-part=event-line] span") == "あなたがオープンに戻しました"
    assert page.locator(f"{POST} [data-part=reason]").count() == 0


def test_ai_closed_event(open_story: OpenStory) -> None:
    """AI がクローズにした記録。作成者を「AI が」にする（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--ai-closed-event")
    # 検証
    assert page.inner_text(f"{POST} [data-part=event-line] span") == "AI がクローズにしました"
    assert page.get_attribute(POST, "data-author") == "ai"


def test_ai_reopened_event(open_story: OpenStory) -> None:
    """AI がオープンに戻した記録。「AI がオープンに戻しました」と理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--ai-reopened-event")
    # 検証
    assert page.inner_text(f"{POST} [data-part=event-line] span") == "AI がオープンに戻しました"
    assert page.locator(f"{POST} [data-part=reason]").count() == 1


def test_pending(open_story: OpenStory) -> None:
    """レビュー中の返信。利用者の書き込みと同じく右寄せにし、破線の左の線と頭に「レビュー中」のマーカー、右上に「修正」「削除」を出し、日時は出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending")
    # 検証
    assert page.get_attribute(POST, "data-comment") == "C-43"
    assert page.inner_text(f"{POST} [data-part=author]") == "あなた"
    assert page.inner_text(f"{POST} [data-part=pending]") == "レビュー中"
    assert page.locator(f"{POST} time").count() == 0
    lines = as_dict(cast("object", page.eval_on_selector(POST, LINES_JS)))
    assert (lines["left"], lines["leftStyle"], lines["top"]) == (True, "dashed", "0px")
    assert page.get_by_role("button", name="TH-1 への返信を修正").count() == 1
    assert page.get_by_role("button", name="TH-1 への返信を削除").count() == 1
    assert page.get_attribute(f"{POST} button.idlink", "title") is None
    assert page.get_attribute(f"{POST} button.idlink", "aria-describedby") is None


def test_pending_editing(open_story: OpenStory) -> None:
    """レビュー中の返信を書き換えている。本文の代わりに書き換えの入力欄と「キャンセル」「修正」を出し、「修正」「削除」のアイコンは出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing")
    # 検証
    assert page.input_value(f"{POST} form[data-part=edit] textarea") == "了解。T-14 は今週中に書いてほしい"
    assert page.get_by_role("button", name="キャンセル").count() == 1
    assert page.locator(f"{POST} form[data-part=edit] button[type='submit']").inner_text() == "修正"
    # Ctrl+Enter で確定できることを、入力欄と「修正」が読み上げ・ヒントに出す
    assert page.get_attribute(f"{POST} form[data-part=edit] textarea", "aria-keyshortcuts") == "Control+Enter"
    assert page.get_attribute(f"{POST} form[data-part=edit] button[type='submit']", "title") == "修正（Ctrl+Enter）"
    assert page.get_by_role("button", name="TH-1 への返信を修正").count() == 0
    assert page.get_by_role("button", name="TH-1 への返信を削除").count() == 0


def test_pending_edit_failed(open_story: OpenStory) -> None:
    """書き換えを保てなかった。入力を残し、マーカーのアイコンと理由を出す（異常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-edit-failed")
    # 検証
    assert page.get_attribute(f"{POST} [data-part=message]", "role") == "alert"
    assert (
        page.inner_text(f"{POST} [data-part=message]")
        == "サーバーが止まっています。再起動してから修正してください。"
    )
    assert page.locator(f"{POST} [data-part=message] svg").count() == 1
    assert page.input_value(f"{POST} form[data-part=edit] textarea") != ""


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。AI の書き込みは左寄せのまま、書き込みの幅を部品の幅の 9 割以上に広げる（正常系）。"""
    # 準備
    page = open_story("comments-threadpost--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    list_box = page.locator("#storybook-root").bounding_box()
    assert list_box is not None
    post_box = page.locator(POST).bounding_box()
    assert post_box is not None
    assert list_box is not None
    assert post_box is not None
    assert post_box["width"] >= list_box["width"] * NARROW_POST_RATIO
    assert post_box["x"] == pytest.approx(list_box["x"], abs=1)
    assert post_box["x"] + post_box["width"] < list_box["x"] + list_box["width"]
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# まとまりのリンク
SET_LINK = f"{POST} [data-part=body] a.setlink"

# 本文の色の付いた文字の色（`--mantine-color-mark`）の実際の色を読み込む
ACCENT_COLOR_JS = """(() => {
  const probe = document.createElement('i');
  probe.style.color = 'var(--mantine-color-mark)';
  document.body.append(probe);
  const color = getComputedStyle(probe).color;
  probe.remove();
  return color;
})()"""

# 要素の文字の色と下線
LINK_STYLE_JS = "e => ({color: getComputedStyle(e).color, line: getComputedStyle(e).textDecorationLine})"

# 今フォーカスのある要素の文字
ACTIVE_TEXT_JS = "document.activeElement?.textContent ?? ''"


def _assert_link_looks_like_body_link(page: Page, selector: str) -> None:
    """まとまりのリンクが、詳細の本文のリンクと同じ色の付いた文字と下線で出ていることを確認する。"""
    style = cast("object", page.eval_on_selector(selector, LINK_STYLE_JS))
    assert style == {"color": cast("object", page.evaluate(ACCENT_COLOR_JS)), "line": "underline"}


def test_change_set_link(open_story: OpenStory) -> None:
    """AI の書き込みの中のまとまりのリンクだけを色の付いた文字と下線のリンクにし、中の ID はボタンにしない。Tab で本文の順に止まり、Enter で押せる（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--change-set-link")
    # 検証（リンクは 1 つだけで、読み上げの名前は文言、title はまとまりの説明）
    assert page.locator(SET_LINK).count() == 1
    assert page.inner_text(SET_LINK) == "A-14 の手引きの書き直し"
    assert page.get_attribute(SET_LINK, "href") == "#diff=V-6"
    assert page.get_attribute(SET_LINK, "title") == "A-14 の手引きを書き直す"
    assert page.get_by_role("link", name="A-14 の手引きの書き直し").count() == 1
    assert page.locator(f"{SET_LINK} button").count() == 0
    _assert_link_looks_like_body_link(page, SET_LINK)
    # 検証（リンクの外の A-14・D-12 は項目を開くボタンで、記録に無いまとまりを指す記載方法はリンクにせず文言だけを出す）
    assert cast("object", page.eval_on_selector_all(
        f"{POST} button.idlink", "buttons => buttons.map(b => b.textContent)"
    )) == ["A-14", "D-12"]
    assert page.locator(f"{POST} [data-part=body] a").count() == 1
    assert "前に相談した版は 古い手引き にありました" in page.inner_text(f"{POST} [data-part=body]")
    assert "[古い手引き]" not in page.inner_text(f"{POST} [data-part=body]")
    # 実行（Tab で本文の順に止まる）
    page.keyboard.press("Tab")
    assert cast("object", page.evaluate(ACTIVE_TEXT_JS)) == "A-14"
    page.keyboard.press("Tab")
    assert cast("object", page.evaluate(ACTIVE_TEXT_JS)) == "A-14 の手引きの書き直し"
    page.keyboard.press("Tab")
    assert cast("object", page.evaluate(ACTIVE_TEXT_JS)) == "D-12"
    # 実行（Enter で押す）
    page.focus(SET_LINK)
    url_before = page.url
    page.keyboard.press("Enter")
    # 検証（既定の動作を止める: ハッシュを書き換えない）
    assert page.url == url_before


def test_change_set_link_not_linked(open_story: OpenStory) -> None:
    """まとまりのリンクにしない記載方法（`since`・`diff` の無いハッシュ）はリンクにせず文言だけを出し、他の引数つきは `diff` だけを読み込んでリンクにする（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--change-set-link-not-linked")
    # 検証
    assert cast("object", page.eval_on_selector_all(SET_LINK, "links => links.map(a => a.textContent)")) == ["その他"]
    assert page.get_attribute(SET_LINK, "href") == "#diff=V-5"
    assert page.get_attribute(SET_LINK, "title") == "A-11 の段落を直す"
    text = page.inner_text(f"{POST} [data-part=body]")
    assert page.locator(f"{POST} [data-part=body] a").count() == 1
    assert text.startswith("since から と ハッシュの例 は押せなくてよい。")
    assert "](#" not in text


def test_pending_change_set_link(open_story: OpenStory) -> None:
    """レビュー中の返信の中でも、破線の左の線の中に同じ見た目のまとまりのリンクを出し、リンクの外の項目の ID はボタンにする（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-change-set-link")
    # 検証
    assert page.get_attribute(POST, "data-comment") == "C-44"
    lines = as_dict(cast("object", page.eval_on_selector(POST, LINES_JS)))
    assert (lines["left"], lines["leftStyle"], lines["top"]) == (True, "dashed", "0px")
    assert cast("object", page.eval_on_selector_all(SET_LINK, "links => links.map(a => a.textContent)")) == [
        "A-14 の手引きの書き直し"
    ]
    assert page.get_attribute(SET_LINK, "href") == "#diff=V-6"
    assert page.get_attribute(SET_LINK, "title") == "A-14 の手引きを書き直す"
    _assert_link_looks_like_body_link(page, SET_LINK)
    assert cast("object", page.eval_on_selector_all(
        f"{POST} button.idlink", "buttons => buttons.map(b => b.textContent)"
    )) == ["T-14"]


def test_change_set_link_long(open_story: OpenStory) -> None:
    """長い文言のまとまりのリンクは、行の中で書き込みの幅で折り返し、書き込みからはみ出さない（正常系）。"""
    # 準備
    page = open_story("comments-threadpost--change-set-link-long")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    assert page.locator(SET_LINK).count() == 1
    rects = as_dicts(cast("object", page.eval_on_selector(
        SET_LINK, "e => [...e.getClientRects()].map(r => ({left: r.left, right: r.right}))"
    )))
    body = page.locator(f"{POST} [data-part=body]").bounding_box()
    assert body is not None
    assert len(rects) >= 2
    assert all(
        as_float(rect["left"]) >= body["x"] - 1 and as_float(rect["right"]) <= body["x"] + body["width"] + 1
        for rect in rects
    )
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def _wait_more_measured(page: Page) -> None:
    """レビュー中の書き込みの本文を測り終え、開閉のボタンを出すまで待つ。"""
    page.wait_for_selector("button[data-part=more]")


# レビュー中の書き込みの本文を畳んでいるかと、開閉のボタンの文字・読み上げの名前・開いているか・配置した行を返却する
FOLD_STATE_SCRIPT = """(post) => {
    const more = document.querySelector(`${post} button[data-part=more]`);
    return {
        folded: document.querySelector(`${post} [data-part=body]`).parentElement.hasAttribute('data-folded'),
        text: more.textContent.trim(),
        label: more.getAttribute('aria-label'),
        expanded: more.getAttribute('aria-expanded'),
        inRow: more.parentElement.dataset.part === 'more-row',
    };
}"""


def test_pending_folded(open_story: OpenStory) -> None:
    """改行で 8 行のレビュー中の返信。行の高さの 5 行分までを出し、本文の下の行に下向きのマーカーと「続きを表示」を出す（正常系）。"""
    # 準備
    page = open_story("comments-threadpost--pending-folded")
    _wait_more_measured(page)
    before = cast("object", page.evaluate(FOLD_STATE_SCRIPT, POST))
    # 実行
    page.click(f"{POST} button[data-part=more]")
    # 検証
    assert before == {
        "folded": True,
        "text": "続きを表示",
        "label": "TH-1 への返信の続きを表示",
        "expanded": "false",
        "inRow": True,
    }
    assert cast("object", page.evaluate(FOLD_STATE_SCRIPT, POST)) == {
        "folded": False,
        "text": "折りたたむ",
        "label": "TH-1 への返信の本文を折りたたむ",
        "expanded": "true",
        "inRow": True,
    }


def test_pending_opened(open_story: OpenStory) -> None:
    """開いたレビュー中の返信。全文を出し、本文の下の行に上向きのマーカーと「折りたたむ」を出す（`aria-expanded="true"`）（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-opened")
    _wait_more_measured(page)
    # 検証
    assert cast("object", page.eval_on_selector(f"{POST} [data-part=body]", "e => e.parentElement.hasAttribute('data-folded')")) is False
    assert cast("object", page.eval_on_selector(f"{POST} [data-part=body]", "e => e.parentElement.scrollHeight <= e.parentElement.clientHeight + 1")) is True
    assert page.inner_text(f"{POST} [data-part=more-row] button[data-part=more]") == "折りたたむ"
    assert page.get_attribute(f"{POST} button[data-part=more]", "aria-expanded") == "true"


def test_long_ai_post(open_story: OpenStory) -> None:
    """改行で 8 行の AI の書き込み。送信した書き込みは畳まず全文を出し、「続きを表示」を出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-ai-post")
    page.wait_for_selector(f"{POST} [data-part=body] ol")
    # 検証
    assert page.locator(f"{POST} button[data-part=more]").count() == 0
    assert cast("object", page.eval_on_selector(f"{POST} [data-part=body]", "e => e.parentElement.hasAttribute('data-folded')")) is False
    assert page.locator(f"{POST} [data-part=body] ol > li").count() == 7


# 修正の入力の form
EDIT_FORM = "#storybook-root > article form[data-part=edit]"

# 修正の入力で、録音を終える 2 つのボタンの読み上げの名前とツールチップ
FINISH_BUTTONS = [("挿入", "文字起こしして挿入"), ("修正", "文字起こしして修正")]

# ボタンの読み上げの名前（アイコンだけのボタンは aria-label、文字のボタンは文字）を並びの順に返却する
BUTTON_NAMES_JS = "(buttons) => buttons.map((button) => button.getAttribute('aria-label') ?? button.textContent.trim())"


def test_pending_editing_recording(open_story: OpenStory) -> None:
    """レビュー中の返信の修正の入力で録音中。「キャンセル」「修正」とマイクの位置に、左から「一時停止」・「挿入」・塗りの「修正」を波形と同じ高さで並べ、入力欄の場所に入力欄の幅の波形、下に経過の時間を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-recording")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_voice_buttons(form, [("一時停止", "録音を一時停止"), *FINISH_BUTTONS])
    wave = form.locator(WAVE_SELECTOR)
    assert wave.get_attribute("aria-hidden") == "true"
    assert_wave_bars(wave, count=10, overflows=False)
    wave_box = wave.bounding_box()
    form_box = form.bounding_box()
    assert wave_box is not None
    assert form_box is not None
    assert wave_box["width"] >= form_box["width"] * 0.9
    assert form.locator("textarea").is_hidden()
    assert "0:12" in form.locator("[role=status]").inner_text()


def test_pending_editing_transcribing(open_story: OpenStory) -> None:
    """修正の入力で「修正」を押した後の文字起こし中。3 つのボタンを押せなくし、「修正」の位置と入力欄の下に回るマーカーだけを出す。入力欄は読み取りだけ（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-transcribing")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_buttons_blocked(form, [("一時停止", "録音を一時停止"), ("挿入", "文字起こしして挿入"), ("修正", "文字起こし中")], pressed=2)
    expect(voice_buttons(form).last.locator(".mantine-Button-loader")).to_be_visible()


def test_pending_editing_transcribing_insert(open_story: OpenStory) -> None:
    """修正の入力で「挿入」を押した後の文字起こし中。3 つのボタンを押せなくし、「挿入」の位置と入力欄の下に回るマーカーを出す。「修正」は並ぶボタンと同じ、押せない見た目にする（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-transcribing-insert")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_buttons_blocked(form, [("一時停止", "録音を一時停止"), ("文字起こし中", "文字起こし中"), ("修正", "文字起こしして修正")], pressed=1)
    assert len({look["background"] for look in read_buttons(voice_buttons(form))}) == 1


def test_pending_editing_restored(open_story: OpenStory) -> None:
    """読み込み直した後に、修正の入力の残っている録音がある。左から「残っている録音を破棄」・「挿入」・「修正」を並べ、入力欄の下に録音の長さの案内を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-restored")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_voice_buttons(form, [("残っている録音を破棄", "残っている録音を破棄"), *FINISH_BUTTONS])
    expect(form.locator("[role=status]")).to_have_text("残っている録音（0:42）があります。文字起こしするか破棄してください。")


def test_pending_editing_restored_failed(open_story: OpenStory) -> None:
    """修正の入力の残っている録音の文字起こしに失敗した。録音とボタンを残し、入力欄の下に録音の長さの案内の代わりに理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-restored-failed")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_voice_buttons(form, [("残っている録音を破棄", "残っている録音を破棄"), *FINISH_BUTTONS])
    expect(form.locator("[role=status]")).to_have_text("文字起こしできませんでした。もう一度お試しください。")


def test_pending_editing_inserted(open_story: OpenStory) -> None:
    """「挿入」で終え、修正の入力へ文字起こしの結果を挿入した。入力欄が挿入した全文で、マイクと「キャンセル」「修正」に戻し、挿入した旨を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-inserted")
    # 検証
    form = page.locator(EDIT_FORM)
    assert form.locator("textarea").input_value() == "確認: 案 A にするでよい"
    assert cast("object", form.locator("button").evaluate_all(BUTTON_NAMES_JS)) == ["音声で入力", "キャンセル", "修正"]
    assert form.locator("[role=status]").inner_text() == "文字起こしの結果を挿入しました。"


def test_pending_editing_voice_disabled(open_story: OpenStory) -> None:
    """ほかの入力欄で音声入力中。修正の入力のマイクを押せない見た目にし、理由をツールチップに出す。入力と「修正」はできる（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-voice-disabled")
    # 検証
    mic = page.locator(EDIT_FORM).get_by_role("button", name="音声で入力")
    assert mic.get_attribute("aria-disabled") == "true"
    assert mic.get_attribute("data-tooltip") == "ほかの入力欄で音声入力中のため、音声で入力できません。"
    assert page.locator(f"{EDIT_FORM} textarea").get_attribute("readonly") is None
    assert page.locator(EDIT_FORM).get_by_role("button", name="修正", exact=True).is_enabled()


def test_long_ai_post_folded(open_story: OpenStory) -> None:
    """最新ではない 8 行の AI の書き込み。行の高さの 5 行分までを出し、本文の下の行に「続きを表示」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-ai-post-folded")
    more = page.get_by_role("button", name="TH-1-2 の書き込みの続きを表示")
    body = page.locator(f"{POST} [data-folded]")
    # 検証
    expect(more).to_have_attribute("aria-expanded", "false")
    expect(more).to_contain_text("続きを表示")
    lines = as_float(cast("object", body.evaluate("(element) => element.getBoundingClientRect().height / parseFloat(getComputedStyle(element).lineHeight)")))
    assert lines <= 5.5


def test_long_ai_post_opened(open_story: OpenStory) -> None:
    """最新ではない書き込みを開いた。全文を出し、「折りたたむ」を `aria-expanded="true"` で出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-ai-post-opened")
    less = page.get_by_role("button", name="TH-1-2 の書き込みの本文を折りたたむ")
    # 検証
    expect(less).to_have_attribute("aria-expanded", "true")
    expect(page.locator(f"{POST} [data-folded]")).to_have_count(0)
    expect(page.locator(POST)).to_contain_text("変更履歴の時点の並びが分かりにくい")


# 最も狭めたパネルの幅（px）
PANE_WIDTH_PX = 320

# パネルの幅の台の中の書き込み（ストーリーが台の div で包む）
PANE_POST = "#storybook-root article"

# 書き込みが自分の幅の中に収まっているか（横にスクロールしない）
FITS_JS = "(e) => e.scrollWidth <= e.clientWidth + 1"


def _assert_fits_pane(page: Page) -> None:
    """書き込みがパネルの幅を超えず、本文・ページが横にスクロールしないことを確認する。"""
    post = page.locator(PANE_POST)
    box = post.bounding_box()
    assert box is not None
    assert box["width"] <= PANE_WIDTH_PX + 1
    assert cast("object", post.evaluate(FITS_JS))
    assert cast("object", page.locator(f"{PANE_POST} [data-part=body]").evaluate(FITS_JS))
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def test_long_unbroken_text(open_story: OpenStory) -> None:
    """3000 文字を超える書き込みと改行の無い長い URL。本文はカードの幅で折り返し（URL も折り返す）、カードの外へはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-unbroken-text")
    # 検証
    _assert_fits_pane(page)
    url = page.locator(f"{PANE_POST} [data-part=body]").get_by_text("https://example.com/", exact=False).first
    assert as_float(cast("object", url.evaluate("(e) => e.getClientRects().length"))) >= 1
    url_box = url.bounding_box()
    assert url_box is not None
    assert url_box["width"] <= PANE_WIDTH_PX


def test_wide_table_post(open_story: OpenStory) -> None:
    """画面の幅を超える列の多い表を持つ書き込み。表は表の部品の中だけで横にスクロールし、カード・パネルは横にスクロールしない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--wide-table-post")
    # 検証
    table = page.locator(f"{PANE_POST} table")
    assert table.count() == 1
    assert as_float(cast("object", table.evaluate("(e) => e.scrollWidth"))) > PANE_WIDTH_PX
    scroller = cast("object", table.evaluate("(e) => { for (let n = e; n; n = n.parentElement) { const x = getComputedStyle(n).overflowX; if (x === 'auto' || x === 'scroll') return n.scrollWidth > n.clientWidth; } return false; }"))
    assert scroller is True
    _assert_fits_pane(page)


def test_pending_editing_paused(open_story: OpenStory) -> None:
    """修正の入力で一時停止中。「録音を取り消す」・「再開」・「挿入」・塗りの「修正」を波形と同じ高さで並べ、波形と経過の時間を止めて出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-paused")
    # 検証
    form = page.locator(EDIT_FORM)
    assert_voice_buttons(form, [("録音を取り消す", "録音を取り消す"), ("再開", "録音を再開"), *FINISH_BUTTONS])
    assert form.locator(WAVE_SELECTOR).get_attribute("data-paused") == "true"
    assert "0:12" in form.locator("[role=status]").inner_text()


def test_pending_editing_voice_edit_failed(open_story: OpenStory) -> None:
    """「修正」で終え、文字起こしはできたが書き込みを修正できなかった。挿入した全文を入力欄に残し、理由を出して「修正」で続けられる（異常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--pending-editing-voice-edit-failed")
    # 検証
    form = page.locator(EDIT_FORM)
    assert form.locator("textarea").input_value() == "確認: 案 A にするでよい"
    assert "修正できませんでした。文字起こしの結果は入力欄に残しています。" in form.inner_text()
    assert form.get_by_role("button", name="修正", exact=True).is_enabled()
    # マイク・「キャンセル」・「修正」は 1 行の入力欄と同じ高さ
    assert_field_height(form, form.locator("button"))


# 記録の行の文と、理由・開閉のボタン
EVENT_TEXT = f"{POST} [data-part=event-line] span"
REASON = f"{POST} [data-part=reason]"
MORE = f"{REASON} [data-part=more-row] button"

# 理由を畳んだときに出す行の数
FOLD_LINES = 5

# 畳む枠の高さが行の高さの何行分か
FOLDED_LINES_JS = "(e) => e.getBoundingClientRect().height / parseFloat(getComputedStyle(e).lineHeight)"


def test_keep_event(open_story: OpenStory) -> None:
    """AI が理由つきで保持した記録。枠の無い 1 行にマーカーの色で塗ったアイコン・「AI が保持しました」・日時、次の行に理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--keep-event")
    icon = page.locator(f"{POST} [data-part=event-line] svg")
    # 検証
    assert page.get_attribute(POST, "data-event") == "keep"
    assert page.inner_text(EVENT_TEXT) == "AI が保持しました"
    assert page.get_attribute(f"{POST} time", "datetime") == "2026-12-20T04:36:00+00:00"
    assert cast("object", icon.evaluate("e => getComputedStyle(e).fill")) == resolve_color(page, "--mantine-color-mark")
    assert page.inner_text(REASON) == "利用者が後で参照する一覧"
    assert cast("object", page.eval_on_selector(POST, "e => getComputedStyle(e).borderTopWidth")) == "0px"


def test_user_keep_event(open_story: OpenStory) -> None:
    """利用者が保持した記録。「あなたが保持しました」と日時の 1 行だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--user-keep-event")
    # 検証
    assert page.inner_text(EVENT_TEXT) == "あなたが保持しました"
    assert page.locator(f"{POST} time").count() == 1
    assert page.locator(REASON).count() == 0


def test_long_reason_event(open_story: OpenStory) -> None:
    """改行で 8 行の理由を持つ記録。行の高さの 5 行分までを出し、理由の下の行に「続きを表示」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-reason-event")
    more = page.get_by_role("button", name="保持した理由の続きを表示")
    # 検証
    expect(more).to_have_attribute("aria-expanded", "false")
    expect(more).to_have_text("続きを表示")
    lines = cast("object", page.locator(f"{REASON} [data-folded]").evaluate(FOLDED_LINES_JS))
    assert lines == pytest.approx(FOLD_LINES, abs=0.1)


def test_long_reason_event_opened(open_story: OpenStory) -> None:
    """開いた理由。全文を出し、理由の下の行に「折りたたむ」を `aria-expanded="true"` で出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-reason-event-opened")
    less = page.get_by_role("button", name="保持した理由の本文を折りたたむ")
    # 検証
    expect(less).to_have_attribute("aria-expanded", "true")
    expect(less).to_have_text("折りたたむ")
    expect(page.locator(f"{REASON} [data-folded]")).to_have_count(0)
    expect(page.locator(REASON)).to_contain_text("項目 7")


def test_long_unbroken_reason_narrow(open_story: OpenStory) -> None:
    """幅 390px で、改行も空白も無い 400 文字の理由。行の幅で折り返して 5 行までに畳み、横にはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("comments-threadpost--long-unbroken-reason-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    expect(page.locator(MORE)).to_have_text("続きを表示")
    lines = cast("object", page.locator(f"{REASON} [data-folded]").evaluate(FOLDED_LINES_JS))
    assert lines == pytest.approx(FOLD_LINES, abs=0.1)
    assert cast("object", page.locator(REASON).evaluate(FITS_JS))
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))
