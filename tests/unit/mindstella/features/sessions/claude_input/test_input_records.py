"""input_records.py（取り込んでいない送信と、入力の状況の記録）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions.claude_input import input_records
from mindstella.features.sessions.claude_input.input_records import (
    ChoiceSend,
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.shared import state
from mindstella.shared.errors import SchemaMismatchError
from mindstella.shared.state import SessionState
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import MakeItem, MakePost, MakeThread, MakeWorkspace, WriteThreads
    from mindstella.features.sessions.claude_input.input_records import Send

# ワークスペースと MindStella のセッションの ID
WORKSPACE = "mindstella-家計簿-3f2a9c"
SESSION = "S-0123456789ab"

# 案を送信した日時
CHOSEN_AT = "2026-12-27T04:23:00+00:00"

# 取り込んでいない送信
COMMENT = CommentSend(id="TH-1-1")
CHOICE = ChoiceSend(decision="D-3", at=CHOSEN_AT)

# 今の MindStella のセッション
CURRENT = SessionState(
    session=SESSION, status="running", started_at="2026-12-27T00:00:00+00:00", claude_session_id="c1"
)

# 全ての値を持つ入力の状況
FULL_RECORD = InputRecord(
    session=SESSION,
    last_input=LastInput(
        claude_session_id="c1", sends=(COMMENT,), newlines=4, delivered=True, prompt_id="p1"
    ),
    interrupted_prompt_id="p1",
    notified=frozenset({"reply_missing", "unidentified", "draft"}),
)

# 割り込みが無く、2 種類の送信を持つ入力の状況
PLAIN_RECORD = InputRecord(
    session=SESSION,
    last_input=LastInput(
        claude_session_id="c1", sends=(COMMENT, CHOICE), newlines=0, delivered=False, prompt_id=None
    ),
    interrupted_prompt_id=None,
    notified=frozenset(),
)

# PLAIN_RECORD に割り込みと通知を加えた値の、ファイルの中身
WRITTEN: dict[str, object] = {
    "session": SESSION,
    "last_input": {
        "claude_session_id": "c1",
        "sends": [
            {"type": "comment", "comment": {"id": "TH-1-1"}},
            {"type": "choice", "choice": {"decision": "D-3", "at": CHOSEN_AT}},
        ],
        "newlines": 0,
        "delivered": False,
        "prompt_id": None,
    },
    "last_interrupt": {"prompt_id": "p2"},
    "notifications": [{"reason": "dialog"}],
}


def _write(root: Path, *records: InputRecord) -> None:
    """入力の状況を順に書き込む（無ければ書き込まない）。"""
    for record in records:
        input_records.update_input_record(
            root, WORKSPACE, CURRENT, lambda _record, value=record: value
        )


def _with_ids(prompt_id: str | None, interrupted: str | None) -> InputRecord:
    """通知の応答の ID と、割り込みで止めた応答の ID を決めた入力の状況を作る。"""
    return replace(
        FULL_RECORD,
        last_input=replace(FULL_RECORD.last_input, prompt_id=prompt_id),
        interrupted_prompt_id=interrupted,
    )


def test_pending_sends(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
) -> None:
    """取り込み待ちの書き込みと案の選択を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", user_choice={"key": "A", "at": CHOSEN_AT}), make_item("D-2")
    )
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", taken=CHOSEN_AT),
            make_post("TH-1-2", author="ai"),
            make_post("TH-1-3"),
        ),
        make_thread("TH-2", make_post("TH-2-1")),
    )
    # 実行
    sends = input_records.pending_sends(root)
    # 検証
    assert sends == (
        CommentSend(id="TH-1-3"),
        CommentSend(id="TH-2-1"),
        ChoiceSend(decision="D-1", at=CHOSEN_AT),
    )


def test_pending_sends_when_threads_broken(make_workspace: MakeWorkspace) -> None:
    """壊れた記録は例外にする（異常系）。"""
    # 準備
    root = make_workspace()
    (root / RECORD_DIR / "threads.yaml").write_text("items: [", encoding="utf-8")
    # 実行・検証
    with pytest.raises(SchemaMismatchError, match="スキーマに合いません"):
        input_records.pending_sends(root)


@pytest.mark.parametrize(
    "record", [pytest.param(FULL_RECORD, id="full"), pytest.param(PLAIN_RECORD, id="plain")]
)
def test_read_input_record(tmp_path: Path, record: InputRecord) -> None:
    """書き込んだ値を読み込む（正常系）。"""
    # 準備
    _write(tmp_path, record)
    # 実行
    result = input_records.read_input_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result == record


def test_read_input_record_when_old_format(tmp_path: Path) -> None:
    """前のバージョンの記録を読み込む（正常系）。"""
    # 準備
    written = {
        **WRITTEN,
        "not_taken": {"count": 3},
        "notifications": [{"reason": "not_taken"}, {"reason": "response_failed"}, {"reason": "draft"}],
    }
    state.update_input_watch(tmp_path, WORKSPACE, lambda _data: written)
    # 実行
    result = input_records.read_input_record(tmp_path, WORKSPACE, CURRENT)
    # 検証
    assert result == replace(
        PLAIN_RECORD, interrupted_prompt_id="p2", notified=frozenset({"draft"})
    )


@pytest.mark.parametrize(
    ("written", "current", "expected"),
    [
        pytest.param([FULL_RECORD], replace(CURRENT, session="S-ffffffffffff"), None, id="other_session"),
        pytest.param(
            [FULL_RECORD],
            replace(CURRENT, claude_session_id="c2"),
            replace(FULL_RECORD, last_input=replace(FULL_RECORD.last_input, delivered=False)),
            id="other_conversation",
        ),
        pytest.param([], CURRENT, None, id="no_file"),
    ],
)
def test_read_input_record_when_session_changed(
    tmp_path: Path, written: list[InputRecord], current: SessionState, expected: InputRecord | None
) -> None:
    """セッションと会話の ID の違いを扱う（正常系）。"""
    # 準備
    _write(tmp_path, *written)
    # 実行
    result = input_records.read_input_record(tmp_path, WORKSPACE, current)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("updated", "expected"),
    [
        pytest.param(
            replace(PLAIN_RECORD, interrupted_prompt_id="p2", notified=frozenset({"dialog"})),
            WRITTEN,
            id="written",
        ),
        pytest.param(None, None, id="removed"),
    ],
)
def test_update_input_record(
    tmp_path: Path, updated: InputRecord | None, expected: dict[str, object] | None
) -> None:
    """値を返却したら書き換え、None を返却したら削除する（正常系）。"""
    # 準備
    seen: list[InputRecord | None] = []
    _write(tmp_path, FULL_RECORD)

    def _change(record: InputRecord | None) -> InputRecord | None:
        """引き渡された今の値を記録し、決めた値を返却する。"""
        seen.append(record)
        return updated

    # 実行
    result = input_records.update_input_record(tmp_path, WORKSPACE, CURRENT, _change)
    # 検証
    assert result == updated
    assert seen == [FULL_RECORD]
    assert state.read_input_watch(tmp_path, WORKSPACE) == expected


@pytest.mark.parametrize(
    ("record", "newlines", "notified"),
    [
        pytest.param(None, 0, frozenset[str](), id="no_record"),
        pytest.param(FULL_RECORD, 4, frozenset({"draft"}), id="notified"),
    ],
)
def test_reset_for_sends(record: InputRecord | None, newlines: int, notified: frozenset[str]) -> None:
    """入力の結果だけを初期化する（正常系）。"""
    # 実行
    result = input_records.reset_for_sends(record, CURRENT, (COMMENT, CHOICE))
    # 検証
    assert result.session == SESSION
    assert result.last_input == LastInput(
        claude_session_id="c1",
        sends=(COMMENT, CHOICE),
        newlines=newlines,
        delivered=False,
        prompt_id=None,
    )
    assert result.interrupted_prompt_id is None
    assert result.notified == notified


@pytest.mark.parametrize(
    ("record", "sends", "expected"),
    [
        pytest.param(None, (COMMENT,), True, id="no_record"),
        pytest.param(PLAIN_RECORD, (COMMENT, CHOICE), False, id="same"),
        pytest.param(PLAIN_RECORD, (CHOICE,), False, id="fewer"),
        pytest.param(PLAIN_RECORD, (COMMENT, CHOICE, CommentSend(id="TH-1-2")), True, id="added"),
        pytest.param(
            PLAIN_RECORD,
            (COMMENT, ChoiceSend(decision="D-3", at="2026-12-27T05:00:00+00:00")),
            True,
            id="chosen_again",
        ),
    ],
)
def test_has_new_send(record: InputRecord | None, sends: tuple[Send, ...], *, expected: bool) -> None:
    """識別子で比べる（正常系）。"""
    # 実行
    result = input_records.has_new_send(record, sends)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(None, False, id="no_record"),
        pytest.param(_with_ids("p1", "p1"), True, id="same"),
        pytest.param(_with_ids("p1", "p2"), False, id="different"),
        pytest.param(_with_ids(None, "p1"), False, id="no_prompt"),
        pytest.param(_with_ids(None, None), False, id="both_none"),
    ],
)
def test_is_interrupted(record: InputRecord | None, *, expected: bool) -> None:
    """応答の ID を比べる（正常系）。"""
    # 実行
    result = input_records.is_interrupted(record)
    # 検証
    assert result is expected
