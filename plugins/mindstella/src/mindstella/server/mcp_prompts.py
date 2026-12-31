"""MCP サーバーの説明文のファイルを読み込み、ツールの登録に使用する。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import yaml
from mcp.server.mcpserver.tools import Tool

from mindstella.shared.plugin_paths import PROMPTS_DIR
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    from mcp.types import ToolAnnotations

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
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        msg = f"{path}: YAML として読み込めません: {error}"
        raise InvalidMcpPromptError(msg) from error
    if not is_dict(data):
        msg = f"{path}: マッピングではありません"
        raise InvalidMcpPromptError(msg)
    lang = data.get("lang")
    if not isinstance(lang, str):
        msg = f"{path}: lang が無いか、文字列ではありません"
        raise InvalidMcpPromptError(msg)
    reader = _PromptReader(path=path, lang=lang)
    return McpPrompts(
        path=path,
        instructions=reader.text(data.get("instructions"), "instructions"),
        tools={
            name: ToolPrompt(description=reader.text(node, name), args=reader.args(node, "args", name))
            for name, node in reader.mapping(data.get("tools"), "tools").items()
        },
    )


@dataclass(frozen=True)
class _PromptReader:
    """説明文のファイルの項目を、`lang` の本文に絞って読み込む。"""

    path: Path
    lang: str

    def mapping(self, node: object, place: str) -> dict[str, object]:
        """マッピングを返却する。"""
        if not is_dict(node):
            msg = f"{self.path}: {place} が無いか、マッピングではありません"
            raise InvalidMcpPromptError(msg)
        return node

    def text(self, node: object, place: str) -> str:
        """項目の `texts` から、`lang` の本文を返却する。"""
        texts = node.get("texts") if is_dict(node) else None
        for entry in texts if is_list(texts) else []:
            body = entry.get("text") if is_dict(entry) and entry.get("lang") == self.lang else None
            if isinstance(body, str) and body.strip():
                return body
        msg = f"{self.path}: {place} に {self.lang} の本文がありません"
        raise InvalidMcpPromptError(msg)

    def args(self, node: object, key: str, place: str) -> dict[str, ArgPrompt]:
        """項目の `key` にある引数か入れ子の項目の説明を返却する。`key` が無ければ空。"""
        children = node.get(key) if is_dict(node) else None
        if children is None:
            return {}
        return {
            name: ArgPrompt(
                description=self.text(child, f"{place}.{name}"),
                properties=self.args(child, "properties", f"{place}.{name}"),
            )
            for name, child in self.mapping(children, f"{place}.{key}").items()
        }


def build_tool(
    fn: Callable[..., object], *, name: str, title: str, annotations: ToolAnnotations, prompts: McpPrompts
) -> Tool:
    """関数から、タイトル・注釈と、説明文のファイルの説明を付けたツールを作る。説明が不足する場合は、不足する項目の名前を持つ InvalidMcpPromptError。"""
    prompt = prompts.tools.get(name)
    if prompt is None:
        raise _missing(prompts, [name])
    tool = Tool.from_function(
        fn, name=name, title=title, description=prompt.description, annotations=annotations
    )
    parameters = cast("dict[str, object]", tool.parameters)
    describer = _SchemaDescriber(path=prompts.path, defs=_child(parameters, "$defs"), missing=[])
    describer.describe(parameters, prompt.args, name)
    if describer.missing:
        raise _missing(prompts, describer.missing)
    return tool


def _missing(prompts: McpPrompts, places: list[str]) -> InvalidMcpPromptError:
    """説明が無い項目の例外を作る。"""
    return InvalidMcpPromptError(f"{prompts.path}: {'・'.join(places)} の説明がありません")


def _child(schema: dict[str, object], key: str) -> dict[str, object]:
    """スキーマの `key` のマッピングを返却する。無ければ空。"""
    value = schema.get(key)
    return value if is_dict(value) else {}


@dataclass(frozen=True)
class _SchemaDescriber:
    """入力のスキーマの項目に説明を付け、説明が無い項目を集める。"""

    path: Path
    # 入力のスキーマの `$defs`
    defs: dict[str, object]
    # 説明が無い項目の場所
    missing: list[str]

    def describe(self, schema: dict[str, object], prompts: Mapping[str, ArgPrompt], place: str) -> None:
        """スキーマの `properties` の項目と、項目が指す入れ子の型の項目に説明を付ける。"""
        for name, value in _child(schema, "properties").items():
            here = f"{place}.{name}"
            prompt = prompts.get(name)
            if not is_dict(value):
                continue
            # 説明が無い: 入れ子の項目は確認せずに、次の項目へ進む
            if prompt is None:
                self.missing.append(here)
                continue
            # 同じ型を別の引数が指し、異なる説明を付けている: どちらかが上書きされるため断る
            if value.get("description", prompt.description) != prompt.description:
                msg = f"{self.path}: {here} の説明が、同じ型を使用する別の引数の説明と異なります"
                raise InvalidMcpPromptError(msg)
            value["description"] = prompt.description
            for nested in self._nested(value):
                self.describe(nested, prompt.properties, here)

    def _nested(self, schema: dict[str, object]) -> Iterator[dict[str, object]]:
        """項目の型・配列の要素の型・複数の型のうち、`$defs` を指す型のスキーマを返却する。"""
        options = schema.get("anyOf")
        for part in (schema, _child(schema, "items"), *(options if is_list(options) else [])):
            reference = part.get("$ref") if is_dict(part) else None
            if isinstance(reference, str):
                yield _child(self.defs, reference.removeprefix("#/$defs/"))
