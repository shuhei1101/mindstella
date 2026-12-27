"""画面設計『コメントの一覧.tsx』の結合テスト。"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, Route, ViewportSize, expect
from preview_comment_helpers import read_workspace_yaml
from preview_escape_helpers import blur_focus
from preview_focus_helpers import assert_focused_without_tooltip, topbar_button
from preview_pager_helpers import (
    PAGER_SIZE,
    TWO_PAGES,
    expect_ids,
    expect_page_params,
    history_length,
    numbered_ids,
    pager,
    wait_scrolled_to_top,
)
from preview_pending_helpers import assert_waiting, hold_requests, press_twice, settled_width
from preview_record_id_helpers import assert_described
from preview_spa_helpers import assert_below_topbar, open_spa
from preview_voice_helpers import (
    ADD_BUTTON,
    ADDED_TEXT,
    FAKE_MIC_SCRIPT,
    RECORDING_BUTTONS,
    VOICE_TIMEOUT_MS,
    assert_mic_blocked_after_click,
    read_review_comments,
    start_recording,
    wait_transcription_status,
)
from preview_width_helpers import (
    LONG_TITLE,
    NARROWEST_SIZE,
    assert_no_horizontal_scroll,
    narrow_left_panel,
)

from integration.server.applied_claude_md_helpers import list_files, target_of, write_file
from integration.voice_button_helpers import assert_voice_buttons
from json_values import as_dict, as_dicts, as_str, as_str_or_none
from workspace_fixtures import RECORD_DIR, MakeComment, MakePost, MakeThread, WriteThreads
from workspace_fixtures import MakeItem as _MakeItem

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import StartFakeTranscriber, WriteReviewPreview
    from preview_fixture_types import StartVoicePreview as _StartVoicePreview

# パネルを画面いっぱいに出す幅（これ以下）と、画面の高さ
NARROW_SIZE: ViewportSize = {"width": 800, "height": 700}

# 行の角丸・背景色・上の線の幅・下の線の種類と幅を読み込む
_ROW_STYLE_JS = "rows => rows.map((e) => { const s = getComputedStyle(e); return { radius: s.borderTopLeftRadius, background: s.backgroundColor, top: s.borderTopWidth, bottom: s.borderBottomStyle, bottomWidth: s.borderBottomWidth }; })"

# box-shadow の層ごとに、内側（inset）か、色の無い空の層かを返却する
_SHADOW_LAYERS_JS = """(e) => getComputedStyle(e).boxShadow.split(/,(?![^(]*\\))/).map((layer) => ({ inset: layer.includes("inset"), empty: layer.includes("rgba(0, 0, 0, 0)") }))"""

# 書き換えの通知・保存を待つ上限ミリ秒
UPDATE_TIMEOUT_MS = 10_000


def _panel(page: Page) -> Locator:
    """コメントの一覧のパネルを返却する。"""
    return page.get_by_role("dialog", name="コメント")


def _rows(page: Page) -> Locator:
    """スレッドの行を上から返却する。"""
    return _panel(page).locator("li[data-thread], li[data-pending]")


def _open(page: Page, spa_comments_preview: tuple[str, Path], search: str = "") -> Page:
    """コメントの一覧を開いた画面を返却する。"""
    url, _ = spa_comments_preview
    return open_spa(page, url, f"?tab=decisions&panel=comments{search}")


def _header_tab(panel: Locator, name: str) -> Locator:
    """詳細の見出しの切り替えのボタン（本文・関連・コメント）のうち、読み上げの名前が name で始まるものを返却する。"""
    return panel.get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile(f"^{name}"))


def test_heading(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """見出し「コメント」を、スレッドの一覧とスレッドの画面の両方で出す（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview)
    # 検証
    expect(_panel(page).get_by_role("heading", level=2, name="コメント")).to_be_visible()
    _rows(page).filter(has_text="二つ目の要約").locator("> button").click()
    expect(_panel(page).get_by_role("heading", level=2, name="コメント")).to_be_visible()


def test_review_entry(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「レビュー中」の起点は件数を出し、押すとレビュー中の書き込みの画面に切り替えて起点を出さない（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    entry = _panel(page).get_by_role("button", name="レビュー中の書き込みを確かめる（2 件）")
    # 実行
    expect(entry).to_have_text("レビュー中2")
    entry.click()
    # 検証
    page.wait_for_url("**review=1**")
    expect(_panel(page).get_by_role("button", name="レビュー中の書き込みを確かめる（2 件）")).to_have_count(0)


def test_close(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """閉じるボタン・Esc・グレーアウトのどれでもパネルを閉じ、search params から `panel` を除外する（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    # 実行（閉じるボタン）
    _panel(page).get_by_role("button", name="コメントの一覧を閉じる").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    assert "panel=" not in page.url
    # 実行（Esc）
    _open(page, spa_comments_preview)
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    # 実行（グレーアウト）
    _open(page, spa_comments_preview)
    page.mouse.click(1200, 400)
    # 検証
    expect(_panel(page)).to_have_count(0)


def test_status_filter(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """状態の絞り込みは件数つきの 3 つのボタンで、押した状態を `aria-pressed` で持ち、押すと行を絞る（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    group = _panel(page).get_by_role("group", name="スレッドの状態で絞る")
    # 検証（件数と押した状態）
    expect(group.get_by_role("button")).to_have_text(["オープン2", "クローズ1", "すべて3"])
    expect(group.get_by_role("button", name="オープン")).to_have_attribute("aria-pressed", "true")
    # 実行
    group.get_by_role("button", name="クローズ").click()
    # 検証
    page.wait_for_url("**tstatus=closed**")
    expect(group.get_by_role("button", name="クローズ")).to_have_attribute("aria-pressed", "true")
    expect(_rows(page)).to_have_count(1)
    expect(_rows(page).first).to_contain_text("閉じた話")


# CSS 変数を計算した後の色にして返却する
_RESOLVE_COLOR_JS = """(name) => {
    const probe = document.createElement('span');
    probe.style.backgroundColor = `var(${name})`;
    document.body.append(probe);
    const color = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return color;
}"""


def test_status_filter_look(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """状態の絞り込みは表示形式の切り替えと同じ切り替えボタンで、選んでいる状態を `--mantine-color-tab-selected` の面と太字で浮き出させる（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview)
    group = _panel(page).get_by_role("group", name="スレッドの状態で絞る")
    selected = group.get_by_role("button", name="オープン")
    unselected = group.get_by_role("button", name="クローズ")
    # 検証
    assert cast("object", selected.evaluate("e => getComputedStyle(e).backgroundColor")) == cast("object", page.evaluate(_RESOLVE_COLOR_JS, "--mantine-color-tab-selected"))
    assert int(as_str(cast("object", selected.evaluate("e => getComputedStyle(e).fontWeight")))) > int(as_str(cast("object", unselected.evaluate("e => getComputedStyle(e).fontWeight"))))
    assert cast("object", group.evaluate("e => getComputedStyle(e).borderTopWidth")) != "0px"


def test_tag_filter(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """行のタグを押すとそのタグで絞り、チップに件数を出し、× で解除する（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    # 実行
    _rows(page).filter(has_text="D-1 の案の相談").get_by_role("button", name="タグ「画面」で絞る").click()
    # 検証（タグで絞ると、まだ送信していない新規スレッドは並べない）
    page.wait_for_url("**ttag=**")
    expect(_rows(page)).to_have_count(1)
    expect(_panel(page)).to_contain_text("1 / 2 件")
    # 実行
    _panel(page).get_by_role("button", name="タグ「画面」の絞り込みを外す").click()
    # 検証
    expect(_rows(page)).to_have_count(3)
    assert "ttag=" not in page.url


def test_thread_rows(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """まだ送信していない新規スレッドを先頭に、続けてスレッドを最後の書き込みの新しい順に並べ、行を押すとスレッドの画面を開く（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    # 検証（並び）
    expect(_rows(page)).to_have_count(3)
    assert cast("object", _rows(page).evaluate_all("rows => rows.map(r => r.dataset.thread ?? r.dataset.pending)")) == ["C-41", "TH-2", "TH-1"]
    # 検証（未読の札）
    expect(_rows(page).filter(has_text="D-1 の案の相談").locator("[data-part=unread]")).to_have_text("未読")
    # 実行
    _rows(page).filter(has_text="二つ目の要約").locator("> button").click()
    # 検証
    page.wait_for_url("**thread=TH-2**")
    expect(_panel(page).get_by_role("heading", level=2, name="二つ目の要約")).to_be_visible()


def test_empty_state(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """並べる行が無いとき、絞り込みを含めた文言を出す（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "&tstatus=closed&ttag=調査")
    # 検証
    expect(_rows(page)).to_have_count(0)
    expect(_panel(page)).to_contain_text("タグ「調査」のクローズのスレッドはありません。")


def test_threads_unreadable(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドを読み込めないとき、理由を `role="alert"` で出し、まだ送信していない新規スレッドは並べる（異常系）。"""
    # 準備
    page.route("**/api/threads", lambda route: route.abort())
    # 実行
    _open(page, spa_comments_preview)
    # 検証
    alert = _panel(page).get_by_role("alert")
    expect(alert).to_have_text("スレッドを読めませんでした。サーバーが止まっています。再起動してから開いてください。")
    expect(_rows(page)).to_have_count(1)
    expect(_rows(page).first).to_have_attribute("data-pending", "C-41")


def test_threads_unreadable_with_detail(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドの読み取りが 422 のとき、`detail` を続けて出す（異常系）。"""
    # 準備
    body = {"type": "about:blank", "title": "Unprocessable Entity", "status": 422, "detail": "threads.yaml が壊れています"}

    def _refuse(route: Route) -> None:
        """スレッドの読み取りを 422 で断る。"""
        route.fulfill(status=422, content_type="application/problem+json", body=json.dumps(body))

    page.route("**/api/threads", _refuse)
    # 実行
    _open(page, spa_comments_preview)
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_text("スレッドを読めませんでした。threads.yaml が壊れています")


def test_new_thread(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """「新規スレッド」を押すと入力を出して入力欄へフォーカスを移し、溜めると一覧の先頭と起点の件数に追加する（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview)
    # 実行
    _panel(page).get_by_role("button", name="新規スレッド").click()
    field = _panel(page).get_by_role("textbox", name="新規スレッド")
    # 検証（入力欄へフォーカス）
    expect(field).to_be_focused()
    # 実行
    field.fill("全体を見直したい")
    _panel(page).get_by_role("button", name="レビューに追加").click()
    # 検証
    expect(field).to_have_value("")
    expect(_panel(page).get_by_role("button", name="レビュー中の書き込みを確かめる（3 件）")).to_be_visible()
    # まだ送信していない新規スレッドは、溜めた順に一覧の先頭へ並べる
    expect(_panel(page).locator("li[data-pending]")).to_have_count(2)
    expect(_panel(page).locator("li[data-pending]").last).to_contain_text("全体を見直したい")
    items = as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    assert [item["body"] for item in items if "target" not in item and "thread" not in item] == ["全体を見直したい"]



def test_new_thread_when_pressed_again_while_adding(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """溜めるのを待つ間にもう一度押しても溜めるのは 1 件で、待つ間は押せず、1 秒を超えるとボタンに回るマーカーを重ね、結果の行は文言だけにする（正常系）。"""
    # 準備
    _, root = spa_comments_preview
    _open(page, spa_comments_preview)
    _panel(page).get_by_role("button", name="新規スレッド").click()
    _panel(page).get_by_role("textbox", name="新規スレッド").fill("全体を見直したい")
    held = hold_requests(page, "**/api/comments", "POST")
    button = _panel(page).get_by_role("button", name="レビューに追加")
    width = settled_width(button)
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, width)
    message = _panel(page).get_by_role("status").filter(has_text="レビューに追加しています")
    expect(message).to_be_visible()
    expect(message.locator(".mantine-Loader-root")).to_have_count(0)
    held.release()
    expect(_panel(page).locator("li[data-pending]").filter(has_text="全体を見直したい")).to_have_count(1)
    items = as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    assert [item["body"] for item in items if "target" not in item and "thread" not in item] == ["全体を見直したい"]

def test_new_thread_close(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """新規スレッドの入力を閉じると「新規スレッド」に戻し、下書きは残す（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    _panel(page).get_by_role("button", name="新規スレッド").click()
    _panel(page).get_by_role("textbox", name="新規スレッド").fill("下書きの文")
    # 実行
    _panel(page).get_by_role("button", name="新規スレッドの入力を閉じる").click()
    # 検証
    expect(_panel(page).get_by_role("textbox", name="新規スレッド")).to_have_count(0)
    _panel(page).get_by_role("button", name="新規スレッド").click()
    expect(_panel(page).get_by_role("textbox", name="新規スレッド")).to_have_value("下書きの文")


def test_pin(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ピン止めを押すと `aria-pressed` を切り替えてグレーアウトを解除し、開き直しても適用する（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    pin = _panel(page).get_by_role("button", name="ピン止めする（外側を押しても閉じない）")
    expect(pin).to_have_attribute("aria-pressed", "false")
    expect(page.locator("[data-scrim]")).to_have_count(1)
    # 実行
    pin.click()
    # 検証
    pinned = _panel(page).get_by_role("button", name="ピン止めを外す（外側を押したら閉じる）")
    expect(pinned).to_have_attribute("aria-pressed", "true")
    expect(page.locator("[data-scrim]")).to_have_count(0)
    page.reload()
    expect(_panel(page).get_by_role("button", name="ピン止めを外す（外側を押したら閉じる）")).to_be_visible()


def test_scrim(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 901px 以上はパネル以外をグレーアウトし、幅 900px 以下はグレーアウトせずパネルを画面の幅いっぱいに出す（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview)
    # 検証（広い幅）
    expect(page.locator("[data-scrim]")).to_be_visible()
    # 実行（狭い幅）
    page.set_viewport_size(NARROW_SIZE)
    # 検証
    expect(page.locator("[data-scrim]")).to_be_hidden()
    box = _panel(page).bounding_box()
    assert box is not None
    assert box["width"] == NARROW_SIZE["width"]


def test_voice_input_when_service_stopped(
    page: Page,
    make_item: _MakeItem,
    start_voice_preview: _StartVoicePreview,
    unreachable_transcriber_url: str,
) -> None:
    """新規スレッドの入力で、文字起こしのサービスが起動していないときはマイクのボタンを押せなくし、押すと理由を結果の行に出す（正常系）。"""
    # 準備
    url, _ = start_voice_preview(unreachable_transcriber_url, make_item("D-1"))
    open_spa(page, url, "?tab=decisions&panel=comments")
    # 実行
    _panel(page).get_by_role("button", name="新規スレッド").click()
    # 検証
    field = page.get_by_role("textbox", name="新規スレッド")
    assert_mic_blocked_after_click(_panel(page).locator("form").filter(has=field), "[role=status]")


def test_voice_input_added(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """新規スレッドの入力で録音し、「レビューに追加」で終えると、文字起こしの結果を項目を指さない書き込みとしてレビュー中に溜め、スレッドを作らない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    open_spa(page, url, "?tab=decisions&panel=comments")
    with wait_transcription_status(page):
        _panel(page).get_by_role("button", name="新規スレッド").click()
    form = _panel(page).locator("form")
    start_recording(form)
    assert_voice_buttons(form, [*RECORDING_BUTTONS, ADD_BUTTON])
    # 実行
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    assert read_review_comments(root) == [(None, None, "案 A にする")]
    assert not (root / RECORD_DIR / "threads.yaml").exists()


def test_target_filter_removed(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """詳細パネルにコメントの一覧のボタンを置かず、トップバーで開いた一覧は項目で絞らずに全てのスレッドを並べ、新規スレッドは項目を指さずに溜める（正常系）。"""
    # 準備
    url, root = spa_comments_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(_header_tab(detail, "本文")).to_be_visible()
    expect(detail.get_by_role("button", name=re.compile("のコメントの一覧を開く"))).to_have_count(0)
    # 実行
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント（")).click()
    # 検証
    expect(_rows(page)).to_have_count(3)
    assert "ttarget=" not in page.url
    # 実行（新規スレッド）
    _panel(page).get_by_role("button", name="新規スレッド").click()
    expect(_panel(page).get_by_role("heading", name="新規スレッド")).to_be_visible()
    _panel(page).get_by_role("textbox", name="新規スレッド").fill("全体の進め方")
    _panel(page).get_by_role("button", name="レビューに追加").click()
    # 検証
    expect(_rows(page)).to_have_count(4, timeout=UPDATE_TIMEOUT_MS)
    saved = as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    assert (saved[-1].get("target"), saved[-1]["body"]) == (None, "全体の進め方")

# ─── パネルの上端（トップバーの下） ───


def test_panel_below_topbar(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 901px 以上のパネルはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    # 実行
    _open(page, spa_comments_preview)
    # 検証
    assert_below_topbar(page, _panel(page))


@pytest.mark.parametrize(
    "size",
    [pytest.param({"width": 900, "height": 800}, id="boundary"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_panel_covers_screen_when_narrow(page: Page, spa_comments_preview: tuple[str, Path], size: ViewportSize) -> None:
    """幅 900px 以下のパネルはトップバーまで覆い、画面全体に出す（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    _open(page, spa_comments_preview)
    # 検証
    box = _panel(page).bounding_box()
    assert box == {"x": 0, "y": 0, "width": size["width"], "height": size["height"]}
    top_label = cast("object", page.evaluate("() => document.elementFromPoint(10, 10)?.closest('[role=dialog]')?.getAttribute('aria-label')"))
    assert top_label == "コメント"


def test_scrim_below_topbar(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 901px 以上のグレーアウトはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    # 実行
    _open(page, spa_comments_preview)
    # 検証
    assert_below_topbar(page, page.locator("[data-scrim]"))


def test_topbar_usable_while_open(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 901px 以上は、パネルを開いている間もトップバーのコメントのボタンを押せ、押すとパネルを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, spa_comments_preview)
    # 実行
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント（")).click()
    # 検証
    expect(_panel(page)).to_have_count(0)


def test_row_labels_not_wrapped_when_narrow(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 390px でも、行の状態の札・作成者の文字は折り返さない（#690。正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, spa_comments_preview)
    rows = _panel(page).locator("li[data-thread]")
    expect(rows.first).to_be_visible()
    # 検証
    for selector in ("[data-state]", "[data-part=author]"):
        lines = [cast("object", element.evaluate(_TEXT_LINES_JS)) for element in rows.locator(selector).all()]
        assert lines, selector
        assert all(value == 1 for value in lines), (selector, lines)


# 要素の中の文字（テキストノード）が並ぶ行の数（折り返していなければ 1）
_TEXT_LINES_JS = "(e) => { const walker = document.createTreeWalker(e, NodeFilter.SHOW_TEXT); const tops = new Set(); for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) { if (node.textContent.trim() === '') continue; const range = document.createRange(); range.selectNodeContents(node); for (const rect of range.getClientRects()) if (rect.width > 0) tops.add(Math.round(rect.top)); } return tops.size; }"


def test_thread_row_id_markers(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドの行の要約の中の記録にある D-1 をマーカーにし、乗せても行のボタンにフォーカスしてもツールチップを出さず、行を開くボタンの aria-describedby で読み上げる（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    row = _rows(page).filter(has_text="D-1 の案の相談").locator("> button")
    marker = row.locator("[data-record-id='D-1']").first
    # 実行
    marker.hover()
    page.wait_for_timeout(300)
    hovered = page.locator(".term-tip").count()
    row.focus()
    page.wait_for_timeout(300)
    # 検証
    expect(row.locator("a")).to_have_count(0)
    assert hovered == 0
    expect(page.locator(".term-tip")).to_have_count(0)
    assert_described(page, row, "最初の問い")

# ─── 幅の区切り ───

# 左のパネルの幅を残す sessionStorage のキー（ワークスペースの配信ではワークスペースの ID を付ける）
_LEFT_WIDTH_KEY_JS = "'mindmap-left-panel-width' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')"

# 幅の区切りを出す広い幅
WIDE_SIZE: ViewportSize = {"width": 1440, "height": 800}


def _resizer(page: Page) -> Locator:
    """コメントの一覧の幅の区切りを返却する。"""
    return _panel(page).get_by_role("separator", name="コメントの一覧の幅")


def test_resizer_visible(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅の区切りは表示の幅が 901px 以上のときだけ出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    _open(page, spa_comments_preview)
    expect(_resizer(page)).to_be_visible()
    # 実行
    page.set_viewport_size({"width": 900, "height": 800})
    # 検証
    expect(_resizer(page)).to_have_count(0)


def test_resizer_initial_value(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """そのタブに残した幅が無ければ既定の 384 で開き、残した幅があればその幅、上限を超えるときは上限で開いて残した値は書き換えない（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    _open(page, spa_comments_preview)
    expect(_resizer(page)).to_have_attribute("aria-valuenow", "384")
    # 実行（残した幅で開き直す）
    page.evaluate(f"localStorage.setItem({_LEFT_WIDTH_KEY_JS}, '500')")
    page.reload()
    # 検証
    expect(_resizer(page)).to_have_attribute("aria-valuenow", "500")
    assert cast("object", _panel(page).evaluate("(e) => e.getBoundingClientRect().width")) == 500
    # 実行（上限を超える幅で開き直す）
    page.evaluate(f"localStorage.setItem({_LEFT_WIDTH_KEY_JS}, '1500')")
    page.reload()
    # 検証（上限は表示の幅から余白 44px を引いた幅）
    expect(_resizer(page)).to_have_attribute("aria-valuemax", "1396")
    expect(_resizer(page)).to_have_attribute("aria-valuenow", "1396")
    assert cast("object", page.evaluate(f"localStorage.getItem({_LEFT_WIDTH_KEY_JS})")) == "1500"


def test_resizer_action(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """→ で広げ ← で狭め、Home で下限、End で上限にし、変えた幅をそのタブに残す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    _open(page, spa_comments_preview)
    resizer = _resizer(page)
    resizer.focus()
    # 実行・検証（矢印キー）
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowLeft")
    expect(resizer).to_have_attribute("aria-valuenow", "400")
    assert cast("object", page.evaluate(f"localStorage.getItem({_LEFT_WIDTH_KEY_JS})")) == "400"
    # 実行・検証（Home・End）
    page.keyboard.press("Home")
    expect(resizer).to_have_attribute("aria-valuenow", "320")
    page.keyboard.press("End")
    expect(resizer).to_have_attribute("aria-valuenow", "1396")
    assert cast("object", page.evaluate(f"localStorage.getItem({_LEFT_WIDTH_KEY_JS})")) == "1396"
    # 実行・検証（ドラッグ）
    page.keyboard.press("Home")
    box = resizer.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 40, y)
    page.mouse.move(x + 80, y)
    page.mouse.up()
    expect(resizer).to_have_attribute("aria-valuenow", "400")
    assert cast("object", page.evaluate(f"localStorage.getItem({_LEFT_WIDTH_KEY_JS})")) == "400"


def test_resizer_max_when_detail_open(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """詳細パネルを開いていても、上限は表示の幅から余白を引いた幅のまま。重なったときはコメントの一覧を詳細パネルより前に出す（正常系）。"""
    # 準備・実行
    page.set_viewport_size(WIDE_SIZE)
    _open(page, spa_comments_preview, "&id=D-1")
    resizer = _resizer(page)
    resizer.focus()
    page.keyboard.press("End")
    # 検証（1440 から余白 44 を引いた幅）
    expect(resizer).to_have_attribute("aria-valuemax", "1396")
    expect(resizer).to_have_attribute("aria-valuenow", "1396")
    # 検証（重なった所では、コメントの一覧が前にある）
    detail = page.get_by_role("complementary", name="詳細").bounding_box()
    panel = _panel(page).bounding_box()
    assert detail is not None
    assert panel is not None
    x = (max(detail["x"], panel["x"]) + min(detail["x"] + detail["width"], panel["x"] + panel["width"])) / 2
    y = panel["y"] + panel["height"] / 2
    assert cast("object", page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('aside, section')?.getAttribute('aria-label')", [x, y])) == _panel(page).get_attribute("aria-label")


def _front_label(page: Page, first: Locator, second: Locator) -> str | None:
    """2 つのパネルが重なった範囲の中央にある要素の、最も近い aside・section の読み上げの名前を返却する。"""
    a = first.bounding_box()
    b = second.bounding_box()
    assert a is not None
    assert b is not None
    left = max(a["x"], b["x"])
    right = min(a["x"] + a["width"], b["x"] + b["width"])
    assert left < right, "パネルが重なっていません"
    x = (left + right) / 2
    y = max(a["y"], b["y"]) + 120
    return as_str_or_none(cast("object", page.evaluate("([x, y]) => document.elementFromPoint(x, y)?.closest('aside, section')?.getAttribute('aria-label')", [x, y])))


def test_overlap_front_when_pinned(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ピン止めした一覧と詳細パネルが重なるときは、最後に操作した側を前に出し、後ろの側も重なっていない範囲を押すと前に出る（正常系）。"""
    # 準備（ピン止めして詳細パネルを開き、一覧を上限まで広げて重ねる）
    page.set_viewport_size(WIDE_SIZE)
    _open(page, spa_comments_preview)
    _panel(page).get_by_role("button", name="ピン止めする（外側を押しても閉じない）").click()
    _open(page, spa_comments_preview, "&id=D-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_be_visible()
    _resizer(page).focus()
    page.keyboard.press("End")
    panel_label = _panel(page).get_attribute("aria-label")
    detail_label = detail.get_attribute("aria-label")
    # 検証（幅の区切りを動かした一覧が前）
    assert _front_label(page, _panel(page), detail) == panel_label
    # 実行（詳細パネルの重なっていない範囲を押す）
    detail_box = detail.bounding_box()
    assert detail_box is not None
    page.mouse.click(detail_box["x"] + detail_box["width"] - 24, detail_box["y"] + detail_box["height"] / 2)
    # 検証（詳細パネルが前で、一覧は閉じず操作できる）
    assert _front_label(page, _panel(page), detail) == detail_label
    expect(_panel(page)).to_be_visible()
    expect(_panel(page)).not_to_have_attribute("inert", "")
    # 実行（一覧の重なっていない範囲を押す）
    panel_box = _panel(page).bounding_box()
    assert panel_box is not None
    page.mouse.click(panel_box["x"] + 24, panel_box["y"] + panel_box["height"] / 2)
    # 検証（一覧が前で、詳細パネルも閉じない）
    assert _front_label(page, _panel(page), detail) == panel_label
    expect(detail).to_be_visible()
    expect(detail).not_to_have_attribute("inert", "")


def test_left_width_shared(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """コメントの一覧で変えた幅で表示の設定も開き、表示の設定は区切りを持たない（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    _open(page, spa_comments_preview)
    _resizer(page).focus()
    page.keyboard.press("ArrowRight")
    expect(_resizer(page)).to_have_attribute("aria-valuenow", "400")
    url, _ = spa_comments_preview
    # 実行
    open_spa(page, url, "?tab=decisions&panel=display")
    # 検証
    region = page.locator("[role=dialog][aria-label='表示の設定']")
    expect(region).to_have_count(1)
    assert cast("object", region.evaluate("(e) => e.getBoundingClientRect().width")) == 400
    expect(region.get_by_role("separator")).to_have_count(0)


@pytest.mark.parametrize("narrowed", [pytest.param(False, id="width-360"), pytest.param(True, id="panel-320")])
def test_no_horizontal_scroll(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: _MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    *,
    narrowed: bool,
) -> None:
    """スレッド 100 件（改行の無い長いタイトルを含む）を、幅 360px と、幅 1440px で左のパネルを下限の 320px にして開いても、ページもパネルも横にスクロールしない（正常系）。"""
    # 準備
    threads = tuple(
        make_thread(f"TH-{n}", make_post(f"TH-{n}-1", body="相談"), summary=LONG_TITLE if n % 10 == 1 else f"相談 {n}", target="D-1", tags=["画面"])
        for n in range(1, 101)
    )
    url, _ = write_review_preview(make_item("D-1", title=LONG_TITLE), threads=threads)
    page.set_viewport_size(WIDE_SIZE if narrowed else NARROWEST_SIZE)
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments")
    if narrowed:
        narrow_left_panel(page)
        expect(_resizer(page)).to_have_attribute("aria-valuenow", "320")
    # 1 ページの 50 件と、ページの切り替えを並べる
    expect(_rows(page)).to_have_count(50)
    expect(pager(page, "スレッドの一覧")).to_be_visible()
    # 検証
    assert_no_horizontal_scroll(page, _panel(page))


def test_thread_rows_divider(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """スレッドの行は角丸のカードにせず背景を付けず、行の下の区切りの線で分ける。まだ送信していない新規スレッドの線は破線（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview)
    styles = as_dicts(cast("object", _rows(page).evaluate_all(_ROW_STYLE_JS)))
    # 検証
    assert all(style["radius"] == "0px" and style["background"] == "rgba(0, 0, 0, 0)" and style["top"] == "0px" and style["bottomWidth"] != "0px" for style in styles)
    assert as_dict(styles[0])["bottom"] == "dashed"
    assert all(as_dict(style)["bottom"] == "solid" for style in styles[1:])


def test_status_filter_ring_inside(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ライトモードで、選んでいる状態は影を付けず、選択の色の輪をボタンの内側に収めて隣のボタンにかけない（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview)
    group = _panel(page).get_by_role("group", name="スレッドの状態で絞る")
    layers = as_dicts(cast("object", group.get_by_role("button", name="オープン").evaluate(_SHADOW_LAYERS_JS)))
    # 検証
    assert cast("object", page.evaluate("document.documentElement.classList.contains('dark')")) is False
    assert any(layer["inset"] for layer in layers)
    assert all(as_dict(layer)["inset"] or as_dict(layer)["empty"] for layer in layers)


def test_detail_from_thread_operable(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ピン止めしていない一覧のスレッドから開いた詳細パネルはグレーアウトの上に出て操作でき、中を押しても一覧を閉じない。グレーアウトを押すと一覧を閉じる（正常系）。"""
    # 準備
    _open(page, spa_comments_preview, "&thread=TH-1")
    # 実行（スレッドの向けた項目から詳細パネルを開き、タブを押す）
    _panel(page).get_by_role("button", name=re.compile("最初の問い")).click()
    detail = page.get_by_role("complementary", name="詳細")
    _header_tab(detail, "関連").click()
    # 検証
    expect(detail).to_have_attribute("data-raised", "")
    expect(_header_tab(detail, "関連")).to_have_attribute("aria-pressed", "true")
    expect(_panel(page)).to_be_visible()
    expect(_panel(page)).not_to_have_attribute("aria-modal", "true")
    # 実行（詳細パネルと一覧の間のグレーアウトを押す）
    panel_box = _panel(page).bounding_box()
    detail_box = detail.bounding_box()
    assert panel_box is not None
    assert detail_box is not None
    page.mouse.click((panel_box["x"] + panel_box["width"] + detail_box["x"]) / 2, detail_box["y"] + detail_box["height"] / 2)
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"panel=comments"))


def test_detail_from_thread_front_when_narrow(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 900px 以下でも、スレッドのリンクで開いた詳細パネルはコメントの一覧の前面に出て、閉じると一覧が前面に戻る（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    _open(page, spa_comments_preview, "&thread=TH-1")
    # 実行
    _panel(page).get_by_role("button", name=re.compile("最初の問い")).click()
    detail = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(detail).to_have_attribute("data-raised", "")
    assert _front_label(page, _panel(page), detail) == "詳細"
    # 実行（詳細を閉じる）
    detail.get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(detail).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    assert cast("object", page.evaluate("() => document.elementFromPoint(195, 420)?.closest('[role=dialog]')?.getAttribute('aria-label')")) == "コメント"


def test_detail_before_panel_under_scrim(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """先に開いていた詳細パネルは、トップバーから一覧を開くとグレーアウトの下に配置し、一覧はモーダルのまま（正常系）。"""
    # 準備
    url, _ = spa_comments_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_be_visible()
    # 実行
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント（")).click()
    # 検証
    expect(_panel(page)).to_have_attribute("aria-modal", "true")
    expect(detail).not_to_have_attribute("data-raised", "")


def test_thread_rows_kept(page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """有効な保持を持つオープンのスレッドの行だけに「保持中」を出す（正常系）。"""
    # 準備
    keep = {"author": "ai", "reason": "後で参照する一覧", "created": "2026-10-12T03:00:00+00:00"}
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(
            make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai"), summary="残した", keep={**keep, "last_post": "TH-1-2"}),
            make_thread("TH-2", make_post("TH-2-1"), make_post("TH-2-2", author="ai"), summary="残していない"),
            make_thread("TH-3", make_post("TH-3-1"), make_post("TH-3-2", author="ai"), summary="書き込みで無効", keep={**keep, "last_post": "TH-3-1"}),
        ),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments")
    # 検証
    expect(_rows(page)).to_have_count(3)
    expect(_panel(page).locator("li[data-thread='TH-1'] [data-part=keep]")).to_have_text("保持中")
    expect(_panel(page).locator("[data-part=keep]")).to_have_count(1)


@pytest.mark.parametrize(
    ("search", "title"),
    [pytest.param("", "閉じる（Esc）", id="list"), pytest.param("&thread=TH-1", "閉じる", id="thread"), pytest.param("&review=1", "閉じる", id="review")],
)
def test_close_tooltip(page: Page, spa_comments_preview: tuple[str, Path], search: str, title: str) -> None:
    """閉じるボタンのツールチップは、スレッドの一覧では「閉じる（Esc）」、スレッドとレビュー中の書き込みの画面では「閉じる」（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, search)
    # 検証
    expect(_panel(page).get_by_role("button", name="コメントの一覧を閉じる")).to_have_attribute("data-tooltip", title)


def test_pin_tooltip(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """ピン止めのボタンのツールチップは、ピン止めの前は「ピン止めする」、後は「ピン止めを外す」（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    pin = _panel(page).get_by_role("button", name="ピン止めする（外側を押しても閉じない）")
    expect(pin).to_have_attribute("data-tooltip", "ピン止めする")
    # 実行
    pin.click()
    # 検証
    expect(_panel(page).get_by_role("button", name="ピン止めを外す（外側を押したら閉じる）")).to_have_attribute("data-tooltip", "ピン止めを外す")


def test_tag_filter_clear_tooltip(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """タグの絞り込みを外す × のツールチップは、読み上げの名前と同じ「タグ「{タグ}」の絞り込みを外す」（正常系）。"""
    # 準備・実行
    _open(page, spa_comments_preview, "&ttag=画面")
    # 検証
    expect(_panel(page).get_by_role("button", name="タグ「画面」の絞り込みを外す")).to_have_attribute("data-tooltip", "タグ「画面」の絞り込みを外す")


def test_new_thread_close_tooltip(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """新規スレッドの入力の閉じるボタンのツールチップは「閉じる」（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    # 実行
    _panel(page).get_by_role("button", name="新規スレッド").click()
    # 検証
    expect(_panel(page).get_by_role("button", name="新規スレッドの入力を閉じる")).to_have_attribute("data-tooltip", "閉じる")


def test_escape_when_focus_outside(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """フォーカスがパネルの外にあっても、一覧のみを開いている間の Esc でパネルを閉じる（正常系）。"""
    # 準備
    _open(page, spa_comments_preview)
    blur_focus(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)


@pytest.mark.parametrize("opener", [pytest.param("絞り込み", id="filter_drawer"), pytest.param("表示の設定", id="display_settings")])
def test_focus_when_switched(page: Page, spa_preview: str, opener: str) -> None:
    """ドロワーかほかの左のパネルを開いたままコメントの一覧へ切り替えると、開いた一覧の見出しにフォーカスを残し、前に開いていたボタンへ移さない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    open_spa(page, spa_preview, "?tab=decisions")
    topbar_button(page, opener).click()
    expect(page.get_by_role("dialog", name=opener)).to_be_visible()
    # 実行
    topbar_button(page, "コメント").click()
    # 検証
    panel = page.get_by_role("dialog", name="コメント")
    expect(panel).to_be_visible()
    assert_focused_without_tooltip(page, panel.get_by_role("heading", name="コメント", exact=True))


# ─── スレッドの一覧のページ（#1072） ───

# スレッドの一覧のスクロール領域
THREAD_LIST = "[data-side-panel] ul:has(> li[data-thread])"


def _many_threads(make_post: MakePost, make_thread: MakeThread, count: int) -> tuple[dict[str, object], ...]:
    """最後の書き込みが TH-1 から順に古くなる、オープンのスレッドを count 件作る。"""
    return tuple(
        make_thread(f"TH-{number}", make_post(f"TH-{number}-1", created=f"2026-10-12T{(60 * 24 - number) // 60:02d}:{(60 * 24 - number) % 60:02d}:00+00:00"))
        for number in range(1, count + 1)
    )


def test_thread_pager_action(page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """スレッドを 50 件ずつ並べ、ページの切り替えを押すと、履歴に積まずに次のページを先頭から並べる（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    url, _ = write_review_preview(make_item("D-1"), threads=_many_threads(make_post, make_thread, TWO_PAGES))
    open_spa(page, url, "?tab=decisions&panel=comments")
    rows = _panel(page).locator("li[data-thread]")
    nav = pager(page, "スレッドの一覧")
    expect_ids(rows, numbered_ids("TH", 1, 50))
    expect(nav.get_by_role("status")).to_have_text("51 件中 1〜50 件")
    page.locator(THREAD_LIST).evaluate("(node) => { node.scrollTop = node.scrollHeight; }")
    before = history_length(page)
    # 実行
    nav.get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {"tpage": "2"})
    expect_ids(rows, ["TH-51"])
    wait_scrolled_to_top(page, THREAD_LIST)
    expect(nav.get_by_role("button", name="次のページ")).to_be_focused()
    assert history_length(page) == before


def test_thread_pager_position(page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """ページの切り替えを一覧の外の、新規スレッドの起点の上に留め、ページを切り替えても高さと位置を変えない（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    url, _ = write_review_preview(make_item("D-1"), threads=_many_threads(make_post, make_thread, TWO_PAGES))
    open_spa(page, url, "?tab=decisions&panel=comments")
    nav = pager(page, "スレッドの一覧")
    expect(nav).to_be_visible()
    first = nav.bounding_box()
    list_box = page.locator(THREAD_LIST).bounding_box()
    entry_box = _panel(page).get_by_role("button", name="新規スレッド").bounding_box()
    # 実行
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"tpage": "2"})
    # 検証
    assert first is not None
    assert list_box is not None
    assert entry_box is not None
    assert list_box["y"] + list_box["height"] <= first["y"] + 1
    assert first["y"] + first["height"] <= entry_box["y"] + 1
    assert nav.bounding_box() == first


def test_thread_pager_hidden(
    page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_comment: MakeComment, make_post: MakePost, make_thread: MakeThread
) -> None:
    """まだ送信していない新規スレッドを件数に含めず、スレッドが 50 件ならページの切り替えを出さない（正常系）。"""
    # 準備・実行
    url, _ = write_review_preview(
        make_item("D-1"), comments=(make_comment("C-1", target="D-1"),), threads=_many_threads(make_post, make_thread, 50)
    )
    open_spa(page, url, "?tab=decisions&panel=comments")
    # 検証
    expect(_rows(page)).to_have_count(51)
    expect(_panel(page).locator("[data-list-pager]")).to_have_count(0)


def test_pending_threads_on_every_page(
    page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_comment: MakeComment, make_post: MakePost, make_thread: MakeThread
) -> None:
    """まだ送信していない新規スレッドを、2 ページ目でも先頭へ並べる（正常系）。"""
    # 準備
    url, _ = write_review_preview(
        make_item("D-1"), comments=(make_comment("C-1", target="D-1"),), threads=_many_threads(make_post, make_thread, TWO_PAGES)
    )
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments&tpage=2")
    # 検証
    expect(_rows(page)).to_have_count(2)
    expect(_rows(page).first).to_have_attribute("data-pending", "C-1")
    expect(_rows(page).last).to_have_attribute("data-thread", "TH-51")


@pytest.mark.parametrize(
    ("file_path", "expected"),
    [
        pytest.param("workspace/CLAUDE.local.md", "CLAUDE.local.md", id="local"),
        pytest.param("workspace/CLAUDE.md", "CLAUDE.md workspace", id="workspace"),
        pytest.param("CLAUDE.md", "CLAUDE.md {parent}", id="ancestor"),
        pytest.param("outside/CLAUDE.md", "CLAUDE.md", id="not-listed"),
    ],
)
def test_row_target_when_claude_md(
    page: Page,
    tmp_path: Path,
    write_review_preview: WriteReviewPreview,
    write_threads: WriteThreads,
    make_item: _MakeItem,
    make_thread: MakeThread,
    file_path: str,
    expected: str,
) -> None:
    """CLAUDE.md へ向けたスレッドの行は、向けた先にファイル名と直上のフォルダの名前を出す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    path = write_file(tmp_path / file_path)
    listed = {str(file["path"]): str(file["target"]) for file in list_files(url)}
    write_threads(root, make_thread("TH-1", summary="決まりの相談", target=listed.get(str(path), target_of(path))))
    # 実行
    open_spa(page, url, "?tab=decisions&panel=comments")
    # 検証
    target = _rows(page).locator("[data-part=target]")
    expect(target).to_have_text(expected.format(parent=tmp_path.name))
    expect(target).to_have_attribute("title", expected.format(parent=tmp_path.name))


def test_thread_page_retained_state(page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_post: MakePost, make_thread: MakeThread) -> None:
    """スレッドの一覧の今のページを再読み込みの後に戻し、状態の絞り込みを変えると 1 ページ目に戻す（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=_many_threads(make_post, make_thread, TWO_PAGES))
    open_spa(page, url, "?tab=decisions&panel=comments")
    rows = _panel(page).locator("li[data-thread]")
    pager(page, "スレッドの一覧").get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"tpage": "2"})
    # 実行
    page.reload()
    # 検証
    expect_page_params(page, {"tpage": "2"})
    expect_ids(rows, ["TH-51"])
    # 実行
    _panel(page).get_by_role("group", name="スレッドの状態で絞る").get_by_role("button", name="すべて").click()
    # 検証
    expect_page_params(page, {})
    expect_ids(rows, numbered_ids("TH", 1, 50))
