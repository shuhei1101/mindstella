"""commit（書き換えのまとまり）の結合テスト。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from external_source_fixtures import EXT_BODY, MakeExternalWorld, external_item
from json_values import as_dict, as_dicts, as_int, as_list, as_str
from mdmark_cli_fixtures import (
    CLI_DIR,
    CLI_SCRIPT,
    UNDECLARED_PACKAGE,
    WARN_LINES,
    cli_source,
    npm_calls,
    path_with,
    place_cli,
    write_fake_npm,
)
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import (
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    RECORD_DIR,
    STATE_SESSION_PATH,
    TEST_SESSION_ID,
    mindstella_session,
    workspace_id_of,
    write_yaml,
)

from .history_helpers import (
    DECISION_ITEM,
    add_item,
    commit,
    read_changes,
    read_history,
    read_items,
    remove_item,
    update_item,
    write_settings,
)
from .http_helpers import EventStream, http_request, post_json
from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook
from .thread_helpers import find_thread, only_item, posts_of, threads_path

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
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
        StartServer,
        WriteThreads,
    )

# 手で崩した `changes.yaml`（`pending` から `added` を削除した）
BROKEN_CHANGES = "last_seq: 0\nsets: []\npending:\n  changed: []\n"


def test_normal(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """まだまとめていない書き換えを、説明つきのまとまりにする（正常系）。"""
    # 準備
    root = make_workspace()
    decision_id = add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "足す")
    update_item(call_tool, root, decision_id, {"answer": "種類ごとに分ける"})
    task_id = add_item(call_tool, root, "tasks", {"title": "決める", "task_type": "作業", "status": "未着手"})
    first = read_changes(root)
    before = {
        "decisions": (root / RECORD_DIR / "decisions.yaml").read_bytes(),
        "tasks": (root / RECORD_DIR / "tasks.yaml").read_bytes(),
    }
    # 実行
    result = call_tool("commit", workspace=str(root), summary="D-1 を決め、T-1 を積む")
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["id"] == "V-2"
    assert result.data["added"] == [task_id]
    assert result.data["changed"] == [decision_id]
    assert result.data["summary"] == "D-1 を決め、T-1 を積む"
    changes = read_changes(root)
    assert as_dicts(changes["sets"])[0]["id"] == "V-2"
    assert as_dicts(changes["sets"])[0]["until_seq"] == changes["last_seq"]
    assert changes["pending"] == {"added": [], "changed": []}
    history_seq = as_dicts(read_history(root)["D-1"]["history"])[0]["seq"]
    assert (
        as_int(as_dicts(first["sets"])[0]["until_seq"])
        < as_int(history_seq)
        <= as_int(as_dicts(changes["sets"])[0]["until_seq"])
    )
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == before["decisions"]
    assert (root / RECORD_DIR / "tasks.yaml").read_bytes() == before["tasks"]


def test_normal_when_nothing_pending(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """まとめる書き換えが無いときは、まとまりを追加しない（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "足す")
    before = snapshot_tree(root)
    # 実行
    result = call_tool("commit", workspace=str(root), summary="何もしない")
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["id"] is None
    assert result.data["at"] is None
    assert result.data["summary"] is None
    assert result.data["added"] == []
    assert result.data["changed"] == []
    assert snapshot_tree(root) == before


def test_error_when_summary_empty(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """空白だけの説明は引数の誤りにして、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    before = snapshot_tree(root)
    # 実行
    result = call_tool("commit", workspace=str(root), summary="   ")
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: 引数の誤り: summary:")
    assert snapshot_tree(root) == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree
) -> None:
    """手で崩した changes.yaml が残っていると、まとめずに合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"changes.yaml": BROKEN_CHANGES})
    before = snapshot_tree(root)
    # 実行
    result = call_tool("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    assert "changes.yaml: pending" in result.text
    assert snapshot_tree(root) == before


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは、まとめずにエラーの行を返却する（異常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    before = snapshot_tree(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "Traceback" not in result.text
    assert snapshot_tree(root) == before


def test_normal_when_item_removed(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """削除した項目だけがあるときも、まとまりを 1 つ追加する（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "notes", {"title": "メモ", "content": "中身"})
    add_item(call_tool, root, "notes", {"title": "重複したメモ", "content": "中身"})
    commit(call_tool, root, "足す")
    remove_item(call_tool, root, "N-2")
    # 実行
    result = call_tool("commit", workspace=str(root), summary="重複した N-2 を消す")
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["id"] == "V-2"
    assert result.data["removed"] == [{"id": "N-2", "kind": "notes", "title": "重複したメモ"}]
    changes = read_changes(root)
    assert [entry["id"] for entry in as_dicts(as_dicts(changes["sets"])[0]["removed"])] == ["N-2"]
    pending = as_dict(changes["pending"])
    assert pending["added"] == []
    assert pending["changed"] == []
    assert pending.get("removed", []) == []


def test_normal_when_external_pending(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """外部の変更が残っていれば、外部の変更のまとまりにして自分のまとまりは作らない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": "last_seq: 1\nsets: []\npending:\n  added: []\n  changed:\n  - D-1\n  by: external\n"
        },
    )
    # 実行
    result = call_tool("commit", workspace=str(root), summary="AI の書き換え")
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["id"] is None
    changes = read_changes(root)
    first = as_dict(as_list(changes["sets"])[0])
    assert (first["by"], first["summary"], first["changed"]) == ("external", "ほかのセッションの書き込み", ["D-1"])
    assert changes["pending"] == {"added": [], "changed": []}


def test_error_when_not_mindstella_session(
    make_workspace: MakeWorkspace, mcp_server: McpServer
) -> None:
    """MindStella のセッションでない呼び出しではまとめない（異常系）。"""
    # 準備
    root = make_workspace()
    add_item(mcp_server.call, root, "decisions", DECISION_ITEM)
    assert mcp_server.state_home is not None
    mindstella_session(mcp_server.state_home, root)
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    other = {"cwd": str(root), "claude_session_id": "c-other"}
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="まとめる", session=other)
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: MindStella のセッションだけが呼べます: commit")
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()



def _start_with_webhook(world: SessionWorld, webhook: FakeWebhook) -> tuple[McpServer, Path]:
    """Webhook の URL を記載した設定のファイルを指定して常駐サーバーを起動し、MindStella のセッションを持つワークスペースを作る。"""
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    server = world.start({MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND, WEBHOOK_FILE_ENV: str(path)})
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, session=TEST_SESSION_ID, claude_session_id="c-mindstella-test")
    return server, world.folder()


def test_normal_when_hand_back(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """hand_back が真では、まとめる書き換えが無くても、結果を返却した後に作業の完了の通知を呼ぶ（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    add_item(server.call, root, "decisions", DECISION_ITEM)
    assert server.call("commit", workspace=str(root), summary="足す").is_error is False
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    result = server.call("commit", workspace=str(root), summary="質問に答えた", hand_back=True)
    wait_until(lambda: webhook.requests)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"] is None
    assert len(webhook.requests) == 1
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before


def test_normal_when_not_hand_back(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """hand_back を引き渡さない commit では、まとまりを追加しても通知を呼ばない（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    add_item(server.call, root, "decisions", DECISION_ITEM)
    # 実行
    result = server.call("commit", workspace=str(root), summary="D-1 を足す")
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"] is not None
    assert webhook.requests == []


def _add_task(server: McpServer, root: Path, title: str, status: str) -> str:
    """状態を指定してタスクを追加し、ID を返却する。"""
    return add_item(server.call, root, "tasks", {"title": title, "task_type": "作業", "status": status})


def test_error_when_open_tasks_remain(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """hand_back が真で、未着手・進行中のタスクが残っていれば、まとめずに残っているタスクを返却して拒む（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    ids = [
        _add_task(server, root, "画面を作る", "未着手"),
        _add_task(server, root, "API を作る", "進行中"),
        _add_task(server, root, "後で決める", "保留"),
        _add_task(server, root, "調べる", "完了"),
    ]
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    result = server.call("commit", workspace=str(root), summary="T-1 を積む", hand_back=True)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is True
    lines = result.text.splitlines()
    assert lines[0].startswith("エラー: 未着手・進行中のタスクが残っています")
    assert any(line.startswith(f"{ids[0]}: 未着手") for line in lines)
    assert any(line.startswith(f"{ids[1]}: 進行中") for line in lines)
    assert not any(line.startswith(f"{ids[2]}:") or line.startswith(f"{ids[3]}:") for line in lines)
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before
    assert as_dict(read_changes(root)["pending"])["added"] == ids
    assert webhook.requests == []


# 取り込んだ日時
TAKEN_AT = "2026-10-12T00:30:00+00:00"


@pytest.fixture
def seen_reply_posts(make_post: MakePost) -> Callable[[str], list[dict[str, object]]]:
    """取り込み済みの利用者の書き込みと、利用者が既読の AI の返信を作る関数を返却する。"""

    def _make(thread_id: str) -> list[dict[str, object]]:
        """スレッドの ID から、利用者の書き込みと AI の返信の並びを作る。"""
        return [
            make_post(f"{thread_id}-1", body=f"{thread_id} の質問", read=True, taken=TAKEN_AT),
            make_post(f"{thread_id}-2", author="ai", body="答えました"),
        ]

    return _make


def test_error_when_undecided_threads_remain(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    seen_reply_posts: Callable[[str], list[dict[str, object]]],
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """hand_back が真で、利用者が既読で返信のないオープンのスレッドが残っていれば、まとめずに残っているスレッドを返却して拒む（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    add_item(server.call, root, "decisions", DECISION_ITEM)
    keep = {"author": "user", "reason": None, "created": TAKEN_AT}
    write_threads(
        root,
        make_thread("TH-1", *seen_reply_posts("TH-1"), summary="一覧の相談"),
        make_thread("TH-2", *seen_reply_posts("TH-2")),
        make_thread(
            "TH-3",
            make_post("TH-3-1", read=True, taken=TAKEN_AT),
            make_post("TH-3-2", author="ai", seen=False),
        ),
        make_thread("TH-4", *seen_reply_posts("TH-4"), make_post("TH-4-3")),
        make_thread("TH-5", *seen_reply_posts("TH-5"), keep={**keep, "last_post": "TH-5-2"}),
        make_thread(
            "TH-6",
            *seen_reply_posts("TH-6"),
            status="closed",
            events=[{"kind": "closed", "author": "user", "reason": None, "created": TAKEN_AT}],
        ),
        make_thread(
            "TH-7",
            *seen_reply_posts("TH-7"),
            make_post("TH-7-3", author="ai"),
            keep={**keep, "last_post": "TH-7-2"},
        ),
    )
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    threads_before = threads_path(root).read_bytes()
    # 実行
    result = server.call("commit", workspace=str(root), summary="D-1 を足す", hand_back=True)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is True
    lines = result.text.splitlines()
    assert lines[0].startswith("エラー: 利用者が既読で返信のないスレッドが残っています")
    rows = [line for line in lines if line.startswith("TH-")]
    assert [row.split(": ")[0] for row in rows] == ["TH-1", "TH-2", "TH-7"]
    assert rows[0].startswith("TH-1: 一覧の相談")
    assert rows[1].startswith("TH-2: TH-2 の質問")
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before
    assert threads_path(root).read_bytes() == threads_before
    assert webhook.requests == []


def test_error_when_tasks_and_threads_remain(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    seen_reply_posts: Callable[[str], list[dict[str, object]]],
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """残っているタスクとスレッドを 1 回のエラーで返却する（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    task_id = _add_task(server, root, "API を作る", "進行中")
    write_threads(root, make_thread("TH-1", *seen_reply_posts("TH-1")))
    # 実行
    result = server.call("commit", workspace=str(root), summary="a", hand_back=True)
    # 検証
    assert result.is_error is True
    heads = [line.split(": ")[0] for line in result.text.splitlines()]
    assert f"{task_id}: 進行中" in result.text
    assert heads.index(task_id) < heads.index("TH-1")


def test_normal_when_undecided_threads_during_work(
    make_workspace: MakeWorkspace,
    seen_reply_posts: Callable[[str], list[dict[str, object]]],
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """hand_back が偽では、決めていないスレッドが残っていてもまとめる（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    write_threads(root, make_thread("TH-1", *seen_reply_posts("TH-1")))
    # 実行
    result = call_tool("commit", workspace=str(root), summary="D-1 を足す")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"]


def test_normal_when_publishing_keep(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    seen_reply_posts: Callable[[str], list[dict[str, object]]],
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """AI の残す指定を公開し、残したスレッドがあっても手番を返せる（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    keep = {
        "author": "ai",
        "reason": "利用者が後で参照する一覧",
        "created": TAKEN_AT,
        "last_post": "TH-1-2",
    }
    write_threads(
        root, make_thread("TH-1", *seen_reply_posts("TH-1"), keep={**keep, "published": False})
    )
    # 実行
    result = server.call("commit", workspace=str(root), summary="残した", hand_back=True)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert "TH-1" in as_list(result.data["published"])
    assert find_thread(root, "TH-1")["keep"] == keep


def test_normal_when_open_tasks_during_work(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """hand_back を引き渡さない commit は、未着手・進行中のタスクが残っていてもまとめる（正常系）。"""
    # 準備
    root = make_workspace()
    task_id = add_item(call_tool, root, "tasks", {"title": "画面を作る", "task_type": "作業", "status": "未着手"})
    # 実行
    result = call_tool("commit", workspace=str(root), summary="T-1 を積む")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"]
    assert result.data["added"] == [task_id]
    assert "status: 未着手" in (root / RECORD_DIR / "tasks.yaml").read_text(encoding="utf-8")


def test_error_when_tasks_schema_mismatch_on_hand_back(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """hand_back が真で、手で崩した tasks.yaml ではまとめず、合わない箇所を返却する（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    _add_task(server, root, "画面を作る", "未着手")
    tasks = root / RECORD_DIR / "tasks.yaml"
    seq = read_changes(root)["last_seq"]
    broken = "\n".join(line for line in tasks.read_text(encoding="utf-8").splitlines() if not line.strip().startswith("status:"))
    tasks.write_text(broken + "\n", encoding="utf-8")
    # 手で崩した書き換えを常駐サーバーの変更の検出が記録し終えてから、呼ぶ前の中身を取る
    wait_until(lambda: as_int(read_changes(root)["last_seq"]) > as_int(seq))
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    result = server.call("commit", workspace=str(root), summary="a", hand_back=True)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is True
    assert any(line.startswith("tasks.yaml: ") for line in result.text.splitlines()), result.text
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before
    assert webhook.requests == []


def test_normal_when_no_tasks_file_on_hand_back(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """tasks.yaml が無いワークスペースでは、タスクが 0 件として手番を返却する commit を通す（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    decision_id = add_item(server.call, root, "decisions", DECISION_ITEM)
    tasks = root / RECORD_DIR / "tasks.yaml"
    tasks.unlink(missing_ok=True)
    # 実行
    result = server.call("commit", workspace=str(root), summary="D-1 を足す", hand_back=True)
    wait_until(lambda: webhook.requests)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"]
    assert result.data["added"] == [decision_id]
    assert len(webhook.requests) == 1
    assert not tasks.exists()


# AI がクローズにして、まだ公開していない状態の記録
UNPUBLISHED_AI_CLOSED = {
    "kind": "closed",
    "author": "ai",
    "reason": None,
    "created": "2026-10-12T02:00:00+00:00",
    "published": False,
}


def test_normal_when_publishing_threads(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
) -> None:
    """まだまとめていない書き換えをまとめ、公開していない AI の書き込みと状態の記録を同時に公開する（正常系）。"""
    # 準備
    root = make_workspace()
    decision_id = add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "足す")
    update_item(call_tool, root, decision_id, {"answer": "種類ごとに分ける"})
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post(
                "TH-1-2", author="ai", body="D-1 を決めました [変更](#diff=next)", published=False
            ),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSED],
        ),
    )
    # 実行
    result = call_tool("commit", workspace=str(root), summary="D-1 を決めた")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["id"], result.data["changed"], result.data["published"]) == (
        "V-2",
        [decision_id],
        ["TH-1"],
    )
    thread = find_thread(root, "TH-1")
    assert "published" not in as_dicts(thread["posts"])[1]
    assert "published" not in as_dicts(thread["events"])[0]
    assert as_dicts(thread["posts"])[1]["body"] == "D-1 を決めました [変更](#diff=V-2)"
    read = as_dicts(http_request(serve_preview(root), "/api/threads").json()["threads"])
    assert [(item["id"], item["status"]) for item in read] == [("TH-1", "closed")]
    assert [post["id"] for post in as_dicts(read[0]["posts"])] == ["TH-1-1", "TH-1-2"]


def test_normal_when_only_publishing(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """まだまとめていない書き換えが無くても、公開していない AI のスレッドと要約を公開する（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "足す")
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            summary="案の決定",
            published_values={"summary": "案の相談", "tags": []},
        ),
        make_thread(
            "TH-2",
            make_post("TH-2-1", author="ai", body="質問です [変更](#diff=next)"),
            published=False,
        ),
    )
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    result = call_tool("commit", workspace=str(root), summary="公開する")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["id"], result.data["published"]) == (None, ["TH-1", "TH-2"])
    assert "published_values" not in find_thread(root, "TH-1")
    second = find_thread(root, "TH-2")
    assert "published" not in second
    assert as_dicts(second["posts"])[0]["body"] == "質問です [変更](#diff=next)"
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before


# 外部の資料の見回りの間隔を、テストの間に間隔で見回らない長さにする環境変数
SLOW_WATCH_ENV = {"MINDSTELLA_EXTERNAL_WATCH_INTERVAL": "600"}

# commit の結果が返った後に、届いている通知を読み込む上限秒数
QUEUED_EVENT_TIMEOUT_SEC = 1

# 初回の見回りの通知を待つ上限秒数
FIRST_WATCH_TIMEOUT_SEC = 10

# 直コミットで書き換えた後の外部の資料の本文
COMMITTED_BODY = "# 台本 1\n\n直コミットで書き換えた台詞\n"


def test_normal_when_external_doc_committed(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> None:
    """外部の資料へ直コミットした後の commit で、見回りの間隔を待たずに画面へ changed を送信する（正常系）。"""
    # 準備
    world = make_external_world(extra_env=SLOW_WATCH_ENV)
    root = make_workspace(external_item("A-1"))
    url = world.preview_url(root)
    events = open_events(url)
    # 書き換えの無い commit で (ext, develop) の初回の見回りを済ませ、その changed を読み捨てる
    first = world.server.call("commit", workspace=str(root), summary="初回の見回り")
    assert first.is_error is False, first.text
    assert events.wait_for_changed(FIRST_WATCH_TIMEOUT_SEC) is True
    # 直コミットの前の本文を保持させる
    before = http_request(url, "/api/records").json()
    world.direct_commit(root, COMMITTED_BODY)
    # 実行
    result = world.server.call("commit", workspace=str(root), summary="外部の資料を修正する")
    changed = events.wait_for_changed(QUEUED_EVENT_TIMEOUT_SEC)
    records = http_request(url, "/api/records").json()
    # 検証
    assert as_dict(as_dict(before["external_docs"])["A-1"])["body"] == EXT_BODY
    assert result.is_error is False, result.text
    assert changed is True
    assert as_dict(as_dict(records["external_docs"])["A-1"])["body"] == COMMITTED_BODY


# 決まっていない検討事項の記録のファイル（状態のフォルダのワークスペースごとのフォルダに配置する）
OPEN_DECISIONS_FILE = "open_decisions.json"

# 案 A を採用した案の並び
DECIDED_OPTIONS = [{"key": "A", "content": "案 A", "adopted": True}]


def _open_decisions_path(server: McpServer, root: Path) -> Path:
    """ワークスペースの `open_decisions.json` のパスを返却する。"""
    assert server.state_home is not None
    return server.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), OPEN_DECISIONS_FILE)


def _write_open_decisions(server: McpServer, root: Path, *decisions: str) -> None:
    """`open_decisions.json` を引き渡した検討事項の ID で書き込む。"""
    path = _open_decisions_path(server, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"decisions": list(decisions)}), encoding="utf-8")


def _read_open_decisions(server: McpServer, root: Path) -> object:
    """`open_decisions.json` の中身を返却する。"""
    return cast("object", json.loads(_open_decisions_path(server, root).read_text(encoding="utf-8")))


def _reviewing_doc(make_item: MakeItem, item_id: str) -> dict[str, object]:
    """状態が `確認中` の資料を作る。"""
    return make_item(item_id, status="確認中")


def _pointing(*doc_ids: str) -> list[dict[str, str]]:
    """資料を指す検討事項の `related` を作る。"""
    return [{"to": doc_id, "type": "see_also"} for doc_id in doc_ids]


def _adopt(server: McpServer, root: Path, decision_id: str) -> None:
    """検討事項の案 A を採用する。エラーならテストを止める。"""
    result = server.call("adopt", workspace=str(root), items=[{"id": decision_id, "key": "A"}])
    assert only_item(result)["error"] is None


def _doc_statuses(root: Path) -> dict[str, object]:
    """資料の ID → 状態を返却する。"""
    return {str(item["id"]): item["status"] for item in read_items(root, "docs.yaml")}


def test_normal_when_docs_completed(start_server: StartServer, make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """手番を返す commit で、決まった検討事項が指す確認中の資料を完成にする（正常系）。"""
    # 準備
    server = start_server()
    root = make_workspace(
        make_item("D-1", related=_pointing("A-1", "A-4")),
        make_item("D-2", related=_pointing("A-2")),
        make_item("D-3", status="保留", related=_pointing("A-2")),
        make_item("D-4", status="決定済み", options=DECIDED_OPTIONS, related=_pointing("A-3")),
        make_item("D-5", related=_pointing("A-4")),
        *[_reviewing_doc(make_item, item_id) for item_id in ("A-1", "A-2", "A-3", "A-4")],
        bodies={f"{item_id}.mark.md": "本文\n" for item_id in ("A-1", "A-2", "A-3", "A-4")},
    )
    _write_open_decisions(server, root, "D-1", "D-2", "D-3", "D-5")
    _adopt(server, root, "D-1")
    _adopt(server, root, "D-2")
    # 実行
    result = server.call("commit", workspace=str(root), summary="D-1・D-2 を決めた", hand_back=True)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["completed_docs"] == ["A-1"]
    assert set(as_list(result.data["changed"])) == {"D-1", "D-2", "A-1"}
    assert _doc_statuses(root) == {"A-1": "完成", "A-2": "確認中", "A-3": "確認中", "A-4": "確認中"}
    entry = as_dicts(read_history(root)["A-1"]["history"])[0]
    assert (entry["by"], as_dict(entry["before"])["status"]) == ("ai", "確認中")
    assert _read_open_decisions(server, root) == {"decisions": ["D-3", "D-5"]}


def test_normal_when_docs_completed_after_commit_during_work(
    start_server: StartServer, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """作業の途中の commit では資料を変えず、手番を返す commit で完成にする（正常系）。"""
    # 準備
    server = start_server()
    root = make_workspace(
        make_item("D-1", related=_pointing("A-1")),
        _reviewing_doc(make_item, "A-1"),
        bodies={"A-1.mark.md": "本文\n"},
    )
    _write_open_decisions(server, root, "D-1")
    _adopt(server, root, "D-1")
    # 実行
    first = server.call("commit", workspace=str(root), summary="D-1 を決めた")
    statuses_after_first = _doc_statuses(root)
    open_after_first = _read_open_decisions(server, root)
    second = server.call("commit", workspace=str(root), summary="手番を返す", hand_back=True)
    # 検証
    assert first.is_error is False, first.text
    assert first.data is not None
    assert first.data["completed_docs"] == []
    assert statuses_after_first == {"A-1": "確認中"}
    assert open_after_first == {"decisions": ["D-1"]}
    assert second.is_error is False, second.text
    assert second.data is not None
    assert second.data["id"] is not None
    assert (second.data["changed"], second.data["completed_docs"]) == (["A-1"], ["A-1"])
    assert _doc_statuses(root) == {"A-1": "完成"}


def test_normal_when_docs_completion_skipped(
    start_server: StartServer,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """資料の YAML がスキーマに合わなくても、まとまりの追加と公開を続ける（正常系）。"""
    # 準備
    server = start_server()
    doc = _reviewing_doc(make_item, "A-1")
    root = make_workspace(make_item("D-1", related=_pointing("A-1")), doc, bodies={"A-1.mark.md": "本文\n"})
    _write_open_decisions(server, root, "D-1")
    _adopt(server, root, "D-1")
    write_yaml(root / RECORD_DIR / "docs.yaml", {"items": [{**doc, "status": "スキーマに無い状態"}]})
    write_threads(root, make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", seen=False, published=False)))
    # 実行
    result = server.call("commit", workspace=str(root), summary="D-1 を決めた", hand_back=True)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["changed"], result.data["published"], result.data["completed_docs"]) == (["D-1"], ["TH-1"], [])
    assert _read_open_decisions(server, root) == {"decisions": ["D-1"]}
    wait_until(lambda: "mindstella.docs.completion_skipped" in server.stderr_text())
    assert server.stderr_text().count("mindstella.docs.completion_skipped") == 1


# 本文の点検のテストのワークスペースが使用する mdmark のタグと、npm のバージョン
MDMARK_TAG = "v0.17.2"
MDMARK_VERSION = "0.17.2"

# 点検待ちの A-1 を持ち、まだまとめていない書き換えにも A-1 がある changes.yaml
WAITING_PENDING = "last_seq: 1\nsets: []\npending: {added: [], changed: [A-1], by: ai}\nbody_check: {waiting: [{id: A-1}]}\n"

# 点検待ちの A-1 をまとめ済みで、まだまとめていない書き換えが無い changes.yaml
WAITING_COMMITTED = (
    "last_seq: 1\n"
    "sets:\n- {id: V-1, at: '2026-10-01T00:00:00+00:00', summary: 足す, until_seq: 1, added: [A-1], changed: [], by: ai}\n"
    "pending: {added: [], changed: []}\n"
    "body_check: {waiting: [{id: A-1}]}\n"
)

# プレビューの詳細の描画でオフの、mdmark の機能
PREVIEW_OFF_FEATURES = {
    "glossary", "backlinks", "comments", "anchors", "sections", "toc", "views", "mermaid", "side-toc",
    "back-to-top", "diagram-resize", "lightbox",
}  # fmt: skip

# 最後の使用からの経過を作る秒数
HOUR_SEC = 3600
DAY_SEC = 86400


def _include(path: str) -> str:
    """取り込みのマーカーを作る。"""
    return f'<!-- include: {{"path": "{path}"}} -->'


@pytest.fixture
def make_checked_workspace(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> Callable[..., Path]:
    """設定の mdmark.version がタグで、引き渡した本文の資料を持つワークスペースを作る関数を返却する。"""

    def _make(bodies: dict[str, str], *, changes: str = WAITING_PENDING, name: str = "workspace") -> Path:
        """資料の ID → 本文と、changes.yaml の中身からワークスペースを作る。"""
        return make_workspace(
            *(make_item(item_id) for item_id in bodies),
            settings={**valid_settings, "mdmark": {"version": MDMARK_TAG}},
            raw_files={"changes.yaml": changes},
            bodies={f"{item_id}.mark.md": text for item_id, text in bodies.items()},
            name=name,
        )

    return _make


def _state_home(server: McpServer) -> Path:
    """常駐サーバーの状態のフォルダの環境変数が指すフォルダを返却する。"""
    assert server.state_home is not None
    return server.state_home


def _place(server: McpServer, *, text: str = "", config: str = "") -> None:
    """取得済みの CLI として、決めた行を出力する偽の CLI を配置する。"""
    place_cli(_state_home(server), MDMARK_VERSION, cli_source(text=text, config=config))


def _body_check(result: dict[str, object] | None) -> dict[str, object]:
    """commit の結果の body_check を返却する。"""
    assert result is not None
    return as_dict(result["body_check"])


def _log_lines(server: McpServer, *words: str) -> list[str]:
    """常駐サーバーのログのうち、引き渡した語を全て含む行を返却する。"""
    return [line for line in server.stderr_text().splitlines() if all(word in line for word in words)]


def _versions(state_home: Path) -> list[str]:
    """取得した CLI のフォルダの名前を、名前の順に返却する。"""
    return sorted(path.name for path in (state_home / CLI_DIR).iterdir())


def test_error_when_body_warnings(
    make_checked_workspace: Callable[..., Path], mcp_server: McpServer, snapshot_tree: SnapshotTree
) -> None:
    """点検待ちの本文に記載の警告があれば、まとめずに箇所と修正方法を返却して拒む（異常系）。"""
    # 準備
    _place(mcp_server, text=WARN_LINES)
    root = make_checked_workspace(
        {"A-1": f"# 題\n\nWARN\n\n{_include('../evidence/a.md')}\n", "A-2": "正しい本文\n"},
        changes=WAITING_PENDING.replace("[{id: A-1}]", "[{id: A-1}, {id: A-2}]"),
    )
    (root / "evidence").mkdir()
    (root / "evidence" / "a.md").write_text("根拠\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="A-1 を足す")
    # 検証
    assert result.is_error is True
    lines = result.text.splitlines()
    assert lines[0].startswith("エラー: 本文に記載の警告があります")
    assert "force" in lines[0]
    assert [line.split(": ")[1] for line in lines[1:]] == ["docs/A-1.mark.md:3", "docs/A-1.mark.md:5"]
    assert all(line.startswith("A-1: ") for line in lines[1:])
    assert snapshot_tree(root) == before


def test_error_when_committed_body_has_warnings(
    make_checked_workspace: Callable[..., Path], mcp_server: McpServer
) -> None:
    """まだまとめていない書き換えが無くても、点検待ちの本文を点検して拒む（異常系）。"""
    # 準備
    _place(mcp_server, text=WARN_LINES)
    root = make_checked_workspace({"A-1": f"{_include('../evidence/a.md')}\n"}, changes=WAITING_COMMITTED)
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    assert "A-1: docs/A-1.mark.md:1: " in result.text
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before


def test_error_when_tasks_remain_and_body_warnings(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """残っているタスクと記載の警告を 1 回のエラーで返却し、force でもタスクの検証を省かない（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    _place(server, text=WARN_LINES)
    write_settings(root, mdmark={"version": MDMARK_TAG})
    task_id = _add_task(server, root, "画面を作る", "未着手")
    add_item(
        server.call,
        root,
        "docs",
        {"title": "手引き", "doc_type": "文書", "status": "下書き", "body_markdown": f"{_include('../evidence/a.md')}\n"},
    )
    before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    rejected = server.call("commit", workspace=str(root), summary="a", hand_back=True)
    forced = server.call("commit", workspace=str(root), summary="a", hand_back=True, force=True)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert (rejected.is_error, forced.is_error) == (True, True)
    assert 0 <= rejected.text.find(f"{task_id}: 未着手") < rejected.text.find("A-1: docs/A-1.mark.md:1: ")
    assert f"{task_id}: 未着手" in forced.text
    assert "A-1: " not in forced.text
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == before
    assert webhook.requests == []


@pytest.mark.parametrize(
    ("changes", "changed"),
    [pytest.param(WAITING_PENDING, ["A-1"], id="pending"), pytest.param(WAITING_COMMITTED, [], id="committed")],
)
def test_normal_when_forced(
    make_checked_workspace: Callable[..., Path], mcp_server: McpServer, changes: str, changed: list[str]
) -> None:
    """force が真では、記載の警告を残してまとめ、強制したことをまとまりに記録する（正常系）。"""
    # 準備
    _place(mcp_server, text=WARN_LINES)
    root = make_checked_workspace({"A-1": "# 題\n\nWARN\n"}, changes=changes)
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="強制", force=True)
    written = read_changes(root)
    again = mcp_server.call("commit", workspace=str(root), summary="続き")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"] is not None
    warnings = as_dicts(_body_check(result.data)["warnings"])
    assert [(entry["id"], entry["file"], entry["line"]) for entry in warnings] == [("A-1", "docs/A-1.mark.md", 3)]
    first = as_dicts(written["sets"])[0]
    assert first["body_check"] == {"forced": True, "warnings": warnings}
    assert (first["added"], first["changed"]) == ([], changed)
    assert "body_check" not in written
    assert again.is_error is False, again.text
    assert _body_check(again.data)["status"] == "none"


@pytest.mark.parametrize(
    ("kind", "line", "logged"),
    [
        pytest.param("unknown_mark", 1, 0, id="unknown_mark"),
        pytest.param("unknown_mark_arg", 1, 0, id="unknown_mark_arg"),
        pytest.param("mark_option_unapplied", 1, 0, id="mark_option_unapplied"),
        pytest.param("map_unknown_key", 1, 0, id="map_unknown_key"),
        pytest.param("legacy_mark", 3, 0, id="legacy_mark"),
        pytest.param("future_kind", 1, 1, id="future_kind"),
    ],
)
def test_normal_when_only_ignored_notices(
    tmp_path: Path,
    make_checked_workspace: Callable[..., Path],
    start_server: StartServer,
    kind: str,
    line: int,
    logged: int,
) -> None:
    """プレビューに出ない通知と、表に無い種類のみの本文では拒まない（正常系）。"""
    # 準備
    server = start_server()
    copied = tmp_path / "config.yaml"
    _place(
        server,
        text=f'lines.push("-:{line}: {kind}: 通知"); '
        f'fs.copyFileSync(process.argv[process.argv.indexOf("--config") + 1], {json.dumps(str(copied))});',
    )
    root = make_checked_workspace({"A-1": '<!-- map: {"title": "図"} -->\n\n文 <!-- table: data --> 文\n'})
    # 実行
    result = server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is False, result.text
    assert _body_check(result.data) == {"status": "checked", "reason": None, "warnings": []}
    config = as_dict(cast("object", yaml.safe_load(copied.read_text(encoding="utf-8"))))
    features = as_dict(config["features"])
    assert {name for name, enabled in features.items() if enabled is False} == PREVIEW_OFF_FEATURES
    wait_until(lambda: len(_log_lines(server, "mindstella.commit.body_check_unknown_kind", kind)) == logged)


def test_normal_when_cli_unavailable(
    tmp_path: Path, make_checked_workspace: Callable[..., Path], start_server: StartServer
) -> None:
    """node か npm が無い端末では、取り込み先のみを点検する（正常系）。"""
    # 準備
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("git", "tmux"):
        found = shutil.which(name)
        assert found is not None
        (tools / name).symlink_to(found)
    server = start_server(extra_env={"PATH": str(tools)})
    table = '<!-- table: {"kind": "data"} -->\n\n| 列 |\n| --- |\n| 値 |\n'
    root = make_checked_workspace({"A-1": table})
    # 実行
    first = server.call("commit", workspace=str(root), summary="a")
    after_first = read_changes(root)
    update_item(server.call, root, "A-1", {"body_markdown": f"{table}\n{_include('../evidence/a.md')}\n"})
    second = server.call("commit", workspace=str(root), summary="b")
    # 検証
    assert first.is_error is False, first.text
    checked = _body_check(first.data)
    assert checked["status"] == "unavailable"
    assert checked["reason"]
    assert "body_check" not in after_first
    assert second.is_error is True
    assert "A-1: docs/A-1.mark.md:7: " in second.text
    assert wait_until(lambda: _log_lines(server, "mindstella.commit.body_check_incomplete", "unavailable"))


@pytest.mark.parametrize(
    ("version", "text"),
    [
        pytest.param("0.17.0", "", id="install"),
        pytest.param(MDMARK_VERSION, "process.exit(2);", id="exit-2"),
        pytest.param(MDMARK_VERSION, "setInterval(() => {}, 1000); return;", id="no-answer"),
    ],
)
def test_normal_when_check_failed(
    tmp_path: Path,
    make_checked_workspace: Callable[..., Path],
    start_server: StartServer,
    version: str,
    text: str,
) -> None:
    """取得か点検に失敗してもまとめ、終えられなかった本文を点検待ちに残す（正常系）。"""
    # 準備: 点検を待つ上限を差し替えずに起動する。install は、使用しないバージョンのみを配置して取得させる
    npm = write_fake_npm(tmp_path / "npm", exit_code=1)
    server = start_server(extra_env={"PATH": path_with(npm), "PYTHONPATH": ""})
    place_cli(_state_home(server), version, cli_source(text=text))
    root = make_checked_workspace({"A-1": "本文\n"})
    # 実行
    result = server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["id"] == "V-1"
    checked = _body_check(result.data)
    assert checked["status"] == "failed"
    assert checked["reason"]
    assert read_changes(root)["body_check"] == {"waiting": [{"id": "A-1"}]}
    wait_until(lambda: _log_lines(server, "mindstella.commit.body_check_incomplete"))
    assert len(_log_lines(server, "mindstella.commit.body_check_incomplete", "failed")) == 1


def test_normal_when_cli_installed(
    tmp_path: Path, make_checked_workspace: Callable[..., Path], start_server: StartServer
) -> None:
    """取得済みでないバージョンの CLI を 1 回のみ取得し、使用していない古いバージョンを削除する（正常系）。"""
    # 準備
    npm = write_fake_npm(tmp_path / "npm")
    server = start_server(extra_env={"PATH": path_with(npm)})
    now = time.time()
    for version, age_sec in (("0.17.0", 2 * DAY_SEC), ("0.17.1", HOUR_SEC)):
        os.utime(place_cli(_state_home(server), version, cli_source()), (now - age_sec, now - age_sec))
    root = make_checked_workspace({"A-1": "本文\n"})
    # 実行
    first = server.call("commit", workspace=str(root), summary="a")
    update_item(server.call, root, "A-1", {"body_markdown": "変えた本文\n"})
    second = server.call("commit", workspace=str(root), summary="b")
    # 検証
    assert [_body_check(result.data)["status"] for result in (first, second)] == ["checked", "checked"]
    calls = npm_calls(npm)
    assert len(calls) == 1
    assert calls[0][0] == "install"
    assert "--ignore-scripts" in calls[0]
    assert [arg for arg in calls[0] if "@" in arg] == [f"@shuhei_nishikawa/mdmark@{MDMARK_VERSION}"]
    assert _versions(_state_home(server)) == ["0.17.1", MDMARK_VERSION]


def test_error_when_include_heading_missing(
    make_checked_workspace: Callable[..., Path], mcp_server: McpServer
) -> None:
    """取り込み先のファイルがあっても、指定した見出しの ID が無ければ拒む（異常系）。"""
    # 準備
    _place(
        mcp_server,
        config=(
            'lines.push("docs/A-1.mark.md:1: syntax_warning: CLI の記法の警告", '
            '"docs/A-1.mark.md:3: include_target_missing: CLI の見出しの警告", '
            '"docs/A-1.mark.md:5: include_target_missing: CLI のファイルの警告");'
        ),
    )
    body = f"# 題\n\n{_include('A-2.mark.md#無い見出し')}\n\n{_include('../files/none.txt')}\n"
    root = make_checked_workspace({"A-1": body, "A-2": "# 別の題\n"})
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    lines = [line for line in result.text.splitlines() if line.startswith("A-1: ")]
    assert len(lines) == 2
    assert lines[0] == "A-1: docs/A-1.mark.md:3: CLI の見出しの警告"
    assert lines[1].startswith("A-1: docs/A-1.mark.md:5: 取り込み先を取得できません: ../files/none.txt")
    assert "CLI の記法の警告" not in result.text
    assert "CLI のファイルの警告" not in result.text


@pytest.mark.parametrize("force", [pytest.param(False, id="normal"), pytest.param(True, id="forced")])
def test_normal_when_body_changed_during_check(
    tmp_path: Path, make_checked_workspace: Callable[..., Path], start_server: StartServer, *, force: bool
) -> None:
    """点検の間もほかの書き込みを受け付け、変わった本文では拒まずに点検待ちに残す（正常系）。"""
    # 準備: 点検は、始まったことを started で知らせ、signal ができるまで待つ
    started, signal = tmp_path / "started", tmp_path / "signal"
    server = start_server()
    _place(
        server,
        text=f'fs.writeFileSync({json.dumps(str(started))}, ""); '
        f"while (!fs.existsSync({json.dumps(str(signal))})) "
        f"Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 20); {WARN_LINES}",
    )
    root = make_checked_workspace({"A-1": "# 題\n\nWARN\n"})
    other = make_checked_workspace({"A-1": "本文\n"}, changes=WAITING_COMMITTED, name="other")
    urls = [
        as_str(as_dict(server.call("preview_url", workspace=str(folder)).data)["url"]) for folder in (root, other)
    ]
    client = server.connect()
    session = mindstella_session(_state_home(server), root)
    # 実行
    with ThreadPoolExecutor(1) as pool:
        committing = pool.submit(
            client.call, "commit", workspace=str(root), summary="a", session=session, force=force
        )
        wait_until(started.exists)
        commented = post_json(urls[1], "/api/comments", {"target": "A-1", "body": "確認した"})
        edited = post_json(urls[0], "/api/edits", {"target": "A-1", "op": "set", "key": "body", "value": "# 題\n"})
        saved = post_json(urls[0], "/api/edits/save", {})
        waited = not committing.done()
        signal.touch()
        result = committing.result()
    # 検証
    assert waited is True
    assert (commented.status, edited.status, saved.status) == (201, 201, 200)
    assert "WARN" not in (root / "docs" / "A-1.mark.md").read_text(encoding="utf-8")
    assert result.is_error is False, result.text
    checked = _body_check(result.data)
    assert (checked["status"], checked["warnings"]) == ("failed", [])
    assert read_changes(root)["body_check"] == {"waiting": [{"id": "A-1"}]}


def test_normal_when_cli_installed_concurrently(
    tmp_path: Path, make_checked_workspace: Callable[..., Path], start_server: StartServer
) -> None:
    """取得の間にほかの commit が同じバージョンを配置した場合は、配置されたものを使用する（正常系）。"""
    # 準備
    target = tmp_path / "state" / CLI_DIR / MDMARK_VERSION
    npm = write_fake_npm(tmp_path / "npm", also=(target,))
    server = start_server(extra_env={"PATH": path_with(npm)})
    root = make_checked_workspace({"A-1": "本文\n"})
    # 実行
    result = server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is False, result.text
    assert _body_check(result.data)["status"] == "checked"
    assert _versions(_state_home(server)) == [MDMARK_VERSION]
    assert (target / CLI_SCRIPT).is_file()


def test_error_when_body_written_just_before(
    make_checked_workspace: Callable[..., Path], make_item: MakeItem, mcp_server: McpServer
) -> None:
    """変更の検知を待たずに commit を呼んでも、書き込んだ本文を点検して拒む（異常系）。"""
    # 準備: 応答の途中のセッションにし、変更の検知を動かす
    _place(mcp_server, text=WARN_LINES)
    root = make_checked_workspace({}, changes="last_seq: 0\nsets: []\npending: {added: [], changed: []}\n")
    add_item(mcp_server.call, root, "notes", {"title": "メモ", "content": "中身"})
    # 実行
    (root / "docs" / "A-1.mark.md").write_text("WARN\n", encoding="utf-8")
    write_yaml(root / RECORD_DIR / "docs.yaml", {"items": [make_item("A-1")]})
    result = mcp_server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is True
    assert "A-1: docs/A-1.mark.md:1: " in result.text
    changes = read_changes(root)
    assert changes["sets"] == []
    assert changes["body_check"] == {"waiting": [{"id": "A-1"}]}


def test_normal_when_include_not_shown(
    make_checked_workspace: Callable[..., Path], mcp_server: McpServer
) -> None:
    """単独のマーカーでない取り込みのマーカーでは、取り込み先が無くても拒まない（正常系）。"""
    # 準備
    reports = ", ".join(f'"docs/A-1.mark.md:{line}: include_target_missing: 無い"' for line in (1, 3, 6))
    _place(mcp_server, config=f"lines.push({reports});")
    marker = _include("../files/none.txt")
    root = make_checked_workspace({"A-1": f"文 {marker} 文\n\n{marker} 文\n\n<div>\n{marker}\n</div>\n"})
    # 実行
    result = mcp_server.call("commit", workspace=str(root), summary="a")
    # 検証
    assert result.is_error is False, result.text
    assert _body_check(result.data) == {"status": "checked", "reason": None, "warnings": []}


# 指摘の登録漏れの確認を有効にした設定
FEEDBACK_CHECK_ON = {"feedback_check": {"enabled": True}}


def test_error_when_feedback_unspecified(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """確認が有効なワークスペースで、指定なしで取り込んだスレッドが残っていれば、ほかの検査の結果とまとめて返却して拒む（異常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    write_settings(root, **FEEDBACK_CHECK_ON)
    _add_task(server, root, "API を作る", "進行中")
    closed: dict[str, object] = {
        "status": "closed",
        "events": [{"kind": "closed", "author": "user", "reason": None, "created": TAKEN_AT}],
    }
    feedbacks: dict[str, dict[str, object]] = {
        "TH-1": {"status": "pending"},
        "TH-2": {"status": "pending"},
        "TH-3": {"status": "registered", "tasks": ["T-1"], "at": TAKEN_AT},
        "TH-4": {"status": "none", "at": TAKEN_AT},
    }
    overrides = {"TH-1": {"summary": "一覧の相談"}, "TH-2": closed}
    write_threads(
        root,
        *(
            make_thread(
                thread_id,
                make_post(f"{thread_id}-1", body=f"{thread_id} の質問\n2 行目", read=True, taken=TAKEN_AT, feedback=feedback),
                **overrides.get(thread_id, {}),
            )
            for thread_id, feedback in feedbacks.items()
        ),
        make_thread("TH-5", make_post("TH-5-1", read=True, taken=TAKEN_AT)),
    )
    before = [path.read_bytes() for path in (root / RECORD_DIR / "changes.yaml", threads_path(root))]
    # 実行
    result = server.call("commit", workspace=str(root), summary="a", hand_back=True)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result.is_error is True
    lines = result.text.splitlines()
    heads = [line for line in lines if line.startswith("エラー: ")]
    assert heads[0].startswith("エラー: 未着手・進行中のタスクが残っています")
    assert heads[1].startswith("エラー: 指摘の登録の指定が無いスレッドが残っています")
    rows = lines[lines.index(heads[1]) + 1 :]
    assert [row.split(": ")[0] for row in rows if row.startswith("TH-")] == ["TH-1", "TH-2"]
    assert rows[0].startswith("TH-1: 一覧の相談")
    assert rows[1].startswith("TH-2: TH-2 の質問")
    assert [path.read_bytes() for path in (root / RECORD_DIR / "changes.yaml", threads_path(root))] == before
    assert webhook.requests == []


def test_normal_when_feedback_specified(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """確認が有効なワークスペースで、取り込んだ書き込みの全てに指定があれば、手番を返す（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    write_settings(root, **FEEDBACK_CHECK_ON)
    task_id = add_item(
        server.call,
        root,
        "tasks",
        {"title": "指摘を反映する", "task_type": "作業", "status": "保留", "reason": "確認を待っている"},
    )
    feedbacks: list[dict[str, object]] = [
        {"status": "registered", "tasks": [task_id], "at": TAKEN_AT},
        {"status": "none", "at": TAKEN_AT},
    ]
    write_threads(
        root,
        *(
            make_thread(f"TH-{number}", make_post(f"TH-{number}-1", read=True, taken=TAKEN_AT, feedback=feedback))
            for number, feedback in enumerate(feedbacks, start=1)
        ),
    )
    # 実行
    result = server.call("commit", workspace=str(root), summary="a", hand_back=True)
    # 検証
    assert result.is_error is False, result.text
    assert [posts_of(root, thread_id)[0]["feedback"] for thread_id in ("TH-1", "TH-2")] == feedbacks


@pytest.mark.parametrize(
    "settings",
    [
        pytest.param({}, id="missing"),
        pytest.param({"feedback_check": {"enabled": False}}, id="disabled"),
    ],
)
def test_normal_when_feedback_check_disabled(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    settings: dict[str, object],
) -> None:
    """確認が無効なら検査せず、残っている未指定の記録を削除する（正常系）。"""
    # 準備
    server, root = _start_with_webhook(session_world, webhook)
    write_settings(root, **settings)
    registered = {"status": "registered", "tasks": ["T-1"], "at": TAKEN_AT}
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT, feedback={"status": "pending"})),
        make_thread("TH-2", make_post("TH-2-1", read=True, taken=TAKEN_AT, feedback=registered)),
    )
    # 実行
    during = server.call("commit", workspace=str(root), summary="a", hand_back=False)
    after_during = posts_of(root, "TH-1")[0]
    handed = server.call("commit", workspace=str(root), summary="b", hand_back=True)
    # 検証
    assert (during.is_error, handed.is_error) == (False, False), handed.text
    assert after_during["feedback"] == {"status": "pending"}
    assert "feedback" not in posts_of(root, "TH-1")[0]
    assert posts_of(root, "TH-2")[0]["feedback"] == registered


# npm registry の応答を待つ秒数
NPM_PING_TIMEOUT_SEC = 60


def _skip_without_published_cli() -> None:
    """公開されている mdmark の CLI を取得できる環境でなければ、その場でテストを skip する。"""
    npm = shutil.which("npm")
    if npm is None or shutil.which("node") is None:
        pytest.skip("node か npm が無い")
    try:
        subprocess.run([npm, "ping"], check=True, capture_output=True, timeout=NPM_PING_TIMEOUT_SEC)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        pytest.skip("npm registry へ通信できない")


def test_error_when_map_id_link(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """map のノードのリンク先に、プレビューで使用できない `id:` があれば拒む（異常系）。"""
    # 準備: 偽の npm と偽の配信元を外し、公開されている CLI を取得させる
    _skip_without_published_cli()
    server = start_server(extra_env={"PATH": os.environ["PATH"], "PYTHONPATH": ""})
    lines = [
        "# 流れ",
        "",
        "<!-- map -->",
        "",
        "```mermaid",
        "flowchart LR",
        '  a["検討事項"] --> b["資料"]',
        '  click a "id:D-1"',
        "```",
        "",
        "<!-- /map -->",
        "",
    ]
    body = "\n".join(lines)
    root = make_workspace(
        make_item("A-1"), raw_files={"changes.yaml": WAITING_PENDING}, bodies={"A-1.mark.md": body}
    )
    # 実行
    refused = server.call("commit", workspace=str(root), summary="a")
    after_refused = read_changes(root)["sets"]
    update_item(server.call, root, "A-1", {"body_markdown": body.replace("id:D-1", "https://example.com/")})
    accepted = server.call("commit", workspace=str(root), summary="b")
    # 検証
    assert refused.is_error is True
    assert any(line.startswith("A-1: docs/A-1.mark.md:") and "id:D-1" in line for line in refused.text.splitlines())
    assert after_refused == []
    assert accepted.is_error is False, accepted.text
    assert _body_check(accepted.data)["status"] == "checked"


def test_normal_when_cli_not_declared(
    tmp_path: Path, make_checked_workspace: Callable[..., Path], start_server: StartServer
) -> None:
    """設定の mdmark のバージョンが CLI を宣言しなければ、mdmark の点検をせずにまとめ、理由を返却する（正常系）。"""
    # 準備
    ran = tmp_path / "cli-ran"
    source = f'require("node:fs").writeFileSync({json.dumps(str(ran))}, "");'
    npm = write_fake_npm(tmp_path / "npm", package=UNDECLARED_PACKAGE, source=source)
    server = start_server(extra_env={"PATH": path_with(npm)})
    root = make_checked_workspace({"A-1": '<!-- table: {"kind": "data"} -->\n\n| 列 |\n| --- |\n| 値 |\n'})
    # 実行
    first = server.call("commit", workspace=str(root), summary="a")
    after_first = read_changes(root)
    second = server.call("commit", workspace=str(root), summary="b")
    # 検証
    assert first.is_error is False, first.text
    checked = _body_check(first.data)
    assert checked["status"] == "unavailable"
    assert MDMARK_VERSION in as_str(checked["reason"])
    assert "latest" in as_str(checked["reason"])
    assert "body_check" not in after_first
    assert _body_check(second.data)["status"] == "none"
    assert not ran.exists()
