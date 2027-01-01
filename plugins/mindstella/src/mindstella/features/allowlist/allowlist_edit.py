"""MCP のツールからの許可の一覧の追加・参照・削除を、変更の記録と同じ鍵の中で実行する。"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.features.allowlist import allowlist_records
from mindstella.features.allowlist.allowlist import (
    AllowedOperation,
    AllowedPlace,
    dump_operation,
    dump_operations,
    local_now,
    new_operation_id,
    place_problem,
    read_allowlist,
    text_problem,
)
from mindstella.shared import state
from mindstella.shared.errors import (
    AllowedOperationNotFoundError,
    AllowlistInvalidError,
    InvalidAllowedOperationError,
    WriteFailedError,
)
from mindstella.shared.path_scope import normalized_path
from mindstella.shared.store import dump_yaml, remove_files, write_failed, write_temp

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from mindstella.features.allowlist.allowlist import AllowlistFiles
    from mindstella.features.allowlist.allowlist_records import AllowlistRecord, ToolCaller

logger = logging.getLogger("mindstella.allowlist")

# 利用者の編集と競合した場合を含めて、書き換えを試みる回数
_ATTEMPTS = 2


@dataclass(frozen=True, slots=True, kw_only=True)
class _Edit:
    """一覧の書き換え 1 回の内容。"""

    operations: tuple[AllowedOperation, ...]
    action: Literal["added", "removed"]
    item: AllowedOperation


def add_allowed_operation(
    files: AllowlistFiles,
    *,
    operation: str,
    places: Sequence[str],
    reason: str,
    caller: ToolCaller,
    now: Callable[[], datetime] = local_now,
    new_id: Callable[[], str] = new_operation_id,
) -> dict[str, object]:
    """項目を追加し、`item`・`changed`・`path` を返却する。同じ内容の項目があれば、書き込まずにその項目を返却する。

    `new_id` の値が、今の一覧・前回の内容・通知待ちのどれかと重なる場合は、重ならない値になるまで生成し直す。
    引数の誤りは InvalidAllowedOperationError、一覧の書式の誤りは AllowlistInvalidError、書き込みの失敗は WriteFailedError。
    """
    operation, reason = operation.strip(), reason.strip()
    for argument, text in (("operation", operation), ("reason", reason)):
        problem = text_problem(text)
        if problem is not None:
            raise InvalidAllowedOperationError(argument, text, problem)
    paths = _checked_places(places, files.home)
    registered: list[AllowedOperation] = []

    def decide(record: AllowlistRecord) -> _Edit | None:
        """今の一覧に追加する。同じ内容の項目があれば書き換えない。"""
        registered.clear()
        registered.extend(
            item
            for item in record.operations
            if item.operation == operation and {place.path for place in item.places} == set(paths)
        )
        if registered:
            return None
        item = AllowedOperation(
            id=_unused_id(record, new_id),
            operation=operation,
            places=tuple(AllowedPlace(path=path) for path in paths),
            reason=reason,
            added_on=now().date().isoformat(),
        )
        return _Edit(operations=(*record.operations, item), action="added", item=item)

    edit = _change(files, decide, caller=caller, now=now)
    item = registered[0] if edit is None else edit.item
    return {"item": dump_operation(item), "changed": edit is not None, "path": str(files.path)}


def list_allowed_operations(files: AllowlistFiles) -> dict[str, object]:
    """全ての項目と一覧のファイルの場所を、`operations`・`path` で返却する。書式の誤りは AllowlistInvalidError。"""
    current = read_allowlist(files.path, home=files.home)
    if current.error is not None:
        raise AllowlistInvalidError(files.path, current.error)
    return {**dump_operations(current.operations), "path": str(files.path)}


def remove_allowed_operation(
    files: AllowlistFiles,
    *,
    operation_id: str,
    caller: ToolCaller,
    now: Callable[[], datetime] = local_now,
) -> dict[str, object]:
    """項目を削除し、`item`・`path` を返却する。

    ID が無い場合は AllowedOperationNotFoundError、一覧の書式の誤りは AllowlistInvalidError、書き込みの失敗は WriteFailedError。
    """
    def decide(record: AllowlistRecord) -> _Edit:
        """今の一覧から除く。"""
        found = next((item for item in record.operations if item.id == operation_id), None)
        if found is None:
            raise AllowedOperationNotFoundError(operation_id)
        left = tuple(item for item in record.operations if item.id != operation_id)
        return _Edit(operations=left, action="removed", item=found)

    edit = _change(files, decide, caller=caller, now=now)
    return {"item": dump_operation(edit.item), "path": str(files.path)}


def _checked_places(places: Sequence[str], home: Path) -> list[str]:
    """場所を検査し、正規化して、重なりを除く。"""
    if not places:
        argument = "places"
        raise InvalidAllowedOperationError(argument, "[]", "1 件以上を指定してください")
    for index, path in enumerate(places):
        problem = place_problem(path, home=home)
        if problem is not None:
            argument = f"places[{index}].path"
            raise InvalidAllowedOperationError(argument, path, problem)
    return list(dict.fromkeys(normalized_path(path) for path in places))


def _unused_id(record: AllowlistRecord, new_id: Callable[[], str]) -> str:
    """今の一覧と、通知待ちの変更のどれとも重ならない ID を生成する。"""
    changed = [notice.operation_changed.item for notice in record.notices if notice.operation_changed]
    used = {item.id for item in (*record.operations, *changed)}
    while (created := new_id()) in used:
        pass
    return created


def _change[T: (_Edit, _Edit | None)](
    files: AllowlistFiles,
    decide: Callable[[AllowlistRecord], T],
    *,
    caller: ToolCaller,
    now: Callable[[], datetime],
) -> T:
    """鍵の中で、直接の変更を記録してから一覧を書き換え、ツールの変更を記録する。`decide` は、今の一覧から書き換える内容を決める。"""
    try:
        with state.allowlist_lock(files.state_root):
            for _ in range(_ATTEMPTS):
                current = read_allowlist(files.path, home=files.home)
                record = allowlist_records.read_record(files.state_root)
                latest = allowlist_records.with_file_edits(record, current, now=now())
                if latest != record:
                    allowlist_records.write_record(files.state_root, latest)
                if current.error is not None:
                    raise AllowlistInvalidError(files.path, current.error)
                edit = decide(latest)
                if edit is None:
                    return edit
                text = dump_yaml(dump_operations(edit.operations))
                if _replace_unchanged(files.path, current.content, text):
                    _record_change(files, latest, edit, caller, now())
                    return edit
    except OSError as error:
        raise write_failed(files.path, error) from error
    msg = f"ほかから続けて書き換えられたため、書き込みませんでした: {files.path}（再度呼び出してください）"
    raise WriteFailedError(msg)


def _replace_unchanged(path: Path, expected: bytes | None, text: str) -> bool:
    """読み込んだ後に編集されていなければ、置き換える。シンボリックリンクはリンク先を置き換える。置き換えたかを返却する。"""
    target = Path(os.path.realpath(path))
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = write_temp(target, text)
    try:
        latest = target.read_bytes() if target.exists() else None
        if latest != expected:
            return False
        os.replace(temp, target)
    finally:
        # 置き換えた後は、一時ファイルが無い
        remove_files([temp])
    return True


def _record_change(
    files: AllowlistFiles, record: AllowlistRecord, edit: _Edit, caller: ToolCaller, now: datetime
) -> None:
    """ツールの変更を記録する。失敗しても、次の見回りが直接の変更として通知するため、例外を送出しない。"""
    updated = allowlist_records.with_tool_change(
        record, edit.operations, action=edit.action, item=edit.item, caller=caller, now=now
    )
    try:
        allowlist_records.write_record(files.state_root, updated)
    except OSError:
        logger.exception("mindstella.allowlist.record_failed")
