"""allowlist_edit.py（許可の一覧の追加・参照・削除）の単体テスト。"""

from __future__ import annotations

import os
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from allowlist_helpers import CALLER, NOW, ONE, files_of, item, notice
from mindstella.features.allowlist import allowlist, allowlist_edit, allowlist_records
from mindstella.features.allowlist.allowlist_records import AllowlistRecord, ChangeRoute
from mindstella.shared.errors import (
    AllowedOperationNotFoundError,
    AllowlistInvalidError,
    InvalidAllowedOperationError,
    WriteFailedError,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import FailingReplace
    from mindstella.features.allowlist.allowlist import AllowedOperation, AllowlistFiles

TOOL = ChangeRoute(type="tool", tool=CALLER)
BROKEN = ONE.replace("path: /work/repo", "path: /")


def _add(
    files: AllowlistFiles,
    *places: str,
    operation: str = "サーバーの停止",
    reason: str = "検証のため",
    new_id: Callable[[], str] = lambda: "AO-0000000a",
) -> dict[str, object]:
    """項目を追加する。場所を省くと /work/app にする。"""
    return allowlist_edit.add_allowed_operation(
        files,
        operation=operation,
        places=places or ("/work/app",),
        reason=reason,
        caller=CALLER,
        now=lambda: NOW,
        new_id=new_id,
    )


def _operations(files: AllowlistFiles) -> tuple[AllowedOperation, ...]:
    """今の一覧の項目を返却する。"""
    return allowlist.read_allowlist(files.path, home=files.home).operations


def _remember(files: AllowlistFiles) -> None:
    """今の一覧を、変更の記録の前回の内容にする。"""
    record = AllowlistRecord(status="valid", operations=_operations(files), notices=())
    allowlist_records.write_record(files.state_root, record)


def test_add_allowed_operation(tmp_path: Path) -> None:
    """場所を正規化して追加し、変更を記録する（正常系）。"""
    # 準備
    files = files_of(tmp_path)
    files.path.parent.rmdir()
    # 実行
    result = _add(files, "/work//app/", "/work/app", "/work/b/../c", operation=" サーバーの停止 ")
    # 検証
    added = replace(
        item(10, "サーバーの停止", "/work/app", "/work/c"), reason="検証のため", added_on="2027-01-01"
    )
    assert result == {
        "item": {
            "id": "AO-0000000a",
            "operation": "サーバーの停止",
            "places": [{"path": "/work/app"}, {"path": "/work/c"}],
            "reason": "検証のため",
            "added_on": "2027-01-01",
        },
        "changed": True,
        "path": str(files.path),
    }
    assert _operations(files) == (added,)
    assert allowlist_records.read_record(files.state_root) == AllowlistRecord(
        status="valid", operations=(added,), notices=(notice("added", added, TOOL),)
    )


def test_add_allowed_operation_when_already_registered(tmp_path: Path) -> None:
    """場所の並び順が違う同じ項目があれば、書き込まずに返却する（正常系）。"""
    # 準備
    text = ONE.replace("      - path: /work/repo\n", "      - path: /work/a\n      - path: /work/b\n")
    files = files_of(tmp_path, text)
    # 実行
    result = _add(files, "/work/b", "/work/a", operation="origin への git push")
    # 検証
    assert result["changed"] is False
    assert result["item"] == allowlist.dump_operations([item(1, "origin への git push", "/work/a", "/work/b")])["operations"][0]
    assert files.path.read_text(encoding="utf-8") == text


def test_add_allowed_operation_when_id_duplicated(tmp_path: Path) -> None:
    """一覧・前回の内容・通知待ちのどれとも重ならない ID にする（正常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    record = AllowlistRecord(status="valid", operations=(item(1), item(2)), notices=(notice("removed", item(3)),))
    allowlist_records.write_record(files.state_root, record)
    ids = iter(["AO-00000001", "AO-00000002", "AO-00000003", "AO-00000004"])
    # 実行
    _add(files, new_id=lambda: next(ids))
    # 検証
    assert [operation.id for operation in _operations(files)] == ["AO-00000001", "AO-00000004"]


def test_add_allowed_operation_when_file_edited_before(tmp_path: Path) -> None:
    """直接の変更を、ツールの変更より前に記録する（正常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    # 実行
    _add(files)
    # 検証
    record = allowlist_records.read_record(files.state_root)
    changes = [change.operation_changed for change in record.notices if change.operation_changed]
    assert [(change.item.id, change.route.type) for change in changes] == [
        ("AO-00000001", "file_edit"),
        ("AO-0000000a", "tool"),
    ]


def test_add_allowed_operation_when_link(tmp_path: Path) -> None:
    """リンクを残して、リンク先を置き換える（正常系）。"""
    # 準備
    files = files_of(tmp_path)
    real = tmp_path / "real.yaml"
    real.write_text(ONE, encoding="utf-8")
    files.path.symlink_to(real)
    # 実行
    _add(files)
    # 検証
    assert files.path.is_symlink()
    assert "AO-0000000a" in real.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("given", "argument"),
    [
        pytest.param({"operation": ""}, "operation", id="empty"),
        pytest.param({"operation": "あ" * 401}, "operation", id="too-long"),
        pytest.param({"operation": "a\nb"}, "operation", id="newline"),
        pytest.param({"reason": " "}, "reason", id="reason"),
    ],
)
def test_add_allowed_operation_when_text_invalid(
    tmp_path: Path, given: dict[str, str], argument: str
) -> None:
    """文の決まりに反する引数を断る（異常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    _remember(files)
    # 実行・検証
    with pytest.raises(InvalidAllowedOperationError, match=argument):
        _add(files, **given)
    assert files.path.read_text(encoding="utf-8") == ONE
    assert allowlist_records.read_record(files.state_root).notices == ()


@pytest.mark.parametrize("place", ["work", "~/repo", "/", "/mnt/c", "{home}", "{home}/.."])
def test_add_allowed_operation_when_place_invalid(tmp_path: Path, place: str) -> None:
    """指定できない場所を、正規化する前の値で示して断る（異常系）。"""
    # 準備
    files = files_of(tmp_path)
    given = place.format(home=files.home)
    # 実行・検証
    with pytest.raises(InvalidAllowedOperationError, match=r"places\[1\]\.path") as caught:
        _add(files, "/work/app", given)
    assert given in "\n".join([str(caught.value), *caught.value.lines])
    assert not files.path.exists()


def test_add_allowed_operation_when_no_place(tmp_path: Path) -> None:
    """場所が無ければ断る（異常系）。"""
    # 準備
    files = files_of(tmp_path)
    # 実行・検証
    with pytest.raises(InvalidAllowedOperationError, match="places"):
        allowlist_edit.add_allowed_operation(files, operation="a", places=(), reason="b", caller=CALLER)


def test_add_allowed_operation_when_allowlist_invalid(tmp_path: Path) -> None:
    """誤りのある一覧を書き換えず、誤りを 1 回のみ記録する（異常系）。"""
    # 準備
    files = files_of(tmp_path, BROKEN)
    # 実行・検証
    with pytest.raises(AllowlistInvalidError, match="AO-00000001"):
        _add(files)
    with pytest.raises(AllowlistInvalidError, match=str(files.path)):
        _add(files)
    assert files.path.read_text(encoding="utf-8") == BROKEN
    record = allowlist_records.read_record(files.state_root)
    assert [pending.type for pending in record.notices] == ["file_invalid"]


def test_add_allowed_operation_when_write_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing_replace: FailingReplace
) -> None:
    """置き換えに失敗したら、前の中身のままにする（異常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    monkeypatch.setattr(os, "replace", failing_replace("allowed-operations.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=str(files.path)):
        _add(files)
    assert files.path.read_text(encoding="utf-8") == ONE
    assert [path.name for path in files.path.parent.iterdir()] == ["allowed-operations.yaml"]


def test_add_allowed_operation_when_record_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """追加した後に記録を書き込めなければ、ログに記録して成功にする（正常系）。"""
    # 準備
    files = files_of(tmp_path)
    monkeypatch.setattr(os, "replace", failing_replace("allowed-operations.json"))
    # 実行
    result = _add(files)
    # 検証
    assert result["changed"] is True
    assert len(_operations(files)) == 1
    assert [record.message for record in caplog.records] == ["mindstella.allowlist.record_failed"]


def test_add_allowed_operation_when_edited_once(tmp_path: Path) -> None:
    """置き換える前に編集されたら、1 回やり直す（正常系）。"""
    # 準備
    files = files_of(tmp_path)
    edits = iter([ONE])

    def new_id() -> str:
        """1 回目のみ、利用者が編集したことにする。"""
        files.path.write_text(next(edits, ONE), encoding="utf-8")
        return "AO-0000000a"

    # 実行
    _add(files, new_id=new_id)
    # 検証
    assert [operation.id for operation in _operations(files)] == ["AO-00000001", "AO-0000000a"]


def test_add_allowed_operation_when_edited_twice(tmp_path: Path) -> None:
    """続けて編集されたら、書き換えずに失敗する（異常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    texts = iter([f"{ONE}# 1\n", f"{ONE}# 2\n"])

    def new_id() -> str:
        """毎回、利用者が編集したことにする。"""
        files.path.write_text(next(texts), encoding="utf-8")
        return "AO-0000000a"

    # 実行・検証
    with pytest.raises(WriteFailedError):
        _add(files, new_id=new_id)
    assert files.path.read_text(encoding="utf-8") == f"{ONE}# 2\n"


@pytest.mark.parametrize(("text", "count"), [pytest.param(ONE, 1, id="one"), pytest.param(None, 0, id="missing")])
def test_list_allowed_operations(tmp_path: Path, text: str | None, count: int) -> None:
    """全ての項目と場所を返却し、何も書き込まない（正常系）。"""
    # 準備
    files = files_of(tmp_path, text)
    # 実行
    result = allowlist_edit.list_allowed_operations(files)
    # 検証
    expected = allowlist.dump_operations([item()] * count)
    assert result == {**expected, "path": str(files.path)}
    assert files.path.exists() is (text is not None)
    assert list(files.state_root.iterdir()) == []


def test_list_allowed_operations_when_invalid(tmp_path: Path) -> None:
    """誤っている箇所を示す（異常系）。"""
    # 準備
    files = files_of(tmp_path, BROKEN)
    # 実行・検証
    with pytest.raises(AllowlistInvalidError, match="AO-00000001"):
        allowlist_edit.list_allowed_operations(files)
    assert list(files.state_root.iterdir()) == []


def test_remove_allowed_operation(tmp_path: Path) -> None:
    """指定した項目のみを削除し、ファイルを残す（正常系）。"""
    # 準備
    other = ONE.replace("AO-00000001", "AO-00000002").removeprefix("operations:\n")
    files = files_of(tmp_path, ONE + other)
    _remember(files)
    # 実行
    result = allowlist_edit.remove_allowed_operation(
        files, operation_id="AO-00000001", caller=CALLER, now=lambda: NOW
    )
    left = _operations(files)
    allowlist_edit.remove_allowed_operation(
        files, operation_id="AO-00000002", caller=CALLER, now=lambda: NOW
    )
    # 検証
    assert result == {"item": allowlist.dump_operations([item()])["operations"][0], "path": str(files.path)}
    assert left == (item(2),)
    assert files.path.read_text(encoding="utf-8") == "operations: []\n"
    assert allowlist_records.read_record(files.state_root).notices == (
        notice("removed", item(1), TOOL),
        notice("removed", item(2), TOOL),
    )


def test_remove_allowed_operation_when_not_found(tmp_path: Path) -> None:
    """無い ID を断る（異常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    # 実行・検証
    with pytest.raises(AllowedOperationNotFoundError, match="AO-0000000f"):
        allowlist_edit.remove_allowed_operation(files, operation_id="AO-0000000f", caller=CALLER)
    assert files.path.read_text(encoding="utf-8") == ONE


def test_remove_allowed_operation_when_allowlist_invalid(tmp_path: Path) -> None:
    """誤りのある一覧を書き換えない（異常系）。"""
    # 準備
    files = files_of(tmp_path, BROKEN)
    # 実行・検証
    with pytest.raises(AllowlistInvalidError):
        allowlist_edit.remove_allowed_operation(files, operation_id="AO-00000001", caller=CALLER)
    assert files.path.read_text(encoding="utf-8") == BROKEN


def test_remove_allowed_operation_when_write_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing_replace: FailingReplace
) -> None:
    """置き換えに失敗したら、前の中身のままにする（異常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    monkeypatch.setattr(os, "replace", failing_replace("allowed-operations.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        allowlist_edit.remove_allowed_operation(files, operation_id="AO-00000001", caller=CALLER)
    assert files.path.read_text(encoding="utf-8") == ONE
