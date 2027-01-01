"""dialog_records.py（許可の確認画面の記録）の単体テスト。"""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import TYPE_CHECKING

import pytest

from mindstella.features.dialogs import dialog_records
from mindstella.features.dialogs.dialog_records import (
    AllowlistMatched,
    AllowlistNotice,
    DialogId,
    DialogNotice,
    DialogRecord,
    JudgeProcess,
    MatchedOperation,
)
from mindstella.shared import state

if TYPE_CHECKING:
    from pathlib import Path

WORKSPACE = "mindstella-家計簿-3f2a9c"
DIALOG = DialogId(fingerprint="42ff7ca18f4ef03e", tool_use_ids=("toolu_1", "toolu_2"))
JUDGING = DialogRecord(session="S-1", dialog=DIALOG, status="judging")
JUDGED = replace(JUDGING, judge=JudgeProcess(pid=10, pid_started_at="t10"))
SELECTED = replace(
    JUDGING, status="selected", notice=DialogNotice(operation="操作", reason="理由", finished=False)
)

MATCHED = AllowlistNotice(
    type="matched",
    matched=AllowlistMatched(operations=(MatchedOperation(id="AO-00000001", operation="停止"),)),
)


def _listed(allowlist: AllowlistNotice) -> DialogRecord:
    """許可の一覧についての記載を持つ記録を作る。"""
    notice = DialogNotice(operation="操作", reason="理由", finished=False, allowlist=allowlist)
    return replace(SELECTED, notice=notice)


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(JUDGED, id="judge"),
        pytest.param(JUDGING, id="no-judge"),
        pytest.param(SELECTED, id="selected"),
        pytest.param(_listed(MATCHED), id="matched"),
        pytest.param(_listed(AllowlistNotice(type="addable")), id="addable"),
    ],
)
def test_read_dialog_record(tmp_path: Path, record: DialogRecord) -> None:
    """書き込んだ値を読み込む（正常系）。"""
    # 準備
    before = dialog_records.read_dialog_record(tmp_path, WORKSPACE)
    dialog_records.write_dialog_record(tmp_path, WORKSPACE, record)
    # 実行・検証
    assert before is None
    assert dialog_records.read_dialog_record(tmp_path, WORKSPACE) == record


@pytest.mark.parametrize(
    ("written", "updated", "is_changed", "expected"),
    [
        pytest.param(JUDGED, SELECTED, True, SELECTED, id="update"),
        pytest.param(JUDGED, None, True, None, id="delete"),
        pytest.param(replace(JUDGED, session="S-2"), SELECTED, False, replace(JUDGED, session="S-2"), id="session"),
        pytest.param(
            replace(JUDGED, dialog=replace(DIALOG, tool_use_ids=("toolu_3",))),
            None,
            False,
            replace(JUDGED, dialog=replace(DIALOG, tool_use_ids=("toolu_3",))),
            id="dialog",
        ),
        pytest.param(None, SELECTED, False, None, id="missing"),
    ],
)
def test_change_dialog_record(
    tmp_path: Path,
    written: DialogRecord | None,
    updated: DialogRecord | None,
    is_changed: bool,  # noqa: FBT001
    expected: DialogRecord | None,
) -> None:
    """同じ画面の記録のみを書き換える（正常系）。"""
    # 準備
    state.workspace_dir(tmp_path, WORKSPACE).mkdir(parents=True)
    for record in filter(None, [written]):
        dialog_records.write_dialog_record(tmp_path, WORKSPACE, record)
    # 実行
    result = dialog_records.change_dialog_record(tmp_path, WORKSPACE, JUDGING, updated)
    # 検証
    assert result is is_changed
    assert dialog_records.read_dialog_record(tmp_path, WORKSPACE) == expected


def test_read_dialog_record_when_no_allowlist(tmp_path: Path) -> None:
    """許可の一覧についての記載のキーが無い記録も読み込む（正常系）。"""
    # 準備
    data = asdict(SELECTED)
    data["notice"] = {"operation": "操作", "reason": "理由", "finished": False}
    state.update_permission_dialog(tmp_path, WORKSPACE, lambda _data: data)
    # 実行・検証
    assert dialog_records.read_dialog_record(tmp_path, WORKSPACE) == SELECTED
