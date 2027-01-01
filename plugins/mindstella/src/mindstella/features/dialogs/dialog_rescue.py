"""見回りごとに、確認画面と記録から次の動作を決め、判断・通知・後始末のスレッドを始める。"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING

from mindstella.features.dialogs import ask_rules, dialog_judge, dialog_run
from mindstella.features.dialogs.dialog_guard import GuardScope, confirmation_reason
from mindstella.features.dialogs.dialog_records import read_dialog_record
from mindstella.features.dialogs.dialog_run import DialogCase, DialogRun, observe_dialog
from mindstella.features.dialogs.dialog_screen import parse_dialog
from mindstella.integrations.claude_code import claude_pane
from mindstella.integrations.claude_code.claude_pane import InputTarget
from mindstella.shared import wait_limits

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable

    from mindstella.features.dialogs.dialog_allowance import LoadAllowlist
    from mindstella.features.dialogs.dialog_records import DialogId, DialogRecord
    from mindstella.features.dialogs.dialog_run import ObservedDialog
    from mindstella.features.dialogs.types import DialogContext
    from mindstella.integrations.claude_code.claude_screen import PaneScreen
    from mindstella.shared.state import SessionState

# 端末の全ての利用者が使用する一時フォルダ
_SHARED_TEMP_DIR = Path(os.sep, "tmp")

# 前の常駐サーバーが選択した画面が、開いたままの場合の理由
_NOT_CLOSED_REASON = "「Yes」を選択しても画面が閉じない"


class DialogRescuer:
    """見回りの間で引き継ぐ時刻と実行中の処理を持ち、1 回分の動作を決める。見回りのスレッドだけが使用する。"""

    def __init__(
        self,
        ctx: DialogContext,
        *,
        load_allowlist: LoadAllowlist,
        clock: Callable[[], float] = time.monotonic,
        home: Path | None = None,
    ) -> None:
        """常駐サーバーの文脈・許可の一覧を読み込む関数・時計を受ける。"""
        self._ctx = ctx
        self._load_allowlist = load_allowlist
        self._clock = clock
        self._home = home or Path.home()
        # ワークスペースの ID → 確認画面と、最初に見つけた時刻
        self._first_seen: dict[str, tuple[DialogId, float]] = {}
        # ワークスペースの ID → 前回の見回りで確認した画面
        self._observed: dict[str, ObservedDialog] = {}
        # ワークスペースの ID → 最後に始めた処理
        self._runs: dict[str, DialogRun] = {}

    def handle(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen | None
    ) -> bool:
        """画面と記録から動作を決めて始め、許可の確認画面が開いているかを返却する。待たずに戻る。"""
        # 画面を参照できない: 閉じたかを判定できない
        if screen is None:
            return False
        target = _target_of(current, folder)
        observed = observe_dialog(
            screen, target, current.claude_session_id, previous=self._observed.get(workspace_id)
        )
        # 記録より先に参照する: 逆の順では、参照する間に終わった処理の記録で判定し、同じ通知を繰り返す
        run = self._running(workspace_id)
        record = read_dialog_record(self._ctx.state_root, workspace_id)
        if observed is None:
            self._forget(workspace_id)
            self._settle(workspace_id, run, record)
            return False
        self._observed[workspace_id] = observed
        case = DialogCase(
            workspace_id=workspace_id,
            folder=folder,
            current=current,
            target=target,
            observed=observed,
            scope=GuardScope(workspace=folder, home=self._home, temp_folders=_temp_folders()),
        )
        self._advance(case, run, record)
        return True

    def close(self, workspace_id: str) -> None:
        """見回る対象でないワークスペースに残っている記録と実行中の処理を、画面が閉じた場合と同じく扱う。"""
        self._forget(workspace_id)
        run = self._running(workspace_id)
        self._settle(workspace_id, run, read_dialog_record(self._ctx.state_root, workspace_id))

    def _advance(self, case: DialogCase, run: DialogRun | None, record: DialogRecord | None) -> None:
        """開いている確認画面について、実行中の処理か記録から続けるか、判断を始める。"""
        workspace_id, dialog = case.workspace_id, case.observed.id
        if run is not None:
            # 同じ画面の処理が続いているか、選択の後の確認と通知をしている
            if run.dialog == dialog or _is_finishing(record):
                return
            run.cancel()
            record = None
        is_same = record is not None and (record.session, record.dialog) == (case.current.session, dialog)
        if record is not None and not is_same:
            self._settle(workspace_id, None, record)
            record = None
        if record is not None and record.status != "judging":
            self._resume(case, record)
        # 判断の途中に再起動した画面は、待たずにやり直す
        elif record is not None or self._is_due(case):
            self._decide(case, record)

    def _resume(self, case: DialogCase, record: DialogRecord) -> None:
        """常駐サーバーの再起動の前に選択したか、確認を求めた画面について、終えていない処理を続ける。"""
        ctx, workspace_id = self._ctx, case.workspace_id
        if record.status == "selected":
            self._begin(
                workspace_id,
                record.dialog,
                lambda _cancelled: dialog_run.request_confirmation(ctx, case, _NOT_CLOSED_REASON),
            )
        elif record.notice is not None and not record.notice.finished:
            has_countdown = case.observed.dialog.has_countdown
            self._begin(
                workspace_id,
                record.dialog,
                lambda _cancelled: dialog_run.send_notice(
                    ctx, workspace_id, record, has_countdown=has_countdown
                ),
            )

    def _decide(self, case: DialogCase, record: DialogRecord | None) -> None:
        """必ず利用者に確認する操作なら確認を求め、ほかの操作は救助エージェントに判断させる。"""
        ctx, leftover = self._ctx, None if record is None else record.judge
        files = ask_rules.ask_setting_files(case.target.config_dir, case.folder)
        reason = confirmation_reason(case.observed.dialog, case.observed.calls, case.scope, files)

        def judge(cancelled: threading.Event) -> None:
            """救助エージェントに判断させる。"""
            dialog_run.judge_dialog(
                ctx, case, cancelled, load_allowlist=self._load_allowlist, leftover=leftover
            )

        def confirm(_cancelled: threading.Event) -> None:
            """残っている救助エージェントを終了し、利用者に確認を求める。"""
            if leftover is not None:
                dialog_judge.terminate_judge(leftover, started_at=ctx.proc.started_at)
            dialog_run.request_confirmation(ctx, case, reason or "")

        self._begin(case.workspace_id, case.observed.id, judge if reason is None else confirm)

    def _settle(self, workspace_id: str, run: DialogRun | None, record: DialogRecord | None) -> None:
        """閉じた画面の処理を取り消すか、残っている記録の後始末を始める。"""
        if run is not None:
            if not _is_finishing(record):
                run.cancel()
        elif record is not None:
            self._begin(
                workspace_id,
                record.dialog,
                lambda _cancelled: dialog_run.close_dialog(self._ctx, workspace_id, record),
            )

    def _is_due(self, case: DialogCase) -> bool:
        """判断を始める時点に達したかを返却する。画面が変わったら測定し直す。"""
        now = self._clock()
        dialog, since = self._first_seen.get(case.workspace_id, (None, now))
        if dialog != case.observed.id:
            since = now
            self._first_seen[case.workspace_id] = (case.observed.id, now)
        # 自動で拒否される前に、判断を終える
        if case.observed.dialog.has_countdown:
            return True
        return now - since >= wait_limits.sec("permission_dialog.unanswered")

    def _running(self, workspace_id: str) -> DialogRun | None:
        """実行中の処理を返却する。終わっていれば None。"""
        run = self._runs.get(workspace_id)
        return run if run is not None and run.is_running() else None

    def _begin(
        self, workspace_id: str, dialog: DialogId, work: Callable[[threading.Event], None]
    ) -> None:
        """実行中の処理があれば、終わった後に実行する処理として始める。"""
        run = DialogRun(dialog, work, after=self._running(workspace_id))
        self._runs[workspace_id] = run
        run.start()

    def _forget(self, workspace_id: str) -> None:
        """確認画面の時刻と、前回確認した画面を削除する。"""
        self._first_seen.pop(workspace_id, None)
        self._observed.pop(workspace_id, None)


def is_confirmation_requested(root: Path, workspace_id: str, current: SessionState, screen: PaneScreen) -> bool:
    """許可の確認画面が開いていて、利用者の確認が必要と判断した記録が、そのセッションにあるかを返却する。"""
    if parse_dialog(screen) is None:
        return False
    record = read_dialog_record(root, workspace_id)
    return record is not None and (record.session, record.status) == (current.session, "confirmation_requested")


def _is_finishing(record: DialogRecord | None) -> bool:
    """実行中の処理が、選択の後の確認・通知・記録の削除のどれかをしているか。"""
    return record is None or record.status == "selected"


def _target_of(current: SessionState, folder: Path) -> InputTarget:
    """`session.json` の値から、ペインと会話の記録の場所を作る。"""
    config_dir = current.claude_config_dir
    return InputTarget(
        socket=current.socket or claude_pane.default_socket(),
        pane=current.pane or "",
        config_dir=Path(config_dir) if config_dir else claude_pane.DEFAULT_CONFIG_DIR,
        cwd=folder.resolve(),
        claude_pid=current.pid or 0,
        claude_started_at=current.pid_started_at or "",
    )


def _temp_folders() -> tuple[Path, ...]:
    """端末の一時フォルダと、常駐サーバーの環境の一時フォルダを、重なりを除いて返却する。"""
    return tuple(dict.fromkeys((_SHARED_TEMP_DIR, Path(tempfile.gettempdir()))))
