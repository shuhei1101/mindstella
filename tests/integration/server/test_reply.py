"""reply（スレッドへの返信）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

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


# 取り込んだ日時
TAKEN_AT = "2026-10-12T00:30:00+00:00"


def _write_open_thread(
    root: Path, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """既読で取り込んでいない利用者の書き込みと、その後の未読の書き込みを持つオープンの TH-1 を書き込む。"""
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A にする", read=True),
            make_post("TH-1-2", body="案 B も見たい"),
            target="D-1",
        ),
    )


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """返信を追加し、要約を書き直し、読み込んだ利用者の書き込みを取り込み済みにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _write_open_thread(root, make_post, make_thread, write_threads)
    seen_before = [post["seen"] for post in as_dicts(find_thread(root, "TH-1")["posts"])]
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[{"id": "TH-1", "body": "D-1 を案 A で決定にしました", "summary": "D-1 の案の相談。案 A で決定"}],
    )
    # 検証
    item = only_item(result)
    assert (item["id"], item["error"], item["post"], item["taken"], item["published"]) == (
        "TH-1",
        None,
        "TH-1-3",
        ["TH-1-1"],
        False,
    )
    thread = find_thread(root, "TH-1")
    first, second, reply = as_list(thread["posts"])
    assert as_dict(first)["taken"] == item["created"]
    assert as_dict(second)["taken"] is None
    assert (as_dict(reply)["author"], as_dict(reply)["body"], as_dict(reply)["read"]) == (
        "ai",
        "D-1 を案 A で決定にしました",
        True,
    )
    assert (thread["status"], thread["summary"]) == ("open", "D-1 の案の相談。案 A で決定")
    # 追加した AI の書き込みは利用者の未読で、利用者の書き込みの既読は呼ぶ前と同じ
    assert as_dict(reply)["seen"] is False
    assert [as_dict(first)["seen"], as_dict(second)["seen"]] == seen_before
    # 書き込みは公開せず、呼ぶ前の要約とタグを公開済みの値として残す
    assert as_dict(reply)["published"] is False
    assert thread["published_values"] == {"summary": None, "tags": []}


def test_normal_when_not_take(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """take を偽にすると返信と要約だけを書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _write_open_thread(root, make_post, make_thread, write_threads)
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[{"id": "TH-1", "body": "見ます", "summary": "案の相談", "take": False}],
    )
    # 検証
    assert only_item(result)["taken"] == []
    posts = as_dicts(find_thread(root, "TH-1")["posts"])
    assert [post["taken"] for post in posts[:2]] == [None, None]
    assert as_dicts(posts)[2]["author"] == "ai"


def test_error_when_thread_closed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """クローズのスレッドには返信せず、オープンに戻すよう返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="これは何？", read=True),
            status="closed",
            events=[
                {"kind": "closed", "author": "user", "reason": None, "created": "2026-10-12T01:00:00+00:00"}
            ],
        ),
    )
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "答えます", "summary": "質問"}])
    # 検証
    error = only_error(result)
    assert "TH-1" in error
    assert "set_thread_status" in error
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
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-9", "body": "答えます", "summary": "質問"}])
    # 検証
    assert "TH-9" in only_error(result)
    assert threads_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "答えます", "summary": "質問"}])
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
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "答えます", "summary": "質問"}])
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
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "答えます", "summary": "質問"}])
    # 検証
    assert result.is_error is True
    assert any(line.startswith("threads.yaml: items[0]") for line in result.text.splitlines())
    assert threads_path(root).read_bytes() == before


def test_error_when_body_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """空白だけの本文では返信しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "", "summary": "質問"}])
    # 検証
    assert "引数の誤り: body:" in only_error(result)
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
        "reply",
        workspace=str(root),
        items=[{"id": "TH-1", "body": "返信", "summary": "要約"}],
        session=other,
    )
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: reply")
    assert threads_path(root).read_bytes() == before


def test_normal_when_multiple_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """複数のスレッドへ 1 回で返信し、クローズのスレッドの件だけをエラーにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", body="これは何？", read=True)),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True),
            status="closed",
            events=[
                {"kind": "closed", "author": "user", "reason": None, "created": "2026-10-12T01:00:00+00:00"}
            ],
        ),
        make_thread("TH-3", make_post("TH-3-1", body="いつ使う？", read=True)),
    )
    closed_before = find_thread(root, "TH-2")
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[
            {"id": "TH-1", "body": "一覧です", "summary": "一覧の質問"},
            {"id": "TH-2", "body": "答えます", "summary": "質問"},
            {"id": "TH-3", "body": "再開のときです", "summary": "時期の質問"},
        ],
    )
    # 検証
    items = result_items(result)
    assert [item["id"] for item in items] == ["TH-1", "TH-2", "TH-3"]
    question, answer = as_dicts(find_thread(root, "TH-1")["posts"])
    assert (answer["author"], answer["body"]) == ("ai", "一覧です")
    assert question["taken"] is not None
    question, answer = as_dicts(find_thread(root, "TH-3")["posts"])
    assert (answer["author"], answer["body"]) == ("ai", "再開のときです")
    assert question["taken"] is not None
    assert "set_thread_status" in as_str(items[1]["error"])
    assert find_thread(root, "TH-2") == closed_before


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
    items = [{"id": "TH-1", "body": "答えます", "summary": "質問"}] * OVER_LIMIT_COUNT
    # 実行
    result = call_tool("reply", workspace=str(root), items=items)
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
    """返信と一緒に登録先のタスクを指定し、取り込んだ書き込みと未指定の書き込みに記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "feedback_check": {"enabled": True}})
    write_tasks(root, "T-1")
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=TAKEN_AT, feedback={"status": "pending"}),
            make_post("TH-1-2", read=True),
        ),
        make_thread("TH-2", make_post("TH-2-1", read=True)),
    )
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[
            {"id": "TH-1", "body": "登録しました", "summary": "指摘の登録の相談", "feedback": {"status": "registered", "tasks": ["T-1"]}},
            {"id": "TH-2", "body": "確認しました", "summary": "指摘の登録の相談"},
        ],
    )
    # 検証
    assert [item["feedback_pending"] for item in result_items(result)] == [False, True]
    recorded = [as_dict(post["feedback"]) for post in posts_of(root, "TH-1") if post["author"] == "user"]
    assert [(entry["status"], entry["tasks"]) for entry in recorded] == [("registered", ["T-1"])] * 2
    assert all(entry["at"] for entry in recorded)
    assert posts_of(root, "TH-2")[0]["feedback"] == {"status": "pending"}


def test_normal_when_feedback_check_disabled(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """確認が無効なら、指定なしの取り込みで未指定の記録を残さず、指定は記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True)),
        make_thread("TH-2", make_post("TH-2-1", read=True)),
    )
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[
            {"id": "TH-1", "body": "確認しました", "summary": "指摘の登録の相談"},
            {"id": "TH-2", "body": "確認しました", "summary": "指摘の登録の相談", "feedback": {"status": "none"}},
        ],
    )
    # 検証
    assert [item["feedback_pending"] for item in result_items(result)] == [False, False]
    assert "feedback" not in posts_of(root, "TH-1")[0]
    recorded = as_dict(posts_of(root, "TH-2")[0]["feedback"])
    assert recorded["status"] == "none"
    assert "tasks" not in recorded


def test_error_when_feedback_task_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """登録先のタスクが記録に無い件のみをエラーにし、ほかの件は適用する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_tasks(root, "T-1")
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True)),
        make_thread("TH-2", make_post("TH-2-1", read=True)),
    )
    # 実行
    result = call_tool(
        "reply",
        workspace=str(root),
        items=[
            {"id": "TH-1", "body": "登録しました", "summary": "指摘の登録の相談", "feedback": {"status": "registered", "tasks": ["T-1", "T-9"]}},
            {"id": "TH-2", "body": "登録しました", "summary": "指摘の登録の相談", "feedback": {"status": "registered", "tasks": ["T-1"]}},
        ],
    )
    # 検証
    refused, applied = result_items(result)
    assert "T-9" in as_str(refused["error"])
    assert "T-1" not in as_str(refused["error"])
    assert [(post["id"], post["taken"]) for post in posts_of(root, "TH-1")] == [("TH-1-1", None)]
    assert applied["error"] is None
    taken, reply = posts_of(root, "TH-2")
    assert taken["taken"] is not None
    assert as_dict(taken["feedback"])["tasks"] == ["T-1"]
    assert reply["body"] == "登録しました"


def test_error_when_feedback_target_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """取り込んだ利用者の書き込みが無いスレッドへの指定は、件ごとのエラーにする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=False)))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool(
        "reply", workspace=str(root), items=[{"id": "TH-1", "body": "見ました", "summary": "指摘の登録の相談", "feedback": {"status": "none"}}]
    )
    # 検証
    assert "thread" in only_error(result)
    assert threads_path(root).read_bytes() == before


@pytest.mark.parametrize(
    "feedback",
    [
        pytest.param({"status": "registered"}, id="tasks_missing"),
        pytest.param({"status": "registered", "tasks": []}, id="tasks_empty"),
        pytest.param({"status": "registered", "tasks": ["T-1", "T-1"]}, id="tasks_duplicated"),
        pytest.param({"status": "none", "tasks": ["T-1"]}, id="tasks_with_none"),
    ],
)
def test_error_when_feedback_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    feedback: dict[str, object],
) -> None:
    """status と tasks の組が誤っている件は、何も書き換えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_tasks(root, "T-1")
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("reply", workspace=str(root), items=[{"id": "TH-1", "body": "登録しました", "summary": "指摘の登録の相談", "feedback": feedback}])
    # 検証
    assert only_error(result).startswith("引数の誤り: feedback")
    assert threads_path(root).read_bytes() == before
