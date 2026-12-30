"""許可の確認画面への対応のテストが使用する、画面の行と会話の記録の行の見本。実装のモジュールは使用しない。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# 利用者の入力の時刻
STARTED_AT = "2026-12-30T01:40:00.000Z"

BORDER = "─" * 40
FRAME = "╌" * 40
HINT = " tab to amend · ctrl+x r to report unwanted prompt · esc to cancel"
COUNTDOWN = " ⚠ Claude Code will automatically block this request in {time}, to avoid holding up an unattended session"
LASTING = "Yes, and switch to auto mode · auto mode handles these prompts for you"
ACCEPT_EDITS = "Yes, and switch to accept edits (auto-approve file edits and common file commands) for this session (shift+tab)"
PROCEED = "Do you want to proceed?"


def dialog_rows(
    heading: Sequence[str],
    body: Sequence[str],
    *,
    reason: Sequence[str] = (),
    question: str = PROCEED,
    options: Sequence[str] = ("Yes", LASTING, "No"),
    selected: int = 0,
) -> tuple[str, ...]:
    """許可の確認画面の描画の行を作る。"""
    shown = [
        f" {'❯' if index == selected else ' '} {index + 1}. {option}" for index, option in enumerate(options)
    ]
    return (
        *("❯ 前の会話", "", BORDER, *heading, "", FRAME, *body, FRAME, *reason, ""),
        *(f" {question}", *shown, "", HINT),
    )


def bash_rows(
    command: str,
    *,
    reason: Sequence[str] = (),
    options: Sequence[str] = ("Yes", LASTING, "No"),
    selected: int = 0,
) -> tuple[str, ...]:
    """コマンドの実行の確認画面の描画の行を作る。"""
    body = [f" {line}" for line in command.split("\n")]
    return dialog_rows(
        (" Bash command", " Run shell command"), body, reason=reason, options=options, selected=selected
    )


def user_row(text: str = "依頼", *, timestamp: str = STARTED_AT) -> dict[str, object]:
    """利用者の入力の行を作る。"""
    return {"type": "user", "timestamp": timestamp, "message": {"role": "user", "content": text}}


def call_row(call_id: str, name: str, given: dict[str, object], *, cwd: Path) -> dict[str, object]:
    """ツールの呼び出しの行を作る。"""
    block = {"type": "tool_use", "id": call_id, "name": name, "input": given}
    return {
        "type": "assistant",
        "timestamp": "2026-12-30T01:45:00.000Z",
        "cwd": str(cwd),
        "message": {"role": "assistant", "content": [block]},
    }


def result_row(call_id: str) -> dict[str, object]:
    """ツールの結果の行を作る。"""
    block = {"type": "tool_result", "tool_use_id": call_id, "content": "ok"}
    return {
        "type": "user",
        "timestamp": "2026-12-30T01:46:00.000Z",
        "message": {"role": "user", "content": [block]},
    }
