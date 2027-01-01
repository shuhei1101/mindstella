"""許可の一覧の前回の内容と通知待ちの変更（`allowed-operations.json`）の型を定め、差分を求めて読み書きする。

鍵は呼び出す側が取る。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import AllowedOperation, Allowlist

# 一覧の状態
type AllowlistStatus = Literal["valid", "invalid"]

# 項目の変更の種類
type ChangeAction = Literal["added", "updated", "removed"]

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


def read_record(state_root: Path) -> AllowlistRecord:
    """変更の記録を読み込む。無いか読み込めない場合は、`valid` で項目も通知待ちも 0 件の記録を返却する。"""
    raise NotImplementedError


def write_record(state_root: Path, record: AllowlistRecord) -> None:
    """変更の記録を書き込む。通知待ちが PENDING_LIMIT を超えた分は、先に起きた要素から、内容をログに記録して除く。"""
    raise NotImplementedError


def with_file_edits(record: AllowlistRecord, current: Allowlist, *, now: datetime) -> AllowlistRecord:
    """前回の内容と今の一覧の違いを、直接の変更として加えた記録を返却する。違いが無ければ同じ値を返却する。"""
    raise NotImplementedError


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
    raise NotImplementedError


def without_notices(record: AllowlistRecord, finished: Sequence[PendingNotice]) -> AllowlistRecord:
    """送信を終えた要素と同じ値の要素を、1 件ずつ除いた記録を返却する。"""
    raise NotImplementedError


def log_line(notice: PendingNotice) -> str:
    """通知せずに除く要素の内容を、ログの 1 行にする。"""
    raise NotImplementedError
