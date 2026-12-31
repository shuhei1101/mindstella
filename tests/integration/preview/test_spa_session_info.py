"""画面設計『セッションの情報.tsx』の結合テスト。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, Route, ViewportSize, expect
from preview_embed_helpers import CLIPBOARD_PERMISSIONS
from preview_spa_helpers import open_spa

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from workspace_fixtures import CallTool, MakeItem, MakeWorkspace

# 情報の面と、コピーのボタンの名前
DIALOG_NAME = "セッションの情報"
COPY_NAME = "tmux のコマンドをコピー"

# tmux のコマンド
ATTACH_COMMAND = "tmux attach-session -t '=ws-1'"

# 今の作業を始めてからの時間（1 時間 5 分）
WORK_ELAPSED = timedelta(hours=1, minutes=5, seconds=20)

# 作業中のセッションの状態の応答
WORKING: dict[str, object] = {
    "status": "running",
    "last_error": None,
    "waiting": 0,
    "warnings": [],
    "account": "/home/u/.claude-sub1",
    "specified_account": None,
    "closed": False,
    "background_tasks": [],
    "session_crons": [],
    "unidentified": False,
    "activity": "working",
    "balancer_account": "account-a",
    "context": {"used_tokens": 424_999, "max_tokens": 1_000_000, "used_percentage": 42},
    "model": {"name": "claude-opus-5-6", "effort": "high"},
    "current_work": {"started_at": None},
    "tmux": {"session": "ws-1", "attach_command": ATTACH_COMMAND},
}

# 利用枠の応答
USAGE: dict[str, object] = {
    "five_hour": {"used_percentage": 24.5, "resets_at": "2026-12-31T20:00:00Z"},
    "seven_day": {"used_percentage": 27.4, "resets_at": "2027-01-04T00:00:00Z"},
}

# 値を取得できない場合の文と、情報の値の数
UNAVAILABLE = "取得できません"
VALUE_COUNT = 8

# 画面幅
WIDE: ViewportSize = {"width": 1280, "height": 800}
PHONE: ViewportSize = {"width": 390, "height": 844}


@dataclass
class _Api:
    """セッションの状態と利用枠の応答を差し替え、受けた要求を数える。"""

    session: dict[str, object] | None = field(default_factory=lambda: dict(WORKING))
    usage: dict[str, object] | None = field(default_factory=lambda: dict(USAGE))
    # 真の間は、利用枠の要求に応答しない
    holds_usage: bool = False
    held: list[Route] = field(default_factory=list)
    session_count: int = 0
    usage_count: int = 0

    def install(self, page: Page) -> None:
        """画面の要求を差し替える。"""
        page.route("**/api/session", self._reply_session)
        page.route("**/api/session/usage", self._reply_usage)

    def release(self) -> None:
        """待たせている利用枠の要求に応答する。"""
        self.holds_usage = False
        for route in self.held:
            _fulfill(route, self.usage)
        self.held.clear()

    def _reply_session(self, route: Route) -> None:
        """セッションの状態を返却する。None なら 500。"""
        self.session_count += 1
        _fulfill(route, self.session)

    def _reply_usage(self, route: Route) -> None:
        """利用枠を返却する。None なら 500。"""
        self.usage_count += 1
        if self.holds_usage:
            self.held.append(route)
            return
        _fulfill(route, self.usage)


def _fulfill(route: Route, body: dict[str, object] | None) -> None:
    """JSON の応答を返却する。None なら 500。"""
    if body is None:
        route.fulfill(status=500, content_type="application/problem+json", body='{"title": "x", "status": 500}')
        return
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body))


@pytest.fixture
def api(page: Page) -> _Api:
    """応答を差し替えた API。"""
    fake = _Api()
    fake.install(page)
    return fake


def _icon(page: Page) -> Locator:
    """セッションの状態のアイコン。"""
    return page.locator("header button[data-activity]")


def _dialog(page: Page) -> Locator:
    """セッションの情報の面。"""
    return page.get_by_role("dialog", name=DIALOG_NAME)


def _value(page: Page, label: str) -> Locator:
    """見出しが label の値。"""
    return _dialog(page).locator("dt", has_text=label).locator("xpath=following-sibling::dd[1]")


def _open_info(page: Page) -> Locator:
    """アイコンを押して、情報を開く。"""
    _icon(page).click()
    dialog = _dialog(page)
    expect(dialog).to_be_visible()
    return dialog


@pytest.mark.parametrize(
    ("activity", "name"),
    [
        pytest.param("working", "作業中", id="working"),
        pytest.param("background", "バックグラウンド待ち", id="background"),
        pytest.param("idle", "待機", id="idle"),
        pytest.param("stopped", "停止", id="stopped"),
    ],
)
def test_icon_label(page: Page, spa_preview: str, api: _Api, activity: str, name: str) -> None:
    """アイコンが、応答の状態の名前を持つ（正常系）。"""
    # 準備
    api.session = {**WORKING, "activity": activity}
    # 実行
    open_spa(page, spa_preview)
    # 検証
    expect(_icon(page)).to_have_attribute("aria-label", f"セッションの状態: {name}")
    expect(_icon(page)).to_have_attribute("data-tooltip", f"セッションの状態: {name}")


@pytest.mark.parametrize("tab", ["overview", "decisions", "tasks", "docs"])
def test_icon_visible(page: Page, spa_preview: str, api: _Api, tab: str) -> None:
    """どのタブでも、アイコンを出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, f"?tab={tab}")
    # 検証
    expect(_icon(page)).to_be_visible()
    assert api.usage_count == 0


def test_icon_visible_when_waiting(page: Page, spa_preview: str) -> None:
    """最初の応答を待つ間はアイコンを出さず、出た後も右側のボタンの位置が変わらない（正常系）。"""
    # 準備
    held: list[Route] = []
    page.route("**/api/session", lambda route: held.append(route))
    theme = "document.querySelector('header button[data-theme]').getBoundingClientRect().x"
    # 実行
    open_spa(page, spa_preview)
    waiting = (_icon(page).count(), cast("object", page.evaluate(theme)))
    for route in held:
        _fulfill(route, WORKING)
    expect(_icon(page)).to_be_visible()
    # 検証
    assert waiting == (0, cast("object", page.evaluate(theme)))


def test_icon_visible_when_exported(
    page: Page, make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, tmp_path: Path
) -> None:
    """配る書き出しでは、アイコンを出さない（正常系）。"""
    # 準備
    out = tmp_path / "配る.html"
    exported = call_tool("export", workspace=str(make_workspace(make_item("D-1"))), out=str(out))
    assert exported.is_error is False, exported.text
    # 実行
    page.goto(out.as_uri())
    page.wait_for_selector("#tile-open")
    # 検証
    expect(_icon(page)).to_have_count(0)


def test_icon_action(page: Page, spa_preview: str, api: _Api) -> None:
    """押すと状態と利用枠を取得し直して情報を開き、もう一度押すと閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview)
    expect(_icon(page)).to_be_visible()
    page.wait_for_load_state("load")
    before = api.session_count
    # 実行
    _open_info(page)
    expect(_value(page, "週間の利用枠")).to_have_text("27%")
    opened = (api.session_count > before, api.usage_count, _icon(page).get_attribute("aria-expanded"))
    _icon(page).click()
    # 検証
    assert opened == (True, 1, "true")
    expect(_dialog(page)).to_have_count(0)
    expect(_icon(page)).to_have_attribute("aria-expanded", "false")


def test_dialog_focus(page: Page, spa_preview: str, api: _Api) -> None:
    """開くと情報へフォーカスを移し、Esc で閉じるとアイコンへ戻す（正常系）。"""
    # 準備
    open_spa(page, spa_preview)
    # 実行
    dialog = _open_info(page)
    # 検証
    expect(dialog).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(_icon(page)).to_be_focused()
    assert api.session is not None


def test_dialog_close_when_outside(page: Page, spa_preview: str, api: _Api) -> None:
    """情報の外側を押すと閉じる（正常系）。"""
    # 準備
    open_spa(page, spa_preview)
    _open_info(page)
    # 実行
    page.mouse.click(900, 700)
    # 検証
    expect(_dialog(page)).to_have_count(0)
    assert api.usage_count == 1


@pytest.mark.parametrize("viewport", [pytest.param(WIDE, id="wide"), pytest.param(PHONE, id="phone")])
def test_dialog_position(page: Page, spa_preview: str, api: _Api, viewport: ViewportSize) -> None:
    """アイコンの下に、画面の幅に収めて重ねる（正常系）。"""
    # 準備
    page.set_viewport_size(viewport)
    open_spa(page, spa_preview)
    # 実行
    dialog = _open_info(page)
    # 検証
    icon, box = _icon(page).bounding_box(), dialog.bounding_box()
    assert icon is not None
    assert box is not None
    assert box["y"] >= icon["y"] + icon["height"]
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= viewport["width"]
    assert box["y"] + box["height"] <= viewport["height"]
    assert api.usage_count >= 1


def test_values_source(page: Page, spa_preview: str, api: _Api) -> None:
    """応答の値を、決めた書式で出す（正常系）。"""
    # 準備
    started_at = datetime.now(UTC) - WORK_ELAPSED
    api.session = {**WORKING, "current_work": {"started_at": started_at.isoformat()}}
    open_spa(page, spa_preview)
    # 実行
    dialog = _open_info(page)
    # 検証
    shown = (started_at + timedelta(hours=9)).strftime("%m/%d %H:%M")
    expect(_value(page, "今の作業")).to_have_text(re.compile(rf"^{shown} 開始・1 時間 [56] 分$"))
    expect(_value(page, "モデル")).to_have_text("claude-opus-5-6")
    expect(_value(page, "エフォート")).to_have_text("high")
    expect(_value(page, "アカウント")).to_have_text("account-a")
    expect(_value(page, "tmux")).to_contain_text("ws-1")
    expect(_value(page, "コンテキスト")).to_have_text("上限の 42%")
    expect(dialog.get_by_text("使用量 424,999・上限 1,000,000")).to_be_visible()
    expect(_value(page, "5 時間の利用枠")).to_have_text("25%")
    expect(dialog.get_by_text("01/01 05:00 にリセット")).to_be_visible()
    expect(_value(page, "週間の利用枠")).to_have_text("27%")
    expect(dialog.get_by_text("01/04 09:00 にリセット")).to_be_visible()


def test_account_source_when_no_balancer(page: Page, spa_preview: str, api: _Api) -> None:
    """アカウントの名前が無ければ、設定のフォルダの名前を出す（正常系）。"""
    # 準備
    api.session = {**WORKING, "balancer_account": None}
    open_spa(page, spa_preview)
    # 実行
    _open_info(page)
    # 検証
    expect(_value(page, "アカウント")).to_have_text(".claude-sub1")


def test_usage_source_when_loading(page: Page, spa_preview: str, api: _Api) -> None:
    """利用枠の応答を待つ間もほかの値を出し、届いた値を読み上げる範囲に入れる（正常系）。"""
    # 準備
    api.holds_usage = True
    open_spa(page, spa_preview)
    # 実行
    _open_info(page)
    # 検証
    status = _value(page, "5 時間の利用枠").get_by_role("status")
    expect(status).to_have_text("取得中")
    expect(_value(page, "モデル")).to_have_text("claude-opus-5-6")
    api.release()
    expect(status).to_have_text("25%")


def test_usage_source_when_failed(page: Page, spa_preview: str, api: _Api) -> None:
    """利用枠を取得できなくても、アイコンとほかの値を出す（異常系）。"""
    # 準備
    api.usage = None
    open_spa(page, spa_preview)
    # 実行
    _open_info(page)
    # 検証
    expect(_value(page, "5 時間の利用枠")).to_have_text(UNAVAILABLE)
    expect(_value(page, "週間の利用枠")).to_have_text(UNAVAILABLE)
    expect(_value(page, "モデル")).to_have_text("claude-opus-5-6")
    expect(_icon(page)).to_have_attribute("data-activity", "working")


def test_usage_source_when_reopened(page: Page, spa_preview: str, api: _Api) -> None:
    """開き直すと、前回の利用枠を出したまま取得し直す（正常系）。"""
    # 準備
    open_spa(page, spa_preview)
    _open_info(page)
    expect(_value(page, "週間の利用枠")).to_have_text("27%")
    page.keyboard.press("Escape")
    api.holds_usage = True
    api.usage = {**USAGE, "seven_day": {"used_percentage": 30.0, "resets_at": None}}
    # 実行
    _open_info(page)
    # 検証
    expect(_value(page, "週間の利用枠")).to_have_text("27%")
    api.release()
    expect(_value(page, "週間の利用枠")).to_have_text("30%")


def _fail_session(page: Page, api: _Api) -> None:
    """状態の取得を失敗させる。"""
    del page
    api.session = None


def _cut_events(page: Page, _api: _Api) -> None:
    """書き換えの通知の接続を切る。"""
    page.route("**/api/events", lambda route: route.abort())


@pytest.mark.parametrize(
    "arrange", [pytest.param(_fail_session, id="failed"), pytest.param(_cut_events, id="disconnected")]
)
def test_values_when_unknown(
    page: Page, spa_preview: str, api: _Api, arrange: Callable[[Page, _Api], None]
) -> None:
    """状態を取得できないか、通知の接続が切れている間は、全ての値を「取得できません」にする（異常系）。"""
    # 準備
    arrange(page, api)
    # 実行
    open_spa(page, spa_preview)
    expect(_icon(page)).to_have_attribute("data-activity", "unknown")
    dialog = _open_info(page)
    # 検証
    expect(_icon(page)).to_have_attribute("aria-label", "セッションの状態: 状態を取得できません")
    expect(dialog.get_by_text(UNAVAILABLE, exact=True)).to_have_count(VALUE_COUNT)


def test_copy_action(page: Page, spa_preview: str, api: _Api) -> None:
    """tmux のコマンドをコピーし、情報は開いたままにする（正常系）。"""
    # 準備
    page.context.grant_permissions(CLIPBOARD_PERMISSIONS)
    open_spa(page, spa_preview)
    dialog = _open_info(page)
    # 実行
    dialog.get_by_role("button", name=COPY_NAME).click()
    # 検証
    expect(dialog.get_by_role("button", name=COPY_NAME)).to_have_attribute("data-tooltip", "コピーしました")
    assert cast("object", page.evaluate("navigator.clipboard.readText()")) == ATTACH_COMMAND
    expect(dialog).to_be_visible()
    assert api.session_count >= 1


def test_copy_action_when_denied(page: Page, spa_preview: str, api: _Api) -> None:
    """コピーできなければ、情報の中に選択した状態のコマンドを出し、Esc でその表示のみを閉じる（異常系）。"""
    # 準備
    page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));")
    open_spa(page, spa_preview)
    dialog = _open_info(page)
    # 実行
    dialog.get_by_role("button", name=COPY_NAME).click()
    command = dialog.get_by_role("textbox", name=COPY_NAME)
    # 検証
    expect(command).to_have_value(ATTACH_COMMAND)
    expect(command).to_be_focused()
    page.keyboard.press("Escape")
    expect(command).to_have_count(0)
    expect(dialog).to_be_visible()
    assert api.session_count >= 1


def test_copy_visible(page: Page, spa_preview: str, api: _Api) -> None:
    """動作中のセッションが無ければ、コピーのボタンを出さない（正常系）。"""
    # 準備
    api.session = {**WORKING, "activity": "stopped", "tmux": None}
    open_spa(page, spa_preview)
    # 実行
    _open_info(page)
    # 検証
    expect(_value(page, "tmux")).to_have_text("動作中のセッションはありません")
    expect(_dialog(page).get_by_role("button", name=COPY_NAME)).to_have_count(0)


def test_dialog_over_comments(page: Page, spa_preview: str, api: _Api) -> None:
    """コメントの一覧に重ねて開き、Esc で情報のみを閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE)
    open_spa(page, spa_preview, "?panel=comments")
    comments = page.get_by_role("button", name="コメントの一覧を閉じる")
    expect(comments).to_be_visible()
    # 実行
    dialog = _open_info(page)
    page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(comments).to_be_visible()
    assert api.usage_count == 1


def test_retained_when_reloaded(page: Page, spa_preview: str, api: _Api) -> None:
    """再読み込みすると、閉じた状態で始まる（正常系）。"""
    # 準備
    open_spa(page, spa_preview)
    _open_info(page)
    # 実行
    page.reload()
    # 検証
    expect(_icon(page)).to_have_attribute("aria-expanded", "false")
    expect(_dialog(page)).to_have_count(0)
    assert api.usage_count == 1
