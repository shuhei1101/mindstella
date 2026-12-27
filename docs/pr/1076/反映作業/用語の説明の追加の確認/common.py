"""用語の説明の追加の確認の共通処理: 対象のパスと、仮想環境の Python への切り替えを持つ。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# alias-inject の端末の設定と、そこから参照される配信の設定
ALIAS_SETTINGS = Path("/home/shuhei2441/.config/alias-inject/settings.yaml")
DEVELOP = Path("/home/shuhei2441/repo/mindstella/.claude/worktrees/develop")
DELIVERY = DEVELOP / "project-index.yaml"

# 用語集に登録した、この変更で説明が変わる用語
TERMS = ("ワークスペースルール", "ローカルルール", "セッションプロンプト")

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
