"""記録を project-index で配信する設定（`.mindstella/dev-docs.yaml`）とスキーマの複製を配置する（v0.13.0 の移し替え）。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import yaml
from store import (
    RECORD_DIR,
    SCHEMA_DIR,
    SETTINGS_FILE,
    SOURCE_SCHEMA_DIR,
    build_source_config,
    dump_yaml,
    remove_files,
    source_schema_files,
    write_temp,
)
from workspace_id import workspace_id_for

# この手順が配置する配信の設定（v0.13.0 の時点の名前。v0.14.0 の rename_source_config が今の名前へ改名する）
SOURCE_CONFIG_FILE = "dev-docs.yaml"


def migrate(root: Path) -> list[str]:
    """設定に ID が無ければ記録し、配信の設定が無ければ作り、スキーマの複製をプラグインのスキーマで置き換え、書き込んだファイルを返却する。"""
    records = root / RECORD_DIR
    written: list[str] = []
    settings_path = records / SETTINGS_FILE
    settings = _read_settings(settings_path)
    # 読み込めた設定に ID が無い: フォルダから振った ID を記録する（フォルダを移した後も同じワークスペースとして開く）
    if settings and not settings.get("id"):
        settings = {**settings, "id": workspace_id_for(root)}
        _replace(settings_path, dump_yaml(settings))
        written.append(f"{RECORD_DIR}/{SETTINGS_FILE}")
    config_path = records / SOURCE_CONFIG_FILE
    # 利用者が書き換えたかもしれない設定は、あれば書き換えない
    if not config_path.exists():
        workspace_id = str(settings.get("id") or workspace_id_for(root))
        config = build_source_config(workspace_id, str(settings.get("summary", "")))
        _replace(config_path, dump_yaml(config))
        written.append(f"{RECORD_DIR}/{SOURCE_CONFIG_FILE}")
    schema_dir = records / SOURCE_SCHEMA_DIR
    schema_dir.mkdir(exist_ok=True)
    for name in source_schema_files():
        source = SCHEMA_DIR / name
        target = schema_dir / name
        # 中身が同じファイルは書き込まない
        if target.is_file() and target.read_bytes() == source.read_bytes():
            continue
        shutil.copyfile(source, target)
        written.append(f"{RECORD_DIR}/{SOURCE_SCHEMA_DIR}/{name}")
    return written


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。"""
    temp = write_temp(path, text)
    try:
        os.replace(temp, path)
    except OSError:
        remove_files([temp])
        raise


def _read_settings(path: Path) -> dict[str, Any]:
    """`config.yaml` を読み込む（読み込めなければ空）。"""
    if not path.is_file():
        return {}
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    return value if isinstance(value, dict) else {}
