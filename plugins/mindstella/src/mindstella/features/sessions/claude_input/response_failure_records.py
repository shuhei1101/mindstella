"""API のエラーで途切れた応答を再開した回数と、再開できないことの通知（`response-failure.json`）を、出来事から求めて読み書きする。

時刻の経過と画面の参照は扱わない。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.sessions.claude_input.response_records import (
    CONTINUING_END_REASONS,
    LAUNCH_SOURCES,
)
from mindstella.shared import state
from mindstella.shared.store import as_dict, as_dicts, as_int, as_str

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mindstella.features.sessions.claude_input.response_records import LastEnd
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
    return _record_of(state.read_response_failure(root, workspace_id), current)


def write_response_failure_record(
    root: Path, workspace_id: str, record: ResponseFailureRecord | None
) -> None:
    """再開の状況を書き込む。None ならファイルを削除する。鍵は取らない（`state.update_session` に指定する関数の中から呼ぶ）。"""
    state.write_response_failure(root, workspace_id, None if record is None else _data_of(record))


def update_response_failure_record(
    root: Path,
    workspace_id: str,
    current: SessionState,
    change: Callable[[ResponseFailureRecord | None], ResponseFailureRecord | None],
) -> ResponseFailureRecord | None:
    """再開の状況を、今の値を引き渡した関数で書き換える。None が返れば書き換えない。"""
    updated: list[ResponseFailureRecord | None] = []

    def _change(data: dict[str, object] | None) -> dict[str, object] | None:
        """辞書と再開の状況を変換して、書き換える関数を適用する。"""
        record = change(_record_of(data, current))
        updated.append(record)
        # 書き換えない: 別の MindStella のセッションの記録を含めて、今の中身を残す
        return data if record is None else _data_of(record)

    state.update_response_failure(root, workspace_id, _change)
    return updated[0]


def start_record(current: SessionState) -> ResponseFailureRecord | None:
    """今の会話で、再開の回数が 0 の記録を作る。会話の ID が分からなければ None。"""
    if current.claude_session_id is None:
        return None
    return ResponseFailureRecord(
        session=current.session,
        claude_session_id=current.claude_session_id,
        resume_count=0,
        notices=frozenset(),
    )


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
    match kind:
        # 起動・終了: 続けて失敗した回数を引き継がない。会話の切り替えと圧縮では残す
        case "session_start":
            return None if event.get("source") in LAUNCH_SOURCES else record
        case "session_end":
            return record if event.get("reason") in CONTINUING_END_REASONS else None
        # 正常に終わった
        case "stop":
            return None
        case "stop_failure":
            # 今の会話で続けて失敗している: 回数を引き継ぐ
            if record is not None and record.claude_session_id == current.claude_session_id:
                return record
            return start_record(current)
        case "prompt_submit":
            return _started(
                record, current, event.get("prompt_head"), resume_message=resume_message, by_waiting=by_waiting
            )
        case _:
            return record


def will_resume(
    record: ResponseFailureRecord | None, end: LastEnd | None, *, max_attempts: int
) -> bool:
    """最後の応答の終わりが、自動の再開を待つ失敗かを返却する。"""
    return (
        record is not None
        and end is not None
        and end.type == "stop_failure"
        and end.error == RESUMABLE_ERROR
        and record.resume_count < max_attempts
    )


def is_resume_message(text: str, resume_message: str) -> bool:
    """入力欄の文字が、空白と改行を除いて、再開の文の全体と一致するかを返却する。"""
    # 入力欄の幅で折り返した行をつなぐため、空白を除いて比べる
    return _without_spaces(text) == _without_spaces(resume_message)


def _started(
    record: ResponseFailureRecord | None,
    current: SessionState,
    prompt_head: object,
    *,
    resume_message: str,
    by_waiting: bool,
) -> ResponseFailureRecord | None:
    """応答の始まりの後の再開の状況を返却する。"""
    if record is None:
        return None
    resumed = replace(record, resume_count=record.resume_count + 1)
    head = prompt_head if isinstance(prompt_head, str) else ""
    if head.startswith(resume_message):
        return resumed
    # 実行中の応答への入力の取り込みか、待っている作業による始まり: エラーが続いている間の回数を残す
    if current.responding or by_waiting:
        return record
    # 入力の先頭が届かない: 再開の文かを判定できないため、上限で必ず止まるように数える
    if not head:
        return resumed
    # 利用者の新規の入力
    return None


def _without_spaces(text: str) -> str:
    """空白と改行を除いた文字列を返却する。"""
    return re.sub(r"\s", "", text)


def _record_of(data: dict[str, object] | None, current: SessionState) -> ResponseFailureRecord | None:
    """`response-failure.json` の辞書を再開の状況にする。別の MindStella のセッションの記録なら None。"""
    if data is None or data.get("session") != current.session:
        return None
    return ResponseFailureRecord(
        session=as_str(data["session"]),
        claude_session_id=as_str(as_dict(data["failure"])["claude_session_id"]),
        resume_count=as_int(as_dict(data["resume"])["count"]),
        notices=frozenset(_notice_of(entry) for entry in as_dicts(data["notifications"])),
    )


def _notice_of(data: dict[str, object]) -> FailureNotice:
    """`notifications` の 1 件を通知にする。"""
    # 書き込むのはこのモジュールだけで、値は再開できない理由のどれかになる
    reason = cast("FailureNoticeReason", as_str(data["reason"]))
    if reason == "response_failed":
        return FailureNotice(reason=reason, error=as_str(as_dict(data["response_failed"])["error"]))
    return FailureNotice(reason=reason)


def _data_of(record: ResponseFailureRecord) -> dict[str, object]:
    """再開の状況を `response-failure.json` の辞書にする。"""
    notices = sorted(record.notices, key=lambda notice: (notice.reason, notice.error or ""))
    return {
        "session": record.session,
        "failure": {"claude_session_id": record.claude_session_id},
        "resume": {"count": record.resume_count},
        "notifications": [
            {"reason": notice.reason, "response_failed": {"error": notice.error}}
            if notice.reason == "response_failed"
            else {"reason": notice.reason}
            for notice in notices
        ],
    }
