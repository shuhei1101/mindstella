"""画面設計『記録の表.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, ViewportSize, expect
from preview_edit_helpers import edit_edits, edit_items
from preview_favorites_helpers import (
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
from preview_list_scroll_helpers import (
    BOARD_SIZE,
    MANY_ITEMS,
    STACKED_SIZE,
    TABLE_AREA,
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
    PAGE_SIZE,
    PAGER_SIZE,
    TABLE_ROWS,
    TWO_PAGES,
    assert_page_retained,
    assert_pager_kept_at_bottom,
    assert_pager_turns,
    many_items,
)
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import open_spa

from preview_clock_helpers import DATED_ITEMS_TODAY

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview

    from workspace_fixtures import MakeEdit, MakeItem


@pytest.mark.parametrize(
    ("tab", "item", "column"),
    [("research", "R-1", "問い"), ("terms", "G-1", "意味"), ("notes", "N-1", "内容"), ("logs", "L-1", "日付")],
)
def test_table_columns(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, item: str, column: str) -> None:
    """種類ごとの列を持つ表だけを出す（正常系）。"""
    url = write_preview(make_item(item, title="記録の題"))
    open_spa(page, url, f"?tab={tab}")
    expect(page.get_by_role("columnheader", name=column)).to_be_visible()
    expect(page.get_by_role("group", name="表示形式")).to_have_count(0)
    page.get_by_role("button", name="記録の題", exact=True).click()
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("記録の題")


# ─── 画面設計の要素の確認項目 ───

# 記録の表の種類と、その画面のタブの名前・項目の ID
RECORD_TABS = [
    pytest.param("research", "調査", "R", id="research"),
    pytest.param("terms", "用語集", "G", id="terms"),
    pytest.param("notes", "メモ", "N", id="notes"),
    pytest.param("logs", "会話ログ", "L", id="logs"),
]


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_topbar_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, label: str, prefix: str) -> None:
    """トップバーを常に出し、開いている種類のタブを選んでいる（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item(f"{prefix}-1")), f"?tab={tab}")
    # 検証
    expect(page.get_by_role("link", name=label)).to_have_attribute("aria-current", "page")


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_table_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, label: str, prefix: str) -> None:
    """表を常に出し、表示形式の切り替えを持たない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item(f"{prefix}-1")), f"?tab={tab}")
    # 検証
    expect(page.get_by_role("table")).to_be_visible()
    expect(page.locator(f"tr[data-id='{prefix}-1']")).to_be_visible()
    expect(page.get_by_role("group", name="表示形式")).to_have_count(0)


def test_drawer_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """絞り込みのドロワーはトップバーの絞り込みのボタンを押したときに出す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("R-1")), "?tab=research")
    expect(page.get_by_role("dialog", name="絞り込み")).to_have_count(0)
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    # 検証
    expect(page.get_by_role("dialog", name="絞り込み")).to_be_visible()


def test_drawer_initial_value(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """絞り込みのドロワーは、URL の `f.{列}` の条件を選んだ状態で開く（正常系）。"""
    # 準備
    url = write_preview(make_item("R-1", tags=[{"name": "高"}]), make_item("R-2", tags=[{"name": "低"}]))
    open_spa(page, url, "?tab=research&f.tags=高")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.get_by_role("checkbox", name="高")).to_be_checked()
    expect(dialog.get_by_role("checkbox", checked=True)).to_have_count(1)
    expect(page.locator("tr[data-id='R-2']")).to_have_count(0)


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_region_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, label: str, prefix: str) -> None:
    """画面の領域を常に出し、見出しを開いている種類の名前にする（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item(f"{prefix}-1")), f"?tab={tab}")
    # 検証
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_have_text(label)


@pytest.mark.parametrize("size", [pytest.param(BOARD_SIZE, id="wide"), pytest.param(STACKED_SIZE, id="narrow")])
@pytest.mark.parametrize(("tab", "_label", "prefix"), RECORD_TABS)
def test_region_action(
    page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, _label: str, prefix: str, size: ViewportSize
) -> None:
    """表の上でホイールを回すと、表の中だけが縦に動いて最後の行まで届き、下端が画面の中にある（正常系）。"""
    # 準備
    url = write_preview(*(make_item(f"{prefix}-{number}") for number in range(1, MANY_ITEMS + 1)))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab={tab}&sort=id")
    # 実行・検証
    assert_scrolls_to_last(page, TABLE_AREA, f"tr[data-id='{prefix}-40'] td:first-child")


def test_region_action_sideways(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """幅に収まらない表の上で横にホイールを回すと、表の中だけが横に動く（正常系）。"""
    # 準備
    url = write_preview(make_item("G-1", title="幅に収まらない列の並びを持つ用語", tags=[{"name": "画面"}]))
    page.set_viewport_size(STACKED_SIZE)
    open_spa(page, url, "?tab=terms")
    # 実行・検証
    assert_scrolls_sideways(page, TABLE_AREA)


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_removed_band_visible(page: Page, write_removed_preview: WriteReviewPreview, tab: str, label: str, prefix: str) -> None:
    """選んだ時点でその種類の項目を削除したときだけ削除した項目のバーを出す（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, f"?tab={tab}&diff=V-1")
    expect(page.get_by_role("region", name="この時点で削除した項目")).to_have_count(0)
    # 実行
    open_spa(page, url, f"?tab={tab}&diff=V-2")
    # 検証
    expect(page.get_by_role("region", name="この時点で削除した項目").get_by_role("listitem")).to_contain_text([f"{prefix}-3"])


def test_add_button_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """項目を追加のボタンはアイコンだけで、読み上げの名前に種類を持ち、ツールチップは「項目追加」（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(make_item("G-1")), "?tab=terms")
    # 検証
    expect(page.get_by_role("button", name="用語集の項目を追加")).to_have_attribute("data-tooltip", "項目追加")


def test_add_button_visible(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """項目を追加は差分の表示をしていないときだけ出す（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=notes")
    expect(page.get_by_role("button", name="メモの項目を追加")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=notes&diff=V-1")
    # 検証
    expect(page.get_by_role("button", name="メモの項目を追加")).to_have_count(0)


def test_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集がある記録にだけ、一覧の保存待ちのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(*edit_items(make_item, "N"), make_item("N-4", title="触らないメモ"), edits=edit_edits(make_edit, "N"))
    open_spa(page, url, "?tab=notes")
    # 検証
    expect(page.locator("tr[data-id='N-1']")).to_contain_text("保存待ち")
    expect(page.locator("tr[data-id='N-2']")).to_contain_text("保存で削除")
    expect(page.locator("tr[data-id='N-4']")).not_to_contain_text("保存")


def test_added_items_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """開いている種類の `item-add` が保存待ちにあるときは、表の先頭に追加する項目を出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(
        make_item("G-1"),
        edits=(make_edit("E-1", target="new-1", op="item-add", key="terms", value={"title": "足す用語", "meaning": "意味"}, before=None, base=None),),
    )
    open_spa(page, url, "?tab=terms")
    # 検証
    expect(page.locator("tr[data-new-id]")).to_contain_text("足す用語")
    expect(page.locator("tbody tr").first).to_have_attribute("data-new-id", "new-1")


def _tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def test_table_tag_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表のタグの列のタグを押すと詳細を開かずに f.tags に加える（正常系）。"""
    # 準備
    url = write_preview(make_item("R-1", title="調べる 1", tags=_tags("画面")), make_item("R-2", title="調べる 2", tags=_tags("保存")))
    open_spa(page, url, "?tab=research")
    # 実行
    page.locator("tr[data-id='R-1']").get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))
    expect(page.locator("tr[data-id='R-2']")).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_have_count(0)


# ─── 作成日時・更新日時の列（#186） ───


@pytest.mark.parametrize("kind", ["research", "terms", "notes", "logs"])
def test_date_columns(page: Page, write_preview: WritePreview, make_item: MakeItem, kind: str) -> None:
    """どの記録の表にも作成日時・更新日時の列があり、セルは `time` で JST の日時を出す（正常系）。"""
    # 準備
    prefix = {"research": "R", "terms": "G", "notes": "N", "logs": "L"}[kind]
    item = make_item(f"{prefix}-1", created="2026-11-02T01:15:00+00:00", updated="2026-11-20T09:40:00+00:00")
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    # 実行
    open_spa(page, write_preview(item), f"?tab={kind}")
    # 検証
    expect(page.get_by_role("columnheader", name=re.compile("作成日時"))).to_be_visible()
    expect(page.locator("time[datetime='2026-11-20T09:40:00+00:00']")).to_have_text("11/20 18:40")


def test_table_title_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表のタイトルの中の記録にある D-1 をマーカーにし、乗せると D-1 のツールチップを出し、押すとその行の詳細を開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("R-1", title=LINKED_TITLE))
    open_spa(page, url, "?tab=research")
    row = page.locator("tbody tr[data-id='R-1']")
    marker = row.locator("[data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(row.locator("[data-record-id='D-99'], a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, row.locator("button:has([data-record-id])"))
    marker.click()
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("R-1")


# ─── お気に入り ───


@pytest.mark.parametrize(("tab", "_label", "prefix"), RECORD_TABS)
def test_favorite_column_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, _label: str, prefix: str) -> None:
    """記録の表の一番左に「お気に入り」の列を出し、見出しで並べ替える（正常系）。"""
    # 準備
    url = write_preview(make_item(f"{prefix}-1"), make_item(f"{prefix}-2"), make_item(f"{prefix}-3"))
    seed_favorites(url, [f"{prefix}-2"])
    open_spa(page, url, f"?tab={tab}")
    # 実行・検証
    assert_star_column(page, f"{prefix}-2")


def test_favorites_only_chip_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「お気に入りだけを表示する」の間は記録の表に「お気に入りのみ」のチップを出し、× で解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("R-1"), make_item("R-2"))
    seed_favorites(url, ["R-1"])
    seed_prefs(page, {"favoritesOnly": True})
    open_spa(page, url, "?tab=research")
    # 実行・検証
    assert_favorites_only_chip(page, "R-1", "R-2")


def test_drawer_changed_condition(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """絞り込みのドロワーの値の条件の先頭に「変更」の条件（値「未読の変更あり」）を並べる（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=research")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.locator("fieldset:has(input[type=checkbox])").first.locator("legend")).to_contain_text("変更")
    expect(dialog.get_by_role("checkbox", name=re.compile("^未読の変更あり"))).to_be_enabled()


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_moves_from_located(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, label: str, prefix: str) -> None:
    """「一覧で場所を表示する」で表の行へフォーカスを移し、画面に入れる。↓・↑ で前後の項目を開き、フォーカスも移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*(make_item(f"{prefix}-{number}") for number in range(1, LOCATE_ITEMS + 1)))
    open_spa(page, url, f"?tab={tab}&sort=id&id={prefix}-{LOCATED_NUMBER}")
    # 実行・検証
    assert_moves_from_located(page, prefix, "table")


@pytest.mark.parametrize(("tab", "label", "prefix"), RECORD_TABS)
def test_add_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, label: str, prefix: str) -> None:
    """「項目追加」で開いた入力を閉じた後は、「項目追加」のボタンへフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item(f"{prefix}-1")), f"?tab={tab}")
    # 実行・検証
    assert_add_focus_returns(page, label)


@pytest.mark.parametrize("way", CLOSE_WAYS)
def test_filter_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, way: CloseWay) -> None:
    """絞り込みのドロワーを閉じた後は、トップバーの絞り込みのボタンへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("R-1")), "?tab=research")
    # 実行・検証
    assert_filter_focus_returns(page, way)


# ─── 一覧のページ（#1072） ───


@pytest.mark.parametrize(
    ("tab", "prefix", "label"),
    [
        pytest.param("research", "R", "調査の一覧", id="research"),
        pytest.param("terms", "G", "用語集の一覧", id="terms"),
        pytest.param("notes", "N", "メモの一覧", id="notes"),
        pytest.param("logs", "L", "会話ログの一覧", id="logs"),
    ],
)
def test_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem, tab: str, prefix: str, label: str) -> None:
    """記録の表は 1 ページに 50 件を並べ、ページの切り替えを押すと、次のページを先頭から並べて履歴を 1 つ積む（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, prefix, TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, url, f"?tab={tab}&sort=id")
    # 実行・検証
    assert_pager_turns(page, label, TABLE_ROWS, TABLE_AREA, prefix)


def test_pager_position(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ページの切り替えを、行が少ないページでも画面の下端に留める（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "R", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    # 実行
    open_spa(page, url, "?tab=research")
    # 検証
    assert_pager_kept_at_bottom(page, "調査の一覧")


def test_pager_hidden_when_one_page(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """項目が 50 件なら、ページの切り替えを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*many_items(make_item, "R", PAGE_SIZE)), "?tab=research")
    # 検証
    expect(page.locator(TABLE_ROWS)).to_have_count(PAGE_SIZE)
    expect(page.locator("[data-list-pager]")).to_have_count(0)


def test_page_retained_state(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表の今のページを、再読み込みとほかのタブからの移動の後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*many_items(make_item, "R", TWO_PAGES)), "?tab=research")
    # 実行・検証
    assert_page_retained(page, "調査の一覧", {"page": "2"}, tab="research", view=None)
