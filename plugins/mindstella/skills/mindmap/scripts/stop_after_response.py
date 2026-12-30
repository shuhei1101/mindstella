"""応答を送信し終えてから常駐サーバーの終了を始めるための、ASGI のミドルウェアと要求ごとの停止の記録。

`server.py` の `main` がミドルウェアを加え、`server_stop` のツールが `request_stop` で停止を依頼する。
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Callable

    from starlette.types import ASGIApp, Receive, Scope, Send

# ASGI の scope に、その要求の停止の記録を入れるキー
# mcp は、ミドルウェアが scope に入れた値を、ツールの `ctx.request_context.request.scope` へ引き渡す（mcp 2.3.0 と uvicorn で確認）
STOP_TICKET_KEY = "mindstella.stop_ticket"


class StopTicket:
    """HTTP の要求 1 つの、停止の要求の有無と処理の終わりを持ち、両方がそろった時点で終了を 1 回のみ始める。

    ツールは作業スレッドで、要求の処理はイベントループで進むため、どちらが先でも、後に記録した側が終了を始める。
    """

    def __init__(self, begin_stop: Callable[[], None]) -> None:
        """終了を始める関数を持つ。"""
        self._begin_stop = begin_stop
        self._guard = threading.Lock()
        self._requested = False
        self._finished = False

    def request(self) -> None:
        """停止の要求を記録し、要求の処理が既に終わっていれば、直ちに終了を始める。"""
        with self._guard:
            # 既に記録している: 終了を 2 回始めない
            if self._requested:
                return
            self._requested = True
            finished = self._finished
        # 呼び出し側が先に切断して、処理が終わっている
        if finished:
            self._begin_stop()

    def finish(self) -> None:
        """要求の処理の終わりを記録し、停止の要求があれば終了を始める。"""
        with self._guard:
            self._finished = True
            requested = self._requested
        if requested:
            self._begin_stop()


class StopAfterResponse:
    """HTTP の要求ごとに停止の記録を scope に入れ、アプリの処理が終わったら記録する ASGI のミドルウェア。"""

    def __init__(self, app: ASGIApp, *, begin_stop: Callable[[], None]) -> None:
        """包むアプリと、終了を始める関数を持つ。"""
        self._app = app
        self._begin_stop = begin_stop

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """アプリの処理が、応答の送信・切断・例外のどれで終わっても、処理の終わりを記録する。"""
        # HTTP の要求でない（起動と終了の通知）: 停止の記録を持たせない
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        ticket = StopTicket(self._begin_stop)
        scope[STOP_TICKET_KEY] = ticket
        try:
            await self._app(scope, receive, send)
        finally:
            ticket.finish()


def request_stop(scope: Scope) -> None:
    """要求の scope にある停止の記録へ、応答の後の停止を依頼する。"""
    ticket = cast("StopTicket", scope[STOP_TICKET_KEY])
    ticket.request()
