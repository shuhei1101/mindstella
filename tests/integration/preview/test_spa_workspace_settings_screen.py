"""画面設計『設定の画面.tsx』の結合テスト。"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, Route, expect
from preview_body_scroll_helpers import (
    MAIN_AREA,
    assert_scrollable_at_top,
    open_settings_screen,
    scroll_area_to,
    wait_area_scrolled,
)
from preview_edit_helpers import wait_edits_match, wait_saved_edit
from preview_library_helpers import (
    LIBRARY_DRAWN_MS,
    LIBRARY_TIMEOUT_MS,
    MDMARK_URL,
    HeldLibrary,
    hold_library,
    loading_text,
    slow_text,
    wait_mdmark_drawn,
    watch_loading,
)
from preview_list_scroll_helpers import assert_scrolls_to_last
from preview_spa_helpers import open_spa
from preview_voice_helpers import wait_transcription_status

if TYPE_CHECKING:
    from collections.abc import Callable

    from preview_fixture_types import StartFakeTranscriber, WritePreview, WriteReviewPreview
    from preview_fixture_types import StartVoicePreview as _StartVoicePreview

    from workspace_fixtures import MakeEdit, MakeItem


def test_title_is_stored(page: Page, spa_preview: str) -> None:
    """題名を書き換えると保存待ちに溜まる（正常系）。"""
    open_spa(page, spa_preview, "?tab=settings")
    title = page.get_by_role("textbox", name="題名")
    title.fill("画面の編集")
    title.blur()
    page.get_by_role("button", name="保存待ち").first.click()
    expect(page.get_by_role("complementary", name="保存待ちの編集")).to_contain_text("画面の編集")


def test_close_returns_to_overview(page: Page, spa_preview: str) -> None:
    """閉じると概要へ戻る（正常系）。"""
    open_spa(page, spa_preview, "?tab=settings")
    page.get_by_role("button", name="閉じる").click()
    expect(page.locator("#tile-open")).to_be_visible()


# ─── 画面設計の要素の確認項目 ───


def test_heading_label(page: Page, spa_preview: str) -> None:
    """画面の見出しは「設定」で、開いたときに見出しへフォーカスを移す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=settings")
    heading = page.get_by_role("heading", level=1)
    # 検証
    expect(heading).to_have_text("設定")
    expect(heading).to_be_focused()


def test_close_label(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """閉じるの文言は「閉じる」で、開く前の画面（保存待ちのパネルから開いたタスク）に戻り、溜めた編集は保存待ちに残る（正常系）。"""
    # 準備
    url, _ = write_edit_preview(make_item("T-1"), edits=(make_edit("E-1", target="settings", op="setting", key="summary", value="画面の編集", before="要件出しのスキル mindmap を設計する"),))
    open_spa(page, url, "?tab=tasks&panel=pending")
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="を開く").click()
    close = page.get_by_role("button", name="閉じる", exact=True)
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()
    # 実行
    expect(close).to_have_text("閉じる")
    close.click()
    # 検証
    expect(page.get_by_role("link", name="タスク")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("button", name="保存待ち").first).to_contain_text("1")


def test_title_label(page: Page, spa_preview: str) -> None:
    """題名は「題名」の 1 行の必須の入力で、進め方の入力（プレイブック・フェーズ・ゴール・最上位の軸の呼び名）を持たない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=settings")
    # 検証
    expect(page.get_by_role("textbox", name="題名")).to_have_attribute("type", "text")
    expect(page.get_by_role("textbox", name="題名")).to_have_attribute("required", "")
    expect(page.locator("label", has_text=re.compile("^題名")).locator("[aria-hidden=true]")).to_have_text("*")
    for key in ("target_label", "playbooks", "phases", "goal", "targets", "categories"):
        expect(page.locator(f"[data-key={key}]")).to_have_count(0)


def test_table_label(page: Page, spa_preview: str) -> None:
    """関連する場所は、その名前の表と「関連する場所を追加」を並べ、狭い幅でも画面を横にスクロールしない（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 390, "height": 844})
    open_spa(page, spa_preview, "?tab=settings")
    # 検証
    expect(page.get_by_role("group", name="関連する場所").get_by_role("table")).to_be_visible()
    expect(page.locator("[data-key=links]").get_by_role("button", name="関連する場所を追加")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_table_cells_visible(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """関連する場所の表のセルに入力欄と削除のボタンを描き、狭い幅でも操作の列を表の中に収める（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), settings={**valid_settings, "links": [{"title": "設計", "url": "https://example.com/a"}]})
    page.set_viewport_size({"width": 390, "height": 844})
    # 実行
    open_spa(page, url, "?tab=settings")
    group = page.get_by_role("group", name="関連する場所")
    # 検証
    expect(group.get_by_role("textbox", name="1 行目の表示名")).to_have_value("設計")
    expect(group.get_by_role("textbox", name="1 行目のURL")).to_have_value("https://example.com/a")
    remove = group.get_by_role("button", name="1 行目を削除")
    expect(remove).to_be_visible()
    table = group.bounding_box()
    box = remove.bounding_box()
    assert table is not None
    assert box is not None
    assert box["x"] + box["width"] <= table["x"] + table["width"] + 1


# 操作列のボタンのうち、ボタンかその中のアイコンがセルの左右の余白を除いた範囲からはみ出したものの読み上げの名前を返却する（小数の丸めの 0.5px まで許可する）
ACTION_OVERFLOWS_JS = """(group) => [...group.querySelectorAll('tbody tr > td:last-child')].flatMap((cell) => {
    const box = cell.getBoundingClientRect();
    const style = getComputedStyle(cell);
    const left = box.left + parseFloat(style.paddingLeft);
    const right = box.right - parseFloat(style.paddingRight);
    return [...cell.querySelectorAll('button')].filter((button) => [button, ...button.querySelectorAll('svg')].some((part) => {
        const rect = part.getBoundingClientRect();
        return rect.width === 0 || rect.left < left - 0.5 || rect.right > right + 0.5;
    })).map((button) => button.getAttribute('aria-label') ?? button.textContent);
})"""

# 操作列の幅を確認する画面の幅
ACTION_WIDTHS = [pytest.param(1280, id="w1280"), pytest.param(768, id="w768"), pytest.param(390, id="w390")]


@pytest.mark.parametrize("width", ACTION_WIDTHS)
def test_table_action_column_width(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object], width: int) -> None:
    """関連する場所の表の操作列は、削除のボタンとアイコンを、どの画面の幅でもセルの左右の余白の内側に収める（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), settings={**valid_settings, "links": [{"title": "設計", "url": "https://example.com/a"}]})
    page.set_viewport_size({"width": width, "height": 844})
    # 実行
    open_spa(page, url, "?tab=settings")
    group = page.get_by_role("group", name="関連する場所")
    # 検証
    expect(group.get_by_role("button", name="1 行目を削除")).to_be_visible()
    assert group.evaluate(ACTION_OVERFLOWS_JS) == []


# 「会話の圧縮」の表の下に出す説明
COMPACT_DOCS_HINT = "会話を圧縮した後に、Claude Code へ読み込ませる Markdown の文書です。ワークスペースの直下からのパスで記載し、上から順に注入します。"


def _compact_docs_preview(write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> str:
    """`compact_docs` が `a.md`・`b.md` の設定のワークスペースを配る。"""
    return write_preview(make_item("D-1"), settings={**valid_settings, "compact_docs": ["a.md", "b.md"]})


@pytest.mark.parametrize("width", ACTION_WIDTHS)
def test_compact_docs_action_column_width(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object], width: int) -> None:
    """圧縮の後に注入する文書の表の操作列は、移動と削除のボタンとアイコンを、どの画面の幅でもセルの左右の余白の内側に収める（正常系）。"""
    # 準備
    url = _compact_docs_preview(write_preview, make_item, valid_settings)
    page.set_viewport_size({"width": width, "height": 844})
    # 実行
    open_spa(page, url, "?tab=settings")
    group = page.get_by_role("group", name="圧縮の後に注入する文書")
    # 検証
    expect(group.get_by_role("button", name=re.compile("^[12] 行目を(上へ移動|下へ移動|削除)$"))).to_have_count(6)
    assert group.evaluate(ACTION_OVERFLOWS_JS) == []


def test_compact_docs_label(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """圧縮の後に注入する文書は「会話の圧縮」のまとまりの表で、行ごとのパスの入力欄・移動と削除のボタン・「文書を追加」・説明を並べ、狭い幅でも画面を横にスクロールしない（正常系）。"""
    # 準備
    url = _compact_docs_preview(write_preview, make_item, valid_settings)
    page.set_viewport_size({"width": 390, "height": 844})
    # 実行
    open_spa(page, url, "?tab=settings")
    group = page.get_by_role("group", name="圧縮の後に注入する文書")
    # 検証
    expect(page.get_by_role("group", name="会話の圧縮")).to_contain_text("圧縮の後に注入する文書")
    expect(group.get_by_role("textbox", name="1 行目のパス")).to_have_value("a.md")
    expect(group.get_by_role("textbox", name="2 行目のパス")).to_have_value("b.md")
    expect(group.get_by_role("textbox", name="1 行目のパス")).to_have_attribute("placeholder", "docs/M1.md")
    expect(group.get_by_role("button", name="1 行目を上へ移動")).to_be_disabled()
    expect(group.get_by_role("button", name="2 行目を下へ移動")).to_be_disabled()
    expect(page.get_by_role("button", name="文書を追加")).to_be_visible()
    expect(page.get_by_text(COMPACT_DOCS_HINT)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")


def test_compact_docs_action(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """行の移動・追加・削除で並び全体を `compact_docs` の編集として溜め、空の行は溜めない（正常系）。"""
    # 準備
    url = _compact_docs_preview(write_preview, make_item, valid_settings)
    open_spa(page, url, "?tab=settings")
    group = page.get_by_role("group", name="圧縮の後に注入する文書")
    # 実行・検証（2 行目を上へ移動する）
    group.get_by_role("button", name="2 行目を上へ移動").click()
    wait_saved_edit(page, "compact_docs", ["b.md", "a.md"], "setting")
    expect(group.get_by_role("textbox", name="1 行目のパス")).to_have_value("b.md")
    # 実行・検証（空の行を追加して離れても溜めず、パスを入れて離れると末尾に溜める）
    page.get_by_role("button", name="文書を追加").click()
    added = group.get_by_role("textbox", name="3 行目のパス")
    added.focus()
    added.blur()
    wait_saved_edit(page, "compact_docs", ["b.md", "a.md"], "setting")
    added.fill(" c.md ")
    added.blur()
    wait_saved_edit(page, "compact_docs", ["b.md", "a.md", "c.md"], "setting")
    expect(group.get_by_role("textbox", name="3 行目のパス")).to_have_value("c.md")
    expect(group.get_by_role("button", name="3 行目を下へ移動")).to_be_disabled()
    # 実行・検証（1 行目を削除する）
    group.get_by_role("button", name="1 行目を削除").click()
    wait_saved_edit(page, "compact_docs", ["a.md", "c.md"], "setting")


def test_compact_docs_retained_state(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """溜めた並びは、画面を開き直しても保存待ちの編集を当てた値で描く（正常系）。"""
    # 準備
    url = _compact_docs_preview(write_preview, make_item, valid_settings)
    open_spa(page, url, "?tab=settings")
    page.get_by_role("group", name="圧縮の後に注入する文書").get_by_role("button", name="2 行目を上へ移動").click()
    wait_saved_edit(page, "compact_docs", ["b.md", "a.md"], "setting")
    # 実行
    page.reload()
    group = page.get_by_role("group", name="圧縮の後に注入する文書")
    # 検証
    expect(group.get_by_role("textbox", name="1 行目のパス")).to_have_value("b.md")
    expect(group.get_by_role("textbox", name="2 行目のパス")).to_have_value("a.md")


def test_history_limit_label(page: Page, spa_preview: str) -> None:
    """保持する回数は「保持する回数」の数の必須の入力（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=settings")
    # 検証
    expect(page.get_by_role("spinbutton", name="保持する回数")).to_be_visible()
    expect(page.get_by_role("spinbutton", name="保持する回数")).to_have_attribute("required", "")
    expect(page.locator("label", has_text="保持する回数").locator("[aria-hidden=true]")).to_have_text("*")


def test_description_label(page: Page, spa_preview: str) -> None:
    """説明は「説明」の何行も書き込む欄で、空にして離れると説明を削除する編集を溜める（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=settings")
    description = page.get_by_role("textbox", name="説明", exact=True)
    # 実行
    expect(description).to_have_js_property("tagName", "TEXTAREA")
    description.fill("話し合いの説明")
    description.blur()
    # 検証
    expect(page.locator("[data-key=description] [title=保存待ち]")).to_have_count(1)


# 保存待ちの編集に、文字起こしの設定の編集が溜まったか（arg は preset。ほかのキーを持たない）
TRANSCRIPTION_EDIT_MATCH_JS = (
    "(items, arg) => items.some(e => e.key === 'transcription'"
    " && JSON.stringify(e.value) === JSON.stringify(arg))"
)

# 用語集のプリセットの下のヒント
PRESET_HINT = "#pe-ws-transcription-preset-hint"


def _open_voice_settings(
    page: Page, start_voice_preview: _StartVoicePreview, transcriber_url: str, settings: dict[str, object]
) -> None:
    """文字起こしのサービスの URL を引き渡して配信し、文字起こしの可否を取得し終えた設定の画面を開く。"""
    url, _ = start_voice_preview(transcriber_url, settings=settings)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=settings")


def test_transcription(
    page: Page,
    start_voice_preview: _StartVoicePreview,
    start_fake_transcriber: StartFakeTranscriber,
    valid_settings: dict[str, object],
) -> None:
    """用語集のプリセットを選ぶと、transcription の編集を 1 件溜める。「音声入力」のまとまりは用語集のプリセットだけを持ち、候補は文字起こしの可否の presets（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    _open_voice_settings(
        page, start_voice_preview, fake.url, {**valid_settings, "transcription": {"preset": "開発"}}
    )
    preset = page.get_by_label("用語集のプリセット", exact=True)
    # 検証（今の値と候補）
    group = page.get_by_role("group", name="音声入力")
    expect(group).to_be_visible()
    expect(group.locator("input, select, textarea")).to_have_count(1)
    expect(page.get_by_text("文字起こし後の挙動")).to_have_count(0)
    expect(preset).to_have_value("開発")
    expect(preset.locator("option")).to_have_text(["サービスの既定", "一般", "開発"])
    expect(page.locator(PRESET_HINT)).to_have_text("文字起こしの補正に使用する用語集です。候補は文字起こしのサービスから取得します。")
    # 実行（用語集のプリセット）
    preset.select_option("一般")
    # 検証
    wait_edits_match(page, TRANSCRIPTION_EDIT_MATCH_JS, {"preset": "一般"})


def test_transcription_when_service_stopped(
    page: Page,
    start_voice_preview: _StartVoicePreview,
    unreachable_transcriber_url: str,
    valid_settings: dict[str, object],
) -> None:
    """文字起こしのサービスが使用できないときは、用語集のプリセットを今の値だけにして押せなくし、理由の文を出す（正常系）。"""
    # 準備・実行
    _open_voice_settings(
        page,
        start_voice_preview,
        unreachable_transcriber_url,
        {**valid_settings, "transcription": {"preset": "開発"}},
    )
    # 検証
    preset = page.get_by_label("用語集のプリセット", exact=True)
    expect(preset).to_be_disabled()
    assert preset.locator("option").all_inner_texts() == ["開発"]
    expect(page.locator(PRESET_HINT)).to_have_text(
        "文字起こしのサービスが起動していないため、候補を取得できません。サービスを起動してから設定の画面を再度開いてください。"
    )


# ─── MindStella のセッションの区画 ───

# 使用中のアカウント
SESSION_ACCOUNT = "/home/user/.claude-mindstella"

# 起動中の MindStella のセッションの状態の応答
SESSION_REPLY: dict[str, object] = {
    "status": "running",
    "last_error": None,
    "waiting": 0,
    "warnings": [],
    "account": SESSION_ACCOUNT,
    "specified_account": None,
    "closed": False,
    "background_tasks": [],
    "session_crons": [],
    "unidentified": False,
    "activity": "idle",
    "balancer_account": None,
    "context": None,
    "model": None,
    "current_work": None,
    "tmux": None,
}

# 切り替え先のアカウント
SWITCH_ACCOUNT = "~/.claude-account-b"


def _route_session(page: Page, reply: dict[str, object]) -> None:
    """画面の MindStella のセッションの状態の取得を、reply を返す応答に差し替える。"""
    body: dict[str, object] = {**SESSION_REPLY, **reply}
    page.route("**/api/session", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(body)))


def _route_restart(page: Page, status: int, body: dict[str, object], requests: list[object]) -> None:
    """画面からの再起動を、受けた本文を requests に記録して status と body を返す応答に差し替える。"""

    def handle(route: Route) -> None:
        """本文を記録して応答する。"""
        requests.append(route.request.post_data_json)
        content_type = "application/json" if status < 400 else "application/problem+json"
        route.fulfill(status=status, content_type=content_type, body=json.dumps(body))

    page.route("**/api/session/restart", handle)


def _session_section(page: Page) -> Locator:
    """「MindStella のセッション」の区画。"""
    return page.get_by_role("group", name="MindStella のセッション")


def test_session_section_label(page: Page, spa_preview: str) -> None:
    """区画の見出しは「MindStella のセッション」で、使用中のアカウントと選んだ経路を出す（正常系）。"""
    # 準備
    _route_session(page, {})
    # 実行
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    # 検証
    expect(section).to_be_visible()
    expect(section).to_contain_text("使用中のアカウント")
    expect(section).to_contain_text(SESSION_ACCOUNT)
    expect(section).to_contain_text("claude-balancer が選んだアカウント")


def test_session_account_when_specified(page: Page, spa_preview: str) -> None:
    """指定して起動したときは「指定したアカウント」と出す（正常系）。"""
    # 準備
    _route_session(page, {"specified_account": SESSION_ACCOUNT})
    # 実行
    open_spa(page, spa_preview, "?tab=settings")
    # 検証
    expect(_session_section(page)).to_contain_text("指定したアカウント")


def test_session_account_when_none(page: Page, spa_preview: str) -> None:
    """MindStella のセッションが無ければ「なし」と出し、アカウント切り替えを押せない（正常系）。"""
    # 準備
    _route_session(page, {"status": "none", "account": None})
    # 実行
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    # 検証
    expect(section).to_contain_text("なし")
    expect(section.get_by_role("button", name="アカウント切り替え")).to_be_disabled()


def test_switch_form_opens(page: Page, spa_preview: str) -> None:
    """アカウント切り替えで、必須の切り替え先のアカウント・会話（既定は新規の会話）・再起動・キャンセルを出す。切り替え先が空の間は、再起動を aria-disabled にして理由のツールチップを出す（正常系）。"""
    # 準備
    _route_session(page, {})
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    # 実行
    section.get_by_role("button", name="アカウント切り替え").click()
    # 検証
    target = section.get_by_role("textbox", name="切り替え先のアカウント")
    expect(target).to_be_visible()
    expect(target).to_have_attribute("maxlength", "1024")
    expect(target).to_have_attribute("required", "")
    expect(section.locator("label", has_text="切り替え先のアカウント").locator("[aria-hidden=true]")).to_have_text("*")
    expect(section.get_by_role("radiogroup", name="会話")).to_be_visible()
    expect(section.get_by_role("radio", name="新規の会話で始める")).to_be_checked()
    restart = section.get_by_role("button", name="再起動")
    expect(restart).to_have_attribute("aria-disabled", "true")
    expect(restart).to_have_attribute("title", "切り替え先のアカウントを入力してください")
    expect(section.get_by_role("button", name="キャンセル")).to_be_enabled()


def test_switch_restarts(page: Page, spa_preview: str) -> None:
    """切り替え先と会話を選んで再起動すると、本文の account・resume で依頼してフォームを閉じる（正常系）。"""
    # 準備
    requests: list[object] = []
    _route_session(page, {})
    _route_restart(page, 202, {"status": "restarting", "warnings": []}, requests)
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    section.get_by_role("button", name="アカウント切り替え").click()
    # 実行
    section.get_by_role("textbox", name="切り替え先のアカウント").fill(SWITCH_ACCOUNT)
    section.get_by_role("radio", name="前の会話を引き継ぐ").check()
    section.get_by_role("button", name="再起動").click()
    # 検証
    expect(section.get_by_role("textbox", name="切り替え先のアカウント")).to_have_count(0)
    assert requests == [{"account": SWITCH_ACCOUNT, "resume": True}]


def test_switch_cancel(page: Page, spa_preview: str) -> None:
    """キャンセルで依頼せずにフォームを閉じる（正常系）。"""
    # 準備
    requests: list[object] = []
    _route_session(page, {})
    _route_restart(page, 202, {"status": "restarting", "warnings": []}, requests)
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    section.get_by_role("button", name="アカウント切り替え").click()
    section.get_by_role("textbox", name="切り替え先のアカウント").fill(SWITCH_ACCOUNT)
    # 実行
    section.get_by_role("button", name="キャンセル").click()
    # 検証
    expect(section.get_by_role("button", name="アカウント切り替え")).to_be_visible()
    assert requests == []


def test_switch_when_account_missing(page: Page, spa_preview: str) -> None:
    """切り替え先が無いと返れば、入力欄の下に応答の detail を出してフォームを開いたままにする（異常系）。"""
    # 準備
    requests: list[object] = []
    detail = f"アカウントの設定のフォルダがありません: {SWITCH_ACCOUNT}"
    _route_session(page, {})
    _route_restart(page, 422, {"type": "about:blank", "title": "Unprocessable Content", "status": 422, "detail": detail, "stage": "account"}, requests)
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    section.get_by_role("button", name="アカウント切り替え").click()
    target = section.get_by_role("textbox", name="切り替え先のアカウント")
    target.fill(SWITCH_ACCOUNT)
    # 実行
    section.get_by_role("button", name="再起動").click()
    # 検証
    expect(section.get_by_role("alert")).to_contain_text(detail)
    expect(target).to_have_attribute("aria-invalid", "true")


def test_switch_failure_alert(page: Page, spa_preview: str) -> None:
    """切り替え先を借りられず前の指定で起動したときは、警告と理由を出す（異常系）。"""
    # 準備
    reason = f"{SWITCH_ACCOUNT}を借りられなかったため、前の指定で起動した: 借りられるアカウントがありません"
    _route_session(page, {"last_error": f"account_switch: {reason}", "specified_account": SESSION_ACCOUNT})
    # 実行
    open_spa(page, spa_preview, "?tab=settings")
    # 検証
    alert = _session_section(page).get_by_role("alert")
    expect(alert).to_contain_text("切り替え先のアカウントを借りられなかったため、前のアカウントで起動しました。")
    expect(alert).to_contain_text(reason)


# 新規の会話で再起動の確認の説明
NEW_CONVERSATION_DESCRIPTION = "前の会話の履歴は引き継ぎません。話し合いの記録とスレッドは、再起動した後も参照できます。"


def _open_new_conversation_confirm(page: Page, spa_preview: str) -> tuple[Locator, Locator]:
    """設定の画面を開いて「新規の会話で再起動」を押し、区画と確認のダイアログを返却する。"""
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    section.get_by_role("button", name="新規の会話で再起動").click()
    return section, page.get_by_role("dialog")


def test_new_conversation_label(page: Page, spa_preview: str) -> None:
    """アカウント切り替えの右に「新規の会話で再起動」を出し、MindStella のセッションが無ければ押せない（正常系）。"""
    # 準備
    _route_session(page, {"status": "none", "account": None})
    # 実行
    open_spa(page, spa_preview, "?tab=settings")
    section = _session_section(page)
    # 検証
    switch = section.get_by_role("button", name="アカウント切り替え")
    renew = section.get_by_role("button", name="新規の会話で再起動")
    expect(renew).to_be_disabled()
    switch_box = switch.bounding_box()
    renew_box = renew.bounding_box()
    assert switch_box is not None
    assert renew_box is not None
    assert renew_box["x"] > switch_box["x"]


def test_new_conversation_confirm_opens(page: Page, spa_preview: str) -> None:
    """押すと見出し・説明・実行・キャンセルを持つ確認を開き、キャンセルにフォーカスを移す（正常系）。"""
    # 準備
    _route_session(page, {})
    # 実行
    _section, dialog = _open_new_conversation_confirm(page, spa_preview)
    # 検証
    expect(dialog.get_by_role("heading", name="新規の会話で再起動しますか")).to_be_visible()
    expect(dialog).to_contain_text(NEW_CONVERSATION_DESCRIPTION)
    expect(dialog.get_by_role("button", name="新規の会話で再起動")).to_be_visible()
    expect(dialog.get_by_role("button", name="キャンセル")).to_be_focused()


def test_new_conversation_restarts(page: Page, spa_preview: str) -> None:
    """確認で「新規の会話で再起動」を選ぶと、アカウントを変えずに前の会話を引き継がない再起動を依頼して確認を閉じる（正常系）。"""
    # 準備
    requests: list[object] = []
    _route_session(page, {})
    _route_restart(page, 202, {"status": "restarting", "warnings": []}, requests)
    _section, dialog = _open_new_conversation_confirm(page, spa_preview)
    # 実行
    dialog.get_by_role("button", name="新規の会話で再起動").click()
    # 検証
    expect(dialog).to_have_count(0)
    assert requests == [{"account": None, "resume": False}]


@pytest.mark.parametrize("close", [pytest.param("button", id="cancel_button"), pytest.param("escape", id="escape")])
def test_new_conversation_cancel(page: Page, spa_preview: str, close: str) -> None:
    """キャンセルと Esc は、依頼せずに確認を閉じる（正常系）。"""
    # 準備
    requests: list[object] = []
    _route_session(page, {})
    _route_restart(page, 202, {"status": "restarting", "warnings": []}, requests)
    section, dialog = _open_new_conversation_confirm(page, spa_preview)
    # 実行
    if close == "button":
        dialog.get_by_role("button", name="キャンセル").click()
    else:
        page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(section.get_by_role("button", name="新規の会話で再起動")).to_be_enabled()
    assert requests == []


def test_new_conversation_rejected(page: Page, spa_preview: str) -> None:
    """依頼が断られたら、ボタンの下に応答の detail を出し、もう一度押すと消す（異常系）。"""
    # 準備
    requests: list[object] = []
    detail = "MindStella のセッションを再起動しています。起動中に戻ってから再起動してください"
    _route_session(page, {})
    _route_restart(page, 409, {"type": "about:blank", "title": "Conflict", "status": 409, "detail": detail, "stage": "restarting"}, requests)
    section, dialog = _open_new_conversation_confirm(page, spa_preview)
    # 実行
    dialog.get_by_role("button", name="新規の会話で再起動").click()
    # 検証
    alert = section.get_by_role("alert")
    expect(alert).to_contain_text(detail)
    section.get_by_role("button", name="新規の会話で再起動").click()
    expect(section.get_by_role("alert")).to_have_count(0)


def test_new_conversation_restarting(page: Page, spa_preview: str) -> None:
    """新規の会話で再起動を依頼してから起動中に戻るまで、ボタンの文言を変えずに aria-busy を true にし、アカウント切り替えの文言は変えない（正常系）。"""
    # 準備
    requests: list[object] = []

    def session(route: Route) -> None:
        """依頼を受けた後は restarting を返却する。"""
        route.fulfill(status=200, content_type="application/json", body=json.dumps({**SESSION_REPLY, "status": "restarting" if requests else "running"}))

    page.route("**/api/session", session)
    _route_restart(page, 202, {"status": "restarting", "warnings": []}, requests)
    section, dialog = _open_new_conversation_confirm(page, spa_preview)
    # 実行
    dialog.get_by_role("button", name="新規の会話で再起動").click()
    # 検証
    renew = section.get_by_role("button", name="新規の会話で再起動")
    expect(renew).to_have_attribute("aria-busy", "true")
    expect(renew).to_be_disabled()
    expect(section.get_by_role("button", name="アカウント切り替え")).to_be_disabled()
    expect(section.get_by_role("button", name="再起動中")).to_have_count(0)


@pytest.mark.parametrize(
    ("group", "name"),
    [
        pytest.param("関連する場所", "1 行目を削除", id="links_remove"),
        pytest.param("圧縮の後に注入する文書", "1 行目を下へ移動", id="compact_docs_down"),
        pytest.param("圧縮の後に注入する文書", "2 行目を上へ移動", id="compact_docs_up"),
        pytest.param("圧縮の後に注入する文書", "2 行目を削除", id="compact_docs_remove"),
    ],
)
def test_row_button_tooltip(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object], group: str, name: str) -> None:
    """表の行の削除・移動のボタンのツールチップは、読み上げの名前と同じ「{n} 行目を{操作}」（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), settings={**valid_settings, "links": [{"title": "設計", "url": "https://example.com/a"}], "compact_docs": ["a.md", "b.md"]})
    # 実行
    open_spa(page, url, "?tab=settings")
    # 検証
    expect(page.get_by_role("group", name=group).get_by_role("button", name=name)).to_have_attribute("data-tooltip", name)


# mdmark で描く 2 つの表の、読み込み中の表示の対象の名前と、読み込めない旨の文言
TABLE_TARGETS = ("関連する場所", "注入する文書")
TABLE_UNAVAILABLE_TEXTS = tuple(f"mdmark を読み込めないため、{name}を表示できません。ネットワークにつながっているか確認して、再読み込みしてください。" for name in ("関連する場所", "圧縮の後に注入する文書"))

# 表を描いた前後で許可する、表の下の設定の位置の差（px）
TABLE_SHIFT_TOLERANCE_PX = 2


def _open_tables_held(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> HeldLibrary:
    """mdmark の読み込みを止め、2 つの表がどちらも 2 行の設定の画面を開く。"""
    links = [{"title": "設計", "url": "https://example.com/a"}, {"title": "仕様", "url": "https://example.com/b"}]
    url = write_preview(make_item("D-1"), settings={**valid_settings, "links": links, "compact_docs": ["a.md", "b.md"]})
    held = hold_library(page, MDMARK_URL)
    page.clock.install()
    open_spa(page, url, "?tab=settings")
    held.wait_requested()
    return held


def _expect_tables_drawn(page: Page) -> None:
    """2 つの表の 2 行目まで描き終えるのを待つ。"""
    for name in ("関連する場所", "圧縮の後に注入する文書"):
        expect(page.get_by_role("group", name=name).get_by_role("button", name="2 行目を削除")).to_be_visible(timeout=LIBRARY_DRAWN_MS)


def test_table_loading_visible_when_library_late(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """mdmark を読み込む間は、2 つの表の位置に経過時間に応じた読み込み中の表示を出し、読み込みを終えると表に替える（正常系）。"""
    # 準備
    watch = watch_loading(page, *TABLE_TARGETS)
    held = _open_tables_held(page, write_preview, make_item, valid_settings)
    # 検証（1 秒以上）
    for target in TABLE_TARGETS:
        expect(page.get_by_role("status").filter(has_text=loading_text(target))).to_be_visible()
    # 実行
    page.clock.fast_forward(9000)
    # 検証（10 秒以上。1 秒未満で文言が無いことは、記録した経過時間で確認する）
    for target in TABLE_TARGETS:
        expect(page.get_by_role("status").filter(has_text=slow_text(target))).to_be_visible()
    assert watch.unexpected() == []
    # 実行
    held.release()
    # 検証
    _expect_tables_drawn(page)
    expect(page.locator("[data-library-loading]")).to_have_count(0)


def test_table_loading_height(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """読み込み中の表示を 2 行の表に替えても、表の下の設定の位置を動かさない（正常系）。"""
    # 準備
    held = _open_tables_held(page, write_preview, make_item, valid_settings)
    for target in TABLE_TARGETS:
        expect(page.get_by_role("status").filter(has_text=loading_text(target))).to_be_visible()
    below = page.locator("[data-key=history_limit]")
    before = below.bounding_box()
    # 実行
    held.release()
    _expect_tables_drawn(page)
    wait_mdmark_drawn(page)
    # 検証
    after = below.bounding_box()
    assert before is not None
    assert after is not None
    assert abs(after["y"] - before["y"]) <= TABLE_SHIFT_TOLERANCE_PX


def test_table_unavailable_visible_when_timed_out(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """mdmark が待ちの上限を超えると、読み込み中の表示を 2 つの表を表示できない旨に替え、後から届いても変えない（異常系）。"""
    # 準備
    held = _open_tables_held(page, write_preview, make_item, valid_settings)
    expect(page.get_by_text(loading_text(TABLE_TARGETS[0]))).to_be_visible()
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証
    for text in TABLE_UNAVAILABLE_TEXTS:
        expect(page.get_by_text(text)).to_be_visible()
    expect(page.locator("[data-library-loading]")).to_have_count(0)
    # 実行（上限を超えた後に届く）
    held.release()
    wait_mdmark_drawn(page)
    # 検証
    for text in TABLE_UNAVAILABLE_TEXTS:
        expect(page.get_by_text(text)).to_be_visible()


# 指摘の登録漏れの確認の、チェックボックスのラベルとヒント
FEEDBACK_CHECK_LABEL = "AI が作業を終える前に確認する"
FEEDBACK_CHECK_HINT = (
    "取り込んだコメントごとに、指摘をタスクに登録したかを AI に指定させます。"
    "指定の無いコメントがある間は、AI は作業を終えられません。"
)


def test_feedback_check_label(page: Page, spa_preview: str) -> None:
    """「コメント」のまとまりに「指摘の登録漏れの確認」のチェックボックスとヒントを出し、設定が無ければオフ（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=settings")
    group = page.get_by_role("group", name="コメント", exact=True)
    check = group.get_by_role("checkbox", name=FEEDBACK_CHECK_LABEL)
    # 検証
    expect(group).to_contain_text("指摘の登録漏れの確認")
    expect(check).not_to_be_checked()
    expect(check).to_have_accessible_description(FEEDBACK_CHECK_HINT)


def test_feedback_check_action(page: Page, spa_preview: str) -> None:
    """オンにすると enabled が真、オフにすると偽の設定の編集を 1 件溜め、開き直しても選んだ値を戻す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=settings")
    check = page.get_by_role("checkbox", name=FEEDBACK_CHECK_LABEL)
    # 実行（オンにする。保存待ちに溜めた値を描くため、押した直後の状態は確認しない）
    check.click()
    # 検証
    wait_saved_edit(page, "feedback_check", {"enabled": True}, op="setting")
    expect(page.locator("[data-key=feedback_check] [title=保存待ち]")).to_have_count(1)
    # 実行（画面を開き直す）
    page.reload()
    # 検証
    expect(check).to_be_checked()
    # 実行（オフにする）
    check.click()
    # 検証
    wait_saved_edit(page, "feedback_check", {"enabled": False}, op="setting")
    expect(check).not_to_be_checked()


def test_feedback_check_initial_value(page: Page, write_preview: WritePreview, make_item: MakeItem, valid_settings: dict[str, object]) -> None:
    """設定の enabled が真なら、オンで開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), settings={**valid_settings, "feedback_check": {"enabled": True}})
    # 実行
    open_spa(page, url, "?tab=settings")
    # 検証
    expect(page.get_by_role("checkbox", name=FEEDBACK_CHECK_LABEL)).to_be_checked()


def test_region_action(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """画面に入らない設定に保存待ちのマーカーが付いても、画面の領域の中のみが縦にスクロールし、ページ全体の高さは画面の高さを超えない（正常系）。"""
    # 準備（指摘の登録漏れの確認が、開いた直後の画面に入らない高さにする）
    url, _ = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="settings", op="setting", key="feedback_check", value={"enabled": True}),))
    page.set_viewport_size({"width": 1280, "height": 520})
    # 実行
    open_spa(page, url, "?tab=settings")
    mark = page.locator("[data-key=feedback_check] [title=保存待ち]")
    # 検証（マーカーは画面に入らず、ページ全体の高さは画面の高さを超えない）
    expect(mark).to_have_count(1)
    expect(mark).not_to_be_in_viewport()
    assert cast("object", page.evaluate("document.scrollingElement.scrollHeight <= innerHeight"))
    # 実行・検証（領域の中のみが動き、最後の操作まで届く。トップバーとタブのバーは動かない）
    assert_scrolls_to_last(page, "main#main", "main#main button:has-text('新規の会話で再起動')")


def test_region_retained_state(page: Page, spa_preview: str) -> None:
    """画面の領域のスクロール位置を、再読み込みした後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 520})
    open_spa(page, spa_preview, "?tab=settings")
    scroll_area_to(page, MAIN_AREA, 200)
    # 実行
    page.reload()
    # 検証
    wait_area_scrolled(page, MAIN_AREA, 200)
    assert cast("object", page.evaluate("document.scrollingElement.scrollHeight <= innerHeight"))


def test_region_retained_state_when_history(page: Page, spa_preview: str) -> None:
    """画面の領域のスクロール位置を、戻る・進むで設定の画面に戻った後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 420})
    open_spa(page, spa_preview)
    open_settings_screen(page)
    scroll_area_to(page, MAIN_AREA, 150)
    # 実行（戻ってから進む）
    page.go_back()
    expect(page.locator("#tile-open")).to_be_visible()
    page.go_forward()
    # 検証
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()
    wait_area_scrolled(page, MAIN_AREA, 150)


def _open_from_pending(page: Page) -> None:
    """保存待ちのパネルから、設定の編集を開く。"""
    page.get_by_role("button", name=re.compile("^保存待ち")).first.click()
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="を開く").click()
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()


@pytest.mark.parametrize("open_screen", [pytest.param(open_settings_screen, id="display-settings"), pytest.param(_open_from_pending, id="pending")])
def test_region_reset(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, open_screen: Callable[[Page], None]
) -> None:
    """スクロールした概要から「設定を編集する」か保存待ちのパネルで設定の画面を開くと、先頭から表示する（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 420})
    url, _ = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="settings", op="setting", key="feedback_check", value={"enabled": True}),))
    open_spa(page, url)
    scroll_area_to(page, MAIN_AREA, 60)
    # 実行
    open_screen(page)
    # 検証
    assert_scrollable_at_top(page, MAIN_AREA, 60)
