"""set_thread_status（スレッドの状態の書き換え）の結合テスト。"""

from __future__ import annotations

from pathlib import Path

from json_values import as_dict, as_dicts, as_list
from workspace_fixtures import RECORD_DIR, mindstella_session

from .fixture_types import (
    CallTool,
    LockDirs,
    MakeItem,
    MakePost,
    MakeThread,
    MakeWorkspace,
    McpServer,
    WriteThreads,
)
from .thread_helpers import drop_thread_key, find_thread, threads_path

# 取り込んだ日時
TAKEN_AT = "2026-10-12T00:30:00+00:00"

# 利用者がクローズにした記録
USER_CLOSED = {
    "kind": "closed",
    "author": "user",
    "reason": None,
    "created": "2026-10-12T01:00:00+00:00",
}


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """AI が理由つきでクローズにし、作成者・理由・日時を残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A にする", read=True, taken=TAKEN_AT),
            make_post("TH-1-2", author="ai", body="案 A で記録しました", seen=True),
            make_post("TH-1-3", body="了解", read=True, taken=TAKEN_AT),
        ),
    )
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="closed", reason="了解を受けた"
    )
    # 検証
    assert result.is_error is False
    assert result.data == {"id": "TH-1", "status": "closed", "changed": True, "published": False}
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "closed"
    last = as_list(thread["events"])[-1]
    assert (as_dict(last)["kind"], as_dict(last)["author"], as_dict(last)["reason"], as_dict(last)["published"]) == ("closed", "ai", "了解を受けた", False)
    assert as_dict(last)["created"]
    assert [post["id"] for post in as_dicts(thread["posts"])] == ["TH-1-1", "TH-1-2", "TH-1-3"]


def test_normal_when_reopen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """クローズのスレッドを AI が理由つきでオープンに戻す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1", make_post("TH-1-1", body="これは何？"), status="closed", events=[USER_CLOSED]
        ),
    )
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="open", reason="質問に答える"
    )
    reply = call_tool("reply", workspace=str(root), id="TH-1", body="答えます", summary="質問")
    # 検証
    assert result.is_error is False
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "open"
    last = as_list(thread["events"])[-1]
    assert (as_dict(last)["kind"], as_dict(last)["author"], as_dict(last)["reason"]) == ("reopened", "ai", "質問に答える")
    assert reply.is_error is False


def test_normal_when_unchanged(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """既に引き渡した状態なら記録を追加せずに返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", status="closed", events=[USER_CLOSED]))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), id="TH-1", status="closed")
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["changed"] is False
    assert threads_path(root).read_bytes() == before


def test_error_when_reason_too_long(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """上限を超える理由では状態を変えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="closed", reason="あ" * 401
    )
    # 検証
    assert result.is_error is True
    assert "エラー: 引数の誤り: reason:" in result.text
    assert threads_path(root).read_bytes() == before


def test_error_when_thread_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """無い ID を指すと何も書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), id="TH-9", status="closed")
    # 検証
    assert result.is_error is True
    assert "TH-9" in result.text
    assert threads_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), id="TH-1", status="closed")
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは前の状態を残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT)))
    before = threads_path(root).read_bytes()
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), id="TH-1", status="closed")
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
    drop_thread_key(root, "posts")
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), id="TH-1", status="closed")
    # 検証
    assert result.is_error is True
    assert any(line.startswith("threads.yaml: items[0]") for line in result.text.splitlines())
    assert threads_path(root).read_bytes() == before


def test_error_when_awaiting_posts(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """取り込んでいない利用者の書き込みがあるスレッドは AI がクローズにできない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", body="了解", read=True)))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="closed", reason="了解を受けた"
    )
    # 検証
    assert result.is_error is True
    assert "TH-1-1" in result.text
    assert "update_thread" in result.text
    assert threads_path(root).read_bytes() == before


def test_error_when_ai_post_unseen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """利用者が読み込んでいない AI の書き込みがあるスレッドは、最後が利用者の書き込みでも AI がクローズにできない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A にする", read=True, taken=TAKEN_AT),
            make_post("TH-1-2", author="ai", body="案 A で記録しました", seen=False),
            make_post("TH-1-3", body="了解", read=True, taken=TAKEN_AT),
        ),
    )
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="closed", reason="了解を受けた"
    )
    # 検証
    assert result.is_error is True
    assert "TH-1-2" in result.text
    assert threads_path(root).read_bytes() == before


def test_normal_when_reopen_with_unseen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """オープンに戻すときは取り込み待ちと利用者の既読を確認しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="これは何？"),
            make_post("TH-1-2", author="ai", body="答えます", seen=False),
            status="closed",
            events=[USER_CLOSED],
        ),
    )
    # 実行
    result = call_tool(
        "set_thread_status", workspace=str(root), id="TH-1", status="open", reason="質問に答える"
    )
    # 検証
    assert result.is_error is False
    assert find_thread(root, "TH-1")["status"] == "open"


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
    result = mcp_server.call("set_thread_status", workspace=str(root), id="TH-1", status="closed", session=other)
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: set_thread_status")
    assert threads_path(root).read_bytes() == before
