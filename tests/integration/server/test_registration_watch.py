"""外の入口の登録の見回り（登録が消えたワークスペースの起動時のフックを呼び直す）の結合テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from session_fixtures import SessionWorld, wait_until

from .registration_helpers import (
    CHECK_HOOK_ENV,
    START_HOOK_ENV,
    WATCH_INTERVAL_ENV,
    RegistrationHooks,
    override_env,
    prepare_workspaces,
    screen_path,
)
from .test_work_done_notify import WEBHOOK_FILE_ENV, FakeWebhook
from .transcriber_helpers import wait_overrides

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from workspace_fixtures import McpServer

# 見回る間隔の秒数
WATCH_INTERVAL_SEC = 1.0

# 呼び直さないことを確認して待つ秒数（間隔の 3 倍）
WATCH_SETTLE_SEC = WATCH_INTERVAL_SEC * 3

# 見回りの間隔より長く、起動時のフックを登録の前に待たせる秒数
SLOW_START_HOOK_SEC = 3.0

# 登録が消えた・確認できなくなった・確認できる状態に戻った・フックが失敗したときのログのイベント名
LOST_EVENT = "mindstella.preview.registration_lost"
CHECK_FAILED_EVENT = "mindstella.preview.registration_check_failed"
CHECK_RECOVERED_EVENT = "mindstella.preview.registration_check_recovered"
HOOK_FAILED_EVENT = "mindstella.preview.hook_failed"


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture
def hooks(tmp_path: Path) -> RegistrationHooks:
    """テストの一時フォルダのファイルを登録先に見立てたフック。"""
    return RegistrationHooks(tmp_path)


def _env(hooks: RegistrationHooks, **extra: str) -> dict[str, str]:
    """起動時のフック・確認用のフックと 1 秒の間隔を指定する環境変数を返却する。extra は同じ名前の値を置き換える。"""
    return {
        START_HOOK_ENV: hooks.start_hook(),
        CHECK_HOOK_ENV: hooks.check_hook(),
        WATCH_INTERVAL_ENV: str(WATCH_INTERVAL_SEC),
        **extra,
    }


def _event_lines(server: McpServer, event: str) -> list[str]:
    """常駐サーバーのログのうち、イベント名を持つ行。"""
    return [line for line in server.stderr_text().splitlines() if event in line]


def test_normal(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """登録が消えたワークスペースだけ、起動時のフックを呼び直す（正常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first_path, second_path = screen_path(first_id), screen_path(second_id)
    server = world.start(_env(hooks))
    wait_until(lambda: sorted(hooks.registered()) == sorted([first_path, second_path]))
    # 実行
    hooks.unregister(first_path)
    wait_until(lambda: first_path in hooks.registered())
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert sorted(hooks.registered()) == sorted([first_path, second_path])
    assert sorted(hooks.started()) == [
        f"{server.port} a {first_path}",
        f"{server.port} a {first_path}",
        f"{server.port} b {second_path}",
    ]
    lost = _event_lines(server, LOST_EVENT)
    assert len(lost) == 1, server.stderr_text()
    assert f"path={first_path}" in lost[0]


def test_error_when_check_fails(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """確認できない間は呼び直さず、始まりと復旧だけを記録する（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    server = world.start(_env(hooks))
    wait_until(lambda: hooks.registered() == [path])
    # 実行
    # 登録が無いと判定されないよう、確認できなくなってから行を削除する
    hooks.check_failing.touch()
    wait_until(lambda: _event_lines(server, CHECK_FAILED_EVENT))
    hooks.unregister(path)
    checked = len(hooks.checked())
    wait_until(lambda: len(hooks.checked()) >= checked + 2)
    hooks.register(path)
    hooks.check_failing.unlink()
    wait_until(lambda: _event_lines(server, CHECK_RECOVERED_EVENT))
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert hooks.started() == [f"{server.port} a {path}"]
    assert len(_event_lines(server, CHECK_FAILED_EVENT)) == 1, server.stderr_text()
    assert len(_event_lines(server, CHECK_RECOVERED_EVENT)) == 1, server.stderr_text()


def test_error_when_hook_keeps_failing(
    session_world: SessionWorld, hooks: RegistrationHooks, webhook: FakeWebhook
) -> None:
    """起動時のフックが失敗し続けても、通知は失敗し始めた 1 件だけにする（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    webhook_file = world.root / "webhook.ini"
    webhook_file.write_text(f"{webhook.url}\n", encoding="utf-8")
    server = world.start(
        _env(hooks, **{START_HOOK_ENV: hooks.start_hook(fail_from=2), WEBHOOK_FILE_ENV: str(webhook_file)})
    )
    wait_until(lambda: hooks.registered() == [path])
    # 実行
    hooks.unregister(path)
    wait_until(lambda: len(hooks.started()) >= 3)
    wait_until(lambda: webhook.requests)
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert len(webhook.requests) == 1
    assert len(_event_lines(server, HOOK_FAILED_EVENT)) == 1, server.stderr_text()
    assert len(_event_lines(server, LOST_EVENT)) == 1, server.stderr_text()


def test_normal_when_start_hook_running(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """配り始めたときのフックが終わるまで確認せず、重複して登録しない（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    # 実行
    server = world.start(_env(hooks, **{START_HOOK_ENV: hooks.start_hook(delay_sec=SLOW_START_HOOK_SEC)}))
    wait_until(hooks.registered)
    # 登録した後に見回りが確認していることを確かめてから、重複した登録が無いことを確認する
    wait_until(hooks.checked)
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert hooks.registered() == [path]
    assert hooks.started() == [f"{server.port} a {path}"]


def test_error_when_start_hook_timeout(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """上限まで終わらない起動時のフックが動いている間は、確認も呼び直しもしない（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    # 実行
    server = world.start(
        _env(
            hooks,
            **{START_HOOK_ENV: hooks.start_hook(wait_release=True)},
            **override_env(world.root, wait_overrides(preview__hook=1.0)),
        )
    )
    # 上限を過ぎた（失敗として記録された）後も、フックは動き続けている
    wait_until(lambda: _event_lines(server, HOOK_FAILED_EVENT))
    time.sleep(WATCH_SETTLE_SEC)
    checked_while_running = hooks.checked()
    hooks.release.touch()
    wait_until(hooks.registered)
    wait_until(hooks.checked)
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert checked_while_running == []
    assert hooks.registered() == [path]
    assert hooks.started() == [f"{server.port} a {path}"]


def test_normal_when_check_hook_missing(session_world: SessionWorld, hooks: RegistrationHooks) -> None:
    """MINDSTELLA_PREVIEW_CHECK_HOOK が無ければ、登録が消えても呼び直さない（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    path = screen_path(workspace_id)
    server = world.start({START_HOOK_ENV: hooks.start_hook(), WATCH_INTERVAL_ENV: str(WATCH_INTERVAL_SEC)})
    wait_until(lambda: hooks.registered() == [path])
    # 実行
    hooks.unregister(path)
    time.sleep(WATCH_SETTLE_SEC)
    # 検証
    assert hooks.started() == [f"{server.port} a {path}"]
