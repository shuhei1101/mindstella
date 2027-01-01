"""allowlist_records.py（許可の一覧の変更の記録）の単体テスト。"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING, Literal, cast

import pytest

from allowlist_helpers import CALLER, NOW, NOW_TEXT, invalid, item, notice, valid
from mindstella.features.allowlist import allowlist_records
from mindstella.features.allowlist.allowlist_records import (
    AllowlistRecord,
    ChangeRoute,
    FileInvalid,
    PendingNotice,
    ToolCaller,
)
from mindstella.shared.store import as_dict, as_dicts

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import Allowlist

FILE = "allowed-operations.json"
INITIAL = AllowlistRecord(status="valid", operations=(), notices=())
INVALID_NOTICE = PendingNotice(
    type="file_invalid", occurred_at=NOW_TEXT, file_invalid=FileInvalid(detail="3 行目の誤り")
)


@pytest.mark.parametrize(
    "record",
    [
        pytest.param(AllowlistRecord(status="valid", operations=(item(),), notices=()), id="no-notice"),
        pytest.param(
            AllowlistRecord(
                status="invalid",
                operations=(item(1, "a", "/a", "/b"),),
                notices=(
                    notice("removed", route=ChangeRoute(type="tool", tool=CALLER)),
                    notice(route=ChangeRoute(type="tool", tool=ToolCaller(cwd=None, claude_session_id=None))),
                    notice("updated"),
                    INVALID_NOTICE,
                ),
            ),
            id="notices",
        ),
    ],
)
def test_read_record(tmp_path: Path, record: AllowlistRecord) -> None:
    """書き込んだ値を読み込む（正常系）。"""
    # 準備
    allowlist_records.write_record(tmp_path, record)
    # 実行・検証
    assert allowlist_records.read_record(tmp_path) == record


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="missing"),
        pytest.param("{", id="broken"),
        pytest.param("[]", id="not-object"),
        pytest.param('{"status": "valid"}', id="missing-key"),
        pytest.param('{"status": "valid", "operations": [1], "notices": []}', id="wrong-type"),
        pytest.param('{"status": "x", "operations": [], "notices": []}', id="wrong-status"),
    ],
)
def test_read_record_when_unreadable(tmp_path: Path, text: str | None) -> None:
    """読み込めない記録は、前回の項目が 0 件の記録として扱う（正常系）。"""
    # 準備
    for content in filter(None, [text]):
        (tmp_path / FILE).write_text(content, encoding="utf-8")
    # 実行・検証
    assert allowlist_records.read_record(tmp_path) == INITIAL


def test_write_record_when_over_limit(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """上限を超えた分は、先に起きた要素をログに記録して除く（正常系）。"""
    # 準備
    notices = tuple(notice(changed=item(number)) for number in range(1, 103))
    # 実行
    allowlist_records.write_record(tmp_path, replace(INITIAL, notices=notices))
    # 検証
    assert allowlist_records.read_record(tmp_path).notices == notices[2:]
    assert ["AO-00000001" in record.getMessage() for record in caplog.records] == [True, False]
    assert "AO-00000002" in caplog.records[1].getMessage()


def test_write_record(tmp_path: Path) -> None:
    """設計書のキーで保存する（正常系）。"""
    # 準備
    record = replace(INITIAL, notices=(notice(route=ChangeRoute(type="tool", tool=CALLER)),))
    # 実行
    allowlist_records.write_record(tmp_path, record)
    # 検証
    data = as_dict(cast("object", json.loads((tmp_path / FILE).read_text(encoding="utf-8"))))
    assert set(data) == {"status", "operations", "notices"}
    change = as_dict(as_dicts(data["notices"])[0]["operation_changed"])
    assert change["action"] == "added"
    assert change["route"] == {
        "type": "tool",
        "tool": {"cwd": "/work/repo", "claude_session_id": "540c"},
    }


OLD = replace(INITIAL, operations=(item(1, "a", "/a", "/b"), item(2, "b")))


@pytest.mark.parametrize(
    ("current", "expected"),
    [
        pytest.param(valid(item(1, "a", "/a"), item(3, "c")), [("updated", 1), ("removed", 2), ("added", 3)], id="all"),
        pytest.param(valid(item(1, "x", "/a", "/b"), item(2, "b")), [("updated", 1)], id="operation"),
        pytest.param(valid(), [("removed", 1), ("removed", 2)], id="emptied"),
    ],
)
def test_with_file_edits(current: Allowlist, expected: list[tuple[str, int]]) -> None:
    """違いを直接の変更として加え、前回の内容を置き換える（正常系）。"""
    # 実行
    result = allowlist_records.with_file_edits(OLD, current, now=NOW)
    # 検証
    changes = [change.operation_changed for change in result.notices if change.operation_changed]
    assert [(change.action, int(change.item.id[3:], 16)) for change in changes] == expected
    assert {change.route.type for change in changes} == {"file_edit"}
    assert {change.occurred_at for change in result.notices} == {NOW_TEXT}
    assert (result.status, result.operations) == ("valid", current.operations)


def test_with_file_edits_when_updated() -> None:
    """変更では、変更後の項目を持つ（正常系）。"""
    # 実行
    result = allowlist_records.with_file_edits(OLD, valid(item(1, "x", "/a", "/b"), item(2, "b")), now=NOW)
    # 検証
    assert result.notices == (notice("updated", item(1, "x", "/a", "/b")),)


@pytest.mark.parametrize(
    "current",
    [
        pytest.param(valid(item(1, "a", "/a", "/b"), item(2, "b")), id="same"),
        pytest.param(valid(item(2, "b"), item(1, "a", "/b", "/a")), id="reordered"),
    ],
)
def test_with_file_edits_when_same(current: Allowlist) -> None:
    """並び順の違いは変更としない（正常系）。"""
    # 実行
    result = allowlist_records.with_file_edits(OLD, current, now=NOW)
    # 検証
    assert result.notices == ()
    assert result.status == "valid"


def test_with_file_edits_when_unchanged() -> None:
    """違いが無ければ同じ値を返却する（正常系）。"""
    # 実行・検証
    assert allowlist_records.with_file_edits(INITIAL, valid(), now=NOW) == INITIAL


def test_with_file_edits_when_invalid() -> None:
    """誤りを 1 回のみ加え、前回の内容を維持する（正常系）。"""
    # 実行
    first = allowlist_records.with_file_edits(OLD, invalid("3 行目の誤り"), now=NOW)
    second = allowlist_records.with_file_edits(first, invalid("別の誤り"), now=NOW)
    # 検証
    assert first == replace(OLD, status="invalid", notices=(INVALID_NOTICE,))
    assert second == first


def test_with_file_edits_when_fixed() -> None:
    """誤りが修正されたら、維持した内容と比べる（正常系）。"""
    # 準備
    broken = replace(OLD, status="invalid")
    # 実行
    result = allowlist_records.with_file_edits(broken, valid(item(1, "a", "/a", "/b")), now=NOW)
    # 検証
    assert result.status == "valid"
    assert result.notices == (notice("removed", item(2, "b")),)


@pytest.mark.parametrize("action", ["added", "removed"])
def test_with_tool_change(action: Literal["added", "removed"]) -> None:
    """ツールの変更と変更後の内容を加える（正常系）。"""
    # 準備
    before = replace(INITIAL, notices=(INVALID_NOTICE,))
    # 実行
    result = allowlist_records.with_tool_change(
        before, [item(5)], action=action, item=item(), caller=CALLER, now=NOW
    )
    # 検証
    assert result.operations == (item(5),)
    assert result.notices == (INVALID_NOTICE, notice(action, route=ChangeRoute(type="tool", tool=CALLER)))


def test_without_notices() -> None:
    """同じ値の要素を 1 件ずつ除く（正常系）。"""
    # 準備
    added, other = notice(), notice("removed")
    record = replace(INITIAL, notices=(added, other, added))
    # 実行
    result = allowlist_records.without_notices(record, [added, notice("updated")])
    # 検証
    assert sorted(result.notices, key=str) == sorted((other, added), key=str)


@pytest.mark.parametrize(
    ("pending", "parts"),
    [
        pytest.param(notice(), ("追加", "origin への git push", "AO-00000001"), id="operation"),
        pytest.param(INVALID_NOTICE, ("3 行目の誤り",), id="invalid"),
    ],
)
def test_log_line(pending: PendingNotice, parts: tuple[str, ...]) -> None:
    """内容を 1 行にする（正常系）。"""
    # 実行
    line = allowlist_records.log_line(pending)
    # 検証
    assert all(part in line for part in parts)
    assert "\n" not in line
