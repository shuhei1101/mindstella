"""常駐サーバーの再起動の共通処理: 4 つのスクリプトが使用する ReflectionWork を返却する。

プラグインの更新・再起動・確認・切り戻しは、リポジトリの `reflection_restart.py` が行う。
作業に固有の処理は、再起動の後に、MCP のツールのタイトル・注釈と、画面のファイルが変更後の内容であることの確認（`verify`）のみ。
タイトルと注釈は端末に 1 つの値のため、配信中のワークスペースごとに同じ結果になる。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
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

import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mindstella.reflection import reflection_restart

# 常駐サーバーの待ち受け
SERVER_URL = f"http://127.0.0.1:{os.environ.get('MINDSTELLA_PORT') or 8784}"

# ツールの一覧の設計書と、インターフェース定義のフォルダ
MCP_SERVER_DESIGN = REPO_ROOT / "docs" / "mcp-server" / "MCP-1141-1.yaml"
INTERFACE_DIR = REPO_ROOT / "docs" / "interface"

# ビルドした画面のフォルダ（プラグインのフォルダからのパス）と、画面の HTML が参照するファイル
SPA_DIR = "preview/spa"
ASSET_PATTERN = re.compile(r'"\./(assets/[^"]+)"')

# 1 回の要求を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0


def _read(url: str) -> bytes:
    """URL の本文を返却する。"""
    with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SEC) as response:
        return response.read()


async def _list_tools() -> dict[str, tuple[object, ...]]:
    """稼働中の常駐サーバーのツールの名前 → タイトル・読み取りのみ・破壊的の値を返却する。"""
    async with (
        asyncio.timeout(REQUEST_TIMEOUT_SEC),
        streamable_http_client(f"{SERVER_URL}/mcp") as (read_stream, write_stream, *_),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()
        tools = (await session.list_tools()).tools
    return {
        tool.name: (
            tool.title,
            tool.annotations and tool.annotations.read_only_hint,
            tool.annotations and tool.annotations.destructive_hint,
        )
        for tool in tools
    }


def _design_tools() -> dict[str, tuple[object, ...]]:
    """設計書のツールの名前 → タイトル・読み取りのみ・破壊的の値を返却する。"""
    result: dict[str, tuple[object, ...]] = {}
    for tool in yaml.safe_load(MCP_SERVER_DESIGN.read_text(encoding="utf-8"))["tools"]:
        path = INTERFACE_DIR / f"{tool['interface'].removesuffix('#')}.yaml"
        design = yaml.safe_load(path.read_text(encoding="utf-8"))
        result[tool["name"]] = (design["title"], design["read_only"], design.get("destructive"))
    return result


def verify_changes(workspace: Path) -> str | None:
    """ツールのタイトル・注釈と画面が変更後の内容でない理由を返却する。全て変更後なら None。"""
    status = json.loads(_read(f"{SERVER_URL}/_admin/status"))
    spa = Path(status["plugin_root"]) / SPA_DIR
    # MCP のツールのタイトルと注釈が、設計書と一致する
    served, design = asyncio.run(_list_tools()), _design_tools()
    if served != design:
        names = sorted(name for name in served.keys() | design.keys() if served.get(name) != design.get(name))
        return f"タイトルか注釈が設計書と一致しないツールがある: {names}"
    # 画面の HTML が参照するファイルと、その中身が、稼働中のプラグインのビルドの出力と一致する
    url = next(row["url"] for row in status["previews"] if row["workspace"] == str(workspace))
    page = f"{SERVER_URL}/w/{url.rstrip('/').rpartition('/')[2]}/"
    assets = set(ASSET_PATTERN.findall(_read(page).decode("utf-8")))
    built = set(ASSET_PATTERN.findall((spa / "index.html").read_text(encoding="utf-8")))
    if not built or assets != built:
        return f"画面が参照するファイル {sorted(assets)} が、ビルドの出力 {sorted(built)} と一致しない"
    changed = sorted(name for name in built if _read(page + name) != (spa / name).read_bytes())
    if changed:
        return f"画面のファイルの中身が、ビルドの出力と一致しない: {changed}"
    return None


def load_work() -> reflection_restart.ReflectionWork:
    """この反映作業を返却する。"""
    return reflection_restart.ReflectionWork(pr_number=1146, name="常駐サーバーの再起動", folder=Path(__file__).resolve().parent, snapshot=None, restore=None, verify=verify_changes)
