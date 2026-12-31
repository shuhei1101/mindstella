"""エージェントフローの参照（plugins/mindstella/content/agent-flows/ を project-index の配信元として配る）の結合テスト。

project-index は、手元のクローンの `project-index serve` をテストごとの一時フォルダの端末の設定で起動する。
常駐サーバーは、git の外へコピーしたプラグインのフォルダ（インストールしたプラグインと同じく git の作業ツリーでない）の
`server.py` で起動する。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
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
    ToolResult,
    free_port,
)

if TYPE_CHECKING:
    from collections.abc import Iterator
    from http.client import HTTPResponse

# エージェントフローの配信元の ID
SOURCE_ID = "mindstella-agent-flows"

# プラグインに同梱するエージェントフローの ID
FLOW_IDS = ["mindstella/on-comment", "mindstella/record", "mindstella/startup"]

# エージェントフローの必須のキー
REQUIRED_KEYS = {"id", "title", "summary", "condition", "steps"}

# 削除したツール（工程が指してはいけない）
REMOVED_TOOLS = {"next", "goal", "write_release", "clear_release", "status", "migrate"}

# プラグインのエージェントフローのフォルダと、MCP サーバーの設計書のフォルダ・配信元の設定
FLOW_DIR = PLUGIN_DIR / "content" / "agent-flows"
REPO_ROOT = Path(__file__).resolve().parents[3]
MCP_SERVER_DOC_DIR = REPO_ROOT / "docs" / "mcp-server"
DOC_SETTINGS = REPO_ROOT / "project-index.yaml"

# ファイルの先頭のコメントが示す、MCP サーバーの設計書の ID とサーバーの名前の対応
SERVER_COMMENT = re.compile(r"(MCP-\d+-\d+)# は MCP サーバー ([a-z-]+)")

# エージェントフローへの参照（全体は `{ID}#`、工程は `{ID}#steps[{工程の名前}]`）
FLOW_REFERENCE = re.compile(r"(?P<flow>[^#]+)#(?:steps\[(?P<step>.+)\])?")

# 同梱するスキーマのコピー元のタグと、タグの時点のファイルの内容のハッシュ（`git rev-parse {タグ}:schemas/design/{ファイル}`）
SCHEMA_REF = "design-schemas/v17.0.0"
SCHEMA_BLOBS = {
    "agent_flow.schema.yaml": "a8d9236f8b43457f99f4898d583ac36292762a23",
    "common.schema.yaml": "4df442d4c4f0782f89af27e5d9547a66e1dc3b0c",
    "human_escalation.schema.yaml": "b9a64188833fc7148ee84ad757bc5414c60e9b0e",
}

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


def _load_yaml(path: Path) -> dict[str, object]:
    """YAML のファイルを読み込む。"""
    return as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))


def _flow_paths() -> list[Path]:
    """プラグインの `content/agent-flows/` のエージェントフローのファイルを、名前の順に返却する。"""
    return [path for path in sorted(FLOW_DIR.glob("*.yaml")) if path.name != "project-index.yaml"]


def _flow_files() -> list[dict[str, object]]:
    """プラグインの `content/agent-flows/` のエージェントフローを、ファイルの名前の順に読み込む。"""
    return [_load_yaml(path) for path in _flow_paths()]


def _calls_of(flow: dict[str, object]) -> list[dict[str, object]]:
    """エージェントフローの全ての工程の calls を並べて返却する。"""
    return [call for step in as_dicts(flow["steps"]) for call in as_dicts(step.get("calls", []))]


def _find_flow(client: McpClient, flow_id: str, folder: Path) -> ToolResult:
    """project-index の `search_docs` で、エージェントフローの本文を取得する。"""
    return client.call(
        "search_docs",
        source=SOURCE_ID,
        filter={"field": "id", "op": "eq", "values": [flow_id]},
        view="full",
        format="json",
        cwd=str(folder),
    )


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
        flow_id: _find_flow(client, flow_id, folder)
        for flow_id in FLOW_IDS
    }
    client.close()
    # 検証
    for flow_id, result in found.items():
        assert result.is_error is False, result.text
        items = as_dicts(as_dict(cast("object", json.loads(result.text)))["items"])
        assert [item["id"] for item in items] == [flow_id]
    rows = {row["id"]: row for row in world.pi_sources()}
    assert "knowledge" not in rows
    row = rows[SOURCE_ID]
    assert row["config"] == [str(world.plugin_dir / "content" / "agent-flows" / "project-index.yaml")]
    assert row["scope"] == {"read": [str(world.allowed), f"{world.allowed}/**"], "write": None}
    # どのエージェントフローも必須のキーを持ち、進み具合を持たない
    for flow in _flow_files():
        assert set(flow) >= REQUIRED_KEYS
        assert len(as_list(flow["steps"])) >= 1
        assert "progress" not in flow


def test_normal_when_calls_exist(agent_flow_world: AgentFlowWorld) -> None:
    """どの工程の calls も、今の MCP のツールか、実在するエージェントフローの工程を指す（正常系）。"""
    # 準備
    world = agent_flow_world
    folder = world.allowed / "kakeibo"
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    assert status == 201, body
    client = world.pi_client()
    # 実行
    tools = {
        "mindstella": {tool["name"] for tool in world.server.list_tools()},
        "project-index": {tool["name"] for tool in client.list_tools()},
    }
    found = {flow_id: _find_flow(client, flow_id, folder) for flow_id in FLOW_IDS}
    client.close()
    # 検証
    names = {path.stem: as_str(_load_yaml(path)["server"]) for path in MCP_SERVER_DOC_DIR.glob("MCP-*.yaml")}
    flows = {as_str(flow["id"]): flow for flow in _flow_files()}
    steps = {flow_id: {step["name"] for step in as_dicts(flow["steps"])} for flow_id, flow in flows.items()}
    for path in _flow_paths():
        flow = _load_yaml(path)
        calls = _calls_of(flow)
        by_type = {kind: [call for call in calls if call["type"] == kind] for kind in ("mcp", "flow")}
        assert by_type["mcp"], path.name
        assert len(by_type["mcp"]) + len(by_type["flow"]) == len(calls), path.name
        # ツール: 設計書が指す MCP のツールの一覧にあり、削除したツールを指さない
        servers = {as_str(call["server"]).removesuffix("#") for call in by_type["mcp"]}
        missing = [call for call in by_type["mcp"] if call["tool"] not in tools[names[as_str(call["server"]).removesuffix("#")]]]
        assert missing == [], path.name
        assert {call["tool"] for call in by_type["mcp"]} & REMOVED_TOOLS == set()
        # エージェントフロー: 同梱したものを指し、工程を指す場合はその名前がある
        for call in by_type["flow"]:
            reference = FLOW_REFERENCE.fullmatch(as_str(call["flow"]))
            assert reference is not None, call
            assert reference["flow"] in steps, call
            assert reference["step"] is None or reference["step"] in steps[reference["flow"]], call
        # 先頭のコメント: 出現する ID とサーバーの名前の対応を持ち、参照した本文にも含まれる
        comment = path.read_text(encoding="utf-8").splitlines()[0]
        assert comment.startswith("#"), path.name
        described = dict(SERVER_COMMENT.findall(comment))
        assert {server: described.get(server) for server in servers} == {server: names[server] for server in servers}
        result = found[as_str(flow["id"])]
        assert result.is_error is False, result.text
        assert comment in result.text


def test_normal_when_schemas_bundled() -> None:
    """同梱するスキーマが、設計書のスキーマのタグの原本と一致する（正常系）。"""
    # 実行
    blobs = {}
    for path in sorted((FLOW_DIR / "schemas").iterdir()):
        data = path.read_bytes()
        # git のファイルの内容のハッシュ
        blobs[path.name] = hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
    settings = DOC_SETTINGS.read_text(encoding="utf-8")
    # 検証
    assert blobs == SCHEMA_BLOBS
    assert set(re.findall(r"design-schemas/v[\d.]+", settings)) == {SCHEMA_REF}
