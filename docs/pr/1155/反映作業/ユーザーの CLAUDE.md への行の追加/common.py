"""ユーザーの CLAUDE.md への行の追加で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.dont_write_bytecode = True

# 行を追加するファイル（各アカウントの CLAUDE.md は、このファイルへのシンボリックリンク）
TARGET = Path("/home/shuhei2441/.claude/CLAUDE.md")
# バックアップの配置先と名前
BACKUP_DIR = Path("/home/shuhei2441/.claude/bak")
BACKUP_NAME = re.compile(r"CLAUDE\.md\.bak-\d{8}-\d{6}-pr1155")
# 行を追加する表のセクションと、追加する位置を決める区分
SECTION = "## 開発ルール"
CATEGORY = "| 作業の進め方 |"
# ユーザーが了承した行
ROW = (
    "| 作業の進め方 | 確認画面で止まる操作を以後も許可すると指示されたら、"
    "MindStella の MCP ツール `add_allowed_operation` で許可の一覧に追加する（1 回のみの許可では追加しない）。"
    "確認は `allowed_operations`、取り消しは `remove_allowed_operation` |"
)
# 文言が異なる同じ決まりの行を見つけるための語
ROW_KEY = "`add_allowed_operation`"


def section_range(lines: list[str]) -> tuple[int, int]:
    """開発ルールのセクションの、見出しの次の行から終わりまでの範囲を返却する。1 つに決まらなければ `RuntimeError`。"""
    starts = [index for index, line in enumerate(lines) if line.rstrip() == SECTION]
    if len(starts) != 1:
        message = f"{TARGET} の見出し「{SECTION}」が {len(starts)} 件です（1 件のみが前提）"
        raise RuntimeError(message)
    start = starts[0] + 1
    end = next((index for index in range(start, len(lines)) if lines[index].startswith("## ")), len(lines))
    return start, end


def count_rows(text: str) -> int:
    """開発ルールのセクションにある、追加する行の数を返却する。文言が異なる同じ決まりの行があれば `RuntimeError`。"""
    lines = text.splitlines()
    start, end = section_range(lines)
    found = [line for line in lines[start:end] if ROW_KEY in line]
    other = [line for line in found if line != ROW]
    if other:
        message = f"了承された文言と異なる行があります: {other}"
        raise RuntimeError(message)
    return len(found)


def count_columns(line: str) -> int:
    """表の行の列の数を返却する。エスケープした区切りは数えない。"""
    return len(re.findall(r"(?<!\\)\|", line)) - 1


def with_row(text: str) -> str:
    """区分「作業の進め方」の最後の行の次に、行を追加した内容を返却する。"""
    lines = text.splitlines(keepends=True)
    start, end = section_range([line.rstrip("\n") for line in lines])
    places = [index for index in range(start, end) if lines[index].startswith(CATEGORY)]
    if not places:
        message = f"{SECTION} に、区分「作業の進め方」の行がありません"
        raise RuntimeError(message)
    # 表の列が増減していれば、行を追加しても表示されない列か空の列ができる
    header = next(line for line in lines[start:end] if line.startswith("|"))
    if count_columns(header) != count_columns(ROW):
        message = f"表の列の数（{count_columns(header)}）が、追加する行の列の数（{count_columns(ROW)}）と一致しません: {header.strip()}"
        raise RuntimeError(message)
    lines.insert(places[-1] + 1, f"{ROW}\n")
    return "".join(lines)


def without_row(text: str) -> str:
    """追加した行のみを除いた内容を返却する。"""
    return "".join(line for line in text.splitlines(keepends=True) if line.rstrip("\n") != ROW)


def read_target() -> str:
    """対象のファイルの内容を返却する。"""
    return TARGET.read_bytes().decode("utf-8")


def replace_target(before: str, after: str) -> None:
    """読み込んだ後に編集されていないことを確認し、権限を維持して置き換える。編集されていれば `RuntimeError`。"""
    descriptor, name = tempfile.mkstemp(dir=TARGET.parent, prefix=".CLAUDE.md.")
    temp = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(after.encode("utf-8"))
        shutil.copymode(TARGET, temp)
        if read_target() != before:
            message = f"{TARGET} が実行の途中で編集されました。再度実行してください"
            raise RuntimeError(message)
        temp.replace(TARGET)
    finally:
        temp.unlink(missing_ok=True)


def back_up() -> Path:
    """対象のファイルのバックアップを取り、内容の一致を確認してパスを返却する。"""
    BACKUP_DIR.mkdir(exist_ok=True)
    backup = BACKUP_DIR / f"CLAUDE.md.bak-{time.strftime('%Y%m%d-%H%M%S')}-pr1155"
    shutil.copy2(TARGET, backup)
    if backup.read_bytes() != TARGET.read_bytes():
        message = f"バックアップの内容が一致しません: {backup}"
        raise RuntimeError(message)
    return backup


def latest_backup() -> Path | None:
    """自分の作業 PR のバックアップのうち、追加する行を持たない最新のものを返却する。"""
    paths = sorted(path for path in BACKUP_DIR.glob("CLAUDE.md.bak-*") if BACKUP_NAME.fullmatch(path.name))
    return next((path for path in reversed(paths) if ROW_KEY not in path.read_text(encoding="utf-8")), None)


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed（{detail}）", flush=True)
    return 1
