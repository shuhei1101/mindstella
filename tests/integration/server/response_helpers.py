"""応答の記録（状態のフォルダの `response.json`）と、起動メッセージの状況（`first-message.json`）・途切れた応答の再開の状況（`response-failure.json`）を作る・読み書きする、結合テストの補助。"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, cast

from json_values import as_dict

if TYPE_CHECKING:
    from pathlib import Path

# 動作中のバックグラウンドタスクと、その開始時刻
TASK_STARTED_AT = "2026-12-29T11:14:00+00:00"
TASK: dict[str, object] = {"id": "T1", "name": "影響範囲を調べる", "started_at": TASK_STARTED_AT}

# 定期の予約
CRON: dict[str, object] = {
    "id": "C1",
    "prompt": "CI の結果を確認する",
    "schedule": "*/15 * * * *",
    "recurring": True,
    "next_at": "2026-12-29T11:45:00+00:00",
}

# 最後の応答の終わり
STOP: dict[str, object] = {"type": "stop"}
INTERRUPT: dict[str, object] = {"type": "interrupt"}

# 応答の終わりのフックの入力のうち、待っている作業が無く、終了を止める前の応答であることを表す値
NOTHING_WAITING: dict[str, object] = {"background_tasks": [], "session_crons": [], "stop_hook_active": False}

# フックの入力が持つ、動作中のバックグラウンドタスクと予約
RAW_TASK: dict[str, object] = {"id": "T1", "type": "subagent", "status": "running", "description": "影響範囲を調べる"}
RAW_CRON: dict[str, object] = {"id": "C1", "prompt": "CI の結果を確認する", "schedule": "*/15 * * * *", "recurring": True}


def response_record(
    session_id: str,
    last_end: dict[str, object] | None,
    *,
    tasks: tuple[dict[str, object], ...] = (),
    crons: tuple[dict[str, object], ...] = (),
    work_started_at: str | None = None,
    context: dict[str, object] | None = None,
) -> dict[str, object]:
    """応答の記録を作る。work_started_at は、今の作業を始めた日時。"""
    return {
        "session": session_id,
        "last_end": last_end,
        "background_tasks": list(tasks),
        "session_crons": list(crons),
        "current_work": None if work_started_at is None else {"started_at": work_started_at},
        "context": context,
    }


def response_file(session_file: Path) -> Path:
    """`session.json` と同じフォルダの、応答の記録のファイルを返却する。"""
    return session_file.with_name("response.json")


def read_response(session_file: Path) -> dict[str, object]:
    """応答の記録を読み込む。"""
    return as_dict(cast("object", json.loads(response_file(session_file).read_text(encoding="utf-8"))))


def first_message_record(
    session_id: str, status: str, prompt_id: str | None = None
) -> dict[str, object]:
    """起動メッセージの状況を作る。"""
    return {
        "session": session_id,
        "status": status,
        "response": None if prompt_id is None else {"prompt_id": prompt_id},
        "notifications": [],
    }


def first_message_file(session_file: Path) -> Path:
    """`session.json` と同じフォルダの、起動メッセージの状況のファイルを返却する。"""
    return session_file.with_name("first-message.json")


def read_first_message(session_file: Path) -> dict[str, object]:
    """起動メッセージの状況を読み込む（記録が無ければ空）。"""
    path = first_message_file(session_file)
    return as_dict(cast("object", json.loads(path.read_text(encoding="utf-8")))) if path.exists() else {}


def write_first_message(session_file: Path, record: dict[str, object] | None) -> None:
    """起動メッセージの状況を置き換える。None なら、記録が無い状態にする。"""
    path = first_message_file(session_file)
    if record is None:
        path.unlink(missing_ok=True)
        return
    replace_json(path, record)


def response_failure_record(
    session_id: str, claude_session_id: object, count: int, *, notified: tuple[dict[str, object], ...] = ()
) -> dict[str, object]:
    """途切れた応答の再開の状況を作る。count は、再開の文を届けた回数。"""
    return {
        "session": session_id,
        "failure": {"claude_session_id": claude_session_id},
        "resume": {"count": count},
        "notifications": list(notified),
    }


def response_failure_file(session_file: Path) -> Path:
    """`session.json` と同じフォルダの、途切れた応答の再開の状況のファイルを返却する。"""
    return session_file.with_name("response-failure.json")


def read_response_failure(session_file: Path) -> dict[str, object] | None:
    """途切れた応答の再開の状況を読み込む（記録が無ければ None）。"""
    path = response_failure_file(session_file)
    return as_dict(cast("object", json.loads(path.read_text(encoding="utf-8")))) if path.exists() else None


def write_response_failure(session_file: Path, record: dict[str, object] | None) -> None:
    """途切れた応答の再開の状況を置き換える。None なら、記録が無い状態にする。"""
    path = response_failure_file(session_file)
    if record is None:
        path.unlink(missing_ok=True)
        return
    replace_json(path, record)


def replace_json(path: Path, value: dict[str, object]) -> None:
    """一時ファイルに書き込んでから、JSON のファイルを置き換える（常駐サーバーが書き込みかけの中身を参照しない）。"""
    waiting = path.with_name(f"{path.name}.writing")
    waiting.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(waiting, path)
