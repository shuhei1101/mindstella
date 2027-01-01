"""部品設計『レビュー中のコメントの一覧.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from playwright.sync_api import FloatRect, Locator, Page, ViewportSize, expect

from json_values import as_float

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 位置と大きさを比べるときに許可する誤差（ピクセル。小数の丸め）
POSITION_TOLERANCE_PX = 1

# 行の「修正」「削除」のボタンの幅（ピクセル）
ROW_BUTTON_WIDTH_PX = 32

# 畳んだ本文の行の数の上限（高さ ÷ 行の高さ。小数の丸めの余裕を含む）
MAX_FOLDED_LINES = 5.5

# 行の「修正」「削除」の読み上げの名前
EDIT = "D-1 へのコメントを修正"
REMOVE = "D-1 へのコメントを削除"

# 新しい順に並べた 3 件の本文
NEWEST_BODIES = ["T-1 と同じ時期に決める", "この根拠の出典も記載してほしい", "比較する案を、もう 1 つ追加してほしい"]

# 要素の高さが、行の高さの何行分かを返却する
LINES_JS = "(element) => element.getBoundingClientRect().height / parseFloat(getComputedStyle(element).lineHeight)"

# 全ての行の幅のうち、最小と最大の差を返却する
ROW_WIDTH_SPREAD_JS = "(rows) => { const widths = rows.map((row) => row.getBoundingClientRect().width); return Math.max(...widths) - Math.min(...widths); }"


def _rows(page: Page) -> Locator:
    """一覧の行を返却する。"""
    return page.get_by_role("listitem")


def _heading(page: Page) -> Locator:
    """一覧の見出しを返却する。"""
    return page.get_by_role("heading", name="レビュー中のコメント")


def _sort_button(page: Page, order: str) -> Locator:
    """並びの切り替えのボタンを返却する。"""
    return page.get_by_role("button", name=f"コメントの並び: {order}")


def _box(locator: Locator) -> FloatRect:
    """要素の矩形を返却する。"""
    box = locator.bounding_box()
    assert box is not None
    return box


def test_empty(open_story: OpenStory) -> None:
    """0 件。見出しと「レビュー中のコメントはありません。」を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--empty")
    # 検証
    expect(_heading(page)).to_be_visible()
    expect(page.get_by_text("レビュー中のコメントはありません。")).to_be_visible()
    expect(_rows(page)).to_have_count(0)


def test_one(open_story: OpenStory) -> None:
    """1 件。行に「修正」「削除」を出し、並びの切り替えを出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--one")
    # 検証
    expect(_rows(page)).to_have_count(1)
    expect(_rows(page)).to_contain_text("比較する案を、もう 1 つ追加してほしい")
    expect(page.get_by_role("button", name=EDIT)).to_have_attribute("data-tooltip", "修正")
    expect(page.get_by_role("button", name=REMOVE)).to_have_attribute("data-tooltip", "削除")
    expect(page.get_by_role("button", name="コメントの並び")).to_have_count(0)


def test_newest(open_story: OpenStory) -> None:
    """3 件の新しい順。見出しの右に「新しい順」のボタンを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--newest")
    # 検証
    expect(_rows(page)).to_contain_text(NEWEST_BODIES)
    expect(_sort_button(page, "新しい順")).to_have_text("新しい順")
    heading, button = _box(_heading(page)), _box(_sort_button(page, "新しい順"))
    assert button["x"] >= heading["x"] + heading["width"] - POSITION_TOLERANCE_PX


def test_oldest(open_story: OpenStory) -> None:
    """「新しい順」を押した。古い順に並べ替え、ボタンを「古い順」にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--oldest")
    assert_play_succeeded(page)
    # 検証
    expect(_rows(page)).to_contain_text(["比較する案を、もう 1 つ追加してほしい", "この根拠の出典も記載してほしい", "T-1 と同じ時期に決める"])
    expect(_sort_button(page, "古い順")).to_have_text("古い順")


def test_editing(open_story: OpenStory) -> None:
    """1 行を書き換えている。本文の代わりに入力欄を出し、その行に「修正」「削除」を出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--editing")
    assert_play_succeeded(page)
    # 検証
    expect(page.get_by_role("textbox", name="D-1 へのコメントの本文")).to_have_value("比較する案を、もう 1 つ追加してほしい")
    expect(page.get_by_role("button", name=EDIT)).to_have_count(0)
    expect(page.get_by_role("button", name=REMOVE)).to_have_count(0)


def test_editing_when_escape(open_story: OpenStory) -> None:
    """書き換えを Esc で閉じると、本文の表示に戻し、その行の「修正」へフォーカスを移す（正常系）。"""
    # 準備
    page = open_story("shared-detailreviewcomments--editing")
    assert_play_succeeded(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.get_by_role("button", name=EDIT)).to_be_focused()
    expect(page.get_by_role("textbox")).to_have_count(0)


def test_removed(open_story: OpenStory) -> None:
    """1 行を削除した。元の場所に「コメントを削除しました。」を状態として出し、「元に戻す」へフォーカスを移す（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--removed")
    assert_play_succeeded(page)
    # 検証
    expect(_rows(page)).to_have_count(1)
    expect(_rows(page).get_by_role("status")).to_have_text("コメントを削除しました。")
    expect(_rows(page).get_by_role("button", name="元に戻す")).to_be_focused()


def test_long_body(open_story: OpenStory) -> None:
    """上限の無い本文（30000 文字）。5 行まで畳み、「続きを表示」を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--long-body")
    more = page.get_by_role("button", name="D-1 へのコメントの続きを表示")
    # 検証
    expect(more).to_have_text("続きを表示")
    expect(more).to_have_attribute("aria-expanded", "false")
    assert as_float(cast("object", _rows(page).locator("[data-folded]").evaluate(LINES_JS))) <= MAX_FOLDED_LINES


def test_long_location(open_story: OpenStory) -> None:
    """長い箇所の名前。箇所を折り返して行の中に収め、「修正」「削除」を縮めない（正常系）。"""
    # 準備・実行
    page = open_story("shared-detailreviewcomments--long-location")
    location = page.get_by_text("切れ目の無い長い値の名前")
    # 検証
    expect(location).to_be_visible()
    assert as_float(cast("object", location.evaluate(LINES_JS))) >= 2
    edit, remove, row = _box(page.get_by_role("button", name=EDIT)), _box(page.get_by_role("button", name=REMOVE)), _box(_rows(page))
    assert abs(edit["width"] - ROW_BUTTON_WIDTH_PX) <= POSITION_TOLERANCE_PX
    assert abs(remove["width"] - ROW_BUTTON_WIDTH_PX) <= POSITION_TOLERANCE_PX
    assert remove["x"] + remove["width"] <= row["x"] + row["width"] + POSITION_TOLERANCE_PX
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_many_items(open_story: OpenStory) -> None:
    """100 件。全ての行を並べ、見出しと行の幅を 3 件のときから変えない（正常系）。"""
    # 準備
    page = open_story("shared-detailreviewcomments--newest")
    expect(_rows(page)).to_have_count(3)
    few_heading, few_row = _box(_heading(page)), _box(_rows(page).first)
    # 実行
    page = open_story("shared-detailreviewcomments--many-items")
    # 検証
    expect(_rows(page)).to_have_count(100)
    expect(_rows(page).first).to_contain_text("100 件目のコメント")
    assert abs(_box(_heading(page))["width"] - few_heading["width"]) <= POSITION_TOLERANCE_PX
    assert abs(_box(_rows(page).first)["width"] - few_row["width"]) <= POSITION_TOLERANCE_PX
    assert as_float(cast("object", _rows(page).evaluate_all(ROW_WIDTH_SPREAD_JS))) <= POSITION_TOLERANCE_PX


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px の 3 件。行の中身とボタンが幅に収まる（正常系）。"""
    # 準備
    page = open_story("shared-detailreviewcomments--narrow")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    expect(_rows(page)).to_contain_text(NEWEST_BODIES)
    row, remove = _box(_rows(page).first), _box(page.get_by_role("button", name=REMOVE).first)
    assert remove["x"] + remove["width"] <= row["x"] + row["width"] + POSITION_TOLERANCE_PX
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
