"""api_error_resume.py（API のエラーで途切れた応答の再開）の単体テスト。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, override

import pytest

from context_fixtures import FakeContext
from mindstella.features.sessions import api_error_policy
from mindstella.features.sessions.api_error_policy import ResumeLimits
from mindstella.features.sessions.api_error_resume import ApiErrorResumer
from mindstella.features.sessions.claude_input import (
    input_records,
    response_failure_records,
    response_records,
)
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.input_records import (
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.features.sessions.claude_input.response_failure_records import (
    FailureNotice,
    ResponseFailureRecord,
)
from mindstella.features.sessions.claude_input.response_records import LastEnd, ResponseRecord
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.integrations import notify
from mindstella.integrations.claude_code.claude_screen import PaneScreen
from mindstella.shared import state
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.sessions.claude_input.input_records import Send
    from mindstella.features.sessions.claude_input.response_state import InputOutcome

# ワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"

# 動いていないと判定するまでの秒数と、最初の待ち時間・回数の上限
STALL_TIMEOUT = 70.0
LIMITS = ResumeLimits(initial_wait_sec=100.0, max_attempts=2)

# 再開の文
MESSAGE = "[mindstella] 途切れた作業を続けてください。"

# 取り込んでいない送信
SEND = CommentSend(id="TH-1-1")
NEW_SEND = CommentSend(id="TH-2-1")

# 応答の終わり方
FAILURE = LastEnd(type="stop_failure", error="server_error")
BILLING = LastEnd(type="stop_failure", error="billing_error")

# 入力欄の枠線
BORDER = "─" * 40


def _box(typed: str = "", *, visible: bool = True) -> PaneScreen:
    """入力欄に typed がある画面を作る。visible が偽なら、入力欄の無い画面になる。"""
    rows = ("会話", BORDER, f"❯\xa0{typed}", BORDER)
    return PaneScreen(rows=rows, typed_rows=rows, cursor_visible=visible, cursor_row=2, in_mode=False)


EMPTY = _box()
DRAFT = _box("あとで書く")
DIALOG = _box(visible=False)
REMAINS = _box(MESSAGE)
FIRST_MESSAGE = _box("[mindstella] MindStella のセッションを起動しました")


@dataclass
class _Resume:
    """時刻と入力の結果を決め、入力と通知を記録する、再開の準備。"""

    root: Path
    folder: Path
    now: float = 0.0
    draw: float = 0.0
    outcomes: list[InputOutcome] = field(default_factory=list)
    sends: tuple[Send, ...] = ()
    # 入力した時刻と、残った文の確定のみをするか
    entered: list[float] = field(default_factory=list)
    confirms_only: list[bool] = field(default_factory=list)
    # 入力の直前に起きること
    before_enter: Callable[[], None] = lambda: None
    # 通知した理由・エラーの種類・対象
    notices: list[tuple[str, str | None, str]] = field(default_factory=list)
    resumer: ApiErrorResumer = field(init=False)

    def __post_init__(self) -> None:
        """失敗で終わった MindStella のセッションと、再開の処理を作る。"""
        self.write_session()
        self.write_end(FAILURE)
        self.ctx = FakeContext(state_root=self.root, input_targets=_Targets(self))
        self.restart()

    def restart(self) -> None:
        """常駐サーバーが起動し直したことにする（時刻の記録を持たない）。"""
        self.resumer = ApiErrorResumer(
            self.ctx, limits=LIMITS, clock=lambda: self.now, draw=lambda: self.draw
        )

    def write_session(self, **changes: object) -> None:
        """MindStella のセッションを書き込む。"""
        written = SessionState(
            session=SESSION,
            status="running",
            started_at="2026-12-27T00:00:00+00:00",
            claude_session_id="c1",
        ).replace(**changes)
        state.update_session(self.root, WORKSPACE, lambda _current: written)

    def session(self) -> SessionState:
        """今の MindStella のセッションを返却する。"""
        current = state.read_session(self.root, WORKSPACE)
        assert current is not None
        return current

    def write_end(self, end: LastEnd | None) -> None:
        """最後の応答の終わり方を書き込む。"""
        response_records.write_response_record(
            self.root,
            WORKSPACE,
            ResponseRecord(session=SESSION, last_end=end, background_tasks=(), session_crons=()),
        )

    def write_record(self, count: int, *, claude_session_id: str = "c1", notices: tuple[FailureNotice, ...] = ()) -> None:
        """再開の状況を書き込む。"""
        response_failure_records.write_response_failure_record(
            self.root,
            WORKSPACE,
            ResponseFailureRecord(
                session=SESSION,
                claude_session_id=claude_session_id,
                resume_count=count,
                notices=frozenset(notices),
            ),
        )

    def record(self) -> ResponseFailureRecord:
        """今の再開の状況を返却する。"""
        record = response_failure_records.read_response_failure_record(
            self.root, WORKSPACE, self.session()
        )
        assert record is not None
        return record

    def write_input(self, sends: tuple[Send, ...], *, delivered: bool, notified: frozenset[str] = frozenset()) -> None:
        """入力の状況を書き込む。"""
        written = InputRecord(
            session=SESSION,
            last_input=LastInput(
                claude_session_id="c1", sends=sends, newlines=0, delivered=delivered, prompt_id="p1"
            ),
            interrupted_prompt_id=None,
            notified=frozenset(),
        )
        input_records.update_input_record(
            self.root, WORKSPACE, self.session(), lambda _record: replace(written, notified=notified)
        )

    def at(self, *steps: tuple[float, PaneScreen | None], has_sends: bool = False) -> list[bool]:
        """時刻と画面を決めて、順に 1 回ずつ呼ぶ。"""
        results: list[bool] = []
        for now, screen in steps:
            self.now = now
            results.append(
                self.resumer.handle(WORKSPACE, self.folder, self.session(), screen, has_sends=has_sends)
            )
        return results


class _Targets(InputTargets):
    """入力せずに、決めた結果を返却する宛先の台帳。"""

    def __init__(self, resume: _Resume) -> None:
        """時刻と結果を持つ準備を受け取る。"""
        super().__init__()
        self._resume = resume
        self.responses = ResponseTracker(stall_timeout=STALL_TIMEOUT, clock=lambda: resume.now)

    @override
    def enter_resume_message(
        self,
        root: Path,
        text: str,
        *,
        can_enter: Callable[[], bool],
        is_delivered: Callable[[], bool],
        confirms_only: bool = False,
    ) -> InputOutcome:
        """入力してよければ時刻を記録し、決めた結果（無ければ delivered）を返却する。"""
        resume = self._resume
        assert (root, text) == (resume.folder, MESSAGE)
        resume.before_enter()
        if not can_enter():
            return "skipped"
        resume.entered.append(resume.now)
        resume.confirms_only.append(confirms_only)
        assert is_delivered() is False
        outcome = resume.outcomes.pop(0) if resume.outcomes else "delivered"
        # 届いた場合は、再開の文による応答の始まりを記録する
        if outcome == "delivered":
            response_failure_records.update_response_failure_record(
                resume.root,
                WORKSPACE,
                resume.session(),
                lambda record: None if record is None else replace(record, resume_count=record.resume_count + 1),
            )
            assert is_delivered() is True
        return outcome


def _start_response(resume: _Resume) -> None:
    """別の応答を始める。"""
    resume.write_end(None)


def _count_resumed(resume: _Resume) -> None:
    """別の入力で再開し、回数を加える。"""
    resume.write_record(1)


def _add_send(resume: _Resume) -> None:
    """届いていない送信を加える。"""
    resume.sends = (NEW_SEND,)


def _change_conversation(resume: _Resume) -> None:
    """会話を切り替える。"""
    resume.write_session(claude_session_id="c2")


@pytest.fixture
def resume(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Resume:
    """取り込んでいない送信が無く、応答が `server_error` で終わった MindStella のセッション。"""
    prepared = _Resume(root=tmp_path / "state", folder=tmp_path / "家計簿")

    def _notify_blocked(
        workspace_id: str, reason: str, _describe: object, *, error: str | None = None, subject: str = "sends"
    ) -> None:
        """通知した理由・エラーの種類・対象を記録する。"""
        assert workspace_id == WORKSPACE
        prepared.notices.append((reason, error, subject))

    def _pending_sends(_folder: Path) -> tuple[Send, ...]:
        """決めた送信を返却する。"""
        return prepared.sends

    monkeypatch.setattr(notify, "notify_blocked", _notify_blocked)
    monkeypatch.setattr(input_records, "pending_sends", _pending_sends)
    monkeypatch.setattr(api_error_policy, "resume_message", lambda: MESSAGE)
    return prepared


@pytest.mark.parametrize(
    "end",
    [
        pytest.param(None, id="responding"),
        pytest.param(LastEnd(type="stop", error=None), id="stop"),
        pytest.param(LastEnd(type="interrupt", error=None), id="interrupt"),
    ],
)
def test_handle_when_not_failed(resume: _Resume, end: LastEnd | None) -> None:
    """失敗で終わっていなければ、何もせず偽を返却する（正常系）。"""
    # 準備
    resume.write_end(end)
    # 実行
    results = resume.at((0.0, EMPTY), (500.0, EMPTY))
    # 検証
    assert results == [False, False]
    assert (resume.entered, resume.notices) == ([], [])
    assert state.read_response_failure(resume.root, WORKSPACE) is None


@pytest.mark.parametrize(
    ("count", "draw", "second", "expected"),
    [
        pytest.param(0, 0.0, 99.0, [], id="first_before"),
        pytest.param(0, 0.0, 100.0, [100.0], id="first"),
        pytest.param(1, 0.0, 199.0, [], id="second_before"),
        pytest.param(1, 0.0, 200.0, [200.0], id="second"),
        pytest.param(0, 0.5, 109.0, [], id="jitter_before"),
        pytest.param(0, 0.5, 111.0, [111.0], id="jitter"),
    ],
)
def test_handle_when_waited(
    resume: _Resume, count: int, draw: float, second: float, expected: list[float]
) -> None:
    """回数とジッターで決めた待ち時間の後に、1 回入力する（正常系）。"""
    # 準備
    resume.write_record(count)
    resume.draw = draw
    # 実行
    results = resume.at((0.0, EMPTY), (second, EMPTY))
    # 検証
    assert results == [True, True]
    assert resume.entered == expected
    assert resume.notices == []


def test_handle_when_event_received(resume: _Resume) -> None:
    """見回りの間に受信した失敗から測定する（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.at((0.0, EMPTY))
    resume.now = 50.0
    resume.ctx.input_targets.responses.event_received(SESSION)
    # 実行
    resume.at((149.0, EMPTY), (150.0, EMPTY))
    # 検証
    assert resume.entered == [150.0]


def test_handle_when_record_missing(resume: _Resume) -> None:
    """記録が無ければ、回数が 0 の記録を作って再開する（正常系）。"""
    # 実行
    resume.at((0.0, EMPTY))
    created = resume.record()
    resume.at((100.0, EMPTY))
    # 検証
    assert (created.claude_session_id, created.resume_count) == ("c1", 0)
    assert resume.entered == [100.0]


def test_handle_when_conversation_changed(resume: _Resume) -> None:
    """会話を切り替えた後は、再開も通知もしない（正常系）。"""
    # 準備
    resume.write_record(2, claude_session_id="c0")
    # 実行
    results = resume.at((0.0, EMPTY), (500.0, EMPTY))
    # 検証
    assert results == [True, True]
    assert (resume.entered, resume.notices) == ([], [])


@pytest.mark.parametrize(
    ("has_sends", "subject"),
    [pytest.param(False, "work", id="no_sends"), pytest.param(True, "sends", id="sends")],
)
def test_handle_when_exhausted(resume: _Resume, *, has_sends: bool, subject: str) -> None:
    """上限に達したら入力せず、再起動を挟んでも 1 回だけ通知する（正常系）。"""
    # 準備
    resume.write_record(2)
    # 実行
    resume.at((0.0, EMPTY), (500.0, EMPTY), has_sends=has_sends)
    resume.restart()
    resume.at((600.0, EMPTY), has_sends=has_sends)
    # 検証
    assert resume.entered == []
    assert resume.notices == [("response_failed", "server_error", subject)]
    assert resume.record().notices == {FailureNotice(reason="response_failed", error="server_error")}


def test_handle_when_other_error(resume: _Resume) -> None:
    """再開の対象でない種類は、動いていない時間の後に 1 回だけ通知する（正常系）。"""
    # 準備
    resume.write_end(BILLING)
    # 実行
    resume.at((0.0, EMPTY), (69.0, EMPTY))
    before = list(resume.notices)
    resume.at((70.0, EMPTY), (500.0, EMPTY))
    # 検証
    assert before == []
    assert resume.entered == []
    assert resume.notices == [("response_failed", "billing_error", "work")]


@pytest.mark.parametrize(
    ("screen", "reason"),
    [
        pytest.param(DRAFT, "draft", id="draft"),
        pytest.param(FIRST_MESSAGE, "draft", id="first_message"),
        pytest.param(DIALOG, "dialog", id="dialog"),
        pytest.param(None, "input_failed", id="unreadable"),
    ],
)
def test_handle_when_blocked(resume: _Resume, screen: PaneScreen | None, reason: str) -> None:
    """入力できない状態が続けば 1 回だけ通知し、解消した後に再開する（正常系）。"""
    # 準備
    resume.write_record(0)
    # 実行
    resume.at((0.0, screen), (100.0, screen), (169.0, screen))
    before = list(resume.notices)
    resume.at((170.0, screen), (300.0, screen), (330.0, EMPTY))
    # 検証
    assert before == []
    assert resume.notices == [(reason, None, "work")]
    assert resume.entered == [330.0]
    assert resume.record().notices == frozenset()


def test_handle_when_failed_again_while_blocked(resume: _Resume) -> None:
    """新しい失敗の後は、入力できない状態の時間も測定し直す（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.at((0.0, DRAFT), (100.0, DRAFT))
    resume.now = 150.0
    resume.ctx.input_targets.responses.event_received(SESSION)
    # 実行
    resume.at((250.0, DRAFT), (319.0, DRAFT))
    before = list(resume.notices)
    resume.at((320.0, DRAFT))
    # 検証
    assert before == []
    assert resume.notices == [("draft", None, "work")]


def test_handle_when_notified_with_sends(resume: _Resume) -> None:
    """送信の通知と同じ理由は、重ねて通知しない（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.write_input((SEND,), delivered=True, notified=frozenset({"draft"}))
    # 実行
    resume.at((0.0, DRAFT), (100.0, DRAFT), (300.0, DRAFT), has_sends=True)
    # 検証
    assert resume.notices == []


def test_handle_when_message_remains(resume: _Resume) -> None:
    """残っている再開の文も、入力の処理に任せる（正常系）。"""
    # 準備
    resume.write_record(0)
    # 実行
    resume.at((0.0, REMAINS), (100.0, REMAINS))
    # 検証
    assert (resume.entered, resume.confirms_only) == ([100.0], [False])
    assert resume.notices == []


def test_handle_when_input_failed(resume: _Resume) -> None:
    """入力の失敗は待たずにやり直し、続けば 1 回だけ通知する（異常系）。"""
    # 準備
    resume.write_record(0)
    resume.outcomes = ["failed", "failed", "failed", "failed"]
    # 実行
    resume.at(
        (0.0, EMPTY), (100.0, EMPTY), (130.0, EMPTY), (160.0, EMPTY), (190.0, EMPTY), (220.0, EMPTY)
    )
    # 検証
    assert resume.entered == [100.0, 130.0, 160.0, 190.0, 220.0]
    assert resume.notices == [("input_failed", None, "work")]
    assert resume.record().resume_count == 1
    assert resume.record().notices == frozenset()


def test_handle_when_unconfirmed(resume: _Resume) -> None:
    """届いたことを確認できなければ、待ち時間を測定し直す（異常系）。"""
    # 準備
    resume.write_record(0)
    resume.outcomes = ["unconfirmed"]
    # 実行
    resume.at((0.0, EMPTY), (100.0, EMPTY), (199.0, EMPTY), (200.0, EMPTY))
    # 検証
    assert resume.entered == [100.0, 200.0]
    assert resume.notices == []


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_start_response, id="response_started"),
        pytest.param(_count_resumed, id="resumed"),
        pytest.param(_add_send, id="new_send"),
        pytest.param(_change_conversation, id="conversation"),
    ],
)
def test_handle_when_changed_before_enter(resume: _Resume, change: Callable[[_Resume], None]) -> None:
    """鍵を待つ間に状況が変わっていれば入力しない（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.before_enter = lambda: change(resume)
    # 実行
    resume.at((0.0, EMPTY), (100.0, EMPTY))
    # 検証
    assert resume.entered == []


def test_handle_when_delivered_send(resume: _Resume) -> None:
    """届いた送信が残っていても入力する（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.sends = (SEND,)
    resume.write_input((SEND,), delivered=True)
    # 実行
    resume.at((0.0, EMPTY), (100.0, EMPTY), has_sends=True)
    # 検証
    assert resume.entered == [100.0]


@pytest.mark.parametrize(
    ("screen", "expected", "confirms_only"),
    [
        pytest.param(REMAINS, True, [True], id="remains"),
        pytest.param(DRAFT, False, [], id="draft"),
        pytest.param(EMPTY, False, [], id="empty"),
        pytest.param(DIALOG, False, [], id="dialog"),
    ],
)
def test_confirm_remaining(
    resume: _Resume, screen: PaneScreen, confirms_only: list[bool], *, expected: bool
) -> None:
    """再開の文のみが残っている場合のみ、確定のみをする（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.sends = (NEW_SEND,)
    # 実行
    result = resume.resumer.confirm_remaining(WORKSPACE, resume.folder, resume.session(), screen)
    # 検証
    assert result is expected
    assert resume.confirms_only == confirms_only


@pytest.mark.parametrize(
    ("notices", "expected"),
    [
        pytest.param((FailureNotice(reason="draft"),), True, id="same"),
        pytest.param((FailureNotice(reason="dialog"),), False, id="other"),
        pytest.param((), False, id="none"),
    ],
)
def test_is_notified(resume: _Resume, notices: tuple[FailureNotice, ...], *, expected: bool) -> None:
    """同じ理由を通知した記録があるかを返却する（正常系）。"""
    # 準備
    resume.write_record(0, notices=notices)
    # 実行
    result = resume.resumer.is_notified(WORKSPACE, resume.session(), "draft")
    # 検証
    assert result is expected


def test_forget(resume: _Resume) -> None:
    """時刻の記録を削除し、測定し直す（正常系）。"""
    # 準備
    resume.write_record(0)
    resume.at((0.0, EMPTY))
    # 実行
    resume.resumer.forget(SESSION)
    # 検証
    resume.at((100.0, EMPTY), (199.0, EMPTY), (200.0, EMPTY))
    assert resume.entered == [200.0]
