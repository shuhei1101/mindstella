"""API のエラーで途切れた応答を再開した回数と、再開できないことの通知（`response-failure.json`）を、出来事から求めて読み書きする。

時刻の経過と画面の参照は扱わない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mindstella.features.claude_input.response_records import LastEnd
    from mindstella.shared.state import SessionState

# 再開の対象にするエラーの種類
RESUMABLE_ERROR = "server_error"

# 再開できないことを通知する理由
FailureNoticeReason = Literal["response_failed", "draft", "dialog", "input_failed"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FailureNotice:
    """再開できないことの、送信済みの通知 1 件。"""

    reason: FailureNoticeReason
    # response_failed のエラーの種類（ほかの理由では None）
    error: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResponseFailureRecord:
    """続けて失敗する間の、応答の失敗と自動の再開の状況。"""

    # MindStella のセッションの ID
    session: str
    # 失敗した時点の Claude Code の会話の ID
    claude_session_id: str
    # 再開の文が届いた回数
    resume_count: int
    notices: frozenset[FailureNotice]


def read_response_failure_record(
    root: Path, workspace_id: str, current: SessionState
) -> ResponseFailureRecord | None:
    """再開の状況を読み込む。無いか、別の MindStella のセッションの記録なら None。"""
    raise NotImplementedError


def write_response_failure_record(
    root: Path, workspace_id: str, record: ResponseFailureRecord | None
) -> None:
    """再開の状況を書き込む。None ならファイルを削除する。鍵は取らない（`state.update_session` に指定する関数の中から呼ぶ）。"""
    raise NotImplementedError


def update_response_failure_record(
    root: Path,
    workspace_id: str,
    current: SessionState,
    change: Callable[[ResponseFailureRecord | None], ResponseFailureRecord | None],
) -> ResponseFailureRecord | None:
    """再開の状況を、今の値を引き渡した関数で書き換える。None が返れば書き換えない。"""
    raise NotImplementedError


def start_record(current: SessionState) -> ResponseFailureRecord | None:
    """今の会話で、再開の回数が 0 の記録を作る。会話の ID が分からなければ None。"""
    raise NotImplementedError


def next_for_event(
    record: ResponseFailureRecord | None,
    current: SessionState,
    kind: str,
    event: Mapping[str, object],
    *,
    resume_message: str,
    by_waiting: bool,
) -> ResponseFailureRecord | None:
    """出来事の後の再開の状況を返却する。ファイルを削除する場合は None。

    `by_waiting` は、応答の始まりが、待っている作業の完了か予約の実行によるものか。
    """
    raise NotImplementedError


def will_resume(
    record: ResponseFailureRecord | None, end: LastEnd | None, *, max_attempts: int
) -> bool:
    """最後の応答の終わりが、自動の再開を待つ失敗かを返却する。"""
    raise NotImplementedError


def is_resume_message(text: str, resume_message: str) -> bool:
    """入力欄の文字が、空白と改行を除いて、再開の文の全体と一致するかを返却する。"""
    raise NotImplementedError
