"""API のエラーで途切れた応答を、待ち時間を空けて再開する。再開できなければ、理由ごとに 1 回だけ利用者へ通知する。

動いていないセッションの見回りのスレッドから呼ばれる。
"""

from __future__ import annotations

import random
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.claude_input.claude_screen import PaneScreen
    from mindstella.features.claude_input.response_failure_records import FailureNoticeReason
    from mindstella.features.sessions.api_error_policy import ResumeLimits
    from mindstella.shared.server_context import ResidentContext
    from mindstella.shared.state import SessionState


class ApiErrorResumer:
    """見回りの間で引き継ぐ時刻を持ち、失敗で終わった応答の再開か通知をする。見回りのスレッドだけが使用する。"""

    def __init__(
        self,
        ctx: ResidentContext,
        *,
        limits: ResumeLimits,
        clock: Callable[[], float] = time.monotonic,
        draw: Callable[[], float] = random.random,
    ) -> None:
        """常駐サーバーの文脈・待ち時間と上限・時計・0 以上 1 未満の乱数を返却する関数を受ける。"""
        raise NotImplementedError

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
        raise NotImplementedError

    def confirm_remaining(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen
    ) -> bool:
        """入力欄に再開の文のみが残っていれば、Enter のみで確定して真を返却する。"""
        raise NotImplementedError

    def is_notified(
        self, workspace_id: str, current: SessionState, reason: FailureNoticeReason
    ) -> bool:
        """送信が無い間に、同じ理由を通知済みかを返却する。"""
        raise NotImplementedError

    def forget(self, session_id: str) -> None:
        """MindStella のセッションの時刻の記録を削除する。"""
        raise NotImplementedError
