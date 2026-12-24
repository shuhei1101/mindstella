"""結合テストが記録を project-index の `write_docs` と同じ記載方法で書き換え、変更の検知に変更履歴を追加させる関数。

ID は `next_id` で取り、種類ごとの YAML と本文のファイルを一時ファイルに書き込んで置き換える。書き換えは
MindStella のセッションの応答の途中として行い、変更の検知が `ai` の変更として記録するまで待つ
（`McpServer.write_as_ai`）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from json_values import as_dict, as_dicts, as_list, as_str, is_dict
from workspace_fixtures import KIND_FILES, McpServer, ToolResult

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# 項目に引き渡すと本文のファイルに書き込む、本文の原文のキー → 本文のファイルの拡張子
BODY_KEYS = {"body_markdown": ".mark.md", "body_html": ".html"}


def server_of(call_tool: Callable[..., ToolResult]) -> McpServer:
    """fixture `call_tool`（`McpServer.call`）から、ツールを呼ぶ常駐サーバーを返却する。"""
    server = getattr(call_tool, "__self__", None)
    assert isinstance(server, McpServer), "call_tool は McpServer.call を渡してください"
    return server


def write_items(
    call_tool: Callable[..., ToolResult],
    workspace: str,
    *,
    add: Sequence[tuple[str, Mapping[str, object]]] = (),
    update: Mapping[str, Mapping[str, object]] | None = None,
    remove: Sequence[str] = (),
) -> list[str]:
    """項目を追加する・修正する・削除する書き換えを 1 回で書き込み、変更の検知が記録し終えるまで待って、追加した項目の ID を返却する。

    add は (種類, 項目) の並び、update は ID → 重ねるキー、remove は削除する ID の並び。項目の
    `body_markdown`・`body_html` は直下の `docs/{ID}.mark.md`・`docs/{ID}.html` に書き込み、項目の `body` にそのパスを入れる。
    """
    new_ids = [_next_id(call_tool, workspace, kind) for kind, _ in add]

    def _change(records: Path) -> None:
        files: dict[str, list[dict[str, object]]] = {}
        texts: dict[Path, str | None] = {}

        def _items(item_id: str) -> list[dict[str, object]]:
            """ID の種類の YAML の items を、1 回だけ読み込んで返却する。"""
            name = KIND_FILES[item_id[0]]
            if name not in files:
                path = records / name
                loaded: object = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else None
                items = loaded.get("items") if is_dict(loaded) else None
                files[name] = [] if items is None else [item for item in as_dicts(items)]
            return files[name]

        # 追加する: 取った ID を付けて末尾に並べる
        for item_id, (_kind, item) in zip(new_ids, add, strict=True):
            _items(item_id).append(_with_body({"id": item_id, **item}, records, texts))
        # 修正する: 引き渡したキーを重ねる
        for item_id, changes in (update or {}).items():
            items = _items(item_id)
            index = next(index for index, item in enumerate(items) if item["id"] == item_id)
            items[index] = _with_body({**items[index], **changes}, records, texts)
        # 削除する: 項目と本文のファイルを削除する
        for item_id in remove:
            items = _items(item_id)
            removed = next(item for item in items if item["id"] == item_id)
            items.remove(removed)
            if "body" in removed:
                texts[records / as_str(removed["body"])] = None
        for name, items in files.items():
            texts[records / name] = yaml.safe_dump(
                {"items": items}, allow_unicode=True, sort_keys=False
            )
        # 本文を先に、種類ごとの YAML を後に置き換える（write_docs と同じく 1 ファイルずつ置き換える）
        for path, text in sorted(texts.items(), key=lambda entry: entry[0].suffix == ".yaml"):
            _replace(path, text)

    server_of(call_tool).write_as_ai(Path(workspace), _change)
    return new_ids


def write_tool(call_tool: Callable[..., ToolResult], name: str, **arguments: object) -> ToolResult:
    """`add`・`update`・`remove` を記録の書き換え（write_items）にし、それ以外はツールを呼んで結果を返却する。

    `add` は `kind`・`item`、`update` は `id`・`item`、`remove` は `id` を受け、結果の `data` に `{"id": 項目の ID}` を入れる。
    """
    workspace = as_str(arguments["workspace"])
    # 項目を追加する: next_id で取った ID を返却する
    if name == "add":
        item_id = write_items(call_tool, workspace, add=[(as_str(arguments["kind"]), as_dict(arguments["item"]))])[0]
    # 項目を修正する
    elif name == "update":
        write_items(call_tool, workspace, update={as_str(arguments["id"]): as_dict(arguments["item"])})
        item_id = arguments["id"]
    # 項目を削除する
    elif name == "remove":
        write_items(call_tool, workspace, remove=[as_str(arguments["id"])])
        item_id = arguments["id"]
    # それ以外: ツールを呼ぶ
    else:
        return call_tool(name, **arguments)
    data = {"id": item_id}
    return ToolResult(is_error=False, text=json.dumps(data, ensure_ascii=False), data=data)


def call_or_write(call_tool: Callable[..., ToolResult], name: str, **arguments: object) -> dict[str, object]:
    """write_tool を呼び、エラーならテストを止めて結果の `data` を返却する。"""
    result = write_tool(call_tool, name, **arguments)
    assert result.is_error is False, result.text
    assert result.data is not None
    return result.data


def _next_id(call_tool: Callable[..., ToolResult], workspace: str, kind: str) -> str:
    """`next_id` で種類の次の ID を 1 つ取る。"""
    result = call_tool("next_id", workspace=workspace, kind=kind)
    assert not result.is_error, result.text
    assert result.data is not None
    return str(as_list(result.data["ids"])[0])


def _with_body(item: dict[str, object], records: Path, texts: dict[Path, str | None]) -> dict[str, object]:
    """本文の原文のキーを除外して本文のファイルに書き込む分へ回し、`body` に本文のパスを入れた項目を返却する。"""
    result = dict(item)
    for key, suffix in BODY_KEYS.items():
        text = result.pop(key, None)
        # 本文の原文を引き渡していない: 本文はそのまま
        if text is None:
            continue
        text = as_str(text)
        body = f"../docs/{result['id']}{suffix}"
        result["body"] = body
        texts[records / body] = text
    return result


def _replace(path: Path, text: str | None) -> None:
    """一時ファイルに書き込んで置き換える（None はファイルを削除する）。"""
    if text is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)
