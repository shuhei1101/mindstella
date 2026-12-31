"""部品設計『項目のカード.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

from json_values import as_dict, as_float, as_str
from preview_clock_helpers import DATED_ITEMS_TODAY

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# カードの右端・下端からマーカーまでの許可する差（パディング分。px）
EDGE_TOLERANCE_PX = 12

# 星を中身の外枠の右上からはみ出させる量（`-right-0.5`。mdmark のカードのパディングの中に収まる。px）
STAR_OVERHANG_PX = 2

# 部品設計の状態
STATES = (
    "shared-itemcard--selectable-tags",
    "shared-itemcard--selectable-tags-selected",
    "shared-itemcard--default",
    "shared-itemcard--with-comments",
    "shared-itemcard--selected-with-comments",
    "shared-itemcard--dates",
    "shared-itemcard--dates-narrow",
    "shared-itemcard--title-id-markers",
    "shared-itemcard--favorite-off",
    "shared-itemcard--favorite-on",
    "shared-itemcard--favorite-long-title",
    "shared-itemcard--chosen",
    "shared-itemcard--chosen-with-comments",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_selectable_tags(open_story: OpenStory) -> None:
    """外枠は div で、タイトルをボタンにせず、タグのボタンだけを入れ子にせず並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--selectable-tags")
    card = page.locator("div[data-card='T-1']")
    # 検証
    expect(card.locator("[data-id='T-1']")).to_have_text("絞り込みの条件をタブの保存領域に残す")
    expect(card.locator("button[data-tag]")).to_have_count(3)
    expect(card.locator("button")).to_have_count(3)
    expect(card.get_by_role("button", name="タグ「保存」で絞り込む")).to_be_visible()
    assert page.locator("button button").count() == 0


def test_selectable_tags_selected(open_story: OpenStory) -> None:
    """開いている項目の mdmark のカードに aria-current を付け、タグを押せるまま残す（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--selectable-tags-selected")
    card = page.locator("div[data-card='T-1']")
    # 検証
    expect(page.locator("li.mdmark-view-card[data-key='T-1']")).to_have_attribute("aria-current", "true")
    expect(card.locator("button[data-tag]")).to_have_count(3)


def test_default(open_story: OpenStory) -> None:
    """onSelectTag を指定しないカードはタグを並べない（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--default")
    card = page.locator("div[data-card='T-1']")
    # 検証
    expect(card.locator("[data-id='T-1']")).to_be_visible()
    expect(card.locator("[data-tag]")).to_have_count(0)


def _mark_box(page_card: Locator) -> dict[str, float]:
    """カードとコメントのマーカーの位置を返却する（マーカーの右端・下端とカードの右端・下端の差、ID の行の下端）。"""
    return cast("dict[str, float]", cast("object", page_card.evaluate(
        """(card) => {
            const box = card.getBoundingClientRect();
            const mark = card.querySelector('[title^="コメント"]').getBoundingClientRect();
            const idRow = [...card.querySelectorAll('span')].find((span) => span.textContent === card.dataset.card).getBoundingClientRect();
            return {right: box.right - mark.right, bottom: box.bottom - mark.bottom, markTop: mark.top, idBottom: idRow.bottom};
        }"""
    )))


def test_with_comments(open_story: OpenStory) -> None:
    """コメントのマーカーをカードの一番下の行の右に配置し、ID の行には配置しない（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--with-comments")
    card = page.locator("div[data-card='T-1']")
    # 検証
    expect(card.get_by_title("コメント 3 件")).to_be_visible()
    box = _mark_box(card)
    assert box["markTop"] >= box["idBottom"]
    assert box["right"] <= EDGE_TOLERANCE_PX
    assert box["bottom"] <= EDGE_TOLERANCE_PX


def test_selected_with_comments(open_story: OpenStory) -> None:
    """選択中の mdmark のカードは枠の色がほかのカードと違い、右下のコメントのマーカーの色は変えない（正常系）。"""
    # 準備
    plain = open_story("shared-itemcard--with-comments")
    plain_mark = _mark_color(plain.locator("div[data-card='T-1']"))
    other = open_story("shared-itemcard--title-id-markers")
    other_border = _border_color(other.locator("li.mdmark-view-card"))
    # 実行
    page = open_story("shared-itemcard--selected-with-comments")
    selected = page.locator("li.mdmark-view-card[data-key='T-1']")
    # 検証
    expect(selected).to_have_attribute("aria-current", "true")
    assert _border_color(selected) != other_border
    assert _mark_color(page.locator("div[data-card='T-1']")) == plain_mark


def test_chosen(open_story: OpenStory) -> None:
    """案を選んだ検討事項のカード。右下に案の選択のマーカーを配置する（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--chosen")
    card = page.locator("div[data-card='T-1']")
    # 検証
    mark = card.get_by_title("案を選択済み")
    expect(mark).to_be_visible()
    expect(card.get_by_title("コメント", exact=False)).to_have_count(0)
    edges = as_dict(cast("object", mark.evaluate(
        """(mark) => {
            const card = mark.closest('[data-card]').getBoundingClientRect();
            const box = mark.getBoundingClientRect();
            return {right: card.right - box.right, bottom: card.bottom - box.bottom};
        }"""
    )))
    assert as_float(edges["right"]) <= EDGE_TOLERANCE_PX
    assert as_float(edges["bottom"]) <= EDGE_TOLERANCE_PX


def test_chosen_with_comments(open_story: OpenStory) -> None:
    """案を選び、コメントがあるカード。案の選択のマーカーをコメントのマーカーの前に同じ高さで並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--chosen-with-comments")
    card = page.locator("div[data-card='T-1']")
    choice = card.get_by_title("案を選択済み").bounding_box()
    comments = card.get_by_title("コメント 3 件").bounding_box()
    # 検証
    assert choice is not None
    assert comments is not None
    assert choice["x"] + choice["width"] <= comments["x"]
    assert abs(choice["height"] - comments["height"]) <= 1
    assert abs(choice["y"] - comments["y"]) <= 1


def _mark_color(card: Locator) -> str:
    """カードのコメントのマーカーの縁・面の色を返却する。"""
    return as_str(cast("object", card.evaluate(
        """(card) => {
            const mark = getComputedStyle(card.querySelector('[title^="コメント"]'));
            return `${mark.borderTopColor} ${mark.backgroundColor}`;
        }"""
    )))


def _border_color(card: Locator) -> str:
    """mdmark のカードの枠の色を返却する。"""
    return as_str(cast("object", card.evaluate("(card) => getComputedStyle(card).borderTopColor")))


def test_dates(page: Page, open_story: OpenStory) -> None:
    """種類・状態の文字の行の次に「作成 {日時}」「更新 {日時}」を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_story("shared-itemcard--dates")
    dates = page.locator("[data-part='item-dates'] > span")
    # 検証
    expect(dates).to_have_text(["作成 11/02 10:15", "更新 11/20 18:40"])


def test_dates_narrow(open_story: OpenStory) -> None:
    """列の幅 240px。日時は組ごとに折り返し、カードの外へはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--dates-narrow")
    card = page.locator("[data-card]").first
    dates = page.locator("[data-part='item-dates']")
    # 検証
    card_box = card.bounding_box()
    dates_box = dates.bounding_box()
    assert card_box is not None
    assert dates_box is not None
    assert dates_box["x"] + dates_box["width"] <= card_box["x"] + card_box["width"] + 1


# 見本の記録の D-1 のツールチップに出る文字（タイトル・ID・種類・状態）
D1_TIP_TEXTS = ("保存先の決め方", "D-1", "検討事項", "未決定")


def test_title_id_markers(open_story: OpenStory) -> None:
    """タイトルと関係する項目のタイトルの中の記録にある D-1 をマーカーにし、D-99 は文字のまま、カードの中にリンクを増やさない（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--title-id-markers")
    card = page.locator("div[data-card]")
    title = card.locator("[data-id]")
    # 検証
    expect(title.locator("[data-record-id='D-1']")).to_have_text("D-1")
    expect(title.locator("[data-record-id='D-99']")).to_have_count(0)
    expect(card.locator("a")).to_have_count(0)
    expect(card.locator(":scope > span:not([data-id]) [data-record-id='D-1']")).to_have_count(1)
    described = (title.get_attribute("aria-describedby") or "").split()
    expect(page.locator(f"#{described[0]}")).to_contain_text("保存先の決め方（D-1）")


# ホバーで出すツールチップの待ちが、並列で回すと負荷で上限を超えることがあるため直列で実行する
@pytest.mark.serial_integration
@pytest.mark.parametrize("viewport", [{"width": 1280, "height": 800}, {"width": 390, "height": 844}])
def test_title_id_marker_hover(open_story: OpenStory, viewport: ViewportSize) -> None:
    """タイトルの D-1 のマーカーに乗せると、D-1 のツールチップを出す（正常系）。"""
    # 準備
    page = open_story("shared-itemcard--title-id-markers")
    page.set_viewport_size(viewport)
    # 実行
    page.locator("[data-id] [data-record-id='D-1']").hover()
    # 検証
    tip = page.locator(".term-tip")
    expect(tip).to_be_visible()
    for text in D1_TIP_TEXTS:
        expect(tip).to_contain_text(text)


def test_title_id_marker_focus(open_story: OpenStory) -> None:
    """mdmark のカードに Tab でフォーカスすると、タイトルの中の D-1 のツールチップを出す（正常系）。"""
    # 準備
    page = open_story("shared-itemcard--title-id-markers")
    # mdmark のボードの帯（スクロールできる領域）が、カードの前の Tab の止まり先になる
    page.locator("div.mdmark-view-board").focus()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.locator("li.mdmark-view-card")).to_be_focused()
    expect(page.locator(".term-tip")).to_contain_text("保存先の決め方")


@pytest.mark.parametrize(
    ("state", "pressed"),
    [
        pytest.param("shared-itemcard--favorite-off", "false", id="off"),
        pytest.param("shared-itemcard--favorite-on", "true", id="on"),
    ],
)
def test_favorite(open_story: OpenStory, state: str, pressed: str) -> None:
    """カードの右上に星を出し、登録しているかを aria-pressed で示す（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    card = page.locator("[data-card]").first
    star = card.locator("[data-favorite]")
    expect(star).to_have_attribute("aria-pressed", pressed)
    card_box = card.bounding_box()
    star_box = star.bounding_box()
    assert card_box is not None
    assert star_box is not None
    assert star_box["x"] + star_box["width"] <= card_box["x"] + card_box["width"] + STAR_OVERHANG_PX
    assert star_box["x"] > card_box["x"] + card_box["width"] / 2
    assert star_box["y"] - card_box["y"] < star_box["height"]


def test_favorite_long_title(open_story: OpenStory) -> None:
    """長いタイトルは星と重ならずに折り返す（正常系）。"""
    # 準備・実行
    page = open_story("shared-itemcard--favorite-long-title")
    # 検証
    card = page.locator("[data-card]").first
    title = card.locator("[data-id]").bounding_box()
    star = card.locator("[data-favorite]").bounding_box()
    assert title is not None
    assert star is not None
    assert title["x"] + title["width"] <= star["x"] + 1
