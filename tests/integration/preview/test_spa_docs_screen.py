"""画面設計『資料.tsx』と『外部.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect
from preview_edit_helpers import edit_edits, edit_items
from preview_favorites_helpers import (
    assert_card_star_toggles,
    assert_favorites_only_chip,
    assert_star_column,
    seed_favorites,
    seed_prefs,
)
from preview_focus_helpers import (
    CLOSE_WAYS,
    CloseWay,
    assert_add_focus_returns,
    assert_filter_focus_returns,
)
from preview_library_helpers import assert_board_loading, assert_board_unavailable
from preview_list_scroll_helpers import (
    BOARD_AREA,
    BOARD_SIZE,
    CARDS_AREA,
    FEW_TAG,
    LAPTOP_SIZE,
    MANY_ITEMS,
    PHONE_SIZE,
    STACKED_SIZE,
    TABLE_AREA,
    TABLET_SIZE,
    assert_not_scrollable_sideways,
    assert_same_board_bottom,
    assert_scrolls_sideways,
    assert_scrolls_to_last,
)
from preview_locate_helpers import (
    LOCATE_ITEMS,
    LOCATED_NUMBER,
    WIDE_SIZE,
    assert_moves_from_located,
)
from preview_pager_helpers import (
    CARDS,
    PAGE_SIZE,
    PAGER_SIZE,
    TABLE_ROWS,
    TWO_PAGES,
    assert_board_pager_turns,
    assert_page_retained,
    assert_pager_kept_at_bottom,
    assert_pager_turns,
    expect_page_params,
    many_items,
    numbered_ids,
    pager,
)
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import open_spa

from external_source_fixtures import EXT_HTML_NAME, EXT_HTML_PATH, external_item
from preview_clock_helpers import DATED_ITEMS_TODAY

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview

    from workspace_fixtures import MakeEdit, MakeItem


def test_cards_in_id_order(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """既定はカードで、「並べ替え」の「連番」を選ぶと連番の順に並べる（正常系）。"""
    url = write_preview(make_item("A-2", title="後の資料"), make_item("A-1", title="先の資料"))
    open_spa(page, url, "?tab=docs&sort=id")
    expect(page.get_by_role("heading", level=2)).to_have_text(["先の資料", "後の資料"])


def test_board_and_table(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは状態の列、表は形式の列を持つ（正常系）。"""
    url = write_preview(make_item("A-1", title="普通の資料", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": "本文"})
    open_spa(page, url, "?tab=docs&view=board")
    expect(page.locator("[data-id='A-1']")).to_be_visible()
    open_spa(page, url, "?tab=docs&view=table")
    expect(page.get_by_role("cell", name="MD", exact=True)).to_be_visible()


# ─── 画面設計の要素の確認項目 ───


def test_topbar_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """トップバーを常に出し、資料のタブを開いている（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    # 検証
    expect(page.get_by_role("link", name="資料")).to_have_attribute("aria-current", "page")


def test_view_switch_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示形式の切り替えを常に出し、カード・ボード・表の順に並べ、既定はカード（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["カード", "ボード", "表"])
    expect(group.get_by_role("button", name="カード")).to_have_attribute("aria-pressed", "true")


@pytest.mark.parametrize("view", ["cards", "board"])
def test_chips_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """条件のチップは、カード・ボードで値を選んだ条件があるときに出す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", status="完成"), make_item("A-2", status="下書き"))
    open_spa(page, url, f"?tab=docs&view={view}")
    expect(page.get_by_role("button", name="すべて解除")).to_have_count(0)
    # 実行
    open_spa(page, url, f"?tab=docs&view={view}&f.status=完成")
    # 検証
    expect(page.get_by_role("button", name="状態: 完成 の条件を解除")).to_be_visible()


def test_cards_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示形式がカードのときは資料のカードを出し、表とボードを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1", title="カードの資料")), "?tab=docs&view=cards")
    # 検証
    expect(page.locator("button[data-id='A-1']")).to_contain_text("カードの資料")
    expect(page.get_by_role("table")).to_have_count(0)
    expect(page.get_by_role("list", name="下書き")).to_have_count(0)


def test_table_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示形式が表のときは表を出す（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1", title="表の資料")), "?tab=docs&view=table")
    # 検証
    expect(page.get_by_role("table")).to_be_visible()
    expect(page.locator("tr[data-id='A-1']")).to_contain_text("表の資料")


def test_board_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示形式がボードのときは状態の列のボードを出し、表を出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1", status="下書き")), "?tab=docs&view=board")
    # 検証
    expect(page.get_by_role("list", name="下書き")).to_contain_text("A-1の題")
    expect(page.get_by_role("table")).to_have_count(0)


@pytest.mark.parametrize("view", ["cards", "board"])
def test_diff_mark_visible(page: Page, write_history_preview: WriteReviewPreview, view: str) -> None:
    """差分の表示の間、選んだ時点で追加した資料のカード・ボードに新規のマーカーを出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, f"?tab=docs&view={view}")
    expect(page.locator("[data-card='A-1'] [title=新規]")).to_have_count(0)
    # 実行
    open_spa(page, url, f"?tab=docs&view={view}&diff=V-1")
    # 検証
    expect(page.locator("[data-card='A-1'] [title=新規]")).to_have_count(1)


def test_drawer_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """絞り込みのドロワーはトップバーの絞り込みのボタンを押したときに出す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    expect(page.get_by_role("dialog", name="絞り込み")).to_have_count(0)
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    # 検証
    expect(page.get_by_role("dialog", name="絞り込み")).to_be_visible()


def test_drawer_initial_value(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """絞り込みのドロワーは、URL の `f.{列}` の条件を選んだ状態で開く（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", status="完成"), make_item("A-2", status="下書き"))
    open_spa(page, url, "?tab=docs&f.status=完成")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.get_by_role("checkbox", name="完成")).to_be_checked()
    expect(dialog.get_by_role("checkbox", checked=True)).to_have_count(1)


def test_region_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """画面の領域を常に出し、見出しを「資料」にする（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    # 検証
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_have_text("資料")


@pytest.mark.parametrize(
    ("view", "size", "area", "last"),
    [
        pytest.param("cards", BOARD_SIZE, CARDS_AREA, "[data-card='A-41']", id="cards"),
        pytest.param("cards", STACKED_SIZE, CARDS_AREA, "[data-card='A-41']", id="cards_narrow"),
        pytest.param("board", BOARD_SIZE, BOARD_AREA, "[data-card='A-40']", id="board"),
        pytest.param("board", LAPTOP_SIZE, BOARD_AREA, "[data-card='A-40']", id="board_laptop"),
        pytest.param("board", TABLET_SIZE, BOARD_AREA, "[data-card='A-40']", id="board_tablet"),
        pytest.param("board", STACKED_SIZE, BOARD_AREA, "[data-card='A-41']", id="board_stacked"),
        pytest.param("board", PHONE_SIZE, BOARD_AREA, "[data-card='A-41']", id="board_phone"),
        pytest.param("table", BOARD_SIZE, TABLE_AREA, "tr[data-id='A-41'] td:first-child", id="table"),
        pytest.param("table", STACKED_SIZE, TABLE_AREA, "tr[data-id='A-41'] td:first-child", id="table_narrow"),
    ],
)
def test_region_action(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, size: ViewportSize, area: str, last: str
) -> None:
    """カード・表・ボードの上でホイールを回すと、その中だけが縦に動いて最後まで届き、下端が画面の中にある（正常系）。"""
    # 準備
    items = [make_item(f"A-{number}", status="下書き") for number in range(1, MANY_ITEMS + 1)]
    url = write_preview(*items, make_item("A-41", status="完成"))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=docs&view={view}&sort=id")
    # 実行・検証
    assert_scrolls_to_last(page, area, last)


@pytest.mark.parametrize(
    ("view", "size", "area"),
    [pytest.param("board", BOARD_SIZE, BOARD_AREA, id="board"), pytest.param("table", STACKED_SIZE, TABLE_AREA, id="table")],
)
def test_region_action_sideways(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, size: ViewportSize, area: str
) -> None:
    """幅に収まらない表・ボードの上で横にホイールを回すと、その中だけが横に動く（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="幅に収まらない列の並びを持つ一覧", status="下書き", tags=[{"name": "画面"}]))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=docs&view={view}")
    # 実行・検証
    assert_scrolls_sideways(page, area)


@pytest.mark.parametrize("size", [pytest.param(BOARD_SIZE, id="wide"), pytest.param(STACKED_SIZE, id="stacked")])
def test_board_bottom_when_few(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize) -> None:
    """ボードの下端の位置は、カードが少ない場合も多い場合と同じになる（正常系）。"""
    # 準備
    items = [make_item(f"A-{number}", status="下書き") for number in range(1, MANY_ITEMS)]
    url = write_preview(*items, make_item(f"A-{MANY_ITEMS}", status="下書き", tags=[{"name": FEW_TAG}]))
    page.set_viewport_size(size)
    # 実行・検証
    assert_same_board_bottom(page, lambda search: open_spa(page, url, f"?tab=docs&view=board{search}"), "A")


def test_board_stacked(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """要素の幅が 720px 以下のボードは、列を縦に 1 列に並べて横にスクロールしない（正常系）。"""
    # 準備・実行
    page.set_viewport_size(STACKED_SIZE)
    open_spa(page, write_preview(make_item("A-1", status="下書き")), "?tab=docs&view=board")
    # 検証
    expect(page.locator(BOARD_AREA)).to_have_class(re.compile(r"\bis-stacked\b"))
    assert_not_scrollable_sideways(page, BOARD_AREA)


@pytest.mark.parametrize("view", ["cards", "board"])
def test_comment_mark_visible(page: Page, write_commented_preview: WriteReviewPreview, view: str) -> None:
    """レビュー中のコメントがある資料のカード・ボードにだけ、コメントのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_commented_preview()
    open_spa(page, url, f"?tab=docs&view={view}")
    # 検証
    expect(page.locator("[data-card='A-1'] [title='コメント 1 件']")).to_have_count(1)
    expect(page.locator("[data-card='A-2'] [title='コメント 1 件']")).to_have_count(1)


def test_removed_band_visible(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """選んだ時点で資料を削除したときだけ削除した項目のバーを出す（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=docs&diff=V-1")
    expect(page.get_by_role("region", name="この時点で削除した項目")).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=docs&diff=V-2")
    # 検証
    expect(page.get_by_role("region", name="この時点で削除した項目").get_by_role("listitem")).to_contain_text(["A-3"])


@pytest.mark.parametrize("view", ["cards", "board"])
def test_withdrawn_badge_visible(page: Page, write_removed_preview: WriteReviewPreview, view: str) -> None:
    """取り下げた資料のカード・ボードにだけ、差分の表示によらず取り下げの札を出す（正常系）。"""
    # 準備・実行
    url, _ = write_removed_preview()
    open_spa(page, url, f"?tab=docs&view={view}")
    # 検証
    expect(page.locator("[data-card='A-2']")).to_contain_text("取り下げ")
    expect(page.locator("[data-card='A-1']")).not_to_contain_text("取り下げ")


@pytest.mark.parametrize(("view", "body", "badge"), [("cards", "A-1.mark.md", "MD"), ("cards", "A-1.html", "HTML"), ("board", "A-1.mark.md", "MD")])
def test_format_badge_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, body: str, badge: str) -> None:
    """本文を持つ資料のカード・ボードに、本文の形式の札（`MD` / `HTML`）を出す（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1", body=f"../docs/{body}"), bodies={body: "本文"})
    open_spa(page, url, f"?tab=docs&view={view}")
    # 検証
    expect(page.locator("[data-card='A-1']").get_by_text(badge, exact=True)).to_be_visible()


def test_add_button_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """項目を追加のボタンはアイコンだけで、読み上げの名前に種類を持ち、ツールチップは「項目追加」（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    # 検証
    expect(page.get_by_role("button", name="資料の項目を追加")).to_have_attribute("data-tooltip", "項目追加")


def test_add_button_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """項目を追加は差分の表示をしていないときだけ出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=docs")
    expect(page.get_by_role("button", name="資料の項目を追加")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=docs&diff=V-1")
    # 検証
    expect(page.get_by_role("button", name="資料の項目を追加")).to_have_count(0)


def test_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集がある資料にだけ、一覧の保存待ちのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(*edit_items(make_item, "A"), make_item("A-4", title="触らない資料"), edits=edit_edits(make_edit, "A"))
    open_spa(page, url, "?tab=docs&view=cards")
    # 検証
    expect(page.locator("[data-card='A-1']")).to_contain_text("保存待ち")
    expect(page.locator("[data-card='A-2']")).to_contain_text("保存で削除")
    expect(page.locator("[data-card='A-4']")).not_to_contain_text("保存")


def test_added_items_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """資料の `item-add` が保存待ちにあるときは、追加する項目を出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(
        make_item("A-1"),
        edits=(make_edit("E-1", target="new-1", op="item-add", key="docs", value={"title": "足す資料", "doc_type": "文書", "status": "下書き"}, before=None, base=None),),
    )
    open_spa(page, url, "?tab=docs&view=cards")
    # 検証
    expect(page.locator("[data-new-id]")).to_contain_text("足す資料")


def test_card_tags_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タグを持つ資料のカードにだけタグの並びを出す（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1", tags=[{"name": "画面", "main": True}]), make_item("A-2", tags=[]))
    open_spa(page, url, "?tab=docs&view=cards")
    # 検証
    expect(page.locator("[data-card='A-1']").get_by_role("button", name="タグ「画面」で絞り込む（主題）")).to_be_visible()
    expect(page.locator("[data-card='A-2'] [data-tag]")).to_have_count(0)


def _tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def test_card_tag_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料のカードは外枠が div でボタンを入れ子にせず、タグを押すと詳細を開かずに f.tags に加える（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", tags=_tags("画面")), make_item("A-2", tags=_tags("保存")))
    open_spa(page, url, "?tab=docs&view=cards")
    expect(page.locator("div[data-card='A-1'] button[data-id='A-1']")).to_be_visible()
    assert page.locator("button button").count() == 0
    # 実行
    page.locator("[data-card='A-1']").get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))
    expect(page.locator("[data-card='A-2']")).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_have_count(0)


# ─── 作成日時・更新日時と並べ替え（#186・#364） ───


def _dated(make_item: MakeItem, item_id: str, title: str, created: str, updated: str) -> dict[str, object]:
    """作成日時・更新日時を持つ資料を返却する。"""
    return make_item(item_id, title=title, created=created, updated=updated)


def _three_docs(make_item: MakeItem) -> tuple[dict[str, object], ...]:
    """更新日時が A-1 < A-3 < A-2 の 3 件の資料を返却する。"""
    return (
        _dated(make_item, "A-1", "古い資料", "2026-11-01T00:00:00+00:00", "2026-11-02T00:00:00+00:00"),
        _dated(make_item, "A-2", "新しい資料", "2026-11-03T00:00:00+00:00", "2026-11-20T00:00:00+00:00"),
        _dated(make_item, "A-3", "間の資料", "2026-11-02T00:00:00+00:00", "2026-11-10T00:00:00+00:00"),
    )


def test_cards_in_updated_order(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カードは、開いた直後は更新日時の新しい順に並び、「並べ替え」の「更新日時」が押された見た目になる（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs")
    sort = page.get_by_role("group", name="並べ替え")
    # 検証
    expect(page.get_by_role("heading", level=2)).to_have_text(["新しい資料", "間の資料", "古い資料"])
    expect(sort.get_by_role("button", name="更新日時")).to_have_attribute("aria-pressed", "true")


def test_card_sort_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「連番」を押すと連番の順になり URL に `sort=id` が入る。ブラウザの戻るで前の並びへ戻る（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs")
    sort = page.get_by_role("group", name="並べ替え")
    # 実行
    sort.get_by_role("button", name="連番").click()
    # 検証
    expect(page).to_have_url(re.compile(r"sort=id"))
    expect(page.get_by_role("heading", level=2)).to_have_text(["古い資料", "新しい資料", "間の資料"])
    # 実行（戻る）
    page.go_back()
    # 検証
    expect(page.get_by_role("heading", level=2)).to_have_text(["新しい資料", "間の資料", "古い資料"])


def test_card_sort_reverse(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """選んでいる「更新日時」をもう一度押すと古い順になり、`title` で向きを伝える（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs")
    button = page.get_by_role("group", name="並べ替え").get_by_role("button", name="更新日時")
    # 実行
    button.click()
    # 検証
    expect(page).to_have_url(re.compile(r"sort=updated"))
    expect(button).to_have_attribute("title", "更新日時（古い順）")
    expect(page.get_by_role("heading", level=2)).to_have_text(["古い資料", "間の資料", "新しい資料"])


def test_card_sort_dropped_from_table_sort(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カード・ボードで受け付けない `sort`（表の列）は無いものとして既定の並びにし、URL から除外する（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs&view=cards&sort=title")
    # 検証
    expect(page).not_to_have_url(re.compile(r"sort="))
    expect(page.get_by_role("heading", level=2)).to_have_text(["新しい資料", "間の資料", "古い資料"])


def test_card_sort_hidden_in_table(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表の表示では「並べ替え」を出さず、表に作成日時・更新日時の列を出す（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs&view=table")
    # 検証
    expect(page.get_by_role("group", name="並べ替え")).to_have_count(0)
    expect(page.get_by_role("columnheader", name=re.compile("作成日時"))).to_be_visible()
    expect(page.get_by_role("columnheader", name=re.compile("更新日時"))).to_be_visible()


@pytest.mark.parametrize("view", ["cards", "board"])
def test_card_dates_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """カードの種類・状態の行の次に「作成 {日時}」「更新 {日時}」を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_spa(page, write_preview(*_three_docs(make_item)), f"?tab=docs&view={view}")
    card = page.locator("[data-card='A-2']")
    # 検証
    expect(card.locator("[data-part='item-dates'] > span")).to_have_text(["作成 11/03 09:00", "更新 11/20 09:00"])


def test_board_sorted_in_column(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードの列の中もカードと同じ並びにする（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_three_docs(make_item)), "?tab=docs&view=board")
    column = page.get_by_role("list", name="下書き")
    # 検証
    expect(column.locator("[data-card] h2")).to_have_text(["新しい資料", "間の資料", "古い資料"])


def test_doc_card_title_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料のカードのタイトルの中の記録にある D-1 をマーカーにし、乗せるとツールチップを出し、押すとカードの詳細を開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("A-1", title=LINKED_TITLE))
    open_spa(page, url, "?tab=docs")
    card = page.locator("[data-card='A-1']")
    marker = card.locator("button[data-id] [data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(card.locator("[data-record-id='D-99'], a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, card.locator("button[data-id]"))
    marker.click()
    expect(page).to_have_url(re.compile(r"id=A-1"))


# ─── お気に入り ───


@pytest.mark.parametrize("view", ["cards", "board"])
def test_favorite_star_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """資料のカード・ボードのカードの右上の星を押すと登録・解除し、カードは開かない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="配色の比較"))
    open_spa(page, url, f"?tab=docs&view={view}")
    # 実行・検証
    assert_card_star_toggles(page, "A-1", "配色の比較")


def test_favorites_first_in_cards(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カードの一覧ではお気に入りを先頭に並べ、それぞれの中は「並べ替え」の順のまま（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="資料 1"), make_item("A-2", title="資料 2"), make_item("A-3", title="資料 3"))
    seed_favorites(url, ["A-3"])
    # 実行
    open_spa(page, url, "?tab=docs&sort=id")
    # 検証
    expect(page.get_by_role("heading", level=2)).to_have_text(["資料 3", "資料 1", "資料 2"])


def test_favorite_column_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表の一番左に「お気に入り」の列を出し、見出しで並べ替える（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2"), make_item("A-3"))
    seed_favorites(url, ["A-2"])
    open_spa(page, url, "?tab=docs&view=table")
    # 実行・検証
    assert_star_column(page, "A-2")


@pytest.mark.parametrize("view", ["cards", "board", "table"])
def test_favorites_only_chip_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """「お気に入りだけを表示する」の間は「お気に入りのみ」のチップを出し、× で解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2"))
    seed_favorites(url, ["A-1"])
    seed_prefs(page, {"favoritesOnly": True})
    open_spa(page, url, f"?tab=docs&view={view}")
    # 実行・検証
    assert_favorites_only_chip(page, "A-1", "A-2")


def test_drawer_changed_condition(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """絞り込みのドロワーの値の条件の先頭に「変更」の条件（値「未読の変更あり」）を並べる（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=docs")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.locator("fieldset:has(input[type=checkbox])").first.locator("legend")).to_contain_text("変更")
    expect(dialog.get_by_role("checkbox", name=re.compile("^未読の変更あり"))).to_be_enabled()


@pytest.mark.parametrize(
    ("view", "selector"),
    [
        pytest.param("cards", '[data-card="A-2"]', id="cards"),
        pytest.param("table", 'tr[data-id="A-2"]', id="table"),
    ],
)
def test_selected_item(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, selector: str) -> None:
    """詳細パネルで開いている資料のカード・行だけを選択中の面で示し、タイトルのボタンに aria-current を付け、閉じると解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2"))
    # 実行
    open_spa(page, url, f"?tab=docs&view={view}&id=A-2")
    # 検証
    selected = page.locator(selector)
    expect(selected).to_have_attribute("data-selected", "true")
    expect(selected.locator('button[data-id="A-2"]')).to_have_attribute("aria-current", "true")
    expect(page.locator('button[data-id="A-1"][aria-current="true"]')).to_have_count(0)
    # 実行
    page.get_by_role("complementary", name="詳細").get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(selected).not_to_have_attribute("data-selected", "true")


def test_selected_item_when_board(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードでは詳細パネルで開いている資料の mdmark のカードだけに aria-current を付け、閉じると解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2"))
    # 実行
    open_spa(page, url, "?tab=docs&view=board&id=A-2")
    # 検証
    selected = page.locator('li.mdmark-view-card[data-key="A-2"]')
    expect(selected).to_have_attribute("aria-current", "true")
    expect(page.locator('li.mdmark-view-card[aria-current="true"]')).to_have_count(1)
    # 実行
    page.get_by_role("complementary", name="詳細").get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(selected).not_to_have_attribute("aria-current", "true")


# ─── 外部の資料（画面設計『外部』） ───

# 外部の資料が 1 件も無い場合の文言（画面設計『外部』の「外部の資料が無い表示」）
NO_EXTERNAL_TEXT = "外部の資料はありません。MindStella のセッションに、ほかのリポジトリの文書を資料として登録するよう依頼すると、ここに並びます。"


def test_external_hidden_in_docs(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料のタブはワークスペースで作った資料のみを並べ、表に配信元の列を出さない（正常系。画面設計『資料』）。"""
    # 準備
    url = write_preview(external_item("A-1"), make_item("A-2", title="作った資料"))
    # 実行
    open_spa(page, url, "?tab=docs")
    # 検証
    expect(page.locator("[data-card='A-2']")).to_be_visible()
    expect(page.locator("[data-card='A-1']")).to_have_count(0)
    open_spa(page, url, "?tab=docs&view=table")
    expect(page.get_by_role("row").filter(has_text="作った資料")).to_be_visible()
    expect(page.get_by_role("columnheader", name="配信元")).to_have_count(0)


def test_external_topbar_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """トップバーの資料の右に「外部」タブを並べて開いている画面にし、資料と外部でそれぞれの件数を出す（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(external_item("A-1"), make_item("A-2")), "?tab=external")
    tabs = page.get_by_role("navigation", name="項目の種類").get_by_role("link")
    keys = [tabs.nth(index).get_attribute("data-tab") for index in range(tabs.count())]
    docs_at = keys.index("docs")
    # 検証
    assert keys[docs_at + 1] == "external"
    expect(page.locator("[data-tab='external']")).to_have_attribute("aria-current", "page")
    expect(page.locator("[data-tab='external']")).to_have_text(re.compile(r"外部\s*1"))
    expect(page.locator("[data-tab='docs']")).to_have_text(re.compile(r"資料\s*1"))


def test_external_heading_label(page: Page, write_preview: WritePreview) -> None:
    """画面の見出し（h1）は「外部」（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(external_item("A-1")), "?tab=external")
    # 検証
    expect(page.locator("main h1")).to_have_text("外部")


@pytest.mark.parametrize("items", ["one", "none"])
def test_external_view_switch_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, items: str) -> None:
    """表示形式の切り替えを外部の資料が 0 件でも出し、カード・ボード・表の順で既定はカード（正常系）。"""
    # 準備
    url = write_preview(external_item("A-1")) if items == "one" else write_preview(make_item("A-2"))
    # 実行
    open_spa(page, url, "?tab=external")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["カード", "ボード", "表"])
    expect(group.get_by_role("button", name="カード")).to_have_attribute("aria-pressed", "true")


def test_external_cards_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """外部の資料のカードに外部の資料のみを並べ、項目の追加を出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(external_item("A-1"), make_item("A-2", title="作った資料")), "?tab=external")
    # 検証
    expect(page.locator("[data-card='A-1']")).to_be_visible()
    expect(page.locator("[data-card='A-2']")).to_have_count(0)
    expect(page.get_by_role("button", name="資料の項目を追加")).to_have_count(0)


def test_external_cards_filtered_empty(page: Page, write_preview: WritePreview) -> None:
    """条件に合う外部の資料が無い場合は「該当する資料はありません。…」を出す（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(external_item("A-1")), "?tab=external&f.status=%E5%AE%8C%E6%88%90")
    # 検証
    expect(page.get_by_text("該当する資料はありません。別の条件を試してください。")).to_be_visible()


def test_external_board_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードに外部の資料のみを並べる（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(external_item("A-1"), make_item("A-2")), "?tab=external&view=board")
    # 検証
    expect(page.locator("[data-id='A-1']")).to_be_visible()
    expect(page.locator("[data-id='A-2']")).to_have_count(0)


@pytest.mark.parametrize("view", ["cards", "board", "table"])
def test_external_empty_label(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """外部の資料が 0 件の場合は表示形式によらず、一覧の代わりに無い理由と登録の方法を出す（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("A-2")), f"?tab=external&view={view}")
    # 検証
    expect(page.get_by_text(NO_EXTERNAL_TEXT)).to_be_visible()
    expect(page.locator("[data-card], [data-id]")).to_have_count(0)


@pytest.mark.parametrize("view", ["cards", "board"])
def test_external_badge_visible(page: Page, write_preview: WritePreview, view: str) -> None:
    """外部の資料のカード・ボードのカードのタイトルの下に外部の資料の札を出し、全文を `title` に持たせる（正常系）。"""
    # 準備
    url = write_preview(external_item("A-1"))
    # 実行
    open_spa(page, url, f"?tab=external&view={view}")
    badge = page.locator("[data-card='A-1'] span[title^='外部の資料'], [data-id='A-1'] span[title^='外部の資料']").first
    # 検証
    expect(badge).to_contain_text("外部")
    expect(badge).to_contain_text("ext / develop")
    expect(badge).to_have_attribute("title", "外部の資料: ext / develop / content/scripts/s1.mark.md")


def test_source_column_visible(page: Page, write_preview: WritePreview) -> None:
    """外部の資料の表に「配信元」の列を出し、配信元 / ブランチを出す（正常系）。"""
    # 準備
    url = write_preview(external_item("A-1"))
    # 実行
    open_spa(page, url, "?tab=external&view=table")
    # 検証
    expect(page.get_by_role("columnheader", name="配信元")).to_be_visible()
    expect(page.get_by_role("row").filter(has_text="A-1")).to_contain_text("ext / develop")


@pytest.mark.parametrize("view", ["cards", "table"])
def test_external_format_visible(page: Page, write_preview: WritePreview, view: str) -> None:
    """外部の資料の形式は `external.path` の拡張子から決め、HTML の外部の資料に `HTML` を出す（正常系）。"""
    # 準備
    url = write_preview({**external_item("A-1", EXT_HTML_PATH), "title": EXT_HTML_NAME})
    # 実行
    open_spa(page, url, f"?tab=external&view={view}")
    # 検証
    expect(page.get_by_text("HTML", exact=True).first).to_be_visible()
    expect(page.get_by_text("MD", exact=True)).to_have_count(0)


# 表のスクロール領域（表を子に持つ要素）
DOCS_TABLE_SCROLL = "[data-kind='docs'] div:has(> table)"

# 保存領域の「外部」タブの表のスクロール位置が、表の今の位置と同じになったか
EXTERNAL_SAVED_SCROLL_JS = """(selector) => {
    const top = document.querySelector(selector)?.scrollTop;
    return top > 0 && Object.entries(sessionStorage).some(
        ([name, value]) => name.startsWith('mindmap-list-scroll') && JSON.parse(value)['external:table']?.top === top
    );
}"""


def test_external_region_retained_state(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """画面の領域のスクロール位置を資料の画面と分けて残し、外部のタブを開き直した際に戻す（正常系）。"""
    # 準備
    items = [{**external_item(f"A-{number}", f"content/scripts/s{number}.mark.md"), "title": f"外部 {number}"} for number in range(1, 61)]
    url = write_preview(*items, make_item("A-61", title="作った資料"))
    page.set_viewport_size({"width": 1280, "height": 600})
    open_spa(page, url, "?tab=external&view=table")
    area = page.locator(DOCS_TABLE_SCROLL)
    area.evaluate("(node) => { node.scrollTop = 300; node.dispatchEvent(new Event('scroll')); }")
    page.wait_for_function(EXTERNAL_SAVED_SCROLL_JS, arg=DOCS_TABLE_SCROLL)
    saved_top = cast("object", area.evaluate("(node) => node.scrollTop"))
    # 実行（資料の表を開いてから、外部の表を開き直す）
    open_spa(page, url, "?tab=docs&view=table")
    docs_top = cast("object", page.locator(DOCS_TABLE_SCROLL).evaluate("(node) => node.scrollTop"))
    open_spa(page, url, "?tab=external&view=table")
    # 検証
    assert docs_top == 0
    page.wait_for_function(f"(selector) => document.querySelector(selector)?.scrollTop === {saved_top}", arg=DOCS_TABLE_SCROLL)


@pytest.mark.parametrize("view", ["cards", "board", "table"])
def test_moves_from_located(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """「一覧で場所を表示する」で資料のカード・ボードのカード・表の行へフォーカスを移し、画面に入れる。↓・↑ で前後の項目を開き、フォーカスも移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*(make_item(f"A-{number}") for number in range(1, LOCATE_ITEMS + 1)))
    open_spa(page, url, f"?tab=docs&view={view}&sort=id&id=A-{LOCATED_NUMBER}")
    # 実行・検証
    assert_moves_from_located(page, "A", view)


def test_board_loading_visible_when_library_late(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark を読み込む間は、ボードの位置に経過時間に応じた読み込み中の表示を出し、読み込みを終えると資料のボードに替える（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"))
    # 実行・検証
    assert_board_loading(page, lambda: open_spa(page, url, "?tab=docs&view=board"), page.locator("[data-card='A-1']"))


def test_board_unavailable_visible_when_timed_out(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark が待ちの上限を超えると、読み込み中の表示を資料のボードを表示できない旨に替え、後から届いても変えない（異常系）。"""
    # 準備
    url = write_preview(make_item("A-1"))
    # 実行・検証
    assert_board_unavailable(page, lambda: open_spa(page, url, "?tab=docs&view=board"), page.locator("[data-card='A-1']"))


def test_add_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「項目追加」で開いた入力を閉じた後は、「項目追加」のボタンへフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    # 実行・検証
    assert_add_focus_returns(page, "資料")


@pytest.mark.parametrize("way", CLOSE_WAYS)
def test_filter_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, way: CloseWay) -> None:
    """絞り込みのドロワーを閉じた後は、トップバーの絞り込みのボタンへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs")
    # 実行・検証
    assert_filter_focus_returns(page, way)


# ─── 一覧のページ（#1072） ───


@pytest.mark.parametrize(
    ("view", "rows", "area"),
    [pytest.param("cards", CARDS, CARDS_AREA, id="cards"), pytest.param("table", TABLE_ROWS, TABLE_AREA, id="table")],
)
def test_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, rows: str, area: str) -> None:
    """カード・表は 1 ページに 50 件を並べ、ページの切り替えを押すと、次のページを先頭から並べて履歴を 1 つ積む（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "A", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, url, f"?tab=docs&view={view}&sort=id")
    # 実行・検証
    assert_pager_turns(page, "資料の一覧", rows, area, "A")


@pytest.mark.parametrize("view", ["cards", "table"])
def test_pager_position(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """ページの切り替えを、一覧の行が少ないページでも画面の下端に留める（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "A", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    # 実行
    open_spa(page, url, f"?tab=docs&view={view}&sort=id")
    # 検証
    assert_pager_kept_at_bottom(page, "資料の一覧")


@pytest.mark.parametrize("view", ["cards", "table", "board"])
def test_pager_hidden_when_one_page(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """資料が 50 件なら、どの表示形式でもページの切り替えを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*many_items(make_item, "A", PAGE_SIZE, status="下書き")), f"?tab=docs&view={view}&sort=id")
    # 検証
    expect(page.locator("main [data-id='A-50']").first).to_be_attached()
    expect(page.locator("[data-list-pager]")).to_have_count(0)


def test_board_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは 51 件以上の状態の列にのみページの切り替えを出し、押すとその列のみを切り替える（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "A", TWO_PAGES, status="下書き"), make_item("A-52", status="完成"))
    # 実行・検証
    assert_board_pager_turns(page, url, "docs", "A", many="下書き", few="完成")


def _external_docs(status: str = "下書き") -> list[dict[str, object]]:
    """2 ページになる件数の、同じ状態の外部の資料を作る。"""
    return [{**external_item(item_id, f"content/scripts/{item_id}.mark.md"), "status": status} for item_id in numbered_ids("A", 1, TWO_PAGES)]


@pytest.mark.parametrize(
    ("view", "rows", "area"),
    [pytest.param("cards", CARDS, CARDS_AREA, id="cards"), pytest.param("table", TABLE_ROWS, TABLE_AREA, id="table")],
)
def test_external_pager_action(page: Page, write_preview: WritePreview, view: str, rows: str, area: str) -> None:
    """外部の資料のカード・表も 1 ページに 50 件を並べ、ページの切り替えを押すと、次のページを先頭から並べて履歴を 1 つ積む（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*_external_docs()), f"?tab=external&view={view}&sort=id")
    # 実行・検証
    assert_pager_turns(page, "外部の一覧", rows, area, "A")


def test_external_board_pager_action(page: Page, write_preview: WritePreview) -> None:
    """外部の資料のボードも、51 件以上の状態の列にのみページの切り替えを出し、押すとその列のみを切り替える（正常系）。"""
    # 準備
    done = {**external_item("A-52", "content/scripts/A-52.mark.md"), "status": "完成"}
    url = write_preview(*_external_docs(), done)
    # 実行・検証
    assert_board_pager_turns(page, url, "external", "A", many="下書き", few="完成")


@pytest.mark.parametrize(
    ("view", "view_name", "label", "params"),
    [
        pytest.param("cards", "カード", "外部の一覧", {"page": "2"}, id="cards"),
        pytest.param("table", "表", "外部の一覧", {"page": "2"}, id="table"),
        pytest.param("board", "ボード", "下書きの列", {"page.下書き": "2"}, id="board"),
    ],
)
def test_external_page_retained_state(
    page: Page, write_preview: WritePreview, view: str, view_name: str, label: str, params: dict[str, str]
) -> None:
    """外部の表示形式ごとの今のページを、再読み込みとほかのタブからの移動の後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*_external_docs()), f"?tab=external&view={view}")
    # 実行・検証
    assert_page_retained(page, label, params, tab="external", view=view_name)


def test_external_page_separated_from_docs(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """外部を 2 ページ目にしてから資料を開くと 1 ページ目で、外部へ戻ると 2 ページ目を開く（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    docs = [make_item(item_id) for item_id in numbered_ids("A", 101, 151)]
    open_spa(page, write_preview(*_external_docs(), *docs), "?tab=external")
    tabs = page.get_by_role("navigation", name="項目の種類")
    pager(page, "外部の一覧").get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    # 実行（資料のタブを開く）
    tabs.locator("[data-tab=docs]").click()
    # 検証
    expect(pager(page, "資料の一覧").get_by_role("status")).to_have_text("51 件中 1〜50 件")
    expect_page_params(page, {})
    # 実行（外部のタブへ戻る）
    tabs.locator("[data-tab=external]").click()
    # 検証
    expect(pager(page, "外部の一覧").get_by_role("status")).to_have_text("51 件中 51〜51 件")
    expect_page_params(page, {"page": "2"})


@pytest.mark.parametrize(
    ("view", "view_name", "label", "params"),
    [
        pytest.param("cards", "カード", "資料の一覧", {"page": "2"}, id="cards"),
        pytest.param("table", "表", "資料の一覧", {"page": "2"}, id="table"),
        pytest.param("board", "ボード", "下書きの列", {"page.下書き": "2"}, id="board"),
    ],
)
def test_page_retained_state(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, view_name: str, label: str, params: dict[str, str]
) -> None:
    """表示形式ごとの今のページを、再読み込みとほかのタブからの移動の後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*many_items(make_item, "A", TWO_PAGES, status="下書き")), f"?tab=docs&view={view}")
    # 実行・検証
    assert_page_retained(page, label, params, tab="docs", view=view_name)
