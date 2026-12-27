"""update_thread（スレッドの書き換え）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict, as_dicts, as_list, as_str
from workspace_fixtures import RECORD_DIR, mindstella_session

from .thread_helpers import (
    OVER_LIMIT_COUNT,
    drop_thread_key,
    find_thread,
    only_error,
    only_item,
    posts_of,
    result_items,
    threads_path,
    write_tasks,
)

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        LockDirs,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        McpServer,
        SnapshotTree,
        WriteThreads,
    )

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
    """返信せずに、読み込んだ利用者の書き込みを取り込み済みにして要約を書き直す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1", make_post("TH-1-1", body="了解", read=True), status="closed", events=[USER_CLOSED]
        ),
    )
    # 実行
    result = call_tool(
        "update_thread",
        workspace=str(root),
        items=[{"id": "TH-1", "summary": "D-6 の確認を出す操作の質問。了解を受けた", "take": True}],
    )
    # 検証
    assert only_item(result) == {"id": "TH-1", "error": None, "taken": ["TH-1-1"], "feedback_pending": False}
    thread = find_thread(root, "TH-1")
    assert thread["summary"] == "D-6 の確認を出す操作の質問。了解を受けた"
    assert as_dicts(thread["posts"])[0]["taken"] is not None
    assert (thread["status"], len(as_list(thread["posts"])), thread["events"]) == (
        "closed",
        1,
        [USER_CLOSED],
    )
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data == {"items": []}


def test_normal_when_tags(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """タグだけを引き渡した一覧で置き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", tags=["画面"], summary="相談"))
    # 実行
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-1", "tags": ["画面", "調査"]}])
    # 検証
    assert only_item(result)["error"] is None
    thread = find_thread(root, "TH-1")
    assert (thread["tags"], thread["summary"]) == (["画面", "調査"], "相談")


def test_error_when_nothing_to_update(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """変えるものが無いときは書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-1"}])
    # 検証
    assert "引数の誤り: summary:" in only_error(result)
    assert threads_path(root).read_bytes() == before


def test_error_when_thread_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """無い ID は書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-9", "take": True}])
    # 検証
    assert "TH-9" in only_error(result)
    assert threads_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-1", "take": True}])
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
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-1", "summary": "相談"}])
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
    result = call_tool("update_thread", workspace=str(root), items=[{"id": "TH-1", "summary": "相談"}])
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
    result = mcp_server.call(
        "update_thread",
        workspace=str(root),
        items=[{"id": "TH-1", "summary": "要約"}],
        session=other,
    )
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: update_thread")
    assert threads_path(root).read_bytes() == before


def test_normal_when_multiple_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """複数のスレッドを 1 回で取り込み済みにし、無いスレッドの件だけをエラーにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", body="了解", read=True)),
        make_thread("TH-2", make_post("TH-2-1", body="了解", read=True)),
    )
    # 実行
    result = call_tool(
        "update_thread",
        workspace=str(root),
        items=[
            {"id": "TH-1", "take": True},
            {"id": "TH-9", "take": True},
            {"id": "TH-2", "take": True, "summary": "了解を受けた"},
        ],
    )
    # 検証
    items = result_items(result)
    assert [item["id"] for item in items] == ["TH-1", "TH-9", "TH-2"]
    assert (items[0]["taken"], items[2]["taken"]) == (["TH-1-1"], ["TH-2-1"])
    assert "TH-9" in as_str(items[1]["error"])
    first, second = find_thread(root, "TH-1"), find_thread(root, "TH-2")
    assert as_dicts(first["posts"])[0]["taken"] is not None
    assert as_dicts(second["posts"])[0]["taken"] is not None
    assert second["summary"] == "了解を受けた"


def test_error_when_too_many_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """101 件を指定すると、何も書き込まずにエラーで終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = snapshot_tree(root)
    items = [{"id": "TH-1", "take": True}] * OVER_LIMIT_COUNT
    # 実行
    result = call_tool("update_thread", workspace=str(root), items=items)
    # 検証
    assert result.is_error is True
    assert "エラー: 引数の誤り: items:" in result.text
    assert "100" in result.text
    assert snapshot_tree(root) == before


def test_normal_when_feedback_given(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    valid_settings: dict[str, object],
) -> None:
    """取り込み済みのスレッドに、返信も要約の変更もせずに指定し、再度の指定で置き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "feedback_check": {"enabled": True}})
    write_tasks(root, "T-1", "T-2")
    taken_at = "2026-10-12T00:30:00+00:00"
    nothing = {"status": "none", "at": taken_at}
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=taken_at, feedback=nothing),
            make_post("TH-1-2", read=True, taken="2026-10-12T00:40:00+00:00", feedback={"status": "pending"}),
            status="closed",
            events=[USER_CLOSED],
            summary="一覧の相談",
        ),
    )
    before = find_thread(root, "TH-1")
    # 実行
    first = call_tool(
        "update_thread",
        workspace=str(root),
        items=[{"id": "TH-1", "feedback": {"status": "registered", "tasks": ["T-1"]}}],
    )
    recorded_first = [as_dict(post["feedback"]) for post in posts_of(root, "TH-1")]
    second = call_tool(
        "update_thread",
        workspace=str(root),
        items=[{"id": "TH-1", "feedback": {"status": "registered", "tasks": ["T-1", "T-2"]}}],
    )
    recorded_second = [as_dict(post["feedback"]) for post in posts_of(root, "TH-1")]
    # 検証
    assert only_item(first)["feedback_pending"] is False
    assert only_item(second)["feedback_pending"] is False
    assert (recorded_first[0], recorded_first[1]["tasks"]) == (nothing, ["T-1"])
    assert (recorded_second[0], recorded_second[1]["tasks"]) == (nothing, ["T-1", "T-2"])
    after = find_thread(root, "TH-1")
    assert {key: after[key] for key in ("summary", "tags", "status")} == {
        key: before[key] for key in ("summary", "tags", "status")
    }
    assert len(as_list(after["posts"])) == 2
