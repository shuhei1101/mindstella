"""mcp_prompts.py（MCP サーバーの説明文の読み込みと、説明を付けたツールの作成）の単体テスト。"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from json_values import as_dict
from mindstella.server import mcp_prompts
from mindstella.server.mcp_prompts import ArgPrompt, InvalidMcpPromptError, McpPrompts, ToolPrompt

if TYPE_CHECKING:
    from collections.abc import Callable


class _Feedback(BaseModel):
    """件の中の入れ子の項目。"""

    status: str


class _Item(BaseModel):
    """件ごとの引数。"""

    id: str
    feedback: _Feedback | None = None


def _reply(items: list[_Item], note: str | None = None) -> str:
    """入れ子の項目を持つツールの処理。"""
    return f"{items[0].id}{note}"


def _compare(before: _Item, after: _Item) -> str:
    """同じ型の引数を 2 つ持つツールの処理。"""
    return before.id + after.id


def _texts(text: str) -> dict[str, object]:
    """日本語の本文と、注入しない言語の本文を持つ項目を返却する。"""
    return {"texts": [{"lang": "en", "text": "unused"}, {"lang": "ja", "text": text}]}


def _content() -> dict[str, object]:
    """入れ子の項目を持つ、説明文のファイルの中身を返却する。"""
    return {
        "id": "mcp/x",
        "lang": "ja",
        "instructions": _texts("案内"),
        "tools": {
            "reply": {
                **_texts("返信する"),
                "args": {"items": {**_texts("並び"), "properties": {"id": _texts("ID")}}, "note": _texts("補足")},
            },
            "status": _texts("状態"),
        },
    }


def _write(folder: Path, data: object) -> Path:
    """中身を YAML で書き込み、ファイルのパスを返却する。"""
    path = folder / "x.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def _arg(description: str, **properties: ArgPrompt) -> ArgPrompt:
    """引数の説明を作る。"""
    return ArgPrompt(description=description, properties=properties)


def _prompts(**args: ArgPrompt) -> McpPrompts:
    """ツール reply の説明だけを持つ説明文を作る。"""
    return McpPrompts(
        path=Path("/p/mcp/x.yaml"), instructions="案内", tools={"reply": ToolPrompt(description="返信する", args=args)}
    )


ANNOTATIONS = ToolAnnotations(read_only_hint=False, destructive_hint=True)
ITEM_ARG = _arg("並び", id=_arg("ID"), feedback=_arg("指定", status=_arg("状態")))


def test_load_mcp_prompts(tmp_path: Path) -> None:
    """lang の本文を、ツール・引数・入れ子の項目ごとに返却する（正常系）。"""
    # 準備
    path = _write(tmp_path, _content())
    # 実行
    result = mcp_prompts.load_mcp_prompts(path)
    # 検証
    assert result == McpPrompts(
        path=path,
        instructions="案内",
        tools={
            "reply": ToolPrompt(description="返信する", args={"items": _arg("並び", id=_arg("ID")), "note": _arg("補足")}),
            "status": ToolPrompt(description="状態", args={}),
        },
    )


def _without(key: str) -> dict[str, object]:
    """最上位のキーを除いた中身を返却する。"""
    return {name: value for name, value in _content().items() if name != key}


@pytest.mark.parametrize(
    ("make", "place"),
    [
        pytest.param(lambda: _without("lang"), "lang", id="lang_missing"),
        pytest.param(lambda: _without("instructions"), "instructions", id="instructions_missing"),
        pytest.param(lambda: _without("tools"), "tools", id="tools_missing"),
        pytest.param(lambda: {**_content(), "lang": "fr"}, "instructions", id="text_missing"),
        pytest.param(
            lambda: {**_content(), "tools": {"reply": {**_texts("返信する"), "args": {"note": {"texts": None}}}}},
            "reply.note",
            id="arg_text_missing",
        ),
        pytest.param(
            lambda: {**_content(), "tools": {"reply": {**_texts("返信する"), "args": {"note": _texts("  ")}}}},
            "reply.note",
            id="arg_text_blank",
        ),
        pytest.param(lambda: ["a"], "", id="not_mapping"),
    ],
)
def test_load_mcp_prompts_when_invalid(make: Callable[[], object], place: str, tmp_path: Path) -> None:
    """本文が無いか形式が違えば、ファイルと場所を示して断る（異常系）。"""
    # 準備
    path = _write(tmp_path, make())
    # 実行・検証
    with pytest.raises(InvalidMcpPromptError, match=rf"{re.escape(str(path))}: {re.escape(place)}"):
        mcp_prompts.load_mcp_prompts(path)


def test_load_mcp_prompts_when_syntax_error(tmp_path: Path) -> None:
    """YAML として読み込めなければ、ファイルを示して断る（異常系）。"""
    # 準備
    path = tmp_path / "x.yaml"
    path.write_text("tools: [\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(InvalidMcpPromptError, match=re.escape(str(path))):
        mcp_prompts.load_mcp_prompts(path)


def test_load_mcp_prompts_when_file_missing(tmp_path: Path) -> None:
    """ファイルが無ければ、ファイルを示して断る（異常系）。"""
    # 準備
    path = tmp_path / "x.yaml"
    # 実行・検証
    with pytest.raises(InvalidMcpPromptError, match=re.escape(str(path))):
        mcp_prompts.load_mcp_prompts(path)


def test_build_tool() -> None:
    """タイトル・注釈と、ツール・引数・入れ子の項目の説明を付け、入力のスキーマのほかの値を変えない（正常系）。"""
    # 準備
    prompts = _prompts(items=ITEM_ARG, note=_arg("補足"))
    # 実行
    tool = mcp_prompts.build_tool(
        _reply, name="reply", title="返信", annotations=ANNOTATIONS, prompts=prompts
    )
    # 検証
    assert (tool.name, tool.title, tool.description) == ("reply", "返信", "返信する")
    assert tool.annotations == ToolAnnotations(read_only_hint=False, destructive_hint=True)
    properties = as_dict(cast("object", tool.parameters["properties"]))
    defs = as_dict(cast("object", tool.parameters["$defs"]))
    assert as_dict(properties["items"])["description"] == "並び"
    assert as_dict(properties["items"])["type"] == "array"
    assert as_dict(properties["note"])["description"] == "補足"
    item = as_dict(as_dict(defs["_Item"])["properties"])
    assert [as_dict(item[key])["description"] for key in ("id", "feedback")] == ["ID", "指定"]
    assert as_dict(as_dict(as_dict(defs["_Feedback"])["properties"])["status"])["description"] == "状態"
    assert tool.parameters["required"] == ["items"]


@pytest.mark.parametrize(
    ("prompts", "missing"),
    [
        pytest.param(McpPrompts(path=Path("/p/mcp/x.yaml"), instructions="", tools={}), "reply", id="tool"),
        pytest.param(_prompts(items=ITEM_ARG), "reply.note", id="arg"),
        pytest.param(
            _prompts(items=_arg("並び", id=_arg("ID"), feedback=_arg("指定")), note=_arg("補足")),
            "reply.items.feedback.status",
            id="nested",
        ),
        pytest.param(_prompts(items=_arg("並び")), "reply.items.id・reply.items.feedback・reply.note", id="all"),
    ],
)
def test_build_tool_when_missing(prompts: McpPrompts, missing: str) -> None:
    """説明が不足すれば、ファイルと不足する項目を全て示して断る（異常系）。"""
    # 実行・検証
    with pytest.raises(InvalidMcpPromptError, match=rf"/p/mcp/x\.yaml: {re.escape(missing)} の説明がありません"):
        mcp_prompts.build_tool(_reply, name="reply", title="返信", annotations=ANNOTATIONS, prompts=prompts)


def test_build_tool_when_shared_type() -> None:
    """同じ型の引数が 2 つあっても、入れ子の項目の説明が同じなら作る（正常系）。"""
    # 準備
    prompts = _prompts(before=ITEM_ARG, after=ITEM_ARG)
    # 実行
    tool = mcp_prompts.build_tool(
        _compare, name="reply", title="返信", annotations=ANNOTATIONS, prompts=prompts
    )
    # 検証
    defs = as_dict(cast("object", tool.parameters["$defs"]))
    assert as_dict(as_dict(as_dict(defs["_Item"])["properties"])["id"])["description"] == "ID"


def test_build_tool_when_shared_type_conflicts() -> None:
    """同じ型の引数の入れ子の項目に異なる説明があれば、上書きせずに断る（異常系）。"""
    # 準備
    other = _arg("並び", id=_arg("別の ID"), feedback=_arg("指定", status=_arg("状態")))
    prompts = _prompts(before=ITEM_ARG, after=other)
    # 実行・検証
    with pytest.raises(InvalidMcpPromptError, match=r"reply\.after\.id"):
        mcp_prompts.build_tool(_compare, name="reply", title="返信", annotations=ANNOTATIONS, prompts=prompts)
