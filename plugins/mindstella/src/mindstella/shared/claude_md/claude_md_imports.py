"""CLAUDE.md の本文から、`@{パス}` の取り込みの記載を取得する純粋関数。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from mindstella.shared.markdown_code import lines_outside_code

if TYPE_CHECKING:
    from pathlib import Path

# HTML コメント（閉じていなければ末尾まで）
_HTML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)

# 行頭か、空白・`*`・`_` の直後の `@` から、次の空白までの記載（`\ ` は空白として扱う）
_IMPORT = re.compile(r"(?:^|(?<=[\s*_]))@((?:\\ |\S)+)", re.MULTILINE)


def import_paths(text: str, *, folder: Path, home: Path) -> list[Path]:
    """本文の `@{パス}` を記載の順に、絶対パスにして返却する。同じパスは最初の 1 つのみにする。"""
    # 取り込みを持ち得ない本文は、時間が掛かる行の解析を省略する
    if "@" not in text:
        return []
    outside = "\n".join(line for _, line in lines_outside_code(text))
    paths: dict[Path, None] = {}
    for matched in _IMPORT.finditer(_HTML_COMMENT.sub("", outside)):
        # 見出しへのリンクの部分を除く
        written = matched[1].replace("\\ ", " ").split("#", 1)[0]
        if not written:
            continue
        # `~/` はホーム、相対パスは記載したファイルのフォルダを基準にする（絶対パスはそのまま）
        path = home / written[2:] if written.startswith("~/") else folder / written
        paths[path] = None
    return list(paths)

