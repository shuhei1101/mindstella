"""dialog_screen.py（許可の確認画面の解析）の単体テスト。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import pytest
from mindstella.features.dialogs.dialog_screen import parse_dialog

from dialog_helpers import (
    ACCEPT_EDITS,
    BORDER,
    COUNTDOWN,
    FRAME,
    HINT,
    LASTING,
    PROCEED,
    bash_rows,
    dialog_of,
    dialog_rows,
    screen_of,
)

if TYPE_CHECKING:
    from mindstella.features.dialogs.dialog_screen import DialogTool

RM = "rm -rf build"
RM_REASON = " │ Dangerous rm operation on 'build'"


@pytest.mark.parametrize(
    ("rows", "tool", "subject", "body", "reason", "options"),
    [
        pytest.param(
            bash_rows(RM, reason=(RM_REASON,)),
            "Bash",
            "Run shell command",
            (" rm -rf build",),
            "Dangerous rm operation on 'build'",
            ("Yes", LASTING, "No"),
            id="bash",
        ),
        pytest.param(
            dialog_rows(
                (" Create file", " new.txt"),
                ("  1 hello",),
                question="Do you want to create new.txt?",
                options=("Yes", ACCEPT_EDITS, "No"),
            ),
            "Write",
            "new.txt",
            ("  1 hello",),
            "",
            ("Yes", ACCEPT_EDITS, "No"),
            id="create",
        ),
        pytest.param(
            dialog_rows(
                (" Overwrite file", " a.txt"),
                (" 1 -alpha", " 1 +omega"),
                question="Do you want to overwrite a.txt?",
                options=("Yes", "No"),
            ),
            "Write",
            "a.txt",
            (" 1 -alpha", " 1 +omega"),
            "",
            ("Yes", "No"),
            id="overwrite",
        ),
        pytest.param(
            dialog_rows(
                (" Edit file", " a.txt", " │ Hook PreToolUse:Edit requires confirmation for this edit:"),
                (" 1 -alpha", " 1 +beta"),
                question="Do you want to make this edit to a.txt?",
            ),
            "Edit",
            "a.txt",
            (" 1 -alpha", " 1 +beta"),
            "",
            ("Yes", LASTING, "No"),
            id="edit",
        ),
        pytest.param(
            dialog_rows((" Read file",), (" Read(/tmp/a.txt)",)),
            "Read",
            "",
            (" Read(/tmp/a.txt)",),
            "",
            ("Yes", LASTING, "No"),
            id="read",
        ),
        pytest.param(
            dialog_rows(
                (" Tool use", " poc — Note Tool: (MCP)"),
                (' text: "memo"',),
                reason=(" About the poc — Note Tool:", " │ メモを記録する"),
            ),
            "mcp",
            "poc — Note Tool: (MCP)",
            (' text: "memo"',),
            "About the poc — Note Tool: メモを記録する",
            ("Yes", LASTING, "No"),
            id="mcp",
        ),
        pytest.param(
            (" rm -rf build", FRAME, "", f" {PROCEED}", " ❯ 1. Yes", "   2. No", HINT),
            None,
            "",
            (" rm -rf build",),
            "",
            ("Yes", "No"),
            id="no-heading",
        ),
        pytest.param(
            (
                *(BORDER, " Create file", " new.txt", FRAME, "  1 hello", FRAME),
                *(" Do you want to create new.txt?", " ❯ 1. Yes"),
                "   2. Yes, and switch to accept edits (auto-approve file edits and common file",
                "      commands) for this session (shift+tab)",
                "   3. No",
                HINT,
            ),
            "Write",
            "new.txt",
            ("  1 hello",),
            "",
            (
                "Yes",
                "Yes, and switch to accept edits (auto-approve file edits and common file commands) for this session (shift+tab)",
                "No",
            ),
            id="wrapped-option",
        ),
    ],
)
def test_parse_dialog(
    rows: tuple[str, ...],
    tool: DialogTool | None,
    subject: str,
    body: tuple[str, ...],
    reason: str,
    options: tuple[str, ...],
) -> None:
    """確認画面の種類ごとに内容を求める（正常系）。"""
    # 実行
    dialog = dialog_of(rows)
    # 検証
    assert (dialog.tool, dialog.subject, dialog.body) == (tool, subject, body)
    assert (dialog.reason, dialog.options) == (reason, options)
    assert dialog.has_heading is (BORDER in rows)
    assert dialog.hidden_lines == 0
    assert dialog.has_countdown is False


@pytest.mark.parametrize(
    ("rows", "visible"),
    [
        pytest.param((*bash_rows(RM), BORDER, "❯\xa0", BORDER), True, id="input-box"),
        pytest.param(
            (
                *(BORDER, "  Ask · 確認", "  Do you want to proceed?", "  ❯ 1. Yes", "       進めます"),
                *("    2. No", "  ↑/↓ to navigate · enter to select · esc to cancel"),
            ),
            False,
            id="question",
        ),
        pytest.param(
            (
                *("▔" * 40, "   Ready to code?", "  " + FRAME, "   計画", "  " + FRAME, "  " + BORDER),
                *("   Would you like to proceed?", "   ❯ 1. Yes, and use auto mode", "     2. Yes", "   esc to cancel"),
            ),
            False,
            id="plan",
        ),
        pytest.param(
            ("▔" * 40, "  MCP servers", "  1 server", "  ❯ ✔ poc   2 tools", "  enter to view · esc to close"),
            False,
            id="mcp-panel",
        ),
        pytest.param(
            ("● Bash command", "  │ rm -rf build", f"  {PROCEED}", "  ❯ 1. Yes", "    2. No", BORDER, "❯\xa0", BORDER),
            False,
            id="conversation",
        ),
        pytest.param(bash_rows(RM)[:-1], False, id="no-hint"),
        pytest.param(bash_rows(RM, options=(LASTING, "No")), False, id="first-option"),
        pytest.param((BORDER, " Bash command", " rm", f" {PROCEED}", " ❯ 1. Yes", HINT), False, id="no-frame"),
    ],
)
def test_parse_dialog_when_not_permission(rows: tuple[str, ...], visible: bool) -> None:  # noqa: FBT001
    """許可を求めない画面を除外する（正常系）。"""
    # 準備（カーソルは、入力欄の中にある）
    screen = replace(screen_of(*rows, visible=visible), cursor_row=len(rows) - 2)
    # 実行・検証
    assert parse_dialog(screen) is None


def test_parse_dialog_when_hidden() -> None:
    """先頭が画面外にある画面を解析する（正常系）。"""
    # 準備
    rows = (
        *("  59 line 59", "  60 line 60", FRAME, " Do you want to create long.txt?", " ❯ 1. Yes"),
        *(f"   2. {ACCEPT_EDITS}", "   3. No", " ↑ 12 more lines", HINT),
    )
    # 実行
    dialog = dialog_of(rows)
    # 検証
    assert dialog.hidden_lines == 12
    assert dialog.has_heading is False
    assert dialog.tool == "Write"
    assert dialog.body == ("  59 line 59", "  60 line 60")


@pytest.mark.parametrize(
    ("rows", "is_same", "has_countdown"),
    [
        pytest.param(bash_rows(RM, reason=(RM_REASON, COUNTDOWN.format(time="0:31"))), True, True, id="later"),
        pytest.param(bash_rows(RM, reason=(RM_REASON,)), True, False, id="stopped"),
        pytest.param(
            bash_rows(
                RM,
                reason=(
                    RM_REASON,
                    " ⚠ Claude Code will automatically block this",
                    " request in 1:20, to avoid holding up an",
                    " unattended session",
                ),
            ),
            True,
            True,
            id="wrapped",
        ),
        pytest.param(
            bash_rows(RM, reason=(RM_REASON, COUNTDOWN.format(time="1:59")), selected=2), True, True, id="moved"
        ),
        pytest.param(
            bash_rows("rm -rf dist", reason=(RM_REASON, COUNTDOWN.format(time="1:59"))), False, True, id="other"
        ),
    ],
)
def test_parse_dialog_when_countdown(
    rows: tuple[str, ...],
    is_same: bool,  # noqa: FBT001
    has_countdown: bool,  # noqa: FBT001
) -> None:
    """秒読みの文と選択中のマーカーを、識別値と理由に含めない（正常系）。"""
    # 準備
    first = dialog_of(bash_rows(RM, reason=(RM_REASON, COUNTDOWN.format(time="1:59"))))
    # 実行
    dialog = dialog_of(rows)
    # 検証
    assert first.has_countdown is True
    assert (dialog.fingerprint == first.fingerprint) is is_same
    assert dialog.reason == "Dangerous rm operation on 'build'"
    assert dialog.has_countdown is has_countdown
