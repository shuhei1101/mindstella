"""画面設計『スレッド.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Browser, Locator, Page, Playwright, ViewportSize, expect
from preview_a11y_checks import axe_rule_results
from preview_body_scroll_helpers import (
    SCROLLABLE_REGION_RULE,
    assert_focus_outline_inside,
    assert_scrolls_to_end,
    tab_to,
)
from preview_comment_helpers import free_comment, read_workspace_yaml
from preview_library_helpers import (
    LIBRARY_DRAWN_MS,
    MDMARK_URL,
    MERMAID_URL,
    HeldLibrary,
    hold_library,
    wait_tip_kept,
)
from preview_pending_helpers import assert_waiting, hold_requests, press_twice, settled_width
from preview_record_id_helpers import assert_tip
from preview_spa_helpers import open_spa
from preview_voice_helpers import (
    ADD_BUTTON,
    ADDED_TEXT,
    FAKE_MIC_SCRIPT,
    INSERTED_TEXT,
    RESTORED_BUTTONS,
    RESTORED_TEXT,
    VOICE_DEVICES,
    VOICE_TIMEOUT_MS,
    VoiceDevice,
    assert_mic_blocked_after_click,
    assert_recording_wave,
    assert_voice_lines,
    new_voice_page,
    put_caret,
    read_posts,
    read_review_comments,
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
from integration.web_font_helpers import WebFonts
from json_values import as_dict, as_dicts, as_float

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import StartFakeTranscriber, WriteReviewPreview
    from preview_fixture_types import StartVoicePreview as _StartVoicePreview

    from workspace_fixtures import (
        CallTool,
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        WriteComments,
        WriteThreads,
    )
    from workspace_fixtures import MakeItem as _MakeItem
    from workspace_fixtures import MakePost as _MakePost
    from workspace_fixtures import MakeThread as _MakeThread

# 書き込みを待つ上限ミリ秒
UPDATE_TIMEOUT_MS = 10_000

# 改行の無い 3000 文字を超える書き込みの本文（スレッドのタイトルは書き込みの 1 行目になる）
LONG_FIRST_LINE = "長文の音声入力の書き込みから作ったスレッドのタイトル。" * 120

# 見出しのタイトルを 1 行に省略したとみなす行数の上限（1 行に余裕を追加した値）と、全文を開いた間の最大の高さ（px）
ONE_LINE_LIMIT = 1.5
TITLE_EXPANDED_MAX_PX = 288

# 要素の高さが行の高さの何行分かを返却する
TITLE_LINES_JS = "(element) => element.getBoundingClientRect().height / parseFloat(getComputedStyle(element).lineHeight)"

# 指で操作するスマホの画面幅と高さ
TOUCH_VIEWPORT: ViewportSize = {"width": 390, "height": 844}

# 5 行を超えるレビュー中の返信の本文
LONG_REPLY = "\n\n".join(f"{index} 行目の返信" for index in range(1, 9))

# パネルの幅より広い表とコードブロックを持つ書き込みの本文（表のセルは折り返さない英数字）
WIDE_BODY = (
    "| " + " | ".join(f"column_heading_{index:02d}" for index in range(1, 16)) + " |\n"
    + "| " + " | ".join("---" for _ in range(15)) + " |\n"
    + "| " + " | ".join(f"cell_value_{index:02d}" for index in range(1, 16)) + " |\n\n"
    + "```\n" + "長いコードの行" * 40 + "\n```\n\n"
    + "段落の文は" * 60
)


def _panel(page: Page) -> Locator:
    """コメントの一覧のパネルを返却する。"""
    return page.get_by_role("dialog", name="コメント")


def _open(page: Page, spa_comments_preview: tuple[str, Path], thread: str) -> Page:
    """スレッドを開いた画面を返却する。"""
    url, _ = spa_comments_preview
    return open_spa(page, url, f"?tab=decisions&panel=comments&thread={thread}")


def test_back(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「一覧へ戻る」でスレッドの一覧へ戻り、開いていた行へフォーカスを戻す。入力欄の外部の Esc も同じ（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-2")
    # 実行
    _panel(page).get_by_role("button", name="一覧へ戻る").click()
    # 検証
    expect(_panel(page).get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()
    assert "thread=" not in page.url
    expect(_panel(page).locator("[data-focus='thread:TH-2']")).to_be_focused()
    # 実行（Esc）
    _panel(page).locator("[data-focus='thread:TH-2']").click()
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page).get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()


def test_post_thread_id_link_action(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost) -> None:
    """書き込みの本文の書き込みの ID のボタンを押すと、そのスレッドを開いてその書き込みまでスクロールし、フォーカスを移す。記録に無い ID は文字のまま（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1", title="最初の問い"),
        threads=(
            make_thread(
                "TH-1",
                make_post("TH-1-1", author="ai", body="比較は TH-2-2 にあります。TH-99 は記録にありません。", created="2026-10-12T01:00:00+00:00"),
                summary="最初のスレッド",
            ),
            make_thread(
                "TH-2",
                make_post("TH-2-1", body="二つ目の質問", created="2026-10-12T02:00:00+00:00"),
                make_post("TH-2-2", author="ai", body="案の比較", created="2026-10-12T02:10:00+00:00"),
                summary="トップバーの見直し",
            ),
        ),
    )
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    link = _panel(page).locator("[data-post-id='TH-1-1'] button.idlink[data-post='TH-2-2']")
    expect(_panel(page).locator("[data-post-id='TH-1-1']")).to_contain_text("TH-99 は記録にありません")
    expect(_panel(page).locator("[data-post-id='TH-1-1'] button.idlink")).to_have_count(1)
    # 実行
    link.click()
    # 検証
    expect(_panel(page).locator("[data-post-id='TH-2-2']")).to_be_focused()
    assert "thread=TH-2" in page.url


def test_change_status(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「クローズにする」は理由を聞かずに状態を書き込み、一覧へ戻って次の行へフォーカスを移す（履歴に追加しない）（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview, "TH-2")
    before = cast("object", page.evaluate("history.length"))
    # 実行
    _panel(page).get_by_role("button", name="クローズにする").click()
    # 検証
    expect(_panel(page).get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()
    expect(_panel(page).get_by_role("textbox", name="理由（任意）")).to_have_count(0)
    expect(_panel(page).locator("[data-focus='thread:TH-1']")).to_be_focused()
    assert "thread=" not in page.url
    assert cast("object", page.evaluate("history.length")) == before
    threads = {thread["id"]: thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])}
    assert as_dict(threads["TH-2"])["status"] == "closed"
    assert as_dicts(as_dict(threads["TH-2"])["events"])[-1].get("reason") is None


def test_reopen(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「オープンに戻す」はこの画面に留まり、状態の札と記録を描き直して「クローズにする」へフォーカスを戻す（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview, "TH-5")
    # 実行
    _panel(page).get_by_role("button", name="オープンに戻す").click()
    # 検証
    expect(_panel(page).get_by_role("button", name="クローズにする")).to_be_focused()
    expect(_panel(page).locator("[data-state=open]")).to_have_text("オープン")
    expect(_panel(page).locator("article[data-event=reopened]")).to_have_count(1)
    assert "thread=TH-5" in page.url
    threads = {thread["id"]: thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])}
    assert as_dict(threads["TH-5"])["status"] == "open"


def test_normal_when_pressed_again_while_closing(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """クローズを待つ間にもう一度押しても要求は 1 回で、待つ間は押せず、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview, "TH-2")
    held = hold_requests(page, "**/api/threads/*", "PATCH")
    button = _panel(page).get_by_role("button", name="クローズにする")
    # 幅は文字のフォントを読み込み終えてから測る（読み込み終える前の幅と比べない）
    page.evaluate("document.fonts.ready")
    width = settled_width(button)
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, width)
    expect(_panel(page).get_by_role("button", name="保持", exact=True)).to_be_disabled()
    held.release()
    expect(_panel(page).get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()
    threads = {thread["id"]: thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])}
    assert [event["kind"] for event in as_dicts(as_dict(threads["TH-2"])["events"])].count("closed") == 1


def test_status_failed(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """状態を書き換えられなかったとき、理由を `role="alert"` で出してこの画面に留まり、次に押すと送信の前に理由を削除する（異常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-2")
    page.route("**/api/threads/TH-2", lambda route: route.abort())
    # 実行
    _panel(page).get_by_role("button", name="クローズにする").click()
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_text("クローズにできませんでした。サーバーが止まっています。再起動してから押してください。")
    assert "thread=TH-2" in page.url
    # 実行（もう一度押す。送信を留めて、送信の前の表示を確認する）
    page.unroute("**/api/threads/TH-2")
    held = hold_requests(page, "**/api/threads/*", "PATCH")
    _panel(page).get_by_role("button", name="クローズにする").click()
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_count(0)
    held.release()


def test_heading(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """見出しに状態の札とタイトル（要約）を出す（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "TH-1")
    heading = _panel(page).get_by_role("heading", level=2, name="D-1 の案の相談")
    # 検証
    expect(heading.locator("[data-state=open]")).to_have_text("オープン")


def test_target(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """向けた項目の ID とタイトルを出し、押すとパネルを開いたまま右にその項目の詳細パネルを開く（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-1")
    target = _panel(page).get_by_role("button", name="D-1 最初の問い")
    # 実行
    target.click()
    # 検証
    page.wait_for_url("**id=D-1**")
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    expect(_panel(page)).to_be_visible()


def test_tags(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドのタグを # のマーカーつきで並べ、押せない（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "TH-1")
    # 検証
    expect(_panel(page).locator("[data-part=thread-tags]")).to_have_text("#画面")
    expect(_panel(page).locator("[data-part=thread-tags] button")).to_have_count(0)


def test_posts(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """書き込みを日時の順に並べ、その後ろにレビュー中の返信を並べる。開くと利用者の既読にする（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    # 実行
    _open(page, spa_comments_preview, "TH-1")
    posts = _panel(page).locator("ol > li > article")
    # 検証
    expect(posts).to_have_count(3)
    assert cast("object", posts.evaluate_all("items => items.map(e => e.dataset.comment ?? e.dataset.author)")) == ["user", "ai", "C-43"]
    expect(posts.nth(2)).to_contain_text("レビュー中")
    expect(page.get_by_role("button", name="コメント（レビュー中 2 件）")).to_be_visible()
    thread = next(thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"]) if thread["id"] == "TH-1")
    assert [post["seen"] for post in as_dicts(as_dict(thread)["posts"])] == [True, True]


def test_removed(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """レビュー中の返信を削除すると元の場所に「コメントを削除しました。」と「元に戻す」を出し、「元に戻す」で戻す（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-1")
    # 実行
    _panel(page).get_by_role("button", name="TH-1 への返信を削除").click()
    # 検証
    expect(_panel(page).get_by_role("status").filter(has_text="コメントを削除しました。")).to_be_visible()
    # 実行
    _panel(page).get_by_role("button", name="元に戻す").click()
    # 検証
    expect(_panel(page).locator("article[data-comment=C-43]")).to_be_visible()


def test_reply(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """返信を溜めると入力欄を空にし、書き込みの並びの末尾に追加して、起点の件数を描き直す（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview, "TH-2")
    field = _panel(page).get_by_role("textbox", name="返信")
    # 実行
    field.fill("追記します")
    field.press("Control+Enter")
    # 検証
    expect(field).to_have_value("")
    expect(_panel(page).locator("ol > li > article").last).to_contain_text("追記します")
    expect(_panel(page).get_by_role("button", name="レビュー中の書き込みを確かめる（3 件）")).to_be_visible()
    items = as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    assert [item["body"] for item in items if item.get("thread") == "TH-2"] == ["追記します"]


def test_closed_notice(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """クローズのスレッドは返信の入力の代わりに「クローズにしたスレッドです。」を出す（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "TH-5")
    # 検証
    expect(_panel(page)).to_contain_text("クローズにしたスレッドです。")
    expect(_panel(page).get_by_role("textbox", name="返信")).to_have_count(0)
    expect(_panel(page).get_by_role("button", name="オープンに戻す")).to_be_visible()


def test_pending_notice(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """まだ送信していない新規スレッドは「まだ送信していないスレッドです。」を出し、状態を変えるボタンと返信の入力を出さない（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "C-41")
    # 検証
    expect(_panel(page)).to_contain_text("まだ送信していないスレッドです。")
    expect(_panel(page).get_by_role("button", name="クローズにする")).to_have_count(0)
    expect(_panel(page).get_by_role("textbox", name="返信")).to_have_count(0)
    expect(_panel(page).locator("[data-state=pending]")).to_have_text("レビュー中")


def test_more(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
) -> None:
    """5 行を超えるレビュー中の返信は畳んで「続きを表示」を出し、押すと開いて「折りたたむ」にする（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(make_thread("TH-1", make_post("TH-1-1", body="質問")),),
        comments=(free_comment(make_comment("C-43", body=LONG_REPLY, thread="TH-1")),),
    )
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    more = _panel(page).get_by_role("button", name="TH-1 への返信の続きを表示")
    # 検証
    expect(more).to_have_text("続きを表示")
    # 実行
    more.click()
    # 検証
    expect(_panel(page).get_by_role("button", name="TH-1 への返信の本文を折りたたむ")).to_have_text("折りたたむ")


def test_voice_input_when_service_stopped(
    page: Page,
    make_item: _MakeItem,
    make_post: _MakePost,
    make_thread: _MakeThread,
    start_voice_preview: _StartVoicePreview,
    unreachable_transcriber_url: str,
) -> None:
    """返信の入力で、文字起こしのサービスが起動していないときはマイクのボタンを押せなくし、押すと理由を結果の行に出す（正常系）。"""
    # 準備
    url, _ = start_voice_preview(
        unreachable_transcriber_url,
        make_item("D-1"),
        threads=(make_thread(
            "TH-1",
            make_post("TH-1-1", body="どちらにしますか", read=True),
            make_post("TH-1-2", author="ai", body="案 A と案 B があります"),
            target="D-1",
        ),),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    # 検証
    field = page.get_by_role("textbox", name="返信")
    assert_mic_blocked_after_click(_panel(page).locator("form").filter(has=field), "[role=status]")


def _start_reply_preview(
    start_voice_preview: _StartVoicePreview, transcriber_url: str, make_item: _MakeItem, make_thread: _MakeThread, make_post: _MakePost
) -> tuple[str, Path]:
    """書き込みを 1 件持つオープンのスレッド TH-1 のワークスペースを配信し、配信の URL とフォルダを返却する。"""
    return start_voice_preview(
        transcriber_url, make_item("D-1"), threads=(make_thread("TH-1", make_post("TH-1-1", body="案を比べたい")),)
    )


def test_voice_input_added(
    page: Page,
    make_item: _MakeItem,
    make_thread: _MakeThread,
    make_post: _MakePost,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """返信の入力で録音し、「レビューに追加」で終えると、カーソルの位置へ挿入した全文をそのスレッドへの返信としてレビュー中に溜め、スレッドの書き込みを増やさない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = _start_reply_preview(start_voice_preview, fake.url, make_item, make_thread, make_post)
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&thread=TH-1")
    form = page.locator("form[data-part=reply]")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    assert_recording_wave(form)
    # 実行
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("")
    assert read_review_comments(root) == [(None, "TH-1", "確認: 案 A にするでよい")]
    assert [body for _, _, body in read_posts(root)] == ["案を比べたい"]


def test_voice_input_restored(
    page: Page,
    make_item: _MakeItem,
    make_thread: _MakeThread,
    make_post: _MakePost,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """返信の入力で録音中に読み込み直すと、残っている録音に「残っている録音を破棄」・「挿入」・「レビューに追加」を並べ、「挿入」で文字起こしの結果を入力欄へ挿入する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = _start_reply_preview(start_voice_preview, fake.url, make_item, make_thread, make_post)
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&thread=TH-1")
    form = page.locator("form[data-part=reply]")
    start_recording(form)
    # 実行（読み込み直して、入力欄を開く）
    reload_and_open_restored(page, f"{url}?panel=comments&thread=TH-1", "TH-1 への返信")
    # 検証
    assert_voice_buttons(form, [*RESTORED_BUTTONS, ADD_BUTTON])
    expect(form.locator("[role=status]")).to_contain_text(RESTORED_TEXT)
    # 実行（挿入）
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    assert [body for _, _, body in read_posts(root)] == ["案を比べたい"]


@pytest.mark.parametrize("device", VOICE_DEVICES)
def test_voice_input_line_height(
    browser: Browser,
    make_item: _MakeItem,
    make_thread: _MakeThread,
    make_post: _MakePost,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
    device: VoiceDevice,
) -> None:
    """返信の入力は、切れ目の無い長い文字を入れてもボタンが行に収まり、録音の前・録音中・一時停止中のどれでも、入力欄・波形とボタンの高さが一致する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = _start_reply_preview(start_voice_preview, fake.url, make_item, make_thread, make_post)
    page = new_voice_page(browser, device)
    # 実行
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&thread=TH-1")
    form = page.locator("form[data-part=reply]")
    # 検証
    assert_voice_lines(form, form.locator("button"), ADD_BUTTON, device.line_px)
    page.context.close()


def test_pending_post_edit_voice_input(
    page: Page,
    make_item: _MakeItem,
    make_thread: _MakeThread,
    make_post: _MakePost,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """スレッドの中のレビュー中の返信の修正の入力で録音し、「挿入」で終えると、結果を録音前のカーソルの位置へ挿入するだけで、レビュー中に溜めず書き込みも変えない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(
        fake.url,
        make_item("D-1"),
        threads=(make_thread("TH-1", make_post("TH-1-1", body="案を比べたい")),),
    )
    write_comments(root, free_comment(make_comment("C-1", body="確認: でよい", thread="TH-1")))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?panel=comments&thread=TH-1")
    post = page.locator("article[data-comment='C-1']")
    post.get_by_role("button", name="TH-1 への返信を修正").click()
    form = post.locator("form[data-part=edit]")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    # 実行
    start_recording(form)
    assert_recording_wave(form)
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("確認: 案 A にするでよい")
    expect(form.locator("textarea")).to_be_focused()
    items = as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    assert [(item["id"], item["body"]) for item in items] == [("C-1", "確認: でよい")]


def test_wide_table_scrolls_inside(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
) -> None:
    """パネルの幅より広い表・コードブロックを持つ書き込みは、並びと書き込みをパネルの幅に収め、表とコードブロックの中だけを横にスクロールし、段落は折り返す（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(make_thread("TH-1", make_post("TH-1-1", body=WIDE_BODY, read=True), target="D-1"),),
    )
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 900})
        # 実行
        open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
        post = _panel(page).locator("article").filter(has_text="column_heading_01").first
        expect(post.locator(".post-table-scroll")).to_be_visible()
        # 検証
        sizes = cast("object", post.evaluate(
            """(article) => {
              const list = article.closest('ol');
              const scroller = article.querySelector('.post-table-scroll');
              const table = scroller.querySelector('table');
              const pre = article.querySelector('pre');
              const paragraph = [...article.querySelectorAll('p')].find((element) => element.textContent.includes('段落の文は'));
              return {
                list: list.scrollWidth <= list.clientWidth,
                article: article.getBoundingClientRect().right <= list.getBoundingClientRect().right + 1,
                table: [scroller, table].some((element) => element.scrollWidth > element.clientWidth && getComputedStyle(element).overflowX === 'auto'),
                code: pre.scrollWidth > pre.clientWidth,
                wrapped: paragraph.getBoundingClientRect().height > parseFloat(getComputedStyle(paragraph).lineHeight) * 1.5,
              };
            }"""
        ))
        assert sizes == {"list": True, "article": True, "table": True, "code": True, "wrapped": True}, (width, sizes)



@pytest.mark.parametrize("tab", ["decisions", "tasks", "docs"])
def test_page_width_when_phone(
    playwright: Playwright, browser: Browser, spa_comments_preview: tuple[str, Path], tab: str
) -> None:
    """iPhone の端末の設定で、一覧のタブの上でスレッドを開いても、画面全体の幅が端末の幅を超えない（正常系）。"""
    # 準備
    url, _ = spa_comments_preview
    context = browser.new_context(**playwright.devices["iPhone 13"])  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType] playwright の型スタブが devices の値の型を持たない
    phone = context.new_page()
    try:
        # 実行
        open_spa(phone, url, f"?tab={tab}&panel=comments&thread=TH-1")
        expect(_panel(phone).get_by_role("button", name="クローズにする")).to_be_visible()
        sizes = cast("object", phone.evaluate("() => ({ inner: window.innerWidth, scroll: document.documentElement.scrollWidth })"))
    finally:
        context.close()
    # 検証
    assert sizes == {"inner": 390, "scroll": 390}, sizes

# ─── 開いたときの最新の書き込み・書き込みの折りたたみ・見出しのタイトル（#372・#374） ───

# 改行で 8 行の書き込みの本文
EIGHT_LINES = "\n".join(f"{index} 行目" for index in range(1, 9))


def _long_thread(make_post: MakePost, make_thread: MakeThread) -> dict[str, object]:
    """旧長い書き込み 6 件と、最新の長い書き込みを持つスレッドを返却する（並びは画面の高さを超える）。"""
    posts = [make_post(f"TH-1-{index}", author="ai" if index % 2 == 0 else "user", body=EIGHT_LINES, read=True, created=f"2026-11-0{index}T00:00:00+00:00") for index in range(1, 8)]
    return make_thread("TH-1", *posts, target="D-1", summary="長いスレッドのタイトル。" * 8)


# ID と図を持つ最新の書き込み（図が描かれても ID の位置が動かないよう、図を後ろに配置する）
DIAGRAM_POST = "D-1 を確認する\n\n```mermaid\nflowchart TB\n  A --> B --> C --> D\n```\n"


def assert_at_latest(page: Page, latest: Locator) -> None:
    """最新の書き込みの先頭が並びの上端に来るまで待つ。その位置が一番下を超えるときは、一番下までスクロールするのを待つ。"""
    page.wait_for_function(
        """(article) => {
          const list = article.closest('ol');
          const offset = article.getBoundingClientRect().top - list.getBoundingClientRect().top;
          return offset < 40 || list.scrollTop >= list.scrollHeight - list.clientHeight - 1;
        }""",
        arg=latest.element_handle(),
    )


def test_open_latest(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """開くと最新の書き込みの先頭が並びの上端に来て、その書き込みにフォーカスがある。最新の書き込みは畳まない（正常系）。"""
    # 準備・実行
    url, _ = write_review_preview(make_item("D-1"), threads=(_long_thread(make_post, make_thread),))
    page.set_viewport_size({"width": 1280, "height": 700})
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    latest = _panel(page).locator("article[data-post-id='TH-1-7']")
    # 検証
    expect(latest).to_be_focused()
    assert_at_latest(page, latest)
    expect(latest.locator("[data-folded]")).to_have_count(0)
    expect(latest.get_by_role("button", name=re.compile("続きを表示"))).to_have_count(0)


@pytest.mark.parametrize("kept", [pytest.param(False, id="not_kept"), pytest.param(True, id="kept")])
def test_open_latest_when_libraries_late(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread, *, kept: bool
) -> None:
    """フォントと mdmark が遅れて届いて書き込みの高さが変わっても、最新の書き込みに位置を合わせ、フォーカスを保つ（正常系）。"""
    # 準備
    thread = _long_thread(make_post, make_thread)
    if kept:
        thread["keep"] = {"author": "ai", "reason": "後で参照する一覧", "created": "2026-11-08T00:00:00+00:00", "last_post": "TH-1-7"}
    url, _ = write_review_preview(make_item("D-1"), threads=(thread,))
    page.set_viewport_size({"width": 1280, "height": 700})
    fonts = WebFonts(page)
    fonts.hold("file")
    mdmark = hold_library(page, MDMARK_URL)
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    latest = _panel(page).locator("article[data-post-id='TH-1-7']")
    expect(latest).to_be_focused()
    mdmark.wait_requested()
    fonts.wait_requested()
    # 実行
    fonts.release()
    # フォントの後の位置の合わせ直しを終えてから、mdmark の本文で高さを変える
    page.evaluate("() => document.fonts.ready.then(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))))")
    mdmark.release()
    # 検証
    expect(latest.locator("div[data-part=body] p")).not_to_have_count(0)
    assert_at_latest(page, latest)
    expect(latest).to_be_focused()


def _diagram_thread(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> tuple[Locator, HeldLibrary]:
    """図のライブラリの読み込みを止めて、最新の書き込みが図を持つ長いスレッドを開き、最新の書き込みと留めた要求を返却する。"""
    thread = _long_thread(make_post, make_thread)
    as_dicts(thread["posts"])[-1]["body"] = DIAGRAM_POST
    url, _ = write_review_preview(make_item("D-1", title="保存先の決め方"), threads=(thread,))
    page.set_viewport_size({"width": 1280, "height": 700})
    held = hold_library(page, MERMAID_URL)
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    latest = _panel(page).locator("article[data-post-id='TH-1-7']")
    expect(latest.locator("div.mermaid")).to_have_count(1)
    expect(latest).to_be_focused()
    held.wait_requested()
    return latest, held


def test_open_latest_when_scrolled_before_diagram(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """利用者が並びをスクロールした後は、図が描かれて書き込みの高さが変わっても位置を動かさない（正常系）。"""
    # 準備
    latest, held = _diagram_thread(page, write_review_preview, make_item, make_post, make_thread)
    rows = latest.locator("xpath=ancestor::ol")
    rows.hover()
    page.mouse.wheel(0, -5000)
    page.wait_for_function("(list) => list.scrollTop === 0", arg=rows.element_handle())
    # 実行
    held.release()
    # 検証
    expect(latest.locator("div.mermaid svg")).to_have_count(1, timeout=LIBRARY_DRAWN_MS)
    assert cast("object", rows.evaluate("(list) => list.scrollTop")) == 0


def test_post_tip_when_diagram_library_late(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """図のライブラリを読み込む間に開いた書き込みのツールチップは、図が描かれた後も開いたままにし、並びの位置も動かさない（正常系）。"""
    # 準備
    latest, held = _diagram_thread(page, write_review_preview, make_item, make_post, make_thread)
    assert_at_latest(page, latest)
    rows = latest.locator("xpath=ancestor::ol")
    latest.get_by_role("button", name=re.compile("D-1")).first.hover()
    assert_tip(page, "保存先の決め方")
    before = cast("object", rows.evaluate("(list) => list.scrollTop"))
    # 実行
    held.release()
    # 検証
    expect(latest.locator("div.mermaid svg")).to_have_count(1, timeout=LIBRARY_DRAWN_MS)
    wait_tip_kept(page)
    assert_tip(page, "保存先の決め方")
    assert cast("object", rows.evaluate("(list) => list.scrollTop")) == before


def test_older_posts_folded(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """最新以外の長い書き込みは 5 行までに畳み、「続きを表示」で全文、「折りたたむ」で畳み直す（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_long_thread(make_post, make_thread),))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    first = _panel(page).locator("article[data-post-id='TH-1-1']")
    more = first.get_by_role("button", name="TH-1-1 の書き込みの続きを表示")
    expect(more).to_have_attribute("aria-expanded", "false")
    # 実行
    more.click()
    # 検証
    less = first.get_by_role("button", name="TH-1-1 の書き込みの本文を折りたたむ")
    expect(less).to_have_attribute("aria-expanded", "true")
    expect(first).to_contain_text("8 行目")
    # 実行
    less.click()
    # 検証
    expect(more).to_be_visible()


def test_title_same_on_scroll(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """書き込みの並びが一番上でもスクロールした後でも、見出しのタイトルを 1 行にして `title` に全文を持ち、下の行に「続きを表示」を出し、見出しの高さを変えない（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_long_thread(make_post, make_thread),))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    title = _panel(page).locator("[data-part='thread-title']")
    heading = _panel(page).locator("h2").first
    expect(_panel(page).locator("article[data-post-id='TH-1-7']")).to_be_focused()
    # 実行（一番上へ戻す）
    _panel(page).locator("ol").first.evaluate("(list) => { list.scrollTop = 0; list.dispatchEvent(new Event('scroll')); }")
    # 検証
    expect(title).to_have_attribute("data-clamped", "")
    expect(title.locator("span[id]").first).to_have_attribute("title", "長いスレッドのタイトル。" * 8)
    expect(_panel(page).get_by_role("button", name="タイトルの続きを表示")).to_be_visible()
    top_height = cast("object", heading.evaluate("(element) => element.getBoundingClientRect().height"))
    # 実行（スクロールする）
    _panel(page).locator("ol").first.evaluate("(list) => { list.scrollTop = 200; list.dispatchEvent(new Event('scroll')); }")
    # 検証
    expect(title).to_have_attribute("data-clamped", "")
    expect(title.locator("span[id]").first).to_have_attribute("title", "長いスレッドのタイトル。" * 8)
    expect(_panel(page).get_by_role("button", name="タイトルの続きを表示")).to_be_visible()
    assert cast("object", heading.evaluate("(element) => element.getBoundingClientRect().height")) == top_height


def test_posts_keyboard_scroll(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """書き込みの並びは「スレッドの書き込み」のリストのまま、Tab で移ってキーボードで末尾までスクロールでき、axe の `scrollable-region-focusable` に該当しない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 700})
    url, _ = write_review_preview(make_item("D-1"), threads=(_long_thread(make_post, make_thread),))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    rows = _panel(page).get_by_role("list", name="スレッドの書き込み")
    # スレッドを開いた直後に移るフォーカスを待ってから、並びより前のボタンへフォーカスを移す
    expect(rows.locator("article[data-post-id='TH-1-7']")).to_be_focused()
    _panel(page).get_by_role("button", name="一覧へ戻る").focus()
    # 実行
    tab_to(page, rows)
    # 検証
    assert_focus_outline_inside(rows)
    assert_scrolls_to_end(page, rows)
    assert axe_rule_results(page, "ol[aria-label='スレッドの書き込み']", SCROLLABLE_REGION_RULE)["violations"] == []


def _first_long_post_thread(make_post: MakePost, make_thread: MakeThread) -> dict[str, object]:
    """3000 文字を超える 1 件の書き込みから作り、要約を持たないスレッド（タイトルは書き込みの 1 行目）を返却する。"""
    return make_thread("TH-1", make_post("TH-1-1", body=LONG_FIRST_LINE, read=True))


def test_long_title_truncated_on_open(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """3000 文字を超える書き込みから作ったスレッドを開いた直後から、見出しのタイトルを 1 行に省略して `title` に全文を持ち、「続きを表示」を出す（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_first_long_post_thread(make_post, make_thread),))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    title = _panel(page).locator("[data-part='thread-title']")
    button = _panel(page).get_by_role("button", name="タイトルの続きを表示")
    # 検証
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(title).to_have_attribute("data-clamped", "")
    expect(title.locator("span[id]").first).to_have_attribute("title", LONG_FIRST_LINE)
    assert as_float(cast("object", title.locator("span[id]").first.evaluate(TITLE_LINES_JS))) < ONE_LINE_LIMIT


def test_long_title_expand(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """「続きを表示」で全文を出して見出しの中で 288px までにしてスクロールさせ、「折りたたむ」で 1 行に戻す（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_first_long_post_thread(make_post, make_thread),))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    title = _panel(page).locator("[data-part='thread-title']")
    # 実行（開く）
    _panel(page).get_by_role("button", name="タイトルの続きを表示").click()
    region = _panel(page).get_by_role("region", name="スレッドのタイトルの全文")
    # 検証（開く）
    expect(_panel(page).get_by_role("button", name="タイトルを折りたたむ")).to_have_attribute("aria-expanded", "true")
    assert as_float(cast("object", region.evaluate("(element) => element.getBoundingClientRect().height"))) <= TITLE_EXPANDED_MAX_PX
    assert cast("object", region.evaluate("(element) => element.scrollHeight > element.clientHeight"))
    expect(_panel(page).locator("article[data-post-id='TH-1-1']")).to_be_visible()
    # 実行（折りたたむ）
    _panel(page).get_by_role("button", name="タイトルを折りたたむ").click()
    # 検証（折りたたむ）
    expect(title).to_have_attribute("data-clamped", "")
    assert as_float(cast("object", title.locator("span[id]").first.evaluate(TITLE_LINES_JS))) < ONE_LINE_LIMIT


@pytest.mark.parametrize("narrowed", [pytest.param(False, id="width-360"), pytest.param(True, id="panel-320")])
@pytest.mark.parametrize("expanded", [pytest.param(False, id="clamped"), pytest.param(True, id="expanded")])
def test_long_title_no_horizontal_scroll(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    *,
    narrowed: bool,
    expanded: bool,
) -> None:
    """3000 文字を超える書き込みのスレッドの見出しは、1 行の省略でも全文でも、幅 360px と最も狭めたパネルでパネルの右端を超えない（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_first_long_post_thread(make_post, make_thread),))
    page.set_viewport_size(WIDE_SIZE if narrowed else NARROWEST_SIZE)
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    if narrowed:
        narrow_left_panel(page)
    # 実行
    if expanded:
        _panel(page).get_by_role("button", name="タイトルの続きを表示").click()
    # 検証
    title = _panel(page).locator("[data-part='thread-title']")
    assert as_float(cast("object", title.evaluate("(element) => element.getBoundingClientRect().right"))) <= as_float(cast("object", _panel(page).evaluate("(element) => element.getBoundingClientRect().right")))
    assert_no_horizontal_scroll(page, _panel(page))


def test_title_id_links(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドの見出しのタイトルの中の記録にある D-1 をリンクにし、乗せるとツールチップを出し、押すと D-1 の詳細を開く（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-1")
    link = _panel(page).locator("[data-part='thread-title']").get_by_role("link", name="D-1")
    # 実行
    link.hover()
    # 検証
    expect(link).to_have_attribute("href", "#id=D-1")
    assert_tip(page, "最初の問い")
    link.click()
    expect(page).to_have_url(re.compile(r"id=D-1"))


@pytest.mark.parametrize("narrowed", [pytest.param(False, id="width-360"), pytest.param(True, id="panel-320")])
def test_no_horizontal_scroll(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    *,
    narrowed: bool,
) -> None:
    """1 スレッドの書き込み 50 件（3000 文字を超える書き込みと改行の無い長い URL を含む）を、幅 360px と、幅 1440px で左のパネルを下限の 320px にして開いても、ページもパネルも横にスクロールしない（正常系）。"""
    # 準備
    posts = [
        make_post(f"TH-1-{n}", author="ai" if n % 2 == 0 else "user", body=LONG_POST_BODY if n in (1, 25, 50) else f"{n} 件目の書き込み", read=True)
        for n in range(1, 51)
    ]
    url, _ = write_review_preview(make_item("D-1"), threads=(make_thread("TH-1", *posts, summary="長い相談", target="D-1"),))
    page.set_viewport_size(WIDE_SIZE if narrowed else NARROWEST_SIZE)
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    if narrowed:
        narrow_left_panel(page)
        expect(_panel(page).get_by_role("separator", name="コメントの一覧の幅")).to_have_attribute("aria-valuenow", "320")
    expect(_panel(page).locator("article")).to_have_count(50)
    # 検証
    assert_no_horizontal_scroll(page, _panel(page))


def test_post_id_touch_action(browser: Browser, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """指でスレッドの書き込みの中の項目の ID のボタンを押すと、ツールチップを出さずに 1 回でその項目の詳細パネルを開く（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1", title="最初の問い"), threads=(make_thread("TH-1", make_post("TH-1-1", author="ai", body="D-1 を確認してください。", read=True), summary="D-1 の相談"),))
    context = browser.new_context(has_touch=True, is_mobile=True, viewport=TOUCH_VIEWPORT)
    page = context.new_page()
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    button = page.locator("article[data-post-id='TH-1-1'] button.idlink", has_text="D-1")
    # 実行
    button.tap()
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-1"))
    expect(page.locator("[popover]:popover-open")).to_have_count(0)
    context.close()


def test_removed_style(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """削除した書き込みの行は左の線だけで示し、カードの見た目（枠線・角丸・背景色の組）を重ねない（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-1")
    # 実行
    _panel(page).get_by_role("button", name="TH-1 への返信を削除").click()
    row = _panel(page).locator("li:has(> [role=status])").filter(has_text="コメントを削除しました。")
    # 検証
    style = cast("object", row.evaluate(
        "e => { const s = getComputedStyle(e); return [s.borderLeftWidth !== '0px', s.borderTopWidth, s.borderRadius, s.backgroundColor]; }"
    ))
    assert style == [True, "0px", "0px", "rgba(0, 0, 0, 0)"]


@pytest.mark.parametrize("narrowed", [pytest.param(False, id="width-360"), pytest.param(True, id="panel-320")])
def test_target_row_fits_panel(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    *,
    narrowed: bool,
) -> None:
    """見出しの向けた項目の行は、長いタイトルでもパネルの右端を超えず、ID を折り返さずにタイトルの側を省略する（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-9", title="長い題" * 40), threads=(make_thread("TH-1", make_post("TH-1-1"), target="D-9"),))
    page.set_viewport_size(WIDE_SIZE if narrowed else NARROWEST_SIZE)
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    if narrowed:
        narrow_left_panel(page)
    # 検証
    target = _panel(page).get_by_role("button", name=re.compile(r"^D-9"))
    expect(target).to_be_visible()
    panel_right = as_float(cast("object", _panel(page).evaluate("(element) => element.getBoundingClientRect().right")))
    assert as_float(cast("object", target.evaluate("(element) => element.getBoundingClientRect().right"))) <= panel_right
    identifier = target.locator("span").first
    assert cast("object", identifier.evaluate("(element) => element.getClientRects().length")) == 1
    assert as_float(cast("object", identifier.evaluate("(element) => element.getBoundingClientRect().height"))) <= as_float(cast("object", target.locator("span").nth(1).evaluate("(element) => element.getBoundingClientRect().height"))) + 1
    assert cast("object", target.locator("span").nth(1).evaluate("(element) => element.scrollWidth > element.clientWidth"))
    assert_no_horizontal_scroll(page, _panel(page))


@pytest.mark.parametrize(
    ("file_path", "expected"),
    [
        pytest.param("workspace/CLAUDE.local.md", "CLAUDE.local.md", id="local"),
        pytest.param("workspace/CLAUDE.md", "CLAUDE.mdworkspace", id="workspace"),
        pytest.param("CLAUDE.md", "CLAUDE.md{parent}", id="ancestor"),
    ],
)
def test_target_when_claude_md(
    page: Page,
    tmp_path: Path,
    write_review_preview: WriteReviewPreview,
    write_threads: WriteThreads,
    make_item: MakeItem,
    make_thread: MakeThread,
    file_path: str,
    expected: str,
) -> None:
    """CLAUDE.md へ向けたスレッドは、向けた先にファイル名と直上のフォルダの名前を出し、押すとパネルを開いたまま右にそのファイルのペインを開く（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    path = write_file(tmp_path / file_path)
    file = file_at(list_files(url), path)
    write_threads(root, make_thread("TH-1", summary="出典の書き方の相談", target=file["target"]))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    target = _panel(page).get_by_role("button").filter(has_text=path.name)
    expect(target).to_have_text(expected.format(parent=tmp_path.name))
    # 実行
    target.click()
    # 検証
    page.wait_for_url(f"**rule={file['id']}**")
    expect(page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True).get_by_role("heading", level=2)).to_have_text(path.name)
    expect(_panel(page)).to_be_visible()


def test_target_when_claude_md_not_listed(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread
) -> None:
    """適用されている一覧に無い CLAUDE.md へ向けたスレッドは、向けた先を押せないファイル名のみで出す（正常系）。"""
    # 準備
    target = target_of(tmp_path / "outside" / "rules.md")
    url, _ = write_review_preview(make_item("D-1"), threads=(make_thread("TH-1", summary="出典の書き方の相談", target=target),))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    # 検証
    expect(_panel(page).get_by_text("rules.md", exact=True)).to_be_visible()
    expect(_panel(page).get_by_role("button", name="rules.md", exact=True)).to_have_count(0)


# ─── スレッドの保持（#930） ───

# 見出しの幅が、「一覧へ戻る」の文字を隠す境目の直前と境目のときの px
BACK_LABEL_HIDDEN_PX = 367
BACK_LABEL_SHOWN_PX = 368

# 見出しを持つスレッドの画面の幅を、引数の px に固定する
SET_HEADER_WIDTH_JS = """(button, width) => {
  const view = button.parentElement.parentElement;
  view.style.alignSelf = "flex-start";
  view.style.width = `${width}px`;
}"""

# 見出しの上の行のボタンが、どれも縦の中心をそろえ、文字の端を切らず、見出しの中に収まっているか
HEADER_FITS_JS = """(button) => {
  const header = button.parentElement;
  const frame = header.getBoundingClientRect();
  const buttons = [...header.querySelectorAll("button")];
  const boxes = buttons.map((one) => one.getBoundingClientRect());
  const centers = boxes.map((box) => box.top + box.height / 2);
  return {
    oneRow: Math.max(...centers) - Math.min(...centers) <= 1,
    notClipped: buttons.every((one) => [one, ...one.querySelectorAll("*")].every((e) => e.scrollWidth <= e.clientWidth + 1 || e.clientWidth === 0)),
    inside: boxes.every((box) => box.left >= frame.left && box.right <= frame.right),
  };
}"""


def _keep_button(page: Page) -> Locator:
    """「保持」のボタンを返却する。"""
    return _panel(page).get_by_role("button", name="保持", exact=True)


def _kept_thread(make_post: MakePost, make_thread: MakeThread) -> dict[str, object]:
    """AI が理由つきで保持した、オープンの TH-1 を返却する。"""
    return make_thread(
        "TH-1",
        make_post("TH-1-1", body="一覧がほしい", created="2026-10-12T01:00:00+00:00"),
        make_post("TH-1-2", author="ai", body="一覧にしました", created="2026-10-12T02:00:00+00:00"),
        summary="一覧の相談",
        keep={"author": "ai", "reason": "後で参照する一覧", "created": "2026-10-12T03:00:00+00:00", "last_post": "TH-1-2"},
    )


def test_keep(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「保持」は理由と確認を挟まずに書き込んでこの画面に留まり、押した状態と記録を出してフォーカスを戻す。もう一度押すと解除する（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview, "TH-2")
    keep = _keep_button(page)
    record = _panel(page).locator("article[data-event=keep]")
    expect(keep).to_have_attribute("aria-pressed", "false")
    # 実行（保持する）
    with page.expect_request(lambda request: request.method == "PATCH") as sent:
        keep.click()
    # 検証
    assert sent.value.post_data_json == {"status": "keep", "reason": None}
    expect(keep).to_have_attribute("aria-pressed", "true")
    expect(keep).to_be_focused()
    expect(record).to_contain_text("あなたが保持しました")
    assert "thread=TH-2" in page.url
    threads = {thread["id"]: thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])}
    assert as_dict(as_dict(threads["TH-2"])["keep"])["author"] == "user"
    # 実行（解除する）
    with page.expect_request(lambda request: request.method == "PATCH") as released:
        keep.click()
    # 検証
    assert released.value.post_data_json == {"status": "open", "reason": None}
    expect(keep).to_have_attribute("aria-pressed", "false")
    expect(keep).to_be_focused()
    expect(record).to_have_count(0)
    threads = {thread["id"]: thread for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])}
    assert "keep" not in as_dict(threads["TH-2"])


def test_keep_when_kept_by_ai(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment, make_post: MakePost, make_thread: MakeThread
) -> None:
    """AI が保持したスレッドも押した状態にし、書き込みの後ろ、レビュー中の返信の前に、理由つきの記録を出す（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(_kept_thread(make_post, make_thread),),
        comments=(free_comment(make_comment("C-43", body="了解", thread="TH-1")),),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    # 検証
    expect(_keep_button(page)).to_have_attribute("aria-pressed", "true")
    rows = _panel(page).locator("ol > li > article")
    expect(rows).to_have_count(4)
    assert cast("object", rows.evaluate_all("items => items.map(e => e.dataset.comment ?? e.dataset.postId ?? e.dataset.event)")) == ["TH-1-1", "TH-1-2", "keep", "C-43"]
    expect(rows.nth(2)).to_contain_text("AI が保持しました")
    expect(rows.nth(2)).to_contain_text("後で参照する一覧")


def test_keep_invalidated_by_reply(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread, call_tool: CallTool
) -> None:
    """次の書き込みがあると、書き換えの通知での再描画で「保持」を押していない状態に戻す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"), threads=(_kept_thread(make_post, make_thread),))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    expect(_keep_button(page)).to_have_attribute("aria-pressed", "true")
    # 実行
    replied = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "追記しました", "summary": "一覧の相談"}])
    committed = call_tool("commit", workspace=str(root), summary="返信した")
    # 検証
    assert replied.is_error is False, replied.text
    assert committed.is_error is False, committed.text
    expect(_panel(page).locator("ol")).to_contain_text("追記しました", timeout=UPDATE_TIMEOUT_MS)
    expect(_keep_button(page)).to_have_attribute("aria-pressed", "false")
    expect(_panel(page).locator("article[data-event=keep]")).to_have_count(0)


def test_keep_when_closed(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """クローズのスレッドには「保持」を出さない（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "TH-5")
    # 検証
    expect(_panel(page).get_by_role("button", name="オープンに戻す")).to_be_visible()
    expect(_keep_button(page)).to_have_count(0)


def test_keep_when_pressed_again_while_keeping(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """保持を待つ間は「保持」と「クローズにする」を押せず、もう一度押しても要求は 1 回で、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "TH-2")
    held = hold_requests(page, "**/api/threads/*", "PATCH")
    keep = _keep_button(page)
    width = settled_width(keep)
    # 実行
    press_twice(keep)
    # 検証
    assert_waiting(page, keep, held, width)
    expect(_panel(page).get_by_role("button", name="クローズにする")).to_be_disabled()
    held.release()
    expect(keep).to_have_attribute("aria-pressed", "true")
    expect(keep).to_be_enabled()


@pytest.mark.parametrize(
    ("pressed", "message"),
    [
        pytest.param("false", "保持できませんでした。サーバーが止まっています。再起動してから押してください。", id="keep"),
        pytest.param("true", "保持を解除できませんでした。サーバーが止まっています。再起動してから押してください。", id="release"),
    ],
)
def test_keep_failed(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread, pressed: str, message: str
) -> None:
    """保持か解除を書き込めなかったとき、理由を `role="alert"` で出し、ボタンの状態は変えない（異常系）。"""
    # 準備
    kept = _kept_thread(make_post, make_thread)
    threads = {"true": kept, "false": {key: value for key, value in kept.items() if key != "keep"}}
    url, _ = write_review_preview(make_item("D-1"), threads=(threads[pressed],))
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    expect(_keep_button(page)).to_have_attribute("aria-pressed", pressed)
    page.route("**/api/threads/TH-1", lambda route: route.abort())
    # 実行
    _keep_button(page).click()
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_text(message)
    expect(_keep_button(page)).to_have_attribute("aria-pressed", pressed)


def test_header_row_when_narrowest(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """最も狭めたパネル（幅 320px）でも、一覧へ戻る・保持・クローズにするを 1 行に並べ、文字を切らず、一覧へ戻るはアイコンだけにする（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_kept_thread(make_post, make_thread),))
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    # 実行
    narrow_left_panel(page)
    back = _panel(page).get_by_role("button", name="一覧へ戻る")
    expect(back).to_be_visible()
    page.evaluate("document.fonts.ready")
    # 検証
    expect(back.get_by_text("一覧へ戻る")).to_be_hidden()
    expect(back).to_have_attribute("data-tooltip", "一覧へ戻る")
    names = _panel(page).locator("button", has=page.locator("svg")).filter(has_text=re.compile("一覧へ戻る|保持|クローズにする"))
    assert cast("object", names.evaluate_all("buttons => buttons.map(b => b.textContent.trim())")) == ["一覧へ戻る", "保持", "クローズにする"]
    assert cast("object", back.evaluate(HEADER_FITS_JS)) == {"oneRow": True, "notClipped": True, "inside": True}
    assert_no_horizontal_scroll(page, _panel(page))


@pytest.mark.parametrize(
    ("width", "label_visible"),
    [pytest.param(BACK_LABEL_HIDDEN_PX, False, id="below"), pytest.param(BACK_LABEL_SHOWN_PX, True, id="at")],
)
def test_header_row_at_label_boundary(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    width: int,
    *,
    label_visible: bool,
) -> None:
    """見出しの幅 368px 未満で「一覧へ戻る」の文字を隠し、境目の前後のどちらでもボタンの文字を切らない（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(_kept_thread(make_post, make_thread),))
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    back = _panel(page).get_by_role("button", name="一覧へ戻る")
    page.evaluate("document.fonts.ready")
    # 実行
    back.evaluate(SET_HEADER_WIDTH_JS, width)
    # 検証
    expect(back.get_by_text("一覧へ戻る")).to_be_visible(visible=label_visible)
    assert cast("object", back.evaluate(HEADER_FITS_JS)) == {"oneRow": True, "notClipped": True, "inside": True}


def test_event_reason_folded(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """5 行を超える記録の理由は畳み、「続きを表示」で全文、「折りたたむ」で畳み直す（正常系）。"""
    # 準備
    closed = {"kind": "closed", "author": "ai", "reason": EIGHT_LINES, "created": "2026-10-12T03:00:00+00:00"}
    url, _ = write_review_preview(
        make_item("D-1"), threads=(make_thread("TH-1", make_post("TH-1-1"), status="closed", events=[closed]),)
    )
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    more = _panel(page).get_by_role("button", name="クローズにした理由の続きを表示")
    expect(more).to_have_attribute("aria-expanded", "false")
    # 実行
    more.click()
    # 検証
    less = _panel(page).get_by_role("button", name="クローズにした理由の本文を折りたたむ")
    expect(less).to_have_attribute("aria-expanded", "true")
    # 実行
    less.click()
    # 検証
    expect(more).to_be_visible()


def test_escape_back_when_detail_open(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ピン止めした一覧のスレッドと詳細パネルを開き、一覧が手前の間の Esc は、一覧へ戻るのみで詳細パネルを閉じない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 900})
    url, _ = spa_comments_preview
    open_spa(page, url, "?tab=decisions&panel=comments")
    _panel(page).get_by_role("button", name="ピン止めする（外側を押しても閉じない）").click()
    open_spa(page, url, "?tab=decisions&id=D-1&panel=comments&thread=TH-1")
    _panel(page).get_by_role("heading", level=2).first.click()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page).not_to_have_url(re.compile(r"thread="))
    expect(_panel(page)).to_be_visible()
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()


def test_post_thread_id_link_when_scrolled(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """スクロールしたスレッドの書き込みの ID のリンクで開くと、前のスレッドの位置を引き継がず、指した書き込みを並びの見える範囲に入れてフォーカスを移す（正常系）。"""
    # 準備（リンクを持つ最新の書き込みまで下がった TH-1 から、TH-2 の古い書き込みを指す）
    linking = _long_thread(make_post, make_thread)
    linking["posts"] = [*as_dicts(linking["posts"])[:-1], make_post("TH-1-7", author="ai", body="比較は TH-2-1 にあります。", created="2026-11-07T00:00:00+00:00")]
    page.set_viewport_size({"width": 1280, "height": 700})
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(linking, make_thread("TH-2", *(make_post(f"TH-2-{index}", author="ai", body=EIGHT_LINES) for index in range(1, 8)))),
    )
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    latest = _panel(page).locator("article[data-post-id='TH-1-7']")
    expect(latest).to_be_focused()
    assert_at_latest(page, latest)
    # 実行
    latest.locator("button.idlink[data-post='TH-2-1']").click()
    # 検証
    target = _panel(page).locator("[data-post-id='TH-2-1']")
    expect(target).to_be_focused()
    expect(target).to_be_in_viewport()
    assert "thread=TH-2" in page.url
