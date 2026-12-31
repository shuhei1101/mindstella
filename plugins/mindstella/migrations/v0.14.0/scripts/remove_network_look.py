"""設定の表示の既定から、削除したネットワークの確認した目の既定を削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 書き換える設定（ワークスペースの直下からの相対パス）
CONFIG_FILE = ".mindstella/config.yaml"

# `display` から削除するキー
REMOVED_KEY = "network_look"


def migrate(root: Path) -> list[str]:
    """`config.yaml` の `display` から `network_look` を削除し、空になった `display` も削除して、変えたファイルを返却する。"""
    path = root / CONFIG_FILE
    # 設定を持たないワークスペースは何も変えない
    if not path.is_file():
        return []
    config = _load(path)
    if not _is_dict(config):
        return []
    display = config.get("display")
    # 削除するキーを持たない（移し替え済み・display を持たない）ときは書き込まない
    if not _is_dict(display) or REMOVED_KEY not in display:
        return []
    kept_display = {key: value for key, value in display.items() if key != REMOVED_KEY}
    # display が空になったら display ごと削除し、ほかのキーの並びは保つ
    if kept_display:
        new_config = {key: (kept_display if key == "display" else value) for key, value in config.items()}
    else:
        new_config = {key: value for key, value in config.items() if key != "display"}
    _replace(path, yaml.safe_dump(new_config, allow_unicode=True, sort_keys=False))
    return [CONFIG_FILE]


def _load(path: Path) -> object:
    """YAML を読み込む。読み込めなければ RuntimeError を送信する。"""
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


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。読み込んだ値の値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)
