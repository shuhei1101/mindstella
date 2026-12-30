"""起動メッセージが届いたか・割り込みで止められたか（`first-message.json`）を、出来事と送信から求めて読み書きする。

時刻の経過と画面の参照は扱わない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from state import SessionState

# 起動の後に常駐サーバーが貼る起動メッセージ
FIRST_MESSAGE = "[mindstella] MindStella のセッションを起動しました"

# 起動メッセージの状況（届いていない・届いた・割り込みで止めた）
FirstMessageStatus = Literal["pending", "delivered", "interrupted"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FirstMessageRecord:
    """今回の起動で入力した起動メッセージの状況。"""

    # MindStella のセッションの ID
    session: str
    status: FirstMessageStatus
    # 起動メッセージを処理した応答の ID（届いていないか、フックの入力に無ければ None）
    prompt_id: str | None
    # 取り込んでいない送信が無い状態で、端末へ入力できないことを通知したか
    input_failed_notified: bool


def is_first_message(text: str) -> bool:
    """入力欄の文字が、空白と改行を除いて、起動メッセージの全体と一致するかを返却する。"""
    raise NotImplementedError


def read_first_message_record(
    root: Path, workspace_id: str, current: SessionState
) -> FirstMessageRecord | None:
    """起動メッセージの状況を読み込む。無いか、別の MindStella のセッションの記録なら None。"""
    raise NotImplementedError


def start_first_message(root: Path, workspace_id: str, session_id: str) -> None:
    """起動メッセージを貼る前に、前の起動の記録を、届いていない状態の新規の記録に置き換える。"""
    raise NotImplementedError


def update_first_message_record(
    root: Path,
    workspace_id: str,
    current: SessionState,
    change: Callable[[FirstMessageRecord | None], FirstMessageRecord | None],
) -> FirstMessageRecord | None:
    """起動メッセージの状況を、今の値を引き渡した関数で書き換える。None が返れば書き換えない。"""
    raise NotImplementedError


def next_for_new_send(
    record: FirstMessageRecord | None,
    session_id: str,
    *,
    remains: bool | None,
    is_responding: bool,
) -> FirstMessageRecord | None:
    """新規の送信が届いた後の状況を返却する。`remains` は起動メッセージが入力欄にあるかで、入力欄を参照できなければ None。"""
    raise NotImplementedError


def next_for_event(
    record: FirstMessageRecord, kind: str, event: Mapping[str, object]
) -> FirstMessageRecord:
    """応答の始まりか割り込みの出来事を受けた後の状況を返却する。起動メッセージの応答でなければ変えない。"""
    raise NotImplementedError


def mark_interrupted(record: FirstMessageRecord) -> FirstMessageRecord:
    """届いた起動メッセージが入力欄に戻った場合の、割り込みで止めた状況を返却する。"""
    raise NotImplementedError
