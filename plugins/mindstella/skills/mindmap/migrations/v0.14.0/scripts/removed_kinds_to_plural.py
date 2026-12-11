"""書き換えのまとまりの削除した項目の種類を単数形から複数形へ書き換える（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

# 書き換えるファイル（ワークスペースの直下からの相対パス）
CHANGES_FILE = ".mindstella/changes.yaml"

# 前のバージョンの単数形の種類 → 複数形の種類（`research` は変わらないため持たない）
PLURAL_KINDS = {
    "decision": "decisions",
    "task": "tasks",
    "doc": "docs",
    "term": "terms",
    "note": "notes",
    "log": "logs",
}


def migrate(root: Path) -> list[str]:
    """`changes.yaml` の削除した項目の単数形の種類を複数形にして、変えたファイルを返却する。"""
    path = root / CHANGES_FILE
    # 書き換えのまとまりが無い: 変えない（作らない）
    if not path.is_file():
        return []
    changes = _load(path)
    # オブジェクトでない: 変えない
    if not isinstance(changes, dict):
        return []
    containers: list[Any] = [changes.get("pending")]
    sets = changes.get("sets")
    # まとめた変更ごとの削除した項目も書き換える
    if isinstance(sets, list):
        containers.extend(sets)
    changed = [_to_plural(container) for container in containers if isinstance(container, dict)]
    if not any(changed):
        return []
    _replace(path, yaml.safe_dump(changes, allow_unicode=True, sort_keys=False))
    return [CHANGES_FILE]


def _to_plural(container: dict[str, Any]) -> bool:
    """`removed` の要素の単数形の `kind` をその場で複数形にする。書き換えたら True を返却する。"""
    removed = container.get("removed")
    # 削除した項目を持たない: 変えない
    if not isinstance(removed, list):
        return False
    changed = False
    for row in removed:
        kind = row.get("kind") if isinstance(row, dict) else None
        # 単数形の種類: 複数形にする（複数形と `research` はそのまま）
        if isinstance(kind, str) and kind in PLURAL_KINDS:
            row["kind"] = PLURAL_KINDS[kind]
            changed = True
    return changed


def _load(path: Path) -> Any:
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
