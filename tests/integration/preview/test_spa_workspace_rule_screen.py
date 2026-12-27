"""画面設計『CLAUDE.md のペイン』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, expect
from preview_a11y_checks import axe_rule_results
from preview_body_scroll_helpers import (
    LONG_BODY,
    SCROLLABLE_REGION_RULE,
    assert_focus_outline_inside,
    assert_scrollable_at_top,
    assert_scrolls_to_end,
    block_web_fonts,
    scroll_area_to,
    tab_to,
)
from preview_edit_helpers import read_edits_file, wait_no_saved_edits, wait_saved_edit
from preview_embed_helpers import CLIPBOARD_PERMISSIONS
from preview_escape_helpers import blur_focus
from preview_library_helpers import (
    LIBRARY_DRAWN_MS,
    LIBRARY_TIMEOUT_MS,
    LOADING_TEXT,
    MDMARK_URL,
    HeldLibrary,
    LoadingWatch,
    hold_library,
    watch_loading,
)
from preview_review_edit_helpers import (
    RECORDING_NAME,
    open_edit_screen,
    write_edit_workspace,
)
from preview_spa_helpers import SELECT_BETWEEN_JS, assert_beside, open_spa, press_selection_search
from preview_voice_helpers import start_recording

from integration.server.applied_claude_md_helpers import (
    commit_all,
    file_at,
    link_file,
    list_files,
    write_file,
)
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, link_original

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from preview_fixture_types import StartFakeTranscriber, StartVoicePreview, WriteReviewPreview

    from integration.server.applied_claude_md_helpers import HomeServer
    from integration.server.register_helpers import LockFiles
    from workspace_fixtures import (
        MakeComment,
        MakeEdit,
        MakeItem,
        MakeThread,
        MakeWorkspace,
        WriteComments,
    )

# ペインを開く search
RULE_SEARCH = "?tab=decisions&rule=local"

# タブのバーの「CLAUDE.md」タブ
CLAUDE_MD_TAB = "nav[aria-label=項目の種類] a[data-tab=claude-md]"

# 一覧の再取得と再試行を待って、知らせが出るまでの上限（ミリ秒）
NOTICE_TIMEOUT_MS = 10_000

# 決まり R1 の 1 行の表を持つ CLAUDE.local.md
LOCAL_RULE_R1 = "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n"

# 決まり R1・R2 の 2 行の表を持つ CLAUDE.local.md
LOCAL_RULE_R1_R2 = (
    "| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n| 図 | 図は左から右へ描く | S-1 |\n"
)


def _pane(page: Page) -> Locator:
    """CLAUDE.md のペインを返却する。"""
    return page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True)


def _row(page: Page, file_id: object) -> Locator:
    """「CLAUDE.md」タブの一覧の、`id` のファイルの行を返却する。"""
    return page.locator(f"button[data-claude-md='{file_id}']")


def _open_from_list(page: Page, file_id: object = "local") -> None:
    """「CLAUDE.md」タブの一覧から、`id` のファイルをペインに開く。"""
    page.locator(CLAUDE_MD_TAB).click()
    _row(page, file_id).click()
    expect(_pane(page)).to_be_visible()


def _open(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, content: str | None) -> Path:
    """CLAUDE.local.md の本文を持つワークスペースで、CLAUDE.md のペインを開く。content が None なら CLAUDE.local.md を作らない。"""
    url, root = write_edit_preview(make_item("D-1"))
    if content is not None:
        (root / "CLAUDE.local.md").write_text(content, encoding="utf-8")
    open_spa(page, url, RULE_SEARCH)
    expect(_pane(page)).to_be_visible()
    return root


def _open_staged(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, before: str
) -> Path:
    """CLAUDE.local.md の R1 の表を、R1・R2 の表にする保存待ちの編集を持つワークスペースを作る。before は溜めたときの本文。"""
    url, root = write_edit_preview(
        make_item("D-1"),
        edits=(make_edit("E-1", target="local-rule", key="body", value=LOCAL_RULE_R1_R2, before=before, base=None),),
    )
    (root / "CLAUDE.local.md").write_text(LOCAL_RULE_R1, encoding="utf-8")
    open_spa(page, url, "?tab=decisions")
    return root


def _block_by_saving(page: Page) -> None:
    """保存待ちのパネルからまとめて保存し、書き込めない編集を残してパネルを閉じる（異常系の準備）。"""
    page.get_by_role("button", name=re.compile(r"^保存待ち")).click()
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    panel.get_by_role("button", name="まとめて保存する").click()
    expect(panel.get_by_role("alert")).to_be_visible()
    panel.get_by_role("button", name="保存待ちの編集を閉じる").click()
    expect(panel).to_have_count(0)


def test_pane_restored_on_reload(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """開いているかを URL の rule に持ち、再読み込みしても開いたままにする（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 実行
    page.reload()
    # 検証
    expect(_pane(page)).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))


def test_pane_replaced_by_item(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """項目を開くと rule を削除して詳細パネルに替える（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 実行
    page.locator("[data-id]").filter(has_text="D-1の題").click()
    # 検証
    expect(_pane(page)).to_have_count(0)
    expect(page).to_have_url(re.compile(r"id=D-1"))
    expect(page).not_to_have_url(re.compile(r"rule="))


def test_heading_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """見出しは「CLAUDE.local.md」で、開いたときに見出しへフォーカスを移す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    heading = _pane(page).get_by_role("heading", level=2)
    # 検証
    expect(heading).to_have_text("CLAUDE.local.md")
    expect(heading).to_be_focused()


def test_staged_marker_visible(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """保存待ちのマーカーは、ローカルルールの保存待ちの編集があるときだけ出す（正常系）。"""
    # 準備
    _open_staged(page, write_edit_preview, make_item, make_edit, LOCAL_RULE_R1)
    # 実行
    _open_from_list(page)
    # 検証
    expect(_pane(page).get_by_text("保存待ち", exact=True)).to_be_visible()


def test_staged_marker_hidden(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """保存待ちの編集が無ければ、保存待ちのマーカーを出さない（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page).get_by_text("保存待ち", exact=True)).to_have_count(0)


def test_close(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """閉じるでペインを閉じて rule を削除し、「CLAUDE.md」タブへフォーカスを戻す（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 実行
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    # 検証
    expect(_pane(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"rule="))
    expect(page.locator(CLAUDE_MD_TAB)).to_be_focused()


def test_close_when_opened_from_list(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """一覧から開いたペインを閉じると、押した行へフォーカスを戻す（正常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    write_file(root / LOCAL_RULE_FILE)
    open_spa(page, url, "?tab=claude-md")
    _open_from_list(page)
    # 実行
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    # 検証
    expect(_pane(page)).to_have_count(0)
    expect(_row(page, "local")).to_be_focused()


def test_description_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """説明は、決まりを適用する範囲と、変更の方法を示す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page)).to_contain_text(
        "このワークスペースのみに適用する決まりです。AI も毎ターン追記・修正します。"
    )


def test_load_failed_notice_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """本文を取得できなければ、読み込めない知らせを出す（異常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    write_file(root / LOCAL_RULE_FILE)
    page.route("**/api/claude-md/local", lambda route: route.fulfill(status=500, json={"detail": "本文を取得できません"}))
    # 実行
    open_spa(page, url, RULE_SEARCH)
    # 検証
    expect(_pane(page).get_by_role("alert")).to_have_text(
        "CLAUDE.md を読み込めませんでした。ペインを閉じて、もう一度開いてください。", timeout=NOTICE_TIMEOUT_MS
    )


def _broken_link(path: Path) -> None:
    """リンク先の無いリンクにする。"""
    link_file(path, path.parent / "missing.md")


def _no_read(path: Path) -> None:
    """参照する権限の無いファイルにする。"""
    write_file(path).chmod(0o200)


def _not_utf8(path: Path) -> None:
    """UTF-8 でないバイト列のファイルにする。"""
    path.write_bytes(b"\xff\xfe\x00broken")


def _folder(path: Path) -> None:
    """フォルダにする。"""
    path.mkdir()


@pytest.mark.parametrize(
    ("place", "reason"),
    [
        pytest.param(_broken_link, "リンク先のファイルがありません。", id="broken-link"),
        pytest.param(_no_read, "ファイルを参照する権限がありません。", id="permission"),
        pytest.param(_not_utf8, "文字コードが UTF-8 ではないため、読み込めません。", id="not-utf8"),
        pytest.param(_folder, "通常のファイルではないため、読み込めません。", id="folder"),
    ],
)
@pytest.mark.usefixtures("lock_files")
def test_unreadable_reason_visible(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, place: Callable[[Path], None], reason: str
) -> None:
    """参照できないファイルは理由を出し、本文・空の表示・説明・「編集する」を出さない（異常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    place(root / LOCAL_RULE_FILE)
    # 実行
    open_spa(page, url, RULE_SEARCH)
    # 検証
    pane = _pane(page)
    expect(pane.get_by_role("alert")).to_have_text(reason)
    expect(pane.locator(".md")).to_have_count(0)
    expect(pane.get_by_text("CLAUDE.local.md はまだありません。")).to_have_count(0)
    expect(pane.get_by_text("このワークスペースのみに適用する決まりです。")).to_have_count(0)
    expect(pane.get_by_role("button", name="編集する")).to_have_count(0)
    expect(pane.get_by_role("button", name="パスをコピー")).to_be_visible()


def test_not_found_notice_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """開いているファイルが削除されると、見つからない知らせのみを出し、見出しを「CLAUDE.md」にする（異常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    shared = write_file(root / "shared.md")
    write_file(root / LOCAL_RULE_FILE, "@shared.md\n")
    open_spa(page, url, f"?tab=decisions&rule={file_at(list_files(url), shared)['id']}")
    pane = _pane(page)
    expect(pane.get_by_role("heading", level=2)).to_have_text("shared.md")
    # 実行
    shared.unlink()
    # 検証
    expect(pane.get_by_role("alert")).to_have_text(
        "このファイルは見つかりません。削除されたか、適用の対象から外れています。", timeout=NOTICE_TIMEOUT_MS
    )
    expect(pane.get_by_role("heading", level=2)).to_have_text("CLAUDE.md")
    expect(pane.locator(".md")).to_have_count(0)
    expect(pane.get_by_role("button", name="パスをコピー")).to_have_count(0)
    expect(pane.get_by_role("textbox")).to_have_count(0)


def test_copy_path_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """見出しのバーの編集するの右に、読み上げの名前とツールチップが「パスをコピー」のボタンを出す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    pane = _pane(page)
    copy = pane.get_by_role("button", name="パスをコピー")
    # 検証
    expect(copy).to_be_visible()
    expect(copy).to_have_attribute("data-tooltip", "パスをコピー")
    edit_box = pane.get_by_role("button", name="編集する").bounding_box()
    copy_box = copy.bounding_box()
    assert edit_box is not None
    assert copy_box is not None
    assert copy_box["x"] > edit_box["x"]


def test_copy_path_action(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """パスのコピーを押すと、CLAUDE.local.md の絶対パスをクリップボードへ書き込み、ツールチップを「コピーしました」にする（正常系）。"""
    # 準備
    page.context.grant_permissions(CLIPBOARD_PERMISSIONS)
    root = _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    copy = _pane(page).get_by_role("button", name="パスをコピー")
    # 実行
    copy.click()
    # 検証
    expect(copy).to_have_attribute("data-tooltip", "コピーしました")
    assert cast("object", page.evaluate("navigator.clipboard.readText()")) == f"{root}/CLAUDE.local.md"


def test_copy_path_action_when_missing(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """CLAUDE.local.md が無くても、作る場所の絶対パスをクリップボードへ書き込む（正常系）。"""
    # 準備
    page.context.grant_permissions(CLIPBOARD_PERMISSIONS)
    root = _open(page, write_edit_preview, make_item, None)
    copy = _pane(page).get_by_role("button", name="パスをコピー")
    # 実行
    copy.click()
    # 検証
    expect(copy).to_have_attribute("data-tooltip", "コピーしました")
    assert cast("object", page.evaluate("navigator.clipboard.readText()")) == f"{root}/CLAUDE.local.md"


def test_blocked_reason_visible(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """直前の保存でローカルルールの編集が書き込めなければ、書き込めない理由を出す（異常系）。"""
    # 準備
    _open_staged(page, write_edit_preview, make_item, make_edit, "| 対象 | 決まり | 出典 |\n")
    _block_by_saving(page)
    # 実行
    _open_from_list(page)
    # 検証
    expect(_pane(page).get_by_role("alert")).to_contain_text("溜めた後に CLAUDE.local.md が書き換わっています")
    expect(_pane(page).get_by_text("書き込めない", exact=True)).to_be_visible()


def test_discard(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """編集を取り消すで保存待ちの編集を除外し、今の CLAUDE.local.md の本文の表示に戻す（正常系）。"""
    # 準備
    root = _open_staged(page, write_edit_preview, make_item, make_edit, "| 対象 | 決まり | 出典 |\n")
    _block_by_saving(page)
    _open_from_list(page)
    # 実行
    _pane(page).get_by_role("button", name="編集を取り消す").click()
    # 検証
    wait_no_saved_edits(page)
    expect(_pane(page).get_by_role("alert")).to_have_count(0)
    expect(_pane(page).get_by_role("cell", name="図は左から右へ描く")).to_have_count(0)
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible()
    assert read_edits_file(root)["items"] == []


def test_edit_initial_value(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """「編集する」を押すと、今の CLAUDE.local.md の本文を初期値にした本文の入力に切り替える（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 実行
    _pane(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1)
    expect(_pane(page).get_by_role("button", name="編集する")).to_have_attribute("aria-pressed", "true")
    expect(_pane(page).get_by_role("button", name="編集する")).to_have_attribute("data-tooltip", "編集を終える")


def test_edit_initial_value_when_staged(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """溜めた本文があれば、それを本文の入力の初期値にする（正常系）。"""
    # 準備
    _open_staged(page, write_edit_preview, make_item, make_edit, LOCAL_RULE_R1)
    _open_from_list(page)
    # 実行
    _pane(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1_R2)


def test_body_shows_staged(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """本文の表示は、溜めた本文があればそれを Markdown で描く（正常系）。"""
    # 準備
    _open_staged(page, write_edit_preview, make_item, make_edit, LOCAL_RULE_R1)
    # 実行
    _open_from_list(page)
    # 検証
    expect(_pane(page).get_by_role("cell", name="図は左から右へ描く")).to_be_visible()


def test_body_shows_content(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """本文の表示は、溜めた本文が無ければ今の CLAUDE.local.md の本文を Markdown で描く（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible()


def test_empty_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """CLAUDE.local.md が無く、溜めた本文も無ければ、空の表示を出す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, None)
    # 検証
    expect(_pane(page).get_by_text("CLAUDE.local.md はまだありません。見出しの「編集する」から記載できます。")).to_be_visible()


def test_input_spellcheck(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """本文の入力はスペルチェックをせず、最低 12 行分の高さを持つ（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 実行
    _pane(page).get_by_role("button", name="編集する").click()
    # 検証
    textarea = _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")
    expect(textarea).to_have_attribute("spellcheck", "false")
    expect(textarea).to_have_attribute("rows", "12")


def test_apply(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """適用で入力した本文を保存待ちに溜め、本文の表示に戻す。CLAUDE.local.md は書き換えない（正常系）。"""
    # 準備
    root = _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    # 実行
    _pane(page).get_by_role("button", name="適用").click()
    # 検証
    wait_saved_edit(page, "body", LOCAL_RULE_R1_R2, op="set")
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_count(0)
    expect(_pane(page).get_by_role("cell", name="図は左から右へ描く")).to_be_visible()
    expect(_pane(page).get_by_text("保存待ち", exact=True)).to_be_visible()
    assert (root / "CLAUDE.local.md").read_text(encoding="utf-8") == LOCAL_RULE_R1


def test_apply_without_change(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """入力を変えていなければ、溜めずに本文の表示に戻す（正常系）。"""
    # 準備
    root = _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    # 実行
    _pane(page).get_by_role("button", name="適用").click()
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_count(0)
    expect(_pane(page).get_by_text("保存待ち", exact=True)).to_have_count(0)
    assert not (root / ".mindstella" / "edits.yaml").exists()


def test_cancel(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """キャンセルで入力を捨てて本文の表示に戻す（正常系）。"""
    # 準備
    root = _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    # 実行
    _pane(page).get_by_role("button", name="キャンセル").click()
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_count(0)
    expect(_pane(page).get_by_role("cell", name="図は左から右へ描く")).to_have_count(0)
    assert not (root / ".mindstella" / "edits.yaml").exists()


def test_close_with_unapplied_input_dismissed(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """適用していない入力があるまま閉じると破棄してよいかを確認し、「キャンセル」か外側の押下で断ればペインと入力を残す（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    dialog = page.get_by_role("dialog", name="適用していない入力を破棄しますか")
    # 実行
    dialog.get_by_role("button", name="キャンセル").click()
    # 検証
    expect(dialog).to_have_count(0)
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1_R2)
    expect(page).to_have_url(re.compile(r"rule=local"))
    # 実行（外側の幕を押す）
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    expect(dialog).to_be_visible()
    page.mouse.click(5, 5)
    # 検証
    expect(dialog).to_have_count(0)
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1_R2)
    expect(page).to_have_url(re.compile(r"rule=local"))


def test_close_with_unapplied_input_accepted(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """適用していない入力があるまま閉じて破棄すると、入力を捨ててペインを閉じる（正常系）。"""
    # 準備
    root = _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    dialog = page.get_by_role("dialog", name="適用していない入力を破棄しますか")
    # 実行
    dialog.get_by_role("button", name="入力を破棄").click()
    # 検証
    expect(_pane(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"rule="))
    assert not (root / ".mindstella" / "edits.yaml").exists()


def test_reload_with_unapplied_input(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """適用していない入力があるままタブを閉じると、ブラウザの離脱の確認を出す（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").press_sequentially("| 図 |")
    # 実行
    with page.expect_event("dialog") as dialog_info:
        page.close(run_before_unload=True)
    # 検証
    assert dialog_info.value.type == "beforeunload"
    dialog_info.value.dismiss()


def _full(page: Page) -> Locator:
    """CLAUDE.md の全画面を返却する。"""
    return page.get_by_role("dialog", name="CLAUDE.md", exact=True)


def test_tab_switch(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """本文とコメントの切り替えは「本文」を選んで始め、「コメント」でレビュー中のコメントを出し、URL を変えない（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    main = _pane(page).get_by_role("button", name="本文", exact=True)
    comments = _pane(page).get_by_role("button", name="コメント", exact=True)
    expect(main).to_have_attribute("aria-pressed", "true")
    url = page.url
    # 実行
    comments.click()
    # 検証
    expect(comments).to_have_attribute("aria-pressed", "true")
    expect(_pane(page).get_by_text("レビュー中のコメントはありません。")).to_be_visible()
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_have_count(0)
    assert page.url == url
    # 実行
    main.click()
    # 検証
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible()


def test_edit_selects_main(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """「コメント」を選んでいるときに「編集する」を押すと「本文」の入力に切り替え、入力の間は切り替えとコメントの入力を出さない（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="コメント", exact=True).click()
    # 実行
    _pane(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1)
    expect(_pane(page).get_by_role("button", name="本文", exact=True)).to_have_count(0)
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md へのコメント")).to_have_count(0)


def test_comment_form_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """ペインの下端に、ラベル「CLAUDE.local.md へのコメント」のコメントの入力を出す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md へのコメント")).to_be_visible()


def test_selection_search_action(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """本文の文字を選んで検索のボタンを押すと、選んだ文字列で全体の検索を開き、コメントの入力に箇所を添えない（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, "資料には出典を書く\n")
    paragraph = "mdmark-comments p"
    expect(_pane(page).locator(paragraph)).to_have_text("資料には出典を書く")
    # 検証（文字を選ぶ前は出ない）
    expect(_pane(page).locator("button.mdmark-selection-action").filter(visible=True)).to_have_count(0)
    # 実行
    press_selection_search(_pane(page), lambda: cast("object", page.evaluate(SELECT_BETWEEN_JS, [paragraph, "出典を書く", "出典を書く"])))
    # 検証
    page.wait_for_function("(query) => new URL(location.href).searchParams.get('q') === query", arg="出典を書く")
    assert cast("object", page.evaluate("new URL(location.href).searchParams.get('search')")) == "1"
    expect(_pane(page).locator("form blockquote")).to_have_count(0)


def test_history_buttons(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """URL を直接開いたときは、戻る・進むを押せない見た目（aria-disabled）にして title で理由を出す（正常系）。"""
    # 準備・実行
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    back = _pane(page).get_by_role("button", name="前の項目へ戻る")
    forward = _pane(page).get_by_role("button", name="次の項目へ進む")
    # 検証
    expect(back).to_have_attribute("aria-disabled", "true")
    expect(back).to_have_attribute("data-tooltip", "前の項目はありません")
    expect(forward).to_have_attribute("aria-disabled", "true")
    expect(forward).to_have_attribute("data-tooltip", "次の項目はありません")


def test_full_screen(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """全画面表示で全画面を開き、閉じるを出さずに「元の大きさに戻す」を出し、Esc でペインに戻して「全画面表示」へフォーカスを戻す。選んだタブは共有する（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="コメント", exact=True).click()
    # 実行
    _pane(page).get_by_role("button", name="全画面表示").click()
    # 検証
    full = _full(page)
    expect(full).to_be_visible()
    expect(full.get_by_role("button", name="元の大きさに戻す")).to_be_visible()
    expect(full.get_by_role("button", name="CLAUDE.local.md を閉じる")).to_have_count(0)
    expect(full.get_by_role("button", name="コメント", exact=True)).to_have_attribute("aria-pressed", "true")
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(full).to_have_count(0)
    expect(_pane(page).get_by_role("button", name="全画面表示")).to_be_focused()
    expect(page).to_have_url(re.compile(r"rule=local"))


@pytest.mark.parametrize("width", [pytest.param(700, id="narrow"), pytest.param(900, id="boundary")])
def test_full_screen_hidden_when_narrow(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, width: int
) -> None:
    """幅 900px 以下では全画面表示を出さない（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": width, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる")).to_be_visible()
    expect(_pane(page).get_by_role("button", name="全画面表示")).to_have_count(0)


def test_full_screen_visible_when_wide(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """幅 901px では全画面表示を出す（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 901, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    expect(_pane(page).get_by_role("button", name="全画面表示")).to_be_in_viewport(ratio=1)


@pytest.mark.parametrize("width", [pytest.param(320, id="narrowest"), pytest.param(390, id="phone"), pytest.param(900, id="boundary")])
def test_full_screen_restore_when_narrowed(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, width: int
) -> None:
    """全画面を開いたまま幅 900px 以下へ狭めても、「元の大きさに戻す」の全体をスクロールせずに出し、押すとペインに戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="全画面表示").click()
    expect(_full(page)).to_be_visible()
    # 実行
    page.set_viewport_size({"width": width, "height": 800})
    # 検証
    restore = _full(page).get_by_role("button", name="元の大きさに戻す")
    expect(restore).to_be_in_viewport(ratio=1)
    # 実行
    restore.click()
    # 検証
    expect(_full(page)).to_have_count(0)
    expect(_pane(page)).to_be_visible()


def test_pane_covers_when_narrow(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """幅 900px では、ペインを画面いっぱいに重ねる（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 900, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    assert _pane(page).bounding_box() == {"x": 0, "y": 0, "width": 900, "height": 800}


def test_pane_beside_when_wide(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """幅 901px では、ペインを詳細パネルと同じ既定の幅で本文の右に並べる（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 901, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証
    assert_beside(page.locator("main#main"), _pane(page), width=640)


def test_tab_reset_on_close(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """ペインを閉じると、選んだタブを「本文」に戻す（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="コメント", exact=True).click()
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    # 実行
    _open_from_list(page)
    # 検証
    expect(_pane(page).get_by_role("button", name="本文", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible()


def test_full_screen_focus_returned_when_narrowed(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """全画面を開いている間に「全画面表示」を出さない幅へ狭めて閉じると、ペインの見出しへフォーカスを移す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    _pane(page).get_by_role("button", name="全画面表示").click()
    expect(_full(page)).to_be_visible()
    # 実行
    page.set_viewport_size({"width": 700, "height": 800})
    page.keyboard.press("Escape")
    # 検証
    expect(_full(page)).to_have_count(0)
    expect(_pane(page).get_by_role("heading", name="CLAUDE.local.md")).to_be_focused()


def _open_mdmark_held(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> tuple[HeldLibrary, LoadingWatch]:
    """mdmark の読み込みを止め、mdmark を使用しない概要の画面から、R1 の本文を持つ CLAUDE.md のペインを開く。"""
    url, root = write_edit_preview(make_item("D-1"))
    (root / "CLAUDE.local.md").write_text(LOCAL_RULE_R1, encoding="utf-8")
    held = hold_library(page, MDMARK_URL)
    watch = watch_loading(page)
    page.clock.install()
    open_spa(page, url, "?tab=overview")
    _open_from_list(page)
    held.wait_requested()
    return held, watch


def test_body_loading_visible_when_library_late(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """mdmark を読み込む間は、1 秒以上で本文の位置に読み込み中の表示を出し、読み込みを終えると本文に替える（正常系）。"""
    # 準備・実行
    held, watch = _open_mdmark_held(page, write_edit_preview, make_item)
    # 検証
    expect(_pane(page).get_by_role("status").filter(has_text=LOADING_TEXT)).to_be_visible()
    assert watch.unexpected() == []
    # 実行
    held.release()
    # 検証
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible(timeout=LIBRARY_DRAWN_MS)
    expect(_pane(page).locator("[data-library-loading]")).to_have_count(0)


def test_body_loading_visible_when_edit_canceled(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """mdmark を待つ間に編集を開いて取り消しても、1 秒を数え直さずに読み込み中の表示を出す（正常系）。"""
    # 準備
    _, watch = _open_mdmark_held(page, write_edit_preview, make_item)
    loading = _pane(page).get_by_role("status").filter(has_text=LOADING_TEXT)
    expect(loading).to_be_visible()
    # 実行
    _pane(page).get_by_role("button", name="編集する").click()
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_value(LOCAL_RULE_R1)
    watch.clear()
    _pane(page).get_by_role("button", name="キャンセル").click()
    # 検証
    expect(loading).to_be_visible()
    assert watch.texts()[:1] == [LOADING_TEXT]


def test_body_when_library_timed_out(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """mdmark が待ちの上限を超えると、読み込めない旨と原文を出す（異常系）。"""
    # 準備
    _open_mdmark_held(page, write_edit_preview, make_item)
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証
    expect(_pane(page).get_by_text("mdmark を読み込めないため、本文を原文のまま出しています。")).to_be_visible()
    expect(_pane(page).get_by_text("| 検討事項 | 案は 3 つまで | D-1 |")).to_be_visible()
    expect(_pane(page).locator("[data-library-loading]")).to_have_count(0)


def test_header_tooltips(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """見出しの閉じるボタンのツールチップは「閉じる」、全画面の元の大きさに戻すボタンは「元の大きさに戻す（Esc）」（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    # 検証（ペイン）
    expect(_pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる")).to_have_attribute("data-tooltip", "閉じる")
    # 実行
    _pane(page).get_by_role("button", name="全画面表示").click()
    # 検証（全画面）
    expect(_full(page).get_by_role("button", name="元の大きさに戻す")).to_have_attribute("data-tooltip", "元の大きさに戻す（Esc）")


def test_escape_keeps_pane(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """CLAUDE.md のペインは Esc で閉じない（正常系）。"""
    # 準備
    _open(page, write_edit_preview, make_item, LOCAL_RULE_R1)
    blur_focus(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_pane(page)).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))


def test_full_screen_escape_when_confirming(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """全画面に破棄の確認を重ねている間の Esc は確認のみを閉じ、次の Esc で全画面を閉じる（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    url, root = write_edit_preview(make_item("D-1"))
    (root / "CLAUDE.local.md").write_text(LOCAL_RULE_R1, encoding="utf-8")
    open_spa(page, url, "?tab=decisions")
    _open_from_list(page)
    expect(_pane(page)).to_be_visible()
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    _pane(page).get_by_role("button", name="全画面表示").click()
    expect(_full(page)).to_be_visible()
    page.go_back()
    confirm = page.get_by_role("dialog", name="適用していない入力を破棄しますか")
    expect(confirm).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(confirm).to_have_count(0)
    expect(_full(page)).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_full(page)).to_have_count(0)
    expect(_pane(page)).to_be_visible()


def test_full_screen_restored_when_recording_opened(
    page: Page,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """全画面で録音していた入力欄を音声入力中の表示で開くと、ペインを閉じた後でも、全画面の「コメント」を開く（正常系）。"""
    # 準備（全画面の修正の入力で録音し、全画面とペインを閉じる）
    fake = start_fake_transcriber("done")
    url, _ = write_edit_workspace(start_voice_preview, fake.url, make_item, make_thread, make_comment, write_comments, "rule")
    open_edit_screen(page, url, "rule")
    _pane(page).get_by_role("button", name="全画面表示").click()
    full = _full(page)
    row = full.locator("li[data-comment='C-1']")
    row.get_by_role("button", name=re.compile("を修正$")).click()
    form = row.locator("form[data-part=edit]")
    start_recording(form)
    full.get_by_role("button", name="元の大きさに戻す").click()
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    expect(_pane(page)).to_have_count(0)
    # 実行
    page.get_by_role("banner").get_by_role("button", name=RECORDING_NAME).click()
    # 検証
    expect(full.get_by_role("button", name=re.compile("^コメント（"))).to_have_attribute("aria-pressed", "true")
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()


def test_review_buttons_label(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> None:
    """レビュー中のコメントの「修正」「削除」の読み上げの名前は、「CLAUDE.local.md へのコメント」で始める（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), comments=(make_comment("C-1", target="local-rule", body="出典の書き方も決める"),))
    open_spa(page, url, RULE_SEARCH)
    # 実行
    _pane(page).get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile("^コメント")).click()
    # 検証
    row = _pane(page).locator("li[data-comment='C-1']")
    expect(row.get_by_role("button", name="CLAUDE.local.md へのコメントを修正", exact=True)).to_be_visible()
    expect(row.get_by_role("button", name="CLAUDE.local.md へのコメントを削除", exact=True)).to_be_visible()


# ─── ワークスペースルールの表示とルールごとの違い ───

# ワークスペースルールのペインを開く search
WORKSPACE_RULE_SEARCH = "?tab=decisions&rule=workspace"

# 原本へのリンクでない知らせの文
NOT_LINKED_TEXT = (
    "原本へのリンクではないファイルです。内容はこのワークスペースのみに適用され、全てのワークスペースに共通の決まりは適用されません。"
)


# 原本ではないファイルを指すリンクの知らせの文と、そのファイルの本文
OTHER_LINK_TEXT = "原本ではないファイルを指すリンクです。全てのワークスペースに共通の決まりは適用されません。"
OTHER_BODY = "支出を記録するアプリ\n"


def _open_workspace_rule(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, repository: Path
) -> tuple[Path, Path]:
    """直下の CLAUDE.md が原本を指すリンクのワークスペースで、ワークスペースルールのペインを開き、フォルダと原本のパスを返却する。"""
    url, root = write_edit_preview(make_item("D-1"))
    original = link_original(root, repository)
    open_spa(page, url, WORKSPACE_RULE_SEARCH)
    expect(_pane(page)).to_be_visible()
    return root, original


def test_heading_label_when_workspace(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """ワークスペースルールの見出しは「CLAUDE.md」で、原本の本文を描く（正常系）。"""
    # 準備・実行
    _open_workspace_rule(page, write_edit_preview, make_item, tmp_path / "repository")
    # 検証
    expect(_pane(page).get_by_role("heading", level=2)).to_have_text("CLAUDE.md")
    expect(_pane(page).locator(".md")).to_contain_text("図は左から右へ描く")


def _shared_original(root: Path, outside: Path, _lock_files: LockFiles) -> Path:
    """直下の CLAUDE.md を、Git で管理しているワークスペースルールの原本を指すリンクにする。"""
    link_original(root, outside)
    commit_all(outside)
    return root / WORKSPACE_RULE_FILE


def _missing_workspace(root: Path, _outside: Path, _lock_files: LockFiles) -> Path:
    """直下の CLAUDE.md を配置しない。"""
    return root / WORKSPACE_RULE_FILE


def _ancestor(root: Path, _outside: Path, _lock_files: LockFiles) -> Path:
    """上のフォルダに、書き込める CLAUDE.md を配置する。"""
    return write_file(root.parent / WORKSPACE_RULE_FILE)


def _locked_ancestor(root: Path, outside: Path, lock_files: LockFiles) -> Path:
    """上のフォルダに、書き込む権限の無い CLAUDE.md を配置する。"""
    path = _ancestor(root, outside, lock_files)
    lock_files(path)
    return path


SHARED_NOTE = "全てのワークスペースに適用する決まりです。"
OTHERS_NOTE = "変更は、ほかのワークスペースにも適用されます。"
LOCKED_NOTE = "書き込む権限がないため、画面から編集できません。"
GIT_NOTE = "保存した変更は、Git にコミットされません。"


@pytest.mark.parametrize(
    ("place", "notes", "edit_count"),
    [
        pytest.param(_shared_original, [SHARED_NOTE, GIT_NOTE], 1, id="original"),
        pytest.param(_missing_workspace, [SHARED_NOTE], 0, id="missing"),
        pytest.param(_ancestor, [OTHERS_NOTE], 1, id="ancestor"),
        pytest.param(_locked_ancestor, [LOCKED_NOTE], 0, id="locked"),
    ],
)
def test_description_when_other_file(
    page: Page,
    tmp_path: Path,
    write_edit_preview: WriteReviewPreview,
    make_item: MakeItem,
    lock_files: LockFiles,
    place: Callable[[Path, Path, LockFiles], Path],
    notes: list[str],
    edit_count: int,
) -> None:
    """説明は適用する範囲・編集の影響・編集できない理由を 1 文ごとに並べ、「編集する」は書き込めるファイルのみに出す（正常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    path = place(root, tmp_path / "repository", lock_files)
    # 実行
    open_spa(page, url, f"?tab=decisions&rule={file_at(list_files(url), path)['id']}")
    # 検証
    pane = _pane(page)
    expect(pane.get_by_text(re.compile("決まりです。|適用されます。$|編集できません。$|コミットされません。$"))).to_have_text(notes)
    expect(pane.get_by_role("button", name="編集する")).to_have_count(edit_count)


def _plain_file(path: Path, _outside: Path) -> None:
    """直下の CLAUDE.md を、通常のファイルにする。"""
    write_file(path, OTHER_BODY)


def _outside_link(path: Path, outside: Path) -> None:
    """直下の CLAUDE.md を、ワークスペースの外部のファイルを指すリンクにする。"""
    link_file(path, write_file(outside / "other.md", OTHER_BODY))


@pytest.mark.parametrize(
    ("place", "notice"),
    [pytest.param(_plain_file, NOT_LINKED_TEXT, id="file"), pytest.param(_outside_link, OTHER_LINK_TEXT, id="other-link")],
)
def test_not_linked_notice_visible(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem, place: Callable[[Path, Path], None], notice: str
) -> None:
    """直下の CLAUDE.md が原本へのリンクでなければ、実体の場所に応じた知らせを出し、下にそのファイルの本文を出す（正常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    place(root / WORKSPACE_RULE_FILE, tmp_path)
    # 実行
    open_spa(page, url, WORKSPACE_RULE_SEARCH)
    # 検証
    expect(_pane(page).get_by_text(notice)).to_be_visible()
    expect(_pane(page).get_by_role("alert")).to_have_count(0)
    expect(_pane(page).get_by_text(SHARED_NOTE)).to_have_count(0)
    expect(_pane(page).locator(".md")).to_contain_text("支出を記録するアプリ")


@pytest.mark.parametrize(
    ("file_path", "scope"),
    [
        pytest.param("workspace/CLAUDE.md", "ワークスペース", id="workspace"),
        pytest.param("CLAUDE.md", "上のフォルダ", id="ancestor"),
    ],
)
def test_paths_visible(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem, file_path: str, scope: str
) -> None:
    """適用範囲の札と絶対パスはどちらのタブでも出し、リンク先のパスは「本文」のタブのみに出す（正常系）。"""
    # 準備
    url, _root = write_edit_preview(make_item("D-1"))
    real = write_file(tmp_path / "originals" / "rules.md")
    path = link_file(tmp_path / file_path, real)
    # 実行
    open_spa(page, url, f"?tab=decisions&rule={file_at(list_files(url), path)['id']}")
    # 検証
    pane = _pane(page)
    expect(pane.get_by_text(scope, exact=True)).to_be_visible()
    expect(pane.get_by_text(str(path), exact=True)).to_be_visible()
    expect(pane.get_by_text("リンク先", exact=True)).to_be_visible()
    expect(pane.get_by_text(str(real), exact=True)).to_be_visible()
    # 実行（「コメント」のタブを選ぶ）
    pane.get_by_role("button", name="コメント", exact=True).click()
    # 検証
    expect(pane.get_by_text(scope, exact=True)).to_be_visible()
    expect(pane.get_by_text(str(path), exact=True)).to_be_visible()
    expect(pane.get_by_text("リンク先", exact=True)).to_have_count(0)


def test_user_scope_visible(page: Page, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """アカウントの設定フォルダの CLAUDE.md は、適用範囲の札を「ユーザー」にする（正常系）。"""
    # 準備
    path = write_file(home_server.home / ".claude" / "CLAUDE.md")
    url = home_server.serve(make_workspace())
    # 実行
    open_spa(page, url, f"?tab=claude-md&rule={file_at(list_files(url), path)['id']}")
    # 検証
    expect(_pane(page).get_by_text("ユーザー", exact=True)).to_be_visible()
    expect(_pane(page).get_by_text(str(path), exact=True)).to_be_visible()


def test_path_expanded(page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """4 行に収まらないパスは折りたたみ、「続きを表示」で全文を開き、ペインを開き直すと折りたたむ（正常系）。"""
    # 準備（リンク先のみが 4 行に収まらない）
    url, root = write_edit_preview(make_item("D-1"))
    real = write_file(tmp_path / "/".join(["long-folder-name-" * 10] * 4) / "rules.md")
    link_file(root / LOCAL_RULE_FILE, real)
    open_spa(page, url, RULE_SEARCH)
    pane = _pane(page)
    more = pane.get_by_role("button", name="リンク先のパスの続きを表示")
    text = pane.get_by_text(str(real), exact=True)
    folded = text.locator("xpath=..").bounding_box()
    expect(more).to_have_attribute("aria-expanded", "false")
    expect(pane.get_by_role("button", name="パスの続きを表示", exact=True)).to_have_count(0)
    # 実行
    more.click()
    # 検証
    less = pane.get_by_role("button", name="リンク先のパスを折りたたむ")
    expect(less).to_have_attribute("aria-expanded", "true")
    opened = text.locator("xpath=..").bounding_box()
    assert folded is not None
    assert opened is not None
    assert opened["height"] > folded["height"]
    # 実行（ペインを閉じて開き直す）
    pane.get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    _open_from_list(page)
    # 検証
    expect(more).to_have_attribute("aria-expanded", "false")


def test_long_file_name(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """長いファイル名は見出しの末尾を省略し、見出しのボタンを押し出さず、全文を絶対パスに出す（正常系）。"""
    # 準備
    url, root = write_edit_preview(make_item("D-1"))
    path = write_file(root / f"{'long-name-' * 20}.md")
    write_file(root / LOCAL_RULE_FILE, f"@{path.name}\n")
    # 実行
    open_spa(page, url, f"?tab=decisions&rule={file_at(list_files(url), path)['id']}")
    # 検証
    heading = _pane(page).get_by_role("heading", level=2)
    expect(heading).to_have_text(path.name)
    assert cast("object", heading.evaluate("(element) => element.scrollWidth > element.clientWidth")) is True
    expect(_pane(page).get_by_role("button", name=f"{path.name} を閉じる")).to_be_in_viewport(ratio=1)
    expect(_pane(page).get_by_text(str(path), exact=True)).to_be_visible()


def test_staged_body_visible_when_link_broken(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """リンク先のファイルが無ければ、リンク先のパスと理由を出し、溜めた本文を下に出す（異常系）。"""
    # 準備
    url, root = write_edit_preview(
        make_item("D-1"), edits=(make_edit("E-1", target="local-rule", key="body", value=LOCAL_RULE_R1, before=None, base=None),)
    )
    missing = tmp_path / "missing.md"
    link_file(root / LOCAL_RULE_FILE, missing)
    # 実行
    open_spa(page, url, RULE_SEARCH)
    # 検証
    expect(_pane(page).get_by_role("alert")).to_have_text("リンク先のファイルがありません。")
    expect(_pane(page).get_by_text(str(missing), exact=True)).to_be_visible()
    expect(_pane(page).get_by_role("cell", name="案は 3 つまで")).to_be_visible()
    expect(_pane(page).get_by_text("CLAUDE.local.md はまだありません。")).to_have_count(0)


def test_empty_label_when_workspace(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """CLAUDE.md が無ければ、原本の場所の設定の方法を示し、パスのコピーを出さない（正常系）。"""
    # 準備
    url, _ = write_edit_preview(make_item("D-1"))
    # 実行
    open_spa(page, url, WORKSPACE_RULE_SEARCH)
    # 検証
    expect(
        _pane(page).get_by_text(
            "まだ配置されていません。設定ファイル ~/.config/mindstella/settings.yaml の repository.path に、MindStella のリポジトリの場所を指定してください。"
        )
    ).to_be_visible()
    expect(_pane(page).get_by_role("button", name="パスをコピー")).to_have_count(0)


def test_copy_path_action_when_linked(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """ワークスペースルールがリンクなら、リンクの向き先の原本のパスをコピーする（正常系）。"""
    # 準備
    page.context.grant_permissions(CLIPBOARD_PERMISSIONS)
    _root, original = _open_workspace_rule(page, write_edit_preview, make_item, tmp_path / "repository")
    copy = _pane(page).get_by_role("button", name="パスをコピー")
    # 実行
    copy.click()
    # 検証
    expect(copy).to_have_attribute("data-tooltip", "コピーしました")
    assert cast("object", page.evaluate("navigator.clipboard.readText()")) == str(original)


def test_comment_form_when_rule_switched(
    page: Page, tmp_path: Path, write_edit_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """コメントの入力のラベルは表示しているルールのファイル名で、書きかけの文字を別のルールへ引き継がず、開き直すと戻す（正常系）。"""
    # 準備
    root, _original = _open_workspace_rule(page, write_edit_preview, make_item, tmp_path / "repository")
    (root / LOCAL_RULE_FILE).write_text(LOCAL_RULE_R1, encoding="utf-8")
    form = _pane(page).get_by_role("textbox", name="CLAUDE.md へのコメント")
    with page.expect_response(lambda response: response.url.endswith("/api/drafts") and response.request.method == "PUT"):
        form.fill("原本への書きかけ")
    # 実行（ローカルルールに替える）
    _open_from_list(page)
    # 検証
    expect(page).to_have_url(re.compile(r"rule=local"))
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md へのコメント")).to_have_value("")
    # 実行（ワークスペースルールへ戻る）
    _pane(page).get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    expect(page).to_have_url(re.compile(r"rule=workspace"))
    expect(form).to_have_value("原本への書きかけ")


def test_review_comments_when_workspace(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment
) -> None:
    """レビュー中のコメントは表示しているルールへのもののみを並べ、「修正」「削除」の名前をそのファイル名で始める（正常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("D-1"),
        comments=(make_comment("C-1", target="workspace-rule", body="原本の決まり"), make_comment("C-2", target="local-rule", body="手元の決まり")),
    )
    link_original(root, tmp_path / "repository")
    open_spa(page, url, WORKSPACE_RULE_SEARCH)
    # 実行
    _pane(page).get_by_role("button", name="コメント（1 件）").click()
    # 検証
    rows = _pane(page).locator("li[data-comment]")
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text("原本の決まり")
    expect(rows.get_by_role("button", name="CLAUDE.md へのコメントを修正", exact=True)).to_be_visible()
    expect(rows.get_by_role("button", name="CLAUDE.md へのコメントを削除", exact=True)).to_be_visible()


def test_discard_confirm_when_opening_workspace(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment
) -> None:
    """適用していない入力があるままワークスペースルールを開くと、破棄してよいかを確認し、破棄すると替える（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    url, root = write_review_preview(make_item("D-1"), comments=(make_comment("C-1", target="workspace-rule", body="原本の決まり"),))
    link_original(root, tmp_path / "repository")
    (root / LOCAL_RULE_FILE).write_text(LOCAL_RULE_R1, encoding="utf-8")
    open_spa(page, url, RULE_SEARCH)
    _pane(page).get_by_role("button", name="編集する").click()
    _pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文").fill(LOCAL_RULE_R1_R2)
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント")).click()
    page.get_by_role("button", name="レビュー中の書き込みを確かめる（1 件）").click()
    # 実行
    page.locator("li[data-comment='C-1']").get_by_role("button").filter(has_text="CLAUDE.md").click()
    dialog = page.get_by_role("dialog", name="適用していない入力を破棄しますか")
    # 検証
    expect(dialog).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))
    # 実行（破棄する）
    dialog.get_by_role("button", name="入力を破棄").click()
    # 検証
    expect(page).to_have_url(re.compile(r"rule=workspace"))
    expect(_pane(page).get_by_role("heading", level=2)).to_have_text("CLAUDE.md")
    expect(_pane(page).get_by_role("textbox", name="CLAUDE.local.md の本文")).to_have_count(0)


# ペインの本文のスクロール領域
RULE_AREA = "aside[aria-label='CLAUDE.md のペイン'] [data-selection-scope]"


def test_body_at_top_when_back_to_other_rule(page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """スクロールしたローカルルールから「前の項目へ戻る」でワークスペースルールに戻ると、本文を先頭から表示する（正常系）。"""
    # 準備（ワークスペースルールから、一覧からローカルルールを開く）
    page.set_viewport_size({"width": 1280, "height": 520})
    block_web_fonts(page)
    url, root = write_review_preview(make_item("D-1"))
    link_original(root, tmp_path / "repository", "ワークスペースルールの先頭\n\n" + LONG_BODY)
    (root / LOCAL_RULE_FILE).write_text("ローカルルールの先頭\n\n" + LONG_BODY, encoding="utf-8")
    open_spa(page, url, WORKSPACE_RULE_SEARCH)
    expect(_pane(page).get_by_text("ワークスペースルールの先頭", exact=True)).to_be_visible()
    _open_from_list(page)
    expect(_pane(page).get_by_text("ローカルルールの先頭", exact=True)).to_be_visible()
    scroll_area_to(page, RULE_AREA, 400)
    # 実行
    _pane(page).get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    expect(_pane(page).get_by_text("ワークスペースルールの先頭", exact=True)).to_be_visible()
    assert_scrollable_at_top(page, RULE_AREA, 400)


def test_body_keyboard_scroll(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """フォーカスできる要素の無い長い本文でも、見出しから Tab で「CLAUDE.md のペインの本文」へ移ってキーボードで末尾までスクロールでき、axe の `scrollable-region-focusable` に該当しない。全画面の中でも同じ（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 520})
    _open(page, write_edit_preview, make_item, LONG_BODY)
    region = _pane(page).get_by_role("region", name="CLAUDE.md のペインの本文")
    expect(region.get_by_text("120 番目の段落", exact=True)).to_be_attached()
    expect(_pane(page).get_by_role("heading", level=2)).to_be_focused()
    # 実行
    tab_to(page, region)
    # 検証
    assert_focus_outline_inside(region)
    assert_scrolls_to_end(page, region)
    expect(region.get_by_text("120 番目の段落", exact=True)).to_be_in_viewport()
    assert axe_rule_results(page, RULE_AREA, SCROLLABLE_REGION_RULE)["violations"] == []
    # 実行（全画面）
    _pane(page).get_by_role("button", name="全画面表示").click()
    full_region = _full(page).get_by_role("region", name="CLAUDE.md のペインの本文")
    tab_to(page, full_region)
    # 検証
    assert_focus_outline_inside(full_region)
    assert_scrolls_to_end(page, full_region)
    assert axe_rule_results(page, "[role=dialog] [data-selection-scope]", SCROLLABLE_REGION_RULE)["violations"] == []
