"""response_failure_records.py（途切れた応答の再開の状況の記録）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input import response_failure_records
from mindstella.features.sessions.claude_input.response_failure_records import (
    FailureNotice,
    ResponseFailureRecord,
)
from mindstella.features.sessions.claude_input.response_records import LastEnd
from mindstella.shared import state
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from pathlib import Path

# ワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"

# 今の MindStella のセッション
CURRENT = SessionState(
    session=SESSION, status="running", started_at="2026-12-27T00:00:00+00:00", claude_session_id="c1"
)
RESPONDING = replace(CURRENT, responding=True)

# 再開の文
MESSAGE = "[mindstella] 途切れた作業を続けてください。"

# 再開の回数が 0 の記録と、1 回再開した記録
NEW = ResponseFailureRecord(
    session=SESSION, claude_session_id="c1", resume_count=0, notices=frozenset()
)
RESUMED = replace(NEW, resume_count=1)
OTHER_CONVERSATION = replace(RESUMED, claude_session_id="c0")


def _write(root: Path, *records: ResponseFailureRecord) -> None:
    """再開の状況を順に書き込む（無ければ書き込まない）。"""
    for record in records:
        response_failure_records.write_response_failure_record(root, WORKSPACE, record)


def test_read_response_failure_record(tmp_path: Path) -> None:
    """書き込んだ値を読み込む（正常系）。"""
    # 準備
    record = replace(
        RESUMED,
        notices=frozenset(
            {FailureNotice(reason="draft"), FailureNotice(reason="response_failed", error="server_error")}
        ),
    )
    _write(tmp_path, record)
    # 実行
    result = response_failure_records.read_response_failure_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result == record
    assert state.read_response_failure(tmp_path, WORKSPACE) == {
        "session": SESSION,
        "failure": {"claude_session_id": "c1"},
        "resume": {"count": 1},
        "notifications": [
            {"reason": "draft"},
            {"reason": "response_failed", "response_failed": {"error": "server_error"}},
        ],
    }


@pytest.mark.parametrize(
    "records",
    [
        pytest.param([], id="missing"),
        pytest.param([replace(NEW, session="S-ffffffffffff")], id="other_session"),
    ],
)
def test_read_response_failure_record_when_no_record(
    tmp_path: Path, records: list[ResponseFailureRecord]
) -> None:
    """無いか、別のセッションの記録なら None（正常系）。"""
    # 準備
    _write(tmp_path, *records)
    # 実行
    result = response_failure_records.read_response_failure_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result is None


def test_write_response_failure_record_when_none(tmp_path: Path) -> None:
    """None ならファイルを削除する（正常系）。"""
    # 準備
    _write(tmp_path, NEW)
    # 実行
    response_failure_records.write_response_failure_record(tmp_path, WORKSPACE, None)
    # 検証
    assert state.read_response_failure(tmp_path, WORKSPACE) is None


@pytest.mark.parametrize(
    ("changed", "expected"),
    [pytest.param(RESUMED, RESUMED, id="changed"), pytest.param(None, NEW, id="none")],
)
def test_update_response_failure_record(
    tmp_path: Path, changed: ResponseFailureRecord | None, expected: ResponseFailureRecord
) -> None:
    """今の値を引き渡して書き換え、None なら今の中身を残す（正常系）。"""
    # 準備
    _write(tmp_path, NEW)
    seen: list[ResponseFailureRecord | None] = []

    def _change(record: ResponseFailureRecord | None) -> ResponseFailureRecord | None:
        """今の値を記録し、決めた値を返却する。"""
        seen.append(record)
        return changed

    # 実行
    result = response_failure_records.update_response_failure_record(
        tmp_path, WORKSPACE, CURRENT, _change
    )
    # 検証
    assert (seen, result) == ([NEW], changed)
    assert (
        response_failure_records.read_response_failure_record(tmp_path, WORKSPACE, CURRENT) == expected
    )


@pytest.mark.parametrize(
    ("claude_session_id", "expected"),
    [pytest.param("c1", NEW, id="known"), pytest.param(None, None, id="unknown")],
)
def test_start_record(claude_session_id: str | None, expected: ResponseFailureRecord | None) -> None:
    """今の会話の、回数が 0 の記録を作る（正常系）。"""
    # 実行
    result = response_failure_records.start_record(replace(CURRENT, claude_session_id=claude_session_id))
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("record", "current", "kind", "event", "by_waiting", "expected"),
    [
        pytest.param(None, RESPONDING, "stop_failure", {}, False, NEW, id="failure_created"),
        pytest.param(RESUMED, RESPONDING, "stop_failure", {}, False, RESUMED, id="failure_kept"),
        pytest.param(OTHER_CONVERSATION, RESPONDING, "stop_failure", {}, False, NEW, id="failure_other"),
        pytest.param(
            NEW, CURRENT, "prompt_submit", {"prompt_head": MESSAGE}, False, RESUMED, id="resumed"
        ),
        pytest.param(
            NEW, RESPONDING, "prompt_submit", {"prompt_head": MESSAGE}, False, RESUMED, id="resumed_responding"
        ),
        pytest.param(None, CURRENT, "prompt_submit", {"prompt_head": MESSAGE}, False, None, id="resumed_missing"),
        pytest.param(
            RESUMED, RESPONDING, "prompt_submit", {"prompt_head": "追加"}, False, RESUMED, id="responding"
        ),
        pytest.param(
            RESUMED, CURRENT, "prompt_submit", {"prompt_head": "確認する"}, True, RESUMED, id="by_waiting"
        ),
        pytest.param(NEW, CURRENT, "prompt_submit", {}, False, RESUMED, id="head_missing"),
        pytest.param(RESUMED, CURRENT, "prompt_submit", {"prompt_head": "再開"}, False, None, id="user_input"),
        pytest.param(RESUMED, RESPONDING, "stop", {}, False, None, id="stop"),
        pytest.param(RESUMED, RESPONDING, "interrupt", {"source": "user"}, False, RESUMED, id="interrupt"),
        pytest.param(RESUMED, CURRENT, "session_start", {"source": "startup"}, False, None, id="startup"),
        pytest.param(RESUMED, CURRENT, "session_start", {"source": "resume"}, False, None, id="resume"),
        pytest.param(RESUMED, CURRENT, "session_start", {"source": "clear"}, False, RESUMED, id="start_clear"),
        pytest.param(RESUMED, CURRENT, "session_end", {"reason": "clear"}, False, RESUMED, id="end_clear"),
        pytest.param(RESUMED, CURRENT, "session_end", {"reason": "other"}, False, None, id="end"),
    ],
)
def test_next_for_event(
    record: ResponseFailureRecord | None,
    current: SessionState,
    kind: str,
    event: dict[str, object],
    *,
    by_waiting: bool,
    expected: ResponseFailureRecord | None,
) -> None:
    """出来事ごとに、作成・加算・維持・削除する（正常系）。"""
    # 実行
    result = response_failure_records.next_for_event(
        record, current, kind, event, resume_message=MESSAGE, by_waiting=by_waiting
    )
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("record", "end", "expected"),
    [
        pytest.param(NEW, LastEnd(type="stop_failure", error="server_error"), True, id="waiting"),
        pytest.param(
            replace(NEW, resume_count=2), LastEnd(type="stop_failure", error="server_error"), False, id="exhausted"
        ),
        pytest.param(NEW, LastEnd(type="stop_failure", error="billing_error"), False, id="other_error"),
        pytest.param(NEW, LastEnd(type="interrupt", error=None), False, id="interrupt"),
        pytest.param(NEW, None, False, id="responding"),
        pytest.param(None, LastEnd(type="stop_failure", error="server_error"), False, id="no_record"),
    ],
)
def test_will_resume(record: ResponseFailureRecord | None, end: LastEnd | None, *, expected: bool) -> None:
    """対象のエラーで、回数が上限に満たない場合のみ真（正常系）。"""
    # 実行
    result = response_failure_records.will_resume(record, end, max_attempts=2)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(MESSAGE, True, id="same"),
        pytest.param("[mindstella] 途切れた作業を\n  続けてください。", True, id="wrapped"),
        pytest.param(f"{MESSAGE} 確認中", False, id="with_text"),
        pytest.param("[mindstella] 途切れた", False, id="partial"),
        pytest.param("", False, id="empty"),
    ],
)
def test_is_resume_message(text: str, *, expected: bool) -> None:
    """空白を除いた全体が一致する場合のみ真（正常系）。"""
    # 実行
    result = response_failure_records.is_resume_message(text, MESSAGE)
    # 検証
    assert result is expected
