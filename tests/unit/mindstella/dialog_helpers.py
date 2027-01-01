"""許可の確認画面への対応の単体テストが使用する、画面と会話の記録の見本。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from dialog_samples import (
    ACCEPT_EDITS,
    BORDER,
    COUNTDOWN,
    FRAME,
    HINT,
    LASTING,
    PROCEED,
    STARTED_AT,
    bash_rows,
    call_row,
    dialog_rows,
    result_row,
    user_row,
)
from mindstella.features.dialogs.dialog_screen import PermissionDialog, parse_dialog
from mindstella.integrations.claude_code.claude_pane import InputTarget
from mindstella.integrations.claude_code.claude_screen import PaneScreen

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

__all__ = [
    "ACCEPT_EDITS",
    "BORDER",
    "CLAUDE_SESSION",
    "COUNTDOWN",
    "FRAME",
    "HINT",
    "LASTING",
    "PROCEED",
    "STARTED_AT",
    "bash_rows",
    "call_row",
    "dialog_of",
    "dialog_rows",
    "result_row",
    "screen_of",
    "target_of",
    "user_row",
    "write_transcript",
]

# 会話の ID
CLAUDE_SESSION = "0f3c"


def screen_of(*rows: str, visible: bool = False) -> PaneScreen:
    """描画の行から画面を作る。visible が偽なら、カーソルを隠した画面にする。"""
    return PaneScreen(
        rows=rows, typed_rows=rows, cursor_visible=visible, cursor_row=len(rows) - 1, in_mode=False
    )


def dialog_of(rows: Sequence[str]) -> PermissionDialog:
    """描画の行を解析した確認画面を返却する。"""
    dialog = parse_dialog(screen_of(*rows))
    assert dialog is not None
    return dialog


def target_of(config_dir: Path, folder: Path) -> InputTarget:
    """ペインと会話の記録の場所を作る。"""
    return InputTarget(
        socket="/tmp/tmux-test/default",
        pane="%1",
        config_dir=config_dir,
        cwd=folder,
        claude_pid=100,
        claude_started_at="t100",
    )


def write_transcript(path: Path, *rows: dict[str, object]) -> Path:
    """会話の記録を書き込む。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{json.dumps(row, ensure_ascii=False)}\n" for row in rows), encoding="utf-8")
    return path
