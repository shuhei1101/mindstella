"""プロジェクトの範囲のプラグインの更新の共通処理: 対象の場所と、一覧の読み取り。"""

from __future__ import annotations

import json
from pathlib import Path

# 更新するプラグインと、プロジェクトの範囲のフォルダ
PLUGIN_ID = "mindstella@mindstella"
PROJECT = Path("/home/shuhei2441")

# インストール済みのプラグインの一覧と、有効の設定（プロジェクトとユーザーの範囲で同じファイル）
INSTALLED = Path("/home/shuhei2441/.claude/plugins/installed_plugins.json")
SETTINGS = Path("/home/shuhei2441/.claude/settings.json")

# バックアップの配置先
BACKUP_DIR = Path("/home/shuhei2441/.config/mindstella/bk")

# 移動後の構成のプラグインが持つ、常駐サーバーの起点
ENTRY = Path("entrypoints") / "server.py"


def read_rows(path: Path = INSTALLED) -> list[dict[str, object]]:
    """一覧から、このプラグインの全ての範囲の行を返却する。"""
    return json.loads(path.read_text(encoding="utf-8"))["plugins"].get(PLUGIN_ID, [])


def is_project_row(row: dict[str, object]) -> bool:
    """プロジェクトの範囲の行か。"""
    return row.get("scope") == "project" and row.get("projectPath") == str(PROJECT)


def find_project_row(path: Path = INSTALLED) -> dict[str, object] | None:
    """プロジェクトの範囲の行を返却する。無ければ None。"""
    return next((row for row in read_rows(path) if is_project_row(row)), None)


def has_entry(row: dict[str, object]) -> bool:
    """行のフォルダが、移動後の構成か。"""
    return (Path(str(row["installPath"])) / ENTRY).is_file()


def read_enabled() -> object:
    """プラグインの有効の設定の値を返却する。"""
    return json.loads(SETTINGS.read_text(encoding="utf-8"))["enabledPlugins"].get(PLUGIN_ID)


def show(step: str, result: str, note: object = "") -> None:
    """結果の行を直ちに出力する。"""
    print(f"{step}: {result}{f'（{note}）' if note != '' else ''}", flush=True)
