"""設定と保存待ちの編集から、廃止した文字起こし後の挙動を削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 書き換える設定（ワークスペースの直下からの相対パス）
SETTINGS_FILE = ".mindstella/config.yaml"

# 書き換える保存待ちの編集（ワークスペースの直下からの相対パス）
EDITS_FILE = ".mindstella/edits.yaml"

# `REMOVED_KEY` を持つ設定のキーと、対象にする編集の `key`
SETTING_KEY = "transcription"

# `transcription` から削除するキー
REMOVED_KEY = "action"


def migrate(root: Path) -> list[str]:
    """設定の `transcription` と保存待ちの編集の値から `action` を削除し、変えたファイルを返却する。"""
    # どちらかが解析できないときにもう一方だけを書き換えないよう、先に全て読み込む
    loaded = {name: _load(root / name) for name in (SETTINGS_FILE, EDITS_FILE) if (root / name).is_file()}
    rewritten = {
        SETTINGS_FILE: _without_setting_action(loaded.get(SETTINGS_FILE)),
        EDITS_FILE: _without_edit_action(loaded.get(EDITS_FILE)),
    }
    changed: list[str] = []
    for name, data in rewritten.items():
        # `action` を持たないファイル（無いファイルを含む）は書き込まない
        if data is None:
            continue
        _replace(root / name, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        changed.append(name)
    return changed


def _without_setting_action(settings: object) -> dict[object, object] | None:
    """`transcription` から `action` を削除した設定を返却する。変わらなければ None を返却する。"""
    if not _is_object_dict(settings) or not _has_action(settings.get(SETTING_KEY)):
        return None
    transcription = _without_action(settings[SETTING_KEY])
    # 空になった `transcription` はキーごと削除し、ほかのキーの並びは保つ
    if transcription is None:
        return {key: value for key, value in settings.items() if key != SETTING_KEY}
    return {**settings, SETTING_KEY: transcription}


def _without_edit_action(edits: object) -> dict[object, object] | None:
    """`transcription` の編集の値から `action` を削除した保存待ちの編集を返却する。変わらなければ None を返却する。"""
    if not _is_object_dict(edits):
        return None
    items = edits.get("items")
    if not _is_object_list(items) or not any(_is_target(item) for item in items):
        return None
    kept: list[object] = []
    for item in items:
        # `action` を持つ `transcription` の編集でなければ、そのまま残す
        if not _is_target(item):
            kept.append(item)
            continue
        value, before = _without_action(item.get("value")), _without_action(item.get("before"))
        # 変える前と同じ値になった編集は、保存しても何も変わらないため削除する
        if value != before:
            kept.append({**item, "value": value, "before": before})
    return {**edits, "items": kept}


def _is_target(item: object) -> TypeGuard[dict[object, object]]:
    """`value` か `before` に `action` を持つ、`transcription` の設定の編集か。"""
    return (
        _is_object_dict(item)
        and item.get("op") == "setting"
        and item.get("key") == SETTING_KEY
        and (_has_action(item.get("value")) or _has_action(item.get("before")))
    )


def _has_action(value: object) -> bool:
    """値が `action` を持つオブジェクトか。"""
    return _is_object_dict(value) and REMOVED_KEY in value


def _without_action(value: object) -> object:
    """オブジェクトから `action` を削除して返却する。空になったら None、`action` を持たなければ元の値を返却する。"""
    if not _is_object_dict(value) or REMOVED_KEY not in value:
        return value
    return {key: one for key, one in value.items() if key != REMOVED_KEY} or None


def _load(path: Path) -> object:
    """YAML を読み込む。読み込めなければ RuntimeError を送出する。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として読めません") from error


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_object_list(value: object) -> TypeGuard[list[object]]:
    """値がリストか。要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
