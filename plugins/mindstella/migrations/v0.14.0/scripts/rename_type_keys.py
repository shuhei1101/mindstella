"""タスク・資料の項目のキー `kind` を `task_type`・`doc_type` へ改名する（v0.14.0 の移し替え）。

変更履歴の `before` と保存待ちの編集の同じキーも改名する。
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import yaml
from store import is_dict, is_list

# ワークスペースの直下の記録のフォルダ
RECORD_DIR = ".mindstella"

# ID の頭の文字 → 種類ごとの YAML のファイル名と改名した後のキー
RENAMED_KEYS = {"T": ("tasks.yaml", "task_type"), "A": ("docs.yaml", "doc_type")}

# 改名する前のキー
_OLD_KEY = "kind"

# 項目の履歴と保存待ちの編集のファイル名
_HISTORY_FILE = "history.yaml"
_EDITS_FILE = "edits.yaml"

# 保存待ちの編集の `item-add` の `key`（種類の名前）→ ID の頭の文字
_ADD_KEY_PREFIX = {"tasks": "T", "docs": "A"}

# 追加する項目の仮の ID の頭
_NEW_TARGET_PREFIX = "new-"


def migrate(root: Path) -> list[str]:
    """項目・変更履歴・保存待ちの編集のキー `kind` を改名して、変えたファイルを返却する。"""
    records = root / RECORD_DIR
    names = [*(file for file, _ in RENAMED_KEYS.values()), _HISTORY_FILE, _EDITS_FILE]
    # 全てを読み込み終えてから書き込む（どれかが解析できなければ、どれも書き換えない）
    loaded = {name: _load(records / name) for name in names if (records / name).is_file()}
    renamed: dict[str, dict[str, object]] = {}
    for file, new_key in RENAMED_KEYS.values():
        data = _rename_items(loaded.get(file), new_key)
        if data is not None:
            renamed[file] = data
    history = _rename_history(loaded.get(_HISTORY_FILE))
    if history is not None:
        renamed[_HISTORY_FILE] = history
    edits = _rename_edits(loaded.get(_EDITS_FILE))
    if edits is not None:
        renamed[_EDITS_FILE] = edits
    changed = [name for name in names if name in renamed]
    for name in changed:
        _replace(records / name, yaml.safe_dump(renamed[name], allow_unicode=True, sort_keys=False))
    return [f"{RECORD_DIR}/{name}" for name in changed]


def _renamed(row: dict[str, object], new_key: str) -> dict[str, object]:
    """`kind` を同じ位置で `new_key` にした辞書を返却する。"""
    return {(new_key if key == _OLD_KEY else key): value for key, value in row.items()}


def _rename_items(data: object, new_key: str) -> dict[str, object] | None:
    """`items` の項目の `kind` を改名した記録を返却する。改名する項目が無ければ None を返却する。"""
    items = data.get("items") if is_dict(data) else None
    # 項目の並びを持たない: 変えない
    if not is_dict(data) or not is_list(items):
        return None
    # `kind` を持つ項目が無い: 変えない
    if not any(is_dict(item) and _OLD_KEY in item for item in items):
        return None
    return {
        **data,
        "items": [_renamed(item, new_key) if is_dict(item) else item for item in items],
    }


def _rename_history(data: object) -> dict[str, object] | None:
    """タスク・資料の行の `history[].before` の `kind` を改名した履歴を返却する。改名が無ければ None を返却する。"""
    lines = data.get("items") if is_dict(data) else None
    # 行の辞書を持たない: 変えない
    if not is_dict(data) or not is_dict(lines):
        return None
    changed = False
    rows: dict[str, object] = {}
    for item_id, row in lines.items():
        rows[item_id] = row
        renamed = RENAMED_KEYS.get(item_id[:1])
        history = row.get("history") if is_dict(row) else None
        # タスク・資料でない行・変更履歴を持たない行はそのまま残す
        if renamed is None or not is_dict(row) or not is_list(history):
            continue
        entries: list[object] = []
        for entry in history:
            before = entry.get("before") if is_dict(entry) else None
            # 変更前の値に `kind` を持つ: 改名する
            if is_dict(entry) and is_dict(before) and _OLD_KEY in before:
                entries.append({**entry, "before": _renamed(before, renamed[1])})
                changed = True
            else:
                entries.append(entry)
        rows[item_id] = {**row, "history": entries}
    if not changed:
        return None
    return {**data, "items": rows}


def _target_prefix(target: object, added: dict[str, str]) -> str | None:
    """編集の対象の ID の頭の文字を返却する。仮の ID は同じ対象の `item-add` の種類から求める。"""
    if not isinstance(target, str):
        return None
    # 追加する項目の仮の ID: `item-add` の種類から求める
    if target.startswith(_NEW_TARGET_PREFIX):
        return added.get(target)
    return target[:1]


def _rename_edits(data: object) -> dict[str, object] | None:
    """保存待ちの編集の `kind` を改名した編集を返却する。改名が無ければ None を返却する。"""
    edits = data.get("items") if is_dict(data) else None
    # 編集の並びを持たない: 変えない
    if not is_dict(data) or not is_list(edits):
        return None
    # 仮の ID → 追加する項目の ID の頭の文字
    added: dict[str, str] = {}
    for edit in edits:
        if not is_dict(edit) or edit.get("op") != "item-add":
            continue
        target, key = edit.get("target"), edit.get("key")
        if isinstance(target, str) and isinstance(key, str) and key in _ADD_KEY_PREFIX:
            added[target] = _ADD_KEY_PREFIX[key]
    changed = False
    renamed_edits: list[object] = []
    for edit in edits:
        renamed_edit = _rename_edit(edit, added)
        changed = changed or renamed_edit is not edit
        renamed_edits.append(renamed_edit)
    if not changed:
        return None
    return {**data, "items": renamed_edits}


def _rename_edit(edit: object, added: dict[str, str]) -> object:
    """編集 1 件の `kind` を改名して返却する。改名しなければ同じオブジェクトを返却する。"""
    if not is_dict(edit):
        return edit
    op = edit.get("op")
    # 項目のキー `kind` の書き換え: 対象がタスク・資料なら `key` を改名する
    if op == "set" and edit.get("key") == _OLD_KEY:
        renamed = RENAMED_KEYS.get(_target_prefix(edit.get("target"), added) or "")
        return edit if renamed is None else {**edit, "key": renamed[1]}
    # タスク・資料の追加: 追加する値の `kind` を改名する
    key = edit.get("key")
    if op == "item-add" and isinstance(key, str) and key in _ADD_KEY_PREFIX:
        value = edit.get("value")
        if is_dict(value) and _OLD_KEY in value:
            new_key = RENAMED_KEYS[_ADD_KEY_PREFIX[key]][1]
            return {**edit, "value": _renamed(value, new_key)}
    return edit


def _load(path: Path) -> object:
    """YAML を読み込む。解析できなければ RuntimeError を送出する。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として解析できません") from error


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
