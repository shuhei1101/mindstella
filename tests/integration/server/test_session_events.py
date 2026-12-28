"""MindStella のセッションの出来事の受け取り（POST /_admin/sessions/{session}/events）の結合テスト。"""

from __future__ import annotations

import json
import subprocess
import time
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from claude_pane_fixtures import started_at
from json_values import as_dict, as_list
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import (
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    RECORD_DIR,
    TEST_CLAUDE_SESSION_ID,
    TEST_SESSION_ID,
    MakeEdit,
    MakePost,
    MakeThread,
    McpServer,
    WriteEdits,
    WriteThreads,
)

from .history_helpers import add_item, commit, read_history, read_items
from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook
from .thread_helpers import find_thread, only_item

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# 状態に書き込む MindStella のセッションの ID
SESSION_ID = "S-0123456789ab"


def _prepare(world: SessionWorld, **values: object) -> str:
    """ワークスペースを作り、session.json を書き込んで、ワークスペースの ID を返却する。"""
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, session=SESSION_ID, **values)
    return workspace_id


def _send(
    world: SessionWorld, body: dict[str, object], session_id: str = SESSION_ID
) -> tuple[int, dict[str, object]]:
    """出来事を送信する。"""
    return world.api("POST", f"/_admin/sessions/{session_id}/events", body)


def _open_pane(world: SessionWorld, workspace_id: str) -> str:
    """ワークスペースの tmux のセッションを作り、ペインの ID を返却する。"""
    created = world.tmux(
        "new-session", "-d", "-P", "-F", "#{pane_id}", "-s", workspace_id, "sleep 300"
    )
    assert created.returncode == 0, created.stderr
    return created.stdout.strip()


@pytest.fixture
def start_process() -> Iterator[Callable[[], int]]:
    """Claude Code の代わりの動作中のプロセスを起動して PID を返却する関数を返却し、テストの後で止める。"""
    processes: list[subprocess.Popen[bytes]] = []

    def _start() -> int:
        """プロセスを 1 つ起動する。"""
        process = subprocess.Popen(["sleep", "300"])
        processes.append(process)
        return process.pid

    yield _start
    for process in processes:
        process.kill()
        process.wait()


def test_normal(session_world: SessionWorld) -> None:
    """SessionStart で claude_session_id・ペイン・設定のフォルダを記録する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world, claude_session_id=None)
    pane = _open_pane(world, workspace_id)
    # 実行
    status, body = _send(
        world,
        {
            "event": "session_start",
            "claude_session_id": "c-9",
            "source": "startup",
            "pane": pane,
            "pid": 4242,
            "pid_started_at": "99",
            "claude_config_dir": "/home/user/.claude-sub6",
        },
    )
    # 検証
    assert (status, body) == (200, {"recorded": True, "child_claude": False})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["claude_session_id"], session["pane"], session["pid"]) == ("c-9", pane, 4242)
    assert session["claude_config_dir"] == "/home/user/.claude-sub6"


def test_normal_when_responding(session_world: SessionWorld) -> None:
    """prompt_submit で responding が真、stop_failure で偽（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    # 実行
    _send(world, {"event": "prompt_submit", "claude_session_id": "c-1"})
    during = world.read_session(workspace_id)
    _send(world, {"event": "stop_failure", "claude_session_id": "c-1"})
    after = world.read_session(workspace_id)
    # 検証
    assert during is not None
    assert after is not None
    assert (during["responding"], after["responding"]) == (True, False)


def test_normal_when_cleared(session_world: SessionWorld) -> None:
    """SessionEnd の reason が clear なら停止済みにしない（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    # 実行
    status, _body = _send(
        world, {"event": "session_end", "claude_session_id": "c-1", "reason": "clear"}
    )
    # 検証
    assert status == 200
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["status"] == "running"


def test_normal_when_unknown_session(session_world: SessionWorld) -> None:
    """状態に無い MindStella のセッションには記録せず 200 を返却する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    before = world.session_file(workspace_id).read_bytes()
    # 実行
    status, body = _send(
        world, {"event": "prompt_submit", "claude_session_id": "c-1"}, session_id="S-ffffffffffff"
    )
    # 検証
    assert (status, body) == (200, {"recorded": False, "child_claude": False})
    assert world.session_file(workspace_id).read_bytes() == before


def _input_watch_file(world: SessionWorld, workspace_id: str) -> Path:
    """取り込んでいない送信の入力の状況のファイルを返却する。"""
    return world.session_file(workspace_id).with_name("input-watch.json")


# 通知が届き、応答 p1 が始まった入力の状況
INPUT_WATCH: dict[str, object] = {
    "session": SESSION_ID,
    "last_input": {
        "claude_session_id": "c-1",
        "sends": [{"type": "comment", "comment": {"id": "TH-1-1"}}],
        "newlines": 0,
        "delivered": True,
        "prompt_id": "p1",
    },
    "last_interrupt": None,
    "not_taken": {"count": 0},
    "notifications": [],
}


@pytest.mark.parametrize(
    ("before", "source", "expected"),
    [
        pytest.param(INPUT_WATCH, "user", {**INPUT_WATCH, "last_interrupt": {"prompt_id": "p1"}}, id="user"),
        pytest.param(INPUT_WATCH, "system", INPUT_WATCH, id="system"),
        pytest.param(None, "user", None, id="no-file"),
    ],
)
def test_normal_when_interrupted(
    session_world: SessionWorld,
    before: dict[str, object] | None,
    source: str,
    expected: dict[str, object] | None,
) -> None:
    """interrupt で responding を偽にし、利用者が止めた応答の ID を記録する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    path = _input_watch_file(world, workspace_id)
    _write_json(path, before)
    changes = world.folder() / RECORD_DIR / "changes.yaml"
    changes_before = changes.read_bytes() if changes.exists() else None
    # 実行
    _send(world, {"event": "prompt_submit", "claude_session_id": "c-1"})
    during = world.read_session(workspace_id)
    status, body = _send(
        world,
        {"event": "interrupt", "claude_session_id": "c-1", "source": source, "reason": "stop", "prompt_id": "p1"},
    )
    after = world.read_session(workspace_id)
    # 検証
    assert (status, body) == (200, {"recorded": True, "child_claude": False})
    assert during is not None
    assert after is not None
    assert (during["responding"], after["responding"]) == (True, False)
    assert _read_json(path) == expected
    # 応答の終わりのまとめをしない
    time.sleep(NO_SEND_WAIT_SEC)
    assert (changes.read_bytes() if changes.exists() else None) == changes_before


def _write_json(path: Path, value: dict[str, object] | None) -> None:
    """JSON を書き込む（None なら作らない）。"""
    if value is not None:
        path.write_text(json.dumps(value), encoding="utf-8")


def _read_json(path: Path) -> object:
    """JSON を読み込む（無ければ None）。"""
    return cast("object", json.loads(path.read_text(encoding="utf-8"))) if path.exists() else None


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _read_changes(world: SessionWorld) -> dict[str, object]:
    """ワークスペースの changes.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load(
        (world.folder() / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8")
    )))


def test_normal_when_stopped_without_commit(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """stop で、公開していない AI の書き込みをまだまとめていない書き換えと一緒にまとめて公開する（正常系）。"""
    # 準備
    world = session_world
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    world.start({WEBHOOK_FILE_ENV: str(path)})
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, session=SESSION_ID, claude_session_id="c-1")
    (world.folder() / RECORD_DIR / "changes.yaml").write_text(
        "last_seq: 1\nsets: []\npending:\n  added: []\n  changed:\n  - D-1\n", encoding="utf-8"
    )
    write_threads(
        world.folder(),
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)),
    )
    # 実行
    status, _body = _send(world, {"event": "stop", "claude_session_id": "c-1"})
    sets = wait_until(lambda: _read_changes(world)["sets"])
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert status == 200
    first = as_dict(as_list(sets)[0])
    assert (first["summary"], first["by"], first["changed"]) == (
        "commit を呼ばずに終えた応答の書き換え",
        "ai",
        ["D-1"],
    )
    threads = as_dict(cast("object", yaml.safe_load(
        (world.folder() / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8")
    )))
    assert "published" not in as_dict(as_list(as_dict(as_list(threads["items"])[0])["posts"])[1])
    assert webhook.requests == []


# 案 A だけを持つ、資料 A-1 の確認の検討事項
REVIEW_DECISION: dict[str, object] = {
    "title": "この資料で完成でよいか",
    "status": "未決定",
    "options": [{"key": "A", "content": "完成にする"}],
    "related": [{"to": "A-1", "type": "see_also"}],
}


def _start_reviewing(
    world: SessionWorld, webhook: FakeWebhook, *tasks: dict[str, object]
) -> tuple[McpServer, str]:
    """状態が `確認中` の資料 A-1 と、A-1 を指す未決定の検討事項 D-1 とタスクを commit したワークスペースを作り、常駐サーバーとワークスペースの ID を返却する。"""
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    server = world.start({MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND, WEBHOOK_FILE_ENV: str(path)})
    workspace_id = str(world.create_workspace()["id"])
    root = world.folder()
    add_item(server.call, root, "docs", {"title": "手引き", "doc_type": "文書", "status": "確認中", "body_markdown": "本文\n"})
    add_item(server.call, root, "decisions", REVIEW_DECISION)
    for task in tasks:
        add_item(server.call, root, "tasks", task)
    commit(server.call, root, "資料の確認を依頼する")
    assert _open_decisions(world, workspace_id) == ["D-1"]
    return server, workspace_id


def _decide_during_work(server: McpServer, root: Path) -> None:
    """D-1 の案 A を採用し、作業の途中の commit でまとめる（資料の状態は変わらない）。"""
    adopted = server.call("adopt", workspace=str(root), items=[{"id": "D-1", "key": "A"}])
    assert only_item(adopted)["error"] is None
    commit(server.call, root, "D-1 を決めた")
    assert _doc_status(root) == "確認中"


def _open_decisions(world: SessionWorld, workspace_id: str) -> object:
    """状態のフォルダの `open_decisions.json` の `decisions` を返却する。"""
    path = world.session_file(workspace_id).with_name("open_decisions.json")
    return as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))["decisions"]


def _doc_status(root: Path) -> object:
    """資料 A-1 の状態を返却する。"""
    return read_items(root, "docs.yaml")[0]["status"]


def _respond(world: SessionWorld, end: dict[str, object]) -> tuple[int, dict[str, object]]:
    """応答の始まりと終わりの出来事を、テストが状態に登録したセッションで続けて送信し、終わりの応答を返却する。"""
    session = {"claude_session_id": TEST_CLAUDE_SESSION_ID}
    _send(world, {"event": "prompt_submit", **session}, TEST_SESSION_ID)
    return _send(world, {**end, **session}, TEST_SESSION_ID)


def test_normal_when_docs_completed_after_stop(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """途中の commit だけで終えた応答の後に、決まった検討事項が指す資料を完成にする（正常系）。"""
    # 準備
    world = session_world
    server, workspace_id = _start_reviewing(world, webhook)
    root = world.folder()
    _decide_during_work(server, root)
    # 実行
    result = _respond(world, {"event": "stop"})
    wait_until(lambda: _open_decisions(world, workspace_id) == [])
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    assert _doc_status(root) == "完成"
    first = as_dict(as_list(_read_changes(world)["sets"])[0])
    assert (first["summary"], first["by"], first["changed"]) == ("commit を呼ばずに終えた応答の書き換え", "ai", ["A-1"])
    assert webhook.requests == []


@pytest.mark.parametrize(
    ("tasks", "end"),
    [
        pytest.param([{"title": "資料を直す", "task_type": "作業", "status": "進行中"}], {"event": "stop"}, id="open_task"),
        pytest.param([], {"event": "stop_failure", "error": "server_error"}, id="stop_failure"),
    ],
)
def test_normal_when_stopped_during_work(
    session_world: SessionWorld, webhook: FakeWebhook, tasks: list[dict[str, object]], end: dict[str, object]
) -> None:
    """修正の途中でありうる応答の後は、資料の状態を変えない（正常系）。"""
    # 準備
    world = session_world
    server, workspace_id = _start_reviewing(world, webhook, *tasks)
    root = world.folder()
    _decide_during_work(server, root)
    # 実行
    result = _respond(world, end)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    assert _doc_status(root) == "確認中"
    assert _open_decisions(world, workspace_id) == ["D-1"]


def test_normal_when_docs_completed_after_screen_save(
    session_world: SessionWorld, webhook: FakeWebhook, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """画面の保存では資料を変えず、次の応答を終えた後に完成にする（正常系）。"""
    # 準備
    world = session_world
    _server, workspace_id = _start_reviewing(world, webhook)
    root = world.folder()
    write_edits(root, make_edit("E-1", op="adopt", key="A", value="A", base=read_history(root)["D-1"]["updated"]))
    # 実行
    saved, body = world.api("POST", f"/w/{workspace_id}/api/edits/save", {})
    decision_after_save = read_items(root, "decisions.yaml")[0]["status"]
    doc_after_save = _doc_status(root)
    _respond(world, {"event": "stop"})
    wait_until(lambda: _open_decisions(world, workspace_id) == [])
    # 検証
    assert saved == 200, body
    assert (decision_after_save, doc_after_save) == ("決定済み", "確認中")
    assert _doc_status(root) == "完成"


def test_normal_when_only_keep_unpublished(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """stop で、公開していないものが AI の残す指定だけのときも公開する（正常系）。"""
    # 準備
    world = session_world
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    world.start({WEBHOOK_FILE_ENV: str(path)})
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, session=SESSION_ID, claude_session_id="c-1")
    root = world.folder()
    keep = {
        "author": "ai",
        "reason": "利用者が後で参照する一覧",
        "created": "2026-10-12T03:00:00+00:00",
        "last_post": "TH-1-2",
    }
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken="2026-10-12T00:30:00+00:00"),
            make_post("TH-1-2", author="ai"),
            keep={**keep, "published": False},
        ),
    )
    (root / RECORD_DIR / "changes.yaml").write_text(
        "last_seq: 0\nsets: []\npending:\n  added: []\n  changed: []\n", encoding="utf-8"
    )
    # 実行
    _send(world, {"event": "prompt_submit", "claude_session_id": "c-1"})
    result = _send(world, {"event": "stop", "claude_session_id": "c-1"})
    wait_until(lambda: "published" not in as_dict(find_thread(root, "TH-1")["keep"]))
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    assert find_thread(root, "TH-1")["keep"] == keep
    assert _read_changes(world)["sets"] == []
    assert webhook.requests == []


def test_normal_when_undecided_thread_remains(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """利用者が既読で返信のないスレッドが残っていても、応答を終えた後に資料を完成にする（正常系）。"""
    # 準備
    world = session_world
    server, workspace_id = _start_reviewing(world, webhook)
    root = world.folder()
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken="2026-10-12T00:30:00+00:00"),
            make_post("TH-1-2", author="ai"),
        ),
    )
    _decide_during_work(server, root)
    # 実行
    result = _respond(world, {"event": "stop"})
    wait_until(lambda: _open_decisions(world, workspace_id) == [])
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    assert _doc_status(root) == "完成"
    thread = find_thread(root, "TH-1")
    assert thread["status"] == "open"
    assert "keep" not in thread


def test_normal_when_stopped_with_body_warnings(
    session_world: SessionWorld, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """stop では本文を点検せずにまとめて公開し、点検待ちを残す（正常系）。"""
    # 準備
    world = session_world
    server = world.start({MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND})
    world.create_workspace()
    root = world.folder()
    body = '<!-- include: {"path": "../evidence/a.md"} -->\n'
    add_item(server.call, root, "docs", {"title": "手引き", "doc_type": "文書", "status": "下書き", "body_markdown": body})
    write_threads(root, make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)))
    # 実行
    result = _respond(world, {"event": "stop"})
    sets = wait_until(lambda: _read_changes(world)["sets"])
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    first = as_dict(as_list(sets)[0])
    assert first["added"] == ["A-1"]
    assert "body_check" not in first
    assert _read_changes(world)["body_check"] == {"waiting": [{"id": "A-1"}]}
    wait_until(lambda: "published" not in (root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("event", "responding"),
    [
        pytest.param({"event": "session_start", "source": "startup"}, True, id="session_start"),
        pytest.param({"event": "session_end", "reason": "other"}, True, id="session_end"),
        pytest.param({"event": "prompt_submit"}, False, id="prompt_submit"),
        pytest.param({"event": "stop"}, True, id="stop"),
        pytest.param({"event": "stop_failure", "error": "rate_limit"}, True, id="stop_failure"),
        pytest.param({"event": "interrupt", "source": "user", "prompt_id": "p1"}, True, id="interrupt"),
    ],
)
def test_normal_when_child_claude(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    start_process: Callable[[], int],
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    event: dict[str, object],
    *,
    responding: bool,
) -> None:
    """登録済みのプロセスが動作中で、送信元の PID が異なれば、どの出来事も記録しない（正常系）。"""
    # 準備
    world = session_world
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    server = world.start({WEBHOOK_FILE_ENV: str(path)})
    workspace_id = str(world.create_workspace()["id"])
    parent, child = start_process(), start_process()
    world.write_session(
        workspace_id, session=SESSION_ID, pid=parent, pid_started_at=started_at(parent), responding=responding
    )
    input_watch = _input_watch_file(world, workspace_id)
    _write_json(input_watch, INPUT_WATCH)
    changes = world.folder() / RECORD_DIR / "changes.yaml"
    changes.write_text(
        "last_seq: 1\nsets: []\npending:\n  added: []\n  changed:\n  - D-1\n", encoding="utf-8"
    )
    write_threads(
        world.folder(),
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)),
    )
    before = (world.read_session(workspace_id), _read_json(input_watch))
    changes_before = changes.read_bytes()
    # 実行
    ignored = _send(
        world,
        {
            **event,
            "claude_session_id": "c-child",
            "pid": child,
            "pid_started_at": started_at(child),
            "pane": "%99",
            "socket": "/tmp/child-socket",
            "claude_config_dir": "/home/user/.claude-child",
            "balancer_account": "child",
        },
    )
    after = (world.read_session(workspace_id), _read_json(input_watch))
    recorded = _send(
        world,
        {
            "event": "interrupt",
            "claude_session_id": "c-1",
            "source": "user",
            "prompt_id": "p1",
            "pid": parent,
            "pid_started_at": started_at(parent),
        },
    )
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert ignored == (200, {"recorded": False, "child_claude": True})
    assert after == before
    assert recorded == (200, {"recorded": True, "child_claude": False})
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["status"] == "running"
    assert changes.read_bytes() == changes_before
    assert as_dict(as_list(find_thread(world.folder(), "TH-1")["posts"])[1])["published"] is False
    assert webhook.requests == []
    assert (
        f"mindstella.session.child_claude_ignored event={event['event']} registered_pid={parent} pid={child}"
        in server.stderr_text()
    )


def test_normal_when_registered_process_ended(
    session_world: SessionWorld, start_process: Callable[[], int]
) -> None:
    """登録済みのプロセスが終了していれば、異なる PID の SessionStart を記録する（正常系）。"""
    # 準備
    world = session_world
    ended = subprocess.Popen(["sleep", "300"])
    ended_started_at = started_at(ended.pid)
    ended.kill()
    ended.wait()
    workspace_id = _prepare(world, pid=ended.pid, pid_started_at=ended_started_at)
    resumed = start_process()
    # 実行
    result = _send(
        world,
        {
            "event": "session_start",
            "source": "resume",
            "claude_session_id": "c-2",
            "pid": resumed,
            "pid_started_at": started_at(resumed),
        },
    )
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["claude_session_id"], session["pid"], session["pid_started_at"]) == (
        "c-2",
        resumed,
        started_at(resumed),
    )


@pytest.mark.parametrize(
    "event",
    [
        pytest.param({"event": "session_start", "source": "startup"}, id="session_start"),
        pytest.param({"event": "session_end", "reason": "other"}, id="session_end"),
        pytest.param({"event": "prompt_submit"}, id="prompt_submit"),
        pytest.param({"event": "stop"}, id="stop"),
    ],
)
def test_normal_when_child_claude_during_restart(
    session_world: SessionWorld, start_process: Callable[[], int], event: dict[str, object]
) -> None:
    """登録を待つ間に、前のペインの子の Claude の出来事が届いても記録せず、続く起動元の SessionStart を記録する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world, status="restarting", claude_session_id=None)
    pane = _open_pane(world, workspace_id)
    parent, child = start_process(), start_process()
    before = world.read_session(workspace_id)
    # 実行
    ignored = _send(
        world,
        {
            **event,
            "claude_session_id": "c-child",
            "pid": child,
            "pid_started_at": started_at(child),
            "pane": "%99",
        },
    )
    after = world.read_session(workspace_id)
    recorded = _send(
        world,
        {
            "event": "session_start",
            "source": "resume",
            "claude_session_id": "c-2",
            "pid": parent,
            "pid_started_at": started_at(parent),
            "pane": pane,
        },
    )
    # 検証
    assert ignored == (200, {"recorded": False, "child_claude": True})
    assert after == before
    assert recorded == (200, {"recorded": True, "child_claude": False})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["claude_session_id"], session["pid"], session["pid_started_at"], session["pane"]) == (
        "c-2",
        parent,
        started_at(parent),
        pane,
    )


def test_normal_when_ended_while_stopping(session_world: SessionWorld) -> None:
    """stopping の間の session_end では、status を書き換えない（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world, status="stopping", responding=True)
    # 実行
    result = _send(world, {"event": "session_end", "claude_session_id": "c-1", "reason": "prompt_input_exit"})
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["status"], session["responding"]) == ("stopping", False)
