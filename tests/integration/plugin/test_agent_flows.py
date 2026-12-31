"""エージェントフローの参照（plugins/mindstella/content/agent-flows/ を project-index の配信元として配る）の結合テスト。

project-index は、手元のクローンの `project-index serve` をテストごとの一時フォルダの端末の設定で起動する。
常駐サーバーは、git の外へコピーしたプラグインのフォルダ（インストールしたプラグインと同じく git の作業ツリーでない）の
`server.py` で起動する。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list, as_str
from launch_fixtures import PLUGIN_DIR
from project_index_fixtures import PI_STOP_TIMEOUT_SEC, project_index_command, wait_project_index
from workspace_fixtures import (
    CONFIG_HOME_ENV,
    LISTEN_HOST,
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    PORT_ENV,
    STATE_HOME_ENV,
    McpClient,
    McpServer,
    free_port,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from http.client import HTTPResponse
    from pathlib import Path

# エージェントフローの配信元の ID
SOURCE_ID = "mindstella-agent-flows"

# プラグインに同梱するエージェントフローの ID
FLOW_IDS = ["mindstella/on-comment", "mindstella/record", "mindstella/startup"]

# エージェントフローの必須のキー
REQUIRED_KEYS = {"id", "title", "summary", "condition", "steps"}

# 削除したツール（工程が指してはいけない）
REMOVED_TOOLS = {"next", "goal", "write_release", "clear_release", "status", "migrate"}

# 1 回の HTTP を待つ上限秒数
HTTP_TIMEOUT_SEC = 60


@dataclass
class AgentFlowWorld:
    """実際の project-index と、コピーしたプラグインの常駐サーバー。"""

    pi_port: int
    server: McpServer
    allowed: Path
    plugin_dir: Path

    def api(self, method: str, path: str, body: object = None) -> tuple[int, dict[str, object]]:
        """常駐サーバーの API を呼ぶ。"""
        request = urllib.request.Request(
            f"http://{LISTEN_HOST}:{self.server.port}{path}",
            data=None if body is None else json.dumps(body).encode("utf-8"),
            method=method,
            headers={"Content-Type": "application/json", "Host": f"{LISTEN_HOST}:{self.server.port}"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with cast("HTTPResponse", opener.open(request, timeout=HTTP_TIMEOUT_SEC)) as response:
                return response.status, as_dict(cast("object", json.loads(response.read() or b"{}")))
        except urllib.error.HTTPError as error:
            return error.code, as_dict(cast("object", json.loads(error.read() or b"{}")))

    def pi_sources(self) -> list[dict[str, object]]:
        """project-index の端末の設定の配信元の行を返却する。"""
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with cast("HTTPResponse", opener.open(f"http://{LISTEN_HOST}:{self.pi_port}/settings/sources", timeout=HTTP_TIMEOUT_SEC)) as response:
            return as_dicts(as_dict(cast("object", json.loads(response.read())))["sources"])

    def pi_client(self) -> McpClient:
        """project-index の文書の MCP へつなぐ。"""
        return McpClient(f"http://{LISTEN_HOST}:{self.pi_port}/mcp")


@pytest.fixture
def agent_flow_world(tmp_path: Path) -> Iterator[AgentFlowWorld]:
    """実際の project-index と、git の外へコピーしたプラグインの常駐サーバーを起動し、テストの後で止める。"""
    command = project_index_command()
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    plugin_dir = tmp_path / "plugin" / "mindstella"
    shutil.copytree(PLUGIN_DIR, plugin_dir)
    settings = tmp_path / "pi" / "settings.yaml"
    settings.parent.mkdir()
    settings.write_text(
        yaml.safe_dump(
            {
                "version": "1",
                "clone": str(command.parents[2]),
                "sources": [],
                "mindstella": {"allowed_dirs": [str(allowed)]},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    pi_port = free_port()
    pi_log = (tmp_path / "pi" / "serve.log").open("w", encoding="utf-8")
    process = subprocess.Popen(
        [str(command), "serve"],
        env={
            **os.environ,
            "PROJECT_INDEX_CONFIG": str(settings),
            "PROJECT_INDEX_PORT": str(pi_port),
            "XDG_STATE_HOME": str(tmp_path / "pi-state"),
        },
        stdout=pi_log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    server: McpServer | None = None
    try:
        wait_project_index(pi_port, process)
        server = McpServer(
            python=sys.executable,
            env={
                **os.environ,
                "PYTHONUTF8": "1",
                PORT_ENV: str(free_port()),
                STATE_HOME_ENV: str(tmp_path / "state"),
                CONFIG_HOME_ENV: str(tmp_path / "config-home"),
                MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
                "PROJECT_INDEX_PORT": str(pi_port),
            },
            cwd=tmp_path,
            script=plugin_dir / "entrypoints" / "server.py",
        )
        yield AgentFlowWorld(pi_port=pi_port, server=server, allowed=allowed, plugin_dir=plugin_dir)
    finally:
        if server is not None:
            server.stop()
        process.terminate()
        process.wait(timeout=PI_STOP_TIMEOUT_SEC)
        pi_log.close()


def _flow_files() -> list[dict[str, object]]:
    """プラグインの `content/agent-flows/` のエージェントフローを、ファイルの名前の順に読み込む。"""
    return [
        as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
        for path in sorted((PLUGIN_DIR / "content" / "agent-flows").glob("*.yaml"))
        if path.name != "project-index.yaml"
    ]


def test_normal(agent_flow_world: AgentFlowWorld) -> None:
    """MindStella のセッションが、起動と再開のエージェントフローを ID で参照する（正常系）。"""
    # 準備
    world = agent_flow_world
    # 日本語のフォルダ名は project-index の配信元の ID の検査に違反する（#544）
    folder = world.allowed / "kakeibo"
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    assert status == 201, body
    client = world.pi_client()
    # 実行
    found = {
        flow_id: client.call(
            "search_docs",
            source=SOURCE_ID,
            filter={"field": "id", "op": "eq", "values": [flow_id]},
            view="full",
            format="json",
            cwd=str(folder),
        )
        for flow_id in FLOW_IDS
    }
    client.close()
    # 検証
    for flow_id, result in found.items():
        assert result.is_error is False, result.text
        items = as_dicts(as_dict(cast("object", json.loads(result.text)))["items"])
        assert [item["id"] for item in items] == [flow_id]
    row = next(row for row in world.pi_sources() if row["id"] == SOURCE_ID)
    assert row["config"] == [str(world.plugin_dir / "content" / "agent-flows" / "project-index.yaml")]
    assert row["scope"] == {"read": [str(world.allowed), f"{world.allowed}/**"], "write": None}
    # どのエージェントフローも必須のキーを持ち、進み具合を持たない
    for flow in _flow_files():
        assert set(flow) >= REQUIRED_KEYS
        assert len(as_list(flow["steps"])) >= 1
        assert "progress" not in flow


def test_normal_when_calls_exist(agent_flow_world: AgentFlowWorld) -> None:
    """どの工程の calls も今の MCP のツールを指す（正常系）。"""
    # 準備
    world = agent_flow_world
    client = world.pi_client()
    tools = {
        "mindstella": {tool["name"] for tool in world.server.list_tools()},
        "project-index": {tool["name"] for tool in client.list_tools()},
    }
    client.close()
    # 実行
    calls = [
        (call["server"], call["tool"])
        for flow in _flow_files()
        for step in as_dicts(flow["steps"])
        for call in as_dicts(step.get("calls", []))
    ]
    # 検証
    assert calls
    assert [(server, tool) for server, tool in calls if tool not in tools[as_str(server)]] == []
    assert {tool for _server, tool in calls} & REMOVED_TOOLS == set()
