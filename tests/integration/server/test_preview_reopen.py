"""画面からのワークスペースの再オープン（POST /w/{workspace}/api/reopen）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict

if TYPE_CHECKING:
    from session_fixtures import SessionWorld

# 受けない送信元
REJECTED_ORIGIN = "https://evil.example.test"


def _reopen_path(workspace_id: str) -> str:
    """画面からのワークスペースの再オープンの経路。"""
    return f"/w/{workspace_id}/api/reopen"


def _closed(world: SessionWorld) -> str:
    """MindStella のセッションを止めてクローズしたワークスペースの ID を返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, status="stopped", pane=None)
    status, body = world.api("POST", f"/workspaces/{workspace_id}/close")
    assert status == 200, body
    return workspace_id


def test_normal(session_world: SessionWorld) -> None:
    """クローズしたワークスペースを画面から開き直す（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _closed(world)
    world.pi.requests.clear()
    # 実行
    status, body = world.api(
        "POST", _reopen_path(workspace_id), origin=f"http://127.0.0.1:{world.port}"
    )
    # 検証
    assert (status, body) == (200, {"id": workspace_id, "reopened": True, "closed": False})
    assert [as_dict(request[2])["source"] for request in world.pi.changes()] == [{"outside_read": True}]
    assert world.api("GET", f"/w/{workspace_id}/api/session")[1]["closed"] is False


def test_normal_when_already_reopened(session_world: SessionWorld) -> None:
    """別の経路で開き直した後に押しても、エラーにせず reopened を偽で返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _closed(world)
    status, reopened = world.api("POST", f"/workspaces/{workspace_id}/reopen")
    assert status == 200, reopened
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", _reopen_path(workspace_id))
    # 検証
    assert (status, body["reopened"]) == (200, False), body
    assert world.pi.changes() == []


def test_error_when_source_failed(session_world: SessionWorld) -> None:
    """project-index が失敗したら 502 を返却し、クローズしたままにする（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _closed(world)
    before = (world.read_session(workspace_id) or {})["close_pending"]
    world.pi.patch_status = 500
    # 実行
    status, body = world.api("POST", _reopen_path(workspace_id))
    # 検証
    assert (status, body["stage"]) == (502, "source"), body
    assert body["detail"]
    assert (world.read_session(workspace_id) or {})["close_pending"] == before


def test_error_when_origin_rejected(session_world: SessionWorld) -> None:
    """別のオリジンからの依頼を断り、project-index へ依頼しない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _closed(world)
    world.pi.requests.clear()
    # 実行
    status, _body = world.api("POST", _reopen_path(workspace_id), origin=REJECTED_ORIGIN)
    # 検証
    assert status == 403
    assert world.pi.requests == []
