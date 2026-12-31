"""設定から、削除したプレビューの配信の設定 `preview` を削除する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TypeGuard

import yaml

# 書き換える設定（ワークスペースの直下からの相対パス）
CONFIG_FILE = ".mindstella/config.yaml"

# 設定から削除するキー
REMOVED_KEY = "preview"


def migrate(root: Path) -> list[str]:
    """`config.yaml` から `preview` を削除して、変えたファイルを返却する。"""
    path = root / CONFIG_FILE
    # 設定を持たないワークスペースは何も変えない
    if not path.is_file():
        return []
    config = _load(path)
    # 削除するキーを持たない（移し替え済み）ときは書き込まない
    if not _is_object_dict(config) or REMOVED_KEY not in config:
        return []
    # ほかのキーの並びは保つ
    new_config = {key: value for key, value in config.items() if key != REMOVED_KEY}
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


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)
