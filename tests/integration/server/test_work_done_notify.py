"""作業の完了の通知（手番を返却する直前の commit の成功で Discord の Webhook へ送信する）の結合テスト。"""

from __future__ import annotations

import contextlib
import json
import threading
import time
import urllib.parse
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, override

import pytest

from json_values import as_dict, as_str
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import (
    LISTEN_HOST,
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    TEST_SESSION_ID,
    McpServer,
    ToolResult,
)

from .registration_helpers import override_env
from .thread_helpers import only_item
from .transcriber_helpers import wait_overrides

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# Webhook の設定のファイルの場所を受ける環境変数
WEBHOOK_FILE_ENV = "MINDSTELLA_DISCORD_WEBHOOK_FILE"

# 送信しないことを確認するときに、送信のスレッドを待つ秒数
NO_SEND_WAIT_SEC = 1.0

# 時間切れのテストで差し替える、送信を待つ上限の秒数と、それより長く応答しない Mock の待ち秒数
SEND_LIMIT_SEC = 2.0
SLOW_RESPONSE_SEC = 10.0

# 上限を過ぎた失敗の記録を待つ秒数（上限に余裕を追加する）
TIMEOUT_LOG_WAIT_SEC = 20.0

# commit の結果が送信を待たずに返ったとみなす秒数
QUICK_RESPONSE_SEC = 3.0


@dataclass
class FakeWebhook:
    """Discord の Webhook の Mock。受けた要求を記録し、決めたステータスを返却する。"""

    status: int = 200
    # 先に返却する応答のステータスと本文の並び。無くなったら status を返却する
    replies: list[tuple[int, dict[str, object]]] = field(default_factory=list)
    # 待ち受けるポート（0 なら空きポート）
    port: int = 0
    delay_sec: float = 0.0
    # 応答を返却してよいことの合図（hold を呼ぶまでは、すぐに返却する）
    released: threading.Event | None = None
    requests: list[dict[str, object]] = field(default_factory=list)
    # 要求を受けた時刻（巻き戻らない時計の秒）
    received_at: list[float] = field(default_factory=list)
    server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        """Webhook の URL（Discord と同じく ID とトークンをパスに持つ）。"""
        assert self.server is not None
        return f"http://{LISTEN_HOST}:{self.server.server_address[1]}/api/webhooks/1/secret-token"

    def start(self) -> None:
        """指定のポートか空きポートで待ち受ける。"""
        fake = self

        class Handler(BaseHTTPRequestHandler):
            """要求を記録して応答する。"""

            def do_POST(self) -> None:
                """本文とクエリとヘッダーを記録し、決めたステータスを返却する。"""
                released = fake.released
                fake.received_at.append(time.monotonic())
                status, body = fake.replies.pop(0) if fake.replies else (fake.status, {})
                length = int(self.headers.get("Content-Length") or 0)
                parsed = urllib.parse.urlsplit(self.path)
                fake.requests.append(
                    {
                        "query": urllib.parse.parse_qs(parsed.query),
                        "body": json.loads(self.rfile.read(length) or b"{}"),
                        "user_agent": self.headers.get("User-Agent"),
                    }
                )
                time.sleep(fake.delay_sec)
                if released is not None:
                    released.wait()
                data = json.dumps(body).encode()
                # 応答を待たずに終わった送信元には、返却できない
                with contextlib.suppress(ConnectionError):
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """記録を出さない。"""

        self.server = ThreadingHTTPServer((LISTEN_HOST, self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def hold(self) -> None:
        """以後に受ける要求へ、release を呼ぶまで応答を返却しない。"""
        self.released = threading.Event()

    def release(self) -> None:
        """待たせている要求に応答を返却し、以後の要求にはすぐに返却する。"""
        if self.released is not None:
            self.released.set()
            self.released = None

    def close(self) -> None:
        """待ち受けを閉じる。"""
        self.release()
        assert self.server is not None
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _start(world: SessionWorld, webhook: FakeWebhook | None, extra_env: dict[str, str] | None = None) -> McpServer:
    """Webhook の URL を記載した設定のファイルを指定して（webhook が None なら指定せずに）常駐サーバーを起動する。"""
    extra = {MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND, **(extra_env or {})}
    if webhook is not None:
        path = world.root / "webhook.ini"
        path.write_text(f"{webhook.url}\n", encoding="utf-8")
        extra[WEBHOOK_FILE_ENV] = str(path)
    return world.start(extra)


def _prepare(world: SessionWorld, server: McpServer) -> Path:
    """ワークスペースと MindStella のセッションの状態を作り、ワークスペースのフォルダを返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(
        workspace_id, session=TEST_SESSION_ID, claude_session_id="c-mindstella-test"
    )
    return world.folder()


def _event(world: SessionWorld, name: str, **extra: object) -> tuple[int, dict[str, object]]:
    """MindStella のセッションの出来事を送信する。"""
    body: dict[str, object] = {"event": name, "claude_session_id": "c-mindstella-test", **extra}
    return world.api("POST", f"/_admin/sessions/{TEST_SESSION_ID}/events", body)


def _new_thread(server: McpServer, root: Path) -> str:
    """MindStella のセッションとしてスレッドを作成し、ID を返却する。"""
    result = server.call("new_thread", workspace=str(root), body="質問です", summary="質問")
    assert result.is_error is False, result.text
    assert result.data is not None
    return str(result.data["id"])


def _reply(server: McpServer, root: Path) -> None:
    """MindStella のセッションとしてスレッドを作成して返信する。"""
    thread_id = _new_thread(server, root)
    replied = server.call(
        "reply",
        workspace=str(root),
        items=[{"id": thread_id, "body": "回答します", "summary": "質問"}],
    )
    assert only_item(replied)["error"] is None


def _hand_back(server: McpServer, root: Path) -> ToolResult:
    """MindStella のセッションとして、手番を返却する直前の commit を呼ぶ。"""
    return server.call("commit", workspace=str(root), summary="質問に答えた", hand_back=True)


def test_normal(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """手番を返却する直前の commit が成功したので、1 件送信する（正常系）。"""
    # 準備
    world = session_world
    server = _start(world, webhook)
    root = _prepare(world, server)
    page_url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    _reply(server, root)
    # 実行
    committed = _hand_back(server, root)
    wait_until(lambda: webhook.requests)
    # 検証
    assert committed.is_error is False, committed.text
    assert len(webhook.requests) == 1
    assert webhook.requests[0]["query"] == {"wait": ["true"]}
    assert webhook.requests[0]["body"] == {"content": f"家計簿: 作業が完了しました\n{page_url}"}
    assert (
        webhook.requests[0]["user_agent"]
        == "DiscordBot (https://github.com/shuhei1101/mindstella, 1.0)"
    )
    log = wait_until(
        lambda: "Webhook への送信が成功した" in server.stderr_text() and server.stderr_text()
    )
    assert "secret-token" not in as_str(log)
    assert webhook.url not in as_str(log)


def test_normal_when_committed_during_work(
    session_world: SessionWorld, webhook: FakeWebhook
) -> None:
    """hand_back を指定しない commit と、スレッドの書き込みでは送信しない（正常系）。"""
    # 準備
    world = session_world
    server = _start(world, webhook)
    root = _prepare(world, server)
    # 実行
    _reply(server, root)
    committed = server.call("commit", workspace=str(root), summary="返信を書いた")
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert committed.is_error is False, committed.text
    assert webhook.requests == []


def test_normal_when_response_stopped(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """commit の後に応答の終了（stop）を受けても送信しない（正常系）。"""
    # 準備
    world = session_world
    server = _start(world, webhook)
    root = _prepare(world, server)
    _reply(server, root)
    committed = server.call("commit", workspace=str(root), summary="返信を書いた")
    # 実行
    status, body = _event(world, "stop")
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert committed.is_error is False, committed.text
    assert (status, body) == (200, {"recorded": True, "child_claude": False, "block_reason": None})
    assert webhook.requests == []


def test_normal_when_webhook_not_configured(session_world: SessionWorld) -> None:
    """環境変数が無いときは送信しない（正常系）。"""
    # 準備
    world = session_world
    server = _start(world, None)
    root = _prepare(world, server)
    _reply(server, root)
    # 実行
    committed = _hand_back(server, root)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert committed.is_error is False, committed.text
    assert "Webhook への送信" not in server.stderr_text()


def test_error_when_send_failed(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """Webhook が 500 を返却しても commit は成功し、失敗を URL を含めずに記録する（異常系）。"""
    # 準備
    world = session_world
    webhook.status = 500
    server = _start(world, webhook)
    root = _prepare(world, server)
    _reply(server, root)
    # 実行
    committed = _hand_back(server, root)
    log = wait_until(
        lambda: "Webhook への送信が失敗した: 500" in server.stderr_text() and server.stderr_text()
    )
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert committed.is_error is False, committed.text
    assert len(webhook.requests) == 1
    assert "secret-token" not in as_str(log)
    assert webhook.url not in as_str(log)


def test_error_when_send_timed_out(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """Webhook が上限まで応答しないときは打ち切り、commit の結果を待たせない（異常系）。"""
    # 準備
    world = session_world
    webhook.delay_sec = SLOW_RESPONSE_SEC
    server = _start(world, webhook, override_env(world.root, wait_overrides(discord__send=SEND_LIMIT_SEC)))
    root = _prepare(world, server)
    _reply(server, root)
    # 実行
    started = time.monotonic()
    committed = _hand_back(server, root)
    elapsed = time.monotonic() - started
    log = wait_until(
        lambda: (
            "Webhook への送信が失敗した: 時間切れ: 2 秒（設定のキー: discord.send.timeout_sec）" in server.stderr_text()
            and server.stderr_text()
        ),
        timeout=TIMEOUT_LOG_WAIT_SEC,
    )
    # 検証
    assert committed.is_error is False, committed.text
    assert elapsed < QUICK_RESPONSE_SEC
    assert "secret-token" not in as_str(log)
    assert webhook.url not in as_str(log)
