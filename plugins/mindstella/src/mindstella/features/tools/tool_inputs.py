"""複数件を受ける MCP のツールの、件ごとの引数の型。

文字数と件数はここで検証しない。文字数の誤りは件ごとのエラーに、件数の誤りはツールの引数の誤りにするため、処理する側が確認する。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _ToolItem(BaseModel):
    """件ごとの引数の共通の設定（書き換えず、知らないキーを受けない）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")


class AdoptItem(_ToolItem):
    """`adopt` の `items` の 1 件。"""

    id: str
    key: str


class PlaceItem(_ToolItem):
    """`add_allowed_operation` の `places` の 1 件。"""

    path: str


class FeedbackItem(_ToolItem):
    """`reply`・`set_thread_status`・`update_thread` の件の `feedback`。"""

    status: Literal["registered", "none"]
    tasks: list[str] | None = None


class ReplyItem(_ToolItem):
    """`reply` の `items` の 1 件。"""

    id: str
    body: str
    summary: str
    take: bool = True
    feedback: FeedbackItem | None = None


class StatusItem(_ToolItem):
    """`set_thread_status` の `items` の 1 件。"""

    id: str
    status: Literal["open", "closed", "keep"]
    reason: str | None = None
    take: bool = False
    feedback: FeedbackItem | None = None


class UpdateItem(_ToolItem):
    """`update_thread` の `items` の 1 件。"""

    id: str
    summary: str | None = None
    tags: list[str] | None = None
    take: bool = False
    feedback: FeedbackItem | None = None
