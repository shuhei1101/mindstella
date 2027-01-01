"""届いた通知のコメントを取り込まずに応答を終えようとしたかを判定し、AI に伝える文を作る。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from mindstella.features.sessions.claude_input import input_records
from mindstella.features.sessions.claude_input.input_records import CommentSend
from mindstella.shared import prompt_files
from mindstella.shared.plugin_paths import PROMPTS_DIR

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from mindstella.features.sessions.claude_input.input_records import InputRecord
    from mindstella.shared.state import SessionState

# 応答の終了を止めて AI に伝える文のプロンプトファイル
PROMPT_FILE = PROMPTS_DIR / "session-stop.yaml"


@dataclass(frozen=True, slots=True, kw_only=True)
class StopBlock:
    """応答の終了を止める内容。"""

    # AI に伝える文
    reason: str
    # 取り込んでいないコメントの件数
    comments: int
    # 利用者が案を選んだ検討事項の件数
    choices: int


def may_block(current: SessionState, event: Mapping[str, object]) -> bool:
    """取り込んでいない送信を参照する前に、出来事とセッションの状態から、終了を止められるかを返却する。"""
    return (
        current.status == "running"
        and not current.close_pending
        # 終了を止めた後の応答は、もう止めない。項目が無ければ、止めた後かを判定できない
        and event.get("stop_hook_active") is False
        and event.get("background_tasks") == []
        and event.get("session_crons") == []
    )


def find_block_reason(folder: Path, record: InputRecord | None) -> StopBlock | None:
    """届いた通知の送信が取り込まれていなければ、止める内容を返却する。止めなければ None。"""
    # 通知が届いていないか、まだ待ち行列にあるか、利用者が通知の応答を止めた
    if (
        record is None
        or not record.last_input.delivered
        or record.last_input.prompt_id is None
        or input_records.is_interrupted(record)
    ):
        return None
    notified = set(record.last_input.sends)
    left = [send for send in input_records.pending_sends(folder) if send in notified]
    if not left:
        return None
    comments = sum(isinstance(send, CommentSend) for send in left)
    choices = len(left) - comments
    return StopBlock(
        reason=render_stop_reason(comments=comments, choices=choices), comments=comments, choices=choices
    )


def render_stop_reason(*, comments: int, choices: int) -> str:
    """取り込んでいない件数から、AI に伝える文を描く。"""
    return prompt_files.render_context({"comments": comments, "choices": choices}, prompt_file=PROMPT_FILE)
