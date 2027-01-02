"""server.py（MCP サーバーの組み立て・ツールの登録・結果とエラー）の単体テスト。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast, override
from urllib.parse import urlparse

import pytest
import yaml
from mcp.types import CallToolResult, TextContent, Tool, ToolAnnotations
from sse_starlette.sse import AppStatus
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from allowlist_helpers import ONE
from context_fixtures import FakeContext
from fakes import fake_like, ignoring_args
from json_values import as_dict, as_dicts, as_list
from mcp_prompt_helpers import schema_descriptions
from mindstella.features import external_docs
from mindstella.features.dialogs.dialog_rescue import DialogRescuer
from mindstella.features.migration import migrator
from mindstella.features.sessions import input_watch
from mindstella.features.sessions.api_error_resume import ApiErrorResumer
from mindstella.features.sessions.claude_input import claude_input
from mindstella.integrations import notify
from mindstella.integrations.transcription.voice_paste import VoicePasteTranscriber
from mindstella.server import commands, mcp_prompts, serve, server, startup, stop_after_response
from mindstella.shared import errors, store
from mindstella.shared.errors import (
    ApiError,
    ArgumentError,
    NotMindStellaSessionError,
    SchemaMismatchError,
    WorkspaceNotFoundError,
)
from mindstella.shared.kinds import KINDS
from mindstella.shared.state import SessionState, update_session
from mindstella.shared.workspace_id import workspace_id_of
from wait_helpers import break_defaults, set_waits

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Iterator, Mapping

    import httpx2
    from mcp.server.mcpserver import MCPServer
    from starlette.requests import Request

    from fixture_types import MakeItem, MakeWorkspace, SnapshotTree
    from mindstella.integrations.transcription.transcriber import Transcriber
    from mindstella.server.mcp_prompts import ArgPrompt

# build_server が登録するツールの名前（インターフェース定義『MCP サーバーの起動』）
EXPECTED_TOOL_NAMES = (
    "next_id",
    "update_settings",
    "create_preset",
    "update_preset",
    "delete_preset",
    "set_favorite",
    "register_external_doc",
    "unregister_external_doc",
    "adopt",
    "edit_option",
    "changes_since_read",
    "user_choices",
    "commit",
    "pending",
    "check",
    "export",
    "preview_url",
    "readme",
    "threads",
    "thread",
    "new_thread",
    "reply",
    "set_thread_status",
    "update_thread",
    "workspaces",
    "workspace",
    "create_workspace",
    "create_session",
    "sessions",
    "stop_session",
    "restart_session",
    "reconnect_mcp",
    "close_workspace",
    "reopen_workspace",
    "delete_workspace",
    "update_workspace",
    "add_allowed_operation",
    "allowed_operations",
    "remove_allowed_operation",
    "server_status",
    "server_stop",
)

# リポジトリの直下（tests/unit/mindstella/server の 4 つ上）
REPO_ROOT = Path(__file__).resolve().parents[4]

# MindStella の API と同じ操作のツール（インターフェース定義『ワークスペースの作成』ほか）
API_TOOL_NAMES = (
    "workspaces",
    "workspace",
    "create_workspace",
    "create_session",
    "sessions",
    "stop_session",
    "restart_session",
    "reconnect_mcp",
    "close_workspace",
    "reopen_workspace",
    "delete_workspace",
    "update_workspace",
)

# workspace を受けないツール
ADMIN_TOOL_NAMES = (
    *API_TOOL_NAMES,
    "add_allowed_operation",
    "allowed_operations",
    "remove_allowed_operation",
    "server_status",
    "server_stop",
)


class _FakeHttpServer:
    """run が呼ばれた引数を記録して、すぐ戻る偽の HTTP のサーバー（uvicorn.Server の代わり）。"""

    def __init__(self, *, on_run: Callable[[], None] | None = None) -> None:
        """終わり始めのマーカーと、run の引数を記録する入れ物を作る。"""
        self.should_exit = False
        self.socket_names: list[list[tuple[str, int]]] = []
        self._on_run = on_run

    def run(self, sockets: list[socket.socket] | None = None) -> None:
        """動かさずに、引き渡されたソケットの待ち受けの場所だけを記録する。"""
        self.socket_names.append([sock.getsockname() for sock in sockets or []])
        if self._on_run is not None:
            self._on_run()


class _FakeMcpServer:
    """streamable_http_app の引数を記録し、決めたアプリを返却する偽の MCP サーバー。"""

    def __init__(self) -> None:
        """アプリの代わりの値と、受け取った引数を記録する入れ物を作る。"""
        self.app = Starlette()
        self.app_kwargs: list[dict[str, object]] = []

    def streamable_http_app(self, *, streamable_http_path: str, host: str) -> Starlette:
        """受け取った引数を記録して、アプリの代わりを返却する。"""
        self.app_kwargs.append({"streamable_http_path": streamable_http_path, "host": host})
        return self.app


class _RecordingRegistry(serve.PreviewRegistry):
    """main が引き渡した外から閲覧する設定と文字起こしを記録する台帳。"""

    def __init__(
        self,
        write_lock: threading.Lock,
        *,
        port: int,
        external: serve.ExternalAccess | None = None,
        transcriber: Transcriber | None = None,
        input_targets: claude_input.InputTargets | None = None,
        state_root: Path | None = None,
        public_url: str | None = None,
        sessions: serve.SessionAccess | None = None,
        project_index_port: int | None = None,
    ) -> None:
        """受け取った値を記録し、台帳を作る。"""
        super().__init__(
            write_lock,
            port=port,
            external=external,
            transcriber=transcriber,
            input_targets=input_targets,
            state_root=state_root,
            public_url=public_url,
            sessions=sessions,
            project_index_port=project_index_port,
        )
        self.received_external = external
        self.received_transcriber = transcriber


class _MainSpy:
    """main へ引き渡す build と make_server の代わりを作り、受け取った値を記録する。"""

    def __init__(self, http_server: _FakeHttpServer) -> None:
        """make_server が返却する偽の HTTP のサーバーを受け取る。"""
        self.http_server = http_server
        self.mcp_server = _FakeMcpServer()
        self.previews: serve.PreviewRegistry | None = None
        self.build_calls = 0
        self.make_server_calls = 0

    def build(
        self,
        *,
        previews: serve.PreviewRegistry,
        write_lock: threading.Lock,
        status: Callable[[], dict[str, object]],
        context: server.ToolContext,
    ) -> _FakeMcpServer:
        """引き渡された previews を記録して、偽の MCP サーバーを返却する。"""
        self.build_calls += 1
        self.previews = previews
        return self.mcp_server

    def make_server(self, app: Starlette) -> _FakeHttpServer:
        """受け取ったアプリを確認せずに、偽の HTTP のサーバーを返却する。"""
        self.make_server_calls += 1
        return self.http_server


class _RaisingHttpServer(_FakeHttpServer):
    """run が RuntimeError を送出する偽の HTTP のサーバー。"""

    @override
    def run(self, sockets: list[socket.socket] | None = None) -> None:
        """ソケットを記録してから、例外で戻る。"""
        super().run(sockets)
        msg = "サーバーが落ちました"
        raise RuntimeError(msg)


class _SessionRecorder(serve.PreviewRegistry):
    """remember_session に引き渡された値を記録する配信の台帳。"""

    def __init__(self) -> None:
        """引き渡された値を記録する入れ物を作る。"""
        super().__init__(threading.Lock(), port=8784)
        self.remembered: list[tuple[Path, claude_input.Session]] = []

    @override
    def remember_session(self, root: Path, session: claude_input.Session) -> None:
        """宛先を書き換えずに、引き渡されたワークスペースとセッションを記録する。"""
        self.remembered.append((root, session))


def _text_of(result: CallToolResult) -> str:
    """結果の本文（最初の text）を返却する。"""
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


def _run_async[T](coroutine: Coroutine[object, object, T]) -> T:
    """動いているイベントループがあっても呼べるよう、新規スレッドで `asyncio.run` を呼んで結果を返却する。"""
    outcome: list[T] = []
    errors: list[BaseException] = []

    def _target() -> None:
        """コルーチンを動かし、結果か例外を記録する。"""
        try:
            outcome.append(asyncio.run(coroutine))
        except BaseException as error:  # noqa: BLE001
            # スレッドの外へ再送出するため、広く捕まえて記録する
            errors.append(error)

    thread = threading.Thread(target=_target)
    thread.start()
    thread.join()
    if errors:
        raise errors[0]
    return outcome[0]


def _spy_stop_all(
    monkeypatch: pytest.MonkeyPatch, deadlines: list[float | None] | None = None
) -> list[serve.PreviewRegistry]:
    """PreviewRegistry.stop_all を、呼ばれた台帳を記録する関数に差し替え、記録する入れ物を返却する。"""
    stopped: list[serve.PreviewRegistry] = []

    def _stop_all(self: serve.PreviewRegistry, *, deadline: float | None = None) -> None:
        """止めずに、呼ばれた台帳と期限だけを記録する。"""
        stopped.append(self)
        if deadlines is not None:
            deadlines.append(deadline)

    monkeypatch.setattr(serve.PreviewRegistry, "stop_all", _stop_all)
    return stopped


@pytest.fixture(autouse=True)
def _skip_startup_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    """main が端末の project-index へつながらないよう、起動時の照合を何もしない関数に差し替える。"""
    monkeypatch.setattr(startup, "reconcile_before_listen", ignoring_args(lambda: None))
    monkeypatch.setattr(startup, "start_agent_flows_check", ignoring_args(lambda: threading.Thread()))
    monkeypatch.setattr(startup, "start_serve_registered", ignoring_args(threading.Thread))


@pytest.fixture(autouse=True)
def _restore_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """main が設定した待ちの上限を、テストの後に元の値へ戻す。"""
    set_waits(monkeypatch, {})


@pytest.fixture
def registry() -> Iterator[serve.PreviewRegistry]:
    """配信の台帳を作り、使用し終わったら起動した配信を全て止める。"""
    created = serve.PreviewRegistry(threading.Lock(), port=8784)
    yield created
    created.stop_all()


class _RecordingExternalWatch:
    """見回りを依頼されたワークスペースを記録する外部の資料の見回り。"""

    def __init__(self, runs: list[Path]) -> None:
        """記録する入れ物を受け取る。"""
        self.runs = runs

    def run_now(self, root: Path) -> None:
        """見回らずに、ワークスペースを記録する。"""
        self.runs.append(root)


class _NoExternalWatch:
    """何もしない外部の資料の見回り。"""

    def run_now(self, root: Path) -> None:
        """見回らない。"""


@dataclass
class _ToolContext(FakeContext):
    """ツールが受ける常駐サーバーの文脈の偽。外部の資料の見回りを持つ。"""

    external_watch: server.ExternalWatchTrigger = field(default_factory=_NoExternalWatch)


def _build(
    previews: serve.PreviewRegistry,
    *,
    status: Callable[[], dict[str, object]] | None = None,
    state_root: Path | None = None,
    external_watch: server.ExternalWatchTrigger | None = None,
    context: _ToolContext | None = None,
) -> MCPServer:
    """status を何もしない関数にしてサーバーを組み立てる。外部の資料の見回りは、引き渡さなければ何もしない。"""
    return server.build_server(
        previews=previews,
        write_lock=threading.Lock(),
        status=(lambda: {}) if status is None else status,
        context=context
        or _ToolContext(
            state_root=Path("/nonexistent/state") if state_root is None else state_root,
            pi_port=PI_PORT,
            external_watch=_NoExternalWatch() if external_watch is None else external_watch,
        ),
    )


# 外部の資料の登録に引き渡す project-index のポート（偽に差し替えるので、どこにもつながない）
PI_PORT = 18786


def _write_mindstella_session(state_root: Path, root: Path, claude_session_id: str) -> None:
    """そのワークスペースの session.json に、Claude Code の session_id を持つ MindStella のセッションを配置する。"""
    session = SessionState(
        session="mindstella-ws",
        status="running",
        started_at="2026-11-15T00:00:00+00:00",
        claude_session_id=claude_session_id,
    )
    update_session(state_root, workspace_id_of(root), lambda _: session)


def _session_of(cwd: Path) -> dict[str, str]:
    """作業フォルダが cwd の、tmux の外部のセッションの値を返却する。"""
    return {"cwd": str(cwd), "claude_config_dir": str(cwd / "cfg")}


def _listing_of(started: list[tuple[Path, str]]) -> list[dict[str, object]]:
    """start したワークスペースと URL から、配信の一覧に出るはずの要素を返却する。"""
    return [{"workspace": str(root.resolve()), "url": url} for root, url in started]


def test_main(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """空きポートで動かし、戻ったら配信を止めて 0（正常系）。"""
    # 準備
    stopped = _spy_stop_all(monkeypatch)
    spy = _MainSpy(_FakeHttpServer())
    # 実行
    result = server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert result == 0
    assert spy.http_server.socket_names == [[("127.0.0.1", free_port)]]
    assert stopped == [spy.previews]


def test_main_when_log_file(tmp_path: Path, restore_logging: None) -> None:
    """待ち受けられない場合も、指定した記録のファイルに理由を残す（正常系）。"""
    # 準備
    log_file = tmp_path / "logs" / "server.log"
    environ = {"MINDSTELLA_PORT": "abc", "MINDSTELLA_LOG_FILE": str(log_file)}
    # 実行
    result = server.main(environ=environ)
    # 検証
    assert result == 1
    lines = [line for line in log_file.read_text(encoding="utf-8").splitlines() if "abc" in line]
    assert len(lines) == 1
    assert "ERROR" in lines[0]


def test_main_when_reconciled(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """待ち受けの前に照合し、エージェントフローの配信元の確認を始める（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    order: list[tuple[str, object]] = []
    monkeypatch.setattr(
        startup, "reconcile_before_listen", fake_like(startup.reconcile_before_listen)(lambda ctx: order.append(("reconcile", ctx)))
    )
    monkeypatch.setattr(
        startup,
        "start_agent_flows_check",
        fake_like(startup.start_agent_flows_check)(lambda ctx, stop: order.append(("agent_flows", ctx)) or threading.Thread()),
    )
    spy = _MainSpy(_FakeHttpServer(on_run=lambda: order.append(("run", None))))
    # 実行
    server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert len(order) == 3
    assert (order[0][0], order[1][0], order[2][0]) == ("reconcile", "agent_flows", "run")
    assert isinstance(order[0][1], server.ServerContext)
    assert order[1][1] is order[0][1]


def test_main_when_background_started(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """書き込みの再試行と登録の見回りに、停止で立つ同じマーカーを指定する（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    stops: list[threading.Event] = []

    def _start(ctx: object, stop: threading.Event) -> threading.Thread:
        """始めずに、受け取ったマーカーを記録する。"""
        stops.append(stop)
        return threading.Thread()

    monkeypatch.setattr(startup, "start_agent_flows_check", _start)
    monkeypatch.setattr(startup, "start_serve_registered", _start)
    monkeypatch.setattr(serve.PreviewRegistry, "start_registration_watch", _start)
    set_while_running: list[bool] = []
    spy = _MainSpy(_FakeHttpServer(on_run=lambda: set_while_running.extend(stop.is_set() for stop in stops)))
    # 実行
    server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert len(stops) == 3
    assert stops[0] is stops[1] is stops[2]
    assert set_while_running == [False, False, False]
    assert stops[0].is_set() is True


def test_main_when_server_raises(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """HTTP のサーバーが例外で戻っても配信を止める（正常系）。"""
    # 準備
    stopped = _spy_stop_all(monkeypatch)
    spy = _MainSpy(_RaisingHttpServer())
    # 実行・検証
    with pytest.raises(RuntimeError, match="サーバーが落ちました"):
        server.main(
            build=spy.build,
            make_server=spy.make_server,
            environ={"MINDSTELLA_PORT": str(free_port)},
        )
    assert stopped == [spy.previews]


def test_main_when_external_access_set(monkeypatch: pytest.MonkeyPatch, free_port: int, tmp_path: Path) -> None:
    """環境変数の外から閲覧する設定を台帳へ引き渡す（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    monkeypatch.setattr(server, "PreviewRegistry", _RecordingRegistry)
    spy = _MainSpy(_FakeHttpServer())
    environ = {
        "MINDSTELLA_PORT": str(free_port),
        "MINDSTELLA_ALLOWED_HOSTS": "preview.example.test",
        "XDG_CONFIG_HOME": str(tmp_path),
    }
    # 実行
    server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    previews = spy.previews
    assert isinstance(previews, _RecordingRegistry)
    assert previews.received_external is not None
    assert previews.received_external.allowed_hosts == frozenset({"preview.example.test"})


def test_main_when_transcriber_set(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """環境変数で選んだ文字起こしを台帳へ引き渡す（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    monkeypatch.setattr(server, "PreviewRegistry", _RecordingRegistry)
    spy = _MainSpy(_FakeHttpServer())
    environ = {
        "MINDSTELLA_PORT": str(free_port),
        "MINDSTELLA_TRANSCRIBER_URL": "http://127.0.0.1:50000",
    }
    # 実行
    server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    previews = spy.previews
    assert isinstance(previews, _RecordingRegistry)
    assert isinstance(previews.received_transcriber, VoicePasteTranscriber)
    assert previews.received_transcriber.base_url == "http://127.0.0.1:50000"


def test_main_when_transcriber_invalid(caplog: pytest.LogCaptureFixture, free_port: int) -> None:
    """文字起こしの環境変数の値が誤りなら待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    environ = {"MINDSTELLA_PORT": str(free_port), "MINDSTELLA_TRANSCRIBER": "whisper"}
    # 実行
    result = server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    assert result == 1
    assert "MINDSTELLA_TRANSCRIBER" in caplog.text
    assert "whisper" in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0


def test_main_when_stop_deadline(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """終了時のフックの待ちを、停止の上限の 3 分の 2 に収める（正常系）。"""
    # 準備
    deadlines: list[float | None] = []
    _spy_stop_all(monkeypatch, deadlines)
    returned: list[float] = []
    spy = _MainSpy(_FakeHttpServer(on_run=lambda: returned.append(time.monotonic())))
    environ = {"MINDSTELLA_PORT": str(free_port), "MINDSTELLA_SERVER_STOP_TIMEOUT": "30"}
    # 実行
    server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    [deadline] = deadlines
    assert deadline is not None
    assert deadline - returned[0] == pytest.approx(20.0, abs=1.0)


def test_main_when_stop_timeout_invalid(caplog: pytest.LogCaptureFixture, free_port: int) -> None:
    """停止の上限の環境変数が誤っていれば、待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    environ = {"MINDSTELLA_PORT": str(free_port), "MINDSTELLA_SERVER_STOP_TIMEOUT": "9"}
    # 実行
    result = server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    assert result == 1
    assert "MINDSTELLA_SERVER_STOP_TIMEOUT" in caplog.text
    assert spy.make_server_calls == 0


def test_main_when_home_settings_invalid(
    caplog: pytest.LogCaptureFixture, free_port: int, tmp_path: Path
) -> None:
    """ホームの設定が読み込めなければ待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    folder = tmp_path / "mindstella"
    folder.mkdir()
    (folder / "settings.yaml").write_text('account:\n  release_on_limit: "no"\n', encoding="utf-8")
    environ = {"MINDSTELLA_PORT": str(free_port), "XDG_CONFIG_HOME": str(tmp_path)}
    # 実行
    result = server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    assert result == 1
    assert "settings.yaml" in caplog.text
    assert "release_on_limit" in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0


def test_main_when_defaults_invalid(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, free_port: int
) -> None:
    """既定値のファイルを読み込めなければ待ち受けずに 1（異常系）。"""
    # 準備
    break_defaults(monkeypatch)
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    # 実行
    result = server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert result == 1
    assert "defaults.yaml" in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0


def test_main_when_mcp_prompts_invalid(caplog: pytest.LogCaptureFixture, free_port: int) -> None:
    """MCP の説明文に誤りがあれば、待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)

    def _build_invalid(**_kwargs: object) -> MCPServer:
        """説明の不足として断る。"""
        msg = "/p/mcp/mindstella.yaml: commit.summary の説明がありません"
        raise mcp_prompts.InvalidMcpPromptError(msg)

    # 実行
    result = server.main(
        build=_build_invalid, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert result == 1
    assert "mindstella.yaml" in caplog.text
    assert "commit.summary" in caplog.text
    assert spy.make_server_calls == 0
    server.bind_socket(free_port).close()


def test_main_when_stop_requested(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """応答を送信し終えたら HTTP のサーバーを終わらせる（正常系）。"""
    # 準備（run の中で、停止を依頼する経路を呼ぶ）
    _spy_stop_all(monkeypatch)
    bodies: list[str] = []

    async def _stop(request: Request) -> PlainTextResponse:
        """停止を依頼し、その時点の終わり始めのマーカーを返却する。"""
        stop_after_response.request_stop(request.scope)
        return PlainTextResponse(str(spy.http_server.should_exit))

    spy = _MainSpy(
        _FakeHttpServer(on_run=lambda: bodies.append(TestClient(spy.mcp_server.app).get("/stop").text))
    )
    spy.mcp_server.app = Starlette(routes=[Route("/stop", _stop)])
    # 実行
    result = server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": str(free_port)}
    )
    # 検証
    assert bodies == ["False"]
    assert spy.http_server.should_exit is True
    assert result == 0


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("abc", id="not_integer"),
        pytest.param("0", id="zero"),
        pytest.param("70000", id="too_large"),
    ],
)
def test_main_when_port_invalid(caplog: pytest.LogCaptureFixture, value: str) -> None:
    """ポートの値が誤りなら待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    # 実行
    result = server.main(
        build=spy.build, make_server=spy.make_server, environ={"MINDSTELLA_PORT": value}
    )
    # 検証
    assert result == 1
    assert "ERROR" in caplog.text
    assert value in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0


def test_main_when_port_in_use(caplog: pytest.LogCaptureFixture, listening_port: int) -> None:
    """ポートが使用されていれば待ち受けずに 1（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    # 実行
    result = server.main(
        build=spy.build,
        make_server=spy.make_server,
        environ={"MINDSTELLA_PORT": str(listening_port)},
    )
    # 検証
    assert result == 1
    assert "ERROR" in caplog.text
    assert str(listening_port) in caplog.text
    assert "MINDSTELLA_PORT" in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({}, 8784, id="unset"),
        pytest.param({"MINDSTELLA_PORT": ""}, 8784, id="empty"),
        pytest.param({"MINDSTELLA_PORT": "9000"}, 9000, id="set"),
    ],
)
def test_read_port(environ: dict[str, str], expected: int) -> None:
    """無ければ既定、あればその値（正常系）。"""
    # 実行
    result = server.read_port(environ)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("abc", id="not_integer"),
        pytest.param("0", id="zero"),
        pytest.param("65536", id="too_large"),
        pytest.param("-1", id="negative"),
    ],
)
def test_read_port_when_invalid(value: str) -> None:
    """整数でないか範囲の外なら InvalidPortError（異常系）。"""
    # 実行・検証
    with pytest.raises(server.InvalidPortError) as raised:
        server.read_port({"MINDSTELLA_PORT": value})
    assert raised.value.value == value


@pytest.mark.parametrize(
    ("relative", "pattern"),
    [
        pytest.param(".mcp.json", r"\$\{MINDSTELLA_PORT:-(\d+)\}", id="mcp_json"),
        pytest.param("bin/mindstella", r"MINDSTELLA_PORT\s.*既定は (\d+)", id="launcher"),
        pytest.param("README.md", r"127\.0\.0\.1:(\d+)", id="readme"),
    ],
)
def test_read_port_default_matches_plugin_files(plugin_dir: Path, relative: str, pattern: str) -> None:
    """定数を参照できないプラグインのファイルの既定のポートが、既定のポートと同じ（正常系）。"""
    # 準備
    text = (plugin_dir / relative).read_text(encoding="utf-8")
    # 実行
    ports = [int(port) for port in cast("list[str]", re.findall(pattern, text))]
    # 検証
    assert ports
    assert all(port == server.read_port({}) for port in ports)


def test_bind_socket(free_port: int) -> None:
    """127.0.0.1 の空きポートに bind する（正常系）。"""
    # 実行
    with server.bind_socket(free_port) as bound:
        # 検証
        assert bound.getsockname() == ("127.0.0.1", free_port)


def test_bind_socket_when_in_use(listening_port: int) -> None:
    """待ち受けているポートなら PortInUseError（異常系）。"""
    # 実行・検証
    with pytest.raises(server.PortInUseError) as raised:
        server.bind_socket(listening_port)
    assert raised.value.port == listening_port


def test_build_status(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """台帳の配信を並べた状態（正常系）。"""
    # 準備
    second = make_workspace(make_item("D-1"), name="b")
    first = make_workspace(make_item("D-1"), name="a")
    second_url, _ = registry.start(second)
    first_url, _ = registry.start(first)
    # 実行
    result = server.build_status(
        registry,
        port=8784,
        started_at="2026-11-02T01:00:00+00:00",
        plugin_root=Path("/p"),
        version="v0.12.0",
    )
    # 検証
    assert result["name"] == "mindstella"
    assert result["pid"] == os.getpid()
    assert result["previews"] == _listing_of([(first, first_url), (second, second_url)])
    assert result["request_limits"] == {
        "create_session_sec": 127.5,
        "list_sessions_sec": 15.0,
        "reconnect_mcp_sec": 210.0,
    }


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(errors.ApiError(502, "launch", "時間切れ"), id="timeout"),
        pytest.param(OSError("tmux が見つかりません"), id="os_error"),
    ],
)
def test_restart_for_comment_when_alive_unknown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """生死を確認できなければ、例外を送出せず、再起動もしない（異常系）。"""
    # 準備
    restarted: list[bool] = []

    def _fail() -> bool:
        """生死の確認を失敗させる。"""
        raise error

    monkeypatch.setattr(server.sessions, "is_alive", ignoring_args(_fail))
    monkeypatch.setattr(server.sessions, "request_restart", ignoring_args(lambda: restarted.append(True)))
    # 実行
    with caplog.at_level(logging.WARNING):
        result = server._restart_for_comment(tmp_path, FakeContext(state_root=tmp_path))
    # 検証
    assert result is False
    assert restarted == []
    assert "mindstella.session.pane_check_failed" in [record.getMessage() for record in caplog.records]


def test_run_server_stop(
    registry: serve.PreviewRegistry, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """配信を返却して止めるよう頼む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    url, _ = registry.start(root)
    requests: list[bool] = []
    # 実行
    result = server.run_server_stop(registry, request_stop=lambda: requests.append(True))
    # 検証
    assert result["stopping"] is True
    assert result["previews"] == _listing_of([(root, url)])
    assert requests == [True]


def _tool_schemas(tools: list[Tool]) -> dict[str, dict[str, object]]:
    """ツールの名前 → 入力のスキーマを返却する。"""
    return {tool.name: tool.input_schema for tool in tools}


def _not_requiring(schemas: dict[str, dict[str, object]], key: str) -> list[str]:
    """入力のスキーマの required に key を持たないツールの名前を返却する。"""
    return [name for name, schema in schemas.items() if key not in as_list(schema.get("required", []))]


def _requiring(schemas: dict[str, dict[str, object]], key: str) -> list[str]:
    """入力のスキーマの required に key を持つツールの名前を返却する。"""
    return [name for name, schema in schemas.items() if key in as_list(schema.get("required", []))]


def _lacking_property(schemas: dict[str, dict[str, object]], key: str) -> list[str]:
    """入力のスキーマの properties に key を持たないツールの名前を返却する。"""
    return [name for name, schema in schemas.items() if key not in as_dict(schema["properties"])]


def test_build_server() -> None:
    """管理のツールの他は全てのツールを workspace つきで登録する（正常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    tools = _run_async(mcp_server.list_tools())
    # 検証
    schemas = _tool_schemas(tools)
    assert tuple(schemas) == EXPECTED_TOOL_NAMES
    assert server.TOOL_NAMES == EXPECTED_TOOL_NAMES
    assert _not_requiring(schemas, "workspace") == list(ADMIN_TOOL_NAMES)
    assert _lacking_property(schemas, "session") == []
    assert _requiring(schemas, "session") == []


def test_build_server_descriptions() -> None:
    """登録する instructions とツールの説明が、説明文のファイルと一致する（正常系）。"""
    # 準備
    prompts = mcp_prompts.load_mcp_prompts(mcp_prompts.MCP_PROMPT_FILE)
    # 実行
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    tools = _run_async(mcp_server.list_tools())
    # 検証
    assert mcp_server.instructions == prompts.instructions
    assert {tool.name: tool.description for tool in tools} == {
        name: tool.description for name, tool in prompts.tools.items()
    }


def _prompt_descriptions(args: Mapping[str, ArgPrompt], path: str) -> dict[str, object]:
    """説明文のファイルの項目のパス → 説明を、入れ子の項目を含めて返却する。"""
    result: dict[str, object] = {}
    for name, arg in args.items():
        result[f"{path}.{name}"] = arg.description
        result |= _prompt_descriptions(arg.properties, f"{path}.{name}")
    return result


@pytest.mark.parametrize("name", EXPECTED_TOOL_NAMES)
def test_build_server_argument_descriptions(name: str) -> None:
    """引数と入れ子の項目が、説明文のファイルと足りない・余るものなく一致する（正常系）。"""
    # 準備
    prompts = mcp_prompts.load_mcp_prompts(mcp_prompts.MCP_PROMPT_FILE)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    schema = _tool_schemas(_run_async(mcp_server.list_tools()))[name]
    # 実行
    result = schema_descriptions(schema, name)
    # 検証
    assert result == _prompt_descriptions(prompts.tools[name].args, name)


def test_build_server_kinds_description() -> None:
    """next_id の kind の説明が、記録の種類の名前を全て持つ（正常系）。"""
    # 実行
    prompts = mcp_prompts.load_mcp_prompts(mcp_prompts.MCP_PROMPT_FILE)
    # 検証
    assert "・".join(KINDS) in prompts.tools["next_id"].args["kind"].description


def _load_design(path: str) -> dict[str, object]:
    """リポジトリの直下からのパスの設計書を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((REPO_ROOT / path).read_text(encoding="utf-8"))))


def test_tool_names_match_design() -> None:
    """MCP サーバーの設計書のツールの一覧と、登録するツールが一致する（正常系）。"""
    # 準備
    design = _load_design("docs/mcp-server/MCP-1141-1.yaml")
    # 実行
    result = tuple(str(tool["name"]) for tool in as_dicts(design["tools"]))
    # 検証
    assert result == server.TOOL_NAMES


def _tool_interface(name: str) -> dict[str, object]:
    """MCP サーバーの設計書でツールが指すインターフェース定義を返却する。"""
    tools = as_dicts(_load_design("docs/mcp-server/MCP-1141-1.yaml")["tools"])
    interfaces = {str(tool["name"]): str(tool["interface"]) for tool in tools}
    return _load_design(f"docs/interface/{interfaces[name].removesuffix('#')}.yaml")


def _design_annotations(design: dict[str, object]) -> ToolAnnotations:
    """インターフェース定義の値から、登録する注釈を作る。記載が必要な値が無ければ KeyError。"""
    # 読み取りのみ: destructive は記載されないため、確認しない
    if design["read_only"] is True:
        return ToolAnnotations(read_only_hint=True)
    # 書き込む: destructive の記載が必須で、偽の場合も明示する
    return ToolAnnotations(read_only_hint=False, destructive_hint=cast("bool", design["destructive"]))


@pytest.mark.parametrize("name", EXPECTED_TOOL_NAMES)
def test_build_server_annotations(name: str) -> None:
    """登録するツールのタイトルと注釈が、インターフェース定義の値と一致する（正常系）。"""
    # 準備
    design = _tool_interface(name)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    tools = {tool.name: tool for tool in _run_async(mcp_server.list_tools())}
    # 検証
    assert tools[name].title == design["title"]
    assert tools[name].annotations == _design_annotations(design)


def test_build_server_api_tools() -> None:
    """MindStella の API と同じ操作のツールがあり、init が無い（正常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    names = [tool.name for tool in _run_async(mcp_server.list_tools())]
    # 検証
    assert set(API_TOOL_NAMES) <= set(names)
    assert "init" not in names


def _record_update(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, object]]:
    """workspaces.update_workspace を、受けた本文を記録して空の変更を返却する関数に差し替える。"""
    received: list[dict[str, object]] = []

    def _update(workspace_id: str, request: dict[str, object], _ctx: object) -> dict[str, object]:
        received.append(request)
        return {"id": workspace_id, "changed": []}

    monkeypatch.setattr(server.workspaces, "update_workspace", _update)
    return received


def test_build_server_when_update_workspace_omits_null(monkeypatch: pytest.MonkeyPatch) -> None:
    """update_workspace は指定した引数だけを本文にして引き渡す（正常系）。"""
    # 準備
    received = _record_update(monkeypatch)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "update_workspace",
            {"workspace_id": "mindstella-ws-000000", "plugin_dirs": ["/plugins/aituber"]},
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received == [{"plugin_dirs": ["/plugins/aituber"]}]


def test_build_server_when_update_workspace_remove_flow(monkeypatch: pytest.MonkeyPatch) -> None:
    """remove_flow: true を本文の flow: null にする（正常系）。"""
    # 準備
    received = _record_update(monkeypatch)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "update_workspace", {"workspace_id": "mindstella-ws-000000", "remove_flow": True}
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received == [{"flow": None}]


def test_build_server_when_update_workspace_flow_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    """flow と remove_flow を同時に指定すると引数の誤り（異常系）。"""
    # 準備
    received = _record_update(monkeypatch)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "update_workspace",
            {
                "workspace_id": "mindstella-ws-000000",
                "flow": {"source": "aituber", "doc": "flow-1"},
                "remove_flow": True,
            },
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    text = "".join(item.text for item in result.content if isinstance(item, TextContent))
    assert "remove_flow" in text
    assert received == []


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        pytest.param(
            {"folder": "/w/家計簿", "claude_md_imports": ["~/a.md"]}, ["~/a.md"], id="given"
        ),
        pytest.param({"folder": "/w/家計簿"}, [], id="omitted"),
    ],
)
def test_build_server_create_workspace_claude_md_imports(
    monkeypatch: pytest.MonkeyPatch, arguments: dict[str, object], expected: list[str]
) -> None:
    """create_workspace は claude_md_imports を本文に入れて渡し、省略は空の並びにする（正常系）。"""
    # 準備
    received: list[dict[str, object]] = []

    def _create(request: dict[str, object], _ctx: object) -> tuple[int, dict[str, object]]:
        received.append(request)
        return 201, {"id": "mindstella-家計簿-000000", "url": "http://127.0.0.1:8784/", "result": "created"}

    monkeypatch.setattr(server.workspaces, "create_workspace", _create)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(mcp_server.call_tool("create_workspace", arguments))
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received[0]["claude_md_imports"] == expected


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        pytest.param(
            {"folder": "/w/家計簿", "system_prompt_files": ["~/p.md"]}, ["~/p.md"], id="given"
        ),
        pytest.param({"folder": "/w/家計簿"}, [], id="omitted"),
    ],
)
def test_build_server_create_workspace_system_prompt_files(
    monkeypatch: pytest.MonkeyPatch, arguments: dict[str, object], expected: list[str]
) -> None:
    """create_workspace は system_prompt_files を本文に入れ、省略は空の並びにする（正常系）。"""
    # 準備
    received: list[dict[str, object]] = []

    def _create(request: dict[str, object], _ctx: object) -> tuple[int, dict[str, object]]:
        received.append(request)
        return 201, {"id": "mindstella-家計簿-000000", "url": "http://127.0.0.1:8784/", "result": "created"}

    monkeypatch.setattr(server.workspaces, "create_workspace", _create)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(mcp_server.call_tool("create_workspace", arguments))
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received[0]["system_prompt_files"] == expected


def test_build_server_update_workspace_system_prompt_files(monkeypatch: pytest.MonkeyPatch) -> None:
    """update_workspace は system_prompt_files を本文に入れる（正常系）。"""
    # 準備
    received = _record_update(monkeypatch)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "update_workspace", {"workspace_id": "mindstella-ws-000000", "system_prompt_files": []}
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received == [{"system_prompt_files": []}]


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        pytest.param({"resume": False}, False, id="new-conversation"),
        pytest.param({}, None, id="omitted"),
    ],
)
def test_build_server_restart_session_resume(
    monkeypatch: pytest.MonkeyPatch, arguments: dict[str, object], *, expected: bool | None
) -> None:
    """restart_session は resume をそのまま指定する（正常系）。"""
    # 準備
    received: list[object] = []

    def _restart(
        workspace_id: str,
        session_id: str | None,
        _reason: str,
        _ctx: object,
        *,
        force: bool,
        account: str | None = None,
        resume: bool | None = None,
    ) -> tuple[int, dict[str, object]]:
        received.append(resume)
        return 202, {"session": session_id, "status": "restarting", "warnings": []}

    monkeypatch.setattr(server.sessions, "restart_session", _restart)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "restart_session",
            {"workspace_id": "mindstella-ws-000000", "session_id": "S-0123456789ab", **arguments},
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert received == [expected]


@pytest.mark.parametrize(
    ("outcome", "is_error"),
    [
        pytest.param({"session": "S-0123456789ab", "result": "reconnected"}, False, id="reconnected"),
        pytest.param({"session": "S-0123456789ab", "result": "failed"}, False, id="failed"),
        pytest.param(ApiError(409, "screen", "入力できない画面が出ています"), True, id="rejected"),
    ],
)
def test_build_server_reconnect_mcp(
    monkeypatch: pytest.MonkeyPatch, outcome: dict[str, object] | ApiError, *, is_error: bool
) -> None:
    """reconnect_mcp は再接続の結果を返却する（正常系）。"""
    # 準備
    received: list[tuple[str, str]] = []

    def _reconnect(workspace_id: str, session_id: str, _ctx: object) -> dict[str, object]:
        received.append((workspace_id, session_id))
        if isinstance(outcome, ApiError):
            raise outcome
        return outcome

    monkeypatch.setattr(server.mcp_reconnect, "reconnect_mcp", _reconnect)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "reconnect_mcp", {"workspace_id": "mindstella-ws-000000", "session_id": "S-0123456789ab"}
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is is_error
    assert received == [("mindstella-ws-000000", "S-0123456789ab")]
    assert cast("object", result.structured_content) == (None if is_error else outcome)
    assert _text_of(result).startswith("エラー: ") is is_error


def test_build_server_when_relative_workspace(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """相対パスの workspace をセッションの作業フォルダから読み込む（正常系）。"""
    # 準備
    make_workspace(make_item("D-1"), name="ws")
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(
        mcp_server.call_tool("pending", {"workspace": "ws", "session": _session_of(tmp_path)})
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert cast("object", result.structured_content) is not None
    assert as_dict(cast("object", result.structured_content))["added"] == []
    assert as_dict(cast("object", result.structured_content))["changed"] == []


def test_build_server_when_user_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """user_choices が利用者が案を選んだ検討事項を返却し、何も書き換えない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
            user_choice={"key": "B", "at": "2026-10-01T00:00:00+00:00"},
        )
    )
    before = snapshot_tree(root)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(mcp_server.call_tool("user_choices", {"workspace": str(root)}))
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert cast("object", result.structured_content) is not None
    assert [item["id"] for item in as_dicts(as_dict(cast("object", result.structured_content))["items"])] == ["D-1"]
    assert snapshot_tree(root) == before


def test_build_server_when_set_favorite(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """set_favorite でお気に入りを書き込み、保持した記録の応答を捨てる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    previews = serve.PreviewRegistry(threading.Lock(), port=8784)
    discarded: list[Path] = []
    monkeypatch.setattr(previews, "discard_records", discarded.append)
    mcp_server = _build(previews)
    # 実行
    result = _run_async(
        mcp_server.call_tool("set_favorite", {"workspace": str(root), "id": "A-1", "favorite": True})
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert cast("object", result.structured_content) == {"favorites": ["A-1"], "changed": True}
    assert discarded == [root]


def _payload(result: object) -> dict[str, object]:
    """ツールの構造化の結果を返却する。"""
    assert isinstance(result, CallToolResult)
    return as_dict(cast("object", result.structured_content))


def test_build_server_when_allowed_operations(tmp_path: Path) -> None:
    """許可の一覧の項目を追加・参照・削除し、呼び出したセッションを記録する（正常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=tmp_path / "state")
    given = {"operation": "サーバーの停止", "places": [{"path": "/opt/repo"}], "reason": "検証のため"}
    # 実行
    added = _run_async(
        mcp_server.call_tool("add_allowed_operation", {**given, "session": _session_of(tmp_path)})
    )
    listed = _run_async(mcp_server.call_tool("allowed_operations", {}))
    item = as_dict(_payload(added)["item"])
    removed = _run_async(mcp_server.call_tool("remove_allowed_operation", {"id": item["id"]}))
    missing = _run_async(mcp_server.call_tool("remove_allowed_operation", {"id": item["id"]}))
    # 検証
    assert _payload(listed)["operations"] == [item]
    assert _payload(removed)["item"] == item
    assert cast("CallToolResult", missing).is_error is True
    record = (tmp_path / "state" / "allowed-operations.json").read_text(encoding="utf-8")
    callers = [as_dict(change["operation_changed"]) for change in as_dicts(as_dict(cast("object", json.loads(record)))["notices"])]
    assert [as_dict(as_dict(change["route"])["tool"])["cwd"] for change in callers] == [str(tmp_path), None]


def test_main_when_allowlist_connected(
    monkeypatch: pytest.MonkeyPatch, free_port: int, tmp_path: Path
) -> None:
    """見回りに、許可の一覧の通知と読み込みを接続する（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    given: dict[str, object] = {}

    def start_input_watch(*_args: object, **kwargs: object) -> threading.Thread:
        """始めずに、受け取った引数を記録する。"""
        given.update(kwargs)
        return threading.Thread()

    monkeypatch.setattr(input_watch, "start_input_watch", start_input_watch)
    path = tmp_path / "config" / "mindstella" / "allowed-operations.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(ONE, encoding="utf-8")
    spy = _MainSpy(_FakeHttpServer())
    # 実行
    server.main(
        build=spy.build,
        make_server=spy.make_server,
        environ={
            "MINDSTELLA_PORT": str(free_port),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
        },
    )
    cast("Callable[[], None]", given["before_round"])()
    # 検証
    assert (tmp_path / "state" / "mindstella" / "allowed-operations.json").exists()
    rescuer = given["dialogs"]
    assert isinstance(rescuer, DialogRescuer)
    assert [operation.id for operation in rescuer._load_allowlist().operations] == ["AO-00000001"]
    assert isinstance(given["failures"], ApiErrorResumer)


def test_build_server_when_relative_without_session() -> None:
    """セッションが無い相対パスは引数の誤り（異常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    result = _run_async(mcp_server.call_tool("pending", {"workspace": "ws"}))
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert _text_of(result).startswith("エラー: 引数の誤り: workspace:")


def test_build_server_when_session_given(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """セッションを受けたらそのワークスペースの宛先を書き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    raw_session = {
        "cwd": str(tmp_path),
        "claude_config_dir": str(tmp_path / "cfg"),
        "tmux": "/s,1,0",
        "tmux_pane": "%3",
        "claude_pid": 40,
        "claude_started_at": "Mon Nov 2 10:00:00 2026",
    }
    previews = _SessionRecorder()
    mcp_server = _build(previews)
    # 実行
    _run_async(mcp_server.call_tool("pending", {"workspace": str(root), "session": raw_session}))
    # 検証
    assert previews.remembered == [(root, claude_input.parse_session(raw_session))]


def test_build_server_when_status_route() -> None:
    """GET /_admin/status が status の結果を返却する（正常系）。"""
    # 準備
    mcp_server = _build(
        serve.PreviewRegistry(threading.Lock(), port=8784), status=lambda: {"name": "mindstella"}
    )
    # 実行
    with TestClient(mcp_server.streamable_http_app()) as client:
        response = client.get("/_admin/status")
    # 検証
    assert response.status_code == 200
    assert response.json() == {"name": "mindstella"}


def test_build_server_when_preview_route(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """配信の経路を MCP と同じ待ち受けに登録する（正常系）。"""
    # 準備
    registry = serve.PreviewRegistry(threading.Lock(), port=8784)
    root = make_workspace(make_item("D-1"))
    url, _started = registry.start(root)
    mcp_server = _build(registry, status=lambda: {"name": "mindstella"})
    # 実行
    try:
        with TestClient(mcp_server.streamable_http_app(), base_url="http://127.0.0.1:8784") as client:
            page = client.get(urlparse(url).path)
            status = client.get("/_admin/status")
    finally:
        registry.stop_all()
    # 検証
    assert page.status_code == 200
    assert "text/html" in page.headers["Content-Type"]
    assert status.status_code == 200
    assert status.json() == {"name": "mindstella"}


def test_call_tool() -> None:
    """辞書を結果にする（正常系）。"""
    # 実行
    result = server.call_tool(lambda: {"id": "D-1"}, write_lock=threading.Lock())
    # 検証
    assert result.is_error is False
    assert cast("object", result.structured_content) == {"id": "D-1"}


def test_call_tool_when_mindmap_error() -> None:
    """MindmapError はツールのエラー（正常系）。"""

    def _handler() -> dict[str, object]:
        """ワークスペースが無いエラーを送出する。"""
        msg = "ワークスペースがありません: /x"
        raise WorkspaceNotFoundError(msg)

    # 実行
    result = server.call_tool(_handler, write_lock=threading.Lock())
    # 検証
    assert result.is_error is True
    assert _text_of(result).startswith("エラー: ")


def test_call_tool_when_unexpected_error() -> None:
    """予期しない例外もトレースバックを出さずツールのエラー（正常系）。"""

    def _handler() -> dict[str, object]:
        """想定していない例外を送出する。"""
        msg = "x"
        raise KeyError(msg)

    # 実行
    result = server.call_tool(_handler, write_lock=threading.Lock())
    # 検証
    assert result.is_error is True
    text = _text_of(result)
    assert text.startswith("エラー: 予期しないエラー（KeyError）")
    assert "Traceback" not in text


def test_call_tool_when_lock_root(tmp_path: Path) -> None:
    """書き換えるツールは鍵を取って呼ぶ（正常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / ".mindstella" / "config.yaml").write_text("", encoding="utf-8")
    write_lock = threading.Lock()
    locked_in_handler: list[bool] = []

    def _handler() -> dict[str, object]:
        """呼ばれたときに鍵を持っているかを記録する。"""
        locked_in_handler.append(write_lock.locked())
        return {}

    # 実行
    server.call_tool(_handler, write_lock=write_lock, lock_root=tmp_path)
    # 検証
    assert locked_in_handler == [True]
    assert write_lock.locked() is False
    assert (tmp_path / ".mindstella" / ".mindstella.lock").exists()


@pytest.mark.parametrize("fails", [pytest.param(False, id="ok"), pytest.param(True, id="error")])
def test_call_tool_when_before_lock(tmp_path: Path, *, fails: bool) -> None:
    """鍵を取る前に呼び、失敗したら処理を呼ばない（正常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / ".mindstella" / "config.yaml").write_text("", encoding="utf-8")
    write_lock = threading.Lock()
    locked_before: list[bool] = []
    handled: list[str] = []

    def _before() -> None:
        """鍵が取られているかを記録し、失敗させる場合は例外を送出する。"""
        locked_before.append(write_lock.locked())
        if fails:
            msg = "ワークスペースがありません"
            raise WorkspaceNotFoundError(msg)

    def _handler() -> dict[str, object]:
        """呼ばれたことを記録する。"""
        handled.append("handler")
        return {}

    # 実行
    result = server.call_tool(_handler, write_lock=write_lock, lock_root=tmp_path, before_lock=_before)
    # 検証
    assert locked_before == [False]
    assert result.is_error is fails
    assert handled == ([] if fails else ["handler"])


def test_call_tool_when_lock_require(tmp_path: Path) -> None:
    """引き渡した確認の関数で、前のバージョンの設定ファイルだけのフォルダにも鍵を取る（正常系）。"""
    # 準備
    (tmp_path / "mindmap.yaml").write_text("", encoding="utf-8")

    def _handler() -> dict[str, object]:
        """何もせず空の辞書を返却する。"""
        return {}

    # 実行
    result = server.call_tool(
        _handler,
        write_lock=threading.Lock(),
        lock_root=tmp_path,
        lock_require=migrator.require_migratable,
    )
    # 検証
    assert result.is_error is False
    assert (tmp_path / ".mindstella.lock").exists()


def test_call_tool_when_render() -> None:
    """render を引き渡すと本文だけの結果にする（正常系）。"""
    # 実行
    result = server.call_tool(
        lambda: {"total": 1},
        write_lock=threading.Lock(),
        render=lambda payload: f"全 {payload['total']} 件",
    )
    # 検証
    assert result.is_error is False
    assert _text_of(result) == "全 1 件"
    assert cast("object", result.structured_content) is None


def test_ok_result() -> None:
    """日本語をエスケープしない本文と構造化の結果（正常系）。"""
    # 実行
    result = server.ok_result({"title": "問い"})
    # 検証
    assert cast("object", result.structured_content) == {"title": "問い"}
    assert _text_of(result) == json.dumps({"title": "問い"}, ensure_ascii=False)
    assert _text_of(result) == '{"title": "問い"}'


def test_text_result() -> None:
    """本文だけを持つ（正常系）。"""
    # 実行
    result = server.text_result("全 2 件・合計 300 文字")
    # 検証
    assert _text_of(result) == "全 2 件・合計 300 文字"
    assert cast("object", result.structured_content) is None
    assert result.is_error is False


def test_error_result() -> None:
    """合わない箇所の行を続ける（正常系）。"""
    # 準備
    error = SchemaMismatchError(lines=["decisions.yaml: items[0].status: 理由"])
    # 実行
    result = server.error_result(error)
    # 検証
    assert result.is_error is True
    lines = _text_of(result).splitlines()
    assert lines[0].startswith("エラー: ")
    assert lines[1] == "decisions.yaml: items[0].status: 理由"


def test_error_result_when_legacy_format() -> None:
    """前のバージョンの形式には開き直しを案内する（正常系）。"""
    # 準備
    error = SchemaMismatchError(lines=["docs.yaml: items[0]: done は使えません"], legacy=True)
    # 実行
    result = server.error_result(error)
    # 検証
    assert _text_of(result).splitlines()[-1] == store.LEGACY_HINT


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param("ws", "/c/ws", id="relative"),
        pytest.param("~/ws", "/h/ws", id="home"),
        pytest.param("/abs/ws", "/abs/ws", id="absolute"),
    ],
)
def test_resolve_workspace(monkeypatch: pytest.MonkeyPatch, path: str, expected: str) -> None:
    """相対パスと ~ を絶対パスにする（正常系）。"""
    # 準備
    monkeypatch.setattr(Path, "home", ignoring_args(lambda: Path("/h")))
    monkeypatch.setenv("HOME", "/h")
    monkeypatch.setenv("USERPROFILE", "/h")
    session = claude_input.Session(cwd=Path("/c"), claude_config_dir=Path("/cfg"))
    # 実行
    result = server.resolve_workspace(path, session)
    # 検証
    assert result == Path(expected)


def _resolve_or_message(path: str) -> str:
    """セッション無しで絶対パスにした結果か、送出された ArgumentError のメッセージを返却する。"""
    try:
        return str(server.resolve_workspace(path, None))
    except ArgumentError as error:
        # 相対パス: 引数の誤りのメッセージ
        return str(error)


@pytest.mark.parametrize(
    ("path", "expected_head"),
    [
        pytest.param("ws", "引数の誤り: workspace:", id="relative"),
        pytest.param("/abs/ws", "/abs/ws", id="absolute"),
    ],
)
def test_resolve_workspace_when_no_session(path: str, expected_head: str) -> None:
    """セッションが無ければ相対パスだけ誤り（異常系）。"""
    # 実行
    result = _resolve_or_message(path)
    # 検証
    assert result.startswith(expected_head)


def test_build_server_when_not_mindstella_session(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """MindStella のセッションに限るツールは、違うセッションの呼び出しをエラーにする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": "xyz"}
    # 実行
    result = _run_async(
        mcp_server.call_tool("commit", {"workspace": str(root), "summary": "a", "session": session})
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert _text_of(result) == "エラー: MindStella のセッションだけが呼べます: commit"
    assert not (root / ".mindstella" / "changes.yaml").exists()


def test_require_mindstella_session(tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """同じ claude_session_id なら通し、違えば断る（正常系）。"""
    # 準備
    root = make_workspace(name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    context = FakeContext(state_root=state_root)
    same = claude_input.parse_session({**_session_of(tmp_path), "claude_session_id": "abc"})
    other = claude_input.parse_session({**_session_of(tmp_path), "claude_session_id": "xyz"})
    # 実行
    server.require_mindstella_session(context, root, same, "commit")
    # 検証
    with pytest.raises(NotMindStellaSessionError, match="commit"):
        server.require_mindstella_session(context, root, other, "commit")


def _recording_notify(calls: list[str]) -> Callable[..., None]:
    """作業の完了の通知の代わりに、ワークスペースの ID を記録する関数を作る。"""

    def notify_work_done(workspace_id: str, _describe: Callable[[], object], **_kwargs: object) -> None:
        calls.append(workspace_id)

    return notify_work_done


@pytest.mark.parametrize(
    "committed_before",
    [
        pytest.param(False, id="with-changes"),
        pytest.param(True, id="nothing-to-commit"),
    ],
)
def test_build_server_when_hand_back(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    *,
    committed_before: bool,
) -> None:
    """hand_back が真の commit が成功したら作業の完了を通知する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    calls: list[str] = []
    monkeypatch.setattr(notify, "notify_work_done", _recording_notify(calls))
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    if committed_before:
        # まとめる書き換えを残さない
        _run_async(
            mcp_server.call_tool("commit", {"workspace": str(root), "summary": "先", "session": session})
        )
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "commit",
            {"workspace": str(root), "summary": "返す", "hand_back": True, "session": session},
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert calls == [workspace_id_of(root)]


@pytest.mark.parametrize(
    ("tool", "session_id"),
    [
        pytest.param("commit", "abc", id="commit-without-hand-back"),
        pytest.param("commit-hand-back", "xyz", id="other-session"),
        pytest.param("reply", "abc", id="reply"),
    ],
)
def test_build_server_when_not_hand_back(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    tool: str,
    session_id: str,
) -> None:
    """hand_back を引き渡さない commit と、失敗した commit と、返信は通知しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    commands.run_new_thread(root, body="質問です", summary="質問", tags=None, target=None)
    calls: list[str] = []
    monkeypatch.setattr(notify, "notify_work_done", _recording_notify(calls))
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": session_id}
    cases: dict[str, dict[str, object]] = {
        "commit": {"workspace": str(root), "summary": "途中"},
        "commit-hand-back": {"workspace": str(root), "summary": "返す", "hand_back": True},
        "reply": {
            "workspace": str(root),
            "items": [{"id": "TH-1", "body": "答えます", "summary": "質問"}],
        },
    }
    arguments = cases[tool]
    # 実行
    _run_async(mcp_server.call_tool(tool.removesuffix("-hand-back"), {**arguments, "session": session}))
    # 検証
    assert calls == []


def test_build_server_when_hand_back_open_tasks(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未着手・進行中のタスクが残っていれば手番を返却する commit を拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [T-1], changed: []}\n"},
        name="ws",
    )
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    calls: list[str] = []
    monkeypatch.setattr(notify, "notify_work_done", _recording_notify(calls))
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    changes = root / ".mindstella" / "changes.yaml"
    before = changes.read_text(encoding="utf-8")
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "commit",
            {"workspace": str(root), "summary": "返す", "hand_back": True, "session": session},
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    lines = _text_of(result).splitlines()
    assert lines[0].startswith("エラー: 未着手・進行中のタスクが残っています")
    assert lines[1].startswith("T-1: 未着手: ")
    assert changes.read_text(encoding="utf-8") == before
    assert calls == []


def test_build_server_when_not_hand_back_open_tasks(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """作業の途中の commit はタスクの状態を問わない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [T-1], changed: []}\n"},
        name="ws",
    )
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    calls: list[str] = []
    monkeypatch.setattr(notify, "notify_work_done", _recording_notify(calls))
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    # 実行
    result = _run_async(
        mcp_server.call_tool("commit", {"workspace": str(root), "summary": "途中", "session": session})
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert cast("object", result.structured_content) is not None
    assert as_dict(cast("object", result.structured_content))["added"] == ["T-1"]


def test_build_server_registers_external_doc(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の資料の登録で結果と記録の応答を捨てる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    previews = serve.PreviewRegistry(threading.Lock(), port=8784)
    registered: list[dict[str, object]] = []

    def _register(target: Path, **kwargs: object) -> dict[str, object]:
        """引数を記録して、登録したことにする。"""
        registered.append({"root": target, **kwargs})
        return {"id": "A-2", "registered": True, "doc_id": "D1", "committable": True, "uncommittable": None}

    monkeypatch.setattr(external_docs, "register_external_doc", _register)
    discarded_external: list[tuple[Path, object]] = []
    discarded_records: list[Path] = []
    monkeypatch.setattr(previews, "discard_external", fake_like(previews.discard_external)(lambda root, ref: discarded_external.append((root, ref))))
    monkeypatch.setattr(previews, "discard_records", discarded_records.append)
    mcp_server = _build(previews)
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "register_external_doc",
            {"workspace": str(root), "source": "ext", "ref": "develop", "path": "docs/a.md"},
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert len(registered) == 1
    assert (registered[0]["source"], registered[0]["ref"], registered[0]["path"]) == ("ext", "develop", "docs/a.md")
    assert registered[0]["port"] == PI_PORT
    assert callable(registered[0]["lock"])
    assert len(discarded_external) == 1
    assert discarded_records == [root]


def _raise_schema_mismatch(*args: object, **kwargs: object) -> object:
    """スキーマに合わないエラーを送出する commit の処理の代わり。"""
    raise SchemaMismatchError(lines=["decisions.yaml: items[0].status: 理由"])


def _keep_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    """記録を差し替えない。"""


def _patch_schema_mismatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """記録がスキーマに合わないとして断る関数に差し替える。"""
    monkeypatch.setattr(commands, "run_commit", _raise_schema_mismatch)


@pytest.mark.parametrize(
    ("patch_commit", "expected_runs"),
    [
        pytest.param(_keep_commit, 1, id="committed"),
        pytest.param(
            _patch_schema_mismatch,
            0,
            id="schema_mismatch",
        ),
    ],
)
def test_build_server_commit_runs_external_watch(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    patch_commit: Callable[[pytest.MonkeyPatch], None],
    expected_runs: int,
) -> None:
    """commit の後に外部の資料を見回る（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    runs: list[Path] = []
    # 失敗させる場合は、commit の処理をスキーマに合わないエラーにする
    patch_commit(monkeypatch)
    mcp_server = _build(
        serve.PreviewRegistry(threading.Lock(), port=8784),
        state_root=state_root,
        external_watch=_RecordingExternalWatch(runs),
    )
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    # 実行
    _run_async(mcp_server.call_tool("commit", {"workspace": str(root), "summary": "まとめる", "session": session}))
    # 検証
    assert len(runs) == expected_runs


@pytest.mark.parametrize(
    ("arguments", "force"),
    [pytest.param({}, False, id="default"), pytest.param({"force": True}, True, id="forced")],
)
def test_build_server_when_commit_force(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    arguments: dict[str, object],
    *,
    force: bool,
) -> None:
    """commit は、点検の結果と force を run_commit に指定する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    inspection = object()
    prepared: list[tuple[Path, str, object]] = []
    committed: list[dict[str, object]] = []

    def _prepare(target: Path, summary: str, *, state_root: Path) -> object:
        """引数を記録し、目印の結果を返却する。"""
        prepared.append((target, summary, state_root))
        return inspection

    def _commit(_root: Path, _summary: str, **kwargs: object) -> dict[str, object]:
        """キーワード引数を記録する。"""
        committed.append(kwargs)
        return {"id": "V-1"}

    monkeypatch.setattr(commands, "prepare_commit", _prepare)
    monkeypatch.setattr(commands, "run_commit", _commit)
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "commit", {"workspace": str(root), "summary": "まとめる", "session": session, **arguments}
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert prepared == [(root, "まとめる", state_root)]
    assert committed == [{"hand_back": False, "inspection": inspection, "force": force}]


def test_build_server_when_body_warnings(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """記載の警告で拒否した commit は通知せず、外部の資料も見回らない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="ws")
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    notified: list[str] = []
    runs: list[Path] = []

    def _commit(*_args: object, **_kwargs: object) -> dict[str, object]:
        """記載の警告で拒否する。"""
        raise errors.BodyWarningsError(["A-1: docs/A-1.mark.md:3: 誤り"])

    monkeypatch.setattr(commands, "prepare_commit", ignoring_args(object))
    monkeypatch.setattr(commands, "run_commit", _commit)
    monkeypatch.setattr(notify, "notify_work_done", _recording_notify(notified))
    mcp_server = _build(
        serve.PreviewRegistry(threading.Lock(), port=8784),
        state_root=state_root,
        external_watch=_RecordingExternalWatch(runs),
    )
    session = {**_session_of(tmp_path), "claude_session_id": "abc"}
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "commit", {"workspace": str(root), "summary": "返す", "hand_back": True, "session": session}
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    text = "\n".join(content.text for content in result.content if isinstance(content, TextContent))
    assert "エラー: 本文に記載の警告があります" in text
    assert "force" in text
    assert "A-1: docs/A-1.mark.md:3: 誤り" in text
    assert (notified, runs) == ([], [])


def test_main_when_parent_pid_invalid(caplog: pytest.LogCaptureFixture, free_port: int) -> None:
    """隔てた起動の起動元のプロセスの ID が誤りなら待ち受けずに止まる（異常系）。"""
    # 準備
    spy = _MainSpy(_FakeHttpServer())
    caplog.set_level(logging.ERROR)
    environ = {
        "MINDSTELLA_PORT": str(free_port),
        "MINDSTELLA_ISOLATED": "1",
        "MINDSTELLA_PARENT_PID": "abc",
    }
    # 実行
    result = server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    assert result == 1
    assert "mindstella.startup.parent_pid_invalid" in caplog.text
    assert "abc" in caplog.text
    assert spy.build_calls == 0
    assert spy.make_server_calls == 0
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", free_port))


def test_main_when_isolated(monkeypatch: pytest.MonkeyPatch, free_port: int) -> None:
    """隔てた起動ではフックを呼ばない設定で台帳を作り、起動元の監視を始める（正常系）。"""
    # 準備
    _spy_stop_all(monkeypatch)
    monkeypatch.setattr(server, "PreviewRegistry", _RecordingRegistry)
    watched: list[tuple[startup.ParentTarget, Callable[[], None]]] = []

    def fake_start_parent_watch(
        target: startup.ParentTarget,
        stop: threading.Event,
        on_exit: Callable[[], None],
        *,
        is_alive: Callable[[startup.ParentTarget], bool] = startup.is_parent_alive,
    ) -> threading.Thread:
        """監視の対象と止める関数を記録し、起動しないスレッドを返却する。"""
        watched.append((target, on_exit))
        return threading.Thread()

    monkeypatch.setattr(startup, "start_parent_watch", fake_start_parent_watch)
    spy = _MainSpy(_FakeHttpServer())
    environ = {
        "MINDSTELLA_PORT": str(free_port),
        "MINDSTELLA_ISOLATED": "1",
        "MINDSTELLA_PARENT_PID": str(os.getpid()),
        "MINDSTELLA_PREVIEW_STOP_HOOK": "hook",
    }
    # 実行
    result = server.main(build=spy.build, make_server=spy.make_server, environ=environ)
    # 検証
    assert result == 0
    previews = spy.previews
    assert isinstance(previews, _RecordingRegistry)
    assert previews.received_external is not None
    assert previews.received_external.skip_hooks is True
    assert [target for target, _on_exit in watched] == [startup.ParentTarget(pid=os.getpid(), source="env")]
    assert spy.http_server.should_exit is False
    watched[0][1]()
    assert spy.http_server.should_exit is True


# 別のスレッドで移し替えを終えるまでの秒数
FINISH_DELAY_SEC = 0.05


def _workspace_arguments(root: Path, _workspace_id: str) -> dict[str, object]:
    """ワークスペースのフォルダを受けるツールの引数を作る。"""
    return {"workspace": str(root)}


def _workspace_id_arguments(_root: Path, workspace_id: str) -> dict[str, object]:
    """ワークスペースの ID を受けるツールの引数を作る。"""
    return {"workspace_id": workspace_id}


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        pytest.param("check", _workspace_arguments, id="workspace"),
        pytest.param("workspace", _workspace_id_arguments, id="workspace_id"),
    ],
)
def test_build_server_when_migration_pending(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    tool: str,
    arguments: Callable[[Path, str], dict[str, object]],
) -> None:
    """移し替え待ちのワークスペースを指すツールは、移し替えが終わるまで待ってから処理する（正常系）。"""
    # 準備
    root = make_workspace()
    workspace_id = workspace_id_of(root)
    status: dict[str, object] = {"id": workspace_id}
    monkeypatch.setattr(server.workspaces, "workspace_status", ignoring_args(lambda: status))
    context = _ToolContext(state_root=tmp_path / "state", pi_port=PI_PORT)
    context.migration_gate.arm([workspace_id])
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), context=context)
    finisher = threading.Timer(FINISH_DELAY_SEC, context.migration_gate.finish, args=[workspace_id])
    started = time.monotonic()
    finisher.start()
    # 実行
    result = _run_async(mcp_server.call_tool(tool, arguments(root, workspace_id)))
    elapsed = time.monotonic() - started
    finisher.join()
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert elapsed >= FINISH_DELAY_SEC


def test_build_server_when_migration_failed(
    tmp_path: Path, make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree
) -> None:
    """移し替えに失敗したワークスペースを指すツールは、処理を呼ばずにエラーを返却する（異常系）。"""
    # 準備
    root = make_workspace()
    workspace_id = workspace_id_of(root)
    context = _ToolContext(state_root=tmp_path / "state", pi_port=PI_PORT)
    context.migration_gate.arm([workspace_id])
    context.migration_gate.fail(workspace_id, "手順 9 に失敗しました")
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), context=context)
    before = snapshot_tree(root)
    # 実行
    result = _run_async(mcp_server.call_tool("check", {"workspace": str(root)}))
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is True
    assert _text_of(result) == "エラー: 記録の移し替えに失敗しています: 手順 9 に失敗しました"
    assert snapshot_tree(root) == before


def test_build_server_when_items_schema() -> None:
    """複数件を受けるツールの入力のスキーマが、件ごとのキーと説明を持つ（正常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    schemas = {tool.name: tool.input_schema for tool in _run_async(mcp_server.list_tools())}
    # 検証
    names = ("adopt", "reply", "set_thread_status", "update_thread")
    assert [("items" in schemas[name]["required"], "id" in schemas[name]["properties"]) for name in names] == [
        (True, False)
    ] * 4
    item_types = ("AdoptItem", "ReplyItem", "StatusItem", "UpdateItem")
    rows = [
        as_dict(as_dict(cast("object", schemas[name]["$defs"]))[item_type])
        for name, item_type in zip(names, item_types, strict=True)
    ]
    rows.append(as_dict(as_dict(cast("object", schemas["reply"]["$defs"]))["FeedbackItem"]))
    assert all("description" in as_dict(key) for row in rows for key in as_dict(row["properties"]).values())
    assert ["feedback" in as_dict(row["properties"]) for row in rows[:4]] == [False, True, True, True]
    assert sorted(as_dict(rows[4]["properties"])) == ["status", "tasks"]
    assert "ids" in schemas["thread"]["required"]
    assert "ai_unread" in schemas["threads"]["properties"]


def test_build_server_create_workspace_claude_md_imports_description() -> None:
    """create_workspace の claude_md_imports の説明が、ローカルルールのファイルを指す（正常系）。"""
    # 準備
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    # 実行
    schemas = {tool.name: tool.input_schema for tool in _run_async(mcp_server.list_tools())}
    # 検証
    properties = as_dict(cast("object", schemas["create_workspace"]["properties"]))
    assert "CLAUDE.local.md" in str(as_dict(properties["claude_md_imports"])["description"])


def test_build_server_when_items_partially_rejected(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """件ごとのエラーがあっても、ツールのエラーにしない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        name="ws",
        raw_files={
            "threads.yaml": (
                "items:\n"
                "  - {id: TH-1, status: open, tags: [], summary: null, events: [],\n"
                "     posts: [{id: TH-1-1, author: ai, body: 本文, created: '2026-10-12T01:00:00+00:00', read: true, seen: true}]}\n"
            )
        },
    )
    state_root = tmp_path / "state"
    _write_mindstella_session(state_root, root, "abc")
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784), state_root=state_root)
    # 実行
    result = _run_async(
        mcp_server.call_tool(
            "set_thread_status",
            {
                "workspace": str(root),
                "items": [{"id": "TH-1", "status": "closed"}, {"id": "TH-9", "status": "closed"}],
                "session": {**_session_of(tmp_path), "claude_session_id": "abc"},
            },
        )
    )
    # 検証
    assert isinstance(result, CallToolResult)
    assert result.is_error is False
    assert cast("object", result.structured_content) is not None
    first, second = as_dicts(as_dict(cast("object", result.structured_content))["items"])
    assert (first["id"], first["changed"]) == ("TH-1", True)
    assert (sorted(second), second["id"]) == (["error", "id"], "TH-9")


class _Counter:
    """終了を始める関数の代わりに、呼ばれた回数を数える。"""

    def __init__(self) -> None:
        """回数を 0 から始める。"""
        self.calls = 0

    def __call__(self) -> None:
        """回数を 1 増やす。"""
        self.calls += 1


def _post_mcp(client: TestClient, message: dict[str, object], session_id: str | None = None) -> httpx2.Response:
    """MCP の要求を 1 つ送信し、応答を返却する。"""
    headers = {"Accept": "application/json, text/event-stream"}
    if session_id is not None:
        headers["mcp-session-id"] = session_id
    response = client.post("/mcp", json={"jsonrpc": "2.0", **message}, headers=headers)
    assert response.is_success, response.text
    return response


def _event_data(response: httpx2.Response) -> dict[str, object]:
    """応答のストリームの、最後の data の行の JSON を返却する。"""
    rows = [line.removeprefix("data:") for line in response.text.splitlines() if line.startswith("data:")]
    return as_dict(cast("object", json.loads(rows[-1])))


def test_build_server_when_server_stop() -> None:
    """server_stop は、応答を返した後の停止を依頼する（正常系）。"""
    # 準備
    begin_stop = _Counter()
    mcp_server = _build(serve.PreviewRegistry(threading.Lock(), port=8784))
    app = mcp_server.streamable_http_app(streamable_http_path="/mcp", host="127.0.0.1")
    app.add_middleware(stop_after_response.StopAfterResponse, begin_stop=begin_stop)
    initialize: dict[str, object] = {
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "0"},
        },
    }
    # 実行
    with TestClient(app, base_url="http://127.0.0.1:8784") as client:
        session_id = _post_mcp(client, initialize).headers["mcp-session-id"]
        _post_mcp(client, {"method": "notifications/initialized"}, session_id)
        call: dict[str, object] = {
            "id": 2,
            "method": "tools/call",
            "params": {"name": "server_stop", "arguments": {}},
        }
        response = _post_mcp(client, call, session_id)
        calls_after_response = begin_stop.calls
    schemas = {tool.name: tool.input_schema for tool in _run_async(mcp_server.list_tools())}
    # 検証
    result = as_dict(_event_data(response)["result"])
    assert as_dict(result["structuredContent"])["stopping"] is True
    assert calls_after_response == 1
    assert "ctx" not in schemas["server_stop"]["properties"]


def test_make_http_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """処理中の応答を待つ設定で作る（正常系）。"""
    # 準備
    monkeypatch.setattr(AppStatus, "enable_automatic_graceful_drain", True)
    # 実行
    http_server = server._make_http_server(Starlette())
    # 検証
    assert AppStatus.enable_automatic_graceful_drain is False
    assert http_server.config.timeout_graceful_shutdown == server.SHUTDOWN_GRACE_SEC


def test_call_tool_when_git_locked(tmp_path: Path) -> None:
    """Git の操作の途中の合図を受けたら、鍵を取り直して初めから呼び直す（正常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / ".mindstella" / "config.yaml").write_text("", encoding="utf-8")
    write_lock = threading.Lock()
    calls: list[bool] = []

    def _handler() -> dict[str, object]:
        """1 回目のみ、待つ合図を送出する。"""
        calls.append(write_lock.locked())
        # 1 回目: Git の操作の途中とする
        if len(calls) == 1:
            msg = "/x/index.lock"
            raise errors.GitLockedError(msg)
        return {"id": "D-1"}

    # 実行
    result = server.call_tool(_handler, write_lock=write_lock, lock_root=tmp_path)
    # 検証
    assert cast("object", result.structured_content) == {"id": "D-1"}
    assert (calls, write_lock.locked()) == ([True, True], False)
