"""同じ端末のサービスへの接続を、応答の上限とは別の短い上限で打ち切る。"""

from __future__ import annotations

from collections.abc import Callable
from http.client import HTTPResponse
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    import httpx2

# 要求を送信して応答を返却する関数。`open(要求, timeout=応答の上限の秒数)` で呼ぶ
type OpenRequest = Callable[..., HTTPResponse]

# 応答を待つ上限の名前（`wait_limits.sec` の名前）
type ResponseLimit = Literal["project_index.request", "transcriber.request"]


class ConnectTimeoutError(TimeoutError):
    """接続の上限までに、サービスへ接続できなかった。"""


def build_open_request() -> OpenRequest:
    """環境変数のプロキシを通さずに送信し、接続の上限を超えたら `ConnectTimeoutError` を理由に持つ `URLError` を送出する関数を作る。"""
    raise NotImplementedError


def build_mcp_client(response_limit: ResponseLimit) -> httpx2.AsyncClient:
    """MCP の接続に使用する、接続と応答の上限を分けた HTTP のクライアントを作る。閉じる処理は呼び出し側が行う。"""
    raise NotImplementedError


def failure_reason(error: BaseException, response_limit: ResponseLimit) -> str:
    """通信の失敗の理由を返却する。時間切れなら、超えた上限（接続か応答）の秒数と設定のキーを添える。`ExceptionGroup` は中の例外で判定する。"""
    raise NotImplementedError
