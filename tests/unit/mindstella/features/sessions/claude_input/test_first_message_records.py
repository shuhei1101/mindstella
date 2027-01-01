"""first_message_records.py（起動メッセージの状況の記録）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input import first_message_records
from mindstella.features.sessions.claude_input.first_message_records import FirstMessageRecord
from mindstella.shared import state
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.sessions.claude_input.first_message_records import FirstMessageStatus

# ワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"

# 今の MindStella のセッション
CURRENT = SessionState(
    session=SESSION, status="running", started_at="2026-12-27T00:00:00+00:00", claude_session_id="c1"
)

# 届いていない起動メッセージの状況
PENDING = FirstMessageRecord(
    session=SESSION, status="pending", prompt_id=None, input_failed_notified=False
)
DELIVERED = replace(PENDING, status="delivered", prompt_id="p1")
INTERRUPTED = replace(DELIVERED, status="interrupted")

# 起動メッセージ
TEXT = "[mindstella] MindStella のセッションを起動しました"


def _write(root: Path, *records: FirstMessageRecord) -> None:
    """起動メッセージの状況を順に書き込む（無ければ書き込まない）。"""
    for record in records:
        first_message_records.update_first_message_record(
            root, WORKSPACE, CURRENT, lambda _record, value=record: value
        )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(TEXT, True, id="same"),
        pytest.param("[mindstella] MindStella のセッ\n  ションを起動しました", True, id="wrapped"),
        pytest.param(f"{TEXT} 確認中", False, id="with_text"),
        pytest.param("[mindstella] MindStella のセッションを", False, id="partial"),
        pytest.param("", False, id="empty"),
    ],
)
def test_is_first_message(text: str, *, expected: bool) -> None:
    """空白を除いた全体が一致する場合のみ真（正常系）。"""
    # 実行
    result = first_message_records.is_first_message(text)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("record", "written"),
    [
        pytest.param(
            replace(PENDING, input_failed_notified=True),
            {
                "session": SESSION,
                "status": "pending",
                "response": None,
                "notifications": [{"reason": "input_failed"}],
            },
            id="pending",
        ),
        pytest.param(
            DELIVERED,
            {
                "session": SESSION,
                "status": "delivered",
                "response": {"prompt_id": "p1"},
                "notifications": [],
            },
            id="delivered",
        ),
    ],
)
def test_read_first_message_record(
    tmp_path: Path, record: FirstMessageRecord, written: dict[str, object]
) -> None:
    """書き込んだ値を読み込む（正常系）。"""
    # 準備
    _write(tmp_path, record)
    # 実行
    result = first_message_records.read_first_message_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result == record
    assert state.read_first_message(tmp_path, WORKSPACE) == written


@pytest.mark.parametrize(
    "records",
    [
        pytest.param([], id="missing"),
        pytest.param([replace(PENDING, session="S-ffffffffffff")], id="other_session"),
    ],
)
def test_read_first_message_record_when_no_record(
    tmp_path: Path, records: list[FirstMessageRecord]
) -> None:
    """無いか、別のセッションの記録なら None（正常系）。"""
    # 準備
    _write(tmp_path, *records)
    # 実行
    result = first_message_records.read_first_message_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "records", [pytest.param([], id="missing"), pytest.param([INTERRUPTED], id="previous_launch")]
)
def test_start_first_message(tmp_path: Path, records: list[FirstMessageRecord]) -> None:
    """前の起動の記録を、届いていない記録に置き換える（正常系）。"""
    # 準備
    _write(tmp_path, *records)
    # 実行
    first_message_records.start_first_message(tmp_path, WORKSPACE, SESSION)
    # 検証
    result = first_message_records.read_first_message_record(tmp_path, WORKSPACE, CURRENT)
    assert result == PENDING


def test_update_first_message_record(tmp_path: Path) -> None:
    """今の値を引き渡した関数で書き換える（正常系）。"""
    # 準備
    _write(tmp_path, PENDING)
    seen: list[FirstMessageRecord | None] = []

    def _change(record: FirstMessageRecord | None) -> FirstMessageRecord:
        """引き渡された値を記録し、届いた記録を返却する。"""
        seen.append(record)
        return DELIVERED

    # 実行
    result = first_message_records.update_first_message_record(tmp_path, WORKSPACE, CURRENT, _change)
    # 検証
    assert result == DELIVERED
    assert seen == [PENDING]
    assert first_message_records.read_first_message_record(tmp_path, WORKSPACE, CURRENT) == DELIVERED


@pytest.mark.parametrize(
    "records",
    [
        pytest.param([], id="missing"),
        pytest.param([DELIVERED], id="written"),
        pytest.param([replace(PENDING, session="S-ffffffffffff")], id="other_session"),
    ],
)
def test_update_first_message_record_when_unchanged(
    tmp_path: Path, records: list[FirstMessageRecord]
) -> None:
    """None が返れば書き換えない（正常系）。"""
    # 準備
    _write(tmp_path, *records)
    before = state.read_first_message(tmp_path, WORKSPACE)
    # 実行
    result = first_message_records.update_first_message_record(
        tmp_path, WORKSPACE, CURRENT, lambda _record: None
    )
    # 検証
    assert result is None
    assert state.read_first_message(tmp_path, WORKSPACE) == before


@pytest.mark.parametrize(
    ("record", "remains", "is_responding", "expected"),
    [
        pytest.param(None, True, False, "pending", id="no_record-remains"),
        pytest.param(None, None, False, "pending", id="no_record-unreadable"),
        pytest.param(None, False, False, None, id="no_record-empty"),
        pytest.param(PENDING, False, False, "pending", id="pending-empty"),
        pytest.param(PENDING, True, False, "pending", id="pending-remains"),
        pytest.param(DELIVERED, True, False, "pending", id="delivered-remains"),
        pytest.param(DELIVERED, None, False, "pending", id="delivered-unreadable"),
        pytest.param(DELIVERED, False, False, "delivered", id="delivered-empty"),
        pytest.param(DELIVERED, None, True, "delivered", id="delivered-responding"),
        pytest.param(INTERRUPTED, True, False, "pending", id="interrupted-remains"),
        pytest.param(INTERRUPTED, None, True, "pending", id="interrupted-unreadable"),
        pytest.param(INTERRUPTED, False, False, "delivered", id="interrupted-empty"),
    ],
)
def test_next_for_new_send(
    record: FirstMessageRecord | None,
    *,
    remains: bool | None,
    is_responding: bool,
    expected: FirstMessageStatus | None,
) -> None:
    """新規の送信の後の状況を返却する（正常系）。"""
    # 実行
    result = first_message_records.next_for_new_send(
        record, SESSION, remains=remains, is_responding=is_responding
    )
    # 検証
    assert (None if result is None else result.status) == expected


@pytest.mark.parametrize(
    ("record", "kind", "event", "expected"),
    [
        pytest.param(PENDING, "prompt_submit", {"prompt_head": TEXT, "prompt_id": "p1"}, DELIVERED, id="started"),
        pytest.param(
            PENDING,
            "prompt_submit",
            {"prompt_head": TEXT},
            replace(DELIVERED, prompt_id=None),
            id="started-no_id",
        ),
        pytest.param(
            PENDING, "prompt_submit", {"prompt_head": "別の文", "prompt_id": "p1"}, PENDING, id="other_text"
        ),
        pytest.param(PENDING, "prompt_submit", {"prompt_id": "p1"}, PENDING, id="no_head"),
        pytest.param(
            INTERRUPTED, "prompt_submit", {"prompt_head": TEXT, "prompt_id": "p2"}, INTERRUPTED, id="not_pending"
        ),
        pytest.param(DELIVERED, "interrupt", {"source": "user", "prompt_id": "p1"}, INTERRUPTED, id="interrupted"),
        pytest.param(DELIVERED, "interrupt", {"source": "system", "prompt_id": "p1"}, DELIVERED, id="not_user"),
        pytest.param(DELIVERED, "interrupt", {"source": "user", "prompt_id": "p2"}, DELIVERED, id="other_response"),
        pytest.param(
            replace(DELIVERED, prompt_id=None),
            "interrupt",
            {"source": "user"},
            replace(DELIVERED, prompt_id=None),
            id="unknown_response",
        ),
        pytest.param(DELIVERED, "stop", {"prompt_id": "p1"}, DELIVERED, id="stop"),
    ],
)
def test_next_for_event(
    record: FirstMessageRecord, kind: str, event: dict[str, object], expected: FirstMessageRecord
) -> None:
    """起動メッセージの応答の出来事のみで状況を変える（正常系）。"""
    # 実行
    result = first_message_records.next_for_event(record, kind, event)
    # 検証
    assert result == expected


def test_next_for_event_when_notified() -> None:
    """状況が変わったら、通知を空にする（正常系）。"""
    # 準備
    record = replace(PENDING, input_failed_notified=True)
    # 実行
    result = first_message_records.next_for_event(
        record, "prompt_submit", {"prompt_head": TEXT, "prompt_id": "p1"}
    )
    # 検証
    assert result == DELIVERED


def test_mark_interrupted() -> None:
    """割り込みで止めた状況にする（正常系）。"""
    # 実行
    result = first_message_records.mark_interrupted(DELIVERED)
    # 検証
    assert result == INTERRUPTED
