"""session_info.py（画面のセッションの情報）の単体テスト。"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions import session_info
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    ContextLimit,
    CurrentWork,
    ResponseRecord,
)
from mindstella.features.sessions.claude_input.response_state import ResponseTracker
from mindstella.features.sessions.claude_input.transcript_reply import LastReply
from mindstella.integrations.claude_code import claude_pane
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.sessions.session_info import Activity

WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"
STARTED_AT = "2026-12-31T05:22:00+00:00"

# 応答が終わり、何も待っていない記録と、作業とコンテキストの上限を持つ記録
EMPTY = ResponseRecord(session=SESSION, last_end=None, background_tasks=(), session_crons=())
WORKING = replace(
    EMPTY,
    current_work=CurrentWork(started_at=STARTED_AT),
    context=ContextLimit(model="claude-opus-5-6", max_tokens=1_000_000),
)
TASK = BackgroundTask(id="t1", name="調査", started_at="2026-12-31T05:23:00+00:00")

REPLY = LastReply(model="claude-opus-5-6[1m]", effort="high", used_tokens=424_999)


def _tracker() -> ResponseTracker:
    """時刻が進まない判定を作る。"""
    return ResponseTracker(start_timeout=30.0, stall_timeout=70.0, clock=lambda: 0.0)


def _current(config_dir: Path, **changes: object) -> SessionState:
    """応答の途中の、動作中のセッションを作る。"""
    session = SessionState(
        session=SESSION,
        status="running",
        started_at="2026-12-31T05:00:00+00:00",
        claude_session_id="c1",
        pane="%3",
        responding=True,
        claude_config_dir=str(config_dir),
        balancer_account="account-a",
    )
    return session.replace(**changes)


def _write_transcript(config_dir: Path, folder: Path) -> Path:
    """使用量が 420,000 の応答を 1 件持つ会話の記録を書き込む。"""
    [projects] = claude_pane.transcript_dirs(
        claude_pane.InputTarget(
            socket="",
            pane="",
            config_dir=config_dir,
            cwd=folder,
            claude_pid=0,
            claude_started_at="",
        )
    )
    projects.mkdir(parents=True)
    usage = {
        "input_tokens": 420_000,
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    row = {
        "type": "assistant",
        "effort": "high",
        "message": {"model": "claude-opus-5-6", "usage": usage},
    }
    path = projects / "c1.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("status", "responding", "waiting_for_choice", "waiting_for_work", "expected"),
    [
        pytest.param("none", False, False, False, "stopped", id="none"),
        pytest.param("stopped", False, False, True, "stopped", id="stopped"),
        pytest.param("crashed", True, False, False, "stopped", id="crashed"),
        pytest.param("stopping", False, False, False, "stopped", id="stopping_after_response"),
        pytest.param("restarting", True, False, False, "working", id="restarting_while_responding"),
        pytest.param("running", True, True, False, "idle", id="choice"),
        pytest.param("running", True, False, True, "working", id="working"),
        pytest.param("running", False, False, True, "background", id="background"),
        pytest.param("running", False, False, False, "idle", id="idle"),
    ],
)
def test_activity_of(
    status: str,
    *,
    responding: bool,
    waiting_for_choice: bool,
    waiting_for_work: bool,
    expected: Activity,
) -> None:
    """最初に該当した条件の状態にする（正常系）。"""
    # 実行
    result = session_info.activity_of(
        status,
        responding=responding,
        waiting_for_choice=waiting_for_choice,
        waiting_for_work=waiting_for_work,
    )
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("reply", "record", "expected"),
    [
        pytest.param(
            REPLY,
            WORKING,
            {"used_tokens": 424_999, "max_tokens": 1_000_000, "used_percentage": 42},
            id="known",
        ),
        pytest.param(
            replace(REPLY, used_tokens=425_000),
            WORKING,
            {"used_tokens": 425_000, "max_tokens": 1_000_000, "used_percentage": 43},
            id="rounded_half_up",
        ),
        pytest.param(
            replace(REPLY, model="claude-haiku-5-5"),
            WORKING,
            {"used_tokens": 424_999, "max_tokens": None, "used_percentage": None},
            id="model_changed",
        ),
        pytest.param(
            REPLY,
            EMPTY,
            {"used_tokens": 424_999, "max_tokens": None, "used_percentage": None},
            id="no_limit",
        ),
        pytest.param(
            REPLY,
            None,
            {"used_tokens": 424_999, "max_tokens": None, "used_percentage": None},
            id="no_record",
        ),
        pytest.param(None, WORKING, None, id="no_reply"),
    ],
)
def test_context_values(
    reply: LastReply | None, record: ResponseRecord | None, expected: dict[str, object] | None
) -> None:
    """上限のモデルが最後の応答と同じ場合のみ、上限と割合を返却する（正常系）。"""
    # 実行・検証
    assert session_info.context_values(reply, record) == expected


@pytest.mark.parametrize(
    ("record", "activity", "responding", "expected"),
    [
        pytest.param(WORKING, "working", True, {"started_at": STARTED_AT}, id="recorded"),
        pytest.param(EMPTY, "working", True, {"started_at": None}, id="unknown_start"),
        pytest.param(None, "working", True, {"started_at": None}, id="no_record"),
        pytest.param(EMPTY, "idle", True, {"started_at": None}, id="choice"),
        pytest.param(
            replace(EMPTY, background_tasks=(TASK,)),
            "background",
            False,
            {"started_at": None},
            id="background",
        ),
        pytest.param(EMPTY, "idle", False, None, id="idle"),
        pytest.param(WORKING, "stopped", False, None, id="stopped"),
    ],
)
def test_work_values(
    record: ResponseRecord | None,
    activity: Activity,
    *,
    responding: bool,
    expected: dict[str, object] | None,
) -> None:
    """取得できない開始日時と、作業をしていないことを区別する（正常系）。"""
    # 実行・検証
    assert session_info.work_values(record, activity, responding=responding) == expected


@pytest.mark.parametrize(
    ("socket", "expected"),
    [
        pytest.param(None, "tmux attach-session -t '=ws-1'", id="unknown"),
        pytest.param("/tmp/tmux-1/default", "tmux attach-session -t '=ws-1'", id="default"),
        pytest.param("/tmp/a b/s", "tmux -S '/tmp/a b/s' attach-session -t '=ws-1'", id="other"),
    ],
)
def test_attach_command(monkeypatch: pytest.MonkeyPatch, socket: str | None, expected: str) -> None:
    """既定と異なるソケットのみを指定する（正常系）。"""
    # 準備
    monkeypatch.setattr(claude_pane, "default_socket", lambda: "/tmp/tmux-1/default")
    # 実行・検証
    assert session_info.attach_command("ws-1", socket) == expected


def test_info_values(tmp_path: Path) -> None:
    """動作中のセッションの全ての値を返却する（正常系）。"""
    # 準備
    _write_transcript(tmp_path / "config", tmp_path)
    # 実行
    result = session_info.info_values(
        _current(tmp_path / "config"),
        WORKING,
        status="running",
        workspace_id=WORKSPACE,
        folder=tmp_path,
        responses=_tracker(),
    )
    # 検証
    assert result == {
        "activity": "working",
        "balancer_account": "account-a",
        "context": {"used_tokens": 420_000, "max_tokens": 1_000_000, "used_percentage": 42},
        "model": {"name": "claude-opus-5-6", "effort": "high"},
        "current_work": {"started_at": STARTED_AT},
        "tmux": {"session": WORKSPACE, "attach_command": f"tmux attach-session -t '={WORKSPACE}'"},
    }


@pytest.mark.parametrize(
    ("status", "changes"),
    [
        pytest.param("stopped", {"responding": False, "pane": None}, id="stopped"),
        pytest.param("restarting", {"responding": False}, id="restarting"),
        pytest.param("crashed", {}, id="crashed"),
    ],
)
def test_info_values_when_stopped(tmp_path: Path, status: str, changes: dict[str, object]) -> None:
    """停止では、ペインの記録が残っていても、前のセッションの値を返却しない（正常系）。"""
    # 準備
    _write_transcript(tmp_path / "config", tmp_path)
    # 実行
    result = session_info.info_values(
        _current(tmp_path / "config", **changes),
        WORKING,
        status=status,
        workspace_id=WORKSPACE,
        folder=tmp_path,
        responses=_tracker(),
    )
    # 検証
    assert result == {
        "activity": "stopped",
        "balancer_account": "account-a",
        "context": None,
        "model": None,
        "current_work": None,
        "tmux": None,
    }


def test_info_values_when_no_session(tmp_path: Path) -> None:
    """セッションを一度も作成していなければ、停止と、値が無いことを返却する（正常系）。"""
    # 実行
    result = session_info.info_values(
        None, None, status="none", workspace_id=WORKSPACE, folder=tmp_path, responses=_tracker()
    )
    # 検証
    assert result == {
        "activity": "stopped",
        "balancer_account": None,
        "context": None,
        "model": None,
        "current_work": None,
        "tmux": None,
    }


def test_info_values_when_no_transcript(tmp_path: Path) -> None:
    """会話の記録が無くても、ほかの値を返却する（正常系）。"""
    # 実行
    result = session_info.info_values(
        _current(tmp_path / "config"),
        WORKING,
        status="running",
        workspace_id=WORKSPACE,
        folder=tmp_path,
        responses=_tracker(),
    )
    # 検証
    assert (result["context"], result["model"]) == (None, None)
    assert result["current_work"] == {"started_at": STARTED_AT}


def test_info_values_when_input_confirmed(tmp_path: Path) -> None:
    """入力を確定した後は、応答の始まりが届く前でも作業中にする（正常系）。"""
    # 準備
    responses = _tracker()
    responses.input_confirmed(SESSION, "notice")
    # 実行
    result = session_info.info_values(
        _current(tmp_path, responding=False),
        EMPTY,
        status="running",
        workspace_id=WORKSPACE,
        folder=tmp_path,
        responses=responses,
    )
    # 検証
    assert result["activity"] == "working"


def _confirm_input(responses: ResponseTracker, _transcript: Path) -> None:
    """入力を確定する。"""
    responses.input_confirmed(SESSION, "notice")


def _wait_for_choice(responses: ResponseTracker, _transcript: Path) -> None:
    """選択待ちにする。"""
    responses.set_waiting_for_choice(SESSION, waiting=True)


def _append(_responses: ResponseTracker, transcript: Path) -> None:
    """会話の記録に行を追加する。"""
    transcript.write_text(transcript.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("change", "responding", "changed"),
    [
        pytest.param(_confirm_input, False, True, id="input"),
        pytest.param(_wait_for_choice, True, True, id="choice"),
        pytest.param(_append, False, True, id="transcript_after_response"),
        pytest.param(_append, True, False, id="transcript_while_responding"),
    ],
)
def test_info_mark(tmp_path: Path, change: object, *, responding: bool, changed: bool) -> None:
    """応答の途中の会話の記録を除き、値が変わるとマーカーが変わる（正常系）。"""
    # 準備
    assert callable(change)
    transcript = _write_transcript(tmp_path / "config", tmp_path)
    responses = _tracker()
    current = _current(tmp_path / "config", responding=responding)
    before = session_info.info_mark(current, tmp_path, responses)
    # 実行
    change(responses, transcript)
    # 検証
    assert (session_info.info_mark(current, tmp_path, responses) != before) is changed


def test_info_mark_when_no_session(tmp_path: Path) -> None:
    """セッションが無ければ、同じマーカーを返却し続ける（正常系）。"""
    # 実行・検証
    assert session_info.info_mark(None, tmp_path, _tracker()) == session_info.info_mark(
        None, tmp_path, _tracker()
    )


def test_info_mark_when_transcript_unreadable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """会話の記録の場所を参照できなくても、例外を送出せずに返却する（異常系）。"""

    # 準備
    def _refuse(*_args: object) -> Path | None:
        """参照を拒否する。"""
        raise PermissionError

    monkeypatch.setattr(claude_pane, "main_transcript", _refuse)
    # 実行
    result = session_info.info_mark(_current(tmp_path, responding=False), tmp_path, _tracker())
    # 検証
    assert result == "0|0|-"
