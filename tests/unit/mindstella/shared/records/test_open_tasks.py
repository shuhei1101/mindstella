"""open_tasks.py（未着手・進行中のタスクの一覧）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from mindstella.shared.records import open_tasks

if TYPE_CHECKING:

    from fixture_types import (
        MakeItem,
        MakeWorkspace,
    )


@pytest.mark.parametrize(
    ("task_ids", "expected"),
    [
        pytest.param(
            ["T-10", "T-2", "T-3", "T-4"], ["T-2: 未着手: T-2の題", "T-10: 進行中: T-10の題"], id="open"
        ),
        pytest.param([], [], id="no_file"),
    ],
)
def test_open_task_lines(
    make_workspace: MakeWorkspace, make_item: MakeItem, task_ids: list[str], expected: list[str]
) -> None:
    """未着手・進行中だけを番号の順に返却する（正常系）。"""
    # 準備
    tasks = {
        "T-10": make_item("T-10", status="進行中"),
        "T-2": make_item("T-2"),
        "T-3": make_item("T-3", status="保留", reason="利用者が素材を置いたら"),
        "T-4": make_item("T-4", status="完了"),
    }
    root = make_workspace(*(tasks[task_id] for task_id in task_ids))
    # 実行
    result = open_tasks.open_task_lines(root)
    # 検証
    assert result == expected
