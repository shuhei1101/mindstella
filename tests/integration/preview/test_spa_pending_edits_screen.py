"""画面設計『保存待ちのパネル.tsx』の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
import yaml
from playwright.sync_api import Locator, Page, Route, ViewportSize, expect
from preview_edit_helpers import added_edit, edit_edits, edit_items, read_items_file
from preview_escape_helpers import blur_focus
from preview_focus_helpers import assert_focused_without_tooltip, topbar_button
from preview_pending_helpers import assert_waiting, hold_requests, press_twice, settled_width
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import assert_below_topbar, open_spa

from integration.server.applied_claude_md_helpers import file_at, list_files, target_of, write_file
from workspace_fixtures import RECORD_DIR, MakeEdit, MakeItem, WriteEdits

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import WriteReviewPreview

# まとめて保存を断る応答の本文
BLOCKED_BODY = '{"type":"about:blank","title":"Conflict","status":409,"detail":"書き込めません","blocked":[{"id":"%s","reason":"invalid","detail":"書き込めない理由","refs":[]}]}'


def _open(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集を持つ画面でパネルを開く。"""
    url, _ = write_edit_preview(*edit_items(make_item, "D"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url, "?tab=decisions&panel=pending")


def test_undo_row(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """行の取り消すで 1 件を除外する（正常系）。"""
    _open(page, write_edit_preview, make_item, make_edit)
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    rows = panel.get_by_role("listitem")
    before = rows.count()
    panel.get_by_role("button", name="取り消す").first.click()
    expect(rows).to_have_count(before - 1)


# 取り消した後の記録の通知と再描画が終わるまで待つミリ秒
CANCEL_SETTLED_MS = 500


def test_undo_focus(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """キーボードで続けて取り消すと、次の行（次の項目の行を含む）の取り消すボタンへ、次の行が無ければ見出しへフォーカスを移し、再描画の後も保つ（正常系）。"""
    # 準備（D-1 の編集 2 件と D-2 の編集 1 件）
    url, _ = write_edit_preview(
        make_item("D-1"),
        make_item("D-2"),
        edits=(
            make_edit("E-1", target="D-1", key="title", value="後の題", before="D-1の題"),
            make_edit("E-2", target="D-1", key="answer", value="後の答え"),
            make_edit("E-3", target="D-2", key="title", value="後の題", before="D-2の題"),
        ),
    )
    open_spa(page, url, "?tab=decisions&panel=pending")
    first = _panel(page).locator("[data-cancel-edit='E-1']")
    second = _panel(page).locator("[data-cancel-edit='E-2']")
    third = _panel(page).locator("[data-cancel-edit='E-3']")
    heading = _panel(page).get_by_role("heading", name="保存待ち", exact=True)
    first.focus()
    # 実行（1 件目を取り消す）
    page.keyboard.press("Enter")
    # 検証（同じ項目の次の行）
    expect(first).to_have_count(0)
    expect(second).to_be_focused()
    page.wait_for_timeout(CANCEL_SETTLED_MS)
    expect(second).to_be_focused()
    # 実行（2 件目を取り消す）
    page.keyboard.press("Enter")
    # 検証（次の項目の行）
    expect(second).to_have_count(0)
    expect(third).to_be_focused()
    page.wait_for_timeout(CANCEL_SETTLED_MS)
    expect(third).to_be_focused()
    # 実行（最後の 1 件を取り消す）
    page.keyboard.press("Enter")
    # 検証（見出し）
    expect(third).to_have_count(0)
    expect(heading).to_be_focused()
    page.wait_for_timeout(CANCEL_SETTLED_MS)
    expect(heading).to_be_focused()


def test_blocked_list_moves_focus(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """書き込めない編集の通知へフォーカスを移し、一覧から行の取り消すボタンへ移る（異常系）。"""
    _open(page, write_edit_preview, make_item, make_edit)
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    edit_id = panel.locator("li[id^='pe-row-']").first.get_attribute("id")
    assert edit_id is not None

    def _refuse(route: Route) -> None:
        """まとめて保存を 409 で断る。"""
        route.fulfill(status=409, content_type="application/problem+json", body=BLOCKED_BODY % edit_id.removeprefix("pe-row-"))

    page.route("**/api/edits/save", _refuse)
    panel.get_by_role("button", name="まとめて保存する").click()
    alert = panel.get_by_role("alert")
    expect(alert).to_be_focused()
    expect(alert).to_contain_text("何も保存していません")
    alert.get_by_role("listitem").first.get_by_role("button").click()
    expect(panel.locator(f"#{edit_id} button")).to_be_focused()
    expect(panel).to_contain_text("書き込めない理由")


# ─── 画面設計の要素の確認項目 ───

# 保存した通知を出しておく秒数の前後（ミリ秒）
SAVED_SHOWN_MS = 4_500
SAVED_GONE_MS = 1_500


def _open_emptied(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """1 件の編集を溜めたパネルを開き、その編集を取り消して保存待ちを 0 件にする。"""
    url, _ = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="D-1", key="title", value="新しい題", before="D-1の題"),))
    open_spa(page, url, "?tab=decisions&panel=pending")
    _panel(page).get_by_role("button", name="D-1 のタイトルの編集を取り消す").click()


def _panel(page: Page) -> Locator:
    """保存待ちのパネルを返却する。"""
    return page.get_by_role("complementary", name="保存待ちの編集")


def test_heading_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """パネルの見出しは「保存待ち」と件数で、開いたときに見出しへフォーカスを移す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, make_edit)
    heading = _panel(page).get_by_role("heading", level=2)
    # 検証
    expect(heading).to_have_text("保存待ち")
    expect(_panel(page)).to_contain_text("3 件")
    expect(heading).to_be_focused()


def test_blocked_notice_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """書き込めない編集の通知は、直前の保存が 409 で書き込めない編集が残っているときだけ出す（異常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, make_edit)
    panel = _panel(page)
    expect(panel.get_by_role("alert")).to_have_count(0)
    edit_id = panel.locator("li[id^='pe-row-']").first.get_attribute("id")
    assert edit_id is not None
    page.route("**/api/edits/save", lambda route: route.fulfill(status=409, content_type="application/problem+json", body=BLOCKED_BODY % edit_id.removeprefix("pe-row-")))
    # 実行
    panel.get_by_role("button", name="まとめて保存する").click()
    # 検証
    expect(panel.get_by_role("alert")).to_contain_text("1 件の編集を書き込めないため、何も保存していません。")
    expect(panel.get_by_role("alert")).to_contain_text("書き込めない編集を取り消してから、もう一度保存してください。")


def test_unreachable_notice_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """つながらない通知は、直前の保存がサーバーに届かなかったときだけ出し、保存待ちの編集は残す（異常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, make_edit)
    panel = _panel(page)
    page.route("**/api/edits/save", lambda route: route.abort())
    # 実行
    panel.get_by_role("button", name="まとめて保存する").click()
    alert = panel.get_by_role("alert")
    # 検証
    expect(alert).to_contain_text("サーバーにつながらないため、保存できませんでした。")
    expect(alert).to_contain_text("保存待ちの編集は残っています。サーバーを再起動してから、もう一度保存してください。")
    expect(panel.locator("li[id^='pe-row-']")).to_have_count(3)


def test_undo_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """取り消すの文言は「取り消す」で、読み上げの名前は「{ID} の{何を}の編集を取り消す」（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, make_edit)
    undo = _panel(page).get_by_role("button", name="D-1 のタイトルの編集を取り消す")
    # 検証
    expect(undo).to_have_text("取り消す")


def test_empty_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集が 0 件のときは「保存待ちの編集はありません。」と出す（正常系）。"""
    # 準備・実行（1 件を溜めたパネルを開き、取り消して 0 件にする）
    _open_emptied(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_text("保存待ちの編集はありません。")).to_be_visible()


def test_empty_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集が 1 件以上あるときは空の状態を出さない（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_text("保存待ちの編集はありません。")).to_have_count(0)


def test_count_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存する件数は「{n} 件（うち削除 {m} 件）をワークスペースに書き込みます」（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_text("3 件（うち削除 1 件）をワークスペースに書き込みます")).to_be_visible()


def test_count_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集が 0 件のときは保存する件数を出さない（正常系）。"""
    # 準備・実行（1 件を溜めたパネルを開き、取り消して 0 件にする）
    _open_emptied(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_text("をワークスペースに書き込みます")).to_have_count(0)


def test_save_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """削除を含むときは「まとめて保存する（{m} 件を削除）」、含まないときは「まとめて保存する」（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, make_edit)
    expect(_panel(page).get_by_role("button", name="まとめて保存する")).to_have_text("まとめて保存する（1 件を削除）")
    # 実行
    _panel(page).get_by_role("button", name="D-2 の項目を削除の編集を取り消す").click()
    # 検証
    expect(_panel(page).get_by_role("button", name="まとめて保存する")).to_have_text("まとめて保存する")


def test_save_enabled(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """まとめて保存するは、保存待ちの編集が 0 件のときは押せない（正常系）。"""
    # 準備・実行（1 件を溜めたパネルを開き、取り消して 0 件にする）
    _open_emptied(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_role("button", name="まとめて保存する")).to_be_disabled()


def test_normal_when_pressed_again_while_saving(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存を待つ間にもう一度押しても保存は 1 回で、文言を替えずに押せなくし、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="D-1", key="answer", value="案 A にする", before=None),))
    sets_before = len(_change_sets(root))
    open_spa(page, url, "?tab=decisions&panel=pending")
    held = hold_requests(page, "**/api/edits/save", "POST")
    button = _panel(page).get_by_role("button", name="まとめて保存する")
    width = settled_width(button)
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, width)
    expect(button).to_have_text("まとめて保存する")
    held.release()
    expect(page.get_by_role("status").filter(has_text="件を保存しました。")).to_have_text("1 件を保存しました。")
    assert next(item for item in read_items_file(root, "decisions.yaml") if item["id"] == "D-1")["answer"] == "案 A にする"
    assert len(_change_sets(root)) == sets_before + 1


def _change_sets(root: Path) -> list[dict[str, object]]:
    """ワークスペースの changes.yaml の変更の回の並び（無ければ空）。"""
    path = root / RECORD_DIR / "changes.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))["sets"] if path.is_file() else []


def test_saved_notice_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """全て書き込めたら「{n} 件を保存しました。」を status で出し、パネルを閉じる（正常系）。"""
    # 準備
    url, _ = write_edit_preview(make_item("D-1"), make_item("D-2"), edits=(make_edit("E-1", target="D-1", key="title", value="D-1の新しい題", before="D-1の題"), make_edit("E-2", target="D-2", key="title", value="D-2の新しい題", before="D-2の題")))
    open_spa(page, url, "?tab=decisions&panel=pending")
    # 実行
    _panel(page).get_by_role("button", name="まとめて保存する").click()
    # 検証
    expect(page.get_by_role("status").filter(has_text="件を保存しました。")).to_have_text("2 件を保存しました。")
    expect(_panel(page)).to_have_count(0)


def test_saved_notice_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存した通知は全て書き込めてから 5 秒の間だけ出す（正常系）。"""
    # 準備
    url, _ = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="D-1", key="title", value="D-1の新しい題", before="D-1の題"),))
    open_spa(page, url, "?tab=decisions&panel=pending")
    notice = page.get_by_role("status").filter(has_text="件を保存しました。")
    # 実行
    _panel(page).get_by_role("button", name="まとめて保存する").click()
    expect(notice).to_be_visible()
    page.wait_for_timeout(SAVED_SHOWN_MS)
    shown = notice.count()
    page.wait_for_timeout(SAVED_GONE_MS)
    # 検証
    assert shown == 1
    expect(notice).to_have_count(0)


def test_scrim_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """グレーアウトは幅 901px 以上で出し、押すとパネルを閉じる。幅 900px 以下では出さない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 900, "height": 800})
    _open(page, write_edit_preview, make_item, make_edit)
    scrim = page.locator("[data-scrim]")
    expect(scrim).to_be_hidden()
    # 実行
    page.set_viewport_size({"width": 1280, "height": 800})
    expect(scrim).to_be_visible()
    scrim.click(position={"x": 1000, "y": 400})
    # 検証
    expect(_panel(page)).to_have_count(0)


def test_close_by_escape(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """パネルの中で Esc を押すと閉じ、保存待ちの編集は残る（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, make_edit)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page.get_by_role("button", name="保存待ち").first).to_contain_text("3")

# ─── パネルの上端（トップバーの下） ───


@pytest.mark.parametrize(
    "size",
    [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_panel_below_topbar(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, size: ViewportSize) -> None:
    """パネルはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    _open(page, write_edit_preview, make_item, make_edit)
    # 検証
    assert_below_topbar(page, _panel(page))


def test_scrim_below_topbar(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """幅 901px 以上のグレーアウトはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    # 実行
    _open(page, write_edit_preview, make_item, make_edit)
    # 検証
    assert_below_topbar(page, page.locator("[data-scrim]"))


def test_group_heading_id_markers(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """まとまりの見出しのタイトルの中の記録にある D-1 をマーカーにし、乗せるとツールチップを出し、見出しのボタンの aria-describedby で読み上げる（正常系）。"""
    # 準備
    url, _ = write_edit_preview(
        make_item("D-1", title=TARGET_TITLE, status="未決定"),
        make_item("D-2", title=LINKED_TITLE, status="未決定"),
        edits=(make_edit("E-1", target="D-2", key="answer", value="案 A で進める", before=None),),
    )
    open_spa(page, url, "?tab=decisions&panel=pending")
    heading = page.get_by_role("complementary", name="保存待ちの編集").locator("h3 button").filter(has_text="D-2")
    marker = heading.locator("[data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(heading.locator("[data-record-id='D-99'], a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, heading)


def test_left_width_shared(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """幅 901px 以上では、そのタブに残した左のパネルの幅（コメントの一覧と共有）で開き、幅の区切りは持たない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    _open(page, write_edit_preview, make_item, make_edit)
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    expect(panel).to_be_visible()
    assert panel.evaluate("(e) => e.getBoundingClientRect().width") == 384
    # 実行
    page.evaluate("localStorage.setItem('mindmap-left-panel-width' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''), '500')")
    page.reload()
    # 検証
    expect(panel).to_be_visible()
    assert panel.evaluate("(e) => e.getBoundingClientRect().width") == 500
    expect(panel.get_by_role("separator")).to_have_count(0)


def test_close_tooltip(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """閉じるボタンのツールチップは「閉じる（Esc）」（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, make_edit)
    # 検証
    expect(_panel(page).get_by_role("button", name="保存待ちの編集を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")


def test_escape_when_focus_outside(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """フォーカスがパネルの外にあっても、保存待ちのパネルのみを開いている間の Esc でパネルを閉じる（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, make_edit)
    blur_focus(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)


def _open_two_edits(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """D-1 のタイトルの編集と、追加するタスクの編集を 1 件ずつ持つワークスペースで、保存待ちのパネルを開く。"""
    url, _ = write_edit_preview(
        make_item("D-1"),
        edits=(
            make_edit("E-1", target="D-1", key="title", value="後の題", before="D-1の題"),
            added_edit(make_edit, "E-2", "new-1", "tasks", title="足すタスク", task_type="作業", status="未着手"),
        ),
    )
    open_spa(page, url, "?tab=decisions&panel=pending")


def test_focus_after_save(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """まとめて保存してパネルが閉じた後は、保存待ちのボタンが無いため、`main` へフォーカスを移す（正常系）。"""
    # 準備
    _open_two_edits(page, write_edit_preview, make_item, make_edit)
    # 実行
    _panel(page).get_by_role("button", name="まとめて保存する").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(topbar_button(page, "保存待ち")).to_have_count(0)
    expect(page.get_by_role("main")).to_be_focused()


def test_focus_after_close_when_emptied(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """編集を全て取り消してから閉じた後は、保存待ちのボタンが無いため、`main` へフォーカスを移す（正常系）。"""
    # 準備
    _open_emptied(page, write_edit_preview, make_item, make_edit)
    expect(_panel(page).get_by_text("保存待ちの編集はありません。")).to_be_visible()
    # 実行
    _panel(page).get_by_role("button", name="保存待ちの編集を閉じる").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page.get_by_role("main")).to_be_focused()


def test_switch_between_headings(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """パネルを開いたまま、項目の見出しから詳細パネル、追加する項目の見出しから追加する入力へ切り替えて前に出し、閉じると最後に押した見出しへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    _open_two_edits(page, write_edit_preview, make_item, make_edit)
    detail = page.get_by_role("complementary", name="詳細")
    adding = page.get_by_role("complementary", name="タスクを追加")
    added = _panel(page).locator("h3 button").filter(has_text="足すタスク")
    # 実行
    _panel(page).locator("h3 button").filter(has_text="D-1").click()
    # 検証
    expect(detail).to_be_visible()
    # 実行
    added.click()
    # 検証
    expect(adding).to_be_visible()
    expect(detail).to_have_count(0)
    # 実行
    adding.get_by_role("button", name="追加の入力を閉じる").click()
    # 検証
    expect(adding).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    expect(added).to_be_focused()


def test_focus_when_heading_removed(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """見出しから開いた詳細パネルを閉じる前にその編集を取り消すと、閉じた後はパネルの見出しへフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    _open_two_edits(page, write_edit_preview, make_item, make_edit)
    heading = _panel(page).locator("h3 button").filter(has_text="D-1")
    heading.click()
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_be_visible()
    # 実行
    _panel(page).get_by_role("button", name="D-1 のタイトルの編集を取り消す").click()
    expect(heading).to_have_count(0)
    detail.get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(detail).to_have_count(0)
    assert_focused_without_tooltip(page, _panel(page).get_by_role("heading", name="保存待ち", exact=True))


@pytest.mark.parametrize(
    ("file_path", "scope", "title"),
    [
        pytest.param("workspace/CLAUDE.local.md", "ワークスペース", "CLAUDE.local.md", id="local"),
        pytest.param("workspace/CLAUDE.md", "ワークスペース", "workspace/CLAUDE.md", id="workspace"),
        pytest.param("CLAUDE.md", "上のフォルダ", "{parent}/CLAUDE.md", id="ancestor"),
    ],
)
def test_claude_md_group_visible(
    page: Page,
    tmp_path: Path,
    write_edit_preview: WriteReviewPreview,
    write_edits: WriteEdits,
    make_item: MakeItem,
    make_edit: MakeEdit,
    file_path: str,
    scope: str,
    title: str,
) -> None:
    """CLAUDE.md の編集はファイルごとのまとまりに「本文」の行で出し、見出しを押すとそのファイルのペインを開く（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    url, root = write_edit_preview(make_item("D-1"))
    path = write_file(tmp_path / file_path, "- 決まり\n")
    file = file_at(list_files(url), path)
    write_edits(
        root,
        make_edit(
            "E-1", target=file["target"], key="body", value="- 新しい決まり\n", before="- 決まり\n", base=None, file={"real_path": str(path)}
        ),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=pending")
    # 検証
    name = title.format(parent=tmp_path.name)
    heading = _panel(page).get_by_role("heading", level=3)
    expect(heading).to_contain_text(scope)
    expect(heading.get_by_text(name, exact=True)).to_be_visible()
    expect(_panel(page).locator("#pe-row-E-1")).to_contain_text("本文")
    expect(_panel(page).get_by_role("button", name=f"{name} の本文の編集を取り消す", exact=True)).to_be_visible()
    # 実行
    heading.get_by_role("button").click()
    # 検証
    page.wait_for_url(f"**rule={file['id']}**")
    expect(page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True)).to_be_visible()


def test_claude_md_blocked_name(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, write_edits: WriteEdits, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """書き込めない CLAUDE.md の編集は、知らせの一覧に「{まとまりの見出しのタイトル} の本文」で出す（異常系）。"""
    # 準備（溜めた後に、上のフォルダの CLAUDE.md が書き換わっている）
    url, root = write_edit_preview(make_item("D-1"))
    path = write_file(tmp_path / "CLAUDE.md", "- 書き換えた決まり\n")
    write_edits(
        root,
        make_edit(
            "E-1", target=target_of(path), key="body", value="- 新しい決まり\n", before="- 決まり\n", base=None, file={"real_path": str(path)}
        ),
    )
    open_spa(page, url, "?tab=decisions&panel=pending")
    # 実行
    _panel(page).get_by_role("button", name="まとめて保存する").click()
    # 検証
    notice = _panel(page).get_by_role("alert")
    expect(notice.get_by_role("button", name=f"{tmp_path.name}/CLAUDE.md の本文", exact=True)).to_be_visible()
    assert path.read_text(encoding="utf-8") == "- 書き換えた決まり\n"
