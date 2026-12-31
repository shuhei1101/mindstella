"""stop_after_response.py（応答を送信し終えてから終了を始めるミドルウェアと、要求ごとの停止の記録）の単体テスト。"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

import pytest

from mindstella.server import stop_after_response

if TYPE_CHECKING:
    from collections.abc import MutableMapping

    from starlette.types import ASGIApp, Message, Receive, Scope, Send


class _Counter:
    """終了を始める関数の代わりに、呼ばれた回数を数える。"""

    def __init__(self) -> None:
        """回数を 0 から始める。"""
        self.calls = 0

    def __call__(self) -> None:
        """回数を 1 増やす。"""
        self.calls += 1


async def _receive() -> Message:
    """本文の無い要求を返却する。"""
    return {"type": "http.request", "body": b"", "more_body": False}


async def _send(message: Message) -> None:
    """応答を捨てる。"""


def _call(app: ASGIApp, begin_stop: _Counter, scope: Scope, send: Send = _send) -> None:
    """app を包んだミドルウェアで、scope の要求を 1 つ処理する。"""
    middleware = stop_after_response.StopAfterResponse(app, begin_stop=begin_stop)

    async def _run() -> None:
        """要求の処理が終わるまで待つ。"""
        await middleware(scope, _receive, send)

    asyncio.run(_run())


def _http_scope() -> MutableMapping[str, object]:
    """HTTP の要求の接続の情報。"""
    return {"type": "http"}


def test_request() -> None:
    """処理の途中の要求では、終了を始めない（正常系）。"""
    # 準備
    begin_stop = _Counter()
    ticket = stop_after_response.StopTicket(begin_stop)
    # 実行
    ticket.request()
    # 検証
    assert begin_stop.calls == 0


def test_request_when_finished() -> None:
    """呼び出し側が先に切断して処理が終わっていれば、記録した時点で始める（正常系）。"""
    # 準備
    begin_stop = _Counter()
    ticket = stop_after_response.StopTicket(begin_stop)
    ticket.finish()
    # 実行
    ticket.request()
    first_calls = begin_stop.calls
    ticket.request()
    # 検証
    assert first_calls == 1
    assert begin_stop.calls == 1


@pytest.mark.parametrize(
    ("requests", "expected_calls"),
    [pytest.param(1, 1, id="requested"), pytest.param(0, 0, id="not_requested")],
)
def test_finish(requests: int, expected_calls: int) -> None:
    """停止の要求がある場合のみ始める（正常系）。"""
    # 準備
    begin_stop = _Counter()
    ticket = stop_after_response.StopTicket(begin_stop)
    _request_times(ticket, requests)
    # 実行
    ticket.finish()
    # 検証
    assert begin_stop.calls == expected_calls


def _request_times(ticket: stop_after_response.StopTicket, times: int) -> None:
    """停止の要求を times 回記録する。"""
    for _ in range(times):
        ticket.request()


def test_call() -> None:
    """応答の最後を送信し終えてから始める（正常系）。"""
    # 準備
    begin_stop = _Counter()
    calls_at_send: list[int] = []

    async def _app(scope: Scope, receive: Receive, send: Send) -> None:
        """停止を依頼してから、本文を 2 回に分けて送信する。"""
        stop_after_response.request_stop(scope)
        await send({"type": "http.response.body", "body": b"a", "more_body": True})
        await send({"type": "http.response.body", "body": b"b", "more_body": False})

    async def _recording_send(message: Message) -> None:
        """呼ばれた時点の、終了を始めた回数を記録する。"""
        calls_at_send.append(begin_stop.calls)

    # 実行
    _call(_app, begin_stop, _http_scope(), _recording_send)
    # 検証
    assert calls_at_send == [0, 0]
    assert begin_stop.calls == 1


def test_call_when_not_requested() -> None:
    """停止の要求が無い要求では始めない（正常系）。"""
    # 準備
    begin_stop = _Counter()

    async def _app(scope: Scope, receive: Receive, send: Send) -> None:
        """停止を依頼せずに、本文を送信する。"""
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    first, second = _http_scope(), _http_scope()
    # 実行
    _call(_app, begin_stop, first)
    _call(_app, begin_stop, second)
    # 検証
    assert begin_stop.calls == 0
    assert isinstance(first[stop_after_response.STOP_TICKET_KEY], stop_after_response.StopTicket)
    assert first[stop_after_response.STOP_TICKET_KEY] is not second[stop_after_response.STOP_TICKET_KEY]


def test_call_when_app_raises() -> None:
    """例外で終わっても始め、例外を伝える（異常系）。"""
    # 準備
    begin_stop = _Counter()

    async def _app(scope: Scope, receive: Receive, send: Send) -> None:
        """停止を依頼してから失敗する。"""
        stop_after_response.request_stop(scope)
        msg = "途中の失敗"
        raise RuntimeError(msg)

    # 実行・検証
    with pytest.raises(RuntimeError, match="途中の失敗"):
        _call(_app, begin_stop, _http_scope())
    assert begin_stop.calls == 1


def test_call_when_lifespan() -> None:
    """HTTP でない接続には記録を入れない（正常系）。"""
    # 準備
    begin_stop = _Counter()
    received: list[Scope] = []

    async def _app(scope: Scope, receive: Receive, send: Send) -> None:
        """受けた接続の情報を記録する。"""
        received.append(scope)

    scope: Scope = {"type": "lifespan"}
    # 実行
    _call(_app, begin_stop, scope)
    # 検証
    assert received == [scope]
    assert stop_after_response.STOP_TICKET_KEY not in scope
