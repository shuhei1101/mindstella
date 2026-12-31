"""MCP サーバーの説明文のファイルを読み込み、ツールの登録に使用する。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from mindstella.shared.plugin_paths import PROMPTS_DIR

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from mcp.server.mcpserver.tools import Tool

# MCP サーバー mindstella の instructions と、ツール・引数の説明のファイル
MCP_PROMPT_FILE = PROMPTS_DIR / "mcp" / "mindstella.yaml"


class InvalidMcpPromptError(ValueError):
    """説明文のファイルを読み込めないか、登録するツール・引数・入れ子の項目の説明が無い。"""


@dataclass(frozen=True)
class ArgPrompt:
    """引数か、入れ子の項目 1 つの説明。"""

    description: str
    # 項目の名前 → 項目の説明（オブジェクトか、オブジェクトの配列の場合のみ）
    properties: Mapping[str, ArgPrompt]


@dataclass(frozen=True)
class ToolPrompt:
    """ツール 1 つの説明。"""

    description: str
    # 引数の名前 → 引数の説明
    args: Mapping[str, ArgPrompt]


@dataclass(frozen=True)
class McpPrompts:
    """MCP サーバー 1 つの説明文。"""

    # 読み込んだファイル（誤りの文に示す）
    path: Path
    instructions: str
    # ツールの名前 → ツールの説明
    tools: Mapping[str, ToolPrompt]


def load_mcp_prompts(path: Path) -> McpPrompts:
    """説明文のファイルを読み込み、`lang` の本文を返却する。誤りがあれば、ファイルのパスと理由を持つ InvalidMcpPromptError。"""
    raise NotImplementedError


def build_tool(fn: Callable[..., object], *, name: str, prompts: McpPrompts) -> Tool:
    """関数から、説明文のファイルの説明を付けたツールを作る。説明が不足する場合は、不足する項目の名前を持つ InvalidMcpPromptError。"""
    raise NotImplementedError
