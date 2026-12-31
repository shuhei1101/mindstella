"""直下の CLAUDE.md のうち、MindStella の決まりのファイルのみを、中身を変えずに CLAUDE.local.md へ改名する（v0.14.0 の移し替え）。"""

from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

# ワークスペースの直下のファイル名
SOURCE_FILE = "CLAUDE.md"
LOCAL_FILE = "CLAUDE.local.md"

# リンクに記録された向き先の末尾がこの値と一致するリンクを、原本を指すリンクとして扱う
ORIGINAL_SUFFIX = "/plugins/mindstella/content/workspace-rules.md"

# 取り込みの行と空行を除いた最初の行がこのどちらかなら、MindStella の決まりのファイルとして扱う
RULE_HEADINGS = ("# ワークスペースルール", "# ローカルルール")

# そのまま残したファイルの報告の行の頭
KEPT_FILE_PREFIX = "kept_file: "

# 取り込みの行（相対パスの `@AGENTS.md` などは含めない）
_IMPORT_LINE = re.compile(r"@(?:/|~/)[^\s\\]*")


def migrate(root: Path) -> tuple[list[str], list[str]]:
    """決まりのファイルなら改名し、変えたファイルを返却する。改名しないファイルは、変えずに理由の報告の行を返却する。"""
    source = root / SOURCE_FILE
    # 無いか、既に原本へのリンク: 対象が無い
    if not os.path.lexists(source) or (source.is_symlink() and os.readlink(source).endswith(ORIGINAL_SUFFIX)):
        return [], []
    reason = _reason_to_keep(source, root / LOCAL_FILE)
    if reason is not None:
        return [], [f"{KEPT_FILE_PREFIX}{SOURCE_FILE}: {reason}"]
    os.rename(source, root / LOCAL_FILE)
    return [SOURCE_FILE, LOCAL_FILE], []


def _reason_to_keep(source: Path, local: Path) -> str | None:
    """改名しない理由を返却する。改名できるなら None。"""
    if source.is_symlink():
        return f"ほかのファイルを指すリンクのため、{LOCAL_FILE} へ改名しませんでした"
    if not source.is_file():
        return f"ファイルでないため、{LOCAL_FILE} へ改名しませんでした"
    try:
        body = source.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        return f"参照できないため、{LOCAL_FILE} へ改名しませんでした（{error}）"
    if not _is_rule_file(body):
        return f"MindStella の決まりのファイルでないため、{LOCAL_FILE} へ改名しませんでした"
    if os.path.lexists(local):
        return f"{LOCAL_FILE} が既にあるため、改名しませんでした"
    return None


def _is_rule_file(body: str) -> bool:
    """先頭の取り込みの行と空行を除いた最初の行が決まりの見出しか、取り込みの行のみのファイルかを返却する。"""
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    rest = [line for line in lines if _IMPORT_LINE.fullmatch(line) is None]
    # 空行のみのファイルは、決まりのファイルとして扱わない
    if not rest:
        return bool(lines)
    # 決まりの見出しより前には、取り込みの行しか無い
    return rest[0] in RULE_HEADINGS
