"""検討事項・タスクの参照のキー（`depends_on`・`parent`・`for`）を、種類つきの `related` へ移す（v0.13.0 の移し替え）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeGuard

import yaml
from kinds import KINDS
from store import RECORD_DIR, dump_yaml, remove_files, write_temp

# related へ移す参照のキー（並びは related に並べる順）
_REF_KEYS = ("depends_on", "parent", "for")

# 元の related の ID の文字列に付ける種類
_SEE_ALSO = "see_also"


def migrate(root: Path) -> list[str]:
    """種類ごとの YAML の項目の参照のキーを related へ移し、変えたファイルを種類の順に返却する（変えなければ空）。"""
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
        converted = [_convert(item) for item in items]
        if converted == items:
            continue
        path = root / relative
        temp = write_temp(path, dump_yaml({**data, "items": converted}))
        try:
            os.replace(temp, path)
        except OSError:
            # 置き換えられなかった一時ファイルは残さず、元の失敗を再送信する
            remove_files([temp])
            raise
        changed.append(relative)
    return changed


def _convert(item: object) -> object:
    """1 項目の参照のキーを related へ移した新規の項目を返却する（`updated`・`history` は変えない）。"""
    if not _is_dict(item):
        return item
    old_related = item.get("related")
    if not any(key in item for key in _REF_KEYS) and not (
        _is_list(old_related) and any(isinstance(entry, str) for entry in old_related)
    ):
        return item
    entries: list[object] = []
    for key in _REF_KEYS:
        value = item.get(key)
        targets = [value] if isinstance(value, str) else value if _is_list(value) else []
        entries.extend({"to": target, "type": key} for target in targets if isinstance(target, str))
    for entry in old_related if _is_list(old_related) else []:
        entries.append({"to": entry, "type": _SEE_ALSO} if isinstance(entry, str) else entry)
    # 同じ to・type の組は最初の 1 件だけ残す
    unique: list[object] = []
    for entry in entries:
        if entry not in unique:
            unique.append(entry)
    converted = {key: value for key, value in item.items() if key not in _REF_KEYS}
    if unique:
        converted["related"] = unique
    else:
        converted.pop("related", None)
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
