"""tool_calls.py（確認画面と一致するツールの呼び出しの特定）の単体テスト。"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from dialog_helpers import (
    ACCEPT_EDITS,
    CLAUDE_SESSION,
    FRAME,
    HINT,
    STARTED_AT,
    bash_rows,
    call_row,
    dialog_of,
    dialog_rows,
    result_row,
    target_of,
    user_row,
    write_transcript,
)
from mindstella.features.dialogs import tool_calls
from mindstella.features.dialogs.tool_calls import ToolCall

RM = {"command": "rm -f check/*"}


def _project(tmp_path: Path) -> tuple[Path, Path]:
    """作業フォルダと、その会話の記録のフォルダを返却する。"""
    folder = tmp_path / "ws"
    folder.mkdir()
    name = "".join(char if char.isascii() and char.isalnum() else "-" for char in str(folder))
    return folder, tmp_path / "config" / "projects" / name


def _call(name: str, given: dict[str, object], *, cwd: Path = Path("/ws")) -> ToolCall:
    """呼び出しを作る。"""
    return ToolCall(
        id="toolu_1", name=name, input=given, cwd=cwd, transcript=Path("/t.jsonl"), work_started_at=STARTED_AT
    )


def test_transcript_files(tmp_path: Path) -> None:
    """今の会話の記録のみを集める（正常系）。"""
    # 準備
    folder, project = _project(tmp_path)
    main = write_transcript(project / f"{CLAUDE_SESSION}.jsonl", user_row())
    first = write_transcript(project / CLAUDE_SESSION / "subagents" / "agent-a1.jsonl", user_row())
    second = write_transcript(project / CLAUDE_SESSION / "subagents" / "agent-a2.jsonl", user_row())
    write_transcript(project / "other.jsonl", user_row())
    write_transcript(project / "other" / "subagents" / "agent-b1.jsonl", user_row())
    # 実行
    files = tool_calls.transcript_files(target_of(tmp_path / "config", folder), CLAUDE_SESSION)
    # 検証
    assert files == (main, first, second)


def test_transcript_files_when_missing(tmp_path: Path) -> None:
    """記録が無ければ空にする（正常系）。"""
    # 実行
    files = tool_calls.transcript_files(target_of(tmp_path / "config", tmp_path), CLAUDE_SESSION)
    # 検証
    assert files == ()


@pytest.mark.parametrize(
    ("change", "is_same"),
    [
        pytest.param("none", True, id="unchanged"),
        pytest.param("append", False, id="appended"),
        pytest.param("subagent", False, id="subagent-added"),
    ],
)
def test_transcript_signature(tmp_path: Path, change: str, is_same: bool) -> None:  # noqa: FBT001
    """変化を見分ける（正常系）。"""
    # 準備
    main = write_transcript(tmp_path / "main.jsonl", user_row())
    added = write_transcript(tmp_path / "subagents" / "agent.jsonl", user_row())
    before = tool_calls.transcript_signature((main,))
    texts = {"append": main.read_text(encoding="utf-8") * 2}
    main.write_text(texts.get(change, main.read_text(encoding="utf-8")), encoding="utf-8")
    os.utime(main, ns=(before[0][2], before[0][2]))
    files = {"subagent": (main, added)}.get(change, (main,))
    # 実行
    after = tool_calls.transcript_signature(files)
    # 検証
    assert (after == before) is is_same


@pytest.mark.parametrize(
    ("main", "subagent", "expected"),
    [
        pytest.param([("t1", RM["command"], False)], [], ["t1"], id="main"),
        pytest.param([], [("t2", RM["command"], False)], ["t2"], id="subagent"),
        pytest.param(
            [("t9", RM["command"], False)], [("t3", RM["command"], False)], ["t3", "t9"], id="two"
        ),
        pytest.param([("t1", RM["command"], True)], [], [], id="finished"),
        pytest.param([("t1", "rm -f other/*", False)], [], [], id="different"),
    ],
)
def test_find_matching_calls(
    tmp_path: Path,
    main: list[tuple[str, str, bool]],
    subagent: list[tuple[str, str, bool]],
    expected: list[str],
) -> None:
    """結果がまだ無い、一致する呼び出しを返却する（正常系）。"""
    # 準備
    files = [
        write_transcript(
            tmp_path / name,
            user_row(),
            *(call_row(call_id, "Bash", {"command": command}, cwd=tmp_path) for call_id, command, _ in calls),
            *(result_row(call_id) for call_id, _, is_finished in calls if is_finished),
        )
        for name, calls in (("main.jsonl", main), ("subagents/agent.jsonl", subagent))
    ]
    # 実行
    found = tool_calls.find_matching_calls(dialog_of(bash_rows(RM["command"])), files)
    # 検証
    assert [call.id for call in found] == expected
    assert all(call.cwd == tmp_path and call.input == RM for call in found)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("main.jsonl", "2026-12-30T01:42:00.000Z", id="main"),
        pytest.param("subagents/agent.jsonl", STARTED_AT, id="subagent"),
    ],
)
def test_find_matching_calls_when_work_started(tmp_path: Path, name: str, expected: str) -> None:
    """作業の開始時刻を求める（正常系）。"""
    # 準備
    meta = {**user_row("メタ", timestamp="2026-12-30T01:47:00.000Z"), "isMeta": True}
    path = write_transcript(
        tmp_path / name,
        user_row(),
        user_row("次の依頼", timestamp="2026-12-30T01:42:00.000Z"),
        result_row("t0"),
        meta,
        call_row("t1", "Bash", dict(RM), cwd=tmp_path),
    )
    # 実行
    found = tool_calls.find_matching_calls(dialog_of(bash_rows(RM["command"])), [path])
    # 検証
    assert [call.work_started_at for call in found] == [expected]


def test_find_matching_calls_when_max_rows(tmp_path: Path) -> None:
    """想定する最大の行数の記録を、上限の時間までに読み込む（正常系）。"""
    # 準備（結果がある呼び出し 18,500 件と、結果がまだ無い呼び出し 1 件）
    rows = [
        row
        for index in range(18500)
        for row in (call_row(f"t{index}", "Bash", dict(RM), cwd=tmp_path), result_row(f"t{index}"))
    ]
    path = write_transcript(
        tmp_path / "main.jsonl", user_row(), *rows, call_row("last", "Bash", dict(RM), cwd=tmp_path)
    )
    # 実行
    started = time.perf_counter()
    found = tool_calls.find_matching_calls(dialog_of(bash_rows(RM["command"])), [path])
    elapsed = time.perf_counter() - started
    # 検証
    assert [call.id for call in found] == ["last"]
    assert elapsed < 10


def test_find_matching_calls_when_line_incomplete(tmp_path: Path) -> None:
    """書き込みの途中の行を読み飛ばす（正常系）。"""
    # 準備
    path = write_transcript(tmp_path / "main.jsonl", user_row(), call_row("t1", "Bash", dict(RM), cwd=tmp_path))
    with path.open("a", encoding="utf-8") as file:
        file.write('{"type": "assistant", "mess')
    # 実行
    found = tool_calls.find_matching_calls(dialog_of(bash_rows(RM["command"])), [path])
    # 検証
    assert [call.id for call in found] == ["t1"]


CREATE = dialog_rows(
    (" Create file", " new.txt"),
    ("  1 hello", "  2 -item"),
    question="Do you want to create new.txt?",
    options=("Yes", ACCEPT_EDITS, "No"),
)
EDIT = dialog_rows(
    (" Edit file", " a.txt"),
    (" 1 -alpha", " 1 +beta", " 2  gamma"),
    question="Do you want to make this edit to a.txt?",
)
OVERWRITE = dialog_rows(
    (" Overwrite file", " a.txt"), (" 1 -alpha", " 1 +omega"), question="Do you want to overwrite a.txt?"
)
MCP = dialog_rows((" Tool use", " poc — Confirm Note Tool: (MCP)"), (' text: "memo"', " count: 2"))
NO_HEADING_BASH = (" rm -f check/*", FRAME, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", HINT)
NO_HEADING_MCP = (' text: "memo"', FRAME, " Do you want to proceed?", " ❯ 1. Yes", "   2. No", HINT)
HIDDEN = (*NO_HEADING_BASH[:-1], " ↑ 12 more lines", HINT)


@pytest.mark.parametrize(
    ("rows", "call"),
    [
        pytest.param(
            bash_rows("echo aaaa bbbb\n cccc dddd"), _call("Bash", {"command": "echo aaaa bbbb cccc dddd"}), id="wrapped"
        ),
        pytest.param(bash_rows("cd a\nrm b"), _call("Bash", {"command": "cd a\nrm b"}), id="multi-line"),
        pytest.param(HIDDEN, _call("Bash", {"command": "mkdir -p check\nrm -f check/*"}), id="hidden"),
        pytest.param(CREATE, _call("Write", {"file_path": "/ws/new.txt", "content": "hello\n-item"}), id="create"),
        pytest.param(OVERWRITE, _call("Write", {"file_path": "/ws/a.txt", "content": "omega"}), id="overwrite"),
        pytest.param(
            EDIT, _call("Edit", {"file_path": "/ws/a.txt", "old_string": "alpha", "new_string": "beta"}), id="edit"
        ),
        pytest.param(
            dialog_rows((" Read file",), (" Read(/etc/hosts)",)), _call("Read", {"file_path": "/etc/hosts"}), id="read"
        ),
        pytest.param(MCP, _call("mcp__poc__confirm_note", {"text": "memo", "count": 2}), id="mcp"),
        pytest.param(NO_HEADING_BASH, _call("Bash", dict(RM)), id="unknown-bash"),
        pytest.param(NO_HEADING_MCP, _call("mcp__poc__note", {"text": "memo"}), id="unknown-mcp"),
    ],
)
def test_matches(rows: tuple[str, ...], call: ToolCall) -> None:
    """種類ごとに照合する（正常系）。"""
    # 実行・検証
    assert tool_calls._matches(dialog_of(rows), call) is True


@pytest.mark.parametrize(
    ("rows", "call"),
    [
        pytest.param(bash_rows("rm -f check/*"), _call("Bash", {"command": "ls; rm -f check/*"}), id="partial"),
        pytest.param(
            CREATE, _call("Write", {"file_path": "/other/new.txt", "content": "hello\n-item"}), id="other-folder"
        ),
        pytest.param(
            EDIT, _call("Edit", {"file_path": "/ws/a.txt", "old_string": "alpha", "new_string": "omega"}), id="other-diff"
        ),
        pytest.param(MCP, _call("mcp__other__confirm_note", {"text": "memo", "count": 2}), id="other-server"),
        pytest.param(NO_HEADING_BASH, _call("WebFetch", {"url": "https://example.com"}), id="other-tool"),
        pytest.param(dialog_rows((" Bash command",), ()), _call("Bash", {"command": ""}), id="empty"),
        pytest.param(EDIT, _call("Bash", {"command": "1 -alpha 1 +beta 2 gamma"}), id="other-kind"),
    ],
)
def test_matches_when_different(rows: tuple[str, ...], call: ToolCall) -> None:
    """違う呼び出しを除外する（正常系）。"""
    # 実行・検証
    assert tool_calls._matches(dialog_of(rows), call) is False
