"""MindStella のセッションの MCP の再接続（POST /workspaces/{id}/sessions/{session}/reconnect-mcp）の結合テスト。"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from session_fixtures import SessionWorld, wait_until

from .http_helpers import post_json
from .pane_claude_helpers import (
    RECONNECT_COMMAND,
    RECONNECTED_LINE,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_pane_claude,
)

if TYPE_CHECKING:
    from .fixture_types import MakeComment, WriteComments

# 再接続のコマンドを 1 回だけ受けたときの入力の記録
COMMAND_EVENTS = [("paste", RECONNECT_COMMAND), ("enter", RECONNECT_COMMAND)]

# 結果の行
NOT_NEEDED_LINE = "No MCP servers need reconnecting"
PARTLY_FAILED_LINE = "Reconnected 1 of 2 MCP servers (1 still not connected · run /mcp to check)"
FAILED_LINE = "Reconnected 0 of 1 MCP server (1 still not connected · run /mcp to check)"
CLIPPED_LINE = "Reconnected 0 of 1 MCP server (1 still n…"

# 幅の狭いペインの桁数
NARROW_COLUMNS = 45

# 結果を待つ上限を上書きする環境変数
RESULT_TIMEOUT_ENV = "MINDSTELLA_MCP_RECONNECT_TIMEOUT"

# `paste-buffer` のみ失敗し、ほかは本物を呼ぶ tmux
FAILING_TMUX = """#!/bin/sh
for arg in "$@"; do
  [ "$arg" = "paste-buffer" ] && exit 1
done
unset TMUX TMUX_PANE
exec {tmux} -u "$@"
"""

# 受けた引数を 1 行ずつ記録してから本物を呼ぶ tmux
RECORDING_TMUX = """#!/bin/sh
printf '%s\\n' "$*" >> '{calls}'
unset TMUX TMUX_PANE
exec {tmux} -u "$@"
"""


@pytest.fixture
def world(session_world: SessionWorld) -> SessionWorld:
    """画面を描く偽の Claude Code と、会話の記録の配置先を持つ環境を用意する（常駐サーバーは起動しない）。"""
    install_screen_claude(session_world)
    return session_world


def _start_server(world: SessionWorld, extra_env: dict[str, str] | None = None) -> None:
    """偽の Claude Code の設定のフォルダを引き渡して、常駐サーバーを起動する。"""
    world.start({"CLAUDE_CONFIG_DIR": str(world.root / "account"), **(extra_env or {})})


def _reconnect(claude: PaneClaude, session_id: str | None = None) -> tuple[int, dict[str, object]]:
    """再接続の API を呼ぶ。session_id を省くと、その MindStella のセッションを指定する。"""
    session = session_id or claude.session_id
    return claude.world.api("POST", f"/workspaces/{claude.workspace_id}/sessions/{session}/reconnect-mcp")


def test_normal(world: SessionWorld) -> None:
    """応答の途中の MindStella のセッションへ入力し、入力欄の上の通知から結果を返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    other = start_pane_claude(world, "diary")
    before = world.session_file(claude.workspace_id).read_bytes()
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["session"], body["result"], body["reconnected"], body["total"], body["line"], body["hint"]) == (
        claude.session_id,
        "reconnected",
        1,
        1,
        RECONNECTED_LINE,
        None,
    )
    assert claude.events() == COMMAND_EVENTS
    assert other.events() == []
    assert world.session_file(claude.workspace_id).read_bytes() == before


def test_normal_when_idle(world: SessionWorld) -> None:
    """会話の記録に追加された結果を参照して返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(responding=False))
    previous = f"<local-command-stdout>{FAILED_LINE}</local-command-stdout>"
    with claude.transcript().open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"type": "user", "message": {"role": "user", "content": previous}}) + "\n")
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["result"], body["line"]) == ("reconnected", RECONNECTED_LINE)
    assert claude.events() == COMMAND_EVENTS


def test_normal_when_not_needed(world: SessionWorld) -> None:
    """再接続の対象が無いことを、再接続できたことと区別して返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(result=NOT_NEEDED_LINE))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["result"], body["reconnected"], body["total"]) == ("not_needed", None, None)


def test_normal_when_reconnect_failed(world: SessionWorld) -> None:
    """一部か全てのサーバーに再接続できない場合は、failed で返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(result=PARTLY_FAILED_LINE))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["result"], body["reconnected"], body["total"]) == ("failed", 1, 2)


def test_normal_when_unconfirmed(world: SessionWorld) -> None:
    """待つ上限までに結果が出ない場合は、unconfirmed で返却する（正常系）。"""
    # 準備
    _start_server(world, {RESULT_TIMEOUT_ENV: "1"})
    claude = start_pane_claude(world, "budget", PaneView(result=None))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["result"], body["line"]) == ("unconfirmed", None)
    assert claude.events() == COMMAND_EVENTS


def test_normal_when_mcp_screen_open(world: SessionWorld) -> None:
    """`/mcp` の管理画面を Esc で閉じてから入力する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(panel_depth=2))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert claude.events() == [("escape", ""), ("escape", ""), *COMMAND_EVENTS]


def test_normal_when_suggestion_shown(world: SessionWorld) -> None:
    """Claude Code が薄い文字で表示する入力の候補は、書きかけの文字として扱わない（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(suggestion="テストを実行して"))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert claude.events() == COMMAND_EVENTS


def test_normal_when_previous_notice_shown(
    world: SessionWorld, make_comment: MakeComment, write_comments: WriteComments
) -> None:
    """前の通知が消えてから入力し、今回の結果のみを返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(result=FAILED_LINE, notice=RECONNECTED_LINE))
    comment = make_comment("C-1")
    del comment["target"]
    write_comments(world.folder("budget"), comment)
    calls = world.record_dir / "tmux-calls"
    calls.touch()
    (world.tools_dir / "tmux").write_text(
        RECORDING_TMUX.format(calls=calls, tmux=world.real_tmux), encoding="utf-8"
    )
    # 実行（再接続が前の通知の画面を参照した後にコメントを送信し、届いた後に通知を消す）
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(_reconnect, claude)
        wait_until(lambda: "capture-pane" in calls.read_text(encoding="utf-8"))
        sent = post_json(
            f"http://127.0.0.1:{world.port}/w/{claude.workspace_id}/", "/api/comments/send", {"ids": ["C-1"]}
        )
        events_before = claude.events()
        waited = not waiting.done()
        claude.show(PaneView(result=FAILED_LINE))
        status, body = waiting.result()
    # 検証
    assert sent.status == 201
    assert sent.json()["entered"] is True
    assert waited
    assert [kind for kind, _ in events_before] == ["paste", "enter"]
    assert ("enter", RECONNECT_COMMAND) not in events_before
    assert status == 200, body
    assert (body["result"], body["reconnected"], body["total"]) == ("failed", 0, 1)
    assert claude.events() == [*events_before, *COMMAND_EVENTS]


def test_normal_when_pane_narrow(world: SessionWorld) -> None:
    """通知の行末が省略されても、行頭の件数で判定する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(result=CLIPPED_LINE))
    claude.resize(NARROW_COLUMNS)
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert status == 200, body
    assert (body["result"], body["reconnected"], body["total"], body["line"]) == ("failed", 0, 1, CLIPPED_LINE)


def test_normal_when_mcp_tool(world: SessionWorld) -> None:
    """`reconnect_mcp` が同じ処理を呼び、応答と同じ JSON を返却する（正常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    server = world.servers[0]
    # 実行
    result = server.call("reconnect_mcp", workspace_id=claude.workspace_id, session_id=claude.session_id)
    unknown = server.call("reconnect_mcp", workspace_id=claude.workspace_id, session_id="S-unknown")
    # 検証
    assert not result.is_error, result.text
    assert result.data == {
        "session": claude.session_id,
        "result": "reconnected",
        "reconnected": 1,
        "total": 1,
        "line": RECONNECTED_LINE,
        "hint": None,
    }
    assert unknown.is_error
    assert unknown.text.startswith("エラー: ")
    assert claude.events() == COMMAND_EVENTS


def test_error_when_input_not_empty(world: SessionWorld) -> None:
    """書きかけの文字を変更せずに返却する（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(typed="書きかけ"))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert (status, body["stage"]) == (409, "input_not_empty")
    assert claude.events() == []
    assert "書きかけ" in claude.text()


def test_error_when_screen_blocks_input(world: SessionWorld) -> None:
    """入力欄が無い画面では、キーを送信せずに返却する（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(selection=True))
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert (status, body["stage"]) == (409, "screen")
    assert claude.events() == []


def test_error_when_reconnecting(world: SessionWorld) -> None:
    """同じ MindStella のセッションへの再接続の途中は、待たせずに返却する（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget", PaneView(result_delay=2.0))
    # 実行（先の依頼が入力を終え、結果を待っている間に、もう一度依頼する）
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(_reconnect, claude)
        wait_until(lambda: claude.events() == COMMAND_EVENTS)
        status, body = _reconnect(claude)
        waited = not waiting.done()
        first_status, first_body = waiting.result()
    # 検証
    assert (status, body["stage"]) == (409, "reconnecting")
    assert waited
    assert (first_status, first_body["result"]) == (200, "reconnected")
    assert claude.events() == COMMAND_EVENTS


def test_error_when_not_running(world: SessionWorld) -> None:
    """停止済みの MindStella のセッションには入力しない（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    other = start_pane_claude(world, "diary")
    recorded = world.read_session(claude.workspace_id) or {}
    world.write_session(claude.workspace_id, **{**recorded, "status": "stopped"})
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert (status, body["stage"], body["session_status"]) == (409, "not_running", "stopped")
    assert claude.events() == []
    assert other.events() == []


def test_error_when_process_ended(world: SessionWorld) -> None:
    """記録が起動中でも、ペインの Claude Code のプロセスが無ければ入力しない（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    recorded = world.read_session(claude.workspace_id) or {}
    world.write_session(claude.workspace_id, **{**recorded, "pid_started_at": "1"})
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert (status, body["stage"]) == (409, "process_ended")
    assert claude.events() == []


def test_error_when_session_unknown(world: SessionWorld) -> None:
    """ワークスペースの最後の MindStella のセッションと違う ID には入力しない（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    other = start_pane_claude(world, "diary")
    # 実行（別のワークスペースの MindStella のセッションの ID を指定する）
    status, body = _reconnect(claude, other.session_id)
    # 検証
    assert (status, body["stage"]) == (404, "session")
    assert claude.events() == []
    assert other.events() == []


def test_error_when_paste_fails(world: SessionWorld) -> None:
    """貼り付けに失敗した場合は、結果を待たずに理由を返却する（異常系）。"""
    # 準備
    _start_server(world)
    claude = start_pane_claude(world, "budget")
    (world.tools_dir / "tmux").write_text(FAILING_TMUX.format(tmux=world.real_tmux), encoding="utf-8")
    # 実行
    status, body = _reconnect(claude)
    # 検証
    assert (status, body["stage"]) == (502, "paste")
    assert "tmux paste-buffer" in str(body["detail"])
    assert claude.events() == []
    assert world.paste_buffers() == []
