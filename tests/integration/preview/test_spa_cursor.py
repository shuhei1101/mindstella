"""押せる要素のカーソル（モジュール構成『プレビュー / React』の補足「カーソル」）の、プレビューの画面での結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, Route, expect
from preview_pending_helpers import hold_requests
from preview_spa_helpers import open_spa

from integration.cursor_helpers import pressable_cursors

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview

    from workspace_fixtures import MakeComment, MakeEdit, MakeItem, MakePost, MakeThread

# 削除を溜めた項目を D-2 が指しているため書き込めないときの、まとめて保存の応答
REFERENCED_BODY = (
    '{"type":"about:blank","title":"Conflict","status":409,"detail":"書き込めません",'
    '"blocked":[{"id":"E-1","reason":"referenced","detail":"D-2 が指しています","refs":["D-2"]}]}'
)


@pytest.mark.parametrize(
    ("search", "target"),
    [
        pytest.param("?tab=notes", "tr[data-id='N-1'] button[data-id='D-1']", id="record-links"),
        pytest.param("?tab=docs&view=cards", "button[data-new-id]", id="added-card"),
        pytest.param("?tab=overview", "main#main button", id="overview"),
    ],
)
def test_pressable(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, search: str, target: str) -> None:
    """画面の押せる要素のカーソルは、テーマの `cursorType` の `pointer` にする（正常系）。"""
    # 準備
    url, _ = write_edit_preview(
        make_item("D-1", status="未決定"),
        make_item("D-2", status="未決定", related=[{"to": "D-1", "type": "depends_on"}]),
        make_item("N-1", related=[{"to": "D-1", "type": "see_also"}]),
        make_item("A-1"),
        edits=(make_edit("E-1", target="new-1", op="item-add", key="docs", value={"title": "足す資料", "doc_type": "文書", "status": "下書き"}, before=None, base=None),),
    )
    # 実行
    open_spa(page, url, search)
    # 検証
    expect(page.locator(target).first).to_be_visible()
    assert pressable_cursors(page.locator("body")).enabled == {"pointer"}


def test_pressable_when_related(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細パネルの「関連」の、関係する項目の ID のボタンのカーソルは `pointer` にする（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("D-1"), make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}])), "?tab=decisions&id=D-2")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行
    panel.get_by_role("group", name="詳細の表示").get_by_role("button", name="関連").click()
    # 検証
    expect(panel.locator("button[data-id='D-1']").first).to_be_visible()
    assert pressable_cursors(panel).enabled == {"pointer"}


def test_pressable_when_search(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """全体の検索の閉じるボタンと結果の行のカーソルは `pointer` にする（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("D-1", title="最初の問い")), "?tab=decisions&search=1")
    dialog = page.get_by_role("dialog", name="すべての項目を検索")
    # 実行
    dialog.get_by_role("combobox", name="検索キーワード").fill("最初")
    # 検証
    expect(dialog.get_by_role("option").first).to_be_visible()
    assert pressable_cursors(dialog).enabled == {"pointer"}


def test_adopt_radio(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """編集の表示の「採用」は、選べる間は `pointer`、項目の削除を溜めて選べない間は `default` にする（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", status="未決定", options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 実行
    page.get_by_role("button", name="編集する").click()
    adopt = page.get_by_role("radio", name="採用").first
    # 検証
    expect(adopt).to_be_enabled()
    expect(adopt).to_have_css("cursor", "pointer")
    expect(adopt.locator("xpath=..")).to_have_css("cursor", "pointer")
    # 実行（項目の削除を溜める）
    page.get_by_role("button", name="項目を削除").click()
    # 検証
    expect(adopt).to_be_disabled()
    expect(adopt).to_have_css("cursor", "default")
    expect(adopt.locator("xpath=..")).to_have_css("cursor", "default")


@pytest.mark.parametrize(
    "search",
    [
        pytest.param("?tab=decisions&panel=comments&review=1", id="review"),
        pytest.param("?tab=decisions&panel=comments&thread=TH-1", id="thread"),
    ],
)
@pytest.mark.parametrize(
    ("target", "enabled", "cursor"),
    [pytest.param("D-1", True, "pointer", id="existing"), pytest.param("D-9", False, "default", id="missing")],
)
def test_comment_target(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
    search: str,
    target: str,
    *,
    enabled: bool,
    cursor: str,
) -> None:
    """レビュー中の書き込みとスレッドの向けた項目は、項目があれば `pointer`、項目が無く押せない間は `default` にする（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1"),
        comments=(make_comment("C-1", target=target),),
        threads=(make_thread("TH-1", make_post("TH-1-1"), target=target),),
    )
    # 実行
    open_spa(page, url, search)
    button = page.get_by_role("dialog", name="コメント").locator("button").filter(has_text=target).first
    # 検証
    expect(button).to_be_enabled(enabled=enabled)
    expect(button).to_have_css("cursor", cursor)


def test_blocked_reference(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """書き込めない理由の中の、指している項目の ID のボタンのカーソルは `pointer` にする（異常系）。"""
    # 準備
    url, _ = write_edit_preview(
        make_item("D-1"),
        make_item("D-2", related=[{"to": "D-1", "type": "depends_on"}]),
        edits=(make_edit("E-1", target="D-1", op="item-remove", key=None, value=None),),
    )

    def _refuse(route: Route) -> None:
        """まとめて保存を 409 で断る。"""
        route.fulfill(status=409, content_type="application/problem+json", body=REFERENCED_BODY)

    page.route("**/api/edits/save", _refuse)
    open_spa(page, url, "?tab=decisions&panel=pending")
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    # 実行
    panel.get_by_role("button", name="まとめて保存する").click()
    # 検証
    expect(panel.get_by_role("button", name="D-2", exact=True)).to_have_css("cursor", "pointer")


def test_preset_saving(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """プリセットの保存のボタンは、押せる間は `pointer`、保存の応答を待って押せない間は `default` にする（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1", title="画面の作業", status="未着手", tags=[{"name": "画面"}]))
    hold_requests(page, "**/api/presets", "POST")
    open_spa(page, url, "?tab=tasks&view=table")
    page.get_by_role("button", name="絞り込み").click()
    drawer = page.get_by_role("dialog", name="絞り込み")
    drawer.get_by_role("checkbox", name="画面").check()
    drawer.get_by_role("button", name="プリセットとして保存").click()
    drawer.get_by_label("プリセットの名前").fill("画面のみ")
    save = drawer.get_by_role("button", name="保存", exact=True)
    expect(save).to_have_css("cursor", "pointer")
    # 実行（応答を止めたまま保存する）
    save.click()
    # 検証
    saving = drawer.get_by_role("button", name="保存中…", exact=True)
    expect(saving).to_have_attribute("aria-disabled", "true")
    expect(saving).to_have_css("cursor", "default")
