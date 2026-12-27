"""画面設計『レビュー中の書き込み.tsx』の結合テスト。"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Browser, Locator, Page, Route, expect
from preview_comment_helpers import free_comment, read_workspace_yaml
from preview_pending_helpers import assert_waiting, hold_requests, press_twice, settled_width
from preview_review_edit_helpers import (
    FIRST_BODY,
    edit_form,
    edit_row,
    open_edit,
    open_edit_screen,
    write_edit_workspace,
)
from preview_spa_helpers import open_spa
from preview_voice_helpers import (
    EDIT_BUTTON,
    FAKE_MIC_SCRIPT,
    RECORDING_BUTTONS,
    RESTORED_BUTTONS,
    RESTORED_TEXT,
    VOICE_DEVICES,
    VOICE_TIMEOUT_MS,
    VoiceDevice,
    assert_recording_wave,
    assert_voice_lines,
    new_voice_page,
    put_caret,
    reload_and_open_restored,
    start_recording,
    wait_transcription_status,
)
from preview_width_helpers import (
    LONG_POST_BODY,
    NARROWEST_SIZE,
    WIDE_SIZE,
    assert_no_horizontal_scroll,
    narrow_left_panel,
)

from integration.server.applied_claude_md_helpers import file_at, list_files, target_of, write_file
from integration.voice_button_helpers import assert_voice_buttons
from json_values import as_dict, as_dicts, as_float, as_list

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import StartFakeTranscriber, StartVoicePreview, WriteReviewPreview

    from workspace_fixtures import MakeComment, MakeItem, MakePost, MakeThread, WriteComments

# 5 行を超える本文
LONG_BODY = "\n\n".join(f"{index} 行目の本文" for index in range(1, 9))

# 要見直しの赤（`--mantine-color-st-review`）の実際の色を読み込む
REVIEW_COLOR_JS = """(() => {
  const probe = document.createElement('i');
  probe.style.color = 'var(--mantine-color-st-review)';
  document.body.append(probe);
  const color = getComputedStyle(probe).color;
  probe.remove();
  return color;
})()"""

# 本文 5 行目の箇所
BODY_LOC = {"kind": "body", "quote": "選んだ文", "prefix": "", "suffix": ""}


@pytest.fixture
def review_preview(
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
) -> tuple[str, Path]:
    """レビュー中の書き込み（D-1 への箇所つきの新規スレッド C-41・TH-1 への返信 C-43・クローズの TH-5 への返信 C-44・項目を指さない長い C-45）を持つワークスペースの配信の URL とフォルダを返却する。"""
    return write_review_preview(
        make_item("D-1", title="最初の問い", body="../docs/D-1.mark.md"),
        threads=(
            make_thread("TH-1", make_post("TH-1-1", body="案 A にする"), summary="D-1 の案の相談", target="D-1"),
            make_thread("TH-5", make_post("TH-5-1", body="閉じた質問"), status="closed", summary="閉じた話"),
        ),
        comments=(
            make_comment("C-41", target="D-1", loc=BODY_LOC, body="D-1 のここを直す"),
            free_comment(make_comment("C-43", body="了解", thread="TH-1")),
            free_comment(make_comment("C-44", body="戻してほしい", thread="TH-5")),
            free_comment(make_comment("C-45", body=LONG_BODY)),
        ),
        bodies={"D-1.mark.md": "一行目\n\n二行目\n\n選んだ文\n"},
    )


def _panel(page: Page) -> Locator:
    """コメントの一覧のパネルを返却する。"""
    return page.get_by_role("dialog", name="コメント")


def _row(page: Page, comment_id: str) -> Locator:
    """レビュー中の書き込みの行を返却する。"""
    return _panel(page).locator(f"li[data-comment='{comment_id}']")


def _open(page: Page, review_preview: tuple[str, Path], search: str = "") -> Page:
    """レビュー中の書き込みの画面を開いた画面を返却する。"""
    url, _ = review_preview
    return open_spa(page, url, f"?tab=decisions&panel=comments&review=1{search}")


def test_back(page: Page, review_preview: tuple[str, Path]) -> None:
    """「戻る」で開く前の画面（スレッド）へ戻る。入力欄の外部の Esc も同じ（正常系）。"""
    # 準備
    _open(page, review_preview, "&thread=TH-1")
    # 実行
    _panel(page).get_by_role("button", name="戻る", exact=True).click()
    # 検証
    page.wait_for_url("**thread=TH-1**")
    assert "review=" not in page.url
    # 実行（Esc）
    _open(page, review_preview)
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page).get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()


def test_heading(page: Page, review_preview: tuple[str, Path]) -> None:
    """見出しに「レビュー中の書き込み」と件数を出す（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    # 検証
    expect(_panel(page).get_by_role("heading", level=2, name="レビュー中の書き込み（4）")).to_be_visible()


def test_select_all(page: Page, review_preview: tuple[str, Path]) -> None:
    """「すべて選ぶ」は送信できる書き込みをまとめてチェックするか、チェックを外し、一部だけのときは横棒にする（正常系）。"""
    # 準備
    _open(page, review_preview)
    select_all = _panel(page).get_by_role("checkbox", name="すべて選ぶ")
    # 検証（開いたときは全てチェック）
    expect(select_all).to_be_checked()
    # 実行
    _row(page, "C-41").get_by_role("checkbox").click()
    # 検証
    assert cast("object", select_all.evaluate("box => box.indeterminate")) is True
    # 実行
    select_all.click()
    # 検証
    expect(_row(page, "C-43").get_by_role("checkbox")).to_be_checked()
    expect(_row(page, "C-41").get_by_role("checkbox")).to_be_checked()


def test_selected_count(page: Page, review_preview: tuple[str, Path]) -> None:
    """選んだ件数を「{チェックした件数} / {送信できる件数} 件」で出す（クローズのスレッドへの返信を数えない）（正常系）。"""
    # 準備
    _open(page, review_preview)
    # 検証
    expect(_panel(page)).to_contain_text("3 / 3 件")
    # 実行
    _row(page, "C-43").get_by_role("checkbox").click()
    # 検証
    expect(_panel(page)).to_contain_text("2 / 3 件")
    expect(_panel(page).get_by_role("button", name="まとめて送信（2 件）")).to_be_visible()


def test_send(page: Page, review_preview: tuple[str, Path]) -> None:
    """まとめて送信と送信した行を除外し、送信した結果を `role="status"` で出す（正常系）。"""
    # 準備
    _, root = review_preview
    _open(page, review_preview)
    # 実行
    _panel(page).get_by_role("button", name="まとめて送信（3 件）").click()
    # 検証
    expect(_panel(page).get_by_role("status").filter(has_text="3 件を送信し")).to_be_visible()
    expect(_panel(page).locator("li[data-comment]")).to_have_count(1)
    expect(_row(page, "C-44")).to_be_visible()
    assert [item["id"] for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])] == ["C-44"]



def test_send_result_when_not_entered(page: Page, review_preview: tuple[str, Path]) -> None:
    """送信できたが Claude Code に入力できなかったときは、取り込み待ちとして残り準備ができたら入力する旨を出す（正常系）。"""
    # 準備（MindStella のセッションが無いので Claude Code へ入力できない）
    _open(page, review_preview)
    # 実行
    _panel(page).get_by_role("button", name="まとめて送信（3 件）").click()
    # 検証
    status = _panel(page).get_by_role("status").filter(has_text="3 件を送信しましたが、Claude Code には入力できませんでした")
    expect(status).to_contain_text("送信した内容は取り込み待ちとして残り、準備ができたら入力します。")


def test_normal_when_pressed_again_while_sending(page: Page, review_preview: tuple[str, Path]) -> None:
    """送信を待つ間にもう一度押しても要求は 1 回で、待つ間はボタンが押せず、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    _, root = review_preview
    _open(page, review_preview)
    held = hold_requests(page, "**/api/comments/send", "POST")
    button = _panel(page).get_by_role("button", name="まとめて送信（3 件）")
    width = settled_width(button)
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, width)
    held.release()
    expect(_panel(page).get_by_role("status").filter(has_text="3 件を送信し")).to_be_visible()
    assert [item["id"] for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])] == ["C-44"]
    assert len(as_list(read_workspace_yaml(root, "threads.yaml")["items"])) == 4

def test_send_result_when_none_checked(page: Page, review_preview: tuple[str, Path]) -> None:
    """チェックが 0 件で送信しようとしたとき、チェックを付けるよう出す（異常系）。"""
    # 準備
    _open(page, review_preview)
    _panel(page).get_by_role("checkbox", name="すべて選ぶ").click()
    # 実行
    _panel(page).get_by_role("button", name="まとめて送信（0 件）").click()
    # 検証
    expect(_panel(page).get_by_role("status").filter(has_text="送信する書き込みにチェックを付けてください。")).to_be_visible()


def test_send_result_when_unreachable(page: Page, review_preview: tuple[str, Path]) -> None:
    """届かないとき、再起動の案内を出して行を残す（異常系）。"""
    # 準備
    _open(page, review_preview)
    page.route("**/api/comments/send", lambda route: route.abort())
    # 実行
    _panel(page).get_by_role("button", name="まとめて送信（3 件）").click()
    # 検証
    expect(_panel(page).get_by_role("status").filter(has_text="送信できませんでした。サーバーが止まっています。再起動してから送信してください。")).to_be_visible()
    expect(_panel(page).locator("li[data-comment]")).to_have_count(4)


def test_rows(page: Page, review_preview: tuple[str, Path]) -> None:
    """書き込みを溜めた順に並べ、スレッドの画面から開いたときはそのスレッドの書き込みの行を示す（正常系）。"""
    # 準備・実行
    _open(page, review_preview, "&thread=TH-1")
    # 検証
    assert cast("object", _panel(page).locator("li[data-comment]").evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-41", "C-43", "C-44", "C-45"]
    expect(_row(page, "C-43")).to_have_attribute("data-highlight", "")
    expect(_row(page, "C-41")).not_to_have_attribute("data-highlight", "")


def test_row_checkbox(page: Page, review_preview: tuple[str, Path]) -> None:
    """行のチェックは種類ごとの読み上げの名前を持ち、クローズのスレッドへの返信は押せない（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    # 検証
    expect(_row(page, "C-41").get_by_role("checkbox", name="D-1 へのコメントを送信する")).to_be_checked()
    expect(_row(page, "C-43").get_by_role("checkbox", name="TH-1 への返信を送信する")).to_be_checked()
    expect(_row(page, "C-44").get_by_role("checkbox", name="TH-5 への返信を送信する")).to_be_disabled()
    expect(_row(page, "C-45").get_by_role("checkbox", name="項目を指さないコメントを送信する")).to_be_checked()


def test_row_kind(page: Page, review_preview: tuple[str, Path]) -> None:
    """行の頭に「新規スレッド」か「返信」の札を出す（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    # 検証
    expect(_row(page, "C-41").locator("[data-part=kind]")).to_have_text("新規スレッド")
    expect(_row(page, "C-43").locator("[data-part=kind]")).to_have_text("返信")


def test_row_target(page: Page, review_preview: tuple[str, Path]) -> None:
    """新規スレッドの向けた項目を押すと、画面を開いたまま右にその項目の詳細パネルを開く（正常系）。"""
    # 準備
    _open(page, review_preview)
    # 実行
    _row(page, "C-41").get_by_role("button", name="D-1 最初の問い").click()
    # 検証
    page.wait_for_url("**id=D-1**")
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    expect(_panel(page).get_by_role("heading", level=2, name="レビュー中の書き込み（4）")).to_be_visible()


def test_reply_thread(page: Page, review_preview: tuple[str, Path]) -> None:
    """返信の行の返信先のスレッドを押すと、そのスレッドを開く（正常系）。"""
    # 準備
    _open(page, review_preview)
    # 実行
    _row(page, "C-43").get_by_role("button", name="オープン D-1 の案の相談").click()
    # 検証
    page.wait_for_url("**thread=TH-1**")
    assert "review=" not in page.url


def test_open_thread(page: Page, review_preview: tuple[str, Path]) -> None:
    """新規スレッドの行の「スレッドを開く」で、まだ送信していない新規スレッドの画面を開く（正常系）。"""
    # 準備
    _open(page, review_preview)
    # 実行
    _row(page, "C-41").get_by_role("button", name="スレッドを開く").click()
    # 検証
    page.wait_for_url("**thread=C-41**")
    expect(_panel(page)).to_contain_text("まだ送信していないスレッドです。")


def test_row_location(page: Page, review_preview: tuple[str, Path]) -> None:
    """箇所を持つ書き込みに、箇所の名前と選んだ文の引用を出す（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    # 検証
    expect(_row(page, "C-41").locator("[data-part=loc]")).to_contain_text("本文")
    expect(_row(page, "C-41").locator("[data-part=loc] blockquote")).to_have_text("選んだ文")


def test_row_body(page: Page, review_preview: tuple[str, Path]) -> None:
    """行の本文を Markdown で描き、項目の ID は文字のまま出す（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    body = _row(page, "C-41").locator("[data-part=body]")
    # 検証
    expect(body.locator(".md")).to_have_text("D-1 のここを直す")
    expect(body.locator("button.idlink")).to_have_count(0)


def test_edit(page: Page, review_preview: tuple[str, Path]) -> None:
    """修正で本文を入力欄に切り替え、Ctrl+Enter で書き換えて本文に戻す（正常系）。"""
    # 準備
    _, root = review_preview
    _open(page, review_preview)
    # 実行
    _row(page, "C-43").get_by_role("button", name="TH-1 への返信を修正").click()
    field = _row(page, "C-43").get_by_role("textbox", name="TH-1 への返信の本文")
    # 検証
    expect(field).to_have_attribute("aria-keyshortcuts", "Control+Enter")
    expect(_row(page, "C-43").get_by_role("button", name="修正", exact=True)).to_have_attribute("title", "修正（Ctrl+Enter）")
    # 実行
    field.fill("了解しました")
    field.press("Control+Enter")
    # 検証
    expect(_row(page, "C-43").locator("[data-part=body]")).to_have_text("了解しました")
    items = {item["id"]: item for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])}
    assert as_dict(items["C-43"])["body"] == "了解しました"


def test_edit_when_empty(page: Page, review_preview: tuple[str, Path]) -> None:
    """空白だけの本文は送信せず、入れてから修正するよう出す（異常系）。"""
    # 準備
    _open(page, review_preview)
    _row(page, "C-43").get_by_role("button", name="TH-1 への返信を修正").click()
    # 実行
    _row(page, "C-43").get_by_role("textbox", name="TH-1 への返信の本文").fill("  ")
    _row(page, "C-43").get_by_role("button", name="修正", exact=True).click()
    # 検証
    expect(_row(page, "C-43").get_by_role("alert")).to_have_text("コメントを入れてから修正してください。")


def test_edit_when_cancel(page: Page, review_preview: tuple[str, Path]) -> None:
    """Esc で書き換えを捨てて本文に戻す（正常系）。"""
    # 準備
    _open(page, review_preview)
    _row(page, "C-43").get_by_role("button", name="TH-1 への返信を修正").click()
    _row(page, "C-43").get_by_role("textbox", name="TH-1 への返信の本文").fill("捨てる文")
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_row(page, "C-43").locator("[data-part=body]")).to_have_text("了解")
    expect(_panel(page).get_by_role("heading", level=2, name="レビュー中の書き込み（4）")).to_be_visible()


def test_remove_and_undo(page: Page, review_preview: tuple[str, Path]) -> None:
    """削除で行を「コメントを削除しました。」と「元に戻す」に置き換え、「元に戻す」で同じ ID のまま戻す（正常系）。"""
    # 準備
    _, root = review_preview
    _open(page, review_preview)
    # 実行
    _row(page, "C-43").get_by_role("button", name="TH-1 への返信を削除").click()
    # 検証
    expect(_panel(page).get_by_role("status").filter(has_text="コメントを削除しました。")).to_be_visible()
    expect(_panel(page).get_by_role("heading", level=2, name="レビュー中の書き込み（3）")).to_be_visible()
    # 実行
    _panel(page).get_by_role("button", name="元に戻す").click()
    # 検証
    expect(_row(page, "C-43")).to_be_visible()
    assert "C-43" in [item["id"] for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])]


def test_blocked_reason(page: Page, review_preview: tuple[str, Path]) -> None:
    """クローズのスレッドへの返信に、送信できない理由と「スレッドを開く」を出す（正常系）。"""
    # 準備・実行
    _open(page, review_preview)
    # 検証
    expect(_row(page, "C-44")).to_contain_text("クローズのスレッドへの返信は送信できません。オープンに戻すと送信できます。")
    _row(page, "C-44").get_by_role("button", name="スレッドを開く").click()
    page.wait_for_url("**thread=TH-5**")


def test_stale(page: Page, review_preview: tuple[str, Path]) -> None:
    """まとめて送信が 409 のとき、`stale` の行に理由を `role="alert"` で出して枠を要見直しの赤にし、「箇所を解除」で箇所を解除（異常系）。"""
    # 準備
    _, root = review_preview
    _open(page, review_preview)
    body = {"type": "about:blank", "title": "Conflict", "status": 409, "detail": "x", "stale": [{"id": "C-41", "reason": "選んだ文が本文の 3 行目にありません"}]}

    def _refuse(route: Route) -> None:
        """まとめて送信を 409 で断る。"""
        route.fulfill(status=409, content_type="application/problem+json", body=json.dumps(body))

    page.route("**/api/comments/send", _refuse)
    # 実行
    _panel(page).get_by_role("button", name="まとめて送信（3 件）").click()
    # 検証
    expect(_row(page, "C-41").get_by_role("alert")).to_have_text("選んだ文が本文の 3 行目にありません")
    expect(_panel(page).get_by_role("status").filter(has_text="送信できませんでした。送信できない書き込みが 1 件あります。")).to_be_visible()
    review_color = cast("object", page.evaluate(REVIEW_COLOR_JS))
    assert cast("object", _row(page, "C-41").evaluate("e => getComputedStyle(e).borderTopColor")) == review_color
    # 実行
    _row(page, "C-41").get_by_role("button", name="箇所を解除").click()
    # 検証
    expect(_row(page, "C-41").get_by_role("alert")).to_have_count(0)
    expect(_row(page, "C-41").locator("[data-part=loc]")).to_have_count(0)
    items = {item["id"]: item for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])}
    assert "loc" not in items["C-41"]


def test_empty(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """レビュー中の書き込みが無いとき、「レビュー中の書き込みはありません。」を出し、送信するバーを出さない（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    # 検証
    expect(_panel(page)).to_contain_text("レビュー中の書き込みはありません。")
    expect(_panel(page).get_by_role("button", name="まとめて送信（0 件）")).to_have_count(0)


def test_more(page: Page, review_preview: tuple[str, Path]) -> None:
    """5 行を超える本文は畳んで「続きを表示」を出し、押すと開く（正常系）。"""
    # 準備
    _open(page, review_preview)
    more = _row(page, "C-45").get_by_role("button", name="項目を指さないコメントの続きを表示")
    # 実行
    more.click()
    # 検証
    expect(_row(page, "C-45").get_by_role("button", name="項目を指さないコメントの本文を折りたたむ")).to_have_text("折りたたむ")


def test_edit_voice_input(
    page: Page,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """修正の入力のマイクで録音し、「修正」で終えると、結果を録音前のカーソルの位置へ挿入した全文で録音していないときの「修正」と同じく書き込みを修正し、修正の入力を閉じてその行の修正のボタンへフォーカスを移す。送信はしない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&review=1")
    row = page.locator("li[data-comment='C-1']")
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    form = row.locator("form[data-part=edit]")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    # 実行
    start_recording(form)
    assert_recording_wave(form)
    assert_voice_buttons(form, [*RECORDING_BUTTONS, EDIT_BUTTON])
    form.get_by_role("button", name="修正", exact=True).click()
    # 検証（書き込みを修正して修正の入力を閉じ、その行の修正のボタンへフォーカスを移す）
    expect(form).to_have_count(0, timeout=VOICE_TIMEOUT_MS)
    expect(row.get_by_role("button", name="D-1 へのコメントを修正")).to_be_focused()
    assert as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])[0]["body"] == "確認: 案 A にするでよい"
    assert not (root / ".mindstella" / "threads.yaml").exists()


def test_edit_voice_input_restored(
    page: Page,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """修正の入力で録音中にページを離れ、ほかの画面で開き直して「入力欄を開く」を押すと、その行を修正の入力のまま開き、「残っている録音を破棄」・「挿入」・「修正」を並べ、「修正」で書き込みを修正する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&review=1")
    row = page.locator("li[data-comment='C-1']")
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    form = row.locator("form[data-part=edit]")
    start_recording(form)
    # 実行（ほかの画面で開き直して、入力欄を開く）
    reload_and_open_restored(page, f"{url}?tab=decisions", "D-1 へのコメントの修正")
    # 検証
    expect(form).to_be_visible()
    assert_voice_buttons(form, [*RESTORED_BUTTONS, EDIT_BUTTON])
    expect(form.locator("[role=status]")).to_contain_text(RESTORED_TEXT)
    # 実行（カーソルの位置を決めて修正）
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    form.get_by_role("button", name="修正", exact=True).click()
    # 検証
    expect(form).to_have_count(0, timeout=VOICE_TIMEOUT_MS)
    assert as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])[0]["body"] == "確認: 案 A にするでよい"


@pytest.mark.parametrize("device", VOICE_DEVICES)
def test_edit_voice_input_line_height(
    browser: Browser,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
    device: VoiceDevice,
) -> None:
    """修正の入力は、切れ目の無い長い文字を入れてもボタンが行に収まり、録音の前・録音中・一時停止中のどれでも、入力欄・波形とボタンの高さが一致する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    page = new_voice_page(browser, device)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&review=1")
    row = page.locator("li[data-comment='C-1']")
    # 実行
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    form = row.locator("form[data-part=edit]")
    # 検証
    assert_voice_lines(form, form.locator("button"), EDIT_BUTTON, device.line_px)
    page.context.close()


def test_row_labels_not_wrapped_when_narrow(page: Page, review_preview: tuple[str, Path]) -> None:
    """幅 390px でも、行の種類の札・向けた項目の ID は折り返さず、返信先のスレッドのタイトルは 1 行で `title` に全文を持つ（#690。正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 390, "height": 844})
    url, _ = review_preview
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    kinds = _panel(page).locator("[data-part=kind]")
    expect(kinds.first).to_be_visible()
    # 検証
    lines = [cast("object", element.evaluate(_TEXT_LINES_JS)) for element in kinds.all()]
    assert lines
    assert all(value == 1 for value in lines), lines
    reply_title = _row(page, "C-43").get_by_text("D-1 の案の相談")
    expect(reply_title).to_have_attribute("title", "D-1 の案の相談")


# 要素の中の文字（テキストノード）が並ぶ行の数（折り返していなければ 1）
_TEXT_LINES_JS = "(e) => { const walker = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); const tops = new Set(); for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) { if (node.textContent.trim() === '') continue; const range = document.createRange(); range.selectNodeContents(node); for (const rect of range.getClientRects()) if (rect.width > 0) tops.add(Math.round(rect.top)); } return tops.size; }"


@pytest.mark.parametrize("narrowed", [pytest.param(False, id="width-360"), pytest.param(True, id="panel-320")])
def test_no_horizontal_scroll(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    *,
    narrowed: bool,
) -> None:
    """レビュー中の書き込み 30 件（3000 文字を超える書き込みと改行の無い長い URL を含む）を、幅 360px と、幅 1440px で左のパネルを下限の 320px にして開いても、ページもパネルも横にスクロールしない（正常系）。"""
    # 準備
    comments = tuple(
        free_comment(make_comment(f"C-{n}", body=LONG_POST_BODY if n in (1, 15, 30) else f"{n} 件目のコメント"))
        for n in range(1, 31)
    )
    url, _ = write_review_preview(make_item("D-1"), comments=comments)
    page.set_viewport_size(WIDE_SIZE if narrowed else NARROWEST_SIZE)
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    if narrowed:
        narrow_left_panel(page)
        expect(_panel(page).get_by_role("separator", name="コメントの一覧の幅")).to_have_attribute("aria-valuenow", "320")
    expect(_panel(page).locator("li[data-comment]")).to_have_count(30)
    # 検証
    assert_no_horizontal_scroll(page, _panel(page))


# ─── 案の選択の行 ───

# 案 A・B を持つ未決定の検討事項の案
CHOICE_OPTIONS = [{"key": "A", "content": "種類ごとに分ける"}, {"key": "B", "content": "1 つにまとめる"}]


@pytest.fixture
def choice_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> tuple[str, Path]:
    """案の選択（D-2 への案 B の C-51・D-3 への案 A の C-52）を持つワークスペースの配信の URL とフォルダを返却する。"""
    choices = (make_comment("C-51", target="D-2", choice={"key": "B"}), make_comment("C-52", target="D-3", choice={"key": "A"}))
    for choice in choices:
        del choice["body"]
    return write_review_preview(
        make_item("D-2", title="キーの分け方", options=CHOICE_OPTIONS),
        make_item("D-3", title="保存先", options=CHOICE_OPTIONS),
        comments=choices,
    )


def test_rows_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """検討事項の詳細で確定した案の選択も 1 件 1 行で並べる（正常系）。"""
    # 準備・実行
    _open(page, choice_preview)
    # 検証
    assert cast("object", _panel(page).locator("li[data-comment]").evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-51", "C-52"]


def test_row_checkbox_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択の行のチェックは「{向けた項目の ID} への案の選択を送信する」の読み上げの名前を持つ（正常系）。"""
    # 準備・実行
    _open(page, choice_preview)
    # 検証
    expect(_row(page, "C-51").get_by_role("checkbox", name="D-2 への案の選択を送信する")).to_be_checked()


def test_row_kind_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択の行の頭に「案の選択」の札を出す（正常系）。"""
    # 準備・実行
    _open(page, choice_preview)
    # 検証
    expect(_row(page, "C-51").locator("[data-part=kind]")).to_have_text("案の選択")


def test_row_target_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択の行の向けた項目を押すと、画面を開いたまま右にその検討事項の詳細パネルを開く（正常系）。"""
    # 準備
    _open(page, choice_preview)
    # 実行
    _row(page, "C-51").get_by_role("button", name="D-2 キーの分け方").click()
    # 検証
    page.wait_for_url("**id=D-2**")
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    expect(_row(page, "C-51").get_by_role("button", name="スレッドを開く")).to_have_count(0)


def test_row_body_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択の行は本文の代わりに「案 {記号}」と選んだ案の中身を出し、「一言なし」を出さない（正常系）。"""
    # 準備・実行
    _open(page, choice_preview)
    # 検証
    expect(_row(page, "C-51").locator("[data-part=choice]")).to_have_text("案 B1 つにまとめる")
    expect(_row(page, "C-52").locator("[data-part=choice]")).to_have_text("案 A種類ごとに分ける")
    expect(_panel(page).get_by_text("一言なし")).to_have_count(0)


def test_edit_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択の行には修正のボタンを出さず、削除のボタンだけを出す（正常系）。"""
    # 準備・実行
    _open(page, choice_preview)
    # 検証
    expect(_row(page, "C-52").get_by_role("button", name="D-3 への案の選択を削除")).to_be_visible()
    expect(_row(page, "C-52").get_by_role("button", name=re.compile("修正"))).to_have_count(0)


def test_remove_and_undo_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """案の選択を削除して「元に戻す」と、同じ ID のまま案の選択として戻す（正常系）。"""
    # 準備
    _, root = choice_preview
    _open(page, choice_preview)
    # 実行
    _row(page, "C-52").get_by_role("button", name="D-3 への案の選択を削除").click()
    _panel(page).get_by_role("button", name="元に戻す").click()
    # 検証
    expect(_row(page, "C-52").locator("[data-part=kind]")).to_have_text("案の選択")
    items = {item["id"]: item for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])}
    assert (as_dict(items["C-52"])["target"], as_dict(items["C-52"])["choice"]) == ("D-3", {"key": "A"})
    assert "body" not in items["C-52"]


@pytest.mark.parametrize(
    ("file_path", "expected"),
    [
        pytest.param("workspace/CLAUDE.local.md", "CLAUDE.local.md", id="local"),
        pytest.param("workspace/CLAUDE.md", "CLAUDE.mdworkspace", id="workspace"),
        pytest.param("CLAUDE.md", "CLAUDE.md{parent}", id="ancestor"),
    ],
)
def test_row_target_when_claude_md(
    page: Page,
    tmp_path: Path,
    write_review_preview: WriteReviewPreview,
    write_comments: WriteComments,
    make_item: MakeItem,
    make_comment: MakeComment,
    file_path: str,
    expected: str,
) -> None:
    """CLAUDE.md へ向けた新規スレッドの行は、向けた先にファイル名と直上のフォルダの名前を出し、押すと画面を開いたまま右にそのファイルのペインを開く（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    path = write_file(tmp_path / file_path)
    file = file_at(list_files(url), path)
    write_comments(root, make_comment("C-61", target=file["target"], body="出典の書き方も決める"))
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    target = _row(page, "C-61").get_by_role("button").filter(has_text=path.name)
    expect(target).to_have_text(expected.format(parent=tmp_path.name))
    # 実行
    target.click()
    # 検証
    page.wait_for_url(f"**rule={file['id']}**")
    expect(page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True).get_by_role("heading", level=2)).to_have_text(path.name)
    expect(_panel(page).get_by_role("heading", level=2, name="レビュー中の書き込み（1）")).to_be_visible()


def test_row_target_when_claude_md_not_listed(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment
) -> None:
    """適用されている一覧に無い CLAUDE.md へ向けた行は、向けた先を押せないファイル名のみで出す（正常系）。"""
    # 準備
    target = target_of(tmp_path / "outside" / "rules.md")
    url, _ = write_review_preview(make_item("D-1"), comments=(make_comment("C-61", target=target, body="出典の書き方も決める"),))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    # 検証
    expect(_row(page, "C-61").get_by_text("rules.md", exact=True)).to_be_visible()
    expect(_row(page, "C-61").get_by_role("button", name="rules.md", exact=True)).to_have_count(0)


@pytest.mark.parametrize(
    ("file_path", "file_name"),
    [
        pytest.param("workspace/CLAUDE.local.md", "CLAUDE.local.md", id="local"),
        pytest.param("workspace/CLAUDE.md", "CLAUDE.md", id="workspace"),
        pytest.param("workspace/rules/shared.md", "shared.md", id="imported"),
    ],
)
def test_row_buttons_label_when_claude_md(
    page: Page,
    tmp_path: Path,
    write_review_preview: WriteReviewPreview,
    write_comments: WriteComments,
    make_item: MakeItem,
    make_comment: MakeComment,
    file_path: str,
    file_name: str,
) -> None:
    """CLAUDE.md へ向けた新規スレッドの行の「修正」「削除」と修正の入力欄の読み上げの名前は、「{ファイル名} へのコメント」で始める（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "rules" / "shared.md")
    write_file(root / "CLAUDE.local.md", "@rules/shared.md\n")
    file = file_at(list_files(url), tmp_path / file_path)
    write_comments(root, make_comment("C-61", target=file["target"], body="出典の書き方も決める"), make_comment("C-62", target="D-1"))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    # 検証
    expect(_row(page, "C-61").get_by_role("button", name=f"{file_name} へのコメントを修正", exact=True)).to_be_visible()
    expect(_row(page, "C-61").get_by_role("button", name=f"{file_name} へのコメントを削除", exact=True)).to_be_visible()
    expect(_row(page, "C-62").get_by_role("button", name="D-1 へのコメントを修正", exact=True)).to_be_visible()
    # 実行
    _row(page, "C-61").get_by_role("button", name=f"{file_name} へのコメントを修正", exact=True).click()
    # 検証
    expect(_row(page, "C-61").get_by_role("textbox", name=f"{file_name} へのコメントの本文", exact=True)).to_be_visible()


# 1 行に収まらない長いタイトル（途中で折り返せない）
UNBROKEN_TITLE = "W" * 160

# 行の「修正」「削除」のボタンの大きさ（px）
ROW_BUTTON_PX = 32

# 行の 1 行目に並ぶ要素（チェック・種類の札・向けた項目かスレッドのボタン・修正・削除）の中央の高さの差の最大（px）を返却する
ROW_CENTER_GAP_JS = """(row) => {
  const line = row.firstElementChild;
  const parts = [line.querySelector('input[type=checkbox]'), line.querySelector('[data-part=kind]'), ...line.querySelectorAll('button')];
  const centers = parts.map((part) => { const box = part.getBoundingClientRect(); return box.top + box.height / 2; });
  return Math.max(...centers) - Math.min(...centers);
}"""

# 中身が要素の幅に収まっている（縮んで途切れていない）かを返却する
FITS_JS = "(element) => element.scrollWidth <= element.clientWidth"

# 要素の幅と高さ（px）を返却する
SIZE_JS = "(element) => { const r = element.getBoundingClientRect(); return [r.width, r.height]; }"

# 行のチェックの大きさ（px）
CHECKBOX_SIZE = [16, 16]

# 1 行に並ぶ要素の中央の高さに許可するずれ（px）
ROW_CENTER_TOLERANCE_PX = 1


@pytest.mark.parametrize("width", [1280, 390])
def test_row_parts_not_shrunk(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    width: int,
) -> None:
    """向けた項目とスレッドのタイトルが長くても、行のチェック・札・項目の ID・「修正」・「削除」は縮まずにタイトルと 1 行に並び、横にスクロールしない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 844})
    url, _ = write_review_preview(
        make_item("D-1", title=UNBROKEN_TITLE),
        threads=(make_thread("TH-1", summary=UNBROKEN_TITLE),),
        comments=(make_comment("C-1"), free_comment(make_comment("C-2", thread="TH-1"))),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&review=1")
    buttons = _panel(page).locator("li[data-comment]").get_by_role("button", name=re.compile("を(修正|削除)$"))
    expect(buttons).to_have_count(4)
    # 検証
    boxes = cast("object", buttons.evaluate_all("(buttons) => buttons.map((b) => { const r = b.getBoundingClientRect(); return [r.width, r.height]; })"))
    assert boxes == [[ROW_BUTTON_PX, ROW_BUTTON_PX]] * 4
    new_thread, reply = _row(page, "C-1"), _row(page, "C-2")
    assert as_float(cast("object", new_thread.evaluate(ROW_CENTER_GAP_JS))) <= ROW_CENTER_TOLERANCE_PX
    assert as_float(cast("object", reply.evaluate(ROW_CENTER_GAP_JS))) <= ROW_CENTER_TOLERANCE_PX
    assert cast("object", new_thread.locator("[data-part=kind]").evaluate(FITS_JS))
    assert cast("object", reply.locator("[data-part=kind]").evaluate(FITS_JS))
    assert cast("object", new_thread.get_by_text("D-1", exact=True).evaluate(FITS_JS))
    assert cast("object", new_thread.get_by_role("checkbox").evaluate(SIZE_JS)) == CHECKBOX_SIZE
    assert cast("object", reply.get_by_role("checkbox").evaluate(SIZE_JS)) == CHECKBOX_SIZE
    assert_no_horizontal_scroll(page, _panel(page))


def test_edit_voice_tooltip(
    page: Page,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """文字起こしを使用できる間、修正の入力の音声入力のボタンのツールチップは「音声で入力」（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&review=1")
    row = page.locator("li[data-comment='C-1']")
    # 実行
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    # 検証
    expect(row.locator("form[data-part=edit]").get_by_role("button", name="音声で入力")).to_have_attribute("data-tooltip", "音声で入力")


def test_edit_body_dropped_when_other_row_edited(
    page: Page,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """録音していない行の書き換えている本文は、別の行の書き換えを始めた後と再読み込みした後に残さない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = write_edit_workspace(start_voice_preview, fake.url, make_item, make_thread, make_comment, write_comments, "review")
    open_edit_screen(page, url, "review")
    open_edit(page, "review", "C-1").locator("textarea").fill("捨てる文")
    # 実行（別の行の書き換えを始める）
    other = open_edit(page, "review", "C-2")
    # 検証
    expect(edit_form(page, "review", "C-1")).to_have_count(0)
    expect(open_edit(page, "review", "C-1").locator("textarea")).to_have_value(FIRST_BODY)
    expect(other).to_have_count(0)
    # 実行（書き換えている途中で再読み込みする）
    edit_form(page, "review", "C-1").locator("textarea").fill("捨てる文")
    open_edit_screen(page, url, "review")
    # 検証
    expect(edit_row(page, "review", "C-1")).to_contain_text(FIRST_BODY)
    expect(edit_form(page, "review", "C-1")).to_have_count(0)
