"""確認画面 1 つについての判断・選択・通知・後始末を、見回りとは別のスレッドで実行する。

どの処理を始めるかは決めない。
"""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.features.claude_input import claude_input
from mindstella.features.dialogs import dialog_judge, tool_calls
from mindstella.features.dialogs.dialog_allowance import (
    confirmation_notice,
    judgement_rejection,
    matched_notice,
    notice_lines,
)
from mindstella.features.dialogs.dialog_guard import find_targets
from mindstella.features.dialogs.dialog_judge import JudgeFailure, JudgeMaterials
from mindstella.features.dialogs.dialog_records import (
    DialogId,
    DialogNotice,
    DialogRecord,
    JudgeProcess,
    change_dialog_record,
    read_dialog_record,
    write_dialog_record,
)
from mindstella.features.dialogs.dialog_screen import parse_dialog
from mindstella.features.sessions import sessions
from mindstella.integrations import notify
from mindstella.shared import wait_limits
from mindstella.shared.home_settings import allowlist_path

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from mindstella.features.claude_input.claude_input import InputTarget
    from mindstella.features.claude_input.claude_screen import PaneScreen
    from mindstella.features.dialogs.dialog_allowance import AllowlistView, LoadAllowlist
    from mindstella.features.dialogs.dialog_guard import GuardScope
    from mindstella.features.dialogs.dialog_judge import Judgement
    from mindstella.features.dialogs.dialog_records import AllowlistNotice
    from mindstella.features.dialogs.dialog_screen import DialogTool, PermissionDialog
    from mindstella.features.dialogs.tool_calls import ToolCall, TranscriptSignature
    from mindstella.shared.server_context import ResidentContext
    from mindstella.shared.state import SessionState

logger = logging.getLogger("mindstella.dialog_run")

# 自動の拒否の秒読みがある画面で判断を待つ上限の秒数（設定値がこれより長い場合に使用する）
COUNTDOWN_JUDGE_LIMIT_SEC = 80.0

# 「Yes」を選択するキー
_YES_KEY = "1"

# 画面が閉じたかを確認する間隔の秒数
_CLOSE_POLL_SEC = 0.5

# 許可の一覧を読み込む処理で、想定していない例外が発生した場合の、確認を求める理由
_ALLOWLIST_FAILED = "許可の一覧を読み込む処理でエラーが発生した"

# 通知に並べる対象のパスの件数
_SHOWN_PATHS = 3

# ツールの種類ごとの通知の文言
_TOOL_LABELS: dict[DialogTool, str] = {
    "Bash": "コマンドの実行",
    "Write": "ファイルの作成",
    "Edit": "ファイルの編集",
    "Read": "ファイルの読み取り",
    "mcp": "MCP のツールの実行",
}

# 判断を始めた時点の画面との比較
type _Look = Literal["same", "changed", "unreadable"]


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedDialog:
    """確認画面と、一致した呼び出し。"""

    dialog: PermissionDialog
    calls: tuple[ToolCall, ...]
    id: DialogId
    # 呼び出しを求めた時点の会話の記録の値
    signature: TranscriptSignature


@dataclass(frozen=True, slots=True, kw_only=True)
class DialogCase:
    """対応する確認画面の、判断を始めた時点の値。"""

    workspace_id: str
    folder: Path
    current: SessionState
    target: InputTarget
    observed: ObservedDialog
    scope: GuardScope


class DialogRun:
    """確認画面 1 つについての処理を実行する daemon のスレッドと、取り消しの合図を持つ。"""

    def __init__(
        self, dialog: DialogId, work: Callable[[threading.Event], None], *, after: DialogRun | None = None
    ) -> None:
        """処理と、先に終わるのを待つ処理を受ける。"""
        self.dialog = dialog
        self._work = work
        self._after = after
        self._cancelled = threading.Event()
        self._thread = threading.Thread(target=self._run, name="mindstella-dialog", daemon=True)

    def start(self) -> None:
        """スレッドを始める。"""
        self._thread.start()

    def is_running(self) -> bool:
        """前の処理を待つ間を含め、スレッドが動作中かを返却する。"""
        return self._thread.is_alive()

    def cancel(self) -> None:
        """取り消しの合図を立てる。待たずに戻る。通知の送信は取り消さない。"""
        self._cancelled.set()

    def _run(self) -> None:
        """前の処理が終わってから、取り消されていなければ処理を実行する。"""
        if self._after is not None:
            self._after._thread.join()
            self._after = None
        if self._cancelled.is_set():
            return
        try:
            self._work(self._cancelled)
        except Exception:
            logger.exception("mindstella.dialog_run.failed")


def observe_dialog(
    screen: PaneScreen,
    target: InputTarget,
    claude_session_id: str | None,
    *,
    previous: ObservedDialog | None = None,
) -> ObservedDialog | None:
    """画面が許可の確認画面なら、一致する呼び出しと識別を求める。会話の記録が前回と同じなら、前回の呼び出しを使用する。"""
    dialog = parse_dialog(screen)
    if dialog is None:
        return None
    files = tool_calls.transcript_files(target, claude_session_id) if claude_session_id else ()
    # 読み込む前に求める: 読み込みの途中の追記を、次の確認で反映する
    signature = tool_calls.transcript_signature(files)
    if (
        previous is not None
        and previous.signature == signature
        and previous.dialog.fingerprint == dialog.fingerprint
    ):
        calls = previous.calls
    else:
        calls = tool_calls.find_matching_calls(dialog, files)
    ids = tuple(call.id for call in calls)
    return ObservedDialog(
        dialog=dialog,
        calls=calls,
        id=DialogId(fingerprint=dialog.fingerprint, tool_use_ids=ids),
        signature=signature,
    )


def judge_dialog(
    ctx: ResidentContext,
    case: DialogCase,
    cancelled: threading.Event,
    *,
    load_allowlist: LoadAllowlist,
    leftover: JudgeProcess | None = None,
) -> None:
    """救助エージェントに判断させ、許可する条件を満たせば「Yes」を選択し、満たさなければ確認を求める。"""
    # 前の常駐サーバーが起動したプロセス: 終わるのを待ってからやり直す
    if leftover is not None:
        dialog_judge.terminate_judge(leftover, started_at=ctx.proc.started_at)
    record = DialogRecord(session=case.current.session, dialog=case.observed.id, status="judging")
    if _look(case) == "changed":
        change_dialog_record(ctx.state_root, case.workspace_id, record, None)
        return
    write_dialog_record(ctx.state_root, case.workspace_id, record)
    allowlist = _read_allowlist(case, load_allowlist)
    # 読み込めない: 判断を取得できないものとして扱う
    if allowlist is None:
        request_confirmation(ctx, case, _ALLOWLIST_FAILED, previous=record)
        return
    stopping: list[threading.Thread] = []
    # フォルダは、プロセスの終了を待った後に削除する
    with tempfile.TemporaryDirectory(prefix="mindstella-judge-", ignore_cleanup_errors=True) as folder:
        try:
            outcome = _ask_judge(ctx, case, record, allowlist, Path(folder), cancelled, stopping)
        except Exception:
            # 想定していない例外: 判断を取得できないものとして扱う
            logger.exception(
                "mindstella.dialog_run.judge_failed", extra={"workspace_id": case.workspace_id}
            )
            outcome = JudgeFailure(reason="安全かの判断の処理でエラーが発生した")
        try:
            _apply_outcome(ctx, case, record, outcome, cancelled, given=allowlist, load_allowlist=load_allowlist)
        finally:
            for thread in stopping:
                thread.join()


def request_confirmation(
    ctx: ResidentContext,
    case: DialogCase,
    reason: str,
    *,
    allowlist: AllowlistNotice | None = None,
    previous: DialogRecord | None = None,
) -> None:
    """`confirmation_requested` を書き込んでから、利用者に確認を求める通知を送信する。"""
    root, workspace_id = ctx.state_root, case.workspace_id
    record = DialogRecord(
        session=case.current.session,
        dialog=case.observed.id,
        status="confirmation_requested",
        notice=_notice(case, reason, (), allowlist),
    )
    # 画面が変わった: 確認を求める対象が無い
    if _look(case) == "changed":
        latest = read_dialog_record(root, workspace_id)
        # 選択の後に閉じた画面は、許可したことを通知する
        if latest is not None and (latest.session, latest.dialog) == (record.session, record.dialog):
            close_dialog(ctx, workspace_id, latest)
        return
    if previous is None:
        write_dialog_record(root, workspace_id, record)
    elif not change_dialog_record(root, workspace_id, previous, record):
        return
    send_notice(ctx, workspace_id, record, has_countdown=case.observed.dialog.has_countdown)


def close_dialog(ctx: ResidentContext, workspace_id: str, record: DialogRecord) -> None:
    """残っているプロセスを終了し、送信していない許可の通知を送信して、記録を削除する。"""
    if record.judge is not None:
        dialog_judge.terminate_judge(record.judge, started_at=ctx.proc.started_at)
    if record.status == "selected" and record.notice is not None and not record.notice.finished:
        send_notice(ctx, workspace_id, record)
    change_dialog_record(ctx.state_root, workspace_id, record, None)


def send_notice(
    ctx: ResidentContext, workspace_id: str, record: DialogRecord, *, has_countdown: bool = False
) -> None:
    """記録の通知を送信し、成功したかによらず、送信を終えたことを記録する。"""
    notice = record.notice
    if notice is None:
        return
    kind: notify.DialogNoticeKind = "allowed"
    if record.status != "selected":
        kind = "confirmation_countdown" if has_countdown else "confirmation"
    notify.notify_dialog(
        workspace_id,
        kind,
        notice.operation,
        notice.reason,
        lambda: sessions.describe_workspace(ctx, workspace_id),
        extra_lines=notice_lines(notice.allowlist, allowlist_path(os.environ)),
    )
    finished = replace(record, notice=replace(notice, finished=True))
    change_dialog_record(ctx.state_root, workspace_id, record, finished)


def describe_operation(observed: ObservedDialog, paths: Sequence[str]) -> str:
    """通知に使用する、ツールの種類・確認画面の理由・対象のファイルのパスを返却する。"""
    tool = observed.dialog.tool
    # 見出しの無い画面: 1 件に特定した呼び出しから求める
    if tool is None and len(observed.calls) == 1:
        tool = "Bash" if observed.calls[0].name == "Bash" else "mcp"
    label = "ツールの使用" if tool is None else _TOOL_LABELS[tool]
    reason = f"（{observed.dialog.reason}）" if observed.dialog.reason else ""
    if not paths:
        return f"{label}{reason}"
    rest = f" ほか {len(paths) - _SHOWN_PATHS} 件" if len(paths) > _SHOWN_PATHS else ""
    return f"{label}{reason} 対象: {'、'.join(paths[:_SHOWN_PATHS])}{rest}"


def _read_allowlist(case: DialogCase, load_allowlist: LoadAllowlist) -> AllowlistView | None:
    """許可の一覧を読み込む。想定していない例外は記録し、None を返却する。"""
    try:
        return load_allowlist()
    except Exception:
        logger.exception(
            "mindstella.dialog_run.allowlist_failed", extra={"workspace_id": case.workspace_id}
        )
        return None


def _ask_judge(
    ctx: ResidentContext,
    case: DialogCase,
    record: DialogRecord,
    allowlist: AllowlistView,
    folder: Path,
    cancelled: threading.Event,
    stopping: list[threading.Thread],
) -> Judgement | JudgeFailure | None:
    """救助エージェントを起動して結果を待つ。取り消されたか、記録が別の画面に変わっていれば None。

    終了していないプロセスは、別のスレッドで終了し始め、`stopping` に加える。
    """
    call = case.observed.calls[0]
    targets = find_targets(call, home=case.scope.home)
    request = dialog_judge.render_request(
        JudgeMaterials(
            call=call,
            dialog_reason=case.observed.dialog.reason,
            workspace=case.scope.workspace,
            temp_folders=case.scope.temp_folders,
            targets_resolved=targets.resolved,
            existing_files=dialog_judge.list_existing_files(targets),
            allowed_operations=tuple(allowlist.operations),
        )
    )
    # 項目が無いか、書式が誤っている: 一覧が無い場合と同じ依頼にする
    has_allowlist = bool(allowlist.operations)
    process = dialog_judge.start_judge(
        folder, config_dir=case.target.config_dir, has_allowlist=has_allowlist
    )
    if isinstance(process, JudgeFailure):
        return process
    judge = JudgeProcess(pid=process.pid, pid_started_at=ctx.proc.started_at(process.pid) or "")

    def stop() -> None:
        """プロセスを終了し、標準入出力を閉じる。"""
        dialog_judge.terminate_judge(judge, started_at=ctx.proc.started_at, reap=process.poll)
        for stream in (process.stdin, process.stdout):
            with contextlib.suppress(OSError):
                if stream is not None:
                    stream.close()

    try:
        judging = replace(record, judge=judge)
        if not change_dialog_record(ctx.state_root, case.workspace_id, record, judging):
            return None
        limit = wait_limits.sec("permission_dialog.judge")
        if case.observed.dialog.has_countdown:
            limit = min(limit, COUNTDOWN_JUDGE_LIMIT_SEC)
        return dialog_judge.wait_judgement(
            process, request, cancelled=cancelled, limit=limit, has_allowlist=has_allowlist
        )
    finally:
        if process.poll() is None:
            thread = threading.Thread(target=stop, name="mindstella-judge-stop", daemon=True)
            thread.start()
            stopping.append(thread)


def _apply_outcome(
    ctx: ResidentContext,
    case: DialogCase,
    record: DialogRecord,
    outcome: Judgement | JudgeFailure | None,
    cancelled: threading.Event,
    *,
    given: AllowlistView,
    load_allowlist: LoadAllowlist,
) -> None:
    """判断の結果のとおりに、選択するか、確認を求めるか、記録を削除する。"""
    # 取り消された: 画面が閉じている
    if outcome is None:
        change_dialog_record(ctx.state_root, case.workspace_id, record, None)
        return
    if isinstance(outcome, JudgeFailure):
        request_confirmation(ctx, case, outcome.reason, previous=record)
        return
    current = given
    # 判断の途中に削除された項目で許可しないように、読み込み直した一覧と照合する
    if outcome.verdict == "safe" and outcome.allowed:
        reloaded = _read_allowlist(case, load_allowlist)
        if reloaded is None:
            request_confirmation(ctx, case, _ALLOWLIST_FAILED, previous=record)
            return
        current = reloaded
    refused = _refusal_reason(case, outcome, given, current)
    if refused is not None:
        targets = find_targets(case.observed.calls[0], home=case.scope.home)
        allowlist = confirmation_notice(outcome, given, targets, case.scope)
        request_confirmation(ctx, case, refused, allowlist=allowlist, previous=record)
        return
    _select_yes(ctx, case, record, outcome, cancelled, allowlist=matched_notice(outcome, given.operations))


def _refusal_reason(
    case: DialogCase, judgement: Judgement, given: AllowlistView, current: AllowlistView
) -> str | None:
    """許可する条件を満たさなければ、確認を求める理由を返却する。"""
    if judgement.verdict != "safe":
        return judgement.reason
    if not judgement.all_targets_resolved:
        return f"変更の対象を全て特定できない: {judgement.reason}"
    targets = find_targets(case.observed.calls[0], home=case.scope.home)
    return judgement_rejection(
        judgement, targets, case.scope, given=given.operations, current=current.operations
    )


def _select_yes(
    ctx: ResidentContext,
    case: DialogCase,
    record: DialogRecord,
    judgement: Judgement,
    cancelled: threading.Event,
    *,
    allowlist: AllowlistNotice | None,
) -> None:
    """画面が同じことを確認してから「Yes」を選択し、閉じたことを確認して通知する。"""
    root, workspace_id = ctx.state_root, case.workspace_id
    selected = replace(
        record,
        status="selected",
        notice=_notice(case, judgement.reason, judgement.targets, allowlist),
    )
    with ctx.input_targets.pane_lock(case.target.socket, case.target.pane):
        look = _look(case)
        if cancelled.is_set() or look == "changed":
            change_dialog_record(root, workspace_id, record, None)
            return
        if look == "same":
            # キーの後に止まっても、選択したことが分かるように、先に記録する
            if not change_dialog_record(root, workspace_id, record, selected):
                return
            is_sent = _send_yes(ctx, case)
        else:
            is_sent = False
    if is_sent and _wait_closed(case):
        send_notice(ctx, workspace_id, selected)
        change_dialog_record(root, workspace_id, selected, None)
    elif not is_sent and _is_pane_gone(case):
        change_dialog_record(root, workspace_id, record, None)
    else:
        reason = "「Yes」を選択しても画面が閉じない" if is_sent else "端末へ「Yes」のキーを送信できない"
        request_confirmation(ctx, case, reason, previous=record)


def _send_yes(ctx: ResidentContext, case: DialogCase) -> bool:
    """「Yes」のキーを 1 回送信する。送信できたかを返却する。"""
    try:
        code, _ = ctx.tmux.run(["-S", case.target.socket, "send-keys", "-t", case.target.pane, _YES_KEY])
    except (OSError, subprocess.TimeoutExpired) as error:
        logger.warning(
            "mindstella.dialog_run.key_failed",
            extra={"workspace_id": case.workspace_id, "reason": type(error).__name__},
        )
        return False
    return code == 0


def _wait_closed(case: DialogCase) -> bool:
    """画面が閉じるまで待ち、閉じたかを返却する。ペインが無くなった場合も閉じたものとする。"""
    deadline = time.monotonic() + wait_limits.sec("permission_dialog.close")
    while True:
        look = _look(case)
        if look == "changed" or (look == "unreadable" and _is_pane_gone(case)):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(_CLOSE_POLL_SEC)


def _look(case: DialogCase) -> _Look:
    """画面を再取得し、判断を始めた時点と同じ画面と呼び出しかを返却する。"""
    deadline = time.monotonic() + wait_limits.sec("tmux.command")
    screen = claude_input.read_screen(case.target.socket, case.target.pane, deadline=deadline)
    if isinstance(screen, str):
        return "unreadable"
    observed = observe_dialog(
        screen, case.target, case.current.claude_session_id, previous=case.observed
    )
    return "same" if observed is not None and observed.id == case.observed.id else "changed"


def _is_pane_gone(case: DialogCase) -> bool:
    """ペインか Claude Code のプロセスが無くなったかを返却する。確認できない場合は偽にする。"""
    deadline = time.monotonic() + wait_limits.sec("tmux.command")
    reason = claude_input.is_session_alive(case.target, deadline=deadline)
    return reason is not None and reason != claude_input.TIMEOUT_REASON


def _notice(
    case: DialogCase, reason: str, judged: Sequence[str], allowlist: AllowlistNotice | None
) -> DialogNotice:
    """通知の内容を、通知の上限に収めて作る。対象は、救助エージェントが返却したものが無ければ、機械的に特定したものにする。"""
    calls = case.observed.calls
    paths = list(judged)
    if not paths and len(calls) == 1:
        paths = [item.path for item in find_targets(calls[0], home=case.scope.home).paths]
    return DialogNotice(
        operation=notify.fit_dialog_text(describe_operation(case.observed, paths)),
        reason=notify.fit_dialog_text(reason),
        finished=False,
        allowlist=allowlist,
    )
