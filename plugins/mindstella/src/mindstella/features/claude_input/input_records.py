"""取り込んでいない送信を記録から求め、MindStella のセッションへ入力した状況（`input-watch.json`）を読み書きする。

時刻と画面は扱わない。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.threads.threads import awaiting_posts, load_threads
from mindstella.shared import state
from mindstella.shared.store import (
    as_dict,
    as_int,
    as_list,
    as_str,
    as_str_or_none,
    is_dict,
    read_kind_items,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.integrations.notify import BlockedReason
    from mindstella.shared.state import SessionState

# 通知か表示をした理由（unidentified は、止まった理由を特定できないことで、画面の表示とログにのみ使用する）
type NotificationReason = BlockedReason | Literal["unidentified"]

# 新規の送信が届いたときに、再び通知できるように取り除く理由
_RESPONSE_REASONS: frozenset[NotificationReason] = frozenset(
    {"reply_missing", "response_failed", "unidentified"}
)

# 前のバージョンが書き込んだ、今は使用しない理由
_OLD_REASON = "not_taken"


@dataclass(frozen=True, slots=True, kw_only=True)
class CommentSend:
    """取り込み待ちの利用者の書き込み 1 件。"""

    # 書き込みの ID
    id: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ChoiceSend:
    """利用者が案を選んだ検討事項 1 件。"""

    # 検討事項の ID
    decision: str
    # 案を送信した日時（選び直した送信を見分ける）
    at: str


# 取り込んでいない送信 1 件
Send = CommentSend | ChoiceSend


@dataclass(frozen=True, slots=True, kw_only=True)
class LastInput:
    """最後に通知を入力しようとした結果。"""

    # 入力した時点の Claude Code の `session_id`
    claude_session_id: str | None
    # 入力した時点の取り込んでいない送信
    sends: tuple[Send, ...]
    # 貼った文字列の改行の数（入力欄に省略されて残った通知を見分ける）
    newlines: int
    # 通知が届いたか
    delivered: bool
    # 通知を処理した応答の ID（まだ求めていなければ None）
    prompt_id: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class InputRecord:
    """MindStella のセッションへ通知を入力した状況。"""

    # MindStella のセッションの ID
    session: str
    last_input: LastInput
    # 利用者が割り込みで止めた応答の ID
    interrupted_prompt_id: str | None
    # 動かせないことを通知か表示した理由
    notified: frozenset[NotificationReason]


def pending_sends(folder: Path) -> tuple[Send, ...]:
    """ワークスペースの取り込んでいない送信を、コメント・案の選択の順に返却する。"""
    comments = [
        CommentSend(id=post.id) for thread in load_threads(folder) for post in awaiting_posts(thread)
    ]
    choices: list[Send] = []
    for item in read_kind_items(folder, "decisions"):
        choice = item.get("user_choice")
        if is_dict(choice):
            choices.append(ChoiceSend(decision=str(item.get("id")), at=str(choice.get("at"))))
    return (*comments, *choices)


def read_input_record(root: Path, workspace_id: str, current: SessionState) -> InputRecord | None:
    """入力の状況を読み込む。無いか、別の MindStella のセッションの記録なら None。"""
    return _record_of(state.read_input_watch(root, workspace_id), current)


def update_input_record(
    root: Path,
    workspace_id: str,
    current: SessionState,
    change: Callable[[InputRecord | None], InputRecord | None],
) -> InputRecord | None:
    """入力の状況を、今の値を引き渡した関数で書き換える。None が返ればファイルを削除する。"""
    updated: list[InputRecord | None] = []

    def _change(data: dict[str, object] | None) -> dict[str, object] | None:
        """辞書と入力の状況を変換して、書き換える関数を適用する。"""
        record = change(_record_of(data, current))
        updated.append(record)
        return None if record is None else _data_of(record)

    state.update_input_watch(root, workspace_id, _change)
    return updated[0]


def reset_for_sends(
    record: InputRecord | None, current: SessionState, sends: tuple[Send, ...]
) -> InputRecord:
    """新規の送信が届いたときに、入力の結果を初期化した値を返却する。"""
    return InputRecord(
        session=current.session,
        last_input=LastInput(
            claude_session_id=current.claude_session_id,
            sends=sends,
            # 入力欄に残っている通知を見分けるため、貼った文字列の改行の数は引き継ぐ
            newlines=0 if record is None else record.last_input.newlines,
            delivered=False,
            prompt_id=None,
        ),
        interrupted_prompt_id=None,
        notified=frozenset() if record is None else record.notified - _RESPONSE_REASONS,
    )


def has_new_send(record: InputRecord | None, sends: tuple[Send, ...]) -> bool:
    """最後に入力した時点の送信に無いものがあるかを返却する。"""
    if record is None:
        return bool(sends)
    return not set(sends) <= set(record.last_input.sends)


def is_interrupted(record: InputRecord | None) -> bool:
    """通知を処理した応答を、利用者が割り込みで止めたかを返却する。"""
    if record is None or record.last_input.prompt_id is None:
        return False
    return record.last_input.prompt_id == record.interrupted_prompt_id


def _record_of(data: dict[str, object] | None, current: SessionState) -> InputRecord | None:
    """`input-watch.json` の辞書を入力の状況にする。別の MindStella のセッションの記録なら None。"""
    if data is None or data.get("session") != current.session:
        return None
    last = as_dict(data["last_input"])
    interrupt = data.get("last_interrupt")
    record = InputRecord(
        session=as_str(data["session"]),
        last_input=LastInput(
            claude_session_id=as_str_or_none(last.get("claude_session_id")),
            sends=tuple(_send_of(as_dict(send)) for send in as_list(last["sends"])),
            newlines=as_int(last["newlines"]),
            delivered=last["delivered"] is True,
            prompt_id=as_str_or_none(last.get("prompt_id")),
        ),
        interrupted_prompt_id=None if interrupt is None else as_str(as_dict(interrupt)["prompt_id"]),
        notified=frozenset(
            # 書き込むのはこのモジュールだけで、値は動かせない理由のどれかになる
            cast("NotificationReason", as_dict(entry)["reason"])
            for entry in as_list(data["notifications"])
            if as_dict(entry)["reason"] != _OLD_REASON
        ),
    )
    # 再起動・/clear・圧縮で会話が変わった: 前の会話へ届いた通知は、今の会話に無い
    if record.last_input.claude_session_id != current.claude_session_id:
        return replace(record, last_input=replace(record.last_input, delivered=False))
    return record


def _send_of(data: dict[str, object]) -> Send:
    """`last_input.sends` の 1 件を送信にする。"""
    if data["type"] == "comment":
        return CommentSend(id=as_str(as_dict(data["comment"])["id"]))
    choice = as_dict(data["choice"])
    return ChoiceSend(decision=as_str(choice["decision"]), at=as_str(choice["at"]))


def _data_of(record: InputRecord) -> dict[str, object]:
    """入力の状況を `input-watch.json` の辞書にする。"""
    last = record.last_input
    return {
        "session": record.session,
        "last_input": {
            "claude_session_id": last.claude_session_id,
            "sends": [_send_data(send) for send in last.sends],
            "newlines": last.newlines,
            "delivered": last.delivered,
            "prompt_id": last.prompt_id,
        },
        "last_interrupt": (
            None if record.interrupted_prompt_id is None else {"prompt_id": record.interrupted_prompt_id}
        ),
        "notifications": [{"reason": reason} for reason in sorted(record.notified)],
    }


def _send_data(send: Send) -> dict[str, object]:
    """送信を `last_input.sends` の 1 件にする。"""
    if isinstance(send, CommentSend):
        return {"type": "comment", "comment": {"id": send.id}}
    return {"type": "choice", "choice": {"decision": send.decision, "at": send.at}}
