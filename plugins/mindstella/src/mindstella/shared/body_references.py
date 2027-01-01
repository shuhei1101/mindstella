"""本文の Markdown が参照する画像・埋め込みのファイル・取り込みのマーカーの解析。"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import quote

from mindstella.shared.markdown_code import lines_outside_code
from mindstella.shared.store import (
    is_dict,
)
from mindstella.shared.text_serve import read_text, resolve_text

if TYPE_CHECKING:
    from pathlib import Path


# リストの記号・引用の `>` を除いた行の頭（フェンスの行を見分けるため）
_LINE_PREFIX = re.compile(r"^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*")

# 画像の記法 `![…](パス)`・`![…](パス "title")`・`![…](<パス>)` のパス
IMAGE_PATH = re.compile(r"!\[[^\]]*\]\(\s*(<[^>]*>|[^\s)]+)(?:\s+\"[^\"]*\")?\s*\)")

# 取り込みのマーカー `<!-- include: {JSON} -->` の JSON
_INCLUDE_MARKER = re.compile(r"<!--\s*include:\s*(\{.*?\})\s*-->")

# Markdown の文書の拡張子
_MARKDOWN_SUFFIX = re.compile(r"\.(?:md|markdown)$", re.IGNORECASE)

# 行の頭にあると、次の空行までを HTML のブロックにするタグの名前（CommonMark の HTML のブロックの種類 6）
_HTML_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "base", "basefont", "blockquote", "body", "caption", "center",
        "col", "colgroup", "dd", "details", "dialog", "dir", "div", "dl", "dt", "fieldset",
        "figcaption", "figure", "footer", "form", "frame", "frameset", "h1", "h2", "h3", "h4", "h5",
        "h6", "head", "header", "hr", "html", "iframe", "legend", "li", "link", "main", "menu",
        "menuitem", "nav", "noframes", "ol", "optgroup", "option", "p", "param", "search", "section",
        "summary", "table", "tbody", "td", "tfoot", "th", "thead", "title", "tr", "track", "ul",
    }
)  # fmt: skip

# 行の頭の開始か終了のタグの名前
_HTML_TAG_START = re.compile(r"</?([A-Za-z][A-Za-z0-9-]*)(?=[\s/>]|$)")

# タグ 1 つのみの行（CommonMark の HTML のブロックの種類 7）
_HTML_TAG_ONLY = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>")

# スキームを持つパス（`https:`・`data:` など）
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


@dataclass(frozen=True, slots=True, kw_only=True)
class IncludeMarker:
    """本文の中の取り込みのマーカー 1 つ。"""

    # 1 始まりの行
    line: int
    # マーカーの `path`（`#` 以降を除いたもの）
    path: str
    # 単独のマーカーか（偽なら、プレビューは取り込まず、警告も出さない）
    sole: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class IncludeTarget:
    """解決した取り込み先。"""

    # ワークスペースの直下からの正規化したパス
    path: str
    # 本文を取得できたかと、できない理由
    kind: Literal["ok", "missing", "too_large", "not_text"]
    # `ok` の場合の本文（ほかは空文字）
    text: str


def embedded_paths(markdown: str) -> list[str]:
    """Markdown から、コードの外部の画像の記法 `![…](パス)` の相対パスを、記載した順に取得する。"""
    paths: list[str] = []
    for _, line in lines_outside_code(markdown):
        for matched in IMAGE_PATH.finditer(line):
            path = matched[1]
            # `<…>` で囲んだパスは囲みを除外する
            if path.startswith("<") and path.endswith(">"):
                path = path[1:-1]
            # 絶対 URL・`/` で始まるパス・`#` だけのパスは、ワークスペースのファイルを指さない
            if _SCHEME.match(path) or path.startswith(("/", "#")):
                continue
            paths.append(path)
    return paths


def include_marker_paths(markdown: str) -> list[str]:
    """Markdown のコードの外部の取り込みのマーカーの `path` を、`#` 以降を除いて記載した順に重なりを除いて取得する。"""
    return list(dict.fromkeys(marker.path for marker in include_markers(markdown)))


def include_markers(markdown: str) -> list[IncludeMarker]:
    """Markdown のコードの外にある取り込みのマーカーを、行の番号と、単独のマーカーかを付けて取り出す。"""
    raw_lines = markdown.split("\n")
    outside = list(lines_outside_code(markdown))
    html_lines = _html_block_lines(raw_lines, {number for number, _ in outside})
    markers: list[IncludeMarker] = []
    for number, line in outside:
        # 行内のコードを除いた行では、コードの後ろのマーカーが単独に見えるため、元の行で判定する
        sole = number not in html_lines and is_sole_marker_line(raw_lines[number - 1])
        for matched in _INCLUDE_MARKER.finditer(line):
            try:
                parsed = cast("object", json.loads(matched[1]))
            except json.JSONDecodeError:
                # 読めないマーカーは mdmark が記載の警告を出す
                continue
            raw_path = parsed.get("path") if is_dict(parsed) else None
            path = raw_path.split("#")[0] if isinstance(raw_path, str) else ""
            if path != "":
                markers.append(IncludeMarker(line=number, path=path, sole=sole))
    return markers


def _html_block_lines(raw_lines: list[str], outside: set[int]) -> set[int]:
    """HTML の要素の範囲（ブロックの要素のタグか、直前が空行でタグ 1 つのみの行から、次の空行まで）の行の番号を返却する。"""
    lines: set[int] = set()
    in_block = False
    after_blank = True
    for number, raw in enumerate(raw_lines, start=1):
        text = _LINE_PREFIX.sub("", raw, count=1).strip()
        # 空行: 範囲を閉じる
        if text == "":
            in_block = False
            after_blank = True
            continue
        # コードの中のタグでは範囲を始めない
        if not in_block and number in outside:
            tag = _HTML_TAG_START.match(text)
            in_block = (tag is not None and tag[1].lower() in _HTML_BLOCK_TAGS) or (
                after_blank and _HTML_TAG_ONLY.fullmatch(text) is not None
            )
        if in_block:
            lines.add(number)
        after_blank = False
    return lines


def is_sole_marker_line(line: str) -> bool:
    """引用とリストの記号を除いた行が、HTML のコメント 1 つのみかを返却する。"""
    text = _LINE_PREFIX.sub("", line, count=1).strip()
    return text.startswith("<!--") and text.find("-->") == len(text) - len("-->")


def is_markdown_path(path: str) -> bool:
    """取り込み先のパスが、中の取り込みのマーカーもたどる Markdown の文書かを返却する。"""
    return _MARKDOWN_SUFFIX.search(path) is not None


def resolve_include(root: Path, source: str, marker_path: str) -> IncludeTarget:
    """マーカーのパスを、記載したファイルのフォルダから解決し、プレビューが取得する本文を返却する。"""
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), marker_path))
    # ワークスペースの外部は解決しない
    resolved = None if path.startswith("../") else resolve_text(root, quote(path))
    if resolved is None:
        return IncludeTarget(path=path, kind="missing", text="")
    result = read_text(resolved)
    return IncludeTarget(path=path, kind=result.kind, text=result.text)
