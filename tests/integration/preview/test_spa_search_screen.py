"""画面設計『全体の検索.tsx』の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_a11y_checks import axe_rule_results
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import open_spa

from json_values import as_float

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview

    from workspace_fixtures import MakeItem

# 全体の検索のモーダル
DIALOG_NAME = "すべての項目を検索"

# 検索の言葉が空のときの案内
EMPTY_HINT = "ID・タイトル・本文で、すべての項目を検索します。"

# 該当しないときの文
NO_HIT_TEXT = "該当する項目はありません。別の条件を試してください。"

# 検索の中を横にスクロールさせない幅（幅 389px 以下で入力欄を縮める）
NARROW: ViewportSize = {"width": 320, "height": 640}

# 検索のモーダルの中が横にはみ出す量を返却する
DIALOG_OVERFLOW_SCRIPT = """() => {
    const dialog = document.querySelector('[role="dialog"]');
    return dialog.scrollWidth - dialog.clientWidth;
}"""


def _dialog(page: Page) -> Locator:
    """全体の検索のモーダルを返却する。"""
    return page.get_by_role("dialog", name=DIALOG_NAME)


def _search(page: Page) -> str:
    """URL の search を、値を戻して返却する。"""
    value = cast("str", page.evaluate("decodeURIComponent(location.search)"))
    return value


def test_open_key(page: Page, spa_preview: str) -> None:
    """`Ctrl+K` で全体の検索を開き、URL に `search=1` を書き込んで検索の言葉にフォーカスを配置する。履歴に追加しない（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    before = cast("object", page.evaluate("history.length"))
    # 実行
    page.keyboard.press("Control+k")
    # 検証
    expect(page.get_by_role("textbox", name="検索キーワード")).to_be_focused()
    assert _search(page) == "?tab=tasks&search=1"
    assert cast("object", page.evaluate("history.length")) == before
    expect(_dialog(page)).to_contain_text(EMPTY_HINT)


def test_open_from_topbar(page: Page, spa_preview: str) -> None:
    """トップバーの検索の起点を押しても全体の検索を開く（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    # 実行
    page.get_by_role("button", name="すべての項目を検索").click()
    # 検証
    expect(_dialog(page)).to_be_visible()
    assert _search(page) == "?tab=tasks&search=1"


def test_query(page: Page, spa_preview: str) -> None:
    """入力のたびに URL の `q` を置き換え、該当した項目を段階ごとの見出しの下に、種類の順で並べる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    before = cast("object", page.evaluate("history.length"))
    # 実行
    page.get_by_role("textbox", name="検索キーワード").fill("画面")
    # 検証
    page.wait_for_url("**q=*")
    assert _search(page) == "?tab=tasks&search=1&q=画面"
    assert cast("object", page.evaluate("history.length")) == before
    group = _dialog(page).get_by_role("group", name="タイトルに一致")
    expect(group).to_be_visible()
    expect(group.get_by_role("option")).to_have_count(2)
    expect(group.get_by_role("option").nth(0)).to_contain_text("D-2")
    expect(group.get_by_role("option").nth(1)).to_contain_text("T-1")


# 入力欄の値を変えて InputEvent を送信する（日本語の変換中の入力を起こす。isComposing は変換中か）
COMPOSE_INPUT_SCRIPT = """([selector, value, composing]) => {
    const input = document.querySelector(selector);
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
    input.dispatchEvent(new InputEvent("input", { bubbles: true, isComposing: composing, data: value }));
}"""

# 変換の開始・終了の CompositionEvent を送信する
COMPOSITION_SCRIPT = """([selector, type, data]) => {
    document.querySelector(selector).dispatchEvent(new CompositionEvent(type, { bubbles: true, data }));
}"""

# 検索の言葉の入力欄
QUERY_INPUT = 'input[aria-label="検索キーワード"]'


def test_query_when_composing(page: Page, spa_preview: str) -> None:
    """日本語の変換中は URL の `q` を置き換えず、入力欄の文字も保ち、確定した文字で `q` を置き換える（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    page.get_by_role("textbox", name="検索キーワード").wait_for()
    # 実行（変換中の入力）
    page.evaluate(COMPOSITION_SCRIPT, [QUERY_INPUT, "compositionstart", ""])
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "が", True])
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "がめ", True])
    # 検証
    expect(page.get_by_role("textbox", name="検索キーワード")).to_have_value("がめ")
    assert _search(page) == "?tab=tasks&search=1"
    # 実行（確定）
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "画面", True])
    page.evaluate(COMPOSITION_SCRIPT, [QUERY_INPUT, "compositionend", "画面"])
    # 検証
    page.wait_for_url("**q=*")
    assert _search(page) == "?tab=tasks&search=1&q=画面"
    expect(page.get_by_role("textbox", name="検索キーワード")).to_have_value("画面")


def test_query_when_in_url(page: Page, spa_preview: str) -> None:
    """URL の `q` を検索の言葉の初期値にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1&q=D-1")
    # 検証
    expect(page.get_by_role("textbox", name="検索キーワード")).to_have_value("D-1")
    expect(_dialog(page).get_by_role("group", name="完全に一致").get_by_role("option")).to_contain_text("D-1")


def test_query_when_no_hit(page: Page, spa_preview: str) -> None:
    """該当しないときは、その旨の文を出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1&q=%E7%84%A1%E3%81%84%E8%A8%80%E8%91%89")
    # 検証
    expect(_dialog(page)).to_contain_text(NO_HIT_TEXT)


def _hint(page: Page) -> Locator:
    """検索の結果の案内（状態の通知の領域）を返却する。"""
    # 文が空の間は表示しないため、表示の有無によらず要素で引く
    return _dialog(page).locator('[role="status"]')


def test_result_hint_when_empty(page: Page, spa_preview: str) -> None:
    """検索の言葉が空のときは、案内を listbox の外の状態の通知の領域に出し、listbox を描かない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    # 検証
    expect(_hint(page)).to_have_text(EMPTY_HINT)
    expect(_dialog(page).get_by_role("listbox")).to_have_count(0)
    expect(page.get_by_role("textbox", name="検索キーワード")).not_to_have_attribute("aria-controls", "search-results")
    assert axe_rule_results(page, '[role="dialog"]', "aria-required-children")["violations"] == []


def test_result_hint_when_no_hit(page: Page, spa_preview: str) -> None:
    """入力欄にフォーカスを置いたまま当たらなくなると、同じ状態の通知の領域の文を該当しない旨に入れ替える（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    field = page.get_by_role("textbox", name="検索キーワード")
    # 実行
    field.fill("無い言葉")
    # 検証
    expect(_hint(page)).to_have_text(NO_HIT_TEXT)
    expect(_hint(page)).to_have_attribute("aria-live", "polite")
    expect(_dialog(page).get_by_role("listbox")).to_have_count(0)
    expect(field).to_be_focused()
    assert axe_rule_results(page, '[role="dialog"]', "aria-required-children")["violations"] == []


def test_result_hint_when_hits(page: Page, spa_preview: str) -> None:
    """当たった項目があるときは、結果を listbox に並べ、状態の通知の領域の文を空にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1&q=D-1")
    # 検証
    expect(_dialog(page).get_by_role("listbox")).to_be_visible()
    expect(_hint(page)).to_have_count(1)
    expect(_hint(page)).to_have_text("")


def test_query_when_html_body(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """HTML の本文は描いた文でヒットし、タグ・属性の値ではヒットしない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="画面の資料", body="../docs/A-1.html"),
        bodies={"A-1.html": '<p class="unmatched-class">描いた文の言葉</p>'},
    )
    open_spa(page, url, "?search=1")
    search_box = page.get_by_role("textbox", name="検索キーワード")
    # 実行（描いた文の言葉）
    search_box.fill("描いた文の言葉")
    rendered = _dialog(page).get_by_role("option")
    expect(rendered).to_have_count(1)
    # 実行（属性の値）
    search_box.fill("unmatched-class")
    # 検証
    expect(_dialog(page)).to_contain_text(NO_HIT_TEXT)


def test_open_item(page: Page, spa_preview: str) -> None:
    """上下の矢印で選んで Enter で、その項目の種類の画面と詳細パネルを開き、検索を閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1&q=%E7%94%BB%E9%9D%A2")
    expect(_dialog(page).get_by_role("option")).to_have_count(2)
    # 実行
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    # 検証
    page.wait_for_url("**/w/*/?tab=tasks&id=T-1")
    expect(_dialog(page)).to_be_hidden()
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("画面を作る")


def test_close(page: Page, spa_preview: str) -> None:
    """閉じるボタンで検索を閉じて URL から `search`・`q` を除外し、開く前の要素へフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="すべての項目を検索").click()
    page.get_by_role("textbox", name="検索キーワード").fill("画面")
    page.wait_for_url("**q=*")
    # 実行
    page.get_by_role("button", name="検索を閉じる").click()
    # 検証
    page.wait_for_url("**/w/*/?tab=tasks")
    expect(_dialog(page)).to_be_hidden()
    expect(page.get_by_role("button", name="すべての項目を検索")).to_be_focused()


def test_close_when_escape(page: Page, spa_preview: str) -> None:
    """Esc でも検索を閉じ、URL から `search` を除外する（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    expect(_dialog(page)).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    page.wait_for_url("**/w/*/?tab=tasks")
    expect(_dialog(page)).to_be_hidden()


def test_narrow(page: Page, spa_preview: str) -> None:
    """幅 389px 以下では、閉じるボタンを入力欄と同じ行の窓の中に配置し、検索の中を横にスクロールさせない（正常系）。"""
    # 準備
    page.set_viewport_size(NARROW)
    # 実行
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    # 検証
    close = page.get_by_role("button", name="検索を閉じる").bounding_box()
    box = page.get_by_role("textbox", name="検索キーワード").bounding_box()
    assert close is not None
    assert box is not None
    assert close["x"] + close["width"] <= NARROW["width"]
    assert abs((close["y"] + close["height"] / 2) - (box["y"] + box["height"] / 2)) <= 2
    assert cast("object", page.evaluate(DIALOG_OVERFLOW_SCRIPT)) == 0


def test_filter_candidate(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """検索の言葉で始まる今の画面の絞り込みの値を、結果の先頭の「絞り込みをオンにする」の段階に件数つきで並べる（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="資料 1", status="確認中", tags=[{"name": "画面"}]),
        make_item("A-2", title="廃止の資料", status="確認中", tags=[{"name": "画面"}, {"name": "廃止"}]),
    )
    # 実行
    open_spa(page, url, "?tab=docs&search=1&q=%E5%BB%83")
    # 検証
    group = _dialog(page).get_by_role("group", name="絞り込みをオンにする")
    expect(group.get_by_role("option")).to_have_count(1)
    expect(group.get_by_role("option")).to_contain_text("タグ = 廃止")
    expect(group.get_by_role("option")).to_contain_text("1")
    options = _dialog(page).get_by_role("option")
    expect(options.first).to_contain_text("タグ = 廃止")


def test_filter_candidate_when_overview(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """絞り込みを持たない概要では、絞り込みの候補を出さない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="廃止の資料", status="確認中", tags=[{"name": "廃止"}]),
    )
    # 実行
    open_spa(page, url, "?search=1&q=%E5%BB%83")
    # 検証
    expect(_dialog(page).get_by_role("option").first).to_be_visible()
    expect(_dialog(page).get_by_role("group", name="絞り込みをオンにする")).to_have_count(0)


def test_filter_candidate_apply(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """上下の矢印で候補を選んで Enter で、その値を今の画面の絞り込みに加えて検索を閉じ、履歴に 1 つ追加する（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="資料 1", status="確認中", tags=[{"name": "画面"}]),
        make_item("A-2", title="資料 2", status="確認中", tags=[{"name": "画面"}, {"name": "廃止"}]),
    )
    open_spa(page, url, "?tab=docs&search=1&q=%E5%BB%83")
    expect(_dialog(page).get_by_role("group", name="絞り込みをオンにする").get_by_role("option")).to_have_count(1)
    before = as_float(cast("object", page.evaluate("history.length")))
    # 実行
    page.keyboard.press("Enter")
    # 検証
    page.wait_for_url("**f.tags=*")
    assert _search(page) == "?tab=docs&f.tags=廃止"
    expect(_dialog(page)).to_be_hidden()
    assert cast("object", page.evaluate("history.length")) == before + 1
    expect(page.get_by_text("資料 2")).to_be_visible()
    expect(page.get_by_text("資料 1")).to_be_hidden()


def test_result_title_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """検索の結果の行のタイトルの中の記録にある D-1 をマーカーにし、行の中にフォーカスできる要素を配置せず、行の aria-describedby で読み上げる（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("D-2", title=LINKED_TITLE, status="未決定"))
    open_spa(page, url, "?tab=decisions&search=1&q=%E8%A6%8B%E7%9B%B4%E3%81%97")
    option = page.get_by_role("option").filter(has_text="D-2")
    # 検証
    expect(option.locator("[data-record-id='D-1']")).to_have_text("D-1")
    expect(option.locator("[data-record-id='D-99'], a, button")).to_have_count(0)
    assert_described(page, option)
    option.locator("[data-record-id='D-1']").hover()
    assert_tip(page)


def test_close_tooltip(page: Page, spa_preview: str) -> None:
    """閉じるボタンのツールチップは「閉じる（Esc）」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    # 検証
    expect(_dialog(page).get_by_role("button", name="検索を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")
