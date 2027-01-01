"""API のエラーで途切れた応答を、待ち時間を空けて再開する。再開できなければ、理由ごとに 1 回だけ利用者へ通知する。

動いていないセッションの見回りのスレッドから呼ばれる。
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Literal, assert_never

from mindstella.features.sessions import api_error_policy, sessions
from mindstella.features.sessions.claude_input import (
    claude_input,
    input_records,
    response_failure_records,
    response_records,
)
from mindstella.features.sessions.claude_input.response_failure_records import (
    RESUMABLE_ERROR,
    FailureNotice,
)
from mindstella.integrations import notify
from mindstella.integrations.claude_code import claude_screen
from mindstella.shared import state

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.sessions.api_error_policy import ResumeLimits
    from mindstella.features.sessions.claude_input.response_failure_records import (
        FailureNoticeReason,
        ResponseFailureRecord,
    )
    from mindstella.features.sessions.claude_input.response_records import LastEnd
    from mindstella.features.sessions.types import SessionContext
    from mindstella.integrations.claude_code.claude_screen import PaneScreen
    from mindstella.shared.state import SessionState

logger = logging.getLogger("mindstella.api_error_resume")

# 再開の文を入力できない理由
type _BlockedReason = Literal["draft", "dialog", "input_failed"]

# 画面が原因で入力できない理由
_SCREEN_REASONS: tuple[_BlockedReason, ...] = ("draft", "dialog")


class ApiErrorResumer:
    """見回りの間で引き継ぐ時刻を持ち、失敗で終わった応答の再開か通知をする。見回りのスレッドだけが使用する。"""

    def __init__(
        self,
        ctx: SessionContext,
        *,
        limits: ResumeLimits,
        clock: Callable[[], float] = time.monotonic,
        draw: Callable[[], float] = random.random,
    ) -> None:
        """常駐サーバーの文脈・待ち時間と上限・時計・0 以上 1 未満の乱数を返却する関数を受ける。"""
        self._ctx = ctx
        self._limits = limits
        self._clock = clock
        self._draw = draw
        # MindStella のセッションの ID → 測定を始めた時刻と、その時に決めたジッターの割合
        self._waiting_since: dict[str, tuple[float, float]] = {}
        # MindStella のセッションの ID と理由 → 再開の文を入力できない状態を最初に見つけた時刻
        self._blocked_since: dict[tuple[str, _BlockedReason], float] = {}

    def handle(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        screen: PaneScreen | None,
        *,
        has_sends: bool,
    ) -> bool:
        """最後の応答が失敗で終わっていれば、再開か通知をして真を返却する。`has_sends` は、届いた取り込んでいない送信があるか。"""
        # 出来事の受信は、時刻・応答の記録の順に書き込まれる。逆の順に参照し、書き換えた後の記録を古い時刻で判定しない
        end = self._last_end(workspace_id, current)
        if end is None or end.type != "stop_failure":
            self.forget(current.session)
            return False
        record = self._current_record(workspace_id, current)
        # 会話を切り替えた: 途切れた作業の内容が、今の会話に無い
        if record is None or record.claude_session_id != current.claude_session_id:
            self.forget(current.session)
            return True
        since, jitter = self._measure(current.session)
        elapsed = self._clock() - since
        # 再実行しても進まない種類: 応答が始まらないことを確認してから通知する
        if end.error != RESUMABLE_ERROR:
            if elapsed >= self._ctx.input_targets.responses.stall_timeout:
                self._notify(workspace_id, current, "response_failed", has_sends=has_sends, error=end.error)
            return True
        # 上限に達した
        if record.resume_count >= self._limits.max_attempts:
            self._notify(workspace_id, current, "response_failed", has_sends=has_sends, error=end.error)
            return True
        if elapsed >= api_error_policy.resume_wait(self._limits, record.resume_count, jitter=jitter):
            self._resume(workspace_id, folder, current, record, screen, has_sends=has_sends)
        return True

    def confirm_remaining(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen
    ) -> bool:
        """入力欄に再開の文のみが残っていれば、Enter のみで確定して真を返却する。"""
        message = api_error_policy.resume_message()
        if not claude_input.is_resume_message_remaining(screen, message):
            return False
        record = self._read(workspace_id, current)
        outcome = self._ctx.input_targets.enter_resume_message(
            folder,
            message,
            can_enter=lambda: True,
            is_delivered=lambda: self._is_delivered(workspace_id, current, record),
            confirms_only=True,
        )
        logger.info(
            "mindstella.api_error_resume.confirmed", extra={"workspace_id": workspace_id, "outcome": outcome}
        )
        if outcome == "delivered":
            self._clear(workspace_id, current, "input_failed")
        elif outcome in ("unconfirmed", "failed"):
            self._report(workspace_id, current, "input_failed", has_sends=True)
        return True

    def is_notified(
        self, workspace_id: str, current: SessionState, reason: FailureNoticeReason
    ) -> bool:
        """送信が無い間に、同じ理由を通知済みかを返却する。"""
        record = self._read(workspace_id, current)
        return record is not None and any(notice.reason == reason for notice in record.notices)

    def forget(self, session_id: str) -> None:
        """MindStella のセッションの時刻の記録を削除する。"""
        self._waiting_since.pop(session_id, None)
        for key in [key for key in self._blocked_since if key[0] == session_id]:
            del self._blocked_since[key]

    def _resume(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        record: ResponseFailureRecord,
        screen: PaneScreen | None,
        *,
        has_sends: bool,
    ) -> None:
        """入力できる画面なら、再開の文を入力する。入力できない状態が続いていれば通知する。"""
        blocked = self._blocked_by(screen)
        if screen is not None:
            # 画面が原因の理由のうち、今の画面に該当しないものは解消した
            for reason in _SCREEN_REASONS:
                if reason != blocked:
                    self._clear(workspace_id, current, reason)
        if blocked is not None:
            self._report(workspace_id, current, blocked, has_sends=has_sends)
            return
        outcome = self._ctx.input_targets.enter_resume_message(
            folder,
            api_error_policy.resume_message(),
            can_enter=lambda: self._can_resume(workspace_id, folder, current, record),
            is_delivered=lambda: self._is_delivered(workspace_id, current, record),
        )
        logger.info(
            "mindstella.api_error_resume.entered",
            extra={"workspace_id": workspace_id, "outcome": outcome, "resume_count": record.resume_count},
        )
        match outcome:
            case "delivered":
                self._restart_measure(current.session)
                self._clear(workspace_id, current, "input_failed")
            # Enter は送信できたが、届いたことを確認できない: 重ねて入力しないよう、もう一度待つ
            case "unconfirmed":
                self._restart_measure(current.session)
                self._report(workspace_id, current, "input_failed", has_sends=has_sends)
            # Enter を送信できない: 待たずに、次の見回りでやり直す
            case "failed":
                self._report(workspace_id, current, "input_failed", has_sends=has_sends)
            # 待つ間に状況が変わったか、画面が変わったか、終わった: 次の見回りの確認に任せる
            case "skipped" | "draft" | "dialog" | "ended":
                pass
            case _:
                assert_never(outcome)

    def _blocked_by(self, screen: PaneScreen | None) -> _BlockedReason | None:
        """画面から、再開の文を入力できない理由を返却する。入力できれば None。"""
        if screen is None:
            return "input_failed"
        box = claude_screen.input_box(screen)
        if box is None:
            return "dialog"
        text = claude_screen.typed_text(screen, box)
        # 空か、確定されずに残った再開の文のみ
        if not text or response_failure_records.is_resume_message(text, api_error_policy.resume_message()):
            return None
        return "draft"

    def _can_resume(
        self, workspace_id: str, folder: Path, current: SessionState, record: ResponseFailureRecord
    ) -> bool:
        """入力の直前に、失敗で終わったままで、届いていない送信が無いかを返却する。"""
        root = self._ctx.state_root
        latest = state.read_session(root, workspace_id)
        if latest is None or latest.claude_session_id != current.claude_session_id:
            return False
        end = self._last_end(workspace_id, latest)
        # 応答が始まったか、別の入力で再開した
        if end is None or end.error != RESUMABLE_ERROR:
            return False
        now = self._read(workspace_id, latest)
        if now is None or now.resume_count != record.resume_count:
            return False
        sends = input_records.pending_sends(folder)
        entered = input_records.read_input_record(root, workspace_id, latest)
        # 届いていない送信がある: 件数の通知の見回りに任せる
        return not sends or (
            entered is not None
            and entered.last_input.delivered
            and not input_records.has_new_send(entered, sends)
        )

    def _is_delivered(
        self, workspace_id: str, current: SessionState, before: ResponseFailureRecord | None
    ) -> bool:
        """再開の文による応答の始まりを受信したかを返却する。"""
        now = self._read(workspace_id, current)
        # 始まった応答が既に正常に終わった場合は、記録が削除されている
        if now is None:
            return before is not None
        return before is not None and now.resume_count > before.resume_count

    def _last_end(self, workspace_id: str, current: SessionState) -> LastEnd | None:
        """最後の応答の終わり方を返却する。応答の途中か、記録が無ければ None。"""
        record = response_records.read_response_record(self._ctx.state_root, workspace_id, current)
        return None if record is None else record.last_end

    def _read(self, workspace_id: str, current: SessionState) -> ResponseFailureRecord | None:
        """今の再開の状況を返却する。"""
        return response_failure_records.read_response_failure_record(
            self._ctx.state_root, workspace_id, current
        )

    def _current_record(
        self, workspace_id: str, current: SessionState
    ) -> ResponseFailureRecord | None:
        """今の再開の状況を返却する。無ければ（前のバージョンから切り替えた直後）、回数が 0 の記録を作る。"""
        record = self._read(workspace_id, current)
        if record is not None:
            return record
        return response_failure_records.update_response_failure_record(
            self._ctx.state_root,
            workspace_id,
            current,
            lambda latest: latest or response_failure_records.start_record(current),
        )

    def _measure(self, session_id: str) -> tuple[float, float]:
        """待ち時間の測定を始めた時刻とジッターの割合を返却する。見回りの間に受信した失敗からは、測定し直す。"""
        measured = self._waiting_since.get(session_id)
        event_at = self._ctx.input_targets.responses.last_event_at(session_id)
        if measured is None:
            # 受信の記録が無い（常駐サーバーが起動し直した）: 最初に見つけた時点から測定する
            self._restart_measure(session_id, event_at)
        elif event_at is not None and event_at > measured[0]:
            # 前の失敗の間に見つけた、入力できない状態の時刻も引き継がない
            self.forget(session_id)
            self._restart_measure(session_id, event_at)
        return self._waiting_since[session_id]

    def _restart_measure(self, session_id: str, since: float | None = None) -> None:
        """待ち時間の測定を始め、ジッターを決め直す。"""
        self._waiting_since[session_id] = (
            self._clock() if since is None else since,
            self._draw() * api_error_policy.JITTER_RATIO,
        )

    def _report(
        self, workspace_id: str, current: SessionState, reason: _BlockedReason, *, has_sends: bool
    ) -> None:
        """再開の文を入力できない状態が続いていて、送信の通知も含めてまだ通知していなければ、利用者へ通知する。"""
        now = self._clock()
        since = self._blocked_since.setdefault((current.session, reason), now)
        if now - since < self._ctx.input_targets.responses.stall_timeout:
            return
        entered = input_records.read_input_record(self._ctx.state_root, workspace_id, current)
        if entered is not None and reason in entered.notified:
            return
        self._notify(workspace_id, current, reason, has_sends=has_sends)

    def _notify(
        self,
        workspace_id: str,
        current: SessionState,
        reason: FailureNoticeReason,
        *,
        has_sends: bool,
        error: str | None = None,
    ) -> None:
        """同じ理由をまだ通知していなければ、記録してから利用者へ通知する。"""
        notice = FailureNotice(reason=reason, error=error)
        record = self._current_record(workspace_id, current)
        if record is None or notice in record.notices:
            return
        response_failure_records.update_response_failure_record(
            self._ctx.state_root,
            workspace_id,
            current,
            lambda latest: None if latest is None else replace(latest, notices=latest.notices | {notice}),
        )
        logger.warning(
            "mindstella.api_error_resume.blocked",
            extra={
                "workspace_id": workspace_id,
                "reason": reason,
                "response_error": error,
                "resume_count": record.resume_count,
            },
        )
        notify.notify_blocked(
            workspace_id,
            reason,
            lambda: sessions.describe_workspace(self._ctx, workspace_id),
            error=error,
            subject="sends" if has_sends else "work",
        )

    def _clear(self, workspace_id: str, current: SessionState, reason: _BlockedReason) -> None:
        """入力できない状態が解消したことを記録し、再び続いたら通知できるようにする。"""
        self._blocked_since.pop((current.session, reason), None)
        notice = FailureNotice(reason=reason)
        record = self._read(workspace_id, current)
        # 通知していない: 書き込むものが無い
        if record is None or notice not in record.notices:
            return
        response_failure_records.update_response_failure_record(
            self._ctx.state_root,
            workspace_id,
            current,
            lambda latest: None if latest is None else replace(latest, notices=latest.notices - {notice}),
        )
