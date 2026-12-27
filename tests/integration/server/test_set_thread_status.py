"""set_thread_status（スレッドの状態の書き換え）の結合テスト。"""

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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "了解を受けた"}],
    )
    # 検証
    assert only_item(result) == {
        "id": "TH-1",
        "error": None,
        "status": "closed",
        "changed": True,
        "kept": False,
        "taken": [],
        "published": False,
        "feedback_pending": False,
    }
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "closed"
    last = as_dict(as_list(thread["events"])[-1])
    assert (last["kind"], last["author"], last["reason"], last["published"]) == ("closed", "ai", "了解を受けた", False)
    assert last["created"]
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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "open", "reason": "質問に答える"}],
    )
    reply = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "答えます", "summary": "質問"}])
    # 検証
    assert (only_item(result)["status"], only_item(result)["changed"]) == ("open", True)
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "open"
    last = as_dict(as_list(thread["events"])[-1])
    assert (last["kind"], last["author"], last["reason"]) == ("reopened", "ai", "質問に答える")
    assert only_item(reply)["error"] is None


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
    result = call_tool("set_thread_status", workspace=str(root), items=[{"id": "TH-1", "status": "closed"}])
    # 検証
    assert only_item(result)["changed"] is False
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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "あ" * 401}],
    )
    # 検証
    assert "引数の誤り: reason:" in only_error(result)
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
    result = call_tool("set_thread_status", workspace=str(root), items=[{"id": "TH-9", "status": "closed"}])
    # 検証
    assert "TH-9" in only_error(result)
    assert threads_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), items=[{"id": "TH-1", "status": "closed"}])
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
    result = call_tool("set_thread_status", workspace=str(root), items=[{"id": "TH-1", "status": "closed"}])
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
    result = call_tool("set_thread_status", workspace=str(root), items=[{"id": "TH-1", "status": "closed"}])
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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "了解を受けた"}],
    )
    # 検証
    error = only_error(result)
    assert "TH-1-1" in error
    assert "take: true" in error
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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "了解を受けた"}],
    )
    # 検証
    assert "TH-1-2" in only_error(result)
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
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "open", "reason": "質問に答える"}],
    )
    # 検証
    assert (only_item(result)["status"], only_item(result)["changed"]) == ("open", True)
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
    result = mcp_server.call(
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed"}],
        session=other,
    )
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: set_thread_status")
    assert threads_path(root).read_bytes() == before


def test_normal_when_multiple_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """件ごとに取り込みとクローズをまとめて実行し、処理できない件は理由を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", body="了解", read=True)),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True, taken=TAKEN_AT),
            make_post("TH-2-2", author="ai", seen=False),
        ),
        make_thread("TH-3", make_post("TH-3-1")),
    )
    before = [find_thread(root, "TH-2"), find_thread(root, "TH-3")]
    # 実行
    result = call_tool(
        "set_thread_status",
        workspace=str(root),
        items=[
            {"id": "TH-1", "status": "closed", "take": True},
            {"id": "TH-2", "status": "closed", "take": True},
            {"id": "TH-3", "status": "closed", "take": True},
            {"id": "TH-9", "status": "closed", "take": True},
        ],
    )
    # 検証
    items = result_items(result)
    assert [item["id"] for item in items] == ["TH-1", "TH-2", "TH-3", "TH-9"]
    closed, unseen, unread, missing = items
    assert (closed["error"], closed["changed"], closed["taken"]) == (None, True, ["TH-1-1"])
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "closed"
    assert as_dicts(thread["posts"])[0]["taken"] is not None
    assert "TH-2-2" in as_str(unseen["error"])
    assert "TH-3-1" in as_str(unread["error"])
    # AI が未読の書き込みは、`thread` で読み込むよう案内する
    assert "thread" in as_str(unread["error"])
    assert "TH-9" in as_str(missing["error"])
    # 処理できなかったスレッドは、AI の既読も取り込みも変えない
    assert [find_thread(root, "TH-2"), find_thread(root, "TH-3")] == before


def test_normal_when_kept(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """オープンのスレッドを理由つきで残し、同じ呼び出しで別のスレッドをクローズにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT), make_post("TH-1-2", author="ai")
        ),
        make_thread(
            "TH-2", make_post("TH-2-1", read=True, taken=TAKEN_AT), make_post("TH-2-2", author="ai")
        ),
    )
    keep_item = {"id": "TH-2", "status": "keep", "reason": "利用者が後で参照する一覧"}
    # 実行
    first = call_tool(
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "報告だけ"}, keep_item],
    )
    after_first = threads_path(root).read_bytes()
    second = call_tool("set_thread_status", workspace=str(root), items=[keep_item])
    # 検証
    closed, kept = result_items(first)
    assert (closed["status"], closed["kept"]) == ("closed", False)
    assert (kept["status"], kept["changed"], kept["kept"], kept["published"]) == (
        "open",
        True,
        True,
        False,
    )
    thread = find_thread(root, "TH-2")
    keep = as_dict(thread["keep"])
    assert (keep["author"], keep["reason"], keep["last_post"], keep["published"]) == (
        "ai",
        "利用者が後で参照する一覧",
        "TH-2-2",
        False,
    )
    assert keep["created"]
    assert (thread["status"], thread["events"]) == ("open", [])
    assert only_item(second)["changed"] is False
    assert threads_path(root).read_bytes() == after_first


def test_error_when_keep_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """理由が無い・クローズ・取り込み待ちのスレッドは残さない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT)),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True, taken=TAKEN_AT),
            status="closed",
            events=[USER_CLOSED],
        ),
        make_thread("TH-3", make_post("TH-3-1", read=True)),
    )
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "set_thread_status",
        workspace=str(root),
        items=[
            {"id": "TH-1", "status": "keep"},
            {"id": "TH-2", "status": "keep", "reason": "一覧"},
            {"id": "TH-3", "status": "keep", "reason": "一覧"},
        ],
    )
    # 検証
    no_reason, closed, awaiting = [as_str(item["error"]) for item in result_items(result)]
    assert "引数の誤り: reason:" in no_reason
    assert "TH-2 は残せません。オープンに戻して" in closed
    assert "TH-3-1" in awaiting
    assert threads_path(root).read_bytes() == before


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
    items = [{"id": "TH-1", "status": "closed"}] * OVER_LIMIT_COUNT
    # 実行
    result = call_tool("set_thread_status", workspace=str(root), items=items)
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
    """取り込み・クローズ・登録する指摘が無いことの指定を、1 回の呼び出しで終える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "feedback_check": {"enabled": True}})
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", body="了解", read=True)),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True, taken=TAKEN_AT, feedback={"status": "pending"}),
            status="closed",
            events=[USER_CLOSED],
        ),
    )
    # 実行
    result = call_tool(
        "set_thread_status",
        workspace=str(root),
        items=[
            {"id": thread_id, "status": "closed", "reason": "了解を受けた", "take": True, "feedback": {"status": "none"}}
            for thread_id in ("TH-1", "TH-2")
        ],
    )
    # 検証
    items = result_items(result)
    assert [(item["error"], item["changed"], item["feedback_pending"]) for item in items] == [
        (None, True, False),
        (None, False, False),
    ]
    assert find_thread(root, "TH-1")["status"] == "closed"
    assert [as_dict(posts_of(root, thread_id)[0]["feedback"])["status"] for thread_id in ("TH-1", "TH-2")] == ["none"] * 2


def test_error_when_close_rejected_with_feedback(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """クローズを拒否する件は、指定も記録しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=TAKEN_AT, feedback={"status": "pending"}),
            make_post("TH-1-2", author="ai", seen=False),
        ),
    )
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "set_thread_status",
        workspace=str(root),
        items=[{"id": "TH-1", "status": "closed", "reason": "了解を受けた", "feedback": {"status": "none"}}],
    )
    # 検証
    assert "TH-1-2" in only_error(result)
    assert threads_path(root).read_bytes() == before
