"""プリセットのツールの結合テストが共有する、タグ・式・設定の組み立て。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path


def tags(*names: str) -> list[dict[str, str]]:
    """タグの名前の並びを項目の `tags` にする。"""
    return [{"name": name} for name in names]


def eq(*values: str) -> dict[str, object]:
    """タグが値のどれかを持つ条件を作る。"""
    return {"field": "tags", "op": "eq", "values": list(values)}


def ne(*values: str) -> dict[str, object]:
    """タグが値をどれも持たない条件を作る。"""
    return {"field": "tags", "op": "ne", "values": list(values)}


def with_presets(settings: dict[str, object], *entries: dict[str, object]) -> dict[str, object]:
    """設定に presets を加えた辞書を返却する。"""
    return {**settings, "presets": list(entries)}


def read_settings(root: Path) -> dict[str, object]:
    """config.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))


def config_text(root: Path) -> str:
    """config.yaml の中身をそのまま読み込む。"""
    return (root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8")
