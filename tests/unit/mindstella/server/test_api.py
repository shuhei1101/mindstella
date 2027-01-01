"""api.py（MindStella の API の経路）の単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.testclient import TestClient

from context_fixtures import FakeContext
from fakes import fake_like, ignoring_args
from json_values import as_dict
from mindstella.features import workspaces
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.sessions import sessions
from mindstella.features.sessions.claude_input import mcp_reconnect
from mindstella.features.sessions.sessions import EventResult
from mindstella.server import api, startup
from mindstella.shared.errors import ApiError

if TYPE_CHECKING:
    from mindstella.features.sessions.sessions import EventOutcome

# 常駐サーバーのポート
PORT = 8784

# テストのワークスペースの ID
WORKSPACE_A = "mindstella-家計簿-3f2a9c"


def _request(headers: dict[str, str]) -> Request:
    """ヘッダーだけを持つ要求を作る。"""
    raw = [(name.lower().encode(), value.encode()) for name, value in headers.items()]
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/workspaces",
            "headers": raw,
            "query_string": b"",
        }
    )


def test_build_routes() -> None:
    """経路とメソッドが全てある。"""
    routes = api.build_routes(FakeContext(state_root=Path("/nonexistent/state"), port=PORT))
    pairs = {
        (route.path, method)
        for route in routes
        for method in route.methods or []
    }
    assert {
        ("/workspaces", "POST"),
        ("/workspaces", "GET"),
        ("/workspaces/{id}", "GET"),
        ("/workspaces/{id}/sessions", "POST"),
        ("/workspaces/{id}/sessions", "GET"),
        ("/workspaces/{id}/sessions/{session}", "DELETE"),
        ("/workspaces/{id}/sessions/{session}/restart", "POST"),
        ("/workspaces/{id}/sessions/{session}/reconnect-mcp", "POST"),
        ("/workspaces/{id}/close", "POST"),
        ("/workspaces/{id}/reopen", "POST"),
        ("/workspaces/{id}/preview", "POST"),
        ("/workspaces/{id}", "DELETE"),
        ("/workspaces/{id}", "PATCH"),
        ("/_admin/sessions/{session}/events", "POST"),
        ("/_admin/sessions/{session}/resume", "POST"),
        ("/_admin/sessions/{session}/read_point", "POST"),
    } <= pairs


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        pytest.param({"Host": f"127.0.0.1:{PORT}"}, True, id="loopback"),
        pytest.param({"Host": f"localhost:{PORT}"}, True, id="localhost"),
        pytest.param({"Host": "preview.example.test"}, False, id="outside-host"),
        pytest.param(
            {"Host": f"127.0.0.1:{PORT}", "Origin": "http://evil.test"}, False, id="outside-origin"
        ),
    ],
)
def test_check_host(headers: dict[str, str], *, allowed: bool) -> None:
    """端末の中の Host だけを通す。"""
    request = _request(headers)
    if allowed:
        api.check_host(request, PORT)
        return
    with pytest.raises(ApiError) as caught:
        api.check_host(request, PORT)
    assert (caught.value.status, caught.value.stage) == (403, "host")


def test_problem_response() -> None:
    """problem+json の構造とステータス。"""
    response = api.problem_response(
        ApiError(409, "exists", "起動中です", session="S-1", pane="w:0.0")
    )
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    body = as_dict(cast("object", json.loads(bytes(response.body))))
    assert body["status"] == 409
    assert body["stage"] == "exists"
    assert body["detail"] == "起動中です"
    assert (body["session"], body["pane"]) == ("S-1", "w:0.0")
    assert "type" in body
    assert "title" in body


def _client(ctx: FakeContext) -> TestClient:
    """MindStella の API の経路だけを持つアプリへ、端末の中の Host で送信するクライアントを作る。"""
    return TestClient(Starlette(routes=api.build_routes(ctx)), base_url=f"http://127.0.0.1:{PORT}")


def test_build_routes_when_migration_failed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """移し替えに失敗したワークスペースの {id} の経路は、処理を呼ばずに 409 を返却する（異常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path, port=PORT)
    ctx.migration_gate.arm([WORKSPACE_A])
    ctx.migration_gate.fail(WORKSPACE_A, "手順 9 に失敗しました")
    called: list[str] = []
    status: dict[str, object] = {}
    monkeypatch.setattr(
        workspaces, "workspace_status", ignoring_args(lambda: called.append("status") or status)
    )
    # 実行
    response = _client(ctx).get(f"/workspaces/{WORKSPACE_A}")
    # 検証
    assert response.status_code == 409
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["detail"] == "記録の移し替えに失敗しています: 手順 9 に失敗しました"
    assert called == []


def test_build_routes_when_list_not_gated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ワークスペースの一覧は移し替え待ちでも待たずに返却する（正常系）。"""
    # 準備
    # 待つと 503 になるよう、待つ上限を短くした移し替え待ちにする
    ctx = FakeContext(state_root=tmp_path, port=PORT, migration_gate=MigrationGate(limit_sec=0.05))
    ctx.migration_gate.arm([WORKSPACE_A])
    listing: dict[str, object] = {"workspaces": []}
    monkeypatch.setattr(workspaces, "list_workspaces", ignoring_args(lambda: listing))
    # 実行
    response = _client(ctx).get("/workspaces")
    # 検証
    assert response.status_code == 200


def test_build_routes_when_preview_restored(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """画面を開ける状態に戻す結果を、指定された ID で呼んで返却する（正常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path, port=PORT)
    received: list[str] = []
    restored: dict[str, object] = {
        "id": WORKSPACE_A,
        "url": "http://127.0.0.1:8784/w/x/",
        "started": False,
        "registration": "present",
    }
    monkeypatch.setattr(
        startup,
        "restore_preview",
        fake_like(startup.restore_preview)(lambda ctx, workspace_id: received.append(workspace_id) or restored),
    )
    # 実行
    response = _client(ctx).post(f"/workspaces/{WORKSPACE_A}/preview")
    # 検証
    assert response.status_code == 200
    assert response.json() == restored
    assert received == [WORKSPACE_A]


def test_build_routes_when_preview_restore_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """画面を開ける状態に戻せなければ、段階を持つ problem+json にする（異常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path, port=PORT)

    def _fails(ctx: object, workspace_id: str) -> dict[str, object]:
        """起動時のフックの失敗を送出する。"""
        raise ApiError(502, "hook", "起動時のフックが失敗しました（終了コード 2）")

    monkeypatch.setattr(startup, "restore_preview", _fails)
    # 実行
    response = _client(ctx).post(f"/workspaces/{WORKSPACE_A}/preview")
    # 検証
    assert response.status_code == 502
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["stage"] == "hook"


@pytest.mark.parametrize(
    ("outcome", "status", "expected"),
    [
        pytest.param(
            {"session": "S-1", "result": "failed"}, 200, {"session": "S-1", "result": "failed"}, id="result"
        ),
        pytest.param(
            ApiError(409, "not_running", "起動中ではありません", session_status="stopped"),
            409,
            {"status": 409, "stage": "not_running", "session_status": "stopped"},
            id="rejected",
        ),
    ],
)
def test_build_routes_when_reconnect_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: dict[str, object] | ApiError,
    status: int,
    expected: dict[str, object],
) -> None:
    """MCP の再接続の結果とエラーを返却する（正常系）。"""
    # 準備
    received: list[tuple[str, str]] = []

    def _reconnect(workspace_id: str, session_id: str, _ctx: object) -> dict[str, object]:
        received.append((workspace_id, session_id))
        if isinstance(outcome, ApiError):
            raise outcome
        return outcome

    monkeypatch.setattr(mcp_reconnect, "reconnect_mcp", _reconnect)
    # 実行
    response = _client(FakeContext(state_root=tmp_path, port=PORT)).post(
        f"/workspaces/{WORKSPACE_A}/sessions/S-1/reconnect-mcp"
    )
    # 検証
    assert response.status_code == status
    assert expected.items() <= as_dict(cast("object", response.json())).items()
    assert received == [(WORKSPACE_A, "S-1")]


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        pytest.param(
            "recorded", {"recorded": True, "child_claude": False, "block_reason": None}, id="recorded"
        ),
        pytest.param(
            "unknown_session",
            {"recorded": False, "child_claude": False, "block_reason": None},
            id="unknown_session",
        ),
        pytest.param(
            "child_claude", {"recorded": False, "child_claude": True, "block_reason": None}, id="child_claude"
        ),
    ],
)
def test_build_routes_when_event_received(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: EventOutcome, expected: dict[str, object]
) -> None:
    """出来事の記録の結果を、2 つの真偽にして返却する（正常系）。"""
    # 準備
    received: list[tuple[str, dict[str, object]]] = []

    def _record(session_id: str, event: dict[str, object], _ctx: object) -> EventResult:
        """受けた引数を記録して、決めた結果を返却する。"""
        received.append((session_id, event))
        return EventResult(outcome=outcome, block_reason=None)

    monkeypatch.setattr(sessions, "record_event", _record)
    # 実行
    response = _client(FakeContext(state_root=tmp_path, port=PORT)).post(
        "/_admin/sessions/S-1/events", json={"event": "stop"}
    )
    # 検証
    assert response.status_code == 200
    assert response.json() == expected
    assert received == [("S-1", {"event": "stop"})]


@pytest.mark.parametrize(
    "reason",
    [pytest.param("取り込んでいないコメントが 2 件あります。", id="blocked"), pytest.param(None, id="not_blocked")],
)
def test_build_routes_when_event_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reason: str | None
) -> None:
    """応答の終了を止める文を返却する（正常系）。"""
    # 準備
    monkeypatch.setattr(
        sessions,
        "record_event",
        ignoring_args(lambda: EventResult(outcome="recorded", block_reason=reason)),
    )
    # 実行
    response = _client(FakeContext(state_root=tmp_path, port=PORT)).post(
        "/_admin/sessions/S-1/events", json={"event": "stop"}
    )
    # 検証
    assert response.status_code == 200
    assert as_dict(cast("object", response.json()))["block_reason"] == reason
