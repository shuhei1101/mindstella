"""ワークスペースの直下の 2 つのルール（CLAUDE.local.md・CLAUDE.md）と、ワークスペースルールの原本を配置する、結合テストの共通の関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# ローカルルールとワークスペースルールの、直下のファイル名
LOCAL_RULE_FILE = "CLAUDE.local.md"
WORKSPACE_RULE_FILE = "CLAUDE.md"

# mindstella のリポジトリの作業ツリーからの、ワークスペースルールの原本のパス
ORIGINAL_PATH = "plugins/mindstella/content/workspace-rules.md"

# 原本の既定の中身
ORIGINAL_BODY = "# ワークスペースルール\n\n- 図は左から右へ描く\n"


def write_original(repository: Path, body: str = ORIGINAL_BODY) -> Path:
    """リポジトリの代わりのフォルダに、ワークスペースルールの原本を書き込み、原本のパスを返却する。"""
    original = repository / ORIGINAL_PATH
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_text(body, encoding="utf-8")
    return original


def link_original(root: Path, repository: Path, body: str = ORIGINAL_BODY) -> Path:
    """原本を書き込み、ワークスペースの直下の CLAUDE.md を原本へのリンクにして、原本のパスを返却する。"""
    original = write_original(repository, body)
    (root / WORKSPACE_RULE_FILE).symlink_to(original)
    return original
