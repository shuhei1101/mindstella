"""claude_balancer.py（アカウントの一覧の取得）の単体テスト。"""

from __future__ import annotations

import io
import json
import urllib.error
from email.message import Message
from typing import override

import pytest

from mindstella.integrations import claude_balancer
from mindstella.integrations.claude_balancer import BalancerUnavailableError
from mindstella.shared import wait_limits

# claude-balancer の常駐の待ち受け先
BASE_URL = "http://127.0.0.1:8770"


class FakeResponse(io.BytesIO):
    """urlopen の戻り値の偽。"""

    def __init__(self, body: bytes, status: int = 200) -> None:
        """本文と状態のコードを持つ。"""
        super().__init__(body)
        self.status = status

    @override
    def __enter__(self) -> FakeResponse:
        """with で使用する。"""
        return self

    @override
    def __exit__(self, *_args: object) -> None:
        """何もしない。"""


def test_fetch_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """accounts を返却する（正常系）。"""
    # 準備
    called: list[tuple[str, float]] = []

    def _urlopen(url: str, timeout: float) -> FakeResponse:
        """URL と上限を記録して本文を返却する。"""
        called.append((url, timeout))
        return FakeResponse(json.dumps({"accounts": [{"account": "a"}]}).encode())

    monkeypatch.setattr(claude_balancer.urllib.request, "urlopen", _urlopen)
    # 実行
    result = claude_balancer.fetch_accounts(BASE_URL)
    # 検証
    assert result == [{"account": "a"}]
    assert called == [(f"{BASE_URL}/accounts?client=mindstella&kind=long", wait_limits.sec("claude_balancer.query"))]


def _raise_url_error(_url: str, timeout: float) -> FakeResponse:
    """つながらない。"""
    msg = "refused"
    raise urllib.error.URLError(msg)


def _raise_timeout(_url: str, timeout: float) -> FakeResponse:
    """上限を過ぎた。"""
    msg = "timed out"
    raise TimeoutError(msg)


def _respond_not_json(_url: str, timeout: float) -> FakeResponse:
    """JSON でない本文を返却する。"""
    return FakeResponse(b"x")


def _respond_not_list(_url: str, timeout: float) -> FakeResponse:
    """accounts が配列でない本文を返却する。"""
    return FakeResponse(b'{"accounts": 1}')


def _raise_http_error(url: str, timeout: float) -> FakeResponse:
    """500 を返却する。"""
    raise urllib.error.HTTPError(url, 500, "error", Message(), None)


@pytest.mark.parametrize(
    "urlopen",
    [
        pytest.param(_raise_url_error, id="url-error"),
        pytest.param(_raise_timeout, id="timeout"),
        pytest.param(_raise_http_error, id="http-500"),
        pytest.param(_respond_not_json, id="not-json"),
        pytest.param(_respond_not_list, id="not-list"),
    ],
)
def test_fetch_accounts_when_unavailable(urlopen: object, monkeypatch: pytest.MonkeyPatch) -> None:
    """つながらない・読み込めないときは BalancerUnavailableError（異常系）。"""
    # 準備
    monkeypatch.setattr(claude_balancer.urllib.request, "urlopen", urlopen)
    # 実行・検証
    with pytest.raises(BalancerUnavailableError):
        claude_balancer.fetch_accounts(BASE_URL)
