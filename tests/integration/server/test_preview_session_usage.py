"""使用中のアカウントの利用枠（GET /w/{workspace}/api/session/usage）の結合テスト。"""

from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, override

import pytest

from json_values import as_dict, as_str
from workspace_fixtures import LISTEN_HOST, unreachable_port

from .response_helpers import replace_json

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from contextlib import AbstractContextManager

    from session_fixtures import FakeBalancerApi, SessionWorld

# 使用中のアカウントと、ほかのアカウントの利用枠
FIVE_HOUR = {"utilization": 24.0, "resetsAt": "2026-12-31T20:00:00Z"}
SEVEN_DAY = {"utilization": 27.0, "resetsAt": "2027-01-05T00:00:00Z"}
ROW_A: dict[str, object] = {"account": "A", "unavailableReason": None, "fiveHour": FIVE_HOUR, "sevenDay": SEVEN_DAY}
ROW_B: dict[str, object] = {
    "account": "B",
    "unavailableReason": None,
    "fiveHour": {"utilization": 91.0, "resetsAt": "2026-12-31T21:00:00Z"},
    "sevenDay": {"utilization": 92.0, "resetsAt": "2027-01-06T00:00:00Z"},
}

# 画面へ返却する、アカウント A の利用枠
SHOWN_FIVE_HOUR = {"used_percentage": 24.0, "resets_at": "2026-12-31T20:00:00Z"}
SHOWN_SEVEN_DAY = {"used_percentage": 27.0, "resets_at": "2027-01-05T00:00:00Z"}

# 問い合わせを待つ上限の秒数（設定できる最小の値）と、その間にほかの要求が応答するまでの秒数
QUERY_TIMEOUT_SEC = 10
OTHER_REQUEST_SEC = 1.5
TIMEOUT_REASON = f"{QUERY_TIMEOUT_SEC} 秒（設定のキー: claude_balancer.query.timeout_sec）"

# 受けないホスト名
REJECTED_HOST = "evil.example.test"


def _running(world: SessionWorld, url: str) -> str:
    """claude-balancer の待ち受け先を url にし、アカウント A でセッションを起動して、ワークスペースの ID を返却する。"""
    world.write_home_settings(f"claude_balancer:\n  url: {url}\n  query:\n    timeout_sec: {QUERY_TIMEOUT_SEC}\n")
    world.set_balancer_accounts("A")
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id)
    assert status == 201, created
    return workspace_id


def _usage_path(workspace_id: str) -> str:
    """使用中のアカウントの利用枠の経路。"""
    return f"/w/{workspace_id}/api/session/usage"


def test_normal(session_world: SessionWorld, balancer_api: FakeBalancerApi) -> None:
    """使用中のアカウントの 2 つの利用枠のみを返却する（正常系）。"""
    # 準備
    balancer_api.accounts = [ROW_B, ROW_A]
    workspace_id = _running(session_world, balancer_api.url)
    # 実行
    status, body = session_world.api("GET", _usage_path(workspace_id))
    # 検証（ほかのアカウントの名前と、設定のフォルダのパスを含まない）
    assert (status, body) == (200, {"five_hour": SHOWN_FIVE_HOUR, "seven_day": SHOWN_SEVEN_DAY})


@pytest.mark.parametrize(
    ("accounts", "expected"),
    [
        pytest.param([{**ROW_A, "fiveHour": None}], (None, SHOWN_SEVEN_DAY), id="five-hour"),
        pytest.param([{**ROW_A, "fiveHour": None, "sevenDay": None}], (None, None), id="both"),
        pytest.param([ROW_B], (None, None), id="no-row"),
    ],
)
def test_normal_when_usage_missing(
    session_world: SessionWorld,
    balancer_api: FakeBalancerApi,
    accounts: list[dict[str, object]],
    expected: tuple[object, object],
) -> None:
    """値の無い利用枠のみを null で返却する（正常系）。"""
    # 準備
    balancer_api.accounts = accounts
    workspace_id = _running(session_world, balancer_api.url)
    # 実行
    status, body = session_world.api("GET", _usage_path(workspace_id))
    # 検証
    assert (status, (body["five_hour"], body["seven_day"])) == (200, expected)


def _clear_account(world: SessionWorld, workspace_id: str) -> None:
    """claude-balancer を経由していないセッションにする。"""
    session = as_dict(world.read_session(workspace_id))
    replace_json(world.session_file(workspace_id), {**session, "balancer_account": None})


def _mark_stopped(world: SessionWorld, workspace_id: str) -> None:
    """止まったセッションにする。"""
    session = as_dict(world.read_session(workspace_id))
    replace_json(world.session_file(workspace_id), {**session, "status": "stopped"})


def _remove_session(world: SessionWorld, workspace_id: str) -> None:
    """セッションの無いワークスペースにする。"""
    world.session_file(workspace_id).unlink()


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(_clear_account, id="no-account"),
        pytest.param(_mark_stopped, id="stopped"),
        pytest.param(_remove_session, id="no-session"),
    ],
)
def test_normal_when_no_balancer_account(
    session_world: SessionWorld, balancer_api: FakeBalancerApi, arrange: Callable[[SessionWorld, str], None]
) -> None:
    """対象のアカウントが無ければ、問い合わせずに null を返却する（正常系）。"""
    # 準備
    balancer_api.accounts = [ROW_A]
    workspace_id = _running(session_world, balancer_api.url)
    arrange(session_world, workspace_id)
    balancer_api.requests.clear()
    # 実行
    result = session_world.api("GET", _usage_path(workspace_id))
    # 検証
    assert result == (200, {"five_hour": None, "seven_day": None})
    assert balancer_api.requests == []


class _FailingBalancer:
    """決めた失敗をする claude-balancer の Mock。"""

    def __init__(self, status: int, payload: object, *, held: bool) -> None:
        """空きポートで待ち受ける。held が真なら、close まで応答しない。"""
        self._release = threading.Event()
        # 1 件目の要求を受けた合図
        self.received = threading.Event()
        release, received = self._release, self.received

        class Handler(BaseHTTPRequestHandler):
            """決めた応答を返却する。"""

            def do_GET(self) -> None:
                """応答を返却する。"""
                received.set()
                if held:
                    release.wait()
                    return
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """要求ごとの記録を出さない。"""

        self._server = ThreadingHTTPServer((LISTEN_HOST, 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        self.url = f"http://{LISTEN_HOST}:{self._server.server_address[1]}"

    def close(self) -> None:
        """待たせている応答を終え、待ち受けを止める。"""
        self._release.set()
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def failing_balancer() -> Iterator[Callable[..., _FailingBalancer]]:
    """決めた失敗をする Mock を起動する関数を返却し、テストの後で閉じる。"""
    started: list[_FailingBalancer] = []

    def _start(status: int = 200, payload: object = None, *, held: bool = False) -> _FailingBalancer:
        """Mock を起動する。"""
        started.append(_FailingBalancer(status, payload, held=held))
        return started[-1]

    yield _start
    for fake in started:
        fake.close()


@contextmanager
def _refused(_start: Callable[..., _FailingBalancer]) -> Generator[str]:
    """待ち受けの無い URL を返却する。"""
    with unreachable_port() as port:
        yield f"http://{LISTEN_HOST}:{port}"


@contextmanager
def _held(start: Callable[..., _FailingBalancer]) -> Generator[str]:
    """応答しない待ち受けの URL を返却する。"""
    yield start(held=True).url


@contextmanager
def _server_error(start: Callable[..., _FailingBalancer]) -> Generator[str]:
    """500 を返却する待ち受けの URL を返却する。"""
    yield start(500, {}).url


@contextmanager
def _no_accounts(start: Callable[..., _FailingBalancer]) -> Generator[str]:
    """accounts の無い JSON を返却する待ち受けの URL を返却する。"""
    yield start(200, {}).url


@pytest.mark.parametrize(
    ("arrange", "reason"),
    [
        pytest.param(_refused, "Connection refused", id="refused"),
        pytest.param(_server_error, "Internal Server Error", id="server-error"),
        pytest.param(_no_accounts, "accounts が配列ではありません", id="no-accounts"),
        pytest.param(_held, TIMEOUT_REASON, id="timeout"),
    ],
)
def test_error_when_balancer_unavailable(
    session_world: SessionWorld,
    failing_balancer: Callable[..., _FailingBalancer],
    arrange: Callable[[Callable[..., _FailingBalancer]], AbstractContextManager[str]],
    reason: str,
) -> None:
    """取得できない理由を返却する（異常系）。"""
    with arrange(failing_balancer) as url:
        # 準備
        workspace_id = _running(session_world, url)
        # 実行
        status, body = session_world.api("GET", _usage_path(workspace_id))
    # 検証
    assert status == 502
    assert reason in as_str(body["detail"])


def test_error_when_balancer_slow(
    session_world: SessionWorld, failing_balancer: Callable[..., _FailingBalancer]
) -> None:
    """claude-balancer の応答を待つ間も、セッションの状態を返却する（異常系）。"""
    # 準備
    fake = failing_balancer(held=True)
    workspace_id = _running(session_world, fake.url)
    results: list[int] = []
    request = threading.Thread(
        target=lambda: results.append(session_world.api("GET", _usage_path(workspace_id))[0])
    )
    # 実行（問い合わせが届いた後に、セッションの状態を取得する）
    request.start()
    received = fake.received.wait(OTHER_REQUEST_SEC)
    before = time.monotonic()
    status, _session = session_world.api("GET", f"/w/{workspace_id}/api/session")
    elapsed = time.monotonic() - before
    waiting = list(results)
    request.join()
    # 検証
    assert received is True
    assert (status, waiting, results) == (200, [], [502])
    assert elapsed < OTHER_REQUEST_SEC


def test_error_when_host_rejected(session_world: SessionWorld, balancer_api: FakeBalancerApi) -> None:
    """受けないホストの要求を断り、問い合わせない（異常系）。"""
    # 準備
    balancer_api.accounts = [ROW_A]
    workspace_id = _running(session_world, balancer_api.url)
    balancer_api.requests.clear()
    # 実行
    status, _body = session_world.api(
        "GET", _usage_path(workspace_id), host=f"{REJECTED_HOST}:{session_world.port}"
    )
    # 検証
    assert (status, balancer_api.requests) == (403, [])
