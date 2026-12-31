"""画面設計『検討事項.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect
from preview_a11y_checks import axe_rule_results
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
    PAGE_SIZE,
    PAGER_SIZE,
    TABLE_ROWS,
    TWO_PAGES,
    assert_board_pager_turns,
    assert_page_retained,
    assert_pager_kept_at_bottom,
    assert_pager_turns,
    many_items,
)
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import AXE_SCRIPT, assert_below_topbar, open_spa

from json_values import as_strs
from preview_clock_helpers import DATED_ITEMS_TODAY

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview, WriteSamplePreview

    from workspace_fixtures import MakeComment, MakeEdit, MakeItem

# 押せる範囲と h1 の axe の規則を適用し、違反を返却する
AXE_RULES_JS = """async () => {
  const result = await axe.run(document, { runOnly: ["target-size", "page-has-heading-one"] });
  return result.violations.flatMap((rule) => rule.nodes.map((node) => `${rule.id}: ${node.target.join(" ")}`));
}"""


def test_board_is_default(page: Page, spa_preview: str) -> None:
    """既定はボードで、状態の列にカードを並べる（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions")
    expect(page.get_by_role("button", name="ボード", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("list", name="未決定")).to_contain_text("記録の形")


def test_table_sort(page: Page, spa_preview: str) -> None:
    """表の見出しを押すと昇順に並べ、URL に残す（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions")
    page.get_by_role("button", name="表", exact=True).click()
    expect(page.get_by_role("cell", name="記録の形", exact=True)).to_be_visible()
    page.get_by_role("button", name="タイトルで並べ替え").click()
    expect(page.get_by_role("columnheader", name="タイトル")).to_have_attribute("aria-sort", "ascending")
    expect(page).to_have_url(re.compile("sort=title"))


def test_filter_drawer(page: Page, spa_preview: str) -> None:
    """ドロワーの条件で絞り、チップで解除する（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&view=table&f.status=%E4%BF%9D%E7%95%99")
    expect(page.get_by_role("cell", name="画面の幅", exact=True)).to_be_visible()
    expect(page.get_by_role("cell", name="記録の形", exact=True)).to_be_hidden()
    page.get_by_role("button", name="状態: 保留 の条件を解除").click()
    expect(page.get_by_role("cell", name="記録の形", exact=True)).to_be_visible()


@pytest.mark.parametrize("search", ["?tab=decisions&view=table", "?tab=decisions", "?tab=tasks", "?tab=docs", "?tab=research"])
@pytest.mark.parametrize("viewport", [{"width": 1280, "height": 800}, {"width": 390, "height": 844}])
def test_list_screens_pass_axe_rules(page: Page, spa_preview: str, search: str, viewport: ViewportSize) -> None:
    """一覧の画面に見出しの h1 があり、表の見出しのボタンが押せる範囲を持つ（正常系）。"""
    page.set_viewport_size(viewport)
    open_spa(page, spa_preview, search)
    page.add_script_tag(path=str(AXE_SCRIPT))
    assert cast("object", page.evaluate(AXE_RULES_JS)) == []


# ─── 画面設計の要素の確認項目 ───

NARROW: ViewportSize = {"width": 900, "height": 800}


def test_topbar_visible(page: Page, spa_preview: str) -> None:
    """トップバーを常に出し、検討事項のタブを開いている（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions")
    # 検証
    expect(page.get_by_role("link", name="検討事項")).to_have_attribute("aria-current", "page")


def test_view_switch_visible(page: Page, spa_preview: str) -> None:
    """表示形式の切り替えを常に出し、ボード・表を並べ、既定はボード（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["ボード", "表"])
    expect(group.get_by_role("button", name="ボード")).to_have_attribute("aria-pressed", "true")


def test_chips_visible(page: Page, spa_preview: str) -> None:
    """条件のチップは、ボードで値を選んだ条件があるときに出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&view=board&f.status=保留")
    # 検証
    expect(page.get_by_role("button", name="状態: 保留 の条件を解除")).to_be_visible()


def test_board_visible(page: Page, spa_preview: str) -> None:
    """表示形式がボードのときは状態の列のボードを出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&view=board")
    # 検証
    expect(page.get_by_role("list", name="未決定")).to_contain_text("記録の形")
    expect(page.get_by_role("table")).to_have_count(0)


def test_table_visible(page: Page, spa_preview: str) -> None:
    """表示形式が表のときは表を出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&view=table")
    # 検証
    expect(page.get_by_role("table")).to_be_visible()
    expect(page.locator("tr[data-id='D-1']")).to_be_visible()


def test_diff_mark_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、選んだ時点で追加した検討事項のボードに新規のマーカーを出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions&view=board&f.status=決定済み|未決定")
    expect(page.locator("[data-card='D-2'] [title=新規]")).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=decisions&view=board&f.status=決定済み|未決定&diff=V-1")
    # 検証
    expect(page.locator("[data-card='D-2'] [title=新規]").first).to_be_visible()


def test_drawer_visible(page: Page, spa_preview: str) -> None:
    """絞り込みのドロワーはトップバーの絞り込みのボタンを押したときに出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions")
    expect(page.get_by_role("dialog", name="絞り込み")).to_have_count(0)
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    # 検証
    expect(page.get_by_role("dialog", name="絞り込み")).to_be_visible()


def test_drawer_initial_value(page: Page, write_sample_preview: WriteSamplePreview) -> None:
    """絞り込みのドロワーは、状態で要見直し・未決定・未整理・保留を選んだ状態で開く（記録に無い未整理は並べない）（正常系）。"""
    # 準備
    open_spa(page, write_sample_preview(), "?tab=decisions")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.get_by_role("checkbox", name=re.compile("^要見直し"))).to_be_checked()
    expect(dialog.get_by_role("checkbox", name=re.compile("^未決定"))).to_be_checked()
    expect(dialog.get_by_role("checkbox", name=re.compile("^保留"))).to_be_checked()
    expect(dialog.get_by_role("checkbox", name=re.compile("^決定済み"))).not_to_be_checked()


def test_region_visible(page: Page, spa_preview: str) -> None:
    """画面の領域を常に出し、見出しを「検討事項」にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions")
    # 検証
    expect(page.get_by_role("main").get_by_role("heading", level=1)).to_have_text("検討事項")


@pytest.mark.parametrize(
    ("view", "size", "area", "last"),
    [
        pytest.param("board", BOARD_SIZE, BOARD_AREA, "[data-card='D-40']", id="board"),
        pytest.param("board", LAPTOP_SIZE, BOARD_AREA, "[data-card='D-40']", id="board_laptop"),
        pytest.param("board", TABLET_SIZE, BOARD_AREA, "[data-card='D-40']", id="board_tablet"),
        pytest.param("board", STACKED_SIZE, BOARD_AREA, "[data-card='D-41']", id="board_stacked"),
        pytest.param("board", PHONE_SIZE, BOARD_AREA, "[data-card='D-41']", id="board_phone"),
        pytest.param("table", BOARD_SIZE, TABLE_AREA, "tr[data-id='D-41'] td:first-child", id="table"),
        pytest.param("table", STACKED_SIZE, TABLE_AREA, "tr[data-id='D-41'] td:first-child", id="table_narrow"),
    ],
)
def test_region_action(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, size: ViewportSize, area: str, last: str
) -> None:
    """表・ボードの上でホイールを回すと、その中だけが縦に動いて最後まで届き、下端が画面の中にある（正常系）。"""
    # 準備
    items = [make_item(f"D-{number}", status="未決定") for number in range(1, MANY_ITEMS + 1)]
    url = write_preview(*items, make_item("D-41", status="未整理"))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=decisions&view={view}")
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
    url = write_preview(make_item("D-1", title="幅に収まらない列の並びを持つ一覧", status="未決定", tags=[{"name": "画面"}]))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=decisions&view={view}")
    # 実行・検証
    assert_scrolls_sideways(page, area)


@pytest.mark.parametrize("size", [pytest.param(BOARD_SIZE, id="wide"), pytest.param(STACKED_SIZE, id="stacked")])
def test_board_bottom_when_few(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize) -> None:
    """ボードの下端の位置は、カードが少ない場合も多い場合と同じになる（正常系）。"""
    # 準備
    items = [make_item(f"D-{number}", status="未決定") for number in range(1, MANY_ITEMS)]
    url = write_preview(*items, make_item(f"D-{MANY_ITEMS}", status="未決定", tags=[{"name": FEW_TAG}]))
    page.set_viewport_size(size)
    # 実行・検証
    assert_same_board_bottom(page, lambda search: open_spa(page, url, f"?tab=decisions&view=board{search}"), "D")


def test_board_stacked(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """要素の幅が 720px 以下のボードは、列を縦に 1 列に並べて横にスクロールしない（正常系）。"""
    # 準備・実行
    page.set_viewport_size(STACKED_SIZE)
    open_spa(page, write_preview(make_item("D-1", status="未決定")), "?tab=decisions&view=board")
    # 検証
    expect(page.locator(BOARD_AREA)).to_have_class(re.compile(r"\bis-stacked\b"))
    assert_not_scrollable_sideways(page, BOARD_AREA)


def test_comment_mark_visible(page: Page, write_commented_preview: WriteReviewPreview) -> None:
    """レビュー中のコメントがある検討事項のボードにだけ、コメントのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_commented_preview()
    open_spa(page, url, "?tab=decisions&view=board")
    # 検証
    expect(page.locator("[data-card='D-2'] [title='コメント 2 件']").first).to_be_visible()
    expect(page.locator("[data-card='D-4'] [title^='コメント']")).to_have_count(0)


# 案 A・B を持つ検討事項の案
CHOICE_OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


@pytest.fixture
def choice_mark_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> str:
    """送信済みの選択を持つ D-1・送信前の案の選択を持つ D-2・コメントだけを持つ D-3・何も持たない D-4 のワークスペースの配信の URL を返却する。"""
    pending = make_comment("C-1", target="D-2", choice={"key": "A"})
    del pending["body"]
    url, _ = write_review_preview(
        make_item("D-1", status="未決定", options=CHOICE_OPTIONS, user_choice={"key": "B", "at": "2026-11-01T00:00:00+00:00"}),
        make_item("D-2", status="未決定", options=CHOICE_OPTIONS),
        make_item("D-3", status="未決定", options=CHOICE_OPTIONS),
        make_item("D-4", status="未決定", options=CHOICE_OPTIONS),
        comments=(pending, make_comment("C-2", target="D-3", body="案 B が気になる")),
    )
    return url


@pytest.mark.parametrize(
    ("search", "row"),
    [
        pytest.param("?tab=decisions&view=board", "[data-card='{id}']", id="board"),
        pytest.param("?tab=decisions&view=table", "tr[data-id='{id}']", id="table"),
    ],
)
def test_choice_mark_visible(page: Page, choice_mark_preview: str, search: str, row: str) -> None:
    """送信前・送信済みの案の選択を持つ検討事項のカード・行にだけ、案の選択のマーカーをコメントのマーカーの前に出す（正常系）。"""
    # 準備・実行
    open_spa(page, choice_mark_preview, search)
    # 検証
    for decision_id in ("D-1", "D-2"):
        mark = page.locator(row.format(id=decision_id)).locator("[title=案を選択済み]")
        expect(mark).to_have_count(1)
        expect(mark).to_be_visible()
    for decision_id in ("D-3", "D-4"):
        expect(page.locator(row.format(id=decision_id)).locator("[title=案を選択済み]")).to_have_count(0)
    expect(page.locator(row.format(id="D-3")).locator("[title^='コメント']").first).to_be_visible()


def test_choice_mark_action(page: Page, choice_mark_preview: str) -> None:
    """詳細パネルで案を選ぶ・取り消すと、スクロールの位置を変えずにカードのマーカーだけを描き替える（正常系）。"""
    # 準備
    open_spa(page, choice_mark_preview, "?tab=decisions&view=board&id=D-4")
    mark = page.locator("[data-card='D-4'] [title=案を選択済み]")
    expect(mark).to_have_count(0)
    detail = page.get_by_role("complementary", name="詳細")
    before = cast("object", page.evaluate("document.scrollingElement.scrollTop"))
    # 実行（選ぶ）
    detail.get_by_role("button", name="案 A を選ぶ").click()
    # 検証
    expect(mark).to_have_count(1)
    assert cast("object", page.evaluate("document.scrollingElement.scrollTop")) == before
    # 実行（取り消す）
    detail.get_by_role("button", name="案 A を選んでいます（未送信）").click()
    # 検証
    expect(mark).to_have_count(0)


SHAKE_EARLY_MS = 120


def test_removed_band_visible(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """選んだ時点で検討事項を削除したときだけ削除した項目のバーを出す（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=decisions&diff=V-1")
    expect(page.get_by_role("region", name="この時点で削除した項目")).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=decisions&diff=V-2")
    # 検証
    expect(page.get_by_role("region", name="この時点で削除した項目").get_by_role("listitem")).to_contain_text(["D-3", "D-4"])


def test_add_button_label(page: Page, spa_preview: str) -> None:
    """項目を追加のボタンはアイコンだけで、読み上げの名前に種類を持ち、ツールチップは「項目追加」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions")
    # 検証
    expect(page.get_by_role("button", name="検討事項の項目を追加")).to_have_attribute("data-tooltip", "項目追加")


def test_add_button_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """項目を追加は差分の表示をしていないときだけ出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions")
    expect(page.get_by_role("button", name="検討事項の項目を追加")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=decisions&diff=V-1")
    # 検証
    expect(page.get_by_role("button", name="検討事項の項目を追加")).to_have_count(0)


@pytest.mark.parametrize("view", ["board", "table"])
def test_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, view: str) -> None:
    """保存待ちの編集がある検討事項にだけ、一覧の保存待ちのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(*edit_items(make_item, "D"), make_item("D-4", title="触らない項目"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url, f"?tab=decisions&view={view}")
    # 検証
    expect(page.locator("[data-card='D-1'] :text('保存待ち'), tr[data-id='D-1'] :text('保存待ち')").first).to_be_visible()
    expect(page.locator("[data-card='D-4'] :text('保存'), tr[data-id='D-4'] :text('保存')")).to_have_count(0)


def test_added_items_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """検討事項の `item-add` が保存待ちにあるときは、追加する項目を出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(
        make_item("D-1", status="未決定"),
        edits=(make_edit("E-1", target="new-1", op="item-add", key="decisions", value={"title": "足す問い", "status": "未決定"}, before=None, base=None),),
    )
    open_spa(page, url, "?tab=decisions&view=board")
    # 検証
    expect(page.locator("[data-new-id]")).to_contain_text("足す問い")


def _tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def test_board_tag_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードのカードのタグを押すと詳細を開かずに f.tags に加える（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title="記録の形", status="未決定", tags=_tags("画面")),
        make_item("D-2", title="画面の幅", status="未決定", tags=_tags("保存")),
    )
    open_spa(page, url, "?tab=decisions&view=board")
    # 実行
    page.locator("[data-card='D-1']").get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))
    expect(page.locator("[data-card='D-2']")).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_have_count(0)

# ─── 絞り込みのドロワーの上端（トップバーの下） ───


@pytest.mark.parametrize(
    "size",
    [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_drawer_below_topbar(page: Page, spa_preview: str, size: ViewportSize) -> None:
    """絞り込みのドロワーはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    open_spa(page, spa_preview, "?tab=decisions")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    # 検証
    assert_below_topbar(page, page.get_by_role("dialog", name="絞り込み"))


# ─── 作成日時・更新日時と並べ替え（#186・#364） ───


def _dated_items(make_item: MakeItem) -> tuple[dict[str, object], ...]:
    """更新日時が D-1 < D-3 < D-2 の同じ状態の 3 件を返却する。"""
    return (
        make_item("D-1", title="一つ目", created="2026-11-01T00:00:00+00:00", updated="2026-11-02T00:00:00+00:00"),
        make_item("D-2", title="二つ目", created="2026-11-03T00:00:00+00:00", updated="2026-11-20T00:00:00+00:00"),
        make_item("D-3", title="三つ目", created="2026-11-02T00:00:00+00:00", updated="2026-11-10T00:00:00+00:00"),
    )


def _column_ids(page: Page) -> list[str]:
    """「未決定」の列のカードの ID を並び順に返却する。"""
    cards = page.get_by_role("list", name="未決定").locator("[data-card]")
    expect(cards.first).to_be_visible()
    return as_strs(cast("object", cards.evaluate_all("cards => cards.map((card) => card.dataset.card)")))


def test_board_card_sort_default(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは開いた直後は連番の順で、「並べ替え」の「連番」が押された見た目になる。カードに作成日時・更新日時を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=decisions")
    # 検証
    expect(page.get_by_role("group", name="並べ替え").get_by_role("button", name="連番")).to_have_attribute("aria-pressed", "true")
    assert _column_ids(page) == ["D-1", "D-2", "D-3"]
    expect(page.locator("[data-card='D-2'] [data-part='item-dates'] > span")).to_have_text(["作成 11/03 09:00", "更新 11/20 09:00"])


def test_board_card_sort_updated(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「更新日時」を押すと列の中が更新日時の新しい順になり、URL に `sort=-updated` が入る（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=decisions")
    # 実行
    page.get_by_role("group", name="並べ替え").get_by_role("button", name="更新日時").click()
    # 検証
    expect(page).to_have_url(re.compile(r"sort=-updated"))
    expect(page.locator("[data-card]").first).to_have_attribute("data-card", "D-2")
    assert _column_ids(page) == ["D-2", "D-3", "D-1"]


def test_table_date_columns(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表に作成日時・更新日時の列があり、セルは `time` で JST の日時を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=decisions&view=table")
    row = page.get_by_role("row").filter(has_text="二つ目")
    # 検証
    expect(page.get_by_role("columnheader", name=re.compile("更新日時"))).to_be_visible()
    expect(row.locator("time[datetime='2026-11-20T00:00:00+00:00']")).to_have_text("11/20 09:00")


def test_card_title_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カードのタイトルの中の記録にある D-1 をマーカーにし、乗せると D-1 のツールチップを出し、押すとカードの詳細を開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("D-2", title=LINKED_TITLE, status="未決定"))
    open_spa(page, url, "?tab=decisions&view=board")
    card = page.locator("[data-card='D-2']")
    marker = card.locator("[data-id] [data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(card.locator("[data-record-id='D-99'], a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, card.locator("[data-id]"))
    marker.click()
    expect(page).to_have_url(re.compile(r"id=D-2"))


# 範囲の中で aria-describedby が指す id のうち、文書に無いものを返却する
MISSING_DESCRIBED_JS = """(roots) => roots
  .flatMap((root) => [root, ...root.querySelectorAll("[aria-describedby]")])
  .flatMap((element) => (element.getAttribute("aria-describedby") ?? "").split(/\\s+/).filter(Boolean))
  .filter((id) => document.getElementById(id) === null)"""


@pytest.mark.parametrize(("view", "selector"), [("board", "[data-card] [data-id]"), ("table", "table")])
def test_titles_without_ids_pass_aria_valid_attr_value(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, selector: str) -> None:
    """記録にある ID を持たないタイトルのカード・行も、`aria-describedby` が文書にある説明の要素を指す（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="記録の形", status="未決定"), make_item("D-2", title="画面の幅", status="未決定"))
    open_spa(page, url, f"?tab=decisions&view={view}")
    expect(page.locator(selector).first).to_be_visible()
    # 実行
    result = axe_rule_results(page, selector, "aria-valid-attr-value")
    missing = cast("object", page.locator(selector).evaluate_all(MISSING_DESCRIBED_JS))
    # 検証
    assert result["violations"] == []
    assert result["passes"] != []
    assert missing == []


# ─── お気に入り ───


def test_favorite_star_on_board(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードのカードの右上の星を押すと登録・解除し、カードは開かない（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="星の項目"))
    open_spa(page, url, "?tab=decisions&view=board")
    # 実行・検証
    assert_card_star_toggles(page, "D-1", "星の項目")


def test_favorite_column_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表の一番左に「お気に入り」の列を出し、見出しで並べ替える（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), make_item("D-2"), make_item("D-3"))
    seed_favorites(url, ["D-2"])
    open_spa(page, url, "?tab=decisions&view=table")
    # 実行・検証
    assert_star_column(page, "D-2")


def test_favorites_only_chip_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「お気に入りだけを表示する」の間はボードに「お気に入りのみ」のチップを出し、× で解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), make_item("D-2"))
    seed_favorites(url, ["D-1"])
    seed_prefs(page, {"favoritesOnly": True})
    open_spa(page, url, "?tab=decisions&view=board")
    # 実行・検証
    assert_favorites_only_chip(page, "D-1", "D-2")


def test_drawer_changed_condition(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """「変更」の条件をオンにすると、未読のまとまりで追加・変更された項目だけを出し、チップ「変更: 未読の変更あり」を出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions")
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    expect(dialog.locator("fieldset:has(input[type=checkbox])").first.locator("legend")).to_contain_text("変更")
    # 実行
    dialog.get_by_role("checkbox", name=re.compile("^未読の変更あり")).check()
    # 検証
    expect(page).to_have_url(re.compile("changed"))
    expect(page.get_by_text("変更: 未読の変更あり", exact=True)).to_be_visible()


@pytest.mark.parametrize("view", ["board", "table"])
def test_moves_from_located(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """「一覧で場所を表示する」でボードのカード・表の行へフォーカスを移し、画面に入れる。↓・↑ で前後の項目を開き、フォーカスも移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*(make_item(f"D-{number}") for number in range(1, LOCATE_ITEMS + 1)))
    open_spa(page, url, f"?tab=decisions&view={view}&sort=id&id=D-{LOCATED_NUMBER}")
    # 実行・検証
    assert_moves_from_located(page, "D", view)


def test_board_loading_visible_when_library_late(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark を読み込む間は、ボードの位置に経過時間に応じた読み込み中の表示を出し、読み込みを終えると検討事項のボードに替える（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"))
    # 実行・検証
    assert_board_loading(page, lambda: open_spa(page, url, "?tab=decisions&view=board"), page.locator("[data-card='D-1']"))


def test_board_unavailable_visible_when_timed_out(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark が待ちの上限を超えると、読み込み中の表示を検討事項のボードを表示できない旨に替え、後から届いても変えない（異常系）。"""
    # 準備
    url = write_preview(make_item("D-1"))
    # 実行・検証
    assert_board_unavailable(page, lambda: open_spa(page, url, "?tab=decisions&view=board"), page.locator("[data-card='D-1']"))


def test_add_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「項目追加」で開いた入力を閉じた後は、「項目追加」のボタンへフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("D-1")), "?tab=decisions")
    # 実行・検証
    assert_add_focus_returns(page, "検討事項")


@pytest.mark.parametrize("way", CLOSE_WAYS)
def test_filter_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, way: CloseWay) -> None:
    """絞り込みのドロワーを閉じた後は、トップバーの絞り込みのボタンへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("D-1")), "?tab=decisions")
    # 実行・検証
    assert_filter_focus_returns(page, way)


# ─── 一覧のページ（#1072） ───


def test_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表は 1 ページに 50 件を並べ、ページの切り替えを押すと、次のページを先頭から並べて履歴を 1 つ積む（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "D", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, url, "?tab=decisions&view=table&sort=id")
    # 実行・検証
    assert_pager_turns(page, "検討事項の一覧", TABLE_ROWS, TABLE_AREA, "D")


def test_pager_position(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ページの切り替えを、行が少ないページでも画面の下端に留める（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "D", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    # 実行
    open_spa(page, url, "?tab=decisions&view=table")
    # 検証
    assert_pager_kept_at_bottom(page, "検討事項の一覧")


@pytest.mark.parametrize("view", ["board", "table"])
def test_pager_hidden_when_one_page(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """検討事項が 50 件なら、どちらの表示形式でもページの切り替えを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*many_items(make_item, "D", PAGE_SIZE, status="未決定")), f"?tab=decisions&view={view}")
    # 検証
    expect(page.locator("main [data-id='D-50']").first).to_be_attached()
    expect(page.locator("[data-list-pager]")).to_have_count(0)


def test_board_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは 51 件以上の状態の列にのみページの切り替えを出し、押すとその列のみを切り替える（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "D", TWO_PAGES, status="未決定"), make_item("D-52", status="保留"))
    # 実行・検証
    assert_board_pager_turns(page, url, "decisions", "D", many="未決定", few="保留")


@pytest.mark.parametrize(
    ("view", "view_name", "label", "params"),
    [
        pytest.param("table", "表", "検討事項の一覧", {"page": "2"}, id="table"),
        pytest.param("board", "ボード", "未決定の列", {"page.未決定": "2"}, id="board"),
    ],
)
def test_page_retained_state(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, view_name: str, label: str, params: dict[str, str]
) -> None:
    """表示形式ごとの今のページを、再読み込みとほかのタブからの移動の後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*many_items(make_item, "D", TWO_PAGES, status="未決定")), f"?tab=decisions&view={view}")
    # 実行・検証
    assert_page_retained(page, label, params, tab="decisions", view=view_name)
