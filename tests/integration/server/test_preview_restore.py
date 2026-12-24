"""画面を開ける状態に戻す（POST /workspaces/{id}/preview）の結合テスト。"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_str
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import LISTEN_HOST, McpServer

from .http_helpers import http_request
from .registration_helpers import (
    CHECK_HOOK_ENV,
    START_HOOK_ENV,
    WATCH_INTERVAL_ENV,
    RegistrationHooks,
    prepare_workspaces,
    screen_path,
)

if TYPE_CHECKING:
    from pathlib import Path

# テストの間に見回らない間隔の秒数
NO_WATCH_INTERVAL_SEC = 3600

# 重複した登録が無いことを確認するため、起動時のフックを登録の前に待たせる秒数
SLOW_START_HOOK_SEC = 1.0

# 起動したときの配り始めを終えたログのイベント名（配れないワークスペースを飛ばした場合も出る）
SERVE_REGISTERED_EVENT = "mindstella.startup.serve_registered"

# 状態のフォルダの ID の一覧に無い ID
UNKNOWN_WORKSPACE_ID = "mindstella-unknown-000000"


@pytest.fixture
def hooks(tmp_path: Path) -> RegistrationHooks:
    """テストの一時フォルダのファイルを登録先に見立てたフック。"""
    return RegistrationHooks(tmp_path)


def _start(world: SessionWorld, hooks: RegistrationHooks, start_hook: str | None = None) -> McpServer:
    """起動時のフック（省けば、すぐに登録するフック）と確認用のフックを指定し、見回らない間隔で常駐サーバーを起動する。"""
    return world.start(
        {
            START_HOOK_ENV: start_hook or hooks.start_hook(),
            CHECK_HOOK_ENV: hooks.check_hook(),
            WATCH_INTERVAL_ENV: str(NO_WATCH_INTERVAL_SEC),
        }
    )


def _restore(world: SessionWorld, workspace_id: str) -> tuple[int, dict[str, object]]:
    """画面を開ける状態に戻す API を呼ぶ。"""
    return world.api("POST", f"/workspaces/{workspace_id}/preview")


def _screen_url(world: SessionWorld, workspace_id: str) -> str:
    """ワークスペースの画面の URL。"""
    return f"http://{LISTEN_HOST}:{world.port}{screen_path(workspace_id)}"


def _break_config(world: SessionWorld, name: str) -> str:
    """ワークスペースの config.yaml の display.visible_kinds をスキーマに合わない値にし、元の中身を返却する。"""
    path = world.folder(name) / ".mindstella" / "config.yaml"
    before = path.read_text(encoding="utf-8")
    settings = as_dict(cast("object", yaml.safe_load(before)))
    display = as_dict(settings.get("display") or {})
    settings["display"] = {**display, "visible_kinds": ["rainbow"]}
    path.write_text(yaml.safe_dump(settings, allow_unicode=True), encoding="utf-8")
    return before


def test_normal(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """登録が消えていれば、起動時のフックを呼び直して URL を返す（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    _start(world, hooks)
    wait_until(lambda: hooks.registered() == [path])
    hooks.unregister(path)
    # 実行
    status, body = _restore(world, workspace_id)
    registered = hooks.registered()
    # 検証
    assert status == 200, body
    assert body == {
        "id": workspace_id,
        "url": _screen_url(world, workspace_id),
        "started": False,
        "registration": "registered",
    }
    assert registered == [path]


def test_normal_when_not_serving(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """配っていなければ配り始め、起動時のフックの終わりを待って返す（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    config_before = _break_config(world, "a")
    server = _start(world, hooks)
    wait_until(lambda: SERVE_REGISTERED_EVENT in server.stderr_text())
    started_before = hooks.started()
    (world.folder("a") / ".mindstella" / "config.yaml").write_text(config_before, encoding="utf-8")
    # 実行
    status, body = _restore(world, workspace_id)
    registered = hooks.registered()
    # 検証
    assert started_before == []
    assert status == 200, body
    assert (body["started"], body["registration"]) == (True, "registered")
    assert registered == [screen_path(workspace_id)]
    assert http_request(as_str(body["url"]), "/").status == 200


def test_normal_when_registered(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """配っていて登録があれば、何も変えずに URL を返す（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    server = _start(world, hooks)
    wait_until(lambda: hooks.registered() == [path])
    # 実行
    status, body = _restore(world, workspace_id)
    # 検証
    assert status == 200, body
    assert body["url"] == _screen_url(world, workspace_id)
    assert (body["started"], body["registration"]) == (False, "present")
    assert hooks.started() == [f"{server.port} a {path}"]


def test_normal_when_check_hook_missing(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """確認用のフックが無ければ、確認していないことを返す（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    server = world.start({START_HOOK_ENV: hooks.start_hook(), WATCH_INTERVAL_ENV: str(NO_WATCH_INTERVAL_SEC)})
    wait_until(lambda: hooks.registered() == [path])
    # 実行
    status, body = _restore(world, workspace_id)
    # 検証
    assert status == 200, body
    assert (body["url"], body["registration"]) == (_screen_url(world, workspace_id), "unchecked")
    assert hooks.started() == [f"{server.port} a {path}"]


def test_normal_when_check_fails(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """確認用のフックが失敗すれば、呼び直さずに確認していないことを返す（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    hooks.check_failing.touch()
    server = _start(world, hooks)
    wait_until(lambda: hooks.registered() == [path])
    hooks.unregister(path)
    # 実行
    status, body = _restore(world, workspace_id)
    # 検証
    assert status == 200, body
    assert body["registration"] == "unchecked"
    assert hooks.started() == [f"{server.port} a {path}"]


def test_normal_when_concurrent(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """同じワークスペースへの同時の要求でも、重複して登録しない（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    _start(world, hooks, hooks.start_hook(delay_sec=SLOW_START_HOOK_SEC))
    wait_until(lambda: hooks.registered() == [path])
    hooks.unregister(path)
    # 実行
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_restore, world, workspace_id)
        second = pool.submit(_restore, world, workspace_id)
        results = [first.result(), second.result()]
    # 検証
    assert [status for status, _body in results] == [200, 200], results
    assert sorted(as_str(body["registration"]) for _status, body in results) == ["present", "registered"]
    assert hooks.registered() == [path]


def test_error_when_hook_fails(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """登録をやり直せなければ、成功として返さない（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    _start(world, hooks, hooks.start_hook(fail_from=2))
    wait_until(lambda: hooks.registered() == [path])
    hooks.unregister(path)
    # 実行
    status, body = _restore(world, workspace_id)
    # 検証
    assert (status, body["stage"]) == (502, "hook"), body
    assert "終了コード 2" in as_str(body["detail"])
    assert http_request(_screen_url(world, workspace_id), "/").status == 200


def test_error_when_config_invalid(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """検査に通らないワークスペースは配らずに、合わない箇所を返す（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    _break_config(world, "a")
    server = _start(world, hooks)
    wait_until(lambda: SERVE_REGISTERED_EVENT in server.stderr_text())
    # 実行
    status, body = _restore(world, workspace_id)
    # 検証
    assert (status, body["stage"]) == (422, "settings"), body
    assert "display.visible_kinds" in as_str(body["detail"])
    assert hooks.started() == []


def test_error_when_unknown(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """ID の一覧に無い ID は 404（異常系）。"""
    # 準備
    world = session_world
    _start(world, hooks)
    # 実行
    status, body = _restore(world, UNKNOWN_WORKSPACE_ID)
    # 検証
    assert (status, body["stage"]) == (404, "workspace"), body
    assert hooks.started() == []
