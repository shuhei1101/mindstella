"""ワークスペースのお気に入り（`favorites.yaml`）の読み取りと、登録・解除の検証と書き込み。"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from mindstella.features.comments.comments import read_validated
from mindstella.shared.errors import SettingsInvalidError
from mindstella.shared.kinds import records_root
from mindstella.shared.store import (
    as_dict,
    as_dicts,
    dump_yaml,
    find_item,
    load_workspace,
    now_utc,
    remove_files,
    write_failed,
    write_temp,
)

if TYPE_CHECKING:
    from pathlib import Path

# お気に入りを持つファイルの名前（`records_root` の下。無ければお気に入り 0 件）
FAVORITES_FILE = "favorites.yaml"

# お気に入りのファイルの JSON Schema（`schemas/` の下）
FAVORITES_SCHEMA = "favorites.schema.json"

# 画面からの登録・解除の要求の本文が持てるキー
PREVIEW_BODY_KEYS = ("id", "favorite")


def load_favorites(root: Path) -> list[str]:
    """`favorites.yaml` の `items` の `id` を並びの順に返却する（無ければ空。記録に無い ID もそのまま返却する）。"""
    return [str(row["id"]) for row in _load_rows(root)]


def set_favorite(root: Path, *, item_id: str, favorite: bool) -> dict[str, object]:
    """項目をお気に入りに登録・解除し、書き込んだ後の並びと書き換えたかを返却する。"""
    # 記録を読み込む（ワークスペースでなければ WorkspaceNotFoundError）
    workspace = load_workspace(root)
    rows = _load_rows(root)
    ids = [row["id"] for row in rows]
    # 登録
    if favorite:
        # 登録済み: 書き込まずに今の並びを返却する
        if item_id in ids:
            return {"favorites": ids, "changed": False}
        # 記録に無い ID は登録しない（ItemNotFoundError）
        find_item(workspace, item_id)
        rows = [*rows, {"id": item_id, "added": now_utc()}]
    # 解除
    else:
        # 未登録: 書き込まずに今の並びを返却する
        if item_id not in ids:
            return {"favorites": ids, "changed": False}
        # 記録に無い ID（削除した項目）の行も除く
        rows = [row for row in rows if row["id"] != item_id]
    _write_rows(root, rows)
    return {"favorites": [row["id"] for row in rows], "changed": True}


def set_favorite_from_preview(root: Path, body: dict[str, object]) -> dict[str, object]:
    """画面からの要求の本文を確認して `set_favorite` を呼び、`favorites` だけを返却する。"""
    lines = [f"{key}: 知らないキーです" for key in body if key not in PREVIEW_BODY_KEYS]
    item_id = body.get("id")
    # ID が文字列でないか空
    if not isinstance(item_id, str) or not item_id:
        lines.append("id: 項目の ID を渡してください")
    favorite = body.get("favorite")
    # 真偽値でない（"yes" や 1 も受け付けない）
    if not isinstance(favorite, bool):
        lines.append("favorite: true か false を渡してください")
    # 合わないキーがあれば何も書き込まない
    if lines:
        raise SettingsInvalidError("、".join(lines))
    result = set_favorite(root, item_id=str(item_id), favorite=bool(favorite))
    return {"favorites": result["favorites"]}


def _load_rows(root: Path) -> list[dict[str, object]]:
    """`favorites.yaml` をスキーマと突き合わせて行の並びを返却する（無ければ空）。"""
    value = read_validated(records_root(root) / FAVORITES_FILE, FAVORITES_SCHEMA)
    # ファイルが無い: お気に入り 0 件
    if value is None:
        return []
    return as_dicts(as_dict(value)["items"])


def _write_rows(root: Path, rows: list[dict[str, object]]) -> None:
    """`favorites.yaml` を一時ファイルに書き込んでから置き換える。"""
    path = records_root(root) / FAVORITES_FILE
    try:
        temp = write_temp(path, dump_yaml({"items": rows}))
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった: 書き込んだ一時ファイルを残さない
        remove_files([temp])
        raise write_failed(path, error) from error
