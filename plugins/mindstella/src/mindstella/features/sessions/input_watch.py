"""取り込んでいない送信か残った起動メッセージがあるのに動いていない MindStella のセッションを見回り、届いていない入力を確定する。

届いた通知は入力し直さず、応答の記録から止まった理由を特定する。動かせなければ、理由ごとに 1 回だけ利用者へ通知する。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol, assert_never

from mindstella.features.claude_input import (
    claude_input,
    claude_screen,
    first_message_records,
    input_records,
    response_failure_records,
    response_records,
)
from mindstella.features.sessions import api_error_policy, sessions
from mindstella.integrations import notify
from mindstella.integrations.project_index import project_index
from mindstella.shared import config_defaults, state
from mindstella.shared.store import is_dict

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mindstella.features.claude_input.claude_screen import PaneScreen
    from mindstella.features.claude_input.first_message_records import FirstMessageRecord
    from mindstella.features.claude_input.input_records import InputRecord, NotificationReason, Send
    from mindstella.features.claude_input.response_failure_records import FailureNoticeReason
    from mindstella.features.claude_input.response_records import LastEnd, ResponseRecord
    from mindstella.features.claude_input.response_state import InputOutcome
    from mindstella.features.sessions.sessions import ResponseCheck
    from mindstella.integrations.notify import BlockedReason
    from mindstella.shared.server_context import ResidentContext
    from mindstella.shared.state import SessionState

logger = logging.getLogger("mindstella.input_watch")

# 見回る間隔を上書きする環境変数
_INPUT_WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"

# 画面が原因で入力できない理由
_SCREEN_REASONS: tuple[BlockedReason, ...] = ("dialog", "draft")


class DialogHandler(Protocol):
    """見回りが、許可の確認画面への対応に求める契約（dialog_rescue の DialogRescuer が満たす）。"""

    def handle(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen | None
    ) -> bool:
        """画面と残っている記録から対応を始め、許可の確認画面が開いているかを返却する。待たずに戻る。"""
        ...

    def close(self, workspace_id: str) -> None:
        """画面を参照せずに、対象でないワークスペースに残っている記録を処理する。"""
        ...


class ResponseFailureHandler(Protocol):
    """見回りが、失敗で終わった応答の再開に求める契約（api_error_resume の ApiErrorResumer が満たす）。"""

    def handle(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        screen: PaneScreen | None,
        *,
        has_sends: bool,
    ) -> bool:
        """最後の応答が失敗で終わっていれば、再開か通知をして真を返却する。"""
        ...

    def confirm_remaining(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen
    ) -> bool:
        """入力欄に再開の文のみが残っていれば、確定して真を返却する。"""
        ...

    def is_notified(
        self, workspace_id: str, current: SessionState, reason: FailureNoticeReason
    ) -> bool:
        """送信が無い間に、同じ理由を通知済みかを返却する。"""
        ...

    def forget(self, session_id: str) -> None:
        """MindStella のセッションの時刻の記録を削除する。"""
        ...


class InputWatcher:
    """見回りの間で引き継ぐ時刻を持ち、1 回分の見回りをする。見回りのスレッドだけが使用する。"""

    def __init__(
        self,
        ctx: ResidentContext,
        *,
        dialogs: DialogHandler,
        failures: ResponseFailureHandler,
        before_round: Callable[[], None],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """常駐サーバーの文脈・確認画面への対応・応答の失敗からの再開・見回りの始めに呼ぶ処理・時計を受ける。"""
        self._ctx = ctx
        self._dialogs = dialogs
        self._failures = failures
        self._before_round = before_round
        self._clock = clock
        # MindStella のセッションの ID → 動いていない時間の測定を始めた時刻
        self._stalled_since: dict[str, float] = {}
        # MindStella のセッションの ID と理由 → 動かせない状態を最初に見つけた時刻
        self._blocked_since: dict[tuple[str, BlockedReason], float] = {}

    def watch_once(self) -> None:
        """見回りの始めの処理を呼び、ID の一覧のワークスペースを順に見回る。1 つの失敗は記録して次へ進む。"""
        self._before_round()
        workspace_ids = state.read_ids(self._ctx.state_root)
        # ワークスペースが無い: 配信元の行を参照しない
        if not workspace_ids:
            return
        folders = {
            str(row.get("id")): project_index.workspace_folder(row)
            for row in project_index.read_source_rows(self._ctx.settings_file)
            if is_dict(row)
        }
        for workspace_id in workspace_ids:
            folder = folders.get(workspace_id)
            if folder is None:
                continue
            try:
                self._watch(workspace_id, folder)
            except Exception:
                logger.exception(
                    "mindstella.input_watch.failed", extra={"workspace_id": workspace_id}
                )

    def _watch(self, workspace_id: str, folder: Path) -> None:
        """1 つのワークスペースの MindStella のセッションを判定し、動いていなければ入力か通知をする。"""
        ctx = self._ctx
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None or not self._is_target(workspace_id, folder, current):
            if current is not None:
                self._forget(current.session)
            # 移し替えの途中の画面は、開いている場合がある: 移し替えの後の見回りで扱う
            if ctx.migration_gate.is_ready(workspace_id):
                self._dialogs.close(workspace_id)
            return
        check = sessions.check_response(ctx, workspace_id, current)
        if not check.alive:
            self._dialogs.close(workspace_id)
        # 許可の確認画面が開いている: 回答されるまで、入力もほかの通知もしない
        elif self._dialogs.handle(workspace_id, folder, current, check.screen):
            self._clear_screens(workspace_id, current, "empty")
            self._stalled_since.pop(current.session, None)
            return
        sends = input_records.pending_sends(folder)
        # 全て取り込まれた: 起動メッセージのみを見回る
        if not sends:
            self._watch_without_sends(workspace_id, folder, current, check)
            return
        # 終わっている: 落ちたことの見回りに任せる
        if not check.alive:
            return
        ctx.input_targets.resolve_prompt_id(folder)
        entered = input_records.read_input_record(ctx.state_root, workspace_id, current)
        # 通知が届き、画面も参照できる: 応答の段階と終わり方によらず、入力できない状態は解消している
        if entered is not None and entered.last_input.delivered and check.screen is not None:
            self._clear(workspace_id, current, "input_failed")
        if check.phase != "idle":
            self._watch_responding(workspace_id, current, check.screen)
            return
        self._watch_idle(workspace_id, folder, current, sends, check.screen)

    def _watch_without_sends(
        self, workspace_id: str, folder: Path, current: SessionState, check: ResponseCheck
    ) -> None:
        """取り込んでいない送信が無い間の見回り。入力の状況を削除し、残った起動メッセージと、失敗で終わった応答を扱う。"""
        input_records.update_input_record(
            self._ctx.state_root, workspace_id, current, lambda _record: None
        )
        if check.phase == "idle":
            if self._watch_first_message(workspace_id, folder, current, (), check.screen):
                return
            # 終わっている場合は、落ちたことの見回りに任せる
            if check.alive and self._failures.handle(
                workspace_id, folder, current, check.screen, has_sends=False
            ):
                self._forget_times(current.session)
                return
        # 応答の途中か、残っているものが無い: 送信が届いてから測定する
        self._forget_times(current.session)

    def _watch_idle(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        sends: tuple[Send, ...],
        screen: PaneScreen | None,
    ) -> None:
        """応答していない間の見回り。残った起動メッセージを先に扱い、続けて届いていない通知を扱う。"""
        if self._watch_first_message(workspace_id, folder, current, sends, screen):
            return
        record = self._current_record(workspace_id, current, sends)
        self._watch_notice(workspace_id, folder, current, record, screen)

    def _watch_notice(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        record: InputRecord,
        screen: PaneScreen | None,
    ) -> None:
        """応答していない間の通知の見回り。入力できる状態で動いていない時間が続いていれば、通知を入力し直す。"""
        delivered = record.last_input.delivered
        # 通知が届いた後の応答が失敗で終わった（割り込みの後に始まった別の応答を含む）: 画面によらず、エラーの種類で再開か通知かを決める
        if delivered and self._failures.handle(workspace_id, folder, current, screen, has_sends=True):
            return
        # 利用者が通知の応答を割り込みで止めた: 新規の送信が届くまで何もしない
        if input_records.is_interrupted(record):
            return
        # 出来事の受信は、時刻・応答の記録の順に書き込まれる。逆の順に参照し、書き換えた後の記録を古い時刻で判定しない
        response = (
            response_records.read_response_record(self._ctx.state_root, workspace_id, current)
            if delivered
            else None
        )
        is_stalled = self._is_stalled(current)
        end = None if response is None else response.last_end
        if screen is None:
            self._report(workspace_id, current, "input_failed")
            return
        box = _notice_box(screen, record)
        self._clear_screens(workspace_id, current, box)
        if box == "dialog":
            self._report(workspace_id, current, "dialog")
        # 届いた通知: 入力しないため、書きかけの文があっても通知しない
        elif delivered:
            if is_stalled:
                self._report_ended(workspace_id, current, response, end)
        elif box == "draft":
            self._report(workspace_id, current, "draft")
        # 再開の文を確定した後の見回りで、通知を入力する
        elif is_stalled and box == "resume_message":
            self._failures.confirm_remaining(workspace_id, folder, current, screen)
        elif is_stalled:
            self._enter_again(workspace_id, folder, current, record)

    def _is_stalled(self, current: SessionState) -> bool:
        """動いていない時間が、判定するまでの時間に達したかを返却する。見回りの間に始まって終わった応答からも測定し直す。"""
        responses = self._ctx.input_targets.responses
        now = self._clock()
        since = self._stalled_since.setdefault(current.session, now)
        event_at = responses.last_event_at(current.session)
        started = since if event_at is None else max(since, event_at)
        return now - started >= responses.stall_timeout

    def _report_ended(
        self, workspace_id: str, current: SessionState, response: ResponseRecord | None, end: LastEnd | None
    ) -> None:
        """届いた通知の応答が終わった理由を、応答の記録から特定して通知する。待っている作業があるか、利用者が止めていれば何もしない。"""
        if end is None:
            self._report(workspace_id, current, "unidentified")
        elif end.type == "stop" and not response_records.is_waiting(response):
            self._report(workspace_id, current, "reply_missing")

    def _is_target(self, workspace_id: str, folder: Path, current: SessionState) -> bool:
        """起動中で、止める予定が無く、記録を参照できる MindStella のセッションかを返却する。"""
        return (
            current.status == "running"
            and not current.close_pending
            and self._ctx.migration_gate.is_ready(workspace_id)
            and folder.is_dir()
        )

    def _watch_first_message(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        sends: tuple[Send, ...],
        screen: PaneScreen | None,
    ) -> bool:
        """応答していない間に、起動メッセージの状況に合わせて確定か記録をし、件数の通知の見回りへ進まないかを返却する。"""
        root = self._ctx.state_root
        entered = input_records.read_input_record(root, workspace_id, current)
        box = None if screen is None else claude_input.classify_input(screen, entered)
        # 入力欄を参照できない場合は、残っているかを判定できない
        remains = None if box in (None, "dialog") else box == "first_message"
        # 新規の送信: 状況を変えてから、送信を記録する（逆の順では、途中で止まると、止めた状況が残る）
        if input_records.has_new_send(entered, sends):
            # 画面を参照した後に応答が始まることがあるため、今の記録を参照する
            is_responding = state.is_responding(root, workspace_id, current.session)
            first_message_records.update_first_message_record(
                root,
                workspace_id,
                current,
                lambda record: first_message_records.next_for_new_send(
                    record, current.session, remains=remains, is_responding=is_responding
                ),
            )
            entered = self._current_record(workspace_id, current, sends)
        record = first_message_records.read_first_message_record(root, workspace_id, current)
        # 割り込みの後に、別の応答が失敗で終わった: 止めた状況と扱わない
        has_failed = self._has_failed(workspace_id, current)
        if has_failed and (record is None or record.status == "interrupted"):
            return False
        # 利用者が止めた: 新規の送信が届くまで何もしない。その後に届いた通知があれば、通知の見回りをする
        if record is not None and record.status == "interrupted":
            if entered is not None and entered.last_input.delivered:
                return False
            self._forget(current.session)
            return True
        if not remains:
            return False
        # 起動ごとの記録が無い: 残った理由が分からないため、確定しない
        if record is None:
            self._forget(current.session)
        elif record.status == "delivered":
            self._mark_interrupted(workspace_id, current)
        else:
            self._clear_screens(workspace_id, current, "empty")
            if self._is_stalled(current):
                self._confirm_first_message(workspace_id, folder, current, has_sends=bool(sends))
        return True

    def _has_failed(self, workspace_id: str, current: SessionState) -> bool:
        """最後の応答が、失敗で終わったかを返却する。"""
        response = response_records.read_response_record(self._ctx.state_root, workspace_id, current)
        return response is not None and response.last_end is not None and response.last_end.type == "stop_failure"

    def _mark_interrupted(self, workspace_id: str, current: SessionState) -> None:
        """届いた後に入力欄へ戻った起動メッセージを、利用者が割り込みで止めたものとして記録する。"""
        root = self._ctx.state_root
        self._forget(current.session)
        # 画面を参照した後に届いた: 応答の途中の記録が先に書き込まれるため、次の見回りで判定し直す
        if state.is_responding(root, workspace_id, current.session):
            return

        def change(latest: FirstMessageRecord | None) -> FirstMessageRecord | None:
            """届いた状況のままの場合のみ、割り込みで止めた状況にする。"""
            if latest is None or latest.status != "delivered":
                return None
            return first_message_records.mark_interrupted(latest)

        first_message_records.update_first_message_record(root, workspace_id, current, change)

    def _confirm_first_message(
        self, workspace_id: str, folder: Path, current: SessionState, *, has_sends: bool
    ) -> None:
        """残っている起動メッセージを確定し、結果に合わせて時刻と通知を更新する。"""
        outcome = self._ctx.input_targets.confirm_first_message(folder)
        logger.info(
            "mindstella.input_watch.first_message_confirmed",
            extra={"workspace_id": workspace_id, "outcome": outcome},
        )
        self._apply_outcome(
            workspace_id,
            current,
            outcome,
            lambda: self._report_first_message(workspace_id, current, has_sends=has_sends),
        )

    def _report_first_message(
        self, workspace_id: str, current: SessionState, *, has_sends: bool
    ) -> None:
        """端末へ入力できない状態が続いていて、どちらの記録にも通知が無ければ、記録してから利用者へ通知する。"""
        # 送信がある: コメントを処理できないこととして、入力の状況に記録する
        if has_sends:
            self._report(workspace_id, current, "input_failed")
            return
        if not self._is_blocked_long(current, "input_failed") or self._is_first_message_reported(
            workspace_id, current
        ):
            return
        first_message_records.update_first_message_record(
            self._ctx.state_root,
            workspace_id,
            current,
            lambda latest: None if latest is None else replace(latest, input_failed_notified=True),
        )
        logger.warning(
            "mindstella.input_watch.blocked",
            extra={"workspace_id": workspace_id, "reason": "input_failed"},
        )
        notify.notify_blocked(
            workspace_id,
            "input_failed",
            lambda: sessions.describe_workspace(self._ctx, workspace_id),
            subject="start",
        )

    def _is_first_message_reported(self, workspace_id: str, current: SessionState) -> bool:
        """起動メッセージを確定できないことを、送信が無い状態で通知済みかを返却する。"""
        record = first_message_records.read_first_message_record(
            self._ctx.state_root, workspace_id, current
        )
        return record is not None and record.input_failed_notified

    def _watch_responding(
        self, workspace_id: str, current: SessionState, screen: PaneScreen | None
    ) -> None:
        """応答の途中の見回り。入力せず、選択を待つ画面が続いていれば通知する。"""
        self._stalled_since.pop(current.session, None)
        # 画面を参照できない: 状態が続いているかを判定できない
        if screen is None:
            return
        box: claude_screen.BoxState = "dialog" if claude_screen.input_box(screen) is None else "empty"
        self._clear_screens(workspace_id, current, box)
        if box == "dialog":
            self._report(workspace_id, current, "dialog")

    def _current_record(
        self, workspace_id: str, current: SessionState, sends: tuple[Send, ...]
    ) -> InputRecord:
        """今の入力の状況を返却する。新規の送信が届いていれば、初期化して書き込む。"""
        record = input_records.read_input_record(self._ctx.state_root, workspace_id, current)
        if record is not None and not input_records.has_new_send(record, sends):
            return record

        def change(latest: InputRecord | None) -> InputRecord:
            """参照した後に、利用者の送信が初期化していなければ初期化する。"""
            if latest is not None and not input_records.has_new_send(latest, sends):
                return latest
            return input_records.reset_for_sends(latest, current, sends)

        updated = input_records.update_input_record(self._ctx.state_root, workspace_id, current, change)
        # change は必ず値を返却する
        return updated or input_records.reset_for_sends(record, current, sends)

    def _clear_screens(
        self, workspace_id: str, current: SessionState, box: claude_screen.BoxState
    ) -> None:
        """画面が原因で入力できない理由のうち、今の画面に該当しないものを、解消したことにする。"""
        for reason in _SCREEN_REASONS:
            if reason != box:
                self._clear(workspace_id, current, reason)

    def _enter_again(
        self, workspace_id: str, folder: Path, current: SessionState, record: InputRecord
    ) -> None:
        """通知を入力し直し、結果に合わせて時刻と通知を更新する。"""
        outcome = self._ctx.input_targets.retry(folder, record)
        logger.info(
            "mindstella.input_watch.retried", extra={"workspace_id": workspace_id, "outcome": outcome}
        )
        self._apply_outcome(
            workspace_id, current, outcome, lambda: self._report(workspace_id, current, "input_failed")
        )

    def _apply_outcome(
        self,
        workspace_id: str,
        current: SessionState,
        outcome: InputOutcome,
        report: Callable[[], None],
    ) -> None:
        """入力の結果に合わせて、時刻を更新し、端末へ入力できなければ report を呼ぶ。"""
        match outcome:
            # 届いた: 応答が始まるのを、もう一度待つ
            case "delivered":
                self._stalled_since[current.session] = self._clock()
                self._clear(workspace_id, current, "input_failed")
            # Enter は送信できたが、届いたことを確認できない
            case "unconfirmed":
                self._stalled_since[current.session] = self._clock()
                report()
            # Enter を送信できない: 待たずに、次の見回りでやり直す
            case "failed":
                report()
            # 待つ間に状況が変わった: 次の見回りで判定し直す
            case "skipped":
                self._stalled_since.pop(current.session, None)
            # 入力する直前に画面が変わったか、終わった: 次の見回りの確認に任せる
            case "draft" | "dialog" | "ended":
                pass
            case _:
                assert_never(outcome)

    def _report(
        self,
        workspace_id: str,
        current: SessionState,
        reason: NotificationReason,
    ) -> None:
        """動かせない状態が続いていて、まだ通知していなければ、記録してから利用者へ通知する。

        応答の記録から特定した理由は、呼ぶ側が動いていない時間を判定しているため待たない。
        """
        if reason in ("dialog", "draft", "input_failed") and (
            not self._is_blocked_long(current, reason)
            # 送信が無い間に、途切れた応答を再開できないことを通知した: 同じ理由の通知を重ねない
            or self._failures.is_notified(workspace_id, current, reason)
        ):
            return
        # 送信が無い間に、起動メッセージを確定できないことを通知した: 同じ理由の通知を重ねない
        if reason == "input_failed" and self._is_first_message_reported(workspace_id, current):
            return
        root = self._ctx.state_root
        record = input_records.read_input_record(root, workspace_id, current)
        if record is not None and reason in record.notified:
            return

        def change(latest: InputRecord | None) -> InputRecord:
            """通知した理由を加える。応答の途中は入力の状況がまだ無いことがあるため、無ければ作る。"""
            base = latest or input_records.reset_for_sends(None, current, ())
            return replace(base, notified=base.notified | {reason})

        input_records.update_input_record(root, workspace_id, current, change)
        logger.warning(
            "mindstella.input_watch.blocked", extra={"workspace_id": workspace_id, "reason": reason}
        )
        # 止まった理由を特定できない: 誤った通知を避けるため、画面の表示と記録だけにする
        if reason == "unidentified":
            return
        notify.notify_blocked(
            workspace_id, reason, lambda: sessions.describe_workspace(self._ctx, workspace_id)
        )

    def _is_blocked_long(self, current: SessionState, reason: BlockedReason) -> bool:
        """動かせない状態が、通知するまでの時間に達したかを返却する。最初に見つけた時刻から測定する。"""
        now = self._clock()
        since = self._blocked_since.setdefault((current.session, reason), now)
        return now - since >= self._ctx.input_targets.responses.stall_timeout

    def _clear(self, workspace_id: str, current: SessionState, reason: BlockedReason) -> None:
        """動かせない状態が解消したことを記録し、再び続いたら通知できるようにする。"""
        self._blocked_since.pop((current.session, reason), None)
        root = self._ctx.state_root
        record = input_records.read_input_record(root, workspace_id, current)
        # 通知していない: 書き込むものが無い
        if record is None or reason not in record.notified:
            return
        input_records.update_input_record(
            root,
            workspace_id,
            current,
            lambda latest: (
                None if latest is None else replace(latest, notified=latest.notified - {reason})
            ),
        )

    def _forget(self, session_id: str) -> None:
        """MindStella のセッションの時刻の記録を、応答の失敗からの再開のものを含めて削除する。"""
        self._failures.forget(session_id)
        self._forget_times(session_id)

    def _forget_times(self, session_id: str) -> None:
        """送信と起動メッセージの見回りの、時刻の記録のみを削除する。"""
        self._stalled_since.pop(session_id, None)
        for key in [key for key in self._blocked_since if key[0] == session_id]:
            del self._blocked_since[key]


def _notice_box(screen: PaneScreen, record: InputRecord) -> claude_screen.BoxState:
    """通知の見回りで扱う、入力欄の状態を返却する。"""
    box = claude_input.classify_input(screen, record)
    # 確定に失敗して残った再開の文は、書きかけの文と扱わない
    if box == "draft" and _is_resume_message_remaining(screen):
        return "resume_message"
    # 割り込みの後に別の応答が失敗し、入力欄に戻ったままの起動メッセージは、書きかけの文と同じく確定しない
    return "draft" if box == "first_message" else box


def _is_resume_message_remaining(screen: PaneScreen) -> bool:
    """入力欄に、確定されなかった再開の文のみが残っているかを返却する。"""
    box = claude_screen.input_box(screen)
    return box is not None and response_failure_records.is_resume_message(
        claude_screen.typed_text(screen, box), api_error_policy.resume_message()
    )


def watch_interval(environ: Mapping[str, str]) -> float:
    """見回る間隔の秒数を返却する。環境変数があればその値、無ければ既定値にする。"""
    return float(
        environ.get(_INPUT_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[_INPUT_WATCH_INTERVAL_ENV]
    )


def start_input_watch(
    ctx: ResidentContext,
    stop: threading.Event,
    *,
    dialogs: DialogHandler,
    failures: ResponseFailureHandler,
    before_round: Callable[[], None],
) -> threading.Thread:
    """間隔ごとに見回る daemon のスレッドを始める。`stop` が立つまで繰り返す。"""
    interval = watch_interval(os.environ)
    watcher = InputWatcher(ctx, dialogs=dialogs, failures=failures, before_round=before_round)

    def loop() -> None:
        """stop が立つまで見回る。"""
        while not stop.wait(interval):
            try:
                watcher.watch_once()
            except Exception:
                # 配信元の行か ID の一覧を参照できない: 次の間隔でもう一度見回る
                logger.exception("mindstella.input_watch.failed")

    thread = threading.Thread(target=loop, name="mindstella-input-watch", daemon=True)
    thread.start()
    return thread
