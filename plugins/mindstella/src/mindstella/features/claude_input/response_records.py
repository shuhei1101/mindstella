"""MindStella のセッションの最後の応答の終わり方と、完了か実行を待っている作業（`response.json`）を、出来事から求めて読み書きする。

時刻の経過と画面は扱わない。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, cast

from mindstella.shared import state
from mindstella.shared.store import as_dict, as_dicts, as_str, as_str_or_none, is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from mindstella.shared.state import SessionState

# 応答の終わり方（応答の終了・応答の失敗・利用者の割り込み）
EndType = Literal["stop", "stop_failure", "interrupt"]

# Claude Code の起動とみなす、session_start の source
LAUNCH_SOURCES = ("startup", "resume")

# Claude Code が動作を続ける、session_end の reason
CONTINUING_END_REASONS = ("clear", "resume")

# StopFailure のフックの入力に種類が無い場合のエラーの種類
_UNKNOWN_ERROR = "unknown"

# 予約のプロンプトを照合する文字数（フックが送信する先頭の文字数と同じ）
_PROMPT_HEAD_CHARS = 1000

# Stop のフックが長い予約のプロンプトを省略した末尾
_OMITTED_TAIL = re.compile(r"… \[\+\d+ chars\]\Z")

# 作業の名前に使用する項目（前から順に、最初の空でない値を選ぶ）
_NAME_KEYS = ("description", "command", "agent_type", "name")

# 1 秒のミリ秒数
_MILLISECONDS = 1000


@dataclass(frozen=True, slots=True, kw_only=True)
class LastEnd:
    """最後の応答の終わり。"""

    type: EndType
    # stop_failure のエラーの種類（ほかの終わり方では None）
    error: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class BackgroundTask:
    """動作中のバックグラウンドタスク 1 件。"""

    id: str
    name: str
    # 最初に受信した日時（UTC の ISO 8601）
    started_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SessionCron:
    """実行を待っている予約 1 件。"""

    id: str
    # 予約したプロンプト（受信した値のまま。1000 文字を超える部分は省略されている）
    prompt: str
    # 周期の指定
    schedule: str
    # 定期の予約か（偽なら 1 回限り）
    recurring: bool
    # 次の実行予定（UTC の ISO 8601。受信していなければ None）
    next_at: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CurrentWork:
    """利用者の入力か予約の実行で始まり、待っている作業が無い応答の終わりまで続く作業。"""

    # 作業を始めた応答の開始日時（UTC の ISO 8601）
    started_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class ContextLimit:
    """最後の応答の終了で受信した、使用中のモデルのコンテキストの上限。"""

    # モデルの ID
    model: str
    max_tokens: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ResponseRecord:
    """最後の応答の終わりと、待っている作業。"""

    # MindStella のセッションの ID
    session: str
    # 応答の途中か、終わり方を特定できなければ None
    last_end: LastEnd | None
    background_tasks: tuple[BackgroundTask, ...]
    session_crons: tuple[SessionCron, ...]
    # 今の作業。作業をしていないか、開始日時を取得できなければ None
    current_work: CurrentWork | None = None
    # コンテキストの上限。受信していなければ None
    context: ContextLimit | None = None


def read_response_record(root: Path, workspace_id: str, current: SessionState) -> ResponseRecord | None:
    """応答の記録を読み込む。無いか、別の MindStella のセッションの記録なら None。"""
    data = state.read_response(root, workspace_id)
    if data is None or data.get("session") != current.session:
        return None
    end = data.get("last_end")
    return ResponseRecord(
        session=as_str(data["session"]),
        last_end=None if end is None else _end_of(as_dict(end)),
        background_tasks=tuple(
            BackgroundTask(
                id=as_str(task["id"]), name=as_str(task["name"]), started_at=as_str(task["started_at"])
            )
            for task in as_dicts(data["background_tasks"])
        ),
        session_crons=tuple(
            SessionCron(
                id=as_str(cron["id"]),
                prompt=as_str(cron["prompt"]),
                schedule=as_str(cron["schedule"]),
                recurring=cron["recurring"] is True,
                next_at=as_str_or_none(cron.get("next_at")),
            )
            for cron in as_dicts(data["session_crons"])
        ),
    )


def write_response_record(root: Path, workspace_id: str, record: ResponseRecord | None) -> None:
    """応答の記録を書き込む。None ならファイルを削除する。鍵は取らない（`state.update_session` に指定する関数の中から呼ぶ）。"""
    state.write_response(root, workspace_id, None if record is None else _data_of(record))


def is_waiting(record: ResponseRecord | None) -> bool:
    """バックグラウンドタスクの完了か、予約の実行を待っているかを返却する。"""
    return record is not None and bool(record.background_tasks or record.session_crons)


def next_record(
    record: ResponseRecord | None,
    session_id: str,
    kind: str,
    event: Mapping[str, object],
    *,
    now: datetime,
) -> ResponseRecord | None:
    """出来事の後の記録を返却する。ファイルを削除する場合は None。"""
    # 起動・終了: 前のプロセスの作業は残らない。会話の切り替えと圧縮では、作業が動作を続ける
    if kind == "session_start":
        return None if event.get("source") in LAUNCH_SOURCES else record
    if kind == "session_end":
        return record if event.get("reason") in CONTINUING_END_REASONS else None
    base = record or ResponseRecord(
        session=session_id, last_end=None, background_tasks=(), session_crons=()
    )
    if kind == "stop":
        return _stopped(base, event, now)
    if kind == "stop_failure":
        error = event.get("error")
        return replace(
            base,
            last_end=LastEnd(
                type="stop_failure", error=error if isinstance(error, str) and error else _UNKNOWN_ERROR
            ),
        )
    if kind == "interrupt":
        # 利用者のほかの割り込みは、利用者が止めたと判定できない
        by_user = event.get("source") == "user"
        return replace(base, last_end=LastEnd(type="interrupt", error=None) if by_user else None)
    # 応答の始まり: 完了した作業と、実行された 1 回限りの予約を取り除く
    finished = event.get("finished_task_id")
    fired = _find_fired_cron(base.session_crons, event.get("prompt_head"))
    return replace(
        base,
        last_end=None,
        background_tasks=tuple(task for task in base.background_tasks if task.id != finished),
        session_crons=tuple(
            cron for cron in base.session_crons if fired is None or fired.recurring or cron != fired
        ),
    )


def with_current_work(
    record: ResponseRecord | None,
    kind: str,
    event: Mapping[str, object],
    *,
    responding: bool,
    now: datetime,
) -> ResponseRecord | None:
    """`next_record` の結果へ、今の作業の開始・維持・終了を反映する。`responding` は、出来事の前に応答の途中だったか。"""
    raise NotImplementedError


def queued_response_started(record: ResponseRecord, *, now: datetime) -> ResponseRecord:
    """始まりのフックが届かない応答（待ち行列の入力の応答）の始まりを反映する。今の作業は、残っていても置き換える。"""
    raise NotImplementedError


def without_finished_work(record: ResponseRecord) -> ResponseRecord:
    """応答が終わった時点で、待っている作業が無ければ、今の作業を取り除く。"""
    raise NotImplementedError


def context_limit_of(event: Mapping[str, object]) -> ContextLimit | None:
    """応答の終了の出来事から、モデルとコンテキストの上限を取得する。どちらかが無ければ None。"""
    raise NotImplementedError


def is_started_by_waiting(record: ResponseRecord | None, event: Mapping[str, object]) -> bool:
    """応答の始まりが、待っている作業の完了か予約の実行によるものかを返却する。"""
    if event.get("finished_task_id"):
        return True
    return record is not None and _find_fired_cron(record.session_crons, event.get("prompt_head")) is not None


def _stopped(record: ResponseRecord, event: Mapping[str, object], now: datetime) -> ResponseRecord:
    """応答の終了を記録し、待っている作業を受信した並びで置き換える。"""
    tasks = event.get("background_tasks")
    crons = event.get("session_crons")
    # 並びが届かない（前のバージョンのフックか、Claude Code が一覧を参照できない）: 待っているかを判定できない
    if not is_list(tasks) or not is_list(crons):
        return replace(record, last_end=None, background_tasks=(), session_crons=())
    started = {task.id: task.started_at for task in record.background_tasks}
    received = now.isoformat()
    return replace(
        record,
        last_end=LastEnd(type="stop", error=None),
        background_tasks=tuple(
            BackgroundTask(id=task_id, name=_name_of(task), started_at=started.get(task_id, received))
            for task_id, task in _with_ids(tasks)
        ),
        session_crons=tuple(
            SessionCron(
                id=cron_id,
                prompt=_text(cron.get("prompt")),
                schedule=_text(cron.get("schedule")),
                recurring=cron.get("recurring") is True,
                next_at=_time_of(cron.get("next_fire_at")),
            )
            for cron_id, cron in _with_ids(crons)
        ),
    )


def _with_ids(items: list[object]) -> list[tuple[str, dict[str, object]]]:
    """ID を持つ要素を、ID と組にして返却する。ID の無い要素は、完了や実行と照合できないため除く。"""
    found: list[tuple[str, dict[str, object]]] = []
    for item in items:
        if not is_dict(item):
            continue
        item_id = item.get("id")
        if isinstance(item_id, str) and item_id:
            found.append((item_id, item))
    return found


def _name_of(task: dict[str, object]) -> str:
    """作業の名前を返却する。説明が無ければ、種類ごとの値から選ぶ。"""
    names = [_text(task.get(key)) for key in _NAME_KEYS]
    tool = f"{_text(task.get('server'))} {_text(task.get('tool'))}".strip()
    return next((name for name in (*names, tool) if name), _text(task.get("type")))


def _text(value: object) -> str:
    """フックの入力の文字列を返却する。文字列でなければ空文字列。"""
    return value if isinstance(value, str) else ""


def _time_of(value: object) -> str | None:
    """ミリ秒の UNIX 時刻を、UTC の ISO 8601 にする。日時にできなければ None。"""
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        return datetime.fromtimestamp(value / _MILLISECONDS, UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        # 日時の範囲の外: 周期の指定だけを表示させる
        return None


def _find_fired_cron(crons: tuple[SessionCron, ...], prompt_head: object) -> SessionCron | None:
    """入力されたプロンプトの先頭が一致する予約を返却する。複数あれば、1 回限りで、次の実行予定が最も早いものを選ぶ。"""
    if not isinstance(prompt_head, str) or not prompt_head:
        return None
    matched = [cron for cron in crons if _is_same_prompt(cron.prompt, prompt_head)]
    return min(
        matched,
        key=lambda cron: (cron.recurring, cron.next_at is None, cron.next_at or ""),
        default=None,
    )


def _is_same_prompt(prompt: str, prompt_head: str) -> bool:
    """予約したプロンプトと、入力されたプロンプトの先頭が一致するかを返却する。"""
    kept = _OMITTED_TAIL.sub("", prompt)
    # 省略された予約: 残っている部分で比べる
    if kept != prompt:
        return prompt_head.startswith(kept)
    return prompt[:_PROMPT_HEAD_CHARS] == prompt_head


def _end_of(data: dict[str, object]) -> LastEnd:
    """`last_end` の辞書を応答の終わりにする。"""
    # 書き込むのはこのモジュールだけで、値は終わり方のどれかになる
    end_type = cast("EndType", as_str(data["type"]))
    if end_type == "stop_failure":
        return LastEnd(type=end_type, error=as_str(as_dict(data["stop_failure"])["error"]))
    return LastEnd(type=end_type, error=None)


def _data_of(record: ResponseRecord) -> dict[str, object]:
    """応答の記録を `response.json` の辞書にする。"""
    end = record.last_end
    last_end: dict[str, object] | None = None if end is None else {"type": end.type}
    if last_end is not None and end is not None and end.type == "stop_failure":
        last_end["stop_failure"] = {"error": end.error}
    return {
        "session": record.session,
        "last_end": last_end,
        "background_tasks": [
            {"id": task.id, "name": task.name, "started_at": task.started_at}
            for task in record.background_tasks
        ],
        "session_crons": [
            {
                "id": cron.id,
                "prompt": cron.prompt,
                "schedule": cron.schedule,
                "recurring": cron.recurring,
                "next_at": cron.next_at,
            }
            for cron in record.session_crons
        ],
    }
