"""local_service.py（端末内のサービスへの接続の上限の適用と、失敗の理由）の単体テスト。"""

from __future__ import annotations

import asyncio
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, override

import httpx2
import pytest

import port_helpers
from mindstella.integrations import local_service
from mindstella.integrations.local_service import ConnectTimeoutError
from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Iterator

# 遅いサーバーが応答するまでの秒数
RESPONSE_DELAY_SEC = 0.6


class _SlowHandler(BaseHTTPRequestHandler):
    """接続はすぐに受理し、決めた秒数の後に応答する。"""

    def do_GET(self) -> None:
        """待ってから 200 を返却する。"""
        time.sleep(RESPONSE_DELAY_SEC)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    @override
    def log_message(self, format: str, *args: object) -> None:
        """記録を出さない。"""


@pytest.fixture
def slow_url() -> Iterator[str]:
    """遅いサーバーを起動し、URL を返却する。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


@pytest.fixture
def unaccepted_url() -> Iterator[str]:
    """接続を拒否も受理もしないポートの URL を返却する。"""
    with port_helpers.unaccepted_port() as port:
        yield f"http://127.0.0.1:{port}/"


def _get(url: str, response_limit: local_service.ResponseLimit = "transcriber.request") -> int:
    """MCP の接続に使用するクライアントで 1 回要求し、ステータスを返却する。"""

    async def call() -> int:
        async with local_service.build_mcp_client(response_limit) as client:
            return (await client.get(url)).status_code

    return asyncio.run(call())


def test_build_open_request(monkeypatch: pytest.MonkeyPatch, slow_url: str) -> None:
    """応答が接続の上限より遅くても、応答の上限まで待つ（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2})
    open_request = local_service.build_open_request()
    # 実行
    with open_request(urllib.request.Request(slow_url), timeout=10.0) as response:
        result = (response.status, response.read())
    # 検証
    assert result == (200, b"ok")


def test_build_open_request_when_proxy_set(monkeypatch: pytest.MonkeyPatch, slow_url: str, unaccepted_url: str) -> None:
    """環境変数のプロキシを通さない（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2})
    monkeypatch.setenv("http_proxy", unaccepted_url)
    open_request = local_service.build_open_request()
    # 実行
    with open_request(urllib.request.Request(slow_url), timeout=10.0) as response:
        result = response.status
    # 検証
    assert result == 200


def test_build_open_request_when_not_accepted(monkeypatch: pytest.MonkeyPatch, unaccepted_url: str) -> None:
    """接続の上限を超えたら、応答の上限まで待たずに ConnectTimeoutError を理由に持つ URLError（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2})
    open_request = local_service.build_open_request()
    started = time.monotonic()
    # 実行・検証
    with pytest.raises(urllib.error.URLError) as raised:
        open_request(urllib.request.Request(unaccepted_url), timeout=60.0)
    assert isinstance(raised.value.reason, ConnectTimeoutError)
    assert time.monotonic() - started < 10


def test_build_open_request_when_response_timed_out(monkeypatch: pytest.MonkeyPatch, slow_url: str) -> None:
    """応答の上限を超えたら、接続の時間切れと異なる TimeoutError（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 5.0})
    open_request = local_service.build_open_request()
    # 実行・検証
    with pytest.raises(TimeoutError) as raised:
        open_request(urllib.request.Request(slow_url), timeout=0.2)
    assert not isinstance(raised.value, ConnectTimeoutError)


def test_build_mcp_client(monkeypatch: pytest.MonkeyPatch, slow_url: str) -> None:
    """応答が接続の上限より遅くても、応答の上限まで待つ（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2, "transcriber.request": 10.0})
    # 実行
    result = _get(slow_url)
    # 検証
    assert result == 200


def test_build_mcp_client_when_proxy_set(monkeypatch: pytest.MonkeyPatch, slow_url: str, unaccepted_url: str) -> None:
    """環境変数のプロキシを通さない（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2, "transcriber.request": 10.0})
    monkeypatch.setenv("http_proxy", unaccepted_url)
    # 実行
    result = _get(slow_url)
    # 検証
    assert result == 200


def test_build_mcp_client_when_not_accepted(monkeypatch: pytest.MonkeyPatch, unaccepted_url: str) -> None:
    """接続の上限を超えたら、応答の上限まで待たずに打ち切る（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2, "transcriber.request": 60.0})
    started = time.monotonic()
    # 実行・検証
    with pytest.raises(httpx2.ConnectTimeout):
        _get(unaccepted_url)
    assert time.monotonic() - started < 10


def test_build_mcp_client_when_response_timed_out(monkeypatch: pytest.MonkeyPatch, slow_url: str) -> None:
    """指定した名前の応答の上限で打ち切る（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 5.0, "project_index.request": 0.2})
    # 実行・検証
    with pytest.raises(httpx2.ReadTimeout):
        _get(slow_url, "project_index.request")


CONNECT_REASON = "時間切れ: 2 秒（設定のキー: local_service.connect.timeout_sec）"
RESPONSE_REASON = "時間切れ: 90 秒（設定のキー: transcriber.request.timeout_sec）"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(urllib.error.URLError(ConnectTimeoutError()), CONNECT_REASON, id="url_connect"),
        pytest.param(httpx2.ConnectTimeout(""), CONNECT_REASON, id="httpx2_connect"),
        pytest.param(
            ExceptionGroup("外側", [ExceptionGroup("内側", [httpx2.ConnectTimeout("")])]), CONNECT_REASON, id="group_connect"
        ),
        pytest.param(TimeoutError("timed out"), RESPONSE_REASON, id="response"),
        pytest.param(urllib.error.URLError(TimeoutError("timed out")), RESPONSE_REASON, id="url_response"),
        pytest.param(ExceptionGroup("外側", [httpx2.ReadTimeout("")]), RESPONSE_REASON, id="group_response"),
        pytest.param(urllib.error.URLError("refused"), "refused", id="refused"),
        pytest.param(ExceptionGroup("外側", [httpx2.ConnectError("All attempts failed")]), "All attempts failed", id="group_refused"),
    ],
)
def test_failure_reason(monkeypatch: pytest.MonkeyPatch, error: Exception, expected: str) -> None:
    """時間切れなら、超えた上限の秒数と設定のキーを添える（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 2.0, "transcriber.request": 90.0})
    # 実行
    result = local_service.failure_reason(error, "transcriber.request")
    # 検証
    assert result == expected
