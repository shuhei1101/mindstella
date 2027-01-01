"""dialog_rescue.py（見回りごとの、確認画面への対応の決定）の単体テスト。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

import pytest

from allowlist_helpers import valid
from context_fixtures import FakeContext
from dialog_helpers import COUNTDOWN, bash_rows, dialog_of, screen_of
from mindstella.features.dialogs import dialog_records, dialog_rescue, dialog_run
from mindstella.features.dialogs.dialog_records import (
    DialogId,
    DialogNotice,
    DialogRecord,
    JudgeProcess,
)
from mindstella.features.dialogs.dialog_rescue import DialogRescuer
from mindstella.features.dialogs.dialog_run import ObservedDialog
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.shared import state
from mindstella.shared.state import SessionState
from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import Allowlist
    from mindstella.features.dialogs.dialog_records import DialogStatus
    from mindstella.integrations.claude_code.claude_screen import PaneScreen

WORKSPACE = "mindstella-家計簿-3f2a9c"
CURRENT = SessionState(session="S-1", status="running", started_at="t", claude_session_id="c1")
SCREEN = screen_of("画面")
LEFTOVER = JudgeProcess(pid=50, pid_started_at="t50")


def _observed(command: str = "rm -f a", *, countdown: bool = False) -> ObservedDialog:
    """確認した画面を作る。"""
    dialog = dialog_of(bash_rows(command, reason=(COUNTDOWN.format(time="1:50"),) * countdown))
    return ObservedDialog(
        dialog=dialog,
        calls=(),
        id=DialogId(fingerprint=dialog.fingerprint, tool_use_ids=("t1",)),
        signature=(),
    )


FIRST = _observed()
COUNTED = _observed(countdown=True)
OTHER = _observed("rm -f b")
OTHER_COUNTED = _observed("rm -f b", countdown=True)


class _Run:
    """スレッドを始めずに、始めた処理を記録する偽の処理。"""

    started: list[_Run]

    def __init__(self, dialog: DialogId, work: Callable[[object], None], *, after: _Run | None = None) -> None:
        """処理を受け取る。"""
        self.dialog, self.work, self.after = dialog, work, after
        self.is_active, self.cancelled = False, False

    def start(self) -> None:
        """実行中にする。"""
        self.is_active = True
        _Run.started.append(self)

    def is_running(self) -> bool:
        """実行中か。"""
        return self.is_active

    def cancel(self) -> None:
        """取り消されたことを記録する。"""
        self.cancelled = True


@dataclass
class _Rescue:
    """画面と時刻を決めて見回り、始めた処理の種類を記録する。"""

    root: Path
    now: float = 0.0
    observed: ObservedDialog | None = FIRST
    reason: str | None = None
    works: list[tuple[str, object]] = field(default_factory=list)
    # 判断に指定された、許可の一覧を読み込む関数
    loaders: list[object] = field(default_factory=list)

    def __post_init__(self) -> None:
        """確認画面への対応を作る。"""
        targets = InputTargets()
        targets.responses = ResponseTracker(stall_timeout=70.0, clock=lambda: self.now)
        ctx = FakeContext(state_root=self.root, input_targets=targets)
        self.rescuer = DialogRescuer(
            ctx, load_allowlist=self.load_allowlist, clock=lambda: self.now, home=self.root / "home"
        )

    def load_allowlist(self) -> Allowlist:
        """空の許可の一覧を返却する。"""
        return valid()

    def handle(self, observed: ObservedDialog | None, now: float = 0.0) -> bool:
        """画面と時刻を決めて、1 回見回る。"""
        self.observed, self.now = observed, now
        return self.rescuer.handle(WORKSPACE, self.root, CURRENT, SCREEN)

    def write(
        self,
        status: DialogStatus,
        observed: ObservedDialog = FIRST,
        *,
        session: str = "S-1",
        finished: bool = False,
    ) -> DialogRecord:
        """確認画面の記録を書き込む。"""
        notice = DialogNotice(operation="操作", reason="理由", finished=finished)
        record = DialogRecord(
            session=session,
            dialog=observed.id,
            status=status,
            judge=LEFTOVER if status == "judging" else None,
            notice=None if status == "judging" else notice,
        )
        dialog_records.write_dialog_record(self.root, WORKSPACE, record)
        return record

    def delete(self) -> None:
        """確認画面の記録を削除する。"""
        state.update_permission_dialog(self.root, WORKSPACE, lambda _data: None)

    def kinds(self) -> list[str]:
        """始めた処理を実行し、呼ばれた関数の名前を返却する。"""
        for run in _Run.started:
            run.work(None)
        return [name for name, _ in self.works]


@pytest.fixture
def rescue(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Rescue:
    """処理を始めずに記録する、確認画面への対応。"""
    _Run.started = []
    set_waits(monkeypatch, {"permission_dialog.unanswered": 30.0})
    prepared = _Rescue(root=tmp_path)
    prepared.write("judging")
    prepared.delete()

    def observe(_screen: PaneScreen, *_args: object, **_kwargs: object) -> ObservedDialog | None:
        """決めた画面を返却する。"""
        return prepared.observed

    def reason(*_args: object) -> str | None:
        """必ず確認する理由を返却する。"""
        return prepared.reason

    def recorder(name: str) -> Callable[..., None]:
        """呼ばれたことを記録する関数を作る。"""

        def called(*args: object, **kwargs: object) -> None:
            """引数のうち、残っているプロセスを記録する。"""
            del args
            prepared.works.append((name, kwargs.get("leftover")))
            prepared.loaders += filter(None, [kwargs.get("load_allowlist")])

        return called

    monkeypatch.setattr(dialog_rescue, "observe_dialog", observe)
    monkeypatch.setattr(dialog_rescue, "confirmation_reason", reason)
    monkeypatch.setattr(dialog_rescue, "DialogRun", _Run)
    for name in ("judge_dialog", "request_confirmation", "send_notice", "close_dialog"):
        monkeypatch.setattr(dialog_run, name, recorder(name))
    monkeypatch.setattr(dialog_rescue.dialog_judge, "terminate_judge", recorder("terminate_judge"))
    return prepared


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        pytest.param([(0.0, COUNTED)], ["judge_dialog"], id="countdown"),
        pytest.param([(0.0, FIRST), (29.0, FIRST)], [], id="before"),
        pytest.param([(0.0, FIRST), (30.0, FIRST)], ["judge_dialog"], id="after"),
        pytest.param([(0.0, FIRST), (20.0, OTHER), (49.0, OTHER)], [], id="changed"),
        pytest.param([(0.0, FIRST), (20.0, OTHER), (50.0, OTHER)], ["judge_dialog"], id="changed-after"),
    ],
)
def test_handle_when_due(
    rescue: _Rescue, steps: list[tuple[float, ObservedDialog]], expected: list[str]
) -> None:
    """判断を始める時点を分ける（正常系）。"""
    # 実行
    results = [rescue.handle(observed, now) for now, observed in steps]
    # 検証
    assert all(results)
    assert rescue.kinds() == expected
    assert rescue.loaders == [rescue.load_allowlist] * len(expected)


@pytest.mark.parametrize(
    ("observed", "status", "is_cancelled", "count"),
    [
        pytest.param(COUNTED, "judging", False, 1, id="same"),
        pytest.param(None, "selected", False, 1, id="closed-selected"),
        pytest.param(None, None, False, 1, id="closed-no-record"),
        pytest.param(None, "judging", True, 1, id="closed-judging"),
        pytest.param(OTHER_COUNTED, "judging", True, 2, id="other-judging"),
        pytest.param(OTHER_COUNTED, "selected", False, 1, id="other-selected"),
    ],
)
def test_handle_when_running(
    rescue: _Rescue,
    observed: ObservedDialog | None,
    status: DialogStatus | None,
    is_cancelled: bool,  # noqa: FBT001
    count: int,
) -> None:
    """実行中の処理と重ねない（正常系）。"""
    # 準備
    rescue.handle(COUNTED)
    first = _Run.started[0]
    if status is not None:
        rescue.write(status, COUNTED)
    # 実行
    result = rescue.handle(observed, 30.0)
    # 検証
    assert result is (observed is not None)
    assert first.cancelled is is_cancelled
    assert len(_Run.started) == count
    assert all(run.after is first for run in _Run.started[1:])


@pytest.mark.parametrize(
    ("status", "finished", "session", "observed", "expected"),
    [
        pytest.param("judging", False, "S-1", FIRST, [("judge_dialog", LEFTOVER)], id="judging"),
        pytest.param("selected", False, "S-1", FIRST, [("request_confirmation", None)], id="selected"),
        pytest.param("confirmation_requested", False, "S-1", FIRST, [("send_notice", None)], id="unsent"),
        pytest.param("confirmation_requested", True, "S-1", FIRST, [], id="sent"),
        pytest.param("judging", False, "S-1", None, [("close_dialog", None)], id="closed"),
        pytest.param("judging", False, "S-0", FIRST, [("close_dialog", None)], id="other-session"),
    ],
)
def test_handle_when_recorded(
    rescue: _Rescue,
    status: DialogStatus,
    finished: bool,  # noqa: FBT001
    session: str,
    observed: ObservedDialog | None,
    expected: list[tuple[str, object]],
) -> None:
    """再起動の後に、記録から続ける（正常系）。"""
    # 準備
    rescue.write(status, session=session, finished=finished)
    # 実行
    rescue.handle(observed)
    rescue.kinds()
    # 検証
    assert rescue.works == expected


@pytest.mark.parametrize(
    ("has_leftover", "expected"),
    [
        pytest.param(False, ["request_confirmation"], id="new"),
        pytest.param(True, ["terminate_judge", "request_confirmation"], id="leftover"),
    ],
)
def test_handle_when_confirmation_required(
    rescue: _Rescue, has_leftover: bool, expected: list[str]  # noqa: FBT001
) -> None:
    """必ず確認する操作では救助エージェントを起動しない（正常系）。"""
    # 準備
    rescue.reason = "重要なパスの削除のため"
    for observed in [COUNTED] * has_leftover:
        rescue.write("judging", observed)
    # 実行
    rescue.handle(COUNTED)
    # 検証
    assert rescue.kinds() == expected


def test_handle_when_not_dialog(rescue: _Rescue) -> None:
    """確認画面でなければ何もしない（正常系）。"""
    # 準備
    is_open = rescue.handle(None)
    record = rescue.write("judging")
    # 実行（画面を参照できない）
    result = rescue.rescuer.handle(WORKSPACE, rescue.root, CURRENT, None)
    # 検証
    assert (is_open, result) == (False, False)
    assert _Run.started == []
    assert dialog_records.read_dialog_record(rescue.root, WORKSPACE) == record


def test_handle_when_finished_while_reading(rescue: _Rescue, monkeypatch: pytest.MonkeyPatch) -> None:
    """参照の間に終わった処理の通知を繰り返さない（正常系）。"""
    # 準備
    rescue.handle(COUNTED)
    run = _Run.started[0]
    rescue.write("selected", COUNTED)
    read = dialog_records.read_dialog_record

    def finish_and_read(root: Path, workspace_id: str) -> DialogRecord | None:
        """記録を参照する直前に、処理が通知を終えて記録を削除する。"""
        rescue.delete()
        run.is_active = False
        return read(root, workspace_id)

    monkeypatch.setattr(dialog_rescue, "read_dialog_record", finish_and_read)
    # 実行
    rescue.handle(None, 30.0)
    # 検証
    assert _Run.started == [run]


@pytest.mark.parametrize(
    ("status", "is_running", "is_cancelled", "expected"),
    [
        pytest.param(None, False, False, [], id="nothing"),
        pytest.param("judging", False, False, ["close_dialog"], id="recorded"),
        pytest.param("judging", True, True, ["judge_dialog"], id="judging"),
        pytest.param("selected", True, False, ["judge_dialog"], id="selected"),
    ],
)
def test_close(
    rescue: _Rescue,
    status: DialogStatus | None,
    is_running: bool,  # noqa: FBT001
    is_cancelled: bool,  # noqa: FBT001
    expected: list[str],
) -> None:
    """残っている記録を処理する（正常系）。"""
    # 準備
    for observed in [COUNTED] * is_running:
        rescue.handle(observed)
    if status is not None:
        rescue.write(status, COUNTED)
    # 実行
    rescue.rescuer.close(WORKSPACE)
    # 検証
    assert [run.cancelled for run in _Run.started if run.cancelled] == [True] * is_cancelled
    assert rescue.kinds() == expected


def test_target_of(tmp_path: Path) -> None:
    """設定のフォルダとソケットが無ければ、既定の場所にする（正常系）。"""
    # 準備
    current = replace(CURRENT, claude_config_dir="/config", socket="/s", pane="%3")
    # 実行
    given = dialog_rescue._target_of(current, tmp_path)
    default = dialog_rescue._target_of(CURRENT, tmp_path)
    # 検証
    assert (str(given.config_dir), given.socket, given.pane) == ("/config", "/s", "%3")
    assert default.config_dir.name == ".claude"
    assert default.socket.endswith("/default")


@pytest.mark.parametrize(
    ("screen", "session", "status", "expected"),
    [
        pytest.param(
            screen_of(*bash_rows("rm -f a")), "S-1", "confirmation_requested", True, id="requested"
        ),
        pytest.param(screen_of(*bash_rows("rm -f a")), "S-1", "judging", False, id="judging"),
        pytest.param(
            screen_of(*bash_rows("rm -f a")),
            "S-2",
            "confirmation_requested",
            False,
            id="other_session",
        ),
        pytest.param(SCREEN, "S-1", "confirmation_requested", False, id="closed"),
    ],
)
def test_is_confirmation_requested(
    tmp_path: Path, screen: PaneScreen, session: str, status: DialogStatus, *, expected: bool
) -> None:
    """確認画面が開いていて、利用者へ確認を求めた場合のみ真にする（正常系）。"""
    # 準備
    dialog_records.write_dialog_record(
        tmp_path,
        WORKSPACE,
        DialogRecord(
            session=session, dialog=DialogId(fingerprint="f", tool_use_ids=("t1",)), status=status
        ),
    )
    # 実行
    result = dialog_rescue.is_confirmation_requested(tmp_path, WORKSPACE, CURRENT, screen)
    # 検証
    assert result is expected


def test_is_confirmation_requested_when_no_record(tmp_path: Path) -> None:
    """記録が無ければ偽（正常系）。"""
    # 実行・検証
    screen = screen_of(*bash_rows("rm -f a"))
    assert dialog_rescue.is_confirmation_requested(tmp_path, WORKSPACE, CURRENT, screen) is False
