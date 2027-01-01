"""画面の状態のアイコンとセッションの情報に出す値を、記録と会話の記録から求める。

何も書き込まず、tmux と claude-balancer を呼ばない。
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.features.sessions.claude_input import (
    response_records,
    transcript_reply,
)
from mindstella.integrations.claude_code import claude_pane

if TYPE_CHECKING:
    from mindstella.features.sessions.claude_input.response_records import ResponseRecord
    from mindstella.features.sessions.claude_input.response_state import ResponseTracker
    from mindstella.features.sessions.claude_input.transcript_reply import LastReply
    from mindstella.shared.state import SessionState

# 作業中・バックグラウンド待ち・待機・停止
Activity = Literal["working", "background", "idle", "stopped"]

# 動作中の Claude Code が無い status と、止めている途中の status
_ENDED_STATUSES = ("none", "stopped", "crashed")
_ENDING_STATUSES = ("stopping", "restarting")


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
    values: dict[str, object] = {
        "activity": "stopped",
        "balancer_account": None if current is None else current.balancer_account,
        "context": None,
        "model": None,
        "current_work": None,
        "tmux": None,
    }
    if current is None:
        return values
    responding = current.responding or responses.is_awaiting_start(current.session)
    activity = activity_of(
        status,
        responding=responding,
        waiting_for_choice=responses.is_waiting_for_choice(current.session),
        waiting_for_work=response_records.is_waiting(record),
    )
    # 停止した後: ペインと会話の記録が残っていても、終了したセッションの値を表示させない
    if activity == "stopped":
        return values
    transcript = _transcript_of(current, folder)
    reply = None if transcript is None else transcript_reply.read_last_reply(transcript)
    return {
        **values,
        "activity": activity,
        "context": context_values(reply, record),
        "model": None if reply is None else {"name": reply.model, "effort": reply.effort},
        "current_work": work_values(record, activity, responding=responding),
        "tmux": (
            None
            if current.pane is None
            else {"session": workspace_id, "attach_command": attach_command(workspace_id, current.socket)}
        ),
    }


def activity_of(
    status: str, *, responding: bool, waiting_for_choice: bool, waiting_for_work: bool
) -> Activity:
    """セッションの状態を 4 つのどれかにする。`responding` は、入力を確定してから応答の始まりが届くまでの間を含む。"""
    if status in _ENDED_STATUSES or (status in _ENDING_STATUSES and not responding):
        return "stopped"
    if waiting_for_choice:
        return "idle"
    if responding:
        return "working"
    return "background" if waiting_for_work else "idle"


def context_values(reply: LastReply | None, record: ResponseRecord | None) -> dict[str, object] | None:
    """コンテキストの使用量・上限・割合を返却する。上限のモデルが最後の応答と異なれば、上限と割合を None にする。"""
    if reply is None:
        return None
    limit = None if record is None else record.context
    if limit is None or not transcript_reply.is_same_model(limit.model, reply.model):
        return {"used_tokens": reply.used_tokens, "max_tokens": None, "used_percentage": None}
    return {
        "used_tokens": reply.used_tokens,
        "max_tokens": limit.max_tokens,
        # 四捨五入（round は偶数への丸めになる）
        "used_percentage": (reply.used_tokens * 200 + limit.max_tokens) // (limit.max_tokens * 2),
    }


def work_values(record: ResponseRecord | None, activity: Activity, *, responding: bool) -> dict[str, object] | None:
    """今の作業を返却する。作業中に開始日時が無ければ `started_at` を None にし、作業をしていなければ None。"""
    if activity == "stopped" or (activity == "idle" and not responding):
        return None
    work = None if record is None else record.current_work
    return {"started_at": None if work is None else work.started_at}


def attach_command(workspace_id: str, socket: str | None) -> str:
    """端末でセッションにつながる 1 行のコマンドを返却する。既定と異なるソケットは `-S` で指定する。"""
    option = "" if socket is None or socket == claude_pane.default_socket() else f" -S {_quoted(socket)}"
    return f"tmux{option} attach-session -t {_quoted(f'={workspace_id}')}"


def info_mark(current: SessionState | None, folder: Path, responses: ResponseTracker) -> str:
    """ファイルの書き換えでは分からない変化（入力の確定・選択待ち・応答の後の会話の記録）を、画面への通知のために表すマーカーを返却する。"""
    if current is None:
        return "-"
    marks = [responses.is_awaiting_start(current.session), responses.is_waiting_for_choice(current.session)]
    # 応答の途中は、会話の記録が書き換わり続けるため含めない
    transcript = "-" if current.responding else _transcript_mark(current, folder)
    return "|".join([*(str(int(mark)) for mark in marks), transcript])


def _transcript_of(current: SessionState, folder: Path) -> Path | None:
    """セッションの今の会話の記録を返却する。会話が始まっていないか、ファイルが無ければ None。"""
    if not current.claude_session_id:
        return None
    config_dir = current.claude_config_dir
    return claude_pane.main_transcript(
        Path(config_dir) if config_dir else claude_pane.DEFAULT_CONFIG_DIR,
        folder.resolve(),
        current.claude_session_id,
    )


def _transcript_mark(current: SessionState, folder: Path) -> str:
    """会話の記録の更新日時と大きさを返却する。無いか、参照できなければ `-`。"""
    try:
        path = _transcript_of(current, folder)
        if path is None:
            return "-"
        stat = path.stat()
    except OSError:
        return "-"
    return f"{stat.st_mtime_ns}:{stat.st_size}"


def _quoted(text: str) -> str:
    """シェルが 1 つの引数として扱うよう、単一引用符で囲む。"""
    return "'" + text.replace("'", "'\\''") + "'"
