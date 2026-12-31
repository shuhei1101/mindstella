"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、再起動の後に、MCP の説明文・エージェントフローの配信・画面の書体の読み込みが変更後の内容であることの確認（`verify`）のみ。
説明文とエージェントフローは端末に 1 つの値のため、配信中のワークスペースごとに同じ結果になる。
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 反映作業を実行するリポジトリの共通処理を読み込む（インストールしたプラグインは、更新するまで共通処理を持たない場合がある）
REPO_ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0, str(REPO_ROOT / "plugins" / "mindstella" / "src"))

# スキル専用の仮想環境の Python
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"

# 仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す（以降の import に、仮想環境のライブラリを使用するため）
if Path(sys.prefix) != VENV_PYTHON.parent.parent:
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mindstella.integrations.project_index import project_index
from mindstella.reflection import reflection_restart
from mindstella.server import mcp_prompts

# 常駐サーバーと project-index の待ち受け
SERVER_URL = f"http://127.0.0.1:{os.environ.get('MINDSTELLA_PORT') or 8784}"
PROJECT_INDEX_PORT = int(os.environ.get("PROJECT_INDEX_PORT") or 8786)

# エージェントフローの配信元の ID と、配信する文書の ID
FLOWS_SOURCE = "mindstella-agent-flows"
FLOW_IDS = {"mindstella/startup", "mindstella/on-comment", "mindstella/record"}

# 説明文のファイルと、同梱したスキーマ（プラグインのフォルダからのパス）
PROMPT_FILE = "content/prompts/mcp/mindstella.yaml"
FLOW_SCHEMA = "content/agent-flows/schemas/agent_flow.schema.yaml"

# 1 回の要求を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0


def _read(url: str) -> str:
    """URL の本文を返却する。"""
    with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SEC) as response:
        return response.read().decode("utf-8")


async def _list_descriptions() -> tuple[str | None, dict[str, str | None]]:
    """稼働中の常駐サーバーの instructions と、ツールの名前 → 説明を返却する。"""
    async with (
        asyncio.timeout(REQUEST_TIMEOUT_SEC),
        streamable_http_client(f"{SERVER_URL}/mcp") as (read_stream, write_stream, *_),
        ClientSession(read_stream, write_stream) as session,
    ):
        started = await session.initialize()
        tools = (await session.list_tools()).tools
    return started.instructions, {tool.name: tool.description for tool in tools}


def verify_changes(workspace: Path) -> str | None:
    """説明文・エージェントフロー・画面が変更後の内容でない理由を返却する。全て変更後なら None。"""
    status = json.loads(_read(f"{SERVER_URL}/_admin/status"))
    plugin_root = Path(status["plugin_root"])
    # MCP の説明文が、稼働中のプラグインの YAML と一致する
    prompts = mcp_prompts.load_mcp_prompts(plugin_root / PROMPT_FILE)
    instructions, descriptions = asyncio.run(_list_descriptions())
    if instructions != prompts.instructions:
        return f"instructions が {plugin_root.name} の {PROMPT_FILE} と一致しない"
    if descriptions != {name: tool.description for name, tool in prompts.tools.items()}:
        return f"ツールの説明が {plugin_root.name} の {PROMPT_FILE} と一致しない"
    # エージェントフローが、同梱したスキーマで配信されている
    if not (plugin_root / FLOW_SCHEMA).is_file():
        return f"{plugin_root.name} に {FLOW_SCHEMA} が無い"
    served = {str(row.get("id")) for row in project_index.list_docs(PROJECT_INDEX_PORT, FLOWS_SOURCE)}
    if not served >= FLOW_IDS:
        return f"配信されていないエージェントフローがある: {sorted(FLOW_IDS - served)}"
    # 画面が、書体の CSS を待たずに表示する構成になっている
    url = next(row["url"] for row in status["previews"] if row["workspace"] == str(workspace))
    if 'media="print"' not in _read(f"{SERVER_URL}/w/{url.rstrip('/').rpartition('/')[2]}/"):
        return "画面の HTML の書体の CSS が、変更前の読み込み方である"
    return None


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=1141, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=None, restore=None, verify=verify_changes)
