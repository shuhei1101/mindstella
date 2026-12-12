"""MindStella のセッションの出来事の受け取り（POST /_admin/sessions/{session}/events）の結合テスト。"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
import yaml
from json_values import as_dict, as_list
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import RECORD_DIR, MakePost, MakeThread, WriteThreads

from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook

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


def test_normal(session_world: SessionWorld) -> None:
    """SessionStart で claude_session_id・ペイン・設定のフォルダを記録する（正常系）。"""
    # 準備
    world = session_world
    workspace_id = _prepare(world, claude_session_id=None)
    # 実行
    status, body = _send(
        world,
        {
            "event": "session_start",
            "claude_session_id": "c-9",
            "source": "startup",
            "pane": "%7",
            "pid": 4242,
            "pid_started_at": "99",
            "claude_config_dir": "/home/user/.claude-sub6",
        },
    )
    # 検証
    assert (status, body) == (200, {"recorded": True})
    session = world.read_session(workspace_id)
    assert session is not None
    assert (session["claude_session_id"], session["pane"], session["pid"]) == ("c-9", "%7", 4242)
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
    assert (status, body) == (200, {"recorded": False})
    assert world.session_file(workspace_id).read_bytes() == before


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _read_changes(world: SessionWorld) -> dict[str, object]:
    """ワークスペースの changes.yaml を読み込む。"""
    return yaml.safe_load(
        (world.folder() / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8")
    )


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
    first = as_list(sets)[0]
    assert (as_dict(first)["summary"], as_dict(first)["by"], as_dict(first)["changed"]) == (
        "commit を呼ばずに終えた応答の書き換え",
        "ai",
        ["D-1"],
    )
    threads = yaml.safe_load(
        (world.folder() / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8")
    )
    assert "published" not in threads["items"][0]["posts"][1]
    assert webhook.requests == []
