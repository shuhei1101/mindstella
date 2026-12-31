"""項目の文字列のタグを `{name}` にし、表記をそろえて重なるタグを除外する（v0.12.0 の移し替え）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeGuard

import yaml
from kinds import KINDS
from store import RECORD_DIR, dump_yaml, remove_files, write_temp
from tag_text import normalize_tag, tag_name


def migrate(root: Path) -> list[str]:
    """種類ごとの YAML の項目のタグを移し、変えたファイルの名前を種類の順に返却する（変えなければ空）。"""
    loaded: list[tuple[str, dict[str, object], list[object]]] = []
    # 全てのファイルを先に読み込み、構造の崩れたファイルがあれば何も書き込まない
    for spec in KINDS.values():
        relative = f"{RECORD_DIR}/{spec.file}"
        path = root / relative
        if not path.is_file():
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        items = data.get("items") if _is_dict(data) else None
        if not _is_dict(data) or not _is_list(items):
            raise ValueError(f"{relative} の形が崩れています")
        loaded.append((relative, data, items))
    changed: list[str] = []
    for relative, data, items in loaded:
        if not _convert_items(items):
            continue
        path = root / relative
        temp = write_temp(path, dump_yaml(data))
        try:
            os.replace(temp, path)
        except OSError:
            # 置き換えられなかった一時ファイルは残さず、元の失敗を再送信する
            remove_files([temp])
            raise
        changed.append(relative)
    return changed


def _convert_items(items: list[object]) -> bool:
    """項目の `tags` を移し、1 件でも変えたかを返却する（`updated`・`history` は変えない）。"""
    changed = False
    for item in items:
        tags = item.get("tags") if _is_dict(item) else None
        if not _is_dict(item) or not _is_list(tags):
            continue
        converted = _convert_tags(tags)
        if converted != tags:
            item["tags"] = converted
            changed = True
    return changed


def _convert_tags(tags: list[object]) -> list[object]:
    """文字列の要素を `{name}` にし、正規化した名前が前の要素と同じ要素を除外する。"""
    seen: set[str] = set()
    converted: list[object] = []
    for entry in tags:
        name = tag_name(entry)
        # 名前を取れない要素はそのまま残す
        if name is None:
            converted.append(entry)
            continue
        normalized = normalize_tag(name)
        if normalized in seen:
            continue
        seen.add(normalized)
        converted.append({"name": entry} if isinstance(entry, str) else entry)
    return converted


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
