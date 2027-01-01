"""stop_guard.py（応答の終了を止める判定と、AI に伝える文）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.sessions import stop_guard
from mindstella.features.sessions.claude_input.input_records import (
    ChoiceSend,
    CommentSend,
    InputRecord,
    LastInput,
)
from mindstella.shared.errors import SchemaMismatchError
from mindstella.shared.state import SessionState
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from fixture_types import MakeItem, MakePost, MakeThread, MakeWorkspace, WriteThreads

# MindStella のセッションの ID
SESSION = "S-0123456789ab"

# 案を送信した日時と、書き込みを取り込んだ日時
CHOSEN_AT = "2026-12-29T11:00:00+00:00"
TAKEN_AT = "2026-12-29T11:10:00+00:00"

# 今の MindStella のセッションと、待っている作業の無い stop の本文
CURRENT = SessionState(session=SESSION, status="running", started_at="2026-12-29T10:00:00+00:00")
STOP: dict[str, object] = {"stop_hook_active": False, "background_tasks": [], "session_crons": []}

# コメント 2 件と案の選択 1 件の通知が届いた入力の状況
RECORD = InputRecord(
    session=SESSION,
    last_input=LastInput(
        claude_session_id="c1",
        sends=(
            CommentSend(id="TH-1-1"),
            CommentSend(id="TH-1-2"),
            ChoiceSend(decision="D-1", at=CHOSEN_AT),
        ),
        newlines=0,
        delivered=True,
        prompt_id="p1",
    ),
    interrupted_prompt_id=None,
    notified=frozenset(),
)


@pytest.mark.parametrize(
    ("current", "event", "expected"),
    [
        pytest.param(CURRENT, STOP, True, id="all"),
        pytest.param(replace(CURRENT, status="stopping"), STOP, False, id="stopping"),
        pytest.param(replace(CURRENT, close_pending=True), STOP, False, id="close_pending"),
        pytest.param(CURRENT, {**STOP, "stop_hook_active": True}, False, id="hook_active"),
        pytest.param(CURRENT, {"background_tasks": [], "session_crons": []}, False, id="hook_active_missing"),
        pytest.param(CURRENT, {**STOP, "background_tasks": [{"id": "t1"}]}, False, id="task"),
        pytest.param(CURRENT, {**STOP, "session_crons": [{"id": "c1"}]}, False, id="cron"),
        pytest.param(CURRENT, {"stop_hook_active": False}, False, id="lists_missing"),
    ],
)
def test_may_block(current: SessionState, event: dict[str, object], *, expected: bool) -> None:
    """1 つでも外れれば止めない（正常系）。"""
    # 実行
    result = stop_guard.may_block(current, event)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("taken", "choice", "expected"),
    [
        pytest.param({}, {"user_choice": {"key": "A", "at": CHOSEN_AT}}, [(2, 1)], id="all"),
        pytest.param(
            {"TH-1-1": {"taken": TAKEN_AT}},
            {"user_choice": {"key": "A", "at": CHOSEN_AT}},
            [(1, 1)],
            id="one_taken",
        ),
        pytest.param(
            {"TH-1-1": {"taken": TAKEN_AT}, "TH-1-2": {"taken": TAKEN_AT}}, {}, [], id="only_later_comment"
        ),
    ],
)
def test_find_block_reason(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
    taken: dict[str, dict[str, str]],
    choice: dict[str, object],
    expected: list[tuple[int, int]],
) -> None:
    """届いた通知の送信のみを数える（正常系）。"""
    # 準備（TH-2-1 は、通知を入力した後に届いたコメント）
    root = make_workspace(make_item("D-1", **choice))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", **taken.get("TH-1-1", {})),
            make_post("TH-1-2", **taken.get("TH-1-2", {})),
        ),
        make_thread("TH-2", make_post("TH-2-1")),
    )
    # 実行
    block = stop_guard.find_block_reason(root, RECORD)
    # 検証
    found = [item for item in [block] if item is not None]
    assert [(item.comments, item.choices) for item in found] == expected
    assert [
        item.reason == stop_guard.render_stop_reason(comments=item.comments, choices=item.choices)
        for item in found
    ] == [True] * len(expected)


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(None, id="no_record"),
        pytest.param(
            replace(RECORD, last_input=replace(RECORD.last_input, delivered=False)), id="not_delivered"
        ),
        pytest.param(replace(RECORD, last_input=replace(RECORD.last_input, prompt_id=None)), id="no_prompt_id"),
        pytest.param(replace(RECORD, interrupted_prompt_id="p1"), id="interrupted"),
    ],
)
def test_find_block_reason_when_not_target(
    make_workspace: MakeWorkspace,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
    record: InputRecord | None,
) -> None:
    """届いていないか、利用者が止めた応答は止めない（正常系）。"""
    # 準備
    root = make_workspace()
    write_threads(root, make_thread("TH-1", make_post("TH-1-1")))
    # 実行
    block = stop_guard.find_block_reason(root, record)
    # 検証
    assert block is None


def test_find_block_reason_when_threads_broken(make_workspace: MakeWorkspace) -> None:
    """壊れた記録は例外にする（異常系）。"""
    # 準備
    root = make_workspace()
    (root / RECORD_DIR / "threads.yaml").write_text("items: [", encoding="utf-8")
    # 実行・検証
    with pytest.raises(SchemaMismatchError, match="スキーマに合いません"):
        stop_guard.find_block_reason(root, RECORD)


@pytest.mark.parametrize(
    ("comments", "choices", "included", "excluded"),
    [
        pytest.param(2, 1, ["コメントが 2 件", "`threads`", "検討事項が 1 件", "`user_choices`"], [], id="both"),
        pytest.param(2, 0, ["コメントが 2 件", "`threads`"], ["`user_choices`", "0 件"], id="comments"),
        pytest.param(0, 1, ["検討事項が 1 件", "`user_choices`"], ["`threads`", "0 件"], id="choices"),
    ],
)
def test_render_stop_reason(comments: int, choices: int, included: list[str], excluded: list[str]) -> None:
    """0 件の種類を省く（正常系）。"""
    # 実行
    text = stop_guard.render_stop_reason(comments=comments, choices=choices)
    # 検証
    assert [word for word in included if word not in text] == []
    assert [word for word in excluded if word in text] == []
