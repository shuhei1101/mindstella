"""mcp_reconnect.py（MindStella のセッションの MCP の再接続）の単体テスト。"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from typing import TYPE_CHECKING

import pytest
import yaml

from context_fixtures import FakeContext
from mindstella.features.sessions.claude_input import mcp_reconnect
from mindstella.integrations.claude_code.claude_pane import InputTarget, transcript_dirs
from mindstella.shared import state
from mindstella.shared.errors import ApiError
from mindstella.shared.inject_session import process_started_at
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

# テストのワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-ws-3f2a9c"
SESSION = "S-0123456789ab"

# 対象のペインとソケット
PANE = "%3"
SOCKET = "/s"

# 入力欄の枠線と、空の入力欄
BORDER = "─" * 40
EMPTY_INPUT = "❯\xa0"

# 再接続の結果の文言
RECONNECTED = "Reconnected 1 of 1 MCP server"
NOT_RECONNECTED = "Reconnected 0 of 1 MCP server (1 still n…"
NOT_NEEDED = "No MCP servers need reconnecting"

# 管理画面（詳細と一覧）
PANEL_BORDER = "▔" * 40
DETAIL_PANEL = f"0 2 0\n会話\n{PANEL_BORDER}\n  pa\n  MCP server\n  ❯ Reconnect"
LIST_PANEL = f"0 2 0\n会話\n{PANEL_BORDER}\n  MCP servers\n  ❯ ✘ pa"

# 選択を求める画面
SELECTION = f"0 2 0\n{BORDER}\n Do you want to proceed?\n ❯ 1. Yes"


def _input_screen(*, notice: str = "", typed: str = EMPTY_INPUT, in_mode: int = 0) -> str:
    """入力欄を持つ画面の、状態の行と描画を作る。"""
    return f"1 3 {in_mode}\n会話\n          {notice}\n{BORDER}\n{typed}\n{BORDER}\n  状態"


class _Time:
    """待つと待った分だけ進む偽の時計。待つたびに `on_sleep` を呼ぶ。"""

    def __init__(self, on_sleep: Callable[[], object] | None = None) -> None:
        """時刻を 0 から始める。"""
        self.now = 0.0
        self._on_sleep = on_sleep

    def clock(self) -> float:
        """今の時刻を返却する。"""
        return self.now

    def sleep(self, seconds: float) -> None:
        """待たずに時刻を進める。"""
        self.now += seconds
        if self._on_sleep is not None:
            self._on_sleep()


class _Tmux:
    """画面を順に返却し、送信されたキーを記録する偽の tmux。最後の画面は繰り返し返却する。"""

    def __init__(self, *screens: str, error: Exception | None = None, code: int = 0) -> None:
        """参照されるたびに返却する画面と、返却する失敗を受け取る。"""
        self.calls: list[list[str]] = []
        self._screens = list(screens)
        self._error = error
        self._code = code

    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """引数を記録し、画面の参照には次の画面を返却する。"""
        del stdin, timeout
        self.calls.append(args)
        if self._error is not None:
            raise self._error
        if "capture-pane" not in args:
            return self._code, ""
        screen = self._screens.pop(0) if len(self._screens) > 1 else (self._screens or [""])[0]
        return self._code, screen

    def show(self, *screens: str) -> None:
        """これから返却する画面を置き換える。"""
        self._screens = list(screens)

    def count(self, word: str) -> int:
        """word を引数に持つ呼び出しの数を返却する。"""
        return sum(1 for args in self.calls if word in args)


class _Run:
    """生存の確認に今のプロセスを返却し、貼り付けのコマンドを記録する偽の `subprocess.run`。"""

    def __init__(
        self,
        *,
        outcomes: dict[str, int | Exception] | None = None,
        on_enter: Callable[[], object] | None = None,
    ) -> None:
        """tmux のサブコマンドごとの結果と、Enter を受けたときに動かす処理を受け取る。"""
        self.pasted: list[object] = []
        self.subcommands: list[str] = []
        self._outcomes = outcomes or {}
        self._on_enter = on_enter

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[object]:
        """コマンドを記録し、決めた結果を返却する。"""
        name = command[3]
        self.subcommands.append(name)
        outcome = self._outcomes.get(name, 0)
        if isinstance(outcome, Exception):
            raise outcome
        if name == "load-buffer":
            self.pasted.append(kwargs.get("input"))
        if name == "send-keys" and outcome == 0 and self._on_enter is not None:
            self._on_enter()
        return subprocess.CompletedProcess(args=command, returncode=outcome, stdout=f"{os.getpid()}\n")


def _write_session(root: Path, **values: object) -> None:
    """今のプロセスを Claude Code とみなす、起動中の `session.json` と ID の一覧を書き込む。"""
    written = SessionState(
        session=SESSION,
        status="running",
        pane=PANE,
        socket=SOCKET,
        pid=os.getpid(),
        pid_started_at=process_started_at(os.getpid()),
        started_at="2026-12-26T00:00:00+00:00",
    ).replace(**values)
    state.add_id(root, WORKSPACE)
    state.update_session(root, WORKSPACE, lambda _current: written)


def _context(tmp_path: Path, tmux: _Tmux, **values: object) -> FakeContext:
    """起動中の MindStella のセッションと、端末の設定のファイルの行を持つ文脈を作る。"""
    root = tmp_path / "state"
    _write_session(root, **values)
    settings = tmp_path / "settings.yaml"
    config = tmp_path / "ws" / ".mindstella" / "project-index.yaml"
    settings.write_text(yaml.safe_dump({"sources": [{"id": WORKSPACE, "config": [str(config)]}]}), encoding="utf-8")
    return FakeContext(state_root=root, settings_file=settings, tmux=tmux)


def _target(tmp_path: Path) -> InputTarget:
    """今のプロセスを Claude Code とみなす対象を作る。"""
    return InputTarget(
        socket=SOCKET,
        pane=PANE,
        config_dir=tmp_path / "cfg",
        cwd=tmp_path / "ws",
        claude_pid=os.getpid(),
        claude_started_at=process_started_at(os.getpid()) or "",
    )


def _output_line(text: str) -> str:
    """コマンドの出力を持つ、会話の記録の 1 行を作る。"""
    content = f"<local-command-stdout>{text}</local-command-stdout>"
    return json.dumps({"type": "user", "message": {"role": "user", "content": content}}, ensure_ascii=False) + "\n"


def test_reconnect_mcp(tmp_path: Path) -> None:
    """入力して結果を返却する（正常系）。"""
    # 準備
    tmux = _Tmux(_input_screen())
    run = _Run(on_enter=lambda: tmux.show(_input_screen(notice=RECONNECTED)))
    time = _Time()
    # 実行
    result = mcp_reconnect.reconnect_mcp(
        WORKSPACE, SESSION, _context(tmp_path, tmux), run=run, clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert result == {
        "session": SESSION,
        "result": "reconnected",
        "reconnected": 1,
        "total": 1,
        "line": RECONNECTED,
        "hint": None,
    }
    assert run.pasted == [b"/mcp reconnect all"]


@pytest.mark.parametrize(
    ("notice", "expected", "hint"),
    [
        pytest.param(NOT_NEEDED, "not_needed", "時間をおいて", id="not_needed"),
        pytest.param(NOT_RECONNECTED, "failed", "サーバーの起動を確認", id="failed"),
        pytest.param("", "unconfirmed", "結果を確認できませんでした", id="unconfirmed"),
    ],
)
def test_reconnect_mcp_when_result_needs_hint(tmp_path: Path, notice: str, expected: str, hint: str) -> None:
    """結果ごとの案内を加える（正常系）。"""
    # 準備
    tmux = _Tmux(_input_screen())
    run = _Run(on_enter=lambda: tmux.show(_input_screen(notice=notice)))
    time = _Time()
    # 実行
    result = mcp_reconnect.reconnect_mcp(
        WORKSPACE,
        SESSION,
        _context(tmp_path, tmux),
        run=run,
        clock=time.clock,
        sleep=time.sleep,
    )
    # 検証
    assert result["result"] == expected
    assert hint in str(result["hint"])


def test_reconnect_mcp_when_previous_notice_shown(tmp_path: Path) -> None:
    """前の通知が消えてから入力する（正常系）。"""
    # 準備
    shown = _input_screen(notice=RECONNECTED)
    tmux = _Tmux(shown, shown, _input_screen())
    ctx = _context(tmp_path, tmux)
    run = _Run(on_enter=lambda: tmux.show(_input_screen(notice=NOT_RECONNECTED)))
    # 待つ間に、ペインの入力の鍵が空いているか
    held: list[bool] = []
    time = _Time(on_sleep=lambda: held.append(ctx.input_targets.pane_lock(SOCKET, PANE).locked()))
    # 実行
    result = mcp_reconnect.reconnect_mcp(
        WORKSPACE, SESSION, ctx, run=run, clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert (result["result"], result["reconnected"], result["total"]) == ("failed", 0, 1)
    assert held == [False, False]
    assert len(run.pasted) == 1


def test_reconnect_mcp_when_previous_notice_remains(tmp_path: Path) -> None:
    """前の通知が上限まで消えない（異常系）。"""
    # 準備
    ctx = _context(tmp_path, _Tmux(_input_screen(notice=RECONNECTED)))
    run = _Run()
    time = _Time()
    # 実行
    with pytest.raises(ApiError, match="通知が消えない") as raised:
        mcp_reconnect.reconnect_mcp(
            WORKSPACE, SESSION, ctx, run=run, clock=time.clock, sleep=time.sleep
        )
    # 検証
    assert (raised.value.status, raised.value.stage) == (409, "screen")
    assert run.pasted == []
    assert ctx.input_targets.reconnect_lock(SOCKET, PANE).locked() is False


def test_reconnect_mcp_when_reconnecting(tmp_path: Path) -> None:
    """再接続の途中は待たせない（異常系）。"""
    # 準備
    tmux = _Tmux(_input_screen())
    ctx = _context(tmp_path, tmux)
    run = _Run()
    lock = ctx.input_targets.reconnect_lock(SOCKET, PANE)
    # 実行
    with lock, pytest.raises(ApiError, match="再接続の途中") as raised:
        mcp_reconnect.reconnect_mcp(WORKSPACE, SESSION, ctx, run=run)
    # 検証
    assert (raised.value.status, raised.value.stage) == (409, "reconnecting")
    assert tmux.calls == []
    assert run.subcommands == []


@pytest.mark.parametrize(
    ("typed", "outcomes", "without_settings", "stage", "warnings"),
    [
        pytest.param(EMPTY_INPUT, {"paste-buffer": 1}, False, "paste", 1, id="paste"),
        pytest.param(EMPTY_INPUT, {}, True, "source", 1, id="source"),
        pytest.param("❯\xa0書きかけ", {}, False, "input_not_empty", 0, id="input_not_empty"),
    ],
)
def test_reconnect_mcp_when_failure_logged(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    typed: str,
    outcomes: dict[str, int | Exception],
    *,
    without_settings: bool,
    stage: str,
    warnings: int,
) -> None:
    """502 のみを記録して送出し直す（異常系）。"""
    # 準備
    ctx = _context(tmp_path, _Tmux(_input_screen(typed=typed)))
    ctx.settings_file = tmp_path / "missing.yaml" if without_settings else ctx.settings_file
    time = _Time()
    caplog.set_level(logging.INFO)
    # 実行
    with pytest.raises(ApiError) as raised:
        mcp_reconnect.reconnect_mcp(
            WORKSPACE, SESSION, ctx, run=_Run(outcomes=outcomes), clock=time.clock, sleep=time.sleep
        )
    # 検証
    records = [record for record in caplog.records if record.getMessage() == "mindstella.mcp_reconnect.failed"]
    assert raised.value.stage == stage
    assert len(records) == warnings
    assert all(
        (record.levelname, record.__dict__["workspace_id"], record.__dict__["session_id"], record.__dict__["stage"])
        == ("WARNING", WORKSPACE, SESSION, stage)
        and record.__dict__["reason"]
        for record in records
    )


def test_resolve_target(tmp_path: Path) -> None:
    """記録のペインとプロセスを対象にする（正常系）。"""
    # 準備
    ctx = _context(tmp_path, _Tmux())
    # 実行
    target = mcp_reconnect._resolve_target(WORKSPACE, SESSION, ctx)
    # 検証
    assert (target.socket, target.pane, target.claude_pid) == (SOCKET, PANE, os.getpid())
    assert target.cwd == tmp_path / "ws"


@pytest.mark.parametrize(
    ("workspace_id", "session_id", "values", "settings", "status", "stage", "extra"),
    [
        pytest.param("mindstella-x-0", SESSION, {}, None, 404, "workspace", {}, id="unknown_workspace"),
        pytest.param(WORKSPACE, "S-other", {}, None, 404, "session", {}, id="other_session"),
        pytest.param(
            WORKSPACE, SESSION, {"status": "stopped"}, None, 409, "not_running", {"session_status": "stopped"}, id="stopped"
        ),
        pytest.param(WORKSPACE, SESSION, {"close_pending": True}, None, 409, "close_pending", {}, id="close_pending"),
        pytest.param(WORKSPACE, SESSION, {"pid": None}, None, 409, "process_ended", {}, id="no_pid"),
        pytest.param(WORKSPACE, SESSION, {}, "sources: []", 404, "workspace", {}, id="no_row"),
        pytest.param(WORKSPACE, SESSION, {}, "sources: 1", 502, "source", {}, id="settings_invalid"),
    ],
)
def test_resolve_target_when_rejected(
    tmp_path: Path,
    workspace_id: str,
    session_id: str,
    values: dict[str, object],
    settings: str | None,
    status: int,
    stage: str,
    extra: dict[str, object],
) -> None:
    """入力できない状態を区別する（異常系）。"""
    # 準備
    ctx = _context(tmp_path, _Tmux(), **values)
    ctx.settings_file.write_text(settings or ctx.settings_file.read_text(encoding="utf-8"), encoding="utf-8")
    # 実行
    with pytest.raises(ApiError) as raised:
        mcp_reconnect._resolve_target(workspace_id, session_id, ctx)
    # 検証
    assert (raised.value.status, raised.value.stage, raised.value.extra) == (status, stage, extra)


@pytest.mark.parametrize(
    "typed",
    [pytest.param(EMPTY_INPUT, id="empty"), pytest.param("❯\xa0\x1b[2m入力の候補\x1b[0m", id="suggestion")],
)
def test_prepare_screen(tmp_path: Path, typed: str) -> None:
    """空の入力欄ならキーを送信しない（正常系）。"""
    # 準備
    tmux = _Tmux(_input_screen(typed=typed))
    time = _Time()
    # 実行
    screen = mcp_reconnect._prepare_screen(
        _target(tmp_path), _context(tmp_path, tmux), run=_Run(), clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert screen.rows[2] == BORDER
    assert (tmux.count("send-keys"), tmux.count("copy-mode")) == (0, 0)


def test_prepare_screen_when_panel_open(tmp_path: Path) -> None:
    """管理画面を 1 階層ずつ閉じる（正常系）。"""
    # 準備（Esc の直後の 1 回は、前の画面のまま）
    tmux = _Tmux(DETAIL_PANEL, DETAIL_PANEL, LIST_PANEL, LIST_PANEL, _input_screen())
    time = _Time()
    # 実行
    screen = mcp_reconnect._prepare_screen(
        _target(tmp_path), _context(tmp_path, tmux), run=_Run(), clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert screen.rows[2] == BORDER
    assert tmux.count("Escape") == 2


def test_prepare_screen_when_in_mode(tmp_path: Path) -> None:
    """tmux のモードを解除する（正常系）。"""
    # 準備
    tmux = _Tmux(_input_screen(in_mode=1), _input_screen())
    time = _Time()
    # 実行
    screen = mcp_reconnect._prepare_screen(
        _target(tmp_path), _context(tmp_path, tmux), run=_Run(), clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert screen.in_mode is False
    assert tmux.count("copy-mode") == 1


@pytest.mark.parametrize(
    ("screens", "outcomes", "stage", "escapes"),
    [
        pytest.param([SELECTION], {}, "screen", 0, id="selection"),
        pytest.param([_input_screen(typed="❯\xa0書きかけ")], {}, "input_not_empty", 0, id="typed"),
        pytest.param([LIST_PANEL], {}, "screen", 1, id="panel_unchanged"),
        pytest.param([LIST_PANEL, DETAIL_PANEL, LIST_PANEL, DETAIL_PANEL], {}, "screen", 3, id="panel_remains"),
        pytest.param([_input_screen()], {"display-message": 1}, "process_ended", 0, id="process_ended"),
        pytest.param(
            [_input_screen()],
            {"display-message": subprocess.TimeoutExpired("tmux", 0.5)},
            "paste",
            0,
            id="alive_timeout",
        ),
    ],
)
def test_prepare_screen_when_rejected(
    tmp_path: Path, screens: list[str], outcomes: dict[str, int | Exception], stage: str, escapes: int
) -> None:
    """入力できない画面を区別する（異常系）。"""
    # 準備
    tmux = _Tmux(*screens)
    time = _Time()
    # 実行
    with pytest.raises(ApiError) as raised:
        mcp_reconnect._prepare_screen(
            _target(tmp_path),
            _context(tmp_path, tmux),
            run=_Run(outcomes=outcomes),
            clock=time.clock,
            sleep=time.sleep,
        )
    # 検証
    assert raised.value.stage == stage
    assert tmux.count("Escape") == escapes


@pytest.mark.parametrize("name", [pytest.param("paste-buffer", id="paste"), pytest.param("send-keys", id="enter")])
def test_enter_command_when_failed(tmp_path: Path, name: str) -> None:
    """貼り付けの失敗を返却する（異常系）。"""
    # 準備
    time = _Time()
    # 実行
    with pytest.raises(ApiError, match=name) as raised:
        mcp_reconnect._enter_command(
            _target(tmp_path), _context(tmp_path, _Tmux()), run=_Run(outcomes={name: 1}), clock=time.clock
        )
    # 検証
    assert (raised.value.status, raised.value.stage) == (502, "paste")
    assert "残っている場合" in raised.value.detail


@pytest.mark.parametrize(
    ("notice", "existing", "appended", "expected"),
    [
        pytest.param(RECONNECTED, "", "", "reconnected", id="notice"),
        pytest.param("", "", _output_line(NOT_NEEDED), "not_needed", id="transcript"),
        pytest.param("", _output_line(NOT_RECONNECTED), _output_line(RECONNECTED), "reconnected", id="old_result"),
    ],
)
def test_wait_result(tmp_path: Path, notice: str, existing: str, appended: str, expected: str) -> None:
    """先に見つかった結果を返却する（正常系）。"""
    # 準備
    target = _target(tmp_path)
    transcript = transcript_dirs(target)[0] / "a.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(existing + appended, encoding="utf-8")
    time = _Time()
    # 実行
    result = mcp_reconnect._wait_result(
        target,
        {transcript: len(existing.encode("utf-8"))},
        timeout=2.0,
        ctx=_context(tmp_path, _Tmux(_input_screen(notice=notice))),
        clock=time.clock,
        sleep=time.sleep,
    )
    # 検証
    assert result.result == expected


def test_wait_result_when_other_output(tmp_path: Path) -> None:
    """再接続でないコマンドの出力を結果とみなさない（正常系）。"""
    # 準備
    target = _target(tmp_path)
    transcript = transcript_dirs(target)[0] / "a.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(_output_line("Set model to Opus"), encoding="utf-8")
    time = _Time()
    # 実行
    result = mcp_reconnect._wait_result(
        target,
        {},
        timeout=2.0,
        ctx=_context(tmp_path, _Tmux(_input_screen())),
        clock=time.clock,
        sleep=time.sleep,
    )
    # 検証
    assert (result.result, result.line) == ("unconfirmed", None)
    assert time.now >= 2.0


def test_wait_result_when_screen_unreadable(tmp_path: Path) -> None:
    """画面を参照できなくても会話の記録を参照する（正常系）。"""
    # 準備
    target = _target(tmp_path)
    transcript = transcript_dirs(target)[0] / "a.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.write_text(_output_line(RECONNECTED), encoding="utf-8")
    time = _Time()
    # 実行
    result = mcp_reconnect._wait_result(
        target, {}, timeout=2.0, ctx=_context(tmp_path, _Tmux(code=1)), clock=time.clock, sleep=time.sleep
    )
    # 検証
    assert result.result == "reconnected"


def test_read_screen(tmp_path: Path) -> None:
    """ソケットを指定して 1 回で参照する（正常系）。"""
    # 準備
    tmux = _Tmux(_input_screen())
    # 実行
    screen = mcp_reconnect._read_screen(_target(tmp_path), _context(tmp_path, tmux))
    # 検証
    assert screen.cursor_row == 3
    assert len(tmux.calls) == 1
    args = tmux.calls[0]
    assert args[:2] == ["-S", SOCKET]
    assert [word for word in args if word in ("display-message", ";", "capture-pane")] == [
        "display-message",
        ";",
        "capture-pane",
    ]
    assert args.count(PANE) == 2


@pytest.mark.parametrize(
    "tmux",
    [
        pytest.param(_Tmux(code=1), id="exit_code"),
        pytest.param(_Tmux(error=subprocess.TimeoutExpired("tmux", 5)), id="timeout"),
        pytest.param(_Tmux(error=OSError("tmux がありません")), id="os_error"),
    ],
)
def test_read_screen_when_failed(tmp_path: Path, tmux: _Tmux) -> None:
    """tmux の失敗を返却する（異常系）。"""
    # 準備
    ctx = _context(tmp_path, tmux)
    # 実行
    with pytest.raises(ApiError, match="tmux") as raised:
        mcp_reconnect._read_screen(_target(tmp_path), ctx)
    # 検証
    assert (raised.value.status, raised.value.stage) == (502, "paste")


@pytest.mark.parametrize(
    ("text", "expected", "reconnected", "total"),
    [
        pytest.param("Reconnected 2 of 2 MCP servers", "reconnected", 2, 2, id="all"),
        pytest.param(NOT_RECONNECTED, "failed", 0, 1, id="none"),
        pytest.param(NOT_NEEDED, "not_needed", None, None, id="not_needed"),
        pytest.param("Failed to reconnect to x", "failed", None, None, id="failed"),
        pytest.param('MCP server "all" not found', "failed", None, None, id="not_found"),
    ],
)
def test_parse_result_line(text: str, expected: str, reconnected: int | None, total: int | None) -> None:
    """文言ごとの結果にする（正常系）。"""
    # 実行
    result = mcp_reconnect.parse_result_line(f"   {text} ")
    # 検証
    assert result is not None
    assert (result.result, result.reconnected, result.total, result.line) == (expected, reconnected, total, text)


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param(f"⎿ \xa0{RECONNECTED}", id="past_result"),
        pytest.param("command not found", id="command_not_found"),
        pytest.param("ctrl+y to paste deleted text", id="other_notice"),
    ],
)
def test_parse_result_line_when_other(text: str) -> None:
    """ほかの行は結果とみなさない（正常系）。"""
    # 実行
    result = mcp_reconnect.parse_result_line(text)
    # 検証
    assert result is None
