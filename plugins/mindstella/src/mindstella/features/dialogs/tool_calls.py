"""今の会話の記録とサブエージェントの記録から、結果がまだ無いツールの呼び出しを集め、確認画面の内容と一致するものを求める。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mindstella.integrations.claude_code import claude_pane
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from mindstella.features.dialogs.dialog_screen import PermissionDialog
    from mindstella.integrations.claude_code.claude_pane import InputTarget

# 会話の記録のファイルごとの、パス・大きさ・更新時刻（ナノ秒）
type TranscriptSignature = tuple[tuple[Path, int, int], ...]

# サブエージェントの記録のフォルダ
_SUBAGENTS_DIR = "subagents"

# MCP のツールの名前の始まり
_MCP_PREFIX = "mcp__"

# 照合で無視する文字（空白・折り返し・枠線）
_IGNORED = re.compile(r"[\s│]")

# 枠の中の、行番号と追加・削除のマーカーを持つ行
_DIFF_ROW = re.compile(r"^\s*\d+ ([ +-])?(.*)$")
_CONTENT_ROW = re.compile(r"^\s*\d+ (.*)$")

# 質問の文の、ファイル名の前と後ろ
_QUESTION_FILE = re.compile(r"^Do you want to (?:create|overwrite|make this edit to) (.*?)\??$")


@dataclass(frozen=True, slots=True, kw_only=True)
class ToolCall:
    """結果がまだ無い `tool_use` 1 件。"""

    id: str
    name: str
    input: dict[str, object]
    # 呼び出しの作業フォルダ
    cwd: Path
    # 呼び出しがある会話の記録
    transcript: Path
    # 作業の開始時刻（サブエージェントでは記録の最初の行、メインの会話では前にある最後の利用者の入力）
    work_started_at: str


def transcript_files(target: InputTarget, claude_session_id: str) -> tuple[Path, ...]:
    """今の会話の記録と、その会話のサブエージェントの記録のパスを返却する。"""
    main = claude_pane.main_transcript(target.config_dir, target.cwd, claude_session_id)
    subagents = [
        path
        for folder in claude_pane.transcript_dirs(target)
        for path in sorted((folder / claude_session_id / _SUBAGENTS_DIR).rglob("*.jsonl"))
    ]
    return tuple(subagents if main is None else [main, *subagents])


def transcript_signature(files: Sequence[Path]) -> TranscriptSignature:
    """会話の記録が前回から変わったかを見分ける値を返却する。"""
    stats = [(path, path.stat()) for path in files]
    return tuple((path, stat.st_size, stat.st_mtime_ns) for path, stat in stats)


def find_matching_calls(dialog: PermissionDialog, files: Sequence[Path]) -> tuple[ToolCall, ...]:
    """結果がまだ無い呼び出しのうち、確認画面の内容と一致するものを ID の順に返却する。"""
    # 読み込んだ位置を保持せず、毎回全ての行を読み込む。呼び出すのは、確認画面が開いている間に、会話の記録か画面が変わった場合のみ
    # 実測では、会話 6,725 件の中央値が 5.8 MB で、最大の 730 MB（19 ファイル・約 3.7 万行）の読み込みが 2.8 秒（2026-12-30、ロードアベレージ 25）
    found = [call for path in files for call in _pending_calls(path) if _matches(dialog, call)]
    return tuple(sorted(found, key=lambda call: call.id))


def _pending_calls(path: Path) -> list[ToolCall]:
    """1 つの会話の記録から、結果がまだ無い呼び出しを集める。"""
    calls: dict[str, ToolCall] = {}
    done: set[object] = set()
    is_subagent = _SUBAGENTS_DIR in path.parts
    started_at = ""
    for row in _read_rows(path):
        blocks = _content_blocks(row)
        # サブエージェントは最初の行、メインの会話は利用者の入力の行の時刻を、作業の開始とする
        if (not started_at) if is_subagent else _is_user_input(row, blocks):
            started_at = str(row.get("timestamp") or "")
        for block in blocks:
            if block.get("type") == "tool_result":
                done.add(block.get("tool_use_id"))
                # 長い会話でも、結果がまだ無い呼び出しの入力だけを保持する
                calls.pop(str(block.get("tool_use_id")), None)
            call = _call_of(block, row, path, started_at)
            if call is not None:
                calls[call.id] = call
    return [call for call in calls.values() if call.id not in done]


def _read_rows(path: Path) -> Iterator[dict[str, object]]:
    """会話の記録を 1 行ずつ読み込む。書き込みの途中の行は読み飛ばす。"""
    with path.open(encoding="utf-8", errors="replace") as lines:
        for line in lines:
            try:
                row = cast("object", json.loads(line))
            except ValueError:
                continue
            if is_dict(row):
                yield row


def _content_blocks(row: dict[str, object]) -> list[dict[str, object]]:
    """行の内容のうち、辞書の要素を返却する。"""
    message = row.get("message")
    content = message.get("content") if is_dict(message) else None
    return [block for block in content if is_dict(block)] if is_list(content) else []


def _is_user_input(row: dict[str, object], blocks: Sequence[dict[str, object]]) -> bool:
    """利用者の入力の行か（ツールの結果とメタの行を除く）。"""
    if row.get("type") != "user" or row.get("isMeta") is True:
        return False
    return not any(block.get("type") == "tool_result" for block in blocks)


def _call_of(
    block: dict[str, object], row: dict[str, object], path: Path, started_at: str
) -> ToolCall | None:
    """`tool_use` の要素を呼び出しにする。ほかの要素なら None。"""
    call_id, name, given = block.get("id"), block.get("name"), block.get("input")
    if block.get("type") != "tool_use" or not isinstance(call_id, str) or not isinstance(name, str):
        return None
    return ToolCall(
        id=call_id,
        name=name,
        input=given if is_dict(given) else {},
        cwd=Path(str(row.get("cwd") or "/")),
        transcript=path,
        work_started_at=started_at,
    )


def _matches(dialog: PermissionDialog, call: ToolCall) -> bool:
    """確認画面の内容が、呼び出しの入力と一致するかを返却する。"""
    kind = "mcp" if call.name.startswith(_MCP_PREFIX) else call.name
    if dialog.tool is not None and dialog.tool != kind:
        return False
    match kind:
        case "Bash":
            return _is_shown(dialog, str(call.input.get("command", "")))
        case "Read":
            return _is_shown(dialog, f"Read({call.input.get('file_path')})")
        case "Write" | "Edit":
            return _matches_file(dialog, call)
        case "mcp":
            return _matches_mcp(dialog, call)
        case _:
            return False


def _is_shown(dialog: PermissionDialog, full: str) -> bool:
    """枠の中の行が、入力の全体（先頭が画面外にある場合は末尾）と一致するか。"""
    shown, expected = _flat("".join(dialog.body)), _flat(full)
    if not shown:
        return False
    return expected.endswith(shown) if dialog.hidden_lines else expected == shown


def _matches_file(dialog: PermissionDialog, call: ToolCall) -> bool:
    """ファイルの作成・編集の画面が、呼び出しのパスと内容に一致するか。"""
    path = Path(str(call.input.get("file_path", "")))
    asked = _QUESTION_FILE.match(dialog.question)
    # 質問は、ファイル名か相対パスを持つ
    if asked is None or _flat(Path(asked[1]).name) != _flat(path.name):
        return False
    # 見出しの下のパスが省略されずに出ている: 作業フォルダを基準に、同じファイルかを確認する
    if dialog.subject and Path(call.cwd, dialog.subject).resolve() != path.resolve():
        return False
    if call.name == "Write" and not any(_diff_mark(row) for row in dialog.body):
        content = _flat(str(call.input.get("content", "")))
        rows = [found[1] for row in dialog.body if (found := _CONTENT_ROW.match(row))]
        return all(_flat(row) in content for row in rows) and bool(rows or not content)
    return _matches_diff(dialog, call)


def _diff_mark(row: str) -> bool:
    """追加か削除のマーカーを持つ行か。"""
    found = _DIFF_ROW.match(row)
    return found is not None and found[1] in ("+", "-")


def _matches_diff(dialog: PermissionDialog, call: ToolCall) -> bool:
    """差分の追加と削除の行が、呼び出しの変更の内容に一致するか。"""
    is_write = call.name == "Write"
    added = _flat(str(call.input.get("content" if is_write else "new_string", "")))
    removed = _flat(str(call.input.get("old_string", "")))
    rows = [(found[1], _flat(found[2])) for row in dialog.body if (found := _DIFF_ROW.match(row))]
    changes = [(mark, text) for mark, text in rows if mark in ("+", "-")]
    # 上書きの画面の削除の行は、呼び出しの入力に無い今の内容のため比べない
    return bool(changes) and all(
        text in added if mark == "+" else is_write or text in removed for mark, text in changes
    )


def _matches_mcp(dialog: PermissionDialog, call: ToolCall) -> bool:
    """MCP のツールの画面が、呼び出しのツールと引数に一致するか。"""
    _, server, tool = (*call.name.split("__", 2), "", "")[:3]
    title = f"{server} — {tool.replace('_', ' ').title()} Tool: (MCP)"
    # 見出しが画面外にある場合は、引数のみを比べる
    if dialog.subject and _flat(title) != _flat(dialog.subject):
        return False
    arguments = "".join(
        f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in call.input.items()
    )
    return _is_shown(dialog, arguments)


def _flat(text: str) -> str:
    """空白・折り返し・枠線を除く。"""
    return _IGNORED.sub("", text)
