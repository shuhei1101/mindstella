"""MCP のツールからの許可の一覧の追加・参照・削除を、変更の記録と同じ鍵の中で実行する。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mindstella.features.allowlist.allowlist import local_now, new_operation_id

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from datetime import datetime

    from mindstella.features.allowlist.allowlist import AllowlistFiles
    from mindstella.features.allowlist.allowlist_records import ToolCaller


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
    raise NotImplementedError


def list_allowed_operations(files: AllowlistFiles) -> dict[str, object]:
    """全ての項目と一覧のファイルの場所を、`operations`・`path` で返却する。書式の誤りは AllowlistInvalidError。"""
    raise NotImplementedError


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
    raise NotImplementedError
