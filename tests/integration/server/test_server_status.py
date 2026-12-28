"""常駐サーバーの状態（server_status・GET /_admin/status）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict, as_str
from workspace_fixtures import plugin_version, read_server_status

if TYPE_CHECKING:
    from .fixture_types import MakeWorkspace, StartServer

# サーバーが名乗る名前
SERVER_NAME = "mindstella"


def test_normal(make_workspace: MakeWorkspace, start_server: StartServer) -> None:
    """待ち受けのポート・バージョン・配信しているワークスペースごとの画面の URL を返却する（正常系）。"""
    # 準備
    first = make_workspace(name="a")
    second = make_workspace(name="b")
    server = start_server()
    first_url = as_str(as_dict(server.call("preview_url", workspace=str(first)).data)["url"])
    second_url = as_str(as_dict(server.call("preview_url", workspace=str(second)).data)["url"])
    # 実行
    result = server.call("server_status")
    # 検証
    assert result.is_error is False, result.text
    status = result.data
    assert status is not None
    assert (status["name"], status["version"], status["port"], status["pid"]) == (
        SERVER_NAME,
        plugin_version(),
        server.port,
        server.process.pid,
    )
    assert status["previews"] == [
        {"workspace": str(first), "url": first_url},
        {"workspace": str(second), "url": second_url},
    ]
    assert read_server_status(server.port) == status
    # 作成: (15 + 60 + 10) × 1.5、一覧: 10 × 1.5、再接続: (30 + 60 + 10 × 3 + 10 + 10) × 1.5
    assert status["request_limits"] == {
        "create_session_sec": 127.5,
        "list_sessions_sec": 15.0,
        "reconnect_mcp_sec": 210.0,
    }


def test_normal_when_no_previews(start_server: StartServer) -> None:
    """配信を起動していなければ、`previews` を空で返却する（正常系）。"""
    # 準備
    server = start_server()
    # 実行
    result = server.call("server_status")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert result.data["previews"] == []
