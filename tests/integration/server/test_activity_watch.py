"""応答の状態の見回りの結合テスト。"""

from __future__ import annotations

import time
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from dialog_samples import bash_rows
from json_values import as_dict, as_str
from session_fixtures import wait_until

from .activity_helpers import (
    ACTIVITY_INTERVAL_ENV,
    IDLE_VIEW,
    PANEL_BORDER,
    PLAN_VIEW,
    QUESTION_VIEW,
    QUESTIONS_VIEW,
    TWO_ROUNDS_SEC,
    WORKING_VIEW,
    assistant_row,
    screen_view,
    start_activity_pane,
    start_activity_server,
)
from .response_helpers import (
    INTERRUPT,
    NOTHING_WAITING,
    STOP,
    TASK,
    read_response,
    replace_json,
    response_file,
    response_record,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from session_fixtures import SessionWorld

    from .activity_helpers import ActivityPane
    from .http_helpers import EventStream
    from .pane_claude_helpers import PaneView

# 状態が変わってから通知が届くまでを待つ秒数
NOTIFIED_SEC = 1.0

# 前の作業を始めた日時
PREVIOUS_WORK = "2026-12-31T05:01:00+00:00"

# 許可の確認画面
PERMISSION_VIEW = screen_view(*bash_rows("rm -rf build"))

# 利用者が端末で開いた画面（`/model` と、会話の記録の表示）
MODEL_VIEW = screen_view(PANEL_BORDER, "   Select model", "   ❯ 1. Opus", "   enter to set · esc to cancel")
TRANSCRIPT_VIEW = screen_view("会話の表示", "  Would you like to proceed? という文", "  Showing detailed transcript · ctrl+o to toggle")


def _write_dialog(pane: ActivityPane, status: str) -> None:
    """許可の確認画面の判断の進み具合を書き込む。"""
    record: dict[str, object] = {
        "session": pane.claude.session_id,
        "dialog": {"fingerprint": "f", "tool_use_ids": ["t1"]},
        "status": status,
        "judge": None,
        "notice": None,
    }
    replace_json(pane.session_file.with_name("permission-dialog.json"), record)


@pytest.mark.parametrize(
    ("view", "dialog_status"),
    [
        pytest.param(QUESTION_VIEW, None, id="question"),
        pytest.param(QUESTIONS_VIEW, None, id="questions"),
        pytest.param(PLAN_VIEW, None, id="plan"),
        pytest.param(PERMISSION_VIEW, "confirmation_requested", id="permission"),
    ],
)
def test_normal(
    session_world: SessionWorld,
    open_events: Callable[[str], EventStream],
    view: PaneView,
    dialog_status: str | None,
) -> None:
    """選択を求める画面の表示と終了に合わせて、状態を切り替えて通知する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=WORKING_VIEW)
    pane.claude.send_hook("prompt-submit")
    if dialog_status is not None:
        _write_dialog(pane, dialog_status)
    work = pane.info()["current_work"]
    stream = open_events(f"http://127.0.0.1:{session_world.port}/w/{pane.workspace_id}/")
    stream.collect(NOTIFIED_SEC)
    # 実行
    pane.claude.show(view)
    wait_until(lambda: pane.info()["activity"] == "idle")
    stopped = (stream.collect(NOTIFIED_SEC), pane.info()["current_work"], pane.session()["responding"])
    pane.claude.show(WORKING_VIEW)
    wait_until(lambda: pane.info()["activity"] == "working")
    resumed = (stream.collect(NOTIFIED_SEC), pane.info()["current_work"], pane.session()["responding"])
    # 検証
    assert as_dict(work)["started_at"] is not None
    for events, current_work, responding in (stopped, resumed):
        assert "session" in [name for name, _data in events]
        assert (current_work, responding) == (work, True)


@pytest.mark.parametrize(
    ("view", "dialog_status"),
    [
        pytest.param(replace(IDLE_VIEW, panel_depth=1), None, id="mcp"),
        pytest.param(MODEL_VIEW, None, id="model"),
        pytest.param(TRANSCRIPT_VIEW, None, id="transcript"),
        pytest.param(PERMISSION_VIEW, None, id="permission-unrecorded"),
        pytest.param(PERMISSION_VIEW, "judging", id="permission-judging"),
    ],
)
def test_normal_when_not_waiting_for_choice(
    session_world: SessionWorld, view: PaneView, dialog_status: str | None
) -> None:
    """入力欄の無い画面でも、利用者の選択を待っていなければ作業中のままにする（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=WORKING_VIEW)
    pane.claude.send_hook("prompt-submit")
    if dialog_status is not None:
        _write_dialog(pane, dialog_status)
    # 実行
    pane.claude.show(view)
    time.sleep(TWO_ROUNDS_SEC)
    # 検証
    assert pane.info()["activity"] == "working"


@pytest.mark.parametrize(
    ("tasks", "work_started_at"),
    [pytest.param((), None, id="no-work"), pytest.param((TASK,), PREVIOUS_WORK, id="previous-work")],
)
def test_normal_when_queued_response_started(
    session_world: SessionWorld, tasks: tuple[dict[str, object], ...], work_started_at: str | None
) -> None:
    """始まりのフックが届かない応答を、応答中の表示から記録する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=WORKING_VIEW)
    # 実行
    before = datetime.now(UTC)
    pane.write_response(response_record("", INTERRUPT, tasks=tasks, work_started_at=work_started_at))
    wait_until(lambda: pane.session()["responding"])
    record = read_response(pane.session_file)
    after = datetime.now(UTC)
    time.sleep(TWO_ROUNDS_SEC)
    # 検証
    started_at = as_str(as_dict(record["current_work"])["started_at"])
    assert before <= datetime.fromisoformat(started_at) <= after
    assert (record["last_end"], record["background_tasks"]) == (None, list(tasks))
    assert read_response(pane.session_file) == record


@pytest.mark.parametrize("last_end", [pytest.param(INTERRUPT, id="interrupt"), pytest.param(STOP, id="stop")])
def test_normal_when_idle(session_world: SessionWorld, last_end: dict[str, object]) -> None:
    """応答中の表示が無ければ、記録を変えない（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=IDLE_VIEW)
    pane.write_response(response_record("", last_end))
    before = (pane.session(), read_response(pane.session_file))
    # 実行
    time.sleep(TWO_ROUNDS_SEC)
    # 検証
    assert (pane.session(), read_response(pane.session_file)) == before
    assert pane.info()["activity"] == "idle"


# 合図のファイルがある間、画面の参照の結果を、参照した後に合図まで返却しない tmux
HOLDING_TMUX = """#!/bin/sh
unset TMUX TMUX_PANE
case " $* " in
  *" capture-pane "*)
    if [ -e {folder}/hold ]; then
      rm {folder}/hold
      {tmux} -u "$@" > {folder}/captured.writing
      mv {folder}/captured.writing {folder}/captured
      while [ ! -e {folder}/release ]; do sleep 0.02; done
      exec cat {folder}/captured
    fi ;;
esac
exec {tmux} -u "$@"
"""


def test_normal_when_response_ended_after_capture(session_world: SessionWorld) -> None:
    """画面を参照した後に終了した応答を、応答の途中に戻さない（正常系）。"""
    # 準備
    folder = session_world.record_dir
    (session_world.tools_dir / "tmux").write_text(
        HOLDING_TMUX.format(folder=folder, tmux=session_world.real_tmux), encoding="utf-8"
    )
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=WORKING_VIEW)
    (folder / "hold").touch()
    pane.write_response(response_record("", INTERRUPT, work_started_at=PREVIOUS_WORK))
    wait_until((folder / "captured").exists)
    # 実行
    pane.claude.send_hook("stop", **NOTHING_WAITING)
    (folder / "release").touch()
    time.sleep(TWO_ROUNDS_SEC)
    # 検証
    record = read_response(pane.session_file)
    assert "Mustering" in (folder / "captured").read_text(encoding="utf-8")
    assert pane.session()["responding"] is False
    assert (record["last_end"], record["current_work"]) == (STOP, None)
    assert pane.info()["activity"] == "idle"


# 想定する最大の件数と、既定の見回る間隔、2 回の見回りが終わるまでの秒数
MAX_SESSIONS = 13
DEFAULT_INTERVAL_SEC = 5.0
MAX_ROUNDS_SEC = DEFAULT_INTERVAL_SEC * 2

# 会話の記録の大きさ（検索する上限の 1 MiB に近い値）と、利用者の行 1 行の大きさ
TRANSCRIPT_BYTES = 1000 * 1024
FILLER_BYTES = 100 * 1024


def test_normal_when_max_sessions(session_world: SessionWorld) -> None:
    """想定する最大の件数のセッションが同時に止まっても、見回る間隔に収まる（正常系）。"""
    # 準備
    start_activity_server(session_world, **{ACTIVITY_INTERVAL_ENV: str(DEFAULT_INTERVAL_SEC)})
    panes = [
        start_activity_pane(session_world, f"家計簿{number}", WORKING_VIEW) for number in range(MAX_SESSIONS)
    ]
    for pane in panes:
        pane.claude.append_transcript(assistant_row(420_000))
        for _ in range(TRANSCRIPT_BYTES // FILLER_BYTES):
            pane.claude.append_transcript({"type": "user", "message": {"role": "user", "content": "x" * FILLER_BYTES}})
        pane.claude.send_hook("prompt-submit")
    # 実行
    for pane in panes:
        pane.claude.show(QUESTION_VIEW)
    shown = time.monotonic()
    wait_until(lambda: all(pane.info()["activity"] == "idle" for pane in panes))
    elapsed = time.monotonic() - shown
    # 検証
    assert elapsed <= MAX_ROUNDS_SEC
    assert [as_dict(pane.info()["context"])["used_tokens"] for pane in panes] == [420_000] * MAX_SESSIONS


def test_error_when_one_workspace_failed(session_world: SessionWorld) -> None:
    """失敗したワークスペースを飛ばして、見回りを続ける（異常系）。"""
    # 準備
    server = start_activity_server(session_world)
    broken = start_activity_pane(session_world, "壊れた記録", WORKING_VIEW)
    stopped = start_activity_pane(session_world, view=WORKING_VIEW)
    stopped.claude.send_hook("prompt-submit")
    # 実行
    replace_json(response_file(broken.session_file), {"session": broken.claude.session_id})
    stopped.claude.show(QUESTION_VIEW)
    wait_until(lambda: stopped.info()["activity"] == "idle")
    # 検証
    failed = [line for line in server.stderr_text().splitlines() if "mindstella.activity.watch_failed" in line]
    assert failed != []
    assert all(broken.workspace_id in line for line in failed)
