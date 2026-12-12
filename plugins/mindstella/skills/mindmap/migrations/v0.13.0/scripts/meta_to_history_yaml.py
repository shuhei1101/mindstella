"""項目の作成日時・更新日時・編集した人・通し番号・変更履歴を、値を変えずに `history.yaml` へ移す（v0.13.0 の移し替え）。"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeGuard

import yaml
from kinds import HISTORY_FILE, KINDS
from store import RECORD_DIR, dump_yaml, remove_files, write_temp

# history.yaml へ移すキー
_META_KEYS = ("created", "updated", "updated_by", "seq", "added_seq", "history", "history_dropped_seq")


def migrate(root: Path) -> list[str]:
    """種類ごとの YAML の項目の履歴のキーを history.yaml へ移し、書き込んだファイルを返却する（変えなければ空）。"""
    history_relative = f"{RECORD_DIR}/{HISTORY_FILE}"
    history_path = root / history_relative
    rows = _read_rows(history_path)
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
    targets: list[tuple[str, str]] = []
    for relative, data, items in loaded:
        kept: list[object] = []
        moved = False
        for item in items:
            item_id = item.get("id") if _is_dict(item) else None
            if not _is_dict(item) or not isinstance(item_id, str):
                kept.append(item)
                continue
            meta = {key: item[key] for key in _META_KEYS if key in item}
            if not meta:
                kept.append(item)
                continue
            # 行が既にキーを持てば上書きしない
            existing = rows.get(item_id)
            rows[item_id] = {**meta, **(existing if _is_dict(existing) else {})}
            kept.append({key: value for key, value in item.items() if key not in _META_KEYS})
            moved = True
        if moved:
            targets.append((relative, dump_yaml({**data, "items": kept})))
    if not targets:
        return []
    # history.yaml を先に、変えた種類の YAML をその後に置き換える
    targets.insert(0, (history_relative, dump_yaml({"items": rows})))
    for relative, text in targets:
        path = root / relative
        temp = write_temp(path, text)
        try:
            os.replace(temp, path)
        except OSError:
            remove_files([temp])
            raise
    return [relative for relative, _ in targets]


def _read_rows(path: Path) -> dict[str, object]:
    """`history.yaml` の items を読み込む（無ければ空）。"""
    if not path.is_file():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not _is_dict(value):
        raise ValueError(f"{RECORD_DIR}/{HISTORY_FILE} の形が崩れています")
    rows = value.get("items")
    if not _is_dict(rows):
        raise ValueError(f"{RECORD_DIR}/{HISTORY_FILE} の形が崩れています")
    return rows


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。読み込んだ値の要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
