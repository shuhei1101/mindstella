"""response_state.py（応答の途中の判定）の単体テスト。"""

from __future__ import annotations

from functools import partial
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.features.sessions.claude_input.response_state import InputKind, ResponsePhase

# MindStella のセッションの ID
SESSION = "S-0123456789ab"

# テストで使用する、応答の始まりを待つ上限と、動いていないと判定するまでの秒数
START_TIMEOUT = 30.0
STALL_TIMEOUT = 70.0


class _Clock:
    """テストが時刻を決める時計。"""

    def __init__(self) -> None:
        """0 秒から始める。"""
        self.now = 0.0

    def __call__(self) -> float:
        """今の時刻を返却する。"""
        return self.now


def _tracker(clock: _Clock) -> ResponseTracker:
    """上限と時計を決めた判定を作る。"""
    return ResponseTracker(start_timeout=START_TIMEOUT, stall_timeout=STALL_TIMEOUT, clock=clock)


def _each[T](call: Callable[[T], object], values: list[T]) -> None:
    """値ごとに順に呼ぶ（値が無ければ呼ばない）。"""
    for value in values:
        call(value)


@pytest.mark.parametrize(
    ("waits", "expected"),
    [pytest.param({}, 90.0, id="default"), pytest.param({"claude_input.stall": 2.0}, 2.0, id="configured")],
)
def test_response_tracker_timeouts(
    monkeypatch: pytest.MonkeyPatch, waits: dict[str, float], expected: float
) -> None:
    """省いた場合は、設定された待ちの上限にする（正常系）。"""
    # 準備
    set_waits(monkeypatch, waits)
    # 実行
    tracker = ResponseTracker()
    # 検証
    assert tracker.stall_timeout == expected


@pytest.mark.parametrize(
    ("cancelled", "expected"),
    [pytest.param([], "responding", id="kept"), pytest.param([SESSION], "idle", id="cancelled")],
)
def test_input_cancelled(cancelled: list[str], expected: ResponsePhase) -> None:
    """取り消すと応答していない状態に戻る（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    tracker.input_confirmed(SESSION, "notice")
    # 実行
    _each(tracker.input_cancelled, cancelled)
    # 検証
    assert tracker.observe(SESSION, recorded=lambda: False, showing=False) == expected


@pytest.mark.parametrize(
    ("confirmed", "expected"),
    [
        pytest.param(["notice"], ["notice", None], id="notice"),
        pytest.param(["other"], ["other", None], id="other"),
        pytest.param([], [None, None], id="no_record"),
        pytest.param(["other", "notice"], ["notice", None], id="replaced"),
    ],
)
def test_response_started(confirmed: list[InputKind], expected: list[InputKind | None]) -> None:
    """確定した入力の種類を返却する（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    _each(partial(tracker.input_confirmed, SESSION), confirmed)
    # 実行（続けて 2 回呼ぶ）
    started = [tracker.response_started(SESSION), tracker.response_started(SESSION)]
    # 検証
    assert started == expected


@pytest.mark.parametrize(
    ("recorded", "showing", "expected"),
    [
        pytest.param(True, True, "responding", id="recorded_showing"),
        pytest.param(True, None, "responding", id="recorded_unreadable"),
        pytest.param(False, True, "responding", id="showing"),
        pytest.param(False, False, "idle", id="idle"),
    ],
)
def test_observe(*, recorded: bool, showing: bool | None, expected: ResponsePhase) -> None:
    """記録と画面から判定する（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    # 実行
    phase = tracker.observe(SESSION, recorded=lambda: recorded, showing=showing)
    # 検証
    assert phase == expected


@pytest.mark.parametrize(
    ("elapsed", "started", "expected"),
    [
        pytest.param(29.0, [], "responding", id="before_limit"),
        pytest.param(31.0, [], "idle", id="after_limit"),
        pytest.param(1.0, [SESSION], "idle", id="started"),
    ],
)
def test_observe_when_awaiting(elapsed: float, started: list[str], expected: ResponsePhase) -> None:
    """応答の始まりを待つ間は応答の途中にする（正常系）。"""
    # 準備
    clock = _Clock()
    tracker = _tracker(clock)
    tracker.input_confirmed(SESSION, "notice")
    clock.now = elapsed
    _each(tracker.response_started, started)
    # 実行
    phase = tracker.observe(SESSION, recorded=lambda: False, showing=False)
    # 検証
    assert phase == expected


@pytest.mark.parametrize(
    ("between", "expected"),
    [
        pytest.param(False, "end_missed", id="kept_quiet"),
        pytest.param(True, "responding", id="shown_between"),
    ],
)
def test_observe_when_end_missed(*, between: bool, expected: ResponsePhase) -> None:
    """表示の無い画面が続いたら終わったとする（正常系）。"""
    # 準備
    clock = _Clock()
    tracker = _tracker(clock)
    first = tracker.observe(SESSION, recorded=lambda: True, showing=False)
    clock.now = 40.0
    tracker.observe(SESSION, recorded=lambda: True, showing=between)
    clock.now = 71.0
    # 実行
    phase = tracker.observe(SESSION, recorded=lambda: True, showing=False)
    # 検証
    assert first == "responding"
    assert phase == expected


def test_observe_when_started_during_read() -> None:
    """記録を参照する直前に応答が始まっても、応答の途中にする（正常系）。"""
    # 準備（記録を参照する間に、待ちが削除される）
    tracker = _tracker(_Clock())
    tracker.input_confirmed(SESSION, "notice")

    def _start_while_reading() -> bool:
        """応答の始まりを受けてから、書き換わる前の記録を返却する。"""
        tracker.response_started(SESSION)
        return False

    # 実行
    phase = tracker.observe(SESSION, recorded=_start_while_reading, showing=False)
    # 検証
    assert phase == "responding"


def test_observe_when_confirmed_during_read() -> None:
    """記録を参照する間に新しい入力を確定したら、その待ちを残す（正常系）。"""
    # 準備（前の入力の待ちは、上限を過ぎている）
    clock = _Clock()
    tracker = _tracker(clock)
    tracker.input_confirmed(SESSION, "notice")
    clock.now = START_TIMEOUT + 1.0

    def _confirm_while_reading() -> bool:
        """新しい入力を確定してから、応答していない記録を返却する。"""
        tracker.input_confirmed(SESSION, "other")
        return False

    # 実行
    tracker.observe(SESSION, recorded=_confirm_while_reading, showing=False)
    phase = tracker.observe(SESSION, recorded=lambda: False, showing=False)
    # 検証
    assert phase == "responding"


@pytest.mark.parametrize(
    ("session_id", "expected"),
    [pytest.param(SESSION, 20.0, id="received"), pytest.param("S-ffffffffffff", None, id="other")],
)
def test_last_event_at(session_id: str, expected: float | None) -> None:
    """セッションごとに最後の時刻を返却する（正常系）。"""
    # 準備
    clock = _Clock()
    tracker = _tracker(clock)
    clock.now = 10.0
    tracker.event_received(SESSION)
    clock.now = 20.0
    tracker.event_received(SESSION)
    # 実行
    result = tracker.last_event_at(session_id)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("elapsed", "expected"),
    [pytest.param(29.0, True, id="waiting"), pytest.param(30.0, False, id="timeout")],
)
def test_is_awaiting_start(elapsed: float, *, expected: bool) -> None:
    """入力を確定してから、待つ上限までの間のみ真にする（正常系）。"""
    # 準備
    clock = _Clock()
    tracker = _tracker(clock)
    tracker.input_confirmed(SESSION, "notice")
    clock.now = elapsed
    # 実行・検証
    assert tracker.is_awaiting_start(SESSION) is expected


def test_is_awaiting_start_when_started() -> None:
    """応答の始まりが届いた後と、入力していない場合は偽（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    before = tracker.is_awaiting_start(SESSION)
    tracker.input_confirmed(SESSION, "notice")
    # 実行
    tracker.response_started(SESSION)
    # 検証
    assert (before, tracker.is_awaiting_start(SESSION)) == (False, False)


def test_set_waiting_for_choice() -> None:
    """セッションごとに、選択待ちを記録・取り消しする（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    initial = tracker.is_waiting_for_choice(SESSION)
    # 実行
    tracker.set_waiting_for_choice(SESSION, waiting=True)
    waiting = tracker.is_waiting_for_choice(SESSION)
    other = tracker.is_waiting_for_choice("S-other")
    tracker.set_waiting_for_choice(SESSION, waiting=False)
    # 検証
    assert (initial, waiting, other, tracker.is_waiting_for_choice(SESSION)) == (
        False,
        True,
        False,
        False,
    )


def test_event_received_when_waiting_for_choice() -> None:
    """応答の始まりか終わりが届くと、選択待ちを取り消す（正常系）。"""
    # 準備
    tracker = _tracker(_Clock())
    tracker.set_waiting_for_choice(SESSION, waiting=True)
    # 実行
    tracker.event_received(SESSION)
    # 検証
    assert tracker.is_waiting_for_choice(SESSION) is False
