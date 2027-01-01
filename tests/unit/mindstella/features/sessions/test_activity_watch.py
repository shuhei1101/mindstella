"""activity_watch.py（応答の状態の見回り）の単体テスト。"""

from __future__ import annotations

import logging
import threading
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from context_fixtures import FakeContext
from mindstella.features.sessions import activity_watch, sessions
from mindstella.features.sessions.activity_watch import ActivityWatcher
from mindstella.features.sessions.claude_input import response_records
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    CurrentWork,
    LastEnd,
    ResponseRecord,
)
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.features.sessions.sessions import ResponseCheck
from mindstella.integrations.claude_code.claude_screen import PaneScreen
from mindstella.shared import state
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

WORKSPACE = "ws-1"
SESSION = "S-1"

NOW = datetime(2026, 12, 31, 5, 30, tzinfo=UTC)

BORDER = "─" * 40
QUESTION_ROWS = (BORDER, "  Ask · 好きな色", "  ❯ 1. 赤", "  enter to select · esc to cancel")
RESPONDING_ROWS = ("✻ Mustering… (5s)", "", BORDER, "❯\xa0", BORDER)
IDLE_ROWS = ("会話", "", BORDER, "❯\xa0", BORDER)

TASK = BackgroundTask(id="t1", name="調査", started_at="2026-12-31T05:23:00+00:00")
INTERRUPTED = ResponseRecord(
    session=SESSION,
    last_end=LastEnd(type="interrupt", error=None),
    background_tasks=(TASK,),
    session_crons=(),
)


def _screen(rows: tuple[str, ...], *, visible: bool = True) -> PaneScreen:
    """4 行目にカーソルがある画面を作る。"""
    return PaneScreen(
        rows=rows, typed_rows=rows, cursor_visible=visible, cursor_row=3, in_mode=False
    )


QUESTION = _screen(QUESTION_ROWS, visible=False)
RESPONDING = _screen(RESPONDING_ROWS)
IDLE = _screen(IDLE_ROWS)


class _Clock:
    """テストが時刻を決める時計。"""

    def __init__(self) -> None:
        """100 秒から始める。"""
        self.now = 100.0

    def __call__(self) -> float:
        """今の時刻を返却する。"""
        return self.now


@pytest.fixture
def clock() -> _Clock:
    """見回りと判定が共用する時計。"""
    return _Clock()


@pytest.fixture
def ctx(tmp_path: Path, clock: _Clock) -> FakeContext:
    """ワークスペースを 1 つ持つ文脈。"""
    state.add_id(tmp_path, WORKSPACE)
    targets = InputTargets()
    targets.responses = ResponseTracker(start_timeout=30.0, stall_timeout=70.0, clock=clock)
    return FakeContext(state_root=tmp_path, input_targets=targets)


def _write_session(ctx: FakeContext, /, workspace: str = WORKSPACE, **changes: object) -> None:
    """動作中のセッションを書き込む。"""
    session = SessionState(
        session=SESSION, status="running", started_at="2026-12-31T05:00:00+00:00", pane="%3"
    )
    state.update_session(ctx.state_root, workspace, lambda _current: session.replace(**changes))


def _record(ctx: FakeContext) -> ResponseRecord | None:
    """今の応答の記録を読み込む。"""
    return response_records.read_response_record(ctx.state_root, WORKSPACE, _session(ctx))


def _session(ctx: FakeContext) -> SessionState:
    """今のセッションを読み込む。"""
    current = state.read_session(ctx.state_root, WORKSPACE)
    assert current is not None
    return current


def _show(
    monkeypatch: pytest.MonkeyPatch,
    screen: PaneScreen | None,
    *,
    during: Callable[[], None] | None = None,
) -> list[str]:
    """画面の参照を差し替え、参照したワークスペースを記録する。`during` は、参照している間に実行する。"""
    checked: list[str] = []

    def _check(_ctx: object, workspace_id: str, _current: SessionState) -> ResponseCheck:
        """決めた画面を返却する。"""
        checked.append(workspace_id)
        if during is not None:
            during()
        return ResponseCheck(phase="responding", screen=screen, alive=True)

    monkeypatch.setattr(sessions, "check_response", _check)
    return checked


def _watcher(ctx: FakeContext, clock: _Clock, *, requested: bool = False) -> ActivityWatcher:
    """許可の確認画面の判定を決めた見回りを作る。"""
    return ActivityWatcher(
        ctx,
        is_confirmation_requested=lambda _id, _current, _screen: requested,
        clock=clock,
        now=lambda: NOW,
    )


@pytest.mark.parametrize(
    ("screen", "requested", "before", "expected"),
    [
        pytest.param(QUESTION, False, False, True, id="question"),
        pytest.param(IDLE, True, False, True, id="confirmation"),
        pytest.param(RESPONDING, False, True, False, id="answered"),
        pytest.param(None, False, True, True, id="unreadable"),
    ],
)
def test_watch_once(
    ctx: FakeContext,
    clock: _Clock,
    monkeypatch: pytest.MonkeyPatch,
    screen: PaneScreen | None,
    *,
    requested: bool,
    before: bool,
    expected: bool,
) -> None:
    """応答の途中の画面から選択待ちを記録し、参照できなければ前回の判定を維持する（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    ctx.input_targets.responses.set_waiting_for_choice(SESSION, waiting=before)
    _show(monkeypatch, screen)
    # 実行
    _watcher(ctx, clock, requested=requested).watch_once()
    # 検証
    assert ctx.input_targets.responses.is_waiting_for_choice(SESSION) is expected
    assert _session(ctx).responding is True


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"responding": False}, id="idle"),
        pytest.param({"status": "restarting", "responding": True}, id="restarting"),
    ],
)
def test_watch_once_when_not_target(
    ctx: FakeContext, clock: _Clock, monkeypatch: pytest.MonkeyPatch, changes: dict[str, object]
) -> None:
    """対象でなければ、画面を参照せずに選択待ちの記録を取り除く（正常系）。"""
    # 準備
    _write_session(ctx, WORKSPACE, **changes)
    ctx.input_targets.responses.set_waiting_for_choice(SESSION, waiting=True)
    checked = _show(monkeypatch, QUESTION)
    # 実行
    _watcher(ctx, clock).watch_once()
    # 検証
    assert checked == []
    assert ctx.input_targets.responses.is_waiting_for_choice(SESSION) is False


def test_watch_once_when_event_received_during_check(
    ctx: FakeContext, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """画面を参照している間に出来事が届いたら、参照した画面で選択待ちにしない（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    _show(monkeypatch, QUESTION, during=lambda: ctx.input_targets.responses.event_received(SESSION))
    # 実行
    _watcher(ctx, clock).watch_once()
    # 検証
    assert ctx.input_targets.responses.is_waiting_for_choice(SESSION) is False


@pytest.mark.parametrize(
    "work",
    [
        pytest.param(None, id="no_work"),
        pytest.param(CurrentWork(started_at="2026-12-31T05:01:00+00:00"), id="kept"),
    ],
)
def test_watch_once_when_queued_response(
    ctx: FakeContext, clock: _Clock, monkeypatch: pytest.MonkeyPatch, work: CurrentWork | None
) -> None:
    """止めた後に応答中の表示があれば、応答の始まりを記録する（正常系）。"""
    # 準備
    _write_session(ctx)
    response_records.write_response_record(
        ctx.state_root, WORKSPACE, replace(INTERRUPTED, current_work=work)
    )
    _show(monkeypatch, RESPONDING)
    # 実行
    _watcher(ctx, clock).watch_once()
    # 検証
    assert _session(ctx).responding is True
    assert _record(ctx) == replace(
        INTERRUPTED, last_end=None, current_work=CurrentWork(started_at="2026-12-31T05:30:00+00:00")
    )


@pytest.mark.parametrize(
    ("elapsed", "screen"),
    [
        pytest.param(0.9, RESPONDING, id="just_stopped"),
        pytest.param(5.0, IDLE, id="not_responding"),
    ],
)
def test_watch_once_when_not_started(
    ctx: FakeContext,
    clock: _Clock,
    monkeypatch: pytest.MonkeyPatch,
    elapsed: float,
    screen: PaneScreen,
) -> None:
    """止めた直後に残る表示と、応答していない画面では、記録を変えない（正常系）。"""
    # 準備
    _write_session(ctx)
    response_records.write_response_record(ctx.state_root, WORKSPACE, INTERRUPTED)
    ctx.input_targets.responses.event_received(SESSION)
    clock.now += elapsed
    _show(monkeypatch, screen)
    # 実行
    _watcher(ctx, clock).watch_once()
    # 検証
    assert _session(ctx).responding is False
    assert _record(ctx) == INTERRUPTED


def test_watch_once_when_ended_during_check(
    ctx: FakeContext, clock: _Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """画面を参照している間に応答が終わったら、応答の途中に戻さない（正常系）。"""
    # 準備
    ended = replace(INTERRUPTED, last_end=LastEnd(type="stop", error=None), background_tasks=())
    _write_session(ctx)
    response_records.write_response_record(ctx.state_root, WORKSPACE, INTERRUPTED)

    def _end() -> None:
        """応答の終了を記録する。"""
        ctx.input_targets.responses.event_received(SESSION)
        response_records.write_response_record(ctx.state_root, WORKSPACE, ended)

    _show(monkeypatch, RESPONDING, during=_end)
    # 実行
    _watcher(ctx, clock).watch_once()
    # 検証
    assert _session(ctx).responding is False
    assert _record(ctx) == ended


def test_watch_once_when_one_workspace_failed(
    ctx: FakeContext,
    clock: _Clock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1 つの失敗を記録して、次のワークスペースを見回る（異常系）。"""
    # 準備
    state.add_id(ctx.state_root, "ws-2")
    _write_session(ctx, responding=True, session="S-broken")
    _write_session(ctx, "ws-2", responding=True)
    path = state.workspace_dir(ctx.state_root, WORKSPACE) / state.RESPONSE_FILE
    path.write_text('{"session": "S-broken"}', encoding="utf-8")
    _show(monkeypatch, QUESTION)
    # 実行
    with caplog.at_level(logging.ERROR, logger="mindstella.activity_watch"):
        _watcher(ctx, clock).watch_once()
    # 検証
    assert ctx.input_targets.responses.is_waiting_for_choice(SESSION) is True
    assert [getattr(record, "workspace_id", None) for record in caplog.records] == [WORKSPACE]


def test_start_activity_watch(ctx: FakeContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """始めた直後と間隔ごとに見回り、stop で終える（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ACTIVITY_WATCH_INTERVAL", "0.01")
    stop, twice = threading.Event(), threading.Event()
    counts: list[int] = []

    def _watch(_self: ActivityWatcher) -> None:
        """1 回目は例外を送出し、2 回目で合図する。"""
        counts.append(len(counts))
        if len(counts) == 1:
            msg = "ID の一覧を参照できません"
            raise OSError(msg)
        twice.set()

    monkeypatch.setattr(ActivityWatcher, "watch_once", _watch)
    # 実行
    thread = activity_watch.start_activity_watch(
        ctx, stop, is_confirmation_requested=lambda _id, _current, _screen: False
    )
    # 検証
    assert twice.wait(10)
    stop.set()
    thread.join(10)
    assert (thread.daemon, thread.is_alive()) == (True, False)
