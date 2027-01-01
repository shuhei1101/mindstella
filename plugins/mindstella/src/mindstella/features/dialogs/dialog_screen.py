"""ペインの画面が許可の確認画面かを判定し、操作の内容・理由・選択肢・識別値を求める。

会話の記録と設定は参照しない。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from mindstella.integrations.claude_code import claude_screen

if TYPE_CHECKING:
    from collections.abc import Sequence

    from mindstella.integrations.claude_code.claude_screen import PaneScreen

# 確認画面のツールの種類
DialogTool = Literal["Bash", "Write", "Edit", "Read", "mcp"]

# 見出し → ツールの種類
_HEADINGS: dict[str, DialogTool] = {
    "Bash command": "Bash",
    "Create file": "Write",
    "Overwrite file": "Write",
    "Edit file": "Edit",
    "Read file": "Read",
    "Tool use": "mcp",
}

# 質問の始まり → ツールの種類（見出しが画面外にある場合に使用する）
_QUESTIONS: tuple[tuple[str, DialogTool], ...] = (
    ("Do you want to create ", "Write"),
    ("Do you want to overwrite ", "Write"),
    ("Do you want to make this edit to ", "Edit"),
)

# 許可を求める質問の始まりと、選択肢の後の案内
_QUESTION_START = " Do you want to "
_CANCEL_HINT = "esc to cancel"

# 選択肢から質問までに探す行数（質問の折り返しと空行を含む）
_QUESTION_ROWS = 6

# 折り返した選択肢の、続きの行の字下げ
_OPTION_INDENT = "      "

# 操作の内容を囲む枠線と、確認画面の上の線
_FRAME = re.compile(r"^╌{10,}")
_TOP_BORDER = re.compile(r"^─{10,}")

# 選択肢の行（`❯` は選択中のマーカー）
_FIRST_OPTION = re.compile(r"^ [❯ ] 1\. ")
_OPTION = re.compile(r"^ [❯ ] \d+\. (.+)$")

# 先頭が画面外にある行数
_HIDDEN_LINES = re.compile(r"^ ↑ (\d+) more lines")

# 自動の拒否の秒読みの文
_COUNTDOWN = re.compile(
    r"(?:⚠ )?Claude Code will automatically block this request in \d+:\d+"
    r"(?:, to avoid holding up an unattended session)?"
)

# 見出しの後ろに続く補足との区切り
_HEADING_SEPARATOR = re.compile(r" · |  ")

# 識別値の桁数
_FINGERPRINT_LENGTH = 16


@dataclass(frozen=True, slots=True, kw_only=True)
class PermissionDialog:
    """画面から求めた、許可の確認画面 1 つの内容。"""

    # ツールの種類（特定できなければ None）
    tool: DialogTool | None
    # 見出しの次の行（ファイルのパス・MCP のツールの表示名）
    subject: str
    # 枠の中の行
    body: tuple[str, ...]
    # 枠と質問の間に表示された理由（秒読みの文を除く）
    reason: str
    question: str
    # 番号を除いた選択肢の文
    options: tuple[str, ...]
    # 先頭が画面外にある行数
    hidden_lines: int
    # 見出しが画面にあるか
    has_heading: bool
    # 自動の拒否の秒読みがあるか
    has_countdown: bool
    # 表示の範囲を空白 1 つでつないだ文字列（秒読みの文を除く）
    text: str
    # `text` の識別値
    fingerprint: str


def parse_dialog(screen: PaneScreen) -> PermissionDialog | None:
    """画面が許可の確認画面なら内容を返却し、ほかの画面なら None を返却する。"""
    if claude_screen.input_box(screen) is not None:
        return None
    rows = [row.rstrip() for row in screen.rows]
    first = max((i for i, row in enumerate(rows) if _FIRST_OPTION.match(row)), default=None)
    if first is None:
        return None
    options, end = _read_options(rows, first)
    # 以後の確認を省略する選択肢などが先頭にある画面と、案内の無い会話の本文は対象にしない
    if options[0] != "Yes" or not any(_CANCEL_HINT in row for row in rows[end:]):
        return None
    asked = next(
        (i for i in range(first - 1, max(first - _QUESTION_ROWS, -1), -1) if rows[i].startswith(_QUESTION_START)),
        None,
    )
    if asked is None:
        return None
    frames = [i for i in range(asked) if _FRAME.match(rows[i])]
    if not frames:
        return None
    border = max((i for i in range(frames[-1]) if _TOP_BORDER.match(rows[i])), default=None)
    question = _join(rows[asked:first])
    heading, subject = _read_heading(rows, frames, border)
    # 枠の上の線が画面外にある場合は、画面の先頭からを枠の中とする
    above = [i for i in frames[:-1] if border is None or i > border]
    # 選択中のマーカーは含めない（利用者が選択肢を移動しても、同じ画面とする）
    shown = " ".join([_join(rows[0 if border is None else border + 1 : first]), *options])
    text = _without_countdown(shown)
    return PermissionDialog(
        tool=_HEADINGS.get(heading) or _tool_of_question(question),
        subject=subject,
        body=tuple(rows[(above[-1] + 1 if above else 0) : frames[-1]]),
        reason=_without_countdown(_join(rows[frames[-1] + 1 : asked])),
        question=question,
        options=options,
        hidden_lines=next((int(found[1]) for row in rows if (found := _HIDDEN_LINES.match(row))), 0),
        has_heading=border is not None,
        has_countdown=_COUNTDOWN.search(shown) is not None,
        text=text,
        fingerprint=hashlib.sha256(text.encode()).hexdigest()[:_FINGERPRINT_LENGTH],
    )


def _read_options(rows: Sequence[str], first: int) -> tuple[tuple[str, ...], int]:
    """先頭の選択肢の行から、選択肢の文と、選択肢の次の行を返却する。折り返した行は前の選択肢につなぐ。"""
    options: list[str] = []
    end = first
    for row in rows[first:]:
        found = _OPTION.match(row)
        if found is not None:
            options.append(found[1])
        elif row.startswith(_OPTION_INDENT):
            options[-1] += f" {row.strip()}"
        else:
            break
        end += 1
    return tuple(options), end


def _read_heading(rows: Sequence[str], frames: Sequence[int], border: int | None) -> tuple[str, str]:
    """見出しと、見出しの次の行を返却する。画面外にあれば空文字にする。"""
    if border is None:
        return "", ""
    top = next(i for i in frames if i > border)
    # `│` で始まる行は、フックが確認を求めた理由
    lines = [row.strip() for row in rows[border + 1 : top] if row.strip() and not row.lstrip().startswith("│")]
    if not lines:
        return "", ""
    return _HEADING_SEPARATOR.split(lines[0])[0], lines[1] if len(lines) > 1 else ""


def _tool_of_question(question: str) -> DialogTool | None:
    """質問の文からツールの種類を求める。特定できなければ None。"""
    return next((tool for start, tool in _QUESTIONS if question.startswith(start)), None)


def _join(rows: Sequence[str]) -> str:
    """行の頭の罫線と空白を除き、空白 1 つでつなぐ。"""
    return " ".join(" ".join(row.strip(" │").split()) for row in rows if row.strip(" │"))


def _without_countdown(text: str) -> str:
    """秒読みの文を除く。"""
    return " ".join(_COUNTDOWN.sub(" ", text).split())
