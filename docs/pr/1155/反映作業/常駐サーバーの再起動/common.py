"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、ツールの一覧と設計書を読み取れることの確認（`read_check`。反映の前でも実行できる）と、
再起動の後に、MCP のツールのタイトル・注釈が設計書と一致し、許可の一覧を参照できることの確認（`verify`）のみ。
ツールと許可の一覧は端末に 1 つのため、配信中のワークスペースごとに同じ結果になる。
"""

from __future__ import annotations

import asyncio
import os
import sys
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

import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mindstella.reflection import reflection_restart

# 常駐サーバーの待ち受け
SERVER_URL = f"http://127.0.0.1:{os.environ.get('MINDSTELLA_PORT') or 8784}"

# ツールの一覧の設計書と、インターフェース定義のフォルダ
MCP_SERVER_DESIGN = REPO_ROOT / "docs" / "mcp-server" / "MCP-1141-1.yaml"
INTERFACE_DIR = REPO_ROOT / "docs" / "interface"

# 許可の一覧を参照するツール（読み取りのみ）
LIST_TOOL = "allowed_operations"

# 1 回の要求を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0


async def _read_server() -> tuple[dict[str, tuple[object, ...]], object]:
    """稼働中の常駐サーバーのツールの名前 → タイトル・読み取りのみ・破壊的の値と、許可の一覧の参照の結果（ツールが無ければ None）を返却する。"""
    async with (
        asyncio.timeout(REQUEST_TIMEOUT_SEC),
        streamable_http_client(f"{SERVER_URL}/mcp") as (read_stream, write_stream, *_),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        tools = (await session.list_tools()).tools
        called = await session.call_tool(LIST_TOOL, {}) if any(tool.name == LIST_TOOL for tool in tools) else None
    served = {
        tool.name: (
            tool.title,
            tool.annotations and tool.annotations.read_only_hint,
            tool.annotations and tool.annotations.destructive_hint,
        )
        for tool in tools
    }
    return served, called and called.structured_content


def _design_tools() -> dict[str, tuple[object, ...]]:
    """設計書のツールの名前 → タイトル・読み取りのみ・破壊的の値を返却する。"""
    result: dict[str, tuple[object, ...]] = {}
    for tool in yaml.safe_load(MCP_SERVER_DESIGN.read_text(encoding="utf-8"))["tools"]:
        path = INTERFACE_DIR / f"{tool['interface'].removesuffix('#')}.yaml"
        design = yaml.safe_load(path.read_text(encoding="utf-8"))
        result[tool["name"]] = (design["title"], design["read_only"], design.get("destructive"))
    return result


def check_readable(_workspace: Path) -> str | None:
    """ツールの一覧か設計書を読み取れない理由を返却する。読み取れれば None。反映の前後で変わる件数・値は判定しない。"""
    served, _listed = asyncio.run(_read_server())
    if not served:
        return "常駐サーバーのツールの一覧が空"
    return None if _design_tools() else "設計書のツールの一覧が空"


def verify_changes(_workspace: Path) -> str | None:
    """ツールのタイトル・注釈と、許可の一覧の参照が変更後の内容でない理由を返却する。全て変更後なら None。"""
    (served, listed), design = asyncio.run(_read_server()), _design_tools()
    if served != design:
        names = sorted(name for name in served.keys() | design.keys() if served.get(name) != design.get(name))
        return f"タイトルか注釈が設計書と一致しないツールがある: {names}"
    # 一覧のファイルが無い場合も、0 件の一覧とファイルの場所を返却する
    if not isinstance(listed, dict) or not isinstance(listed.get("operations"), list) or not listed.get("path"):
        return f"許可の一覧を参照できない: {listed}"
    return None


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=1155, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=None, restore=None, verify=verify_changes, read_check=check_readable)
