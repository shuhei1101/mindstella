"""常駐サーバーの停止（server_stop）の結合テスト。"""

from __future__ import annotations

import http.client
import json
import textwrap
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from external_access_helpers import read_settled_hook_lines, recording_hook
from json_values import as_dict, as_str
from session_fixtures import wait_until
from workspace_fixtures import LISTEN_HOST, MCP_PATH, SERVER_SCRIPT, is_listening

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import MakeWorkspace, StartServer

# 終了時のフックを引き渡す環境変数
STOP_HOOK_ENV = "MINDSTELLA_PREVIEW_STOP_HOOK"

# HTTP の要求 1 回を待つ上限秒数
HTTP_TIMEOUT_SEC = 10

# 停止を依頼してから合図のファイルを作り、結果を返すまでに 0.7 秒待つ常駐サーバー
# （0.7 秒は、MCP の応答のストリームが終了の合図を確認する間隔の 0.5 秒より長い値）
DELAYED_STOP_SCRIPT = textwrap.dedent(
    """\
    import sys
    import time
    from pathlib import Path

    sys.path.insert(0, {scripts_dir!r})
    import server
    import stop_after_response

    request_stop = stop_after_response.request_stop


    def request_stop_slowly(scope):
        request_stop(scope)
        Path({requested!r}).touch()
        time.sleep(0.7)


    stop_after_response.request_stop = request_stop_slowly
    sys.exit(server.main())
    """
)


def _write_delayed_server(tmp_path: Path) -> tuple[Path, Path]:
    """結果の送信が遅れる常駐サーバーのスクリプトを書き込み、そのパスと合図のファイルのパスを返却する。"""
    script, requested = tmp_path / "delayed_stop_server.py", tmp_path / "stop-requested"
    text = DELAYED_STOP_SCRIPT.format(scripts_dir=str(SERVER_SCRIPT.parent), requested=str(requested))
    script.write_text(text, encoding="utf-8")
    return script, requested


def _post_mcp(
    connection: http.client.HTTPConnection, message: dict[str, object], session_id: str | None = None
) -> None:
    """MCP の要求を 1 つ送信する（応答は待たない）。"""
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if session_id is not None:
        headers["mcp-session-id"] = session_id
    connection.request("POST", MCP_PATH, json.dumps({"jsonrpc": "2.0", **message}), headers)


def _open_mcp_session(connection: http.client.HTTPConnection) -> str:
    """MCP の初期化を済ませ、セッションの ID を返却する。"""
    params = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    }
    _post_mcp(connection, {"id": 1, "method": "initialize", "params": params})
    response = connection.getresponse()
    session_id = response.headers["mcp-session-id"]
    response.read()
    _post_mcp(connection, {"method": "notifications/initialized"}, session_id)
    connection.getresponse().read()
    return session_id


def test_normal(tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer) -> None:
    """止めた配信を返却してから、配信ごとに終了時のフックを呼び、全ての配信を止めて常駐サーバーを終える（正常系）。"""
    # 準備
    first = make_workspace(name="a")
    second = make_workspace(name="b")
    record = tmp_path / "stop-hook.txt"
    server = start_server(extra_env={STOP_HOOK_ENV: recording_hook(record)})
    first_url = as_str(as_dict(server.call("preview_url", workspace=str(first)).data)["url"])
    second_url = as_str(as_dict(server.call("preview_url", workspace=str(second)).data)["url"])
    # 実行
    result = server.call("server_stop")
    exit_code = server.wait_exit()
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {
        "stopping": True,
        "previews": [
            {"workspace": str(first), "url": first_url},
            {"workspace": str(second), "url": second_url},
        ],
    }
    assert exit_code == 0
    assert is_listening(server.port) is False
    assert sorted(read_settled_hook_lines(record, count=2)) == sorted(
        [
            f"{server.port} a {urlsplit(first_url).path}",
            f"{server.port} b {urlsplit(second_url).path}",
        ]
    )


def test_normal_when_response_delayed(tmp_path: Path, start_server: StartServer) -> None:
    """結果の送信が遅れても、呼び出し側が結果を受け取ってから終わる（正常系）。"""
    # 準備
    script, _ = _write_delayed_server(tmp_path)
    server = start_server(script=script)
    # 実行
    result = server.call("server_stop")
    exit_code = server.wait_exit()
    # 検証
    assert as_dict(result.data)["stopping"] is True
    assert exit_code == 0


def test_normal_when_client_disconnected(tmp_path: Path, start_server: StartServer) -> None:
    """停止の要求を記録した後に、呼び出し側が結果を待たずに切断しても、常駐サーバーが終わる（正常系）。"""
    # 準備
    script, requested = _write_delayed_server(tmp_path)
    server = start_server(script=script)
    connection = http.client.HTTPConnection(LISTEN_HOST, server.port, timeout=HTTP_TIMEOUT_SEC)
    session_id = _open_mcp_session(connection)
    # 実行
    params: dict[str, object] = {"name": "server_stop", "arguments": {}}
    _post_mcp(connection, {"id": 2, "method": "tools/call", "params": params}, session_id)
    wait_until(requested.exists)
    connection.close()
    exit_code = server.wait_exit()
    # 検証
    assert exit_code == 0
    assert is_listening(server.port) is False
