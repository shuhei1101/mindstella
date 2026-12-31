"""起動メッセージが届いたか・割り込みで止められたか（`first-message.json`）を、出来事と送信から求めて読み書きする。

時刻の経過と画面の参照は扱わない。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

from mindstella.shared import state
from mindstella.shared.store import as_dict, as_list, as_str, as_str_or_none

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mindstella.shared.state import SessionState

# 起動の後に常駐サーバーが貼る起動メッセージ
FIRST_MESSAGE = "[mindstella] MindStella のセッションを起動しました"

# 起動メッセージの状況（届いていない・届いた・割り込みで止めた）
FirstMessageStatus = Literal["pending", "delivered", "interrupted"]

# 確定できないことを通知した理由
_INPUT_FAILED = "input_failed"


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
    # 入力欄の幅で折り返した行をつなぐため、空白を除いて比べる
    return _without_spaces(text) == _without_spaces(FIRST_MESSAGE)


def _without_spaces(text: str) -> str:
    """空白と改行を除いた文字列を返却する。"""
    return re.sub(r"\s", "", text)


def read_first_message_record(
    root: Path, workspace_id: str, current: SessionState
) -> FirstMessageRecord | None:
    """起動メッセージの状況を読み込む。無いか、別の MindStella のセッションの記録なら None。"""
    return _record_of(state.read_first_message(root, workspace_id), current)


def start_first_message(root: Path, workspace_id: str, session_id: str) -> None:
    """起動メッセージを貼る前に、前の起動の記録を、届いていない状態の新規の記録に置き換える。"""
    record = _pending(session_id)
    state.update_first_message(root, workspace_id, lambda _data: _data_of(record))


def update_first_message_record(
    root: Path,
    workspace_id: str,
    current: SessionState,
    change: Callable[[FirstMessageRecord | None], FirstMessageRecord | None],
) -> FirstMessageRecord | None:
    """起動メッセージの状況を、今の値を引き渡した関数で書き換える。None が返れば書き換えない。"""
    updated: list[FirstMessageRecord | None] = []

    def _change(data: dict[str, object] | None) -> dict[str, object] | None:
        """辞書と起動メッセージの状況を変換して、書き換える関数を適用する。"""
        record = change(_record_of(data, current))
        updated.append(record)
        # 書き換えない: 別の MindStella のセッションの記録を含めて、今の中身を残す
        return data if record is None else _data_of(record)

    state.update_first_message(root, workspace_id, _change)
    return updated[0]


def next_for_new_send(
    record: FirstMessageRecord | None,
    session_id: str,
    *,
    remains: bool | None,
    is_responding: bool,
) -> FirstMessageRecord | None:
    """新規の送信が届いた後の状況を返却する。`remains` は起動メッセージが入力欄にあるかで、入力欄を参照できなければ None。"""
    # 記録が無い: 入力欄に無いと確認できた場合を除いて、確定の対象にする
    if record is None:
        return None if remains is False else _pending(session_id)
    match record.status:
        case "pending":
            return record
        # 応答の途中の送信は、割り込みの後の送信と扱わない
        case "delivered":
            return record if is_responding or remains is False else _changed(record, "pending")
        # 利用者が止めた後の送信: 再開する。入力欄に無ければ、確定する文が無い
        case "interrupted":
            return _changed(record, "delivered" if remains is False else "pending")


def next_for_event(
    record: FirstMessageRecord, kind: str, event: Mapping[str, object]
) -> FirstMessageRecord:
    """応答の始まりか割り込みの出来事を受けた後の状況を返却する。起動メッセージの応答でなければ変えない。"""
    prompt_id = as_str_or_none(event.get("prompt_id"))
    # 起動メッセージで始まる応答が始まった: 届いた
    if kind == "prompt_submit" and record.status == "pending":
        head = event.get("prompt_head")
        if isinstance(head, str) and head.startswith(FIRST_MESSAGE):
            return replace(_changed(record, "delivered"), prompt_id=prompt_id)
    # 利用者が、起動メッセージの応答を止めた
    if (
        kind == "interrupt"
        and record.status == "delivered"
        and event.get("source") == "user"
        and prompt_id is not None
        and prompt_id == record.prompt_id
    ):
        return mark_interrupted(record)
    return record


def mark_interrupted(record: FirstMessageRecord) -> FirstMessageRecord:
    """届いた起動メッセージが入力欄に戻った場合の、割り込みで止めた状況を返却する。"""
    return _changed(record, "interrupted")


def _pending(session_id: str) -> FirstMessageRecord:
    """届いていない起動メッセージの状況を作る。"""
    return FirstMessageRecord(
        session=session_id, status="pending", prompt_id=None, input_failed_notified=False
    )


def _changed(record: FirstMessageRecord, status: FirstMessageStatus) -> FirstMessageRecord:
    """状況を変え、確定できないことの通知を空にする。"""
    return replace(record, status=status, input_failed_notified=False)


def _record_of(data: dict[str, object] | None, current: SessionState) -> FirstMessageRecord | None:
    """`first-message.json` の辞書を起動メッセージの状況にする。別の MindStella のセッションの記録なら None。"""
    if data is None or data.get("session") != current.session:
        return None
    response = data.get("response")
    return FirstMessageRecord(
        session=as_str(data["session"]),
        # 書き込むのはこのモジュールだけで、値は状況のどれかになる
        status=cast("FirstMessageStatus", as_str(data["status"])),
        prompt_id=None if response is None else as_str(as_dict(response)["prompt_id"]),
        input_failed_notified=any(
            as_dict(entry)["reason"] == _INPUT_FAILED for entry in as_list(data["notifications"])
        ),
    )


def _data_of(record: FirstMessageRecord) -> dict[str, object]:
    """起動メッセージの状況を `first-message.json` の辞書にする。"""
    return {
        "session": record.session,
        "status": record.status,
        "response": None if record.prompt_id is None else {"prompt_id": record.prompt_id},
        "notifications": [{"reason": _INPUT_FAILED}] if record.input_failed_notified else [],
    }
