"""MindStella のセッションの出来事の受け取り（POST /_admin/sessions/{session}/events）の結合テスト。"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from claude_pane_fixtures import started_at
from json_values import as_dict, as_list, as_str
from session_fixtures import FIRST_INPUT, SessionWorld, wait_until
from workspace_fixtures import (
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    RECORD_DIR,
    TEST_CLAUDE_SESSION_ID,
    TEST_SESSION_ID,
    MakeComment,
    MakeEdit,
    MakeItem,
    MakePost,
    MakeThread,
    McpServer,
    WriteComments,
    WriteEdits,
    WriteThreads,
    write_yaml,
)

from .history_helpers import add_item, commit, read_history, read_items
from .input_watch_helpers import RESUME_MESSAGE
from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .response_helpers import (
    CRON,
    NOTHING_WAITING,
    RAW_CRON,
    RAW_TASK,
    STOP,
    TASK,
    TASK_STARTED_AT,
    first_message_record,
    read_first_message,
    read_response,
    read_response_failure,
    replace_json,
    response_failure_record,
    response_file,
    response_record,
    write_first_message,
    write_response_failure,
)
from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook
from .thread_helpers import find_thread, only_item

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# 状態に書き込む MindStella のセッションの ID
SESSION_ID = "S-0123456789ab"

# 見回りが、テストの書き込んだ入力の状況を書き換えないようにする間隔（秒）
WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"
NO_WATCH_SEC = "600"

# 通知の応答の始まりを待つ上限を、テストの間に過ぎないようにする秒数
START_TIMEOUT_ENV = "MINDSTELLA_RESPONSE_START_TIMEOUT"
LONG_START_SEC = "600"

# テストの間に応答を終えない秒数
ENDLESS_SEC = 600.0

# 偽の Claude Code が、起動の後の最初の通知の応答に付ける ID（起動の最初の入力の応答が p-1）
NOTICE_PROMPT_ID = "p-2"


def _prepare(world: SessionWorld, env: dict[str, str] | None = None, **values: object) -> str:
    """env を加えた環境で常駐サーバーを起動し、ワークスペースと session.json を作って、ワークスペースの ID を返却する。"""
    world.start(env)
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
    assert (status, body) == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert (status, body) == (200, {"recorded": False, "child_claude": False, "block_reason": None})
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
    assert (status, body) == (200, {"recorded": True, "child_claude": False, "block_reason": None})
    assert during is not None
    assert after is not None
    assert (during["responding"], after["responding"]) == (True, False)
    assert _read_json(path) == expected
    # 応答の終わりのまとめをしない
    time.sleep(NO_SEND_WAIT_SEC)
    assert (changes.read_bytes() if changes.exists() else None) == changes_before


def _event(kind: str, prompt_id: str, **values: object) -> dict[str, object]:
    """応答の ID を持つ出来事を作る。"""
    return {"event": kind, "claude_session_id": "c-1", "prompt_id": prompt_id, **values}


def _last_input(path: Path) -> tuple[object, object] | None:
    """入力の状況の、最後の入力の送信と、届いたか（ファイルが無ければ None）。"""
    record = _read_json(path)
    if record is None:
        return None
    last_input = as_dict(as_dict(record)["last_input"])
    return last_input["sends"], last_input["delivered"]


# 起動メッセージで始まる応答 p1 の始まりと、利用者の割り込み
FIRST_SUBMIT = _event("prompt_submit", "p1", prompt_head=FIRST_INPUT)
USER_INTERRUPT = _event("interrupt", "p1", source="user", reason="stop")

# スレッド TH-1 の書き込み 1 件の送信を、届いていない入力として記録した値
NOT_DELIVERED = ([{"type": "comment", "comment": {"id": "TH-1-1"}}], False)

# 別の書き込みの通知が届いた入力の状況
OTHER_INPUT_WATCH: dict[str, object] = {
    **INPUT_WATCH,
    "last_input": {
        **as_dict(INPUT_WATCH["last_input"]),
        "sends": [{"type": "comment", "comment": {"id": "TH-0-1"}}],
    },
}


@pytest.mark.parametrize(
    ("before", "events", "status", "response", "last_input"),
    [
        pytest.param(
            None, [FIRST_SUBMIT, USER_INTERRUPT], "interrupted", {"prompt_id": "p1"}, NOT_DELIVERED, id="interrupted"
        ),
        pytest.param(
            None,
            [FIRST_SUBMIT, {**USER_INTERRUPT, "prompt_id": "p2"}],
            "delivered",
            {"prompt_id": "p1"},
            NOT_DELIVERED,
            id="other-response",
        ),
        pytest.param(
            None,
            [_event("prompt_submit", "p1", prompt_head="予定を確認して"), USER_INTERRUPT],
            "pending",
            None,
            None,
            id="other-prompt",
        ),
        pytest.param(
            OTHER_INPUT_WATCH, [FIRST_SUBMIT], "delivered", {"prompt_id": "p1"}, NOT_DELIVERED, id="new-send"
        ),
    ],
)
def test_normal_when_first_message_responded(
    session_world: SessionWorld,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    before: dict[str, object] | None,
    events: list[dict[str, object]],
    status: str,
    response: dict[str, object] | None,
    last_input: tuple[object, object] | None,
) -> None:
    """起動メッセージの応答の始まりと割り込みを記録する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    session_file = world.session_file(workspace_id)
    write_first_message(session_file, first_message_record(SESSION_ID, "pending"))
    path = _input_watch_file(world, workspace_id)
    _write_json(path, before)
    write_threads(world.folder(), make_thread("TH-1"))
    # 実行
    results = [_send(world, event) for event in events]
    # 検証
    recorded = {"recorded": True, "child_claude": False, "block_reason": None}
    assert all(result == (200, recorded) for result in results), results
    record = read_first_message(session_file)
    assert (record["status"], record["response"]) == (status, response)
    assert _last_input(path) == last_input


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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert ignored == (200, {"recorded": False, "child_claude": True, "block_reason": None})
    assert after == before
    assert recorded == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert ignored == (200, {"recorded": False, "child_claude": True, "block_reason": None})
    assert after == before
    assert recorded == (200, {"recorded": True, "child_claude": False, "block_reason": None})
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
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["status"], session["responding"]) == ("stopping", False)


# 説明が空のバックグラウンドタスクと、次の実行予定を持つ予約のフックの入力
RAW_SHELL: dict[str, object] = {"id": "T2", "type": "shell", "status": "running", "description": "", "command": "uv run pytest"}
RAW_SCHEDULED_CRON: dict[str, object] = {**RAW_CRON, "next_fire_at": 1798544700000}


@pytest.mark.parametrize(
    ("event", "last_end", "task_names", "crons"),
    [
        pytest.param(
            {"event": "stop", "background_tasks": [RAW_TASK, RAW_SHELL], "session_crons": [RAW_SCHEDULED_CRON], "stop_hook_active": False},
            STOP,
            {"T1": "影響範囲を調べる", "T2": "uv run pytest"},
            [CRON],
            id="waiting",
        ),
        pytest.param({"event": "stop", **NOTHING_WAITING}, STOP, {}, [], id="nothing-waiting"),
        pytest.param({"event": "stop"}, None, {}, [], id="lists-missing"),
        pytest.param(
            {"event": "stop_failure", "error": "server_error"},
            {"type": "stop_failure", "stop_failure": {"error": "server_error"}},
            {"T1": "影響範囲を調べる"},
            [],
            id="stop_failure",
        ),
        pytest.param({"event": "interrupt", "source": "user"}, {"type": "interrupt"}, {"T1": "影響範囲を調べる"}, [], id="user"),
        pytest.param({"event": "interrupt", "source": "system"}, None, {"T1": "影響範囲を調べる"}, [], id="system"),
    ],
)
def test_normal_when_response_ended(
    session_world: SessionWorld,
    event: dict[str, object],
    last_end: dict[str, object] | None,
    task_names: dict[str, str],
    crons: list[dict[str, object]],
) -> None:
    """応答の終わり方ごとに、response.json の記録を分ける（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world, responding=True)
    session_file = world.session_file(workspace_id)
    replace_json(response_file(session_file), response_record(SESSION_ID, None, tasks=(TASK,)))
    # 実行
    before = datetime.now(UTC)
    status, body = _send(world, {**event, "claude_session_id": "c-1"})
    after = datetime.now(UTC)
    # 検証
    assert (status, body["block_reason"]) == (200, None), body
    record = read_response(session_file)
    tasks = [as_dict(task) for task in as_list(record["background_tasks"])]
    started = {str(task["id"]): as_str(task["started_at"]) for task in tasks}
    assert (record["session"], record["last_end"]) == (SESSION_ID, last_end)
    assert {task["id"]: task["name"] for task in tasks} == task_names
    assert record["session_crons"] == crons
    # 前からある作業は開始時刻を引き継ぎ、増えた作業は受信した日時にする
    assert {started[task_id] for task_id in started if task_id == "T1"} <= {TASK_STARTED_AT}
    assert all(before <= datetime.fromisoformat(started[task_id]) <= after for task_id in started if task_id != "T1")
    assert as_dict(world.read_session(workspace_id))["responding"] is False


@dataclass(frozen=True, kw_only=True)
class _Notified:
    """通知を受けて応答している MindStella のセッションと、常駐サーバー。"""

    world: SessionWorld
    server: McpServer
    claude: PaneClaude

    @property
    def folder(self) -> Path:
        """ワークスペースのフォルダ。"""
        return self.world.folder()

    @property
    def session_file(self) -> Path:
        """session.json のファイル。"""
        return self.world.session_file(self.claude.workspace_id)

    @property
    def input_file(self) -> Path:
        """入力の状況のファイル。"""
        return _input_watch_file(self.world, self.claude.workspace_id)

    def session(self) -> dict[str, object]:
        """session.json を読み込む。"""
        return as_dict(self.world.read_session(self.claude.workspace_id))

    def input_record(self) -> dict[str, object]:
        """入力の状況を読み込む。"""
        return as_dict(_read_json(self.input_file))

    def is_delivered(self) -> object:
        """通知が届いたと記録しているか。"""
        return as_dict(self.input_record()["last_input"])["delivered"]

    def update_input(self, **last_input: object) -> None:
        """入力の状況の、最後の入力の値を書き換える。"""
        record = self.input_record()
        replace_json(self.input_file, {**record, "last_input": {**as_dict(record["last_input"]), **last_input}})

    def update_session(self, **values: object) -> None:
        """session.json の値を書き換える。"""
        replace_json(self.session_file, {**self.session(), **values})

    def send(self, event: dict[str, object]) -> tuple[int, dict[str, object]]:
        """今の会話の出来事を送信する。"""
        body = {**event, "claude_session_id": self.session()["claude_session_id"]}
        return _send(self.world, body, self.claude.session_id)


def _start_view(world: SessionWorld, view: PaneView) -> _Notified:
    """見回りをしない常駐サーバーで MindStella のセッションを起動し、最初の入力に応答し終えた後に view の画面を出す。"""
    install_screen_claude(world, FIRST_ANSWER_VIEW)
    server = world.start(
        {
            "CLAUDE_CONFIG_DIR": str(world.root / "account"),
            WATCH_INTERVAL_ENV: NO_WATCH_SEC,
            START_TIMEOUT_ENV: LONG_START_SEC,
        }
    )
    return _Notified(world=world, server=server, claude=start_answering_claude(world, "家計簿", view))


def _send_comments(
    notified: _Notified,
    make_comment: MakeComment,
    write_comments: WriteComments,
    *comment_ids: str,
    arrives: bool = True,
) -> None:
    """向けた項目の無いコメントをレビュー中に溜め、まとめて送信して、通知を入力させる。arrives が偽なら、到達を確認できないことを確認する。"""
    comments = [make_comment(comment_id, body=f"{comment_id} の本文") for comment_id in comment_ids]
    for comment in comments:
        del comment["target"]
    write_comments(notified.folder, *comments)
    status, body = notified.world.api(
        "POST", f"/w/{notified.claude.workspace_id}/api/comments/send", {"ids": list(comment_ids)}
    )
    assert (status, body["entered"]) == (201, arrives), body


# 1000 文字を超える予約のプロンプトと、フックの入力が持つ省略した値
LONG_PROMPT = "記録を確認する。" * 168 + "終わり。"
OMITTED_PROMPT = f"{LONG_PROMPT[:1000]}… [+348 chars]"

# 待っている作業（T1・T2 と、長い予約 C1・同じプロンプトの C2 と C3・定期の C4）
WAITING_TASKS = (TASK, {**TASK, "id": "T2"})
ONCE: dict[str, object] = {**CRON, "recurring": False}
WAITING_CRONS = (
    {**ONCE, "id": "C1", "prompt": OMITTED_PROMPT},
    {**ONCE, "id": "C2", "prompt": "短い確認", "next_at": "2026-12-29T13:00:00+00:00"},
    {**ONCE, "id": "C3", "prompt": "短い確認", "next_at": "2026-12-29T12:00:00+00:00"},
    {**CRON, "id": "C4", "prompt": "定期の確認"},
)


@pytest.mark.parametrize(
    ("started_by", "remaining"),
    [
        pytest.param({"finished_task_id": "T1", "prompt_head": "<task-notification>"}, ["T2", "C1", "C2", "C3", "C4"], id="task"),
        pytest.param({"prompt_head": LONG_PROMPT[:1000]}, ["T1", "T2", "C2", "C3", "C4"], id="long-cron"),
        pytest.param({"prompt_head": "短い確認"}, ["T1", "T2", "C1", "C2", "C4"], id="same-prompt"),
        pytest.param({"prompt_head": "定期の確認"}, ["T1", "T2", "C1", "C2", "C3", "C4"], id="recurring"),
    ],
)
def test_normal_when_started_by_background(
    session_world: SessionWorld,
    make_comment: MakeComment,
    write_comments: WriteComments,
    started_by: dict[str, object],
    remaining: list[str],
) -> None:
    """終了した作業と実行された予約を取り除き、入力した通知の到達に数えない（正常系）。"""
    # 準備（通知を受けても、会話の記録に書き込まず、応答の始まりのフックも叩かない）
    notified = _start_view(session_world, PaneView(answer="swallow"))
    _send_comments(notified, make_comment, write_comments, "C-1", arrives=False)
    replace_json(notified.input_file, {**notified.input_record(), "notifications": [{"reason": "unidentified"}]})
    replace_json(
        response_file(notified.session_file),
        response_record(notified.claude.session_id, STOP, tasks=WAITING_TASKS, crons=WAITING_CRONS),
    )
    # 実行
    notified.send({"event": "prompt_submit", **started_by})
    record = read_response(notified.session_file)
    delivered, notifications = notified.is_delivered(), notified.input_record()["notifications"]
    notified.send({"event": "prompt_submit", "prompt_head": "[mindstella] ユーザーからのコメントが 1 件届きました。"})
    # 検証
    waiting = [*as_list(record["background_tasks"]), *as_list(record["session_crons"])]
    assert [as_dict(entry)["id"] for entry in waiting] == remaining
    assert record["last_end"] is None
    assert (delivered, notifications) == (False, [])
    assert notified.is_delivered() is True


# 応答の途中の通知を受けると、テストの間は応答を終えない画面
ENDLESS_VIEW = PaneView(answer="respond", answer_sec=ENDLESS_SEC)

# 別の作業の応答の途中で、通知を待ち行列に入れる画面
QUEUED_VIEW = PaneView(working=True, answer="queue")


def _notify(
    world: SessionWorld,
    view: PaneView,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_threads: WriteThreads,
    write_comments: WriteComments,
) -> _Notified:
    """公開していない AI の書き込みと、案を選んだ検討事項 1 件を持つワークスペースで、コメント 2 件の通知を入力する。"""
    notified = _start_view(world, view)
    option = {"key": "A", "content": "案 A"}
    decision = make_item("D-1", options=[option], user_choice={"key": "A", "at": "2026-12-27T04:23:00+00:00"})
    write_yaml(notified.folder / RECORD_DIR / "decisions.yaml", {"items": [decision]})
    write_threads(
        notified.folder,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken="2026-10-12T00:30:00+00:00"),
            make_post("TH-1-2", author="ai", published=False),
        ),
    )
    _send_comments(notified, make_comment, write_comments, "C-1", "C-2")
    # 待ち行列に入る画面: 実行中の応答の ID で、通知の UserPromptSubmit が届く
    if view.answer == "queue":
        notified.claude.send_hook("prompt-submit", prompt_id="p0")
    # 通知が届いたことは会話の記録から先に記録されるため、応答の始まりのフックも待つ
    else:
        notified.claude.wait_response()
    wait_until(lambda: notified.is_delivered() is True)
    return notified


def _is_published(notified: _Notified) -> bool:
    """AI の書き込みを公開しているか。"""
    return "published" not in as_dict(as_list(find_thread(notified.folder, "TH-1")["posts"])[1])


@pytest.mark.parametrize(
    "responding", [pytest.param(True, id="responding"), pytest.param(False, id="start-hook-lost")]
)
def test_normal_when_stop_blocked(
    session_world: SessionWorld,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_threads: WriteThreads,
    write_comments: WriteComments,
    *,
    responding: bool,
) -> None:
    """届いた通知のコメントを取り込まずに終えようとすれば、1 回のみ止めて伝え、再開の状況を残す（正常系）。"""
    # 準備
    notified = _notify(
        session_world, ENDLESS_VIEW, make_item, make_post, make_thread, make_comment, write_threads, write_comments
    )
    notified.update_session(responding=responding)
    failure = response_failure_record(notified.claude.session_id, notified.session()["claude_session_id"], 1)
    write_response_failure(notified.session_file, failure)
    # 実行
    _status, first = notified.send({"event": "stop", **NOTHING_WAITING})
    time.sleep(NO_SEND_WAIT_SEC)
    during = (notified.session()["responding"], read_response(notified.session_file)["last_end"], _is_published(notified))
    kept = read_response_failure(notified.session_file)
    _status, second = notified.send({"event": "stop", **NOTHING_WAITING, "stop_hook_active": True})
    after = (notified.session()["responding"], read_response(notified.session_file)["last_end"])
    wait_until(lambda: _is_published(notified))
    # 検証
    reason = as_str(first["block_reason"])
    assert "コメントが 2 件" in reason
    assert "検討事項が 1 件" in reason
    assert "`threads`" in reason
    assert "`user_choices`" in reason
    assert during == (True, None, False)
    assert kept == failure
    assert read_response_failure(notified.session_file) is None
    assert second["block_reason"] is None
    assert after == (False, STOP)


def _keep(_notified: _Notified, _make_thread: MakeThread, _write_threads: WriteThreads) -> None:
    """状態を変えない。"""


def _take_notified(notified: _Notified, make_thread: MakeThread, write_threads: WriteThreads) -> None:
    """通知した送信を全て取り込み、通知の後に届いたコメントのみを残す。"""
    write_yaml(notified.folder / RECORD_DIR / "decisions.yaml", {"items": []})
    write_threads(notified.folder, make_thread("TH-9"))


def _lose_delivery(notified: _Notified, _make_thread: MakeThread, _write_threads: WriteThreads) -> None:
    """通知が届いていないことにする。"""
    notified.update_input(delivered=False)


def _interrupt(notified: _Notified, _make_thread: MakeThread, _write_threads: WriteThreads) -> None:
    """利用者が通知の応答を割り込みで止めたことにする。"""
    record = notified.input_record()
    replace_json(notified.input_file, {**record, "last_interrupt": {"prompt_id": NOTICE_PROMPT_ID}})


def _wait_close(notified: _Notified, _make_thread: MakeThread, _write_threads: WriteThreads) -> None:
    """クローズ待ちにする。"""
    notified.update_session(close_pending=True)


@pytest.mark.parametrize(
    ("view", "event", "change"),
    [
        pytest.param(ENDLESS_VIEW, {**NOTHING_WAITING, "background_tasks": [RAW_TASK]}, _keep, id="task"),
        pytest.param(ENDLESS_VIEW, {**NOTHING_WAITING, "session_crons": [RAW_CRON]}, _keep, id="cron"),
        pytest.param(ENDLESS_VIEW, {"stop_hook_active": False}, _keep, id="lists-missing"),
        pytest.param(ENDLESS_VIEW, NOTHING_WAITING, _take_notified, id="taken"),
        pytest.param(ENDLESS_VIEW, NOTHING_WAITING, _lose_delivery, id="not-delivered"),
        pytest.param(QUEUED_VIEW, NOTHING_WAITING, _keep, id="queued"),
        pytest.param(ENDLESS_VIEW, NOTHING_WAITING, _interrupt, id="interrupted"),
        pytest.param(ENDLESS_VIEW, NOTHING_WAITING, _wait_close, id="close-pending"),
    ],
)
def test_normal_when_stop_not_blocked(
    session_world: SessionWorld,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_threads: WriteThreads,
    write_comments: WriteComments,
    view: PaneView,
    event: dict[str, object],
    change: Callable[[_Notified, MakeThread, WriteThreads], None],
) -> None:
    """待っている作業があるか、止める条件を満たさなければ、応答の終了を止めない（正常系）。"""
    # 準備
    notified = _notify(
        session_world, view, make_item, make_post, make_thread, make_comment, write_threads, write_comments
    )
    change(notified, make_thread, write_threads)
    # 実行
    status, body = notified.send({"event": "stop", **event})
    # 検証
    assert (status, body["block_reason"]) == (200, None), body
    assert notified.session()["responding"] is False


@pytest.mark.parametrize(
    ("event", "kept"),
    [
        pytest.param({"event": "session_start", "source": "startup"}, False, id="startup"),
        pytest.param({"event": "session_start", "source": "resume"}, False, id="resume"),
        pytest.param({"event": "session_start", "source": "clear"}, True, id="start-clear"),
        pytest.param({"event": "session_start", "source": "compact"}, True, id="compact"),
        pytest.param({"event": "session_end", "reason": "prompt_input_exit"}, False, id="exit"),
        pytest.param({"event": "session_end", "reason": "clear"}, True, id="end-clear"),
    ],
)
def test_normal_when_session_boundary(
    session_world: SessionWorld, event: dict[str, object], *, kept: bool
) -> None:
    """Claude Code が起動・終了すれば、待っている作業と再開の状況の記録を削除し、会話の切り替えでは残す（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world)
    session_file = world.session_file(workspace_id)
    path = response_file(session_file)
    record = response_record(SESSION_ID, STOP, tasks=(TASK,))
    replace_json(path, record)
    failure = response_failure_record(SESSION_ID, "c-1", 1)
    write_response_failure(session_file, failure)
    # 実行
    status, _body = _send(world, {**event, "claude_session_id": "c-1"})
    # 検証
    assert status == 200
    assert _read_json(path) == (record if kept else None)
    assert read_response_failure(session_file) == (failure if kept else None)


@pytest.mark.parametrize(
    ("event", "doc_status", "open_decisions"),
    [
        pytest.param({**NOTHING_WAITING, "background_tasks": [RAW_TASK]}, "確認中", ["D-1"], id="task"),
        pytest.param({**NOTHING_WAITING, "session_crons": [RAW_CRON]}, "完成", [], id="cron"),
    ],
)
def test_normal_when_stopped_with_background_task(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    event: dict[str, object],
    doc_status: str,
    open_decisions: list[str],
) -> None:
    """動作中のバックグラウンドタスクがあれば、書き込みは公開し、資料は完成にしない（正常系）。"""
    # 準備
    world = session_world
    server, workspace_id = _start_reviewing(world, webhook)
    root = world.folder()
    _decide_during_work(server, root)
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken="2026-10-12T00:30:00+00:00"),
            make_post("TH-1-2", author="ai", published=False),
        ),
    )
    # 実行
    status, _body = _respond(world, {"event": "stop", **event})
    wait_until(lambda: "published" not in as_dict(as_list(find_thread(root, "TH-1")["posts"])[1]))
    wait_until(lambda: _open_decisions(world, workspace_id) == open_decisions)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert status == 200
    assert _doc_status(root) == doc_status
    assert _open_decisions(world, workspace_id) == open_decisions


def test_error_when_block_undecidable(
    session_world: SessionWorld,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_threads: WriteThreads,
    write_comments: WriteComments,
) -> None:
    """取り込んでいない送信を参照できなければ、応答の終了を止めずに記録する（異常系）。"""
    # 準備
    notified = _notify(
        session_world, ENDLESS_VIEW, make_item, make_post, make_thread, make_comment, write_threads, write_comments
    )
    (notified.folder / RECORD_DIR / "threads.yaml").write_text("items: [", encoding="utf-8")
    # 実行
    result = notified.send({"event": "stop", **NOTHING_WAITING})
    # 検証
    assert result == (200, {"recorded": True, "child_claude": False, "block_reason": None})
    assert notified.session()["responding"] is False
    assert read_response(notified.session_file)["last_end"] == STOP
    assert "mindstella.session.stop_check_failed" in notified.server.stderr_text()


# 別のモデルの、前に受信したコンテキストの上限
PREVIOUS_CONTEXT: dict[str, object] = {"model": "claude-opus-5-6", "max_tokens": 1_000_000}


@pytest.mark.parametrize(
    ("received", "expected"),
    [
        pytest.param(
            {"model": "claude-haiku-5-5", "context_window": {"context_window_size": 200_000}},
            {"model": "claude-haiku-5-5", "max_tokens": 200_000},
            id="received",
        ),
        pytest.param({}, PREVIOUS_CONTEXT, id="not-received"),
    ],
)
def test_normal_when_context_limit_received(
    session_world: SessionWorld, received: dict[str, object], expected: dict[str, object]
) -> None:
    """応答の終了で受信したコンテキストの上限を記録する（正常系）。"""
    # 準備
    workspace_id = _prepare(session_world, responding=True)
    session_file = session_world.session_file(workspace_id)
    replace_json(response_file(session_file), response_record(SESSION_ID, None, context=PREVIOUS_CONTEXT))
    # 実行
    status, body = _send(
        session_world, {"event": "stop", "claude_session_id": "c-1", **NOTHING_WAITING, **received}
    )
    # 検証
    assert status == 200, body
    assert read_response(session_file)["context"] == expected


# 前の作業を始めた日時
PREVIOUS_WORK = "2026-12-29T11:10:00+00:00"

# 応答の終わりの出来事
END_STOP: dict[str, object] = {"event": "stop", **NOTHING_WAITING}
END_STOP_WAITING: dict[str, object] = {**END_STOP, "background_tasks": [RAW_TASK]}
END_FAILURE: dict[str, object] = {"event": "stop_failure", "error": "authentication_failed"}
END_INTERRUPT: dict[str, object] = {"event": "interrupt", "source": "user"}

# 前のバージョンが書き込んだ記録（今の作業とコンテキストの上限のキーが無い）
PREVIOUS_VERSION_RECORD = {
    key: value
    for key, value in response_record(SESSION_ID, STOP).items()
    if key not in ("current_work", "context")
}


@pytest.mark.parametrize(
    ("record", "responding", "started_by", "started", "end", "remains"),
    [
        pytest.param(response_record(SESSION_ID, STOP), False, {}, "now", END_STOP, False, id="started"),
        pytest.param(
            response_record(SESSION_ID, STOP, work_started_at=PREVIOUS_WORK), False, {}, "now", END_STOP_WAITING, True, id="restarted"
        ),
        pytest.param(
            response_record(SESSION_ID, None, work_started_at=PREVIOUS_WORK), True, {}, "previous", END_FAILURE, False, id="responding"
        ),
        pytest.param(response_record(SESSION_ID, None), True, {}, "none", END_STOP_WAITING, False, id="responding-unknown"),
        pytest.param(
            response_record(SESSION_ID, STOP, tasks=(TASK, {**TASK, "id": "T2"}), work_started_at=PREVIOUS_WORK),
            False,
            {"finished_task_id": "T1", "prompt_head": "<task-notification>"},
            "previous",
            END_INTERRUPT,
            True,
            id="task-finished",
        ),
        pytest.param(
            response_record(SESSION_ID, STOP, tasks=(TASK,)),
            False,
            {"finished_task_id": "T1", "prompt_head": "<task-notification>"},
            "now",
            END_INTERRUPT,
            False,
            id="task-finished-unknown",
        ),
        pytest.param(
            response_record(SESSION_ID, STOP, crons=(CRON,), work_started_at=PREVIOUS_WORK),
            False,
            {"prompt_head": "CI の結果を確認する"},
            "now",
            END_FAILURE,
            True,
            id="cron",
        ),
        pytest.param(PREVIOUS_VERSION_RECORD, False, {}, "now", END_STOP, False, id="previous-version"),
    ],
)
def test_normal_when_current_work_recorded(
    session_world: SessionWorld,
    record: dict[str, object],
    started_by: dict[str, object],
    started: str,
    end: dict[str, object],
    *,
    responding: bool,
    remains: bool,
) -> None:
    """応答の始まり方と終わり方ごとに、今の作業の開始日時を記録する（正常系）。"""
    # 準備
    workspace_id = _prepare(session_world, responding=responding)
    session_file = session_world.session_file(workspace_id)
    replace_json(response_file(session_file), record)
    # 実行
    before = datetime.now(UTC)
    _send(session_world, {"event": "prompt_submit", "claude_session_id": "c-1", **started_by})
    after = datetime.now(UTC)
    working = read_response(session_file)["current_work"]
    _send(session_world, {**end, "claude_session_id": "c-1"})
    ended = read_response(session_file)["current_work"]
    # 検証
    started_at = None if working is None else as_str(as_dict(working)["started_at"])
    kinds = {None: "none", PREVIOUS_WORK: "previous"}
    assert kinds.get(started_at, "now") == started
    assert started != "now" or before <= datetime.fromisoformat(started_at or "") <= after
    assert ended == (working if remains else None)


# 再開の回数の上限（配布する既定値によらず、テストで決める）
MAX_ATTEMPTS = 3


def _failure(count: int, claude_session_id: str = "c-1") -> dict[str, object]:
    """再開の回数が count の、再開の状況を作る。"""
    return response_failure_record(SESSION_ID, claude_session_id, count)


# 応答の途中の記録と、`server_error` で終わった後の記録（どちらも、前の作業の途中）
WORKING = response_record(SESSION_ID, None, work_started_at=PREVIOUS_WORK)
FAILED = response_record(
    SESSION_ID, {"type": "stop_failure", "stop_failure": {"error": "server_error"}}, work_started_at=PREVIOUS_WORK
)
FAILED_WITH_CRON = {**FAILED, "session_crons": [CRON]}
SERVER_ERROR: dict[str, object] = {"event": "stop_failure", "error": "server_error"}


@pytest.mark.parametrize(
    ("before", "record", "event", "expected", "work"),
    [
        pytest.param(None, WORKING, SERVER_ERROR, _failure(0), "previous", id="failed"),
        pytest.param(_failure(1), WORKING, SERVER_ERROR, _failure(1), "previous", id="failed-again"),
        pytest.param(_failure(1, "c-old"), WORKING, SERVER_ERROR, _failure(0), "previous", id="failed-other-conversation"),
        pytest.param(_failure(3), WORKING, SERVER_ERROR, _failure(3), "none", id="exhausted"),
        pytest.param(None, WORKING, {"event": "stop_failure", "error": "unknown"}, _failure(0), "none", id="other-error"),
        pytest.param(
            _failure(1), FAILED, {"event": "prompt_submit", "prompt_head": RESUME_MESSAGE}, _failure(2), "previous", id="resumed"
        ),
        pytest.param(
            None, FAILED, {"event": "prompt_submit", "prompt_head": RESUME_MESSAGE}, None, "previous", id="resumed-no-record"
        ),
        pytest.param(
            _failure(1), WORKING, {"event": "prompt_submit", "prompt_head": "追加の指示"}, _failure(1), "previous", id="responding"
        ),
        pytest.param(
            _failure(1),
            {**FAILED, "background_tasks": [TASK]},
            {"event": "prompt_submit", "finished_task_id": "T1", "prompt_head": "<task-notification>"},
            _failure(1),
            "previous",
            id="task-finished",
        ),
        pytest.param(
            _failure(1), FAILED_WITH_CRON, {"event": "prompt_submit", "prompt_head": "CI の結果を確認する"}, _failure(1), "now", id="cron"
        ),
        pytest.param(_failure(1), FAILED, {"event": "prompt_submit"}, _failure(2), "now", id="head-missing"),
        pytest.param(_failure(1), FAILED, {"event": "prompt_submit", "prompt_head": "再開"}, None, "now", id="user-input"),
        pytest.param(_failure(1), WORKING, END_STOP, None, "none", id="stop"),
        pytest.param(_failure(1), WORKING, END_INTERRUPT, _failure(1), "none", id="interrupt"),
        pytest.param(_failure(1), FAILED, {"event": "session_start", "source": "clear"}, _failure(1), "none", id="start-clear"),
        pytest.param(
            _failure(1), FAILED, {"event": "session_start", "source": "compact"}, _failure(1), "previous", id="start-compact"
        ),
        pytest.param(_failure(1), FAILED, {"event": "session_end", "reason": "clear"}, _failure(1), "previous", id="end-clear"),
    ],
)
def test_normal_when_response_failure_recorded(
    session_world: SessionWorld,
    before: dict[str, object] | None,
    record: dict[str, object],
    event: dict[str, object],
    expected: dict[str, object] | None,
    work: str,
) -> None:
    """出来事ごとに、再開の回数の記録を作成・加算・削除し、再開を待つ間は今の作業を維持する（正常系）。"""
    # 準備
    workspace_id = _prepare(
        session_world,
        {"MINDSTELLA_API_ERROR_RESUME_MAX_ATTEMPTS": str(MAX_ATTEMPTS)},
        claude_session_id="c-1",
        responding=record is WORKING,
    )
    session_file = session_world.session_file(workspace_id)
    replace_json(response_file(session_file), record)
    write_response_failure(session_file, before)
    # 実行
    status, _body = _send(session_world, {"claude_session_id": "c-1", **event})
    # 検証
    assert status == 200
    assert read_response_failure(session_file) == expected
    current = read_response(session_file)["current_work"]
    started = None if current is None else as_dict(current)["started_at"]
    assert {None: "none", PREVIOUS_WORK: "previous"}.get(as_str(started) if started else None, "now") == work
