"""new_thread（スレッドを作成する）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict, as_dicts, as_list
from workspace_fixtures import RECORD_DIR, mindstella_session

from .thread_helpers import drop_thread_key, find_thread, threads_path

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        LockDirs,
        MakeItem,
        MakeThread,
        MakeWorkspace,
        McpServer,
        WriteThreads,
    )


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """AI の質問を最初の書き込みにしてオープンのスレッドを作成する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    existing = make_thread("TH-1")
    write_threads(root, existing)
    # 実行
    result = call_tool(
        "new_thread",
        workspace=str(root),
        body="D-1 の比べた結果を Issue に起票してよいですか",
        summary="D-1 の比べた結果を Issue に起票してよいかの確認。返事待ち",
        tags=["起票"],
        target="D-1",
    )
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert (result.data["id"], result.data["post"]) == ("TH-2", "TH-2-1")
    created = find_thread(root, "TH-2")
    assert (created["status"], created["tags"], created["target"]) == ("open", ["起票"], "D-1")
    assert created["summary"] == "D-1 の比べた結果を Issue に起票してよいかの確認。返事待ち"
    assert len(as_list(created["posts"])) == 1
    post = as_dict(as_list(created["posts"])[0])
    assert (post["author"], post["read"], "taken" in post) == ("ai", True, False)
    # AI の書き込みは利用者の未読
    assert post["seen"] is False
    assert find_thread(root, "TH-1") == existing
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data is not None
    assert [item["id"] for item in as_dicts(awaiting.data["items"])] == ["TH-1"]


def test_error_when_body_empty(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """空白だけの本文では作成しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = call_tool("new_thread", workspace=str(root), body="  ", summary="確認")
    # 検証
    assert result.is_error is True
    assert "エラー: 引数の誤り: body:" in result.text
    assert not threads_path(root).exists()


def test_error_when_target_not_found(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """無い項目へは作成しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = call_tool(
        "new_thread", workspace=str(root), body="起票してよいですか", summary="確認", target="D-9"
    )
    # 検証
    assert result.is_error is True
    assert "D-9" in result.text
    assert not threads_path(root).exists()


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("new_thread", workspace=str(root), body="確認", summary="確認")
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは前のスレッドを残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("new_thread", workspace=str(root), body="確認", summary="確認")
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "Traceback" not in result.text
    assert threads_path(root).read_bytes() == before


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """手で崩した threads.yaml には書き込まずに、合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    drop_thread_key(root, "status")
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("new_thread", workspace=str(root), body="確認", summary="確認")
    # 検証
    assert result.is_error is True
    assert any(line.startswith("threads.yaml: items[0]") for line in result.text.splitlines())
    assert threads_path(root).read_bytes() == before


def test_error_when_not_mindstella_session(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    mcp_server: McpServer,
) -> None:
    """MindStella のセッションでない呼び出しでは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    assert mcp_server.state_home is not None
    mindstella_session(mcp_server.state_home, root)
    before = threads_path(root).read_bytes()
    other = {"cwd": str(root), "claude_session_id": "c-other"}
    # 実行
    result = mcp_server.call("new_thread", workspace=str(root), body="問い", summary="要約", session=other)
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: new_thread")
    assert threads_path(root).read_bytes() == before
