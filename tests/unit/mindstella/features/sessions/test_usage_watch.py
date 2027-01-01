"""usage_watch.py（利用枠の見回り）の単体テスト。"""

from __future__ import annotations

import dataclasses
import io
import json
import logging
import threading
import time
import urllib.error
from email.message import Message
from typing import TYPE_CHECKING, override

import pytest

from context_fixtures import FakeContext
from fakes import ignoring_args
from mindstella.features.claude_input import response_records
from mindstella.features.claude_input.response_records import (
    BackgroundTask,
    ResponseRecord,
    SessionCron,
)
from mindstella.features.sessions import usage_watch
from mindstella.features.sessions.usage_watch import BalancerUnavailableError
from mindstella.shared import state, wait_limits
from mindstella.shared.state import SessionState
from wait_helpers import set_defaults

if TYPE_CHECKING:
    from pathlib import Path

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


def _session(workspace: str, **changes: object) -> SessionState:
    """running の MindStella のセッションの状態を作る。"""
    session = SessionState(
        session=f"S-{workspace}",
        status="running",
        started_at="2026-11-19T00:00:00+00:00",
        balancer_account="A",
    )
    return session.replace(**changes)


# 貸せる・貸せないアカウントの lease
AVAILABLE: dict[str, object] = {"available": True, "blockReason": None}
BLOCKED: dict[str, object] = {"available": False, "blockReason": "five_hour_over_long_threshold"}


def _accounts(
    a_reason: str | None,
    b_reason: str | None,
    *,
    a_lease: dict[str, object] = BLOCKED,
    b_lease: dict[str, object] | None = AVAILABLE,
) -> list[dict[str, object]]:
    """アカウント A・B の行を作る。"""
    return [
        {"account": "A", "unavailableReason": a_reason, "lease": a_lease},
        {"account": "B", "unavailableReason": b_reason, "lease": b_lease},
    ]


def test_fetch_accounts(monkeypatch: pytest.MonkeyPatch) -> None:
    """accounts を返却する（正常系）。"""
    # 準備
    called: list[tuple[str, float]] = []

    def _urlopen(url: str, timeout: float) -> FakeResponse:
        """URL と上限を記録して本文を返却する。"""
        called.append((url, timeout))
        return FakeResponse(json.dumps({"accounts": [{"account": "a"}]}).encode())

    monkeypatch.setattr(usage_watch.urllib.request, "urlopen", _urlopen)
    # 実行
    result = usage_watch.fetch_accounts(BASE_URL)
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
    monkeypatch.setattr(usage_watch.urllib.request, "urlopen", urlopen)
    # 実行・検証
    with pytest.raises(BalancerUnavailableError):
        usage_watch.fetch_accounts(BASE_URL)


@pytest.mark.parametrize(
    ("session", "accounts", "release_on_limit", "expected"),
    [
        pytest.param(
            _session("w"),
            _accounts("five_hour_over_threshold", None),
            True,
            ["w"],
            id="five-hour",
        ),
        pytest.param(
            _session("w"),
            _accounts("seven_day_over_threshold", None),
            True,
            ["w"],
            id="seven-day",
        ),
        pytest.param(
            _session("w"),
            _accounts("five_hour_over_threshold", "seven_day_over_threshold", b_lease=BLOCKED),
            True,
            [],
            id="no-other-account",
        ),
        pytest.param(
            _session("w"),
            _accounts("five_hour_over_threshold", None, b_lease=BLOCKED),
            True,
            [],
            id="lease-blocked",
        ),
        pytest.param(
            _session("w"),
            _accounts("five_hour_over_threshold", None, b_lease=None),
            True,
            [],
            id="lease-null",
        ),
        pytest.param(
            _session("w"),
            [
                {"account": "A", "unavailableReason": "five_hour_over_threshold"},
                {"account": "B", "unavailableReason": None},
            ],
            True,
            [],
            id="lease-missing",
        ),
        pytest.param(
            _session("w"),
            _accounts("five_hour_over_threshold", None, a_lease=AVAILABLE, b_lease=BLOCKED),
            True,
            [],
            id="only-current-account",
        ),
        pytest.param(_session("w"), _accounts("quota_unknown", None), True, [], id="quota-unknown"),
        pytest.param(_session("w"), _accounts(None, None), True, [], id="under-threshold"),
        pytest.param(
            _session("w", balancer_account="C"),
            _accounts("five_hour_over_threshold", None),
            True,
            [],
            id="account-not-listed",
        ),
        pytest.param(
            _session("w", specified_account="/c/a"),
            _accounts("five_hour_over_threshold", None),
            False,
            [],
            id="specified-release-off",
        ),
        pytest.param(
            _session("w", specified_account="/c/a"),
            _accounts("five_hour_over_threshold", None),
            True,
            ["w"],
            id="specified-release-on",
        ),
    ],
)
def test_choose_restarts(
    session: SessionState,
    accounts: list[dict[str, object]],
    *,
    release_on_limit: bool,
    expected: list[str],
) -> None:
    """しきい値と切り替え先と指定で選ぶかが決定する（正常系）。"""
    # 実行
    result = usage_watch.choose_restarts(
        {"w": dataclasses.asdict(session)}, accounts, release_on_limit=release_on_limit
    )
    # 検証
    assert result == expected


@pytest.fixture
def ctx(tmp_path: Path) -> FakeContext:
    """状態のフォルダとホームの設定を持つ、起点が引き渡す値。"""
    return FakeContext(state_root=tmp_path / "state")


def _write(ctx: FakeContext, workspace: str, session: SessionState) -> None:
    """ID の一覧へ追加して session.json を書き込む。"""
    state.add_id(ctx.state_root, workspace)
    state.update_session(ctx.state_root, workspace, lambda _current: session)


def test_watch_usage_once(ctx: FakeContext, caplog: pytest.LogCaptureFixture) -> None:
    """見回る対象だけを照らし、選んだものを再起動する（正常系）。"""
    # 準備
    caplog.set_level(logging.INFO, logger="mindstella.usage_watch")
    _write(ctx, "w1", _session("w1"))
    _write(ctx, "w2", _session("w2", status="restarting"))
    _write(ctx, "w3", _session("w3", close_pending=True))
    _write(ctx, "w4", _session("w4", balancer_account=None))
    _write(ctx, "w5", _session("w5", pending_write=True))
    fetched: list[str] = []
    restarted: list[str] = []

    def _fetch(base_url: str) -> list[dict[str, object]]:
        """問い合わせ先を記録して A をしきい値以上で返却する。"""
        fetched.append(base_url)
        return _accounts("five_hour_over_threshold", None)

    # 実行
    result = usage_watch.watch_usage_once(
        ctx, fetch=_fetch, restart=lambda workspace: restarted.append(workspace) or True
    )
    # 検証
    assert result == 1
    assert restarted == ["w1"]
    assert fetched == ["http://127.0.0.1:50001"]
    records = [r for r in caplog.records if r.getMessage() == "mindstella.usage.over_threshold"]
    assert len(records) == 1
    assert records[0].levelno == logging.INFO
    extra = vars(records[0])
    assert extra["workspace_id"] == "w1"
    assert extra["account"] == "A"
    assert extra["unavailable_reason"] == "five_hour_over_threshold"


# 待っている作業
TASK = BackgroundTask(id="t1", name="調査", started_at="2026-12-29T11:14:00+00:00")
CRON = SessionCron(id="c1", prompt="確認", schedule="*/15 * * * *", recurring=True, next_at=None)


@pytest.mark.parametrize(
    ("tasks", "crons", "expected"),
    [
        pytest.param((TASK,), (), [], id="task"),
        pytest.param((), (CRON,), [], id="cron"),
        pytest.param((), (), ["w1"], id="empty"),
    ],
)
def test_watch_usage_once_when_background_waiting(
    ctx: FakeContext,
    tasks: tuple[BackgroundTask, ...],
    crons: tuple[SessionCron, ...],
    expected: list[str],
) -> None:
    """バックグラウンド待ちは見回る対象から除外する（正常系）。"""
    # 準備
    _write(ctx, "w1", _session("w1"))
    response_records.write_response_record(
        ctx.state_root,
        "w1",
        ResponseRecord(session="S-w1", last_end=None, background_tasks=tasks, session_crons=crons),
    )
    fetched: list[str] = []
    restarted: list[str] = []
    # 実行
    result = usage_watch.watch_usage_once(
        ctx,
        fetch=lambda base_url: fetched.append(base_url) or _accounts("five_hour_over_threshold", None),
        restart=lambda workspace: restarted.append(workspace) or True,
    )
    # 検証
    assert result == len(expected)
    assert restarted == expected
    assert len(fetched) == len(expected)


def test_watch_usage_once_when_no_target(ctx: FakeContext) -> None:
    """見回る対象が無ければ問い合わせない（正常系）。"""
    # 準備
    _write(ctx, "w1", _session("w1", status="crashed"))
    fetched: list[str] = []
    # 実行
    result = usage_watch.watch_usage_once(
        ctx,
        fetch=lambda base_url: fetched.append(base_url) or [],
        restart=lambda _workspace: True,
    )
    # 検証
    assert result == 0
    assert fetched == []


def test_watch_usage_once_when_unavailable(ctx: FakeContext) -> None:
    """問い合わせに失敗したら再起動しない（異常系）。"""
    # 準備
    _write(ctx, "w1", _session("w1"))
    restarted: list[str] = []

    def _fetch(_base_url: str) -> list[dict[str, object]]:
        """つながらない。"""
        msg = "refused"
        raise BalancerUnavailableError(msg)

    # 実行
    result = usage_watch.watch_usage_once(
        ctx, fetch=_fetch, restart=lambda workspace: restarted.append(workspace) or True
    )
    # 検証
    assert result is None
    assert restarted == []


@pytest.mark.parametrize(
    ("value", "default"),
    [pytest.param("0.01", 3600.0, id="environ"), pytest.param("", 0.01, id="default")],
)
def test_start_usage_watch(
    ctx: FakeContext, monkeypatch: pytest.MonkeyPatch, value: str, default: float
) -> None:
    """間隔ごとに見回り、stop で終わる（正常系）。"""
    # 準備
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_USAGE_WATCH_INTERVAL": default})
    monkeypatch.setenv("MINDSTELLA_USAGE_WATCH_INTERVAL", value)
    monkeypatch.setattr(usage_watch.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    calls: list[int] = []
    monkeypatch.setattr(usage_watch, "watch_usage_once", ignoring_args(lambda: calls.append(1) or 0))
    stop = threading.Event()
    # 実行
    thread = usage_watch.start_usage_watch(ctx, stop)
    time.sleep(0.2)
    stop.set()
    # 検証
    assert thread is not None
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert len(calls) >= 2


def test_start_usage_watch_without_balancer(
    ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-balancer が無ければスレッドを始めない（正常系）。"""
    # 準備
    monkeypatch.setattr(usage_watch.shutil, "which", ignoring_args(lambda: None))
    # 実行
    result = usage_watch.start_usage_watch(ctx, threading.Event())
    # 検証
    assert result is None


def test_start_usage_watch_when_unavailable(
    ctx: FakeContext, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """問い合わせの失敗は失敗し始めた回だけ記録する（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_USAGE_WATCH_INTERVAL", "0.01")
    monkeypatch.setattr(usage_watch.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    results = [None, None, 0, None]
    done = threading.Event()

    def _once(_ctx: object) -> int | None:
        """決めた順に返却し、使い切ったら done を設定して 0 を返却する。"""
        if results:
            return results.pop(0)
        done.set()
        return 0

    monkeypatch.setattr(usage_watch, "watch_usage_once", _once)
    stop = threading.Event()
    caplog.set_level(logging.WARNING, logger="mindstella.usage_watch")
    # 実行
    thread = usage_watch.start_usage_watch(ctx, stop)
    done.wait(timeout=10)
    stop.set()
    # 検証
    assert thread is not None
    thread.join(timeout=10)
    failures = [r for r in caplog.records if r.getMessage() == "mindstella.usage.query_failed"]
    assert len(failures) == 2
