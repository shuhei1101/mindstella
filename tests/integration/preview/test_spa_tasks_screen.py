"""画面設計『タスク.tsx』の結合テスト。"""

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
from preview_spa_helpers import open_spa

from json_values import as_str_or_none, as_strs
from preview_clock_helpers import DATED_ITEMS_TODAY

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview

    from workspace_fixtures import MakeEdit, MakeItem

# スクロールできるだけの数のタスク
MANY_TASKS = 60

# 保存領域の表のスクロール位置が、表の今の位置と同じになったか
SAVED_SCROLL_JS = """(selector) => {
    const top = document.querySelector(selector)?.scrollTop;
    return top > 0 && Object.entries(sessionStorage).some(
        ([name, value]) => name.startsWith('mindmap-list-scroll') && JSON.parse(value)['tasks:table']?.top === top
    );
}"""

# 保存領域のボードのスクロール位置が、ボードの今の位置と同じになったか
SAVED_BOARD_SCROLL_JS = """(selector) => {
    const { scrollTop: top, scrollLeft: left } = document.querySelector(selector);
    return top > 0 && Object.entries(sessionStorage).some(([name, value]) => {
        const saved = name.startsWith('mindmap-list-scroll') ? JSON.parse(value)['tasks:board'] : undefined;
        return saved?.top === top && saved.left === left;
    });
}"""

# 表のスクロール領域で見出しの下に最初に見えている行の ID
FIRST_VISIBLE_ROW_JS = """(selector) => {
    const area = document.querySelector(selector);
    if (area === null) return null;
    const head = area.querySelector('thead')?.getBoundingClientRect().bottom ?? area.getBoundingClientRect().top;
    const row = [...area.querySelectorAll('tbody tr[data-id]')].find((tr) => tr.getBoundingClientRect().bottom > head + 1);
    return row?.dataset.id ?? null;
}"""

# 表のスクロール領域（表を子に持つ要素）
TABLE_SCROLL_SELECTOR = "[data-kind='tasks'] div:has(> table)"


def test_board_columns(page: Page, spa_preview: str) -> None:
    """既定はボードで、タスクを状態の列に並べる（正常系）。"""
    open_spa(page, spa_preview, "?tab=tasks")
    expect(page.get_by_role("list", name="進行中")).to_contain_text("画面を作る")


def test_item_add_flow(page: Page, spa_preview: str) -> None:
    """項目を追加すると詳細の場所の入力で溜まり、ボードの先頭に出て、押すと入力を開き直す（正常系）。"""
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="タスクの項目を追加").click()
    panel = page.get_by_role("complementary", name="タスクを追加")
    title = panel.get_by_role("textbox", name="タイトル")
    title.fill("足すタスク")
    title.blur()
    card = page.locator("[data-new-id]")
    expect(card).to_contain_text("足すタスク")
    expect(card).to_contain_text("ID は保存時に決定")
    panel.get_by_role("button", name="追加の入力を閉じる").click()
    expect(panel).to_be_hidden()
    card.click()
    expect(page.get_by_role("complementary", name="タスクを追加").get_by_role("textbox", name="タイトル")).to_have_value("足すタスク")


def test_item_add_keeps_empty_title_unsaved(page: Page, spa_preview: str) -> None:
    """タイトルを空のまま離れると溜めず、誤りを出す（異常系）。"""
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="タスクの項目を追加").click()
    title = page.get_by_role("complementary", name="タスクを追加").get_by_role("textbox", name="タイトル")
    title.fill("  ")
    title.blur()
    expect(page.get_by_text("タイトルを書いてください。")).to_be_visible()
    expect(page.locator("[data-new-id]")).to_have_count(0)


# ─── 画面設計の要素の確認項目 ───


def test_topbar_visible(page: Page, spa_preview: str) -> None:
    """トップバーを常に出し、タスクのタブを開いている（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks")
    # 検証
    expect(page.get_by_role("link", name="タスク")).to_have_attribute("aria-current", "page")


def test_view_switch_visible(page: Page, spa_preview: str) -> None:
    """表示形式の切り替えを常に出し、ボード・表の順に並べる（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["ボード", "表"])
    expect(group.get_by_role("button", name="ボード")).to_have_attribute("aria-pressed", "true")


def test_chips_visible_on_board(page: Page, spa_preview: str) -> None:
    """条件のチップは、ボードで値を選んだ条件があるときだけ出し、表では表の上のチップにまかせる（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&view=board")
    expect(page.get_by_role("button", name="すべて解除")).to_have_count(0)
    open_spa(page, spa_preview, "?tab=tasks&view=board&f.status=進行中")
    # 検証
    expect(page.get_by_text("状態: 進行中")).to_have_count(1)
    expect(page.get_by_role("button", name="状態: 進行中 の条件を解除")).to_be_visible()


def test_board_visible(page: Page, spa_preview: str) -> None:
    """表示形式がボードのときはボードを出し、表を出さない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&view=board")
    # 検証
    expect(page.get_by_role("list", name="進行中")).to_be_visible()
    expect(page.get_by_role("table")).to_have_count(0)


def test_table_visible(page: Page, spa_preview: str) -> None:
    """表示形式が表のときは表を出し、ボードを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&view=table")
    # 検証
    expect(page.get_by_role("table")).to_be_visible()
    expect(page.get_by_role("list", name="進行中")).to_have_count(0)
    expect(page.get_by_role("button", name="画面を作る", exact=True)).to_be_visible()


def test_board_diff_mark_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、選んだ時点で追加したタスクのボードのカードに新規のマーカーを出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=tasks&view=board")
    expect(page.locator("[data-card='T-1'] [title=新規]")).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=tasks&view=board&diff=V-1")
    # 検証
    expect(page.locator("[data-card='T-1'] [title=新規]")).to_have_count(1)


def test_drawer_visible(page: Page, spa_preview: str) -> None:
    """絞り込みのドロワーはトップバーの絞り込みのボタンを押したときに出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    expect(page.get_by_role("dialog", name="絞り込み")).to_have_count(0)
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    # 検証
    expect(page.get_by_role("dialog", name="絞り込み")).to_be_visible()


def test_drawer_initial_value(page: Page, spa_preview: str) -> None:
    """絞り込みのドロワーは、URL の `f.{列}` の条件を選んだ状態で開き、無ければどの値も選ばない（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="絞り込み").click()
    assert page.get_by_role("dialog", name="絞り込み").get_by_role("checkbox", checked=True).count() == 0
    # 実行
    open_spa(page, spa_preview, "?tab=tasks&f.status=進行中")
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.get_by_role("checkbox", name="進行中")).to_be_checked()
    expect(dialog.get_by_role("checkbox", checked=True)).to_have_count(1)


def test_region_visible(page: Page, spa_preview: str) -> None:
    """画面の領域を常に出し、見出しを「タスク」にする（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks")
    main = page.get_by_role("main")
    # 検証
    expect(main).to_be_visible()
    expect(main.get_by_role("heading", level=1)).to_have_text("タスク")


@pytest.mark.parametrize(
    ("view", "size", "area", "last"),
    [
        pytest.param("board", BOARD_SIZE, BOARD_AREA, "[data-card='T-40']", id="board"),
        pytest.param("board", LAPTOP_SIZE, BOARD_AREA, "[data-card='T-40']", id="board_laptop"),
        pytest.param("board", TABLET_SIZE, BOARD_AREA, "[data-card='T-40']", id="board_tablet"),
        pytest.param("board", STACKED_SIZE, BOARD_AREA, "[data-card='T-41']", id="board_stacked"),
        pytest.param("board", PHONE_SIZE, BOARD_AREA, "[data-card='T-41']", id="board_phone"),
        pytest.param("table", BOARD_SIZE, TABLE_AREA, "tr[data-id='T-41'] td:first-child", id="table"),
        pytest.param("table", STACKED_SIZE, TABLE_AREA, "tr[data-id='T-41'] td:first-child", id="table_narrow"),
    ],
)
def test_region_action(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, size: ViewportSize, area: str, last: str
) -> None:
    """表・ボードの上でホイールを回すと、その中だけが縦に動いて最後まで届き、下端が画面の中にある（正常系）。"""
    # 準備
    items = [make_item(f"T-{number}", status="未着手") for number in range(1, MANY_ITEMS + 1)]
    url = write_preview(*items, make_item("T-41", status="中止"))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=tasks&view={view}")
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
    url = write_preview(make_item("T-1", title="幅に収まらない列の並びを持つ一覧", status="未着手", tags=[{"name": "画面"}]))
    page.set_viewport_size(size)
    open_spa(page, url, f"?tab=tasks&view={view}")
    # 実行・検証
    assert_scrolls_sideways(page, area)


@pytest.mark.parametrize("size", [pytest.param(BOARD_SIZE, id="wide"), pytest.param(STACKED_SIZE, id="stacked")])
def test_board_bottom_when_few(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize) -> None:
    """ボードの下端の位置は、カードが少ない場合も多い場合と同じになる（正常系）。"""
    # 準備
    items = [make_item(f"T-{number}", status="未着手") for number in range(1, MANY_ITEMS)]
    url = write_preview(*items, make_item(f"T-{MANY_ITEMS}", status="未着手", tags=[{"name": FEW_TAG}]))
    page.set_viewport_size(size)
    # 実行・検証
    assert_same_board_bottom(page, lambda search: open_spa(page, url, f"?tab=tasks&view=board{search}"), "T")


def test_board_stacked(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """要素の幅が 720px 以下のボードは、列を縦に 1 列に並べて横にスクロールしない（正常系）。"""
    # 準備・実行
    page.set_viewport_size(STACKED_SIZE)
    open_spa(page, write_preview(make_item("T-1", status="未着手")), "?tab=tasks&view=board")
    # 検証
    expect(page.locator(BOARD_AREA)).to_have_class(re.compile(r"\bis-stacked\b"))
    assert_not_scrollable_sideways(page, BOARD_AREA)


@pytest.mark.parametrize(
    ("size", "left"), [pytest.param(BOARD_SIZE, 100, id="wide"), pytest.param(STACKED_SIZE, 0, id="stacked")]
)
def test_board_scroll_restored(
    page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize, left: int
) -> None:
    """ボードを縦・横にスクロールしてほかの画面へ移り、戻ると離れたときの位置へ戻す（正常系）。"""
    # 準備
    url = write_preview(*(make_item(f"T-{number}", status="未着手") for number in range(1, MANY_ITEMS + 1)))
    page.set_viewport_size(size)
    open_spa(page, url, "?tab=tasks&view=board")
    expect(page.locator("[data-card='T-1']")).to_be_visible()
    page.locator(BOARD_AREA).evaluate("(node, left) => { node.scrollTo(left, 300); }", left)
    page.wait_for_function(SAVED_BOARD_SCROLL_JS, arg=BOARD_AREA)
    # 実行
    page.get_by_role("link", name="検討事項").click()
    expect(page.locator("[data-card='T-1']")).to_have_count(0)
    page.get_by_role("link", name="タスク").click()
    # 検証
    expect(page.locator("[data-card='T-1']")).to_be_attached()
    page.wait_for_function(
        """([selector, left]) => {
            const area = document.querySelector(selector);
            return area?.scrollTop === 300 && area.scrollLeft === left;
        }""",
        arg=[BOARD_AREA, left],
    )


def test_board_background_drag(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードのカードの無い所を左へドラッグすると、ボードが横にスクロールする（正常系）。"""
    # 準備
    page.set_viewport_size(BOARD_SIZE)
    open_spa(page, write_preview(*(make_item(f"T-{number}", status="未着手") for number in range(1, 11))), "?tab=tasks&view=board")
    expect(page.locator("[data-card='T-1']")).to_be_visible()
    box = page.locator(BOARD_AREA).bounding_box()
    assert box is not None
    # 実行（カードの無い 2 列目の下のほうを押して左へ動かす）
    page.mouse.move(box["x"] + 450, box["y"] + 400)
    page.mouse.down()
    page.mouse.move(box["x"] + 250, box["y"] + 400, steps=5)
    page.mouse.up()
    # 検証
    page.wait_for_function("(selector) => document.querySelector(selector).scrollLeft > 0", arg=BOARD_AREA)


def test_board_comment_mark_visible(page: Page, write_commented_preview: WriteReviewPreview) -> None:
    """レビュー中のコメントがあるタスクのボードのカードにだけ、コメントのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_commented_preview()
    open_spa(page, url, "?tab=tasks&view=board")
    # 検証
    expect(page.locator("[data-card='T-1'] [title='コメント 1 件']")).to_have_count(1)
    expect(page.locator("[data-card='T-2'] [title^='コメント']")).to_have_count(0)


def test_removed_band_visible(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """選んだ時点でタスクを削除したときだけ削除した項目のバーを出す（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=tasks&diff=V-2")
    expect(page.get_by_role("region", name="この時点で削除した項目")).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=tasks&diff=pending")
    band = page.get_by_role("region", name="この時点で削除した項目")
    # 検証
    expect(band).to_be_visible()
    expect(band.get_by_role("listitem")).to_contain_text(["T-2"])


def test_add_button_label(page: Page, spa_preview: str) -> None:
    """項目を追加のボタンはアイコンだけで、読み上げの名前に種類を持ち、ツールチップは「項目追加」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks")
    # 検証
    expect(page.get_by_role("button", name="タスクの項目を追加")).to_have_attribute("data-tooltip", "項目追加")


def test_add_button_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """項目を追加は差分の表示をしていないときだけ出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=tasks")
    expect(page.get_by_role("button", name="タスクの項目を追加")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=tasks&diff=V-1")
    # 検証
    expect(page.get_by_role("button", name="タスクの項目を追加")).to_have_count(0)


def test_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集があるタスクにだけ、一覧の保存待ちのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(*edit_items(make_item, "T"), make_item("T-4", title="触らない項目"), edits=edit_edits(make_edit, "T"))
    open_spa(page, url, "?tab=tasks&view=table")
    # 検証
    expect(page.locator("tr[data-id='T-1']")).to_contain_text("保存待ち")
    expect(page.locator("tr[data-id='T-2']")).to_contain_text("保存で削除")
    expect(page.locator("tr[data-id='T-4']")).not_to_contain_text("保存")


def test_added_items_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """タスクの `item-add` が保存待ちにあるときは追加する項目を出し、差分の表示の間は出さない（正常系）。"""
    # 準備
    url, _ = write_edit_preview(
        make_item("T-1", title="今ある項目", status="進行中"),
        edits=(make_edit("E-1", target="new-1", op="item-add", key="tasks", value={"title": "足す項目", "task_type": "作業", "status": "進行中"}, before=None, base=None),),
    )
    # 実行
    open_spa(page, url, "?tab=tasks&view=board")
    # 検証
    expect(page.locator("[data-new-id]")).to_contain_text("足す項目")


# ─── タグの絞り込み・組み合わせ方・状態の保持 ───


def _tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def test_board_tag_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カードのタグを押すと詳細を開かずに f.tags に加え、履歴に 1 つ追加する（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="画面を作る", status="進行中", tags=_tags("画面")),
        make_item("T-2", title="保存を作る", status="進行中", tags=_tags("保存")),
    )
    open_spa(page, url, "?tab=tasks")
    # 実行
    page.locator("[data-card='T-1']").get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))
    expect(page.locator("[data-card='T-2']")).to_have_count(0)
    expect(page.get_by_role("complementary", name=re.compile("T-1"))).to_have_count(0)
    page.go_back()
    expect(page.locator("[data-card='T-2']")).to_be_visible()


def test_drawer_tag_match(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """既定は選んだタグを全て持つタスクだけを出し、「どれかを含む」でどれかを持つタスクを出す（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="画面を作る", status="進行中", tags=_tags("画面")),
        make_item("T-2", title="保存を作る", status="進行中", tags=_tags("保存")),
        make_item("T-3", title="両方を作る", status="進行中", tags=_tags("画面", "保存")),
    )
    open_spa(page, url, "?tab=tasks&f.tags=%E7%94%BB%E9%9D%A2|%E4%BF%9D%E5%AD%98")
    expect(page.locator("[data-card]")).to_have_count(1)
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    page.get_by_role("dialog", name="絞り込み").get_by_role("group", name="タグの組み合わせ方").get_by_text("どれかを含む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"tagmatch=any"))
    expect(page.locator("[data-card]")).to_have_count(3)
    expect(page.get_by_text("タグ（どれかを含む）: 画面", exact=True)).to_be_visible()


def test_filters_kept_in_tab(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ほかの画面から戻ると、そのタブに残した絞り込みの条件で開き、端末の保存領域には残さない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="画面を作る", status="進行中"),
        make_item("T-2", title="保存を作る", status="未着手"),
    )
    open_spa(page, url, "?tab=tasks&f.status=%E9%80%B2%E8%A1%8C%E4%B8%AD")
    expect(page.locator("[data-card]")).to_have_count(1)
    # 実行
    page.get_by_role("link", name="検討事項").click()
    page.get_by_role("link", name="タスク").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.status=%E9%80%B2%E8%A1%8C%E4%B8%AD"))
    expect(page.locator("[data-card]")).to_have_count(1)
    assert "filters" not in (as_str_or_none(cast("object", page.evaluate("JSON.stringify(localStorage)"))) or "")


def test_table_scroll_restored(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表をスクロールしてほかの画面へ移り、戻ると離れたときに見えていた行の位置へ戻す（正常系）。"""
    # 準備
    url = write_preview(*(make_item(f"T-{number}", title=f"タスク {number}", status="未着手") for number in range(1, MANY_TASKS + 1)))
    page.set_viewport_size({"width": 1280, "height": 600})
    open_spa(page, url, "?tab=tasks&view=table")
    area = page.locator(TABLE_SCROLL_SELECTOR)
    area.evaluate("(node) => { node.scrollTop = 300; node.dispatchEvent(new Event('scroll')); }")
    page.wait_for_function(SAVED_SCROLL_JS, arg=TABLE_SCROLL_SELECTOR)
    left_row = cast("object", page.evaluate(FIRST_VISIBLE_ROW_JS, TABLE_SCROLL_SELECTOR))
    # 実行
    page.get_by_role("link", name="検討事項").click()
    # タブのバーでの移動は履歴を増やさない（インターフェース定義『プレビューを開く』の制約「履歴」）ため、同じタブで表の URL を開き直す
    open_spa(page, url, "?tab=tasks&view=table")
    # 検証
    assert left_row not in (None, "T-1")
    expect(page.locator("tbody tr[data-id='T-1']")).to_be_attached()
    page.wait_for_function(
        f"([selector, row]) => ({FIRST_VISIBLE_ROW_JS})(selector) === row", arg=[TABLE_SCROLL_SELECTOR, left_row]
    )


# 単一ユースケース『項目を表で絞り込む』の『プリセットで開く』のプリセット
_PRESETS = [
    {"name": "画面の設計", "filter": {"and": [{"field": "tags", "op": "eq", "values": ["画面"]}, {"field": "tags", "op": "ne", "values": ["廃止"]}]}},
    {"name": "廃止する画面", "filter": {"field": "tags", "op": "eq", "values": ["画面", "廃止"], "match": "all"}},
    {"name": "通知", "filter": {"field": "tags", "op": "eq", "values": ["通知"]}},
]


def test_drawer_presets(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ドロワーでプリセットを選ぶと、簡易で表せる式は簡易に、表せない式は詳細に入り、状態の条件は残る（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="一覧の画面を作る", status="未着手", tags=_tags("画面")),
        make_item("T-2", title="廃止した画面を削除する", status="未着手", tags=_tags("画面", "廃止")),
        make_item("T-3", title="詳細パネルを作る", status="完了", tags=_tags("画面")),
        make_item("T-4", title="保存の形式を調べる", status="未着手", tags=_tags("データ")),
        settings={"summary": "絞り込みのプリセット", "links": [], "presets": _PRESETS},
    )
    open_spa(page, url, "?tab=tasks&f.status=%E6%9C%AA%E7%9D%80%E6%89%8B")
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証（0 件のプリセットも選択できるまま並ぶ）
    expect(dialog.get_by_role("button", name="通知 0 件")).to_be_enabled()
    # 実行
    dialog.get_by_role("button", name=re.compile("廃止する画面")).click()
    # 検証（簡易で表せる式）
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2(%7C|\|)%E5%BB%83%E6%AD%A2"))
    expect(page.locator("[data-card]")).to_have_count(1)
    expect(dialog.get_by_role("button", name=re.compile("廃止する画面"))).to_have_attribute("aria-pressed", "true")
    # 実行
    dialog.get_by_role("button", name=re.compile("画面の設計")).click()
    # 検証（簡易で表せない式）
    expect(page).to_have_url(re.compile(r"tx="))
    expect(dialog.get_by_role("radio", name="詳細")).to_be_checked()
    expect(page.locator("[data-card]")).to_have_count(1)
    expect(page.get_by_text("T-1", exact=True).first).to_be_visible()
    # 実行
    dialog.get_by_role("button", name="絞り込みを閉じる").click()
    page.reload()
    # 検証（再読み込みしても同じ条件で、式のチップを出す）
    expect(page.locator("[data-card]")).to_have_count(1)
    expect(page.get_by_role("button", name="タグ: 「画面」を含む かつ 「廃止」を含まない の条件を解除")).to_be_visible()


def test_preset_saved(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """絞り込みのドロワーで今のタグの条件をプリセットとして保存すると、件数つきでプリセットの並びに出し、該当しないプリセットは 0 件で出す（正常系）。"""
    # 準備
    url = write_preview(
        make_item("T-1", title="画面の作業", status="未着手", tags=[{"name": "画面"}]),
        make_item("T-2", title="廃止する作業", status="未着手", tags=[{"name": "画面"}, {"name": "廃止"}]),
        make_item("T-3", title="データの作業", status="完了", tags=[{"name": "データ"}]),
    )
    open_spa(page, url, "?tab=tasks&view=table")
    page.get_by_role("button", name="絞り込み").click()
    drawer = page.get_by_role("dialog", name="絞り込み")
    # 実行（「画面」と「廃止」で保存する）
    drawer.get_by_role("checkbox", name="画面").check()
    drawer.get_by_role("checkbox", name="廃止").check()
    drawer.get_by_role("button", name="プリセットとして保存").click()
    drawer.get_by_label("プリセットの名前").fill("廃止する画面")
    drawer.get_by_role("button", name="保存", exact=True).click()
    # 検証
    saved = drawer.get_by_role("button", name="廃止する画面 1 件")
    expect(saved).to_be_visible()
    expect(saved).to_have_attribute("aria-pressed", "true")
    # 実行（「データ」と「廃止」で保存する）
    drawer.get_by_role("checkbox", name="画面").uncheck()
    drawer.get_by_role("checkbox", name="データ").check()
    drawer.get_by_role("button", name="プリセットとして保存").click()
    drawer.get_by_label("プリセットの名前").fill("削除するデータ")
    drawer.get_by_role("button", name="保存", exact=True).click()
    # 検証
    empty = drawer.get_by_role("button", name="削除するデータ 0 件")
    expect(empty).to_be_visible()
    expect(empty).to_be_enabled()


# ─── 作成日時・更新日時と並べ替え（#186・#364） ───


def _dated_items(make_item: MakeItem) -> tuple[dict[str, object], ...]:
    """更新日時が T-1 < T-3 < T-2 の同じ状態の 3 件を返却する。"""
    return (
        make_item("T-1", title="一つ目", created="2026-11-01T00:00:00+00:00", updated="2026-11-02T00:00:00+00:00"),
        make_item("T-2", title="二つ目", created="2026-11-03T00:00:00+00:00", updated="2026-11-20T00:00:00+00:00"),
        make_item("T-3", title="三つ目", created="2026-11-02T00:00:00+00:00", updated="2026-11-10T00:00:00+00:00"),
    )


def _column_ids(page: Page) -> list[str]:
    """「未着手」の列のカードの ID を並び順に返却する。"""
    cards = page.get_by_role("list", name="未着手").locator("[data-card]")
    expect(cards.first).to_be_visible()
    return as_strs(cast("object", cards.evaluate_all("cards => cards.map((card) => card.dataset.card)")))


def test_board_card_sort_default(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは開いた直後は連番の順で、「並べ替え」の「連番」が押された見た目になる。カードに作成日時・更新日時を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=tasks")
    # 検証
    expect(page.get_by_role("group", name="並べ替え").get_by_role("button", name="連番")).to_have_attribute("aria-pressed", "true")
    assert _column_ids(page) == ["T-1", "T-2", "T-3"]
    expect(page.locator("[data-card='T-2'] [data-part='item-dates'] > span")).to_have_text(["作成 11/03 09:00", "更新 11/20 09:00"])


def test_board_card_sort_updated(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「更新日時」を押すと列の中が更新日時の新しい順になり、URL に `sort=-updated` が入る（正常系）。"""
    # 準備
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=tasks")
    # 実行
    page.get_by_role("group", name="並べ替え").get_by_role("button", name="更新日時").click()
    # 検証
    expect(page).to_have_url(re.compile(r"sort=-updated"))
    expect(page.locator("[data-card]").first).to_have_attribute("data-card", "T-2")
    assert _column_ids(page) == ["T-2", "T-3", "T-1"]


def test_table_date_columns(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表に作成日時・更新日時の列があり、セルは `time` で JST の日時を出す（正常系）。"""
    # 準備・実行
    page.clock.set_fixed_time(DATED_ITEMS_TODAY)
    open_spa(page, write_preview(*_dated_items(make_item)), "?tab=tasks&view=table")
    row = page.get_by_role("row").filter(has_text="二つ目")
    # 検証
    expect(page.get_by_role("columnheader", name=re.compile("更新日時"))).to_be_visible()
    expect(row.locator("time[datetime='2026-11-20T00:00:00+00:00']")).to_have_text("11/20 09:00")


def test_card_link_row_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """カードの進める検討事項の行のタイトルの中の D-1 をマーカーにし、乗せるとツールチップを出し、押すとカードの詳細を開く（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title=TARGET_TITLE, status="未決定"),
        make_item("D-2", title=LINKED_TITLE, status="未決定"),
        make_item("T-1", title="保存を作る", status="進行中", related=[{"to": "D-2", "type": "for"}]),
    )
    open_spa(page, url, "?tab=tasks")
    card = page.locator("[data-card='T-1']")
    marker = card.locator("[data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(card.locator("a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, card.locator("[data-id]"))
    marker.click()
    expect(page).to_have_url(re.compile(r"id=T-1"))


# ─── お気に入り ───


def test_favorite_star_on_board(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードのカードの右上の星を押すと登録・解除し、カードは開かない（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1", title="星の項目"))
    open_spa(page, url, "?tab=tasks&view=board")
    # 実行・検証
    assert_card_star_toggles(page, "T-1", "星の項目")


def test_favorite_column_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表の一番左に「お気に入り」の列を出し、見出しで並べ替える（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1"), make_item("T-2"), make_item("T-3"))
    seed_favorites(url, ["T-2"])
    open_spa(page, url, "?tab=tasks&view=table")
    # 実行・検証
    assert_star_column(page, "T-2")


def test_favorites_only_chip_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「お気に入りだけを表示する」の間はボードに「お気に入りのみ」のチップを出し、× で解除する（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1"), make_item("T-2"))
    seed_favorites(url, ["T-1"])
    seed_prefs(page, {"favoritesOnly": True})
    open_spa(page, url, "?tab=tasks&view=board")
    # 実行・検証
    assert_favorites_only_chip(page, "T-1", "T-2")


def test_drawer_changed_condition(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """絞り込みのドロワーの値の条件の先頭に「変更」の条件（値「未読の変更あり」）を並べる（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=tasks")
    # 実行
    page.get_by_role("button", name="絞り込み").click()
    dialog = page.get_by_role("dialog", name="絞り込み")
    # 検証
    expect(dialog.locator("fieldset:has(input[type=checkbox])").first.locator("legend")).to_contain_text("変更")
    expect(dialog.get_by_role("checkbox", name=re.compile("^未読の変更あり"))).to_be_enabled()


@pytest.mark.parametrize("view", ["board", "table"])
def test_moves_from_located(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """「一覧で場所を表示する」でボードのカード・表の行へフォーカスを移し、画面に入れる。↓・↑ で前後の項目を開き、フォーカスも移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*(make_item(f"T-{number}") for number in range(1, LOCATE_ITEMS + 1)))
    open_spa(page, url, f"?tab=tasks&view={view}&sort=id&id=T-{LOCATED_NUMBER}")
    # 実行・検証
    assert_moves_from_located(page, "T", view)


def test_board_loading_visible_when_library_late(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark を読み込む間は、ボードの位置に経過時間に応じた読み込み中の表示を出し、読み込みを終えるとタスクのボードに替える（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1"))
    # 実行・検証
    assert_board_loading(page, lambda: open_spa(page, url, "?tab=tasks&view=board"), page.locator("[data-card='T-1']"))


def test_board_unavailable_visible_when_timed_out(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark が待ちの上限を超えると、読み込み中の表示をタスクのボードを表示できない旨に替え、後から届いても変えない（異常系）。"""
    # 準備
    url = write_preview(make_item("T-1"))
    # 実行・検証
    assert_board_unavailable(page, lambda: open_spa(page, url, "?tab=tasks&view=board"), page.locator("[data-card='T-1']"))


def test_add_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「項目追加」で開いた入力を閉じた後は、「項目追加」のボタンへフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("T-1")), "?tab=tasks")
    # 実行・検証
    assert_add_focus_returns(page, "タスク")


@pytest.mark.parametrize("way", CLOSE_WAYS)
def test_filter_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, way: CloseWay) -> None:
    """絞り込みのドロワーを閉じた後は、トップバーの絞り込みのボタンへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("T-1")), "?tab=tasks")
    # 実行・検証
    assert_filter_focus_returns(page, way)


# ─── 一覧のページ（#1072） ───


def test_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表は 1 ページに 50 件を並べ、ページの切り替えを押すと、次のページを先頭から並べて履歴を 1 つ積む（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "T", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, url, "?tab=tasks&view=table&sort=id")
    # 実行・検証
    assert_pager_turns(page, "タスクの一覧", TABLE_ROWS, TABLE_AREA, "T")


def test_pager_position(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ページの切り替えを、行が少ないページでも画面の下端に留める（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "T", TWO_PAGES))
    page.set_viewport_size(PAGER_SIZE)
    # 実行
    open_spa(page, url, "?tab=tasks&view=table")
    # 検証
    assert_pager_kept_at_bottom(page, "タスクの一覧")


@pytest.mark.parametrize("view", ["board", "table"])
def test_pager_hidden_when_one_page(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str) -> None:
    """タスクが 50 件なら、どちらの表示形式でもページの切り替えを出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*many_items(make_item, "T", PAGE_SIZE, status="未着手")), f"?tab=tasks&view={view}")
    # 検証
    expect(page.locator("main [data-id='T-50']").first).to_be_attached()
    expect(page.locator("[data-list-pager]")).to_have_count(0)


def test_board_pager_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは 51 件以上の状態の列にのみページの切り替えを出し、押すとその列のみを切り替える（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "T", TWO_PAGES, status="未着手"), make_item("T-52", status="完了"))
    # 実行・検証
    assert_board_pager_turns(page, url, "tasks", "T", many="未着手", few="完了")


@pytest.mark.parametrize(
    ("view", "view_name", "label", "params"),
    [
        pytest.param("table", "表", "タスクの一覧", {"page": "2"}, id="table"),
        pytest.param("board", "ボード", "未着手の列", {"page.未着手": "2"}, id="board"),
    ],
)
def test_page_retained_state(
    page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, view_name: str, label: str, params: dict[str, str]
) -> None:
    """表示形式ごとの今のページを、再読み込みとほかのタブからの移動の後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    open_spa(page, write_preview(*many_items(make_item, "T", TWO_PAGES, status="未着手")), f"?tab=tasks&view={view}")
    # 実行・検証
    assert_page_retained(page, label, params, tab="tasks", view=view_name)
