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

import input_records
import input_watch
import notify
import sessions
import state
from claude_input import InputTargets
from claude_screen import PaneScreen
from errors import SchemaMismatchError
from input_records import CommentSend, InputRecord, LastInput
from input_watch import InputWatcher
from migration_gate import MigrationGate
from response_state import ResponseTracker
from sessions import ResponseCheck
from state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from input_records import Send
    from response_state import InputOutcome

# 見回るワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
OTHER_WORKSPACE = "mindstella-旅行-4b1c2d"
SESSION = "S-0123456789ab"

# 動いていないと判定するまでの秒数
STALL_TIMEOUT = 70.0

# 取り込んでいない送信
SEND = CommentSend(id="TH-1-1")
NEW_SEND = CommentSend(id="TH-2-1")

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
    notices: list[tuple[str, str]] = field(default_factory=list)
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
        self.watcher = InputWatcher(self.ctx, clock=lambda: self.now)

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

    def at(self, *steps: tuple[float, ResponseCheck]) -> None:
        """時刻と画面を決めて、順に 1 回ずつ見回る。"""
        for now, check in steps:
            self.now, self.check = now, check
            self.watcher.watch_once()

    def until(self, end: int, check: ResponseCheck) -> None:
        """0 秒から end 秒まで、30 秒ごとに見回る。"""
        self.at(*((float(now), check) for now in range(0, end + 1, 30)))


class _Targets(InputTargets):
    """入力せずに、決めた結果を返却する宛先の台帳。"""

    def __init__(self, watch: _Watch) -> None:
        """時刻と結果を持つ見回りの準備を受け取る。"""
        super().__init__()
        self._watch = watch
        self.responses = ResponseTracker(stall_timeout=STALL_TIMEOUT)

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

    def _notify_blocked(workspace_id: str, reason: str, _describe: object, **_kwargs: object) -> None:
        """通知したワークスペースと理由を記録する。"""
        prepared.notices.append((workspace_id, reason))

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
        not_taken_count=0,
        notified=frozenset(),
    )
    return replace(record, **changes)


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


def test_watch_when_not_taken(watch: _Watch) -> None:
    """上限の回数で停止して通知する（正常系）。"""
    # 実行
    watch.until(600, EMPTY)
    # 検証
    assert watch.retried == [90.0, 180.0, 270.0]
    assert watch.notices == [(WORKSPACE, "not_taken")]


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
    watch.write_record(_record(notified=notified))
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


def test_start_input_watch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """間隔ごとに見回り、stop で終わる（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_INPUT_WATCH_INTERVAL", "0.01")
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
    thread = input_watch.start_input_watch(FakeContext(state_root=tmp_path), stop)
    reached = twice.wait(timeout=10)
    stop.set()
    thread.join(timeout=10)
    # 検証
    assert reached is True
    assert thread.daemon is True
    assert not thread.is_alive()
