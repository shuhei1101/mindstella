"""端末の設定の追加の共通処理: 対象のパスと、設定の読み込み・バックアップの選び方を持つ。"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import cast

sys.dont_write_bytecode = True

# 対象のファイルと、バックアップを配置するフォルダ
TARGET = Path("/home/shuhei2441/.config/mindstella/settings.yaml")
BACKUP_DIR = Path("/home/shuhei2441/.config/mindstella/bk")
BACKUP_NAME = re.compile(r"settings\.yaml\.bak-\d{8}-\d{6}-pr1076")

# 追加する値（ワークスペースルールの原本を参照する作業ツリー）と、その下の原本
REPOSITORY = "/home/shuhei2441/repo/mindstella/.claude/worktrees/develop"
ORIGINAL = Path(REPOSITORY) / "plugins" / "mindstella" / "content" / "workspace-rules.md"

# 設定の末尾に追加する行
ADDED = f"""repository:
  # ワークスペースルールの原本を参照する作業ツリー
  path: {REPOSITORY}
"""

# スキル専用の仮想環境の Python（PyYAML を持つ）
VENV_PYTHON = Path(os.environ.get("MINDSTELLA_VENV") or Path.home() / ".mindmap" / "venv") / "bin" / "python"


def enter_venv() -> None:
    """スキル専用の仮想環境の Python でなければ、その Python で同じスクリプトを起動し直す。無ければ終了コード 1。"""
    if Path(sys.prefix) == VENV_PYTHON.parent.parent:
        return
    if not VENV_PYTHON.is_file():
        print("前提確認: failed")
        sys.exit(f"スキル専用の仮想環境の Python がありません: {VENV_PYTHON}")
    os.execv(str(VENV_PYTHON), [str(VENV_PYTHON), *sys.argv])


def load(text: str) -> dict[str, object]:
    """設定の本文を読み込む。最上位がマッピングでなければ ValueError。"""
    import yaml

    data = cast("object", yaml.safe_load(text))
    if data is None:
        return {}
    if not isinstance(data, dict):
        msg = "最上位がキーと値のマッピングではありません"
        raise ValueError(msg)
    return cast("dict[str, object]", data)


def repository_of(data: dict[str, object]) -> object:
    """repository.path の値を返却する。repository が無ければ None。"""
    section = data.get("repository")
    return cast("dict[str, object]", section).get("path") if isinstance(section, dict) else section


def find_backup() -> Path | None:
    """この作業のバックアップのうち、repository を持たない最新のものを返却する。"""
    if not BACKUP_DIR.is_dir():
        return None
    named = sorted(path for path in BACKUP_DIR.iterdir() if BACKUP_NAME.fullmatch(path.name))
    valid = [path for path in named if "repository" not in load(path.read_text(encoding="utf-8"))]
    return valid[-1] if valid else None


def fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出力し、終了コード 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
