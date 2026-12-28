"""ワークスペースのクローズ（POST /workspaces/{id}/close）の結合テスト。"""

from __future__ import annotations

import threading
import time

from json_values import as_dict, as_str
from session_fixtures import SessionWorld, wait_until

# クローズの変更を Mock で遅らせる秒数（同時に届いた作成が鍵を待つ間）
PATCH_DELAY_SEC = 1.0

# SessionEnd の後にプロセスが残る秒数と、再起動で SessionStart を遅らせる秒数
LATE_SEC = 3


def _stopped(world: SessionWorld) -> str:
    """MindStella のセッションを起動して止めたワークスペースの ID を返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    assert world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{body['session']}")[0] == 202
    wait_until(lambda: (world.read_session(workspace_id) or {}).get("status") == "stopped")
    wait_until(lambda: workspace_id not in world.sessions())
    return workspace_id


def test_normal(session_world: SessionWorld) -> None:
    """配信元の行を outside_read: false にする（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _stopped(world)
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", f"/workspaces/{workspace_id}/close")
    # 検証
    assert (status, body) == (200, {"id": workspace_id, "closed": True})
    assert [as_dict(request[2])["source"] for request in world.pi.changes()] == [{"outside_read": False}]
    assert (world.folder() / ".mindstella" / "config.yaml").exists()
    assert (world.state_root / "workspaces" / workspace_id / "launch.json").exists()


def test_error_when_session_running(session_world: SessionWorld) -> None:
    """MindStella のセッションがあれば 409 を返却し、配信元の行を変えない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    assert world.create_session(workspace_id)[0] == 201
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", f"/workspaces/{workspace_id}/close")
    # 検証
    assert (status, body["stage"]) == (409, "session"), body
    assert world.pi.changes() == []


def test_error_when_create_during_close(session_world: SessionWorld) -> None:
    """クローズが先に終わり、同時に届いた作成はクローズ済みで断られる（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _stopped(world)
    world.pi.patch_delay_sec = PATCH_DELAY_SEC
    results: dict[str, tuple[int, dict[str, object]]] = {}

    def close() -> None:
        """クローズを送信する。"""
        results["close"] = world.api("POST", f"/workspaces/{workspace_id}/close")

    # 実行
    closer = threading.Thread(target=close)
    closer.start()
    time.sleep(PATCH_DELAY_SEC / 2)
    results["create"] = world.create_session(workspace_id)
    closer.join()
    # 検証
    assert results["close"][0] == 200
    assert (results["create"][0], results["create"][1]["stage"]) == (409, "closed")
    assert world.sessions() == []


def _running(world: SessionWorld) -> tuple[str, str]:
    """MindStella のセッションを起動し、ワークスペースの ID と MindStella のセッションの ID を返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    return workspace_id, as_str(body["session"])


def _status(world: SessionWorld, workspace_id: str) -> object:
    """session.json の status。"""
    return (world.read_session(workspace_id) or {}).get("status")


def test_error_when_stopping(session_world: SessionWorld) -> None:
    """停止の処理が終わるまで 409 を返却し、終わった後は受け付ける（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode(f"exit_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id = _running(world)
    world.pi.requests.clear()
    # 実行
    world.stop_until_ended(workspace_id, session_id)
    refused, refused_body = world.api("POST", f"/workspaces/{workspace_id}/close")
    changes_after_refused = world.pi.changes()
    wait_until(lambda: _status(world, workspace_id) == "stopped")
    closed, _closed_body = world.api("POST", f"/workspaces/{workspace_id}/close")
    # 検証
    assert (refused, refused_body["stage"]) == (409, "session"), refused_body
    assert "stopping" in as_str(refused_body["detail"])
    assert changes_after_refused == []
    assert closed == 200


def test_error_when_restarting(session_world: SessionWorld) -> None:
    """再起動の途中は 409 を返却し、配信元の行と再起動に影響しない（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode(f"restart_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id = _running(world)
    world.pi.requests.clear()
    # 実行
    world.restart_until_launched(workspace_id, session_id)
    status, body = world.api("POST", f"/workspaces/{workspace_id}/close")
    wait_until(lambda: _status(world, workspace_id) == "running")
    # 検証
    assert (status, body["stage"]) == (409, "session"), body
    assert "restarting" in as_str(body["detail"])
    assert world.pi.changes() == []
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["close_pending"] is False
