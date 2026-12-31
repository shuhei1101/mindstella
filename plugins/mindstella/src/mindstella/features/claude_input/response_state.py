"""MindStella のセッションが応答の途中かを、入力を確定した時刻と、応答中の表示の有無から判定する。

時刻はメモリに `time.monotonic()` の値で持つ（端末の時計の巻き戻りの影響を受けない）。
停止・再起動・動いていないセッションの見回りが、同じ判定を使用する。
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Literal

from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable

# 応答の段階（応答の途中・応答していない・応答の終わりのフックが届かなかった）
ResponsePhase = Literal["responding", "idle", "end_missed"]

# Claude Code への入力の結果（届いた・未確認・失敗・書きかけの文がある・入力欄が無い・終わっている・見送り）
InputOutcome = Literal["delivered", "unconfirmed", "failed", "draft", "dialog", "ended", "skipped"]

# 確定した入力の種類（取り込んでいない送信の通知・ほかの入力）
InputKind = Literal["notice", "other"]


class ResponseTracker:
    """MindStella のセッションごとに、入力を確定した時刻と、応答中の表示が無くなった時刻を持つ。"""

    def __init__(
        self,
        *,
        start_timeout: float | None = None,
        stall_timeout: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """待つ上限と時計を受ける。上限を省いた場合は、設定された待ちの上限を使用する。"""
        self._start_timeout = (
            wait_limits.sec("claude_input.response_start")
            if start_timeout is None
            else start_timeout
        )
        self.stall_timeout: float = (
            wait_limits.sec("claude_input.stall") if stall_timeout is None else stall_timeout
        )
        self._clock = clock
        self._guard = threading.Lock()
        # MindStella のセッションの ID → 最後に確定した入力の時刻と種類
        self._awaiting: dict[str, tuple[float, InputKind]] = {}
        # MindStella のセッションの ID → 応答の途中の記録があるのに、応答中の表示が無い画面を最初に見つけた時刻
        self._quiet_since: dict[str, float] = {}
        # MindStella のセッションの ID → 応答の始まりか終わりの出来事を最後に受信した時刻
        self._last_event_at: dict[str, float] = {}
        # 利用者の選択を待って止まっている MindStella のセッションの ID
        self._choosing: set[str] = set()

    def input_confirmed(self, session_id: str, kind: InputKind) -> None:
        """応答を始める入力の確定を、`Enter` を送信する直前に記録する。"""
        with self._guard:
            self._awaiting[session_id] = (self._clock(), kind)

    def input_cancelled(self, session_id: str) -> None:
        """`Enter` を送信できなかった入力の確定の記録を削除する。"""
        with self._guard:
            self._awaiting.pop(session_id, None)

    def response_started(self, session_id: str) -> InputKind | None:
        """応答の始まりを受けて確定の記録を削除し、その入力の種類を返却する。記録が無ければ None。"""
        with self._guard:
            awaiting = self._awaiting.pop(session_id, None)
        return None if awaiting is None else awaiting[1]

    def event_received(self, session_id: str) -> None:
        """応答の始まりか終わりの出来事を受信した時刻を記録し、選択を待っている記録を取り除く。"""
        with self._guard:
            self._choosing.discard(session_id)
            self._last_event_at[session_id] = self._clock()

    def last_event_at(self, session_id: str) -> float | None:
        """応答の始まりか終わりの出来事を最後に受信した時刻を返却する。受信していなければ None。"""
        with self._guard:
            return self._last_event_at.get(session_id)

    def is_awaiting_start(self, session_id: str) -> bool:
        """入力を確定してから、応答の始まりが届くのを待っている（待つ上限を過ぎていない）かを返却する。"""
        with self._guard:
            awaiting = self._awaiting.get(session_id)
            return awaiting is not None and self._clock() - awaiting[0] < self._start_timeout

    def set_waiting_for_choice(self, session_id: str, *, waiting: bool) -> None:
        """利用者の選択を待って止まっているかを記録する。"""
        with self._guard:
            if waiting:
                self._choosing.add(session_id)
            else:
                self._choosing.discard(session_id)

    def is_waiting_for_choice(self, session_id: str) -> bool:
        """利用者の選択を待って止まっているかを返却する。記録が無ければ偽。"""
        with self._guard:
            return session_id in self._choosing

    def observe(
        self, session_id: str, *, recorded: Callable[[], bool], showing: bool | None
    ) -> ResponsePhase:
        """応答の途中の記録と、画面の応答中の表示（画面を参照できなければ None）から、応答の段階を返却する。

        `recorded` は、今の記録を参照する関数。応答の始まりは、記録した後に待ちを削除するため、待ち・記録の順に参照すれば見落とさない。
        """
        with self._guard:
            awaiting = self._awaiting.get(session_id)
        is_recorded = recorded()
        with self._guard:
            now = self._clock()
            if is_recorded:
                return self._observe_recorded(session_id, now, showing=showing)
            self._quiet_since.pop(session_id, None)
            # 始まりのフックが届かない応答（待ち行列の入力の応答）
            if showing:
                return "responding"
            # 入力を確定した後、応答の始まりが届くのを待っている
            if awaiting is not None and now - awaiting[0] < self._start_timeout:
                return "responding"
            # 待つ上限を過ぎた: 応答が始まらなかったものとして扱う（参照した後の新しい入力の待ちは残す）
            if self._awaiting.get(session_id) == awaiting:
                self._awaiting.pop(session_id, None)
            return "idle"

    def _observe_recorded(self, session_id: str, now: float, *, showing: bool | None) -> ResponsePhase:
        """応答の途中の記録がある場合の段階を返却する（鍵は呼ぶ側が取る）。"""
        # 応答中の表示があるか、画面から判別できない: 記録のとおりに扱う
        if showing is not False:
            self._quiet_since.pop(session_id, None)
            return "responding"
        since = self._quiet_since.setdefault(session_id, now)
        if now - since < self.stall_timeout:
            return "responding"
        # 応答中の表示が無い画面が続いた: 応答の終わりのフックが届かなかった
        del self._quiet_since[session_id]
        return "end_missed"
