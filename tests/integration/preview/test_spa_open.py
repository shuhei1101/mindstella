"""インターフェース定義『SPAを開く』の結合テスト。"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, cast, override
from urllib.parse import parse_qs, urlsplit

import pytest
import yaml
from playwright.sync_api import Browser, Locator, Page, Route, ViewportSize, expect
from preview_a11y_checks import axe_rule_results
from preview_body_scroll_helpers import (
    BODY_AREA,
    LONG_BODY,
    MAIN_AREA,
    SCROLLABLE_REGION_RULE,
    SETTLED_SCROLL_TOP_JS,
    assert_focus_outline_inside,
    assert_kept_at,
    assert_scrollable_at_top,
    assert_scrolls_to_end,
    open_settings_screen,
    scroll_area_to,
    tab_to,
    wait_area_position,
    wait_area_scrolled,
)
from preview_body_state_helpers import (
    CLOSED_MARKER,
    assert_changed_state,
    assert_initial_state,
    change_state,
    fold_button,
    stateful_body,
)
from preview_embedded_files_helpers import (
    CLIP_4S_MP4,
    CLIP_MP4,
    EMBEDDED_FILES_BODY,
    SHAPE_BODY,
    SHOT_PNG,
    put_embedded_files,
    put_shape_file,
    put_tall_files,
)
from preview_favorites_helpers import seed_favorites
from preview_fixture_types import (
    BODY_WITH_DIAGRAM,
    StartFakeTranscriber,
    StartVoicePreview,
    WritePreview,
    WriteReviewPreview,
)
from preview_focus_helpers import (
    CLOSE_WAYS,
    CloseWay,
    assert_focused_without_tooltip,
    close_left_layer,
    topbar_button,
)
from preview_heading_diff_helpers import (
    RANGE,
    RANGE_HEADINGS_AFTER,
    RANGE_HEADINGS_BEFORE,
    RANGE_TIMEOUT_MS,
    REMOVED_HEADING_AFTER,
    REMOVED_HEADING_BEFORE,
    assert_heading_at_top,
    assert_scrolled,
    build_heading_diff_workspace,
    heading_targets,
    range_view,
)
from preview_inert_helpers import (
    ESCAPE_WAIT_MS,
    FRONT_LAYERS,
    UNPIN_NAME,
    BehindPanel,
    EscapeCheck,
    FrontLayer,
    OpenedFocus,
    assert_escape_kept,
    assert_escape_left_back,
    assert_opened_focus,
    filter_drawer,
    open_behind_panel,
    open_front_layer,
    prepare_front_layer,
    side_panel,
    tabbed_regions,
)
from preview_library_helpers import (
    LIBRARY_DRAWN_MS,
    LIBRARY_TIMEOUT_MS,
    MDMARK_URL,
    MERMAID_URL,
    hold_library,
    wait_mdmark_drawn,
    wait_script_drawn,
)
from preview_list_scroll_helpers import BOARD_AREA, CARDS_AREA, TABLE_AREA
from preview_locate_helpers import LOCATE_NAME, WIDE_SIZE, located_card, located_row
from preview_pager_helpers import (
    CARDS,
    PAGER_SIZE,
    TABLE_ROWS,
    TWO_PAGES,
    board_cards,
    board_count,
    expect_ids,
    expect_page_params,
    many_items,
    numbered_ids,
    pager,
    wait_scrolled_to_top,
)
from preview_rerender_helpers import (
    BODY_REGION,
    FILE_BODY,
    MEDIA_BODY,
    MEDIA_HTML,
    REFERENCE_TEXT,
    SETTLE_MS,
    VOICE_MP3,
    HeadGate,
    RequestLog,
    assert_kept,
    assert_tip,
    file_version,
    file_video,
    keep_mark,
    min_scroll_top,
    open_drawn,
    put_file,
    rename_item,
    respond_network_error,
    respond_not_found,
    respond_server_error,
    rewritten_body,
    seek_videos,
    video_positions,
    watch_scroll_top,
    write_kind,
)
from preview_review_edit_helpers import (
    FIRST_BODY,
    RECORDING_NAME,
    SECOND_BODY,
    TABBED_SCREENS,
    EditScreen,
    comments_tab,
    edit_form,
    open_detail_comments,
    open_edit,
    open_edit_screen,
    read_review_bodies,
    screen_area,
    watch_comment_patches,
    write_edit_workspace,
)
from preview_spa_helpers import (
    SPA_CONTENT_SELECTOR,
    SPA_RENDER_TIMEOUT_MS,
    open_doc_loaded,
    open_spa,
    press_comment_add,
    spa_url,
    watch_console,
)
from preview_voice_helpers import (
    ADD_BUTTON,
    ADDED_TEXT,
    EDIT_BUTTON,
    FAKE_MIC_SCRIPT,
    INSERTED_TEXT,
    PERSIST_WAIT_MS,
    RESTORED_BUTTONS,
    VOICE_TIMEOUT_MS,
    assert_mic_ready,
    assert_recording_wave,
    put_caret,
    start_recording,
    wait_transcription_status,
    watch_posts,
)

from external_source_fixtures import MakeExternalWorld, external_item
from integration.browser_tab_helpers import new_tab_after, opened_tabs
from integration.layout_settle_helpers import wait_layout_settled
from integration.server.applied_claude_md_helpers import (
    file_at,
    link_file,
    list_files,
    target_of,
    write_file,
    write_imports,
)
from integration.voice_button_helpers import assert_voice_buttons
from integration.web_font_helpers import FONT_CSS_PATTERN, WebFonts
from json_values import as_dict, as_dicts, as_float, as_int, as_list, as_str, as_str_or_none
from record_write_helpers import call_or_write, write_tool
from rule_file_helpers import LOCAL_RULE_FILE, link_original
from workspace_fixtures import (
    PORT_ENV,
    RECORD_DIR,
    CallTool,
    MakeComment,
    MakeEdit,
    MakeItem,
    MakePost,
    MakeThread,
    MakeWorkspace,
    McpServer,
    StartServer,
    WriteComments,
    WriteThreads,
    free_port,
    write_yaml,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from integration.server.applied_claude_md_helpers import HomeServer
    from session_fixtures import SessionWorld

# 書き換えの通知・接続の状態を待つ上限ミリ秒
UPDATE_TIMEOUT_MS = 10_000

# 書き換えてから画面に出るまでの上限秒数（非機能要件『画面への反映の時間』）
REFLECT_LIMIT_SEC = 2.0

# トップバーの開いている画面のタブ
CURRENT_TAB = 'nav[aria-label="項目の種類"] a[aria-current="page"]'

# タブのバーの検討事項のタブの件数
DECISIONS_COUNT = 'nav[aria-label="項目の種類"] a[data-tab="decisions"] > span'

# トップバーの接続の状態
CONNECTION = 'header [role="status"]'

# MindStella のセッションの再起動に失敗したことにする理由
SESSION_ERROR = "account: 空いたアカウントがありません"

# 再接続の後に、通知が出ないことを確認する間のミリ秒
RECONNECTED_QUIET_MS = 2_000

# 本文の区画のスクロールの位置を読み込む
SCROLL_TOP_SCRIPT = "document.querySelector('main#main').scrollTop"

# 本文の区画をスクロールの範囲の中ほどへスクロールし、スクロールした後の位置を返却する
SCROLL_TO_MIDDLE_SCRIPT = """() => {
    const main = document.querySelector('main#main');
    main.scrollTop = Math.floor((main.scrollHeight - main.clientHeight) / 2);
    return main.scrollTop;
}"""

# 本文の区画が縦にスクロールする窓の高さ
SCROLLABLE_HEIGHT = 360

# 配る書き出しの図が描き終わるまで待つ上限ミリ秒
DIAGRAM_TIMEOUT_MS = 20_000

# 配る書き出しで開く資料の本文（mermaid の図と、部品 map が描く map の範囲を持つ）
EXPORT_BODY = BODY_WITH_DIAGRAM + """
<!-- map -->

```mermaid
flowchart LR
  X[構成の左] --> Y[構成の右]
```

<!-- /map -->
"""

# map の図の描画の領域のノードの名前の要素
MAP_NODE_NAMES = ".mdmark-map .mdmark-diagram-stage .mdmark-diagram-node-name"


# URL の search params の `h` を読み込む
HEADING_PARAM_JS = "new URLSearchParams(location.search).get('h')"

# 録音の前に 1 件目へ、録音中に 2 件目へ入力する文字
FIRST_TYPED = "先に入力した文字"
SECOND_TYPED = "入力の途中の文字"

# 追加する検討事項
NEW_DECISION = {
    "title": "新しい問い",
    "status": "未決定",
    "options": [{"key": "A", "content": "案 A"}],
}


def _stop_server(server: McpServer, page: Page) -> None:
    """常駐サーバーを止め、トップバーに接続が切れたことが出るまで待つ。"""
    server.call("server_stop")
    server.wait_exit()
    page.wait_for_selector(CONNECTION, timeout=UPDATE_TIMEOUT_MS)


def _header_tab(panel: Locator, name: str) -> Locator:
    """詳細の見出しの切り替えのボタン（本文・関連・コメント）のうち、読み上げの名前が name で始まるものを返却する。"""
    return panel.get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile(f"^{name}"))


def test_normal(
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    make_post: MakePost,
    page: Page,
) -> None:
    """`/w/{ワークスペース}/` を開くと、記録を読み込んでトップバーと概要を描く（正常系）。"""
    # 準備
    url, _root = write_review_preview(
        make_item("D-1"),
        make_item("D-2"),
        make_item("T-1", status="進行中"),
        comments=(make_comment("C-1"), make_comment("C-2")),
        threads=(make_thread("TH-1", make_post("TH-1-1", seen=False)),),
    )
    console = watch_console(page)
    # 実行
    open_spa(page, url)
    page.wait_for_selector("#tile-open")
    # 検証
    assert page.get_attribute("header span[title]", "title") == "要件出しのスキル mindmap を設計する"
    assert page.get_attribute(CURRENT_TAB, "data-tab") == "overview"
    assert "D-1の題" in page.inner_text("#tile-open")
    assert page.get_attribute('header button[aria-label^="コメント"]', "aria-label") == (
        "コメント（未読あり・レビュー中 2 件）"
    )
    assert cast('object', page.evaluate("location.pathname + location.search")) == urlsplit(spa_url(url)).path
    assert console.messages == []
    assert console.exceptions == []


def test_normal_when_records_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    page: Page,
) -> None:
    """ツールで記録を書き換えると、開き直さずに概要を描き直す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]))
    page.wait_for_selector(f"{DECISIONS_COUNT}:text-is('1')")
    page.set_viewport_size({"width": 1280, "height": SCROLLABLE_HEIGHT})
    page.wait_for_function(f"innerHeight === {SCROLLABLE_HEIGHT}")
    opened_url = page.url
    scroll_top = as_float(cast('object', page.evaluate(SCROLL_TO_MIDDLE_SCRIPT)))
    assert scroll_top > 0
    # 実行
    added = write_tool(call_tool, "add", workspace=str(root), kind="decisions", item=NEW_DECISION)
    started = time.monotonic()
    page.wait_for_selector(f"{DECISIONS_COUNT}:text-is('2')", timeout=UPDATE_TIMEOUT_MS)
    elapsed = time.monotonic() - started
    # 検証
    assert added.is_error is False, added.text
    assert elapsed <= REFLECT_LIMIT_SEC
    assert page.url == opened_url
    assert cast('object', page.evaluate(SCROLL_TOP_SCRIPT)) == scroll_top


# 保留の間にも出さない「更新があります」のバーの文言
STALE_TEXT = "更新があります"

# 入力中に書き換えてから、画面に反映していないことを確認するまで待つミリ秒（インターフェース定義の期待の 3 秒）
HOLD_CHECK_MS = 3_000


def test_normal_when_records_changed_while_typing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    page: Page,
) -> None:
    """入力する欄にフォーカスがある間は再読み込みせず、保留を画面に出さない。フォーカスが離れたら 1 回だけ再読み込みする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&view=table&id=D-1")
    main = page.locator("main#main")
    expect(main.get_by_role("button", name="D-1の題", exact=True)).to_be_visible()
    entry = page.get_by_role("complementary", name="詳細").get_by_role("textbox", name="D-1 へのコメント")
    entry.fill("途中まで")
    opened_url = page.url
    records_requests: list[str] = []
    page.on(
        "request",
        lambda request: records_requests.append(request.url)
        if request.method == "GET" and request.url.split("?")[0].endswith("/api/records")
        else None,
    )
    # 実行（入力欄にフォーカスを配置したまま検討事項を追加する）
    added = write_tool(call_tool, "add", workspace=str(root), kind="decisions", item=NEW_DECISION)
    page.wait_for_timeout(HOLD_CHECK_MS)
    held = {
        "requests": len(records_requests),
        "added_shown": main.get_by_text(str(NEW_DECISION["title"])).count(),
        "value": entry.input_value(),
        "focused": cast('object', entry.evaluate("e => document.activeElement === e")),
        # 更新のボタンのツールチップ（読み上げから除外した要素）の文言はバーに数えない
        "stale_bar": page.get_by_text(STALE_TEXT).and_(page.locator(":not([aria-hidden='true'] *)")).count(),
    }
    # 実行（入力欄の外を押す）
    page.get_by_role("complementary", name="詳細").get_by_role("heading", name="D-1の題").click()
    started = time.monotonic()
    expect(main.get_by_text(str(NEW_DECISION["title"])).first).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    elapsed = time.monotonic() - started
    # 検証
    assert added.is_error is False, added.text
    assert held == {"requests": 0, "added_shown": 0, "value": "途中まで", "focused": True, "stale_bar": 0}
    assert elapsed <= REFLECT_LIMIT_SEC
    assert len(records_requests) == 1
    assert entry.input_value() == "途中まで"
    assert page.url == opened_url


def test_normal_when_search_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    page: Page,
) -> None:
    """`tab` が決めた値でなければ概要を開き、URL から除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=unknown")
    page.wait_for_selector("#tile-open")
    # 検証
    assert page.get_attribute(CURRENT_TAB, "data-tab") == "overview"
    assert cast('object', page.evaluate("new URLSearchParams(location.search).has('tab')")) is False


def test_error_when_records_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    page: Page,
) -> None:
    """記録がスキーマに合わず読み込めないとき、読み込めなかった箇所を画面に出す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="不明"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    console = watch_console(page)
    # 実行
    open_spa(page, as_str(served.data["url"]))
    # 検証
    alert = page.inner_text('main#main section[role="alert"]')
    assert "記録を読めませんでした" in alert
    assert "decisions.yaml" in alert
    assert "status" in alert
    assert page.locator("#tile-open").count() == 0
    assert console.exceptions == []


def test_error_when_invalid_records_overflow(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """参照できなかった箇所が画面の高さに収まらない場合に、キーボードのみで末尾まで参照できる（異常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 600})
    url = write_preview(*many_items(make_item, "D", 39, status="不明"))
    open_spa(page, url)
    region = page.get_by_role("main", name="記録の読み込みの失敗")
    last_line = region.get_by_role("listitem").filter(has_text="items[38].status")
    expect(last_line).not_to_be_in_viewport()
    # 実行
    tab_to(page, region)
    # 検証
    assert_focus_outline_inside(region)
    assert_scrolls_to_end(page, region)
    expect(last_line).to_be_in_viewport()
    assert axe_rule_results(page, MAIN_AREA, SCROLLABLE_REGION_RULE)["violations"] == []


# 止めた常駐サーバーのポートを立ち上げ直すまで空けておくため、ほかのプロセスが空きポートを取らない直列で実行する
@pytest.mark.serial_integration
def test_error_when_server_stopped(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    page: Page,
) -> None:
    """書き換えの通知が切れたら、トップバーに接続が切れたことを出し、立ち上がり直すと再接続する（異常系）。"""
    # 準備（再起動も同じポートで待ち受けるよう、常駐サーバーのポートを決めて引き渡す）
    port_env = {PORT_ENV: str(free_port())}
    server = start_server(extra_env=port_env)
    root = make_workspace(make_item("D-1"))
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]))
    page.wait_for_selector("#tile-open")
    # 実行（server_stop で常駐サーバーを止める）
    server.call("server_stop")
    server.wait_exit()
    page.wait_for_selector(CONNECTION, timeout=UPDATE_TIMEOUT_MS)
    stopped_tile = page.inner_text("#tile-open")
    restarted = start_server(extra_env=port_env).call("preview_url", workspace=str(root))
    page.wait_for_selector(CONNECTION, state="detached", timeout=UPDATE_TIMEOUT_MS)
    # 検証
    assert "D-1の題" in stopped_tile
    assert restarted.data is not None
    assert restarted.data["url"] == served.data["url"]
    assert "D-1の題" in page.inner_text("#tile-open")


# 止めた常駐サーバーのポートを再起動まで空けておくため、ほかのプロセスが空きポートを取らない直列で実行する
@pytest.mark.serial_integration
def test_normal_when_session_changed_while_disconnected(session_world: SessionWorld, page: Page) -> None:
    """書き換えの通知が切れている間に MindStella のセッションの状態が変わっても、再接続の後に状態のバーが今の状態になる（正常系）。"""
    # 準備（再起動も同じポートで待ち受けるよう、常駐サーバーのポートを決めて指定する）
    port_env = {PORT_ENV: str(free_port())}
    server = session_world.start(port_env)
    workspace_id = as_str(session_world.create_workspace()["id"])
    session_world.write_session(workspace_id, status="stopped", last_error=None)
    served = server.call("preview_url", workspace=str(session_world.folder()))
    assert served.data is not None
    with page.expect_response("**/api/session"):
        open_spa(page, as_str(served.data["url"]))
    # 検証（止める前は、記録が無い警告も含めて、状態のバーが出ていない）
    expect(page.get_by_role("alert")).to_have_count(0)
    # 実行（常駐サーバーが止まっている間に、セッションの状態を書き換える）
    _stop_server(server, page)
    session_world.write_session(workspace_id, status="crashed", last_error=SESSION_ERROR)
    session_world.start(port_env).call("preview_url", workspace=str(session_world.folder()))
    page.wait_for_selector(CONNECTION, state="detached", timeout=UPDATE_TIMEOUT_MS)
    # 検証
    failed = page.get_by_role("alert").filter(has_text="MindStella のセッションを再起動できませんでした")
    expect(failed).to_contain_text(SESSION_ERROR, timeout=UPDATE_TIMEOUT_MS)


def test_normal_when_list_screen(page: Page, spa_preview: str) -> None:
    """`tab` の一覧の画面を描く（正常系）。"""
    open_spa(page, spa_preview, "?tab=tasks")
    expect(page.get_by_role("group", name="表示形式")).to_be_visible()
    expect(page.get_by_text("画面を作る")).to_be_visible()


def test_normal_when_external_tab(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """`tab=external` で外部の資料のみを並べ、資料の種類と合わない `tab` を履歴に積まずに置き換える（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", title="作った資料"), external_item("A-2"))
    # 実行（「外部」タブを開く）
    open_spa(page, url, "?tab=external")
    # 検証
    expect(page.locator("[data-tab='external']")).to_have_attribute("aria-current", "page")
    expect(page.locator("[data-card='A-2']")).to_be_visible()
    expect(page.locator("[data-card='A-1']")).to_have_count(0)
    expect(page.locator("[data-tab='external']")).to_have_text(re.compile(r"外部\s*1"))
    expect(page.locator("[data-tab='docs']")).to_have_text(re.compile(r"資料\s*1"))
    # 実行（外部の資料を資料のタブで開く URL）
    page.goto("about:blank")
    open_spa(page, url, "?tab=docs&id=A-2")
    # 検証
    page.wait_for_url(re.compile(r"[?&]tab=external(&|$)"))
    expect(page.locator("[data-tab='external']")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    page.go_back()
    page.wait_for_url("about:blank")
    # 実行（ワークスペースの資料を「外部」タブで開く URL）
    open_spa(page, url, "?tab=external&id=A-1")
    # 検証
    page.wait_for_url(re.compile(r"[?&]tab=docs(&|$)"))
    expect(page.locator("[data-tab='docs']")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("作った資料")
    page.go_back()
    page.wait_for_url("about:blank")


def _wait_doc_opened(page: Page, *, tab: str, doc: str, title: str) -> None:
    """URL が `tab`・`id` になり、そのタブが選ばれ、詳細パネルがその資料を出すまで待つ。"""
    page.wait_for_function("([tab, id]) => { const p = new URLSearchParams(location.search); return p.get('tab') === tab && p.get('id') === id; }", arg=[tab, doc])
    expect(page.locator(f"[data-tab='{tab}']")).to_have_attribute("aria-current", "page")
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text(title)


def test_normal_when_tab_picked_with_doc_open(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """資料の詳細パネルを開いたまま「外部」のタブを押すと、`tab` を置き換えずに押したタブへ移り、戻る・進む・再読み込みでも保つ（正常系）。"""
    # 準備
    workspace_doc, external_doc = "作った資料", str(external_item("A-2")["title"])
    url = write_preview(make_item("A-1", title=workspace_doc), external_item("A-2"))
    open_spa(page, url, "?tab=docs&id=A-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_contain_text(workspace_doc)
    before = as_float(cast('object', page.evaluate("history.length")))
    # 実行（「外部」のタブを押す）
    page.locator("[data-tab='external']").click()
    # 検証
    _wait_doc_opened(page, tab="external", doc="A-1", title=workspace_doc)
    expect(page.locator("[data-card='A-2']")).to_be_visible()
    expect(page.locator("[data-card='A-1']")).to_have_count(0)
    assert cast('object', page.evaluate("history.length")) == before
    # 実行（一覧の A-2 を押す）
    page.locator("[data-card='A-2'] button[data-id]").click()
    # 検証
    _wait_doc_opened(page, tab="external", doc="A-2", title=external_doc)
    assert cast('object', page.evaluate("history.length")) == before + 1
    # 実行・検証（詳細の「前の項目へ戻る」「次の項目へ進む」）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    _wait_doc_opened(page, tab="external", doc="A-1", title=workspace_doc)
    detail.get_by_role("button", name="次の項目へ進む").click()
    _wait_doc_opened(page, tab="external", doc="A-2", title=external_doc)
    # 実行・検証（ブラウザの戻る・再読み込み）
    page.go_back()
    _wait_doc_opened(page, tab="external", doc="A-1", title=workspace_doc)
    page.reload()
    _wait_doc_opened(page, tab="external", doc="A-1", title=workspace_doc)
    # 実行（進んでから資料のタブを押す）
    page.go_forward()
    _wait_doc_opened(page, tab="external", doc="A-2", title=external_doc)
    page.locator("[data-tab='docs']").click()
    # 検証
    _wait_doc_opened(page, tab="docs", doc="A-2", title=external_doc)
    expect(page.locator("[data-card='A-1']")).to_be_visible()
    expect(page.locator("[data-card='A-2']")).to_have_count(0)
    # 実行・検証（詳細の「前の項目へ戻る」「次の項目へ進む」）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    _wait_doc_opened(page, tab="docs", doc="A-1", title=workspace_doc)
    detail.get_by_role("button", name="次の項目へ進む").click()
    _wait_doc_opened(page, tab="docs", doc="A-2", title=external_doc)
    # 実行（最後の URL を新規のページで開く）
    other = page.context.new_page()
    open_spa(other, url, "?tab=docs&id=A-2")
    # 検証
    _wait_doc_opened(other, tab="external", doc="A-2", title=external_doc)


def test_normal_when_item(page: Page, spa_preview: str) -> None:
    """`id` の項目を詳細パネルで開く（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("記録の形")


def test_normal_when_search_mismatched(page: Page, spa_preview: str) -> None:
    """記録・画面に合わない値を除外する（正常系）。"""
    open_spa(page, spa_preview, "?tab=tasks&view=map&id=T-99")
    page.wait_for_url("**/w/*/?tab=tasks")


def test_normal_when_filter(page: Page, spa_preview: str) -> None:
    """`f.{列}` の条件で開き、そのタブの保存領域に残し、端末の保存領域には残さない（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&view=table&f.status=%E4%BF%9D%E7%95%99")
    expect(page.get_by_role("cell", name="画面の幅", exact=True)).to_be_visible()
    key = "(location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')"
    page.wait_for_function(f"(sessionStorage.getItem('mindmap-filters' + {key}) ?? '').includes('保留')")
    assert "保留" not in (as_str_or_none(cast('object', page.evaluate(f"localStorage.getItem('mindmap-preview' + {key})"))) or "")


def test_normal_when_diff(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """`diff` が指すまとまりの差分の表示で開き、時点を選び直すと履歴に追加せずに `diff` を置き換える（正常系）。"""
    # 準備（V-1 で D-1・D-2 を追加し、V-2 で D-1 の本文を変えて D-3 を追加し、D-2 を削除する）
    root = make_workspace()
    workspace = str(root)
    decision = {"status": "未決定", "options": [{"key": "A", "content": "案 A"}]}
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={**decision, "title": "本文を変える問い", "body_markdown": "1 行目\n\n消す行\n"})
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={**decision, "title": "消す問い"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="足す")
    call_or_write(call_tool, "update", workspace=workspace, id="D-1", item={"body_markdown": "1 行目\n\n足した行\n"})
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={**decision, "title": "足す問い"})
    call_or_write(call_tool, "remove", workspace=workspace, id="D-2")
    call_or_write(call_tool, "commit", workspace=workspace, summary="直す")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    url = as_str(served.data["url"])
    open_spa(page, url, "?tab=decisions&view=table&id=D-1&diff=V-2")
    main = page.locator("main#main")
    detail = page.get_by_role("complementary", name="詳細")
    # 検証（開いた直後）
    expect(main.locator("tr:has(button[data-id='D-1']) [title='変更']")).to_have_count(1)
    expect(main.locator("tr:has(button[data-id='D-3']) [title='新規']")).to_have_count(1)
    removed = main.get_by_role("region", name="この時点で削除した項目").locator("li[data-removed-id]")
    expect(removed).to_have_count(1)
    expect(removed).to_have_attribute("data-removed-id", "D-2")
    expect(removed).to_contain_text("消す問い")
    expect(detail.locator('.md .mdmark-diff-block[data-kind="add"]').first).to_be_visible()
    expect(detail.locator('.md .mdmark-diff-block[data-kind="del"]').first).to_be_attached()
    dotted = cast('object', page.eval_on_selector_all("nav[aria-label=項目の種類] a:has(.mantine-VisuallyHidden-root)", "tabs => tabs.map(t => t.dataset.tab)"))
    assert dotted == ["decisions"]
    history_length = cast('object', page.evaluate("history.length"))
    # 実行
    page.locator("header button[aria-label^=変更履歴]").click()
    page.get_by_role("dialog", name="変更履歴").locator("button[data-sel='V-1']").click()
    # 検証（選び直した後）
    expect(page).to_have_url(re.compile("diff=V-1"))
    assert cast('object', page.evaluate("history.length")) == history_length
    # 実行
    page.reload()
    # 検証（再読み込みした後）
    expect(page).to_have_url(re.compile("diff=V-1"))
    expect(main.locator("tr:has(button[data-id='D-1']) [title='新規']")).to_have_count(1)


def test_normal_when_diff_missing(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """記録に無い時点は除外する（正常系）。"""
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions&diff=V-99")
    page.wait_for_function("!location.search.includes('V-99')")


def test_normal_when_unread(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """開いていないまとまりを未読に数え、開いたまとまりと「すべて既読にする」で既読にし、増えたまとまりを未読に加える（正常系）。"""
    # 準備（まとまり V-1・V-2 を作る）
    root = make_workspace()
    workspace = str(root)
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item=NEW_DECISION)
    call_or_write(call_tool, "commit", workspace=workspace, summary="1 つ目")
    call_or_write(call_tool, "update", workspace=workspace, id="D-1", item={"title": "直した問い"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="2 つ目")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    url = as_str(served.data["url"])
    history_button = page.locator("header button[aria-label^=変更履歴]")
    dialog = page.get_by_role("dialog", name="変更履歴")
    # 実行（開く）
    open_spa(page, url, "?tab=decisions")
    # 検証
    expect(history_button).to_have_attribute("aria-label", "変更履歴（未読 2 件）")
    history_button.click()
    assert cast('object', dialog.locator("button[data-sel]").evaluate_all("rows => rows.map((r) => r.dataset.sel)")) == ["", "turn", "V-2", "V-1"]
    expect(dialog.locator("button[data-sel]").first).to_contain_text("最新")
    expect(dialog.get_by_text("未読", exact=True)).to_have_count(2)
    expect(dialog.get_by_text("前回開いてから")).to_have_count(0)
    # 実行（V-2 を選ぶ）
    dialog.locator("button[data-sel='V-2']").click()
    # 検証
    expect(page).to_have_url(re.compile("diff=V-2"))
    expect(history_button).to_have_attribute("aria-label", "変更履歴（過去の差分を表示中）（未読 1 件）")
    history_button.click()
    expect(dialog.locator("button[data-sel='V-2']").get_by_text("未読", exact=True)).to_have_count(0)
    # 実行（「最新」に戻し、すべて既読にする）
    dialog.locator("button[data-sel='']").click()
    history_button.click()
    dialog.get_by_role("button", name="すべて既読にする").click()
    dialog.get_by_role("button", name="変更履歴を閉じる").click()
    # 検証
    expect(history_button).to_have_attribute("aria-label", "変更履歴")
    page.reload()
    expect(history_button).to_have_attribute("aria-label", "変更履歴")
    # 実行（まとまり V-3 を作る）
    call_or_write(call_tool, "add", workspace=workspace, kind="decisions", item={**NEW_DECISION, "title": "3 つ目の問い"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="3 つ目")
    # 検証（再読み込みの操作をせずに未読が増える）
    expect(history_button).to_have_attribute("aria-label", "変更履歴（未読 1 件）", timeout=UPDATE_TIMEOUT_MS)
    history_button.click()
    expect(dialog.get_by_text("未読", exact=True)).to_have_count(1)
    expect(dialog.locator("button[data-sel='V-3']").get_by_text("未読", exact=True)).to_have_count(1)
    # 実行（diff=since を付けて開き直す）
    open_spa(page, url, "?tab=decisions&diff=since")
    # 検証
    page.wait_for_function("!location.search.includes('diff=')")
    expect(history_button).not_to_have_attribute("aria-label", re.compile("過去の差分"))


@pytest.mark.parametrize("width", [pytest.param(1280, id="w1280"), pytest.param(390, id="w390")])
def test_normal_when_doc_keeps_page_height(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, width: int) -> None:
    """本文の長い資料を開いても画面の全体は縦にスクロールせず、本文の区画の中だけがスクロールする（正常系）。"""
    # 準備
    body = "\n\n".join(f"段落 {number}" for number in range(1, 121)) + "\n\n最後の段落\n"
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": body})
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    page.set_viewport_size({"width": width, "height": 800})
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    region = page.get_by_role("region", name="詳細の本文")
    # 本文を最後の段落まで描き終えてからスクロールする
    region.get_by_text("最後の段落", exact=True).wait_for(state="attached")
    # 実行
    region.evaluate("e => { e.scrollTop = e.scrollHeight; }")
    # 検証
    assert cast('object', page.evaluate("document.scrollingElement.scrollHeight <= document.scrollingElement.clientHeight"))
    assert cast('object', page.locator("header").evaluate("e => e.getBoundingClientRect().top")) == 0
    expect(region.get_by_text("最後の段落", exact=True)).to_be_in_viewport()


def test_normal_when_option_chosen(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """検討事項の詳細で案を選んで溜め、選び直してからまとめて送信すると、利用者の選択として記録する（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    errors = watch_console(page)
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1")
    detail = page.get_by_role("complementary", name="詳細")
    comments_button = page.locator("header button[aria-label^=コメント]")
    # 実行（案 A の「選択」を押す）
    detail.get_by_role("button", name="案 A を選ぶ").click()
    # 検証
    expect(detail.locator("[data-chosen]")).to_contain_text("案 A")
    expect(detail.get_by_role("button", name="案 A を選んでいます（未送信）")).to_have_attribute("aria-pressed", "true")
    expect(comments_button).to_have_attribute("aria-label", re.compile("レビュー中 1 件"))
    # 実行（案 B の「選択」で選び直す）
    detail.get_by_role("button", name="案 B を選ぶ").click()
    # 検証
    expect(detail.locator("[data-chosen]")).to_have_count(1)
    expect(detail.locator("[data-chosen]")).to_contain_text("案 B")
    expect(comments_button).to_have_attribute("aria-label", re.compile("レビュー中 1 件"))
    # 実行（コメントの一覧のレビュー中からまとめて送信する）
    comments_button.click()
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="レビュー中の書き込みを確かめる（1 件）").click()
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="まとめて送信（1 件）").click()
    # 検証
    expect(page.get_by_role("dialog", name="コメント").get_by_role("status").filter(has_text="1 件を送信し")).to_be_visible()
    expect(comments_button).to_have_attribute("aria-label", "コメント（レビュー中 0 件）")
    [item] = as_list(as_dict(_workspace_yaml(root, "decisions.yaml"))["items"])
    assert (as_dict(as_dict(item)["user_choice"])["key"], as_dict(item)["status"]) == ("B", "未決定")
    assert "note" not in as_dict(as_dict(item)["user_choice"])
    page.set_viewport_size({"width": 390, "height": 844})
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1")
    box = page.get_by_role("complementary", name="詳細").get_by_role("button", name="案 A を選ぶ").bounding_box()
    assert box is not None
    assert (box["width"] >= 24, box["height"] >= 24) == (True, True)
    assert errors.messages == []
    assert errors.exceptions == []


def test_normal_when_records_changed_with_item(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """書き換えの通知で、開いている項目を保ったまま描き直す（正常系）。"""
    root = make_workspace(make_item("D-1"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    panel.wait_for()
    write_tool(call_tool, "update", workspace=str(root), id="D-1", item={"title": "書き換えた題"})
    expect(panel.get_by_role("heading", name="書き換えた題")).to_be_visible()


def _served_with_commit(make_workspace: MakeWorkspace, call_tool: CallTool, *items: tuple[str, dict[str, object]]) -> str:
    """実際のツールで項目を追加して `commit`（V-1）したワークスペースの配信の URL を返却する。"""
    root = make_workspace()
    for kind, item in items:
        added = write_tool(call_tool, "add", workspace=str(root), kind=kind, item=item)
        assert added.is_error is False, added.text
    committed = call_tool("commit", workspace=str(root), summary="最初の書き込み")
    assert committed.is_error is False, committed.text
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    return str(served.data["url"])


def test_normal_when_search(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """`Ctrl+K` で全体の検索を開き、検索の言葉にヒットした項目を選んで、その項目のタブと詳細パネルを開く（正常系）。"""
    # 準備
    url = _served_with_commit(
        make_workspace,
        call_tool,
        ("decisions", {"title": "画面の分け方", "status": "未決定", "options": [{"key": "A", "content": "案 A"}]}),
        ("tasks", {"title": "決める", "task_type": "作業", "status": "未着手"}),
    )
    open_spa(page, url, "?tab=tasks&diff=V-1")
    before = _history_length(page)
    # 実行（Ctrl+K を押す）
    page.keyboard.press("Control+k")
    search_box = page.get_by_role("combobox", name="検索キーワード")
    expect(search_box).to_be_focused()
    opened = (cast('object', page.evaluate("location.search")), _history_length(page))
    # 実行（「画面」と入力する）
    search_box.fill("画面")
    page.wait_for_url(re.compile("q="))
    typed = (cast('object', page.evaluate("decodeURIComponent(location.search)")), _history_length(page))
    hits = page.get_by_role("listbox", name="検索の結果").inner_text()
    # 実行（D-1 を押す）
    page.get_by_role("option").filter(has_text="D-1").click()
    page.wait_for_url("**/w/*/?tab=decisions*")
    chosen = (cast('object', page.evaluate("location.search")), _history_length(page))
    # 実行（ブラウザで戻る）
    page.go_back()
    page.wait_for_url("**/w/*/?tab=tasks*")
    back = cast('object', page.evaluate("decodeURIComponent(location.search)"))
    # 検証
    assert opened == ("?tab=tasks&diff=V-1&search=1", before)
    assert typed == ("?tab=tasks&diff=V-1&search=1&q=画面", before)
    assert "D-1" in hits
    assert chosen == ("?tab=decisions&id=D-1&diff=V-1", before + 1)
    assert back == "?tab=tasks&diff=V-1&search=1&q=画面"
    assert page.get_attribute(CURRENT_TAB, "data-tab") == "tasks"


# URL の search params のキーと値の組が、指定した search params と過不足なく一致するか
SAME_SEARCH_PARAMS_JS = """(params) => {
    const sorted = (search) => JSON.stringify([...new URLSearchParams(search)].sort());
    return sorted(location.search) === sorted(params);
}"""


def _wait_search_params(page: Page, params: str) -> None:
    """URL の search params のキーと値の組が params と一致するまで待つ（並びは比べない）。"""
    page.wait_for_function(SAME_SEARCH_PARAMS_JS, arg=params)


def _search_and_open(page: Page, item: str) -> None:
    """`Ctrl+K` で全体の検索を開いて「画面」と入力し、結果の item を押す。"""
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="検索キーワード").fill("画面")
    page.wait_for_url(re.compile("q="))
    page.get_by_role("option").filter(has_text=item).click()


def test_normal_when_search_same_kind(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """今の画面と同じ種類の項目を検索の結果から開いても履歴に追加し、ブラウザの戻る操作で検索へ、「前の項目へ戻る」で直前の項目へ戻る（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1", title="画面の一覧"), make_item("T-2", title="画面の詳細"))
    open_spa(page, url, "?tab=tasks&id=T-1")
    detail = page.get_by_role("complementary", name="詳細")
    search = page.get_by_role("dialog", name="すべての項目を検索")
    expect(detail).to_contain_text("画面の一覧")
    before = _history_length(page)
    # 実行（検索の結果の T-2 を押す）
    _search_and_open(page, "T-2")
    # 検証
    _wait_search_params(page, "?tab=tasks&id=T-2")
    expect(search).to_be_hidden()
    expect(detail).to_contain_text("画面の詳細")
    assert _history_length(page) == before + 1
    # 実行（ブラウザで戻る）
    page.go_back()
    # 検証
    _wait_search_params(page, "?tab=tasks&id=T-1&search=1&q=画面")
    expect(search).to_be_visible()
    result = page.get_by_role("option").filter(has_text="T-2")
    expect(result).to_be_visible()
    # 実行（T-2 を押し、再度検索して同じ T-2 を押す）
    result.click()
    _wait_search_params(page, "?tab=tasks&id=T-2")
    reopened = _history_length(page)
    _search_and_open(page, "T-2")
    # 検証
    _wait_search_params(page, "?tab=tasks&id=T-2")
    expect(search).to_be_hidden()
    assert _history_length(page) == reopened + 1
    # 実行（前の項目へ戻る）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    _wait_search_params(page, "?tab=tasks&id=T-1")
    expect(detail).to_contain_text("画面の一覧")
    expect(search).to_be_hidden()
    # 実行（次の項目へ進む）
    forward = detail.get_by_role("button", name="次の項目へ進む")
    forward.click()
    # 検証
    _wait_search_params(page, "?tab=tasks&id=T-2")
    expect(detail).to_contain_text("画面の詳細")
    expect(search).to_be_hidden()
    expect(forward).to_be_disabled()


def test_normal_when_search_other_kind_with_item(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細を開いた状態で、検索の結果から別の種類の項目を開いた後、「前の項目へ戻る」で直前の項目へ戻り、後ろの画面は変えない（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1", title="決める"), make_item("D-1", title="画面の分け方", status="未決定"))
    open_spa(page, url, "?tab=tasks&id=T-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_contain_text("決める")
    before = _history_length(page)
    # 実行（検索の結果の D-1 を押す）
    _search_and_open(page, "D-1")
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("画面の分け方")
    assert _history_length(page) == before + 1
    # 実行（前の項目へ戻る）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=T-1")
    expect(detail).to_contain_text("決める")
    expect(page.locator(CURRENT_TAB)).to_have_attribute("data-tab", "decisions")
    expect(page.get_by_role("dialog", name="すべての項目を検索")).to_be_hidden()
    # 実行（次の項目へ進む）
    detail.get_by_role("button", name="次の項目へ進む").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("画面の分け方")


def test_normal_when_tile_item_with_item(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """詳細を開いた状態で概要のタイルから項目を開いた後、「前の項目へ戻る」で直前の項目へ戻る（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="保存先の決め方", status="未決定"), make_item("A-1", title="保存先の資料"))
    open_spa(page, url, "?id=A-1")
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_contain_text("保存先の資料")
    before = _history_length(page)
    # 実行（未決定のタイルの D-1 の行を押す）
    page.locator("#tile-open button[data-id='D-1']").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("保存先の決め方")
    assert _history_length(page) == before + 1
    # 実行（前の項目へ戻る）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=A-1")
    expect(detail).to_contain_text("保存先の資料")
    expect(page.locator(CURRENT_TAB)).to_have_attribute("data-tab", "decisions")
    # 実行（次の項目へ進む）
    detail.get_by_role("button", name="次の項目へ進む").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("保存先の決め方")


def test_normal_when_voice_item_in_trail(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """録音中に別の項目へ移り、音声入力中の表示から録音中の入力欄のある項目へ戻った後、「前の項目へ戻る」「次の項目へ進む」で行き来する（正常系）。"""
    # 準備（D-1 で録音を始め、一覧の D-2 を開く）
    fake = start_fake_transcriber("done")
    url, _root = start_voice_preview(fake.url, make_item("D-1", title="保存先の決め方"), make_item("D-2", title="画面の分け方"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    detail = page.get_by_role("complementary", name="詳細")
    page.locator("main .mdmark-view-card[data-key='D-2']").click()
    expect(detail).to_contain_text("画面の分け方")
    before = _history_length(page)
    # 実行（音声入力中の表示を押す）
    page.get_by_role("banner").get_by_role("button", name=RECORDING_NAME).click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("保存先の決め方")
    assert_recording_wave(form)
    assert _history_length(page) == before + 1
    # 実行（前の項目へ戻る）
    detail.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-2")
    expect(detail).to_contain_text("画面の分け方")
    forward = detail.get_by_role("button", name="次の項目へ進む")
    expect(forward).to_be_enabled()
    # 実行（次の項目へ進む）
    forward.click()
    # 検証
    _wait_search_params(page, "?tab=decisions&id=D-1")
    expect(detail).to_contain_text("保存先の決め方")


def test_normal_when_search_filter_candidate(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """全体の検索の先頭の絞り込みの候補を選び、今の画面の絞り込みにその値を加える（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="画面の資料", status="確認中", tags=[{"name": "画面"}]),
        make_item("A-2", title="廃止の資料", status="確認中", tags=[{"name": "画面"}, {"name": "廃止"}]),
        make_item("A-3", title="タグの無い資料", status="確認中"),
    )
    open_spa(page, url, "?tab=docs")
    before = _history_length(page)
    # 実行（Ctrl+K を押して「廃」と入力する）
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="検索キーワード").fill("廃")
    page.wait_for_url(re.compile("q="))
    candidate = page.get_by_role("group", name="絞り込みをオンにする").get_by_role("option")
    expect(candidate).to_have_count(1)
    first = page.get_by_role("option").first.inner_text()
    # 実行（「タグ = 廃止」を押す）
    candidate.click()
    page.wait_for_url(re.compile("f\\.tags="))
    # 検証
    assert "タグ = 廃止" in first
    assert "1" in first
    expect(page.get_by_role("dialog", name="すべての項目を検索")).to_be_hidden()
    assert cast('object', page.evaluate("decodeURIComponent(location.search)")) == "?tab=docs&f.tags=廃止"
    assert _history_length(page) == before + 1
    expect(page.get_by_text("廃止の資料")).to_be_visible()
    expect(page.get_by_text("画面の資料")).to_be_hidden()
    expect(page.get_by_text("タグの無い資料")).to_be_hidden()

def test_normal_when_edits_saved(page: Page, spa_preview: str) -> None:
    """編集を溜めてまとめて保存すると、記録へ書き込む（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    page.get_by_role("button", name="編集する").click()
    title = page.get_by_role("textbox", name="タイトル")
    title.fill("保存した題")
    title.blur()
    page.get_by_role("button", name="保存待ち").first.click()
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="まとめて保存する").click()
    expect(page.get_by_role("status").filter(has_text="1 件を保存しました")).to_be_visible()


def test_normal_when_item_added_and_removed(page: Page, spa_preview: str) -> None:
    """一覧から追加した項目を保存し、詳細から削除する編集を保存する（正常系）。"""
    open_spa(page, spa_preview, "?tab=tasks")
    page.get_by_role("button", name="タスクの項目を追加").click()
    title = page.get_by_role("complementary", name="タスクを追加").get_by_role("textbox", name="タイトル")
    title.fill("足すタスク")
    title.blur()
    expect(page.locator("[data-new-id]")).to_be_visible()
    page.get_by_role("button", name="保存待ち").first.click()
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="まとめて保存する").click()
    card = page.locator("[data-id]").filter(has_text="足すタスク")
    expect(card).to_be_visible()
    card.click()
    page.get_by_role("button", name="編集する").click()
    page.get_by_role("button", name="項目を削除").click()
    expect(page.get_by_role("button", name="削除を取り消す")).to_be_visible()


def test_normal_when_settings(page: Page, spa_preview: str) -> None:
    """設定の画面で題名を書き換えて保存する（正常系）。"""
    open_spa(page, spa_preview, "?tab=settings")
    title = page.get_by_role("textbox", name="題名")
    title.fill("新しい題名")
    title.blur()
    page.get_by_role("button", name="保存待ち").first.click()
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="まとめて保存する").click()
    expect(page.locator("header")).to_contain_text("新しい題名")


def test_error_when_library_unavailable(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """描画のライブラリが読み込めないとき、原文とライブラリの名前を出す（異常系）。"""
    url = write_preview(make_item("D-1", title="本文あり", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "本文の原文"})

    def _abort(route: Route) -> None:
        """mdmark の取得を止める。"""
        route.abort()

    page.route("**/@shuhei_nishikawa/mdmark@*/**", _abort)
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel).to_contain_text("本文の原文")
    expect(panel).to_contain_text("mdmark")


def test_error_when_library_unresponsive(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """描画のライブラリの配信元が応答しないと、待ちの上限を超えた時点で、使用する箇所にライブラリの名前と原文を出す（異常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="本文あり", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "## 決め方\n\n本文の段落\n"})
    errors = watch_console(page)
    held = hold_library(page, MDMARK_URL)
    page.clock.install()
    # 実行
    open_spa(page, url, "?tab=decisions&view=table&id=D-1")
    held.wait_requested()
    panel = page.get_by_role("complementary", name="詳細")
    row = page.locator("tr[data-id='D-1']")
    # 検証（待ちの上限を超える前）
    expect(panel.get_by_role("heading", name="本文あり")).to_be_visible()
    expect(row).to_be_visible()
    expect(panel).not_to_contain_text("mdmark")
    expect(panel).not_to_contain_text("## 決め方")
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証（待ちの上限を超えた後）
    expect(panel).to_contain_text("読み込めなかったライブラリ: mdmark")
    expect(panel).to_contain_text("## 決め方")
    expect(row).to_be_visible()
    assert errors.exceptions == []


def test_error_when_library_late_after_timeout(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """待ちの上限を超えた後に応答が届いても失敗のまま維持し、ページの再読み込みで描く（異常系）。"""
    # 準備
    body = "## 決め方\n\n```mermaid\nflowchart LR\n  A --> B\n```\n"
    url = write_preview(make_item("D-1", title="本文あり", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": body})
    errors = watch_console(page)
    mdmark = hold_library(page, MDMARK_URL)
    mermaid = hold_library(page, MERMAID_URL)
    page.clock.install()
    open_spa(page, url, "?tab=decisions&view=table&id=D-1")
    mdmark.wait_requested()
    mermaid.wait_requested()
    panel = page.get_by_role("complementary", name="詳細")
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    expect(panel).to_contain_text("## 決め方")
    # 実行（上限を超えた後に届く）
    mdmark.release()
    mermaid.release()
    wait_mdmark_drawn(page)
    wait_script_drawn(page, "mermaid")
    # 検証
    expect(panel).to_contain_text("読み込めなかったライブラリ: mdmark")
    expect(panel).to_contain_text("## 決め方")
    # 実行
    page.reload()
    # 検証
    expect(panel.get_by_role("heading", name="決め方")).to_be_visible(timeout=LIBRARY_DRAWN_MS)
    expect(panel.locator(".mermaid svg")).to_have_count(1, timeout=LIBRARY_DRAWN_MS)
    expect(panel.get_by_text("読み込めなかったライブラリ")).to_have_count(0)
    assert errors.exceptions == []


def test_error_when_save_blocked(page: Page, spa_preview: str) -> None:
    """保存が 409 のとき、溜めた編集を残して書き込めない編集を通知する（異常系）。"""
    open_spa(page, spa_preview, "?tab=settings")
    title = page.get_by_role("textbox", name="題名")
    title.fill("断られる題名")
    title.blur()
    page.get_by_role("button", name="保存待ち").first.click()
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    row = panel.locator("li[id^='pe-row-']")
    row.wait_for()
    edit_id = (row.get_attribute("id") or "").removeprefix("pe-row-")

    def _refuse(route: Route) -> None:
        """まとめて保存を 409 で断る。"""
        blocked: list[dict[str, object]] = [{"id": edit_id, "reason": "invalid", "detail": "書き込めない理由", "refs": []}]
        body: dict[str, object] = {"type": "about:blank", "title": "Conflict", "status": 409, "detail": "x", "blocked": blocked}
        route.fulfill(status=409, content_type="application/problem+json", body=json.dumps(body))

    page.route("**/api/edits/save", _refuse)
    panel.get_by_role("button", name="まとめて保存する").click()
    expect(panel.get_by_role("alert")).to_contain_text("何も保存していません")
    expect(row).to_be_visible()


# ─── コメントと表示の設定 ───

# 本文が 3 行の資料の本文
THREE_LINE_BODY = "一行目の文\n二行目の文\n三行目の文\n"

# 本文の中の文字を選び、選び終えたことを通知する（文字を持つ本文のテキストの中の範囲）
SELECT_TEXT_JS = """(text) => {
  const walker = document.createTreeWalker(document.querySelector('.md'), NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node !== null && !node.textContent.includes(text)) node = walker.nextNode();
  const start = node.textContent.indexOf(text);
  const range = document.createRange();
  range.setStart(node, start);
  range.setEnd(node, start + text.length);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
  node.parentElement.dispatchEvent(new PointerEvent('pointerup', { bubbles: true }));
}"""

# トップバーのコメントのボタン（読み上げの名前に件数を持つ）
COMMENTS_BUTTON = 'header button[aria-label^="コメント（"]'

# 端末の保存領域のキー
PREFS_KEY = "mindmap-preview"


def _history_length(page: Page) -> int:
    """ブラウザの履歴の数を返却する。"""
    return int(as_int(cast('object', page.evaluate("history.length"))))


def _workspace_yaml(root: Path, name: str) -> object:
    """ワークスペースの記録のフォルダの YAML を返却する（無ければ None）。"""
    path = root / RECORD_DIR / name
    return cast('object', yaml.safe_load(path.read_text(encoding="utf-8"))) if path.exists() else None


def test_normal_when_comment_sent(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, call_tool: CallTool) -> None:
    """詳細の本文の文を選んで mdmark のコメントのボタンから箇所を添えたコメントを溜め、コメントの一覧のレビュー中の書き込みからまとめて送信（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("A-1", title="手引き"), bodies={"A-1.mark.md": THREE_LINE_BODY})
    errors = watch_console(page)
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel.locator(".md")).to_contain_text("二行目の文")
    # 実行（本文の 2 行目の文を選び、mdmark のコメントのボタンからコメントを溜める）
    press_comment_add(panel, lambda: cast('object', page.evaluate(SELECT_TEXT_JS, "二行目の文")))
    field = panel.get_by_role("textbox", name="A-1 へのコメント")
    field.fill("ここを言い換える")
    field.press("Control+Enter")
    # 検証
    expect(panel.locator(".md mark.mdmark-comment-mark")).to_have_text("二行目の文")
    _header_tab(panel, "コメント").click()
    expect(panel.locator("li[data-comment]")).to_have_count(1)
    expect(panel.locator("li[data-comment]")).to_contain_text("本文")
    expect(page.locator(COMMENTS_BUTTON)).to_have_attribute("aria-label", "コメント（レビュー中 1 件）")
    # 実行（コメントのボタン・「レビュー中」を押す）
    before = _history_length(page)
    page.locator(COMMENTS_BUTTON).click()
    page.wait_for_url("**panel=comments**")
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="レビュー中の書き込みを確かめる（1 件）").click()
    page.wait_for_url("**review=1**")
    # 検証
    assert _history_length(page) == before
    # 実行（まとめて送信）
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="まとめて送信（1 件）").click()
    # 検証
    expect(page.get_by_role("dialog", name="コメント").get_by_role("status").filter(has_text="1 件を送信し")).to_be_visible()
    expect(page.locator(COMMENTS_BUTTON)).to_have_attribute("aria-label", "コメント（レビュー中 0 件）")
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data is not None
    assert [(item["target"], item["head"]) for item in as_dicts(awaiting.data["items"])] == [("A-1", "ここを言い換える")]
    threads = as_dicts(as_dict(_workspace_yaml(root, "threads.yaml"))["items"])
    assert threads[0]["loc"] == {"kind": "body", "quote": "二行目の文", "prefix": "一行目の文\n", "suffix": "\n三行目の文"}
    assert errors.messages == []
    assert errors.exceptions == []


def test_normal_when_thread_replied_and_closed(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """`thread` が指すスレッドを開いて既読にし、返信を溜め、理由を聞かずにクローズにして一覧へ戻る（正常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("D-1"),
        threads=(make_thread("TH-1", make_post("TH-1-1", body="質問"), make_post("TH-1-2", author="ai", body="答え", seen=False), summary="相談"),),
    )
    # 実行（開く。既読にする要求の応答を待つ）
    with page.expect_response(lambda response: response.url.endswith("/api/threads/TH-1/seen") and response.request.method == "POST"):
        open_spa(page, url, "?panel=comments&thread=TH-1")
    panel = page.get_by_role("dialog", name="コメント")
    # 検証
    expect(page.locator(COMMENTS_BUTTON)).to_have_attribute("aria-label", "コメント（レビュー中 0 件）", timeout=UPDATE_TIMEOUT_MS)
    assert [post["seen"] for post in as_dicts(as_dicts(as_dict(_workspace_yaml(root, "threads.yaml"))["items"])[0]["posts"])] == [True, True]
    # 実行（返信を溜める）
    reply = panel.get_by_role("textbox", name="返信")
    reply.fill("了解")
    reply.press("Control+Enter")
    # 検証
    expect(panel.locator("ol > li > article").last).to_contain_text("了解")
    assert [item["thread"] for item in as_dicts(as_dict(_workspace_yaml(root, "comments.yaml"))["items"])] == ["TH-1"]
    # 実行（クローズにする）
    before = _history_length(page)
    panel.get_by_role("button", name="クローズにする").click()
    # 検証（一覧へ戻り、履歴に追加しない）
    expect(panel.get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()
    assert "thread=" not in page.url
    assert _history_length(page) == before
    thread = as_dict(as_list(as_dict(_workspace_yaml(root, "threads.yaml"))["items"])[0])
    assert thread["status"] == "closed"
    assert as_dicts(thread["events"])[-1].get("reason") is None


def test_normal_when_thread_kept_and_released(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """オープンのスレッドを残し、書き込みの並びの末尾と一覧に表示し、もう一度押して解除する（正常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("D-1"),
        threads=(make_thread("TH-1", make_post("TH-1-1", body="質問"), make_post("TH-1-2", author="ai", body="答え"), summary="相談"),),
    )
    open_spa(page, url, "?panel=comments&thread=TH-1")
    panel = page.get_by_role("dialog", name="コメント")
    keep = panel.get_by_role("button", name="保持", exact=True)
    # 実行（保持する）
    keep.click()
    # 検証
    expect(keep).to_have_attribute("aria-pressed", "true")
    expect(panel.locator("ol > li > article").last).to_contain_text("あなたが保持しました")
    kept = as_dict(as_list(as_dict(_workspace_yaml(root, "threads.yaml"))["items"])[0])
    assert as_dict(kept["keep"])["author"] == "user"
    # 実行（一覧へ戻る）
    panel.get_by_role("button", name="一覧へ戻る").click()
    # 検証
    row = panel.locator("li[data-thread='TH-1']")
    expect(row).to_contain_text("保持中")
    # 実行（もう一度開いて解除する）
    row.locator("> button").click()
    keep.click()
    # 検証
    expect(keep).to_have_attribute("aria-pressed", "false")
    expect(panel.locator("article[data-event=keep]")).to_have_count(0)
    released = as_dict(as_list(as_dict(_workspace_yaml(root, "threads.yaml"))["items"])[0])
    assert "keep" not in released


def test_normal_when_comment_draft_restored(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """コメントの入力欄の下書きをサーバーに保ち、読み込み直すと同じ入力欄に戻す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    field = page.get_by_role("complementary", name="詳細").get_by_role("textbox", name="D-1 へのコメント")
    # 実行（書き込んで入力を止め、下書きの保存を待つ）
    with page.expect_response(lambda response: response.url.endswith("/api/drafts") and response.request.method == "PUT"):
        field.fill("下書きの文")
    # 検証
    assert [(draft["target"], draft["body"]) for draft in as_dicts(as_dict(_workspace_yaml(root, "drafts.yaml"))["items"])] == [("D-1", "下書きの文")]
    # 実行（読み込み直す）
    page.reload()
    # 検証
    expect(page.get_by_role("complementary", name="詳細").get_by_role("textbox", name="D-1 へのコメント")).to_have_value("下書きの文")


def test_normal_when_display_settings(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """表示の設定のパネルで表示する種類を個人の上書きとして変え、既定の保存の確認を経てワークスペースの既定にする（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"), make_item("N-1"))
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    open_spa(page, url, "?tab=notes&panel=display")
    panel = page.get_by_role("dialog", name="表示の設定")
    before = _history_length(page)
    # 実行（メモを除外する）
    panel.get_by_role("checkbox", name="メモ").click()
    # 検証
    expect(page.get_by_role("navigation", name="項目の種類").get_by_role("link", name="メモ")).to_have_count(0)
    page.wait_for_function("() => !location.search.includes('tab=')")
    assert _history_length(page) == before
    prefs = as_dict(cast('object', json.loads(cast("str", page.evaluate(f"localStorage.getItem('{PREFS_KEY}' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''))")))))
    assert "notes" not in as_list(prefs["kinds"])
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before
    # 実行（ワークスペースの既定にする）
    panel.get_by_role("button", name="ワークスペースの既定にする").click()
    dialog = page.get_by_role("dialog", name="ワークスペースの既定を書き換えますか")
    # 検証
    expect(dialog).to_contain_text("すべて表示")
    expect(dialog).to_contain_text("メモを表示しない")
    # 実行（保存する）
    dialog.get_by_role("button", name="保存する").click()
    # 検証
    expect(panel.locator("[data-part=message]")).to_contain_text("ワークスペースの既定にしました（")
    assert "notes" not in as_list(as_dict(as_dict(_workspace_yaml(root, "config.yaml"))["display"])["visible_kinds"])
    # 実行（設定を編集する）
    panel.get_by_role("button", name="設定を編集する").click()
    # 検証
    page.wait_for_url("**tab=settings**")
    expect(panel).to_have_count(0)


def test_normal_when_tab_order_changed(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """表示の設定のパネルでタブを並べ替えると、個人の上書きに残してタブのバーに適用し、既定に戻すと上書きを削除する（正常系）。"""
    # 準備
    default = ["overview", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    changed = ["overview", "logs", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes"]
    url, root = write_review_preview(make_item("D-1"), make_item("L-1"))
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    prefs_script = f"JSON.parse(localStorage.getItem('{PREFS_KEY}:' + decodeURIComponent(location.pathname.split('/')[2])) ?? '{{}}')"
    tabs_script = """() => [...document.querySelectorAll('nav[aria-label="項目の種類"] a[data-tab]')].map((a) => a.dataset.tab)"""
    open_spa(page, url, "?panel=display")
    panel = page.get_by_role("dialog", name="表示の設定")
    expect(panel).to_be_visible()
    # 検証（開いた直後）
    assert cast('object', page.evaluate(tabs_script)) == default
    # 実行（会話ログを先頭へ移す）
    panel.get_by_role("button", name="会話ログの並び順を変更").press("Home")
    # 検証
    expect(panel.locator("[data-part=over]")).to_contain_text("タブの並び順")
    assert cast('object', page.evaluate(tabs_script)) == changed
    assert as_dict(cast('object', page.evaluate(prefs_script)))["tabOrder"] == changed[1:]
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before
    # 実行（再読み込みする）
    page.reload()
    # 検証
    expect(panel.locator("[data-part=over]")).to_contain_text("タブの並び順")
    assert cast('object', page.evaluate(tabs_script)) == changed
    # 実行（既定に戻す）
    panel.get_by_role("button", name="既定に戻す").click()
    # 検証
    expect(panel).to_contain_text("ワークスペースの既定のまま表示しています。")
    assert cast('object', page.evaluate(tabs_script)) == default
    assert as_dict(cast('object', page.evaluate(prefs_script))).get("tabOrder") is None


def test_normal_when_comment_search_mismatched(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread
) -> None:
    """無いスレッド・無いタグを指す値と、コメントの一覧を開いていないときのコメントの値を除外して開く（正常系）。"""
    # 準備
    url, _ = write_review_preview(make_item("D-1"), threads=(make_thread("TH-1", tags=["画面"]),))
    # 実行
    open_spa(page, url, "?panel=comments&thread=TH-99&ttag=無いタグ")
    # 検証
    expect(page.get_by_role("dialog", name="コメント").get_by_role("group", name="スレッドの状態で絞る")).to_be_visible()
    page.wait_for_function("() => location.search === '?panel=comments'")
    # 実行
    open_spa(page, url, "?tab=decisions&thread=TH-1&review=1")
    # 検証
    page.wait_for_function("() => location.search === '?tab=decisions'")
    expect(page.get_by_role("dialog", name="コメント")).to_have_count(0)


def test_error_when_comment_body_empty(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """空白だけの本文は溜めずに理由を出す（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    posted: list[str] = []
    page.on("request", lambda request: posted.append(request.url) if request.method == "POST" and request.url.endswith("/api/comments") else None)
    # 実行
    field = panel.get_by_role("textbox", name="D-1 へのコメント")
    field.fill("   ")
    field.press("Control+Enter")
    # 検証
    expect(panel.locator("form[data-id='D-1'] [role=status]")).to_have_text("コメントを入れてから追加してください。")
    assert posted == []
    expect(page.locator(COMMENTS_BUTTON)).to_have_attribute("aria-label", "コメント（レビュー中 0 件）")
    assert _workspace_yaml(root, "comments.yaml") is None


def test_error_when_comment_server_unreachable(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer, page: Page
) -> None:
    """サーバーが止まった後に溜めると、本文を残して届かなかった理由を出す（異常系）。"""
    # 準備
    server = start_server()
    root = make_workspace(make_item("D-1"))
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None
    errors = watch_console(page)
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    field = panel.get_by_role("textbox", name="D-1 へのコメント")
    # 実行（server_stop で常駐サーバーを止めてから溜める）
    server.call("server_stop")
    server.wait_exit()
    field.fill("止まった後のコメント")
    panel.get_by_role("button", name="レビューに追加").click()
    # 検証
    expect(panel.locator("form[data-id='D-1'] [role=status]")).to_contain_text("サーバーが止まっています。")
    expect(field).to_have_value("止まった後のコメント")
    expect(panel.get_by_role("button", name="レビューに追加")).to_be_enabled()
    assert errors.exceptions == []


def test_error_when_comment_send_stale(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_comment: MakeComment, call_tool: CallTool) -> None:
    """まとめて送信の 409 では、箇所が合わない書き込みの行に理由を出し、どれも送信しない（異常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("A-1", title="手引き"),
        comments=(make_comment("C-1", target="A-1", loc={"kind": "body", "quote": "三行目の文", "prefix": "", "suffix": ""}, body="言い換える"),),
        bodies={"A-1.mark.md": THREE_LINE_BODY},
    )
    errors = watch_console(page)
    open_spa(page, url, "?panel=comments&review=1")
    panel = page.get_by_role("dialog", name="コメント")
    expect(panel.locator("li[data-comment='C-1']")).to_be_visible()
    # 実行（A-1 の本文を 1 行にしてから、まとめて送信）
    updated = write_tool(call_tool, "update", workspace=str(root), id="A-1", item={"body_markdown": "一行だけ\n"})
    assert updated.is_error is False, updated.text
    panel.get_by_role("button", name="まとめて送信（1 件）").click()
    # 検証
    row = panel.locator("li[data-comment='C-1']")
    expect(row.get_by_role("alert")).to_be_visible()
    expect(row.get_by_role("button", name="箇所を解除")).to_be_visible()
    assert [item["id"] for item in as_dicts(as_dict(_workspace_yaml(root, "comments.yaml"))["items"])] == ["C-1"]
    assert as_dict(_workspace_yaml(root, "threads.yaml") or {"items": []})["items"] == []
    assert errors.exceptions == []


def test_normal_when_duplicate_ids(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """同じ ID の項目が 2 件になったら、トップバーの下に重なった ID の通知を出し、閉じると隠す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=decisions")
    duplicated = [make_item("D-1"), make_item("D-1", title="もう 1 件")]
    # 実行
    (root / RECORD_DIR / "decisions.yaml").write_text(
        yaml.safe_dump({"items": duplicated}, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    notice = page.get_by_role("alert").filter(has_text="同じ ID の項目が 2 件あります")
    expect(notice).to_be_visible()
    text = " ".join(notice.inner_text().split())
    notice.get_by_role("button", name="通知を閉じる").click()
    # 検証
    assert "D-1 が重なりました。片方の ID を変更してください。" in text
    expect(notice).to_have_count(0)


# 止めた常駐サーバーのポートを再起動まで空けておくため、ほかのプロセスが空きポートを取らない直列で実行する
@pytest.mark.serial_integration
def test_normal_when_duplicate_ids_resolved_while_disconnected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    page: Page,
) -> None:
    """書き換えの通知が切れている間に重なりが無くなったら、再接続の後に重なった ID の通知を隠す（正常系）。"""
    # 準備（再起動も同じポートで待ち受けるよう、常駐サーバーのポートを決めて指定する）
    port_env = {PORT_ENV: str(free_port())}
    server = start_server(extra_env=port_env)
    root = make_workspace(make_item("D-1"), make_item("D-1", title="もう 1 件"))
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]))
    notice = page.get_by_role("alert").filter(has_text="同じ ID の項目が 2 件あります")
    expect(notice).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    # 実行（常駐サーバーが止まっている間に、D-1 を 1 件にする）
    _stop_server(server, page)
    write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [make_item("D-1")]})
    start_server(extra_env=port_env).call("preview_url", workspace=str(root))
    page.wait_for_selector(CONNECTION, state="detached", timeout=UPDATE_TIMEOUT_MS)
    # 検証
    expect(notice).to_have_count(0, timeout=UPDATE_TIMEOUT_MS)


# 止めた常駐サーバーのポートを再起動まで空けておくため、ほかのプロセスが空きポートを取らない直列で実行する
@pytest.mark.serial_integration
def test_normal_when_duplicate_ids_closed_before_disconnected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    page: Page,
) -> None:
    """利用者が閉じた重なった ID の通知は、同じ重なりが続いていれば、再接続の後も出さない（正常系）。"""
    # 準備（再起動も同じポートで待ち受けるよう、常駐サーバーのポートを決めて指定する）
    port_env = {PORT_ENV: str(free_port())}
    server = start_server(extra_env=port_env)
    root = make_workspace(make_item("D-1"), make_item("D-1", title="もう 1 件"))
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]))
    notice = page.get_by_role("alert").filter(has_text="同じ ID の項目が 2 件あります")
    expect(notice).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    # 実行（通知を閉じてから、常駐サーバーを再起動する）
    notice.get_by_role("button", name="通知を閉じる").click()
    expect(notice).to_have_count(0)
    _stop_server(server, page)
    start_server(extra_env=port_env).call("preview_url", workspace=str(root))
    page.wait_for_selector(CONNECTION, state="detached", timeout=UPDATE_TIMEOUT_MS)
    # 検証
    page.wait_for_timeout(RECONNECTED_QUIET_MS)
    expect(notice).to_have_count(0)


def test_normal_when_embedded_files(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """本文の ../files/{名前} を配信の /w/{workspace}/files/{名前} に解決して、動画・画像を描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": EMBEDDED_FILES_BODY})
    put_embedded_files(root)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    workspace_base = urlsplit(as_str(served.data["url"])).path.rsplit("/", 1)[0]
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    video = panel.locator("video")
    image = panel.locator("img")
    # 本文のファイルは、HEAD で取得したバージョンを `?v=` に付けた URL で要求する
    expect(video).to_have_attribute("src", re.compile(rf"^{re.escape(workspace_base)}/files/clip\.mp4\?v=.+"), timeout=UPDATE_TIMEOUT_MS)
    expect(image).to_have_attribute("src", re.compile(rf"^{re.escape(workspace_base)}/files/shot\.png\?v=.+"))
    # 検証
    expect(video).to_have_js_property("error", None)
    page.wait_for_function("(v) => v.readyState >= 1", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_function("(i) => i.complete && i.naturalWidth > 0", arg=image.element_handle(), timeout=UPDATE_TIMEOUT_MS)


# 取り込みのマーカーを 3 つ持つ資料 A-1 の本文
INCLUDES_BODY = """# 取り込みの見本

<!-- include: {"path": "../files/prompt.txt"} -->

<!-- include: {"path": "parts/overview.mark.md"} -->

<!-- include: {"path": "A-2.mark.md", "heading": "決め方"} -->
"""

# 入れ子の取り込みと自分自身を指す取り込みを持つ docs/ の部品
INCLUDES_PART = """## 部品の概要

部品の本文。

<!-- include: {"path": "../../files/prompt.txt"} -->

<!-- include: {"path": "overview.mark.md"} -->
"""

# 資料 A-2（見出し「決め方」を持つ）
INCLUDES_A2 = "# ほかの資料\n\n## 決め方\n\nほかの資料の決め方の本文。\n\n## 対象外\n\n取り込まない段落。\n"


def _text_requests(page: Page) -> list[str]:
    """画面がテキストの取得（`/text/`）へ送信した要求のパス（ワークスペースの直下からのパス）を集め始め、集めた先を返却する。"""
    paths: list[str] = []
    page.on("request", lambda request: paths.append(urlsplit(request.url).path.split("/text/", 1)[1]) if "/text/" in urlsplit(request.url).path else None)
    return paths


def test_normal_when_includes(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """本文の取り込みのマーカーの取り込み先を /w/{workspace}/text/ で入れ子まで取得し、マーカーの場所に描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", title="取り込む資料"), make_item("A-2", title="ほかの資料"), bodies={"A-1.mark.md": INCLUDES_BODY, "A-2.mark.md": INCLUDES_A2})
    (root / "docs" / "parts").mkdir(parents=True)
    (root / "docs" / "parts" / "overview.mark.md").write_text(INCLUDES_PART, encoding="utf-8")
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text("プロンプトの 1 行目\n", encoding="utf-8")
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    requests = _text_requests(page)
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(panel.get_by_text("ほかの資料の決め方の本文。")).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    expect(panel.get_by_text("部品の本文。")).to_be_visible()
    expect(panel.get_by_text("プロンプトの 1 行目")).to_have_count(2)
    expect(panel.get_by_text("取り込まない段落。")).to_have_count(0)
    assert sorted(requests) == ["docs/A-2.mark.md", "docs/parts/overview.mark.md", "files/prompt.txt"]


def test_error_when_include_unavailable(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """外部を指すパスは要求せず、取得できない取り込み先の場所には記載の警告を出してほかの本文を描く（異常系）。"""
    # 準備
    body = '前の段落。\n\n<!-- include: {"path": "../files/missing.txt"} -->\n\n<!-- include: {"path": "../../outside.txt"} -->\n\n後ろの段落。\n'
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": body})
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    requests = _text_requests(page)
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(panel.get_by_text("記載の警告")).to_have_count(2, timeout=UPDATE_TIMEOUT_MS)
    expect(panel.get_by_text("前の段落。")).to_be_visible()
    expect(panel.get_by_text("後ろの段落。")).to_be_visible()
    expect(page.get_by_role("alert")).to_have_count(0)
    assert requests == ["files/missing.txt"]


def _export_url(call_tool: CallTool, root: Path, out: Path) -> str:
    """ワークスペースを `out` へ書き出し、書き出した HTML の `file://` の URL を返却する。"""
    result = call_tool("export", workspace=str(root), out=str(out))
    assert result.is_error is False, result.text
    return out.as_uri()


def test_normal_when_exported_offline(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, tmp_path: Path
) -> None:
    """配る書き出しを `file://` で開くと、外部への要求をせずに概要と詳細の本文・mermaid と map の図を描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", status="下書き", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": EXPORT_BODY})
    url = _export_url(call_tool, root, tmp_path / "配る.html")
    blocked: list[str] = []

    def _block(route: Route) -> None:
        """`file:` 以外への要求を数えて失敗させる。"""
        blocked.append(route.request.url)
        route.abort()

    page.route(lambda request_url: not request_url.startswith("file:"), _block)
    console = watch_console(page)
    # 実行
    page.goto(url)
    page.wait_for_selector("#tile-open", timeout=SPA_RENDER_TIMEOUT_MS)
    # 検証（タブのバーに「CLAUDE.md」が無い）
    expect(page.locator('nav[aria-label="項目の種類"] a[data-tab="decisions"]')).to_be_visible()
    expect(page.locator(CLAUDE_MD_TAB)).to_have_count(0)
    # 実行（A-1 の詳細へ移る）
    page.goto(f"{url}#/?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    panel.locator(".mermaid svg").first.wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    panel.locator(MAP_NODE_NAMES).first.wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 検証
    expect(panel.get_by_role("heading", name="流れ")).to_be_visible()
    expect(panel.locator(MAP_NODE_NAMES, has_text="構成の左")).to_have_count(1)
    assert "X[構成の左]" not in page.inner_text("body")
    assert blocked == []
    assert console.messages == []
    assert console.exceptions == []


def test_normal_when_exported_read_only(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, tmp_path: Path
) -> None:
    """配る書き出しは、項目の追加・編集・確認済み・コメント・保存待ち・ワークスペースの既定にするの操作を出さない（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1", status="進行中"))
    _write_favorites(root, ["T-1"])
    url = _export_url(call_tool, root, tmp_path / "配る.html")
    # 実行
    page.goto(f"{url}#/?tab=tasks&id=T-1")
    page.wait_for_selector(SPA_CONTENT_SELECTOR, state="attached", timeout=SPA_RENDER_TIMEOUT_MS)
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel).to_be_visible()
    header = page.locator("header")
    page.get_by_role("button", name="表示の設定").click()
    settings = page.get_by_role("dialog", name="表示の設定")
    expect(settings).to_be_visible()
    # 検証
    expect(header.get_by_role("button", name=re.compile(r"^コメント"))).to_have_count(0)
    expect(header.get_by_role("button", name=re.compile(r"^保存待ち"))).to_have_count(0)
    expect(page.get_by_role("button", name="タスクの項目を追加")).to_have_count(0)
    expect(panel.get_by_role("button", name="編集する")).to_have_count(0)
    expect(panel.get_by_role("button", name=re.compile("確認済み"))).to_have_count(0)
    expect(panel.get_by_role("button", name="T-1 のコメントの一覧を開く")).to_have_count(0)
    expect(panel.get_by_role("textbox")).to_have_count(0)
    expect(settings.get_by_role("button", name="ワークスペースの既定にする")).to_have_count(0)
    expect(panel.get_by_role("button", name="パスをコピー")).to_have_count(0)
    for star in (panel.get_by_role("button", name=re.compile("をお気に入りに登録$")), page.locator("[data-card='T-1']").get_by_role("button", name=re.compile("をお気に入りに登録$"))):
        expect(star).to_have_attribute("aria-pressed", "true")
        expect(star).to_be_disabled()


def test_normal_when_exported_includes(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, tmp_path: Path
) -> None:
    """配る書き出しは、取り込みのマーカーの取り込み先を記録の `include_texts` から描き、外部へ要求しない（正常系）。"""
    # 準備
    body = '前の段落。\n\n<!-- include: {"path": "../files/prompt.txt"} -->\n\n<!-- include: {"path": "../files/missing.txt"} -->\n\n後ろの段落。\n'
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": body})
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text("プロンプトの 1 行目\n", encoding="utf-8")
    url = _export_url(call_tool, root, tmp_path / "配る.html")
    blocked: list[str] = []

    def _block(route: Route) -> None:
        """`file:` 以外への要求を数えて失敗させる。"""
        blocked.append(route.request.url)
        route.abort()

    page.route(lambda request_url: not request_url.startswith("file:"), _block)
    console = watch_console(page)
    # 実行
    page.goto(url)
    page.wait_for_selector("#tile-open", timeout=SPA_RENDER_TIMEOUT_MS)
    page.goto(f"{url}#/?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(panel.get_by_text("プロンプトの 1 行目")).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    expect(panel.get_by_text("記載の警告")).to_have_count(1)
    expect(panel.get_by_text("前の段落。")).to_be_visible()
    expect(panel.get_by_text("後ろの段落。")).to_be_visible()
    assert blocked == []
    assert console.messages == []
    assert console.exceptions == []


# ─── mdmark の develop の先頭の配布物（インターフェース定義『プレビューを開く』の制約「描画のライブラリ」） ───

# mdmark の develop の先頭の配布物で描く検討事項の本文（見出し・表・Mermaid の図）
LATEST_MDMARK_BODY = BODY_WITH_DIAGRAM + """
| 列 | 値 |
| --- | --- |
| 行の名前 | 行の値 |
"""

# 読み込めなかったライブラリの通知の文言
LIBRARY_NOTICE = "読み込めなかったライブラリ"

# mdmark の配布物の JavaScript の URL（jsDelivr の npm の URL のバージョンを取り出す）
MDMARK_JS_URL = re.compile(r"^https://cdn\.jsdelivr\.net/npm/@shuhei_nishikawa/mdmark@([^/]+)/dist/index\.js$")

# dist-tags.develop が指す完全なバージョン
DEVELOP_BUILD_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-develop\.[0-9a-f]+")


def test_normal_when_mdmark_latest(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """mdmark のバージョンを設定しないワークスペースを開くと、dist-tags.develop が指す配布物で詳細パネルの本文を描く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="本文あり", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": LATEST_MDMARK_BODY})
    requested: list[str] = []
    page.on("request", lambda request: requested.append(request.url))
    console = watch_console(page)
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    expect(panel.get_by_role("heading", name="流れ")).to_be_visible(timeout=SPA_RENDER_TIMEOUT_MS)
    # 検証
    mdmark_ref = cast("str", page.evaluate("async () => (await (await fetch('api/records')).json()).mdmark_ref"))
    assert DEVELOP_BUILD_VERSION.fullmatch(mdmark_ref), mdmark_ref
    refs = [match.group(1) for match in map(MDMARK_JS_URL.match, requested) if match is not None]
    assert refs == [mdmark_ref]
    expect(panel.get_by_role("cell", name="行の値")).to_be_visible()
    expect(page.get_by_text(LIBRARY_NOTICE)).to_have_count(0)
    assert [message for message in console.messages if "TypeError" in message] == []
    assert console.exceptions == []


def test_normal_when_exported_with_mdmark_latest(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, tmp_path: Path
) -> None:
    """mdmark のバージョンを設定しないワークスペースの配る書き出しを開くと、中に持つ dist-tags.develop が指す配布物で本文と map の図を描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", status="下書き", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": EXPORT_BODY})
    url = _export_url(call_tool, root, tmp_path / "配る.html")
    console = watch_console(page)
    # 実行
    page.goto(url)
    page.wait_for_selector("#tile-open", timeout=SPA_RENDER_TIMEOUT_MS)
    page.goto(f"{url}#/?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    panel.locator(MAP_NODE_NAMES).first.wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 検証
    expect(panel.get_by_role("heading", name="流れ")).to_be_visible()
    expect(panel.locator(MAP_NODE_NAMES, has_text="構成の左")).to_have_count(1)
    expect(page.get_by_text(LIBRARY_NOTICE)).to_have_count(0)
    assert [message for message in console.messages if "TypeError" in message] == []
    assert console.exceptions == []


# ─── 横幅（デザイン方針の「横幅」） ───

# 動作環境の最も狭い画面の幅
NARROWEST_SIZE: ViewportSize = {"width": 360, "height": 800}

# 改行の無い長いタイトル（長い URL を含む）
_LONG_TITLE = f"{'改行の無い長いタイトル' * 8}https://example.com/{'segment' * 20}"

# 列が多く画面の幅を超える表を持つ資料の本文
_WIDE_TABLE_BODY = (
    "| " + " | ".join(f"列{n}" for n in range(1, 13)) + " |\n"
    + "| " + " | ".join("---" for _ in range(12)) + " |\n"
    + "| " + " | ".join(f"値{n}の長い文字列" for n in range(1, 13)) + " |\n\n"
    + f"https://example.com/{'very-long-path-segment-' * 15}end\n"
)


@pytest.mark.parametrize(
    "search",
    [
        "?tab=overview",
        "?tab=decisions",
        "?tab=tasks",
        "?tab=docs",
        "?tab=settings",
        "?tab=decisions&id=D-1",
        "?tab=docs&id=A-1",
    ],
)
def test_normal_when_narrowest_no_horizontal_scroll(
    page: Page, write_preview: WritePreview, make_item: MakeItem, search: str
) -> None:
    """幅 360px で、改行の無い長いタイトルと列の多い表を持つ記録を開いても、ページは横にスクロールしない（正常系）。"""
    # 準備
    url = write_preview(
        make_item("D-1", title=_LONG_TITLE),
        make_item("T-1", title=_LONG_TITLE),
        make_item("A-1", title=_LONG_TITLE, body="../docs/A-1.mark.md"),
        bodies={"A-1.mark.md": _WIDE_TABLE_BODY},
    )
    page.set_viewport_size(NARROWEST_SIZE)
    # 実行
    open_spa(page, url, search)
    wait_layout_settled(page)
    # 検証
    assert cast('object', page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")), cast('object', page.evaluate(
        "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
    ))
    # 資料の詳細: 閉じるボタンが画面の中に残り、コメントの入力欄が表示の幅に収まる（画面設計『資料』の補足「横幅」）
    if "id=A-1" in search:
        detail = page.get_by_role("complementary", name="詳細")
        for control in (detail.get_by_role("button", name="詳細を閉じる"), detail.get_by_role("textbox", name="A-1 へのコメント")):
            box = control.bounding_box()
            assert box is not None
            assert box["x"] >= 0
            assert box["x"] + box["width"] <= NARROWEST_SIZE["width"] + 1


# 端末の保存領域のキー（サーバーの配信では末尾に `:{workspace}` を付ける）
_PREFS_KEY_JS = "'mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')"


def _snapshot(root: Path) -> dict[str, bytes]:
    """ワークスペースの記録と設定のファイルの中身を、相対パスごとに返却する（開いた時刻のマーカーは除く）。"""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and ".git" not in path.parts and path.name != ".mindstella-opened"
    }


def _favorites_file(root: Path) -> Path:
    """ワークスペースの favorites.yaml のパスを返却する。"""
    return root / ".mindstella" / "favorites.yaml"


def _write_favorites(root: Path, ids: list[str]) -> None:
    """favorites.yaml に ID の並びを書き込む。"""
    items = [{"id": item_id, "added": "2026-11-28T00:00:00+00:00"} for item_id in ids]
    _favorites_file(root).write_text(yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _favorite_ids(root: Path) -> list[str]:
    """favorites.yaml の ID の並びを読み込む（無ければ空）。"""
    if not _favorites_file(root).exists():
        return []
    return [as_str(row["id"]) for row in as_dicts(as_dict(cast('object', yaml.safe_load(_favorites_file(root).read_text(encoding="utf-8"))))["items"])]


def _seed_local(page: Page, prefs: dict[str, object]) -> None:
    """画面を開く前に、端末の保存領域へ値を 1 回だけ入れる（再読み込みでは入れ直さない）。"""
    page.add_init_script(
        "try { if (!sessionStorage.getItem('favorites-seeded')) {"
        f" localStorage.setItem({_PREFS_KEY_JS}, {json.dumps(json.dumps(prefs))});"
        " sessionStorage.setItem('favorites-seeded', '1'); } } catch (e) {}"
    )


def _local_prefs(page: Page) -> dict[str, object]:
    """端末の保存領域の値を返却する。"""
    prefs = cast("dict[str, object]", json.loads(cast("str", page.evaluate(f"localStorage.getItem({_PREFS_KEY_JS}) ?? '{{}}'"))))
    return prefs


def _three_docs(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """資料 A-1・A-2・A-3 を持つワークスペースを作る。"""
    return make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        make_item("A-3"),
        bodies={"A-1.mark.md": "資料 1\n", "A-2.mark.md": "資料 2\n", "A-3.mark.md": "資料 3\n"},
    )


def test_normal_when_favorites(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """お気に入りだけで絞り込んで開き、チップの × で解除するとお気に入りを先頭に並べ、記録と設定を書き換えない（正常系）。"""
    # 準備
    root = _three_docs(make_workspace, make_item)
    _write_favorites(root, ["A-3", "A-9"])
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    before = _snapshot(root)
    _seed_local(page, {"favoritesOnly": True})
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&sort=id")
    cards = page.locator("[data-card]")
    # 検証
    clear = page.get_by_role("button", name="お気に入りのみ の条件を解除")
    expect(clear).to_be_visible()
    expect(cards).to_have_count(1)
    expect(cards.first).to_have_attribute("data-card", "A-3")
    expect(page.locator("[data-card='A-9']")).to_have_count(0)
    # 実行（チップの × で解除する）
    clear.click()
    # 検証
    expect(clear).to_have_count(0)
    expect(cards).to_have_count(3)
    assert cast('object', cards.evaluate_all("(cards) => cards.map((card) => card.dataset.card)")) == ["A-3", "A-1", "A-2"]
    assert _local_prefs(page).get("favoritesOnly") is None
    assert _favorite_ids(root) == ["A-3", "A-9"]
    assert _snapshot(root) == before


def test_normal_when_local_favorites_migrated(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """前のバージョンの端末の favorites のうち記録にある ID だけをワークスペースのお気に入りへ移し、端末の値を削除する（正常系）。"""
    # 準備
    root = _three_docs(make_workspace, make_item)
    _write_favorites(root, ["A-1"])
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    _seed_local(page, {"favorites": ["A-3", "A-9"]})
    posts: list[dict[str, object]] = []
    page.on("request", lambda request: posts.append(as_dict(cast('object', json.loads(request.post_data or "{}")))) if request.method == "POST" and request.url.endswith("/api/favorites") else None)
    # 実行
    with page.expect_response("**/api/favorites"):
        open_spa(page, as_str(served.data["url"]), "?tab=docs&sort=id")
    cards = page.locator("[data-card]")
    # 検証
    expect(page.locator("[data-card='A-3'] [data-favorite]")).to_have_attribute("aria-pressed", "true")
    assert cast('object', cards.evaluate_all("(cards) => cards.map((card) => card.dataset.card)")) == ["A-1", "A-3", "A-2"]
    expect(page.locator("[data-card='A-1'] [data-favorite]")).to_have_attribute("aria-pressed", "true")
    assert posts == [{"id": "A-3", "favorite": True}]
    assert _favorite_ids(root) == ["A-1", "A-3"]
    assert "favorites" not in _local_prefs(page)


def test_normal_when_migration_failed(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """登録の要求が 200 でなければ、端末の前のバージョンの favorites を残し、画面に出さない（正常系）。"""
    # 準備
    root = _three_docs(make_workspace, make_item)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    _seed_local(page, {"favorites": ["A-3"]})
    failed: list[str] = []

    def _fail(route: Route) -> None:
        """登録の要求だけを 500 にする。"""
        failed.append(route.request.url)
        route.fulfill(status=500, content_type="application/problem+json", body=json.dumps({"type": "about:blank", "title": "Error", "status": 500, "detail": "書き込めません"}))

    page.route("**/api/favorites", _fail)
    # 実行
    with page.expect_request("**/api/favorites"):
        open_spa(page, as_str(served.data["url"]), "?tab=docs&sort=id")
    cards = page.locator("[data-card]")
    # 検証
    expect(cards).to_have_count(3)
    assert len(failed) == 1
    assert cast('object', cards.evaluate_all("(cards) => cards.map((card) => card.dataset.card)")) == ["A-1", "A-2", "A-3"]
    expect(page.locator("[data-favorite][aria-pressed='true']")).to_have_count(0)
    assert _local_prefs(page).get("favorites") == ["A-3"]
    expect(page.get_by_text("お気に入りを変更できませんでした")).to_have_count(0)
    assert _favorite_ids(root) == []


@pytest.fixture
def outside_page() -> Iterator[str]:
    """別のポートで 1 枚のページを配り、その URL を返却する（テストの後に止める）。"""
    body = b"<!doctype html><title>outside</title><p>outside</p>"

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)

        @override
        def log_message(self, format: str, *args: object) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", free_port()), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/outside"
    finally:
        server.shutdown()
        server.server_close()


def test_normal_when_external_links(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
    call_tool: CallTool,
    page: Page,
    outside_page: str,
) -> None:
    """本文とスレッドの書き込みの別のオリジンを指すリンクを新規タブで開き、項目の ID のリンクは今のタブで開く（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", title="手引き"),
        make_item("D-1", title="記録の形", status="未決定"),
        bodies={"A-1.mark.md": f"[外のページ]({outside_page}) と D-1 を見る。\n"},
    )
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", author="ai", body=f"参考: {outside_page}"), summary="参考のページ"))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    body_link = panel.locator(f'.md a[href="{outside_page}"]')
    expect(body_link).to_have_attribute("target", "_blank", timeout=UPDATE_TIMEOUT_MS)
    expect(body_link).to_have_attribute("rel", "noopener noreferrer")
    before = page.url
    # 実行（本文の外部のページへのリンク）
    with page.context.expect_page() as opened:
        body_link.click()
    # 検証
    assert opened.value.url == outside_page
    assert page.url == before
    opened.value.close()
    # 実行・検証（本文の D-1 は今のタブ）
    id_link = panel.locator('.md a[data-id="D-1"], .md a[href="#id=D-1"]').first
    assert id_link.get_attribute("target") is None
    id_link.click()
    page.wait_for_url(re.compile(r"id=D-1"))
    assert len(page.context.pages) == 1
    # 実行（スレッドの書き込みの外部のページの URL）
    open_spa(page, as_str(served.data["url"]), "?tab=docs&panel=comments&thread=TH-1")
    post_link = page.locator(f'a[href="{outside_page}"]').first
    expect(post_link).to_have_attribute("target", "_blank", timeout=UPDATE_TIMEOUT_MS)
    with page.context.expect_page() as opened_post:
        post_link.click()
    # 検証
    assert opened_post.value.url == outside_page
    assert len(page.context.pages) == 2


# 言語 markdown と言語 python のコードブロックを持つ本文
CODE_BLOCKS_BODY = """# 手引き

```markdown
## 見出し

- 項目
  - 入れ子の項目
```

```python
def total(items):
    result = 0
    for item in items:
        if item > 0:
            result += item
    return result
```
"""


def test_normal_when_code_blocks(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """本文のコードブロックを mdmark のバー・行の部品・色分けで描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", title="手引き"), bodies={"A-1.mark.md": CODE_BLOCKS_BODY})
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    errors = watch_console(page)
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    blocks = panel.locator(".md .mdmark-code")
    expect(blocks).to_have_count(2, timeout=UPDATE_TIMEOUT_MS)
    markdown, python = blocks.nth(0), blocks.nth(1)
    raw = markdown.locator("button.mdmark-code-raw")
    expect(raw).to_have_attribute("aria-pressed", "false")
    rendered = markdown.inner_text()
    raw.click()
    # 検証（markdown は描いた結果から元の Markdown に切り替わる）
    expect(raw).to_have_attribute("aria-pressed", "true")
    assert "## 見出し" not in rendered
    expect(markdown.locator("pre")).to_contain_text("## 見出し")
    # 検証（python は字下げの縦線・行の開閉・色分けを持つ）
    expect(python.locator('.mdmark-code-line[data-indent="2"]')).not_to_have_count(0)
    expect(python.locator("button.mdmark-code-fold")).not_to_have_count(0)
    expect(python.locator(".hljs-keyword")).not_to_have_count(0)
    # 検証（言語の札とコピーのボタンはコードブロック 1 つに 1 つずつ）
    for block in (markdown, python):
        expect(block.locator(".mdmark-code-lang")).to_have_count(1)
        expect(block.locator("button.mdmark-code-copy")).to_have_count(1)
    expect(panel.locator(".md button.code-copy, .md .code-lang")).to_have_count(0)
    assert errors.messages == []
    assert errors.exceptions == []


# 表のセルの中に音声を埋め込んだ資料の本文（「今」は配置し、「無い」は配置しない）
TABLE_CELL_MEDIA_BODY = "| 場面 | 音声 |\n| --- | --- |\n| 今 | ![今](../files/se-now.m4a) |\n| 無い | ![無い](../files/missing.m4a) |\n"


def test_normal_when_media_in_table_cell(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """表のセルの中の再生のボタンが配信のパスを指し、押すまで要求せず、押すとダイアログで再生し、ファイルが無いときは再生のボタンの後ろに警告を出す（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": TABLE_CELL_MEDIA_BODY})
    files = root / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / "se-now.m4a").write_bytes(CLIP_MP4)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    workspace_base = urlsplit(as_str(served.data["url"])).path.rsplit("/", 1)[0]
    requested: list[str] = []
    # 本文のファイルの中身の要求（バージョンを取得する HEAD は数えない）
    page.on("request", lambda request: requested.append(urlsplit(request.url).path) if "/files/" in request.url and request.method == "GET" else None)
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    now = panel.locator("td button.mdmark-media-open").nth(0)
    missing = panel.locator("td button.mdmark-media-open").nth(1)
    expect(now).to_have_attribute("data-media-src", re.compile(rf"^{re.escape(workspace_base)}/files/se-now\.m4a\?v=.+"), timeout=UPDATE_TIMEOUT_MS)
    expect(missing).to_have_attribute("data-media-src", f"{workspace_base}/files/missing.m4a")
    # 検証（押す前は要求しない）
    assert requested == []
    # 実行
    now.click()
    # 検証
    audio = page.locator("dialog.mdmark-media-modal audio")
    expect(audio).to_have_attribute("src", re.compile(rf"^{re.escape(workspace_base)}/files/se-now\.m4a\?v=.+"))
    page.wait_for_function("(a) => a.readyState >= 1 && a.error === null", arg=audio.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    expect(panel.locator(".embed-warning")).to_have_count(0)
    # 実行
    page.keyboard.press("Escape")
    expect(page.locator("dialog.mdmark-media-modal")).to_have_count(0)
    missing.click()
    # 検証
    warning = panel.locator("td .embed-warning")
    expect(warning).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    expect(warning).to_contain_text("ファイルが見つかりません。本文のパス: ../files/missing.m4a")
    assert cast('object', missing.evaluate("(button) => button.nextElementSibling?.classList.contains('embed-warning') === true"))


# 資料 A-30 の ID を持つ検討事項 D-1 の本文
LOCATE_LINK_BODY = "資料 A-30 を参照する。\n"


def test_normal_when_locate_in_list(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """本文のリンクで開いた資料を「一覧で場所を表示する」で、資料の画面の既定の表示形式の一覧に移して画面に入れる（正常系）。"""
    # 準備
    docs = [make_item(f"A-{n}", updated=f"2026-11-{31 - n:02d}T00:00:00+00:00") for n in range(1, 31)]
    root = make_workspace(make_item("D-1", body="../docs/D-1.mark.md"), *docs, bodies={"D-1.mark.md": LOCATE_LINK_BODY})
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&view=board&f.status=%E6%9C%AA%E6%B1%BA%E5%AE%9A&id=D-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行
    panel.get_by_role("link", name="A-30").first.click()
    # 検証
    expect(page).to_have_url(re.compile(r"id=A-30"))
    params = dict(re.findall(r"[?&]([^=&]+)=([^&]*)", page.url))
    assert params.get("tab") == "decisions"
    before = cast('object', page.evaluate("history.length"))
    # 実行
    panel.get_by_role("button", name="一覧で場所を表示する").click()
    # 検証
    card = page.locator('[data-card="A-30"]')
    expect(card).to_be_in_viewport(timeout=UPDATE_TIMEOUT_MS)
    expect(card.locator('button[data-id="A-30"]')).to_have_attribute("aria-current", "true")
    params = dict(re.findall(r"[?&]([^=&]+)=([^&]*)", page.url))
    assert (params.get("tab"), params.get("id"), "view" in params, "f.status" in params) == ("docs", "A-30", False, False)
    assert cast('object', page.evaluate("history.length")) == before
    expect(panel).to_be_visible()


def test_normal_when_sibling_keys_after_locate(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「一覧で場所を表示する」を押すとフォーカスが一覧の行へ移り、↑・↓ と `k`・`j` で前後の項目へ移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*(make_item(f"D-{number}", status="未決定") for number in (1, 2, 3)))
    open_spa(page, url, "?tab=decisions&view=table&id=D-2")
    panel = page.get_by_role("complementary", name="詳細")
    nav = panel.get_by_role("group", name="一覧の並び")
    locate = panel.get_by_role("button", name=LOCATE_NAME)
    expect(locate).to_be_visible()
    expect(nav).to_have_count(0)
    before = (page.url, cast('object', page.evaluate("history.length")))
    # 実行
    locate.click()
    # 検証
    expect(located_row(page, "D-2")).to_be_focused()
    expect(nav).to_have_text("2 / 3")
    assert (page.url, cast('object', page.evaluate("history.length"))) == before
    assert cast('object', page.evaluate("history.state.fromList")) is True
    # 実行・検証（↓ で D-3 へ移り、末尾の ↓ では移らない）
    page.keyboard.press("ArrowDown")
    expect(located_row(page, "D-3")).to_be_focused()
    expect(page).to_have_url(re.compile(r"id=D-3"))
    page.keyboard.press("ArrowDown")
    page.wait_for_timeout(KEY_SETTLE_MS)
    expect(located_row(page, "D-3")).to_be_focused()
    expect(page).to_have_url(re.compile(r"id=D-3"))
    # 実行・検証（`k` で D-2、`j` で D-3 へ移る）
    page.keyboard.press("k")
    expect(located_row(page, "D-2")).to_be_focused()
    expect(page).to_have_url(re.compile(r"id=D-2"))
    page.keyboard.press("j")
    expect(located_row(page, "D-3")).to_be_focused()
    page.keyboard.press("k")
    expect(located_row(page, "D-2")).to_be_focused()
    # 実行・検証（詳細パネルの本文にフォーカスがある間の ↑ では移らない）
    panel.get_by_role("region", name="詳細の本文").focus()
    page.keyboard.press("ArrowUp")
    page.wait_for_timeout(KEY_SETTLE_MS)
    expect(page).to_have_url(re.compile(r"id=D-2"))
    # 実行・検証（ボードでも同じ列の前後の項目へ移る）
    open_spa(page, url, "?tab=decisions&view=board&id=D-2")
    locate.click()
    expect(located_card(page, "D-2")).to_be_focused()
    page.keyboard.press("ArrowUp")
    expect(located_card(page, "D-1")).to_be_focused()
    page.keyboard.press("ArrowDown")
    expect(located_card(page, "D-2")).to_be_focused()
    expect(page).to_have_url(re.compile(r"id=D-2"))


# キーを押した後に、画面が変わらないことを確認するまで待つ時間（ms）
KEY_SETTLE_MS = 300


# 残っている録音の帯の文の始まり（D-1 のコメントの入力）
RESTORABLE_TEXT = "D-1 へのコメントの録音（"

# 端末に録音を残せないときの帯の文
NOT_SAVED_TEXT = "この端末に録音を残せないため、ページが読み込み直されると録音が失われます。"

# 端末に残した録音の数を数える（データベースが無ければ 0）
PERSISTED_COUNT_JS = """async () => {
  const names = (await indexedDB.databases()).map((database) => database.name);
  if (!names.includes("mindstella-voice")) return 0;
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open("mindstella-voice", 1);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const count = await new Promise((resolve, reject) => {
    const request = db.transaction("recordings").objectStore("recordings").count();
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  db.close();
  return count;
}"""

# IndexedDB を開けない端末にする
INDEXEDDB_UNAVAILABLE_SCRIPT = """
IDBFactory.prototype.open = function () {
  throw new DOMException("IndexedDB を開けない端末", "InvalidStateError");
};
"""


def _comment_bodies(root: Path) -> list[tuple[str, str]]:
    """レビュー中に溜まったコメントの向けた先と本文。"""
    path = root / RECORD_DIR / "comments.yaml"
    if not path.exists():
        return []
    items = as_dicts(as_dict(cast('object', yaml.safe_load(path.read_text(encoding="utf-8"))))["items"])
    return [(as_str(item["target"]), as_str(item["body"])) for item in items]


def test_normal_when_recording_restored(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """録音中に読み込み直すと、残っている録音の帯を出し、入力欄の「レビューに追加」でつないだ音声を文字起こしへ送信して、その全文をレビュー中に溜める（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    start_recording(page.locator("form[data-id='D-1']"))
    page.wait_for_timeout(PERSIST_WAIT_MS)
    # 実行（読み込み直す）
    page.reload()
    # 検証（残っている録音の帯と「入力欄を開く」が出て、× が無い）
    band = page.get_by_role("status").filter(has_text=RESTORABLE_TEXT)
    expect(band).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    band_row = band.locator("xpath=..")
    expect(band_row.get_by_role("button", name="入力欄を開く")).to_be_visible()
    expect(band_row.get_by_role("button", name="閉じる")).to_have_count(0)
    # 実行（入力欄を開く）
    band_row.get_by_role("button", name="入力欄を開く").click()
    # 検証（D-1 の詳細パネルのコメントの入力に「残っている録音を破棄」・✓ の「挿入」・「レビューに追加」が出て、「挿入」にフォーカスがある）
    form = page.locator("form[data-id='D-1']")
    assert_voice_buttons(form, [*RESTORED_BUTTONS, ADD_BUTTON])
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()
    expect(band).to_have_count(0)
    # 実行（レビューに追加）
    posts = watch_posts(page)
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証（文字起こしと追加を 1 回ずつ呼んで送信は呼ばず、D-1 への「案 A にする」がレビュー中の書き込みになる）
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    assert posts == ["/api/transcriptions", "/api/comments"]
    assert _comment_bodies(root) == [("D-1", "案 A にする")]
    assert not (root / RECORD_DIR / "threads.yaml").exists()
    assert len(fake.jobs) == 1
    # 実行（もう一度読み込み直す）
    with wait_transcription_status(page):
        page.reload()
    # 検証（帯が出ない）
    expect(page.locator("form[data-id='D-1']").get_by_role("button", name="音声で入力")).to_be_visible()
    expect(page.get_by_role("status").filter(has_text=RESTORABLE_TEXT)).to_have_count(0)


def test_error_when_recording_not_persisted(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """IndexedDB を開けないときも録音を続け、帯に端末に残せないことを出す（異常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.add_init_script(INDEXEDDB_UNAVAILABLE_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    # 実行（録音を始める）
    start_recording(form)
    # 検証（録音中の表示と、端末に残せないことの帯と × が出る）
    expect(page.get_by_role("button", name="音声入力中（D-1 へのコメント）。録音中の入力欄へ移動")).to_be_visible()
    band = page.get_by_role("status").filter(has_text=NOT_SAVED_TEXT)
    expect(band).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    expect(band.locator("xpath=..").get_by_role("button", name="閉じる")).to_be_visible()
    # 実行（挿入）
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（入力欄に結果が入り、レビュー中には溜めない）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    assert _comment_bodies(root) == []


def test_normal_when_recording_in_another_tab(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """同じワークスペースを別のタブで開いても、ほかのタブで録音中の録音を残っている録音として出さない（正常系）。"""
    # 準備（タブ A で録音する）
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.context.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    page.wait_for_timeout(PERSIST_WAIT_MS)
    # 実行（同じワークスペースをタブ B で開く）
    other = page.context.new_page()
    with wait_transcription_status(other):
        open_spa(other, url, "?tab=decisions&id=D-1")
    # 検証（タブ B に残っている録音の帯が出ず、マイクのボタンを押せる）
    assert_mic_ready(other.locator("form[data-id='D-1']"))
    expect(other.get_by_role("status").filter(has_text=RESTORABLE_TEXT)).to_have_count(0)
    # 実行（タブ A で挿入）
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（入力欄に結果が入り、端末に録音が残らない）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    assert _comment_bodies(root) == []
    page.wait_for_function(f"({PERSISTED_COUNT_JS})().then((count) => count === 0)", timeout=VOICE_TIMEOUT_MS)
    other.close()


# 本文に動画、表のセルに音声を持つ資料の本文
RECORDING_MEDIA_BODY = "打ち合わせの録画。\n\n![録画](../files/clip.mp4)\n\n| 場面 | 音声 |\n| --- | --- |\n| 今 | ![今](../files/voice.m4a) |\n"

# 録音中のマーカー
BLOCKED_MARK = 'button[aria-label="録音中のため再生できません"]'

# 録音中の再生位置のスライダー
SEEK_SLIDER = 'input[type="range"][aria-label="再生位置"]'

# 録音中に再生を押したときの帯の文
PLAYBACK_BLOCKED_TEXT = "録音中のため、動画・音声を再生できません。録音を終えてから再生してください。"

# 録音中の表示のボタン（A-1 のコメントの入力）
VOICE_INDICATOR = "音声入力中（A-1 へのコメント）。録音中の入力欄へ移動"

# 一時停止中の表示のボタン（A-1 のコメントの入力）
PAUSED_INDICATOR = "一時停止中（A-1 へのコメント）。録音中の入力欄へ移動"

# 動画・音声の再生を始めようとした（play のイベント）回数を数える（ページを読み込む前に入れる。すぐ止めた再生も数える）
PLAY_COUNTER_SCRIPT = """
window.__plays = 0;
document.addEventListener("play", () => { window.__plays += 1; }, true);
"""

# 録音中の経過の時間（録音中の入力欄の時間の表示。読み上げない `分:秒` の文字）
ELAPSED = re.compile(r"^\d+:\d{2}$")


def test_normal_when_media_played_while_recording(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """録音中・一時停止の間も再生位置のスライダーで再生位置を動かせ、再生は始めずに帯で知らせて録音を止めず、「挿入」の後は再生バーを戻す（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("A-1"), bodies={"A-1.mark.md": RECORDING_MEDIA_BODY})
    files = root / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / "clip.mp4").write_bytes(CLIP_4S_MP4)
    (files / "voice.m4a").write_bytes(CLIP_4S_MP4)
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.add_init_script(PLAY_COUNTER_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    video = panel.locator(".md:not(.md-value) video")
    expect(video).to_have_attribute("controls", "", timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_function("(v) => v.readyState >= 1", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    form = page.locator("form[data-id='A-1']")
    # 実行（録音を始め、本文の動画の再生位置を 3 秒へ動かす）
    start_recording(form)
    expect(video).not_to_have_attribute("controls", "")
    slider = panel.locator(f".md:not(.md-value) {SEEK_SLIDER}").first
    expect(slider).to_be_visible()
    expect(panel.locator(BLOCKED_MARK).first).to_be_visible()
    slider.fill("3")
    # 検証（再生位置だけが 3 秒になり、再生しない）
    page.wait_for_function("(v) => Math.abs(v.currentTime - 3) < 0.01", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    assert cast('object', video.evaluate("(v) => v.paused")) is True
    elapsed = form.locator("span[aria-hidden=true]").filter(has_text=ELAPSED).first
    before = elapsed.inner_text()
    # 実行（動画をクリックする）
    video.click()
    # 検証（再生せず、帯に通知と × が出て、録音中の表示が消えず、経過の時間が進む）
    band = page.get_by_role("status").filter(has_text=PLAYBACK_BLOCKED_TEXT)
    expect(band).to_be_visible()
    expect(band.locator("xpath=..").get_by_role("button", name="閉じる")).to_be_visible()
    assert cast('object', video.evaluate("(v) => v.paused")) is True
    expect(page.get_by_role("button", name=VOICE_INDICATOR)).to_be_visible()
    expect(elapsed).not_to_have_text(before, timeout=UPDATE_TIMEOUT_MS)
    # 実行（帯を閉じ、一時停止して、表のセルの再生のボタンで開いたダイアログの音声のマーカーを押す）
    band.locator("xpath=..").get_by_role("button", name="閉じる").click()
    expect(band).to_have_count(0)
    form.get_by_role("button", name="一時停止").click()
    paused_at = elapsed.inner_text()
    panel.locator("td button.mdmark-media-open").click()
    dialog = page.locator("dialog.mdmark-media-modal[open]")
    expect(dialog).to_be_visible()
    expect(dialog.locator(SEEK_SLIDER)).to_be_visible()
    # 検証（ダイアログを開いても再生を始めない）
    assert cast('object', dialog.locator("video, audio").first.evaluate("(m) => !m.autoplay")) is True
    assert cast('object', page.evaluate("window.__plays")) == 0
    dialog.locator(BLOCKED_MARK).click()
    # 検証（再生せず、帯に同じ通知を出し、一時停止のまま経過の時間が止まっている）
    expect(band).to_be_visible()
    expect(dialog.locator("audio")).to_be_hidden()
    assert cast('object', dialog.locator("audio").evaluate("(m) => m.paused")) is True
    expect(form.get_by_role("button", name="再開")).to_be_visible()
    expect(page.get_by_role("button", name=PAUSED_INDICATOR)).to_be_visible()
    assert elapsed.inner_text() == paused_at
    assert cast('object', page.evaluate("window.__plays")) == 0
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    # 実行（再開して「挿入」）
    form.get_by_role("button", name="再開").click()
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（1 回の文字起こしで入力欄に結果が入り、再生バーが戻って再生位置は 3 秒のまま、帯が閉じて動画を再生できる）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    assert _comment_bodies(root) == []
    assert len(fake.jobs) == 1
    expect(video).to_have_attribute("controls", "")
    expect(panel.locator(BLOCKED_MARK)).to_have_count(0)
    expect(panel.locator(SEEK_SLIDER)).to_have_count(0)
    assert abs(as_float(cast('object', video.evaluate("(v) => v.currentTime"))) - 3) < 0.01
    expect(band).to_have_count(0)
    video.evaluate("(v) => { v.muted = true; return v.play(); }")
    page.wait_for_function("(v) => !v.paused || v.ended", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)


# 行の詳細の中に配置する見出し
ROW_DETAIL_HEADING = "詳細の中の見出し"

# 80 行の表の 40 行目に、見出しと 60 行の表を持つ行の詳細を付けた資料の本文
ROW_DETAIL_BODY = (
    "| 名前 | 値 |\n| --- | --- |\n"
    + "".join(f"| 行{number} | 値 |\n" for number in range(1, 81))
    + f'\n<!-- row-detail: {{"at": 40}} -->\n\n### {ROW_DETAIL_HEADING}\n\n| 中の列 | 中の値 |\n| --- | --- |\n'
    + "".join(f"| 中{number} | 値 |\n" for number in range(1, 61))
    + "\n<!-- /row-detail -->\n"
)

# 本文のスクロール領域・外側の表の見出し行・行の詳細の見出し・中の表とその見出し行の、上端か下端の位置を返却する
ROW_DETAIL_POSITIONS_JS = """(outer) => {
    const inner = outer.querySelector('table');
    const box = (element) => element.getBoundingClientRect();
    let area = outer.parentElement;
    while (!(area.scrollHeight > area.clientHeight && getComputedStyle(area).overflowY === 'auto')) area = area.parentElement;
    return {
        areaTop: box(area).top,
        areaBottom: box(area).bottom,
        outerHeadBottom: box(outer.tHead.rows[0].cells[0]).bottom,
        headingTop: box(outer.querySelector('[data-heading]')).top,
        headingBottom: box(outer.querySelector('[data-heading]')).bottom,
        innerTop: box(inner).top,
        innerHeadTop: box(inner.tHead.rows[0].cells[0]).top,
    };
}"""


def test_normal_when_heading_in_row_detail_selected(page: Page, make_item: MakeItem, write_preview: WritePreview) -> None:
    """目次から表の閉じた行の詳細の中の見出しへ移ると、その詳細を開き、表の見出し行に隠れない位置に見出しを出す（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": ROW_DETAIL_BODY})
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    outer = panel.locator(".md:not(.md-value) table").first
    detail = outer.locator("tr.mdmark-row-detail")
    expect(detail).to_be_hidden(timeout=UPDATE_TIMEOUT_MS)
    # 実行
    show = panel.get_by_role("button", name="目次を表示")
    expect(show).to_be_enabled()
    show.click()
    panel.get_by_role("navigation", name="右側の目次").get_by_role("link", name=ROW_DETAIL_HEADING).click()
    # 検証（行の詳細が開き、見出しが外側の表の見出し行の下に出る）
    expect(detail).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    expect(outer.get_by_role("heading", name=ROW_DETAIL_HEADING)).to_be_in_viewport(ratio=1)
    opened = as_dict(cast("object", outer.evaluate(ROW_DETAIL_POSITIONS_JS)))
    assert as_float(opened["headingTop"]) >= as_float(opened["outerHeadBottom"])
    assert as_float(opened["headingBottom"]) <= as_float(opened["areaBottom"])
    assert abs(as_float(opened["innerHeadTop"]) - as_float(opened["innerTop"])) <= 2
    # 実行（中の表の途中までスクロールする）
    outer.locator("table").get_by_role("cell", name="中30", exact=True).evaluate("(e) => e.scrollIntoView({ block: 'center' })")
    # 検証（中の表の見出し行が、本文のスクロール領域の上端に留まる）
    page.wait_for_function(
        f"(outer) => {{ const p = ({ROW_DETAIL_POSITIONS_JS})(outer); return p.innerTop < p.areaTop && Math.abs(p.innerHeadTop - p.areaTop) <= 2; }}",
        arg=outer.element_handle(),
        timeout=UPDATE_TIMEOUT_MS,
    )


# 本文の先頭と末尾に動画を持ち、間に画面の高さの 3 倍を超える段落を持つ資料の本文
DISTANT_MEDIA_BODY = "![先頭](../files/clip.mp4)\n\n" + "打ち合わせの記録の段落。\n\n" * 120 + "![末尾](../files/far.mp4)\n"

# 要素の src と、メタデータを読み込んだかを返却する
MEDIA_LOAD_STATE_JS = "(v) => ({ src: v.getAttribute('src'), loaded: v.readyState >= 1 })"


def test_normal_when_unloaded_media_approached_while_recording(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """録音を始めた時に読み込み前だった動画も、近づいて読み込んだ後に再生位置を動かせ、録音の開始と終了で動画の読み込みを解放しない（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("A-1"), bodies={"A-1.mark.md": DISTANT_MEDIA_BODY})
    put_file(root, "clip.mp4", CLIP_4S_MP4)
    put_file(root, "far.mp4", CLIP_4S_MP4)
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.add_init_script(PLAY_COUNTER_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=docs&id=A-1")
    body = page.get_by_role("complementary", name="詳細").locator(".md:not(.md-value)")
    videos = body.locator("video")
    expect(videos).to_have_count(2, timeout=UPDATE_TIMEOUT_MS)
    near, far = videos.nth(0), videos.nth(1)
    page.wait_for_function("(v) => v.readyState >= 1", arg=near.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    near_state = cast("object", near.evaluate(MEDIA_LOAD_STATE_JS))
    # 検証（末尾の動画は、src を持つが読み込まれていない）
    expect(far).to_have_attribute("src", re.compile(r"/files/far\.mp4\?v="), timeout=UPDATE_TIMEOUT_MS)
    expect(far).to_have_attribute("preload", "none")
    assert cast("object", far.evaluate("(v) => v.readyState")) == 0
    form = page.locator("form[data-id='A-1']")
    # 実行（録音を始める）
    start_recording(form)
    # 検証（2 つの動画にマーカーとスライダーがあり、先頭の動画は読み込んだまま、末尾の動画のスライダーの範囲は 0 のみ）
    sliders = body.locator(SEEK_SLIDER)
    expect(sliders).to_have_count(2)
    expect(body.locator(BLOCKED_MARK)).to_have_count(2)
    assert cast("object", near.evaluate(MEDIA_LOAD_STATE_JS)) == near_state
    expect(far).to_have_attribute("preload", "none")
    assert cast("object", far.evaluate("(v) => v.readyState")) == 0
    expect(sliders.nth(1)).to_have_attribute("max", "0")
    # 実行（末尾の動画までスクロールする）
    far.scroll_into_view_if_needed()
    # 検証（動画を読み込み、スライダーの範囲が動画の長さになる）
    page.wait_for_function("(v) => v.readyState >= 1", arg=far.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_function(
        "([slider, video]) => video.duration > 3 && Number(slider.max) === video.duration",
        arg=[sliders.nth(1).element_handle(), far.element_handle()],
        timeout=UPDATE_TIMEOUT_MS,
    )
    # 実行（末尾の動画の再生位置を 3 秒へ動かす）
    sliders.nth(1).fill("3")
    # 検証（再生位置だけが 3 秒になり、再生しない）
    page.wait_for_function("(v) => Math.abs(v.currentTime - 3) < 0.01", arg=far.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    assert cast("object", far.evaluate("(v) => v.paused")) is True
    assert cast("object", page.evaluate("window.__plays")) == 0
    # 実行（「挿入」で録音を終える）
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（入力欄に結果が入り、2 つの動画の再生バーが戻って、読み込みと再生位置を保ち、どちらも再生できる）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    expect(sliders).to_have_count(0)
    for video in (near, far):
        expect(video).to_have_attribute("controls", "")
    assert cast("object", near.evaluate(MEDIA_LOAD_STATE_JS)) == near_state
    assert abs(as_float(cast("object", far.evaluate("(v) => v.currentTime"))) - 3) < 0.01
    for video in (near, far):
        video.evaluate("(v) => { v.muted = true; return v.play(); }")
        page.wait_for_function("(v) => !v.paused || v.ended", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)


# 画面の高さの 3 倍を超える段落を挟んで、autoplay を指定した動画・音声・別の動画を順に持つ資料の本文
AUTOPLAY_MEDIA_BODY = (
    "打ち合わせの記録の段落。\n\n" * 120
    + "![1 つ目](../files/clip.mp4){autoplay}\n\n"
    + "打ち合わせの記録の段落。\n\n" * 120
    + "![音声](../files/voice.mp3){autoplay}\n\n"
    + "打ち合わせの記録の段落。\n\n" * 120
    + "![2 つ目](../files/after.mp4){autoplay}\n"
)

# 要素を画面に入れ、画面に入った通知が届いてから 200 ミリ秒後（自動再生が始まる場合は play のイベントが出た後）に終わる
ENTER_VIEWPORT_JS = """(media) => new Promise((resolve) => {
  new IntersectionObserver((entries, observer) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    observer.disconnect();
    setTimeout(resolve, 200);
  }).observe(media);
  media.scrollIntoView({ block: "center" });
})"""


def test_normal_when_autoplay_media_entered_while_recording(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """本文に autoplay を記載した動画・音声は、録音中・一時停止の間に初めて画面に入っても再生を始めず、録音を終えた後も止めたままにして、再生バーから再生できる（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("A-1"), bodies={"A-1.mark.md": AUTOPLAY_MEDIA_BODY})
    put_file(root, "clip.mp4", CLIP_4S_MP4)
    put_file(root, "voice.mp3", VOICE_MP3)
    put_file(root, "after.mp4", CLIP_4S_MP4)
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.add_init_script(PLAY_COUNTER_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=docs&id=A-1")
    body = page.get_by_role("complementary", name="詳細").locator(".md:not(.md-value)")
    expect(body.locator("video")).to_have_count(2, timeout=UPDATE_TIMEOUT_MS)
    first, audio, second = body.locator("video").nth(0), body.locator("audio"), body.locator("video").nth(1)
    form = page.locator("form[data-id='A-1']")
    # 実行（録音を始め、1 つ目の動画までスクロールする）
    start_recording(form)
    expect(body.locator(BLOCKED_MARK)).to_have_count(3)
    expect(body.locator(SEEK_SLIDER)).to_have_count(3)
    elapsed = form.locator("span[aria-hidden=true]").filter(has_text=ELAPSED).first
    first.evaluate(ENTER_VIEWPORT_JS)
    # 検証（動画を読み込んでも再生を始めず、録音中の表示が消えず、読み込んだ後も経過の時間が進む）
    page.wait_for_function("(m) => m.readyState >= 1", arg=first.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    before = elapsed.inner_text()
    expect(elapsed).not_to_have_text(before, timeout=UPDATE_TIMEOUT_MS)
    assert cast("object", first.evaluate("(m) => m.paused")) is True
    assert cast("object", page.evaluate("window.__plays")) == 0
    expect(page.get_by_role("button", name=VOICE_INDICATOR)).to_be_visible()
    # 実行（一時停止し、音声までスクロールする）
    form.get_by_role("button", name="一時停止").click()
    expect(form.get_by_role("button", name="再開")).to_be_visible()
    paused_at = elapsed.inner_text()
    audio.evaluate(ENTER_VIEWPORT_JS)
    # 検証（音声を読み込んでスライダーの範囲が音声の長さになり、再生を始めず、一時停止のまま経過の時間が止まっている）
    page.wait_for_function(
        "([slider, media]) => media.readyState >= 1 && media.duration > 0 && Number(slider.max) === media.duration",
        arg=[body.locator(SEEK_SLIDER).nth(1).element_handle(), audio.element_handle()],
        timeout=UPDATE_TIMEOUT_MS,
    )
    page.wait_for_timeout(PERSIST_WAIT_MS)
    assert cast("object", audio.evaluate("(m) => m.paused")) is True
    assert cast("object", page.evaluate("window.__plays")) == 0
    expect(page.get_by_role("button", name=PAUSED_INDICATOR)).to_be_visible()
    assert elapsed.inner_text() == paused_at
    # 実行（再開して「挿入」）
    form.get_by_role("button", name="再開").click()
    form.get_by_role("button", name="挿入", exact=True).click()
    # 検証（1 回の文字起こしで入力欄に結果が入り、再生バーが戻る）
    expect(form.locator("[role=status]")).to_have_text(INSERTED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("案 A にする")
    assert len(fake.jobs) == 1
    expect(first).to_have_attribute("controls", "")
    expect(audio).to_be_visible()
    expect(body.locator(BLOCKED_MARK)).to_have_count(0)
    # 実行（1 つ目の動画と音声へ、もう一度順にスクロールする）
    first.evaluate(ENTER_VIEWPORT_JS)
    audio.evaluate(ENTER_VIEWPORT_JS)
    # 検証（どちらも止めたまま）
    assert cast("object", page.evaluate("window.__plays")) == 0
    # 実行（1 つ目の動画と音声を再生する）
    first.evaluate("(m) => { m.muted = true; return m.play(); }")
    audio.evaluate("(m) => { m.muted = true; return m.play(); }")
    # 検証（どちらも再生できる）
    page.wait_for_function("window.__plays === 2", timeout=UPDATE_TIMEOUT_MS)
    # 実行（2 つ目の動画までスクロールする）
    second.evaluate(ENTER_VIEWPORT_JS)
    # 検証（操作しなくても、2 つ目の動画の再生が 1 回始まる）
    page.wait_for_function("(m) => !m.paused || m.ended", arg=second.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    assert cast("object", page.evaluate("window.__plays")) == 3


# 偽の MediaRecorder: window.__voiceStalled を真にした後は、状態を recording のまま区切った音声を届けない
STALLING_RECORDER_SCRIPT = """
(() => {
  const add = MediaRecorder.prototype.addEventListener;
  MediaRecorder.prototype.addEventListener = function (type, listener, options) {
    if (type !== "dataavailable") return add.call(this, type, listener, options);
    return add.call(this, type, (event) => {
      if (!window.__voiceStalled) listener.call(this, event);
    }, options);
  };
})();
"""

# 録音の途切れの待ち時間（非機能要件『録音の途切れの待ち時間』10 秒）を超えて時計を進めるミリ秒
STALL_FAST_FORWARD_MS = 11_000

# 録音が途切れたときの帯の文の始まり
STALLED_TEXT = "D-1 へのコメントの録音が途切れました。"


def test_error_when_recording_stalled(
    page: Page,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """区切った音声が待ち時間を超えて届かないとき、途切れたことと「入力欄を開く」を帯に出し、「レビューに追加」で途切れる前の音声を文字起こししてレビュー中に溜められる（異常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.clock.install()
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.add_init_script(STALLING_RECORDER_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1")
    form = page.locator("form[data-id='D-1']")
    start_recording(form)
    page.wait_for_timeout(PERSIST_WAIT_MS)
    # 実行（区切った音声が届かなくなり、待ち時間が過ぎる）
    page.evaluate("window.__voiceStalled = true")
    page.clock.fast_forward(STALL_FAST_FORWARD_MS)
    # 検証（帯に途切れたことと「入力欄を開く」が出て × が無く、音声入力中の表示が無い）
    band = page.get_by_role("status").filter(has_text=STALLED_TEXT)
    expect(band).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    band_row = band.locator("xpath=..")
    expect(band_row.get_by_role("button", name="入力欄を開く")).to_be_visible()
    expect(band_row.get_by_role("button", name="閉じる")).to_have_count(0)
    expect(page.locator('header button[aria-label^="音声入力中"]')).to_have_count(0)
    # 実行（入力欄を開く）
    band_row.get_by_role("button", name="入力欄を開く").click()
    # 検証（D-1 の詳細パネルの「挿入」にフォーカスがある）
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()
    # 実行（レビューに追加）
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証（途切れる前の音声で 1 回文字起こしし、レビュー中の書き込みになり、帯が閉じる）
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    assert len(fake.jobs) == 1
    assert len(fake.jobs[0].audio) > 0
    assert _comment_bodies(root) == [("D-1", "案 A にする")]
    expect(band).to_have_count(0)


# CLAUDE.md のペインと、CLAUDE.local.md・ほかのファイルを開いている間の閉じるボタンの読み上げの名前
CLAUDE_MD_PANE_NAME = "CLAUDE.md のペイン"
LOCAL_CLOSE_NAME = "CLAUDE.local.md を閉じる"
CLAUDE_MD_CLOSE_NAME = "CLAUDE.md を閉じる"

# タブのバーの「CLAUDE.md」タブと、一覧の行
CLAUDE_MD_TAB = 'nav[aria-label="項目の種類"] a[data-tab="claude-md"]'
CLAUDE_MD_ROWS = "button[data-claude-md]"

# 幅を確かめる画面の大きさ
WIDTH_VIEWPORT: ViewportSize = {"width": 1280, "height": 800}


def _drag(page: Page, separator: Locator, dx: int) -> None:
    """幅の区切りを横に dx だけドラッグする。"""
    box = separator.bounding_box()
    assert box is not None
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx / 2, y)
    page.mouse.move(x + dx, y)
    page.mouse.up()


def _claude_md_row(page: Page, file_id: object) -> Locator:
    """「CLAUDE.md」タブの一覧の、`id` のファイルの行を返却する。"""
    return page.locator(f"button[data-claude-md='{file_id}']")


def _claude_md_pane(page: Page) -> Locator:
    """CLAUDE.md のペインを返却する。"""
    return page.get_by_role("complementary", name=CLAUDE_MD_PANE_NAME, exact=True)


def _open_local_rule(page: Page) -> None:
    """「CLAUDE.md」タブの一覧から、CLAUDE.local.md をペインに開く。"""
    page.locator(CLAUDE_MD_TAB).click()
    _claude_md_row(page, "local").click()


def _width(locator: Locator) -> int:
    """要素の描いた幅（px）を返却する。"""
    box = locator.bounding_box()
    assert box is not None
    return round(box["width"])


def _widths(page: Page) -> tuple[int, int]:
    """コメントの一覧と詳細パネルの幅の区切りの値を返却する。"""
    left = page.get_by_role("separator", name="コメントの一覧の幅").get_attribute("aria-valuenow")
    detail = page.get_by_role("separator", name="詳細パネルの幅").get_attribute("aria-valuenow")
    assert left is not None
    assert detail is not None
    return int(left), int(detail)


def _assert_widths(page: Page, left: int, detail: int) -> None:
    """コメントの一覧と詳細パネルの幅の区切りの値と、詳細パネルの描いた幅を確認する。"""
    expect(page.get_by_role("separator", name="コメントの一覧の幅")).to_have_attribute("aria-valuenow", str(left), timeout=UPDATE_TIMEOUT_MS)
    expect(page.get_by_role("separator", name="詳細パネルの幅")).to_have_attribute("aria-valuenow", str(detail))
    assert _width(page.get_by_role("complementary", name="詳細")) == detail


def test_normal_when_panel_width_reopened(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """左のパネルと詳細パネルの幅を、再読み込みと同じブラウザの別のタブで開き直した後も保ち、CLAUDE.md のペインも同じ幅で開く（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    search = "?tab=decisions&id=D-1&panel=comments"
    page.set_viewport_size(WIDTH_VIEWPORT)
    open_spa(page, as_str(served.data["url"]), search)
    _assert_widths(page, 384, 640)
    # 実行（左のパネルを広げ、コメントの一覧を閉じてから詳細パネルを狭め、コメントの一覧を開いて再読み込みする）
    _drag(page, page.get_by_role("separator", name="コメントの一覧の幅"), 16)
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1")
    _drag(page, page.get_by_role("separator", name="詳細パネルの幅"), 40)
    open_spa(page, as_str(served.data["url"]), search)
    left, detail = _widths(page)
    assert left > 384
    assert detail < 640
    page.reload()
    # 検証
    _assert_widths(page, left, detail)
    # 実行（同じブラウザの別のタブで同じワークスペースを開く）
    other = page.context.new_page()
    other.set_viewport_size(WIDTH_VIEWPORT)
    open_spa(other, as_str(served.data["url"]), search)
    # 検証
    _assert_widths(other, left, detail)
    # 実行（コメントの一覧を閉じてローカルルールを開き、再読み込みする）
    other.get_by_role("button", name="コメントの一覧を閉じる").click()
    _open_local_rule(other)
    pane = _claude_md_pane(other)
    # 検証
    expect(pane).to_be_visible()
    assert _width(pane) == detail
    other.reload()
    expect(pane).to_be_visible()
    assert _width(pane) == detail
    other.close()
    # 実行（幅 700px で再読み込みする）
    page.set_viewport_size({"width": 700, "height": 800})
    page.reload()
    # 検証（画面いっぱいに重なる）
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    assert _width(page.get_by_role("complementary", name="詳細")) == 700
    # 実行・検証（幅 1280px に戻すと、残した幅で開く）
    page.set_viewport_size(WIDTH_VIEWPORT)
    page.reload()
    _assert_widths(page, left, detail)


def test_normal_when_choice_in_diff(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """差分の表示の間も、今の状態で「選択」のトグルを出し、今の案だけを選べる（正常系）。"""
    # 準備（V-1 の時点で決定済みの案 A・B・C、今は要見直しで案 C を削除した D-1 と、決定済みの D-2）
    three = [{"key": "A", "content": "分ける"}, {"key": "B", "content": "まとめる"}, {"key": "C", "content": "やめる"}]
    adopted = [{**three[0], "adopted": True}, *three[1:]]
    root = make_workspace(make_item("D-1", status="未決定", options=three), make_item("D-2", status="未決定", options=three[:2]))
    workspace = str(root)
    for target, options in (("D-1", adopted), ("D-2", adopted[:2])):
        decided = write_tool(call_tool, "update", workspace=workspace, id=target, item={"status": "決定済み", "answer": "分ける", "reason": "読みやすい", "options": options})
        assert decided.is_error is False, decided.text
    committed = call_tool("commit", workspace=workspace, summary="決める")
    assert committed.is_error is False, committed.text
    reopened = write_tool(call_tool, "update", workspace=workspace, id="D-1", item={"status": "要見直し", "options": three[:2]})
    assert reopened.is_error is False, reopened.text
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-1&diff=V-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証（今の案 A・B だけに「選択」があり、削除した C には無く、差分を出したまま）
    expect(panel.get_by_role("button", name="案 A を選ぶ")).to_be_visible(timeout=UPDATE_TIMEOUT_MS)
    expect(panel.get_by_role("button", name="案 B を選ぶ")).to_be_visible()
    expect(panel.get_by_role("button", name="案 C を選ぶ")).to_have_count(0)
    expect(panel.get_by_text("やめる")).to_be_visible()
    # 実行
    panel.get_by_role("button", name="案 A を選ぶ").click()
    # 検証
    expect(panel.get_by_role("button", name="案 A を選んでいます（未送信）")).to_be_visible()
    items = as_dicts(as_dict(_workspace_yaml(root, "comments.yaml"))["items"])
    assert [(item["target"], item["choice"]) for item in items] == [("D-1", {"key": "A"})]
    expect(page).to_have_url(re.compile(r"diff=V-1"))
    # 実行（今決定済みの D-2 を開く）
    open_spa(page, as_str(served.data["url"]), "?tab=decisions&id=D-2&diff=V-1")
    # 検証
    expect(page.get_by_role("complementary", name="詳細").get_by_text("分ける").first).to_be_visible()
    expect(page.get_by_role("complementary", name="詳細").get_by_role("button", name=re.compile(r"^案 . を選"))).to_have_count(0)


def test_normal_when_local_rule_in_trail(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """ローカルルールを開いた回を詳細の履歴に積み、「← →」とブラウザの戻る・進むで項目と行き来する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=decisions")
    page.locator("[data-id='D-1']").first.click()
    detail = page.get_by_role("complementary", name="詳細")
    expect(detail).to_be_visible()
    page.locator(CLAUDE_MD_TAB).click()
    before = _history_length(page)
    # 実行（一覧の CLAUDE.local.md を押す）
    _claude_md_row(page, "local").click()
    pane = _claude_md_pane(page)
    # 検証
    expect(pane).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))
    expect(page).not_to_have_url(re.compile(r"[?&]id="))
    assert _history_length(page) == before + 1
    expect(pane.get_by_role("button", name="前の項目へ戻る")).not_to_have_attribute("aria-disabled", "true")
    expect(pane.get_by_role("button", name="次の項目へ進む")).to_have_attribute("aria-disabled", "true")
    # 実行（前の項目へ戻る）
    pane.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    expect(detail).to_be_visible()
    expect(page).to_have_url(re.compile(r"id=D-1"))
    expect(page).not_to_have_url(re.compile(r"rule="))
    expect(detail.get_by_role("button", name="次の項目へ進む")).not_to_have_attribute("aria-disabled", "true")
    # 実行（次の項目へ進む）
    detail.get_by_role("button", name="次の項目へ進む").click()
    # 検証
    expect(pane).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))
    # 実行（ブラウザの戻る）
    page.go_back()
    # 検証
    expect(detail).to_be_visible()
    expect(page).to_have_url(re.compile(r"id=D-1"))
    # 実行（進んでペインを閉じる）
    page.go_forward()
    expect(pane).to_be_visible()
    length = _history_length(page)
    pane.get_by_role("button", name=LOCAL_CLOSE_NAME).click()
    # 検証
    expect(pane).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"rule="))
    assert _history_length(page) == length


def test_normal_when_local_rule_comment(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """ローカルルールの本文の選んだ箇所へコメントを溜め、コメントの一覧の「CLAUDE.local.md」からペインを開く（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?rule=local")
    pane = _claude_md_pane(page)
    expect(pane.locator(".md")).to_contain_text("出典を書く")
    # 実行（本文の「出典を書く」を選んでコメントし、レビューに追加）
    press_comment_add(pane, lambda: cast('object', page.evaluate(SELECT_TEXT_JS, "出典を書く")))
    field = pane.get_by_role("textbox", name="CLAUDE.local.md へのコメント")
    field.fill("出典の書き方も決める")
    field.press("Control+Enter")
    # 検証
    expect(pane.locator(".md mark.mdmark-comment-mark")).to_have_text("出典を書く")
    items = as_dicts(as_dict(_workspace_yaml(root, "comments.yaml"))["items"])
    assert [(item["target"], as_dict(item["loc"])["quote"]) for item in items] == [("local-rule", "出典を書く")]
    pane.get_by_role("button", name="コメント（1 件）").click()
    expect(pane.locator("li[data-comment]")).to_have_count(1)
    # 実行（ペインを閉じ、コメントの一覧のレビュー中の行の「CLAUDE.local.md」を押す）
    pane.get_by_role("button", name=LOCAL_CLOSE_NAME).click()
    expect(pane).to_have_count(0)
    page.locator(COMMENTS_BUTTON).click()
    page.wait_for_url("**panel=comments**")
    page.get_by_role("dialog", name="コメント").get_by_role("button", name="レビュー中の書き込みを確かめる（1 件）").click()
    before = _history_length(page)
    page.get_by_role("button", name="CLAUDE.local.md", exact=True).first.click()
    # 検証
    expect(pane).to_be_visible()
    expect(page).to_have_url(re.compile(r"rule=local"))
    assert _history_length(page) == before + 1


# 外部の資料を AI が修正できないときの文言と、差し替えた応答の理由
UNCOMMITTABLE_TEXT = "AI はこの資料を修正できません。"
UNCOMMITTABLE_REASON = "develop への直コミットは許可されていません"

# 見回りの通知を出さない長さの間隔（通知は検討事項の書き換えだけにする）
NO_WATCH_ENV = {"MINDSTELLA_EXTERNAL_WATCH_INTERVAL": "3600"}

# 確認し直しの応答を待たせる時間（ms）。1 回の書き換えで changed が 2 回届く間隔（約 250ms）より長くする
COMMIT_CHECK_HOLD_MS = 1_000


def test_normal_when_external_commit_check(
    page: Page, make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """外部の資料を開くと修正できない理由を表示し、開いたまま配信元のブランチが変わると確認し直して表示を置き換える（正常系）。"""
    # 準備
    decision = make_item("D-1", title="記録の形")
    root = make_workspace(decision, external_item("A-1"))
    url = make_external_world(extra_env=NO_WATCH_ENV).preview_url(root)
    calls: list[str] = []
    held: list[Route] = []
    released = threading.Event()

    def _check(route: Route) -> None:
        """1 回目は理由つきで返却し、確認し直しは、テストが許可するまで全て待たせ、許可した後は修正できるものとして返却する。"""
        calls.append(route.request.url)
        if len(calls) == 1:
            route.fulfill(json={"uncommittable": UNCOMMITTABLE_REASON})
        elif released.is_set():
            route.fulfill(json={"uncommittable": None})
        else:
            held.append(route)

    page.route("**/api/external-docs/*/commit-check", _check)
    note = page.get_by_role("complementary", name="詳細").get_by_role("note")
    # 実行（外部の資料を開く）
    open_spa(page, url, "?tab=external&id=A-1")
    # 検証
    expect(note).to_have_text(re.compile(f"{UNCOMMITTABLE_TEXT}.*{UNCOMMITTABLE_REASON}"), timeout=UPDATE_TIMEOUT_MS)
    assert [urlsplit(call).path.endswith("/api/external-docs/A-1/commit-check") for call in calls] == [True]
    # 実行（検討事項を書き換えて changed を送信させる）
    with page.expect_request("**/api/external-docs/A-1/commit-check"):
        write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [{**decision, "title": "書き換えた題"}]})
    page.wait_for_timeout(COMMIT_CHECK_HOLD_MS)
    # 検証（確認し直しの応答までの間は、前の理由を表示したまま）
    assert held
    expect(note).to_contain_text(UNCOMMITTABLE_REASON)
    # 実行（画面は前の要求を取り消して取得し直すため、最後に届いた要求へ返却する）
    released.set()
    held[-1].fulfill(json={"uncommittable": None})
    # 検証
    expect(note).to_have_count(0, timeout=UPDATE_TIMEOUT_MS)
    # 実行（外部の資料でない項目を開く）
    before = len(calls)
    open_spa(page, url, "?tab=decisions&id=D-1")
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("書き換えた題")
    page.wait_for_timeout(COMMIT_CHECK_HOLD_MS)
    # 検証
    assert len(calls) == before


# ─── 動画と画像の高さの上限（制約「動画と画像の高さの上限」） ───

# 高さの上限を px で確認する画面の大きさ（1% が 10px になる高さ）
MEDIA_SIZE: ViewportSize = {"width": 1280, "height": 1000}

# 縦長の動画と画像を埋め込んだ本文
TALL_MEDIA_BODY = "![縦長の動画](../files/tall.webm)\n\n![縦長の画像](../files/tall.png)\n"

# 動画のメタデータと画像を読み込み終えて、どちらも大きさを持ったか
TALL_MEDIA_READY_JS = """() => {
    const video = document.querySelector('aside[aria-label="詳細"] .md video');
    const image = document.querySelector('aside[aria-label="詳細"] .md img');
    return video !== null && image !== null && video.videoHeight > 0 && image.naturalHeight > 0
        && video.getBoundingClientRect().height > 0 && image.getBoundingClientRect().height > 0;
}"""

# 要素の表示の高さと、縦横比（幅 ÷ 高さ）を返却する
MEDIA_SIZE_JS = "(e) => { const r = e.getBoundingClientRect(); return { height: r.height, ratio: r.width / r.height }; }"


def _tall_media_sizes(page: Page) -> tuple[dict[str, float], dict[str, float]]:
    """詳細パネルの本文の動画と画像を読み込み終えるのを待ち、それぞれの高さと縦横比を返却する。"""
    page.wait_for_function(TALL_MEDIA_READY_JS, timeout=SPA_RENDER_TIMEOUT_MS)
    panel = page.get_by_role("complementary", name="詳細")
    video = cast("dict[str, float]", panel.locator(".md video").evaluate(MEDIA_SIZE_JS))
    image = cast("dict[str, float]", panel.locator(".md img").evaluate(MEDIA_SIZE_JS))
    return video, image


def test_normal_when_media_max_height(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """本文の動画と画像を、設定（無ければ 40%）の上限の高さに収め、資料に `page` マーカーがあればその値を優先する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        bodies={
            "A-1.mark.md": TALL_MEDIA_BODY,
            "A-2.mark.md": '<!-- page: {"media": {"max-height": "20%"}} -->\n\n' + TALL_MEDIA_BODY,
        },
    )
    put_tall_files(root)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    url = as_str(served.data["url"])
    page.set_viewport_size(MEDIA_SIZE)
    # 実行（設定が無いまま A-1 を開く）
    open_spa(page, url, "?tab=docs&id=A-1")
    video, image = _tall_media_sizes(page)
    # 検証
    assert video["height"] <= 400
    assert image["height"] <= 400
    assert video["ratio"] == pytest.approx(0.25, rel=0.02)
    assert image["ratio"] == pytest.approx(0.375, rel=0.02)
    # 実行（`page` マーカーを持つ A-2 を開く）
    open_spa(page, url, "?tab=docs&id=A-2")
    video, image = _tall_media_sizes(page)
    # 検証
    assert video["height"] <= 200
    assert image["height"] <= 200
    # 実行（設定を 60% にして A-1 を開く）
    updated = call_tool("update_settings", workspace=str(root), settings={"mdmark": {"media": {"max-height": "60%"}}})
    assert updated.is_error is False, updated.text
    open_spa(page, url, "?tab=docs&id=A-1")
    video, image = _tall_media_sizes(page)
    # 検証
    assert 400 < video["height"] <= 600
    assert 400 < image["height"] <= 600


def test_normal_when_doc_exported_with_media_max_height(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    call_tool: CallTool,
    page: Page,
    browser: Browser,
    tmp_path: Path,
) -> None:
    """「HTML でエクスポート」で組み立てた HTML にも、設定した高さの上限を適用する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        settings={**valid_settings, "mdmark": {"media": {"max-height": "30%"}}},
        bodies={"A-1.mark.md": "![縦長の画像](../files/tall.png)\n"},
    )
    put_tall_files(root)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    page.get_by_role("complementary", name="詳細").get_by_role("button", name="エクスポート", exact=True).click()
    # 実行（HTML でエクスポートする）
    with page.expect_download() as download:
        page.get_by_role("button", name=re.compile("^HTML でエクスポート")).click()
    exported = tmp_path / "A-1.html"
    download.value.save_as(exported)
    # 実行（通信を止めたブラウザで開く）
    context = browser.new_context(offline=True, viewport=MEDIA_SIZE)
    offline = context.new_page()
    offline.goto(exported.as_uri())
    image = offline.locator("img")
    # 検証
    expect(image).to_have_js_property("naturalHeight", 1600, timeout=SPA_RENDER_TIMEOUT_MS)
    size = cast("dict[str, float]", image.evaluate(MEDIA_SIZE_JS))
    assert 0 < size["height"] <= 300
    context.close()


# ─── SVG の画像を持つ書き出し（#962） ───

# base64 で埋め込んだ SVG の画像の `src`
SVG_DATA_URL = re.compile(r"^data:image/svg\+xml;base64,")


def _assert_shape_drawn(image: Locator, body: Locator) -> None:
    """SVG の画像を、埋め込んだ `data:` URL から元の幅 40px で描き、記法の文字を残していないことを確認する。"""
    expect(image).to_have_js_property("naturalWidth", 40, timeout=SPA_RENDER_TIMEOUT_MS)
    expect(image).to_have_js_property("complete", value=True)
    expect(image).to_have_attribute("src", SVG_DATA_URL)
    expect(body).not_to_contain_text("![構成図]")


def test_normal_when_doc_exported_with_svg_image(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, browser: Browser, tmp_path: Path
) -> None:
    """「HTML でエクスポート」で組み立てた HTML で、本文に埋めた SVG を画像として描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": SHAPE_BODY})
    put_shape_file(root)
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    page.get_by_role("complementary", name="詳細").get_by_role("button", name="エクスポート", exact=True).click()
    # 実行（HTML でエクスポートする）
    with page.expect_download() as download:
        page.get_by_role("button", name=re.compile("^HTML でエクスポート")).click()
    exported = tmp_path / "A-1.html"
    download.value.save_as(exported)
    # 実行（通信を止めたブラウザで開く）
    context = browser.new_context(offline=True)
    offline = context.new_page()
    offline.goto(exported.as_uri())
    # 検証
    _assert_shape_drawn(offline.locator("img"), offline.locator("body"))
    context.close()


def test_normal_when_exported_with_svg_image(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page, tmp_path: Path
) -> None:
    """配る書き出しの詳細パネルで、本文に埋めた SVG を画像として描く（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": SHAPE_BODY})
    put_shape_file(root)
    url = _export_url(call_tool, root, tmp_path / "配る.html")
    page.route(lambda request_url: not request_url.startswith("file:"), lambda route: route.abort())
    # 実行
    page.goto(f"{url}#/?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    _assert_shape_drawn(panel.locator(".md img"), page.locator("body"))


# ─── 既定で閉じるセクションと、本文の状態の保持（制約「本文セクションの開閉」） ───

# 既定で閉じる「記録」「補足」と、コードブロックの中のマーカー、取り込みのマーカーを持つ本文
CLOSED_SECTIONS_BODY = f"""## 概要

概要の段落。

```
{CLOSED_MARKER}
```

<!-- include: {{"path": "../files/part.mark.md"}} -->

## 記録
{CLOSED_MARKER}

記録の段落。

### 台本

台本の段落。

#### 補足
{CLOSED_MARKER}

補足の段落。
"""

# 取り込み先の、既定で閉じる「付録」
CLOSED_SECTIONS_PART = f"## 付録\n{CLOSED_MARKER}\n\n付録の段落。\n"


def _toggle_section_fold(page: Page) -> None:
    """表示の設定を開いて「セクションの折りたたみ」を切り替え、パネルを閉じる。"""
    page.get_by_role("button", name="表示の設定", exact=True).click()
    settings = page.get_by_role("dialog", name="表示の設定")
    settings.get_by_role("checkbox", name="セクションの折りたたみ").click()
    settings.get_by_role("button", name="表示の設定を閉じる").click()
    expect(settings).to_have_count(0)


def _add_doc(call_tool: CallTool, workspace: str, title: str, body: str) -> None:
    """本文が Markdown の資料を追加する。"""
    call_or_write(call_tool, "add", workspace=workspace, kind="docs", item={"title": title, "doc_type": "図", "status": "下書き", "body_markdown": body})


def test_normal_when_section_closed_by_default(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """`section` マーカーで `open: false` を指定した見出しのセクションを、開いた直後に閉じる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": CLOSED_SECTIONS_BODY})
    (root / "files").mkdir()
    (root / "files" / "part.mark.md").write_text(CLOSED_SECTIONS_PART, encoding="utf-8")
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(fold_button(panel, "付録")).to_have_attribute("aria-expanded", "false", timeout=UPDATE_TIMEOUT_MS)
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "false")
    expect(fold_button(panel, "概要")).to_have_attribute("aria-expanded", "true")
    expect(panel.get_by_text("付録の段落。")).to_be_hidden()
    expect(panel.get_by_text("記録の段落。")).to_be_hidden()
    expect(panel.get_by_text("概要の段落。")).to_be_visible()
    # 実行（「記録」を開く）
    fold_button(panel, "記録").click()
    # 検証
    expect(panel.get_by_text("台本の段落。")).to_be_visible()
    expect(fold_button(panel, "補足")).to_have_attribute("aria-expanded", "false")
    expect(panel.get_by_text("補足の段落。")).to_be_hidden()
    # 実行（折りたたみをオフにする）
    _toggle_section_fold(page)
    # 検証
    expect(panel.locator(".md button.md-fold")).to_have_count(0)
    expect(panel.get_by_text("概要の段落。")).to_be_visible()
    expect(panel.get_by_text("記録の段落。")).to_be_visible()
    expect(panel.get_by_text("台本の段落。")).to_be_visible()
    expect(panel.get_by_text("補足の段落。")).to_be_visible()
    expect(panel.get_by_text("付録の段落。")).to_be_visible()


def test_normal_when_closed_section_in_diff(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """本文の差分の「描いた結果」では、変更を含むセクションを既定で閉じる指定によらずに開き、変えた開閉を保存しない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = str(root)
    _add_doc(call_tool, workspace, "閉じる資料", f"## 目的\n{CLOSED_MARKER}\n\n前の段落。\n\n## 保存先\n{CLOSED_MARKER}\n\n保存先の段落。\n")
    call_or_write(call_tool, "commit", workspace=workspace, summary="足す")
    call_or_write(
        call_tool, "update", workspace=workspace, id="A-1",
        item={"body_markdown": f"## 目的\n{CLOSED_MARKER}\n\n後の段落。\n\n## 保存先\n{CLOSED_MARKER}\n\n保存先の段落。\n"},
    )
    call_or_write(call_tool, "commit", workspace=workspace, summary="書き換える")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    url = as_str(served.data["url"])
    # 実行（書き換えた時点の差分を開く）
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-2")
    panel = page.get_by_role("complementary", name="詳細")
    # 検証
    expect(fold_button(panel, "目的")).to_have_attribute("aria-expanded", "true", timeout=UPDATE_TIMEOUT_MS)
    expect(panel.locator(".md .mdmark-diff-block").first).to_be_visible()
    expect(fold_button(panel, "保存先")).to_have_attribute("aria-expanded", "false")
    # 実行（「保存先」を開いてから、差分を表示せずに開く）
    fold_button(panel, "保存先").click()
    expect(fold_button(panel, "保存先")).to_have_attribute("aria-expanded", "true")
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(fold_button(panel, "目的")).to_have_attribute("aria-expanded", "false", timeout=UPDATE_TIMEOUT_MS)
    expect(fold_button(panel, "保存先")).to_have_attribute("aria-expanded", "false")


def test_normal_when_body_state_restored(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """利用者が変えた表・タブ・`details`・セクションの状態を、同じブラウザのタブで項目を開き直した時と再読み込みした時に復元する（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1"), make_item("A-2"), bodies={"A-1.mark.md": stateful_body("A-2"), "A-2.mark.md": stateful_body("A-1")}
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    assert_initial_state(panel)
    # 実行（A-1 の状態を変えて A-2 を開く）
    change_state(panel)
    assert_changed_state(panel)
    panel.locator('.md a[data-id="A-2"]').click()
    page.wait_for_url(re.compile(r"id=A-2"))
    expect(panel.get_by_role("heading", level=2, name="A-2の題")).to_be_visible()
    # 検証
    assert_initial_state(panel)
    # 実行（A-1 を開き直す）
    panel.locator('.md a[data-id="A-1"]').click()
    page.wait_for_url(re.compile(r"id=A-1"))
    # 検証
    assert_changed_state(panel)
    # 実行（再読み込みする）
    page.reload()
    # 検証
    assert_changed_state(panel)
    # 実行（折りたたみをオフにする）
    _toggle_section_fold(page)
    expect(panel.locator(".md button.md-fold")).to_have_count(0)
    # 実行（オンに戻す）
    _toggle_section_fold(page)
    # 検証
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "true")


def test_normal_when_section_marker_changed(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """保存した時点からマーカー指定が変わったセクションは、保存した開閉を使用せずに今の指定で開閉する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": f"## 記録\n{CLOSED_MARKER}\n\n記録の段落。\n"})
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    url = as_str(served.data["url"])
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    # 実行（「記録」を開き、閉じる）
    fold_button(panel, "記録").click()
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "true")
    fold_button(panel, "記録").click()
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "false")
    panel.get_by_role("button", name="詳細を閉じる").click()
    # 実行（マーカーを `open: true` に書き換えて開く）
    call_or_write(
        call_tool, "update", workspace=str(root), id="A-1",
        item={"body_markdown": '## 記録\n<!-- section: {"open": true} -->\n\n記録の段落。\n'},
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "true", timeout=UPDATE_TIMEOUT_MS)
    expect(panel.get_by_text("記録の段落。")).to_be_visible()


# ─── 読み込みの途中の HTML の本文（制約「HTML 本文の枠を処理する時期」） ───


class SlowImageSite:
    """指示するまで画像 `/slow.png` を返却せず、ほかのパスには外部のページを返却する、別のポートのサーバー。"""

    def __init__(self) -> None:
        """空きポートで待ち受けを始める。"""
        self.image_requested = threading.Event()
        self.release_image = threading.Event()
        site = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                # 画像: 要求が届いたことを記録し、テストが指示するまで返却しない
                if self.path == "/slow.png":
                    site.image_requested.set()
                    site.release_image.wait()
                    self._send("image/png", SHOT_PNG)
                    return
                self._send("text/html; charset=utf-8", b"<!doctype html><title>outside</title><p>outside</p>")

            def _send(self, content_type: str, body: bytes) -> None:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self._server.server_port}"

    def stop(self) -> None:
        """待たせている画像を返却してから、待ち受けを止める。"""
        self.release_image.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def slow_image_site() -> Iterator[SlowImageSite]:
    """画像を待たせるサーバーを起動して返却し、テストの後に止める。"""
    site = SlowImageSite()
    yield site
    site.stop()


# HTML の本文の枠
HTML_FRAME = "iframe.html-frame"

# 枠の高さが、枠の中の文書の中身の高さと同じか（小数の丸めの 1px まで許可する）を返却する
FRAME_FITS_JS = """() => {
    const frame = document.querySelector('iframe.html-frame');
    const root = frame?.contentDocument?.documentElement;
    return root !== undefined && root !== null && Math.abs(frame.clientHeight - root.getBoundingClientRect().height) <= 1;
}"""

# 枠の中の `#usage` の見出しが、本文のスクロール領域（枠から最も近い、縦にスクロールする祖先）の見える範囲にあるかを返却する
USAGE_IN_VIEW_JS = """() => {
    const frame = document.querySelector('iframe.html-frame');
    let area = frame.parentElement;
    while (!['auto', 'scroll'].includes(getComputedStyle(area).overflowY)) area = area.parentElement;
    const box = area.getBoundingClientRect();
    const heading = frame.contentDocument.getElementById('usage').getBoundingClientRect();
    const top = frame.getBoundingClientRect().top + frame.clientTop + heading.top;
    return top >= box.top - 1 && top + heading.height <= box.bottom + 1;
}"""


def test_normal_when_html_link_pressed_while_loading(
    page: Page, write_preview: WritePreview, make_item: MakeItem, slow_image_site: SlowImageSite
) -> None:
    """本文の画像の応答を待っている間も、リンクを枠の中で移らせず、枠の高さを中身に合わせる（正常系）。"""
    # 準備
    outside = f"{slow_image_site.url}/outside"
    body = (
        f'<p><img id="slow" src="{slow_image_site.url}/slow.png" alt="待つ画像" width="40" height="40"></p>\n'
        f'<p><a id="out" href="{outside}">外のページ</a> <a id="rel" href="other.html">相対</a> <a id="to-usage" href="#usage">使い方へ</a></p>\n'
        + "<p>先頭の段落</p>\n" * 60
        + '<h2 id="usage">使い方</h2>\n<p>使い方の段落</p>\n'
    )
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), make_item("A-2"), bodies={"A-1.html": body, "A-2.mark.md": "別の資料の段落\n"})
    # 画面の読み込みの完了を画像が待たせず、読み込みの途中で本文が描き直されないよう、別の資料 A-2 を開いてから A-1 を開く
    open_doc_loaded(page, url, "A-2", "別の資料の段落")
    # 実行（A-1 の詳細パネルを開く）
    page.locator("[data-card='A-1'] button[data-id]").click()
    panel = page.get_by_role("complementary", name="詳細")
    element = panel.locator(HTML_FRAME)
    frame = panel.frame_locator(HTML_FRAME)
    # 検証（画像の応答を待っている）
    expect(panel.locator(f"{HTML_FRAME}[data-rendered]")).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    assert slow_image_site.image_requested.wait(UPDATE_TIMEOUT_MS / 1000)
    expect(frame.locator("#slow")).to_have_js_property("complete", value=False)
    page.wait_for_function(FRAME_FITS_JS, timeout=UPDATE_TIMEOUT_MS)
    tabs = opened_tabs(page)
    # 実行・検証（外部のページへのリンク）
    assert new_tab_after(page, lambda: frame.locator("#out").click()).url == outside
    assert opened_tabs(page) == tabs + 1
    # 実行（相対 URL のリンクと `#usage` のリンク）
    frame.locator("#rel").click()
    assert cast('object', page.evaluate(USAGE_IN_VIEW_JS)) is False
    frame.locator("#to-usage").click()
    # 検証
    page.wait_for_function(USAGE_IN_VIEW_JS, timeout=UPDATE_TIMEOUT_MS)
    assert opened_tabs(page) == tabs + 1
    expect(frame.locator("#slow")).to_have_js_property("complete", value=False)
    # 実行（画像を返却させてから、外部のページへのリンクを押す）
    slow_image_site.release_image.set()
    expect(frame.locator("#slow")).to_have_js_property("naturalWidth", 8, timeout=UPDATE_TIMEOUT_MS)
    assert new_tab_after(page, lambda: frame.locator("#out").click()).url == outside
    # 検証
    assert opened_tabs(page) == tabs + 2
    assert cast('object', element.evaluate("(frame) => frame.contentDocument.URL")) == "about:srcdoc"
    expect(frame.locator("#usage")).to_have_text("使い方")


def test_normal_when_html_body_in_webkit(webkit_page: Page, write_preview: WritePreview, make_item: MakeItem, outside_page: str) -> None:
    """WebKit でも、HTML の本文のリンクと選択が、受け手が動くブラウザーと同じ結果になる（正常系）。"""
    # 準備
    page = webkit_page
    page.set_viewport_size({"width": 1280, "height": 800})
    body = (
        f'<p><a id="out" href="{outside_page}">外のページ</a> <a id="mail" href="mailto:a@example.com">メール</a></p>\n'
        '<p><a id="rel" href="other.html">相対</a> <a id="to-usage" href="#usage">使い方へ</a></p>\n'
        + "<p>先頭の段落</p>\n" * 60
        + '<h2 id="usage">使い方</h2>\n<p id="picked">なぞって選ぶ段落</p>\n'
        "<script>document.body.dataset.ran = 'yes';</script>\n"
    )
    url = write_preview(make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": body})
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    element = panel.locator(HTML_FRAME)
    frame = panel.frame_locator(HTML_FRAME)
    # 検証（中身の高さに合い、スクリプトを実行していない）
    expect(panel.locator(f"{HTML_FRAME}[data-rendered]")).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_function(FRAME_FITS_JS, timeout=UPDATE_TIMEOUT_MS)
    assert "allow-scripts" not in str(element.get_attribute("sandbox"))
    expect(frame.locator("body")).not_to_have_attribute("data-ran", "yes")
    tabs = opened_tabs(page)
    before = (page.url, cast('object', page.evaluate("history.length")))
    # 実行・検証（外部のページへのリンク）
    assert new_tab_after(page, lambda: frame.locator("#out").click()).url == outside_page
    # 実行（mailto: と相対 URL のリンク）
    frame.locator("#mail").click()
    frame.locator("#rel").click()
    page.wait_for_timeout(KEY_SETTLE_MS)
    # 検証
    assert opened_tabs(page) == tabs + 1
    assert cast('object', element.evaluate("(frame) => frame.contentDocument.URL")) == "about:srcdoc"
    # 実行（`#usage` のリンク）
    assert cast('object', page.evaluate(USAGE_IN_VIEW_JS)) is False
    frame.locator("#to-usage").click()
    # 検証
    page.wait_for_function(USAGE_IN_VIEW_JS, timeout=UPDATE_TIMEOUT_MS)
    assert (page.url, cast('object', page.evaluate("history.length"))) == before
    assert opened_tabs(page) == tabs + 1
    # 実行（段落をなぞって選ぶ）
    box = frame.locator("#picked").bounding_box()
    assert box is not None
    middle = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 2, middle)
    page.mouse.down()
    page.mouse.move(box["x"] + 60, middle, steps=5)
    # 検証（ポインターを離すまで起点を出さない）
    page.wait_for_timeout(KEY_SETTLE_MS)
    pill = page.get_by_role("button", name="選んだ箇所にコメント")
    expect(pill).to_have_count(0)
    # 実行
    page.mouse.up()
    # 検証
    expect(pill).to_be_visible()
    selected = as_str(cast('object', element.evaluate("(frame) => frame.contentDocument.getSelection().toString()")))
    assert selected != ""
    assert selected in "なぞって選ぶ段落"


def test_normal_when_unchanged_body_in_diff(make_workspace: MakeWorkspace, call_tool: CallTool, page: Page) -> None:
    """差分を表示している間は、選んだ時点から本文が変わっていない資料でも、保存した開閉を参照せず、変えた開閉を保存しない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = str(root)
    _add_doc(call_tool, workspace, "変わらない資料", f"## 記録\n{CLOSED_MARKER}\n\n記録の段落。\n\n## 補足\n{CLOSED_MARKER}\n\n補足の段落。\n")
    _add_doc(call_tool, workspace, "変わる資料", "前の段落。\n")
    call_or_write(call_tool, "commit", workspace=workspace, summary="足す")
    call_or_write(call_tool, "update", workspace=workspace, id="A-2", item={"body_markdown": "後の段落。\n"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="書き換える")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    url = as_str(served.data["url"])
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    fold_button(panel, "記録").click()
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "true")
    # 実行（A-2 を書き換えた時点の差分で A-1 を開く）
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-2")
    # 検証
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "false", timeout=UPDATE_TIMEOUT_MS)
    expect(fold_button(panel, "補足")).to_have_attribute("aria-expanded", "false")
    # 実行（「補足」を開いてから、差分を表示せずに開く）
    fold_button(panel, "補足").click()
    expect(fold_button(panel, "補足")).to_have_attribute("aria-expanded", "true")
    open_spa(page, url, "?tab=docs&id=A-1")
    # 検証
    expect(fold_button(panel, "記録")).to_have_attribute("aria-expanded", "true", timeout=UPDATE_TIMEOUT_MS)
    expect(fold_button(panel, "補足")).to_have_attribute("aria-expanded", "false")


# 固定した列の左端の位置の差として許可する上限（px）
PIN_TOLERANCE_PX = 1

# 固定した列の見出しのセルごとに、列の幅と、左端の位置の指定と左にある列の幅の合計との差、左隣のセルの右端との隙間を返却する
PINNED_CELLS_JS = """() => {
  const cells = [...document.querySelectorAll('main#main thead th[data-pinned]')];
  const boxes = cells.map((cell) => cell.getBoundingClientRect());
  return cells.map((cell, position) => ({
    width: boxes[position].width,
    left: Math.abs(parseFloat(cell.style.left) - boxes.slice(0, position).reduce((sum, box) => sum + box.width, 0)),
    gap: position === 0 ? 0 : Math.abs(boxes[position].left - boxes[position - 1].right),
  }));
}"""

# 固定した列の幅が、書体を読み込む前に測った幅から変わったか
PINNED_WIDTHS_CHANGED_JS = """(before) => {
  const widths = [...document.querySelectorAll('main#main thead th[data-pinned]')].map((cell) => cell.getBoundingClientRect().width);
  return widths.some((width, position) => Math.abs(width - before[position]) >= 1);
}"""


def test_normal_when_fonts_loaded_after_pinned(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """列を固定した表を再読み込みし、書体を読み込み終えて列の幅が変わった後も、固定した列の位置を合わせ直す（正常系）。"""
    # 準備
    fonts = WebFonts(page)
    url = write_preview(*(make_item(f"T-{n}", title="書体の幅で変わる題" * (n % 5 + 1)) for n in range(1, 30)))
    open_spa(page, url, "?tab=tasks&view=table")
    page.get_by_role("button", name="タイトルまで固定").click()
    # 実行（書体のファイルの応答を待たせて再読み込みする）
    fonts.hold("file")
    page.reload()
    # 検証（再読み込みの後もタイトルの列まで固定され、代わりの書体で描いている）
    expect(page.get_by_role("button", name="タイトルまで固定")).to_have_attribute("aria-pressed", "true", timeout=SPA_RENDER_TIMEOUT_MS)
    fonts.wait_requested()
    before = [cell["width"] for cell in as_dicts(cast('object', page.evaluate(PINNED_CELLS_JS)))]
    # 実行（応答を再開する）
    fonts.release()
    # 検証（列の幅が変わり、固定した列の位置が左にある列の幅の合計と一致する）
    page.wait_for_function(PINNED_WIDTHS_CHANGED_JS, arg=before)
    # 幅の変化の通知での再描画を待つ
    page.evaluate("() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    cells = as_dicts(cast('object', page.evaluate(PINNED_CELLS_JS)))
    assert len(cells) >= 2
    assert all(as_float(cell["left"]) < PIN_TOLERANCE_PX for cell in cells), cells
    assert all(as_float(as_dict(cell)["gap"]) < PIN_TOLERANCE_PX for cell in cells), cells


def _open_decision(page: Page) -> None:
    """概要から検討事項のタブへ移り、D-1 の詳細を開く。"""
    page.wait_for_selector("#tile-open")
    page.get_by_role("navigation", name="項目の種類").get_by_role("link", name="検討事項").click()
    page.locator("main#main").get_by_text("D-1", exact=True).first.click()
    expect(page.locator("aside[aria-label='詳細'] h2[data-key='title']")).to_be_visible()


def test_normal_when_font_css_delayed(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """書体の CSS の応答を待たずに画面を表示し、届いた後に書体を適用する（正常系）。"""
    # 準備
    fonts = WebFonts(page)
    fonts.hold("css")
    # 実行・検証（CSS の応答を保留している間に、概要と D-1 を開ける）
    open_spa(page, write_preview(make_item("D-1")), wait_until="commit")
    fonts.wait_requested()
    _open_decision(page)
    page.evaluate("window.__opened = true")
    # 実行・検証（再読み込みせずに、本文の書体が適用される）
    fonts.release()
    assert cast('object', page.evaluate("window.__opened")) is True


# 開いている画面のタブの幅と、バーの表示範囲の左端・右端から、タブの左端・右端が外へ出た長さを返却する
CURRENT_TAB_BOX_JS = """() => {
  const bar = document.querySelector("nav[aria-label='項目の種類']");
  const tab = bar.querySelector("[aria-current='page']").getBoundingClientRect();
  const area = bar.getBoundingClientRect();
  return { width: tab.width, before: area.left - tab.left, after: tab.right - area.right, scrolls: bar.scrollWidth > bar.clientWidth };
}"""

# 小数の丸めとして許可する位置の差（px）
TAB_TOLERANCE_PX = 1


def _current_tab_box(page: Page) -> dict[str, object]:
    """開いている画面のタブが、横にスクロールするバーの表示範囲にあることを確認し、位置と幅を返却する。"""
    box = as_dict(cast('object', page.evaluate(CURRENT_TAB_BOX_JS)))
    assert box["scrolls"] is True
    assert as_float(box["before"]) <= TAB_TOLERANCE_PX, box
    assert as_float(box["after"]) <= TAB_TOLERANCE_PX, box
    return box


def test_normal_when_tabs_realigned_after_fonts(page: Page, spa_preview: str) -> None:
    """書体が後から適用されてタブの幅が変わった後も、開いている画面のタブをバーの表示範囲に収める（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    fonts = WebFonts(page)
    fonts.hold("css")
    open_spa(page, spa_preview, wait_until="commit")
    fonts.wait_requested()
    last = page.get_by_role("navigation", name="項目の種類").get_by_role("link").last
    last.click()
    expect(last).to_have_attribute("aria-current", "page")
    before = _current_tab_box(page)
    # 実行
    fonts.release()
    # 検証（幅の変化の後の合わせ直しは、次の描画で終わる）
    page.evaluate("() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    after = _current_tab_box(page)
    assert abs(as_float(after["width"]) - as_float(before["width"])) >= TAB_TOLERANCE_PX


def test_normal_when_title_truncated_after_fonts(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost
) -> None:
    """書体が後から適用され、スレッドのタイトルが 1 行に収まらなくなった場合も、全文を開くボタンを出す（正常系）。"""
    # 準備
    title = "書体の幅で収まらなくなる題"
    page.set_viewport_size({"width": 390, "height": 844})
    fonts = WebFonts(page)
    fonts.hold("css")
    url, _ = write_review_preview(make_item("D-1"), threads=(make_thread("TH-1", make_post("TH-1-1", author="ai"), summary=title),))
    open_spa(page, url, "?panel=comments&thread=TH-1", wait_until="commit")
    fonts.wait_requested()
    shown = page.locator("[data-part='thread-title']")
    more = page.get_by_role("button", name="タイトルの続きを表示")
    # 検証（端末の書体では 1 行に収まる）
    expect(shown).to_contain_text(title)
    expect(more).to_have_count(0)
    # 実行・検証（操作しなくても、省略されてボタンが表示される）
    fonts.release()
    expect(more).to_be_visible()
    # 実行・検証（全文を開く）
    more.click()
    expect(page.get_by_role("region", name="スレッドのタイトルの全文")).to_have_text(title)
    expect(shown).not_to_have_attribute("data-clamped", "")


def test_error_when_fonts_unavailable(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """書体の CSS の取得に失敗しても、代わりの書体で画面を表示する（異常系）。"""
    # 準備
    console = watch_console(page)
    page.route(FONT_CSS_PATTERN, lambda route: route.abort())
    # 実行
    open_spa(page, write_preview(make_item("D-1")))
    # 検証
    _open_decision(page)
    expect(page.get_by_role("alert")).to_have_count(0)
    assert console.exceptions == []


def test_normal_when_embedded_heading_in_diff(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """埋め込んだ HTML の範囲の変更前と変更後の同じ見出しに同じ名前を付け、本文のリンクで表示中の見出しへスクロールする（正常系）。"""
    # 準備
    url = build_heading_diff_workspace(make_workspace, make_item, call_tool, before=RANGE_HEADINGS_BEFORE, after=RANGE_HEADINGS_AFTER)
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-1")
    raw = range_view(page, "原文の差分")
    expect(raw).to_have_attribute("aria-pressed", "true", timeout=RANGE_TIMEOUT_MS)
    # 検証（見出しの名前）
    assert heading_targets(page, '[data-range-view="before"] a.h-link') == ["目的", "目的-2"]
    assert heading_targets(page, '[data-range-view="after"] a.h-link') == ["目的"]
    assert heading_targets(page, "a.h-link:not(.html-diff-range *)") == ["目的-1"]
    inner_link = page.get_by_role("link", name="範囲の見出しへ")
    outer_link = page.get_by_role("link", name="後ろの見出しへ")
    outer_heading = '.md [data-heading="目的-1"]'
    # 実行・検証（原文の差分。見せ方を変えずに範囲の差分の上端へスクロールする）
    inner_link.click()
    assert_scrolled(page, RANGE, "top")
    expect(raw).to_have_attribute("aria-pressed", "true")
    outer_link.click()
    assert_scrolled(page, outer_heading, "inside")
    # 実行・検証（描いた結果。表示している側の見出しへスクロールする）
    for name, side in (("描いた結果（変更前）", "before"), ("描いた結果（変更後）", "after")):
        range_view(page, name).click()
        expect(range_view(page, name)).to_have_attribute("aria-pressed", "true")
        inner_link.click()
        assert_scrolled(page, f'[data-range-view="{side}"] [data-heading="目的"]', "top")
        outer_link.click()
        assert_scrolled(page, outer_heading, "inside")


def test_normal_when_opened_with_embedded_heading_in_diff(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """範囲の中の見出しを指す `h` と `diff` を付けて開くと、原文の差分のまま範囲の差分の上端を出し、`h` を残す（正常系）。"""
    # 準備
    url = build_heading_diff_workspace(make_workspace, make_item, call_tool, before=RANGE_HEADINGS_BEFORE, after=RANGE_HEADINGS_AFTER)

    def _select_latest() -> None:
        """変更履歴で「最新」を選び、差分の表示をやめる。"""
        page.locator("header button[aria-label^=変更履歴]").click()
        page.get_by_role("dialog", name="変更履歴").locator("button[data-sel='']").click()
        page.wait_for_function("!new URLSearchParams(location.search).has('diff')")
        expect(page.locator(RANGE)).to_have_count(0)

    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-1&h=目的")
    # 検証
    assert_scrolled(page, RANGE, "top")
    expect(range_view(page, "原文の差分")).to_have_attribute("aria-pressed", "true")
    assert cast('object', page.evaluate(HEADING_PARAM_JS)) == "目的"
    # 実行・検証（「最新」を選んでも、今の本文にある見出しの `h` を残す）
    _select_latest()
    expect(page.locator('.panel-body .md [data-heading="目的"]')).to_be_attached()
    assert cast('object', page.evaluate(HEADING_PARAM_JS)) == "目的"
    # 実行・検証（変更前にのみある見出しの `h` は、「最新」を選ぶと消す）
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-1&h=目的-2")
    assert_scrolled(page, RANGE, "top")
    _select_latest()
    page.wait_for_function("!new URLSearchParams(location.search).has('h')")


def test_normal_when_removed_heading_in_diff(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page
) -> None:
    """本文の差分で削除した見出しを数えず、同じ文言の今の見出しへスクロールする（正常系）。"""
    # 準備
    url = build_heading_diff_workspace(make_workspace, make_item, call_tool, before=REMOVED_HEADING_BEFORE, after=REMOVED_HEADING_AFTER)
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&diff=V-1")
    removed = page.locator('.panel-body .md .mdmark-diff-block[data-kind="del"]').filter(has_text="付録")
    expect(removed.first).to_be_attached(timeout=RANGE_TIMEOUT_MS)
    # 検証（今の見出しの名前と、削除した見出し）
    assert heading_targets(page, "a.h-link") == ["目的", "付録"]
    expect(removed.locator("a.h-link")).to_have_count(0)
    # 実行
    page.get_by_role("link", name="付録へ").click()
    # 検証
    assert_scrolled(page, '.md [data-heading="付録"]', "top")


@pytest.mark.parametrize("screen", ["review", "thread", "panel", "full", "rule"])
def test_normal_when_edit_recording_restored(
    page: Page,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
    screen: EditScreen,
) -> None:
    """修正の入力で録音中に同じ画面のまま再読み込みし、「入力欄を開く」を押すと、録音していた書き込みを修正の入力で開く（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = write_edit_workspace(start_voice_preview, fake.url, make_item, make_thread, make_comment, write_comments, screen)
    open_edit_screen(page, url, screen)
    start_recording(open_edit(page, screen, "C-1"))
    page.wait_for_timeout(PERSIST_WAIT_MS)
    # 実行（同じ画面のまま再読み込みし、全画面は閉じてから「入力欄を開く」を押す）
    page.reload()
    if screen == "full":
        screen_area(page, screen).get_by_role("button", name="元の大きさに戻す").click()
        expect(screen_area(page, screen)).to_have_count(0)
    page.get_by_role("button", name="入力欄を開く").click(timeout=VOICE_TIMEOUT_MS)
    # 検証（録音を始めた画面の 1 件目が修正の入力で開き、「挿入」にフォーカスがある）
    form = edit_form(page, screen, "C-1")
    expect(form).to_be_visible()
    assert_voice_buttons(form, [*RESTORED_BUTTONS, EDIT_BUTTON])
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()
    expect(edit_form(page, screen, "C-2")).to_have_count(0)
    if screen in TABBED_SCREENS:
        expect(comments_tab(page, screen)).to_have_attribute("aria-pressed", "true")
    # 実行（修正）
    patched = watch_comment_patches(page)
    form.get_by_role("button", name="修正", exact=True).click()
    # 検証（1 件目のみを 1 回修正する）
    expect(form).to_have_count(0, timeout=VOICE_TIMEOUT_MS)
    assert patched == ["C-1"]
    first, second = read_review_bodies(root)
    assert "案 A にする" in first
    assert second == SECOND_BODY


@pytest.mark.parametrize(
    ("screen", "other"),
    [
        pytest.param("review", "review", id="review"),
        pytest.param("thread", "thread", id="thread"),
        pytest.param("panel", "panel", id="panel"),
        pytest.param("review", "panel", id="review_to_panel"),
    ],
)
def test_normal_when_returned_from_another_edit(
    page: Page,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
    screen: EditScreen,
    other: EditScreen,
) -> None:
    """録音中に別の書き込みを修正の入力で開いた後、音声入力中の表示を押すと、録音していた書き込みへ切り替え、入力していた文字を残す（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = write_edit_workspace(start_voice_preview, fake.url, make_item, make_thread, make_comment, write_comments, screen)
    open_edit_screen(page, url, screen)
    patched = watch_comment_patches(page)
    first = open_edit(page, screen, "C-1")
    put_caret(first.locator("textarea"), FIRST_TYPED, len(FIRST_TYPED))
    start_recording(first)
    # 実行（2 件目を修正の入力で開いて文字を入力し、音声入力中の表示を押す）
    if other != screen:
        open_detail_comments(page, "C-2")
    open_edit(page, other, "C-2").locator("textarea").fill(SECOND_TYPED)
    page.get_by_role("banner").get_by_role("button", name=RECORDING_NAME).click()
    # 検証（1 件目が修正の入力で開き、録音中の波形があり、「挿入」にフォーカスがある）
    assert_recording_wave(first)
    # 実行・検証（挿入。録音の前に入力していた文字の後ろに入る）
    first.get_by_role("button", name="挿入", exact=True).click()
    expect(first.locator("textarea")).to_have_value(f"{FIRST_TYPED}案 A にする", timeout=VOICE_TIMEOUT_MS)
    # 実行・検証（2 件目の「修正」を再度押すと、入力していた文字がある）
    if other != screen:
        open_detail_comments(page, "C-2")
    second = open_edit(page, other, "C-2")
    expect(second.locator("textarea")).to_have_value(SECOND_TYPED)
    # 実行・検証（「キャンセル」の後は、保存済みの本文がある）
    second.get_by_role("button", name="キャンセル").click()
    expect(second).to_have_count(0)
    expect(open_edit(page, other, "C-2").locator("textarea")).to_have_value(SECOND_BODY)
    assert patched == []
    assert read_review_bodies(root) == [FIRST_BODY, SECOND_BODY]


@pytest.mark.parametrize("way", CLOSE_WAYS)
@pytest.mark.parametrize(
    ("panel", "opener", "close_name"),
    [
        pytest.param("pending", "保存待ち", "保存待ちの編集を閉じる", id="pending"),
        pytest.param("comments", "コメント", "コメントの一覧を閉じる", id="comments"),
        pytest.param("display", "表示の設定", "表示の設定を閉じる", id="display"),
    ],
)
def test_normal_when_opened_panel_closed(
    page: Page,
    write_panels_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_edit: MakeEdit,
    make_thread: MakeThread,
    panel: str,
    opener: str,
    close_name: str,
    way: CloseWay,
) -> None:
    """`panel` を指定して開いた左のパネルを閉じると、`panel` を除外し、そのパネルを開くトップバーのボタンへフォーカスを移す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = write_panels_preview(make_item("D-1"), edits=(make_edit("E-1"),), threads=(make_thread("TH-1"),))
    open_spa(page, url, f"?tab=decisions&panel={panel}")
    side_panel = page.locator("[data-side-panel]")
    expect(side_panel).to_be_visible()
    # 実行
    close_left_layer(page, way, close_name)
    # 検証
    expect(side_panel).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"[?&]panel="))
    assert_focused_without_tooltip(page, topbar_button(page, opener))


# 左のパネルを開く search・左のパネルの中の押す要素・開くパネルの名前・閉じるボタンの名前・閉じた後に残る search
ITEM_FROM_PANEL = {
    "thread": ("?tab=docs&panel=comments&thread=TH-1", "[data-part=body] button", "詳細", "詳細を閉じる", ("panel=comments", "thread=TH-1")),
    "review": ("?tab=docs&panel=comments&review=1", "li[data-comment='C-1'] button:has-text('A-1の題')", "詳細", "詳細を閉じる", ("panel=comments", "review=1")),
    "edited": ("?tab=docs&panel=pending", "h3 button:has-text('A-1')", "詳細", "詳細を閉じる", ("panel=pending",)),
    "added": ("?tab=docs&panel=pending", "h3 button:has-text('足すタスク')", "タスクを追加", "追加の入力を閉じる", ("panel=pending",)),
    "thread_rule": ("?tab=docs&panel=comments&thread=TH-2", "button:has-text('CLAUDE.local.md')", CLAUDE_MD_PANE_NAME, LOCAL_CLOSE_NAME, ("panel=comments", "thread=TH-2")),
    "review_rule": ("?tab=docs&panel=comments&review=1", "li[data-comment='C-2'] button:has-text('CLAUDE.local.md')", CLAUDE_MD_PANE_NAME, LOCAL_CLOSE_NAME, ("panel=comments", "review=1")),
}

# 左のパネルの中から右のパネルを開いている間と、閉じた後に、Tab でフォーカスが移る区画
RAISED_REGIONS = {1280: {"left", "right", "topbar", "tabs"}, 390: {"right"}}
RETURNED_REGIONS = {1280: {"left", "topbar", "tabs"}, 390: {"left"}}


@pytest.mark.parametrize(
    ("source", "width", "focus", "escape"),
    [
        pytest.param("thread", 1280, "pressed", "unchecked", id="thread-w1280-focus_pressed-escape_unchecked"),
        pytest.param("thread", 390, "heading", "unchecked", id="thread-w390-focus_heading-escape_unchecked"),
        pytest.param("review", 1280, "pressed", "unchecked", id="review-w1280-focus_pressed-escape_unchecked"),
        pytest.param("edited", 1280, "pressed", "unchecked", id="edited-w1280-focus_pressed-escape_unchecked"),
        pytest.param("edited", 390, "heading", "unchecked", id="edited-w390-focus_heading-escape_unchecked"),
        pytest.param("added", 1280, "pressed", "unchecked", id="added-w1280-focus_pressed-escape_unchecked"),
        pytest.param("added", 390, "heading", "unchecked", id="added-w390-focus_heading-escape_unchecked"),
        pytest.param("thread_rule", 1280, "heading", "kept_then_left_back", id="thread_rule-w1280-focus_heading-escape_kept_then_left_back"),
        pytest.param("thread_rule", 390, "heading", "kept", id="thread_rule-w390-focus_heading-escape_kept"),
        pytest.param("review_rule", 1280, "heading", "kept_then_left_back", id="review_rule-w1280-focus_heading-escape_kept_then_left_back"),
    ],
)
def test_normal_when_item_from_panel_closed(
    page: Page,
    write_panels_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_edit: MakeEdit,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
    source: str,
    width: int,
    focus: OpenedFocus,
    escape: EscapeCheck,
) -> None:
    """左のパネルの中から開いた詳細パネル・項目の追加の入力・CLAUDE.md のペインを閉じると、左のパネルを開いたまま、押した要素へフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 800})
    url, root = write_panels_preview(
        make_item("A-1"),
        edits=(
            make_edit("E-1", target="A-1", key="description", value="後の説明"),
            make_edit("E-2", target="new-1", op="item-add", key="tasks", value={"title": "足すタスク", "task_type": "作業", "status": "未着手"}, before=None, base=None),
        ),
        comments=(make_comment("C-1", target="A-1"), make_comment("C-2", target="local-rule")),
        threads=(make_thread("TH-1", make_post("TH-1-1", body="A-1 を確認する")), make_thread("TH-2", target="local-rule")),
    )
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    search, pressed_selector, opened_name, close_name, kept = ITEM_FROM_PANEL[source]
    open_spa(page, url, search)
    pressed = page.locator("[data-side-panel]").locator(pressed_selector)
    opened = page.get_by_role("complementary", name=opened_name, exact=True)
    # 実行
    pressed.click()
    # 検証
    expect(opened).to_be_visible()
    assert_opened_focus(opened, pressed, focus)
    # 実行・検証（CLAUDE.md のペインが前面にある間は、Esc で何も閉じない）
    assert_escape_kept(page, opened, escape)
    # 検証（操作できるパネルにのみ、Tab でフォーカスが移る）
    assert tabbed_regions(page) == RAISED_REGIONS[width]
    # 実行（閉じるボタンが、左のパネルとグレーアウトより前面にあって押せる）
    opened.get_by_role("button", name=close_name).click()
    # 検証
    expect(opened).to_have_count(0)
    expect(page.locator("[data-side-panel]")).to_be_visible()
    expect(page).not_to_have_url(re.compile(r"[?&](id|rule)="))
    assert [value for value in kept if value not in page.url] == []
    page.mouse.move(0, 0)
    assert_focused_without_tooltip(page, pressed)
    # 実行（続けて Enter を押す）
    page.keyboard.press("Enter")
    # 検証
    expect(opened).to_be_visible()
    # 実行（再度閉じる）
    opened.get_by_role("button", name=close_name).click()
    # 検証
    expect(opened).to_have_count(0)
    assert tabbed_regions(page) == RETURNED_REGIONS[width]
    # 実行・検証（幅 1280px で左のパネルの中を押してから Esc を押すと、左のパネルが前の画面へ戻る）
    assert_escape_left_back(page, opened, pressed, escape)


@pytest.mark.parametrize(
    ("layer", "pinned_count"),
    [
        pytest.param("comments", 0, id="comments"),
        pytest.param("pinned", 1, id="pinned"),
        pytest.param("display", 0, id="display"),
        pytest.param("pending", 0, id="pending"),
    ],
)
def test_normal_when_panel_and_drawer_switched(
    page: Page,
    write_panels_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_edit: MakeEdit,
    make_thread: MakeThread,
    layer: FrontLayer,
    pinned_count: int,
) -> None:
    """左のパネルと絞り込みのドロワーのどちらかを開くと、開いていた側を閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = write_panels_preview(make_item("D-1"), edits=(make_edit("E-1"),), threads=(make_thread("TH-1"),))
    open_spa(page, url, "?tab=decisions")
    opener, _ = FRONT_LAYERS[layer]
    prepare_front_layer(page, layer)
    topbar_button(page, "絞り込み").click()
    expect(filter_drawer(page)).to_be_visible()
    before = _history_length(page)
    # 実行（左のパネルを開く）
    topbar_button(page, opener).click()
    # 検証
    expect(side_panel(page)).to_be_visible()
    expect(filter_drawer(page)).to_have_count(0)
    expect(side_panel(page).locator(":focus")).to_have_count(1)
    assert _history_length(page) == before
    # 実行（ドロワーを開く）
    topbar_button(page, "絞り込み").click()
    # 検証
    expect(filter_drawer(page)).to_be_visible()
    expect(side_panel(page)).to_have_count(0)
    expect(page).not_to_have_url(re.compile(r"[?&]panel="))
    expect(filter_drawer(page).locator(":focus")).to_have_count(1)
    assert _history_length(page) == before
    # 実行（左のパネルを再度開く）
    topbar_button(page, opener).click()
    # 検証（ピン止めしたコメントの一覧のみ、ピン止めのまま）
    expect(side_panel(page)).to_be_visible()
    expect(page.get_by_role("button", name=UNPIN_NAME)).to_have_count(pinned_count)


def test_normal_when_back_to_opened_panel(
    page: Page, write_panels_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """ドロワーを開いたまま `panel` を持つ履歴へ戻ると、左のパネルを開いてドロワーを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = write_panels_preview(make_item("A-1"), threads=(make_thread("TH-1", make_post("TH-1-1", body="A-1 を確認する")),))
    open_spa(page, url, "?tab=docs&panel=comments&thread=TH-1")
    side_panel(page).locator("[data-part=body] button").click()
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    topbar_button(page, "絞り込み").click()
    expect(filter_drawer(page)).to_be_visible()
    expect(side_panel(page)).to_have_count(0)
    # 実行
    page.go_back()
    # 検証
    expect(page).to_have_url(re.compile(r"[?&]panel=comments"))
    expect(page).to_have_url(re.compile(r"[?&]thread=TH-1"))
    expect(page).not_to_have_url(re.compile(r"[?&]id="))
    expect(side_panel(page).get_by_role("button", name="一覧へ戻る")).to_be_visible()
    expect(side_panel(page)).to_contain_text("を確認する")
    expect(filter_drawer(page)).to_have_count(0)


# 開いたパネルの後ろを操作できない間に、Tab でフォーカスが移る区画
LEFT_ONLY = {"left"}
LEFT_AND_TOPBAR = {"left", "topbar", "tabs"}
DRAWER_ONLY = {"drawer"}
DRAWER_AND_TOPBAR = {"drawer", "topbar", "tabs"}

# コメントの一覧をピン止めしている間に、Tab でフォーカスが移る区画
ALL_WITHOUT_RIGHT = {"left", "topbar", "tabs", "main"}
ALL_WITH_LEFT = {"left", "topbar", "tabs", "main", "right"}

# 開いたパネルを閉じた後に、Tab でフォーカスが移る区画
CLOSED_REGIONS = {"main", "right", "topbar", "tabs"}


# regions は開いた直後、item_regions は全体の検索から項目を開いて右のパネルがある間の区画
@pytest.mark.parametrize(
    ("layer", "behind", "width", "regions", "item_regions"),
    [
        pytest.param("comments", "none", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="comments-behind_none-w1280"),
        pytest.param("comments", "none", 390, LEFT_ONLY, LEFT_ONLY, id="comments-behind_none-w390"),
        pytest.param("comments", "detail", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="comments-behind_detail-w1280"),
        pytest.param("comments", "detail", 390, LEFT_ONLY, LEFT_ONLY, id="comments-behind_detail-w390"),
        pytest.param("comments", "rule", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="comments-behind_rule-w1280"),
        pytest.param("comments", "rule", 390, LEFT_ONLY, LEFT_ONLY, id="comments-behind_rule-w390"),
        pytest.param("comments", "add", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="comments-behind_add-w1280"),
        pytest.param("comments", "add", 390, LEFT_ONLY, LEFT_ONLY, id="comments-behind_add-w390"),
        pytest.param("pinned", "none", 1280, ALL_WITHOUT_RIGHT, ALL_WITH_LEFT, id="pinned-behind_none-w1280"),
        pytest.param("pinned", "none", 390, LEFT_ONLY, LEFT_ONLY, id="pinned-behind_none-w390"),
        pytest.param("pinned", "detail", 1280, ALL_WITH_LEFT, ALL_WITH_LEFT, id="pinned-behind_detail-w1280"),
        pytest.param("pinned", "detail", 390, LEFT_ONLY, LEFT_ONLY, id="pinned-behind_detail-w390"),
        pytest.param("pinned", "rule", 1280, ALL_WITH_LEFT, ALL_WITH_LEFT, id="pinned-behind_rule-w1280"),
        pytest.param("pinned", "rule", 390, LEFT_ONLY, LEFT_ONLY, id="pinned-behind_rule-w390"),
        pytest.param("pinned", "add", 1280, ALL_WITH_LEFT, ALL_WITH_LEFT, id="pinned-behind_add-w1280"),
        pytest.param("pinned", "add", 390, LEFT_ONLY, LEFT_ONLY, id="pinned-behind_add-w390"),
        pytest.param("display", "none", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="display-behind_none-w1280"),
        pytest.param("display", "none", 390, LEFT_ONLY, LEFT_ONLY, id="display-behind_none-w390"),
        pytest.param("display", "detail", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="display-behind_detail-w1280"),
        pytest.param("display", "detail", 390, LEFT_ONLY, LEFT_ONLY, id="display-behind_detail-w390"),
        pytest.param("display", "rule", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="display-behind_rule-w1280"),
        pytest.param("display", "rule", 390, LEFT_ONLY, LEFT_ONLY, id="display-behind_rule-w390"),
        pytest.param("display", "add", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="display-behind_add-w1280"),
        pytest.param("display", "add", 390, LEFT_ONLY, LEFT_ONLY, id="display-behind_add-w390"),
        pytest.param("pending", "none", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="pending-behind_none-w1280"),
        pytest.param("pending", "none", 390, LEFT_ONLY, LEFT_ONLY, id="pending-behind_none-w390"),
        pytest.param("pending", "detail", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="pending-behind_detail-w1280"),
        pytest.param("pending", "detail", 390, LEFT_ONLY, LEFT_ONLY, id="pending-behind_detail-w390"),
        pytest.param("pending", "rule", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="pending-behind_rule-w1280"),
        pytest.param("pending", "rule", 390, LEFT_ONLY, LEFT_ONLY, id="pending-behind_rule-w390"),
        pytest.param("pending", "add", 1280, LEFT_AND_TOPBAR, LEFT_AND_TOPBAR, id="pending-behind_add-w1280"),
        pytest.param("pending", "add", 390, LEFT_ONLY, LEFT_ONLY, id="pending-behind_add-w390"),
        pytest.param("drawer", "none", 1280, DRAWER_AND_TOPBAR, DRAWER_AND_TOPBAR, id="drawer-behind_none-w1280"),
        pytest.param("drawer", "none", 390, DRAWER_AND_TOPBAR, DRAWER_ONLY, id="drawer-behind_none-w390"),
        pytest.param("drawer", "detail", 1280, DRAWER_AND_TOPBAR, DRAWER_AND_TOPBAR, id="drawer-behind_detail-w1280"),
        pytest.param("drawer", "detail", 390, DRAWER_ONLY, DRAWER_ONLY, id="drawer-behind_detail-w390"),
        pytest.param("drawer", "rule", 1280, DRAWER_AND_TOPBAR, DRAWER_AND_TOPBAR, id="drawer-behind_rule-w1280"),
        pytest.param("drawer", "rule", 390, DRAWER_ONLY, DRAWER_ONLY, id="drawer-behind_rule-w390"),
        pytest.param("drawer", "add", 1280, DRAWER_AND_TOPBAR, DRAWER_AND_TOPBAR, id="drawer-behind_add-w1280"),
        pytest.param("drawer", "add", 390, DRAWER_ONLY, DRAWER_ONLY, id="drawer-behind_add-w390"),
    ],
)
def test_normal_when_behind_panel_inert(
    page: Page,
    write_panels_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_edit: MakeEdit,
    make_thread: MakeThread,
    call_tool: CallTool,
    layer: FrontLayer,
    behind: BehindPanel,
    width: int,
    regions: set[str],
    item_regions: set[str],
) -> None:
    """左のパネルかドロワーを開いている間、後ろの画面を操作できなくし、閉じると戻す（正常系）。"""
    # 準備（幅 1280px で両方を開いてから、確認する幅にする）
    page.set_viewport_size(WIDE_SIZE)
    url, root = write_panels_preview(make_item("D-1"), make_item("D-2"), edits=(make_edit("E-1"),), threads=(make_thread("TH-1"),))
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    open_behind_panel(page, url, behind)
    front = open_front_layer(page, layer)
    page.set_viewport_size({"width": width, "height": 800})
    close = front.get_by_role("button", name=FRONT_LAYERS[layer][1])
    # 実行・検証（開いたパネルが前に出て、閉じるボタンを押せる）
    close.click(trial=True)
    assert tabbed_regions(page) == regions
    # 実行（入力欄から離れ、記録を書き換えて再描画する）
    close.focus()
    updated = write_tool(call_tool, "update", workspace=str(root), id="D-1", item={"title": "書き換えた題"})
    assert updated.is_error is False, updated.text
    # 検証
    expect(page.locator("main#main")).to_contain_text("書き換えた題", timeout=UPDATE_TIMEOUT_MS)
    assert tabbed_regions(page) == regions
    # 実行（全体の検索を開いて閉じる）
    search_dialog = page.get_by_role("dialog", name="すべての項目を検索")
    page.keyboard.press("Control+k")
    expect(search_dialog).to_be_visible()
    page.keyboard.press("Escape")
    # 検証
    expect(search_dialog).to_be_hidden()
    assert tabbed_regions(page) == regions
    # 実行（全体の検索の結果から D-2 を開く）
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="検索キーワード").fill("D-2")
    page.get_by_role("option").filter(has_text="D-2の題").click()
    # 検証
    expect(search_dialog).to_be_hidden()
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("D-2の題")
    expect(front).to_be_visible()
    assert tabbed_regions(page) == item_regions
    # 実行（開いたパネルを閉じる）
    close.click()
    # 検証
    expect(front).to_have_count(0)
    expect(page.locator("[inert] :is(header, nav, main, aside), :is(header, nav, main, aside)[inert]")).to_have_count(0)
    assert tabbed_regions(page) == CLOSED_REGIONS


def test_normal_when_panel_opened_without_drawer_screen(page: Page, write_panels_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread) -> None:
    """ドロワーを開いたまま概要へ移り、左のパネルを開いて一覧の画面へ戻っても、ドロワーは開かない（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _ = write_panels_preview(make_item("D-1"), threads=(make_thread("TH-1"),))
    open_spa(page, url, "?tab=decisions")
    tabs = page.get_by_role("navigation", name="項目の種類")
    topbar_button(page, "絞り込み").click()
    expect(filter_drawer(page)).to_be_visible()
    # 実行（概要へ移り、コメントの一覧を開いてから、検討事項へ戻る）
    tabs.locator("[data-tab=overview]").click()
    expect(filter_drawer(page)).to_have_count(0)
    topbar_button(page, "コメント").click()
    expect(side_panel(page)).to_be_visible()
    tabs.locator("[data-tab=decisions]").click()
    # 検証
    expect(page.locator("main#main")).to_contain_text("D-1の題")
    expect(side_panel(page)).to_be_visible()
    expect(filter_drawer(page)).to_have_count(0)
    # 実行（コメントの一覧を閉じる）
    page.get_by_role("button", name="コメントの一覧を閉じる").click()
    # 検証
    expect(side_panel(page)).to_have_count(0)
    page.wait_for_timeout(ESCAPE_WAIT_MS)
    expect(filter_drawer(page)).to_have_count(0)


@pytest.mark.parametrize("width", [pytest.param(1280, id="w1280"), pytest.param(390, id="w390")])
def test_normal_when_raised_local_rule_in_trail(
    page: Page, write_panels_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, width: int
) -> None:
    """コメントの一覧から開いた右のパネルを前面に重ねたまま、CLAUDE.md のペインと詳細パネルの間を移る（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, root = write_panels_preview(make_item("D-1"), threads=(make_thread("TH-1", target="D-1"), make_thread("TH-2", target="local-rule")))
    (root / LOCAL_RULE_FILE).write_text("- 資料には出典を書く\n", encoding="utf-8")
    open_spa(page, url, "?tab=decisions&panel=comments&thread=TH-1")
    detail = page.get_by_role("complementary", name="詳細")
    pane = _claude_md_pane(page)
    # 実行（TH-1 の向けた先の「D-1」を押す）
    side_panel(page).locator("button", has_text="D-1の題").click()
    # 検証
    detail.get_by_role("button", name="詳細を閉じる").click(trial=True)
    # 実行（一覧へ戻って TH-2 を開き、向けた先の「CLAUDE.local.md」を押してから、確認する幅にする）
    side_panel(page).get_by_role("button", name="一覧へ戻る").click()
    side_panel(page).locator("[data-focus='thread:TH-2']").click()
    pressed = side_panel(page).locator("button", has_text="CLAUDE.local.md")
    pressed.click()
    expect(pane).to_be_visible()
    page.set_viewport_size({"width": width, "height": 800})
    # 検証
    pane.get_by_role("button", name=LOCAL_CLOSE_NAME).click(trial=True)
    # 実行（前の項目へ戻る）
    pane.get_by_role("button", name="前の項目へ戻る").click()
    # 検証
    expect(pane).to_have_count(0)
    detail.get_by_role("button", name="詳細を閉じる").click(trial=True)
    # 実行（次の項目へ進む）
    detail.get_by_role("button", name="次の項目へ進む").click()
    # 検証
    expect(detail).to_have_count(0)
    # 実行（ペインを閉じる）
    pane.get_by_role("button", name=LOCAL_CLOSE_NAME).click()
    # 検証
    expect(pane).to_have_count(0)
    page.get_by_role("button", name="コメントの一覧を閉じる").click(trial=True)
    expect(page).to_have_url(re.compile(r"[?&]thread=TH-2"))
    expect(pressed).to_be_focused()


# ─── 開いている本文の再描画とファイルの再確認（制約「本文を再描画する条件」「描いた後のファイルの再確認」） ───

# 描いた要素: 詳細の本文・HTML の本文の枠・検討事項の背景・スレッドの書き込み
DRAWN_BODY = "[data-body-view] .md"
DRAWN_HTML = "[data-body-view] iframe.html-frame"
DRAWN_LEAD = "[data-key=lead] .md"
DRAWN_POST = "[data-side-panel] [data-part=body]"

# 利用者の未読があるときの、トップバーのコメントのボタン
UNREAD_BUTTON = 'header button[aria-label^="コメント（未読あり"]'

# 詳細の本文を並べ替えた後の、表の 1 列目
SORTED_CELLS = f"{DRAWN_BODY} .mdmark-table tbody tr > td:first-child"

# 本文の中の、読み込めないことの警告
EMBED_WARNING = f"{DRAWN_BODY} .embed-warning"


@pytest.mark.parametrize(
    ("search", "selector", "positions"),
    [
        pytest.param("?tab=docs&id=A-1", DRAWN_BODY, [2.0], id="panel"),
        pytest.param("?tab=docs&id=A-1&full=1", DRAWN_BODY, [2.0], id="full"),
        pytest.param("?tab=docs&id=A-2", DRAWN_HTML, [], id="html"),
        pytest.param("?tab=decisions&id=D-1", DRAWN_LEAD, [], id="lead"),
        pytest.param("?tab=decisions&panel=comments&thread=TH-1", f"{DRAWN_POST} > .md", [], id="post"),
    ],
)
def test_normal_when_unrelated_records_changed(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    search: str,
    selector: str,
    positions: list[float],
) -> None:
    """開いている本文が使用しない記録とスレッドを書き換えても、本文の要素と動画を残す（正常系）。"""
    # 準備
    thread = make_thread("TH-1", make_post("TH-1-1", body="A-1 を確認する"))
    question = make_post("TH-9-1", body="質問")
    url, root = write_review_preview(
        make_item("A-1"),
        make_item("A-2", body="../docs/A-2.html"),
        make_item("D-1", lead="A-1 の結論を待つ"),
        make_item("D-9"),
        threads=(thread, make_thread("TH-9", question, target="D-9")),
        bodies={"A-1.mark.md": MEDIA_BODY, "A-2.html": MEDIA_HTML},
    )
    put_file(root, "clip.mp4", CLIP_4S_MP4)
    put_file(root, "voice.mp3", VOICE_MP3)
    requests = RequestLog(page)
    drawn = open_drawn(page, url, search, selector)
    seek_videos(page, selector, 2.0)
    keep_mark(drawn)
    gets = requests.gets("clip.mp4", "voice.mp3")
    # 実行（D-9 のタイトルを書き換え、反映された後に TH-9 へ AI の書き込みを追加する）
    rename_item(page, call_tool, root, "D-9", "書き換えた題")
    write_threads(root, thread, make_thread("TH-9", question, make_post("TH-9-2", author="ai", body="答え", seen=False), target="D-9"))
    # 検証
    expect(page.locator(UNREAD_BUTTON)).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    assert_kept(page, selector)
    assert video_positions(page, selector) == positions
    assert requests.gets("clip.mp4", "voice.mp3") == gets


@pytest.mark.parametrize(
    ("search", "selector", "terms"),
    [
        pytest.param("?tab=docs&id=A-1", DRAWN_BODY, 1, id="body"),
        pytest.param("?tab=decisions&id=D-5", DRAWN_LEAD, 1, id="lead"),
        pytest.param("?tab=decisions&panel=comments&thread=TH-1", f"{DRAWN_POST} > .md", 0, id="post"),
    ],
)
def test_normal_when_referenced_records_changed(
    page: Page,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    search: str,
    selector: str,
    terms: int,
) -> None:
    """開いている本文の ID と単語が指すものを後から追加するとリンクとマーカーが付き、タイトルのみの書き換えは、本文の要素を残したままツールチップに出る（正常系）。"""
    # 準備
    thread = make_thread("TH-1", make_post("TH-1-1", body=REFERENCE_TEXT))
    first = make_item("D-1", title="変更前")
    second = make_item("D-2")
    subject = make_item("D-5", lead=REFERENCE_TEXT)
    url, root = write_review_preview(make_item("A-1"), first, subject, threads=(thread,), bodies={"A-1.mark.md": f"{REFERENCE_TEXT}\n"})
    drawn = open_drawn(page, url, search, selector)
    expect(drawn.locator("[data-id='D-1']")).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    expect(drawn.locator("[data-id='D-2'], [data-thread='TH-2'], a.term")).to_have_count(0)
    # 実行（D-2 を追加する）
    write_kind(call_tool, root, first, second, subject)
    started = time.monotonic()
    page.wait_for_selector(f"{selector} [data-id='D-2']", timeout=UPDATE_TIMEOUT_MS)
    item_elapsed = time.monotonic() - started
    # 実行（TH-2 を追加する）
    write_threads(root, thread, make_thread("TH-2"))
    started = time.monotonic()
    page.wait_for_selector(f"{selector} [data-thread='TH-2']", timeout=UPDATE_TIMEOUT_MS)
    thread_elapsed = time.monotonic() - started
    # 実行（用語 G-1 を追加する）
    with page.expect_response("**/api/records"):
        write_kind(call_tool, root, make_item("G-1", title="下書き箱"))
    # 検証
    assert item_elapsed <= REFLECT_LIMIT_SEC
    assert thread_elapsed <= REFLECT_LIMIT_SEC
    expect(drawn.locator("a.term")).to_have_count(terms, timeout=UPDATE_TIMEOUT_MS)
    # 実行（D-1 のタイトルのみを書き換える）
    keep_mark(drawn)
    write_kind(call_tool, root, {**first, "title": "変更後"}, second, subject)
    # 検証
    assert_tip(page, drawn.locator("[data-id='D-1']"), "変更後")
    assert_kept(page, selector)
    expect(drawn.locator("a.term")).to_have_count(terms)


@pytest.mark.parametrize("width", [pytest.param(1280, id="w1280"), pytest.param(390, id="w390")])
@pytest.mark.parametrize("search", [pytest.param("?tab=docs&id=A-1", id="panel"), pytest.param("?tab=docs&id=A-1&full=1", id="full")])
def test_normal_when_open_body_rewritten(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, call_tool: CallTool, search: str, width: int
) -> None:
    """スクロールして表を並べ替えた本文を書き換えると、位置と状態を保って再描画する（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 800})
    url, root = write_review_preview(make_item("A-1"), bodies={"A-1.mark.md": rewritten_body("前の文")})
    drawn = open_drawn(page, url, search, DRAWN_BODY)
    drawn.locator("button.mdmark-sort").first.click()
    expect(page.locator(SORTED_CELLS)).to_have_text(["う", "い", "あ"])
    page.locator(BODY_REGION).evaluate("region => { region.scrollTop = region.scrollHeight; }")
    before = as_float(cast("object", page.evaluate(SETTLED_SCROLL_TOP_JS, BODY_REGION)))
    watch_scroll_top(page)
    # 実行
    call_or_write(call_tool, "update", workspace=str(root), id="A-1", item={"body_markdown": rewritten_body("後の文")})
    started = time.monotonic()
    page.wait_for_selector(f"{DRAWN_BODY} p:text-is('後の文')", state="attached", timeout=UPDATE_TIMEOUT_MS)
    elapsed = time.monotonic() - started
    # 検証
    assert elapsed <= REFLECT_LIMIT_SEC
    expect(page.locator(SORTED_CELLS)).to_have_text(["う", "い", "あ"])
    assert before > 0
    assert as_float(cast("object", page.evaluate(SETTLED_SCROLL_TOP_JS, BODY_REGION))) == before
    assert min_scroll_top(page) > 0
    expect(page.locator(DRAWN_BODY)).to_have_count(1)
    expect(page.get_by_text("前の文", exact=True)).to_have_count(0)


def test_normal_when_embedded_file_replaced(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, call_tool: CallTool) -> None:
    """同じパスに上書きした動画は、書き換えの通知の後に新規のバージョンで読み込み、ほかの動画は残す（正常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("A-1"), make_item("D-9"), bodies={"A-1.mark.md": "![置き換える動画](../files/a.mp4)\n\n![残す動画](../files/b.mp4)\n"}
    )
    put_file(root, "a.mp4", CLIP_MP4)
    put_file(root, "b.mp4", CLIP_MP4)
    requests = RequestLog(page)
    open_drawn(page, url, "?tab=docs&id=A-1", DRAWN_BODY)
    seek_videos(page, DRAWN_BODY, 0.5)
    replaced = file_video(page, "a.mp4")
    kept = file_video(page, "b.mp4")
    keep_mark(kept)
    replaced_source = as_str(replaced.get_attribute("src"))
    kept_source = as_str(kept.get_attribute("src"))
    gets = requests.gets("b.mp4")
    # 実行
    put_file(root, "a.mp4", CLIP_4S_MP4)
    rename_item(page, call_tool, root, "D-9", "書き換えた題")
    # 検証
    expect(replaced).not_to_have_attribute("src", replaced_source, timeout=UPDATE_TIMEOUT_MS)
    version, etag = file_version(page, replaced)
    assert version == etag
    page.wait_for_function("video => video.readyState >= 1 && video.duration > 3", arg=replaced.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    expect(kept).to_have_attribute("data-kept", "yes")
    expect(kept).to_have_attribute("src", kept_source)
    page.wait_for_timeout(SETTLE_MS)
    assert requests.gets("b.mp4") == gets


def test_normal_when_embedded_file_added(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, call_tool: CallTool) -> None:
    """開いた時に無かった動画を配置すると、書き換えの通知の後に動画を読み込み、警告を削除する（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("A-1"), make_item("D-9"), bodies={"A-1.mark.md": FILE_BODY})
    open_drawn(page, url, "?tab=docs&id=A-1", DRAWN_BODY)
    expect(page.locator(EMBED_WARNING)).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    # 実行
    put_file(root, "a.mp4", CLIP_MP4)
    rename_item(page, call_tool, root, "D-9", "書き換えた題")
    # 検証
    video = file_video(page, "a.mp4")
    expect(video).to_have_attribute("src", re.compile(r"\?v="), timeout=UPDATE_TIMEOUT_MS)
    version, etag = file_version(page, video)
    assert version == etag
    page.wait_for_function("video => video.readyState >= 1 && video.duration > 0", arg=video.element_handle(), timeout=UPDATE_TIMEOUT_MS)
    expect(page.locator(EMBED_WARNING)).to_have_count(0)


def test_normal_when_notified_during_file_recheck(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, call_tool: CallTool
) -> None:
    """再確認の途中に受けた複数の通知は、終えた後の 1 回の再確認にまとめる（正常系）。"""
    # 準備
    url, root = write_review_preview(
        make_item("A-1"), make_item("D-9"), threads=(make_thread("TH-9", target="D-9"),), bodies={"A-1.mark.md": FILE_BODY}
    )
    put_file(root, "a.mp4", CLIP_MP4)
    open_drawn(page, url, "?tab=docs&id=A-1&panel=comments&thread=TH-9", DRAWN_BODY)
    seek_videos(page, DRAWN_BODY, 0.5)
    video = file_video(page, "a.mp4")
    source = as_str(video.get_attribute("src"))
    thread = side_panel(page)
    gate = HeadGate(page)
    # 実行（応答を保留したまま、3 回書き換える）
    rename_item(page, call_tool, root, "D-9", "1 回目の題")
    expect(thread).to_contain_text("1 回目の題", timeout=UPDATE_TIMEOUT_MS)
    gate.wait_requested()
    rename_item(page, call_tool, root, "D-9", "2 回目の題")
    expect(thread).to_contain_text("2 回目の題", timeout=UPDATE_TIMEOUT_MS)
    put_file(root, "a.mp4", CLIP_4S_MP4)
    rename_item(page, call_tool, root, "D-9", "3 回目の題")
    expect(thread).to_contain_text("3 回目の題", timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    held = gate.count
    # 実行（上書きする前の `ETag` を持つ、1 回目の応答を返却する）
    gate.release()
    # 検証（上書きした後の `ETag` は、2 回目の応答のみが持つ）
    expect(video).not_to_have_attribute("src", source, timeout=UPDATE_TIMEOUT_MS)
    page.wait_for_timeout(SETTLE_MS)
    assert (held, gate.count) == (1, 2)
    version, etag = file_version(page, video)
    assert version == etag


@pytest.mark.parametrize(
    "respond",
    [
        pytest.param(respond_not_found, id="not_found"),
        pytest.param(respond_server_error, id="server_error"),
        pytest.param(respond_network_error, id="network_error"),
    ],
)
def test_error_when_file_recheck_failed(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, call_tool: CallTool, respond: Callable[[Route], None]
) -> None:
    """再確認の `HEAD` が失敗しても、描いた動画と再生位置を変えない（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("A-1"), make_item("D-9"), bodies={"A-1.mark.md": FILE_BODY})
    put_file(root, "a.mp4", CLIP_4S_MP4)
    requests = RequestLog(page)
    open_drawn(page, url, "?tab=docs&id=A-1", DRAWN_BODY)
    seek_videos(page, DRAWN_BODY, 2.0)
    video = file_video(page, "a.mp4")
    keep_mark(video)
    source = as_str(video.get_attribute("src"))
    gets = requests.gets("a.mp4")
    gate = HeadGate(page, respond)
    # 実行
    rename_item(page, call_tool, root, "D-9", "書き換えた題")
    gate.wait_requested()
    page.wait_for_timeout(SETTLE_MS)
    # 検証
    expect(video).to_have_attribute("data-kept", "yes")
    expect(video).to_have_attribute("src", source)
    assert video_positions(page, DRAWN_BODY) == [2.0]
    assert requests.gets("a.mp4") == gets
    expect(page.locator(EMBED_WARNING)).to_have_count(0)


# ─── 適用されている CLAUDE.md と、向けた先の値の意味を変更する前の録音 ───

# 上のフォルダの CLAUDE.md の本文と、ワークスペースルールの原本の本文
ANCESTOR_BODY = "- 用語を統一する\n"
SHARED_BODY = "- 図は左から右へ描く\n"

# 一覧にファイルが無い場合に、ペインに出す文
NOT_FOUND_TEXT = "このファイルは見つかりません。削除されたか、適用の対象から外れています。"

# 一覧を取得できない場合に出す文と、「再試行」のボタン
LIST_FAILED_TEXT = "CLAUDE.md の一覧を読み込めませんでした。"
RETRY_BUTTON = "button[data-focus='claude-md-retry']"


def _rule_param(page: Page) -> str | None:
    """URL の `rule` の値を返却する。無ければ None。"""
    return next(iter(parse_qs(urlsplit(page.url).query).get("rule", [])), None)


@pytest.mark.parametrize(
    ("comment_id", "file_path", "body", "quote"),
    [
        pytest.param("C-1", "workspace/CLAUDE.md", "図は左から右へ描く", "左から右", id="workspace"),
        pytest.param("C-2", "CLAUDE.md", "用語を統一する", "統一", id="ancestor"),
    ],
)
def test_normal_when_claude_md_opened_from_comment(
    page: Page,
    tmp_path: Path,
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    comment_id: str,
    file_path: str,
    body: str,
    quote: str,
) -> None:
    """コメントの一覧の「CLAUDE.md」から向け先のファイルのペインを開き、そのファイルへのコメントを溜める（正常系）。"""
    # 準備
    page.set_viewport_size(WIDTH_VIEWPORT)
    ancestor = write_file(tmp_path / "CLAUDE.md", ANCESTOR_BODY)
    url, root = write_review_preview(
        make_item("D-1"),
        comments=(
            make_comment("C-1", target="workspace-rule", body="図の向きの相談"),
            make_comment("C-2", target=target_of(ancestor), body="用語の相談"),
        ),
        threads=(make_thread("TH-1", target=target_of(tmp_path / "outside" / "CLAUDE.md")),),
    )
    link_original(root, tmp_path / "repository", SHARED_BODY)
    opened = file_at(list_files(url), tmp_path / file_path)
    open_spa(page, url, "?panel=comments&review=1")
    pane = _claude_md_pane(page)
    # 実行（レビュー中の行の「CLAUDE.md」を押す）
    button = page.locator(f"li[data-comment='{comment_id}'] button").filter(has_text="CLAUDE.md")
    expect(button).to_have_text(f"CLAUDE.md{(tmp_path / file_path).parent.name}")
    button.click()
    # 検証
    expect(pane.locator(".md")).to_contain_text(body)
    assert _rule_param(page) == opened["id"]
    # 実行（本文の文を選んでコメントし、レビューに追加）
    press_comment_add(pane, lambda: cast('object', page.evaluate(SELECT_TEXT_JS, quote)))
    field = pane.get_by_role("textbox", name="CLAUDE.md へのコメント")
    field.fill("書き方も決める")
    field.press("Control+Enter")
    # 検証（コメントのタブに、もう一方のファイルへのコメントが出ない）
    pane.get_by_role("button", name="コメント（2 件）").click()
    expect(pane.locator("li[data-comment]")).to_have_count(2)
    expect(pane.locator(f"li[data-comment='{comment_id}']")).to_have_count(1)
    added = as_dicts(as_dict(_workspace_yaml(root, "comments.yaml"))["items"])[2]
    assert (added["target"], as_dict(added["loc"])["quote"]) == (opened["target"], quote)
    # 実行（適用されていないファイルへのスレッドを開く）
    open_spa(page, url, "?panel=comments&thread=TH-1")
    # 検証（向け先を、押せない文字で出す）
    expect(side_panel(page).get_by_text("CLAUDE.md", exact=True)).to_be_visible()
    expect(side_panel(page).get_by_role("button", name="CLAUDE.md")).to_have_count(0)


def test_normal_when_claude_md_opened_from_list(page: Page, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """「CLAUDE.md」タブの一覧から上のフォルダの CLAUDE.md を開き、閉じると押した行へフォーカスを戻す（正常系）。"""
    # 準備
    page.set_viewport_size(WIDTH_VIEWPORT)
    home = home_server.home
    root = make_workspace(name="home/upper/ws")
    write_file(root / LOCAL_RULE_FILE, "@shared.md\n")
    write_file(root / "shared.md")
    ancestor = write_file(root.parent / "CLAUDE.md", ANCESTOR_BODY)
    write_file(home / ".claude-sub" / "CLAUDE.md")
    home_server.record_config_dir(root, home / ".claude-sub")
    url = home_server.serve(root)
    ancestor_id = file_at(list_files(url), ancestor)["id"]
    open_spa(page, url)
    # 実行（タブを押す）
    page.locator(CLAUDE_MD_TAB).click()
    # 検証
    rows = page.locator(CLAUDE_MD_ROWS)
    expect(rows).to_contain_text(
        [f"{root}/CLAUDE.local.md", f"{root}/shared.md", f"{root}/CLAUDE.md", str(ancestor), f"{home}/.claude-sub/CLAUDE.md"]
    )
    expect(rows).to_have_count(5)
    expect(rows.filter(has_text="未作成")).to_have_count(1)
    expect(rows.nth(2)).to_contain_text("未作成")
    expect(page.locator(f"{CLAUDE_MD_TAB} > span")).to_have_text(["4"])
    before = _history_length(page)
    # 実行（上のフォルダの行を押す）
    row = _claude_md_row(page, ancestor_id)
    row.click()
    # 検証
    pane = _claude_md_pane(page)
    expect(pane.locator(".md")).to_contain_text("用語を統一する")
    assert parse_qs(urlsplit(page.url).query) == {"tab": ["claude-md"], "rule": [ancestor_id]}
    assert _history_length(page) == before + 1
    # 実行（同じ URL を別のタブで開く）
    other = page.context.new_page()
    other.set_viewport_size(WIDTH_VIEWPORT)
    other.goto(page.url)
    # 検証
    expect(other.locator(CLAUDE_MD_ROWS)).to_have_count(5)
    expect(_claude_md_pane(other).locator(".md")).to_contain_text("用語を統一する")
    other.close()
    # 実行（ペインを閉じる）
    pane.get_by_role("button", name=CLAUDE_MD_CLOSE_NAME).click()
    # 検証
    expect(pane).to_have_count(0)
    expect(rows).to_have_count(5)
    expect(row).to_be_focused()


def _assert_not_found_pane(page: Page) -> None:
    """一覧を出したまま、ファイルが見つからないことのみをペインに出すことを確認する。"""
    pane = _claude_md_pane(page)
    expect(pane.get_by_role("alert")).to_have_text(NOT_FOUND_TEXT)
    expect(pane.get_by_role("button", name="編集する")).to_have_count(0)
    expect(pane.get_by_role("textbox")).to_have_count(0)


def _assert_no_pane(page: Page) -> None:
    """ペインを開かず、URL から `rule` を除外することを確認する。"""
    expect(page).not_to_have_url(re.compile(r"rule="))
    expect(_claude_md_pane(page)).to_have_count(0)


@pytest.mark.parametrize(
    ("rule", "check"),
    [
        pytest.param("000000000000", _assert_not_found_pane, id="unknown"),
        pytest.param("1", _assert_not_found_pane, id="number"),
        pytest.param("%2Fetc%2Fpasswd", _assert_no_pane, id="path"),
    ],
)
def test_normal_when_claude_md_not_listed(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, rule: str, check: Callable[[Page], None]
) -> None:
    """一覧に無いファイルを指す URL を開くと、一覧を出し、ファイルの中身は出さない（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / LOCAL_RULE_FILE)
    # 実行
    open_spa(page, url, f"?tab=claude-md&rule={rule}")
    # 検証
    expect(_claude_md_row(page, "local")).to_be_visible()
    check(page)


def test_normal_when_claude_md_updated(page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """開いている CLAUDE.md の書き換えと削除を、再読み込みの操作なしで一覧とペインに反映する（正常系）。"""
    # 準備
    ancestor = write_file(tmp_path / "CLAUDE.md", ANCESTOR_BODY)
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / LOCAL_RULE_FILE)
    file_id = file_at(list_files(url), ancestor)["id"]
    open_spa(page, url, f"?tab=claude-md&rule={file_id}")
    pane = _claude_md_pane(page)
    count = page.locator(f"{CLAUDE_MD_TAB} > span").last
    expect(pane.locator(".md")).to_contain_text("用語を統一する")
    expect(count).to_have_text("2")
    # 実行（書き換える）
    write_file(ancestor, "- 用語は英語で書く\n")
    started = time.monotonic()
    pane.locator(".md").get_by_text("用語は英語で書く").wait_for(timeout=UPDATE_TIMEOUT_MS)
    # 検証
    assert time.monotonic() - started <= REFLECT_LIMIT_SEC
    # 実行（削除する）
    ancestor.unlink()
    started = time.monotonic()
    pane.get_by_role("alert").filter(has_text=NOT_FOUND_TEXT).wait_for(timeout=UPDATE_TIMEOUT_MS)
    expect(_claude_md_row(page, file_id)).to_have_count(0)
    # 検証
    assert time.monotonic() - started <= REFLECT_LIMIT_SEC
    expect(count).to_have_text("1")


def test_normal_when_claude_md_edited(page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """ワークスペースの外部の CLAUDE.md を編集して保存すると、リンクを残して原本に書き込む（正常系）。"""
    # 準備
    original = write_file(tmp_path / "originals" / "ancestor.md", ANCESTOR_BODY)
    link = link_file(tmp_path / "CLAUDE.md", original)
    url, _root = write_review_preview(make_item("D-1"))
    file_id = file_at(list_files(url), link)["id"]
    open_spa(page, url, "?tab=claude-md")
    row = _claude_md_row(page, file_id)
    row.click()
    pane = _claude_md_pane(page)
    marks = page.locator(f"{CLAUDE_MD_TAB} [data-kind=pending]")
    # 実行（1 行を追加して適用する）
    pane.get_by_role("button", name="編集する").click()
    field = pane.get_by_role("textbox", name="CLAUDE.md の本文")
    field.fill(f"{ANCESTOR_BODY}- 出典を書く\n")
    pane.get_by_role("button", name="適用").click()
    # 検証
    expect(marks).to_have_count(1)
    expect(row.locator("[data-kind=pending]")).to_have_count(1)
    expect(pane.locator("[data-kind=pending]")).to_have_count(1)
    assert original.read_text(encoding="utf-8") == ANCESTOR_BODY
    # 実行（まとめて保存する）
    page.get_by_role("button", name="保存待ち").first.click()
    page.get_by_role("complementary", name="保存待ちの編集").get_by_role("button", name="まとめて保存する").click()
    # 検証
    expect(marks).to_have_count(0)
    expect(pane.locator(".md")).to_contain_text("出典を書く")
    expect(pane.locator("[data-kind=pending]")).to_have_count(0)
    assert original.read_text(encoding="utf-8") == f"{ANCESTOR_BODY}- 出典を書く\n"
    assert link.readlink() == original


def _fail_list(route: Route) -> None:
    """CLAUDE.md の一覧の取得に 500 を返却する。"""
    route.fulfill(status=500, json={"detail": "一覧を取得できません"})


# 一覧の取得のみに一致する URL（本文の取得は `/{id}` が続く）
CLAUDE_MD_LIST_URL = "**/api/claude-md"


def test_error_when_claude_md_list_fails(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """一覧を取得できなければ理由と「再試行」を出し、再試行すると一覧を出す（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / LOCAL_RULE_FILE)
    page.route(CLAUDE_MD_LIST_URL, _fail_list)
    # 実行
    open_spa(page, url, "?tab=claude-md")
    # 検証
    expect(page.locator("main#main").get_by_role("alert")).to_contain_text(LIST_FAILED_TEXT, timeout=UPDATE_TIMEOUT_MS)
    expect(page.locator(f"{CLAUDE_MD_TAB} > span")).to_have_count(0)
    # 実行（再試行する）
    page.unroute(CLAUDE_MD_LIST_URL, _fail_list)
    page.locator(RETRY_BUTTON).click()
    # 検証
    expect(_claude_md_row(page, "local")).to_be_visible()
    expect(page.get_by_text(LIST_FAILED_TEXT)).to_have_count(0)


def test_error_when_claude_md_list_fails_with_recording(
    page: Page,
    tmp_path: Path,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
) -> None:
    """一覧を取得できない間に残っている録音の入力欄を開くと「CLAUDE.md」タブを開き、再試行の後に入力欄を開く（異常系）。"""
    # 準備（上のフォルダの CLAUDE.md のペインの「コメント」で録音し、録音中に再読み込みする）
    page.set_viewport_size(WIDTH_VIEWPORT)
    ancestor = write_file(tmp_path / "CLAUDE.md", ANCESTOR_BODY)
    fake = start_fake_transcriber("done")
    url, _root = start_voice_preview(fake.url, make_item("D-1"))
    file_id = file_at(list_files(url), ancestor)["id"]
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, f"?tab=decisions&rule={file_id}")
    pane = _claude_md_pane(page)
    pane.get_by_role("button", name="コメント", exact=True).click()
    start_recording(pane.locator(f"form[data-id='{target_of(ancestor)}']"))
    page.wait_for_timeout(PERSIST_WAIT_MS)
    page.route(CLAUDE_MD_LIST_URL, _fail_list)
    page.reload()
    # 実行（入力欄を開く）
    open_input = page.get_by_role("button", name="入力欄を開く")
    open_input.click(timeout=VOICE_TIMEOUT_MS)
    # 検証（「CLAUDE.md」タブの「再試行」にフォーカスがあり、残っている録音の帯を出し続ける）
    expect(page.locator(CURRENT_TAB)).to_have_attribute("data-tab", "claude-md")
    expect(page.locator(RETRY_BUTTON)).to_be_focused(timeout=UPDATE_TIMEOUT_MS)
    expect(open_input).to_be_visible()
    # 実行（再試行し、入力欄を開く）
    page.unroute(CLAUDE_MD_LIST_URL, _fail_list)
    page.locator(RETRY_BUTTON).click()
    expect(_claude_md_row(page, file_id)).to_be_visible()
    open_input.click()
    # 検証
    _assert_opened_in_pane(page, tmp_path, str(file_id))


# 端末に残った録音の 1 件と断片 1 件を書き込む（version が null なら、保存形式のバージョンのキーを持たせない）
SEED_RECORDING_JS = """async ([target, label, version]) => {
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open("mindstella-voice", 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("recordings", { keyPath: "id" });
      request.result.createObjectStore("chunks", { keyPath: ["id", "seq"] });
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  const recording = {
    id: "old-recording", workspace: decodeURIComponent(location.pathname.split("/")[2]), key: `${target}#`,
    destination: { target, loc: null }, view: "panel", label, selection: { start: 0, end: 0 },
    mimeType: "audio/webm", phase: "recording", elapsed: 5, bytes: 4, chunks: 1, startedAt: 1,
    ...(version === null ? {} : { version }),
  };
  const transaction = db.transaction(["recordings", "chunks"], "readwrite");
  transaction.objectStore("recordings").put(recording);
  transaction.objectStore("chunks").put({ id: recording.id, seq: 0, data: new Uint8Array([1, 2, 3, 4]).buffer });
  await new Promise((resolve, reject) => { transaction.oncomplete = resolve; transaction.onerror = () => reject(transaction.error); });
  db.close();
}"""

# 文字起こしの応答の文字
OLD_RECORDING_TEXT = "図を先に置く"


def _assert_transcribed_in_band(page: Page, root: Path, _rule: str) -> None:
    """行き先が無い録音の帯で文字起こしし、結果とコピーのボタンを帯に出して、書き込みを追加しないことを確認する。"""
    band = page.get_by_role("status").filter(has_text="を入れる入力欄がありません").locator("xpath=..")
    expect(band).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    expect(band.get_by_role("button", name="破棄", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="入力欄を開く")).to_have_count(0)
    band.get_by_role("button", name="文字起こし", exact=True).click()
    result = page.get_by_role("status").filter(has_text="残っていた録音を文字起こししました。").locator("xpath=..")
    expect(result).to_contain_text(OLD_RECORDING_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(result.get_by_role("button", name="文字起こしの結果をコピー")).to_be_visible()
    assert not (root / RECORD_DIR / "comments.yaml").exists()


def _assert_opened_in_pane(page: Page, _root: Path, rule: str) -> None:
    """向けた先の CLAUDE.md のペインの「コメント」のタブで、録音の入力欄が開いていることを確認する。"""
    pane = _claude_md_pane(page)
    expect(page).to_have_url(re.compile(rf"rule={rule}(&|$)"))
    expect(pane.get_by_role("button", name="コメント", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(pane.get_by_role("button", name="挿入", exact=True)).to_be_focused()


def _assert_input_opened(page: Page, root: Path, rule: str) -> None:
    """残っている録音の帯の「入力欄を開く」で、向けた先の CLAUDE.md のペインのコメントの入力が開くことを確認する。"""
    # 一覧を取得する前に押すと「CLAUDE.md」タブを開くため、タブの件数が出るまで待つ
    expect(page.locator(f"{CLAUDE_MD_TAB} > span")).to_have_count(1, timeout=UPDATE_TIMEOUT_MS)
    page.get_by_role("button", name="入力欄を開く").click(timeout=VOICE_TIMEOUT_MS)
    _assert_opened_in_pane(page, root, rule)


def _assert_no_destination(page: Page, _root: Path, _rule: str) -> None:
    """残っている録音の帯に、行き先が無いことのみを出すことを確認する。"""
    expect(page.get_by_role("status").filter(has_text="を入れる入力欄がありません")).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    expect(page.get_by_role("button", name="入力欄を開く")).to_have_count(0)


@pytest.mark.parametrize(
    ("file_path", "version", "check"),
    [
        pytest.param("workspace/CLAUDE.local.md", None, _assert_transcribed_in_band, id="local-without-version"),
        pytest.param("workspace/CLAUDE.md", None, _assert_transcribed_in_band, id="workspace-without-version"),
        pytest.param("workspace/CLAUDE.local.md", 2, _assert_input_opened, id="local-version-2"),
        pytest.param("workspace/CLAUDE.md", 2, _assert_input_opened, id="workspace-version-2"),
        pytest.param("CLAUDE.md", 2, _assert_input_opened, id="ancestor-version-2"),
        pytest.param("outside/CLAUDE.md", 2, _assert_no_destination, id="not-listed-version-2"),
    ],
)
def test_normal_when_old_rule_recording_kept(
    page: Page,
    tmp_path: Path,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: StartVoicePreview,
    file_path: str,
    version: int | None,
    check: Callable[[Page, Path, str], None],
) -> None:
    """向けた先の値の意味を変更する前に残した録音は、行き先が無い録音として扱い、今の値の録音は入力欄へ戻す（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    link_original(root, tmp_path / "repository")
    write_file(root / LOCAL_RULE_FILE)
    write_file(tmp_path / "CLAUDE.md", ANCESTOR_BODY)
    # 一覧のファイルの向け先と `id`。一覧に無いファイルは、パスから向け先を作る
    listed = {str(file["path"]): (str(file["target"]), str(file["id"])) for file in list_files(url)}
    path = tmp_path / file_path
    target, rule = listed.get(str(path), (target_of(path), ""))
    page.add_init_script(FAKE_MIC_SCRIPT)
    page.route("**/api/transcriptions", lambda route: route.fulfill(json={"text": OLD_RECORDING_TEXT}))
    open_spa(page, url, "?tab=decisions")
    page.evaluate(SEED_RECORDING_JS, [target, f"{path.name} へのコメント", version])
    # 実行
    page.reload()
    # 検証
    check(page, root, rule)


# ─── 一覧のページ（制約「一覧のページ」「スレッドの一覧のページ」） ───


def test_normal_when_page_turned(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ページを切り替えると URL の `page` と履歴が変わり、今のページの項目のみを描く（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    url = write_preview(*many_items(make_item, "R", 101))
    # 実行
    open_spa(page, url, "?tab=research")
    rows = page.locator(TABLE_ROWS)
    nav = pager(page, "調査の一覧")
    # 検証
    expect_ids(rows, numbered_ids("R", 1, 50))
    expect_page_params(page, {})
    expect(nav.get_by_role("status")).to_have_text("101 件中 1〜50 件")
    expect(nav.get_by_role("button", name="前のページ")).to_have_attribute("aria-disabled", "true")
    # 実行（表を下へスクロールし、「次のページ」を押す）
    before = _history_length(page)
    rows.last.scroll_into_view_if_needed()
    nav.get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect_ids(rows, numbered_ids("R", 51, 100))
    wait_scrolled_to_top(page, TABLE_ROWS)
    assert _history_length(page) == before + 1
    expect(nav.get_by_role("button", name="次のページ")).to_be_focused()
    # 実行（「3 ページ」を押す）
    nav.get_by_role("button", name="3 ページ").click()
    # 検証
    expect_ids(rows, ["R-101"])
    expect(nav.get_by_role("button", name="次のページ")).to_have_attribute("aria-disabled", "true")
    # 実行（ブラウザで戻る）
    page.go_back()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect_ids(rows, numbered_ids("R", 51, 100))
    # 実行（再読み込みする）
    page.reload()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect_ids(rows, numbered_ids("R", 51, 100))


@pytest.mark.parametrize(
    ("search", "params", "shown", "count", "first"),
    [
        pytest.param("tab=research&page=9", {"page": "2"}, TABLE_ROWS, 1, "R-51", id="over-last"),
        pytest.param("tab=research&page=0", {}, TABLE_ROWS, 50, "R-1", id="zero"),
        pytest.param("tab=research&page=x", {}, TABLE_ROWS, 50, "R-1", id="not-number"),
        pytest.param("tab=research&page.完了=2", {}, TABLE_ROWS, 50, "R-1", id="column-in-table"),
        pytest.param("tab=tasks&page.無い状態=2", {}, "main .mdmark-view-column [data-card]", 1, "T-1", id="unknown-status"),
        pytest.param("tab=tasks&page=2", {}, "main .mdmark-view-column [data-card]", 1, "T-1", id="page-in-board"),
        pytest.param("page=2", {}, "#tile-open", 1, "", id="overview"),
    ],
)
def test_normal_when_page_out_of_range(
    page: Page, write_preview: WritePreview, make_item: MakeItem, search: str, params: dict[str, str], shown: str, count: int, first: str
) -> None:
    """範囲を超えたページは最後のページに置き換え、形式と画面に合わない値は URL から外す（正常系）。"""
    # 準備
    url = write_preview(*many_items(make_item, "R", TWO_PAGES), make_item("T-1", status="未着手"))
    open_spa(page, url, "?tab=notes")
    before = _history_length(page)
    # 実行
    open_spa(page, url, f"?{search}")
    # 検証
    expect_page_params(page, params)
    expect(page.locator(shown)).to_have_count(count)
    expect(page.locator(shown).first).to_contain_text(first)
    # 開いた 1 回分のみ増え、URL の書き換えでは増えない
    assert _history_length(page) == before + 1


def _filter_by_tag(page: Page) -> None:
    """絞り込みのドロワーでタグ「仕様」を選ぶ。"""
    topbar_button(page, "絞り込み").click()
    filter_drawer(page).get_by_role("checkbox", name="仕様").check()


def _sort_by_number(page: Page) -> None:
    """並べ替えを連番に変更する。"""
    page.get_by_role("group", name="並べ替え").get_by_role("button", name="連番").click()


def _show_favorites_only(page: Page) -> None:
    """表示の設定でお気に入りだけを表示する。"""
    topbar_button(page, "表示の設定").click()
    page.get_by_role("dialog", name="表示の設定").get_by_role("checkbox", name="お気に入りだけを表示する").check()


def _assert_restored_by_back(page: Page, before: int, ids: list[str]) -> None:
    """履歴が 1 つだけ増え、戻ると変える前の条件の 2 ページ目が並ぶことを確認する。"""
    assert _history_length(page) == before + 1
    page.go_back()
    expect_page_params(page, {"page": "2"})
    expect_ids(page.locator(CARDS), ids)


def _skip_back_check(_page: Page, _before: int, _ids: list[str]) -> None:
    """端末の設定の変更は URL に持たないため、戻る操作を確認しない。"""


@pytest.mark.parametrize(
    ("change", "expected", "check_back"),
    [
        pytest.param(_filter_by_tag, ["A-101"], _assert_restored_by_back, id="filter"),
        pytest.param(_sort_by_number, numbered_ids("A", 1, 50), _assert_restored_by_back, id="sort"),
        pytest.param(_show_favorites_only, ["A-1"], _skip_back_check, id="favorites-only"),
    ],
)
def test_normal_when_page_reset(
    page: Page,
    write_preview: WritePreview,
    make_item: MakeItem,
    change: Callable[[Page], None],
    expected: list[str],
    check_back: Callable[[Page, int, list[str]], None],
) -> None:
    """絞り込み・並べ替え・お気に入りの指定を変えると、変更と同じ書き換えで `page` を外す（正常系）。"""
    # 準備（更新日時は A-101 が最も新しく、お気に入りの A-1 が先頭に並ぶ）
    page.set_viewport_size(PAGER_SIZE)
    docs = [make_item(f"A-{number}", updated=f"2026-10-12T{number // 60:02d}:{number % 60:02d}:00+00:00") for number in range(1, 101)]
    url = write_preview(*docs, make_item("A-101", updated="2026-10-12T03:00:00+00:00", tags=[{"name": "仕様"}]))
    seed_favorites(url, ["A-1"])
    open_spa(page, url, "?tab=docs&page=2")
    cards = page.locator(CARDS)
    second_page = numbered_ids("A", 52, 3)
    expect_ids(cards, second_page)
    before = _history_length(page)
    # 実行
    change(page)
    # 検証
    expect_page_params(page, {})
    expect_ids(cards, expected)
    check_back(page, before, second_page)


def test_normal_when_board_column_page(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """ボードは状態の列ごとに `page.{状態}` を持ち、ほかの列のページを変えない（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    done = [make_item(item_id, status="完了") for item_id in numbered_ids("T", 1, 51)]
    held = [make_item(item_id, status="保留") for item_id in numbered_ids("T", 52, 102)]
    url = write_preview(*done, *held, make_item("T-103", status="未着手"))
    # 実行
    open_spa(page, url, "?tab=tasks&page.保留=2")
    # 検証
    expect(board_cards(page, "保留")).to_have_count(1)
    expect(board_cards(page, "保留")).to_have_attribute("data-card", "T-102")
    expect(board_cards(page, "完了")).to_have_count(50)
    expect(board_cards(page, "未着手")).to_have_count(1)
    expect(board_count(page, "保留")).to_have_text("51")
    expect(board_count(page, "完了")).to_have_text("51")
    expect(board_count(page, "未着手")).to_have_text("1")
    expect(pager(page, "未着手の列")).to_have_count(0)
    # 実行（完了の列の「次のページ」を押す）
    pager(page, "完了の列").get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {"page.保留": "2", "page.完了": "2"})
    expect(board_cards(page, "完了")).to_have_count(1)
    expect(board_cards(page, "完了")).to_have_attribute("data-card", "T-51")
    expect(board_cards(page, "保留")).to_have_count(1)
    expect(board_cards(page, "保留")).to_have_attribute("data-card", "T-102")


def test_normal_when_page_restored(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タブの帯と表示形式の切り替えで戻ると、保持しているページを search params に付ける（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    url = write_preview(*many_items(make_item, "A", 101), make_item("D-1"))
    open_spa(page, url, "?tab=docs")
    tabs = page.get_by_role("navigation", name="項目の種類")
    views = page.get_by_role("group", name="表示形式")
    nav = pager(page, "資料の一覧")
    cards = page.locator(CARDS)
    rows = page.locator(TABLE_ROWS)
    # 実行（カードを 2 ページ目に切り替え、表示形式を表にする）
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    views.get_by_role("button", name="表").click()
    # 検証
    expect_page_params(page, {})
    expect(rows).to_have_count(50)
    # 実行（表を 3 ページ目に切り替え、検討事項のタブを開いて資料のタブへ戻る）
    nav.get_by_role("button", name="3 ページ").click()
    expect_page_params(page, {"page": "3"})
    tabs.locator("[data-tab=decisions]").click()
    expect(page.locator("main#main")).to_contain_text("D-1の題")
    expect_page_params(page, {})
    tabs.locator("[data-tab=docs]").click()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect(cards).to_have_count(50)
    # 実行（表示形式を表にする）
    views.get_by_role("button", name="表").click()
    # 検証
    expect_page_params(page, {"page": "3"})
    expect(rows).to_have_count(1)
    # 実行（並べ替えを変えて 2 ページ目に切り替え、検討事項のタブを開いて資料の表へ戻る）
    page.get_by_role("columnheader", name="タイトル").locator("button[data-sort]").click()
    expect_page_params(page, {})
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    tabs.locator("[data-tab=decisions]").click()
    expect(page.locator("main#main")).to_contain_text("D-1の題")
    tabs.locator("[data-tab=docs]").click()
    views.get_by_role("button", name="表").click()
    # 検証
    expect(rows).to_have_count(50)
    expect_page_params(page, {})
    expect(page).not_to_have_url(re.compile(r"[?&]sort="))


def test_normal_when_located_on_another_page(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """「一覧で場所を表示する」と前後の項目への移動は、項目のあるページへ切り替えてからスクロールする（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url = write_preview(*many_items(make_item, "R", TWO_PAGES))
    # 実行
    open_spa(page, url, "?tab=research&id=R-51")
    detail = page.get_by_role("complementary", name="詳細")
    # 検証
    expect_ids(page.locator(TABLE_ROWS), numbered_ids("R", 1, 50))
    expect_page_params(page, {})
    before = _history_length(page)
    # 実行（「一覧で場所を表示する」を押す）
    detail.get_by_role("button", name=LOCATE_NAME).click()
    # 検証
    expect_page_params(page, {"page": "2"})
    expect(located_row(page, "R-51")).to_be_focused()
    expect(located_row(page, "R-51")).to_be_in_viewport()
    expect(detail.get_by_role("group", name="一覧の並び")).to_have_text("51 / 51")
    assert _history_length(page) == before
    # 実行（↑ を押す）
    page.keyboard.press("ArrowUp")
    # 検証
    expect(page).to_have_url(re.compile(r"[?&]id=R-50(&|$)"))
    expect_page_params(page, {})
    expect(located_row(page, "R-50")).to_be_focused()
    expect(located_row(page, "R-50")).to_be_in_viewport()
    assert _history_length(page) == before + 1


def test_normal_when_changed_page_marked(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """差分の表示の間、変更のある項目を含むページの番号か「…」にマーカーを出す（正常系）。"""
    # 準備（V-1 で R-1 を、V-2 で R-51 と R-300 を変更する）
    page.set_viewport_size(PAGER_SIZE)
    root = make_workspace(*many_items(make_item, "R", 500))
    workspace = str(root)
    call_or_write(call_tool, "update", workspace=workspace, id="R-1", item={"title": "先に変えた題"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="1 つ目")
    call_or_write(call_tool, "update", workspace=workspace, id="R-51", item={"title": "変えた題 51"})
    call_or_write(call_tool, "update", workspace=workspace, id="R-300", item={"title": "変えた題 300"})
    call_or_write(call_tool, "commit", workspace=workspace, summary="2 つ目")
    served = call_tool("preview_url", workspace=workspace)
    assert served.data is not None
    # 実行
    open_spa(page, as_str(served.data["url"]), "?tab=research&diff=V-2")
    nav = pager(page, "調査の一覧")
    # 検証
    expect(nav.get_by_role("button", name="2 ページ（変更あり）", exact=True)).to_be_visible()
    omitted = nav.get_by_role("img", name="6〜9 ページに変更あり", exact=True)
    expect(omitted).to_be_visible()
    expect(nav.get_by_role("button", name="1 ページ", exact=True)).to_be_visible()
    expect(nav.get_by_role("button", name="10 ページ", exact=True)).to_be_visible()
    # 実行（差分の表示から抜ける）
    page.locator("header button[aria-label^=変更履歴]").click()
    page.get_by_role("dialog", name="変更履歴").locator("button[data-sel='']").click()
    # 検証
    expect(page).not_to_have_url(re.compile(r"diff="))
    expect_page_params(page, {})
    expect(nav.get_by_role("button", name="2 ページ", exact=True)).to_be_visible()
    expect(omitted).to_have_count(0)


def test_normal_when_thread_page_turned(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_post: MakePost, make_thread: MakeThread
) -> None:
    """スレッドの一覧を `tpage` でページに分け、履歴に積まずに切り替える（正常系）。"""
    # 準備（最後の書き込みが TH-1 から順に古くなる）
    page.set_viewport_size(PAGER_SIZE)
    opened = [make_thread(f"TH-{number}", make_post(f"TH-{number}-1", created=f"2026-10-{12 + (60 - number) // 60}T10:{(60 - number) % 60:02d}:00+00:00")) for number in range(1, 52)]
    closed_at = "2026-10-11T00:00:00+00:00"
    closed = make_thread(
        "TH-52",
        make_post("TH-52-1", created=closed_at),
        status="closed",
        events=[{"kind": "closed", "author": "user", "reason": None, "created": closed_at}],
    )
    url, _ = write_review_preview(make_item("R-1"), threads=(*opened, closed))
    open_spa(page, url, "?panel=comments")
    panel = page.get_by_role("dialog", name="コメント", exact=True)
    rows = panel.locator("li[data-thread]")
    nav = pager(page, "スレッドの一覧")
    expect_ids(rows, numbered_ids("TH", 1, 50))
    before = _history_length(page)
    # 実行（「次のページ」を押し、並んだスレッドを開いて一覧へ戻る）
    nav.get_by_role("button", name="次のページ").click()
    # 検証
    expect_page_params(page, {"tpage": "2"})
    expect_ids(rows, ["TH-51"])
    assert _history_length(page) == before
    panel.locator("[data-focus='thread:TH-51']").click()
    panel.get_by_role("button", name="一覧へ戻る").click()
    expect_page_params(page, {"tpage": "2"})
    expect_ids(rows, ["TH-51"])
    # 実行（全体の検索の結果から R-1 を開く）
    page.keyboard.press("Control+k")
    page.get_by_role("combobox", name="検索キーワード").fill("R-1")
    page.get_by_role("option").filter(has_text="R-1の題").click()
    # 検証
    expect(page.get_by_role("complementary", name="詳細")).to_contain_text("R-1の題")
    expect_page_params(page, {"tpage": "2"})
    expect_ids(rows, ["TH-51"])
    # 実行（状態の絞り込みを「すべて」にする）
    panel.get_by_role("group", name="スレッドの状態で絞る").get_by_role("button", name="すべて").click()
    # 検証
    expect_page_params(page, {})
    expect_ids(rows, numbered_ids("TH", 1, 50))
    # 実行（2 ページ目でコメントの一覧を閉じる）
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"tpage": "2"})
    panel.get_by_role("button", name="コメントの一覧を閉じる").click()
    # 検証
    expect(panel).to_have_count(0)
    expect_page_params(page, {})


def test_normal_when_favorites_changed_on_other_screen(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """お気に入りの指定を変えると、全ての画面の保持しているページを削除し、戻った画面を 1 ページ目で開く（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    url = write_preview(*many_items(make_item, "A", 101), make_item("T-1"))
    seed_favorites(url, numbered_ids("A", 1, 51))
    open_spa(page, url, "?tab=docs")
    tabs = page.get_by_role("navigation", name="項目の種類")
    nav = pager(page, "資料の一覧")
    nav.get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    tabs.locator("[data-tab=tasks]").click()
    expect_page_params(page, {})
    # 実行（表示の設定でお気に入りだけを表示し、資料のタブを開く）
    _show_favorites_only(page)
    tabs.locator("[data-tab=docs]").click()
    # 検証
    expect(nav.get_by_role("status")).to_have_text("51 件中 1〜50 件")
    expect_page_params(page, {})
    expect_ids(page.locator(CARDS), numbered_ids("A", 1, 50))


def test_normal_when_page_disappears(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, page: Page) -> None:
    """開いている間に項目が減って今のページが無くなると、再読み込みの操作なしで最後のページに置き換える（正常系）。"""
    # 準備
    page.set_viewport_size(PAGER_SIZE)
    root = make_workspace(*many_items(make_item, "R", TWO_PAGES))
    served = call_tool("preview_url", workspace=str(root))
    assert served.data is not None
    open_spa(page, as_str(served.data["url"]), "?tab=research&page=2")
    rows = page.locator(TABLE_ROWS)
    expect_ids(rows, ["R-51"])
    before = _history_length(page)
    # 実行
    call_or_write(call_tool, "remove", workspace=str(root), id="R-51")
    # 検証
    expect(rows).to_have_count(50, timeout=UPDATE_TIMEOUT_MS)
    expect_ids(rows, numbered_ids("R", 1, 50))
    expect_page_params(page, {})
    expect(pager(page, "調査の一覧")).to_have_count(0)
    assert _history_length(page) == before


# 「CLAUDE.md」タブの一覧のスクロール領域
CLAUDE_MD_AREA = "div:has(> section[aria-labelledby^='claude-md-'])"

# 概要・設定の画面・一覧がどれも縦にスクロールし、一覧の表が横にもスクロールする窓
MOVE_SIZE: ViewportSize = {"width": 800, "height": 420}


@dataclass(frozen=True)
class ScreenMove:
    """スクロールした画面から別の画面へ移る組。"""

    # 移動元の画面を開く search
    search: str
    # 移動元と移動先のスクロール領域
    source: str
    target: str
    # 移動元でスクロールする位置（縦・横）
    top: int
    left: int
    # 移動先の画面を開く操作
    move: Callable[[Page], None]


def _tab_step(tab: str) -> Callable[[Page], None]:
    """タブのバーから種類の画面を開く操作を返却する。"""

    def _open_tab(page: Page) -> None:
        """タブを押し、選んだタブになるのを待つ。"""
        button = page.get_by_role("navigation", name="項目の種類").locator(f"[data-tab={tab}]")
        button.click()
        expect(button).to_have_attribute("aria-current", "page")

    return _open_tab


def _open_settings_via_research(page: Page) -> None:
    """調査の一覧を間に開いてから、設定の画面を開く。"""
    _tab_step("research")(page)
    open_settings_screen(page)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(ScreenMove("", MAIN_AREA, MAIN_AREA, 60, 0, open_settings_screen), id="overview-settings"),
        pytest.param(ScreenMove("?tab=settings", MAIN_AREA, MAIN_AREA, 60, 0, _tab_step("overview")), id="settings-overview"),
        pytest.param(ScreenMove("", MAIN_AREA, MAIN_AREA, 60, 0, _open_settings_via_research), id="overview-research-settings"),
        pytest.param(ScreenMove("?tab=docs", CARDS_AREA, CARDS_AREA, 300, 0, _tab_step("external")), id="docs-external"),
        pytest.param(ScreenMove("?tab=settings", MAIN_AREA, CLAUDE_MD_AREA, 60, 0, _tab_step("claude-md")), id="settings-claude_md"),
        pytest.param(ScreenMove("?tab=research", TABLE_AREA, TABLE_AREA, 300, 40, _tab_step("terms")), id="research-terms"),
    ],
)
def test_normal_when_other_screen_from_scrolled(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, case: ScreenMove
) -> None:
    """スクロールした画面から、まだ開いていない画面を開くと、先頭から表示する（正常系）。"""
    # 準備
    page.set_viewport_size(MOVE_SIZE)
    url, root = write_review_preview(
        *many_items(make_item, "D", 40),
        *many_items(make_item, "R", 40),
        *many_items(make_item, "G", 40),
        *many_items(make_item, "A", 40),
        *(external_item(f"A-{number}", f"content/s{number}.mark.md") for number in range(41, 81)),
    )
    # 「CLAUDE.md」タブの一覧に、画面に収まらない件数のファイルを並べる
    write_imports(root, 20)
    open_spa(page, url, case.search)
    scroll_area_to(page, case.source, case.top, case.left)
    # 実行
    case.move(page)
    # 検証
    assert_scrollable_at_top(page, case.target, case.top, case.left)


def test_normal_when_back_to_scrolled_screen(page: Page, spa_preview: str) -> None:
    """スクロールした概要と設定の画面を戻る・進むで行き来すると離れる前の位置に戻し、同じ画面のままパネルを開閉しても位置を変えない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 420})
    open_spa(page, spa_preview)
    scroll_area_to(page, MAIN_AREA, 60)
    open_settings_screen(page)
    scroll_area_to(page, MAIN_AREA, 150)
    # 実行（戻る）
    page.go_back()
    # 検証
    expect(page.locator("#tile-open")).to_be_visible()
    wait_area_scrolled(page, MAIN_AREA, 60)
    # 実行・検証（コメントの一覧を開いて閉じる）
    page.get_by_role("banner").get_by_role("button", name=re.compile("^コメント")).click()
    panel = page.get_by_role("dialog", name="コメント")
    expect(panel).to_be_visible()
    assert_kept_at(page, MAIN_AREA, 60)
    panel.get_by_role("button", name="コメントの一覧を閉じる").click()
    expect(panel).to_have_count(0)
    assert_kept_at(page, MAIN_AREA, 60)
    # 実行（進む）
    page.go_forward()
    # 検証
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()
    wait_area_scrolled(page, MAIN_AREA, 150)


# 保存領域の、画面と表示形式のスクロール位置（縦・横）が指定した値になったか
_SAVED_POSITION_JS = """([key, top, left]) => Object.entries(sessionStorage).some(([name, value]) => {
    const saved = name.startsWith('mindmap-list-scroll') ? JSON.parse(value)[key] : undefined;
    return saved?.top === top && saved?.left === left;
})"""


def _external_items(count: int) -> list[dict[str, object]]:
    """下書きの外部の資料を、連番で count 件作る。"""
    return [external_item(item_id, f"content/{item_id}.mark.md") for item_id in numbered_ids("A", 1, count)]


@dataclass(frozen=True)
class SwitchedList:
    """ボードと切り替える一覧。"""

    # 画面を指す search の値と、画面の名前
    tab: str
    label: str
    # ボードと切り替える表示形式の search の値・ボタンの名前・スクロール領域
    view: str
    view_name: str
    area: str
    # 一覧に並べる、状態が同じ 100 件の項目
    items: Callable[[MakeItem], list[dict[str, object]]]
    # 横へスクロールする位置（1 回目・2 回目。カードは横にスクロールしない）
    left: int
    next_left: int


def _switch_view(page: Page, name: str) -> None:
    """表示形式を切り替える。"""
    page.get_by_role("group", name="表示形式").get_by_role("button", name=name, exact=True).click()


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            SwitchedList("tasks", "タスク", "table", "表", TABLE_AREA, lambda make: many_items(make, "T", 100, status="未着手"), 40, 20), id="tasks-table"
        ),
        pytest.param(
            SwitchedList("decisions", "検討事項", "table", "表", TABLE_AREA, lambda make: many_items(make, "D", 100, status="未決定"), 40, 20),
            id="decisions-table",
        ),
        pytest.param(SwitchedList("docs", "資料", "table", "表", TABLE_AREA, lambda make: many_items(make, "A", 100, status="下書き"), 40, 20), id="docs-table"),
        pytest.param(SwitchedList("docs", "資料", "cards", "カード", CARDS_AREA, lambda make: many_items(make, "A", 100, status="下書き"), 0, 0), id="docs-cards"),
        pytest.param(SwitchedList("external", "外部", "table", "表", TABLE_AREA, lambda _: _external_items(100), 40, 20), id="external-table"),
        pytest.param(SwitchedList("external", "外部", "cards", "カード", CARDS_AREA, lambda _: _external_items(100), 0, 0), id="external-cards"),
    ],
)
def test_normal_when_view_switched_with_board(page: Page, write_preview: WritePreview, make_item: MakeItem, case: SwitchedList) -> None:
    """表かカードとボードを切り替えて戻ると、どちらも離れる前の位置に戻し、その後の位置も残す（正常系）。"""
    # 準備
    page.set_viewport_size(MOVE_SIZE)
    open_spa(page, write_preview(*case.items(make_item)), f"?tab={case.tab}&view={case.view}")
    scroll_area_to(page, case.area, 300, case.left)
    _switch_view(page, "ボード")
    scroll_area_to(page, BOARD_AREA, 150, 60)
    # 実行・検証（元の表示形式に戻す）
    _switch_view(page, case.view_name)
    wait_area_position(page, case.area, 300, case.left)
    # 実行・検証（再読み込みをせずにボードに戻す）
    _switch_view(page, "ボード")
    wait_area_position(page, BOARD_AREA, 150, 60)
    # 実行・検証（元の表示形式に戻してスクロールし、再読み込みする）
    _switch_view(page, case.view_name)
    scroll_area_to(page, case.area, 200, case.next_left)
    page.wait_for_function(_SAVED_POSITION_JS, arg=[f"{case.tab}:{case.view}", 200, case.next_left])
    page.reload()
    wait_area_position(page, case.area, 200, case.next_left)
    # 実行・検証（ボードを経由して戻し、次のページへ切り替える）
    _switch_view(page, "ボード")
    expect(page.locator(BOARD_AREA)).to_be_visible()
    _switch_view(page, case.view_name)
    wait_area_position(page, case.area, 200, case.next_left)
    pager(page, f"{case.label}の一覧").get_by_role("button", name="次のページ").click()
    expect_page_params(page, {"page": "2"})
    expect(pager(page, f"{case.label}の一覧").get_by_role("status")).to_have_text("100 件中 51〜100 件")
    wait_area_position(page, case.area, 0, case.next_left)


def _long_lines(name: str) -> str:
    """スクロール領域に収まらない、`{name} {番号} 番目` の段落を並べた本文を返却する。"""
    return "\n\n".join(f"{name} {number} 番目" for number in range(1, 121)) + "\n"


# 全画面の本文のスクロール領域
FULL_BODY_AREA = "[role=dialog] .panel-body"

# CLAUDE.md のペインと、その全画面の本文のスクロール領域
RULE_AREA = f"aside[aria-label='{CLAUDE_MD_PANE_NAME}'] [data-selection-scope]"
FULL_RULE_AREA = "[role=dialog] [data-selection-scope]"


@dataclass(frozen=True)
class BodyMove:
    """スクロールした本文から別の項目・CLAUDE.md の本文へ移る組。"""

    # 移動元の本文を開く search
    search: str
    # 本文のスクロール領域
    area: str
    # 移動元の本文を表示するまでの操作と、移動先の本文を開く操作
    prepare: Callable[[Page], None]
    move: Callable[[Page], None]
    # 移動先の本文の最初の行
    opened: str


def _press_full(page: Page) -> None:
    """全画面表示を押す。"""
    page.get_by_role("button", name="全画面表示").click()
    expect(page.get_by_role("dialog")).to_be_visible()


def _press_next_item(frame: str) -> Callable[[Page], None]:
    """frame（詳細パネルか全画面）の中の見出しのボタンで、一覧の次の項目へ移る操作を返却する。"""
    return lambda page: page.locator(frame).get_by_role("button", name=re.compile("^一覧の次の項目")).click()


def _press_forward(frame: str) -> Callable[[Page], None]:
    """frame（CLAUDE.md のペインか全画面）の中の見出しの → で、次に閲覧した CLAUDE.md へ進む操作を返却する。"""
    return lambda page: page.locator(frame).get_by_role("button", name="次の項目へ進む").click()


def _load_both_rules(page: Page) -> None:
    """ローカルルールを開いてからワークスペースルールへ戻り、両方の本文を読み込む。"""
    _open_local_rule(page)
    page.locator(RULE_AREA).get_by_text("ローカル 1 番目", exact=True).wait_for()
    page.get_by_role("button", name="前の項目へ戻る").click()
    page.locator(RULE_AREA).get_by_text("共通 1 番目", exact=True).wait_for()


def _load_both_rules_full(page: Page) -> None:
    """両方の CLAUDE.md の本文を読み込んでから、ワークスペースルールを全画面にする。"""
    _load_both_rules(page)
    _press_full(page)


def _open_first_doc(page: Page) -> None:
    """資料の表から A-1 を開く（一覧の並びの前後へ移るボタンは、一覧から開いた場合のみ出る）。"""
    page.locator("tbody button[data-id='A-1']").first.click()
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()


def _open_first_doc_full(page: Page) -> None:
    """資料の表から A-1 を開き、全画面にする。"""
    _open_first_doc(page)
    _press_full(page)


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(BodyMove("?tab=docs&view=table", BODY_AREA, _open_first_doc, _press_next_item("aside[aria-label='詳細']"), "資料 1 番目"), id="item-panel"),
        pytest.param(BodyMove("?tab=docs&view=table", FULL_BODY_AREA, _open_first_doc_full, _press_next_item("[role=dialog]"), "資料 1 番目"), id="item-full"),
        pytest.param(BodyMove("?tab=docs&rule=workspace", RULE_AREA, _load_both_rules, _press_forward(f"aside[aria-label='{CLAUDE_MD_PANE_NAME}']"), "ローカル 1 番目"), id="rule-panel"),
        pytest.param(BodyMove("?tab=docs&rule=workspace", FULL_RULE_AREA, _load_both_rules_full, _press_forward("[role=dialog]"), "ローカル 1 番目"), id="rule-full"),
    ],
)
def test_normal_when_other_body_from_scrolled(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem, case: BodyMove
) -> None:
    """スクロールした本文から、まだ開いていない項目か別の CLAUDE.md を開くと、本文を先頭から表示する（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 520})
    url, root = write_review_preview(
        make_item("A-1"),
        make_item("A-2"),
        bodies={"A-1.mark.md": LONG_BODY, "A-2.mark.md": _long_lines("資料")},
    )
    link_original(root, tmp_path / "repository", _long_lines("共通"))
    (root / LOCAL_RULE_FILE).write_text(_long_lines("ローカル"), encoding="utf-8")
    open_spa(page, url, case.search)
    case.prepare(page)
    page.wait_for_function("(selector) => document.querySelectorAll(`${selector} p`).length >= 120", arg=case.area)
    scroll_area_to(page, case.area, 400)
    # 実行
    case.move(page)
    # 検証
    expect(page.locator(case.area).get_by_text(case.opened, exact=True)).to_be_visible()
    assert_scrollable_at_top(page, case.area, 400)


# スレッドの書き込みの並びのスクロール領域
POSTS_AREA = "ol:has([data-post-id])"


def test_normal_when_post_link_to_other_thread(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, make_thread: MakeThread, make_post: MakePost
) -> None:
    """スクロールしたスレッドから書き込みの ID のリンクで別のスレッドを開くと、指した書き込みの先頭を表示する（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 700})
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(
            make_thread("TH-1", make_post("TH-1-1", author="ai", body=_long_lines("質問") + "\nTH-2-1")),
            make_thread("TH-2", make_post("TH-2-1", author="ai", body=_long_lines("答え"))),
        ),
    )
    open_spa(page, url, "?panel=comments&thread=TH-1")
    link = page.locator("[data-post-id='TH-1-1'] button.idlink[data-post='TH-2-1']")
    link.scroll_into_view_if_needed()
    page.evaluate(SETTLED_SCROLL_TOP_JS, POSTS_AREA)
    # 実行
    link.click()
    # 検証
    post = page.locator("[data-post-id='TH-2-1']")
    expect(post).to_be_focused()
    assert parse_qs(urlsplit(page.url).query)["thread"] == ["TH-2"]
    page.wait_for_function(
        "(post) => { const list = post.closest('ol'); return list.scrollHeight - list.clientHeight > 1000"
        " && post.getBoundingClientRect().top >= list.getBoundingClientRect().top; }",
        arg=post.element_handle(),
    )
    page.evaluate(SETTLED_SCROLL_TOP_JS, POSTS_AREA)
    expect(post.get_by_text("答え 1 番目", exact=True)).to_be_in_viewport()


# 本文の区画の高さの 2 倍を超えるコードブロックの並び
CODE_BLOCKS = ("```python\n" + "".join(f"value_{number} = {number}\n" for number in range(1, 31)) + "```\n\n") * 4

# 先頭に「付録」へのリンク、途中に見出し「付録」を持ち、前後にコードブロックを並べる資料の本文
LONG_CODE_BODY = f"[付録へ](#付録)\n\n## 序章\n\n{CODE_BLOCKS}## 付録\n\n付録の段落\n\n{CODE_BLOCKS}"

# 「付録」の見出し
APPENDIX_HEADING = '.md [data-heading="付録"]'

# 画面の外枠（main の 3 つ上の、トップバーと本文を縦に並べる要素）と、全画面のモーダルの内側の要素
SHELL = "div:has(> div > div > main#main)"
MODAL_INNER = ".mantine-Modal-inner"

# 項目の追加のパネルで入力するタグの件数と、パネルの中身が画面の高さを超える画面の大きさ
TAG_COUNT = 45
LOW_VIEWPORT: ViewportSize = {"width": 1440, "height": 600}


def _assert_not_scrollable(frame: Locator) -> None:
    """枠がスクロールしておらず、中身の高さが枠の高さを超えないことを確認する。"""
    top, content, height = cast(
        "list[float]", cast("object", frame.evaluate("e => [e.scrollTop, e.scrollHeight, e.clientHeight]"))
    )
    assert top == 0
    assert content <= height


def _assert_topbar_at_top(page: Page) -> None:
    """トップバーが画面の上端にあることを確認する。"""
    box = page.get_by_role("banner").bounding_box()
    assert box is not None
    assert box["y"] == 0


def _add_long_tags(adding: Locator) -> None:
    """項目の追加のパネルで、1 行に 1 件ずつ並ぶ長さの名前のタグを TAG_COUNT 件入力する。"""
    tags = adding.get_by_role("combobox", name="タグを追加")
    for number in range(1, TAG_COUNT + 1):
        tags.fill(f"topic:長い名前のタグを一行に一件ずつ並べて確認する{number}")
        tags.press("Enter")


def _press_side_toc(page: Page) -> None:
    """右側の目次を開き、「付録」を押す。"""
    page.get_by_role("button", name="目次を表示").click()
    page.get_by_role("navigation", name="右側の目次").get_by_role("link", name="付録").click()


def _press_heading_link(page: Page) -> None:
    """本文の「付録」への見出しのリンクを押す。"""
    page.get_by_role("link", name="付録へ").click()


def _keep(_page: Page) -> None:
    """何もしない（URL で移動済み）。"""


@pytest.mark.parametrize(
    "size",
    [
        pytest.param({"width": 1440, "height": 900}, id="wide"),
        pytest.param({"width": 390, "height": 844}, id="narrow"),
    ],
)
@pytest.mark.parametrize(
    ("heading", "move"),
    [
        pytest.param("", _press_side_toc, id="toc"),
        pytest.param("", _press_heading_link, id="link"),
        pytest.param("&h=付録", _keep, id="url"),
    ],
)
def test_normal_when_heading_moved_keeps_shell(
    page: Page,
    make_item: MakeItem,
    write_preview: WritePreview,
    heading: str,
    move: Callable[[Page], None],
    size: ViewportSize,
) -> None:
    """コードブロックを含む長い本文で見出しへ移動しても、本文の区画のみをスクロールし、画面の外枠を動かさない（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": LONG_CODE_BODY})
    open_spa(page, url, f"?tab=docs&id=A-1{heading}")
    page.locator(APPENDIX_HEADING).first.wait_for(timeout=UPDATE_TIMEOUT_MS)
    # 実行
    move(page)
    # 検証（見出しが本文の区画の上端に、トップバーが画面の上端にある）
    assert_scrolled(page, APPENDIX_HEADING, "top")
    # 検証（画面の外枠をスクロールせず、中身の高さも広げない）
    _assert_not_scrollable(page.locator(SHELL))
    # 検証（右側の目次のボタンが、本文の区画の上端に留まる）
    area = page.locator(BODY_AREA).bounding_box()
    toc = page.get_by_role("button", name=re.compile("^目次を")).first.bounding_box()
    assert area is not None
    assert toc is not None
    assert 0 <= toc["y"] - area["y"] <= 24


def test_normal_when_heading_moved_in_full_screen(page: Page, make_item: MakeItem, write_preview: WritePreview) -> None:
    """詳細の全画面で見出しへ移動しても、本文の区画のみをスクロールし、モーダルの内側の要素を広げない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 900})
    url = write_preview(make_item("A-1"), bodies={"A-1.mark.md": LONG_CODE_BODY})
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&full=1&h=付録")
    # 検証
    assert_heading_at_top(page, APPENDIX_HEADING)
    _assert_not_scrollable(page.locator(MODAL_INNER))


def test_normal_when_panels_keep_shell(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem
) -> None:
    """長い CLAUDE.md のペインと、タグの多い項目の追加のパネルを最後までスクロールしても、画面の外枠を広げない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1440, "height": 900})
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md", f"{CODE_BLOCKS}最後の行\n")
    open_spa(page, url)
    # 実行（CLAUDE.md のペイン）
    _open_local_rule(page)
    _claude_md_pane(page).locator(".mdmark-code").last.wait_for(timeout=UPDATE_TIMEOUT_MS)
    last_line = _claude_md_pane(page).get_by_text("最後の行")
    last_line.scroll_into_view_if_needed(timeout=UPDATE_TIMEOUT_MS)
    # 検証
    expect(last_line).to_be_in_viewport()
    _assert_not_scrollable(page.locator(SHELL))
    _assert_topbar_at_top(page)
    # 実行（項目の追加のパネル）
    page.set_viewport_size(LOW_VIEWPORT)
    open_spa(page, url, "?tab=decisions")
    page.get_by_role("button", name="検討事項の項目を追加").click()
    adding = page.get_by_role("complementary", name="検討事項を追加")
    _add_long_tags(adding)
    last_field = adding.get_by_role("textbox").last
    last_field.scroll_into_view_if_needed()
    # 検証
    expect(last_field).to_be_in_viewport()
    _assert_not_scrollable(page.locator(SHELL))
    _assert_topbar_at_top(page)
