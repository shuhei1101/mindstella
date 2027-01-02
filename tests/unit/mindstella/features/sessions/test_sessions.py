"""sessions.py（MindStella のセッションの作成・一覧・停止と出来事の記録）の単体テスト。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Literal, cast, override

import pytest
import yaml

from context_fixtures import UnusedPreviews
from fakes import fake_like, ignoring_args
from json_values import as_dict, as_dicts, as_list, as_str
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.sessions import api_error_policy, resume, sessions, stop_guard
from mindstella.features.sessions.claude_input import (
    first_message_records,
    input_records,
    response_failure_records,
    response_records,
)
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.first_message_records import FirstMessageRecord
from mindstella.features.sessions.claude_input.input_records import (
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.features.sessions.claude_input.response_failure_records import ResponseFailureRecord
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    CurrentWork,
    LastEnd,
    ResponseRecord,
    SessionCron,
)
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.features.sessions.sessions import ResponseCheck
from mindstella.features.sessions.stop_guard import StopBlock
from mindstella.features.workspaces import WorkspaceLocks
from mindstella.integrations import notify
from mindstella.integrations.claude_code import claude_pane
from mindstella.integrations.claude_code.claude_screen import PaneScreen
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import ProjectIndexError
from mindstella.server import commands
from mindstella.shared import state, store, threads, wait_limits
from mindstella.shared.errors import ApiError, SchemaMismatchError, WriteFailedError
from mindstella.shared.history import read_point
from mindstella.shared.home_settings import HomeSettings
from mindstella.shared.state import LaunchOptions, SessionState
from wait_helpers import set_defaults, set_waits
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from collections.abc import Callable

    from fixture_types import MakeItem, MakePost, MakeThread, MakeWorkspace, WriteThreads
    from mindstella.features.sessions.claude_input.first_message_records import FirstMessageStatus
    from mindstella.features.sessions.claude_input.response_state import InputKind
    from mindstella.features.sessions.types import CommitRecords
    from mindstella.shared.server_context import ResidentContext

# テストのワークスペースの ID
WORKSPACE_ID = "mindstella-家計簿-3f2a9c"

# 起動の後に入力する起動メッセージ
FIRST_MESSAGE = "[mindstella] MindStella のセッションを起動しました"

# fixture ctx が差し替える前の、まとめていない変更を参照する本物の関数
REAL_PENDING_VIEW = sessions.pending_view
REAL_LOAD_CHANGES = sessions.load_changes
REAL_LOAD_WORKSPACE = sessions.load_workspace

# fixture fixed_prompt_hash の重ねたシステムプロンプトの用意の偽が返却するハッシュ
PROMPT_HASH = "h1"

# 追加の MCP の定義
MCP_CONFIG: dict[str, object] = {"mcpServers": {"aituber": {"command": "aituber-mcp"}}}

# テストの MindStella のセッションの ID
SESSION_ID = "S-0123456789ab"

# ペイン
PANE = f"{WORKSPACE_ID}:0.0"

# Claude Code のプロセスの PID と起動時刻
PID = 4242
PID_STARTED_AT = "12345"


class FakeTmux:
    """tmux の呼び出しを記録し、決めた値を返却する。"""

    def __init__(self, log: list[tuple[object, ...]]) -> None:
        """生きているペインで始める。"""
        self.log = log
        self.pane_dead = "0::"
        self.pane_alive = True
        # 同じ tmux のサーバーにほかのセッションがあると、無いペインでも終了コード 0 で空の出力を返却する
        self.pane_blank = False
        self.capture = "最後の行"
        self.fail_on_exit_paste = False
        self.exit_pasted = False
        self.session_exists = False
        # ペインの ID の問い合わせへの回答と、代わりに送出する例外
        self.pane_id: tuple[int, str] = (0, "%3")
        self.pane_id_error: Exception | None = None

    @property
    def calls(self) -> list[list[str]]:
        """記録した tmux の呼び出し。"""
        return [[str(arg) for arg in as_list(entry[1])] for entry in self.log if entry[0] == "tmux"]

    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """呼び出しを記録して回答する。"""
        del timeout
        self.log.append(("tmux", list(args), stdin))
        command = args[0]
        if command == "load-buffer" and stdin == b"/exit":
            if self.fail_on_exit_paste:
                msg = "tmux が見つかりません"
                raise OSError(msg)
            self.exit_pasted = True
        if command == "display-message":
            if "#{pane_dead}" in args[-1]:
                return 0, self.pane_dead
            if args[-1] == "#{pane_id}":
                if self.pane_id_error is not None:
                    raise self.pane_id_error
                return self.pane_id
            if self.pane_blank:
                return 0, ""
            return (0, str(PID)) if self.pane_alive else (1, "")
        if command == "capture-pane":
            return 0, self.capture
        if command == "has-session":
            return (0, "") if self.session_exists else (1, "")
        return 0, ""


# tmux の時間切れの理由に入る、上限値と設定のキー
TMUX_LIMIT = "10 秒（設定のキー: tmux.command.timeout_sec）"


# tmux を実行できない場合の例外のメッセージ
TMUX_NOT_RUNNABLE = "tmux を実行できません"


def _time_out_tmux(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, *commands: str) -> None:
    """指定した tmux のコマンドを、時間切れにする。"""
    run = ctx.tmux.run

    def _run(
        args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """対象のコマンドなら時間切れにし、ほかは元の偽で回答する。"""
        if args[0] in commands:
            raise subprocess.TimeoutExpired(cmd="tmux", timeout=10)
        return run(args, stdin, timeout=timeout)

    monkeypatch.setattr(ctx.tmux, "run", _run)


def _before_tmux(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, command: str, action: Callable[[], object]
) -> None:
    """指定した tmux のコマンドが呼ばれるたびに、回答する前に action を呼ぶ。"""
    run = ctx.tmux.run

    def _run(
        args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """対象のコマンドなら action を呼び、元の偽で回答する。"""
        if args[0] == command:
            action()
        return run(args, stdin, timeout=timeout)

    monkeypatch.setattr(ctx.tmux, "run", _run)


class FakeProc:
    """/exit が貼られるまで生きているプロセス。"""

    def __init__(self, tmux: FakeTmux) -> None:
        """tmux の偽を確認して終了を決める。"""
        self.tmux = tmux
        self.exit_on_paste = True

    def started_at(self, pid: int) -> str | None:
        """/exit が貼られた後は None を返却する。"""
        if self.exit_on_paste and self.tmux.exit_pasted:
            return None
        return PID_STARTED_AT if self.tmux.pane_alive else None


class FakePreviews(UnusedPreviews):
    """配り始めたことにする配信の台帳。URL は url の値を返却する。"""

    def __init__(self) -> None:
        """配っていない状態で始める。"""
        self.url: str | None = None

    @override
    def start(self, root: Path) -> tuple[str, bool]:
        """配り始めずに、配っている URL を返却する。"""
        return "http://127.0.0.1:9100/w/mindstella-x-1/", False

    @override
    def url_of(self, root: Path) -> str | None:
        """url の値を返却する。"""
        return self.url

    @override
    def stop_workspace(self, workspace_id: str) -> None:
        """止めない。"""


@dataclass
class SessionsContext:
    """セッションの管理のテストが引き渡す常駐サーバーの文脈。tmux・プロセス・配信は偽で、配信元の行を持つ。"""

    state_root: Path
    tmux: FakeTmux
    proc: FakeProc
    row: dict[str, object]
    port: int = 8784
    pi_port: int = 8786
    settings_file: Path = field(default_factory=lambda: Path("/nonexistent/settings.yaml"))
    locks: WorkspaceLocks = field(default_factory=WorkspaceLocks)
    previews: FakePreviews = field(default_factory=FakePreviews)
    write_lock: threading.Lock = field(default_factory=threading.Lock)
    home: HomeSettings = field(default_factory=lambda: HomeSettings(None, release_on_limit=True))
    migration_gate: MigrationGate = field(default_factory=MigrationGate)
    input_targets: InputTargets = field(default_factory=InputTargets)
    commit_records: CommitRecords = commands.commit_records

    def run_write(self, root: Path, write: Callable[[], None]) -> None:
        """書き換えの鍵を取って、書き込みの処理を 1 回呼ぶ。"""
        with store.workspace_lock(root, self.write_lock):
            write()


class FakeClock:
    """sleep で進む時計。sleep のたびに決めた関数を呼ぶ。"""

    def __init__(self, log: list[tuple[object, ...]]) -> None:
        """0 秒から始める。"""
        self.now = 0.0
        self.sleeps = 0
        self.log = log
        self.on_sleep: Callable[[int], None] = lambda _count: None

    def monotonic(self) -> float:
        """今の時刻。"""
        return self.now

    def sleep(self, seconds: float) -> None:
        """時刻を進める。"""
        self.now += seconds
        self.sleeps += 1
        self.log.append(("sleep", self.sleeps))
        self.on_sleep(self.sleeps)


def _set_pending(monkeypatch: pytest.MonkeyPatch, pending: dict[str, object]) -> None:
    """記録を参照せずに、まとめていない変更を pending にする。"""
    monkeypatch.setattr(sessions, "load_workspace", ignoring_args(lambda: None))
    monkeypatch.setattr(sessions, "load_changes", ignoring_args(lambda: None))
    monkeypatch.setattr(sessions, "pending_view", ignoring_args(lambda: pending))


def _restore_pending(monkeypatch: pytest.MonkeyPatch) -> None:
    """まとめていない変更を、本物の関数で参照させる。"""
    monkeypatch.setattr(sessions, "load_workspace", REAL_LOAD_WORKSPACE)
    monkeypatch.setattr(sessions, "load_changes", REAL_LOAD_CHANGES)
    monkeypatch.setattr(sessions, "pending_view", REAL_PENDING_VIEW)


@pytest.fixture
def log() -> list[tuple[object, ...]]:
    """tmux と sleep の呼び出しの順の記録。"""
    return []


@pytest.fixture
def tmux(log: list[tuple[object, ...]]) -> FakeTmux:
    """tmux の偽。"""
    return FakeTmux(log)


@pytest.fixture
def clock(log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """sessions の time を差し替えた時計。"""
    fake = FakeClock(log)
    monkeypatch.setattr(
        sessions, "time", SimpleNamespace(monotonic=fake.monotonic, sleep=fake.sleep)
    )
    return fake


@pytest.fixture(autouse=True)
def stopped_notices(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """停止の通知の代わりにワークスペースの ID と止まった理由を記録する。"""
    notices: list[tuple[str, str]] = []

    def _notify_stopped(workspace_id: str, reason: str, _describe: object, **_kwargs: object) -> None:
        notices.append((workspace_id, reason))

    monkeypatch.setattr(notify, "notify_stopped", _notify_stopped, raising=False)
    return notices


def _screen(first_row: str = "会話") -> PaneScreen:
    """1 行目に first_row があり、空の入力欄を持つ画面を作る。"""
    rows = (first_row, "", "─" * 40, "❯\xa0", "─" * 40)
    return PaneScreen(rows=rows, typed_rows=rows, cursor_visible=True, cursor_row=3, in_mode=False)


# 応答していない画面と、応答中の画面
IDLE_SCREEN = _screen()
RESPONDING_SCREEN = _screen("✻ Mustering… (5s)")


@pytest.fixture(autouse=True)
def screens(monkeypatch: pytest.MonkeyPatch) -> list[PaneScreen | str]:
    """ペインの画面の代わりに返却する並び（最後の画面は繰り返し返却する）。既定は応答していない画面。"""
    shown: list[PaneScreen | str] = [IDLE_SCREEN]
    monkeypatch.setattr(
        claude_pane,
        "read_screen",
        ignoring_args(lambda: shown.pop(0) if len(shown) > 1 else shown[0]),
        raising=False,
    )
    return shown


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """ワークスペースのフォルダ。"""
    path = tmp_path / "家計簿"
    (path / ".mindstella").mkdir(parents=True)
    (path / ".mindstella" / "config.yaml").write_text(
        f"id: {WORKSPACE_ID}\nflow:\n  source: aituber\n  doc: flow-1\nsummary: 家計簿\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def ctx(
    tmp_path: Path, folder: Path, tmux: FakeTmux, monkeypatch: pytest.MonkeyPatch
) -> SessionsContext:
    """ID の一覧と launch.json を持つ状態のフォルダと、起点が引き渡す値。"""
    root = tmp_path / "state"
    state.add_id(root, WORKSPACE_ID)
    state.write_launch(root, WORKSPACE_ID, LaunchOptions(mcp_config=None, plugin_dirs=[]))
    plugin_root = tmp_path / "plugin"
    plugin_root.mkdir()
    row: dict[str, object] = {
        "id": WORKSPACE_ID,
        "config": [f"{folder}/.mindstella/dev-docs.yaml"],
        "outsideRead": True,
    }
    monkeypatch.setattr(
        project_index, "get_settings", ignoring_args(lambda: {"version": "v1", "sources": [row]})
    )
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: None))
    # 作業フォルダの信頼の記録は、確認するテストだけが差し替える
    monkeypatch.setattr(sessions, "update_folder_trust", ignoring_args(lambda: None), raising=False)
    _set_pending(monkeypatch, {"added": [], "changed": [], "removed": []})
    return SessionsContext(state_root=root, tmux=tmux, proc=FakeProc(tmux), row=row)


@pytest.fixture
def fixed_prompt_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    """重ねたシステムプロンプトの用意を、保存せずに PROMPT_HASH を返却する偽にする。"""

    def fake(root: Path, workspace_id: str, _options: LaunchOptions | None) -> tuple[Path, str]:
        return state.workspace_dir(root, workspace_id) / "system-prompt.md", PROMPT_HASH

    monkeypatch.setattr(sessions, "prepare_system_prompt", fake)


def _run_now(body: Callable[[], object]) -> None:
    """`sessions._start_thread` の代わりに、別のスレッドを立てずにその場で呼ぶ。"""
    body()


def _write_session(ctx: SessionsContext, **changes: object) -> None:
    """生きている MindStella のセッションの状態を書き込む。"""
    session = replace(
        SessionState(
            session=SESSION_ID,
            status="running",
            claude_session_id="c1",
            pane=PANE,
            pid=PID,
            pid_started_at=PID_STARTED_AT,
            started_at="2026-11-15T00:00:00+00:00",
        ),
        **changes,
    )
    state.update_session(ctx.state_root, WORKSPACE_ID, lambda _current: session)
    # 指定したアカウントは account.json にも書き込む（再起動が account.json から session.json へコピーするため）
    if session.specified_account:
        state.set_specified_account(ctx.state_root, WORKSPACE_ID, session.specified_account)


# 待っている作業
TASK = BackgroundTask(id="t1", name="調査", started_at="2026-12-29T11:14:00+00:00")
CRON = SessionCron(
    id="k1", prompt="確認する", schedule="45 11 * * *", recurring=False, next_at="2026-12-29T11:45:00+00:00"
)


def _write_response(
    ctx: SessionsContext,
    *,
    session: str = SESSION_ID,
    tasks: tuple[BackgroundTask, ...] = (),
    crons: tuple[SessionCron, ...] = (),
) -> None:
    """応答が終わった後の、待っている作業を決めた応答の記録を書き込む。"""
    response_records.write_response_record(
        ctx.state_root,
        WORKSPACE_ID,
        ResponseRecord(
            session=session,
            last_end=LastEnd(type="stop", error=None),
            background_tasks=tasks,
            session_crons=crons,
        ),
    )


def _session(ctx: SessionsContext) -> SessionState:
    """今の状態を読み込む。"""
    current = state.read_session(ctx.state_root, WORKSPACE_ID)
    assert current is not None
    return current


def _register_on_sleep(ctx: SessionsContext, clock: FakeClock) -> None:
    """1 回目の sleep で SessionStart のフックが登録したことにする。"""

    def register(count: int) -> None:
        """claude_session_id・PID・claude_config_dir を入れる。"""
        if count == 1:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: (
                    None
                    if current is None
                    else current.replace(
                        claude_session_id="c1",
                        pid=PID,
                        pid_started_at=PID_STARTED_AT,
                        claude_config_dir="/c",
                    )
                ),
            )

    clock.on_sleep = register


def test_new_session_id() -> None:
    """S- に続く 12 桁の 16 進で、重ならない。"""
    ids = [sessions.new_session_id() for _ in range(1000)]
    assert all(re.fullmatch(r"S-[0-9a-f]{12}", value) for value in ids)
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize(
    ("options", "mcp_file", "balancer", "config_dir", "expected"),
    [
        pytest.param(
            LaunchOptions(mcp_config={"mcpServers": {}}, plugin_dirs=["p"]),
            Path("f"),
            "/usr/bin/claude-balancer",
            None,
            [
                "/usr/bin/claude-balancer",
                "exec",
                "--client",
                "mindstella",
                "--",
                "claude",
                "--mcp-config",
                "f",
                "--plugin-dir",
                "p",
                "--append-system-prompt-file",
                "/s.md",
            ],
            id="balancer",
        ),
        pytest.param(
            LaunchOptions(mcp_config=None, plugin_dirs=[]),
            None,
            None,
            None,
            ["claude", "--append-system-prompt-file", "/s.md"],
            id="no-balancer",
        ),
        pytest.param(
            None,
            None,
            None,
            None,
            ["claude", "--append-system-prompt-file", "/s.md"],
            id="no-record",
        ),
        pytest.param(
            None,
            None,
            "/usr/bin/claude-balancer",
            "/c",
            [
                "/usr/bin/claude-balancer",
                "exec",
                "--client",
                "mindstella",
                "--account",
                "/c",
                "--",
                "claude",
                "--append-system-prompt-file",
                "/s.md",
            ],
            id="balancer-account",
        ),
        pytest.param(
            None,
            None,
            None,
            "/c",
            ["claude", "--append-system-prompt-file", "/s.md"],
            id="no-balancer-account",
        ),
    ],
)
def test_build_command(
    options: LaunchOptions | None,
    mcp_file: Path | None,
    balancer: str | None,
    config_dir: str | None,
    expected: list[str],
) -> None:
    """claude-balancer の有無と指定で並びが変わる（正常系）。"""
    # 実行
    command = sessions.build_command(
        options, mcp_file, balancer, config_dir, system_prompt_file=Path("/s.md")
    )
    # 検証
    assert command == expected


@pytest.mark.parametrize(
    ("flow", "has_balancer", "present", "absent"),
    [
        pytest.param(
            {"source": "src", "doc": "doc"},
            True,
            {"MINDSTELLA_FLOW": "src#doc"},
            "CLAUDE_CONFIG_DIR",
            id="balancer",
        ),
        pytest.param(None, False, {"CLAUDE_CONFIG_DIR": "/c"}, "MINDSTELLA_FLOW", id="no-balancer"),
    ],
)
def test_build_env(
    flow: dict[str, str] | None, *, has_balancer: bool, present: dict[str, str], absent: str
) -> None:
    """進め方の文書と CLAUDE_CONFIG_DIR の入り方。"""
    env = sessions.build_env(SESSION_ID, WORKSPACE_ID, 8784, flow, "/c", has_balancer=has_balancer)
    assert env["MINDSTELLA_SESSION"] == SESSION_ID
    assert env["MINDSTELLA_WORKSPACE"] == WORKSPACE_ID
    assert env["MINDSTELLA_PORT"] == "8784"
    assert present.items() <= env.items()
    assert absent not in env


@pytest.mark.parametrize(
    ("status", "pane_alive", "started_at", "expected", "final_status", "pane_blank", "pid"),
    [
        pytest.param("running", True, PID_STARTED_AT, True, "running", False, PID, id="alive"),
        pytest.param("running", False, PID_STARTED_AT, False, "crashed", False, PID, id="no-pane"),
        pytest.param("running", True, "999", False, "crashed", False, PID, id="other-process"),
        pytest.param("stopped", True, PID_STARTED_AT, False, "stopped", False, PID, id="stopped"),
        pytest.param("running", True, PID_STARTED_AT, False, "crashed", True, None, id="blank-output"),
    ],
)
def test_is_alive(
    status: str,
    *,
    pane_alive: bool,
    started_at: str,
    expected: bool,
    final_status: str,
    pane_blank: bool,
    pid: int | None,
    ctx: SessionsContext,
) -> None:
    """ペインとプロセスで判定し、落ちていれば crashed にする。"""
    _write_session(ctx, status=status, pid_started_at=started_at, pid=pid)
    ctx.tmux.pane_alive = pane_alive
    ctx.tmux.pane_blank = pane_blank
    assert sessions.is_alive(ctx.state_root, WORKSPACE_ID, ctx.tmux, ctx.proc) is expected
    assert _session(ctx).status == final_status


def test_validate_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """構造が合えば LaunchOptions を返却する（正常系）。"""
    # 準備
    plugin = tmp_path / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "aituber"}', encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    (home / "p.md").write_text("追加の指示", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    # 実行
    options = sessions.validate_options(MCP_CONFIG, [str(plugin)], ["~/p.md"])
    # 検証
    assert options == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[str(plugin)], system_prompt_files=[f"{home}/p.md"]
    )


@pytest.mark.parametrize(
    ("mcp_config", "plugin_json", "prompt", "stage", "detail"),
    [
        pytest.param(
            {"mcpServers": {"mindstella": {"command": "x"}}},
            '{"name": "p"}',
            "指示".encode(),
            "mcp_config",
            "mindstella",
            id="reserved",
        ),
        pytest.param(
            {"servers": {}}, '{"name": "p"}', "指示".encode(), "mcp_config", "mcpServers", id="no-mcp-servers"
        ),
        pytest.param(None, None, "指示".encode(), "plugin_dirs", "plugin.json", id="no-plugin-json"),
        pytest.param(None, "{broken", "指示".encode(), "plugin_dirs", "plugin.json", id="broken-plugin-json"),
        pytest.param(None, '{"name": "p"}', None, "system_prompt_files", "p.md", id="no-system-prompt-file"),
        pytest.param(
            None, '{"name": "p"}', b"\xff\xfe", "system_prompt_files", "p.md", id="system-prompt-not-utf8"
        ),
    ],
)
def test_validate_options_error(
    mcp_config: dict[str, object] | None,
    plugin_json: str | None,
    prompt: bytes | None,
    stage: str,
    detail: str,
    tmp_path: Path,
) -> None:
    """読み込めない指定は ApiError 422（異常系）。"""
    # 準備
    plugin = tmp_path / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    if plugin_json is not None:
        (plugin / ".claude-plugin" / "plugin.json").write_text(plugin_json, encoding="utf-8")
    if prompt is not None:
        (tmp_path / "p.md").write_bytes(prompt)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.validate_options(mcp_config, [str(plugin)], [str(tmp_path / "p.md")])
    assert caught.value.status == 422
    assert caught.value.stage == stage
    assert detail in caught.value.detail


def test_create_session(ctx: SessionsContext, clock: FakeClock) -> None:
    """登録が入れば 201 を返却し、最初の入力を貼る。"""
    _register_on_sleep(ctx, clock)
    status, body = sessions.create_session(WORKSPACE_ID, None, ctx)
    assert status == 201
    assert re.fullmatch(r"S-[0-9a-f]{12}", as_str(body["session"]))
    assert body["pane"] == PANE
    assert body["url"] == "http://127.0.0.1:9100/w/mindstella-x-1/"
    assert body["account"] == "/c"
    names = [call[0] for call in ctx.tmux.calls if call[0] != "display-message"]
    assert names == [
        "has-session",
        "new-session",
        "set-option",
        "respawn-pane",
        "set-option",
        "copy-mode",
        "load-buffer",
        "paste-buffer",
        "send-keys",
    ]
    set_options = [call for call in ctx.tmux.calls if call[0] == "set-option"]
    assert [call[-2:] for call in set_options] == [
        ["remain-on-exit", "on"],
        ["remain-on-exit", "off"],
    ]
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert "-k" in respawn
    assert f"MINDSTELLA_SESSION={body['session']}" in respawn
    assert "MINDSTELLA_FLOW=aituber#flow-1" in respawn
    first_input = next(
        entry[2] for entry in ctx.tmux.log if entry[0] == "tmux" and as_list(entry[1])[0] == "load-buffer"
    )
    assert first_input == FIRST_MESSAGE.encode("utf-8")
    current = _session(ctx)
    assert (current.session, current.status, current.close_pending) == (
        body["session"],
        "running",
        False,
    )


def test_create_session_when_wait_limits(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """フックの待ちの上限を環境変数で引き渡す（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"session.exit": 60.0})
    _register_on_sleep(ctx, clock)
    # 実行
    sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert "MINDSTELLA_HOOK_POST_TIMEOUT=10" in respawn
    assert "CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS=40000" in respawn


# 原本の、mindstella のリポジトリの作業ツリーからのパス
RULE_SOURCE = "plugins/mindstella/content/workspace-rules.md"


def _record_rule_link(ctx: SessionsContext, folder: Path, monkeypatch: pytest.MonkeyPatch) -> list[str | None]:
    """`new-session` を受けた時点の、直下の CLAUDE.md のリンクの向き先を記録する。"""
    seen: list[str | None] = []
    original = ctx.tmux.run

    def run(
        args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """向き先を記録してから、元の偽へ指定する。"""
        if args[0] == "new-session":
            link = folder / "CLAUDE.md"
            seen.append(str(link.readlink()) if link.is_symlink() else None)
        return original(args, stdin, timeout=timeout)

    monkeypatch.setattr(ctx.tmux, "run", run)
    return seen


def _rule_original(base: Path) -> Path:
    """原本を持つリポジトリのフォルダを作り、原本のパスを返却する。"""
    path = base / "ms" / RULE_SOURCE
    path.parent.mkdir(parents=True)
    path.write_text("原本\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("repository", "linked"), [pytest.param("ms", True, id="original"), pytest.param("none", False, id="missing")]
)
def test_create_session_when_rule_source_configured(
    ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    repository: str,
    *,
    linked: bool,
) -> None:
    """ペインを作る前に、CLAUDE.md を原本へのリンクにする（正常系）。"""
    # 準備
    original = _rule_original(tmp_path)
    ctx.home = HomeSettings(None, release_on_limit=True, repository_path=str(tmp_path / repository))
    seen = _record_rule_link(ctx, folder, monkeypatch)
    _register_on_sleep(ctx, clock)
    # 実行
    status, body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert (status, body["warnings"]) == (201, [])
    assert seen == [str(original) if linked else None]


@pytest.mark.parametrize(
    "status", [pytest.param("stopped", id="stopped"), pytest.param("crashed", id="crashed")]
)
def test_create_session_stale(status: str, ctx: SessionsContext, clock: FakeClock) -> None:
    """止まった・落ちた後に同じ名前の tmux のセッションが残っていれば、閉じてから作る。"""
    _write_session(ctx, status=status)
    ctx.tmux.session_exists = True
    _register_on_sleep(ctx, clock)
    status_code, _body = sessions.create_session(WORKSPACE_ID, None, ctx)
    assert status_code == 201
    names = [call[0] for call in ctx.tmux.calls if call[0] != "display-message"]
    assert names[:3] == ["has-session", "kill-session", "new-session"]


def test_create_session_exists(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """生きている MindStella のセッションがあれば 409 で、tmux を呼ばない。"""
    _write_session(ctx)
    monkeypatch.setattr(sessions, "is_alive", ignoring_args(lambda: True))
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (409, "exists")
    assert caught.value.extra == {"session": SESSION_ID, "pane": PANE}
    assert ctx.tmux.calls == []


@pytest.mark.parametrize("status", ["stopping", "restarting"])
def test_create_session_when_in_progress(status: str, ctx: SessionsContext, clock: FakeClock) -> None:
    """停止・再起動の途中は、ペインが無くても 409 で何も変えない（異常系）。"""
    # 準備
    _write_session(ctx, status=status, specified_account="/a")
    ctx.tmux.pane_alive = False
    before = _session(ctx)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, "/b", ctx)
    assert (caught.value.status, caught.value.stage) == (409, status)
    assert caught.value.extra == {"session": SESSION_ID, "pane": PANE}
    assert ctx.tmux.calls == []
    assert _session(ctx) == before
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == "/a"


def test_create_session_closed(ctx: SessionsContext) -> None:
    """クローズ済みなら 409。"""
    ctx.row["outsideRead"] = False
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (409, "closed")
    assert ctx.tmux.calls == []


def test_create_session_no_account(ctx: SessionsContext, clock: FakeClock) -> None:
    """claude-balancer が 125 で終われば 503 で、ペインを閉じて状態を削除する。"""
    ctx.tmux.pane_dead = "1:125:"
    ctx.tmux.capture = "claude-balancer: 借りられるアカウントがありません"
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (503, "account")
    assert "借りられるアカウントがありません" in caught.value.detail
    assert any(call[0] == "kill-session" for call in ctx.tmux.calls)
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


def test_create_session_launch_exit(ctx: SessionsContext, clock: FakeClock) -> None:
    """125 以外で終われば 502。"""
    ctx.tmux.pane_dead = "1:1:"
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


def test_create_session_launch_status_late(ctx: SessionsContext, clock: FakeClock) -> None:
    """終わった直後に終了コードもシグナルも空なら、入るまで待ってから終了コードで分ける。"""
    ctx.tmux.pane_dead = "1::"

    def fill(_count: int) -> None:
        ctx.tmux.pane_dead = "1:1:"

    clock.on_sleep = fill
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert "終了コード 1" in caught.value.detail


def test_create_session_launch_signal(ctx: SessionsContext, clock: FakeClock) -> None:
    """シグナルで終われば、終了コードを待たずに 502 で、本文にシグナルの番号を入れる。"""
    ctx.tmux.pane_dead = "1::9"
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert "シグナル 9" in caught.value.detail
    assert clock.now == 0


@pytest.mark.parametrize(
    ("code", "status", "stage", "detail"),
    [
        pytest.param("125", 503, "account", None, id="no_account"),
        pytest.param("1", 502, "launch", "終了コード 1", id="exit"),
        pytest.param("137", 502, "launch", "シグナル 9", id="signal"),
    ],
)
def test_create_session_launch_exit_recorded(
    ctx: SessionsContext, clock: FakeClock, code: str, status: int, stage: str, detail: str | None
) -> None:
    """tmux の終了コードが空のままでも、書き出した終了コードで分ける（異常系）。"""
    # 準備（tmux は終わったペインの終了コードを空のまま返却し、ペインのシェルが終了コードを書き出す）
    exit_file = state.workspace_dir(ctx.state_root, WORKSPACE_ID) / state.PANE_EXIT_FILE
    exit_file.parent.mkdir(parents=True, exist_ok=True)
    exit_file.write_text("0\n", encoding="utf-8")
    ctx.tmux.pane_dead = "1::"
    respawned: list[tuple[list[str], bool]] = []
    run = ctx.tmux.run

    def run_and_record(
        args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """respawn-pane の時点で前回のファイルが残っていないかを記録し、ペインのシェルの代わりに終了コードを書き出す。"""
        if args[0] == "respawn-pane":
            respawned.append(([str(arg) for arg in args], exit_file.exists()))
            exit_file.write_text(f"{code}\n", encoding="utf-8")
        return run(args, stdin, timeout=timeout)

    ctx.tmux.run = run_and_record
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (status, stage)
    if detail is not None:
        assert detail in caught.value.detail
    assert clock.now == 0
    assert len(respawned) == 1
    args, existed = respawned[0]
    assert existed is False
    at = args.index("sh")
    assert args[at + 1] == "-c"


def test_create_session_not_ready(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """上限までに登録が入らなければ 504 で、ペインを閉じる。"""
    set_waits(monkeypatch, {"session.ready": 1.0})
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (504, "ready")
    assert any(call[0] == "kill-session" for call in ctx.tmux.calls)
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("has-session", id="has_session"),
        pytest.param("new-session", id="new_session"),
        pytest.param("respawn-pane", id="respawn_pane"),
        pytest.param("display-message", id="display_message"),
    ],
)
def test_create_session_when_tmux_timeout(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    """tmux の時間切れは、上限値と設定のキーを示す 502 にし、起動の前の状態に戻す（異常系）。"""
    # 準備（後始末の kill-session も時間切れにする）
    _time_out_tmux(ctx, monkeypatch, command, "kill-session")
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert TMUX_LIMIT in caught.value.detail
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


def _fail_no_account(ctx: SessionsContext, _clock: FakeClock, _monkeypatch: pytest.MonkeyPatch) -> None:
    """ペインのコマンドを、アカウントを借りられない終了コードで終わらせる。"""
    ctx.tmux.pane_dead = "1:125:"


def _fail_not_ready(_ctx: SessionsContext, _clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """上限までに登録が入らないようにする。"""
    set_waits(monkeypatch, {"session.ready": 1.0})


def _fail_first_input(ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """登録の後の最初の入力を失敗させる。"""
    _register_on_sleep(ctx, clock)
    monkeypatch.setattr(sessions, "_paste", _observing_paste(ctx, [], [ApiError(502, "launch", "tmux の失敗")]))


def _fail_new_session(ctx: SessionsContext, _clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> None:
    """tmux の new-session を、予期しない例外で失敗させる。"""
    run = ctx.tmux.run

    def _run(args: list[str], stdin: bytes | None = None, *, timeout: float = 0) -> tuple[int, str]:
        """new-session なら例外を送出し、ほかは元の偽で回答する。"""
        if args[0] == "new-session":
            raise OSError(TMUX_NOT_RUNNABLE)
        return run(args, stdin, timeout=timeout)

    monkeypatch.setattr(ctx.tmux, "run", _run)


@pytest.mark.parametrize(
    ("status", "pane_alive", "restored_status"),
    [
        pytest.param("stopped", True, "stopped", id="stopped"),
        pytest.param("crashed", True, "crashed", id="crashed"),
        pytest.param("running", False, "crashed", id="running-without-pane"),
    ],
)
@pytest.mark.parametrize(
    ("fail", "error", "message"),
    [
        pytest.param(_fail_no_account, ApiError, "アカウントを貸せませんでした", id="no-account"),
        pytest.param(_fail_not_ready, ApiError, "準備ができませんでした", id="not-ready"),
        pytest.param(_fail_first_input, ApiError, "tmux の失敗", id="first-input"),
        pytest.param(_fail_new_session, OSError, TMUX_NOT_RUNNABLE, id="unexpected"),
    ],
)
def test_create_session_when_failed_restores_record(
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    *,
    status: str,
    pane_alive: bool,
    restored_status: str,
    fail: Callable[[SessionsContext, FakeClock, pytest.MonkeyPatch], None],
    error: type[Exception],
    message: str,
) -> None:
    """起動に失敗すると、書き換える直前の記録へ戻す（異常系）。"""
    # 準備
    _write_session(
        ctx, status=status, claude_session_id="c0", claude_config_dir="/a", system_prompt_hash=PROMPT_HASH
    )
    before = _session(ctx)
    ctx.tmux.pane_alive = pane_alive
    fail(ctx, clock, monkeypatch)
    # 実行
    with pytest.raises(error, match=message):
        sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert _session(ctx) == before.replace(status=restored_status)
    assert "kill-session" in [call[0] for call in ctx.tmux.calls]


def test_create_session_when_failed_keeps_specified_account(ctx: SessionsContext, clock: FakeClock) -> None:
    """起動に失敗しても、今回のアカウントの指定を残す（異常系）。"""
    # 準備
    _write_session(ctx, status="stopped", specified_account="/a")
    before = _session(ctx)
    ctx.tmux.pane_dead = "1:1:"
    # 実行
    with pytest.raises(ApiError, match="終了コード 1"):
        sessions.create_session(WORKSPACE_ID, "/b", ctx)
    # 検証
    assert _session(ctx) == before.replace(specified_account="/b")
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == "/b"


@pytest.mark.parametrize(
    "status", [pytest.param("stopped", id="stopped"), pytest.param("crashed", id="crashed")]
)
def test_create_session_when_resume_after_failure(
    ctx: SessionsContext, clock: FakeClock, tmp_path: Path, folder: Path, fixed_prompt_hash: None, status: str
) -> None:
    """失敗の後の次の作成で、前の会話を引き継ぐ（正常系）。"""
    # 準備
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c0")
    _write_session(
        ctx,
        status=status,
        claude_session_id="c0",
        claude_config_dir=str(config_dir),
        system_prompt_hash=PROMPT_HASH,
    )
    ctx.tmux.pane_dead = "1:125:"
    with pytest.raises(ApiError, match="アカウントを貸せませんでした"):
        sessions.create_session(WORKSPACE_ID, None, ctx)
    ctx.tmux.pane_dead = "0::"
    _register_on_sleep(ctx, clock)
    # 実行
    status_code, _body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert status_code == 201
    respawns = [call for call in ctx.tmux.calls if call[0] == "respawn-pane"]
    assert len(respawns) == 2
    assert respawns[1][-2:] == ["--resume", "c0"]


def test_create_session_when_unexpected_error(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """予期しない例外でも、記録が無ければ `session.json` を残さずに再送出する（異常系）。"""
    # 準備
    _fail_new_session(ctx, clock, monkeypatch)
    # 実行
    with pytest.raises(OSError, match=TMUX_NOT_RUNNABLE):
        sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None
    assert "mindstella.session.start_failed" not in caplog.messages


def test_list_sessions_when_tmux_timeout(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """tmux の時間切れは、上限値と設定のキーを示す 502 にする（異常系）。"""
    # 準備
    _write_session(ctx)
    before = _session(ctx)
    _time_out_tmux(ctx, monkeypatch, "display-message")
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.list_sessions(WORKSPACE_ID, ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert TMUX_LIMIT in caught.value.detail
    assert _session(ctx) == before


def test_list_sessions_when_never_created(
    ctx: SessionsContext, stopped_notices: list[tuple[str, str]]
) -> None:
    """一度も作っていなければ空の並びを返却し、何も書き換えない（正常系）。"""
    # 実行
    body = sessions.list_sessions(WORKSPACE_ID, ctx)
    # 検証
    assert body == {"sessions": [], "close_pending": False, "specified_account": None}
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None
    assert stopped_notices == []


@pytest.mark.parametrize(
    ("status", "pane_alive", "expected_status", "expected_pane"),
    [
        pytest.param("running", True, "running", PANE, id="running"),
        pytest.param("running", False, "crashed", None, id="crashed"),
        pytest.param("stopping", False, "stopping", PANE, id="stopping"),
    ],
)
def test_list_sessions(
    status: str,
    *,
    pane_alive: bool,
    expected_status: str,
    expected_pane: str | None,
    ctx: SessionsContext,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """落ちていれば crashed を返却して書き換えない（正常系）。"""
    # 準備
    _write_session(ctx, status=status, claude_config_dir="/c")
    ctx.tmux.pane_alive = pane_alive
    before = _session(ctx)
    # 実行
    body = sessions.list_sessions(WORKSPACE_ID, ctx)
    # 検証
    assert as_dicts(body["sessions"])[0]["account"] == "/c"
    assert body["specified_account"] is None
    assert as_dicts(body["sessions"])[0]["id"] == SESSION_ID
    assert as_dicts(body["sessions"])[0]["status"] == expected_status
    assert as_dicts(body["sessions"])[0]["pane"] == expected_pane
    assert body["close_pending"] is False
    assert _session(ctx) == before
    assert stopped_notices == []


def _spawn(
    ctx: SessionsContext, observed: list[SessionState]
) -> Callable[[Callable[[], None]], None]:
    """止める処理を同じスレッドで走らせ、走らせる前の状態を記録する。"""

    def spawn(body: Callable[[], None]) -> None:
        """記録してから走らせる。"""
        observed.append(_session(ctx))
        body()

    return spawn


def _exit_pastes(log: list[tuple[object, ...]]) -> list[int]:
    """/exit を貼った位置。"""
    return [index for index, entry in enumerate(log) if entry[0] == "tmux" and entry[2] == b"/exit"]


def test_stop_session(ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]]) -> None:
    """すぐに 202 を返却し、/exit を貼って止める。"""
    _write_session(ctx)
    observed: list[SessionState] = []
    status, body = sessions.stop_session(
        WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, observed)
    )
    assert (status, body) == (202, {"session": SESSION_ID, "status": "stopping"})
    assert observed[0].close_pending is True
    assert observed[0].status == "stopping"
    assert _exit_pastes(log)
    assert any(call[0] == "kill-session" for call in ctx.tmux.calls)
    assert _session(ctx).status == "stopped"


def test_stop_session_waits(ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]]) -> None:
    """応答の途中なら、responding が偽になってから /exit を貼る。"""
    _write_session(ctx, responding=True)

    def finish(count: int) -> None:
        """2 回目の確認の後に応答を終える。"""
        if count == 2:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: None if current is None else current.replace(responding=False),
            )

    clock.on_sleep = finish
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    second_sleep = log.index(("sleep", 2))
    assert _exit_pastes(log)[0] > second_sleep


def test_stop_session_wait_limit(
    ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """上限を過ぎたら止めずに pending_write を真にし、running に戻す。"""
    monkeypatch.setenv("MINDSTELLA_STOP_WAIT_TIMEOUT", "2")
    _write_session(ctx, responding=True)
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    assert _exit_pastes(log) == []
    current = _session(ctx)
    assert (current.pending_write, current.status, current.close_pending) == (True, "running", True)


def _record_commits(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """まとめていない変更があることにし、commit の説明を記録する。"""
    summaries: list[str] = []
    _set_pending(monkeypatch, {"added": [{"id": "Q-1", "title": "t"}], "changed": [], "removed": []})

    def _commit(_root: Path, summary: str, **_kwargs: object) -> dict[str, object]:
        """説明を記録する。"""
        summaries.append(summary)
        return {}

    monkeypatch.setattr(commands, "run_commit", _commit)
    return summaries


def test_stop_session_crashed(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """落ちていれば 200 で停止済みにし、落ちていた旨を添えて commit する。"""
    summaries = _record_commits(monkeypatch)
    _write_session(ctx)
    ctx.tmux.pane_alive = False
    status, body = sessions.stop_session(
        WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, [])
    )
    assert (status, body) == (200, {"session": SESSION_ID, "status": "stopped"})
    assert len(summaries) == 1
    assert "落ち" in summaries[0]
    assert _session(ctx).status == "stopped"


def test_stop_session_forced(
    ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """強制なら応答の終了を待たずに SIGTERM と kill-session で止め、強制の旨を添えて commit する。"""
    summaries = _record_commits(monkeypatch)
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(sessions.os, "kill", fake_like(sessions.os.kill)(lambda pid, sig: killed.append((pid, sig))))
    _write_session(ctx, responding=True)
    status, _body = sessions.stop_session(
        WORKSPACE_ID, SESSION_ID, ctx, force=True, spawn=_spawn(ctx, [])
    )
    assert status == 202
    assert _exit_pastes(log) == []
    assert killed == [(PID, signal.SIGTERM)]
    assert any(call[0] == "kill-session" for call in ctx.tmux.calls)
    assert len(summaries) == 1
    assert "強制" in summaries[0]


def test_stop_session_thread_error(
    ctx: SessionsContext, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """止める間の例外は記録し、running に戻して last_error に段階を入れる。"""
    _write_session(ctx)
    ctx.tmux.fail_on_exit_paste = True
    with caplog.at_level(logging.ERROR):
        sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    records = [
        record
        for record in caplog.records
        if record.getMessage() == "mindstella.session.stop_failed"
    ]
    assert len(records) == 1
    assert getattr(records[0], "workspace_id", None) == WORKSPACE_ID
    assert getattr(records[0], "stage", None) == "exit"
    current = _session(ctx)
    assert current.status == "running"
    assert current.last_error is not None
    assert "exit" in current.last_error
    assert current.close_pending is True


@pytest.mark.parametrize(
    ("before", "event", "check"),
    [
        pytest.param(
            {"claude_session_id": None, "pid": None, "pid_started_at": None},
            {
                "event": "session_start",
                "claude_session_id": "c1",
                "source": "startup",
                "pane": "%3",
                "pid": 7,
                "pid_started_at": "9",
                "claude_config_dir": "/c",
            },
            {"claude_session_id": "c1", "pid": 7, "pid_started_at": "9", "claude_config_dir": "/c"},
            id="start",
        ),
        pytest.param(
            {"claude_config_dir": "/c"},
            {
                "event": "session_start",
                "claude_session_id": "c2",
                "source": "clear",
                "claude_config_dir": "/d",
            },
            {"claude_session_id": "c2", "claude_config_dir": "/d"},
            id="start-clear",
        ),
        pytest.param(
            {},
            {"event": "session_start", "claude_session_id": "c3", "source": "fork"},
            {"claude_session_id": "c3"},
            id="start-fork",
        ),
        pytest.param(
            {},
            {"event": "session_end", "claude_session_id": "c1", "reason": "clear"},
            {"status": "running"},
            id="end-clear",
        ),
        pytest.param(
            {"responding": True},
            {"event": "session_end", "claude_session_id": "c1", "reason": "logout"},
            {"status": "stopped", "responding": False},
            id="end-logout",
        ),
        pytest.param(
            {},
            {"event": "prompt_submit", "claude_session_id": "c1"},
            {"responding": True},
            id="prompt",
        ),
        pytest.param(
            {"responding": True},
            {"event": "stop_failure", "claude_session_id": "c1"},
            {"responding": False},
            id="stop-failure",
        ),
    ],
)
def test_record_event(
    before: dict[str, object],
    event: dict[str, object],
    check: dict[str, object],
    ctx: SessionsContext,
) -> None:
    """出来事ごとに状態を書き換える。"""
    _write_session(ctx, **before)
    assert sessions.record_event(SESSION_ID, event, ctx).outcome == "recorded"
    current = _session(ctx)
    for key, value in check.items():
        assert getattr(current, key) == value


def test_record_event_unknown(ctx: SessionsContext) -> None:
    """状態に無い MindStella のセッションは記録せず unknown_session を返却する。"""
    _write_session(ctx)
    before = _session(ctx)
    assert (
        sessions.record_event(
            "S-ffffffffffff", {"event": "prompt_submit", "claude_session_id": "x"}, ctx
        ).outcome
        == "unknown_session"
    )
    assert _session(ctx) == before


def test_record_event_when_pre_compact(ctx: SessionsContext) -> None:
    """前のプラグインが送信する pre_compact は受け付けず、状態を変えない（異常系）。"""
    # 準備
    _write_session(ctx)
    before = _session(ctx)
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.record_event(SESSION_ID, {"event": "pre_compact", "claude_session_id": "c1"}, ctx)
    # 検証
    assert caught.value.status == 400
    assert _session(ctx) == before


@pytest.mark.parametrize(
    ("event", "responding"),
    [
        pytest.param({"event": "stop", "claude_session_id": "c1"}, False, id="stop"),
        pytest.param({"event": "prompt_submit", "claude_session_id": "c1"}, True, id="prompt"),
        pytest.param({"event": "stop_failure", "claude_session_id": "c1"}, False, id="stop-failure"),
    ],
)
def test_record_event_when_stop(
    event: dict[str, object],
    *,
    responding: bool,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stop では作業の完了を通知しない（正常系）。"""
    # 準備
    _write_session(ctx, responding=not responding)
    called: list[str] = []
    # 応答の終わりに呼んでいた以前の通知も、呼ばれたら記録する
    for name in ("notify_work_done", "notify_stopped", "notify_if_written"):
        monkeypatch.setattr(
            notify, name, ignoring_args(lambda _name=name: called.append(_name)), raising=False
        )
    # 実行
    recorded = sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert recorded.outcome == "recorded"
    assert _session(ctx).responding is responding
    assert called == []


@pytest.mark.parametrize(
    ("status", "changed", "final_status", "notified"),
    [
        pytest.param("running", None, "crashed", 1, id="running"),
        pytest.param("stopping", None, "stopping", 0, id="stopping"),
        pytest.param("running", "stopping", "stopping", 0, id="stopped-while-checking"),
    ],
)
def test_is_alive_when_crashed_from_running(
    status: str,
    changed: str | None,
    final_status: str,
    notified: int,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """running から落ちた場合のみ書き換えて on_crashed を呼ぶ（正常系）。"""
    # 準備
    _write_session(ctx, status=status)
    ctx.tmux.pane_alive = False
    _before_tmux(ctx, monkeypatch, "display-message", _set_status(ctx, changed))
    calls: list[bool] = []
    # 実行
    alive = sessions.is_alive(
        ctx.state_root, WORKSPACE_ID, ctx.tmux, ctx.proc, on_crashed=lambda: calls.append(True)
    )
    # 検証
    assert alive is False
    assert _session(ctx).status == final_status
    assert len(calls) == notified


def _spawn_after(
    ctx: SessionsContext, before_body: Callable[[], None]
) -> Callable[[Callable[[], None]], None]:
    """止める処理を同じスレッドで走らせ、走らせる直前に決めた処理を挟む。"""

    def spawn(body: Callable[[], None]) -> None:
        """挟んでから走らせる。"""
        before_body()
        body()

    return spawn


def _end_session(ctx: SessionsContext) -> None:
    """Claude Code が終わり、SessionEnd の出来事が届いたことにする。"""
    sessions.record_event(
        SESSION_ID, {"event": "session_end", "claude_session_id": "c1", "reason": "prompt_input_exit"}, ctx
    )


def _lose_pane(ctx: SessionsContext) -> None:
    """ペインが無くなり、別の経路が生死を判定したことにする。"""
    ctx.tmux.pane_alive = False
    sessions.is_alive(ctx.state_root, WORKSPACE_ID, ctx.tmux, ctx.proc)


def _do_nothing(_ctx: SessionsContext) -> None:
    """止める間に何も起きない。"""


def _set_status(ctx: SessionsContext, status: str | None) -> Callable[[], None]:
    """止める間に別の経路が状態を書き換えたことにする関数を作る。"""

    def apply() -> None:
        """status を書き換える（None なら何もしない）。"""
        if status is None:
            return
        state.update_session(
            ctx.state_root,
            WORKSPACE_ID,
            lambda current: None if current is None else current.replace(status=status),
        )

    return apply


@pytest.mark.parametrize(
    ("force", "happen", "reason"),
    [
        pytest.param(False, _do_nothing, "stop_requested", id="stopping"),
        pytest.param(False, _end_session, "stop_requested", id="session-end-first"),
        pytest.param(False, _lose_pane, "stop_requested", id="pane-lost-while-stopping"),
        pytest.param(True, _do_nothing, "force_stopped", id="forced"),
    ],
)
def test_stop_session_when_notifying(
    *,
    force: bool,
    happen: Callable[[SessionsContext], None],
    reason: str,
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """止め終えたときに停止の依頼か強制停止を 1 回通知する（正常系）。"""
    # 準備
    monkeypatch.setattr(sessions.os, "kill", ignoring_args(lambda: None))
    _write_session(ctx)
    observed: list[str] = []

    def before() -> None:
        """止める間の出来事を起こし、その後の状態を記録する。"""
        happen(ctx)
        observed.append(_session(ctx).status)

    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=force, spawn=_spawn_after(ctx, before))
    # 検証
    assert observed == ["stopping"]
    assert _session(ctx).status == "stopped"
    assert stopped_notices == [(WORKSPACE_ID, reason)]


@pytest.mark.parametrize(
    ("pane_alive", "final_status", "responding", "notices"),
    [
        pytest.param(False, "crashed", False, [(WORKSPACE_ID, "stop_failed")], id="crashed"),
        pytest.param(True, "running", True, [], id="alive"),
    ],
)
def test_stop_session_when_stop_failed(
    *,
    pane_alive: bool,
    final_status: str,
    responding: bool,
    notices: list[tuple[str, str]],
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """止める間の失敗で crashed に戻したときだけ停止処理の失敗を通知する（異常系）。"""
    # 準備
    _write_session(ctx)
    ctx.tmux.fail_on_exit_paste = True

    def respond_and_die() -> None:
        """/exit を貼る直前に応答が始まり、ペインの生死が決まったことにする。"""
        ctx.tmux.pane_alive = pane_alive
        state.update_session(
            ctx.state_root,
            WORKSPACE_ID,
            lambda current: None if current is None else current.replace(responding=True),
        )

    _before_tmux(ctx, monkeypatch, "load-buffer", respond_and_die)
    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    # 検証
    current = _session(ctx)
    assert (current.status, current.responding) == (final_status, responding)
    assert current.last_error is not None
    assert stopped_notices == notices


def test_stop_session_when_tmux_timeout(
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """止める間に tmux が応答しなくなっても、running に戻して元の失敗の理由を残す（異常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(sessions.os, "kill", ignoring_args(lambda: None))

    def hang() -> None:
        """止める処理の前に、セッションを閉じる処理と生死の確認を時間切れにする。"""
        _time_out_tmux(ctx, monkeypatch, "kill-session", "display-message")

    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=True, spawn=_spawn_after(ctx, hang))
    # 検証
    current = _session(ctx)
    assert (current.status, current.close_pending) == ("running", True)
    assert current.last_error is not None
    assert current.last_error.startswith("term: ")
    assert "kill-session" in current.last_error
    assert TMUX_LIMIT in current.last_error
    assert stopped_notices == []


@pytest.mark.parametrize("force", [False, True])
def test_stop_session_when_restarting(*, force: bool, ctx: SessionsContext) -> None:
    """再起動の途中は、強制でも 409 で何も変えない（異常系）。"""
    # 準備
    _write_session(ctx, status="restarting")
    before = _session(ctx)
    observed: list[SessionState] = []
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=force, spawn=_spawn(ctx, observed))
    assert (caught.value.status, caught.value.stage) == (409, "restarting")
    assert observed == []
    assert ctx.tmux.calls == []
    assert _session(ctx) == before


@pytest.mark.parametrize("force", [False, True])
def test_stop_session_when_already_stopping(*, force: bool, ctx: SessionsContext) -> None:
    """停止の途中の依頼では、新規のスレッドを始めない（正常系）。"""
    # 準備
    _write_session(ctx, status="stopping")
    ctx.tmux.pane_alive = False
    before = _session(ctx)
    observed: list[SessionState] = []
    # 実行
    result = sessions.stop_session(
        WORKSPACE_ID, SESSION_ID, ctx, force=force, spawn=_spawn(ctx, observed)
    )
    # 検証
    assert result == (202, {"session": SESSION_ID, "status": "stopping"})
    assert observed == []
    assert _session(ctx) == before


@pytest.mark.parametrize(
    ("responding", "pastes", "reasons"),
    [
        pytest.param(True, 0, ["forced"], id="waiting-response"),
        pytest.param(False, 1, ["before_stop", "forced"], id="waiting-exit"),
    ],
)
def test_stop_session_when_forced_while_stopping(
    *,
    responding: bool,
    pastes: int,
    reasons: list[str],
    ctx: SessionsContext,
    clock: FakeClock,
    log: list[tuple[object, ...]],
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """停止の途中に強制で依頼すると、動作中のスレッドが強制の停止に切り替わる（正常系）。"""
    # 準備
    killed: list[tuple[int, int]] = []
    monkeypatch.setattr(sessions.os, "kill", fake_like(sessions.os.kill)(lambda pid, sig: killed.append((pid, sig))))
    committed: list[str] = []
    monkeypatch.setattr(
        sessions,
        "_commit_pending",
        fake_like(sessions._commit_pending)(
            lambda ctx, workspace_id, reason, *, complete_docs=False: committed.append(reason)
        ),
    )
    ctx.proc.exit_on_paste = False
    _write_session(ctx, responding=responding)
    responses: list[tuple[int, dict[str, object]]] = []

    def force_once(count: int) -> None:
        """1 回目の待ちの間に、強制で依頼する。"""
        if count == 1:
            responses.append(
                sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=True, spawn=_spawn(ctx, []))
            )

    clock.on_sleep = force_once
    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    # 検証
    assert responses == [(202, {"session": SESSION_ID, "status": "stopping"})]
    assert clock.sleeps == 1
    assert len(_exit_pastes(log)) == pastes
    assert killed == [(PID, signal.SIGTERM)]
    assert committed == reasons
    assert _session(ctx).status == "stopped"
    assert stopped_notices == [(WORKSPACE_ID, "force_stopped")]


@pytest.mark.parametrize("force", [False, True])
def test_stop_session_when_recording_result(
    *, force: bool, ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """停止済みの記録を、tmux・プロセス・commit への操作の後に行う（正常系）。"""
    # 準備
    _write_session(ctx)
    statuses: list[str] = []

    def observe(*_args: object, **_kwargs: object) -> None:
        """呼ばれた時点の status を記録する。"""
        statuses.append(_session(ctx).status)

    monkeypatch.setattr(sessions.os, "kill", observe)
    monkeypatch.setattr(sessions, "_commit_pending", observe)

    def watch() -> None:
        """stopping にした後の、tmux の呼び出しの時点の記録を始める。"""
        _before_tmux(ctx, monkeypatch, "kill-session", observe)
        _before_tmux(ctx, monkeypatch, "load-buffer", observe)

    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=force, spawn=_spawn_after(ctx, watch))
    # 検証
    assert len(statuses) == 3
    assert set(statuses) == {"stopping"}
    assert _session(ctx).status == "stopped"


def _replace_session(ctx: SessionsContext) -> SessionState:
    """記録を、別の MindStella のセッションのものに置き換えて返却する。"""
    other = SessionState(session="S-ffffffffffff", status="running", started_at="t", pane=PANE)
    state.update_session(ctx.state_root, WORKSPACE_ID, lambda _current: other)
    return other


@pytest.mark.parametrize("failed", [False, True])
def test_stop_session_when_session_replaced(
    *,
    failed: bool,
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """止める間に記録が別の MindStella のセッションに変わっても、その記録を変えない（正常系）。"""
    # 準備
    _write_session(ctx)
    replaced: list[SessionState] = []

    def replace_record() -> None:
        """記録を置き換え、failed なら tmux の失敗にする。"""
        replaced.append(_replace_session(ctx))
        if failed:
            raise OSError(TMUX_NOT_RUNNABLE)

    _before_tmux(ctx, monkeypatch, "kill-session", replace_record)
    # 実行
    sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    # 検証
    assert replaced == [_session(ctx)]
    assert stopped_notices == []


def test_stop_session_when_result_not_saved(
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """結果を書き込めなければ、stopping のまま例外をスレッドの外へ送出する（異常系）。"""
    # 準備
    _write_session(ctx)

    def fail(*_args: object, **_kwargs: object) -> None:
        """session.json を書き込めない。"""
        msg = "書き込めません"
        raise OSError(msg)

    _before_tmux(
        ctx, monkeypatch, "kill-session", lambda: monkeypatch.setattr(state, "update_session", fail)
    )
    # 実行・検証
    with pytest.raises(OSError, match="書き込めません"):
        sessions.stop_session(WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, []))
    assert _session(ctx).status == "stopping"
    messages = [record.getMessage() for record in caplog.records]
    assert messages.count("mindstella.session.stop_failed") == 1


def test_stop_session_when_crashed_before(
    ctx: SessionsContext, clock: FakeClock, stopped_notices: list[tuple[str, str]]
) -> None:
    """落ちていた MindStella のセッションへの停止は異常終了だけを通知する（正常系）。"""
    # 準備
    _write_session(ctx)
    ctx.tmux.pane_alive = False
    # 実行
    status, body = sessions.stop_session(
        WORKSPACE_ID, SESSION_ID, ctx, force=False, spawn=_spawn(ctx, [])
    )
    # 検証
    assert (status, body) == (200, {"session": SESSION_ID, "status": "stopped"})
    assert stopped_notices == [(WORKSPACE_ID, "crashed")]


@pytest.mark.parametrize(
    ("status", "reason", "notices"),
    [
        pytest.param(
            "running", "prompt_input_exit", [(WORKSPACE_ID, "session_ended")], id="running"
        ),
        pytest.param("stopping", "prompt_input_exit", [], id="stopping"),
        pytest.param("running", "clear", [], id="clear"),
    ],
)
def test_record_event_when_session_ended(
    status: str,
    reason: str,
    notices: list[tuple[str, str]],
    ctx: SessionsContext,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """running からの session_end だけ Claude Code の終了を通知する（正常系）。"""
    # 準備
    _write_session(ctx, status=status)
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "session_end", "claude_session_id": "c1", "reason": reason}, ctx
    )
    # 検証
    assert stopped_notices == notices


def test_notify_stopped(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """ワークスペースの名前と画面の URL を添えて通知を呼ぶ（正常系）。"""
    # 準備
    ctx.previews.url = "http://127.0.0.1:9100/w/mindstella-x-1/"
    received: list[tuple[str, str, Callable[[], object]]] = []

    def _notify_stopped(
        workspace_id: str, reason: str, describe: Callable[[], object], **_kwargs: object
    ) -> None:
        received.append((workspace_id, reason, describe))

    monkeypatch.setattr(notify, "notify_stopped", _notify_stopped, raising=False)
    # 実行
    sessions.notify_stopped(ctx, WORKSPACE_ID, "crashed")
    # 検証
    assert len(received) == 1
    workspace_id, reason, describe = received[0]
    assert (workspace_id, reason) == (WORKSPACE_ID, "crashed")
    assert describe() == ("家計簿", "http://127.0.0.1:9100/w/mindstella-x-1/")


def test_resume_status(ctx: SessionsContext, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """セッションのワークスペースの状況を返却する（正常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    called: list[tuple[Path, str]] = []
    status: dict[str, object] = {"trigger": "resume", "until_seq": 7}

    def _summarize(root: Path, source: str, **_kwargs: object) -> dict[str, object]:
        """呼ばれたフォルダと契機を記録して、決めた状況を返却する。"""
        called.append((root, source))
        return status

    monkeypatch.setattr(resume, "summarize_resume", _summarize)
    # 実行
    result = sessions.resume_status(SESSION_ID, {"source": "compact"}, ctx)
    # 検証
    assert called == [(folder, "compact")]
    assert result == status


def test_resume_status_when_unknown(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """知らないセッションは 404（異常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    called: list[str] = []
    monkeypatch.setattr(
        resume, "summarize_resume", ignoring_args(lambda: called.append("called"))
    )
    # 実行・検証
    with pytest.raises(ApiError) as raised:
        sessions.resume_status("S-999999999999", {"source": "compact"}, ctx)
    assert raised.value.status == 404
    assert called == []


def _write_changes(folder: Path, last_seq: int) -> None:
    """ワークスペースの changes.yaml を、まとまり 0 件・まだまとめていない変更なしの last_seq で書き込む。"""
    (folder / ".mindstella" / "changes.yaml").write_text(
        f"last_seq: {last_seq}\nsets: []\npending: {{added: [], changed: []}}\n", encoding="utf-8"
    )


def test_advance_read_point(
    ctx: SessionsContext, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """前回参照した時点を進める（正常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    _write_changes(folder, 5)
    read_point.save_read_seq(folder, 3, state_root=ctx.state_root)
    # 実行
    result = sessions.advance_read_point(SESSION_ID, {"until_seq": 5}, ctx)
    # 検証
    assert result == {"read_seq": 5}


@pytest.mark.parametrize(
    "until_seq",
    [
        pytest.param("5", id="not_integer"),
        pytest.param(9, id="beyond_last_seq"),
    ],
)
def test_advance_read_point_when_invalid(
    ctx: SessionsContext, folder: Path, monkeypatch: pytest.MonkeyPatch, until_seq: object
) -> None:
    """通し番号でない値・範囲の外は 400（異常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    _write_changes(folder, 5)
    read_point.save_read_seq(folder, 3, state_root=ctx.state_root)
    # 実行・検証
    with pytest.raises(ApiError) as raised:
        sessions.advance_read_point(SESSION_ID, {"until_seq": until_seq}, ctx)
    assert raised.value.status == 400
    assert read_point.load_read_seq(folder, state_root=ctx.state_root) == 3


def test_build_command_when_resume() -> None:
    """resume_id があれば --resume を付ける（正常系）。"""
    # 実行
    command = sessions.build_command(
        None, None, "balancer", None, resume_id="abc", system_prompt_file=Path("/s.md")
    )
    # 検証
    assert command == [
        "balancer",
        "exec",
        "--client",
        "mindstella",
        "--",
        "claude",
        "--append-system-prompt-file",
        "/s.md",
        "--resume",
        "abc",
    ]


def _transcript(config_dir: Path, folder: Path, claude_session_id: str) -> Path:
    """会話の記録のファイルを Claude Code と同じ名前の作り方で作る。"""
    two_units = "".join("--" if ord(char) > 0xFFFF else char for char in str(folder))
    name = re.sub(r"[^A-Za-z0-9]", "-", two_units)
    path = config_dir / "projects" / name / f"{claude_session_id}.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text("{}\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("case", "recorded_hash", "expected"),
    [
        pytest.param("recorded", "h1", "c1", id="recorded"),
        pytest.param("missing", "h1", None, id="transcript-missing"),
        pytest.param("no-id", "h1", None, id="no-claude-session-id"),
        pytest.param("no-state", "h1", None, id="no-state"),
        pytest.param("recorded", "h0", None, id="hash-changed"),
        pytest.param("recorded", None, None, id="hash-missing"),
    ],
)
def test_resume_id_for(
    case: str, recorded_hash: str | None, expected: str | None, tmp_path: Path, folder: Path
) -> None:
    """会話の記録のファイルの有無とシステムプロンプトのハッシュで決定する（正常系）。"""
    # 準備
    config_dir = tmp_path / "config"
    if case != "missing":
        _transcript(config_dir, folder, "c1")
    current: SessionState | None = SessionState(
        session=SESSION_ID,
        status="stopped",
        started_at="2026-11-15T00:00:00+00:00",
        claude_session_id=None if case == "no-id" else "c1",
        claude_config_dir=str(config_dir),
        system_prompt_hash=recorded_hash,
    )
    if case == "no-state":
        current = None
    # 実行・検証
    assert sessions.resume_id_for(current, folder, system_prompt_hash="h1") == expected


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        pytest.param("ok", None, id="readable"),
        pytest.param("plugin-missing", "plugin", id="plugin-missing"),
        pytest.param("mcp-invalid", "mcp", id="mcp-invalid"),
    ],
)
def test_check_launch_options(case: str, expected: str | None, tmp_path: Path) -> None:
    """プラグインのフォルダと MCP の定義を確認する（正常系）。"""
    # 準備
    plugin = tmp_path / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    plugin_dirs = [str(plugin)]
    mcp_config: dict[str, object] | None = {"mcpServers": {"extra": {"command": "x"}}}
    if case == "plugin-missing":
        plugin_dirs = [str(tmp_path / "gone")]
    if case == "mcp-invalid":
        mcp_config = {"servers": []}
    # 実行
    result = sessions.check_launch_options(
        LaunchOptions(mcp_config=mcp_config, plugin_dirs=plugin_dirs)
    )
    # 検証
    if expected is None:
        assert result is None
    elif expected == "plugin":
        assert result is not None
        assert str(tmp_path / "gone") in result
    else:
        assert result is not None
        assert "mcp" in result.lower()


def test_create_session_when_resume(
    ctx: SessionsContext, clock: FakeClock, tmp_path: Path, folder: Path, fixed_prompt_hash: None
) -> None:
    """停止済みの記録の会話を引き継ぐ（正常系）。"""
    # 準備
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c0")
    _write_session(
        ctx,
        status="stopped",
        claude_session_id="c0",
        claude_config_dir=str(config_dir),
        system_prompt_hash=PROMPT_HASH,
    )
    _register_on_sleep(ctx, clock)
    # 実行
    status, body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert status == 201
    assert body["session"] != SESSION_ID
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert respawn[-2:] == ["--resume", "c0"]


def test_create_session_when_launch_record_missing(ctx: SessionsContext, clock: FakeClock) -> None:
    """launch.json が無ければ指定なしで起動して警告を返却する（正常系）。"""
    # 準備
    (state.workspace_dir(ctx.state_root, WORKSPACE_ID) / "launch.json").unlink()
    _register_on_sleep(ctx, clock)
    # 実行
    status, body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert status == 201
    assert body["warnings"] == ["launch_record_missing"]
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert "--mcp-config" not in respawn
    assert "--plugin-dir" not in respawn


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        pytest.param(
            {"event": "stop_failure", "claude_session_id": "c1", "error": "rate_limit"},
            ["rate_limit"],
            id="rate-limit",
        ),
        pytest.param(
            {"event": "stop_failure", "claude_session_id": "c1", "error": "server_error"},
            [],
            id="server-error",
        ),
    ],
)
def test_record_event_when_rate_limit(
    event: dict[str, object],
    expected: list[str],
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stop_failure の rate_limit で再起動を始める（正常系）。"""
    # 準備
    _write_session(ctx)
    reasons: list[str] = []
    monkeypatch.setattr(
        sessions,
        "request_restart",
        fake_like(sessions.request_restart)(lambda workspace_id, reason, ctx: reasons.append(reason) or True),
    )
    monkeypatch.setattr(sessions, "_start_thread", _run_now)
    # 実行
    assert sessions.record_event(SESSION_ID, event, ctx).outcome == "recorded"
    # 検証
    assert reasons == expected


@pytest.mark.parametrize("status", ["stopping", "restarting"])
def test_record_event_when_restarting(
    status: str, ctx: SessionsContext, stopped_notices: list[tuple[str, str]]
) -> None:
    """停止・再起動の途中の session_end は状態を変えず通知しない（正常系）。"""
    # 準備
    _write_session(ctx, status=status, responding=True)
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "session_end", "claude_session_id": "c1", "reason": "other"}, ctx
    )
    # 検証
    current = _session(ctx)
    assert (current.status, current.responding) == (status, False)
    assert stopped_notices == []


class RestartTmux(FakeTmux):
    """/exit が貼られたら tmux のセッションを閉じる（exec が終わる）tmux の偽。"""

    def __init__(self, log: list[tuple[object, ...]]) -> None:
        """セッションがある状態で始める。"""
        super().__init__(log)
        self.session_exists = True
        self.close_on_exit = True

    @override
    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """/exit で閉じ、kill-session・new-session でセッションの有無を変える。"""
        result = super().run(args, stdin, timeout=timeout)
        if args[0] == "load-buffer" and stdin == b"/exit" and self.close_on_exit:
            self.session_exists = False
        if args[0] == "kill-session":
            self.session_exists = False
        if args[0] == "new-session":
            self.session_exists = True
        return result


@pytest.fixture
def restart_ctx(
    ctx: SessionsContext, log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> SessionsContext:
    """再起動の tmux の偽を持ち、別のスレッドを同じスレッドで走らせる ctx。"""
    ctx.tmux = RestartTmux(log)
    ctx.proc = FakeProc(ctx.tmux)
    monkeypatch.setattr(sessions, "_start_thread", _run_now)
    monkeypatch.setattr(sessions.os, "kill", ignoring_args(lambda: None))
    return ctx


def _register_new_on_sleep(ctx: SessionsContext, clock: FakeClock, claude_session_id: str) -> None:
    """/exit の後の sleep で、再起動した Claude Code の SessionStart が登録したことにする。"""

    def register(_count: int) -> None:
        """起動のコマンドを打った後だけ登録する。"""
        if not any(call[0] == "respawn-pane" for call in ctx.tmux.calls):
            return
        state.update_session(
            ctx.state_root,
            WORKSPACE_ID,
            lambda current: (
                None
                if current is None
                else current.replace(
                    claude_session_id=claude_session_id,
                    pid=PID + 1,
                    pid_started_at="67890",
                    claude_config_dir=current.claude_config_dir,
                )
            ),
        )

    clock.on_sleep = register


def test_restart_session(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    fixed_prompt_hash: None,
) -> None:
    """起動中を止めて --resume で再起動する（正常系）。"""
    # 準備
    ctx = restart_ctx
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c1")
    _write_session(ctx, claude_config_dir=str(config_dir), system_prompt_hash=PROMPT_HASH)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    status, body = sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert (status, body) == (202, {"session": SESSION_ID, "status": "restarting", "warnings": []})
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert respawn[-2:] == ["--resume", "c1"]
    current = _session(ctx)
    assert (current.status, current.session, current.restart_reason) == (
        "running",
        SESSION_ID,
        None,
    )


def test_restart_session_when_rule_source_configured(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """再起動でも、ペインを作る前に CLAUDE.md を原本へのリンクにする（正常系）。"""
    # 準備
    ctx = restart_ctx
    original = _rule_original(tmp_path)
    ctx.home = HomeSettings(None, release_on_limit=True, repository_path=str(tmp_path / "ms"))
    seen = _record_rule_link(ctx, folder, monkeypatch)
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c1")
    _write_session(ctx, claude_config_dir=str(config_dir))
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert seen == [str(original)]
    assert _session(ctx).status == "running"
    assert ctx.locks.for_workspace(WORKSPACE_ID).locked() is False


@pytest.mark.parametrize(
    ("case", "stage"),
    [
        pytest.param("closed", "closed", id="closed"),
        pytest.param("stopping", "stopping", id="stopping"),
        pytest.param("restarting", "restarting", id="restarting"),
    ],
)
def test_restart_session_when_rejected(
    case: str, stage: str, restart_ctx: SessionsContext, tmp_path: Path
) -> None:
    """クローズ済み・停止の途中・再起動の途中は、ペインが無くても 409 で何も変えない（異常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, status="running" if case == "closed" else case, specified_account="/a")
    ctx.tmux.pane_alive = case == "closed"
    if case == "closed":
        ctx.row["outsideRead"] = False
    before = _session(ctx)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.restart_session(
            WORKSPACE_ID, SESSION_ID, "api", ctx, force=False, account=str(tmp_path)
        )
    assert (caught.value.status, caught.value.stage) == (409, stage)
    assert _session(ctx) == before
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == "/a"


@pytest.mark.parametrize(
    ("reason", "case", "error_prefix", "notices"),
    [
        pytest.param("api", "no-account", "account:", [(WORKSPACE_ID, "restart_failed")], id="api"),
        pytest.param("comment", "no-account", "account:", [], id="comment"),
        pytest.param(
            "api",
            "plugin-missing",
            "launch_options:",
            [(WORKSPACE_ID, "restart_failed")],
            id="plugin-missing",
        ),
    ],
)
def test_restart_session_when_launch_failed(
    reason: str,
    case: str,
    error_prefix: str,
    notices: list[tuple[str, str]],
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """起動に失敗すると crashed と last_error、契機で通知を呼び分ける（異常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, status="crashed")
    ctx.tmux.session_exists = False
    if case == "no-account":
        ctx.tmux.pane_dead = "1:125:"
    else:
        state.write_launch(
            ctx.state_root,
            WORKSPACE_ID,
            LaunchOptions(mcp_config=None, plugin_dirs=[str(tmp_path / "gone")]),
        )
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, reason, ctx, force=False)
    # 検証
    current = _session(ctx)
    assert current.status == "crashed"
    assert current.last_error is not None
    assert current.last_error.startswith(error_prefix)
    assert stopped_notices == notices
    if case == "plugin-missing":
        assert not any(call[0] == "respawn-pane" for call in ctx.tmux.calls)


def test_restart_session_when_tmux_timeout(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """起動の途中の tmux の時間切れでも、crashed と last_error を記録し、引き継ぐ会話を残す（異常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, status="crashed")
    before = _session(ctx)
    ctx.tmux.session_exists = False
    _time_out_tmux(ctx, monkeypatch, "respawn-pane", "kill-session")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    current = _session(ctx)
    assert current.status == "crashed"
    assert current.last_error is not None
    assert current.last_error.startswith("launch:")
    assert TMUX_LIMIT in current.last_error
    assert before.claude_session_id is not None
    assert current.claude_session_id == before.claude_session_id
    assert stopped_notices == [(WORKSPACE_ID, "restart_failed")]


def test_restart_session_when_rate_limited(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """利用上限の契機では止めた後に rate_limited を通知し、report-limit を呼ばない（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, responding=True)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    commands_run: list[list[str]] = []

    def _run(args: list[str], **_kwargs: object) -> None:
        commands_run.append(list(args))

    monkeypatch.setattr(sessions.subprocess, "run", _run)
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "rate_limit", ctx, force=False)
    # 検証
    assert stopped_notices == [(WORKSPACE_ID, "rate_limited")]
    assert not any("report-limit" in args for args in commands_run)
    assert _session(ctx).status == "running"


def test_restart_session_when_exec_slow(
    restart_ctx: SessionsContext, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    """exec が上限までに終わらなければ kill-session してから起動する（正常系）。"""
    # 準備
    ctx = restart_ctx
    assert isinstance(ctx.tmux, RestartTmux)
    ctx.tmux.close_on_exit = False
    _write_session(ctx)
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    names = [call[0] for call in ctx.tmux.calls]
    kill = names.index("kill-session")
    assert kill < names.index("new-session")
    assert clock.now >= wait_limits.sec("claude_balancer.release")
    slow = [record for record in caplog.records if "exec が終わらない" in record.getMessage()]
    assert [record.levelname for record in slow] == ["WARNING"]


def test_restart_session_when_write_timeout(
    restart_ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """最後の書き込みを待つ上限を過ぎたら再起動せず running に戻す（異常系）。"""
    # 準備
    ctx = restart_ctx
    monkeypatch.setenv("MINDSTELLA_STOP_WAIT_TIMEOUT", "2")
    _write_session(ctx, responding=True)
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert _exit_pastes(log) == []
    current = _session(ctx)
    assert (current.status, current.pending_write, current.restart_reason) == (
        "running",
        True,
        None,
    )


@pytest.mark.parametrize(
    ("status", "close_pending", "reason", "expected", "calls"),
    [
        pytest.param("crashed", False, "comment", True, 1, id="crashed-comment"),
        pytest.param("restarting", False, "comment", True, 0, id="restarting-comment"),
        pytest.param("crashed", True, "comment", False, 0, id="close-pending-comment"),
        pytest.param("running", False, "rate_limit", True, 1, id="running-rate-limit"),
    ],
)
def test_request_restart(
    status: str,
    *,
    close_pending: bool,
    reason: str,
    expected: bool,
    calls: int,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """契機と状態で始めるかが決定する（正常系）。"""
    # 準備
    _write_session(ctx, status=status, close_pending=close_pending)
    called: list[tuple[str, str | None, str, bool]] = []

    def _restart(
        workspace_id: str, session_id: str | None, reason: str, _ctx: object, *, force: bool
    ) -> tuple[int, dict[str, object]]:
        """呼ばれた引数を記録する。"""
        called.append((workspace_id, session_id, reason, force))
        return 202, {"session": SESSION_ID, "status": "restarting", "warnings": []}

    monkeypatch.setattr(sessions, "restart_session", _restart)
    # 実行・検証
    assert sessions.request_restart(WORKSPACE_ID, reason, ctx) is expected
    assert len(called) == calls


@pytest.mark.parametrize(
    ("after", "expected"),
    [pytest.param("running", True, id="running"), pytest.param("crashed", False, id="crashed")],
)
def test_wait_until_running(
    after: str, *, expected: bool, ctx: SessionsContext, clock: FakeClock
) -> None:
    """restarting の後の状態で返り値が決定する（正常系）。"""
    # 準備
    _write_session(ctx, status="restarting")

    def finish(count: int) -> None:
        """2 回目の確認の前に状態を変える。"""
        if count == 1:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: None if current is None else current.replace(status=after),
            )

    clock.on_sleep = finish
    # 実行・検証
    assert sessions.wait_until_running(WORKSPACE_ID, ctx) is expected


def test_watch_crashes_once(ctx: SessionsContext, stopped_notices: list[tuple[str, str]]) -> None:
    """running で落ちているものだけ crashed にして通知する（正常系）。"""
    # 準備
    others = ["mindstella-b-000001", "mindstella-c-000002"]
    for workspace_id in others:
        state.add_id(ctx.state_root, workspace_id)
    _write_session(ctx, pane="%dead")
    state.update_session(
        ctx.state_root,
        others[0],
        lambda _current: SessionState(
            session="S-000000000001", status="restarting", started_at="t", pane="%dead"
        ),
    )
    state.update_session(
        ctx.state_root,
        others[1],
        lambda _current: SessionState(
            session="S-000000000002",
            status="running",
            started_at="t",
            pane="%alive",
            pid=PID,
            pid_started_at=PID_STARTED_AT,
        ),
    )
    original = ctx.tmux.run

    def run(
        args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """%dead のペインだけ無いことにする。"""
        if args[0] == "display-message" and "%dead" in args:
            return 1, ""
        return original(args, stdin, timeout=timeout)

    ctx.tmux.run = run
    # 実行
    count = sessions.watch_crashes_once(ctx)
    # 検証
    assert count == 1
    assert _session(ctx).status == "crashed"
    restarting = state.read_session(ctx.state_root, others[0])
    alive = state.read_session(ctx.state_root, others[1])
    assert restarting is not None
    assert alive is not None
    assert (restarting.status, alive.status) == ("restarting", "running")
    assert stopped_notices == [(WORKSPACE_ID, "crashed")]


@pytest.mark.parametrize(
    ("changes", "pane_alive", "pane_dead", "final_status", "notices", "turned_off"),
    [
        pytest.param({"status": "stopping"}, True, "0", "running", [], 1, id="stopping-alive"),
        pytest.param({"status": "stopping"}, False, "0", "crashed", ["stop_failed"], 0, id="stopping-dead"),
        pytest.param(
            {"status": "restarting", "restart_reason": "api"},
            False,
            "0",
            "crashed",
            ["restart_failed"],
            0,
            id="restarting-dead",
        ),
        pytest.param(
            {"status": "restarting", "restart_reason": "rate_limit", "pid": None, "pid_started_at": None},
            True,
            "1",
            "crashed",
            ["restart_failed"],
            0,
            id="restarting-command-ended",
        ),
    ],
)
def test_reconcile_interrupted(
    *,
    changes: dict[str, object],
    pane_alive: bool,
    pane_dead: str,
    final_status: str,
    notices: list[str],
    turned_off: int,
    ctx: SessionsContext,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """残った記録を running か crashed にして、crashed のみを通知する（正常系）。"""
    # 準備
    _write_session(ctx, **changes, close_pending=True, responding=True, specified_account="/a", last_error="e")
    ctx.tmux.pane_alive = pane_alive
    ctx.tmux.pane_dead = pane_dead
    before = _session(ctx)
    # 実行
    count = sessions.reconcile_interrupted(ctx)
    # 検証
    assert count == len(notices)
    assert _session(ctx) == replace(
        before, status=final_status, restart_reason=None, responding=final_status == "running"
    )
    assert stopped_notices == [(WORKSPACE_ID, reason) for reason in notices]
    off = [call for call in ctx.tmux.calls if call[0] == "set-option" and call[-2:] == ["remain-on-exit", "off"]]
    assert len(off) == turned_off


def test_reconcile_interrupted_when_running(
    ctx: SessionsContext, stopped_notices: list[tuple[str, str]]
) -> None:
    """途中でない記録は、落ちていても変えない（正常系）。"""
    # 準備
    _write_session(ctx)
    ctx.tmux.pane_alive = False
    before = _session(ctx)
    # 実行
    count = sessions.reconcile_interrupted(ctx)
    # 検証
    assert count == 0
    assert _session(ctx) == before
    assert stopped_notices == []


@pytest.mark.parametrize("status", ["stopping", "restarting"])
def test_reconcile_interrupted_when_tmux_timeout(
    status: str,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """tmux が応答しなければ running にする（正常系）。"""
    # 準備
    _write_session(ctx, status=status)
    _time_out_tmux(ctx, monkeypatch, "display-message", "set-option")
    # 実行
    count = sessions.reconcile_interrupted(ctx)
    # 検証
    assert count == 0
    assert _session(ctx).status == "running"
    assert stopped_notices == []


def test_reconcile_interrupted_when_one_fails(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """1 つのワークスペースの失敗で、ほかの照合を止めない（正常系）。"""
    # 準備
    other = "mindstella-b-000001"
    state.add_id(ctx.state_root, other)
    _write_session(ctx, status="stopping")
    state.update_session(
        ctx.state_root,
        other,
        lambda _current: SessionState(session="S-000000000001", status="stopping", started_at="t", pane=PANE),
    )
    ctx.tmux.pane_alive = False
    update = state.update_session

    def _update(
        root: Path, workspace_id: str, change: Callable[[SessionState | None], SessionState | None]
    ) -> SessionState | None:
        """1 つ目のワークスペースのみ書き込めない。"""
        if workspace_id == WORKSPACE_ID:
            msg = "書き込めません"
            raise OSError(msg)
        return update(root, workspace_id, change)

    monkeypatch.setattr(state, "update_session", _update)
    # 実行
    count = sessions.reconcile_interrupted(ctx)
    # 検証
    assert count == 1
    reconciled = state.read_session(ctx.state_root, other)
    assert reconciled is not None
    assert reconciled.status == "crashed"
    assert [record.levelname for record in caplog.records].count("ERROR") == 1


@pytest.mark.parametrize(
    ("value", "default"),
    [pytest.param("0.01", 3600.0, id="environ"), pytest.param("", 0.01, id="default")],
)
def test_start_crash_watch(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, value: str, default: float
) -> None:
    """間隔ごとに見回り、stop で終わる（正常系）。"""
    # 準備
    set_defaults(monkeypatch, watch_intervals={"MINDSTELLA_CRASH_WATCH_INTERVAL": default})
    monkeypatch.setenv("MINDSTELLA_CRASH_WATCH_INTERVAL", value)
    calls: list[int] = []
    twice = threading.Event()

    def _watch(_ctx: object) -> int:
        """呼ばれた回数を数える。"""
        calls.append(1)
        if len(calls) >= 2:
            twice.set()
        return 0

    monkeypatch.setattr(sessions, "watch_crashes_once", _watch)
    stop = threading.Event()
    # 実行
    thread = sessions.start_crash_watch(ctx, stop)
    assert twice.wait(10)
    stop.set()
    thread.join(10)
    # 検証
    assert len(calls) >= 2
    assert not thread.is_alive()


@pytest.mark.parametrize(
    ("balancer_url", "expected"),
    [
        pytest.param("http://127.0.0.1:8780", "http://127.0.0.1:8780", id="url"),
        pytest.param(None, None, id="none"),
    ],
)
def test_build_env_when_balancer_url(balancer_url: str | None, expected: str | None) -> None:
    """ホームの設定の待ち受け先を引き渡す（正常系）。"""
    # 実行
    env = sessions.build_env(
        SESSION_ID, WORKSPACE_ID, 8784, None, None, has_balancer=True, balancer_url=balancer_url
    )
    # 検証
    assert env.get("CLAUDE_BALANCER_URL") == expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        pytest.param({"venv_dir": "/x/venv"}, "/x/venv", id="specified"),
        pytest.param({}, sys.prefix, id="default"),
    ],
)
def test_build_env_venv(options: dict[str, str], expected: str) -> None:
    """仮想環境のフォルダを指定する（正常系）。"""
    # 実行
    env = sessions.build_env(SESSION_ID, WORKSPACE_ID, 8784, None, None, has_balancer=True, **options)
    # 検証
    assert env["MINDSTELLA_VENV"] == expected


def test_build_env_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """フックの待ちの上限と、終了を待つ上限の 3 分の 2 を引き渡す（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"hook.resume": 20.0, "session.exit": 60.0})
    # 実行
    env = sessions.build_env(SESSION_ID, WORKSPACE_ID, 8784, None, None, has_balancer=True)
    # 検証
    assert env["MINDSTELLA_HOOK_POST_TIMEOUT"] == "10"
    assert env["MINDSTELLA_HOOK_RESUME_TIMEOUT"] == "20"
    assert env["MINDSTELLA_HOOK_PROMPT_TIMEOUT"] == "10"
    assert env["CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS"] == "40000"


@pytest.mark.parametrize(
    ("config_dir", "kept", "expected"),
    [
        pytest.param("~/c", None, "{home}/c", id="specified"),
        pytest.param(None, None, None, id="none"),
        pytest.param(None, "/k", "/k", id="kept"),
    ],
)
def test_create_session_records_specified_account(
    config_dir: str | None,
    kept: str | None,
    expected: str | None,
    ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """依頼の claude_config_dir を specified_account に記録し、省くと account.json の指定を使用する（正常系）。"""
    # 準備
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    if kept:
        state.set_specified_account(ctx.state_root, WORKSPACE_ID, kept)
    _register_on_sleep(ctx, clock)
    # 実行
    sessions.create_session(WORKSPACE_ID, config_dir, ctx)
    # 検証
    resolved = expected.format(home=tmp_path) if expected else None
    assert _session(ctx).specified_account == resolved
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == resolved
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert ("--account" in respawn) is (resolved is not None)


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        pytest.param(
            {"event": "session_start", "claude_session_id": "c2", "balancer_account": "a"},
            "a",
            id="account",
        ),
        pytest.param({"event": "session_start", "claude_session_id": "c2"}, None, id="none"),
    ],
)
def test_record_event_balancer_account(
    event: dict[str, object], expected: str | None, ctx: SessionsContext
) -> None:
    """session_start の balancer_account を記録する（正常系）。"""
    # 準備
    _write_session(ctx)
    # 実行
    sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert _session(ctx).balancer_account == expected


def test_restart_session_when_usage_threshold(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    log: list[tuple[object, ...]],
    stopped_notices: list[tuple[str, str]],
) -> None:
    """しきい値の契機では応答の終了を待ち、usage_threshold を通知する（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, responding=True)
    ctx.proc.exit_on_paste = False

    def finish_then_register(count: int) -> None:
        """3 回目の sleep で応答を終え、起動のコマンドの後に登録する。"""
        if count == 3:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: None if current is None else current.replace(responding=False),
            )
        if any(call[0] == "respawn-pane" for call in ctx.tmux.calls):
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: (
                    None
                    if current is None
                    else current.replace(
                        claude_session_id="c2", pid=PID + 1, pid_started_at="67890"
                    )
                ),
            )

    clock.on_sleep = finish_then_register
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "usage_threshold", ctx, force=False)
    # 検証
    exit_at = next(
        index for index, entry in enumerate(log) if entry[0] == "tmux" and entry[2] == b"/exit"
    )
    assert ("sleep", 3) in log[:exit_at]
    assert stopped_notices == [(WORKSPACE_ID, "usage_threshold")]
    assert _session(ctx).status == "running"


@pytest.mark.parametrize(
    ("reason", "exits", "notices", "restarted"),
    [
        pytest.param("usage_threshold", 0, [], False, id="usage_threshold"),
        pytest.param("rate_limit", 1, [(WORKSPACE_ID, "rate_limited")], True, id="rate_limit"),
        pytest.param("api", 1, [], True, id="api"),
    ],
)
def test_restart_session_when_background_waiting(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    log: list[tuple[object, ...]],
    stopped_notices: list[tuple[str, str]],
    reason: str,
    exits: int,
    notices: list[tuple[str, str]],
    *,
    restarted: bool,
) -> None:
    """しきい値の契機のみ、バックグラウンド待ちで取りやめる（正常系）。"""
    # 準備（3 回目の sleep で、サブエージェントの完了を待って応答が終わる）
    ctx = restart_ctx
    _write_session(ctx, responding=True)
    ctx.proc.exit_on_paste = False

    def finish_then_register(count: int) -> None:
        """応答を終えて待ち始め、起動のコマンドの後に登録する。"""
        if count == 3:
            _write_response(ctx, tasks=(TASK,))
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: None if current is None else current.replace(responding=False),
            )
        if any(call[0] == "respawn-pane" for call in ctx.tmux.calls):
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: (
                    None
                    if current is None
                    else current.replace(claude_session_id="c2", pid=PID + 1, pid_started_at="67890")
                ),
            )

    clock.on_sleep = finish_then_register
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, reason, ctx, force=False)
    # 検証
    assert len(_exit_pastes(log)) == exits
    assert stopped_notices == notices
    current = _session(ctx)
    assert (current.status, current.restart_reason) == ("running", None)
    assert (current.claude_session_id == "c2") is restarted


@pytest.mark.parametrize(
    ("reason", "has_account", "expected_specified"),
    [
        pytest.param("api", True, "/c", id="api"),
        pytest.param("rate_limit", False, None, id="rate-limit"),
        pytest.param("usage_threshold", False, None, id="usage-threshold"),
    ],
)
def test_restart_session_with_specified_account(
    reason: str,
    *,
    has_account: bool,
    expected_specified: str | None,
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """specified_account と契機と release_on_limit で --account が決定する（正常系）。"""
    # 準備
    ctx = restart_ctx
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    _write_session(ctx, specified_account="/c")
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, reason, ctx, force=False)
    # 検証
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert ("--account" in respawn) is has_account
    assert _session(ctx).specified_account == expected_specified


def test_restart_session_when_release_off(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """release_on_limit が偽で利用上限なら再起動しない（異常系）。"""
    # 準備
    ctx = restart_ctx
    ctx.home = HomeSettings(None, release_on_limit=False)
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    _write_session(ctx, specified_account="/c")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "rate_limit", ctx, force=False)
    # 検証
    assert not any(call[0] == "respawn-pane" for call in ctx.tmux.calls)
    current = _session(ctx)
    assert current.status == "crashed"
    assert (current.last_error or "").startswith("account:")
    assert stopped_notices == [(WORKSPACE_ID, "rate_limited")]


class AccountTmux(RestartTmux):
    """--account を付けた起動は 125 で終わる tmux の偽。"""

    @override
    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """respawn-pane の引数でペインの終わり方を決める。"""
        if args[0] == "respawn-pane":
            self.pane_dead = "1:125:" if "--account" in args else "0::"
        return super().run(args, stdin, timeout=timeout)


@pytest.mark.parametrize(
    ("release_on_limit", "respawns", "last_has_account", "status", "specified"),
    [
        pytest.param(True, 2, False, "running", None, id="release-on"),
        pytest.param(False, 1, True, "crashed", "/c", id="release-off"),
    ],
)
def test_restart_session_when_specified_account_unavailable(
    *,
    release_on_limit: bool,
    respawns: int,
    last_has_account: bool,
    status: str,
    specified: str | None,
    restart_ctx: SessionsContext,
    clock: FakeClock,
    log: list[tuple[object, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """--account 付きの起動が account の段階で失敗したら、指定を解除して 1 回だけ再起動する（正常系）。"""
    # 準備
    ctx = restart_ctx
    ctx.tmux = AccountTmux(log)
    ctx.proc = FakeProc(ctx.tmux)
    ctx.home = HomeSettings(None, release_on_limit=release_on_limit)
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    _write_session(ctx, status="crashed", specified_account="/c")
    ctx.tmux.session_exists = False

    def register_without_account(_count: int) -> None:
        """--account の無い起動の後だけ登録する。"""
        respawned = [call for call in ctx.tmux.calls if call[0] == "respawn-pane"]
        if respawned and "--account" not in respawned[-1]:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: (
                    None
                    if current is None
                    else current.replace(
                        claude_session_id="c2", pid=PID + 1, pid_started_at="67890"
                    )
                ),
            )

    clock.on_sleep = register_without_account
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    respawned = [call for call in ctx.tmux.calls if call[0] == "respawn-pane"]
    assert len(respawned) == respawns
    assert ("--account" in respawned[-1]) is last_has_account
    current = _session(ctx)
    assert (current.status, current.specified_account) == (status, specified)


@pytest.mark.parametrize(
    ("resume", "has_resume"),
    [pytest.param(False, False, id="new"), pytest.param(True, True, id="resume")],
)
def test_restart_session_when_account_switched(
    *,
    resume: bool,
    has_resume: bool,
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    monkeypatch: pytest.MonkeyPatch,
    fixed_prompt_hash: None,
) -> None:
    """account と resume で --account と --resume が決定し、指定を書き換える（正常系）。"""
    # 準備
    ctx = restart_ctx
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c1")
    account_b = tmp_path / "account-b"
    account_b.mkdir()
    _write_session(ctx, claude_config_dir=str(config_dir), system_prompt_hash=PROMPT_HASH)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(
        WORKSPACE_ID, SESSION_ID, "api", ctx, force=False, account=str(account_b), resume=resume
    )
    # 検証
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert respawn[respawn.index("--account") + 1] == str(account_b)
    assert ("--resume" in respawn) is has_resume
    assert _session(ctx).specified_account == str(account_b)
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == str(account_b)


def test_restart_session_when_account_missing(restart_ctx: SessionsContext, tmp_path: Path) -> None:
    """切り替え先のフォルダが無ければ 422 で何も変えない（異常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, specified_account="/a")
    before_session = _session(ctx)
    before_account = state.read_specified_account(ctx.state_root, WORKSPACE_ID)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.restart_session(
            WORKSPACE_ID, SESSION_ID, "api", ctx, force=False, account=str(tmp_path / "missing")
        )
    assert (caught.value.status, caught.value.stage) == (422, "account")
    assert ctx.tmux.calls == []
    assert _session(ctx) == before_session
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == before_account


class SwitchTmux(RestartTmux):
    """--account に切り替え先（account-b）を付けた起動だけ 125 で終わる tmux の偽。"""

    @override
    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """respawn-pane の引数でペインの終わり方を決める。"""
        if args[0] == "respawn-pane":
            switched = any(arg.endswith("account-b") for arg in args)
            self.pane_dead = "1:125:" if switched else "0::"
        return super().run(args, stdin, timeout=timeout)


@pytest.mark.parametrize(
    "release_on_limit",
    [pytest.param(True, id="release-on"), pytest.param(False, id="release-off")],
)
def test_restart_session_when_switch_account_unavailable(
    *,
    release_on_limit: bool,
    restart_ctx: SessionsContext,
    clock: FakeClock,
    log: list[tuple[object, ...]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """切り替えたアカウントを借りられなければ前の指定で起動し直し、last_error を残す（異常系）。"""
    # 準備
    ctx = restart_ctx
    ctx.tmux = SwitchTmux(log)
    ctx.proc = FakeProc(ctx.tmux)
    ctx.home = HomeSettings(None, release_on_limit=release_on_limit)
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    account_b = tmp_path / "account-b"
    account_b.mkdir()
    _write_session(ctx, status="crashed", specified_account="/a")
    ctx.tmux.session_exists = False

    def register_with_previous(_count: int) -> None:
        """前の指定（/a）での起動の後だけ登録する。"""
        respawned = [call for call in ctx.tmux.calls if call[0] == "respawn-pane"]
        if respawned and "/a" in respawned[-1]:
            state.update_session(
                ctx.state_root,
                WORKSPACE_ID,
                lambda current: (
                    None
                    if current is None
                    else current.replace(
                        claude_session_id="c2", pid=PID + 1, pid_started_at="67890"
                    )
                ),
            )

    clock.on_sleep = register_with_previous
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False, account=str(account_b))
    # 検証
    respawned = [call for call in ctx.tmux.calls if call[0] == "respawn-pane"]
    assert len(respawned) == 2
    assert respawned[-1][respawned[-1].index("--account") + 1] == "/a"
    current = _session(ctx)
    assert (current.status, current.specified_account) == ("running", "/a")
    assert state.read_specified_account(ctx.state_root, WORKSPACE_ID) == "/a"
    assert (current.last_error or "").startswith("account_switch:")
    assert str(account_b) in (current.last_error or "")


def test_request_restart_when_usage_threshold(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """usage_threshold の契機を受け付ける（正常系）。"""
    # 準備
    _write_session(ctx)
    called: list[str] = []

    def _restart_session(
        workspace_id: str, session_id: str | None, reason: str, ctx: object, *, force: bool
    ) -> tuple[int, dict[str, object]]:
        called.append(reason)
        return 202, {}

    monkeypatch.setattr(sessions, "restart_session", _restart_session)
    # 実行
    result = sessions.request_restart(WORKSPACE_ID, "usage_threshold", ctx)
    # 検証
    assert result is True
    assert called == ["usage_threshold"]


def _no_session(ctx: SessionsContext) -> None:
    """MindStella のセッションを作らない。"""


def _unregistered_workspace(ctx: SessionsContext) -> None:
    """ワークスペースの ID を ID の一覧から削除する（配信だけを起動したワークスペース）。"""
    (ctx.state_root / state.IDS_FILE).write_text("ids: []\n", encoding="utf-8")


def _running_session(ctx: SessionsContext) -> None:
    """生きている MindStella のセッションを書き込む。"""
    _write_session(ctx)


def _crashed_session(ctx: SessionsContext) -> None:
    """再起動に失敗して落ちた MindStella のセッションを書き込む。"""
    _write_session(ctx, status="crashed", pane=None, last_error="account: 空いたアカウントがありません")


# 停止したセッションと、待機しているセッションの、画面のセッションの情報
NO_INFO: dict[str, object] = {
    "activity": "stopped",
    "balancer_account": None,
    "context": None,
    "model": None,
    "current_work": None,
    "tmux": None,
}
IDLE_INFO: dict[str, object] = {
    **NO_INFO,
    "activity": "idle",
    "tmux": {
        "session": WORKSPACE_ID,
        "attach_command": f"tmux attach-session -t '={WORKSPACE_ID}'",
    },
}


def _running_without_launch(ctx: SessionsContext) -> None:
    """生きている MindStella のセッションを書き込み、launch.json を削除する。"""
    _write_session(ctx)
    (state.workspace_dir(ctx.state_root, WORKSPACE_ID) / state.LAUNCH_FILE).unlink()


@pytest.mark.parametrize(
    ("arrange", "awaiting", "expected"),
    [
        pytest.param(
            _no_session,
            0,
            {
                "status": "none",
                "last_error": None,
                "waiting": 0,
                "warnings": [],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                **NO_INFO,
            },
            id="never_created",
        ),
        pytest.param(
            _unregistered_workspace,
            0,
            {
                "status": "none",
                "last_error": None,
                "waiting": 0,
                "warnings": [],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                **NO_INFO,
            },
            id="unregistered",
        ),
        pytest.param(
            _running_session,
            0,
            {
                "status": "running",
                "last_error": None,
                "waiting": 0,
                "warnings": [],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                **IDLE_INFO,
            },
            id="running",
        ),
        pytest.param(
            _crashed_session,
            2,
            {
                "status": "crashed",
                "last_error": "account: 空いたアカウントがありません",
                "waiting": 2,
                "warnings": [],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                **NO_INFO,
            },
            id="crashed",
        ),
        pytest.param(
            _running_without_launch,
            0,
            {
                "status": "running",
                "last_error": None,
                "waiting": 0,
                "warnings": ["launch_record_missing"],
                "account": None,
                "specified_account": None,
                "closed": False,
                "background_tasks": [],
                "session_crons": [],
                "unidentified": False,
                **IDLE_INFO,
            },
            id="launch_record_missing",
        ),
    ],
)
def test_screen_session_status(
    arrange: Callable[[SessionsContext], None],
    awaiting: int,
    expected: dict[str, object],
    folder: Path,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """状態・失敗の理由・待ちの数・記録が無い警告を組み立てる（正常系）。"""
    # 準備
    arrange(ctx)
    monkeypatch.setattr(threads, "status_counts", ignoring_args(lambda: (0, awaiting, None)))
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    before = state.read_session(ctx.state_root, WORKSPACE_ID)
    # 実行
    body = sessions.screen_session_status(WORKSPACE_ID, ctx, folder)
    # 検証
    assert body == expected
    assert state.read_session(ctx.state_root, WORKSPACE_ID) == before


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        pytest.param({"event": "stop", "claude_session_id": "c1"}, [True], id="stop"),
        pytest.param(
            {"event": "stop_failure", "claude_session_id": "c1", "error": "server_error"},
            [False],
            id="stop_failure",
        ),
        pytest.param({"event": "prompt_submit", "claude_session_id": "c1"}, [], id="prompt_submit"),
    ],
)
def test_record_event_when_stop_publishes(
    event: dict[str, object],
    expected: list[bool],
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """stop・stop_failure の後に応答の終わりのまとめを始める（正常系）。"""
    # 準備
    _write_session(ctx)
    calls: list[tuple[object, str, str]] = []
    judged: list[bool] = []

    def _commit(ctx: SessionsContext, workspace_id: str, reason: str, *, complete_docs: bool = False) -> None:
        """呼ばれた引数を記録する。"""
        calls.append((ctx, workspace_id, reason))
        judged.append(complete_docs)

    monkeypatch.setattr(sessions, "_start_thread", _run_now)
    monkeypatch.setattr(sessions, "_commit_pending", _commit)
    # 実行
    sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert calls == [(ctx, WORKSPACE_ID, "response_end")] * len(expected)
    assert judged == expected


def test_screen_session_status_when_closed(
    folder: Path, ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """クローズしたワークスペースは closed を真にする（正常系）。"""
    # 準備
    _write_session(ctx, status="stopped", pane=None)
    ctx.row["outsideRead"] = False
    monkeypatch.setattr(threads, "status_counts", ignoring_args(lambda: (0, 0, None)))
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    # 実行
    body = sessions.screen_session_status(WORKSPACE_ID, ctx, folder)
    # 検証
    assert (body["closed"], body["warnings"]) == (True, [])


def _unreachable_row(*_args: object, **_kwargs: object) -> dict[str, object] | None:
    """project-index へつながらないとして、ProjectIndexError を送出する。"""
    raise ProjectIndexError(None, "project-index へつながりません")


def test_screen_session_status_when_source_unreachable(
    folder: Path, ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """project-index へつながらなければ closed を偽にして警告を添える（正常系）。"""
    # 準備
    _running_without_launch(ctx)
    monkeypatch.setattr(threads, "status_counts", ignoring_args(lambda: (0, 2, None)))
    monkeypatch.setattr(sessions.project_index, "find_workspace_row", _unreachable_row)
    # 実行
    body = sessions.screen_session_status(WORKSPACE_ID, ctx, folder)
    # 検証
    assert (body["closed"], body["waiting"], body["warnings"]) == (
        False,
        0,
        ["launch_record_missing", "source_unreachable"],
    )


def _workspace_with_unpublished_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    pending_changed: str,
) -> Path:
    """D-1 と、公開していない AI の書き込みを持つ TH-1 のワークスペースを作る（pending_changed は pending の changed の YAML）。"""
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": f"last_seq: 1\nsets: []\npending: {{added: [], changed: {pending_changed}}}\n"
        },
    )
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)),
    )
    return root


def _point_row(ctx: SessionsContext, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """配信元の行を root のワークスペースに向け、まとめていない変更を本物の関数で読む。"""
    ctx.row["config"] = [f"{root}/{RECORD_DIR}/project-index.yaml"]
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    _restore_pending(monkeypatch)


def _read_record(root: Path, name: str) -> object:
    """ワークスペースの記録のフォルダの YAML を読み込む。"""
    return cast("object", yaml.safe_load((root / RECORD_DIR / name).read_text(encoding="utf-8")))


def test_commit_pending_when_unpublished_only(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめる変更が無くても公開していないものがあれば公開する（正常系）。"""
    # 準備
    root = _workspace_with_unpublished_reply(
        make_workspace, make_item, make_post, make_thread, write_threads, "[]"
    )
    _point_row(ctx, root, monkeypatch)
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    assert "published" not in as_dicts(as_dicts(as_dict(_read_record(root, "threads.yaml"))["items"])[0]["posts"])[1]
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before


def test_commit_pending_when_response_end(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめていない変更を応答の終わりの説明でまとめ、一緒に公開する（正常系）。"""
    # 準備
    root = _workspace_with_unpublished_reply(
        make_workspace, make_item, make_post, make_thread, write_threads, "[D-1]"
    )
    _point_row(ctx, root, monkeypatch)
    notified: list[str] = []
    monkeypatch.setattr(
        notify, "notify_work_done", ignoring_args(lambda: notified.append("done")), raising=False
    )
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    first = as_dict(as_list(as_dict(_read_record(root, "changes.yaml"))["sets"])[0])
    assert (first["summary"], first["by"], first["changed"]) == (
        "commit を呼ばずに終えた応答の書き換え",
        "ai",
        ["D-1"],
    )
    assert "published" not in as_dicts(as_dicts(as_dict(_read_record(root, "threads.yaml"))["items"])[0]["posts"])[1]
    assert notified == []


def test_commit_pending_when_body_waiting(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """点検待ちの本文があってもまとめ、点検待ちを残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        bodies={"A-1.mark.md": '<!-- include: {"path": "../evidence/a.md"} -->\n'},
        raw_files={
            "changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: [A-1]}\nbody_check: {waiting: [{id: A-1}]}\n"
        },
    )
    _point_row(ctx, root, monkeypatch)
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    changes = as_dict(_read_record(root, "changes.yaml"))
    assert as_dict(as_list(changes["sets"])[0])["changed"] == ["A-1"]
    assert changes["body_check"] == {"waiting": [{"id": "A-1"}]}


def _all_published_row(
    ctx: SessionsContext,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> dict[str, object] | None:
    """pending が空で全て公開済みのワークスペースに向けた配信元の行を返却する。"""
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    ctx.row["config"] = [f"{root}/{RECORD_DIR}/project-index.yaml"]
    return ctx.row


def _no_row(
    ctx: SessionsContext,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> dict[str, object] | None:
    """配信元の行が無い。"""
    return None


@pytest.mark.parametrize(
    "arrange",
    [pytest.param(_all_published_row, id="all_published"), pytest.param(_no_row, id="no_row")],
)
def test_commit_pending_when_nothing(
    arrange: Callable[..., dict[str, object] | None],
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめる変更も公開するものも無ければ何もしない（正常系）。"""
    # 準備
    row = arrange(ctx, make_workspace, make_item, make_thread, write_threads)
    monkeypatch.setattr(sessions.project_index, "find_workspace_row", ignoring_args(lambda: row))
    _restore_pending(monkeypatch)
    committed: list[str] = []
    monkeypatch.setattr(
        commands, "run_commit", ignoring_args(lambda: committed.append("commit") or dict[str, object]())
    )
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    assert committed == []


@pytest.mark.parametrize(
    ("raw_files", "expected_complete_docs", "expected_skipped"),
    [
        pytest.param({}, True, 0, id="no_tasks"),
        pytest.param(
            {"tasks.yaml": "items:\n  - {id: T-1, title: 作業, task_type: 作業, status: 進行中}\n"}, False, 0, id="open_task"
        ),
        pytest.param({"tasks.yaml": "items: [\n"}, False, 1, id="tasks_unreadable"),
    ],
)
def test_commit_pending_when_complete_docs(
    raw_files: dict[str, str],
    *,
    expected_complete_docs: bool,
    expected_skipped: int,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """判定する場合は、まとめる変更が無くても run_commit を呼び、残るタスクがあれば判定しない（正常系）。"""
    # 準備
    root = make_workspace(raw_files=raw_files)
    write_threads(root, make_thread("TH-1"))
    _point_row(ctx, root, monkeypatch)
    judged: list[object] = []

    def _commit(*_args: object, **kwargs: object) -> dict[str, object]:
        """資料の自動の完成を判定するかを記録する。"""
        judged.append(kwargs.get("complete_docs"))
        return {}

    monkeypatch.setattr(commands, "run_commit", _commit)
    # 実行
    with caplog.at_level(logging.WARNING):
        sessions._commit_pending(ctx, WORKSPACE_ID, "response_end", complete_docs=True)
    # 検証
    assert judged == [expected_complete_docs]
    skipped = [record for record in caplog.records if record.getMessage().startswith("mindstella.docs.completion_skipped")]
    assert len(skipped) == expected_skipped


def _warning_count(caplog: pytest.LogCaptureFixture) -> int:
    """記録したログのうち WARNING の件数を返却する。"""
    return sum(1 for record in caplog.records if record.levelno == logging.WARNING)


def _failing_commit(*_args: object, **_kwargs: object) -> dict[str, object]:
    """書き込めないとして WriteFailedError を送出する。"""
    msg = "書き込めませんでした: changes.yaml（置き換えできません）"
    raise WriteFailedError(msg)


def test_commit_pending_when_response_end_fails(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """応答の後のまとめの失敗は警告だけにする（異常系）。"""
    # 準備
    monkeypatch.setattr(
        sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row)
    )
    _set_pending(monkeypatch, {"added": [], "changed": ["D-1"], "removed": []})
    monkeypatch.setattr(commands, "run_commit", _failing_commit)
    # 実行
    with caplog.at_level(logging.WARNING):
        sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    assert _warning_count(caplog) == 1


def _trust_keys(path: Path, folder: Path) -> dict[str, object]:
    """.claude.json のワークスペースの行を返却する。"""
    return as_dict(as_dict(as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))["projects"])[str(folder.resolve())])


# 作業フォルダの信頼と取り込みの承認の 3 つのキーが true の行
TRUSTED = {
    "hasTrustDialogAccepted": True,
    "hasClaudeMdExternalIncludesApproved": True,
    "hasClaudeMdExternalIncludesWarningShown": True,
}


def test_create_session_trusts_without_balancer(
    ctx: SessionsContext, clock: FakeClock, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-balancer が無ければペインを作る前に信頼を記録する（正常系）。"""
    # 準備
    monkeypatch.setattr(
        sessions,
        "update_folder_trust",
        fake_like(sessions.update_folder_trust)(lambda account, folder: ctx.tmux.log.append(("trust", account, folder))),
    )
    _register_on_sleep(ctx, clock)
    # 実行
    status, _body = sessions.create_session(WORKSPACE_ID, "/c", ctx)
    # 検証
    assert status == 201
    trusts = [entry for entry in ctx.tmux.log if entry[0] == "trust"]
    assert trusts == [("trust", "/c", folder)]
    names = [entry[0] if entry[0] == "trust" else as_list(entry[1])[0] for entry in ctx.tmux.log if entry[0] != "sleep"]
    assert names.index("trust") < names.index("new-session")


def test_create_session_skips_trust_with_balancer(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-balancer があれば信頼を記録しない（正常系）。"""
    # 準備
    trusts: list[tuple[str | None, Path]] = []
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    monkeypatch.setattr(
        sessions,
        "update_folder_trust",
        fake_like(sessions.update_folder_trust)(lambda account, folder: trusts.append((account, folder))),
    )
    _register_on_sleep(ctx, clock)
    # 実行
    status, _body = sessions.create_session(WORKSPACE_ID, "/c", ctx)
    # 検証
    assert status == 201
    assert trusts == []


def test_create_session_trust_failed(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """信頼を記録できなければペインを作らずに 502（異常系）。"""
    # 準備

    def fail(_account: str | None, _target: Path) -> None:
        """記録できない。"""
        raise ApiError(502, "trust", ".claude.json を参照できません")

    monkeypatch.setattr(sessions, "update_folder_trust", fail, raising=False)
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, "/c", ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "trust")
    names = [call[0] for call in ctx.tmux.calls]
    assert "new-session" not in names
    assert "respawn-pane" not in names
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


def test_restart_session_trusts_without_balancer(
    restart_ctx: SessionsContext, clock: FakeClock, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-balancer が無ければ、ペインの前に信頼を記録して再起動する（正常系）。"""
    # 準備
    ctx = restart_ctx
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: None))
    monkeypatch.setattr(
        sessions,
        "update_folder_trust",
        fake_like(sessions.update_folder_trust)(lambda account, folder: ctx.tmux.log.append(("trust", account, folder))),
    )
    _write_session(ctx)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    trusts = [entry for entry in ctx.tmux.log if entry[0] == "trust"]
    assert trusts == [("trust", None, folder)]
    names = [
        entry[0] if entry[0] == "trust" else as_list(entry[1])[0]
        for entry in ctx.tmux.log
        if entry[0] != "sleep"
    ]
    assert names.index("trust") < names.index("new-session")
    assert _session(ctx).status == "running"


def test_restart_session_skips_trust_with_balancer(
    restart_ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """claude-balancer があれば信頼を記録しない（正常系）。"""
    # 準備
    ctx = restart_ctx
    trusts: list[tuple[str | None, Path]] = []
    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: "/usr/bin/claude-balancer"))
    monkeypatch.setattr(
        sessions, "update_folder_trust", fake_like(sessions.update_folder_trust)(lambda account, folder: trusts.append((account, folder)))
    )
    _write_session(ctx)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert trusts == []
    assert _session(ctx).status == "running"


def test_restart_session_trust_failed(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """信頼を記録できなければ起動せずに crashed（異常系）。"""
    # 準備
    ctx = restart_ctx

    def fail(_account: str | None, _target: Path) -> None:
        """記録できない。"""
        raise ApiError(502, "trust", ".claude.json を参照できません")

    monkeypatch.setattr(sessions.shutil, "which", ignoring_args(lambda: None))
    monkeypatch.setattr(sessions, "update_folder_trust", fail)
    _write_session(ctx, status="crashed")
    ctx.tmux.session_exists = False
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    names = [call[0] for call in ctx.tmux.calls]
    assert "new-session" not in names
    assert "respawn-pane" not in names
    current = _session(ctx)
    assert current.status == "crashed"
    assert current.last_error is not None
    assert current.last_error.startswith("trust:")
    assert stopped_notices == [(WORKSPACE_ID, "restart_failed")]


@pytest.fixture
def account(tmp_path: Path) -> Path:
    """起動するアカウントの設定のフォルダ。"""
    path = tmp_path / "account"
    path.mkdir()
    return path


@pytest.fixture
def trust_folder(tmp_path: Path) -> Path:
    """信頼を記録するワークスペースのフォルダ。"""
    path = tmp_path / "w"
    path.mkdir()
    return path


def test_update_folder_trust(account: Path, trust_folder: Path) -> None:
    """3 つのキーを true にし、ほかのキーと行を残す（正常系）。"""
    # 準備
    path = account / ".claude.json"
    path.write_text(
        json.dumps(
            {
                "numStartups": 3,
                "projects": {
                    "/other": {"hasTrustDialogAccepted": False},
                    str(trust_folder.resolve()): {"allowedTools": ["Bash"], "memo": "家計簿"},
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    # 実行
    sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    data = as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))
    assert data["numStartups"] == 3
    assert as_dict(data["projects"])["/other"] == {"hasTrustDialogAccepted": False}
    assert as_dict(data["projects"])[str(trust_folder.resolve())] == {
        "allowedTools": ["Bash"],
        "memo": "家計簿",
        **TRUSTED,
    }
    assert "家計簿" in path.read_text(encoding="utf-8")
    assert not (account / ".claude.json.lock").exists()


def test_update_folder_trust_default_account(
    tmp_path: Path, trust_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """アカウントが無ければ ~/.claude.json に記録する（正常系）。"""
    # 準備
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    (home / ".claude.json").write_text('{"projects": {}}', encoding="utf-8")
    # 実行
    sessions.update_folder_trust(None, trust_folder)
    # 検証
    assert _trust_keys(home / ".claude.json", trust_folder) == TRUSTED


def test_update_folder_trust_symlink(tmp_path: Path, account: Path, trust_folder: Path) -> None:
    """シンボリックリンクはリンク先を差し替え、リンクを残す（正常系）。"""
    # 準備
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real = real_dir / "claude.json"
    real.write_text('{"projects": {}}', encoding="utf-8")
    (account / ".claude.json").symlink_to(real)
    # 実行
    sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    assert (account / ".claude.json").is_symlink()
    assert _trust_keys(real, trust_folder) == TRUSTED


def test_update_folder_trust_stale_lock(account: Path, trust_folder: Path) -> None:
    """取り残しのロックは削除して記録する（正常系）。"""
    # 準備
    (account / ".claude.json").write_text('{"projects": {}}', encoding="utf-8")
    lock = account / ".claude.json.lock"
    lock.mkdir()
    stale = time.time() - 11
    os.utime(lock, (stale, stale))
    # 実行
    sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    assert _trust_keys(account / ".claude.json", trust_folder) == TRUSTED
    assert not lock.exists()


def _no_claude_json(account: Path) -> None:
    """.claude.json を作らない。"""


def _dangling_claude_json(account: Path) -> None:
    """リンク先の無いシンボリックリンクを作る。"""
    (account / ".claude.json").symlink_to(account / "無い.json")


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_no_claude_json, id="missing"),
        pytest.param(_dangling_claude_json, id="dangling_symlink"),
    ],
)
def test_update_folder_trust_missing(
    account: Path, trust_folder: Path, prepare: Callable[[Path], None]
) -> None:
    """.claude.json が無ければ作らずに 502（異常系）。"""
    # 準備
    prepare(account)
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "trust")
    assert str(account / ".claude.json") in caught.value.detail
    assert f"CLAUDE_CONFIG_DIR={account} claude" in caught.value.detail
    assert not (account / ".claude.json").exists()
    assert not (account / ".claude.json.lock").exists()


@pytest.mark.parametrize(
    "content",
    [
        pytest.param("{broken", id="broken_json"),
        pytest.param("[]", id="top_level_list"),
        pytest.param('{"projects": "x"}', id="projects_string"),
    ],
)
def test_update_folder_trust_unreadable(account: Path, trust_folder: Path, content: str) -> None:
    """JSON として参照できなければ 502 で書き換えない（異常系）。"""
    # 準備
    path = account / ".claude.json"
    path.write_text(content, encoding="utf-8")
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "trust")
    assert path.read_text(encoding="utf-8") == content
    assert not (account / ".claude.json.lock").exists()


def test_update_folder_trust_lock_busy(
    account: Path, trust_folder: Path, log: list[tuple[object, ...]], monkeypatch: pytest.MonkeyPatch
) -> None:
    """取り残しでないロックが消えなければ待ちの上限で 502（異常系）。"""
    # 準備
    path = account / ".claude.json"
    path.write_text('{"projects": {}}', encoding="utf-8")
    lock = account / ".claude.json.lock"
    lock.mkdir()
    fake = FakeClock(log)
    monkeypatch.setattr(
        sessions, "time", SimpleNamespace(monotonic=fake.monotonic, sleep=fake.sleep, time=time.time)
    )
    # 実行
    with pytest.raises(ApiError) as caught:
        sessions.update_folder_trust(str(account), trust_folder)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "trust")
    assert "ロックを取れません" in caught.value.detail
    assert path.read_text(encoding="utf-8") == '{"projects": {}}'
    assert lock.is_dir()


def test_update_folder_trust_symlinked_folder(tmp_path: Path, account: Path) -> None:
    """シンボリックリンクを含むフォルダは解決したパスをキーにする（正常系）。"""
    # 準備
    real = tmp_path / "real"
    (real / "w").mkdir(parents=True)
    (tmp_path / "link").symlink_to(real)
    linked = tmp_path / "link" / "w"
    (account / ".claude.json").write_text('{"projects": {}}', encoding="utf-8")
    # 実行
    sessions.update_folder_trust(str(account), linked)
    # 検証
    projects = as_dict(cast("object", json.loads((account / ".claude.json").read_text(encoding="utf-8"))))["projects"]
    assert projects == {str(real / "w"): TRUSTED}


def _base_prompt_file(tmp_path: Path) -> Path:
    """本文が `B` の 1 部品だけを持つ土台のプロンプトファイルを作る。"""
    path = tmp_path / "base.yaml"
    prompt: dict[str, object] = {
        "id": "base",
        "name": "土台",
        "description": "テストの土台",
        "kind": "agent",
        "lang": "ja",
        "parts": [{"id": "body", "texts": [{"lang": "ja", "text": "B"}]}],
    }
    path.write_text(yaml.safe_dump(prompt, allow_unicode=True), encoding="utf-8")
    return path


def _launch_with_prompts(ctx: SessionsContext, *paths: Path) -> None:
    """`launch.json` の追加のシステムプロンプトを指定したパスにする。"""
    state.write_launch(
        ctx.state_root,
        WORKSPACE_ID,
        LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=[str(path) for path in paths]),
    )


def test_create_session_system_prompt(ctx: SessionsContext, clock: FakeClock, tmp_path: Path) -> None:
    """重ねたシステムプロンプトを指定してハッシュを記録する（正常系）。"""
    # 準備
    prompt = tmp_path / "a.md"
    prompt.write_text("A", encoding="utf-8")
    _launch_with_prompts(ctx, prompt)
    _register_on_sleep(ctx, clock)
    saved = state.workspace_dir(ctx.state_root, WORKSPACE_ID) / "system-prompt.md"
    # 実行
    status, _body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert status == 201
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert respawn[respawn.index("--append-system-prompt-file") + 1] == str(saved)
    assert _session(ctx).system_prompt_hash == hashlib.sha256(saved.read_bytes()).hexdigest()


def test_create_session_when_system_prompt_unreadable(ctx: SessionsContext, tmp_path: Path) -> None:
    """追加のファイルを参照できなければペインを作らずに 422（異常系）。"""
    # 準備
    _launch_with_prompts(ctx, tmp_path / "gone.md")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (422, "system_prompt")
    assert str(tmp_path / "gone.md") in caught.value.detail
    assert [call for call in ctx.tmux.calls if call[0] == "new-session"] == []
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


@pytest.mark.parametrize(
    "recorded_hash", [pytest.param("h0", id="changed"), pytest.param(None, id="missing")]
)
def test_create_session_when_system_prompt_changed(
    recorded_hash: str | None,
    ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    fixed_prompt_hash: None,
) -> None:
    """記録のハッシュが違えば会話を引き継がない（正常系）。"""
    # 準備
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c0")
    _write_session(
        ctx,
        status="stopped",
        claude_session_id="c0",
        claude_config_dir=str(config_dir),
        system_prompt_hash=recorded_hash,
    )
    _register_on_sleep(ctx, clock)
    # 実行
    status, _body = sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert status == 201
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert "--resume" not in respawn
    assert _session(ctx).system_prompt_hash == "h1"


def test_create_session_when_system_prompt_not_saved(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """重ねたシステムプロンプトを保存できなければペインを作らずに 502（異常系）。"""
    # 準備
    def _fail(root: Path, workspace_id: str, _text: str) -> Path:
        msg = f"書き込めません: {state.workspace_dir(root, workspace_id)}/system-prompt.md"
        raise OSError(msg)

    monkeypatch.setattr(state, "write_system_prompt", _fail, raising=False)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.create_session(WORKSPACE_ID, None, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "system_prompt")
    assert "system-prompt.md" in caught.value.detail
    assert [call for call in ctx.tmux.calls if call[0] == "new-session"] == []
    assert state.read_session(ctx.state_root, WORKSPACE_ID) is None


@pytest.mark.parametrize(
    "resume", [pytest.param(None, id="resume-omitted"), pytest.param(True, id="resume-true")]
)
def test_restart_session_when_system_prompt_changed(
    *,
    resume: bool | None,
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    folder: Path,
    fixed_prompt_hash: None,
) -> None:
    """重ねたものが変われば resume が真でも会話を引き継がない（正常系）。"""
    # 準備
    ctx = restart_ctx
    config_dir = tmp_path / "config"
    _transcript(config_dir, folder, "c1")
    _write_session(ctx, claude_config_dir=str(config_dir), system_prompt_hash="h0")
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False, resume=resume)
    # 検証
    respawn = next(call for call in ctx.tmux.calls if call[0] == "respawn-pane")
    assert "--resume" not in respawn
    assert "--append-system-prompt-file" in respawn
    current = _session(ctx)
    assert (current.status, current.system_prompt_hash) == ("running", "h1")


def test_restart_session_when_system_prompt_unreadable(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    tmp_path: Path,
    stopped_notices: list[tuple[str, str]],
) -> None:
    """追加のファイルを参照できなければ起動せず crashed にし、ハッシュを変えない（異常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx, status="crashed", system_prompt_hash="h0")
    ctx.tmux.session_exists = False
    _launch_with_prompts(ctx, tmp_path / "gone.md")
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert [call for call in ctx.tmux.calls if call[0] == "respawn-pane"] == []
    current = _session(ctx)
    assert current.status == "crashed"
    assert (current.last_error or "").startswith("system_prompt:")
    assert current.system_prompt_hash == "h0"
    assert stopped_notices == [(WORKSPACE_ID, "restart_failed")]


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        pytest.param(None, "B", id="no-options"),
        pytest.param([], "B", id="empty"),
        pytest.param(["X", "Y"], "B\n\nX\n\nY", id="two-files"),
    ],
)
def test_compose_system_prompt(contents: list[str] | None, expected: str, tmp_path: Path) -> None:
    """土台の後ろへ並びの順に空行で重ねる（正常系）。"""
    # 準備
    base = _base_prompt_file(tmp_path)
    (tmp_path / "x.md").write_text("X", encoding="utf-8")
    (tmp_path / "y.md").write_text("Y", encoding="utf-8")
    names = {"X": str(tmp_path / "x.md"), "Y": str(tmp_path / "y.md")}
    options = (
        None
        if contents is None
        else LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=[names[c] for c in contents])
    )
    # 実行
    result = sessions.compose_system_prompt(options, base_file=base)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    "content", [pytest.param(None, id="missing"), pytest.param(b"\xff\xfe", id="not-utf8")]
)
def test_compose_system_prompt_when_unreadable(content: bytes | None, tmp_path: Path) -> None:
    """参照できないファイルは 422（異常系）。"""
    # 準備
    base = _base_prompt_file(tmp_path)
    target = tmp_path / "p.md"
    if content is not None:
        target.write_bytes(content)
    options = LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=[str(target)])
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        sessions.compose_system_prompt(options, base_file=base)
    assert (caught.value.status, caught.value.stage) == (422, "system_prompt")
    assert str(target) in caught.value.detail


def test_compose_system_prompt_base_file() -> None:
    """同梱の土台を描ける（正常系）。"""
    # 実行
    result = sessions.compose_system_prompt(None)
    # 検証
    assert result != ""
    assert "{{" not in result


def test_prepare_system_prompt(tmp_path: Path) -> None:
    """保存した本文のハッシュを返却する（正常系）。"""
    # 準備
    (tmp_path / "x.md").write_text("X", encoding="utf-8")
    options = LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=[str(tmp_path / "x.md")])
    root = tmp_path / "state"
    # 実行
    path, first = sessions.prepare_system_prompt(root, WORKSPACE_ID, options)
    _path, second = sessions.prepare_system_prompt(root, WORKSPACE_ID, options)
    # 検証
    assert path.read_text(encoding="utf-8") == sessions.compose_system_prompt(options)
    assert re.fullmatch(r"[0-9a-f]{64}", first)
    assert first == hashlib.sha256(path.read_bytes()).hexdigest()
    assert second == first


def _titled_folder(tmp_path: Path, config_text: str | None) -> Path:
    """記録のフォルダを持つワークスペース kakeibo を作り、config_text があれば設定に記載して返却する。"""
    folder = tmp_path / "kakeibo"
    (folder / RECORD_DIR).mkdir(parents=True)
    # 設定の中身を指定した: 設定のファイルを作る（None は設定のファイルが無いワークスペース）
    if config_text is not None:
        (folder / RECORD_DIR / "config.yaml").write_text(config_text, encoding="utf-8")
    return folder


def test_workspace_title(tmp_path: Path) -> None:
    """設定の summary の前後の空白を除いて返却する（正常系）。"""
    # 準備
    folder = _titled_folder(tmp_path, "summary: ' 家計簿 '\n")
    # 実行
    title = sessions.workspace_title(folder)
    # 検証
    assert title == "家計簿"


@pytest.mark.parametrize(
    "config_text",
    [
        pytest.param("summary: ''\n", id="empty"),
        pytest.param(None, id="missing"),
        pytest.param("summary: [家計簿\n", id="broken"),
    ],
)
def test_workspace_title_when_unreadable(tmp_path: Path, config_text: str | None) -> None:
    """summary が空・設定が無い・YAML として壊れているときはフォルダの名前を返却する（正常系）。"""
    # 準備
    folder = _titled_folder(tmp_path, config_text)
    # 実行
    title = sessions.workspace_title(folder)
    # 検証
    assert title == "kakeibo"


@pytest.mark.parametrize(
    ("command", "code", "output"),
    [
        pytest.param(["sh", "-c", "exit 125"], 125, "", id="exit"),
        pytest.param(["sh", "-c", "kill -9 $$"], 137, "", id="signal"),
        pytest.param(["printf", "%s", "a b"], 0, "a b", id="argument_with_space"),
    ],
)
def test_wrap_exit_record(command: list[str], code: int, output: str, tmp_path: Path) -> None:
    """包んだコマンドが終了コードを書き出し、同じ終了コードで終わる（正常系）。"""
    # 準備
    exit_file = tmp_path / "pane-exit"
    # 実行
    result = subprocess.run(sessions.wrap_exit_record(command, exit_file), capture_output=True, text=True, check=False)
    # 検証
    assert result.returncode == code
    assert result.stdout == output
    assert exit_file.read_text(encoding="utf-8") == f"{code}\n"


def test_commit_pending_when_threads_undecided(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """扱いを決めていないスレッドが残っていても、資料を判定する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", author="ai", seen=True)))
    _point_row(ctx, root, monkeypatch)
    judged: list[object] = []

    def _commit(*_args: object, **kwargs: object) -> dict[str, object]:
        """資料の自動の完成を判定するかを記録する。"""
        judged.append(kwargs.get("complete_docs"))
        return {}

    monkeypatch.setattr(commands, "run_commit", _commit)
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end", complete_docs=True)
    # 検証
    assert judged == [True]


def test_commit_pending_when_keep_unpublished(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """残す指定だけが公開していないときも公開する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: []}\n"},
    )
    keep = {
        "author": "ai",
        "reason": "一覧",
        "created": "2026-10-12T01:00:00+00:00",
        "last_post": "TH-1-1",
        "published": False,
    }
    write_threads(root, make_thread("TH-1", keep=keep))
    _point_row(ctx, root, monkeypatch)
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    thread = as_dicts(as_dict(_read_record(root, "threads.yaml"))["items"])[0]
    assert "published" not in as_dict(thread["keep"])
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before


def _write_input_record(ctx: SessionsContext, *, delivered: bool = True) -> None:
    """通知を入力した後の入力の状況を書き込む。"""
    record = InputRecord(
        session=SESSION_ID,
        last_input=LastInput(
            claude_session_id="c1",
            sends=(CommentSend(id="TH-1-1"),),
            newlines=0,
            delivered=delivered,
            prompt_id="p1",
        ),
        interrupted_prompt_id=None,
        notified=frozenset(),
    )
    input_records.update_input_record(
        ctx.state_root, WORKSPACE_ID, _session(ctx), lambda _record: record
    )


def _input_record(ctx: SessionsContext) -> InputRecord | None:
    """今の入力の状況を返却する。"""
    return input_records.read_input_record(ctx.state_root, WORKSPACE_ID, _session(ctx))


def _no_record(_ctx: SessionsContext) -> None:
    """入力の状況を作らない。"""


@pytest.mark.parametrize(
    ("prepare", "source", "expected"),
    [
        pytest.param(_write_input_record, "user", ["p1"], id="user"),
        pytest.param(_write_input_record, "system", [None], id="system"),
        pytest.param(_no_record, "user", [], id="no_record"),
    ],
)
def test_record_event_when_interrupted(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    prepare: Callable[[SessionsContext], None],
    source: str,
    expected: list[str | None],
) -> None:
    """止めた応答の ID を記録する（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    prepare(ctx)
    started: list[object] = []
    monkeypatch.setattr(sessions, "_start_thread", started.append)
    event: dict[str, object] = {
        "event": "interrupt",
        "claude_session_id": "c1",
        "source": source,
        "reason": "stop",
        "prompt_id": "p1",
    }
    # 実行
    recorded = sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert recorded.outcome == "recorded"
    assert _session(ctx).responding is False
    record = _input_record(ctx)
    assert [item.interrupted_prompt_id for item in [record] if item is not None] == expected
    assert started == []


@pytest.mark.parametrize(
    ("confirmed", "expected"),
    [
        pytest.param(["notice"], True, id="notice"),
        pytest.param(["other"], False, id="other"),
        pytest.param([], False, id="no_input"),
    ],
)
def test_record_event_when_notice_submitted(
    ctx: SessionsContext, confirmed: list[InputKind], *, expected: bool
) -> None:
    """通知の後の応答の始まりだけ、届いたことを記録する（正常系）。"""
    # 準備
    _write_session(ctx)
    _write_input_record(ctx, delivered=False)
    for kind in confirmed:
        ctx.input_targets.responses.input_confirmed(SESSION_ID, kind)
    # 実行
    sessions.record_event(SESSION_ID, {"event": "prompt_submit", "claude_session_id": "c1"}, ctx)
    # 検証
    record = _input_record(ctx)
    assert record is not None
    assert record.last_input.delivered is expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param("startup", "responding", id="startup"),
        pytest.param("resume", "responding", id="resume"),
        pytest.param("clear", "idle", id="clear"),
    ],
)
def test_record_event_when_launched(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, source: str, expected: str
) -> None:
    """起動の登録が見える前から、最初の入力の応答を待つ（正常系）。"""
    # 準備（登録を書き込む直前の段階を記録する）
    _write_session(ctx)
    observed: list[str] = []
    update = state.update_session

    def _observing_update(
        root: Path, workspace_id: str, change: Callable[[SessionState | None], SessionState | None]
    ) -> SessionState | None:
        """応答の段階を記録してから、本物の書き換えを呼ぶ。"""
        observed.append(_observe(ctx))
        return update(root, workspace_id, change)

    monkeypatch.setattr(state, "update_session", _observing_update)
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "session_start", "claude_session_id": "c2", "source": source}, ctx
    )
    # 検証
    assert observed == [expected]
    assert _observe(ctx) == expected


def _observing_paste(
    ctx: SessionsContext, observed: list[str], errors: list[ApiError]
) -> Callable[[object, str, str], None]:
    """最初の入力の時点の応答の段階を記録し、errors があれば送出する `_paste` の偽を作る。"""

    def _paste(_tmux: object, _pane: str, text: str) -> None:
        """/exit は記録せずに、貼ったことにする。"""
        if text != FIRST_MESSAGE:
            ctx.tmux.run(["load-buffer"], text.encode())
            return
        observed.append(_observe(ctx))
        for error in errors:
            raise error

    return _paste


def _observe(ctx: SessionsContext) -> str:
    """応答していない画面での、起動した MindStella のセッションの応答の段階を返却する。"""
    current = state.read_session(ctx.state_root, WORKSPACE_ID)
    session_id = SESSION_ID if current is None else current.session
    return ctx.input_targets.responses.observe(session_id, recorded=lambda: False, showing=False)


@pytest.mark.parametrize(
    ("errors", "after"),
    [
        pytest.param([], "responding", id="success"),
        pytest.param([ApiError(502, "launch", "tmux の失敗")], "idle", id="failed"),
    ],
)
def test_create_session_first_input_recorded(
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    errors: list[ApiError],
    after: str,
) -> None:
    """最初の入力の途中も応答の途中と判定する（正常系）。"""
    # 準備
    _register_on_sleep(ctx, clock)
    observed: list[str] = []
    monkeypatch.setattr(sessions, "new_session_id", lambda: SESSION_ID)
    monkeypatch.setattr(sessions, "_paste", _observing_paste(ctx, observed, errors))
    # 実行
    with contextlib.suppress(ApiError):
        sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert observed == ["responding"]
    assert _observe(ctx) == after


@pytest.mark.parametrize(
    ("errors", "after"),
    [
        pytest.param([], "responding", id="success"),
        pytest.param([ApiError(502, "launch", "tmux の失敗")], "idle", id="failed"),
    ],
)
def test_restart_session_first_input_recorded(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    fixed_prompt_hash: None,
    errors: list[ApiError],
    after: str,
) -> None:
    """最初の入力の途中も応答の途中と判定する（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    observed: list[str] = []
    monkeypatch.setattr(sessions, "_paste", _observing_paste(ctx, observed, errors))
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert observed == ["responding"]
    assert _observe(ctx) == after


@pytest.mark.parametrize(
    ("errors", "final_status"),
    [
        pytest.param([], "running", id="success"),
        pytest.param([ApiError(502, "launch", "tmux の失敗")], "crashed", id="failed"),
    ],
)
def test_restart_session_when_recording_result(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    fixed_prompt_hash: None,
    errors: list[ApiError],
    final_status: str,
) -> None:
    """結果の記録を、最初の入力の後に行う（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    statuses: list[str] = []
    paste = _observing_paste(ctx, [], errors)

    def _paste(tmux: object, pane: str, text: str) -> None:
        """最初の入力の時点の status を記録する。"""
        if text == FIRST_MESSAGE:
            statuses.append(_session(ctx).status)
        paste(tmux, pane, text)

    monkeypatch.setattr(sessions, "_paste", _paste)
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert statuses == ["restarting"]
    assert _session(ctx).status == final_status
    assert isinstance(ctx.tmux, RestartTmux)
    assert ctx.tmux.session_exists is (final_status == "running")


def test_restart_session_when_session_replaced(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    fixed_prompt_hash: None,
) -> None:
    """再起動の間に記録が別の MindStella のセッションに変わっても、その記録を削除しない（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx)
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    replaced: list[SessionState] = []
    paste = _observing_paste(ctx, [], [])

    def _paste(tmux: object, pane: str, text: str) -> None:
        """最初の入力の時点で、記録を置き換える。"""
        if text == FIRST_MESSAGE:
            replaced.append(_replace_session(ctx))
        paste(tmux, pane, text)

    monkeypatch.setattr(sessions, "_paste", _paste)
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert replaced == [_session(ctx)]


@pytest.mark.parametrize(
    ("responding", "screen", "expected"),
    [
        pytest.param(True, IDLE_SCREEN, "responding", id="recorded"),
        pytest.param(False, RESPONDING_SCREEN, "responding", id="showing"),
        pytest.param(False, IDLE_SCREEN, "idle", id="idle"),
        pytest.param(False, "時間切れ", "idle", id="unreadable"),
    ],
)
def test_check_response(
    ctx: SessionsContext,
    screens: list[PaneScreen | str],
    *,
    responding: bool,
    screen: PaneScreen | str,
    expected: str,
) -> None:
    """記録と画面から判定する（正常系）。"""
    # 準備
    _write_session(ctx, responding=responding)
    screens[:] = [screen]
    # 実行
    result = sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    # 検証
    assert result.phase == expected
    assert result.alive is True


def test_check_response_when_started_during_check(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """画面を参照している間に応答が始まっても、応答の途中と判定する（正常系）。"""
    # 準備（画面を参照している間に、入力の応答の始まりが届く）
    _write_session(ctx)
    ctx.input_targets.responses.input_confirmed(SESSION_ID, "other")

    def _start_while_reading() -> PaneScreen:
        """応答の始まりを記録してから、応答中の表示がまだ無い画面を返却する。"""
        sessions.record_event(
            SESSION_ID, {"event": "prompt_submit", "claude_session_id": "c1"}, ctx
        )
        return IDLE_SCREEN

    monkeypatch.setattr(claude_pane, "read_screen", ignoring_args(_start_while_reading))
    # 実行
    result = sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    # 検証
    assert result.phase == "responding"


def test_check_response_when_end_missed(ctx: SessionsContext) -> None:
    """終わりのフックが届かなかった記録を修正する（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    now = [0.0]
    ctx.input_targets.responses = ResponseTracker(stall_timeout=70.0, clock=lambda: now[0])
    first = sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    now[0] = 71.0
    # 実行
    second = sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    # 検証
    assert (first.phase, second.phase) == ("responding", "idle")
    assert _session(ctx).responding is False


@pytest.mark.parametrize(
    ("dead_reason", "alive"),
    [
        pytest.param(None, True, id="screen_timeout"),
        pytest.param("pane_missing", False, id="no_pane"),
        pytest.param("process_missing", False, id="no_process"),
    ],
)
def test_check_response_when_unreadable(
    ctx: SessionsContext,
    screens: list[PaneScreen | str],
    monkeypatch: pytest.MonkeyPatch,
    dead_reason: str | None,
    *,
    alive: bool,
) -> None:
    """画面を参照できないことと、終わっていることを区別する（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    before = _session(ctx)
    screens[:] = ["時間切れ"]
    monkeypatch.setattr(sessions, "_dead_reason", ignoring_args(lambda: dead_reason))
    # 実行
    result = sessions.check_response(ctx, WORKSPACE_ID, before)
    # 検証
    assert (result.screen, result.alive) == (None, alive)
    assert _session(ctx) == before


class FailingTmux(FakeTmux):
    """決めた回数だけ例外を送出し、その後は FakeTmux と同じく回答する tmux の偽。"""

    def __init__(self, log: list[tuple[object, ...]], errors: list[Exception]) -> None:
        """送出する例外を順に持つ。"""
        super().__init__(log)
        self.errors = errors

    @override
    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """例外が残っていれば送出する。"""
        if self.errors:
            self.log.append(("tmux", list(args), stdin))
            raise self.errors.pop(0)
        return super().run(args, stdin, timeout=timeout)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(subprocess.TimeoutExpired(cmd="tmux", timeout=5), id="timeout"),
        pytest.param(OSError("tmux が見つかりません"), id="os_error"),
    ],
)
@pytest.mark.parametrize(
    ("responding", "expected"),
    [pytest.param(False, "idle", id="idle"), pytest.param(True, "responding", id="responding")],
)
def test_check_response_when_tmux_timeout(
    ctx: SessionsContext,
    log: list[tuple[object, ...]],
    error: Exception,
    *,
    responding: bool,
    expected: str,
) -> None:
    """tmux の時間切れで例外を送出しない（正常系）。"""
    # 準備
    _write_session(ctx, responding=responding)
    ctx.tmux = FailingTmux(log, [error])
    # 実行
    result = sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    # 検証
    assert (result.phase, result.screen, result.alive) == (expected, None, True)


def _checks(
    monkeypatch: pytest.MonkeyPatch, *phases: Literal["responding", "idle"]
) -> list[SessionState]:
    """`check_response` を、段階を順に返却する偽にし、呼ばれた時点の状態を記録する（最後の段階は繰り返す）。"""
    remaining = list(phases)
    called: list[SessionState] = []

    def _check_response(
        _ctx: ResidentContext, _workspace_id: str, current: SessionState
    ) -> ResponseCheck:
        """次の段階を返却する。"""
        called.append(current)
        phase = remaining.pop(0) if len(remaining) > 1 else remaining[0]
        return ResponseCheck(phase=phase, screen=IDLE_SCREEN, alive=True)

    monkeypatch.setattr(sessions, "check_response", _check_response)
    return called


def test_wait_last_write(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """応答の途中の間は待つ（正常系）。"""
    # 準備
    _write_session(ctx)
    called = _checks(monkeypatch, "responding", "responding", "idle")
    # 実行
    result = sessions._wait_last_write(ctx, WORKSPACE_ID, SESSION_ID)
    # 検証
    assert result is True
    assert len(called) == 3


def test_wait_last_write_when_exceeded(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """上限を過ぎたら running に戻す（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_STOP_WAIT_TIMEOUT", "0")
    _write_session(ctx, status="stopping")
    _checks(monkeypatch, "responding")
    # 実行
    result = sessions._wait_last_write(ctx, WORKSPACE_ID, SESSION_ID)
    # 検証
    assert result is False
    current = _session(ctx)
    assert (current.pending_write, current.status) == (True, "running")


def _force_on_second_sleep(
    _ctx: SessionsContext, clock: FakeClock, _monkeypatch: pytest.MonkeyPatch, forced: threading.Event
) -> None:
    """2 回目の待ちの間に、強制の停止の合図を立てる。"""
    clock.on_sleep = lambda count: forced.set() if count == 2 else None


def _force_on_lock(
    ctx: SessionsContext, _clock: FakeClock, monkeypatch: pytest.MonkeyPatch, forced: threading.Event
) -> None:
    """上限を過ぎた後、ワークスペースごとの鍵を取る時点で、強制の停止の合図を立てる。"""
    set_waits(monkeypatch, {"session.response": 0.0})
    for_workspace = ctx.locks.for_workspace

    def _for_workspace(workspace_id: str) -> threading.Lock:
        """合図を立ててから、本物の鍵を返却する。"""
        forced.set()
        return for_workspace(workspace_id)

    monkeypatch.setattr(ctx.locks, "for_workspace", _for_workspace)


@pytest.mark.parametrize(
    ("arrange", "sleeps"),
    [
        pytest.param(_force_on_second_sleep, 2, id="while-waiting"),
        pytest.param(_force_on_lock, 0, id="after-limit"),
    ],
)
def test_wait_last_write_when_forced(
    arrange: Callable[[SessionsContext, FakeClock, pytest.MonkeyPatch, threading.Event], None],
    sleeps: int,
    ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """強制の停止の合図が立てば、待つのをやめる（正常系）。"""
    # 準備
    _write_session(ctx, status="stopping")
    _checks(monkeypatch, "responding")
    forced = threading.Event()
    arrange(ctx, clock, monkeypatch, forced)
    # 実行
    result = sessions._wait_last_write(ctx, WORKSPACE_ID, SESSION_ID, forced=forced)
    # 検証
    assert result is True
    assert clock.sleeps == sleeps
    current = _session(ctx)
    assert (current.pending_write, current.status) == (False, "stopping")


def test_wait_last_write_when_tmux_timeout(
    ctx: SessionsContext, clock: FakeClock, log: list[tuple[object, ...]]
) -> None:
    """画面を参照できない間は待ちを続ける（正常系）。"""
    # 準備
    _write_session(ctx)
    ctx.tmux = FailingTmux(
        log, [subprocess.TimeoutExpired(cmd="tmux", timeout=5), subprocess.TimeoutExpired(cmd="tmux", timeout=5)]
    )
    # 実行
    result = sessions._wait_last_write(ctx, WORKSPACE_ID, SESSION_ID)
    # 検証
    assert result is True
    assert clock.sleeps == 2


class PasteTmux:
    """貼り付けのコマンドの順を記録し、決めた結果を返却する tmux の偽。"""

    def __init__(self, outcomes: dict[str, int | Exception]) -> None:
        """サブコマンドごとの結果（既定 0）を持つ。"""
        self.outcomes = outcomes
        self.commands: list[list[str]] = []

    def run(self, args: list[str], stdin: bytes | None = None, timeout: float | None = None) -> tuple[int, str]:
        """サブコマンドを記録し、決めた結果を返却する。"""
        del stdin, timeout
        self.commands.append(args)
        outcome = self.outcomes.get(args[0], 0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome, ""

    def names(self) -> list[str]:
        """呼ばれたサブコマンドの名前を順に返却する。"""
        return [args[0] for args in self.commands]

    def buffers(self) -> set[str]:
        """`-b` で指定されたバッファの名前。"""
        return {args[args.index("-b") + 1] for args in self.commands if "-b" in args}


def test_paste() -> None:
    """モードを解除してから貼って確定する（正常系）。"""
    # 準備
    tmux = PasteTmux({})
    # 実行
    sessions._paste(tmux, "%3", "本文")
    # 検証
    assert tmux.names() == ["copy-mode", "load-buffer", "paste-buffer", "send-keys"]
    assert tmux.commands[0] == ["copy-mode", "-q", "-t", "%3"]
    assert len(tmux.buffers()) == 1


def test_paste_when_paste_buffer_timeout() -> None:
    """貼り付けの時間切れの後も確定する（正常系）。"""
    # 準備
    tmux = PasteTmux({"paste-buffer": subprocess.TimeoutExpired(cmd="tmux", timeout=5)})
    # 実行
    sessions._paste(tmux, "%3", "本文")
    # 検証
    assert tmux.names() == ["copy-mode", "load-buffer", "paste-buffer", "send-keys", "delete-buffer"]
    assert tmux.commands[3] == ["send-keys", "-t", "%3", "Enter"]
    assert len(tmux.buffers()) == 1


@pytest.mark.parametrize(
    ("outcomes", "called"),
    [
        pytest.param({"load-buffer": 1}, ["load-buffer"], id="load"),
        pytest.param({"paste-buffer": 1}, ["load-buffer", "paste-buffer"], id="paste"),
        pytest.param({"paste-buffer": 1, "delete-buffer": 1}, ["load-buffer", "paste-buffer"], id="paste_and_delete"),
    ],
)
def test_paste_when_failed(outcomes: dict[str, int | Exception], called: list[str]) -> None:
    """失敗したら残りを呼ばない（異常系）。"""
    # 準備
    tmux = PasteTmux(outcomes)
    # 実行
    with pytest.raises(ApiError, match=called[-1]) as caught:
        sessions._paste(tmux, "%3", "本文")
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "launch")
    assert tmux.names() == ["copy-mode", *called, "delete-buffer"]
    assert len(tmux.buffers()) == 1


class SharedBufferTmux:
    """名前ごとの中身を保持し、2 つの `load-buffer` が終わるまで `paste-buffer` を待たせる tmux の偽。"""

    def __init__(self) -> None:
        """バッファの中身と、ペインごとに貼った中身を持つ。"""
        self.loaded = threading.Barrier(2, timeout=10)
        self.buffers: dict[str, bytes | None] = {}
        self.pasted: dict[str, bytes | None] = {}

    def run(self, args: list[str], stdin: bytes | None = None, timeout: float | None = None) -> tuple[int, str]:
        """読み込みと貼り付けを、名前の付いたバッファで行う。"""
        del timeout
        if args[0] == "load-buffer":
            self.buffers[args[2]] = stdin
        if args[0] == "paste-buffer":
            self.loaded.wait()
            self.pasted[args[-1]] = self.buffers[args[args.index("-b") + 1]]
        return 0, ""


def test_paste_when_concurrent() -> None:
    """同時の貼り付けでも、それぞれの文字列を貼る（正常系）。"""
    # 準備
    tmux = SharedBufferTmux()
    pastes = [
        threading.Thread(target=sessions._paste, args=(tmux, pane, text))
        for pane, text in (("%3", "/exit"), ("%5", FIRST_MESSAGE))
    ]
    # 実行
    for thread in pastes:
        thread.start()
    for thread in pastes:
        thread.join(timeout=10)
    # 検証
    assert tmux.pasted == {"%3": b"/exit", "%5": FIRST_MESSAGE.encode()}


# 起動元と異なる Claude Code のプロセスの PID
CHILD_PID = 5151


@pytest.mark.parametrize(
    "event",
    [
        pytest.param({"event": "session_start", "source": "startup"}, id="session_start"),
        pytest.param({"event": "session_end", "reason": "other"}, id="session_end"),
        pytest.param({"event": "prompt_submit"}, id="prompt_submit"),
        pytest.param({"event": "stop"}, id="stop"),
        pytest.param({"event": "stop_failure", "error": "rate_limit"}, id="stop_failure"),
        pytest.param({"event": "interrupt", "source": "user", "prompt_id": "p9"}, id="interrupt"),
    ],
)
def test_record_event_when_child_claude(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    stopped_notices: list[tuple[str, str]],
    caplog: pytest.LogCaptureFixture,
    event: dict[str, object],
) -> None:
    """子の Claude の出来事は、どの状態も変えずに記録する処理を終える（正常系）。"""
    # 準備
    _write_session(ctx)
    _write_input_record(ctx, delivered=False)
    ctx.input_targets.responses.input_confirmed(SESSION_ID, "notice")
    before = (_session(ctx), _input_record(ctx))
    started: list[object] = []
    monkeypatch.setattr(sessions, "_start_thread", started.append)
    monkeypatch.setattr(sessions, "_is_child_claude", ignoring_args(lambda: True), raising=False)
    body = {**event, "claude_session_id": "c9", "pid": CHILD_PID, "pid_started_at": "777", "pane": "%9"}
    # 実行
    with caplog.at_level(logging.INFO):
        outcome = sessions.record_event(SESSION_ID, body, ctx)
    # 検証
    assert outcome.outcome == "child_claude"
    assert (_session(ctx), _input_record(ctx)) == before
    assert _observe(ctx) == "responding"
    assert started == []
    assert stopped_notices == []
    ignored = [record for record in caplog.records if "child_claude_ignored" in record.getMessage()]
    assert [
        (getattr(record, "event", None), getattr(record, "registered_pid", None), getattr(record, "pid", None))
        for record in ignored
    ] == [(event["event"], 4242, 5151)]
    # 記録のファイルへ書き込む行は extra を含まないため、行の中の値も確認する
    assert [record.getMessage() for record in ignored] == [
        f"mindstella.session.child_claude_ignored event={event['event']} registered_pid=4242 pid=5151"
    ]


def test_record_event_when_child_claude_started_while_idle(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """子の Claude の起動では、応答の始まりを待ち始めない（正常系）。"""
    # 準備
    _write_session(ctx)
    monkeypatch.setattr(sessions, "_is_child_claude", ignoring_args(lambda: True), raising=False)
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "session_start", "claude_session_id": "c9", "source": "startup"}, ctx
    )
    # 検証
    assert _observe(ctx) == "idle"


def test_record_event_when_registration_changed(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """判定の後に登録が変わった場合は、書き換えずに判定からやり直す（正常系）。"""
    # 準備（1 回目の判定の間に、再起動が登録を空にする）
    _write_session(ctx)
    outcomes = [False, True]
    judged: list[int | None] = []

    def _judge(
        _ctx: object, _workspace_id: str, current: SessionState, _event: dict[str, object]
    ) -> bool:
        """判定で参照した PID を記録し、登録を空にしてから、決めた結果を返却する。"""
        judged.append(current.pid)
        _write_session(ctx, status="restarting", claude_session_id=None, pid=None, pid_started_at=None)
        return outcomes.pop(0)

    monkeypatch.setattr(sessions, "_is_child_claude", _judge, raising=False)
    event: dict[str, object] = {
        "event": "session_start",
        "claude_session_id": "c9",
        "source": "startup",
        "pid": CHILD_PID,
        "pid_started_at": "777",
    }
    # 実行
    outcome = sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert outcome.outcome == "child_claude"
    assert judged == [PID, None]
    current = _session(ctx)
    assert (current.claude_session_id, current.pid) == (None, None)
    assert _observe(ctx) == "idle"


@pytest.mark.parametrize(
    ("registered", "event", "running_since", "expected"),
    [
        pytest.param({}, {"pid": CHILD_PID, "pid_started_at": "777"}, PID_STARTED_AT, True, id="other_pid"),
        pytest.param({}, {"pid": PID, "pid_started_at": "777"}, PID_STARTED_AT, True, id="other_start"),
        pytest.param({}, {"pid": PID, "pid_started_at": PID_STARTED_AT}, PID_STARTED_AT, False, id="same"),
        pytest.param({}, {"pid": CHILD_PID, "pid_started_at": "777"}, None, False, id="registered_ended"),
        pytest.param({}, {"pid": CHILD_PID, "pid_started_at": "777"}, "999", False, id="registered_reused"),
        pytest.param(
            {"pid": None, "pid_started_at": None},
            {"pid": CHILD_PID, "pid_started_at": "777"},
            PID_STARTED_AT,
            False,
            id="registered_without_pid",
        ),
        pytest.param({}, {"pid_started_at": "777"}, PID_STARTED_AT, False, id="event_without_pid"),
        pytest.param({}, {"pid": CHILD_PID}, PID_STARTED_AT, False, id="event_without_start"),
    ],
)
def test_is_child_claude(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    registered: dict[str, object],
    event: dict[str, object],
    running_since: str | None,
    *,
    expected: bool,
) -> None:
    """登録済みのプロセスが動作中で、送信元の組が異なる場合のみ真（正常系）。"""
    # 準備
    _write_session(ctx, **registered)
    monkeypatch.setattr(ctx.proc, "started_at", ignoring_args(lambda: running_since))
    # 実行
    result = sessions._is_child_claude(ctx, WORKSPACE_ID, _session(ctx), event)
    # 検証
    assert result is expected
    assert ctx.tmux.calls == []


@pytest.mark.parametrize(
    ("event", "pane_id", "error", "expected", "warnings"),
    [
        pytest.param({"pane": "%3"}, (0, "%3"), None, False, [], id="same_pane"),
        pytest.param({"pane": "%9"}, (0, "%3"), None, True, [], id="other_pane"),
        pytest.param({}, (0, "%3"), None, True, [], id="event_without_pane"),
        pytest.param({"pane": "%3"}, (1, ""), None, True, [], id="no_tmux_session"),
        pytest.param({"pane": "%3"}, (0, ""), None, True, [], id="blank"),
        pytest.param(
            {"pane": "%9"}, (0, "%3"), subprocess.TimeoutExpired("tmux", 5.0), False, ["TimeoutExpired"], id="timeout"
        ),
        pytest.param({"pane": "%9"}, (0, "%3"), OSError("tmux"), False, ["OSError"], id="os_error"),
    ],
)
def test_is_child_claude_when_registration_pending(
    ctx: SessionsContext,
    caplog: pytest.LogCaptureFixture,
    event: dict[str, object],
    pane_id: tuple[int, str],
    error: Exception | None,
    warnings: list[str],
    *,
    expected: bool,
) -> None:
    """登録を待つ間は、今のペインの出来事のみを起動元とみなす（正常系）。"""
    # 準備
    _write_session(ctx, claude_session_id=None, pid=None, pid_started_at=None)
    ctx.tmux.pane_id = pane_id
    ctx.tmux.pane_id_error = error
    # 実行
    with caplog.at_level(logging.WARNING):
        result = sessions._is_child_claude(
            ctx, WORKSPACE_ID, _session(ctx), {**event, "pid": CHILD_PID, "pid_started_at": "777"}
        )
    # 検証
    assert result is expected
    assert ctx.tmux.calls == [["display-message", "-p", "-t", f"={WORKSPACE_ID}:", "#{pane_id}"]]
    assert [
        getattr(record, "error_type", None)
        for record in caplog.records
        if record.getMessage() == "mindstella.session.pane_check_failed"
    ] == warnings


# 待っている作業の無い stop の出来事と、終了を止めて伝える内容
STOP_EVENT: dict[str, object] = {
    "event": "stop",
    "claude_session_id": "c1",
    "stop_hook_active": False,
    "background_tasks": [],
    "session_crons": [],
}
STOP_BLOCK = StopBlock(reason="取り込んでいないコメントが 2 件あります。", comments=2, choices=1)


def _record_response_commits(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
    """応答の終わりのまとめの代わりに、資料の自動の完成を判定するかを記録する。"""
    judged: list[bool] = []

    def _commit(_ctx: object, _workspace_id: str, _reason: str, *, complete_docs: bool = False) -> None:
        """判定するかを記録する。"""
        judged.append(complete_docs)

    monkeypatch.setattr(sessions, "_start_thread", _run_now)
    monkeypatch.setattr(sessions, "_commit_pending", _commit)
    return judged


def _response(ctx: SessionsContext) -> ResponseRecord | None:
    """今の応答の記録を返却する。"""
    return response_records.read_response_record(ctx.state_root, WORKSPACE_ID, _session(ctx))


@pytest.mark.parametrize(
    ("responding", "while_judging", "reason", "last_end", "commits", "logs"),
    [
        pytest.param(True, {}, STOP_BLOCK.reason, None, [], [(2, 1)], id="responding"),
        pytest.param(False, {}, STOP_BLOCK.reason, None, [], [(2, 1)], id="queued"),
        pytest.param(
            True, {"close_pending": True}, None, LastEnd(type="stop", error=None), [True], [], id="close_pending"
        ),
    ],
)
def test_record_event_when_stop_blocked(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    while_judging: dict[str, object],
    reason: str | None,
    last_end: LastEnd | None,
    commits: list[bool],
    logs: list[tuple[int, int]],
    *,
    responding: bool,
) -> None:
    """止めた stop は、応答の途中のまま何も確定しない（正常系）。"""
    # 準備
    _write_session(ctx, responding=responding)
    _write_input_record(ctx)
    judged = _record_response_commits(monkeypatch)

    def _find(_folder: Path, _record: InputRecord | None) -> StopBlock:
        """判定の間に状態を変えてから、止める内容を返却する。"""
        state.update_session(
            ctx.state_root,
            WORKSPACE_ID,
            lambda current: None if current is None else current.replace(**while_judging),
        )
        return STOP_BLOCK

    monkeypatch.setattr(stop_guard, "find_block_reason", _find)
    # 実行
    with caplog.at_level(logging.INFO):
        result = sessions.record_event(SESSION_ID, STOP_EVENT, ctx)
    # 検証
    assert (result.outcome, result.block_reason) == ("recorded", reason)
    assert _session(ctx).responding is (reason is not None)
    assert [item.last_end for item in [_response(ctx)] if item is not None] == [
        end for end in [last_end] if end is not None
    ]
    assert judged == commits
    assert [
        (getattr(record, "comments", None), getattr(record, "choices", None))
        for record in caplog.records
        if record.getMessage() == "mindstella.session.stop_blocked"
    ] == logs


def test_record_event_when_stop_check_failed(
    ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """止める判定に失敗しても、応答の終了を記録する（異常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    _write_input_record(ctx)
    judged = _record_response_commits(monkeypatch)

    def _fail(_folder: Path, _record: InputRecord | None) -> StopBlock | None:
        """取り込んでいない送信を参照できない。"""
        raise SchemaMismatchError(["threads.yaml: YAML として読めません"])

    monkeypatch.setattr(stop_guard, "find_block_reason", _fail)
    # 実行
    result = sessions.record_event(SESSION_ID, STOP_EVENT, ctx)
    # 検証
    assert (result.outcome, result.block_reason) == ("recorded", None)
    assert _session(ctx).responding is False
    record = _response(ctx)
    assert record is not None
    assert record.last_end == LastEnd(type="stop", error=None)
    assert judged == [True]
    warnings = [
        item for item in caplog.records if item.getMessage() == "mindstella.session.stop_check_failed"
    ]
    assert [item.levelno for item in warnings] == [logging.WARNING]


def test_record_event_writes_response(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """応答の記録を session.json より先に書き込む（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    judged = _record_response_commits(monkeypatch)
    write = response_records.write_response_record
    seen: list[bool] = []

    def _write(root: Path, workspace_id: str, record: ResponseRecord | None) -> None:
        """書き込む時点の、session.json の応答の途中かを記録して、本物を呼ぶ。"""
        seen.append(_session(ctx).responding)
        write(root, workspace_id, record)

    monkeypatch.setattr(response_records, "write_response_record", _write)
    event = {**STOP_EVENT, "background_tasks": [{"id": "t1", "type": "subagent", "description": "調査"}]}
    # 実行
    sessions.record_event(SESSION_ID, event, ctx)
    # 検証
    assert seen == [True]
    assert _session(ctx).responding is False
    record = _response(ctx)
    assert record is not None
    assert [task.name for task in record.background_tasks] == ["調査"]
    assert judged == [False]


@pytest.mark.parametrize(
    ("body", "delivered"),
    [
        pytest.param({"finished_task_id": "t1", "prompt_head": "<task-notification>"}, False, id="finished"),
        pytest.param({"prompt_head": "確認する"}, False, id="cron"),
        pytest.param({"prompt_head": "[mindstella] コメントが 1 件届きました"}, True, id="notice"),
    ],
)
def test_record_event_when_started_by_waiting(
    ctx: SessionsContext, body: dict[str, object], *, delivered: bool
) -> None:
    """待っている作業による応答の始まりは、通知の到達とみなさない（正常系）。"""
    # 準備
    _write_session(ctx)
    _write_response(ctx, tasks=(TASK,), crons=(CRON,))
    _write_input_record(ctx, delivered=False)
    input_records.update_input_record(
        ctx.state_root,
        WORKSPACE_ID,
        _session(ctx),
        lambda record: None if record is None else replace(record, notified=frozenset({"unidentified", "draft"})),
    )
    ctx.input_targets.responses.input_confirmed(SESSION_ID, "notice")
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "prompt_submit", "claude_session_id": "c1", **body}, ctx
    )
    # 検証
    record = _input_record(ctx)
    assert record is not None
    assert (record.last_input.delivered, record.notified) == (delivered, frozenset({"draft"}))
    assert _session(ctx).responding is True


# 待っている作業の、画面への応答
SHOWN_TASKS: list[object] = [{"id": "t1", "name": "調査", "started_at": "2026-12-29T11:14:00+00:00"}]
SHOWN_CRONS: list[object] = [
    {"id": "k1", "prompt": "確認する", "schedule": "45 11 * * *", "next_at": "2026-12-29T11:45:00+00:00"}
]

NOT_SHOWN: tuple[list[object], list[object], bool] = ([], [], False)


@pytest.mark.parametrize(
    ("session", "recorded_session", "expected"),
    [
        pytest.param({}, SESSION_ID, (SHOWN_TASKS, SHOWN_CRONS, True), id="waiting"),
        pytest.param({"responding": True}, SESSION_ID, NOT_SHOWN, id="responding"),
        pytest.param({"status": "restarting"}, SESSION_ID, NOT_SHOWN, id="restarting"),
        pytest.param({}, "S-ffffffffffff", NOT_SHOWN, id="other_session"),
    ],
)
def test_screen_session_status_when_waiting(
    folder: Path,
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    session: dict[str, object],
    recorded_session: str,
    expected: tuple[list[object], list[object], bool],
) -> None:
    """応答が終わっている場合のみ、待っている作業と確認できないことを返却する（正常系）。"""
    # 準備
    _write_session(ctx, **session)
    _write_response(ctx, session=recorded_session, tasks=(TASK,), crons=(CRON,))
    state.update_input_watch(
        ctx.state_root,
        WORKSPACE_ID,
        lambda _data: {
            "session": recorded_session,
            "last_input": {
                "claude_session_id": "c1",
                "sends": [],
                "newlines": 0,
                "delivered": True,
                "prompt_id": "p1",
            },
            "last_interrupt": None,
            "notifications": [{"reason": "unidentified"}],
        },
    )
    monkeypatch.setattr(threads, "status_counts", ignoring_args(lambda: (0, 0, None)))
    monkeypatch.setattr(sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row))
    # 実行
    body = sessions.screen_session_status(WORKSPACE_ID, ctx, folder)
    # 検証
    assert (body["background_tasks"], body["session_crons"], body["unidentified"]) == expected


def _write_first_message(
    ctx: SessionsContext, status: FirstMessageStatus, prompt_id: str | None = None
) -> None:
    """起動メッセージの状況を書き込む。"""
    record = FirstMessageRecord(
        session=SESSION_ID, status=status, prompt_id=prompt_id, input_failed_notified=False
    )
    first_message_records.update_first_message_record(
        ctx.state_root, WORKSPACE_ID, _session(ctx), lambda _record: record
    )


def _first_message(ctx: SessionsContext) -> tuple[str, str | None] | None:
    """今の起動メッセージの状況と、応答の ID を返却する。"""
    record = first_message_records.read_first_message_record(
        ctx.state_root, WORKSPACE_ID, _session(ctx)
    )
    return None if record is None else (record.status, record.prompt_id)


def test_create_session_when_first_message_recorded(
    ctx: SessionsContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """起動メッセージを貼る前に、届いていないことを記録する（正常系）。"""
    # 準備
    _register_on_sleep(ctx, clock)
    observed: list[tuple[str, str | None] | None] = []
    monkeypatch.setattr(
        sessions, "_paste", ignoring_args(lambda: observed.append(_first_message(ctx)))
    )
    # 実行
    sessions.create_session(WORKSPACE_ID, None, ctx)
    # 検証
    assert observed == [("pending", None)]


def test_restart_session_when_first_message_interrupted(
    restart_ctx: SessionsContext,
    clock: FakeClock,
    monkeypatch: pytest.MonkeyPatch,
    fixed_prompt_hash: None,
) -> None:
    """再起動で、前の起動の記録を置き換える（正常系）。"""
    # 準備
    ctx = restart_ctx
    _write_session(ctx)
    _write_first_message(ctx, "interrupted", "p1")
    ctx.proc.exit_on_paste = False
    _register_new_on_sleep(ctx, clock, "c2")
    monkeypatch.setattr(sessions, "_paste", _observing_paste(ctx, [], []))
    # 実行
    sessions.restart_session(WORKSPACE_ID, SESSION_ID, "api", ctx, force=False)
    # 検証
    assert _first_message(ctx) == ("pending", None)


# 取り込んでいない送信
UNTAKEN = (CommentSend(id="TH-9-1"),)


@pytest.fixture
def untaken(ctx: SessionsContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """取り込んでいない送信が 1 件ある、起動中の MindStella のセッションにする。"""
    _write_session(ctx)
    monkeypatch.setattr(sessions.project_index, "find_workspace_row", ignoring_args(lambda: ctx.row))
    monkeypatch.setattr(input_records, "pending_sends", ignoring_args(lambda: UNTAKEN))
    monkeypatch.setattr(sessions, "_start_thread", ignoring_args(lambda: None))


@pytest.mark.parametrize(
    ("status", "event", "expected", "is_recorded"),
    [
        pytest.param(
            "pending",
            {"event": "prompt_submit", "prompt_head": FIRST_MESSAGE, "prompt_id": "p1"},
            ("delivered", "p1"),
            True,
            id="delivered",
        ),
        pytest.param(
            "delivered",
            {"event": "interrupt", "source": "user", "prompt_id": "p0"},
            ("interrupted", "p0"),
            True,
            id="interrupted",
        ),
        pytest.param(
            "pending",
            {"event": "prompt_submit", "prompt_head": "別の文", "prompt_id": "p1"},
            ("pending", "p0"),
            False,
            id="other_text",
        ),
        pytest.param(
            "delivered",
            {"event": "interrupt", "source": "user", "prompt_id": "p9"},
            ("delivered", "p0"),
            False,
            id="other_response",
        ),
    ],
)
def test_record_event_when_first_message(
    ctx: SessionsContext,
    untaken: None,
    status: FirstMessageStatus,
    event: dict[str, object],
    expected: tuple[str, str],
    *,
    is_recorded: bool,
) -> None:
    """起動メッセージの応答の出来事で、状況と今の送信を記録する（正常系）。"""
    # 準備
    _write_first_message(ctx, status, "p0")
    # 実行
    sessions.record_event(SESSION_ID, {"claude_session_id": "c1", **event}, ctx)
    # 検証
    assert _first_message(ctx) == expected
    record = _input_record(ctx)
    assert (record is not None) is is_recorded
    recorded = [(item.last_input.sends, item.last_input.delivered) for item in [record] if item]
    assert recorded == [(UNTAKEN, False)] * is_recorded


@pytest.mark.parametrize(
    ("sends", "expected"),
    [
        pytest.param(UNTAKEN, (UNTAKEN, False), id="new"),
        pytest.param((CommentSend(id="TH-1-1"),), ((CommentSend(id="TH-1-1"),), True), id="same"),
    ],
)
def test_record_event_when_first_message_with_record(
    ctx: SessionsContext,
    untaken: None,
    monkeypatch: pytest.MonkeyPatch,
    sends: tuple[CommentSend, ...],
    expected: tuple[tuple[CommentSend, ...], bool],
) -> None:
    """前の記録に無い送信がある場合のみ、入力の状況を初期化する（正常系）。"""
    # 準備
    _write_input_record(ctx)
    _write_first_message(ctx, "pending")
    monkeypatch.setattr(input_records, "pending_sends", ignoring_args(lambda: sends))
    # 実行
    sessions.record_event(
        SESSION_ID,
        {"event": "prompt_submit", "claude_session_id": "c1", "prompt_head": FIRST_MESSAGE, "prompt_id": "p1"},
        ctx,
    )
    # 検証
    record = _input_record(ctx)
    assert record is not None
    assert (record.last_input.sends, record.last_input.delivered) == expected


def test_record_event_when_first_message_without_sends(
    ctx: SessionsContext, untaken: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """送信が無ければ、入力の状況を作らない（正常系）。"""
    # 準備
    _write_first_message(ctx, "pending")
    monkeypatch.setattr(input_records, "pending_sends", ignoring_args(lambda: ()))
    # 実行
    sessions.record_event(
        SESSION_ID,
        {"event": "prompt_submit", "claude_session_id": "c1", "prompt_head": FIRST_MESSAGE, "prompt_id": "p1"},
        ctx,
    )
    # 検証
    assert _first_message(ctx) == ("delivered", "p1")
    assert _input_record(ctx) is None


def test_record_event_when_first_message_sends_unreadable(
    ctx: SessionsContext,
    untaken: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """送信を参照できなくても、届いたことを記録する（異常系）。"""
    # 準備
    _write_first_message(ctx, "pending")

    def _raise(_folder: Path) -> None:
        """記録を参照できない。"""
        raise SchemaMismatchError(["threads.yaml: 壊れている"])

    monkeypatch.setattr(input_records, "pending_sends", _raise)
    # 実行
    result = sessions.record_event(
        SESSION_ID,
        {"event": "prompt_submit", "claude_session_id": "c1", "prompt_head": FIRST_MESSAGE, "prompt_id": "p1"},
        ctx,
    )
    # 検証
    assert result.outcome == "recorded"
    assert _first_message(ctx) == ("delivered", "p1")
    assert _input_record(ctx) is None
    assert "mindstella.session.sends_read_failed" in caplog.text


def test_record_event_when_work_started(ctx: SessionsContext) -> None:
    """応答の始まりで今の作業を記録し、応答の途中の入力では変更せず、終了で取り除く（正常系）。"""
    # 準備
    _write_session(ctx)
    submit: dict[str, object] = {"event": "prompt_submit", "claude_session_id": "c1"}
    # 実行
    sessions.record_event(SESSION_ID, submit, ctx)
    started = response_records.read_response_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    sessions.record_event(SESSION_ID, submit, ctx)
    taken = response_records.read_response_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    sessions.record_event(
        SESSION_ID,
        {"event": "stop", "claude_session_id": "c1", "background_tasks": [], "session_crons": []},
        ctx,
    )
    ended = response_records.read_response_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    # 検証
    assert started is not None
    assert started.current_work is not None
    assert taken == started
    assert ended is not None
    assert ended.current_work is None


@pytest.mark.parametrize(
    ("tasks", "expected"),
    [
        pytest.param((), None, id="finished"),
        pytest.param((TASK,), CurrentWork(started_at="2026-12-29T11:10:00+00:00"), id="waiting"),
    ],
)
def test_check_response_when_end_missed_with_work(
    ctx: SessionsContext, tasks: tuple[BackgroundTask, ...], expected: CurrentWork | None
) -> None:
    """終わりのフックが届かなかった場合も、待っている作業が無ければ、今の作業を取り除く（正常系）。"""
    # 準備
    _write_session(ctx, responding=True)
    response_records.write_response_record(
        ctx.state_root,
        WORKSPACE_ID,
        ResponseRecord(
            session=SESSION_ID,
            last_end=None,
            background_tasks=tasks,
            session_crons=(),
            current_work=CurrentWork(started_at="2026-12-29T11:10:00+00:00"),
        ),
    )
    now = [0.0]
    ctx.input_targets.responses = ResponseTracker(stall_timeout=70.0, clock=lambda: now[0])
    sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    now[0] = 71.0
    # 実行
    sessions.check_response(ctx, WORKSPACE_ID, _session(ctx))
    # 検証
    record = response_records.read_response_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    assert record is not None
    assert record.current_work == expected


# 途切れた作業の開始日時
INTERRUPTED_WORK = CurrentWork(started_at="2026-12-29T11:10:00+00:00")


def _write_failure(ctx: SessionsContext, end: LastEnd | None, count: int | None) -> None:
    """最後の応答の終わり方と今の作業と、再開の回数（None なら記録なし）を書き込む。"""
    response_records.write_response_record(
        ctx.state_root,
        WORKSPACE_ID,
        ResponseRecord(
            session=SESSION_ID, last_end=end, background_tasks=(), session_crons=(), current_work=INTERRUPTED_WORK
        ),
    )
    response_failure_records.write_response_failure_record(
        ctx.state_root,
        WORKSPACE_ID,
        None
        if count is None
        else ResponseFailureRecord(
            session=SESSION_ID, claude_session_id="c1", resume_count=count, notices=frozenset()
        ),
    )


# `server_error` で終わった応答
SERVER_ERROR = LastEnd(type="stop_failure", error="server_error")


@pytest.mark.parametrize(
    ("responding", "before", "count", "event", "expected_count", "keeps_work"),
    [
        pytest.param(True, None, None, {"event": "stop_failure", "error": "server_error"}, 0, True, id="failed"),
        pytest.param(True, None, 5, {"event": "stop_failure", "error": "server_error"}, 5, False, id="exhausted"),
        pytest.param(True, None, None, {"event": "stop_failure", "error": "unknown"}, 0, False, id="other_error"),
        pytest.param(False, SERVER_ERROR, 1, {"event": "session_start", "source": "clear"}, 1, False, id="clear"),
        pytest.param(False, SERVER_ERROR, 1, {"event": "session_start", "source": "compact"}, 1, True, id="compact"),
        pytest.param(
            True,
            None,
            1,
            {"event": "stop", "background_tasks": [], "session_crons": []},
            None,
            False,
            id="stop",
        ),
    ],
)
def test_record_event_when_response_failed(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    before: LastEnd | None,
    count: int | None,
    event: dict[str, object],
    expected_count: int | None,
    *,
    responding: bool,
    keeps_work: bool,
) -> None:
    """再開の回数を記録し、再開を待つ間は今の作業を維持する（正常系）。"""
    # 準備
    _write_session(ctx, responding=responding)
    _write_failure(ctx, before, count)
    monkeypatch.setattr(sessions, "_start_thread", ignoring_args(lambda: None))
    # 実行
    sessions.record_event(SESSION_ID, {"claude_session_id": "c1", **event}, ctx)
    # 検証
    record = response_failure_records.read_response_failure_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    assert (None if record is None else record.resume_count) == expected_count
    response = _response(ctx)
    assert response is not None
    assert response.current_work == {True: INTERRUPTED_WORK, False: None}[keeps_work]


@pytest.mark.parametrize(
    ("prompt_head", "expected_count", "keeps_work"),
    [
        pytest.param("resume", 2, True, id="resumed"),
        pytest.param("user", None, False, id="user_input"),
    ],
)
def test_record_event_when_resumed(
    ctx: SessionsContext, prompt_head: str, expected_count: int | None, *, keeps_work: bool
) -> None:
    """再開の文では回数を加えて今の作業を維持し、利用者の入力では始め直す（正常系）。"""
    # 準備
    _write_session(ctx)
    _write_failure(ctx, SERVER_ERROR, 1)
    head = {"resume": api_error_policy.resume_message(), "user": "再開"}[prompt_head]
    # 実行
    sessions.record_event(
        SESSION_ID, {"event": "prompt_submit", "claude_session_id": "c1", "prompt_head": head}, ctx
    )
    # 検証
    record = response_failure_records.read_response_failure_record(ctx.state_root, WORKSPACE_ID, _session(ctx))
    assert (None if record is None else record.resume_count) == expected_count
    response = _response(ctx)
    assert response is not None
    assert (response.current_work == INTERRUPTED_WORK) is keeps_work


def test_commit_pending_when_run_write(
    ctx: SessionsContext,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめる処理を、鍵を取って呼ぶ関数に引き渡す（正常系）。"""
    # 準備
    root = _workspace_with_unpublished_reply(
        make_workspace, make_item, make_post, make_thread, write_threads, "[D-1]"
    )
    _point_row(ctx, root, monkeypatch)
    committed: list[str] = []
    runs: list[tuple[Path, list[str]]] = []
    ctx.commit_records = ignoring_args(lambda: committed.append("commit"))

    def _run_write(target: Path, write: Callable[[], None]) -> None:
        """呼ぶ前のまとめた回数を記録し、処理を 2 回呼ぶ。"""
        runs.append((target, list(committed)))
        write()
        write()

    monkeypatch.setattr(ctx, "run_write", _run_write)
    # 実行
    sessions._commit_pending(ctx, WORKSPACE_ID, "response_end")
    # 検証
    assert runs == [(root, [])]
    assert committed == ["commit", "commit"]
