"""画面設計『詳細パネル.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal, cast

import pytest
import yaml
from playwright.sync_api import Browser, Locator, Page, Route, ViewportSize, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from preview_a11y_checks import axe_rule_results
from preview_body_link_helpers import build_body_link_workspace
from preview_body_scroll_helpers import (
    LONG_LINES_BODY,
    SCROLLABLE_REGION_RULE,
    assert_focus_outline_inside,
    assert_scrolls_to_end,
    tab_to,
)
from preview_body_state_helpers import (
    assert_changed_state,
    assert_initial_state,
    change_state,
    stateful_body,
)
from preview_edit_helpers import edit_edits, edit_items
from preview_embed_helpers import (
    CLIPBOARD_PERMISSIONS,
    EMBEDDED_BODY,
    build_embedded_diff_workspace,
)
from preview_escape_helpers import (
    ESCAPE_DOC_ID,
    ESCAPE_PARTS,
    EscapePart,
    blur_focus,
    open_escape_body,
    select_body_text,
)
from preview_focus_helpers import assert_focused_without_tooltip
from preview_history_helpers import mismatch_body_diff
from preview_inert_helpers import PIN_NAME
from preview_library_helpers import (
    DIFF_URL,
    LIBRARY_DRAWN_MS,
    LIBRARY_TIMEOUT_MS,
    LOADING_TEXT,
    MDMARK_URL,
    MERMAID_URL,
    SLOW_TEXT,
    HeldLibrary,
    hold_library,
    wait_mdmark_drawn,
    wait_script_drawn,
    wait_tip_kept,
    watch_loading,
)
from preview_locate_helpers import LOCATE_NAME, WIDE_SIZE, located_row
from preview_pending_helpers import assert_waiting, hold_requests, press_twice, settled_width
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_tip
from preview_review_edit_helpers import (
    FIRST_BODY,
    RECORDING_NAME,
    edit_form,
    edit_row,
    open_edit,
    open_edit_screen,
    write_edit_workspace,
)
from preview_spa_helpers import (
    SELECT_BETWEEN_JS,
    assert_beside,
    assert_bottom_aligned,
    open_doc_loaded,
    open_spa,
    press_comment_add,
    press_selection_search,
)
from preview_voice_helpers import (
    ADD_BUTTON,
    ADDED_TEXT,
    FAKE_MIC_SCRIPT,
    INSERTED_TEXT,
    PAUSED_BUTTONS,
    RECORD_MS,
    STOPPED_REASON,
    VOICE_DEVICES,
    VOICE_TIMEOUT_MS,
    VoiceDevice,
    assert_mic_blocked_after_click,
    assert_mic_ready,
    assert_recording_wave,
    assert_voice_lines,
    new_voice_page,
    put_caret,
    read_review_comments,
    reload_and_open_restored,
    start_recording,
    wait_transcription_status,
)
from preview_width_helpers import LONG_TITLE, assert_text_wrapped

from external_source_fixtures import (
    EXT_DATA_PATH,
    EXT_DOC_PATH,
    EXT_HTML_PATH,
    EXT_PROMPT_PATH,
    FEATURE,
    external_item,
)
from integration.voice_button_helpers import assert_voice_buttons
from integration.voice_wave_helpers import WAVE_SELECTOR
from json_values import as_dict, as_dicts, as_float, as_list, as_str
from record_write_helpers import call_or_write, write_tool
from workspace_fixtures import (
    ADOPTED_OPTIONS,
    RECORD_DIR,
    CallTool,
    MakeComment,
    MakeEdit,
    MakeItem,
    MakePost,
    MakeThread,
    MakeWorkspace,
    WriteComments,
)
from workspace_fixtures import MakeItem as _MakeItem

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import (
        StartFakeTranscriber,
        WriteExternalPreview,
        WritePreview,
        WriteReviewPreview,
        WriteSamplePreview,
    )
    from preview_fixture_types import StartVoicePreview as _StartVoicePreview

# スクロールする本文のスクロールの位置（px）
SCROLLED_TOP = 600

# 本文の高さの変化でブラウザが補正する位置のずれ（px）
SCROLL_TOLERANCE = 10

# 矢印でコードブロックをスクロールし直す回数と、1 回ごとに待つ時間（ms）
ARROW_SCROLL_ATTEMPTS = 5
ARROW_SCROLL_WAIT_MS = 2000


def test_draws_body_with_mdmark(page: Page, spa_preview: str) -> None:
    """mdmark で本文を描き、見出しと表と案を出す（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel.get_by_role("heading", name="決め方")).to_be_visible()
    expect(panel.get_by_role("cell", name="表の行")).to_be_visible()
    expect(panel).to_contain_text("案 A")


def test_edit_stores_pending(page: Page, spa_preview: str) -> None:
    """タイトルを書き換えると保存待ちに溜まる（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    page.get_by_role("button", name="編集する").click()
    title = page.get_by_role("textbox", name="タイトル")
    title.fill("書き換えた題")
    title.blur()
    page.get_by_role("button", name="保存待ち").first.click()
    expect(page.get_by_role("complementary", name="保存待ちの編集")).to_contain_text("書き換えた題")


def test_remove_can_be_cancelled(page: Page, spa_preview: str) -> None:
    """項目の削除を溜め、取り消せる（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-2")
    page.get_by_role("button", name="編集する").click()
    page.get_by_role("button", name="項目を削除").click()
    cancel = page.get_by_role("button", name="削除を取り消す")
    expect(cancel).to_be_visible()
    cancel.click()
    expect(page.get_by_role("button", name="項目を削除")).to_be_visible()


def test_back_keeps_trail_over_reload(page: Page, spa_preview: str) -> None:
    """閲覧した項目の位置は履歴に持つので、再読み込みしても戻る・進むを押せる（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    back = panel.get_by_role("button", name="前の項目へ戻る")
    forward = panel.get_by_role("button", name="次の項目へ進む")
    expect(back).to_be_disabled()
    _header_tab(panel, "関連").click()
    panel.get_by_role("button", name="D-2").click()
    expect(back).to_be_enabled()
    page.reload()
    expect(back).to_be_enabled()
    back.click()
    expect(page).to_have_url(re.compile("id=D-1"))
    expect(back).to_be_disabled()
    expect(forward).to_be_enabled()


def test_back_keeps_trail_over_filter(page: Page, spa_preview: str) -> None:
    """絞り込みを変えても、閲覧した項目の位置を保つ（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&view=table&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    _header_tab(panel, "関連").click()
    panel.get_by_role("button", name="D-2").click()
    expect(page).to_have_url(re.compile("id=D-2"))
    page.get_by_role("button", name="状態: 保留 の条件を解除").click()
    expect(panel.get_by_role("button", name="前の項目へ戻る")).to_be_enabled()


def test_restores_body_scroll(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文をスクロールした項目を開き直すと、その位置へ戻る（正常系）。"""
    long_body = "\n\n".join(f"段落 {number}" for number in range(200))
    url = write_preview(make_item("D-1", title="長い本文", status="未決定", body="../docs/D-1.mark.md"), make_item("D-2", title="別の項目", status="未決定"), bodies={"D-1.mark.md": long_body})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.get_by_text("段落 199").wait_for()
    page.locator("aside .panel-body").evaluate(f"(element) => {{ element.scrollTop = {SCROLLED_TOP}; }}")
    page.wait_for_function("sessionStorage.getItem('mindmap-body-scroll' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')) !== null")
    page.goto(page.url.replace("id=D-1", "id=D-2"))
    page.get_by_role("complementary", name="詳細").wait_for()
    page.goto(page.url.replace("id=D-2", "id=D-1"))
    page.get_by_text("段落 199").wait_for()
    page.wait_for_function(f"Math.abs(document.querySelector('aside .panel-body').scrollTop - {SCROLLED_TOP}) < {SCROLL_TOLERANCE}")


# ─── 画面設計の要素の確認項目 ───

# 図を描き終わるまで待つ上限ミリ秒
DIAGRAM_TIMEOUT_MS = 20_000

# 差分のライブラリ jsdiff を配る URL（これだけ止める）
JSDIFF_URL_PATTERN = "https://cdn.jsdelivr.net/npm/diff@*/**"

# 本文の行の差分を打ち切らせる本文の行数
LARGE_LINE_COUNT = 5000

# 用語・ID のリンク・見出しのリンク・まとまりのリンクを持つ本文
LINKED_BODY = (
    "## 保存先\n\n"
    "保存先と AI と D-3 と D-99 と A-1\n\n"
    "```\n保存先 D-3\n```\n\n"
    "## 決め方\n\n"
    "[決め方](#決め方) と [V-1 へ](#diff=V-1)\n"
)

# HTML の本文
HTML_BODY = "<style>p { color: rgb(51, 51, 51); }</style>\n\n<h1>画面のモック</h1>\n<p>言い換えたい文</p>\n"

def _panel(page: Page) -> Locator:
    """詳細パネルを返却する。"""
    return page.get_by_role("complementary", name="詳細")


def _header_tab(panel: Locator, name: str) -> Locator:
    """詳細の見出しの切り替えのボタン（本文・関連・コメント）のうち、読み上げの名前が name で始まるものを返却する。"""
    return panel.get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile(f"^{name}"))


# 指で操作するスマホの画面幅と高さ
TOUCH_VIEWPORT: ViewportSize = {"width": 390, "height": 844}

# 指す先の無い ID・値の誤った ARIA の属性を検出する axe の規則
ARIA_VALID_ATTR_VALUE_RULE = "aria-valid-attr-value"

# 押せる範囲と周りの押す部品との間の大きさを検出する axe の規則
TARGET_SIZE_RULE = "target-size"


def _linked(page: Page, write_preview: WritePreview, make_item: MakeItem) -> Locator:
    """用語 G-1「保存先」・G-3「AI」、検討事項 D-3 と、リンクを持つ本文の資料 A-1 の詳細パネルを開く。"""
    url = write_preview(
        make_item("A-1"),
        make_item("D-3"),
        make_item("G-1", title="保存先", meaning="記録を置く場所"),
        make_item("G-3", title="AI", meaning="人工知能"),
        bodies={"A-1.mark.md": LINKED_BODY},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    panel.locator("a.term").first.wait_for()
    return panel


def _diff(page: Page, url: str, sel: str, item: str = "D-1", tab: str = "decisions") -> Locator:
    """差分の表示で項目の詳細パネルを開く。"""
    open_spa(page, url, f"?tab={tab}&view=table&id={item}&diff={sel}")
    panel = _panel(page)
    panel.get_by_role("heading", level=2).wait_for()
    return panel


def test_back_forward_label(page: Page, spa_preview: str) -> None:
    """戻る・進むは矢印のマーカーのボタンで、読み上げの名前は「前の項目へ戻る」「次の項目へ進む」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    panel = _panel(page)
    # 検証
    expect(panel.get_by_role("button", name="前の項目へ戻る")).to_have_text("←")
    expect(panel.get_by_role("button", name="次の項目へ進む")).to_have_text("→")


def test_back_forward_enabled(page: Page, spa_preview: str) -> None:
    """戻る・進むは、その向きに閲覧した項目があるときだけ押せる。押せないときは aria-disabled と理由のツールチップを持ち、押しても移らない（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    panel = _panel(page)
    back = panel.get_by_role("button", name="前の項目へ戻る")
    forward = panel.get_by_role("button", name="次の項目へ進む")
    expect(back).to_have_attribute("aria-disabled", "true")
    expect(back).to_have_attribute("data-tooltip", "前の項目はありません")
    expect(back).to_have_accessible_description("前の項目はありません")
    expect(forward).to_have_attribute("aria-disabled", "true")
    expect(forward).to_have_attribute("data-tooltip", "次の項目はありません")
    # aria-disabled のボタンは操作できる状態を待たずに押す
    back.click(force=True)
    # 実行（タブの切り替えは URL を変えないので、押した後の移動が済んでから URL を確認できる）
    _header_tab(panel, "関連").click()
    expect(page).to_have_url(re.compile(r"id=D-1"))
    panel.get_by_role("button", name="D-2").click()
    # 検証
    expect(back).to_be_enabled()
    expect(back).not_to_have_attribute("aria-disabled", "true")
    expect(back).to_have_attribute("data-tooltip", "前の項目へ戻る")
    expect(back).to_have_accessible_description("")
    expect(forward).to_have_attribute("aria-disabled", "true")
    expect(forward).to_have_attribute("data-tooltip", "次の項目はありません")


# パスのコピーのテストの本文
COPY_BODY = "## 決め方\n\n本文の段落\n"

# クリップボードへの書き込みを拒否する差し替え（読み込みの前に適用する）
REJECT_CLIPBOARD_SCRIPT = (
    "Object.defineProperty(navigator, 'clipboard', {configurable: true, value: "
    "{writeText: () => Promise.reject(new DOMException('denied', 'NotAllowedError'))}});"
)


def _copy_preview(write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> tuple[str, Path]:
    """本文を持つ検討事項 D-1・資料 A-1 と、本文を持たないタスク T-1 のワークスペースの配信の URL とフォルダを返却する。"""
    return write_edit_preview(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("A-1", body="../docs/A-1.mark.md"),
        make_item("T-1"),
        bodies={"D-1.mark.md": COPY_BODY, "A-1.mark.md": COPY_BODY},
    )


@pytest.mark.parametrize(
    ("search", "left_name"),
    [
        pytest.param("?tab=docs&id=A-1", "エクスポート", id="export"),
        pytest.param("?tab=decisions&id=D-1", "編集する", id="edit"),
    ],
)
def test_copy_path_label(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, search: str, left_name: str
) -> None:
    """見出しのエクスポートの右（エクスポートを出さないときは編集するの右）に、読み上げの名前とツールチップが「パスをコピー」のボタンを出す（正常系）。"""
    # 準備
    url, _ = _copy_preview(write_edit_preview, make_item)
    # 実行
    open_spa(page, url, search)
    panel = _panel(page)
    copy = panel.get_by_role("button", name="パスをコピー")
    # 検証
    expect(copy).to_be_visible()
    expect(copy).to_have_attribute("data-tooltip", "パスをコピー")
    left_box = panel.get_by_role("button", name=left_name).bounding_box()
    assert left_box is not None
    copy_box = copy.bounding_box()
    assert copy_box is not None
    assert left_box is not None
    assert copy_box is not None
    assert copy_box["x"] > left_box["x"]


@pytest.mark.parametrize(
    ("search", "relative"),
    [
        pytest.param("?tab=decisions&id=D-1", "docs/D-1.mark.md", id="body"),
        pytest.param("?tab=tasks&id=T-1", f"{RECORD_DIR}/tasks.yaml", id="yaml"),
    ],
)
def test_copy_path_action(
    page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, search: str, relative: str
) -> None:
    """パスのコピーを押すと、本文のファイル（本文を持たない項目は項目を持つ YAML のファイル）の絶対パスをクリップボードへ書き込む（正常系）。"""
    # 準備
    page.context.grant_permissions(CLIPBOARD_PERMISSIONS)
    url, root = _copy_preview(write_edit_preview, make_item)
    open_spa(page, url, search)
    copy = _panel(page).get_by_role("button", name="パスをコピー")
    # 実行
    copy.click()
    # 検証
    expect(copy).to_have_attribute("data-tooltip", "コピーしました")
    expect(page.get_by_role("alert")).to_have_count(0)
    assert cast("object", page.evaluate("navigator.clipboard.readText()")) == f"{root}/{relative}"


def test_copy_path_action_when_failed(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """クリップボードへ書き込めないときは、警告の文と全文を選んだ状態のパスをポップオーバーに出す（異常系）。"""
    # 準備
    page.add_init_script(REJECT_CLIPBOARD_SCRIPT)
    url, root = _copy_preview(write_edit_preview, make_item)
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 実行
    _panel(page).get_by_role("button", name="パスをコピー").click()
    # 検証
    expect(page.get_by_role("alert")).to_have_text("パスをコピーできませんでした。下のパスを選んでコピーしてください。")
    field = page.get_by_role("dialog").get_by_role("textbox", name="パスをコピー")
    expect(field).to_have_value(f"{root}/docs/D-1.mark.md")
    expect(field).to_be_focused()


def test_full_label(page: Page, spa_preview: str) -> None:
    """全画面表示のボタンの読み上げの名前は「全画面表示」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="全画面表示")).to_be_visible()


@pytest.mark.parametrize("width", [pytest.param(390, id="phone"), pytest.param(900, id="boundary")])
def test_full_hidden_when_narrow(page: Page, spa_preview: str, width: int) -> None:
    """幅 900px 以下では、全画面表示のボタンを出さない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 844})
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="詳細を閉じる")).to_be_visible()
    expect(_panel(page).get_by_role("button", name="全画面表示")).to_be_hidden()


def test_full_visible_when_wide(page: Page, spa_preview: str) -> None:
    """幅 901px では、全画面表示のボタンを出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 901, "height": 844})
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="全画面表示")).to_be_in_viewport(ratio=1)


def test_panel_covers_when_narrow(page: Page, spa_preview: str) -> None:
    """幅 900px では、詳細パネルを画面いっぱいに重ねる（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 900, "height": 844})
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page)).to_be_visible()
    assert _panel(page).bounding_box() == {"x": 0, "y": 0, "width": 900, "height": 844}


def test_panel_beside_when_wide(page: Page, spa_preview: str) -> None:
    """幅 901px では、本文を寄せて、詳細パネルを既定の幅で本文の右に並べる（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 901, "height": 844})
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page)).to_be_visible()
    assert_beside(page.locator("main#main"), _panel(page), width=640)


def test_options_visible(page: Page, spa_preview: str) -> None:
    """案のセクションは案を持つ検討事項にだけ出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    expect(_panel(page).get_by_role("heading", name="案", exact=True)).to_be_visible()
    # 実行
    open_spa(page, spa_preview, "?tab=tasks&id=T-1")
    # 検証
    expect(_panel(page).get_by_role("heading", name="案", exact=True)).to_have_count(0)


def _scroll_by_arrow(page: Page, code: Locator) -> None:
    """コードブロックへフォーカスを移して矢印でスクロールし、フォーカスしたまま横にスクロールできたかを待つ。読み込みで本文が描き直されてスクロールした位置が消えたときはスクロールし直す。"""
    for _ in range(ARROW_SCROLL_ATTEMPTS):
        code.focus()
        page.keyboard.press("ArrowRight")
        try:
            page.wait_for_function("() => document.activeElement.matches(\".md pre[tabindex='0']\") && document.activeElement.scrollLeft > 0", timeout=ARROW_SCROLL_WAIT_MS)
        except PlaywrightTimeoutError:
            continue
        return
    msg = "矢印でコードブロックを横に送れませんでした"
    raise AssertionError(msg)


def test_code_block_when_long_line(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文のコードブロックは、長い行を折り返さずコードブロックの中だけで横にスクロールし、フォーカスで止まって矢印でスクロールでき、axe の `scrollable-region-focusable` に該当しない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": LONG_LINES_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    code = _panel(page).locator(".md pre[tabindex='0']").first
    expect(code).to_be_visible()
    label = code.get_attribute("aria-label")
    # 実行・検証
    _scroll_by_arrow(page, code)
    expect(code).to_have_css("white-space", "pre")
    assert label == "コード: text"
    assert axe_rule_results(page, ".md pre[tabindex='0']", SCROLLABLE_REGION_RULE)["violations"] == []


def test_body_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文は、項目が Markdown の `body` を持つときに mdmark で描き、HTML の本文では枠で描く（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2", body="../docs/A-2.html"), bodies={"A-1.mark.md": "## 見出し\n\n段落\n", "A-2.html": HTML_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).locator(".md").get_by_role("heading", name="見出し")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=docs&id=A-2")
    # 検証
    expect(_panel(page).locator("iframe.html-frame")).to_be_visible()
    expect(_panel(page).locator(".md")).to_have_count(0)


@pytest.mark.parametrize(("name", "title"), [pytest.param("図を拡大表示", "拡大表示", id="zoom"), pytest.param("原文をコピー", "コピー", id="copy")])
def test_diagram_tool_label(page: Page, write_sample_preview: WriteSamplePreview, name: str, title: str) -> None:
    """図の拡大表示・コピーのボタンは、マーカーにツールチップの「拡大表示」「コピー」を持つ（正常系）。"""
    # 準備・実行
    open_spa(page, write_sample_preview(), "?tab=decisions&id=D-3")
    _panel(page).locator(".mermaid svg").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 検証
    expect(_panel(page).get_by_role("button", name=name)).to_have_attribute("data-tooltip", title)


def test_diagram_raw_label(page: Page, write_sample_preview: WriteSamplePreview) -> None:
    """図の Raw のボタンの文言は「Raw」（正常系）。"""
    # 準備・実行
    open_spa(page, write_sample_preview(), "?tab=decisions&id=D-3")
    _panel(page).locator(".mermaid svg").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 検証
    expect(_panel(page).locator("figure.diagram").get_by_role("button", name="Raw")).to_have_text("Raw")


def test_related_visible(page: Page, write_sample_preview: WriteSamplePreview) -> None:
    """関係する項目は、その種類の項目が 1 件以上あるときだけセクションを出す（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url, "?tab=decisions&id=D-2")
    _header_tab(_panel(page), "関連").click()
    expect(_panel(page).get_by_role("heading", name="前提", exact=True)).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "関連").click()
    # 検証
    expect(_panel(page).get_by_role("heading", name="前提", exact=True)).to_have_count(0)
    expect(_panel(page).get_by_role("heading", name="後続の項目", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        pytest.param("   ", "D-1", id="blank"),
        pytest.param("保存先", "保存先", id="titled"),
    ],
)
def test_title_when_empty(page: Page, write_preview: WritePreview, make_item: MakeItem, title: str, expected: str) -> None:
    """タイトルが空白のみの項目は、見出しに項目の ID を出す（正常系。空の文字列は記録のスキーマが受け付けない）。"""
    # 準備
    url = write_preview(make_item("D-1", title=title, status="未決定"))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).locator("h2[data-key='title']")).to_have_text(expected)


# 行の幅に収まらない関係する項目のタイトル
LONG_RELATED_TITLE = "話し合いの記録を端末の外へ持ち出すときの保存先と、持ち出した記録を別の端末で読み込み直すときの手順の決め方" * 3

# 要素の中身が横にはみ出しているか（省略されているか）
IS_CLIPPED_SCRIPT = "(element) => element.scrollWidth > element.clientWidth"


def test_related_overflow(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """行の幅に収まらない関係する項目のタイトルは 1 行で省略し、title に全文を持つ（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title=LONG_RELATED_TITLE, status="未決定"),
        make_item("D-3", title="関係する項目を持つ検討事項", status="未決定", related=[{"to": "D-1", "type": "depends_on"}]),
    )
    open_spa(page, url, "?tab=decisions&id=D-3")
    # 実行
    _header_tab(_panel(page), "関連").click()
    # 検証
    long_row = _panel(page).locator("li", has=page.locator("button[data-id='D-1']"))
    long_title = long_row.locator("span[title]")
    expect(long_title).to_have_attribute("title", LONG_RELATED_TITLE)
    assert cast("object", long_title.evaluate(IS_CLIPPED_SCRIPT)) is True
    box = long_row.bounding_box()
    button = long_row.locator("button[data-id='D-1']").bounding_box()
    assert box is not None
    assert button is not None
    assert box["height"] < button["height"] * 2


# 詳細のコメントのテストの本文（3 行目と 5 行目の段落）
COMMENT_BODY = "## 見出し\n\n一つ目の段落\n\n二つ目の段落\n"

# 本文の中の文字が一致する段落を選び、選び終えたことを通知する
SELECT_PARAGRAPH_JS = """(text) => {
  const block = [...document.querySelectorAll('.md p')].find((element) => element.textContent === text);
  const range = document.createRange();
  range.selectNodeContents(block);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  block.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
}"""

# 5 行を超えるコメントの本文
LONG_COMMENT = "\n\n".join(f"{index} 行目のコメント" for index in range(1, 9))


@pytest.fixture
def comment_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> tuple[str, Path]:
    """D-1 へのレビュー中のコメント C-1（5 行目の箇所つき）・C-2・C-3（長い本文）を持つワークスペースの配信の URL とフォルダを返却する。"""
    return write_review_preview(
        make_item("D-1", title="記録の形", status="未決定", body="../docs/D-1.mark.md"),
        make_item("D-2", title="画面の幅", status="保留"),
        comments=(
            make_comment("C-1", target="D-1", loc={"kind": "body", "quote": "二つ目の段落", "prefix": "", "suffix": ""}, body="ここを直す"),
            make_comment("C-2", target="D-1", body="D-2 と合わせたい"),
            make_comment("C-3", target="D-1", body=LONG_COMMENT),
        ),
        bodies={"D-1.mark.md": COMMENT_BODY},
    )


def _comments(page: Page) -> Locator:
    """詳細パネルのレビュー中のコメントの行を上から返却する。"""
    return _panel(page).locator("li[data-comment]")


def test_comment_input(page: Page, comment_preview: tuple[str, Path]) -> None:
    """コメントの入力で溜めると入力欄を空にし、レビュー中のコメントとコメントのボタンの件数を描き直す（正常系）。"""
    # 準備
    url, root = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    field = _panel(page).get_by_role("textbox", name="D-1 へのコメント")
    # 実行
    field.fill("全体を見直したい")
    field.press("Control+Enter")
    # 検証
    expect(field).to_have_value("")
    _header_tab(_panel(page), "コメント").click()
    expect(_comments(page)).to_have_count(4)
    expect(page.get_by_role("button", name=re.compile("レビュー中 4 件"))).to_be_visible()
    items = as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"])
    assert as_dict(items[-1])["body"] == "全体を見直したい"
    assert as_dict(items[-1])["target"] == "D-1"


def test_comment_input_when_toggle_open(page: Page, comment_preview: tuple[str, Path]) -> None:
    """開閉のボタンで閉じると端末に残し、項目を移っても開き直しても閉じた状態で出す。コメントのボタンを押すと開いて箇所を添えた入力欄へ移る（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 実行（閉じて別の項目へ移り、開き直す）
    _panel(page).get_by_role("button", name="コメントの入力を閉じる").click()
    open_spa(page, url, "?tab=decisions&id=D-2")
    # 検証
    expect(_panel(page).get_by_role("button", name="コメントの入力を開く")).to_have_attribute("aria-expanded", "false")
    expect(_panel(page).get_by_role("textbox", name="D-2 へのコメント")).to_have_count(0)
    assert cast("object", page.evaluate("JSON.parse(localStorage.getItem('mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')) ?? '{}').commentFormClosed")) is True
    # 実行（D-1 の本文を選んでコメントのボタンを押す）
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).locator(".md p").filter(has_text="二つ目の段落")).to_be_visible()
    press_comment_add(_panel(page), lambda: cast("object", page.evaluate(SELECT_PARAGRAPH_JS, "二つ目の段落")))
    # 検証
    expect(_panel(page).get_by_role("textbox", name="D-1 へのコメント")).to_be_focused()
    assert cast("object", page.evaluate("JSON.parse(localStorage.getItem('mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')) ?? '{}').commentFormClosed ?? null")) is None


def test_review_comments(page: Page, comment_preview: tuple[str, Path]) -> None:
    """その項目へのレビュー中のコメントを既定は新しい順に並べ、箇所と本文を出す（正常系）。"""
    # 準備・実行
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 検証
    expect(_panel(page).get_by_role("heading", name="レビュー中のコメント")).to_be_visible()
    assert cast("object", _comments(page).evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-3", "C-2", "C-1"]
    expect(_comments(page).last).to_contain_text("本文")
    expect(_comments(page).last).to_contain_text("ここを直す")


def test_review_comments_when_none(page: Page, comment_preview: tuple[str, Path]) -> None:
    """レビュー中のコメントが無い項目では、「レビュー中のコメントはありません。」を出す（正常系）。"""
    # 準備・実行
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-2")
    _header_tab(_panel(page), "コメント").click()
    # 検証
    expect(_panel(page)).to_contain_text("レビュー中のコメントはありません。")


def test_review_order(page: Page, comment_preview: tuple[str, Path]) -> None:
    """並びの切り替えで古い順にして個人の上書きに残し、押したボタンのフォーカスを保つ（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 実行
    _panel(page).get_by_role("button", name="コメントの並び: 新しい順").click()
    # 検証
    toggle = _panel(page).get_by_role("button", name="コメントの並び: 古い順")
    expect(toggle).to_be_focused()
    assert cast("object", _comments(page).evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-1", "C-2", "C-3"]
    assert cast("object", page.evaluate("JSON.parse(localStorage.getItem('mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')) ?? '{}').reviewOrder")) == "oldest"


def test_review_order_when_reloaded(page: Page, comment_preview: tuple[str, Path]) -> None:
    """古い順にした並びは端末に残り、画面を再読み込みしても古い順で並べる（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    _panel(page).get_by_role("button", name="コメントの並び: 新しい順").click()
    expect(_panel(page).get_by_role("button", name="コメントの並び: 古い順")).to_be_visible()
    # 実行
    page.reload()
    _header_tab(_panel(page), "コメント").click()
    # 検証
    expect(_panel(page).get_by_role("button", name="コメントの並び: 古い順")).to_have_text("古い順")
    assert cast("object", _comments(page).evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-1", "C-2", "C-3"]


def test_selection_comment(page: Page, comment_preview: tuple[str, Path]) -> None:
    """本文の文を選ぶと mdmark のコメントのボタンを出し、押すとコメントの入力に箇所を添えて入力欄へフォーカスを移す（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).locator(".md p").filter(has_text="二つ目の段落")).to_be_visible()
    # 実行（本文の段落を選び終える）
    press_comment_add(_panel(page), lambda: cast("object", page.evaluate(SELECT_PARAGRAPH_JS, "二つ目の段落")))
    # 検証
    expect(_panel(page).get_by_role("textbox", name="D-1 へのコメント")).to_be_focused()
    expect(_panel(page).locator("form[data-id='D-1']")).to_contain_text("本文")


# キーのパスの値の要素の中で、文字が一致する部分を選ぶ
SELECT_VALUE_JS = """([key, text]) => {
  const holder = document.querySelector(`[data-key="${key}"]`);
  const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node !== null && !node.textContent.includes(text)) node = walker.nextNode();
  const start = node.textContent.indexOf(text);
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, start + text.length);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}"""


def test_selection_comment_when_value(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """項目の値の文を選ぶと mdmark のコメントのボタンを出し、押すとキーの名前と選んだ文をコメントの入力に添える（正常系）。"""
    # 準備
    option = {"key": "C", "content": "表に寄せる", "cons": "表の密度が下がる"}
    url = write_preview(make_item("D-1", title="記録の形", status="未決定", options=[option]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).locator("[data-key='options[C].cons']")).to_contain_text("表の密度が下がる")
    # 実行
    press_comment_add(_panel(page), lambda: cast("object", page.evaluate(SELECT_VALUE_JS, ["options[C].cons", "密度が下がる"])))
    # 検証
    form = _panel(page).locator("form[data-id='D-1']")
    expect(_panel(page).get_by_role("textbox", name="D-1 へのコメント")).to_be_focused()
    expect(form).to_contain_text("案 C のデメリット")
    expect(form.locator("blockquote")).to_have_text("密度が下がる")


# 改行を含む段落を持つ検討事項の本文
MULTILINE_BODY = "ここで保存先の\n決め方を定める\n"


@pytest.mark.parametrize(
    ("selector", "start", "end", "query"),
    [
        pytest.param("mdmark-comments p", "保存先の", "保存先の", "保存先の", id="body"),
        pytest.param("mdmark-comments p", "保存先の", "決め方", "保存先の 決め方", id="body_multiline"),
        pytest.param("[data-key='options[C].cons']", "密度が下がる", "密度が下がる", "密度が下がる", id="value"),
    ],
)
def test_selection_search_action(
    page: Page, write_preview: WritePreview, make_item: MakeItem, selector: str, start: str, end: str, query: str
) -> None:
    """本文か項目の値の文字を選んで検索のボタンを押すと、選んだ文字列で全体の検索を開き、コメントの入力に箇所を添えない（正常系）。"""
    # 準備
    option = {"key": "C", "content": "表に寄せる", "cons": "表の密度が下がる"}
    item = make_item("D-1", title="記録の形", status="未決定", options=[option], body="../docs/D-1.mark.md")
    open_spa(page, write_preview(item, bodies={"D-1.mark.md": MULTILINE_BODY}), "?tab=decisions&id=D-1")
    expect(_panel(page).locator(selector).filter(has_text=start)).to_be_visible()
    # 実行
    press_selection_search(_panel(page), lambda: cast("object", page.evaluate(SELECT_BETWEEN_JS, [selector, start, end])))
    # 検証
    page.wait_for_function("(query) => new URL(location.href).searchParams.get('q') === query", arg=query)
    assert cast("object", page.evaluate("new URL(location.href).searchParams.get('search')")) == "1"
    expect(page.get_by_role("dialog").locator("input").first).to_have_value(query)
    expect(_panel(page).locator("form[data-id='D-1'] blockquote")).to_have_count(0)


def test_selection_search_label(page: Page, spa_preview: str) -> None:
    """検索のボタンはアイコンのみで、読み上げの名前とツールチップが「選んだ文字列で検索」である（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    expect(_panel(page).locator("mdmark-comments p").filter(has_text="本文の段落")).to_be_visible()
    button = _panel(page).locator("button.mdmark-selection-action").filter(visible=True)
    # 検証（文字を選ぶ前は出ない）
    expect(button).to_have_count(0)
    # 実行
    page.evaluate(SELECT_BETWEEN_JS, ["mdmark-comments p", "本文の段落", "本文の段落"])
    # 検証
    expect(button).to_have_accessible_name("選んだ文字列で検索")
    expect(button).to_have_attribute("title", "選んだ文字列で検索")
    expect(button).to_have_text("")
    expect(button.locator("svg")).to_have_count(1)


def test_selection_search_hidden_when_diff(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間は、本文の文字を選んでも mdmark の検索のボタンを出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    expect(panel.locator(".md p").filter(has_text="最初の段落です。").first).to_be_visible()
    # 実行
    page.evaluate(SELECT_BETWEEN_JS, [".md p", "最初の段落です。", "最初の段落です。"])
    # 検証（文字を選べていて、ボタンの要素も無い）
    assert "最初の段落です。" in as_str(cast("object", page.evaluate("getSelection().toString()")))
    expect(panel.locator("button.mdmark-selection-action")).to_have_count(0)


def test_location_highlight(page: Page, comment_preview: tuple[str, Path]) -> None:
    """レビュー中の書き込みの行から箇所を持つ書き込みの項目を開くと、その箇所にマーカーの色の背景を付けて示す（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=overview&panel=comments&review=1")
    # 実行
    page.get_by_role("dialog", name="コメント").locator("li[data-comment='C-1']").get_by_role("button", name="D-1 記録の形").click()
    # 検証
    expect(_panel(page).locator(".loc-hit")).to_have_text("二つ目の段落")


# HTML の本文の、開いた直後は画面の外にある 2 つの箇所
FIRST_SPOT = "一つ目の箇所の段落"
SECOND_SPOT = "二つ目の箇所の段落"

# 箇所の前に画像と 80 段落を持つ HTML の本文（画像はテストが返却する）
SPOTS_HTML_BODY = (
    '<p><img id="late" src="https://example.com/late.svg" alt="後から届く画像"></p>\n'
    + "<p>前の段落</p>\n" * 80
    + f"<p>{FIRST_SPOT}</p>\n"
    + "<p>間の段落</p>\n" * 80
    + f"<p>{SECOND_SPOT}</p>\n"
)

# 画像の応答の後に、枠の高さが合い終わるまで待つ時間（ms）
HTML_FIT_MS = 400

# 枠の中のマーカーが付いた要素のうち、本文のスクロール領域の見える範囲に入っているものの文字を返却する
VISIBLE_SPOTS_JS = """() => {
  const frame = document.querySelector('iframe.html-frame');
  const area = document.querySelector('[role=region][aria-label="詳細の本文"]').getBoundingClientRect();
  const offset = frame.getBoundingClientRect().top + frame.clientTop;
  return [...frame.contentDocument.querySelectorAll('[data-loc-hit]')]
    .filter((hit) => { const box = hit.getBoundingClientRect(); return offset + box.top >= area.top - 1 && offset + box.bottom <= area.bottom + 1; })
    .map((hit) => hit.textContent);
}"""

# 本文のスクロール領域のスクロール位置を返却する
BODY_SCROLL_TOP_JS = "() => document.querySelector('[role=region][aria-label=\"詳細の本文\"]').scrollTop"


@pytest.fixture
def html_spots_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> str:
    """HTML の本文の 2 つの箇所へのレビュー中のコメント C-1・C-2 を持つワークスペースの配信の URL を返却する。"""
    url, _ = write_review_preview(
        make_item("A-1", title="画面のモック", body="../docs/A-1.html"),
        comments=(
            make_comment("C-1", target="A-1", loc={"kind": "body", "quote": FIRST_SPOT, "prefix": "", "suffix": ""}),
            make_comment("C-2", target="A-1", loc={"kind": "body", "quote": SECOND_SPOT, "prefix": "", "suffix": ""}),
        ),
        bodies={"A-1.html": SPOTS_HTML_BODY},
    )
    return url


def _press_review_row(page: Page, comment_id: str) -> None:
    """レビュー中の書き込みの行の項目を押し、詳細パネルでその箇所を開く。"""
    page.get_by_role("dialog", name="コメント").locator(f"li[data-comment='{comment_id}']").get_by_role("button", name="A-1 画面のモック").click()


def test_location_highlight_in_html_body(page: Page, html_spots_preview: str) -> None:
    """HTML の本文の箇所は、画像の応答を待たずに見える位置までスクロールしてマーカーを付け、画像の応答が届いて高さが変わってもスクロール位置を変えない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    held: list[Route] = []
    page.context.route("https://example.com/late.svg", lambda route: held.append(route))
    # mdmark を読み込み終えると本文の枠を作り直し、画像の要求も中断するため、読み込み終えてから開く
    with page.expect_event("requestfinished", lambda request: request.url.endswith("/dist/index.js")):
        open_spa(page, html_spots_preview, "?tab=overview&panel=comments&review=1")
    # 実行
    _press_review_row(page, "C-1")
    # 検証
    page.wait_for_function(f"() => ({VISIBLE_SPOTS_JS})().length === 1")
    assert cast("object", page.evaluate(VISIBLE_SPOTS_JS)) == [FIRST_SPOT]
    before = as_float(cast("object", page.evaluate(BODY_SCROLL_TOP_JS)))
    assert before > 0
    # 実行（画像の応答を返却する）
    held[0].fulfill(status=200, content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg" width="8" height="60"></svg>')
    image = _panel(page).frame_locator("iframe.html-frame").locator("#late")
    expect(image).to_have_js_property("naturalHeight", 60)
    page.wait_for_timeout(HTML_FIT_MS)
    # 検証
    assert cast("object", page.evaluate(BODY_SCROLL_TOP_JS)) == before


def test_location_highlight_switched_in_html_body(page: Page, html_spots_preview: str) -> None:
    """同じ HTML の本文の別の箇所を続けて開くと、前の箇所のマーカーを削除し、新しい箇所が見える位置までスクロールする（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    page.context.route("https://example.com/late.svg", lambda route: route.abort())
    open_spa(page, html_spots_preview, "?tab=overview&panel=comments&review=1")
    _press_review_row(page, "C-1")
    marked = _panel(page).frame_locator("iframe.html-frame").locator("[data-loc-hit]")
    expect(marked).to_have_text([FIRST_SPOT])
    # 実行
    _press_review_row(page, "C-2")
    # 検証
    expect(marked).to_have_text([SECOND_SPOT])
    page.wait_for_function(f"() => ({VISIBLE_SPOTS_JS})().length === 1")


def test_row_buttons_not_shrunk(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> None:
    """選んだ文が長くても、レビュー中のコメントの行の「修正」「削除」は 32px の正方形のままである（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    long_quote = "W" * 160
    comment = make_comment("C-1", loc={"kind": "body", "quote": long_quote, "prefix": "", "suffix": ""})
    url, _ = write_review_preview(make_item("D-1", body="../docs/D-1.mark.md"), comments=(comment,), bodies={"D-1.mark.md": f"{long_quote}\n"})
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    buttons = _comments(page).get_by_role("button", name=re.compile("^D-1 へのコメントを(修正|削除)$"))
    expect(buttons).to_have_count(2)
    # 検証
    boxes = cast("object", buttons.evaluate_all("(buttons) => buttons.map((b) => { const r = b.getBoundingClientRect(); return [r.width, r.height]; })"))
    assert boxes == [[32, 32], [32, 32]]


def test_row_edit(page: Page, comment_preview: tuple[str, Path]) -> None:
    """行の修正で本文を入力欄に切り替え、Ctrl+Enter で書き換えて本文に戻し、「行の修正」へフォーカスを戻す（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 実行
    _comments(page).filter(has_text="D-2 と合わせたい").get_by_role("button", name="D-1 へのコメントを修正").click()
    field = _panel(page).get_by_role("textbox", name="D-1 へのコメントの本文")
    # 検証
    expect(field).to_be_focused()
    expect(field).to_have_attribute("aria-keyshortcuts", "Control+Enter")
    # 実行
    field.fill("D-2 と揃えたい")
    field.press("Control+Enter")
    # 検証
    row = _panel(page).locator("li[data-comment='C-2']")
    expect(row).to_contain_text("D-2 と揃えたい")
    expect(row.get_by_role("button", name="D-1 へのコメントを修正")).to_be_focused()


def test_row_edit_when_empty(page: Page, comment_preview: tuple[str, Path]) -> None:
    """空白だけの本文は送信せず、入れてから修正するよう `role="alert"` で出す（異常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    _panel(page).locator("li[data-comment='C-2']").get_by_role("button", name="D-1 へのコメントを修正").click()
    # 実行
    _panel(page).get_by_role("textbox", name="D-1 へのコメントの本文").fill("  ")
    _panel(page).locator("li[data-comment='C-2']").get_by_role("button", name="修正", exact=True).click()
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_text("コメントを入れてから修正してください。")



def test_normal_when_pressed_again_while_adding(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """D-1 の詳細パネルで溜めるのを待つ間にもう一度押しても溜めるのは 1 件で、待つ間は押せず、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1", status="未決定"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("textbox", name="D-1 へのコメント").fill("案 A にする")
    held = hold_requests(page, "**/api/comments", "POST")
    button = _panel(page).get_by_role("button", name="レビューに追加")
    width = settled_width(button)
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, width)
    held.release()
    expect(_panel(page).get_by_role("textbox", name="D-1 へのコメント")).to_have_value("")
    items = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"])
    assert [(item["target"], item["body"]) for item in items] == [("D-1", "案 A にする")]

def test_row_remove_and_undo(page: Page, comment_preview: tuple[str, Path]) -> None:
    """行の削除で行を「コメントを削除しました。」と「元に戻す」に置き換えてフォーカスを移し、「元に戻す」で戻す（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 実行
    _panel(page).locator("li[data-comment='C-2']").get_by_role("button", name="D-1 へのコメントを削除").click()
    # 検証
    undo = _panel(page).get_by_role("button", name="元に戻す")
    expect(undo).to_be_focused()
    expect(_panel(page).get_by_role("status").filter(has_text="コメントを削除しました。")).to_be_visible()
    # 実行
    undo.click()
    # 検証
    row = _panel(page).locator("li[data-comment='C-2']")
    expect(row).to_be_visible()
    expect(row.get_by_role("button", name="D-1 へのコメントを修正")).to_be_focused()


def test_row_body(page: Page, comment_preview: tuple[str, Path]) -> None:
    """行の本文を Markdown で描き、記録にある項目の ID はその項目を開くボタンにする（正常系）。"""
    # 準備・実行
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 検証
    expect(_panel(page).locator("li[data-comment='C-2'] button.idlink")).to_have_text("D-2")


def test_row_more(page: Page, comment_preview: tuple[str, Path]) -> None:
    """5 行を超える行の本文は畳んで「続きを表示」を出し、押すと開く（正常系）。"""
    # 準備
    url, _ = comment_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    # 実行
    _panel(page).get_by_role("button", name="D-1 へのコメントの続きを表示").click()
    # 検証
    expect(_panel(page).get_by_role("button", name="D-1 へのコメントの本文を折りたたむ")).to_have_text("折りたたむ")


def test_diff_point_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、開いた項目が変わったときは選んだ時点の名前を出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page)).not_to_contain_text("決める")
    # 実行
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel).to_contain_text("決める")


def test_new_badge_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、開いた項目がその時点で追加されたときだけタイトルの横に新規の札を出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    expect(_diff(page, url, "V-2").get_by_role("heading", level=2)).not_to_contain_text("新規")
    # 実行
    panel = _diff(page, url, "V-1")
    # 検証
    expect(panel.get_by_role("heading", level=2)).to_contain_text("新規")


def test_key_diff_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、選んだ時点で変わったキーは前の値と今の値を並べる（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel.locator("[data-key=answer] del.df-was")).to_contain_text("旧い答え")
    expect(panel.locator("[data-key=answer] ins.df-now")).to_contain_text("新しい答え")


def test_body_diff_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、Markdown の本文が変わったときは追加・削除したブロックを mdmark の差分のブロックで出す（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel.locator(".md .mdmark-diff-block").first).to_be_visible()


def test_id_link_when_diff_visible(page: Page, make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """差分の表示の間も、残した・追加したブロックの項目の ID はリンクにし、削除したブロックの中の ID はリンクにしない（正常系）。"""
    # 準備（D-1 の本文の 2 段落目を、まとまり V-2 で書き換える）
    root = make_workspace()
    workspace = str(root)
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={"title": "参照先", "status": "未決定", "options": [{"key": "A", "content": "案 A"}]})
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={"title": "本文の問い", "status": "未決定", "options": [{"key": "A", "content": "案 A"}], "body_markdown": "残す段落は D-1 を見る。\n\n消す段落も D-1 を見る。\n"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="最初の書き込み")
    call_or_write(call_tool, "update", workspace=workspace, id="D-2", item={"body_markdown": "残す段落は D-1 を見る。\n\n## 足した見出し\n\n足した段落でも D-1 を見る。\n"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="本文を直す")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    # 実行
    panel = _diff(page, as_str(served.data["url"]), "V-2", item="D-2")
    body = panel.locator("[data-body-view] .md")
    body.locator(".mdmark-diff-block").first.wait_for()
    # 検証
    removed = body.locator('.mdmark-diff-block[data-kind="del"]')
    expect(removed).to_contain_text("消す段落も D-1 を見る。")
    expect(removed.locator("a.idref")).to_have_count(0)
    texts = cast("object", body.locator("a.idref").evaluate_all("links => links.map((a) => a.closest('p')?.textContent)"))
    assert texts == ["残す段落は D-1 を見る。", "足した段落でも D-1 を見る。"]


def test_diagram_diff_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、図の記法が変わったときは図に差分の色を付ける（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel.locator("figure.diagram.df-colored")).to_have_count(1, timeout=DIAGRAM_TIMEOUT_MS)


def test_diagram_raw_diff_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間、図の Raw を押すと記法の行ごとに追加した行と削除した行をマーカーつきで出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    figure = panel.locator("figure.diagram.df-colored")
    figure.wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 実行
    figure.get_by_role("button", name="Raw").click()
    # 検証
    expect(figure.locator(".dg-raw.df-raw ins, .dg-raw.df-raw .df-add").first).to_be_visible()


def test_trimmed_note_label(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """選んだ時点の変更履歴が保持する回数を超えて消えているときは、前後を組み立てられない旨を出す（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview(history_limit=1)
    panel = _diff(page, url, "V-2", item="D-2")
    # 検証
    expect(panel.get_by_role("note")).to_have_text("このまとまりの前後を組み立てられません。保持する回数を超えた古い変更履歴は消えています。今の内容を出しています。")


def test_trimmed_note_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """変更履歴が残っているときは、前後を組み立てられない旨を出さない（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2", item="D-2")
    # 検証
    expect(panel.get_by_text("このまとまりの前後を組み立てられません。")).to_have_count(0)


def test_body_unavailable_label(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """変更履歴の本文の差分が今の本文に該当しないと、本文の差分を出せない旨を出す（正常系）。"""
    # 準備（D-1 の変更履歴の本文の差分を今の本文に該当しなくする）
    url, root = write_history_preview()
    mismatch_body_diff(root, "D-1")
    # 実行
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel.get_by_text("本文の差分を出せません。書き換えの後に、本文のファイルが直接書き換えられています。今の本文を出しています。")).to_be_visible()


def test_body_unavailable_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """本文のファイルが記録のとおりなら、本文の差分を出せない旨を出さない（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    panel.locator(".md .mdmark-diff-block").first.wait_for()
    # 検証
    expect(panel.get_by_text("本文の差分を出せません。")).to_have_count(0)


# 本文の行の差分を計算しきれない旨の文言
TOO_LARGE_NOTE = "本文の差分を出せません。書き換えが大きく、差分を計算しきれませんでした。今の本文を出しています。"


def _large_rewrite(write_history_preview: WriteReviewPreview, call_tool: CallTool) -> tuple[str, Path]:
    """D-1 の大きな本文をまとめた後に、全ての行が違う大きな本文へまとめずに書き換えたワークスペースを返却する。"""
    url, root = write_history_preview()
    before = "".join(f"前の行 {index}\n" for index in range(LARGE_LINE_COUNT))
    after = "".join(f"後の行 {index}\n" for index in range(LARGE_LINE_COUNT))
    assert write_tool(call_tool, "update", workspace=str(root), id="D-1", item={"body_markdown": before, "answer": "大きい前"}).is_error is False
    assert call_tool("commit", workspace=str(root), summary="大きな本文にする").is_error is False
    assert write_tool(call_tool, "update", workspace=str(root), id="D-1", item={"body_markdown": after, "answer": "大きい後"}).is_error is False
    return url, root


def test_body_too_large_label(page: Page, write_history_preview: WriteReviewPreview, call_tool: CallTool) -> None:
    """本文の行の差分を打ち切ったときは、計算しきれない旨を出し、見せ方の切り替えを出さない（正常系）。"""
    # 準備
    url, _ = _large_rewrite(write_history_preview, call_tool)
    # 実行
    panel = _diff(page, url, "pending")
    # 検証
    expect(panel.get_by_text(TOO_LARGE_NOTE)).to_be_visible(timeout=DIAGRAM_TIMEOUT_MS)
    expect(panel.get_by_role("group", name="本文の差分の見せ方")).to_have_count(0)


def test_body_too_large_when_diff_library_late(page: Page, write_history_preview: WriteReviewPreview, call_tool: CallTool) -> None:
    """差分のライブラリを読み込む間は大きな書き換えの本文を描かずに操作に応え、読み込みを終えると見せ方の切り替えを消し、計算しきれない旨と今の本文を出す（正常系）。"""
    # 準備
    url, _ = _large_rewrite(write_history_preview, call_tool)
    held = hold_library(page, DIFF_URL)
    # 実行
    panel = _diff(page, url, "pending")
    held.wait_requested()
    wait_mdmark_drawn(page)
    _header_tab(panel, "関連").click()
    # 検証（読み込みの途中）
    expect(_header_tab(panel, "関連")).to_have_attribute("aria-pressed", "true")
    _header_tab(panel, "本文").click()
    expect(panel.locator("[data-body-view]")).to_have_count(1)
    expect(panel.locator("[data-body-view] .md")).to_have_count(0)
    switch = panel.get_by_role("group", name="本文の差分の見せ方")
    expect(switch).to_be_visible()
    expect(panel.get_by_role("status").filter(has_text=LOADING_TEXT)).to_be_visible()
    # 実行
    held.release()
    # 検証
    expect(panel.get_by_text(TOO_LARGE_NOTE)).to_be_visible(timeout=DIAGRAM_TIMEOUT_MS)
    expect(switch).to_have_count(0)
    expect(panel.locator("[data-library-loading]")).to_have_count(0)
    expect(panel.locator("[data-body-view] .md")).to_contain_text("後の行 0")
    expect(panel.locator(".mdmark-diff-block")).to_have_count(0)


def test_body_too_large_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """本文の差分を計算しきれたときは、計算しきれない旨を出さない（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    panel.locator(".md .mdmark-diff-block").first.wait_for()
    # 検証
    expect(panel.get_by_text("差分を計算しきれませんでした。")).to_have_count(0)


def test_library_note_label(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """jsdiff を読み込めないときは、差分のライブラリを読み込めない旨の 2 つの文を、別の行に出す（異常系）。"""
    # 準備
    url, _ = write_history_preview()
    page.route(JSDIFF_URL_PATTERN, lambda route: route.abort())
    # 実行
    panel = _diff(page, url, "V-2")
    # 検証
    note = panel.get_by_role("alert").filter(has_text="jsdiff")
    reason = note.get_by_text("本文と図の差分を表示できません。読み込めなかったライブラリ: jsdiff", exact=True)
    guide = note.get_by_text("通信を確認して、ページを再読み込みしてください。", exact=True)
    expect(reason).to_be_visible()
    expect(guide).to_be_visible()
    reason_box, guide_box = reason.bounding_box(), guide.bounding_box()
    assert reason_box is not None
    assert guide_box is not None
    assert guide_box["y"] >= reason_box["y"] + reason_box["height"]
    assert guide_box["x"] == reason_box["x"]


def test_library_note_visible_when_loading(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """jsdiff を読み込む間は、差分のライブラリを読み込めない旨を出さない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    held = hold_library(page, DIFF_URL)
    # 実行
    panel = _diff(page, url, "V-2")
    held.wait_requested()
    wait_mdmark_drawn(page)
    # 検証
    expect(panel.get_by_text("読み込めなかったライブラリ: jsdiff")).to_have_count(0)


def test_library_note_visible_when_timed_out(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """jsdiff が待ちの上限を超えると、読み込めない旨と色分けの無い今の本文を出して切り替えを消し、後から届いても変えない（異常系）。"""
    # 準備
    url, _ = write_history_preview()
    held = hold_library(page, DIFF_URL)
    page.clock.install()
    panel = _diff(page, url, "V-2")
    held.wait_requested()
    wait_mdmark_drawn(page)
    switch = panel.get_by_role("group", name="本文の差分の見せ方")
    body = panel.locator("[data-body-view] .md")
    note = panel.get_by_text("読み込めなかったライブラリ: jsdiff")
    expect(switch).to_be_visible()
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証
    expect(note).to_be_visible()
    expect(body).to_contain_text("最初の段落です。")
    expect(body).not_to_contain_text("次の段落を消します。")
    expect(panel.locator(".mdmark-diff-block")).to_have_count(0)
    expect(switch).to_have_count(0)
    # 実行（上限を超えた後に届く）
    held.release()
    wait_script_drawn(page, "Diff")
    # 検証
    expect(note).to_be_visible()
    expect(panel.locator(".mdmark-diff-block")).to_have_count(0)
    expect(switch).to_have_count(0)


def test_body_loading_visible_when_diff_library_late(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """jsdiff を読み込む間は、本文の差分の見せ方の切り替えの下に、読み込み中の表示を出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    held = hold_library(page, DIFF_URL)
    # 実行
    panel = _diff(page, url, "V-2")
    held.wait_requested()
    # 検証
    loading = panel.get_by_role("status").filter(has_text=LOADING_TEXT)
    switch = panel.get_by_role("group", name="本文の差分の見せ方")
    expect(loading).to_be_visible()
    expect(switch).to_be_visible()
    loading_box, switch_box = loading.bounding_box(), switch.bounding_box()
    assert loading_box is not None
    assert switch_box is not None
    assert loading_box["y"] >= switch_box["y"] + switch_box["height"]


def test_body_loading_visible_when_one_library_arrives(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """mdmark を待ち始めた後に jsdiff も待ち、mdmark のみが届いても、読み込み中の表示を残し、文言を前の段階へ戻さない（正常系）。"""
    # 準備（ボードで mdmark を待ち始め、9 秒後に差分の表示で D-1 を開いて jsdiff を待ち始める）
    url, _ = write_history_preview()
    mdmark = hold_library(page, MDMARK_URL)
    jsdiff = hold_library(page, DIFF_URL)
    watch = watch_loading(page)
    page.clock.install()
    open_spa(page, url, "?tab=decisions&diff=V-2")
    mdmark.wait_requested()
    page.clock.fast_forward(9000)
    page.get_by_role("button", name="表", exact=True).click()
    # D-1 は既定の状態の絞り込みに入らないため、絞り込みを解除してから開く
    page.get_by_role("button", name="すべて解除").click()
    page.locator("main button[data-id='D-1']").click()
    jsdiff.wait_requested()
    slow = _panel(page).get_by_role("status").filter(has_text=SLOW_TEXT)
    expect(slow).to_be_visible()
    watch.clear()
    # 実行
    mdmark.release()
    wait_mdmark_drawn(page)
    # 検証
    expect(slow).to_be_visible()
    assert watch.texts() == []


def test_library_note_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """jsdiff を読み込めたときは、差分のライブラリを読み込めない旨を出さない（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    panel = _diff(page, url, "V-2")
    panel.locator(".md .mdmark-diff-block").first.wait_for()
    # 検証
    expect(panel.get_by_text("読み込めなかったライブラリ: jsdiff")).to_have_count(0)


def test_scroll_region_visible(page: Page, spa_preview: str) -> None:
    """本文のスクロール領域を常に出し、読み上げの名前は「詳細の本文」で、キーボードでスクロールできる（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    region = _panel(page).get_by_role("region", name="詳細の本文")
    # 検証
    expect(region).to_be_visible()
    expect(region).to_have_attribute("tabindex", "0")


def test_heading_link_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """見出しのリンクは「#」のマーカーで、読み上げの名前は「見出し「{見出し}」へのリンク」（正常系）。"""
    # 準備・実行
    panel = _linked(page, write_preview, make_item)
    link = panel.get_by_role("link", name="見出し「保存先」へのリンク")
    # 検証
    expect(link.locator("svg")).to_have_count(1)


def test_heading_link_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """見出しの無い本文には、見出しのリンクを配置しない（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": "見出しの無い段落\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    _panel(page).locator(".md p").wait_for()
    # 検証
    expect(_panel(page).get_by_role("link", name=re.compile("^見出し「"))).to_have_count(0)


def test_term_mark_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文の文中に用語のタイトルが出てくるときだけマーカーを付け、コードブロックの中には付けない（正常系）。"""
    # 準備・実行
    panel = _linked(page, write_preview, make_item)
    # 検証
    assert cast("object", panel.locator(".md a.term").evaluate_all("marks => marks.map((m) => m.textContent)")) == ["保存先", "AI"]
    expect(panel.locator(".md pre a.term")).to_have_count(0)


def test_term_tip_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文のマーカーに乗せている間だけツールチップを出す（正常系）。"""
    # 準備
    panel = _linked(page, write_preview, make_item)
    tip = page.locator("[popover]:popover-open")
    expect(tip).to_have_count(0)
    # 実行
    panel.locator(".md a.term").first.hover()
    # 検証
    expect(tip).to_contain_text("記録を置く場所")


def test_term_tip_keyboard_scroll_when_long(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """用語 1 件のツールチップの中身が高さに収まらない場合は、マーカーから Tab で移ってキーボードで末尾までスクロールでき、Shift+Tab でマーカー、Tab で本文の次の要素へ移る（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1"),
        make_item("D-3"),
        make_item("G-1", title="保存先", meaning="記録を置く場所。" * 200),
        bodies={"A-1.mark.md": "保存先と D-3\n"},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    mark = _panel(page).locator(".md a.term")
    mark.focus()
    tip = page.locator("#term-tip:popover-open")
    expect(tip).to_have_role("region")
    expect(tip).to_have_accessible_name("保存先")
    expect(mark).to_have_attribute("aria-details", "term-tip")
    # 実行（ツールチップへ移る）
    page.keyboard.press("Tab")
    # 検証
    assert_focus_outline_inside(tip)
    assert_scrolls_to_end(page, tip)
    assert axe_rule_results(page, "#term-tip", SCROLLABLE_REGION_RULE)["violations"] == []
    # 実行（マーカーへ戻る）
    page.keyboard.press("Shift+Tab")
    # 検証
    expect(mark).to_be_focused()
    # 実行（ツールチップを通って次の要素へ移る）
    page.keyboard.press("Tab")
    expect(tip).to_be_focused()
    page.keyboard.press("Tab")
    # 検証
    expect(_panel(page).locator(".md a.idref")).to_be_focused()


def _tip_marks(page: Page, write_preview: WritePreview, make_item: MakeItem) -> Locator:
    """用語 2 件に一致した「保存先」・中身が収まらない用語 1 件の「AI」・D-3 の ID のリンクを持つ資料 A-1 を開き、本文の領域にフォーカスを置いて詳細パネルを返却する。"""
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(
        make_item("A-1"),
        make_item("D-3", title="保存先の決め方"),
        make_item("G-1", title="保存先", meaning="記録を置く場所"),
        make_item("G-2", title="保存先", meaning="書き出しを置く場所"),
        make_item("G-3", title="AI", meaning="人工知能。" * 300),
        bodies={"A-1.mark.md": "保存先と AI と D-3\n"},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    expect(panel.locator(".md a.term")).to_have_count(2)
    panel.get_by_role("region", name="詳細の本文").focus()
    return panel


def _shown_tip(page: Page) -> Locator:
    """出している本文のマーカーのツールチップを返却する。"""
    return page.locator("#term-tip:popover-open")


# ツールチップを確認する本文の要素（用語 2 件に一致したマーカー・中身が収まらない用語 1 件のマーカー・項目の ID のリンク）
MULTI_MARK = ".md a.term >> nth=0"
LONG_MARK = ".md a.term >> nth=1"
ID_LINK = ".md a.idref"

# ツールチップの中の最初のリンクと、ツールチップ自身
TIP_LINK = "#term-tip a[href] >> nth=0"
TIP_SELF = "#term-tip"


@pytest.mark.parametrize(
    ("mark", "inner", "left", "text"),
    [
        pytest.param(MULTI_MARK, None, MULTI_MARK, "記録を置く場所", id="mark-left-mark"),
        pytest.param(MULTI_MARK, None, TIP_SELF, "記録を置く場所", id="mark-left-tip"),
        pytest.param(MULTI_MARK, TIP_LINK, MULTI_MARK, "記録を置く場所", id="tip_link-left-mark"),
        pytest.param(MULTI_MARK, TIP_LINK, TIP_SELF, "記録を置く場所", id="tip_link-left-tip"),
        pytest.param(LONG_MARK, TIP_SELF, LONG_MARK, "人工知能", id="long_tip-left-mark"),
        pytest.param(LONG_MARK, TIP_SELF, TIP_SELF, "人工知能", id="long_tip-left-tip"),
        pytest.param(ID_LINK, None, ID_LINK, "保存先の決め方", id="id_link-left-mark"),
        pytest.param(ID_LINK, None, TIP_SELF, "保存先の決め方", id="id_link-left-tip"),
    ],
)
def test_term_tip_kept_when_pointer_left(page: Page, write_preview: WritePreview, make_item: MakeItem, mark: str, inner: str | None, left: str, text: str) -> None:
    """Tab で移った要素にフォーカスがある間は、ポインターが離れて 150 ミリ秒を超えても、ツールチップとフォーカスが残る（正常系）。"""
    # 準備（Tab でマーカーへ移り、inner があればツールチップの中へ移る）
    panel = _tip_marks(page, write_preview, make_item)
    focused = panel.locator(mark)
    tab_to(page, focused)
    expect(_shown_tip(page)).to_contain_text(text)
    if inner is not None:
        page.keyboard.press("Tab")
        focused = page.locator(inner)
    expect(focused).to_be_focused()
    # 実行（ポインターを乗せて離す）
    page.locator(left).hover()
    page.mouse.move(0, 0)
    wait_tip_kept(page)
    # 検証
    expect(_shown_tip(page)).to_contain_text(text)
    expect(focused).to_be_focused()


def test_term_tip_kept_when_other_mark_hovered(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ツールチップの中のリンクにフォーカスがある間に、別のマーカーへポインターを乗せても、ツールチップが差し替わらず、フォーカスが残る（正常系）。"""
    # 準備
    panel = _tip_marks(page, write_preview, make_item)
    tab_to(page, panel.locator(MULTI_MARK))
    page.keyboard.press("Tab")
    link = page.locator(TIP_LINK)
    expect(link).to_be_focused()
    # 実行
    panel.locator(ID_LINK).hover()
    wait_tip_kept(page)
    # 検証
    expect(_shown_tip(page)).to_contain_text("記録を置く場所")
    expect(_shown_tip(page)).not_to_contain_text("D-3")
    expect(link).to_be_focused()


def test_term_tip_closed_when_hovered_after_escape(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """Esc で閉じた後、フォーカスの残るマーカーにポインターを乗せるとツールチップが出て、離すと閉じる（正常系）。"""
    # 準備
    panel = _tip_marks(page, write_preview, make_item)
    mark = panel.locator(MULTI_MARK)
    tab_to(page, mark)
    expect(_shown_tip(page)).to_have_count(1)
    page.keyboard.press("Escape")
    expect(_shown_tip(page)).to_have_count(0)
    expect(mark).to_be_focused()
    # 実行（乗せる）
    mark.hover()
    # 検証
    expect(_shown_tip(page)).to_contain_text("記録を置く場所")
    # 実行（離す）
    page.mouse.move(0, 0)
    # 検証
    expect(_shown_tip(page)).to_have_count(0)
    expect(mark).to_be_focused()


def test_term_tip_closed_when_focus_lost(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """中のリンクにフォーカスがある状態で、フォーカスを受けない余白を押すと、ツールチップが閉じる（正常系）。"""
    # 準備
    panel = _tip_marks(page, write_preview, make_item)
    tab_to(page, panel.locator(MULTI_MARK))
    page.keyboard.press("Tab")
    expect(page.locator(TIP_LINK)).to_be_focused()
    # 実行（一覧の下の余白を押す）
    main = page.locator("main").bounding_box()
    assert main is not None
    page.mouse.click(main["x"] + 20, main["y"] + main["height"] - 20)
    # 検証
    assert cast("object", page.evaluate("document.activeElement === document.body")) is True
    expect(_shown_tip(page)).to_have_count(0)
    expect(panel).to_be_visible()


def test_term_tip_closed_when_focused_by_press(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """中身が収まらない用語 1 件のツールチップをポインターで表示し、中を押してフォーカスを移した後、ポインターを離すと閉じる（正常系）。"""
    # 準備
    panel = _tip_marks(page, write_preview, make_item)
    panel.locator(LONG_MARK).hover()
    tip = _shown_tip(page)
    expect(tip).to_have_role("region")
    tip.click()
    expect(tip).to_be_focused()
    # 実行
    page.mouse.move(0, 0)
    # 検証
    expect(tip).to_have_count(0)


def test_id_tip_closed_when_row_pressed(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料の表の行のボタンをポインターで押した後、行のタイトルの中の ID に乗せて離すと、ID のツールチップが閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(make_item("D-1", title=TARGET_TITLE), make_item("A-1", title=LINKED_TITLE))
    open_spa(page, url, "?tab=docs&view=table")
    row = page.locator("tr[data-id='A-1'] button[data-id='A-1']")
    row.click()
    expect(_panel(page)).to_be_visible()
    expect(row).to_be_focused()
    # 実行（乗せる）
    page.locator("tr[data-id='A-1'] [data-record-id='D-1']").hover()
    # 検証
    assert_tip(page)
    # 実行（離す）
    page.mouse.move(0, 0)
    # 検証
    expect(page.locator(".term-tip")).to_have_count(0)


def test_id_link_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文に記録にある項目の ID が出てくるときだけリンクにし、記録に無い ID・開いている項目自身はリンクにしない（正常系）。"""
    # 準備・実行
    panel = _linked(page, write_preview, make_item)
    # 検証
    assert cast("object", panel.locator(".md a.idref").evaluate_all("links => links.map((a) => a.dataset.id)")) == ["D-3"]


def test_id_link_tooltip_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """項目の ID のリンクに乗せると、その項目のタイトルと ID、種類を持つツールチップを出し、出している間だけリンクの `aria-describedby` で指す。離すとツールチップの要素と参照を除く（正常系）。"""
    # 準備
    panel = _linked(page, write_preview, make_item)
    link = panel.locator(".md a.idref").first
    tip = page.locator("[popover]:popover-open")
    described_before = link.get_attribute("aria-describedby")
    # 実行（乗せる）
    link.hover()
    # 検証（出している間）
    expect(tip).to_have_attribute("role", "tooltip")
    expect(tip.locator(".tt-head")).to_contain_text("D-3")
    expect(tip.locator(".tt-meta")).to_contain_text("検討事項")
    expect(link).to_have_attribute("aria-describedby", "term-tip")
    assert link.get_attribute("title") is None
    # 実行（離す）
    page.mouse.move(0, 0)
    # 検証（閉じた後）
    expect(page.locator("#term-tip")).to_have_count(0)
    expect(link).not_to_have_attribute("aria-describedby", re.compile(".*"))
    assert described_before is None


def test_body_links_pass_aria_valid_attr_value(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文の用語・項目の ID のリンクは、ツールチップを出す前と閉じた後のどちらも axe の `aria-valid-attr-value` に該当しない（正常系）。"""
    # 準備
    panel = _linked(page, write_preview, make_item)
    link = panel.locator(".md a.idref").first
    # 実行・検証（出す前）
    assert axe_rule_results(page, ".md", ARIA_VALID_ATTR_VALUE_RULE)["violations"] == []
    # 実行・検証（出して閉じた後）
    link.hover()
    expect(page.locator("#term-tip")).to_have_count(1)
    page.mouse.move(0, 0)
    expect(page.locator("#term-tip")).to_have_count(0)
    assert axe_rule_results(page, ".md", ARIA_VALID_ATTR_VALUE_RULE)["violations"] == []


def _thread_linked(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost) -> Locator:
    """本文にスレッドの ID（TH-2）・書き込みの ID（TH-2-2）・スレッドに無い書き込みの ID（TH-2-9）・記録に無い ID（TH-99）を持つ D-1 を開いた詳細パネルを返却する。"""
    url, _ = write_review_preview(
        make_item("D-1", title="本文の題", status="未決定", body="../docs/D-1.mark.md"),
        bodies={"D-1.mark.md": "続きは TH-2 で、比較は TH-2-2 にあります。TH-2-9 と TH-99 は記録にありません。\n"},
        threads=(
            make_thread(
                "TH-2",
                make_post("TH-2-1", body="最初の書き込み", created="2026-10-12T02:00:00+00:00"),
                make_post("TH-2-2", author="ai", body="案の比較", created="2026-10-12T02:10:00+00:00"),
                summary="トップバーの見直し",
            ),
        ),
    )
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = _panel(page)
    panel.locator(".md a.idref[data-thread]").first.wait_for()
    return panel


def test_thread_id_link_visible(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost) -> None:
    """本文の記録にあるスレッドの ID と書き込みの ID だけをリンクにし、スレッドに無い書き込みの ID と記録に無い ID は文字のまま（正常系）。"""
    # 準備・実行
    panel = _thread_linked(page, write_review_preview, make_item, make_thread, make_post)
    # 検証
    links = cast("object", panel.locator(".md a.idref[data-thread]").evaluate_all("links => links.map((a) => [a.textContent, a.dataset.thread, a.dataset.post ?? null])"))
    assert links == [["TH-2", "TH-2", None], ["TH-2-2", "TH-2", "TH-2-2"]]
    expect(panel.locator("[data-body-view] .md")).to_contain_text("TH-2-9 と TH-99 は記録にありません")


def test_thread_id_link_tooltip_action(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost) -> None:
    """スレッドの ID のリンクに乗せると、スレッドのタイトルと ID、「スレッド」と状態を持つツールチップを出す（正常系）。"""
    # 準備
    panel = _thread_linked(page, write_review_preview, make_item, make_thread, make_post)
    tip = page.locator("[popover]:popover-open")
    # 実行
    panel.locator(".md a.idref[data-thread='TH-2']:not([data-post])").hover()
    # 検証
    expect(tip).to_have_attribute("role", "tooltip")
    expect(tip.locator(".tt-head")).to_have_text("トップバーの見直しTH-2")
    expect(tip.locator(".tt-meta")).to_have_text("スレッド・オープン")


def test_thread_id_link_action(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost) -> None:
    """書き込みの ID のリンクを押すと、そのスレッドの画面を開いて書き込みまでスクロールし、フォーカスを移す（正常系）。"""
    # 準備
    panel = _thread_linked(page, write_review_preview, make_item, make_thread, make_post)
    # 実行
    panel.locator(".md a.idref[data-post='TH-2-2']").click()
    # 検証
    comments = page.get_by_role("dialog", name="コメント")
    expect(comments.get_by_text("トップバーの見直し").first).to_be_visible()
    expect(comments.locator("[data-post-id='TH-2-2']")).to_be_focused()
    assert "thread=TH-2" in page.url


def test_option_cards_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """案のカードは左上に記号の丸いアイコン（読み上げは「案 {記号}」）、採用した案に「採用」、`adopted` が偽の案に「不採用」のバッジを出す（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", status="決定済み", answer="種類ごとに分ける", reason="探しやすい", options=[{"key": "A", "content": "案 A", "adopted": True}, {"key": "B", "content": "案 B", "adopted": False}, {"key": "C", "content": "案 C"}]))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    cards = _panel(page).locator("[data-key$='.content']")
    expect(cards).to_have_count(3)
    icons = cast("object", _panel(page).locator("span:has(> .mantine-VisuallyHidden-root):has(+ [data-key$='.content'])").evaluate_all("icons => icons.map((icon) => icon.textContent)"))
    assert icons == ["案 A", "案 B", "案 C"]
    badges = cast("object", _panel(page).locator("[data-key$='.content'] ~ span").evaluate_all("badges => badges.map((badge) => badge.textContent)"))
    assert badges == ["採用", "不採用"]


@pytest.mark.parametrize(
    ("status", "adopted", "adopted_count"),
    [
        # `未決定` は採用した案を持てない
        ("未決定", False, 0),
        ("要見直し", True, 1),
        ("保留", True, 1),
        ("未整理", True, 1),
        ("対象外", True, 1),
        ("取り下げ", True, 1),
    ],
)
def test_rejected_badge_hidden_when_not_decided(page: Page, write_preview: WritePreview, make_item: MakeItem, status: str, *, adopted: bool, adopted_count: int) -> None:
    """`決定済み` でない検討事項では、`adopted` が偽の案に「不採用」のバッジを出さず、`adopted` が真の案があれば「採用」のバッジを出す（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", status=status, options=[{"key": "A", "content": "案 A", "adopted": adopted}, {"key": "B", "content": "案 B", "adopted": False}]))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    panel = _panel(page)
    expect(panel.locator("[data-key='options[B].content']")).to_be_visible()
    expect(panel.get_by_text("採用", exact=True)).to_have_count(adopted_count)
    expect(panel.get_by_text("不採用", exact=True)).to_have_count(0)


def test_rejected_badge_visible_when_diff(page: Page, make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """差分の表示の間は、今の状態でなく、表示しているバージョンの状態で「不採用」のバッジを出すかを決める（正常系）。"""
    # 準備（未決定から V-1 で決定済みになり、今は要見直しの D-1）
    rejected = [{"key": "A", "content": "分ける", "adopted": False}, {"key": "B", "content": "まとめる", "adopted": False}]
    adopted = [{**rejected[0], "adopted": True}, rejected[1]]
    root = make_workspace(make_item("D-1", status="未決定", options=rejected))
    call_or_write(call_tool, "update", workspace=str(root), id="D-1", item={"status": "決定済み", "options": adopted})
    call_or_write(call_tool, "commit", workspace=str(root), summary="決める")
    call_or_write(call_tool, "update", workspace=str(root), id="D-1", item={"status": "要見直し"})
    url = as_str(call_or_write(call_tool, "preview_url", workspace=str(root))["url"])
    # 実行（今の状態で開く）
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).locator("[data-key='options[B].content']")).to_be_visible()
    expect(_panel(page).get_by_text("不採用", exact=True)).to_have_count(0)
    # 実行（決定済みにした V-1 の差分を開く）
    panel = _diff(page, url, "V-1")
    # 検証
    expect(panel.locator("ins.df-now").filter(has_text=re.compile("^今の値: 不採用$"))).to_have_count(1)
    expect(panel.locator("del.df-was").filter(has_text="不採用")).to_have_count(0)


def test_recommended_reason_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """未決定の検討事項では、推奨の案の `reason` をそのカードの一番下の「推奨理由」の欄に出し、一覧の下には出さない。推奨のバッジは 1 か所だけ（正常系）。"""
    # 準備
    reason = "差分を追いやすいため"
    url = write_preview(make_item("D-1", status="未決定", options=[{"key": "A", "content": "案 A", "pros": "速い"}, {"key": "B", "content": "案 B", "pros": "安全", "recommended": True, "reason": reason}]))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = _panel(page)
    # 検証
    labels = cast("object", panel.locator("dl:has(dd[data-key='options[B].reason']) dt").evaluate_all("terms => terms.map((term) => term.textContent)"))
    assert labels == ["メリット", "推奨理由"]
    expect(panel.locator("dd[data-key='options[B].reason']")).to_have_text(reason)
    expect(panel.get_by_text(reason, exact=True)).to_have_count(1)
    expect(panel.get_by_text("推奨", exact=True)).to_have_count(1)


def test_lead_visible(page: Page, write_sample_preview: WriteSamplePreview) -> None:
    """背景は `lead` を持つ検討事項にだけ出す（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url, "?tab=decisions&id=D-2")
    expect(_panel(page).locator("[data-key=lead]")).to_contain_text("キーをどう持つか")
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-4")
    # 検証
    expect(_panel(page).locator("[data-key=lead]")).to_have_count(0)


def test_recommended_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """推奨のマーカーの文言は「推奨」（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", status="未決定", options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B", "recommended": True}]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_text("推奨", exact=True)).to_have_count(1)


def test_recommended_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """採用した案があるときは、推奨のマーカーを出さない（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", status="決定済み", options=[{"key": "A", "content": "案 A", "adopted": True}, {"key": "B", "content": "案 B", "recommended": True}]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_text("推奨", exact=True)).to_have_count(0)


def test_adopted_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """採用した案と理由のセクションの見出しは「採用した案と理由」（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", status="決定済み", answer="種類ごとに分ける", reason="探しやすい", options=ADOPTED_OPTIONS))
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("heading", name="採用した案と理由")).to_be_visible()


def test_adopted_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """`answer`・`reason` のどちらも持たない検討事項には、採用した案と理由のセクションを配置しない（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", status="未決定"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("heading", name="採用した案と理由")).to_have_count(0)


def test_value_text_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """文字列の値は、項目がその値を持つときに mdmark で描き、段落の中の改行も改行として出す（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("D-1", status="決定済み", answer="**強調**の答え\n2 行目", options=ADOPTED_OPTIONS))
    open_spa(page, url, "?tab=decisions&id=D-1")
    answer = _panel(page).locator("[data-key=answer]")
    # 検証
    expect(answer.locator("strong")).to_have_text("強調")
    expect(answer.locator("br")).to_have_count(1)


def test_withdrawn_badge_visible(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """取り下げた項目は、差分の表示によらずタイトルの右に取り下げの札を配置する（正常系）。"""
    # 準備
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=docs&id=A-2")
    expect(_panel(page).get_by_role("heading", level=2)).to_contain_text("取り下げ")
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("heading", level=2)).not_to_contain_text("取り下げ")


def test_withdrawn_reason_label(page: Page, write_removed_preview: WriteReviewPreview) -> None:
    """取り下げた理由のセクションの見出しは「取り下げた理由」で、理由を出す（正常系）。"""
    # 準備・実行
    url, _ = write_removed_preview()
    open_spa(page, url, "?tab=docs&id=A-2")
    reason = _panel(page).locator("[data-key=reason]")
    # 検証
    expect(reason).to_contain_text("取り下げた理由")
    expect(reason).to_contain_text("別の資料に統合した")


def test_withdrawn_reason_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """検討事項とタスクの `reason` は、取り下げた理由のセクションに出さない（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("T-1", status="中止", reason="タスクの理由"))
    open_spa(page, url, "?tab=tasks&id=T-1")
    # 検証
    expect(_panel(page)).to_contain_text("タスクの理由")
    expect(_panel(page).get_by_text("取り下げた理由")).to_have_count(0)


def test_format_badge_hidden(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細の見出しには、資料でも本文の形式の札を配置しない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), make_item("A-2"), bodies={"A-1.html": HTML_BODY})
    for search in ("?tab=docs&id=A-1", "?tab=docs&id=A-2"):
        # 実行
        open_spa(page, url, search)
        # 検証
        expect(_panel(page).get_by_role("region", name="詳細の本文")).to_be_visible()
        expect(_panel(page).get_by_text("MD", exact=True)).to_have_count(0)
        expect(_panel(page).get_by_text("HTML", exact=True)).to_have_count(0)


def test_html_body_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料の `body` が `.html` で終わるときは、本文を枠で描く（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": HTML_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    frame = _panel(page).frame_locator("iframe.html-frame")
    # 検証
    expect(frame.locator("h1")).to_have_text("画面のモック")


def test_html_body_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """HTML の本文の中の外部のページへのリンクは、枠の中では移らず新規のタブで開く（正常系）。"""
    # 準備
    body = '<p><a id="out" href="https://example.com/">外のページ</a></p>\n'
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": body})
    open_spa(page, url, "?tab=docs&id=A-1")
    frame = _panel(page).frame_locator("iframe.html-frame")
    page.context.route("https://example.com/**", lambda route: route.fulfill(status=200, body="ok"))
    # リンクの押下を受けるのは枠を描き終えてからのため、描き終えるまで待つ
    _panel(page).locator("iframe.html-frame[data-rendered]").wait_for()
    # 実行
    with page.context.expect_page() as opened:
        frame.locator("#out").click()
    # 検証
    assert opened.value.url == "https://example.com/"
    expect(frame.locator("#out")).to_be_visible()


def test_html_body_selection_comment(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """HTML の本文の文をなぞって選ぶと、離した後にコメントの起点を出し、押すと選んだ箇所をコメントの入力に添えてフォーカスを移す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": '<p id="picked">なぞって選ぶ段落</p>\n'})
    open_spa(page, url, "?tab=docs&id=A-1")
    _panel(page).locator("iframe.html-frame[data-rendered]").wait_for()
    picked = _panel(page).frame_locator("iframe.html-frame").locator("#picked")
    pill = page.get_by_role("button", name="選んだ箇所にコメント")
    # 実行（3 回続けて押して段落を選ぶ）
    picked.click(click_count=3)
    # 検証
    expect(pill).to_be_visible()
    # 実行
    pill.click()
    # 検証
    expect(pill).to_have_count(0)
    expect(_panel(page).get_by_role("textbox", name="A-1 へのコメント")).to_be_focused()
    expect(_panel(page).locator("form blockquote")).to_contain_text("なぞって選ぶ段落")


@pytest.fixture
def html_diff_preview(make_workspace: MakeWorkspace, call_tool: CallTool) -> str:
    """HTML の本文の資料 A-1 を追加して V-1、題名のみを変えて V-2、本文を書き換えて V-3 にしたワークスペースの配信の URL を返却する。"""
    workspace = str(make_workspace())
    doc = {"title": "画面のモック", "doc_type": "モック", "status": "下書き", "body_html": '<p id="picked">書き換える前の段落</p>\n'}
    call_or_write(call_tool, "add", workspace=workspace, kind="docs", item=doc)
    call_or_write(call_tool, "commit", workspace=workspace, summary="足す")
    call_or_write(call_tool, "update", workspace=workspace, id="A-1", item={"title": "画面のモック（改）"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="題名を変える")
    call_or_write(call_tool, "update", workspace=workspace, id="A-1", item={"body_html": '<p id="picked">書き換えた後の段落</p>\n'})
    call_or_write(call_tool, "commit", workspace=workspace, summary="本文を変える")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    return as_str(served.data["url"])


@pytest.mark.parametrize(("diff", "text"), [pytest.param("V-2", "書き換える前の段落", id="body-changed-later"), pytest.param("V-3", "書き換えた後の段落", id="body-diff")])
def test_html_body_selection_when_diff(page: Page, html_diff_preview: str, diff: str, text: str) -> None:
    """差分の表示の間は、HTML の本文の文を選んでも、コメントの起点を出さない（正常系）。"""
    # 準備
    open_spa(page, html_diff_preview, f"?tab=docs&id=A-1&diff={diff}")
    element = _panel(page).locator("iframe.html-frame[data-rendered]").last
    picked = element.content_frame.locator("#picked")
    expect(picked).to_have_text(text)
    # 実行（3 回続けて押して段落を選ぶ）
    picked.click(click_count=3)
    page.wait_for_timeout(HTML_FIT_MS)
    # 検証（文を選べていて、起点が出ない）
    assert text in str(cast("object", element.evaluate("(frame) => frame.contentDocument.getSelection().toString()")))
    expect(page.get_by_role("button", name="選んだ箇所にコメント")).to_have_count(0)


def test_html_body_action_when_loading(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """HTML の本文の画像を読み込んでいる間に押した外部のページへのリンクも、枠の中では移らず新規のタブで開く（正常系）。"""
    # 準備（画像の要求には応答しない）
    body = '<p><img src="https://example.com/slow.png" alt="待つ画像" width="40" height="40"></p>\n<p><a id="out" href="https://example.com/">外のページ</a></p>\n'
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), make_item("A-2"), bodies={"A-1.html": body, "A-2.mark.md": "別の資料の段落\n"})
    held: list[Route] = []
    page.context.route("https://example.com/**", lambda route: route.fulfill(status=200, body="ok"))
    page.context.route("https://example.com/slow.png", lambda route: held.append(route))
    # 画面の読み込みの完了を画像が待たせず、読み込みの途中で本文が描き直されないよう、別の資料 A-2 を開いてから A-1 を開く
    open_doc_loaded(page, url, "A-2", "別の資料の段落")
    page.locator("[data-card='A-1'] button[data-id]").click()
    frame = _panel(page).frame_locator("iframe.html-frame")
    _panel(page).locator("iframe.html-frame[data-rendered]").wait_for()
    # 実行
    with page.context.expect_page() as opened:
        frame.locator("#out").click()
    # 検証
    assert opened.value.url == "https://example.com/"
    expect(frame.locator("#out")).to_be_visible()
    assert held
    expect(frame.locator("img")).to_have_js_property("complete", value=False)


def test_html_code_block_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """Markdown の本文の `html` のコードブロックは、コードではなく枠で描く（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": "前の段落\n\n```html\n<p>枠の中の段落</p>\n```\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).frame_locator(".md iframe.html-frame").locator("p")).to_have_text("枠の中の段落")


def test_html_code_block_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """`html` のコードブロックの枠の中の相対の URL のリンクは、押しても移らない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": '```html\n<p><a id="rel" href="other.html">相対</a></p>\n```\n'})
    open_spa(page, url, "?tab=docs&id=A-1")
    frame = _panel(page).frame_locator(".md iframe.html-frame")
    before = page.url
    # リンクの押下を受けるのは枠を描き終えてからのため、描き終えるまで待つ
    _panel(page).locator(".md iframe.html-frame[data-rendered]").wait_for()
    # 実行
    frame.locator("#rel").click()
    page.wait_for_timeout(300)
    # 検証
    assert page.url == before
    expect(frame.locator("#rel")).to_be_visible()


def test_html_body_diff_visible(page: Page, write_html_body_layout_preview: WriteReviewPreview) -> None:
    """差分の表示の間で HTML の本文が変わったときは、HTML の本文の差分を出す（正常系）。"""
    # 準備・実行
    url, _ = write_html_body_layout_preview()
    panel = _diff(page, url, "V-2", item="A-1", tab="docs")
    # 検証
    expect(panel.get_by_role("group", name="本文の差分の見せ方")).to_be_visible()


def test_html_body_diff_action(page: Page, write_html_body_layout_preview: WriteReviewPreview) -> None:
    """HTML の本文の差分の描いた結果の枠の中のリンク以外の文も、本文と同じ枠で描く（正常系）。"""
    # 準備・実行
    url, _ = write_html_body_layout_preview()
    panel = _diff(page, url, "V-2", item="A-1", tab="docs")
    # 検証
    expect(panel.frame_locator(".html-marked iframe").locator("[data-df]").first).to_be_attached()


def test_description_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """説明のセクションは `description` を持つ資料・調査にだけ出す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", description="資料の説明"), make_item("A-2"), bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "本文\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).locator("[data-key=description]")).to_contain_text("資料の説明")
    # 実行
    open_spa(page, url, "?tab=docs&id=A-2")
    # 検証
    expect(_panel(page).locator("[data-key=description]")).to_have_count(0)


def test_aliases_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """エイリアスのセクションは `aliases` を持つ資料・調査にだけ出す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", aliases=["特殊効果"]), make_item("A-2"), bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "本文\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).get_by_role("heading", name="エイリアス")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=docs&id=A-2")
    # 検証
    expect(_panel(page).get_by_role("heading", name="エイリアス")).to_have_count(0)


def test_id_visible(page: Page, spa_preview: str) -> None:
    """見出しには ID だけを常に出し、種類の名前は出さない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks&id=T-1")
    # 検証
    item_id = _panel(page).get_by_text("T-1", exact=True).first
    expect(item_id).to_be_visible()
    expect(item_id.locator("xpath=..")).not_to_contain_text("タスク")


def test_head_title_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """見出しのタイトルは本文の先頭のタイトルが隠れている間だけ出す（正常系）。"""
    # 準備
    long_body = "\n\n".join(f"{number} 番目の段落" for number in range(1, 121)) + "\n"
    url = write_preview(make_item("A-1", title="長い本文の資料"), bodies={"A-1.mark.md": long_body})
    open_spa(page, url, "?tab=docs&id=A-1")
    head = _panel(page).locator("span[title='長い本文の資料']")
    expect(head).to_have_css("opacity", "0")
    _panel(page).get_by_text("120 番目の段落").wait_for(state="attached")
    # 実行
    _panel(page).get_by_role("region", name="詳細の本文").evaluate("e => { e.scrollTop = e.scrollHeight; }")
    # 検証
    expect(head).to_have_css("opacity", "1")


def test_change_set_link_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文に `#diff=` のリンクがあるときは、まとまりのリンクとして出す（正常系）。"""
    # 準備・実行
    panel = _linked(page, write_preview, make_item)
    # 検証
    expect(panel.locator(".md a", has_text="V-1 へ")).to_have_attribute("href", "#diff=V-1")


def test_change_set_link_action(page: Page, make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """まとまりのリンクを押すと、開いている項目のままそのまとまりの差分の表示に切り替え、URL の `diff` を書き換える（正常系）。"""
    # 準備
    url = build_body_link_workspace(make_workspace, make_item, call_tool)
    open_spa(page, url, "?tab=decisions&view=table&id=D-2")
    link = _panel(page).locator(".md a", has_text="V-1 へ")
    # 実行
    link.click()
    # 検証
    expect(page).to_have_url(re.compile("diff=V-1"))
    expect(page).to_have_url(re.compile("id=D-2"))


def test_minimap_visible(page: Page, write_minimap_preview: WriteReviewPreview) -> None:
    """差分の表示の間で本文に変わった箇所があるときは、差分のミニマップを出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_minimap_preview()
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).get_by_role("toolbar", name="変わった箇所")).to_have_count(0)
    # 実行
    panel = _diff(page, url, "V-1", item="A-1", tab="docs")
    # 検証
    expect(panel.get_by_role("toolbar", name="変わった箇所")).to_be_visible()


def test_body_diff_view_switch_visible(page: Page, write_body_layout_preview: WriteReviewPreview) -> None:
    """差分の表示の間で Markdown の本文が変わったときは、本文の差分の見せ方の切り替えを「描いた結果」で出し、差分の表示でないときは出さない（正常系）。"""
    # 準備
    url, _ = write_body_layout_preview()
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).get_by_role("group", name="本文の差分の見せ方")).to_have_count(0)
    # 実行
    panel = _diff(page, url, "V-2", item="A-1", tab="docs")
    # 検証
    group = panel.get_by_role("group", name="本文の差分の見せ方")
    expect(group).to_be_visible()
    expect(group.get_by_role("button", name="描いた結果")).to_have_attribute("aria-pressed", "true")
    expect(panel.locator('.md .mdmark-diff-block[data-kind="del"]').first).to_be_attached()


def test_body_diff_source_action(page: Page, write_body_layout_preview: WriteReviewPreview) -> None:
    """「原文の差分」を押すと、mdmark の行の差分を開き、差分のミニマップを出さない（正常系）。"""
    # 準備
    url, _ = write_body_layout_preview()
    panel = _diff(page, url, "V-2", item="A-1", tab="docs")
    # 実行
    panel.get_by_role("button", name="原文の差分").click()
    # 検証
    expect(panel.locator(".mdmark-diff-line").first).to_be_visible()
    expect(panel.get_by_role("toolbar", name="変わった箇所")).to_have_count(0)


def test_edit_label(page: Page, spa_preview: str) -> None:
    """編集するは鉛筆のアイコンだけのトグルで、読み上げの名前は「編集する」、ツールチップは編集の表示の間だけ「編集を終える」（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    button = _panel(page).get_by_role("button", name="編集する")
    expect(button).to_have_text("")
    expect(button).to_have_attribute("aria-pressed", "false")
    expect(button).to_have_attribute("data-tooltip", "編集する")
    box = button.bounding_box()
    assert box is not None
    assert (box["width"] >= 24, box["height"] >= 24) == (True, True)
    # 実行
    button.click()
    # 検証
    expect(button).to_have_attribute("aria-pressed", "true")
    expect(button).to_have_attribute("data-tooltip", "編集を終える")


def test_edit_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """編集するは差分の表示をしていないときだけ出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).get_by_role("button", name="編集する")).to_be_visible()
    # 実行
    panel = _diff(page, url, "V-2")
    # 検証
    expect(panel.get_by_role("button", name="編集する")).to_have_count(0)


def test_head_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集がある項目の見出しにだけ、保存待ちのマーカーを出す（正常系）。"""
    # 準備
    url, _ = write_edit_preview(*edit_items(make_item, "D"), make_item("D-4"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).locator("[title=保存待ち]").first).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-4")
    # 検証
    expect(_panel(page).locator("[title^=保存]")).to_have_count(0)


def test_key_pending_mark_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """保存待ちの編集があるキーの名前の右にだけ、保存待ちのマーカーを出す（正常系）。"""
    # 準備・実行
    url, _ = write_edit_preview(*edit_items(make_item, "D"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="編集する").click()
    form = page.get_by_role("form", name="D-1 を編集")
    # 検証
    expect(form.locator("label", has_text="タイトル").locator("xpath=..").locator("[title=保存待ち]")).to_have_count(1)
    expect(form.locator("label", has_text="状態").locator("xpath=..").locator("[title^=保存]")).to_have_count(0)


def test_edit_view_visible(page: Page, spa_preview: str) -> None:
    """編集の表示は「編集する」を押した間だけ出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    expect(page.get_by_role("form", name="D-1 を編集")).to_have_count(0)
    # 実行
    _panel(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(page.get_by_role("form", name="D-1 を編集")).to_be_visible()


def test_title_input_label(page: Page, spa_preview: str) -> None:
    """タイトルの入力の名前は「タイトル」で、必須のマーカー `*` を出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="編集する").click()
    # 検証
    form = page.get_by_role("form", name="D-1 を編集")
    title = form.get_by_role("textbox", name="タイトル", exact=True)
    expect(title).to_have_value("記録の形")
    expect(title).to_have_attribute("required", "")
    expect(form.locator("label", has_text="タイトル").locator("[aria-hidden=true]")).to_have_text("*")


def test_option_inputs_visible(page: Page, spa_preview: str) -> None:
    """案の入力は検討事項の編集の表示にだけ出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="編集する").click()
    expect(page.get_by_role("textbox", name="案 A の中身")).to_be_visible()
    # 実行
    open_spa(page, spa_preview, "?tab=tasks&id=T-1")
    _panel(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(page.get_by_role("textbox", name=re.compile("^案 .* の中身$"))).to_have_count(0)


def test_remove_label(page: Page, spa_preview: str) -> None:
    """項目を削除の文言は「項目を削除」で、溜めた後は「削除を取り消す」（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-2")
    _panel(page).get_by_role("button", name="編集する").click()
    expect(page.get_by_role("button", name="項目を削除")).to_have_text(re.compile("項目を削除"))
    # 実行
    page.get_by_role("button", name="項目を削除").click()
    # 検証
    expect(page.get_by_role("button", name="削除を取り消す")).to_have_text(re.compile("削除を取り消す"))


def test_remove_visible(page: Page, spa_preview: str) -> None:
    """項目を削除は、追加の入力では出さない（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="タスクの項目を追加").click()
    # 検証
    expect(page.get_by_role("complementary", name="タスクを追加").get_by_role("button", name="項目を削除")).to_have_count(0)


def test_blocked_reason_visible(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit) -> None:
    """直前の保存が 409 でその項目の編集が書き込めなかったときだけ、書き込めない理由を出す（異常系）。"""
    # 準備
    url, _ = write_edit_preview(*edit_items(make_item, "D"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url, "?tab=decisions&id=D-3&panel=pending")
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    edit_id = panel.locator("li[id^='pe-row-']").last.get_attribute("id")
    assert edit_id is not None
    blocked = '{"type":"about:blank","title":"Conflict","status":409,"detail":"書き込めません","blocked":[{"id":"%s","reason":"invalid","detail":"書き込めない理由の文","refs":[]}]}'
    page.route("**/api/edits/save", lambda route: route.fulfill(status=409, content_type="application/problem+json", body=blocked % edit_id.removeprefix("pe-row-")))
    # 実行
    panel.get_by_role("button", name="まとめて保存する").click()
    panel.get_by_role("alert").wait_for()
    page.keyboard.press("Escape")
    _panel(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(page.get_by_role("form", name="D-3 を編集")).to_contain_text("書き込めない理由の文")


def test_resizer_visible(page: Page, spa_preview: str) -> None:
    """幅の区切りは表示の幅が 901px 以上のときだけ出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    expect(page.get_by_role("separator", name="詳細パネルの幅")).to_be_visible()
    # 実行
    page.set_viewport_size({"width": 900, "height": 800})
    # 検証
    expect(page.get_by_role("separator", name="詳細パネルの幅")).to_be_hidden()


def test_resizer_when_coarse_pointer(browser: Browser, spa_preview: str) -> None:
    """指で操作する端末では幅の区切りを 44px のバーにし、パネルの左端の線をバーの中央に挟む。マウスの端末では 24px のバーをパネルの内側の左端に配置する（正常系）。"""
    # 準備
    touch = browser.new_context(has_touch=True, viewport={"width": 1280, "height": 800})
    mouse = browser.new_context(viewport={"width": 1280, "height": 800})
    touch_page = touch.new_page()
    mouse_page = mouse.new_page()
    # 実行
    open_spa(touch_page, spa_preview, "?tab=decisions&id=D-1")
    open_spa(mouse_page, spa_preview, "?tab=decisions&id=D-1")
    touch_box = as_dict(cast("object", touch_page.get_by_role("separator", name="詳細パネルの幅").evaluate(_SEPARATOR_BOX_JS)))
    mouse_box = as_dict(cast("object", mouse_page.get_by_role("separator", name="詳細パネルの幅").evaluate(_SEPARATOR_BOX_JS)))
    touch.close()
    mouse.close()
    # 検証
    assert touch_box["width"] == 44
    assert abs(as_float(touch_box["center"]) - as_float(touch_box["panelLeft"])) <= 2
    assert mouse_box["width"] == 24
    assert abs(as_float(mouse_box["left"]) - as_float(mouse_box["panelLeft"])) <= 2


# 幅の区切りの幅・左端・中央と、詳細パネルの左端を返却する
_SEPARATOR_BOX_JS = """(e) => {
    const box = e.getBoundingClientRect();
    const panel = e.closest('aside, [role=complementary]').getBoundingClientRect();
    return {width: box.width, left: box.left, center: box.left + box.width / 2, panelLeft: panel.left};
}"""


def test_resizer_initial_value(page: Page, spa_preview: str) -> None:
    """幅の区切りは、そのタブに残した幅が無ければ既定の 640 で開き、残した幅があればその幅で開く（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    separator = page.get_by_role("separator", name="詳細パネルの幅")
    expect(separator).to_have_attribute("aria-valuenow", "640")
    # 実行
    page.evaluate("localStorage.setItem('mindmap-panel-width' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''), '700')")
    page.reload()
    # 検証
    expect(separator).to_have_attribute("aria-valuenow", "700")


def test_resizer_action(page: Page, spa_preview: str) -> None:
    """幅の区切りにフォーカスして ← で広げ、→ で狭め、変えた幅をそのタブに残す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 800})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    separator = page.get_by_role("separator", name="詳細パネルの幅")
    separator.focus()
    # 実行
    page.keyboard.press("ArrowLeft")
    wider = int(separator.get_attribute("aria-valuenow") or "0")
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    # 検証
    assert wider > 640
    assert int(separator.get_attribute("aria-valuenow") or "0") < 640
    assert cast("object", page.evaluate("localStorage.getItem('mindmap-panel-width' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''))")) == separator.get_attribute("aria-valuenow")


def test_resizer_max_when_left_open(page: Page, spa_preview: str) -> None:
    """左のパネルを開いていても、上限は表示の幅から余白を引いた幅のまま（正常系）。"""
    # 準備（ピン止めしたコメントの一覧を開いている間は、詳細パネルも操作できる）
    page.set_viewport_size({"width": 1440, "height": 800})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&panel=comments")
    page.get_by_role("button", name=PIN_NAME).click()
    # 実行
    separator = page.get_by_role("separator", name="詳細パネルの幅")
    separator.focus()
    page.keyboard.press("End")
    # 検証（1440 から余白 44 を引いた幅）
    expect(separator).to_have_attribute("aria-valuemax", "1396")
    expect(separator).to_have_attribute("aria-valuenow", "1396")


def test_export_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """エクスポートのボタンの読み上げの名前は「エクスポート」（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="エクスポート", exact=True)).to_be_visible()


def test_export_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """エクスポートは本文が Markdown の資料にだけ配置し、HTML の資料・資料以外・編集の表示の間は配置しない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2", body="../docs/A-2.html"), make_item("D-1"), bodies={"A-1.mark.md": "本文\n", "A-2.html": HTML_BODY})
    # 実行・検証（HTML の資料と資料以外）
    open_spa(page, url, "?tab=docs&id=A-2")
    expect(_panel(page).get_by_role("button", name="エクスポート", exact=True)).to_have_count(0)
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).get_by_role("button", name="エクスポート", exact=True)).to_have_count(0)
    # 実行・検証（編集の表示の間）
    open_spa(page, url, "?tab=docs&id=A-1")
    _panel(page).get_by_role("button", name="編集する").click()
    expect(_panel(page).get_by_role("button", name="エクスポート", exact=True)).to_have_count(0)


def test_export_menu_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """エクスポートのメニューは「エクスポート」を押した間だけ出す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(page.get_by_role("dialog", name="エクスポート")).to_have_count(0)
    # 実行
    _panel(page).get_by_role("button", name="エクスポート", exact=True).click()
    # 検証
    expect(page.get_by_role("dialog", name="エクスポート")).to_be_visible()


def test_export_menu_action(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """Markdown でエクスポートすると、サーバーの API を呼ばずに `{ID}.mark.md` をダウンロードさせる（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": "本文の段落\n"})
    open_spa(page, url, "?tab=docs&id=A-1")
    _panel(page).get_by_role("button", name="エクスポート", exact=True).click()
    page.get_by_role("button", name=re.compile("^Markdown でエクスポート")).click()
    # 実行
    with page.expect_download() as download:
        page.get_by_role("button", name="エクスポート", exact=True).last.click()
    # 検証
    assert download.value.suggested_filename == "A-1.mark.md"


def test_copy_value_label(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """操作できる部品の今の値をコピーするボタンの文言は「今の値をコピー」（正常系）。"""
    # 準備・実行
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": EMBEDDED_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="今の値をコピー")).to_have_text(re.compile("今の値をコピー"), timeout=DIAGRAM_TIMEOUT_MS)


def test_embedded_diff_visible(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """差分の表示の間で、本文が Markdown の資料に変わった埋め込んだ HTML の範囲があるときは、範囲の差分を出す（正常系）。"""
    # 準備
    root = build_embedded_diff_workspace(make_workspace, call_tool)
    url = str(as_dict(call_tool("preview_url", workspace=str(root)).data)["url"])
    # 実行
    panel = _diff(page, url, "V-2", item="A-1", tab="docs")
    # 検証
    expect(panel.get_by_role("group", name="埋め込んだ HTMLの差分の見せ方")).to_be_visible(timeout=DIAGRAM_TIMEOUT_MS)


def test_tags_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タグは項目がタグを持つときだけ並べ、主題のタグにマーカーを付ける（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", tags=[{"name": "画面", "main": True}]), make_item("D-2", tags=[]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(_panel(page).get_by_role("button", name="タグ「画面」で絞り込む（主題）")).to_be_visible()
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-2")
    # 検証
    expect(_panel(page).locator("dt", has_text="タグ")).to_have_count(0)


def test_tags_input_visible(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タグの入力は編集の表示の間だけ出す（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", tags=[{"name": "画面"}]))
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(page.get_by_role("combobox", name="タグを追加")).to_have_count(0)
    # 実行
    _panel(page).get_by_role("button", name="編集する").click()
    # 検証
    expect(page.get_by_role("combobox", name="タグを追加")).to_be_visible()


def test_voice_input(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """コメントの入力の音声入力の状態を、文字起こしの可否で決める。使用できるときはマイクのボタンを押せる（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(fake.url, make_item("D-1"))
    # 実行
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    assert_mic_ready(page.locator("form[data-id='D-1']"))


def test_voice_input_recording(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音中は入力欄を波形に替えてキーボードの入力を受け付けず、「挿入」で文字起こしの結果を録音前のカーソルの位置へ挿入して、レビュー中への追加も送信もしない。フォーカスは「挿入」から入力欄へ戻る（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    field = form.locator("textarea")
    put_caret(field, "確認: でよい", 4)
    # 実行（録音を始めて、キーボードで打つ）
    start_recording(form)
    page.keyboard.type("x")
    # 検証（録音中）
    assert_recording_wave(form)
    assert field.input_value() == "確認: でよい"
    # 実行（挿入）
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（挿入だけをする）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(field).to_have_value("確認: 案 A にするでよい")
    expect(field).to_be_focused()
    assert not (root / RECORD_DIR / "threads.yaml").exists()
    assert not (root / RECORD_DIR / "comments.yaml").exists()


# 録音中の波形のブロックの変化を数える時間（音量を取る 50 ms の間隔の 20 回分）
WAVE_WATCH_MS = 1_000

# 波形のブロックの中で起きた要素の追加・削除と属性・文字の書き換えを ms の間だけ記録し、記録とキャンバスの絵が変わったかを返却する
WATCH_WAVE_MUTATIONS_JS = """async (wave, ms) => {
  const canvas = wave.querySelector('canvas');
  const before = canvas.toDataURL();
  const records = [];
  const observer = new MutationObserver((list) => {
    records.push(...list.map((record) => `${record.type}:${record.attributeName ?? ''}`));
  });
  observer.observe(wave, { childList: true, attributes: true, characterData: true, subtree: true });
  await new Promise((resolve) => setTimeout(resolve, ms));
  observer.disconnect();
  return { records, redrawn: canvas.toDataURL() !== before };
}"""


def test_voice_input_recording_wave_mutations(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音中は音量の更新ごとに波形をキャンバスに描き直し、波形のブロックの中で要素の追加も属性の書き換えも起こさない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    # 実行
    watched = as_dict(cast("object", form.locator(WAVE_SELECTOR).evaluate(WATCH_WAVE_MUTATIONS_JS, WAVE_WATCH_MS)))
    # 検証
    assert watched["redrawn"] is True
    assert watched["records"] == []


# 録音中に指で押す、関係する項目への ID のリンクを持つ資料の本文
RECORDING_TAP_BODY = "続きは D-8 で決める\n"


def test_voice_input_recording_single_tap(
    browser: Browser,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """指で操作する端末で録音中も、詳細パネルの見出しのボタンと本文の ID のリンクを 1 回のタップで押せる（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(
        fake.url,
        make_item("A-9", title="関連を持つ資料", status="確認中", related=[{"to": "D-8", "type": "see_also"}]),
        make_item("D-8", title="関係する検討事項", status="未決定"),
        bodies={"A-9.mark.md": RECORDING_TAP_BODY},
    )
    context = browser.new_context(has_touch=True, viewport={"width": 1280, "height": 800})
    page = context.new_page()
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=docs&id=A-9")
    panel = page.get_by_role("complementary", name="詳細")
    start_recording(page.locator("form[data-id='A-9']"))
    # 実行（見出しのボタン「関連」を 1 回押す）
    _header_tab(panel, "関連").tap()
    # 検証
    expect(panel.get_by_role("heading", name="関連する項目")).to_be_visible()
    # 実行（見出しのボタン「本文」を 1 回押して、本文の D-8 のリンクを 1 回押す）
    _header_tab(panel, "本文").tap()
    panel.locator(".md a.idref", has_text="D-8").tap()
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-8"))
    context.close()


# 一時停止の間に経過の時間が進まないことを見る時間（経過の時間の 1 秒の刻みを超える）
PAUSE_HOLD_MS = 1_500


def test_voice_input_pause(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音中に一時停止すると「録音を取り消す」・「再開」・「挿入」・「レビューに追加」に替わって経過の時間を止め、再開すると一時停止に戻り、一時停止中の「挿入」でも文字起こしの結果を挿入する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    # 実行（一時停止）
    form.get_by_role("button", name="一時停止").click()
    # 検証（4 つのボタンと止まった経過の時間）
    expect(form.get_by_role("button", name="再開")).to_be_focused()
    assert_voice_buttons(form, [*PAUSED_BUTTONS, ADD_BUTTON])
    stopped = form.locator("[role=status]").inner_text()
    page.wait_for_timeout(PAUSE_HOLD_MS)
    assert form.locator("[role=status]").inner_text() == stopped
    # 実行（再開して、もう一度一時停止する）
    form.get_by_role("button", name="再開").click()
    expect(form.get_by_role("button", name="一時停止")).to_be_focused()
    page.wait_for_timeout(RECORD_MS)
    form.get_by_role("button", name="一時停止").click()
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（一時停止中の「挿入」でも挿入する）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("確認: 案 A にするでよい")


def test_voice_input_cancel_confirm(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """一時停止中の「録音を取り消す」で確認のモーダルを出し、「キャンセル」では一時停止のまま残し、「録音を取り消す」で録音を捨ててマイクのボタンへ戻す。入力欄の中身は変えない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    form.get_by_role("button", name="一時停止").click()
    # 実行（確認のモーダルで「キャンセル」）
    form.get_by_role("button", name="録音を取り消す").click()
    dialog = page.get_by_role("dialog", name="録音を取り消しますか")
    expect(dialog.get_by_role("button", name="キャンセル")).to_be_focused()
    dialog.get_by_role("button", name="キャンセル").click()
    # 検証（一時停止のまま）
    expect(dialog).to_have_count(0)
    expect(form.get_by_role("button", name="再開")).to_be_visible()
    # 実行（確認のモーダルで「録音を取り消す」）
    form.get_by_role("button", name="録音を取り消す").click()
    dialog.get_by_role("button", name="録音を取り消す").click()
    # 検証
    expect(form.get_by_role("button", name="音声で入力")).to_be_visible()
    expect(form.locator("textarea")).to_have_value("確認: でよい")
    assert fake.jobs == []


def test_voice_input_added_after_moving(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音中にコメントの一覧を開いても録音を続け、トップバーの音声入力中の表示を出す。表示を押すと一覧を閉じて録音中の入力へ戻り「挿入」にフォーカスがあり、「レビューに追加」で挿入した全文をレビュー中に溜める（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    put_caret(form.locator("textarea"), "確認: ", 4)
    start_recording(form)
    # 実行（コメントの一覧を開く）
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント（")).click()
    expect(page.get_by_role("dialog", name="コメント")).to_be_visible()
    # 検証（録音を続ける）
    voice = page.get_by_role("button", name="音声入力中（D-1 へのコメント）。録音中の入力欄へ移動")
    expect(voice).to_be_visible()
    # 実行（録音中の入力欄へ戻る）
    voice.click()
    # 検証
    expect(page.get_by_role("dialog", name="コメント")).to_have_count(0)
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()
    # 実行（レビューに追加）
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証（レビュー中の書き込みにして入力欄を空にし、トップバーの表示を削除する）
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("")
    expect(page.get_by_role("button", name=re.compile("^音声入力中"))).to_have_count(0)
    assert read_review_comments(root) == [("D-1", None, "確認: 案 A にする")]
    assert not (root / RECORD_DIR / "threads.yaml").exists()


def test_voice_input_add_failed(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """「レビューに追加」で終え、文字起こしはできたがレビュー中に溜められなかったときは、挿入した全文を入力欄に残して理由を結果の行に出し、入力欄へフォーカスを戻す（異常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.route("**/api/comments", lambda route: route.abort() if route.request.method == "POST" else route.fallback())
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    # 実行
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text("レビューに追加できませんでした。文字起こしの結果は入力欄に残しています。", timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("確認: 案 A にするでよい")
    expect(form.locator("textarea")).to_be_focused()
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize(
    ("device", "focused"),
    [
        pytest.param(VoiceDevice({"width": 1280, "height": 800}, touch=False, line_px=38.8), "textarea", id="mouse"),
        pytest.param(VoiceDevice({"width": 390, "height": 844}, touch=True, line_px=44), "button[type=submit]", id="touch"),
    ],
)
def test_voice_input_added_focus(
    browser: Browser,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
    device: VoiceDevice,
    focused: str,
) -> None:
    """音声入力の「レビューに追加」で溜めた後のフォーカスは、キーボードで溜めた場合と同じく、マウスの端末では入力欄、指で操作する端末では「レビューに追加」に置く（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(fake.url, make_item("D-1"))
    page = new_voice_page(browser, device)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    # 実行
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator(focused)).to_be_focused()
    page.context.close()


@pytest.mark.parametrize("finish", [pytest.param("レビューに追加", id="add"), pytest.param("挿入", id="insert")])
def test_voice_input_when_service_stopped_while_recording(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
    finish: str,
) -> None:
    """録音中に文字起こしのサービスが止まったときは、どちらの終え方でも、入力欄の中身を残して理由を結果の行に出し、マイクのボタンを押せなくして、入力欄へフォーカスを戻す（異常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    # 実行
    fake.stop()
    form.get_by_role("button", name=finish, exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(STOPPED_REASON, timeout=VOICE_TIMEOUT_MS)
    expect(form.get_by_role("button", name="音声で入力")).to_have_attribute("aria-disabled", "true")
    expect(form.locator("textarea")).to_have_value("確認: でよい")
    expect(form.locator("textarea")).to_be_focused()
    assert not (root / RECORD_DIR / "comments.yaml").exists()


@pytest.mark.parametrize("finish", [pytest.param("レビューに追加", id="add"), pytest.param("挿入", id="insert")])
def test_voice_input_restored_failed(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
    finish: str,
) -> None:
    """残っている録音の文字起こしに失敗したときは、どちらの終え方でも、録音を残して入力欄へフォーカスを移す（異常系）。"""
    # 準備
    fake = start_fake_transcriber("failed")
    url, _ = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    reload_and_open_restored(page, f"{url}?tab=decisions", "D-1 へのコメント")
    # 実行
    form.get_by_role("button", name=finish, exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_attribute("data-status", "voice-failed", timeout=VOICE_TIMEOUT_MS)
    expect(form.get_by_role("button", name="残っている録音を破棄")).to_be_visible()
    expect(form.locator("textarea")).to_be_focused()


@pytest.mark.parametrize("device", VOICE_DEVICES)
def test_voice_input_line_height(
    browser: Browser,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
    device: VoiceDevice,
) -> None:
    """コメントの入力は、切れ目の無い長い文字を入れてもボタンが行に収まり、録音の前・録音中・一時停止中のどれでも、入力欄・波形とボタンの高さが一致する（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(fake.url, make_item("D-1"))
    page = new_voice_page(browser, device)
    # 実行
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    # 検証
    assert_voice_lines(form, form.locator("button[aria-label='音声で入力'], button[aria-label='レビューに追加']"), ADD_BUTTON, device.line_px)
    page.context.close()


def test_voice_input_when_service_stopped(
    page: Page,
    make_item: _MakeItem,
    start_voice_preview: _StartVoicePreview,
    unreachable_transcriber_url: str,
) -> None:
    """文字起こしのサービスが起動していないときは、マイクのボタンを押せなくし、押すと理由を結果の行に出す（正常系）。"""
    # 準備
    url, _ = start_voice_preview(unreachable_transcriber_url, make_item("D-1"))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    assert_mic_blocked_after_click(page.locator("form[data-id='D-1']"), "[role=status]")


def test_edit_relations(page: Page, spa_preview: str) -> None:
    """関係の入力は種類ごとに見出しを配置し、ID かタイトルで追加すると保存待ちに溜め、該当しない値は誤りを出す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    page.get_by_role("button", name="編集する").click()
    # 検証（種類ごとの見出し）
    for name in ("前提", "親", "関連"):
        expect(page.get_by_role("group", name=name)).to_be_visible()
    # 実行（タイトルで前提を追加する）
    adding = page.get_by_role("combobox", name="前提を追加")
    adding.fill("画面の幅")
    adding.press("Enter")
    # 検証（タイトルで前提を追加する）
    expect(page.get_by_role("group", name="前提").get_by_role("button", name="D-2 を解除")).to_be_visible()
    page.get_by_role("button", name="保存待ち").first.click()
    expect(page.get_by_role("complementary", name="保存待ちの編集")).to_contain_text("D-2")
    page.keyboard.press("Escape")
    # 実行（該当しない ID を入れる）
    parent = page.get_by_role("combobox", name="親を追加")
    parent.fill("D-99")
    parent.press("Enter")
    # 検証（該当しない ID を入れる）
    expect(parent).to_have_attribute("aria-invalid", "true")
    expect(parent).to_have_value("D-99")
    expect(page.locator(f"#{parent.get_attribute('aria-describedby')}")).to_have_text(
        "入力の誤り: D-99 が見つかりません。ID を確認してください。"
    )


def test_related_items_by_type(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """関係する項目を related の種類ごとの見出しに分け、派生元と派生した項目を並べる（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title="親の問い"),
        make_item("D-2", title="子の問い", related=[{"to": "D-1", "type": "parent"}]),
    )
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行
    _header_tab(panel, "関連").click()
    expect(panel.get_by_role("heading", name="派生した項目")).to_be_visible()
    panel.get_by_role("button", name="D-2").click()
    _header_tab(panel, "関連").click()
    # 検証
    expect(panel.get_by_role("heading", name="派生元")).to_be_visible()


# 見出しの切り替えのボタンを確認する、本文のスクロール領域がスクロールする長さの本文
LONG_BODY = "\n\n".join(f"{number} 番目の段落" for number in range(1, 121)) + "\n"


def test_header_tab_switch(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_comment: MakeComment) -> None:
    """開いたときから本文のスクロールの位置によらず見出しに本文・関連・コメントのボタンを出し、押すとそのタブの中身に切り替え、URL と履歴を変えない（正常系）。"""
    # 準備（A-1 へのレビュー中の新規スレッドと、A-1 へのスレッドへのレビュー中の返信）
    reply = make_comment("C-2", body="返信", thread="TH-1")
    del reply["target"]
    url, _ = write_review_preview(
        make_item("A-1", title="長い本文の資料", status="確認中"),
        comments=(make_comment("C-1", target="A-1", body="新規のスレッド"), reply),
        threads=(make_thread("TH-1", target="A-1"), make_thread("TH-2", target="A-1", status="closed")),
        bodies={"A-1.mark.md": LONG_BODY},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    switch = panel.get_by_role("group", name="詳細の表示")
    panel.get_by_text("120 番目の段落").wait_for(state="attached")
    # 検証（開いた時点で出し、「本文」を選んでいる）
    expect(switch.get_by_role("button")).to_have_count(3)
    expect(switch.get_by_role("button", name="本文", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(switch.get_by_role("button", name="コメント（2 件）")).to_have_attribute("aria-pressed", "false")
    expect(panel.get_by_role("tablist")).to_have_count(0)
    for button in switch.get_by_role("button").all():
        box = button.bounding_box()
        assert box is not None
        assert (box["width"] >= 24, box["height"] >= 24) == (True, True)
    before_url = page.url
    before = cast("object", page.evaluate("history.length"))
    # 実行（本文を下までスクロールする）
    panel.get_by_role("region", name="詳細の本文").evaluate("e => { e.scrollTop = e.scrollHeight; }")
    # 検証（スクロールしても出したまま）
    expect(switch.get_by_role("button")).to_have_count(3)
    # 実行（関連を選ぶ）
    switch.get_by_role("button", name="関連").click()
    # 検証
    expect(switch.get_by_role("button", name="関連")).to_have_attribute("aria-pressed", "true")
    expect(switch.get_by_role("button", name="本文", exact=True)).to_have_attribute("aria-pressed", "false")
    expect(panel.get_by_text("120 番目の段落")).to_have_count(0)
    assert page.url == before_url
    assert cast("object", page.evaluate("history.length")) == before


def test_header_tab_switch_when_editing(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """編集の表示の間は、見出しの切り替えのボタンを出さない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="長い本文の資料", status="確認中"), bodies={"A-1.mark.md": LONG_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    expect(panel.get_by_role("group", name="詳細の表示")).to_be_visible()
    # 実行
    panel.get_by_role("button", name="編集する").click()
    # 検証
    expect(panel.get_by_role("button", name="編集する")).to_have_attribute("aria-pressed", "true")
    expect(panel.get_by_role("group", name="詳細の表示")).to_have_count(0)


# タブごとのスクロール位置を確認する、関連のタブがスクロールする件数の関係する項目の ID
RELATED_IDS = tuple(f"D-{number}" for number in range(1, 61))

# 関連のタブでスクロールする位置（px）。本文の位置（SCROLLED_TOP）と別の値にする
RELATED_SCROLLED_TOP = 300


def test_body_scroll_per_tab(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文のスクロールの位置をタブごとに持ち、見出しのボタンでタブを切り替えるとそのタブで最後にスクロールした位置へ戻す（正常系）。"""
    # 準備（本文も関連もスクロールする長さの項目）
    url = write_preview(
        make_item("A-1", title="長い本文の資料", status="確認中", related=[{"to": item_id, "type": "see_also"} for item_id in RELATED_IDS]),
        *(make_item(item_id, title=f"{item_id} の検討事項", status="未決定") for item_id in RELATED_IDS),
        bodies={"A-1.mark.md": LONG_BODY},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    panel.get_by_text("120 番目の段落").wait_for(state="attached")
    panel.get_by_role("region", name="詳細の本文").evaluate(f"(element) => {{ element.scrollTop = {SCROLLED_TOP}; }}")
    page.wait_for_function(f"Object.values(sessionStorage).some((value) => value.includes('\"main\":{SCROLLED_TOP}'))")
    # 実行（関連へ切り替える）
    _header_tab(panel, "関連").click()
    # 検証（関連のタブは保存した位置が無いので、本文の位置を当てずに先頭から出す）
    expect(panel.get_by_role("heading", name="関連する項目")).to_be_visible()
    related_region = panel.get_by_role("region", name="詳細の本文")
    assert as_float(cast("object", related_region.evaluate("(element) => element.scrollHeight - element.clientHeight"))) > SCROLLED_TOP
    assert cast("object", related_region.evaluate("(element) => element.scrollTop")) == 0
    # 実行（関連のタブを本文と別の位置までスクロールしてから、本文へ戻す）
    related_region.evaluate(f"(element) => {{ element.scrollTop = {RELATED_SCROLLED_TOP}; }}")
    page.wait_for_function(f"Object.values(sessionStorage).some((value) => value.includes('\"related\":{RELATED_SCROLLED_TOP}'))")
    _header_tab(panel, "本文").click()
    # 検証
    panel.get_by_text("120 番目の段落").wait_for(state="attached")
    page.wait_for_function(f"Math.abs(document.querySelector('aside .panel-body').scrollTop - {SCROLLED_TOP}) < {SCROLL_TOLERANCE}")
    # 実行（関連へ戻す）
    _header_tab(panel, "関連").click()
    # 検証
    expect(panel.get_by_role("heading", name="関連する項目")).to_be_visible()
    page.wait_for_function(f"Math.abs(document.querySelector('aside .panel-body').scrollTop - {RELATED_SCROLLED_TOP}) < {SCROLL_TOLERANCE}")


def test_header_when_narrow(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """狭い幅では一覧の並びの位置の文字を省き、見出しのボタンの並びだけを横にスクロールさせて閉じるボタンを右端に留める（正常系）。"""
    # 準備
    url = write_preview(*(make_item(f"T-{number}", title=f"{number} 件目のタスク") for number in (1, 2, 3)))
    page.set_viewport_size({"width": 390, "height": 844})
    open_spa(page, url, "?tab=tasks")
    # 実行（一覧から開く）
    page.locator("li.mdmark-view-card[data-key='T-1']").click()
    # 検証
    panel = _panel(page)
    nav = panel.get_by_role("group", name="一覧の並び")
    expect(nav.get_by_role("button", name="一覧の次の項目")).to_be_visible()
    expect(nav.get_by_text("1 / 3")).to_be_hidden()
    close = panel.get_by_role("button", name="詳細を閉じる")
    expect(close).to_be_in_viewport()
    panel_box = panel.bounding_box()
    assert panel_box is not None
    close_box = close.bounding_box()
    assert close_box is not None
    assert panel_box is not None
    assert close_box is not None
    assert close_box["x"] + close_box["width"] <= panel_box["x"] + panel_box["width"] + 1
    assert cast("object", page.evaluate("document.scrollingElement.scrollWidth <= document.scrollingElement.clientWidth"))


def test_review_edit_voice_input_after_moving(
    page: Page,
    make_item: _MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """レビュー中のコメントの修正の入力で録音中にコメントの一覧を開いても録音を続け、トップバーの表示を押すとその行の修正の入力のまま戻って「挿入」にフォーカスがあり、「修正」で挿入した全文で書き込みを修正して修正の入力を閉じ、その行の修正のボタンへフォーカスを移す（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    _header_tab(_panel(page), "コメント").click()
    row = _panel(page).locator("li[data-comment='C-1']")
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    form = row.locator("form[data-part=edit]")
    put_caret(form.locator("textarea"), "確認: でよい", 4)
    start_recording(form)
    # 実行（コメントの一覧を開く）
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント（")).click()
    expect(page.get_by_role("dialog", name="コメント")).to_be_visible()
    voice = page.get_by_role("button", name="音声入力中（D-1 へのコメントの修正）。録音中の入力欄へ移動")
    expect(voice).to_be_visible()
    # 実行（録音中の入力欄へ戻る）
    voice.click()
    # 検証
    expect(page.get_by_role("dialog", name="コメント")).to_have_count(0)
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()
    # 実行（修正）
    form.get_by_role("button", name="修正", exact=True).click()
    # 検証（書き込みを修正して修正の入力を閉じ、その行の修正のボタンへフォーカスを移す）
    expect(form).to_have_count(0, timeout=VOICE_TIMEOUT_MS)
    expect(row.get_by_role("button", name="D-1 へのコメントを修正")).to_be_focused()
    items = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"])
    assert [(item["id"], item["body"]) for item in items] == [("C-1", "確認: 案 A にするでよい")]


def _tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def test_tag_press(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """詳細パネルのタグを押すと、パネルを開いたまま後ろの画面の f.tags に加える（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title="記録の形", status="未決定", tags=_tags("画面")),
        make_item("D-2", title="画面の幅", status="未決定", tags=_tags("保存")),
    )
    open_spa(page, url, "?tab=decisions&view=board&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行
    panel.get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))
    expect(page.locator("[data-card='D-2']")).to_have_count(0)
    expect(panel).to_be_visible()


def test_tag_press_from_overview(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """後ろの画面が概要のときは、その項目の種類の画面へ移ってタグで絞る（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="記録の形", status="未決定", tags=_tags("画面")))
    open_spa(page, url, "?id=D-1")
    # 実行
    page.get_by_role("complementary", name="詳細").get_by_role("button", name="タグ「画面」で絞り込む").click()
    # 検証
    expect(page).to_have_url(re.compile(r"tab=decisions"))
    expect(page).to_have_url(re.compile(r"f\.tags=%E7%94%BB%E9%9D%A2"))


def test_tags_pass_target_size(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """スマホの幅で詳細パネルのタグが折り返しても、行の間が 6px でタグのボタンは axe の `target-size` に該当しない（正常系）。"""
    # 準備
    names = ("action:コミット", "tool:ai-monitor", "topic:テスト", "topic:実装", "topic:手順", "topic:範囲", "topic:設計", "topic:設計書", "topic:論点")
    url = write_preview(make_item("D-1", title="記録の形", status="未決定", tags=_tags(*names)))
    page.set_viewport_size(TOUCH_VIEWPORT)
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    buttons = _panel(page).locator("button[data-tag]")
    expect(buttons).to_have_count(len(names))
    tops = {round(box["y"]) for box in (buttons.nth(i).bounding_box() for i in range(len(names))) if box is not None}
    # 検証
    assert len(tops) > 1
    assert axe_rule_results(page, "button[data-tag]", TARGET_SIZE_RULE)["violations"] == []


def test_tags_not_selectable_in_diff(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間は、詳細パネルのタグを押せない（正常系）。"""
    # 準備・実行
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=tasks&id=T-1&diff=V-1")
    # 検証
    expect(page.get_by_role("complementary", name="詳細").locator("button[data-tag]")).to_have_count(0)

# ─── コメントの入力の位置 ───

# 本文のスクロール領域があふれる長さの本文（段落を 60 個並べる）
OVERFLOW_BODY = "\n\n".join(f"{index} 段落目の本文。詳細パネルの高さを超える長さにするための段落。" for index in range(1, 61))


@pytest.fixture
def long_comment_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> tuple[str, Path]:
    """本文があふれる D-3 とレビュー中のコメント C-1、本文の短い D-2 を持つワークスペースの配信の URL とフォルダを返却する。"""
    return write_review_preview(
        make_item("D-3", title="長い記録", status="未決定", body="../docs/D-3.mark.md"),
        make_item("D-2", title="画面の幅", status="保留"),
        comments=(make_comment("C-1", target="D-3", body="長い本文へのコメント"),),
        bodies={"D-3.mark.md": OVERFLOW_BODY},
    )


@pytest.mark.parametrize(
    ("size", "item"),
    [
        pytest.param({"width": 1280, "height": 800}, "D-3", id="wide-long"),
        pytest.param({"width": 1280, "height": 800}, "D-2", id="wide-short"),
        pytest.param({"width": 390, "height": 844}, "D-3", id="phone-long"),
        pytest.param({"width": 390, "height": 844}, "D-2", id="phone-short"),
    ],
)
def test_comment_input_at_bottom(page: Page, long_comment_preview: tuple[str, Path], size: ViewportSize, item: str) -> None:
    """コメントの入力は本文の長さによらず、詳細パネルの下端に間を空けずに出す（正常系）。"""
    # 準備
    url, _ = long_comment_preview
    page.set_viewport_size(size)
    # 実行
    open_spa(page, url, f"?tab=decisions&id={item}")
    # 検証
    form = _panel(page).locator(f"form[data-id='{item}']")
    expect(form).to_be_visible()
    assert_bottom_aligned(form, _panel(page))


def test_review_comments_scroll_with_body(page: Page, long_comment_preview: tuple[str, Path]) -> None:
    """本文は本文のスクロール領域の中でスクロールし、「コメント」のタブのレビュー中のコメントも同じ領域に出し、コメントの入力は下端に留まる（正常系）。"""
    # 準備
    url, _ = long_comment_preview
    page.set_viewport_size({"width": 390, "height": 844})
    open_spa(page, url, "?tab=decisions&id=D-3")
    region = _panel(page).get_by_role("region", name="詳細の本文")
    form = _panel(page).locator("form[data-id='D-3']")
    expect(region.get_by_text("60 段落目の本文", exact=False)).to_be_attached()
    expect(region.locator("form[data-id='D-3']")).to_have_count(0)
    assert cast("object", region.evaluate("element => element.scrollHeight > element.clientHeight")) is True
    before = form.bounding_box()
    # 実行（本文をスクロールする）
    region.evaluate("element => element.scrollTo({ top: element.scrollHeight })")
    # 検証
    assert as_float(cast("object", region.evaluate("element => element.scrollTop"))) > 0
    assert form.bounding_box() == before
    # 実行（「コメント」のタブを選ぶ）
    _header_tab(_panel(page), "コメント").click()
    # 検証
    expect(region.get_by_role("heading", name="レビュー中のコメント")).to_be_visible()
    expect(_comments(page).first).to_be_in_viewport()
    assert form.bounding_box() == before
    assert_bottom_aligned(form, _panel(page))

# 本文の目次を確認する、見出しを持つ資料の本文
TOC_BODY = "# 目的\n\n本文\n\n## 保存先\n\n本文\n\n### 決め方\n\n本文\n"


def test_supplement_tabs(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """見出しのボタンで「関連」を選ぶと関係する項目を出し、関係する項目へ移ると「本文」に戻る（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-9", title="関連を持つ資料", status="確認中", related=[{"to": "D-8", "type": "see_also"}]),
        make_item("D-8", title="関係する検討事項", status="未決定"),
    )
    open_spa(page, url, "?tab=docs&id=A-9")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行
    _header_tab(panel, "関連").click()
    # 検証
    expect(panel.get_by_role("heading", name="関連する項目")).to_be_visible()
    # 実行
    panel.get_by_role("region", name="詳細の本文").get_by_role("button", name=re.compile("D-8")).click()
    # 検証
    page.wait_for_url("**id=D-8**")
    expect(_header_tab(panel, "本文")).to_have_attribute("aria-pressed", "true")
    expect(panel.get_by_role("region", name="詳細の本文")).to_contain_text("関係する検討事項")


def test_side_toc(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """見出しを持つ Markdown の本文は右側に mdmark の目次を出し、項目を押すとその見出しへ移る。見出しには目次のボタンを置かない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="目次の資料", status="確認中", body="../docs/A-1.mark.md"),
        bodies={"A-1.mark.md": TOC_BODY},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel.locator("aside.mdmark-side-toc")).to_have_count(1)
    expect(panel.get_by_role("button", name="本文の目次")).to_have_count(0)
    show = panel.locator("aside.mdmark-side-toc").get_by_role("button", name="目次を表示")
    # 並列の全件実行の負荷でも、ボタンが表示されて操作できるまで待ってから押す
    expect(show).to_be_visible()
    expect(show).to_be_enabled()
    # 実行
    show.click()
    nav = panel.get_by_role("navigation", name="右側の目次")
    # 検証
    expect(nav.locator("a[data-heading-id]")).to_have_text(["目的", "保存先", "決め方"])
    link = nav.get_by_role("link", name="保存先")
    expect(link).to_be_visible()
    # 実行
    link.click()
    # 検証
    expect(panel.get_by_role("heading", name="保存先")).to_be_in_viewport()


# 見出し・用語・図を持つ資料の本文（図が描かれても用語の位置が動かないよう、図を後ろに配置する）
DIAGRAM_BODY = "# 目的\n\nワークスペースの説明\n\n## 保存先\n\n本文\n\n```mermaid\nflowchart LR\n  A --> B\n```\n"


def _diagram_held(page: Page, write_preview: WritePreview, make_item: MakeItem) -> tuple[Locator, HeldLibrary]:
    """図のライブラリの読み込みを止めて、見出し・用語・図を持つ資料を開いた詳細パネルを返却する。"""
    url = write_preview(
        make_item("A-1", title="図の資料", status="確認中", body="../docs/A-1.mark.md"),
        make_item("G-1", title="ワークスペース", meaning="記録を置く場所"),
        bodies={"A-1.mark.md": DIAGRAM_BODY},
    )
    held = hold_library(page, MERMAID_URL)
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    expect(panel.locator(".md a.term")).to_have_count(1)
    held.wait_requested()
    return panel, held


def test_body_when_diagram_library_loading(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """図のライブラリを読み込む間は、図の位置に読み込めない旨も原文も出さない（正常系）。"""
    # 準備・実行
    panel, _ = _diagram_held(page, write_preview, make_item)
    # 検証
    expect(panel.locator(".md div.mermaid")).to_have_count(1)
    expect(panel.locator(".md div.mermaid")).to_be_empty()
    expect(panel.locator(".md .dg-raw")).to_be_hidden()
    expect(panel.get_by_text("この図は表示できませんでした。")).to_have_count(0)


def test_body_when_diagram_library_late(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """図のライブラリを読み込む間に開いた目次とツールチップは、図が描かれた後も開いたままにする（正常系）。"""
    # 準備
    panel, held = _diagram_held(page, write_preview, make_item)
    panel.locator("aside.mdmark-side-toc").get_by_role("button", name="目次を表示").click()
    link = panel.get_by_role("navigation", name="右側の目次").get_by_role("link", name="保存先")
    expect(link).to_be_visible()
    # 目次が本文に重なる幅のため、カーソルではなくフォーカスで開く
    panel.locator(".md a.term").focus()
    tip = page.locator("[popover]:popover-open")
    expect(tip).to_contain_text("記録を置く場所")
    # 実行
    held.release()
    # 検証
    expect(panel.locator(".md div.mermaid svg")).to_be_visible(timeout=DIAGRAM_TIMEOUT_MS)
    wait_tip_kept(page)
    expect(link).to_be_visible()
    expect(tip).to_contain_text("記録を置く場所")


def test_body_when_diagram_library_timed_out(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """図のライブラリのみが待ちの上限を超えると、描いた本文を残して図の位置に名前と原文を出し、後から届いても変えない（異常系）。"""
    # 準備
    page.clock.install()
    panel, held = _diagram_held(page, write_preview, make_item)
    note = panel.locator(".md").get_by_text("読み込めなかったライブラリ: mermaid")
    raw = panel.locator(".md div.mermaid .dg-raw")
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証
    expect(note).to_be_visible()
    expect(raw).to_contain_text("flowchart LR")
    expect(panel.get_by_role("heading", name="保存先")).to_be_visible()
    # 実行（上限を超えた後に届く）
    held.release()
    wait_script_drawn(page, "mermaid")
    # 検証
    expect(note).to_be_visible()
    expect(raw).to_be_visible()
    expect(panel.locator(".md div.mermaid svg")).to_have_count(0)


def _open_mdmark_held(page: Page, write_preview: WritePreview, make_item: MakeItem) -> tuple[Locator, HeldLibrary]:
    """mdmark の読み込みを止めて、2 件の資料の 1 件目を開いた詳細パネルを返却する。"""
    url = write_preview(
        make_item("A-1", title="1 件目の資料", status="確認中", body="../docs/A-1.mark.md"),
        make_item("A-2", title="2 件目の資料", status="確認中", body="../docs/A-2.mark.md"),
        bodies={"A-1.mark.md": "# 目的\n\n1 件目の本文\n", "A-2.mark.md": "# 目的\n\n2 件目の本文\n"},
    )
    held = hold_library(page, MDMARK_URL)
    open_spa(page, url, "?tab=docs&view=table&id=A-1")
    held.wait_requested()
    return _panel(page), held


def test_body_loading_visible_when_library_late(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """mdmark を読み込む間は、1 秒以上で読み込み中、10 秒以上で時間がかかっている旨を出し、読み込みを終えると本文に替える（正常系）。"""
    # 準備
    watch = watch_loading(page)
    page.clock.install()
    panel, held = _open_mdmark_held(page, write_preview, make_item)
    # 検証（1 秒以上）
    expect(panel.get_by_role("status").filter(has_text=LOADING_TEXT)).to_be_visible()
    # 実行
    page.clock.fast_forward(9000)
    # 検証（10 秒以上。1 秒未満で文言が無いことは、記録した経過時間で確認する）
    expect(panel.get_by_role("status").filter(has_text=SLOW_TEXT)).to_be_visible()
    assert watch.texts()[-2:] == [LOADING_TEXT, SLOW_TEXT]
    assert watch.unexpected() == []
    # 実行
    held.release()
    # 検証
    expect(panel.locator(".md")).to_contain_text("1 件目の本文", timeout=LIBRARY_DRAWN_MS)
    expect(panel.locator("[data-library-loading]")).to_have_count(0)


def test_body_loading_visible_when_item_switched(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """mdmark を待つ間に別の資料を開いても、1 秒を数え直さずに読み込み中の表示を出す（正常系）。"""
    # 準備
    watch = watch_loading(page)
    panel, _ = _open_mdmark_held(page, write_preview, make_item)
    loading = panel.get_by_role("status").filter(has_text=LOADING_TEXT)
    expect(loading).to_be_visible()
    watch.clear()
    # 実行
    page.locator("main button[data-id='A-2']").click()
    # 検証
    expect(panel.get_by_role("heading", name="2 件目の資料")).to_be_visible()
    expect(loading).to_be_visible()
    assert watch.texts()[:1] == [LOADING_TEXT]


@pytest.mark.parametrize(
    ("body", "file"),
    [
        pytest.param("見出しの無い本文", "A-1.mark.md", id="no_heading"),
        pytest.param("<h2>HTML の見出し</h2><p>本文</p>", "A-1.html", id="html"),
    ],
)
def test_side_toc_when_hidden(write_preview: WritePreview, make_item: MakeItem, page: Page, body: str, file: str) -> None:
    """見出しの無い本文と HTML の本文では右側の目次を出さない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="目次の無い資料", status="確認中", body=f"../docs/{file}"),
        bodies={file: body},
    )
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(panel.get_by_text("目次の無い資料").first).to_be_visible()
    expect(panel.get_by_role("navigation", name="右側の目次")).to_have_count(0)


# ファイルツリーと mermaid の図を持つ本文
TREE_BODY = "# 構成\n\n```tree\ndocs/\n├── A-1.mark.md\n└── parts/\n    └── overview.mark.md\n```\n\n```mermaid\nflowchart LR\n  A --> B\n```\n"

# 本文の区画のスクロールの範囲より長い本文（見出し 12 個）
LONG_TOC_BODY = "\n".join(f"## 見出し {number}\n\n{'本文の段落です。' * 40}\n" for number in range(1, 13))

# 本文の区画を中ほどまでスクロールする
SCROLL_MAIN_TO_MIDDLE = "() => { const main = document.querySelector('main#main'); main.scrollTop = (main.scrollHeight - main.clientHeight) / 2; }"

# 要素の中心の位置で一番上にある要素が、その要素自身（か子孫）か
HIT_SELF_SCRIPT = "(element) => { const r = element.getBoundingClientRect(); const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return hit !== null && element.contains(hit); }"


def test_draws_file_tree(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """ファイルツリーは mdmark のファイルツリーのまま描き、図として描かず、本文の箇条書きの黒丸を付けない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="構成の資料", status="確認中", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": TREE_BODY})
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    # 検証
    expect(panel.locator(".mdmark-tree")).to_have_count(1)
    expect(panel.locator(".mermaid svg")).to_have_count(1, timeout=20_000)
    expect(panel.get_by_text("この図は表示できませんでした")).to_have_count(0)
    expect(panel.locator(".mdmark-tree li").first).to_have_css("list-style-type", "none")


def test_side_toc_when_long_body(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """長い本文を中ほどまでスクロールしても、右側の目次は本文の列の中にあり、パネルの下端の「レビューに追加」を塞がない（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="長い資料", status="確認中", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": LONG_TOC_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = _panel(page)
    toc = panel.locator("aside.mdmark-side-toc")
    toc.get_by_role("button", name="目次を表示").click()
    # 実行
    page.evaluate(SCROLL_MAIN_TO_MIDDLE)
    add = panel.get_by_role("button", name="レビューに追加")
    # 検証
    body = panel.get_by_role("region", name="詳細の本文").bounding_box()
    assert body is not None
    toc_box = panel.get_by_role("navigation", name="右側の目次").bounding_box()
    assert toc_box is not None
    assert body is not None
    assert toc_box is not None
    assert toc_box["x"] + toc_box["width"] <= body["x"] + body["width"] + 1
    expect(add).to_be_in_viewport()
    assert cast("object", add.evaluate(HIT_SELF_SCRIPT)) is True


def test_body_diff_rendered_fold(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """「描いた結果」の本文の差分は見出しに開閉の矢印を置き、開いた状態で描き、「原文の差分」には置かない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = str(root)
    before = "## 目的\n\n話し合いの記録を残す。\n\n## 保存先\n\nワークスペースのフォルダ。\n"
    after = "## 目的\n\n話し合いの記録を短くまとめる。\n\n## 保存先\n\nワークスペースのフォルダ。\n"
    call_or_write(call_tool, "add", workspace=workspace, kind="docs", item={"title": "折りたたむ資料", "doc_type": "図", "status": "下書き", "body_markdown": before})
    call_or_write(call_tool, "commit", workspace=workspace, summary="足す")
    call_or_write(call_tool, "update", workspace=workspace, id="A-1", item={"body_markdown": after})
    call_or_write(call_tool, "commit", workspace=workspace, summary="書き換える")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    # 実行
    panel = _diff(page, str(served.data["url"]), "V-2", item="A-1", tab="docs")
    # 検証（描いた結果）
    folds = panel.locator(".md button.md-fold")
    expect(folds).to_have_count(2)
    expect(folds.nth(0)).to_have_attribute("aria-expanded", "true")
    expect(panel.locator(".md .mdmark-diff-block").first).to_be_visible()
    # 実行
    folds.nth(1).click()
    # 検証（畳んでも変更の色は残る）
    expect(folds.nth(1)).to_have_attribute("aria-expanded", "false")
    expect(panel.locator(".md .mdmark-diff-block").first).to_be_visible()
    # 実行（原文の差分）
    panel.get_by_role("button", name="原文の差分").click()
    # 検証
    expect(panel.locator(".mdmark-diff-line").first).to_be_visible()
    expect(panel.locator(".md button.md-fold")).to_have_count(0)


# ─── 本文の状態の保持 ───


@pytest.mark.parametrize("width", [pytest.param(1280, id="w1280"), pytest.param(390, id="w390")])
def test_body_state_when_reloaded(page: Page, write_preview: WritePreview, make_item: MakeItem, width: int) -> None:
    """本文の表・タブ・`details`・セクションの変えた状態を、画面の幅によらず再読み込みの後も保つ（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 844})
    url = write_preview(make_item("A-1"), make_item("A-2"), bodies={"A-1.mark.md": stateful_body("A-2")})
    open_spa(page, url, "?tab=docs&id=A-1")
    assert_initial_state(_panel(page))
    # 実行
    change_state(_panel(page))
    assert_changed_state(_panel(page))
    page.reload()
    # 検証
    assert_changed_state(_panel(page))


def test_body_state_when_fullscreen(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """本文の変えた状態を、詳細の全画面と行き来しても保つ（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), make_item("A-2"), bodies={"A-1.mark.md": stateful_body("A-2")})
    open_spa(page, url, "?tab=docs&id=A-1")
    assert_initial_state(_panel(page))
    change_state(_panel(page))
    # 実行（全画面にする）
    _panel(page).get_by_role("button", name="全画面表示").click()
    dialog = page.get_by_role("dialog", name="A-1の題")
    # 検証
    assert_changed_state(dialog)
    # 実行（元の大きさに戻す）
    dialog.get_by_role("button", name="元の大きさに戻す").click()
    # 検証
    assert_changed_state(_panel(page))


# ─── 一覧の並びの前後・詳細の履歴・値の欄のリンク（#148・#364・#688） ───


def _ordered_tasks(make_item: MakeItem) -> tuple[dict[str, object], ...]:
    """同じ状態の 3 件のタスクを返却する（ボードの列の並びは連番の順）。"""
    return tuple(make_item(f"T-{number}", title=f"{number} 件目のタスク") for number in (1, 2, 3))


def _open_from_board(page: Page, url: str, item_id: str) -> Locator:
    """タスクのボードを開き、カードを押して詳細パネルを開く。"""
    open_spa(page, url, "?tab=tasks")
    page.locator(f"li.mdmark-view-card[data-key='{item_id}']").click()
    panel = page.get_by_role("complementary", name="詳細")
    expect(page).to_have_url(re.compile(rf"id={item_id}"))
    return panel


def test_sibling_nav_from_list(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """一覧から開いた項目は見出しの戻る・進むの左に「{何件目} / {件数}」と前後のボタンを出し、ボタンで並びの前後へ移る（正常系）。"""
    # 準備
    panel = _open_from_board(page, write_preview(*_ordered_tasks(make_item)), "T-2")
    nav = panel.get_by_role("group", name="一覧の並び")
    # 検証
    expect(nav).to_have_text("2 / 3")
    assert cast("object", nav.evaluate("(nav) => Boolean(nav.compareDocumentPosition(document.querySelector('[aria-label=\"前の項目へ戻る\"]')) & Node.DOCUMENT_POSITION_FOLLOWING)"))
    # 実行
    nav.get_by_role("button", name="一覧の次の項目").click()
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-3"))
    expect(nav).to_have_text("3 / 3")
    expect(nav.get_by_role("button", name="一覧の次の項目")).to_be_disabled()


def test_sibling_nav_keys(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """`j` で次、`k` で前の項目へ移る。入力欄の中の `j` では移らず、ボタンは `aria-keyshortcuts` とツールチップにキーを持つ（正常系）。"""
    # 準備
    panel = _open_from_board(page, write_preview(*_ordered_tasks(make_item)), "T-2")
    nav = panel.get_by_role("group", name="一覧の並び")
    expect(nav.get_by_role("button", name="一覧の次の項目")).to_have_attribute("aria-keyshortcuts", "j")
    expect(nav.get_by_role("button", name="一覧の前の項目")).to_have_attribute("data-tooltip", "一覧の前の項目（K）")
    # 実行
    page.locator("body").press("j")
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-3"))
    # 実行
    page.locator("body").press("k")
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-2"))
    # 実行（入力欄の中）
    panel.get_by_role("textbox").first.press("j")
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-2"))


def test_sibling_nav_off_by_setting(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示の設定で「1 文字のショートカットを使用する」をオフにすると、`j`・`k` で移らずボタンはキーを持たない（正常系）。"""
    # 準備
    url = write_preview(*_ordered_tasks(make_item))
    open_spa(page, url, "?tab=tasks&panel=display")
    page.get_by_role("checkbox", name="1 文字のショートカットを使用する").uncheck()
    panel = _open_from_board(page, url, "T-2")
    nav = panel.get_by_role("group", name="一覧の並び")
    # 実行
    page.locator("body").press("j")
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-2"))
    expect(nav.get_by_role("button", name="一覧の次の項目")).not_to_have_attribute("aria-keyshortcuts", re.compile(".+"))


def test_sibling_nav_hidden_when_opened_by_url(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """URL で直接開いた項目（一覧から開いたマーカーが無い）は、一覧の並びの前後を出さない（正常系）。"""
    # 準備・実行
    open_spa(page, write_preview(*_ordered_tasks(make_item)), "?tab=tasks&id=T-2")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(panel.get_by_role("heading").first).to_be_visible()
    expect(panel.get_by_role("group", name="一覧の並び")).to_have_count(0)


def test_back_skips_sort(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細の「前の項目へ戻る」は、間にした並べ替えを飛ばして前の項目へ戻り、今の並べ替えを残す（正常系）。"""
    # 準備
    url = write_preview(*_ordered_tasks(make_item))
    panel = _open_from_board(page, url, "T-1")
    page.get_by_role("group", name="並べ替え").get_by_role("button", name="作成日時").click()
    expect(page).to_have_url(re.compile(r"sort=-created"))
    page.locator("li.mdmark-view-card[data-key='T-3']").click()
    expect(page).to_have_url(re.compile(r"id=T-3"))
    # 実行
    panel.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-1"))
    expect(page).to_have_url(re.compile(r"sort=-created"))
    expect(panel.get_by_role("button", name="前の項目へ戻る")).to_be_disabled()


def test_tab_switch_replaces_history(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タブのバーで画面を移っても履歴は増えない（正常系）。"""
    # 準備
    _open_from_board(page, write_preview(*_ordered_tasks(make_item), make_item("D-1")), "T-1")
    before = cast("object", page.evaluate("history.length"))
    # 実行
    page.get_by_role("link", name=re.compile("検討事項")).click()
    # 検証
    expect(page).to_have_url(re.compile(r"tab=decisions"))
    assert cast("object", page.evaluate("history.length")) == before


def test_value_links(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """値の欄（背景）の中の項目の ID は本文と同じリンクになり、押すとその項目を開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", lead="D-2 の結論を待つ"), make_item("D-2", title="先に決める検討事項"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    lead = page.get_by_role("complementary", name="詳細").locator("[data-key=lead]")
    # 実行
    lead.locator("[data-id='D-2']").click()
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-2"))


def test_title_id_links(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """タイトルの中の記録にある D-1 を本文のリンクと同じ #id= のリンクにし、D-99 は文字のまま、乗せるとツールチップを出し、押すと D-1 の詳細を開く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("D-2", title=LINKED_TITLE, status="未決定"))
    open_spa(page, url, "?tab=decisions&id=D-2")
    detail = page.get_by_role("complementary", name="詳細")
    link = detail.get_by_role("heading", level=2).get_by_role("link", name="D-1", exact=True)
    # 実行
    link.hover()
    # 検証
    expect(link).to_have_attribute("href", "#id=D-1")
    expect(detail.get_by_role("link", name="D-99", exact=True)).to_have_count(0)
    assert_tip(page)
    link.click()
    expect(page).to_have_url(re.compile(r"id=D-1(&|$)"))


def test_related_title_id_links(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """関係する項目のタイトルの中の記録にある D-1 をリンクにする（正常系）。"""
    # 準備・実行
    url = write_preview(
        make_item("D-1", title=TARGET_TITLE, status="未決定"),
        make_item("D-2", title=LINKED_TITLE, status="未決定"),
        make_item("D-3", title="続きの検討", status="未決定", related=[{"to": "D-2", "type": "depends_on"}]),
    )
    open_spa(page, url, "?tab=decisions&id=D-3")
    detail = page.get_by_role("complementary", name="詳細")
    _header_tab(detail, "関連").click()
    # 検証
    expect(detail.get_by_role("region", name="詳細の本文").get_by_role("link", name="D-1", exact=True)).to_have_attribute("href", "#id=D-1")


def _touch_page(browser: Browser) -> Page:
    """指で操作するスマホ（幅 390px）のページを返却する。"""
    context = browser.new_context(has_touch=True, is_mobile=True, viewport=TOUCH_VIEWPORT)
    return context.new_page()


def test_id_link_touch_action(browser: Browser, write_preview: WritePreview, make_item: MakeItem) -> None:
    """指で本文の項目の ID のリンクを押すと、ツールチップを出さずに 1 回でその項目の詳細へ移る（正常系）。"""
    # 準備
    page = _touch_page(browser)
    panel = _linked(page, write_preview, make_item)
    # 実行
    panel.locator(".md a.idref").first.tap()
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-3"))
    expect(page.locator("[popover]:popover-open")).to_have_count(0)
    page.context.close()


def test_term_touch_action(browser: Browser, write_preview: WritePreview, make_item: MakeItem) -> None:
    """指で用語 1 件だけに一致したマーカーを押すと、1 回目はツールチップを出して移らず、出ている間の 2 回目で用語の詳細へ移る（正常系）。"""
    # 準備
    page = _touch_page(browser)
    panel = _linked(page, write_preview, make_item)
    mark = panel.locator(".md a.term", has_text="保存先").first
    tip = page.locator("[popover]:popover-open")
    # 並列の全件実行の負荷でも、マーカーが表示されて操作できるまで待ってから押す
    expect(mark).to_be_visible()
    expect(mark).to_be_enabled()
    # 実行（1 回目）
    mark.tap()
    # 検証（1 回目）
    expect(tip).to_contain_text("記録を置く場所")
    expect(page).to_have_url(re.compile(r"id=A-1"))
    expect(tip).to_be_visible()
    # 実行（2 回目）
    mark.tap()
    # 検証（2 回目）
    expect(page).to_have_url(re.compile(r"id=G-1"))
    page.context.close()


# ─── 案の選択 ───

# 案 A・B を持つ検討事項の案
CHOICE_OPTIONS = [{"key": "A", "content": "種類ごとに分ける"}, {"key": "B", "content": "1 つにまとめる"}]


@pytest.fixture
def choice_preview(write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment) -> tuple[str, Path]:
    """未決定の D-1・要見直しの D-2・案 A を採用した決定済みの D-3 と、D-1 へのコメント C-1 を持つワークスペースの配信の URL とフォルダを返却する。"""
    return write_review_preview(
        make_item("D-1", title="キーの分け方", status="未決定", options=CHOICE_OPTIONS),
        make_item("D-2", title="保存先", status="要見直し", options=[{**CHOICE_OPTIONS[0], "adopted": True}, CHOICE_OPTIONS[1]]),
        make_item("D-3", title="決めた問い", status="決定済み", options=[{**CHOICE_OPTIONS[0], "adopted": True}, CHOICE_OPTIONS[1]]),
        comments=(make_comment("C-1", target="D-1", body="案 B が気になる"),),
    )


@pytest.mark.parametrize(
    ("search", "shown"),
    [
        pytest.param("?tab=decisions&id=D-1", 2, id="undecided"),
        pytest.param("?tab=decisions&id=D-2", 2, id="needs_review"),
        pytest.param("?tab=decisions&id=D-3", 0, id="decided"),
    ],
)
def test_choice_visible(page: Page, choice_preview: tuple[str, Path], search: str, shown: int) -> None:
    """未決定・要見直しの検討事項の案のカードにだけ「選択」のトグルを出す（正常系）。"""
    # 準備・実行
    url, _ = choice_preview
    open_spa(page, url, search)
    # 検証
    expect(_panel(page).get_by_role("button", name=re.compile("^案 [AB] を選ぶ$"))).to_have_count(shown)


def test_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """「選択」のトグルを押すとレビュー中の案の選択として溜め、別の案を押すと書き換え、選んだ案をもう一度押すと削除する（正常系）。"""
    # 準備
    url, root = choice_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = _panel(page)
    # 実行（案 A を選ぶ）
    with page.expect_response(lambda response: "/api/comments" in response.url and response.request.method == "POST"):
        panel.get_by_role("button", name="案 A を選ぶ").click()
    # 検証
    chosen_toggle = panel.get_by_role("button", name="案 A を選んでいます（未送信）")
    expect(chosen_toggle).to_have_attribute("aria-pressed", "true")
    expect(panel.locator("[data-chosen]")).to_contain_text("種類ごとに分ける")
    chosen = [item for item in as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"]) if "choice" in as_dict(item)]
    assert [(as_dict(item)["target"], as_dict(item)["choice"]) for item in chosen] == [("D-1", {"key": "A"})]
    assert "body" not in as_dict(chosen[0])
    # 実行（案 B で選び直す）
    with page.expect_response(lambda response: "/api/comments/" in response.url and response.request.method == "PATCH"):
        panel.get_by_role("button", name="案 B を選ぶ").click()
    # 検証
    expect(panel.locator("[data-chosen]")).to_have_count(1)
    expect(panel.get_by_role("button", name="案 A を選ぶ")).to_have_attribute("aria-pressed", "false")
    rechosen = [item for item in as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"]) if "choice" in as_dict(item)]
    assert [(as_dict(item)["id"], as_dict(item)["choice"]) for item in rechosen] == [(as_dict(chosen[0])["id"], {"key": "B"})]
    # 実行（選んだ案をもう一度押して取り消す）
    with page.expect_response(lambda response: "/api/comments/" in response.url and response.request.method == "DELETE"):
        panel.get_by_role("button", name="案 B を選んでいます（未送信）").click()
    # 検証
    expect(panel.locator("[data-chosen]")).to_have_count(0)
    remaining = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))["items"])
    assert [item["id"] for item in remaining] == ["C-1"]


def test_choice_when_sent(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """送信済みの選択は実線の枠線で囲み、そのトグルを押せなくする（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="キーの分け方", status="未決定", options=CHOICE_OPTIONS, user_choice={"key": "B", "at": "2026-11-01T00:00:00+00:00"}))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    # 検証
    toggle = _panel(page).get_by_role("button", name="案 B を選んでいます（送信済み）")
    expect(toggle).to_be_disabled()
    expect(toggle).to_have_attribute("aria-pressed", "true")
    expect(_panel(page).locator("[data-chosen]")).to_have_css("outline-style", "solid")
    expect(_panel(page).get_by_role("button", name="案 A を選ぶ")).to_be_enabled()


def test_choice_constraints(page: Page, choice_preview: tuple[str, Path]) -> None:
    """幅 390px でも「選択」のトグルの押す領域が縦横 24px 以上ある（正常系）。"""
    # 準備
    url, _ = choice_preview
    page.set_viewport_size({"width": 390, "height": 844})
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    box = _panel(page).get_by_role("button", name="案 A を選ぶ").bounding_box()
    assert box is not None
    # 検証
    assert box is not None
    assert (box["width"] >= 24, box["height"] >= 24) == (True, True)


def test_review_comments_when_choice(page: Page, choice_preview: tuple[str, Path]) -> None:
    """レビュー中のコメントは案の選択を除いて並べ、件数にも数えない（正常系）。"""
    # 準備
    url, _ = choice_preview
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = _panel(page)
    panel.get_by_role("button", name="案 B を選ぶ").click()
    expect(panel.locator("[data-chosen]")).to_have_count(1)
    # 実行
    _header_tab(panel, "コメント").click()
    # 検証
    assert cast("object", _comments(page).evaluate_all("rows => rows.map(r => r.dataset.comment)")) == ["C-1"]


def test_comment_count_badges(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_comment: MakeComment) -> None:
    """見出しのコメントのボタンに、その項目へ向けた利用者のレビュー中の書き込み（新規スレッドと返信）の件数のバッジを出す。送信済みのスレッドは数えず、件数の無い項目には出さない（正常系）。"""
    # 準備（D-1 へのオープンとクローズのスレッド・D-1 への新規スレッド・TH-1 への返信・D-2 へのスレッド）
    reply = make_comment("C-2", body="返信", thread="TH-1")
    del reply["target"]
    url, _ = write_review_preview(
        make_item("D-1", title="記録の形", status="未決定"),
        make_item("D-2", title="画面の幅", status="保留"),
        comments=(make_comment("C-1", target="D-1", body="新規のスレッド"), reply),
        threads=(
            make_thread("TH-1", target="D-1"),
            make_thread("TH-2", target="D-1", status="closed"),
            make_thread("TH-3", target="D-2"),
        ),
    )
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = _panel(page)
    # 検証（D-1 は新規スレッドと返信の 2 件）
    expect(_header_tab(panel, "コメント（2 件）")).to_be_visible()
    expect(_header_tab(panel, "コメント（2 件）")).to_contain_text("2")
    # 実行・検証（D-2 は送信済みのスレッドだけで、バッジを出さない）
    open_spa(page, url, "?tab=decisions&id=D-2")
    expect(_panel(page).get_by_role("group", name="詳細の表示").get_by_role("button", name="コメント", exact=True)).to_be_visible()

def test_favorite_star(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """見出しの「編集する」の左の星で開いている項目を登録・解除し、詳細パネルを閉じない（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="星の項目", status="未決定"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    star = panel.get_by_role("button", name="星の項目をお気に入りに登録")
    edit = panel.get_by_role("button", name="編集する")
    # 検証（位置）
    expect(star).to_have_attribute("aria-pressed", "false")
    star_box = star.bounding_box()
    edit_box = edit.bounding_box()
    assert star_box is not None
    assert edit_box is not None
    assert star_box["x"] < edit_box["x"]
    # 実行（登録）
    with page.expect_response("**/api/favorites"):
        star.click()
    # 検証
    expect(star).to_have_attribute("aria-pressed", "true")
    expect(panel).to_be_visible()
    expect(page.locator("[data-card='D-1'] [data-favorite]")).to_have_attribute("aria-pressed", "true")
    # 実行（解除）
    with page.expect_response("**/api/favorites"):
        star.click()
    # 検証
    expect(star).to_have_attribute("aria-pressed", "false")


@pytest.mark.parametrize(
    ("search", "settings", "title"),
    [
        pytest.param("?tab=decisions&id=A-3", None, LOCATE_NAME, id="enabled"),
        pytest.param("?tab=decisions&id=A-3", {"display": {"visible_kinds": ["decisions", "tasks"]}}, "表示しない種類のため、一覧で場所を表示できません。", id="hidden"),
        pytest.param("?tab=docs&f.status=%E5%AE%8C%E6%88%90&id=A-3", None, "絞り込みで一覧から除外されているため、一覧で場所を表示できません。", id="filtered"),
    ],
)
def test_locate_button(
    page: Page,
    write_preview: WritePreview,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    search: str,
    settings: dict[str, object] | None,
    title: str,
) -> None:
    """見出しの「一覧で場所を表示する」は切り替えの後・星の前に出て、押せないときは aria-disabled と理由のツールチップを持つ（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"), make_item("A-3", status="下書き"), settings=None if settings is None else {**valid_settings, **settings})
    # 実行
    open_spa(page, url, search)
    panel = page.get_by_role("complementary", name="詳細")
    button = panel.get_by_role("button", name=LOCATE_NAME)
    # 検証
    expect(button).to_have_attribute("data-tooltip", title)
    if title == LOCATE_NAME:
        expect(button).not_to_have_attribute("aria-disabled", "true")
        expect(button).to_have_accessible_description("")
    else:
        expect(button).to_have_attribute("aria-disabled", "true")
        expect(button).to_have_accessible_description(title)
        # aria-disabled のボタンは操作できる状態を待たずに押す
        button.click(force=True)
        expect(page).to_have_url(re.compile(re.escape(search.split("&")[0])))
    star = panel.get_by_role("button", name=re.compile("お気に入りに登録"))
    assert cast("object", button.evaluate("(b, s) => Boolean(b.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING)", star.element_handle()))


def test_locate_button_hidden_when_full_or_editing(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細の全画面と編集の表示では「一覧で場所を表示する」を出さない（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel.get_by_role("button", name=LOCATE_NAME)).to_be_visible()
    # 実行
    panel.get_by_role("button", name="編集する").click()
    # 検証
    expect(panel.get_by_role("button", name=LOCATE_NAME)).to_have_count(0)
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1&full=1")
    # 検証
    expect(page.get_by_role("button", name=LOCATE_NAME)).to_have_count(0)


def test_locate_focus_kept_when_narrow(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細パネルが一覧を覆う幅では、「一覧で場所を表示する」を押してもフォーカスをボタンに残し、一覧の並びの前後を出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 800, "height": 844})
    url = write_preview(make_item("D-1"), make_item("D-2"))
    open_spa(page, url, "?tab=decisions&view=table&id=D-2")
    button = _panel(page).get_by_role("button", name=LOCATE_NAME)
    # 実行
    button.click()
    # 検証
    expect(_panel(page).get_by_role("group", name="一覧の並び")).to_have_text("2 / 2")
    expect(button).to_be_focused()


def test_row_keys_not_affected_by_setting(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """表示の設定で「1 文字のショートカットを使用する」をオフにしても、一覧の行にフォーカスがある間の ↓ で次の項目へ移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(make_item("D-1"), make_item("D-2"))
    open_spa(page, url, "?tab=decisions&view=table&panel=display")
    page.get_by_role("checkbox", name="1 文字のショートカットを使用する").uncheck()
    open_spa(page, url, "?tab=decisions&view=table&id=D-1")
    _panel(page).get_by_role("button", name=LOCATE_NAME).click()
    expect(located_row(page, "D-1")).to_be_focused()
    # 実行（`j` では移らない）
    page.keyboard.press("j")
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-1"))
    # 実行
    page.keyboard.press("ArrowDown")
    # 検証
    expect(page).to_have_url(re.compile(r"id=D-2"))
    expect(located_row(page, "D-2")).to_be_focused()


# ─── 外部の資料 ───

# 外部の資料の本文を取得できないときの文言
EXTERNAL_MISSING_TEXT = "配信元のブランチにこの文書がありません。本文を表示できません。"
EXTERNAL_UNREACHABLE_TEXT = "配信元につながらないため、本文を表示できません。配信元のサーバーが動いているか確認して、再試行してください。"
EXTERNAL_CONVERSION_FAILED_TEXT = "配信元で本文を変換できませんでした。配信元の変換のスクリプトを修正すると表示できます。"
EXTERNAL_NO_BODY_TEXT = "配信元からこの文書の本文を取得できませんでした。配信元の設定で、この文書の種類の変換を確認してください。"

# 変換の失敗の理由の最大の高さに収まらない長さの理由
LONG_CONVERTER_ERROR = "台本の変換に失敗しました。" * 200


def test_external_badge_visible(page: Page, write_external_preview: WriteExternalPreview, make_item: _MakeItem) -> None:
    """外部の資料であることと配信元 / ブランチを示す札を、開いた資料が `external` を持つときだけ出す（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1"), make_item("A-2"), bodies={"A-2.mark.md": "資料の本文\n"})
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    external = _panel(page).locator("[data-key=external]")
    # 検証
    expect(external).to_contain_text("外部")
    expect(external).to_contain_text("ext / develop")
    open_spa(page, url, "?tab=docs&id=A-2")
    expect(_panel(page).locator("[data-key=external]")).to_have_count(0)


def test_external_path_visible(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """外部の資料の札の下に、配信元の直下からの文書のパスを出す（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1"))
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).locator("[data-key=external]").get_by_text(EXT_DOC_PATH, exact=True)).to_be_visible()


def test_uncommittable_reason_visible(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """直コミットできない外部の資料にだけ、AI が修正できない理由を出す（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", ref=FEATURE), external_item("A-2", EXT_HTML_PATH))
    # 実行（可否の確認は本文の表示の後に終わる）
    with page.expect_response("**/api/external-docs/A-1/commit-check"):
        open_spa(page, url, "?tab=docs&id=A-1")
    note = _panel(page).get_by_role("note")
    # 検証
    expect(note).to_contain_text("AI はこの資料を修正できません。")
    expect(note).to_contain_text(FEATURE)
    with page.expect_response("**/api/external-docs/A-2/commit-check"):
        open_spa(page, url, "?tab=docs&id=A-2")
    expect(_panel(page).get_by_role("note")).to_have_count(0)


@pytest.mark.parametrize(
    ("path", "start_pi", "text"),
    [
        pytest.param("content/scripts/none.mark.md", True, EXTERNAL_MISSING_TEXT, id="missing"),
        pytest.param(EXT_DOC_PATH, False, EXTERNAL_UNREACHABLE_TEXT, id="unreachable"),
        pytest.param(EXT_DATA_PATH, True, EXTERNAL_NO_BODY_TEXT, id="no_body"),
    ],
)
def test_external_unavailable_visible(
    page: Page, write_external_preview: WriteExternalPreview, path: str, *, start_pi: bool, text: str
) -> None:
    """外部の資料の本文を取得できないときは、文書が無いとき・配信元につながらないとき・本文を持たないときで分けた文言を出し、本文と変換の失敗の理由を出さない（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", path), start_pi=start_pi)
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("alert")).to_have_text(re.compile(re.escape(text)))
    expect(_panel(page).get_by_role("region", name="詳細の本文")).not_to_contain_text("最初の台詞")
    expect(_panel(page).get_by_role("region", name="変換の失敗の理由")).to_have_count(0)


def test_external_conversion_error_keyboard_scroll(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """配信元の変換が失敗した資料は、専用の文言と失敗の理由を出し、高さに収まらない理由へ Tab で移ってキーボードで末尾までスクロールでき、axe の `scrollable-region-focusable` に該当しない（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", EXT_PROMPT_PATH), converter_error=LONG_CONVERTER_ERROR)
    open_spa(page, url, "?tab=docs&id=A-1")
    alert = _panel(page).get_by_role("alert")
    expect(alert).to_contain_text(EXTERNAL_CONVERSION_FAILED_TEXT)
    reason = alert.get_by_role("region", name="変換の失敗の理由")
    expect(reason).to_contain_text(LONG_CONVERTER_ERROR)
    _panel(page).get_by_role("region", name="詳細の本文").focus()
    # 実行
    tab_to(page, reason)
    # 検証
    assert_focus_outline_inside(reason)
    assert_scrolls_to_end(page, reason)
    assert axe_rule_results(page, "pre[aria-label='変換の失敗の理由']", SCROLLABLE_REGION_RULE)["violations"] == []


@pytest.mark.parametrize(
    ("path", "start_pi", "count"),
    [
        pytest.param("content/scripts/none.mark.md", True, 0, id="missing"),
        pytest.param(EXT_DOC_PATH, False, 1, id="unreachable"),
    ],
)
def test_retry_visible(
    page: Page, write_external_preview: WriteExternalPreview, path: str, *, start_pi: bool, count: int
) -> None:
    """「再試行」は配信元につながらないときだけ出す（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", path), start_pi=start_pi)
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("alert")).to_be_visible()
    expect(_panel(page).get_by_role("button", name="再試行")).to_have_count(count)


def test_retry_action(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """「再試行」は記録の取得をもう一度呼び、配信元が戻っていれば本文を出す（正常系）。"""
    # 準備
    url, world = write_external_preview(external_item("A-1"), start_pi=False)
    open_spa(page, url, "?tab=docs&id=A-1")
    expect(_panel(page).get_by_role("button", name="再試行")).to_be_visible()
    world.start_project_index()
    # 実行
    _panel(page).get_by_role("button", name="再試行").click()
    # 検証
    expect(_panel(page).get_by_role("region", name="詳細の本文")).to_contain_text("最初の台詞")
    expect(_panel(page).get_by_role("alert")).to_have_count(0)


def test_external_html_body_visible(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """`external.path` が `.html` で終わる外部の資料は、配信元から取得した本文を HTML の本文の枠で描く（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", EXT_HTML_PATH))
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).frame_locator("iframe.html-frame").get_by_text("HTML の台詞")).to_be_visible()


def test_external_markdown_body_text(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """Markdown の外部の資料は、配信元の develop の本文を描く（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1"))
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).get_by_role("region", name="詳細の本文")).to_contain_text("最初の台詞")


def test_edit_button_hidden_when_external(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """外部の資料には「編集する」を出さない（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1"))
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(_panel(page).locator("[data-key=external]")).to_be_visible()
    expect(page.get_by_role("button", name="編集する")).to_have_count(0)


def test_close_tooltip(page: Page, spa_preview: str) -> None:
    """見出しの閉じるボタンのツールチップは「閉じる（Esc）」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    # 検証
    expect(_panel(page).get_by_role("button", name="詳細を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")


def test_escape_closes(page: Page, spa_preview: str) -> None:
    """詳細パネルのみを開いている間、フォーカスが閉じるボタンにあれば Esc でパネルを閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="詳細を閉じる").focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"id=D-1"))


def test_escape_when_focus_outside(page: Page, spa_preview: str) -> None:
    """フォーカスがパネルの外にあっても、詳細パネルのみを開いている間の Esc でパネルを閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("heading", level=2).first.wait_for()
    blur_focus(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"id=D-1"))


def test_escape_when_text_entry(page: Page, spa_preview: str) -> None:
    """詳細パネルの入力欄での Esc はフォーカスを外すのみで、次の Esc でパネルを閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    entry = _panel(page).get_by_role("textbox", name="D-1 へのコメント")
    entry.focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(entry).not_to_be_focused()
    expect(_panel(page)).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


def test_item_add_close_tooltip(page: Page, spa_preview: str) -> None:
    """項目を追加する入力の閉じるボタンのツールチップは「閉じる（Esc）」（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    # 実行
    page.get_by_role("button", name="タスクの項目を追加").click()
    # 検証
    adding = page.get_by_role("complementary", name="タスクを追加")
    expect(adding.get_by_role("button", name="追加の入力を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")


def test_item_add_escape_closes(page: Page, spa_preview: str) -> None:
    """項目を追加する入力の閉じるボタンにフォーカスがある間の Esc は、入力を閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="タスクの項目を追加").click()
    adding = page.get_by_role("complementary", name="タスクを追加")
    adding.get_by_role("button", name="追加の入力を閉じる").focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(adding).to_have_count(0)


def test_escape_when_left_panel_over(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """コメントの一覧が詳細パネルをグレーアウトしている間の Esc は一覧のみを閉じ、次の Esc で詳細パネルを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = spa_comments_preview
    open_spa(page, url, "?tab=decisions&id=D-1&panel=comments")
    comments = page.get_by_role("dialog", name="コメント")
    expect(comments).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(comments).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


@pytest.mark.parametrize(
    ("front", "closed", "kept"),
    [
        pytest.param("コメント", "コメント", "詳細", id="comments_front"),
        pytest.param("詳細", "詳細", "コメント", id="detail_front"),
    ],
)
def test_escape_when_both_pinned(page: Page, spa_comments_preview: tuple[str, Path], front: str, closed: str, kept: str) -> None:
    """ピン止めした一覧と詳細パネルを両方開いている間の Esc は、手前に出ている側のみを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = spa_comments_preview
    open_spa(page, url, "?tab=decisions&panel=comments")
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="ピン止めする（外側を押しても閉じない）").click()
    open_spa(page, url, "?tab=decisions&id=D-1&panel=comments")
    panels = {"コメント": page.get_by_role("dialog", name="コメント"), "詳細": _panel(page)}
    panels[front].get_by_role("heading", level=2).first.click()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(panels[closed]).to_have_count(0)
    expect(panels[kept]).to_be_visible()


def test_escape_when_narrow_left_panel(page: Page, spa_comments_preview: tuple[str, Path]) -> None:
    """幅 900px 以下でコメントの一覧を詳細パネルに重ねている間の Esc は、一覧のみを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    url, _ = spa_comments_preview
    open_spa(page, url, "?tab=decisions&id=D-1&panel=comments")
    comments = page.get_by_role("dialog", name="コメント")
    expect(comments).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(comments).to_have_count(0)
    expect(_panel(page)).to_be_visible()


@pytest.mark.parametrize("part", [pytest.param(part, id=name) for name, part in ESCAPE_PARTS.items()])
def test_escape_when_part_open(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, part: EscapePart) -> None:
    """詳細パネルの本文の部品を開いている間の Esc は部品のみを閉じ、次の Esc でパネルを閉じる（正常系）。"""
    # 準備
    open_escape_body(page, write_edit_preview, make_item, f"?tab=docs&id={ESCAPE_DOC_ID}")
    panel = _panel(page)
    panel.locator("a.term").first.wait_for()
    part.open(page, panel)
    expect(part.opened(page)).to_have_count(1)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(part.opened(page)).to_have_count(0)
    expect(panel).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(panel).to_have_count(0)


def test_escape_when_side_toc_open(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """幅 900px 以下で右側の目次を開いている間の Esc は目次のみを閉じ、パネルを閉じない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    open_escape_body(page, write_edit_preview, make_item, f"?tab=docs&id={ESCAPE_DOC_ID}")
    toc = _panel(page).locator("aside.mdmark-side-toc")
    toc.get_by_role("button", name="目次を表示").click()
    expect(_panel(page).locator("aside.mdmark-side-toc[data-open]")).to_have_count(1)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page).locator("aside.mdmark-side-toc[data-open]")).to_have_count(0)
    expect(_panel(page)).to_be_visible()


@pytest.mark.parametrize("focus", [pytest.param(False, id="body"), pytest.param(True, id="input")])
def test_escape_when_drawer_open(page: Page, spa_preview: str, *, focus: bool) -> None:
    """絞り込みのドロワーを開いている間の Esc は、フォーカスが入力欄にあってもドロワーのみを閉じ、詳細パネルを閉じない（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    page.get_by_role("button", name="絞り込み").click()
    drawer = page.get_by_role("dialog", name="絞り込み")
    expect(drawer).to_be_visible()
    blur_focus(page)
    focused = {False: page.locator("body"), True: drawer.get_by_role("searchbox", name="タイトル")}
    focused[focus].focus()
    expect(focused[focus]).to_be_focused()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(drawer).to_have_count(0)
    expect(_panel(page)).to_be_visible()


def test_escape_when_entry_focused(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """選んだ箇所のコメントの入口のボタンにフォーカスがある間の Esc は入口を閉じ、フォーカスを本文のスクロール領域へ移す（正常系）。"""
    # 準備
    open_escape_body(page, write_edit_preview, make_item, f"?tab=docs&id={ESCAPE_DOC_ID}")
    panel = _panel(page)
    panel.locator("a.term").first.wait_for()
    select_body_text(page, panel)
    entry = page.locator(".mdmark-comment-add:not([hidden])")
    entry.focus()
    expect(entry).to_be_focused()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(entry).to_have_count(0)
    expect(panel.get_by_role("region", name="詳細の本文")).to_be_focused()
    expect(panel).to_be_visible()


# Esc で閉じた後に、ツールチップが出ないことを確認するまで待つミリ秒（ホバーで出すまでの 500 ミリ秒を超える時間）
TOOLTIP_WAIT_MS = 1000


def _tooltip(page: Page) -> Locator:
    """出しているボタンのツールチップを返却する。"""
    return page.locator("[data-tooltip-layer]:popover-open")


def test_escape_twice_from_fullscreen(page: Page, spa_preview: str) -> None:
    """マウスで開いた全画面を Esc で閉じてもツールチップを出さず、次の Esc で詳細パネルを閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="全画面表示").click()
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog).to_be_visible()
    # 実行（ポインターは「全画面表示」の位置のまま）
    page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    page.wait_for_timeout(TOOLTIP_WAIT_MS)
    expect(_tooltip(page)).to_have_count(0)
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


@pytest.mark.parametrize(
    ("opener", "role", "name"),
    [
        pytest.param("保存待ち", "complementary", "保存待ちの編集", id="pending"),
        pytest.param("表示の設定", "dialog", "表示の設定", id="display_settings"),
        pytest.param("絞り込み", "dialog", "絞り込み", id="filter"),
    ],
)
def test_escape_twice_from_left_panel(
    page: Page,
    write_edit_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_edit: MakeEdit,
    opener: str,
    role: Literal["complementary", "dialog"],
    name: str,
) -> None:
    """左のパネルを Esc で閉じた後にツールチップを出さず、次の Esc で詳細パネルを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = write_edit_preview(make_item("D-1"), edits=(make_edit("E-1", target="settings", op="setting", key="summary", value="後の題名", before="前の題名"),))
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.get_by_role("banner").get_by_role("button", name=opener).click()
    left = page.get_by_role(role, name=name)
    expect(left).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(left).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    page.wait_for_timeout(TOOLTIP_WAIT_MS)
    expect(_tooltip(page)).to_have_count(0)
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_escape_from_fullscreen_opened_by_key(page: Page, spa_preview: str, key: str) -> None:
    """キーで全画面を開き、中のボタンへフォーカスが移ってもツールチップを出さず、1 回の Esc で全画面を閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    _panel(page).get_by_role("button", name="全画面表示").focus()
    page.keyboard.press(key)
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog.locator("button:focus")).to_have_count(1)
    expect(_tooltip(page)).to_have_count(0)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(_panel(page)).to_be_visible()


def test_escape_when_tooltip_shown(page: Page, spa_preview: str) -> None:
    """Tab で移ってツールチップを出したボタンでは、最初の Esc でツールチップのみを消し、次の Esc で詳細パネルを閉じる（正常系）。"""
    # 準備（Tab で次のボタンへ移ってから戻り、キーボードで移したフォーカスにする）
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    button = _panel(page).get_by_role("button", name="全画面表示")
    button.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    expect(button).to_be_focused()
    expect(_tooltip(page)).to_have_text("全画面表示")
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_tooltip(page)).to_have_count(0)
    expect(button).to_be_focused()
    expect(_panel(page)).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


@pytest.mark.parametrize(
    "selector",
    [
        pytest.param("tr[data-id='D-2'] button[data-id='D-2']", id="table_row"),
        pytest.param("aside [data-key=title] a", id="panel_title"),
    ],
)
def test_escape_when_id_tip_shown(page: Page, write_preview: WritePreview, make_item: MakeItem, selector: str) -> None:
    """Tab で移って ID のツールチップを出した表の行とタイトルのリンクでは、最初の Esc でツールチップのみを消し、次の Esc で詳細パネルを閉じる（正常系）。"""
    # 準備（Tab で次の要素へ移ってから戻り、キーボードで移したフォーカスにする）
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("D-2", title=LINKED_TITLE, status="未決定"))
    open_spa(page, url, "?tab=decisions&view=table&id=D-2")
    expect(_panel(page)).to_be_visible()
    host = page.locator(selector)
    host.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    expect(host).to_be_focused()
    assert_tip(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.locator(".term-tip")).to_have_count(0)
    expect(host).to_be_focused()
    expect(_panel(page)).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(_panel(page)).to_have_count(0)


def test_edit_body_dropped_when_other_row_edited(
    page: Page,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音していない行の書き換えている本文は、別の行の書き換えを始めた後と再読み込みした後に残さない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, _ = write_edit_workspace(start_voice_preview, fake.url, make_item, make_thread, make_comment, write_comments, "panel")
    open_edit_screen(page, url, "panel")
    open_edit(page, "panel", "C-1").locator("textarea").fill("捨てる文")
    # 実行（別の行の書き換えを始める）
    other = open_edit(page, "panel", "C-2")
    # 検証
    expect(edit_form(page, "panel", "C-1")).to_have_count(0)
    expect(open_edit(page, "panel", "C-1").locator("textarea")).to_have_value(FIRST_BODY)
    expect(other).to_have_count(0)
    # 実行（書き換えている途中で再読み込みする）
    edit_form(page, "panel", "C-1").locator("textarea").fill("捨てる文")
    open_edit_screen(page, url, "panel")
    # 検証
    expect(edit_row(page, "panel", "C-1")).to_contain_text(FIRST_BODY)
    expect(edit_form(page, "panel", "C-1")).to_have_count(0)


def test_header_tab_comments_when_recording_opened(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """録音していた入力欄を音声入力中の表示で開くと「コメント」のタブを選び、別の項目へ移ると「本文」に戻す（正常系）。"""
    # 準備（コメントの入力で録音し、別の項目を開く）
    fake = start_fake_transcriber("done")
    url, _ = start_voice_preview(fake.url, make_item("D-1"), make_item("D-2"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    start_recording(page.locator("form[data-id='D-1']"))
    page.locator("[data-card='D-2']").click()
    expect(_header_tab(_panel(page), "本文")).to_have_attribute("aria-pressed", "true")
    # 実行
    page.get_by_role("banner").get_by_role("button", name=RECORDING_NAME).click()
    # 検証
    expect(page).to_have_url(re.compile("id=D-1"))
    expect(_header_tab(_panel(page), "コメント")).to_have_attribute("aria-pressed", "true")
    # 実行（別の項目へ移る）
    page.locator("[data-card='D-2']").click()
    # 検証
    expect(page).to_have_url(re.compile("id=D-2"))
    expect(_header_tab(_panel(page), "本文")).to_have_attribute("aria-pressed", "true")


# ─── 長いタイトルとリンクの折り返し ───

# 詳細を開く画面の幅
WRAP_SIZES: list[ViewportSize] = [{"width": 1280, "height": 800}, {"width": 390, "height": 844}]

# 詳細パネルと詳細の全画面の、本文のスクロール領域の親と、URL に追加する search
WRAP_SCREENS = [
    pytest.param("aside[aria-label='詳細']", "", id="panel"),
    pytest.param("[role=dialog]", "&full=1", id="fullscreen"),
]


@pytest.mark.parametrize("size", WRAP_SIZES, ids=["w1280", "w390"])
@pytest.mark.parametrize(("area", "search"), WRAP_SCREENS)
def test_title_wraps(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize, area: str, search: str) -> None:
    """切れ目の無い長い URL を含むタイトルを幅で折り返して全文を出し、本文のスクロール領域に横スクロールを出さない（正常系）。"""
    # 準備・実行
    page.set_viewport_size(size)
    open_spa(page, write_preview(make_item("A-1", title=LONG_TITLE)), f"?tab=docs&id=A-1{search}")
    body = page.locator(area).get_by_role("region", name="詳細の本文")
    # 検証
    expect(body.locator("h2[data-key=title]")).to_have_text(LONG_TITLE)
    assert_text_wrapped(body, body.locator("h2[data-key=title]"))


@pytest.mark.parametrize("size", WRAP_SIZES, ids=["w1280", "w390"])
def test_title_wraps_when_withdrawn(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize) -> None:
    """取り下げた項目の長いタイトルも折り返し、取り下げの札を領域の中に出す（正常系）。"""
    # 準備・実行
    page.set_viewport_size(size)
    open_spa(page, write_preview(make_item("A-1", title=LONG_TITLE, withdrawn=True, reason="別の資料に統合した")), "?tab=docs&id=A-1")
    body = _panel(page).get_by_role("region", name="詳細の本文")
    # 検証
    expect(body.locator("h2[data-key=title]")).to_contain_text("取り下げ")
    assert_text_wrapped(body, body.locator("h2[data-key=title]"))


@pytest.mark.parametrize("size", WRAP_SIZES, ids=["w1280", "w390"])
def test_title_wraps_when_diff(page: Page, make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, size: ViewportSize) -> None:
    """差分の表示の間も、変更前と変更後の長いタイトルを折り返し、横スクロールを出さない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", title=f"前の{LONG_TITLE}"))
    updated = write_tool(call_tool, "update", workspace=str(root), id="A-1", item={"title": f"後の{LONG_TITLE}"})
    assert updated.is_error is False, updated.text
    committed = call_tool("commit", workspace=str(root), summary="題名を変える")
    assert committed.is_error is False, committed.text
    result = call_tool("preview_url", workspace=str(root))
    assert result.data is not None
    # 実行
    page.set_viewport_size(size)
    open_spa(page, str(result.data["url"]), "?tab=docs&id=A-1&diff=V-1")
    body = _panel(page).get_by_role("region", name="詳細の本文")
    title = body.locator("h2[data-key=title]")
    # 検証
    expect(title).to_contain_text("前の")
    expect(title).to_contain_text("後の")
    assert_text_wrapped(body, title)


@pytest.mark.parametrize("size", WRAP_SIZES, ids=["w1280", "w390"])
def test_title_wraps_when_new(page: Page, make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, size: ViewportSize) -> None:
    """差分の表示の間、追加された項目の長いタイトルも折り返し、新規の札を領域の中に出す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    added = write_tool(
        call_tool,
        "add",
        workspace=str(root),
        kind="decisions",
        item={"title": LONG_TITLE, "status": "未決定", "options": [{"key": "A", "content": "案 A"}]},
    )
    assert added.data is not None
    committed = call_tool("commit", workspace=str(root), summary="検討事項を追加する")
    assert committed.is_error is False, committed.text
    result = call_tool("preview_url", workspace=str(root))
    assert result.data is not None
    # 実行
    page.set_viewport_size(size)
    open_spa(page, str(result.data["url"]), f"?tab=decisions&id={added.data['id']}&diff=V-1")
    body = _panel(page).get_by_role("region", name="詳細の本文")
    title = body.locator("h2[data-key=title]")
    # 検証
    expect(title).to_contain_text(LONG_TITLE)
    expect(title).to_contain_text("新規")
    assert_text_wrapped(body, title)


@pytest.mark.parametrize("size", WRAP_SIZES, ids=["w1280", "w390"])
@pytest.mark.parametrize(("area", "search"), WRAP_SCREENS)
def test_link_wraps(page: Page, write_preview: WritePreview, make_item: MakeItem, size: ViewportSize, area: str, search: str) -> None:
    """「関連」のタブのリンクの長いタイトルを幅で折り返して全文を出し、アイコンを縮めない（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    links = [{"title": "短い題", "url": "https://example.com/short"}, {"title": LONG_TITLE, "url": "https://example.com/long"}]
    open_spa(page, write_preview(make_item("A-1", links=links)), f"?tab=docs&id=A-1{search}")
    screen = page.locator(area)
    # 実行
    screen.get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile("^関連")).click()
    # 検証
    body = screen.get_by_role("region", name="詳細の本文")
    expect(body.get_by_role("heading", name="リンク", exact=True)).to_be_visible()
    long_link = body.locator("a[href='https://example.com/long']")
    expect(long_link).to_have_text(LONG_TITLE)
    expect(long_link).to_have_attribute("target", "_blank")
    assert_text_wrapped(body, long_link)
    icon_width = "(link) => link.closest('li').querySelector('svg').getBoundingClientRect().width"
    assert cast("object", long_link.evaluate(icon_width)) == cast("object", body.locator("a[href='https://example.com/short']").evaluate(icon_width))


def test_link_hidden_when_none(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """`links` を持たない項目では、「リンク」の見出しを出さない（正常系）。"""
    # 準備
    open_spa(page, write_preview(make_item("A-1")), "?tab=docs&id=A-1")
    # 実行
    tab = _panel(page).get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile("^関連"))
    tab.click()
    # 検証
    expect(tab).to_have_attribute("aria-pressed", "true")
    expect(_panel(page).get_by_role("heading", name="リンク", exact=True)).to_have_count(0)


# ─── 一覧から開いた詳細パネルを閉じた後のフォーカス ───

# 一覧の表示形式と、資料 A-1 のフォーカスを受ける要素
LISTED_ITEMS = [
    pytest.param("table", "tr[data-id='A-1'] button[data-id='A-1']", id="table"),
    pytest.param("cards", "[data-card='A-1'] button[data-id='A-1']", id="cards"),
    pytest.param("board", "mdmark-view li[data-key='A-1']", id="board"),
]


@pytest.mark.parametrize("title", [pytest.param("保存先の調べ", id="no_id"), pytest.param("A-2 に続く調べ", id="with_id")])
@pytest.mark.parametrize(("view", "listed"), LISTED_ITEMS)
def test_focus_after_close(page: Page, write_preview: WritePreview, make_item: MakeItem, view: str, listed: str, title: str) -> None:
    """一覧から開いた詳細パネルを、閉じるボタンと Esc のどちらで閉じた後も、その項目の行・カードへフォーカスを戻し、ボタンと ID のツールチップを出さない（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("A-1", title=title), make_item("A-2", title="通知の調べ")), f"?tab=docs&view={view}")
    opener = page.locator(f"main {listed}")
    # 実行（閉じるボタン）
    opener.click()
    _panel(page).get_by_role("button", name="詳細を閉じる").click()
    page.mouse.move(0, 0)
    # 検証
    expect(_panel(page)).to_have_count(0)
    assert_focused_without_tooltip(page, opener)
    # 実行（Esc）
    page.keyboard.press("Enter")
    expect(_panel(page)).to_be_visible()
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    assert_focused_without_tooltip(page, opener)


def test_focus_after_close_when_moved(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細パネルの中のリンクで別の項目へ移ってから閉じた後は、閉じる時点で開いていた項目の行へフォーカスを移す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(make_item("T-1", related=[{"to": "T-2", "type": "depends_on"}]), make_item("T-2"))
    open_spa(page, url, "?tab=tasks&view=table")
    page.locator("tr[data-id='T-1'] button[data-id='T-1']").click()
    # 実行
    _panel(page).locator("button[data-id='T-2']").click()
    page.wait_for_url("**id=T-2**")
    _panel(page).get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page.locator("tr[data-id='T-2'] button[data-id='T-2']")).to_be_focused()


def test_focus_after_close_when_not_listed(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """後ろの一覧に無い項目の詳細パネルを閉じた後は、`main` へフォーカスを移す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    open_spa(page, write_preview(make_item("T-1"), make_item("A-1")), "?tab=tasks&view=table&id=A-1")
    # 実行
    _panel(page).get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    expect(page.get_by_role("main")).to_be_focused()


def test_body_scroll_id(page: Page, spa_preview: str) -> None:
    """本文のスクロール領域に、項目の ID と選んでいるタブを並べた識別子を付ける（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    panel = _panel(page)
    region = panel.get_by_role("region", name="詳細の本文")
    # 検証
    expect(region).to_have_attribute("data-scroll-restoration-id", "detail:D-1:main")
    # 実行（関連へ切り替える）
    _header_tab(panel, "関連").click()
    # 検証
    expect(region).to_have_attribute("data-scroll-restoration-id", "detail:D-1:related")
