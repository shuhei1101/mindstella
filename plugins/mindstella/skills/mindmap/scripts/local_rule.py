"""ワークスペースの直下の CLAUDE.md（ローカルルール）の場所を決め、本文を参照する。"""

from __future__ import annotations

from pathlib import Path

from errors import LocalRuleUnreadableError

LOCAL_RULE_FILE = "CLAUDE.md"
LOCAL_RULE_TARGET = "local-rule"
LOCAL_RULE_KEY = "body"


def local_rule_path(root: Path) -> Path:
    """ワークスペースの直下の CLAUDE.md のパスを返却する。ファイルは作らない。"""
    return root / LOCAL_RULE_FILE


def read_local_rule(root: Path) -> str | None:
    """CLAUDE.md の本文を改行も変えずに返却する。無ければ None。"""
    path = local_rule_path(root)
    if not path.exists():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise LocalRuleUnreadableError(f"CLAUDE.md を参照できません: {path}（{error}）") from error
