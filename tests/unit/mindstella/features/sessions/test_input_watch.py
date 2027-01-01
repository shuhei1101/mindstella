"""input_watch.py（動いていないセッションの見回り）の単体テスト。"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, override

import pytest
import yaml

from context_fixtures import FakeContext
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.sessions import api_error_policy, input_watch, sessions
from mindstella.features.sessions.claude_input import (
    first_message_records,
    input_records,
    response_records,
)
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.first_message_records import FirstMessageRecord
from mindstella.features.sessions.claude_input.input_records import (
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    LastEnd,
    ResponseRecord,
    SessionCron,
)
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.features.sessions.input_watch import InputWatcher
from mindstella.features.sessions.sessions import ResponseCheck
from mindstella.integrations import notify
from mindstella.integrations.claude_code.claude_screen import PaneScreen
from mindstella.shared import state
from mindstella.shared.errors import SchemaMismatchError
from mindstella.shared.state import SessionState
from wait_helpers import set_defaults

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.sessions.claude_input.first_message_records import FirstMessageStatus
    from mindstella.features.sessions.claude_input.input_records import Send
    from mindstella.features.sessions.claude_input.response_state import InputOutcome

# 見回るワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
OTHER_WORKSPACE = "mindstella-旅行-4b1c2d"
SESSION = "S-0123456789ab"

# 動いていないと判定するまでの秒数
STALL_TIMEOUT = 70.0

# 取り込んでいない送信
SEND = CommentSend(id="TH-1-1")
NEW_SEND = CommentSend(id="TH-2-1")

# 待っている作業
TASK = BackgroundTask(id="t1", name="調査", started_at="2026-12-29T11:14:00+00:00")
CRON = SessionCron(id="k1", prompt="確認", schedule="*/15 * * * *", recurring=True, next_at=None)

# 入力欄の枠線
BORDER = "─" * 40


def _box(typed: str = "", *, visible: bool = True) -> PaneScreen:
    """入力欄に typed がある画面を作る。visible が偽なら、入力欄の無い画面になる。"""
    rows = ("会話", BORDER, f"❯\xa0{typed}", BORDER)
    return PaneScreen(rows=rows, typed_rows=rows, cursor_visible=visible, cursor_row=2, in_mode=False)


# 見回りが受け取る、応答の段階と画面
EMPTY = ResponseCheck(phase="idle", screen=_box(), alive=True)
DRAFT = ResponseCheck(phase="idle", screen=_box("あとで書く"), alive=True)
DIALOG = ResponseCheck(phase="idle", screen=_box(visible=False), alive=True)
UNREADABLE = ResponseCheck(phase="idle", screen=None, alive=True)
FIRST_MESSAGE = ResponseCheck(
    phase="idle", screen=_box("[mindstella] MindStella のセッションを起動しました"), alive=True
)
FIRST_MESSAGE_WITH_TEXT = ResponseCheck(
    phase="idle", screen=_box("[mindstella] MindStella のセッションを起動しました 確認中"), alive=True
)
RESPONDING_FIRST_MESSAGE = replace(FIRST_MESSAGE, phase="responding")
RESPONDING = ResponseCheck(phase="responding", screen=_box(), alive=True)
RESPONDING_DIALOG = ResponseCheck(phase="responding", screen=_box(visible=False), alive=True)
RESPONDING_UNREADABLE = ResponseCheck(phase="responding", screen=None, alive=True)
ENDED = ResponseCheck(phase="idle", screen=None, alive=False)


@dataclass
class _Watch:
    """見回りの時刻・画面・送信・入力の結果を決め、入力と通知を記録する。"""

    root: Path
    folder: Path
    now: float = 0.0
    check: ResponseCheck = EMPTY
    sends: tuple[Send, ...] = (SEND,)
    outcomes: list[InputOutcome] = field(default_factory=list)
    # 入力した時刻と、通知したワークスペースと理由
    retried: list[float] = field(default_factory=list)
    retried_roots: list[Path] = field(default_factory=list)
    # 起動メッセージを確定した時刻
    confirmed: list[float] = field(default_factory=list)
    notices: list[tuple[str, str]] = field(default_factory=list)
    # 通知の対象
    subjects: list[str] = field(default_factory=list)
    # 許可の確認画面が開いているかと、確認画面への対応を呼ばれた順の記録
    dialog_open: bool = False
    dialog_calls: list[str] = field(default_factory=list)
    # 見回りの始めの処理を呼ばれた回数と、送出する例外
    rounds: int = 0
    # 応答の失敗を扱うか・残った再開の文・通知済みの理由と、応答の再開を呼ばれた順の記録
    is_failed: bool = False
    failure_notified: frozenset[str] = frozenset()
    failure_calls: list[tuple[str, bool]] = field(default_factory=list)
    remaining_confirmed: list[float] = field(default_factory=list)
    round_error: Exception | None = None
    watcher: InputWatcher = field(init=False)

    def __post_init__(self) -> None:
        """MindStella のセッションと、見回りを作る。"""
        self.write_session()
        self.ctx = FakeContext(
            state_root=self.root, settings_file=self.root / "settings.yaml", input_targets=_Targets(self)
        )
        self.restart()

    def restart(self) -> None:
        """常駐サーバーが起動し直したことにする（時刻の記録を持たない見回りにする）。"""
        self.watcher = InputWatcher(
            self.ctx,
            dialogs=_Dialogs(self),
            failures=_Failures(self),
            before_round=self.before_round,
            clock=lambda: self.now,
        )

    def before_round(self) -> None:
        """呼ばれた回数を記録し、決めた例外があれば送出する。"""
        self.rounds += 1
        if self.round_error is not None:
            raise self.round_error

    def write_session(self, **changes: object) -> None:
        """見回るワークスペースの、起動中の MindStella のセッションを書き込む。"""
        self.write_session_of(WORKSPACE, **changes)

    def write_session_of(self, workspace_id: str, /, **changes: object) -> None:
        """ワークスペースを決めて、起動中の MindStella のセッションを書き込む。"""
        written = SessionState(
            session=SESSION,
            status="running",
            started_at="2026-12-27T00:00:00+00:00",
            claude_session_id="c1",
        ).replace(**changes)
        state.add_id(self.root, workspace_id)
        state.update_session(self.root, workspace_id, lambda _current: written)

    def session(self) -> SessionState:
        """今の MindStella のセッションを返却する。"""
        current = state.read_session(self.root, WORKSPACE)
        assert current is not None
        return current

    def record(self) -> InputRecord | None:
        """今の入力の状況を返却する。"""
        return input_records.read_input_record(self.root, WORKSPACE, self.session())

    def write_record(self, record: InputRecord) -> None:
        """入力の状況を書き込む。"""
        input_records.update_input_record(self.root, WORKSPACE, self.session(), lambda _record: record)

    def first_message(self) -> FirstMessageRecord | None:
        """今の起動メッセージの状況を返却する。"""
        return first_message_records.read_first_message_record(self.root, WORKSPACE, self.session())

    def write_first_message(self, *statuses: FirstMessageStatus, notified: bool = False) -> None:
        """起動メッセージの状況を順に書き込む（無ければ書き込まない）。"""
        for status in statuses:
            record = FirstMessageRecord(
                session=SESSION, status=status, prompt_id=None, input_failed_notified=notified
            )
            first_message_records.update_first_message_record(
                self.root, WORKSPACE, self.session(), lambda _record, value=record: value
            )

    def write_response(self, record: ResponseRecord | None) -> None:
        """応答の記録を書き込む（None なら削除する）。"""
        response_records.write_response_record(self.root, WORKSPACE, record)

    def at(self, *steps: tuple[float, ResponseCheck]) -> None:
        """時刻と画面を決めて、順に 1 回ずつ見回る。"""
        for now, check in steps:
            self.now, self.check = now, check
            self.watcher.watch_once()

    def until(self, end: int, check: ResponseCheck) -> None:
        """0 秒から end 秒まで、30 秒ごとに見回る。"""
        self.at(*((float(now), check) for now in range(0, end + 1, 30)))


class _Dialogs:
    """決めた画面の有無を返却し、呼ばれたことを記録する、確認画面への対応。"""

    def __init__(self, watch: _Watch) -> None:
        """画面の有無を持つ見回りの準備を受け取る。"""
        self._watch = watch

    def handle(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen | None
    ) -> bool:
        """呼ばれたことを記録し、確認画面が開いているかを返却する。"""
        assert workspace_id in (WORKSPACE, OTHER_WORKSPACE)
        assert folder.is_dir()
        assert current.session == SESSION
        assert screen is self._watch.check.screen
        self._watch.dialog_calls.append("handle")
        return self._watch.dialog_open

    def close(self, workspace_id: str) -> None:
        """呼ばれたことを記録する。"""
        assert workspace_id in (WORKSPACE, OTHER_WORKSPACE)
        self._watch.dialog_calls.append("close")


class _Failures:
    """決めた結果を返却し、呼ばれたことを記録する、応答の失敗からの再開。"""

    def __init__(self, watch: _Watch) -> None:
        """結果を持つ見回りの準備を受け取る。"""
        self._watch = watch

    def handle(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        screen: PaneScreen | None,
        *,
        has_sends: bool,
    ) -> bool:
        """呼ばれたことを記録し、応答の失敗を扱ったかを返却する。"""
        assert workspace_id in (WORKSPACE, OTHER_WORKSPACE)
        assert folder.is_dir()
        assert current.session == SESSION
        assert screen is self._watch.check.screen
        self._watch.failure_calls.append(("handle", has_sends))
        return self._watch.is_failed

    def confirm_remaining(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen
    ) -> bool:
        """確定した時刻を記録する。"""
        assert (workspace_id, folder, current.session) == (WORKSPACE, self._watch.folder, SESSION)
        assert screen is self._watch.check.screen
        self._watch.remaining_confirmed.append(self._watch.now)
        return True

    def is_notified(self, workspace_id: str, current: SessionState, reason: str) -> bool:
        """通知済みの理由かを返却する。"""
        assert (workspace_id, current.session) == (WORKSPACE, SESSION)
        return reason in self._watch.failure_notified

    def forget(self, session_id: str) -> None:
        """呼ばれたことを確認する。"""
        assert session_id == SESSION


class _Targets(InputTargets):
    """入力せずに、決めた結果を返却する宛先の台帳。"""

    def __init__(self, watch: _Watch) -> None:
        """時刻と結果を持つ見回りの準備を受け取る。"""
        super().__init__()
        self._watch = watch
        self.responses = ResponseTracker(stall_timeout=STALL_TIMEOUT, clock=lambda: watch.now)

    @override
    def resolve_prompt_id(self, root: Path) -> None:
        """会話の記録を参照しない。"""

    @override
    def retry(self, root: Path, expected: InputRecord) -> InputOutcome:
        """入力した時刻を記録し、決めた結果（無ければ delivered）を返却する。"""
        watch = self._watch
        watch.retried.append(watch.now)
        watch.retried_roots.append(root)
        outcome = watch.outcomes.pop(0) if watch.outcomes else "delivered"
        # 届いた場合は、通知が届いたことを記録する
        if outcome == "delivered":
            watch.write_record(
                replace(expected, last_input=replace(expected.last_input, delivered=True))
            )
        return outcome

    @override
    def confirm_first_message(self, root: Path) -> InputOutcome:
        """確定した時刻を記録し、決めた結果（無ければ delivered）を返却する。"""
        watch = self._watch
        assert root == watch.folder
        watch.confirmed.append(watch.now)
        outcome = watch.outcomes.pop(0) if watch.outcomes else "delivered"
        # 届いた場合は、起動メッセージが届いたことを記録する
        if outcome == "delivered":
            watch.write_first_message("delivered")
        return outcome


def _settings(tmp_path: Path, **folders: Path) -> Path:
    """ワークスペースの ID ごとの配信元の行を、端末の設定のファイルに書き込む。"""
    path = tmp_path / "state" / "settings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [
        {"id": workspace_id, "config": [f"{folder}/.mindstella/project-index.yaml"]}
        for workspace_id, folder in folders.items()
    ]
    path.write_text(yaml.safe_dump({"sources": rows}, allow_unicode=True), encoding="utf-8")
    return path


def _workspace(tmp_path: Path, name: str) -> Path:
    """ワークスペースのフォルダを作る。"""
    folder = tmp_path / name
    (folder / ".mindstella").mkdir(parents=True)
    return folder


@pytest.fixture
def watch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Watch:
    """取り込んでいない送信が 1 件ある、起動中の MindStella のセッションの見回り。"""
    folder = _workspace(tmp_path, "家計簿")
    _settings(tmp_path, **{WORKSPACE: folder})
    prepared = _Watch(root=tmp_path / "state", folder=folder)

    def _notify_blocked(
        workspace_id: str,
        reason: str,
        _describe: object,
        *,
        subject: str = "sends",
    ) -> None:
        """通知したワークスペースと理由と、対象を記録する。"""
        prepared.notices.append((workspace_id, reason))
        prepared.subjects.append(subject)

    def _check_response(*_args: object) -> ResponseCheck:
        """決めた応答の段階と画面を返却する。"""
        return prepared.check

    def _pending_sends(_folder: Path) -> tuple[Send, ...]:
        """決めた送信を返却する。"""
        return prepared.sends

    monkeypatch.setattr(notify, "notify_blocked", _notify_blocked)
    monkeypatch.setattr(sessions, "check_response", _check_response)
    monkeypatch.setattr(input_records, "pending_sends", _pending_sends)
    return prepared


def _record(**changes: object) -> InputRecord:
    """今の送信を入力した後の入力の状況を作る。"""
    record = InputRecord(
        session=SESSION,
        last_input=LastInput(
            claude_session_id="c1", sends=(SEND,), newlines=0, delivered=True, prompt_id="p1"
        ),
        interrupted_prompt_id=None,
        notified=frozenset(),
    )
    return replace(record, **changes)


def _response(
    end: LastEnd | None, *, tasks: tuple[BackgroundTask, ...] = (), crons: tuple[SessionCron, ...] = ()
) -> ResponseRecord:
    """最後の応答の終わりと、待っている作業を決めた応答の記録を作る。"""
    return ResponseRecord(session=SESSION, last_end=end, background_tasks=tasks, session_crons=crons)


def _blocked_logs(caplog: pytest.LogCaptureFixture) -> list[object]:
    """動かせない理由の警告の記録の、理由の並びを返却する。"""
    return [
        getattr(record, "reason", None)
        for record in caplog.records
        if record.getMessage() == "mindstella.input_watch.blocked"
    ]


# 応答の終わり方
STOP = LastEnd(type="stop", error=None)
FAILURE = LastEnd(type="stop_failure", error="server_error")
INTERRUPT = LastEnd(type="interrupt", error=None)


def test_watch_once_when_one_fails(
    watch: _Watch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """1 つの失敗で止まらない（正常系）。"""
    # 準備
    other = _workspace(tmp_path, "旅行")
    _settings(tmp_path, **{WORKSPACE: watch.folder, OTHER_WORKSPACE: other})
    watch.write_session_of(OTHER_WORKSPACE)

    def _pending_sends(folder: Path) -> tuple[Send, ...]:
        """1 つ目のワークスペースの記録だけを、参照できないことにする。"""
        if folder == watch.folder:
            raise SchemaMismatchError(["threads.yaml: YAML として読めません"])
        return (SEND,)

    monkeypatch.setattr(input_records, "pending_sends", _pending_sends)
    watch.now = 0.0
    watch.watcher.watch_once()
    caplog.clear()
    watch.now = 71.0
    # 実行
    watch.watcher.watch_once()
    # 検証
    assert watch.retried_roots == [other]
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert [record.getMessage().split()[0] for record in errors] == ["mindstella.input_watch.failed"]


@pytest.mark.parametrize(
    ("session", "gate_ids", "sends", "record_kept"),
    [
        pytest.param({"status": "restarting"}, [], (SEND,), True, id="restarting"),
        pytest.param({"close_pending": True}, [], (SEND,), True, id="close_pending"),
        pytest.param({}, [WORKSPACE], (SEND,), True, id="migrating"),
        pytest.param({}, [], (), False, id="no_sends"),
    ],
)
def test_watch_when_not_target(
    watch: _Watch,
    session: dict[str, object],
    gate_ids: list[str],
    sends: tuple[Send, ...],
    *,
    record_kept: bool,
) -> None:
    """対象でなければ入力しない（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_session(**session)
    watch.sends = sends
    gate = MigrationGate()
    gate.arm(gate_ids)
    watch.ctx.migration_gate = gate
    # 実行
    watch.until(120, EMPTY)
    # 検証
    assert watch.retried == []
    assert (watch.record() is not None) is record_kept


@pytest.mark.parametrize(
    ("check", "sends", "record", "response"),
    [
        pytest.param(DIALOG, (), None, None, id="no-send"),
        pytest.param(DIALOG, (SEND,), None, None, id="stalled"),
        pytest.param(RESPONDING_DIALOG, (SEND,), None, None, id="responding"),
        pytest.param(DIALOG, (SEND,), {"interrupted_prompt_id": "p1"}, None, id="interrupted"),
        pytest.param(
            DIALOG, (SEND,), {}, LastEnd(type="stop_failure", error="rate_limit"), id="stop-failure"
        ),
    ],
)
def test_watch_when_permission_dialog(
    watch: _Watch,
    check: ResponseCheck,
    sends: tuple[Send, ...],
    record: dict[str, object] | None,
    response: LastEnd | None,
) -> None:
    """許可の確認画面を、ほかの判定より先に扱う（正常系）。"""
    # 準備
    for changes in [] if record is None else [record]:
        watch.write_record(_record(**changes))
    watch.write_response(
        ResponseRecord(session=SESSION, last_end=response, background_tasks=(), session_crons=())
    )
    watch.sends, watch.dialog_open = sends, True
    # 実行
    watch.until(120, check)
    during = (list(watch.dialog_calls), list(watch.retried), list(watch.notices))
    watch.dialog_open, watch.sends = False, (NEW_SEND,)
    watch.write_response(None)
    watch.at((130.0, EMPTY), (190.0, EMPTY), (201.0, EMPTY))
    # 検証（閉じた後は、時間を測定し直す）
    assert during == (["handle"] * 5, [], [])
    assert watch.retried == [201.0]


@pytest.mark.parametrize(
    ("session", "check", "gate_ids", "expected"),
    [
        pytest.param({"status": "restarting"}, EMPTY, [], ["close"], id="restarting"),
        pytest.param({"close_pending": True}, EMPTY, [], ["close"], id="closing"),
        pytest.param(None, EMPTY, [], ["close"], id="no-session"),
        pytest.param({}, ENDED, [], ["close"], id="ended"),
        pytest.param({}, EMPTY, [WORKSPACE], [], id="migrating"),
    ],
)
def test_watch_when_dialog_record_remains(
    watch: _Watch,
    session: dict[str, object] | None,
    check: ResponseCheck,
    gate_ids: list[str],
    expected: list[str],
) -> None:
    """対象でないワークスペースの記録を処理する（正常系）。"""
    # 準備
    for changes in [] if session is None else [session]:
        watch.write_session(**changes)
    state.update_session(
        watch.root, WORKSPACE, lambda current: None if session is None else current
    )
    gate = MigrationGate()
    gate.arm(gate_ids)
    watch.ctx.migration_gate = gate
    # 実行
    watch.at((0.0, check))
    # 検証
    assert watch.dialog_calls == expected


@pytest.mark.parametrize(
    ("second", "expected"), [pytest.param(69.0, [], id="before"), pytest.param(71.0, [71.0], id="after")]
)
def test_watch_when_stalled(watch: _Watch, second: float, expected: list[float]) -> None:
    """判定するまでの時間が過ぎたら入力する（正常系）。"""
    # 実行
    watch.at((0.0, EMPTY), (second, EMPTY))
    # 検証
    assert watch.retried == expected


def test_watch_when_responding(watch: _Watch) -> None:
    """応答の途中は入力せず、測定し直す（正常系）。"""
    # 実行
    watch.at((0.0, EMPTY), (80.0, RESPONDING), (90.0, EMPTY), (150.0, EMPTY), (161.0, EMPTY))
    # 検証
    assert watch.retried == [161.0]


@pytest.mark.parametrize(
    ("sends", "expected"),
    [pytest.param((SEND,), [], id="same"), pytest.param((SEND, NEW_SEND), [90.0], id="added")],
)
def test_watch_when_interrupted(watch: _Watch, sends: tuple[Send, ...], expected: list[float]) -> None:
    """割り込みの後は、新規の送信まで入力しない（正常系）。"""
    # 準備
    watch.write_record(_record(interrupted_prompt_id="p1"))
    watch.sends = sends
    # 実行
    watch.until(120, EMPTY)
    # 検証
    assert watch.retried == expected
    assert watch.notices == []


@pytest.mark.parametrize(
    ("response", "notices", "notified", "logs"),
    [
        pytest.param(_response(STOP, tasks=(TASK,)), [], frozenset[str](), [], id="task"),
        pytest.param(_response(STOP, crons=(CRON,)), [], frozenset[str](), [], id="cron"),
        pytest.param(_response(INTERRUPT), [], frozenset[str](), [], id="interrupt"),
        pytest.param(
            _response(STOP),
            [(WORKSPACE, "reply_missing")],
            frozenset({"reply_missing"}),
            ["reply_missing"],
            id="reply_missing",
        ),
        pytest.param(None, [], frozenset({"unidentified"}), ["unidentified"], id="no_record"),
    ],
)
def test_watch_when_delivered(
    watch: _Watch,
    caplog: pytest.LogCaptureFixture,
    response: ResponseRecord | None,
    notices: list[tuple[str, str]],
    notified: frozenset[str],
    logs: list[object],
) -> None:
    """届いた通知は再入力せず、記録した理由ごとに扱いを分ける（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(response)
    watch.at((0.0, EMPTY), (69.0, EMPTY))
    before = list(watch.notices)
    # 実行
    watch.at((71.0, EMPTY), (101.0, EMPTY))
    # 検証
    assert before == []
    assert watch.retried == []
    assert watch.notices == notices
    record = watch.record()
    assert record is not None
    assert record.notified == notified
    assert _blocked_logs(caplog) == logs


def test_watch_when_delivered_with_dialog(watch: _Watch) -> None:
    """入力欄の無い画面を、待っている作業より先に判定する（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(_response(STOP, tasks=(TASK,)))
    # 実行
    watch.until(180, DIALOG)
    # 検証
    assert watch.notices == [(WORKSPACE, "dialog")]
    assert watch.retried == []


@pytest.mark.parametrize(
    ("sends", "has_sends"),
    [pytest.param((SEND,), True, id="delivered"), pytest.param((), False, id="no_sends")],
)
@pytest.mark.parametrize("check", [pytest.param(EMPTY, id="empty"), pytest.param(DIALOG, id="dialog")])
def test_watch_when_response_failed(
    watch: _Watch, check: ResponseCheck, sends: tuple[Send, ...], *, has_sends: bool
) -> None:
    """失敗で終わった応答は、画面によらず再開の処理に任せる（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(_response(FAILURE, tasks=(TASK,)))
    watch.sends, watch.is_failed = sends, True
    # 実行
    watch.at((0.0, check), (200.0, check))
    # 検証
    assert watch.failure_calls == [("handle", has_sends)] * 2
    assert (watch.retried, watch.notices) == ([], [])


def test_watch_when_response_failed_after_interrupted(watch: _Watch) -> None:
    """通知の応答を割り込みで止めた後の別の応答が失敗で終われば、再開の処理に任せる（正常系）。"""
    # 準備
    watch.write_record(_record(interrupted_prompt_id="p1"))
    watch.write_response(_response(FAILURE))
    watch.is_failed = True
    # 実行
    watch.at((0.0, EMPTY))
    # 検証
    assert watch.failure_calls == [("handle", True)]


@pytest.mark.parametrize(
    ("check", "sends"),
    [
        pytest.param(RESPONDING, (), id="responding"),
        pytest.param(ENDED, (), id="ended"),
        pytest.param(RESPONDING, (SEND,), id="responding_sends"),
        pytest.param(EMPTY, (SEND, NEW_SEND), id="new_send"),
    ],
)
def test_watch_when_response_failed_not_called(
    watch: _Watch, check: ResponseCheck, sends: tuple[Send, ...]
) -> None:
    """応答の途中・終わった後・届いていない送信がある間は、再開の処理を呼ばない（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(_response(FAILURE))
    watch.sends, watch.is_failed = sends, True
    # 実行
    watch.at((0.0, check), (30.0, check))
    # 検証
    assert watch.failure_calls == []


@pytest.mark.parametrize(
    ("status", "check", "expected"),
    [
        pytest.param("interrupted", EMPTY, [("handle", False)], id="interrupted"),
        pytest.param("interrupted", FIRST_MESSAGE, [("handle", False)], id="interrupted_remains"),
        pytest.param("delivered", EMPTY, [("handle", False)], id="delivered"),
        pytest.param("pending", FIRST_MESSAGE, [], id="pending_remains"),
    ],
)
def test_watch_when_response_failed_with_first_message(
    watch: _Watch, status: FirstMessageStatus, check: ResponseCheck, expected: list[tuple[str, bool]]
) -> None:
    """割り込みの後に別の応答が失敗していれば、止めた状況と扱わない（正常系）。"""
    # 準備
    watch.write_first_message(status)
    watch.write_response(_response(FAILURE))
    watch.sends, watch.is_failed = (), True
    # 実行
    watch.at((0.0, check))
    # 検証
    assert watch.failure_calls == expected


def test_watch_when_resume_message_remains(watch: _Watch) -> None:
    """残った再開の文は、書きかけの文と扱わず、確定してから通知を入力する（正常系）。"""
    # 準備
    remains = ResponseCheck(phase="idle", screen=_box(api_error_policy.resume_message()), alive=True)
    watch.write_response(_response(FAILURE))
    # 実行
    watch.at((0.0, remains), (69.0, remains), (71.0, remains), (80.0, RESPONDING), (90.0, EMPTY), (161.0, EMPTY))
    # 検証
    assert watch.remaining_confirmed == [71.0]
    assert watch.retried == [161.0]
    assert watch.notices == []


@pytest.mark.parametrize("check", [pytest.param(DRAFT, id="draft"), pytest.param(DIALOG, id="dialog")])
def test_report_when_notified_without_sends(watch: _Watch, check: ResponseCheck) -> None:
    """送信が無い間に通知した理由は、送信が届いた後も重ねて通知しない（正常系）。"""
    # 準備
    watch.failure_notified = frozenset({"draft", "dialog"})
    # 実行
    watch.until(180, check)
    # 検証
    assert watch.notices == []


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        pytest.param(301.0, [], id="just_after"),
        pytest.param(372.0, [(WORKSPACE, "reply_missing")], id="stalled"),
    ],
)
def test_watch_when_event_received(
    watch: _Watch, second: float, expected: list[tuple[str, str]]
) -> None:
    """見回りの間に終わった応答から測定し直す（正常系）。"""
    # 準備（待っている間に、見回りが見つけない短い応答が 300 秒に終わる）
    watch.write_record(_record())
    watch.write_response(_response(STOP, tasks=(TASK,)))
    watch.until(270, EMPTY)
    watch.now = 300.0
    watch.ctx.input_targets.responses.event_received(SESSION)
    watch.write_response(_response(STOP))
    # 実行
    watch.at((second, EMPTY))
    # 検証
    assert watch.notices == expected


def test_watch_when_new_send_while_waiting(watch: _Watch) -> None:
    """バックグラウンド待ちの間も、新規の送信は入力する（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(_response(STOP, tasks=(TASK,)))
    watch.sends = (SEND, NEW_SEND)
    # 実行
    watch.at((0.0, EMPTY), (69.0, EMPTY), (71.0, EMPTY), (160.0, EMPTY))
    # 検証
    assert watch.retried == [71.0]
    assert watch.notices == []


@pytest.mark.parametrize(
    ("end", "interrupted_prompt_id", "check"),
    [
        pytest.param(STOP, None, EMPTY, id="waiting"),
        pytest.param(FAILURE, None, EMPTY, id="failed"),
        pytest.param(INTERRUPT, "p1", EMPTY, id="interrupted"),
        pytest.param(None, None, RESPONDING, id="responding"),
    ],
)
def test_watch_when_failed_again_after_delivered(
    watch: _Watch, end: LastEnd | None, interrupted_prompt_id: str | None, check: ResponseCheck
) -> None:
    """通知が届いた後に、再び入力できなくなれば通知する（正常系）。"""
    # 準備
    watch.outcomes = ["failed"] * 20
    watch.until(180, EMPTY)
    watch.write_record(
        _record(interrupted_prompt_id=interrupted_prompt_id, notified=frozenset({"input_failed"}))
    )
    watch.write_response(_response(end, tasks=(TASK,)))
    watch.at((210.0, check))
    watch.sends = (SEND, NEW_SEND)
    # 実行
    watch.at((240.0, EMPTY), (311.0, EMPTY), (341.0, EMPTY), (382.0, EMPTY))
    # 検証
    assert [reason for _workspace_id, reason in watch.notices if reason == "input_failed"] == [
        "input_failed",
        "input_failed",
    ]


def test_watch_when_delivered_with_unreadable(watch: _Watch) -> None:
    """通知が届いても、画面を参照できない間は解消しない（正常系）。"""
    # 準備
    watch.write_record(_record(notified=frozenset({"input_failed"})))
    watch.write_response(_response(STOP, tasks=(TASK,)))
    # 実行
    watch.until(180, UNREADABLE)
    # 検証
    record = watch.record()
    assert record is not None
    assert record.notified == frozenset({"input_failed"})
    assert watch.notices == []


def test_watch_when_submitted_while_reading(
    watch: _Watch, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """判定の途中に始まった応答を、理由を特定できない停止としない（正常系）。"""
    # 準備
    watch.write_record(_record())
    watch.write_response(_response(STOP, tasks=(TASK,)))
    watch.at((0.0, EMPTY))
    read = response_records.read_response_record

    def _read_after_submit(
        root: Path, workspace_id: str, current: SessionState
    ) -> ResponseRecord | None:
        """参照する直前に応答が始まったことにして、本物を呼ぶ。"""
        watch.ctx.input_targets.responses.event_received(SESSION)
        watch.write_response(_response(None))
        return read(root, workspace_id, current)

    monkeypatch.setattr(response_records, "read_response_record", _read_after_submit)
    # 実行
    watch.at((71.0, EMPTY))
    # 検証
    record = watch.record()
    assert record is not None
    assert record.notified == frozenset()
    assert _blocked_logs(caplog) == []


@pytest.mark.parametrize(
    ("check", "reason"),
    [
        pytest.param(DIALOG, "dialog", id="dialog"),
        pytest.param(RESPONDING_DIALOG, "dialog", id="responding_dialog"),
        pytest.param(DRAFT, "draft", id="draft"),
    ],
)
def test_watch_when_blocked(watch: _Watch, check: ResponseCheck, reason: str) -> None:
    """入力できない画面を通知する（正常系）。"""
    # 準備
    watch.at((0.0, check), (69.0, check))
    before = list(watch.notices)
    # 実行
    watch.at((71.0, check), (200.0, check))
    # 検証
    assert before == []
    assert watch.notices == [(WORKSPACE, reason)]
    assert watch.retried == []


@pytest.mark.parametrize(
    ("outcome", "first_retries"),
    [
        pytest.param("failed", [90.0, 120.0, 150.0], id="failed"),
        pytest.param("unconfirmed", [90.0, 180.0, 270.0], id="unconfirmed"),
    ],
)
def test_watch_when_input_failed(
    watch: _Watch, outcome: InputOutcome, first_retries: list[float]
) -> None:
    """失敗が続けば通知し、やり直しを続ける（正常系）。"""
    # 準備
    watch.outcomes = [outcome] * 20
    # 実行
    watch.until(450, EMPTY)
    # 検証
    assert watch.retried[:3] == first_retries
    assert len(watch.retried) >= 5
    assert watch.retried[-1] == 450.0
    assert watch.notices == [(WORKSPACE, "input_failed")]


@pytest.mark.parametrize(
    ("check", "expected"),
    [
        pytest.param(UNREADABLE, [(WORKSPACE, "input_failed")], id="idle"),
        pytest.param(RESPONDING_UNREADABLE, [], id="responding"),
    ],
)
def test_watch_when_screen_unreadable(
    watch: _Watch, check: ResponseCheck, expected: list[tuple[str, str]]
) -> None:
    """画面を参照できない状態が続けば通知する（正常系）。"""
    # 実行
    watch.until(180, check)
    # 検証
    assert watch.retried == []
    assert watch.notices == expected


@pytest.mark.parametrize(
    "sends", [pytest.param((), id="no_sends"), pytest.param((SEND,), id="sends")]
)
def test_watch_when_first_message_remains(watch: _Watch, sends: tuple[Send, ...]) -> None:
    """残った起動メッセージを、判定するまでの時間の後に 1 回確定する（正常系）。"""
    # 準備
    watch.write_first_message("pending")
    watch.sends = sends
    # 実行
    watch.at((0.0, FIRST_MESSAGE), (69.0, FIRST_MESSAGE))
    before = list(watch.confirmed)
    watch.at((71.0, FIRST_MESSAGE), (80.0, RESPONDING))
    # 検証
    assert before == []
    assert watch.confirmed == [71.0]
    assert (watch.retried, watch.notices) == ([], [])


@pytest.mark.parametrize(
    ("statuses", "check", "sends", "expected"),
    [
        pytest.param(["delivered"], FIRST_MESSAGE, (), "interrupted", id="returned"),
        pytest.param(["delivered"], FIRST_MESSAGE, (SEND,), "interrupted", id="returned-sends"),
        pytest.param(["interrupted"], FIRST_MESSAGE, (SEND,), "interrupted", id="interrupted"),
        pytest.param(["interrupted"], EMPTY, (SEND,), "interrupted", id="interrupted-empty"),
        pytest.param(["interrupted"], UNREADABLE, (SEND,), "interrupted", id="interrupted-unreadable"),
        pytest.param(["interrupted"], DIALOG, (SEND,), "interrupted", id="interrupted-dialog"),
        pytest.param([], FIRST_MESSAGE, (SEND,), None, id="no_record"),
        pytest.param([], FIRST_MESSAGE, (), None, id="no_record-no_sends"),
    ],
)
def test_watch_when_first_message_not_confirmed(
    watch: _Watch,
    statuses: list[FirstMessageStatus],
    check: ResponseCheck,
    sends: tuple[Send, ...],
    expected: str | None,
) -> None:
    """利用者が止めたか、記録が無ければ、入力も通知もしない（正常系）。"""
    # 準備（割り込みの前の送信は、記録済み）
    watch.write_first_message(*statuses)
    watch.write_record(
        _record(
            last_input=LastInput(
                claude_session_id="c1", sends=(SEND,), newlines=0, delivered=False, prompt_id=None
            )
        )
    )
    watch.sends = sends
    # 実行
    watch.until(240, check)
    # 検証
    assert (watch.confirmed, watch.retried, watch.notices) == ([], [], [])
    record = watch.first_message()
    assert (None if record is None else record.status) == expected


def test_watch_when_first_message_interrupted_with_delivered(watch: _Watch) -> None:
    """割り込みの後に通知が届いていれば、通知の見回りをする（正常系）。"""
    # 準備
    watch.write_first_message("interrupted")
    watch.write_record(_record())
    watch.write_response(_response(STOP))
    # 実行
    watch.until(120, EMPTY)
    # 検証
    assert watch.notices == [(WORKSPACE, "reply_missing")]


@pytest.mark.parametrize(
    ("status", "check", "confirmed", "retried"),
    [
        pytest.param("interrupted", FIRST_MESSAGE, [90.0], [], id="interrupted-remains"),
        pytest.param("interrupted", EMPTY, [], [90.0], id="interrupted-empty"),
        pytest.param("delivered", FIRST_MESSAGE, [90.0], [], id="delivered-remains"),
    ],
)
def test_watch_when_first_message_with_new_send(
    watch: _Watch,
    status: FirstMessageStatus,
    check: ResponseCheck,
    confirmed: list[float],
    retried: list[float],
) -> None:
    """割り込みの後の新規の送信で再開する（正常系）。"""
    # 準備
    watch.write_first_message(status)
    watch.write_record(_record())
    watch.sends = (SEND, NEW_SEND)
    # 実行
    watch.until(90, check)
    # 検証
    assert (watch.confirmed, watch.retried) == (confirmed, retried)
    record = watch.record()
    assert record is not None
    assert record.last_input.sends == (SEND, NEW_SEND)


def test_watch_when_first_message_unreadable_with_new_send(watch: _Watch) -> None:
    """画面を参照できない間の送信も、画面が戻った後に再開する（正常系）。"""
    # 準備
    watch.write_first_message("interrupted")
    watch.write_record(_record())
    watch.sends = (SEND, NEW_SEND)
    # 実行
    watch.at((0.0, UNREADABLE), (30.0, FIRST_MESSAGE), (101.0, FIRST_MESSAGE))
    # 検証
    assert watch.confirmed == [101.0]


@pytest.mark.parametrize(
    "check",
    [
        pytest.param(DRAFT, id="draft"),
        pytest.param(FIRST_MESSAGE_WITH_TEXT, id="with_text"),
        pytest.param(DIALOG, id="dialog"),
        pytest.param(UNREADABLE, id="unreadable"),
        pytest.param(EMPTY, id="empty"),
        pytest.param(RESPONDING_FIRST_MESSAGE, id="responding"),
        pytest.param(ENDED, id="ended"),
    ],
)
def test_watch_when_no_sends(watch: _Watch, check: ResponseCheck) -> None:
    """送信が無く、起動メッセージのみが残っていなければ、何もしない（正常系）。"""
    # 準備
    watch.write_first_message("pending")
    watch.sends = ()
    # 実行
    watch.until(240, check)
    # 検証
    assert (watch.confirmed, watch.retried, watch.notices) == ([], [], [])
    record = watch.first_message()
    assert record is not None
    assert record.status == "pending"


def test_watch_when_first_message_submitted_while_reading(watch: _Watch) -> None:
    """画面を参照した後に届いた起動メッセージを、割り込みと判定しない（正常系）。"""
    # 準備（届いたことの記録は、応答の途中の記録より後に書き込まれる）
    watch.write_session(responding=True)
    watch.write_first_message("delivered")
    # 実行
    watch.at((0.0, FIRST_MESSAGE))
    # 検証
    record = watch.first_message()
    assert record is not None
    assert record.status == "delivered"


@pytest.mark.parametrize(
    ("sends", "subject", "is_first_message"),
    [
        pytest.param((), "start", True, id="no_sends"),
        pytest.param((SEND,), "sends", False, id="sends"),
    ],
)
def test_watch_when_first_message_failed(
    watch: _Watch, sends: tuple[Send, ...], subject: str, *, is_first_message: bool
) -> None:
    """確定できない間はやり直し、1 回だけ通知する（異常系）。"""
    # 準備
    watch.write_first_message("pending")
    watch.sends = sends
    watch.outcomes = ["failed"] * 20
    # 実行
    watch.until(300, FIRST_MESSAGE)
    # 検証
    assert watch.confirmed == [90.0, 120.0, 150.0, 180.0, 210.0, 240.0, 270.0, 300.0]
    assert watch.notices == [(WORKSPACE, "input_failed")]
    assert watch.subjects == [subject]
    record = watch.first_message()
    assert record is not None
    assert record.input_failed_notified is is_first_message
    entered = watch.record()
    assert (entered is not None and "input_failed" in entered.notified) is not is_first_message


@pytest.mark.parametrize(
    "check", [pytest.param(FIRST_MESSAGE, id="remains"), pytest.param(UNREADABLE, id="unreadable")]
)
def test_watch_when_sent_after_first_message_notified(watch: _Watch, check: ResponseCheck) -> None:
    """通知の後に送信が届いても、同じ理由の通知を重ねない（正常系）。"""
    # 準備
    watch.write_first_message("pending", notified=True)
    watch.outcomes = ["failed"] * 20
    # 実行
    watch.until(300, check)
    # 検証
    assert watch.notices == []


def test_watch_when_first_message_unconfirmed(watch: _Watch) -> None:
    """届いたことを確認できなければ、時間を測定し直してやり直す（異常系）。"""
    # 準備
    watch.write_first_message("pending")
    watch.sends = ()
    watch.outcomes = ["unconfirmed", "delivered"]
    # 実行
    watch.at((0.0, FIRST_MESSAGE), (71.0, FIRST_MESSAGE), (140.0, FIRST_MESSAGE), (142.0, FIRST_MESSAGE))
    # 検証
    assert watch.confirmed == [71.0, 142.0]
    assert watch.notices == []


def test_watch_when_ended(watch: _Watch) -> None:
    """終わっている場合は何もしない（正常系）。"""
    # 実行
    watch.until(180, ENDED)
    # 検証
    assert watch.retried == []
    assert watch.notices == []


def test_watch_when_draft_replaced(watch: _Watch) -> None:
    """応答を挟んだ書きかけの文は測定し直す（正常系）。"""
    # 実行
    watch.at((0.0, DRAFT), (40.0, RESPONDING), (80.0, DRAFT))
    # 検証
    assert watch.notices == []


def test_watch_when_skipped(watch: _Watch) -> None:
    """見送った場合は測定し直す（正常系）。"""
    # 準備
    watch.outcomes = ["skipped"]
    # 実行
    watch.at((0.0, EMPTY), (71.0, EMPTY), (100.0, EMPTY), (169.0, EMPTY), (171.0, EMPTY))
    # 検証
    assert watch.retried == [71.0, 171.0]


@pytest.mark.parametrize(
    ("restarts", "between", "expected"),
    [
        pytest.param(False, DRAFT, 1, id="kept"),
        pytest.param(True, DRAFT, 1, id="restarted"),
        pytest.param(False, RESPONDING, 2, id="cleared"),
    ],
)
def test_report_when_notified(
    watch: _Watch, *, restarts: bool, between: ResponseCheck, expected: int
) -> None:
    """同じ理由は 1 回だけ通知する（正常系）。"""
    # 準備
    watch.at((0.0, DRAFT), (71.0, DRAFT))
    {True: watch.restart, False: lambda: None}[restarts]()
    # 実行
    watch.at((80.0, between), (90.0, DRAFT), (161.0, DRAFT))
    # 検証
    assert watch.notices == [(WORKSPACE, "draft")] * expected


@pytest.mark.parametrize(
    ("notified", "seen", "expected", "writes"),
    [
        pytest.param(frozenset({"draft", "input_failed"}), DRAFT, frozenset({"input_failed"}), 1, id="notified"),
        pytest.param(frozenset({"input_failed"}), DRAFT, frozenset({"input_failed"}), 0, id="only_time"),
        pytest.param(frozenset({"dialog"}), RESPONDING_UNREADABLE, frozenset({"dialog"}), 0, id="none"),
    ],
)
def test_clear(
    watch: _Watch,
    monkeypatch: pytest.MonkeyPatch,
    notified: frozenset[str],
    seen: ResponseCheck,
    expected: frozenset[str],
    writes: int,
) -> None:
    """通知済みの場合だけ書き込む（正常系）。"""
    # 準備
    record = _record(notified=notified)
    watch.write_record(replace(record, last_input=replace(record.last_input, delivered=False)))
    watch.at((0.0, seen))
    update = input_records.update_input_record
    written: list[object] = []

    def _update(
        root: Path,
        workspace_id: str,
        current: SessionState,
        change: Callable[[InputRecord | None], InputRecord | None],
    ) -> InputRecord | None:
        """書き込みを記録して、本物を呼ぶ。"""
        written.append(change)
        return update(root, workspace_id, current, change)

    monkeypatch.setattr(input_records, "update_input_record", _update)
    # 実行
    watch.watcher._clear(WORKSPACE, watch.session(), "draft")
    # 検証
    record = watch.record()
    assert record is not None
    assert record.notified == expected
    assert len(written) == writes
    assert (SESSION, "draft") not in watch.watcher._blocked_since


def test_watch_once_when_before_round(watch: _Watch, tmp_path: Path) -> None:
    """ワークスペースが無くても、見回りの始めの処理を 1 回呼ぶ（正常系）。"""
    # 準備
    watcher = InputWatcher(
        FakeContext(state_root=tmp_path / "empty"),
        dialogs=_Dialogs(watch),
        failures=_Failures(watch),
        before_round=watch.before_round,
    )
    # 実行
    watcher.watch_once()
    watcher.watch_once()
    # 検証
    assert watch.rounds == 2


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({"MINDSTELLA_INPUT_WATCH_INTERVAL": "0.5"}, 0.5, id="environ"),
        pytest.param({"MINDSTELLA_INPUT_WATCH_INTERVAL": ""}, 15.0, id="empty"),
        pytest.param({}, 15.0, id="default"),
    ],
)
def test_watch_interval(monkeypatch: pytest.MonkeyPatch, environ: dict[str, str], expected: float) -> None:
    """環境変数が無ければ既定値にする（正常系）。"""
    # 準備
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_INPUT_WATCH_INTERVAL": 15.0})
    # 実行・検証
    assert input_watch.watch_interval(environ) == expected


@pytest.mark.parametrize(
    ("value", "default"),
    [pytest.param("0.01", 3600.0, id="environ"), pytest.param("", 0.01, id="default")],
)
def test_start_input_watch(
    watch: _Watch, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str, default: float
) -> None:
    """間隔ごとに見回り、stop で終わる（正常系）。"""
    # 準備
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_INPUT_WATCH_INTERVAL": default})
    monkeypatch.setenv("MINDSTELLA_INPUT_WATCH_INTERVAL", value)
    called: list[float] = []
    twice = threading.Event()

    def _watch_once(_self: InputWatcher) -> None:
        """呼ばれた時刻を記録し、2 回目で合図する。"""
        called.append(time.monotonic())
        if len(called) >= 2:
            twice.set()

    monkeypatch.setattr(input_watch.InputWatcher, "watch_once", _watch_once)
    stop = threading.Event()
    # 実行
    thread = input_watch.start_input_watch(
        FakeContext(state_root=tmp_path),
        stop,
        dialogs=_Dialogs(watch),
        failures=_Failures(watch),
        before_round=watch.before_round,
    )
    reached = twice.wait(timeout=10)
    stop.set()
    thread.join(timeout=10)
    # 検証
    assert reached is True
    assert thread.daemon is True
    assert not thread.is_alive()
