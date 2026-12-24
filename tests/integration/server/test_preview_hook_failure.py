"""配信のフックの失敗の通知（フックの失敗をログに記録し、Discord の Webhook へ送信する）の結合テスト。"""

from __future__ import annotations

import shlex
import sys
import time
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict
from session_fixtures import wait_until

from .http_helpers import http_request
from .test_work_done_notify import FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from workspace_fixtures import McpServer

    from .fixture_types import MakeWorkspace, StartServer

# 起動時のフック・終了時のフック・Webhook の設定のファイルの場所を受ける環境変数
START_HOOK_ENV = "MINDSTELLA_PREVIEW_START_HOOK"
STOP_HOOK_ENV = "MINDSTELLA_PREVIEW_STOP_HOOK"
WEBHOOK_FILE_ENV = "MINDSTELLA_DISCORD_WEBHOOK_FILE"

# フックの失敗を記録するログのイベント名
HOOK_FAILED_EVENT = "mindstella.preview.hook_failed"

# 送信しないことを確認するときに、フックの終了と送信のスレッドを待つ秒数
NO_SEND_WAIT_SEC = 2.0

# 通知の本文のワークスペースの名前（設定の summary）と、ワークスペースのフォルダの名前
WORKSPACE_TITLE = "家計簿"
WORKSPACE_FOLDER = "kakeibo"

# 存在しないフックのコマンド
MISSING_COMMAND = "mindstella-no-such-command"


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _exit_hook(code: int) -> str:
    """末尾の引数を使用せずに、終了コード code で終了するフックのコマンドを環境変数に入れる形式で返却する。"""
    return " ".join(
        shlex.quote(part) for part in (sys.executable, "-c", f"raise SystemExit({code})")
    )


def _start(
    tmp_path: Path,
    start_server: StartServer,
    webhook: FakeWebhook | None,
    hooks: dict[str, str],
) -> McpServer:
    """Webhook の URL を 1 行記載した設定のファイル（webhook が None なら空の指定）とフックを指定して常駐サーバーを起動する。"""
    extra = dict(hooks)
    if webhook is None:
        extra[WEBHOOK_FILE_ENV] = ""
    else:
        path = tmp_path / "webhook.ini"
        path.write_text(f"{webhook.url}\n", encoding="utf-8")
        extra[WEBHOOK_FILE_ENV] = str(path)
    return start_server(extra_env=extra)


def _workspace(make_workspace: MakeWorkspace) -> Path:
    """設定の summary を通知の名前に持つワークスペースを作る。"""
    return make_workspace(settings={"summary": WORKSPACE_TITLE, "links": []}, name=WORKSPACE_FOLDER)


def _failed_lines(server: McpServer) -> list[str]:
    """標準エラーのうち、フックの失敗を記録した行。"""
    return [line for line in server.stderr_text().splitlines() if HOOK_FAILED_EVENT in line]


def _contents(webhook: FakeWebhook) -> list[str]:
    """Webhook が受けた本文の content。"""
    return [str(as_dict(request["body"])["content"]) for request in webhook.requests]


def test_normal(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer, webhook: FakeWebhook
) -> None:
    """起動時のフックが 0 以外の終了コードで終了すると、ログに記録して 1 件送信し、配信は続ける（正常系）。"""
    # 準備
    root = _workspace(make_workspace)
    server = _start(tmp_path, start_server, webhook, {START_HOOK_ENV: _exit_hook(2)})
    # 実行
    result = server.call("preview_url", workspace=str(root))
    wait_until(lambda: webhook.requests)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    page_url = str(result.data["url"])
    assert http_request(page_url, "/").status == 200
    lines = wait_until(lambda: _failed_lines(server))
    assert len(lines) == 1
    assert "start" in lines[0]
    assert WORKSPACE_FOLDER in lines[0]
    assert "exit_code" in lines[0]
    assert "2" in lines[0]
    assert _contents(webhook) == [
        f"{WORKSPACE_TITLE}: 起動時のフックが失敗しました（終了コード 2）\n{page_url}"
    ]
    assert webhook.url not in server.stderr_text()


def test_normal_when_hook_succeeds(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer, webhook: FakeWebhook
) -> None:
    """フックが終了コード 0 で終了すると、記録も送信もしない（正常系）。"""
    # 準備
    root = _workspace(make_workspace)
    server = _start(tmp_path, start_server, webhook, {START_HOOK_ENV: _exit_hook(0)})
    # 実行
    result = server.call("preview_url", workspace=str(root))
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is False, result.text
    assert _failed_lines(server) == []
    assert webhook.requests == []


def test_normal_when_hook_not_started(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer, webhook: FakeWebhook
) -> None:
    """起動時のフックのコマンドが見つからないと、起動できないを理由に 1 件送信する（正常系）。"""
    # 準備
    root = _workspace(make_workspace)
    server = _start(tmp_path, start_server, webhook, {START_HOOK_ENV: MISSING_COMMAND})
    # 実行
    result = server.call("preview_url", workspace=str(root))
    wait_until(lambda: webhook.requests)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is False, result.text
    assert len(webhook.requests) == 1
    assert (
        _contents(webhook)[0].splitlines()[0]
        == f"{WORKSPACE_TITLE}: 起動時のフックが失敗しました（起動できない）"
    )


def test_normal_when_stop_hook_fails(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer, webhook: FakeWebhook
) -> None:
    """常駐サーバーを止めるときに終了時のフックが 0 以外で終了すると、1 件送信してからプロセスを終了する（正常系）。"""
    # 準備
    root = _workspace(make_workspace)
    server = _start(
        tmp_path,
        start_server,
        webhook,
        {START_HOOK_ENV: _exit_hook(0), STOP_HOOK_ENV: _exit_hook(2)},
    )
    result = server.call("preview_url", workspace=str(root))
    assert result.is_error is False, result.text
    # 実行
    server.process.terminate()
    server.wait_exit()
    # 検証
    assert len(webhook.requests) == 1
    assert (
        _contents(webhook)[0].splitlines()[0]
        == f"{WORKSPACE_TITLE}: 終了時のフックが失敗しました（終了コード 2）"
    )
    assert server.process.poll() is not None


def test_normal_when_webhook_not_configured(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer
) -> None:
    """Webhook の設定が無いときは、ログの 1 行だけを残して送信しない（正常系）。"""
    # 準備
    root = _workspace(make_workspace)
    server = _start(tmp_path, start_server, None, {START_HOOK_ENV: _exit_hook(2)})
    # 実行
    result = server.call("preview_url", workspace=str(root))
    lines = wait_until(lambda: _failed_lines(server))
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is False, result.text
    assert len(lines) == 1
    assert "Webhook への送信" not in server.stderr_text()
