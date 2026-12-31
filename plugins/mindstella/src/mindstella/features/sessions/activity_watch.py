"""フックでは分からない応答の状態（利用者の選択を待って止まっていること・待ち行列の入力で始まった応答）を、ペインの表示から検知する。

ペインへの入力と、利用者への通知はしない。
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import threading

    from mindstella.features.claude_input.claude_screen import PaneScreen
    from mindstella.shared.server_context import ResidentContext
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
        ctx: ResidentContext,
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
        raise NotImplementedError

    def _watch_workspace(self, workspace_id: str) -> None:
        """対象のセッションなら画面を参照して記録し、対象でなければ選択待ちの記録を取り除く。"""
        raise NotImplementedError

    def _record_queued_response(self, workspace_id: str, observed: SessionState, last_event_at: float | None) -> None:
        """画面を参照した時点から記録と出来事の受信時刻が変わっていなければ、鍵の中で応答の始まりを記録する。"""
        raise NotImplementedError


def start_activity_watch(
    ctx: ResidentContext, stop: threading.Event, *, is_confirmation_requested: ConfirmationCheck
) -> threading.Thread:
    """待ち受けの直後と間隔ごとに見回る daemon のスレッドを始める。`stop` が立つまで繰り返す。"""
    raise NotImplementedError
