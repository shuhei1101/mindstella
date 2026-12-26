"""ワークスペースの直下の CLAUDE.md（ワークスペースルール）の場所を決め、本文を参照し、取り込みの行を先頭へ追加する。"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from errors import WorkspaceRuleUnreadableError

WORKSPACE_RULE_FILE = "CLAUDE.md"
WORKSPACE_RULE_TARGET = "workspace-rule"
WORKSPACE_RULE_KEY = "body"


def workspace_rule_path(root: Path) -> Path:
    """ワークスペースの直下の CLAUDE.md のパスを返却する。ファイルは作らない。"""
    return root / WORKSPACE_RULE_FILE


def read_workspace_rule(root: Path) -> str | None:
    """CLAUDE.md の本文を改行も変えずに返却する。無ければ None。"""
    path = workspace_rule_path(root)
    if not path.exists():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        msg = f"CLAUDE.md を参照できません: {path}（{error}）"
        raise WorkspaceRuleUnreadableError(msg) from error


def update_workspace_rule_imports(root: Path, paths: list[str]) -> list[str]:
    """CLAUDE.md の先頭へ、まだ無い `@{パス}` の行を指定の順に追加し、追加したパスを返却する。無ければ作る。"""
    # 指定の中の同じパスは最初の 1 つだけ残す
    unique = list(dict.fromkeys(paths))
    body = read_workspace_rule(root)
    current = "" if body is None else body
    # 前後の空白を除いて `@{パス}` と一致する行が既にあるパスを除く
    present = {line.strip() for line in current.splitlines()}
    missing = [path for path in unique if f"@{path}" not in present]
    if not missing:
        return []
    # 追加する行の改行は、本文の最初の改行に合わせる（本文が無い・改行を持たないときは \n）
    first_newline = current.find("\n")
    newline = "\r\n" if first_newline > 0 and current[first_newline - 1] == "\r" else "\n"
    updated = "".join(f"@{path}{newline}" for path in missing) + current
    target = workspace_rule_path(root)
    # 同じフォルダの一時ファイルへ記載してから差し替え、途中で止まっても CLAUDE.md を壊さない
    fd, temp_name = tempfile.mkstemp(dir=root, prefix=f".{WORKSPACE_RULE_FILE}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as file:
            file.write(updated)
        os.replace(temp_name, target)
    except OSError:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return missing
