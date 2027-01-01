"""許可の一覧の前回の内容と通知待ちの変更（`allowed-operations.json`）の型を定め、差分を求めて読み書きする。

鍵は呼び出す側が取る。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.allowlist.allowlist import dump_operation, operation_of
from mindstella.shared import state
from mindstella.shared.store import as_dict, as_list, as_str, as_str_or_none

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import AllowedOperation, Allowlist

logger = logging.getLogger("mindstella.allowlist")

# 一覧の状態
type AllowlistStatus = Literal["valid", "invalid"]

# 項目の変更の種類
type ChangeAction = Literal["added", "updated", "removed"]

# 変更の種類ごとの、通知とログの文言
CHANGE_LABELS: dict[ChangeAction, str] = {"added": "追加", "updated": "変更", "removed": "削除"}

# 通知待ちの件数の上限
PENDING_LIMIT = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCaller:
    """ツールを呼び出した Claude Code のセッション。特定できない値は None。"""

    cwd: str | None
    claude_session_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ChangeRoute:
    """変更した経路。"""

    type: Literal["tool", "file_edit"]
    # type が tool の場合のみ持つ
    tool: ToolCaller | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class OperationChange:
    """項目 1 件の変更。"""

    action: ChangeAction
    # 追加・変更では変更後、削除では削除前の項目
    item: AllowedOperation
    route: ChangeRoute


@dataclass(frozen=True, slots=True, kw_only=True)
class FileInvalid:
    """一覧のファイルの書式の誤り。"""

    detail: str


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingNotice:
    """まだ送信していない通知の要素 1 件。種類と同じ名前のフィールドのみが値を持つ。"""

    type: Literal["operation_changed", "file_invalid"]
    # タイムゾーン付きの ISO 8601
    occurred_at: str
    operation_changed: OperationChange | None = None
    file_invalid: FileInvalid | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowlistRecord:
    """変更の記録。"""

    status: AllowlistStatus
    # 最後に使用できた一覧の項目
    operations: tuple[AllowedOperation, ...]
    # 起きた順に並ぶ
    notices: tuple[PendingNotice, ...]


# 記録が無いか、読み込めない場合の記録
_INITIAL = AllowlistRecord(status="valid", operations=(), notices=())


def read_record(state_root: Path) -> AllowlistRecord:
    """変更の記録を読み込む。無いか読み込めない場合は、`valid` で項目も通知待ちも 0 件の記録を返却する。"""
    try:
        data = state.read_allowlist_record(state_root)
        # 記録が無い: 今の全ての項目を、直接の変更として扱う
        if data is None:
            return _INITIAL
        return _record_of(data)
    except (OSError, ValueError, TypeError, KeyError) as error:
        logger.warning("mindstella.allowlist.record_unreadable", extra={"reason": type(error).__name__})
        return _INITIAL


def write_record(state_root: Path, record: AllowlistRecord) -> None:
    """変更の記録を書き込む。通知待ちが PENDING_LIMIT を超えた分は、先に起きた要素から、内容をログに記録して除く。"""
    over = max(len(record.notices) - PENDING_LIMIT, 0)
    for notice in record.notices[:over]:
        logger.warning("通知待ちの件数の上限を超えたため、通知せずに除く: %s", log_line(notice))
    data: dict[str, object] = {
        "status": record.status,
        "operations": [dump_operation(operation) for operation in record.operations],
        "notices": [_notice_data(notice) for notice in record.notices[over:]],
    }
    state.write_allowlist_record(state_root, data)


def with_file_edits(record: AllowlistRecord, current: Allowlist, *, now: datetime) -> AllowlistRecord:
    """前回の内容と今の一覧の違いを、直接の変更として加えた記録を返却する。違いが無ければ同じ値を返却する。"""
    occurred_at = now.isoformat(timespec="seconds")
    if current.error is not None:
        # 誤りの内容が変わっても、修正されるまで 1 回のみ通知する
        if record.status == "invalid":
            return record
        invalid = PendingNotice(
            type="file_invalid", occurred_at=occurred_at, file_invalid=FileInvalid(detail=current.error)
        )
        return replace(record, status="invalid", notices=(*record.notices, invalid))
    before = {operation.id: operation for operation in record.operations}
    after = {operation.id: operation for operation in current.operations}
    changes: list[tuple[ChangeAction, AllowedOperation]] = []
    for operation_id, operation in before.items():
        latest = after.get(operation_id)
        if latest is None:
            changes.append(("removed", operation))
        elif _identity(latest) != _identity(operation):
            changes.append(("updated", latest))
    for operation in current.operations:
        if operation.id not in before:
            changes.append(("added", operation))
    notices = tuple(
        _changed(action, item, ChangeRoute(type="file_edit"), occurred_at) for action, item in changes
    )
    return AllowlistRecord(
        status="valid", operations=current.operations, notices=(*record.notices, *notices)
    )


def with_tool_change(
    record: AllowlistRecord,
    operations: Sequence[AllowedOperation],
    *,
    action: Literal["added", "removed"],
    item: AllowedOperation,
    caller: ToolCaller,
    now: datetime,
) -> AllowlistRecord:
    """ツールでの変更 1 件と、変更後の内容を加えた記録を返却する。"""
    notice = _changed(
        action, item, ChangeRoute(type="tool", tool=caller), now.isoformat(timespec="seconds")
    )
    return replace(record, operations=tuple(operations), notices=(*record.notices, notice))


def without_notices(record: AllowlistRecord, finished: Sequence[PendingNotice]) -> AllowlistRecord:
    """送信を終えた要素と同じ値の要素を、1 件ずつ除いた記録を返却する。"""
    left = list(record.notices)
    for notice in finished:
        # 件数の上限を超えて、先に除かれている場合がある
        if notice in left:
            left.remove(notice)
    return replace(record, notices=tuple(left))


def log_line(notice: PendingNotice) -> str:
    """通知せずに除く要素の内容を、ログの 1 行にする。"""
    if notice.operation_changed is not None:
        change = notice.operation_changed
        return f"{CHANGE_LABELS[change.action]}: {change.item.operation}（{change.item.id}）"
    detail = "" if notice.file_invalid is None else notice.file_invalid.detail
    return f"書式の誤り: {detail}"


def _changed(
    action: ChangeAction, item: AllowedOperation, route: ChangeRoute, occurred_at: str
) -> PendingNotice:
    """項目の変更の、通知待ちの要素を作る。"""
    return PendingNotice(
        type="operation_changed",
        occurred_at=occurred_at,
        operation_changed=OperationChange(action=action, item=item, route=route),
    )


def _identity(operation: AllowedOperation) -> tuple[object, ...]:
    """場所の並び順を除いた、項目の内容を返却する。"""
    places = frozenset(place.path for place in operation.places)
    return operation.operation, places, operation.reason, operation.added_on


def _notice_data(notice: PendingNotice) -> dict[str, object]:
    """要素を、種類と同じ名前のキーのみを持つ辞書にする。"""
    data: dict[str, object] = {"type": notice.type, "occurred_at": notice.occurred_at}
    if notice.operation_changed is not None:
        change = notice.operation_changed
        route: dict[str, object] = {"type": change.route.type}
        if change.route.tool is not None:
            caller = change.route.tool
            route["tool"] = {"cwd": caller.cwd, "claude_session_id": caller.claude_session_id}
        data["operation_changed"] = {
            "action": change.action,
            "item": dump_operation(change.item),
            "route": route,
        }
    if notice.file_invalid is not None:
        data["file_invalid"] = {"detail": notice.file_invalid.detail}
    return data


def _record_of(data: dict[str, object]) -> AllowlistRecord:
    """保存した辞書を記録にする。構造が違えば KeyError・TypeError・ValueError。"""
    return AllowlistRecord(
        status=cast("AllowlistStatus", _one_of(data["status"], ("valid", "invalid"))),
        operations=tuple(operation_of(row) for row in _rows(data["operations"])),
        notices=tuple(_notice_of(row) for row in _rows(data["notices"])),
    )


def _rows(value: object) -> list[dict[str, object]]:
    """辞書の並びを返却する。辞書でない要素があれば TypeError。"""
    return [as_dict(row) for row in as_list(value)]


def _notice_of(data: dict[str, object]) -> PendingNotice:
    """`notices[]` の辞書を要素にする。"""
    occurred_at = as_str(data["occurred_at"])
    if _one_of(data["type"], ("operation_changed", "file_invalid")) == "file_invalid":
        detail = as_str(as_dict(data["file_invalid"])["detail"])
        return PendingNotice(
            type="file_invalid", occurred_at=occurred_at, file_invalid=FileInvalid(detail=detail)
        )
    change = as_dict(data["operation_changed"])
    action = cast("ChangeAction", _one_of(change["action"], tuple(CHANGE_LABELS)))
    return _changed(
        action, operation_of(as_dict(change["item"])), _route_of(as_dict(change["route"])), occurred_at
    )


def _route_of(data: dict[str, object]) -> ChangeRoute:
    """`route` の辞書を経路にする。"""
    if _one_of(data["type"], ("tool", "file_edit")) == "file_edit":
        return ChangeRoute(type="file_edit")
    tool = as_dict(data["tool"])
    caller = ToolCaller(
        cwd=as_str_or_none(tool["cwd"]), claude_session_id=as_str_or_none(tool["claude_session_id"])
    )
    return ChangeRoute(type="tool", tool=caller)


def _one_of(value: object, allowed: tuple[str, ...]) -> str:
    """決めた値のどれかであることを確認する。違えば ValueError。"""
    if value not in allowed:
        msg = f"使用できない値です: {value}"
        raise ValueError(msg)
    return as_str(value)
