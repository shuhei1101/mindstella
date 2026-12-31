"""画面の状態のアイコンとセッションの情報に出す値を、記録と会話の記録から求める。

何も書き込まず、tmux と claude-balancer を呼ばない。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.claude_input.response_records import ResponseRecord
    from mindstella.features.claude_input.response_state import ResponseTracker
    from mindstella.features.claude_input.transcript_reply import LastReply
    from mindstella.shared.state import SessionState

# 作業中・バックグラウンド待ち・待機・停止
Activity = Literal["working", "background", "idle", "stopped"]


def info_values(
    current: SessionState | None,
    record: ResponseRecord | None,
    *,
    status: str,
    workspace_id: str,
    folder: Path,
    responses: ResponseTracker,
) -> dict[str, object]:
    """画面へ返却する `activity`・`balancer_account`・`context`・`model`・`current_work`・`tmux` を組み立てる。

    `status` は、落ちたかを判定した後の値。`folder` は、会話の記録を検索する作業フォルダ。
    `activity` が `stopped` なら、`context`・`model`・`current_work`・`tmux` を None にする。
    """
    raise NotImplementedError


def activity_of(
    status: str, *, responding: bool, waiting_for_choice: bool, waiting_for_work: bool
) -> Activity:
    """セッションの状態を 4 つのどれかにする。`responding` は、入力を確定してから応答の始まりが届くまでの間を含む。"""
    raise NotImplementedError


def context_values(reply: LastReply | None, record: ResponseRecord | None) -> dict[str, object] | None:
    """コンテキストの使用量・上限・割合を返却する。上限のモデルが最後の応答と異なれば、上限と割合を None にする。"""
    raise NotImplementedError


def work_values(record: ResponseRecord | None, activity: Activity, *, responding: bool) -> dict[str, object] | None:
    """今の作業を返却する。作業中に開始日時が無ければ `started_at` を None にし、作業をしていなければ None。"""
    raise NotImplementedError


def attach_command(workspace_id: str, socket: str | None) -> str:
    """端末でセッションにつながる 1 行のコマンドを返却する。既定と異なるソケットは `-S` で指定する。"""
    raise NotImplementedError


def info_mark(current: SessionState | None, folder: Path, responses: ResponseTracker) -> str:
    """ファイルの書き換えでは分からない変化（入力の確定・選択待ち・応答の後の会話の記録）を、画面への通知のために表すマーカーを返却する。"""
    raise NotImplementedError
