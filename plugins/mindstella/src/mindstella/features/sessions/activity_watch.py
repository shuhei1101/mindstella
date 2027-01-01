"""フックでは分からない応答の状態（利用者の選択を待って止まっていること・待ち行列の入力で始まった応答）を、ペインの表示から検知する。

ペインへの入力と、利用者への通知はしない。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mindstella.features.sessions import sessions
from mindstella.features.sessions.claude_input import response_records
from mindstella.integrations.claude_code import claude_screen
from mindstella.shared import config_defaults, state

if TYPE_CHECKING:
    from mindstella.features.sessions.claude_input.response_records import ResponseRecord
    from mindstella.features.sessions.types import SessionContext
    from mindstella.integrations.claude_code.claude_screen import PaneScreen
    from mindstella.shared.state import SessionState

logger = logging.getLogger("mindstella.activity_watch")

# 見回る間隔を上書きする環境変数
_ACTIVITY_WATCH_INTERVAL_ENV = "MINDSTELLA_ACTIVITY_WATCH_INTERVAL"

# 最後の出来事からこの秒数が経つまで、残っている応答中の表示を、新規の応答の始まりとみなさない
QUEUED_RESPONSE_GRACE_SEC = 1.0

# ワークスペースの ID・セッション・画面から、利用者の確認が必要と判断した許可の確認画面が開いているかを返却する関数
type ConfirmationCheck = Callable[[str, SessionState, PaneScreen], bool]


class ActivityWatcher:
    """応答の途中か、利用者が応答を止めた後のセッションを見回り、選択待ちと応答の始まりを記録する。"""

    def __init__(
        self,
        ctx: SessionContext,
        *,
        is_confirmation_requested: ConfirmationCheck,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """常駐サーバーの文脈と、許可の確認画面の判定・時計を受ける。"""
        self._ctx = ctx
        self._is_confirmation_requested = is_confirmation_requested
        self._clock = clock
        self._now = now

    def watch_once(self) -> None:
        """全てのワークスペースを 1 回見回る。1 つの失敗は記録して、次へ進む。"""
        for workspace_id in state.read_ids(self._ctx.state_root):
            try:
                self._watch_workspace(workspace_id)
            except Exception:
                logger.exception(
                    "mindstella.activity.watch_failed workspace_id=%s",
                    workspace_id,
                    extra={"workspace_id": workspace_id},
                )

    def _watch_workspace(self, workspace_id: str) -> None:
        """対象のセッションなら画面を参照して記録し、対象でなければ選択待ちの記録を取り除く。"""
        ctx, responses = self._ctx, self._ctx.input_targets.responses
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None:
            return
        record = response_records.read_response_record(ctx.state_root, workspace_id, current)
        interrupted = _is_interrupted(record)
        if current.status != "running" or not (current.responding or interrupted):
            responses.set_waiting_for_choice(current.session, waiting=False)
            return
        # 画面を参照する間に届いた出来事を見分けるため、先に取得する
        last_event_at = responses.last_event_at(current.session)
        screen = sessions.check_response(ctx, workspace_id, current).screen
        # 参照できない: 前回の判定を維持する
        if screen is None:
            return
        if current.responding:
            waiting = claude_screen.is_choice_screen(screen) or self._is_confirmation_requested(
                workspace_id, current, screen
            )
            if responses.last_event_at(current.session) == last_event_at:
                responses.set_waiting_for_choice(current.session, waiting=waiting)
            return
        responses.set_waiting_for_choice(current.session, waiting=False)
        # 止めた直後に残っている表示を、応答の始まりとみなさない
        elapsed = last_event_at is None or self._clock() - last_event_at >= QUEUED_RESPONSE_GRACE_SEC
        if elapsed and claude_screen.is_responding(screen):
            self._record_queued_response(workspace_id, current, last_event_at)

    def _record_queued_response(self, workspace_id: str, observed: SessionState, last_event_at: float | None) -> None:
        """画面を参照した時点から記録と出来事の受信時刻が変わっていなければ、鍵の中で応答の始まりを記録する。"""
        ctx = self._ctx

        def change(latest: SessionState | None) -> SessionState | None:
            """参照した時点と同じ場合のみ、応答の始まりを記録する。"""
            if (
                latest is None
                or (latest.session, latest.responding) != (observed.session, observed.responding)
                or ctx.input_targets.responses.last_event_at(observed.session) != last_event_at
            ):
                return latest
            record = response_records.read_response_record(ctx.state_root, workspace_id, latest)
            if record is None or not _is_interrupted(record):
                return latest
            response_records.write_response_record(
                ctx.state_root, workspace_id, response_records.queued_response_started(record, now=self._now())
            )
            return latest.replace(responding=True)

        state.update_session(ctx.state_root, workspace_id, change)


def start_activity_watch(
    ctx: SessionContext, stop: threading.Event, *, is_confirmation_requested: ConfirmationCheck
) -> threading.Thread:
    """待ち受けの直後と間隔ごとに見回る daemon のスレッドを始める。`stop` が立つまで繰り返す。"""
    watcher = ActivityWatcher(ctx, is_confirmation_requested=is_confirmation_requested)
    interval = float(
        os.environ.get(_ACTIVITY_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[_ACTIVITY_WATCH_INTERVAL_ENV]
    )

    def loop() -> None:
        """stop が立つまで見回り、全体の失敗は記録して続ける。"""
        while not stop.is_set():
            try:
                watcher.watch_once()
            except Exception:
                logger.exception("mindstella.activity.watch_failed")
            stop.wait(interval)

    thread = threading.Thread(target=loop, name="mindstella-activity-watch", daemon=True)
    thread.start()
    return thread


def _is_interrupted(record: ResponseRecord | None) -> bool:
    """最後の応答を、利用者が止めたかを返却する。"""
    return record is not None and record.last_end is not None and record.last_end.type == "interrupt"
