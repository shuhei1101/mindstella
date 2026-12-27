"""複数件を受ける MCP のツールの、件ごとの引数の型。

文字数と件数はここで検証しない。文字数の誤りは件ごとのエラーに、件数の誤りはツールの引数の誤りにするため、処理する側が確認する。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _ToolItem(BaseModel):
    """件ごとの引数の共通の設定（書き換えず、知らないキーを受けない）。"""

    model_config = ConfigDict(frozen=True, extra="forbid")


class AdoptItem(_ToolItem):
    """`adopt` の `items` の 1 件。"""

    id: str = Field(description="検討事項の ID（例 D-1）")
    key: str = Field(description="採用する案の記号")


class FeedbackItem(_ToolItem):
    """`reply`・`set_thread_status`・`update_thread` の件の `feedback`。"""

    status: Literal["registered", "none"] = Field(
        description="registered は指摘をタスクに登録した、none は登録する指摘が無い"
    )
    tasks: list[str] | None = Field(
        default=None, description="登録したタスクの ID（1 件以上で重ならない）。registered では必須で、none では指定できない"
    )


# 件の feedback の説明
_FEEDBACK_DESCRIPTION = "取り込んだ利用者の書き込みの指摘を、タスクに登録したかの指定。省くと指定しない"


class ReplyItem(_ToolItem):
    """`reply` の `items` の 1 件。"""

    id: str = Field(description="スレッドの ID（例 TH-1）")
    body: str = Field(description="返信の本文（1〜10000 文字）")
    summary: str = Field(description="書き直した要約（1〜400 文字）")
    take: bool = Field(
        default=True,
        description="真なら既読にした取り込んでいない利用者の書き込みを取り込み済みにする",
    )
    feedback: FeedbackItem | None = Field(default=None, description=_FEEDBACK_DESCRIPTION)


class StatusItem(_ToolItem):
    """`set_thread_status` の `items` の 1 件。"""

    id: str = Field(description="スレッドの ID（例 TH-1）")
    status: Literal["open", "closed", "keep"] = Field(
        description="open はオープンに戻す、closed はクローズにする、keep はオープンのまま残すと決める"
    )
    reason: str | None = Field(
        default=None, description="状態を変えるか、残すと決めた理由（400 文字まで）。keep では必須"
    )
    take: bool = Field(
        default=False,
        description="真なら状態を変える前に、既読にした取り込んでいない利用者の書き込みを取り込み済みにする",
    )
    feedback: FeedbackItem | None = Field(default=None, description=_FEEDBACK_DESCRIPTION)


class UpdateItem(_ToolItem):
    """`update_thread` の `items` の 1 件。"""

    id: str = Field(description="スレッドの ID（例 TH-1）")
    summary: str | None = Field(default=None, description="書き直した要約（1〜400 文字）")
    tags: list[str] | None = Field(
        default=None, description="置き換えるタグ。空の一覧でタグを外す"
    )
    take: bool = Field(
        default=False,
        description="真なら既読にした取り込んでいない利用者の書き込みを取り込み済みにする",
    )
    feedback: FeedbackItem | None = Field(default=None, description=_FEEDBACK_DESCRIPTION)
