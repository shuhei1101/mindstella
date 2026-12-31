"""同じ端末のサービスへの接続を、応答の上限とは別の短い上限で打ち切る。"""

from __future__ import annotations

import urllib.request
from collections.abc import Callable
from http.client import HTTPConnection, HTTPResponse
from typing import Literal, cast, override

import httpx2

from mindstella.shared import wait_limits

# 接続を待つ上限の名前（`wait_limits.sec` の名前）
_CONNECT_LIMIT = "local_service.connect"

# 要求を送信して応答を返却する関数。`open(要求, timeout=応答の上限の秒数)` で呼ぶ
type OpenRequest = Callable[..., HTTPResponse]

# 応答を待つ上限の名前（`wait_limits.sec` の名前）
type ResponseLimit = Literal["project_index.request", "transcriber.request"]


class ConnectTimeoutError(TimeoutError):
    """接続の上限までに、サービスへ接続できなかった。"""


class _LimitedConnection(HTTPConnection):
    """接続する間だけ、応答の上限の代わりに接続の上限を適用する。"""

    @override
    def connect(self) -> None:
        """接続の上限までに接続し、応答の上限へ戻す。"""
        response_sec = self.timeout
        self.timeout = wait_limits.sec(_CONNECT_LIMIT)
        try:
            super().connect()
        except TimeoutError as error:
            raise ConnectTimeoutError(str(error)) from error
        finally:
            self.timeout = response_sec
        self.sock.settimeout(response_sec)


class _LimitedHandler(urllib.request.HTTPHandler):
    """http の要求を、接続の上限を適用した接続で送信する。"""

    @override
    def http_open(self, req: urllib.request.Request) -> HTTPResponse:
        """1 回の要求を送信する。"""
        return self.do_open(_LimitedConnection, req)


def build_open_request() -> OpenRequest:
    """環境変数のプロキシを通さずに送信し、接続の上限を超えたら `ConnectTimeoutError` を理由に持つ `URLError` を送出する関数を作る。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _LimitedHandler).open


def build_mcp_client(response_limit: ResponseLimit) -> httpx2.AsyncClient:
    """MCP の接続に使用する、接続と応答の上限を分けた HTTP のクライアントを作る。閉じる処理は呼び出し側が行う。"""
    limits = httpx2.Timeout(wait_limits.sec(response_limit), connect=wait_limits.sec(_CONNECT_LIMIT))
    # 同じ端末への接続のため、環境変数のプロキシを通さない
    return httpx2.AsyncClient(timeout=limits, trust_env=False)


def failure_reason(error: BaseException, response_limit: ResponseLimit) -> str:
    """通信の失敗の理由を返却する。時間切れなら、超えた上限（接続か応答）の秒数と設定のキーを添える。`ExceptionGroup` は中の例外で判定する。"""
    cause = _cause_of(error)
    # 接続の時間切れ
    if isinstance(cause, (ConnectTimeoutError, httpx2.ConnectTimeout)):
        return f"時間切れ: {wait_limits.describe(_CONNECT_LIMIT)}"
    # httpx2 の時間切れは標準の TimeoutError を継承しない
    if isinstance(cause, httpx2.TimeoutException):
        return f"時間切れ: {wait_limits.describe(response_limit)}"
    return wait_limits.failure_reason(cause, wait_limits.describe(response_limit))


def _cause_of(error: BaseException) -> BaseException:
    """`ExceptionGroup` の最初の例外か、`URLError` の理由の例外を返却する。どちらでもなければそのまま。"""
    if isinstance(error, BaseExceptionGroup):
        return _cause_of(cast("BaseExceptionGroup[BaseException]", error).exceptions[0])
    reason: object = getattr(error, "reason", None)
    return reason if isinstance(reason, BaseException) else error
