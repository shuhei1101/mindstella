"""MCP のツールからの許可の一覧の追加・参照・削除を、変更の記録と同じ鍵の中で実行する。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from mindstella.features.allowlist.allowlist import AllowlistFiles
    from mindstella.features.allowlist.allowlist_records import ToolCaller


def add_allowed_operation(
    files: AllowlistFiles, *, operation: str, places: Sequence[str], reason: str, caller: ToolCaller
) -> dict[str, object]:
    """項目を追加し、`item`・`changed`・`path` を返却する。同じ内容の項目があれば、書き込まずにその項目を返却する。

    引数の誤りは InvalidAllowedOperationError、一覧の書式の誤りは AllowlistInvalidError、書き込みの失敗は WriteFailedError。
    """
    raise NotImplementedError


def list_allowed_operations(files: AllowlistFiles) -> dict[str, object]:
    """全ての項目と一覧のファイルの場所を、`operations`・`path` で返却する。書式の誤りは AllowlistInvalidError。"""
    raise NotImplementedError


def remove_allowed_operation(
    files: AllowlistFiles, *, operation_id: str, caller: ToolCaller
) -> dict[str, object]:
    """項目を削除し、`item`・`path` を返却する。

    ID が無い場合は AllowedOperationNotFoundError、一覧の書式の誤りは AllowlistInvalidError、書き込みの失敗は WriteFailedError。
    """
    raise NotImplementedError
