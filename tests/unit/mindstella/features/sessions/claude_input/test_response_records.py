"""response_records.py（応答の終わり方と、待っている作業の記録）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input import response_records
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    ContextLimit,
    CurrentWork,
    LastEnd,
    ResponseRecord,
    SessionCron,
)
from mindstella.shared import state
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from pathlib import Path

# ワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"

# 出来事を受信した日時
NOW = datetime(2026, 12, 29, 11, 20, tzinfo=UTC)

# 今の MindStella のセッション
CURRENT = SessionState(session=SESSION, status="running", started_at="2026-12-29T11:00:00+00:00")

# 1000 文字を超える予約のプロンプトと、Stop のフックに届く省略された値
LONG_PROMPT = "予約した確認を続ける。" * 120
LONG_CRON_PROMPT = f"{LONG_PROMPT[:1000]}… [+320 chars]"

# 待っている作業
T1 = BackgroundTask(id="t1", name="調査", started_at="2026-12-29T11:14:00+00:00")
T2 = BackgroundTask(id="t2", name="テスト", started_at="2026-12-29T11:15:00+00:00")
C1 = SessionCron(
    id="c1", prompt="結果を確認する", schedule="45 11 * * *", recurring=False, next_at="2026-12-29T11:45:00+00:00"
)
C2 = SessionCron(
    id="c2", prompt="もう一度確認する", schedule="0 13 * * *", recurring=False, next_at="2026-12-29T13:00:00+00:00"
)
C3 = replace(C2, id="c3", next_at="2026-12-29T12:00:00+00:00")
C4 = SessionCron(id="c4", prompt="定期の確認", schedule="*/15 * * * *", recurring=True, next_at=None)
LONG_CRON = replace(C1, id="c5", prompt=LONG_CRON_PROMPT)

# 全ての値を持つ記録と、何も待っていない記録
FULL = ResponseRecord(
    session=SESSION,
    last_end=LastEnd(type="stop_failure", error="server_error"),
    background_tasks=(T1,),
    session_crons=(C1, C4),
    current_work=CurrentWork(started_at="2026-12-29T11:10:00+00:00"),
    context=ContextLimit(model="claude-haiku-5-5", max_tokens=1_000_000),
)
EMPTY = ResponseRecord(session=SESSION, last_end=None, background_tasks=(), session_crons=())

# T1 の完了を待っている記録
WAITING = replace(EMPTY, last_end=LastEnd(type="stop", error=None), background_tasks=(T1,))


def _next(
    record: ResponseRecord | None, kind: str, event: dict[str, object]
) -> ResponseRecord | None:
    """決めた日時に受信した出来事の後の記録を求める。"""
    return response_records.next_record(record, SESSION, kind, event, now=NOW)


def _next_existing(record: ResponseRecord | None, kind: str, event: dict[str, object]) -> ResponseRecord:
    """ファイルを削除しない出来事の後の記録を求める。"""
    result = _next(record, kind, event)
    assert result is not None
    return result


@pytest.mark.parametrize(
    ("written", "current", "expected"),
    [
        pytest.param(FULL, CURRENT, FULL, id="full"),
        pytest.param(EMPTY, CURRENT, EMPTY, id="empty"),
        pytest.param(FULL, replace(CURRENT, session="S-ffffffffffff"), None, id="other_session"),
        pytest.param(None, CURRENT, None, id="no_file"),
    ],
)
def test_read_response_record(
    tmp_path: Path, written: ResponseRecord | None, current: SessionState, expected: ResponseRecord | None
) -> None:
    """書き込んだ値を読み込み、別のセッションの記録を除外する（正常系）。"""
    # 準備
    response_records.write_response_record(tmp_path, WORKSPACE, written)
    # 実行
    result = response_records.read_response_record(tmp_path, WORKSPACE, current)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(
            WAITING,
            {
                "session": SESSION,
                "last_end": {"type": "stop"},
                "background_tasks": [
                    {"id": "t1", "name": "調査", "started_at": "2026-12-29T11:14:00+00:00"}
                ],
                "session_crons": [],
                "current_work": None,
                "context": None,
            },
            id="stop",
        ),
        pytest.param(
            replace(EMPTY, last_end=LastEnd(type="stop_failure", error="server_error")),
            {
                "session": SESSION,
                "last_end": {"type": "stop_failure", "stop_failure": {"error": "server_error"}},
                "background_tasks": [],
                "session_crons": [],
                "current_work": None,
                "context": None,
            },
            id="stop_failure",
        ),
        pytest.param(None, None, id="removed"),
    ],
)
def test_write_response_record(
    tmp_path: Path, record: ResponseRecord | None, expected: dict[str, object] | None
) -> None:
    """種類ごとの値を種類の名前のキーに入れる（正常系）。"""
    # 準備
    response_records.write_response_record(tmp_path, WORKSPACE, FULL)
    # 実行
    response_records.write_response_record(tmp_path, WORKSPACE, record)
    # 検証
    assert state.read_response(tmp_path, WORKSPACE) == expected


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(None, False, id="no_record"),
        pytest.param(EMPTY, False, id="empty"),
        pytest.param(replace(EMPTY, background_tasks=(T1,)), True, id="task"),
        pytest.param(replace(EMPTY, session_crons=(C1,)), True, id="cron"),
    ],
)
def test_is_waiting(record: ResponseRecord | None, *, expected: bool) -> None:
    """どちらかの並びで判定する（正常系）。"""
    # 実行
    result = response_records.is_waiting(record)
    # 検証
    assert result is expected


def test_next_record_when_stopped() -> None:
    """並びを置き換え、名前・開始時刻・次の実行予定を求める（正常系）。"""
    # 準備
    event: dict[str, object] = {
        "background_tasks": [
            {"id": "t1", "type": "subagent", "description": "調査"},
            {"id": "t2", "type": "shell", "description": "", "command": "pytest -v"},
            {"type": "shell", "description": "ID の無い作業"},
        ],
        "session_crons": [
            {
                "id": "c1",
                "prompt": "結果を確認する",
                "schedule": "45 11 * * *",
                "recurring": False,
                "next_fire_at": 1798544700000,
            },
            {"id": "c4", "prompt": "定期の確認", "schedule": "*/15 * * * *", "recurring": True},
        ],
    }
    # 実行
    result = _next(replace(EMPTY, background_tasks=(T1,), session_crons=(C2,)), "stop", event)
    # 検証
    assert result == ResponseRecord(
        session=SESSION,
        last_end=LastEnd(type="stop", error=None),
        background_tasks=(
            T1,
            BackgroundTask(id="t2", name="pytest -v", started_at="2026-12-29T11:20:00+00:00"),
        ),
        session_crons=(C1, C4),
    )


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        pytest.param({"type": "subagent", "agent_type": "Explore"}, "Explore", id="agent_type"),
        pytest.param({"type": "workflow", "name": "review"}, "review", id="name"),
        pytest.param({"type": "mcp", "server": "github", "tool": "search"}, "github search", id="server"),
        pytest.param({"type": "monitor"}, "monitor", id="type"),
    ],
)
def test_next_record_when_name_missing(task: dict[str, object], expected: str) -> None:
    """種類ごとの値から名前を選ぶ（正常系）。"""
    # 準備
    event: dict[str, object] = {"background_tasks": [{"id": "t9", **task}], "session_crons": []}
    # 実行
    result = _next_existing(None, "stop", event)
    # 検証
    assert [item.name for item in result.background_tasks] == [expected]


@pytest.mark.parametrize(
    ("kind", "event", "last_end", "tasks"),
    [
        pytest.param("stop", {"background_tasks": []}, None, (), id="stop_without_crons"),
        pytest.param(
            "stop_failure",
            {"error": "server_error"},
            LastEnd(type="stop_failure", error="server_error"),
            (T1,),
            id="failure",
        ),
        pytest.param(
            "stop_failure", {}, LastEnd(type="stop_failure", error="unknown"), (T1,), id="failure_unknown"
        ),
        pytest.param(
            "interrupt", {"source": "user"}, LastEnd(type="interrupt", error=None), (T1,), id="user"
        ),
        pytest.param("interrupt", {"source": "session"}, None, (T1,), id="session"),
        pytest.param("interrupt", {"source": "system"}, None, (T1,), id="system"),
    ],
)
def test_next_record_when_response_ended(
    kind: str,
    event: dict[str, object],
    last_end: LastEnd | None,
    tasks: tuple[BackgroundTask, ...],
) -> None:
    """終わり方ごとに、記録する値と残す並びを分ける（正常系）。"""
    # 実行
    result = _next_existing(WAITING, kind, event)
    # 検証
    assert (result.last_end, result.background_tasks, result.session_crons) == (last_end, tasks, ())


@pytest.mark.parametrize(
    ("event", "tasks", "crons"),
    [
        pytest.param({"finished_task_id": "t1"}, (T2,), (C1, C2, C3, C4), id="finished"),
        pytest.param({"prompt_head": "結果を確認する"}, (T1, T2), (C2, C3, C4), id="cron"),
        pytest.param({"prompt_head": "もう一度確認する"}, (T1, T2), (C1, C2, C4), id="same_prompt"),
        pytest.param({"prompt_head": "定期の確認"}, (T1, T2), (C1, C2, C3, C4), id="recurring"),
        pytest.param({"prompt_head": "別の文"}, (T1, T2), (C1, C2, C3, C4), id="other"),
    ],
)
def test_next_record_when_submitted(
    event: dict[str, object], tasks: tuple[BackgroundTask, ...], crons: tuple[SessionCron, ...]
) -> None:
    """完了した作業と実行された予約のみを除外する（正常系）。"""
    # 準備
    record = replace(WAITING, background_tasks=(T1, T2), session_crons=(C1, C2, C3, C4))
    # 実行
    result = _next(record, "prompt_submit", event)
    # 検証
    assert result == ResponseRecord(
        session=SESSION, last_end=None, background_tasks=tasks, session_crons=crons
    )


@pytest.mark.parametrize(
    ("kind", "event", "expected"),
    [
        pytest.param("session_start", {"source": "startup"}, None, id="startup"),
        pytest.param("session_start", {"source": "resume"}, None, id="start_resume"),
        pytest.param("session_start", {"source": "clear"}, WAITING, id="start_clear"),
        pytest.param("session_start", {"source": "compact"}, WAITING, id="compact"),
        pytest.param("session_end", {"reason": "logout"}, None, id="logout"),
        pytest.param("session_end", {"reason": "clear"}, WAITING, id="end_clear"),
        pytest.param("session_end", {"reason": "resume"}, WAITING, id="end_resume"),
    ],
)
def test_next_record_when_session_boundary(
    kind: str, event: dict[str, object], expected: ResponseRecord | None
) -> None:
    """起動と終了で削除し、会話の切り替えで維持する（正常系）。"""
    # 実行
    result = _next(WAITING, kind, event)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("record", "event", "expected"),
    [
        pytest.param(None, {"finished_task_id": "t1"}, True, id="finished"),
        pytest.param(replace(EMPTY, session_crons=(C1,)), {"prompt_head": "結果を確認する"}, True, id="cron"),
        pytest.param(
            replace(EMPTY, session_crons=(LONG_CRON,)), {"prompt_head": LONG_PROMPT[:1000]}, True, id="long_cron"
        ),
        pytest.param(replace(EMPTY, session_crons=(C4,)), {"prompt_head": "定期の確認"}, True, id="recurring"),
        pytest.param(
            replace(EMPTY, session_crons=(C1,)),
            {"prompt_head": "[mindstella] コメントが 1 件届きました"},
            False,
            id="notice",
        ),
        pytest.param(replace(EMPTY, session_crons=(C1,)), {"prompt_head": "結果を"}, False, id="partial"),
    ],
)
def test_is_started_by_waiting(
    record: ResponseRecord | None, event: dict[str, object], *, expected: bool
) -> None:
    """完了と予約の実行を、入力した通知と区別する（正常系）。"""
    # 実行
    result = response_records.is_started_by_waiting(record, event)
    # 検証
    assert result is expected


# 作業を始めた日時を持つ今の作業と、決めた日時に始まった作業
WORK = CurrentWork(started_at="2026-12-29T11:10:00+00:00")
NEW_WORK = CurrentWork(started_at="2026-12-29T11:20:00+00:00")


def test_read_response_record_when_previous_version(tmp_path: Path) -> None:
    """前のバージョンが書き込んだ記録では、今の作業とコンテキストの上限を None にする（正常系）。"""
    # 準備
    state.write_response(
        tmp_path,
        WORKSPACE,
        {"session": SESSION, "last_end": None, "background_tasks": [], "session_crons": []},
    )
    # 実行
    result = response_records.read_response_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result == EMPTY


@pytest.mark.parametrize(
    ("before", "event", "expected"),
    [
        pytest.param(
            None,
            {"model": "claude-haiku-5-5", "context_window": {"context_window_size": 200_000}},
            ContextLimit(model="claude-haiku-5-5", max_tokens=200_000),
            id="received",
        ),
        pytest.param(
            ContextLimit(model="claude-opus-5-6", max_tokens=1_000_000),
            {"model": "claude-haiku-5-5"},
            ContextLimit(model="claude-opus-5-6", max_tokens=1_000_000),
            id="not_received",
        ),
    ],
)
def test_next_record_when_context(
    before: ContextLimit | None, event: dict[str, object], expected: ContextLimit
) -> None:
    """応答の終了で受信した上限を記録し、受信しなければ変更しない（正常系）。"""
    # 実行
    result = _next_existing(
        replace(EMPTY, context=before),
        "stop",
        {"background_tasks": [], "session_crons": [], **event},
    )
    # 検証
    assert result.context == expected


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        pytest.param(
            {"model": "m", "context_window": {"context_window_size": 1}},
            ContextLimit(model="m", max_tokens=1),
            id="both",
        ),
        pytest.param({"model": "m"}, None, id="no_window"),
        pytest.param({"context_window": {"context_window_size": 1}}, None, id="no_model"),
        pytest.param(
            {"model": "m", "context_window": {"context_window_size": None}}, None, id="no_size"
        ),
        pytest.param({"model": "m", "context_window": {"context_window_size": 0}}, None, id="zero"),
        pytest.param({"model": "m", "context_window": 1}, None, id="not_object"),
    ],
)
def test_context_limit_of(event: dict[str, object], expected: ContextLimit | None) -> None:
    """モデルと上限の両方がある場合のみ取得する（正常系）。"""
    # 実行・検証
    assert response_records.context_limit_of(event) == expected


@pytest.mark.parametrize(
    ("record", "kind", "event", "responding", "expected"),
    [
        pytest.param(EMPTY, "prompt_submit", {}, False, NEW_WORK, id="started"),
        pytest.param(
            replace(EMPTY, current_work=WORK), "prompt_submit", {}, False, NEW_WORK, id="restarted"
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK),
            "prompt_submit",
            {},
            True,
            WORK,
            id="while_responding",
        ),
        pytest.param(EMPTY, "prompt_submit", {}, True, None, id="while_responding_unknown"),
        pytest.param(
            replace(EMPTY, current_work=WORK),
            "prompt_submit",
            {"finished_task_id": "t1"},
            False,
            WORK,
            id="task_finished",
        ),
        pytest.param(
            EMPTY,
            "prompt_submit",
            {"finished_task_id": "t1"},
            False,
            NEW_WORK,
            id="task_finished_unknown",
        ),
        pytest.param(replace(EMPTY, current_work=WORK), "stop", {}, True, None, id="stop"),
        pytest.param(
            replace(WAITING, current_work=WORK), "stop", {}, True, WORK, id="stop_waiting"
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK), "stop_failure", {}, True, None, id="stop_failure"
        ),
        pytest.param(
            replace(WAITING, current_work=WORK), "interrupt", {}, True, WORK, id="interrupt_waiting"
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK), "interrupt", {}, True, None, id="interrupt"
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK),
            "session_start",
            {"source": "compact"},
            True,
            WORK,
            id="compact",
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK),
            "session_end",
            {"reason": "clear"},
            False,
            WORK,
            id="clear",
        ),
    ],
)
def test_with_current_work(
    record: ResponseRecord,
    kind: str,
    event: dict[str, object],
    *,
    responding: bool,
    expected: CurrentWork | None,
) -> None:
    """作業の範囲に従い、開始日時を記録・維持・削除する（正常系）。"""
    # 実行
    result = response_records.with_current_work(record, kind, event, responding=responding, now=NOW)
    # 検証
    assert result == replace(record, current_work=expected)


@pytest.mark.parametrize(
    ("record", "kind", "event", "expected"),
    [
        pytest.param(replace(EMPTY, current_work=WORK), "stop_failure", {}, WORK, id="failure"),
        pytest.param(replace(EMPTY, current_work=WORK), "prompt_submit", {}, WORK, id="resumed"),
        pytest.param(EMPTY, "prompt_submit", {}, NEW_WORK, id="resumed_unknown"),
        pytest.param(
            replace(EMPTY, current_work=WORK), "session_start", {"source": "clear"}, None, id="clear"
        ),
        pytest.param(
            replace(WAITING, current_work=WORK), "session_start", {"source": "clear"}, WORK, id="clear_waiting"
        ),
        pytest.param(
            replace(EMPTY, current_work=WORK), "session_start", {"source": "compact"}, WORK, id="compact"
        ),
    ],
)
def test_with_current_work_when_resuming(
    record: ResponseRecord, kind: str, event: dict[str, object], expected: CurrentWork | None
) -> None:
    """再開を待つ失敗と再開の文では維持し、会話を切り替えたら取り除く（正常系）。"""
    # 実行
    result = response_records.with_current_work(
        record, kind, event, responding=False, resuming=True, now=NOW
    )
    # 検証
    assert result == replace(record, current_work=expected)


def test_with_current_work_when_deleted() -> None:
    """ファイルを削除する出来事では、削除のままにする（正常系）。"""
    # 実行・検証
    assert (
        response_records.with_current_work(None, "session_end", {}, responding=True, now=NOW)
        is None
    )


def test_queued_response_started() -> None:
    """終わり方を取り除き、待っている作業を残して、今の作業を置き換える（正常系）。"""
    # 準備
    record = replace(WAITING, last_end=LastEnd(type="interrupt", error=None), current_work=WORK)
    # 実行
    result = response_records.queued_response_started(record, now=NOW)
    # 検証
    assert result == replace(record, last_end=None, current_work=NEW_WORK)


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(replace(EMPTY, current_work=WORK), None, id="finished"),
        pytest.param(replace(WAITING, current_work=WORK), WORK, id="waiting"),
    ],
)
def test_without_finished_work(record: ResponseRecord, expected: CurrentWork | None) -> None:
    """待っている作業が無い場合のみ取り除く（正常系）。"""
    # 実行・検証
    assert response_records.without_finished_work(record) == replace(record, current_work=expected)
