"""画面設計『全体の検索.tsx』の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_a11y_checks import axe_rule_results
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import open_spa

from integration.layout_settle_helpers import wait_layout_settled
from json_values import as_float, as_str
from record_write_helpers import write_tool

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview

    from workspace_fixtures import CallTool, MakeItem, MakeWorkspace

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
    expect(page.get_by_role("combobox", name="検索キーワード")).to_be_focused()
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
    page.get_by_role("combobox", name="検索キーワード").fill("画面")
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
    page.get_by_role("combobox", name="検索キーワード").wait_for()
    # 実行（変換中の入力）
    page.evaluate(COMPOSITION_SCRIPT, [QUERY_INPUT, "compositionstart", ""])
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "が", True])
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "がめ", True])
    # 検証
    expect(page.get_by_role("combobox", name="検索キーワード")).to_have_value("がめ")
    assert _search(page) == "?tab=tasks&search=1"
    # 実行（確定）
    page.evaluate(COMPOSE_INPUT_SCRIPT, [QUERY_INPUT, "画面", True])
    page.evaluate(COMPOSITION_SCRIPT, [QUERY_INPUT, "compositionend", "画面"])
    # 検証
    page.wait_for_url("**q=*")
    assert _search(page) == "?tab=tasks&search=1&q=画面"
    expect(page.get_by_role("combobox", name="検索キーワード")).to_have_value("画面")


def test_query_when_in_url(page: Page, spa_preview: str) -> None:
    """URL の `q` を検索の言葉の初期値にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&search=1&q=D-1")
    # 検証
    expect(page.get_by_role("combobox", name="検索キーワード")).to_have_value("D-1")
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
    expect(page.get_by_role("combobox", name="検索キーワード")).not_to_have_attribute("aria-controls", "search-results")
    assert axe_rule_results(page, '[role="dialog"]', "aria-required-children")["violations"] == []


def test_result_hint_when_no_hit(page: Page, spa_preview: str) -> None:
    """入力欄にフォーカスを置いたまま当たらなくなると、同じ状態の通知の領域の文を該当しない旨に入れ替える（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    field = page.get_by_role("combobox", name="検索キーワード")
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
    search_box = page.get_by_role("combobox", name="検索キーワード")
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
    page.get_by_role("combobox", name="検索キーワード").fill("画面")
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
    box = page.get_by_role("combobox", name="検索キーワード").bounding_box()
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


# ─── 選択中の行へのスクロール・入力欄の役割・検索の言葉の復元 ───

# 一覧の高さに収まらない件数の検索の結果を開く URL の search（タスクの画面で「保存先」を検索する）
OVERFLOW_SEARCH = "?tab=tasks&search=1&q=%E4%BF%9D%E5%AD%98%E5%85%88"

# 一覧の高さに収まらない件数の行の数（絞り込みの候補 30 件・項目 59 件・合計 89 件）と、先頭の行から最後の行まで移る回数
FILTER_COUNT = 30
HIT_COUNT = 59
OPTION_COUNT = 89
MOVES_TO_LAST = 88

# 記録の書き換えの通知での再描画を待つ上限ミリ秒
RERENDER_TIMEOUT_MS = 15_000

# 行の位置の比較で許容する、小数の画素の差
SCROLL_TOLERANCE_PX = 1

# 選択中の行（見出しの直後の行は、その見出しを含む）が一覧の表示範囲の上下にはみ出す量と、行の要素の ID を返却する
SELECTED_OVERFLOW_SCRIPT = """() => {
    const list = document.querySelector("#search-results").getBoundingClientRect();
    const option = document.querySelector('#search-results [aria-selected="true"]');
    const label = option.previousElementSibling?.getAttribute("role") === "presentation" ? option.previousElementSibling : option;
    const above = list.top - label.getBoundingClientRect().top;
    const below = option.getBoundingClientRect().bottom - list.bottom;
    return { id: option.id, overflow: Math.max(above, below, 0) };
}"""

# 一覧のスクロール位置を変え、変えた後の位置を返却する
SET_SCROLL_SCRIPT = """(top) => {
    const list = document.querySelector("#search-results");
    list.scrollTop = top;
    return list.scrollTop;
}"""

# 一覧のスクロール位置を返却する
SCROLL_TOP_SCRIPT = "() => document.querySelector('#search-results').scrollTop"


def _overflow_items(make_item: MakeItem) -> list[dict[str, object]]:
    """「保存先」で絞り込みの候補 30 件と項目 59 件、「保存先の」で項目 59 件のみがヒットするタスクを返却する。"""
    tagged = [make_item(f"T-{number}", title=f"保存先の整理 {number}", tags=[{"name": f"保存先{number}"}]) for number in range(1, FILTER_COUNT + 1)]
    return tagged + [make_item(f"T-{number}", title=f"保存先の整理 {number}") for number in range(FILTER_COUNT + 1, HIT_COUNT + 1)]


def _selected_overflow(page: Page) -> tuple[str, float]:
    """選択中の行の要素の ID と、一覧の表示範囲からはみ出す量を返却する。"""
    result = cast("dict[str, object]", page.evaluate(SELECTED_OVERFLOW_SCRIPT))
    return str(result["id"]), as_float(result["overflow"])


def _press_and_list_hidden(page: Page, key: str, count: int) -> list[str]:
    """`key` を `count` 回押し、押すたびに確認して、表示範囲からはみ出した選択中の行の要素の ID を返却する。"""
    hidden: list[str] = []
    for _ in range(count):
        page.keyboard.press(key)
        option_id, overflow = _selected_overflow(page)
        # 選択中の行が表示範囲からはみ出しているか
        if overflow > SCROLL_TOLERANCE_PX:
            # はみ出している: 失敗した行として記録する
            hidden.append(option_id)
    return hidden


@pytest.mark.parametrize(
    ("search", "expanded"),
    [
        pytest.param("?tab=tasks&search=1", "false", id="empty"),
        pytest.param("?tab=tasks&search=1&q=%E7%84%A1%E3%81%84%E8%A8%80%E8%91%89", "false", id="no_hit"),
        pytest.param("?tab=tasks&search=1&q=D-1", "true", id="hits"),
    ],
)
def test_query_combobox(page: Page, spa_preview: str, search: str, expanded: str) -> None:
    """検索の言葉を combobox の役割で読み上げ、`aria-expanded` を listbox を描く間のみ `true` にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, search)
    # 検証
    field = page.get_by_role("combobox", name="検索キーワード")
    expect(field).to_have_attribute("aria-autocomplete", "list")
    expect(field).to_have_attribute("aria-expanded", expanded)
    assert axe_rule_results(page, '[role="dialog"]', "aria-required-attr")["violations"] == []
    assert axe_rule_results(page, '[role="dialog"]', "aria-allowed-attr")["violations"] == []


def test_query_retained_state(page: Page, spa_preview: str) -> None:
    """検索の言葉は、再読み込み・項目を開いた後の戻る・同じ URL を別のタブで開く操作で、URL の `q` から復元する（正常系）。"""
    # 準備（タスクの画面で、別の種類の D-2 がヒットする言葉を入力する）
    open_spa(page, spa_preview, "?tab=tasks&search=1")
    field = page.get_by_role("combobox", name="検索キーワード")
    field.fill("画面の幅")
    page.wait_for_url("**q=*")
    # 実行（再読み込み）
    page.reload()
    # 検証
    expect(field).to_have_value("画面の幅")
    expect(_dialog(page).get_by_role("option")).to_contain_text("D-2")
    # 実行（同じ URL を別のタブで開く）
    other = page.context.new_page()
    other.goto(page.url)
    # 検証
    expect(other.get_by_role("combobox", name="検索キーワード")).to_have_value("画面の幅")
    expect(_dialog(other).get_by_role("option")).to_contain_text("D-2")
    # 実行（項目を開いてから戻る）
    _dialog(page).get_by_role("option").click()
    page.wait_for_url("**/w/*/?tab=decisions&id=D-2")
    page.go_back()
    # 検証
    expect(field).to_have_value("画面の幅")
    assert _search(page) == "?tab=tasks&search=1&q=画面の幅"


def test_result_scroll_when_arrow(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """上下の矢印を押すたびに、選択中の候補・項目の全体と、見出しの直後の行ではその見出しを、一覧の表示範囲に入れる（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_overflow_items(make_item)), OVERFLOW_SEARCH)
    expect(_dialog(page).get_by_role("option")).to_have_count(OPTION_COUNT)
    # 実行（最後の項目まで下へ移る）
    hidden_down = _press_and_list_hidden(page, "ArrowDown", MOVES_TO_LAST)
    last, _ = _selected_overflow(page)
    # 実行（先頭の候補まで上へ戻る）
    hidden_up = _press_and_list_hidden(page, "ArrowUp", MOVES_TO_LAST)
    first, _ = _selected_overflow(page)
    # 検証
    assert (hidden_down, hidden_up) == ([], [])
    assert (last, first) == ("search-hit-T-59", "search-filter-tags-保存先1")
    assert as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT))) == 0
    expect(page.get_by_role("combobox", name="検索キーワード")).to_be_focused()


@pytest.mark.parametrize(
    ("moves", "scrolled_top", "key", "selected"),
    [
        pytest.param(0, 900, "ArrowUp", "search-filter-tags-保存先1", id="first"),
        pytest.param(MOVES_TO_LAST, 0, "ArrowDown", "search-hit-T-59", id="last"),
    ],
)
def test_result_scroll_when_edge(
    write_preview: WritePreview,
    make_item: MakeItem,
    page: Page,
    moves: int,
    scrolled_top: int,
    key: str,
    selected: str,
) -> None:
    """端の行が見えない位置へスクロールした後に、選択が変わらない向きの矢印を押しても、選択中の行を表示範囲に入れる（正常系）。"""
    # 準備（端の行を選択し、その行が見えない位置へスクロールする）
    open_spa(page, write_preview(*_overflow_items(make_item)), OVERFLOW_SEARCH)
    expect(_dialog(page).get_by_role("option")).to_have_count(OPTION_COUNT)
    _press_and_list_hidden(page, "ArrowDown", moves)
    assert as_float(cast("object", page.evaluate(SET_SCROLL_SCRIPT, scrolled_top))) == scrolled_top
    assert _selected_overflow(page)[1] > SCROLL_TOLERANCE_PX
    # 実行
    hidden = _press_and_list_hidden(page, key, 1)
    # 検証
    assert hidden == []
    assert _selected_overflow(page)[0] == selected


def test_result_scroll_when_query_changed(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """一覧をスクロールした後に検索の言葉を変えると、選択を先頭の行に戻し、見出しと先頭の行を表示範囲に入れる（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_overflow_items(make_item)), OVERFLOW_SEARCH)
    expect(_dialog(page).get_by_role("option")).to_have_count(OPTION_COUNT)
    _press_and_list_hidden(page, "ArrowDown", 40)
    assert as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT))) > 0
    # 実行（候補が無くなり、項目のみが残る言葉に変える）
    page.keyboard.type("の")
    # 検証
    expect(_dialog(page).get_by_role("option")).to_have_count(HIT_COUNT)
    assert as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT))) == 0
    option_id, overflow = _selected_overflow(page)
    assert option_id == "search-hit-T-1"
    assert overflow <= SCROLL_TOLERANCE_PX


def test_result_scroll_when_rerendered(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """記録の書き換えの通知で再描画しても、利用者がスクロールした位置を変えない（正常系）。"""
    # 準備
    root = make_workspace(*_overflow_items(make_item))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), OVERFLOW_SEARCH)
    expect(_dialog(page).get_by_role("option")).to_have_count(OPTION_COUNT)
    assert as_float(cast("object", page.evaluate(SET_SCROLL_SCRIPT, 900))) == 900
    # 実行（入力欄にフォーカスがある間は再描画を保留するため、入力欄から離れて記録を書き換える）
    page.get_by_role("button", name="検索を閉じる").focus()
    updated = write_tool(call_tool, "update", workspace=str(root), id="T-59", item={"title": "保存先の整理（書き換え後）"})
    assert updated.is_error is False, updated.text
    # 検証
    expect(_dialog(page).get_by_role("option").last).to_contain_text("保存先の整理（書き換え後）", timeout=RERENDER_TIMEOUT_MS)
    assert as_float(cast("object", page.evaluate(SCROLL_TOP_SCRIPT))) == 900


def test_result_scrollable_region(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """一覧の高さに収まらない件数の結果でも、キーボードで移動できないスクロール領域の違反を出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_overflow_items(make_item)), OVERFLOW_SEARCH)
    expect(_dialog(page).get_by_role("option")).to_have_count(OPTION_COUNT)
    # 検証（一覧がスクロールできる状態で確認する）
    assert as_float(cast("object", page.evaluate(SET_SCROLL_SCRIPT, 900))) == 900
    assert axe_rule_results(page, '[role="dialog"]', "scrollable-region-focusable")["violations"] == []


def test_result_kind_label_when_long_title(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """折り返す長いタイトルの行でも、種類の札を折り返さない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="保存先の整理"),
        make_item("T-2", title="保存先の整理について、とても長いタイトルのとても長いタイトルのとても長いタイトルのとても長いタイトルのとても長いタイトルの作業"),
    )
    # 実行
    open_spa(page, url, "?search=1&q=%E4%BF%9D%E5%AD%98%E5%85%88")
    options = _dialog(page).get_by_role("option")
    expect(options.filter(has_text="T-2")).to_be_visible()
    # 書体を読み込むと札の幅が変わるため、配置が決まるまで待つ
    wait_layout_settled(page)
    # 検証
    short = options.filter(has_text="T-1").get_by_text("タスク", exact=True).bounding_box()
    long = options.filter(has_text="T-2").get_by_text("タスク", exact=True).bounding_box()
    assert short is not None
    assert long is not None
    assert (long["width"], long["height"]) == (short["width"], short["height"])
