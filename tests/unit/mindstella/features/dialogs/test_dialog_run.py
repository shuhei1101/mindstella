"""dialog_run.py（確認画面についての判断・選択・通知・後始末）の単体テスト。"""

from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, cast, override

import pytest

from allowlist_helpers import invalid, item, valid
from context_fixtures import FakeContext
from dialog_helpers import (
    CLAUDE_SESSION,
    COUNTDOWN,
    bash_rows,
    call_row,
    screen_of,
    target_of,
    user_row,
    write_transcript,
)
from mindstella.features.dialogs import dialog_judge, dialog_records, dialog_run, tool_calls
from mindstella.features.dialogs.dialog_guard import GuardScope
from mindstella.features.dialogs.dialog_judge import AllowedPart, JudgeFailure, Judgement
from mindstella.features.dialogs.dialog_records import (
    AllowlistMatched,
    AllowlistNotice,
    DialogId,
    DialogNotice,
    DialogRecord,
    JudgeProcess,
    MatchedOperation,
)
from mindstella.features.dialogs.dialog_run import DialogCase, DialogRun, ObservedDialog
from mindstella.integrations import notify
from mindstella.integrations.claude_code import claude_pane
from mindstella.shared import wait_limits
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import Allowlist
    from mindstella.features.dialogs.dialog_judge import Verdict
    from mindstella.features.dialogs.dialog_records import DialogStatus
    from mindstella.integrations.claude_code.claude_screen import PaneScreen

WORKSPACE = "mindstella-家計簿-3f2a9c"
COMMAND = "rm -f check/*"
OPEN = screen_of(*bash_rows(COMMAND))
OTHER = screen_of(*bash_rows("rm -f other/*"))
CLOSED = screen_of("会話")
UNREADABLE = "tmux capture-pane: 終了コード 1"
LEFTOVER = JudgeProcess(pid=50, pid_started_at="t50")


@dataclass
class _Tmux:
    """送信したキーを記録する偽の tmux。"""

    pane: _Pane

    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float | None = None
    ) -> tuple[int, str]:
        """キーを記録し、決めた結果を返却する。"""
        del stdin, timeout
        self.pane.on_key()
        self.pane.keys.append(args[-1])
        return self.pane.key_code, ""


@dataclass
class _Proc:
    """起動時刻を決めた偽のプロセスの確認。"""

    def started_at(self, pid: int) -> str | None:
        """PID から決まる起動時刻を返却する。"""
        return f"t{pid}"


class _Judge:
    """終了するまで動作中の偽の救助エージェント。"""

    def __init__(self) -> None:
        """動作中にする。"""
        self.pid = 70
        self.stdin = self.stdout = None
        self.is_running = True

    def poll(self) -> int | None:
        """動作中なら None。"""
        return None if self.is_running else 0


@dataclass
class _Pane:
    """画面・判断の結果・キーの結果を決め、キー・通知・終了を記録する。"""

    root: Path
    folder: Path
    screens: list[PaneScreen | str] = field(default_factory=list)
    outcome: Judgement | JudgeFailure | Exception | None = None
    key_code: int = 0
    is_gone: bool = False
    on_key: Callable[[], None] = lambda: None
    on_judge: Callable[[], None] = lambda: None
    on_terminate: Callable[[], None] = lambda: None
    keys: list[str] = field(default_factory=list)
    notices: list[tuple[str, str, str]] = field(default_factory=list)
    terminated: list[int] = field(default_factory=list)
    order: list[str] = field(default_factory=list)
    limits: list[float] = field(default_factory=list)
    folders: list[Path] = field(default_factory=list)
    statuses: list[DialogStatus | None] = field(default_factory=list)
    judge: _Judge = field(default_factory=_Judge)
    # 読み込むたびに返却する許可の一覧（最後の一覧は、続けて返却する）と、救助エージェントへの指定・通知に加えた行
    allowlists: list[Allowlist | Exception] = field(default_factory=lambda: [valid()])
    given: list[tuple[bool, str]] = field(default_factory=list)
    extra_lines: list[tuple[str, ...]] = field(default_factory=list)

    def __post_init__(self) -> None:
        """常駐サーバーの文脈を作る。"""
        self.ctx = FakeContext(state_root=self.root, tmux=_Tmux(self), proc=_Proc())

    def load_allowlist(self) -> Allowlist:
        """決めた許可の一覧を順に返却するか、例外を送出する。"""
        loaded = self.allowlists.pop(0) if len(self.allowlists) > 1 else self.allowlists[0]
        if isinstance(loaded, Exception):
            raise loaded
        return loaded

    def record(self) -> DialogRecord | None:
        """今の記録を返却する。"""
        return dialog_records.read_dialog_record(self.root, WORKSPACE)

    def case(self, screen: PaneScreen = OPEN) -> DialogCase:
        """画面を開いた時点の値を作る。"""
        target = target_of(self.root / "config", self.folder)
        observed = dialog_run.observe_dialog(screen, target, CLAUDE_SESSION)
        assert observed is not None
        return DialogCase(
            workspace_id=WORKSPACE,
            folder=self.folder,
            current=SessionState(
                session="S-1", status="running", started_at="t", claude_session_id=CLAUDE_SESSION
            ),
            target=target,
            observed=observed,
            scope=GuardScope(workspace=self.folder, home=self.root / "home", temp_folders=()),
        )

    def transcript(self) -> Path:
        """会話の記録のパスを返却する。"""
        target = target_of(self.root / "config", self.folder)
        return claude_pane.transcript_dirs(target)[0] / f"{CLAUDE_SESSION}.jsonl"

    def write_call(self, call_id: str) -> None:
        """結果の無い呼び出しを 1 件のみ持つ会話の記録にする。"""
        write_transcript(
            self.transcript(), user_row(), call_row(call_id, "Bash", {"command": COMMAND}, cwd=self.folder)
        )

    def safe(
        self,
        *targets: str,
        verdict: Verdict = "safe",
        resolved: bool = True,
        allowed: tuple[AllowedPart, ...] = (),
    ) -> Judgement:
        """判断の結果を作る。対象を省くと、ワークスペースの中にする。"""
        return Judgement(
            verdict=verdict,
            reason="作業中に作成したファイル",
            targets=targets or (f"{self.folder}/check/*",),
            all_targets_resolved=resolved,
            allowed=allowed,
        )


@pytest.fixture
def _limits() -> Iterator[None]:
    """画面が閉じるまで待つ上限を短くする。"""
    limits = wait_limits.resolve({})
    wait_limits.configure({**limits, "permission_dialog.close": 0.05})
    yield
    wait_limits.configure(limits)


@pytest.fixture
def pane(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _limits: None) -> _Pane:
    """確認画面が開いているペイン。"""
    folder = (tmp_path / "ws").resolve()
    folder.mkdir()
    prepared = _Pane(root=tmp_path.resolve(), folder=folder, screens=[OPEN])
    prepared.write_call("toolu_1")

    started: list[bool] = []

    def read_screen(*_args: object, **_kwargs: object) -> PaneScreen | str:
        """決めた画面を順に返却する。最後の画面は、続けて返却する。"""
        return prepared.screens.pop(0) if len(prepared.screens) > 1 else prepared.screens[0]

    def is_session_alive(*_args: object, **_kwargs: object) -> str | None:
        """ペインの有無を返却する。"""
        return "ペイン %1 が無い" if prepared.is_gone else None

    def start_judge(folder: Path, *, config_dir: Path, has_allowlist: bool) -> object:
        """起動したことを記録する。"""
        started.append(has_allowlist)
        assert config_dir == prepared.root / "config"
        prepared.order.append("start")
        prepared.folders.append(folder)
        prepared.on_judge()
        return prepared.judge

    def wait_judgement(
        _process: object, request: str, *, limit: float, has_allowlist: bool, **_kwargs: object
    ) -> Judgement | JudgeFailure | None:
        """決めた結果を返却する。"""
        assert started[-1] is has_allowlist
        prepared.given.append((has_allowlist, request))
        prepared.limits.append(limit)
        prepared.judge.is_running = not isinstance(prepared.outcome, Judgement)
        if isinstance(prepared.outcome, Exception):
            raise prepared.outcome
        return prepared.outcome

    def terminate_judge(process: JudgeProcess, **_kwargs: object) -> None:
        """終了したことを記録する。"""
        prepared.on_terminate()
        prepared.order.append("terminate")
        prepared.terminated.append(process.pid)
        prepared.judge.is_running = False

    def notify_dialog(
        _workspace_id: str,
        kind: str,
        operation: str,
        reason: str,
        _describe: object,
        *,
        extra_lines: tuple[str, ...],
    ) -> bool:
        """通知と、その時点の記録を保存する。"""
        record = prepared.record()
        prepared.order.append("notify")
        prepared.statuses.append(None if record is None else record.status)
        prepared.notices.append((kind, operation, reason))
        prepared.extra_lines.append(tuple(extra_lines))
        return True

    monkeypatch.setattr(claude_pane, "read_screen", read_screen)
    monkeypatch.setattr(claude_pane, "is_session_alive", is_session_alive)
    monkeypatch.setattr(dialog_judge, "start_judge", start_judge)
    monkeypatch.setattr(dialog_judge, "wait_judgement", wait_judgement)
    monkeypatch.setattr(dialog_judge, "terminate_judge", terminate_judge)
    monkeypatch.setattr(notify, "notify_dialog", notify_dialog)
    monkeypatch.setattr(dialog_run, "_CLOSE_POLL_SEC", 0.01)
    return prepared


def _record(status: DialogStatus, case: DialogCase, *, finished: bool = False) -> DialogRecord:
    """確認画面の記録を作る。"""
    notice = DialogNotice(operation="操作", reason="理由", finished=finished)
    return DialogRecord(
        session="S-1",
        dialog=case.observed.id,
        status=status,
        judge=LEFTOVER if status == "judging" else None,
        notice=None if status == "judging" else notice,
    )


@pytest.mark.parametrize(
    ("has_previous", "is_cancelled", "expected"),
    [
        pytest.param(False, False, ["work"], id="alone"),
        pytest.param(True, False, ["previous", "work"], id="after"),
        pytest.param(True, True, ["previous"], id="cancelled"),
    ],
)
def test_start(has_previous: bool, is_cancelled: bool, expected: list[str]) -> None:  # noqa: FBT001
    """前の処理が終わってから始める（正常系）。"""
    # 準備
    called: list[str] = []
    release, done = threading.Event(), threading.Event()
    dialog = DialogId(fingerprint="f", tool_use_ids=())

    def previous(_cancelled: threading.Event) -> None:
        """合図を待ってから記録する。"""
        release.wait(timeout=10)
        called.append("previous")

    def work(_cancelled: threading.Event) -> None:
        """呼ばれたことを記録する。"""
        called.append("work")

    first = DialogRun(dialog, previous) if has_previous else None
    run = DialogRun(dialog, work, after=first)
    # 実行
    for started in filter(None, (first, run)):
        started.start()
    was_running = run.is_running() or not has_previous
    for cancel in [run.cancel] * is_cancelled:
        cancel()
    release.set()
    done.wait(timeout=0)
    run._thread.join(timeout=10)
    # 検証
    assert was_running is True
    assert run.is_running() is False
    assert called == expected


def test_start_when_failed(caplog: pytest.LogCaptureFixture) -> None:
    """処理の例外を記録して終える（正常系）。"""

    # 準備
    def work(_cancelled: threading.Event) -> None:
        """失敗する。"""
        raise OSError

    run = DialogRun(DialogId(fingerprint="f", tool_use_ids=()), work)
    # 実行
    run.start()
    run._thread.join(timeout=10)
    # 検証
    assert [record.message for record in caplog.records] == ["mindstella.dialog_run.failed"]


@pytest.mark.parametrize(
    ("screen", "session_id", "expected"),
    [
        pytest.param(OPEN, CLAUDE_SESSION, ("toolu_1",), id="matched"),
        pytest.param(OPEN, None, (), id="no-session"),
        pytest.param(CLOSED, CLAUDE_SESSION, None, id="not-dialog"),
    ],
)
def test_observe_dialog(
    pane: _Pane, screen: PaneScreen, session_id: str | None, expected: tuple[str, ...] | None
) -> None:
    """画面と呼び出しから識別を求める（正常系）。"""
    # 実行
    observed = dialog_run.observe_dialog(screen, target_of(pane.root / "config", pane.folder), session_id)
    # 検証
    assert (None if observed is None else observed.id.tool_use_ids) == expected


@pytest.mark.parametrize(
    ("change", "screen", "has_previous", "count"),
    [
        pytest.param("none", OPEN, True, 0, id="same"),
        pytest.param("append", OPEN, True, 1, id="appended"),
        pytest.param("none", OTHER, True, 1, id="other-screen"),
        pytest.param("none", OPEN, False, 1, id="no-previous"),
    ],
)
def test_observe_dialog_when_previous(
    pane: _Pane,
    monkeypatch: pytest.MonkeyPatch,
    change: str,
    screen: PaneScreen,
    has_previous: bool,  # noqa: FBT001
    count: int,
) -> None:
    """変わっていない会話の記録を再度読み込まない（正常系）。"""
    # 準備
    first: ObservedDialog = pane.case().observed
    with pane.transcript().open("a", encoding="utf-8") as file:
        file.write({"append": "{}\n"}.get(change, ""))
    called: list[object] = []

    def find(dialog: object, _files: object) -> tuple[tool_calls.ToolCall, ...]:
        """呼ばれたことを記録する。"""
        called.append(dialog)
        return first.calls

    monkeypatch.setattr(tool_calls, "find_matching_calls", find)
    # 実行
    observed = dialog_run.observe_dialog(
        screen,
        target_of(pane.root / "config", pane.folder),
        CLAUDE_SESSION,
        previous=first if has_previous else None,
    )
    # 検証
    assert observed is not None
    assert observed.calls == first.calls
    assert len(called) == count


def test_judge_dialog(pane: _Pane) -> None:
    """安全な操作を選択して通知する（正常系）。"""
    # 準備
    pane.outcome = pane.safe()
    pane.on_key = lambda: pane.screens.__setitem__(slice(None), [CLOSED])
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.keys == ["1"]
    assert [(kind, reason) for kind, _, reason in pane.notices] == [("allowed", "作業中に作成したファイル")]
    assert pane.record() is None


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        pytest.param("dangerous", "作業中に作成したファイル", id="dangerous"),
        pytest.param("unknown", "作業中に作成したファイル", id="unknown"),
        pytest.param("unresolved", "変更の対象を全て特定できない", id="unresolved"),
        pytest.param("outside", "外にある", id="outside"),
        pytest.param("failure", "時間切れ", id="failure"),
        pytest.param("error", "エラーが発生した", id="error"),
    ],
)
def test_judge_dialog_when_not_allowed(pane: _Pane, kind: str, expected: str) -> None:
    """条件を満たさなければ確認を求める（正常系）。"""
    # 準備
    pane.outcome = {
        "dangerous": pane.safe(verdict="dangerous"),
        "unknown": pane.safe(verdict="unknown"),
        "unresolved": pane.safe(resolved=False),
        "outside": pane.safe("/opt/data/a"),
        "failure": JudgeFailure(reason="時間切れ"),
        "error": ValueError("x"),
    }[kind]
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    record = pane.record()
    assert pane.keys == []
    assert [notice[0] for notice in pane.notices] == ["confirmation"]
    assert expected in pane.notices[0][2]
    assert record is not None
    assert record.status == "confirmation_requested"
    assert record.notice is not None
    assert record.notice.finished is True


ADDABLE = "以後も許可する場合: 会話で「この操作を許可の一覧に追加して」と指示してください"
PUSH = item(1, "origin への git push", "/opt/repo")
PUSHED = AllowedPart(id="AO-00000001", targets=(), folder="/opt/repo")


def test_judge_dialog_when_allowlisted(pane: _Pane) -> None:
    """一覧に該当する操作を許可し、項目を通知する（正常系）。"""
    # 準備
    pane.allowlists = [valid(PUSH)]
    pane.outcome = pane.safe(allowed=(PUSHED,))
    pane.on_key = lambda: pane.screens.__setitem__(slice(None), [CLOSED])
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.keys == ["1"]
    assert pane.given[0][0] is True
    assert pane.given[0][1].startswith("<allowed_operations>")
    assert pane.extra_lines == [("許可の一覧: AO-00000001（origin への git push）",)]


@pytest.mark.parametrize(
    "allowlist", [pytest.param(valid(), id="empty"), pytest.param(invalid(), id="invalid")]
)
def test_judge_dialog_when_allowlist_empty(pane: _Pane, allowlist: Allowlist) -> None:
    """使用できる項目が無ければ、一覧が無い場合と同じ依頼にする（正常系）。"""
    # 準備
    pane.allowlists = [allowlist]
    pane.outcome = pane.safe()
    pane.on_key = lambda: pane.screens.__setitem__(slice(None), [CLOSED])
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.given[0][0] is False
    assert pane.given[0][1].startswith("<materials>")
    assert pane.keys == ["1"]
    assert pane.extra_lines == [()]


def test_judge_dialog_when_allowlist_changed(pane: _Pane) -> None:
    """判断の途中に削除された項目では許可しない（正常系）。"""
    # 準備
    pane.allowlists = [valid(PUSH), valid()]
    pane.outcome = pane.safe(allowed=(PUSHED,))
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.keys == []
    assert [notice[0] for notice in pane.notices] == ["confirmation"]
    assert pane.extra_lines == [(ADDABLE,)]


@pytest.mark.parametrize(
    ("allowlists", "judged"),
    [
        pytest.param([OSError("読み込めない")], 0, id="before-judge"),
        pytest.param([valid(PUSH), OSError("読み込めない")], 1, id="after-judge"),
    ],
)
def test_judge_dialog_when_allowlist_failed(
    pane: _Pane, allowlists: list[Allowlist | Exception], judged: int, caplog: pytest.LogCaptureFixture
) -> None:
    """許可の一覧を読み込む処理の想定外の例外でも、確認を求める（異常系）。"""
    # 準備
    pane.allowlists = allowlists
    pane.outcome = pane.safe(allowed=(PUSHED,))
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.keys == []
    assert len(pane.given) == judged
    assert [(notice[0], notice[2]) for notice in pane.notices] == [
        ("confirmation", "許可の一覧を読み込む処理でエラーが発生した")
    ]
    assert pane.extra_lines == [()]
    record = pane.record()
    assert record is not None
    assert record.status == "confirmation_requested"
    assert "mindstella.dialog_run.allowlist_failed" in [entry.message for entry in caplog.records]


@pytest.mark.parametrize(
    ("kind", "allowlist", "expected"),
    [
        pytest.param("dangerous", valid(), (ADDABLE,), id="addable"),
        pytest.param("unresolved", valid(), (), id="unresolved"),
        pytest.param("failure", invalid(), (), id="failure"),
        pytest.param("not-closed", valid(), (), id="not-closed"),
    ],
)
def test_judge_dialog_when_confirmation_line(
    pane: _Pane, kind: str, allowlist: Allowlist, expected: tuple[str, ...]
) -> None:
    """追加すると許可される場合のみ、追加の方法を通知する（正常系）。"""
    # 準備
    pane.allowlists = [allowlist]
    pane.outcome = {
        "dangerous": pane.safe(verdict="dangerous"),
        "unresolved": pane.safe(resolved=False),
        "failure": JudgeFailure(reason="時間切れ"),
        "not-closed": pane.safe(),
    }[kind]
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.extra_lines == [expected]


def test_judge_dialog_when_allowlist_invalid(pane: _Pane, monkeypatch: pytest.MonkeyPatch) -> None:
    """確認を求める通知に、一覧を使用できないことを加える（正常系）。"""
    # 準備
    monkeypatch.setenv("XDG_CONFIG_HOME", "/c")
    pane.allowlists = [invalid()]
    pane.outcome = pane.safe(verdict="dangerous")
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.extra_lines == [
        ("許可の一覧を使用できません: /c/mindstella/allowed-operations.yaml を修正してください",)
    ]


def test_send_notice_when_allowlist_recorded(pane: _Pane) -> None:
    """再起動の後も、記録から同じ行を送信する（正常系）。"""
    # 準備
    matched = AllowlistMatched(operations=(MatchedOperation(id="AO-00000001", operation="停止"),))
    notice = DialogNotice(
        operation="操作", reason="理由", finished=False, allowlist=AllowlistNotice(type="matched", matched=matched)
    )
    record = replace(_record("selected", pane.case()), notice=notice)
    dialog_records.write_dialog_record(pane.root, WORKSPACE, record)
    # 実行
    dialog_run.send_notice(pane.ctx, WORKSPACE, record)
    # 検証
    assert pane.extra_lines == [("許可の一覧: AO-00000001（停止）",)]


@pytest.mark.parametrize("moment", ["before", "during", "cancelled", "call-changed"])
def test_judge_dialog_when_changed(pane: _Pane, moment: str) -> None:
    """画面が変わったら選択も通知もしない（正常系）。"""
    # 準備
    case, cancelled = pane.case(), threading.Event()
    pane.outcome = {"cancelled": None}.get(moment, pane.safe())
    pane.screens = [OTHER] if moment == "before" else [OPEN]
    pane.on_judge = {
        "during": lambda: pane.screens.__setitem__(slice(None), [OTHER]),
        "cancelled": cancelled.set,
        "call-changed": lambda: pane.write_call("toolu_2"),
    }.get(moment, lambda: None)
    # 実行
    dialog_run.judge_dialog(pane.ctx, case, cancelled, load_allowlist=pane.load_allowlist)
    # 検証
    assert (pane.keys, pane.notices) == ([], [])
    assert pane.record() is None
    assert pane.judge.is_running is False or moment == "before"


def test_judge_dialog_when_record_replaced(pane: _Pane) -> None:
    """記録を書き込めなければ、起動したプロセスを残さない（正常系）。"""
    # 準備
    case = pane.case()
    other = _record("selected", pane.case(OTHER))
    pane.outcome = pane.safe()
    pane.on_judge = lambda: dialog_records.write_dialog_record(pane.root, WORKSPACE, other)
    # 実行
    dialog_run.judge_dialog(pane.ctx, case, threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.terminated == [70]
    assert (pane.keys, pane.notices) == ([], [])
    assert pane.record() == other
    assert not pane.folders[0].exists()


def test_judge_dialog_when_leftover(pane: _Pane) -> None:
    """残っているプロセスを終了してから起動する（正常系）。"""
    # 準備
    pane.outcome = pane.safe(verdict="dangerous")
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist, leftover=LEFTOVER)
    # 検証
    assert pane.terminated == [50]
    assert pane.order == ["terminate", "start", "notify"]


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        pytest.param((COUNTDOWN.format(time="1:50"),), 80.0, id="countdown"),
        pytest.param((), 300.0, id="no-countdown"),
    ],
)
def test_judge_dialog_when_limit(pane: _Pane, reason: tuple[str, ...], expected: float) -> None:
    """秒読みの有無で上限を分ける（正常系）。"""
    # 準備
    wait_limits.configure({**wait_limits.resolve({}), "permission_dialog.judge": 300.0})
    pane.outcome = JudgeFailure(reason="時間切れ")
    pane.screens = [screen_of(*bash_rows(COMMAND, reason=reason))]
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(cast("PaneScreen", pane.screens[0])), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.limits == [expected]


def test_judge_dialog_when_timeout(pane: _Pane) -> None:
    """終了を待たずに通知する（正常系）。"""
    # 準備
    notified = threading.Event()
    pane.outcome = JudgeFailure(reason="時間切れ")

    def wait_notice() -> None:
        """通知が送信されるまで、終了を遅らせる。"""
        while not pane.notices and not notified.wait(timeout=0.01):
            pass

    pane.on_terminate = wait_notice
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.order == ["start", "notify", "terminate"]


@pytest.mark.parametrize(
    ("after_key", "key_code", "is_gone", "kinds", "is_recorded"),
    [
        pytest.param(OPEN, 0, False, ["confirmation"], True, id="not-closed"),
        pytest.param(OPEN, 1, False, ["confirmation"], True, id="key-failed"),
        pytest.param(OPEN, 1, True, [], False, id="key-failed-gone"),
        pytest.param(UNREADABLE, 0, True, ["allowed"], False, id="gone-after-key"),
    ],
)
def test_select_yes_when_failed(
    pane: _Pane,
    after_key: PaneScreen | str,
    key_code: int,
    is_gone: bool,  # noqa: FBT001
    kinds: list[str],
    is_recorded: bool,  # noqa: FBT001
) -> None:
    """選択できない場合を分ける（正常系）。"""
    # 準備
    pane.outcome, pane.key_code, pane.is_gone = pane.safe(), key_code, is_gone
    pane.on_key = lambda: pane.screens.__setitem__(slice(None), [after_key])
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    assert pane.keys == ["1"]
    assert [notice[0] for notice in pane.notices] == kinds
    assert (pane.record() is not None) is is_recorded


def test_select_yes_when_recorded(pane: _Pane) -> None:
    """キーより先に記録する（正常系）。"""
    # 準備
    pane.outcome = pane.safe()
    seen: list[DialogRecord | None] = []
    pane.on_key = lambda: seen.append(pane.record())
    # 実行
    dialog_run.judge_dialog(pane.ctx, pane.case(), threading.Event(), load_allowlist=pane.load_allowlist)
    # 検証
    record = seen[0]
    assert record is not None
    assert record.status == "selected"
    assert record.notice is not None
    assert record.notice.finished is False


@pytest.mark.parametrize(
    ("previous", "screen", "count"),
    [
        pytest.param(None, OPEN, 1, id="new"),
        pytest.param("same", OPEN, 1, id="judging"),
        pytest.param(None, UNREADABLE, 1, id="unreadable"),
        pytest.param("same", OTHER, 0, id="changed"),
        pytest.param("other", OPEN, 0, id="replaced"),
    ],
)
def test_request_confirmation(
    pane: _Pane, previous: str | None, screen: PaneScreen | str, count: int
) -> None:
    """記録してから 1 回通知する（正常系）。"""
    # 準備
    case = pane.case()
    written = {"same": _record("judging", case), "other": _record("judging", pane.case(OTHER))}
    for record in filter(None, [written.get(previous or "")]):
        dialog_records.write_dialog_record(pane.root, WORKSPACE, record)
    pane.screens = [screen]
    # 実行
    dialog_run.request_confirmation(
        pane.ctx, case, "理由", previous=None if previous is None else _record("judging", case)
    )
    # 検証
    assert len(pane.notices) == count
    assert pane.statuses == ["confirmation_requested"] * count


def test_request_confirmation_when_closed_after_key(pane: _Pane) -> None:
    """選択の後に閉じていた画面は、許可したことを通知する（正常系）。"""
    # 準備
    case = pane.case()
    selected = _record("selected", case)
    dialog_records.write_dialog_record(pane.root, WORKSPACE, selected)
    pane.screens = [CLOSED]
    # 実行
    dialog_run.request_confirmation(pane.ctx, case, "理由", previous=selected)
    # 検証
    assert [notice[0] for notice in pane.notices] == ["allowed"]
    assert pane.record() is None


@pytest.mark.parametrize(
    ("status", "finished", "terminated", "kinds"),
    [
        pytest.param("judging", False, [50], [], id="judging"),
        pytest.param("selected", False, [], ["allowed"], id="selected"),
        pytest.param("selected", True, [], [], id="selected-finished"),
        pytest.param("confirmation_requested", False, [], [], id="confirmation"),
    ],
)
def test_close_dialog(
    pane: _Pane,
    status: DialogStatus,
    finished: bool,  # noqa: FBT001
    terminated: list[int],
    kinds: list[str],
) -> None:
    """進み具合ごとに後始末する（正常系）。"""
    # 準備
    record = _record(status, pane.case(), finished=finished)
    dialog_records.write_dialog_record(pane.root, WORKSPACE, record)
    # 実行
    dialog_run.close_dialog(pane.ctx, WORKSPACE, record)
    # 検証
    assert pane.terminated == terminated
    assert [notice[0] for notice in pane.notices] == kinds
    assert pane.record() is None


@pytest.mark.parametrize(
    ("status", "has_countdown", "is_sent", "expected"),
    [
        pytest.param("selected", False, True, "allowed", id="selected"),
        pytest.param("confirmation_requested", False, True, "confirmation", id="confirmation"),
        pytest.param("confirmation_requested", True, True, "confirmation_countdown", id="countdown"),
        pytest.param("confirmation_requested", False, False, "confirmation", id="failed"),
    ],
)
def test_send_notice(
    pane: _Pane,
    monkeypatch: pytest.MonkeyPatch,
    status: DialogStatus,
    has_countdown: bool,  # noqa: FBT001
    is_sent: bool,  # noqa: FBT001
    expected: str,
) -> None:
    """種類を選び、終えたことを記録する（正常系）。"""
    # 準備
    record = _record(status, pane.case())
    dialog_records.write_dialog_record(pane.root, WORKSPACE, record)
    kinds: list[object] = []

    def notify_dialog(*args: object, **_kwargs: object) -> bool:
        """種類を記録し、決めた結果を返却する。"""
        kinds.append(args[1])
        return is_sent

    monkeypatch.setattr(notify, "notify_dialog", notify_dialog)
    # 実行
    dialog_run.send_notice(pane.ctx, WORKSPACE, record, has_countdown=has_countdown)
    # 検証
    assert kinds == [expected]
    assert pane.record() == replace(
        record, notice=DialogNotice(operation="操作", reason="理由", finished=True)
    )


@pytest.mark.parametrize(
    ("paths", "reason", "expected"),
    [
        pytest.param(["/a", "/b"], (" │ Dangerous rm",), "コマンドの実行（Dangerous rm） 対象: /a、/b", id="two"),
        pytest.param(
            ["/a", "/b", "/c", "/d", "/e"],
            (" │ Dangerous rm",),
            "コマンドの実行（Dangerous rm） 対象: /a、/b、/c ほか 2 件",
            id="five",
        ),
        pytest.param([], (), "コマンドの実行", id="none"),
    ],
)
def test_describe_operation(pane: _Pane, paths: list[str], reason: tuple[str, ...], expected: str) -> None:
    """通知する範囲のみを含める（正常系）。"""
    # 準備
    observed = pane.case(screen_of(*bash_rows(COMMAND, reason=reason))).observed
    # 実行・検証
    assert dialog_run.describe_operation(observed, paths) == expected


def test_send_yes_when_timeout(pane: _Pane) -> None:
    """tmux の時間切れは、送信できなかったものとする（正常系）。"""

    # 準備
    class _Slow(_Tmux):
        """応答しない tmux。"""

        @override
        def run(
            self, args: list[str], stdin: bytes | None = None, *, timeout: float | None = None
        ) -> tuple[int, str]:
            """時間切れにする。"""
            raise subprocess.TimeoutExpired(args, timeout or 0)

    pane.ctx.tmux = _Slow(pane)
    # 実行・検証
    assert dialog_run._send_yes(pane.ctx, pane.case()) is False
