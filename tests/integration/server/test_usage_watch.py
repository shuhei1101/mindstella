"""利用枠の見回り（常駐サーバーの中で claude-balancer の GET /accounts を確認して再起動する）の結合テスト。"""

from __future__ import annotations

import time

import pytest

from json_values import as_dict
from session_fixtures import FakeBalancerApi, SessionWorld, wait_until
from workspace_fixtures import McpServer, free_port

from .response_helpers import CRON, STOP, TASK, replace_json, response_file, response_record

# 見回る間隔を上書きする環境変数とテストの値（秒）
USAGE_WATCH_INTERVAL_ENV = "MINDSTELLA_USAGE_WATCH_INTERVAL"
USAGE_WATCH_INTERVAL_SEC = 1

# 再起動が終わるまで待つ秒数
RESTARTED_WAIT_SEC = 30.0

# 再起動しないことを確認するときに見回りを待つ回数
NO_RESTART_ROUNDS = 3

# 問い合わせの失敗を記録するイベント名
QUERY_FAILED_EVENT = "mindstella.usage.query_failed"


# しきい値以上で貸せないアカウント A・しきい値の下のアカウント A・貸せるアカウント B の行
A_OVER: dict[str, object] = {"account": "A", "unavailableReason": "five_hour_over_threshold", "lease": {"available": False}}
A_UNDER: dict[str, object] = {"account": "A", "unavailableReason": None, "lease": {"available": True}}
B_AVAILABLE: dict[str, object] = {"account": "B", "unavailableReason": None, "lease": {"available": True}}


def _start(world: SessionWorld, url: str, *, release_on_limit: bool = True) -> McpServer:
    """ホームの設定に claude-balancer の待ち受け先を書き込み、見回りの間隔を縮めて常駐サーバーを起動する。"""
    world.write_home_settings(
        f"claude_balancer:\n  url: {url}\n"
        f"account:\n  release_on_limit: {'true' if release_on_limit else 'false'}\n"
    )
    return world.start({USAGE_WATCH_INTERVAL_ENV: str(USAGE_WATCH_INTERVAL_SEC)})


def _running(world: SessionWorld, **body: object) -> str:
    """アカウント A を借りて MindStella のセッションを起動し、ワークスペースの ID を返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id, **body)
    assert status == 201, created
    session = wait_until(lambda: world.read_session(workspace_id))
    assert as_dict(session)["balancer_account"] == "A", session
    return workspace_id


def _status(world: SessionWorld, workspace_id: str) -> str | None:
    """session.json の status。"""
    session = world.read_session(workspace_id)
    return None if session is None else str(session["status"])


def test_normal(session_world: SessionWorld, balancer_api: FakeBalancerApi) -> None:
    """使用中のアカウントがしきい値以上で切り替え先があれば、契機 usage_threshold で再起動する（正常系）。"""
    # 準備（再起動した後はアカウント B を借りる）
    world = session_world
    world.set_balancer_accounts("A", "B")
    balancer_api.accounts = [A_OVER, B_AVAILABLE]
    _start(world, balancer_api.url)
    workspace_id = _running(world)
    # 実行
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["balancer_account"] == "B"
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert set(balancer_api.requests) == {"/accounts?client=mindstella&kind=long"}
    assert world.noted("exit") != {}
    assert as_dict(session)["status"] == "running"


@pytest.mark.parametrize(
    "other",
    [
        pytest.param({"account": "B", "unavailableReason": None, "lease": {"available": False}}, id="lease-blocked"),
        pytest.param({"account": "B", "unavailableReason": None}, id="lease-missing"),
    ],
)
def test_normal_when_no_other_account(
    session_world: SessionWorld, balancer_api: FakeBalancerApi, other: dict[str, object]
) -> None:
    """ほかに貸せるアカウントが無ければ再起動しない（正常系）。"""
    # 準備
    world = session_world
    world.set_balancer_accounts("A")
    balancer_api.accounts = [A_OVER, other]
    _start(world, balancer_api.url)
    workspace_id = _running(world)
    # 実行
    wait_until(lambda: len(balancer_api.requests) >= NO_RESTART_ROUNDS)
    # 検証
    assert world.noted("exit") == {}
    assert len(world.balancer_calls()) == 1
    assert _status(world, workspace_id) == "running"


def test_normal_when_release_off(
    session_world: SessionWorld, balancer_api: FakeBalancerApi
) -> None:
    """指定したアカウントで起動し、自動解除がオフなら再起動しない（正常系）。"""
    # 準備
    world = session_world
    world.set_balancer_accounts("A")
    balancer_api.accounts = [A_OVER, B_AVAILABLE]
    _start(world, balancer_api.url, release_on_limit=False)
    config_dir = world.root / "account-a"
    workspace_id = _running(world, claude_config_dir=str(config_dir))
    # 実行
    wait_until(lambda: len(balancer_api.requests) >= NO_RESTART_ROUNDS)
    # 検証
    assert world.noted("exit") == {}
    assert len(world.balancer_calls()) == 1
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["status"], session["specified_account"]) == ("running", str(config_dir))


def test_normal_when_balancer_unreachable(session_world: SessionWorld) -> None:
    """つながらなければ再起動せず、標準エラーに 1 行だけ記録して次の間隔を待つ（正常系）。"""
    # 準備
    world = session_world
    world.set_balancer_accounts("A")
    server = _start(world, f"http://127.0.0.1:{free_port()}")
    workspace_id = _running(world)
    # 実行（見回りが複数回回るまで待つ）
    wait_until(lambda: QUERY_FAILED_EVENT in server.stderr_text())
    time.sleep(USAGE_WATCH_INTERVAL_SEC * NO_RESTART_ROUNDS)
    # 検証
    assert server.stderr_text().count(QUERY_FAILED_EVENT) == 1
    assert _status(world, workspace_id) == "running"
    status, _body = world.api("GET", f"/workspaces/{workspace_id}/sessions")
    assert status == 200


@pytest.mark.parametrize(
    ("tasks", "crons"),
    [pytest.param((TASK,), (), id="task"), pytest.param((), (CRON,), id="cron")],
)
def test_normal_when_background_waiting(
    session_world: SessionWorld,
    balancer_api: FakeBalancerApi,
    tasks: tuple[dict[str, object], ...],
    crons: tuple[dict[str, object], ...],
) -> None:
    """待っている作業がある間は再起動せず、無くなった後の見回りで再起動する（正常系）。"""
    # 準備（待っている作業を書き込み終えるまで、アカウント A をしきい値の下にする）
    world = session_world
    world.set_balancer_accounts("A", "B")
    balancer_api.accounts = [A_UNDER, B_AVAILABLE]
    _start(world, balancer_api.url)
    workspace_id = _running(world)
    session_file = world.session_file(workspace_id)
    session_id = str(as_dict(world.read_session(workspace_id))["session"])
    replace_json(response_file(session_file), response_record(session_id, STOP, tasks=tasks, crons=crons))
    balancer_api.accounts = [A_OVER, B_AVAILABLE]
    # 実行
    time.sleep(USAGE_WATCH_INTERVAL_SEC * NO_RESTART_ROUNDS)
    during = world.noted("exit")
    replace_json(response_file(session_file), response_record(session_id, STOP))
    exited = wait_until(lambda: world.noted("exit"), timeout=RESTARTED_WAIT_SEC)
    # 検証
    assert during == {}
    assert len(exited) == 1
