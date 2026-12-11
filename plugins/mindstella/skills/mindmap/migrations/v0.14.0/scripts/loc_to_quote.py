"""コメント・下書き・スレッドの箇所 `loc` のうち `text` を持つものを、`quote`・`prefix`・`suffix` の形式へ書き換える（v0.14.0 の移し替え）。"""

from __future__ import annotations

import html
import os
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import yaml

# ワークスペースの直下の記録のフォルダ
RECORD_DIR = ".mindstella"

# 箇所を向けた項目を引く、記録のフォルダの種類ごとの YAML
KIND_FILES = ("decisions.yaml", "tasks.yaml", "research.yaml", "docs.yaml", "terms.yaml", "notes.yaml", "logs.yaml")

# 記録のフォルダの中の書き換えるファイル（この並びで変えたファイルを返却する）
_LOC_FILES = ("comments.yaml", "drafts.yaml", "threads.yaml")

# `prefix`・`suffix` に取る文字数の上限
CONTEXT_CHARS = 32

# 比べる前に除外する Markdown の書式の記号（このバージョンの形式を自分で持つため locations.py を読まない）
MARK_CHARS = "*_~`\\|#>"

# 本文の元の文から、記号を除外する前に行ごとに並びの順で適用する正規表現と置き換え先（画像はリンクより先に適用する）
LINE_MARKUP_PATTERNS = (
    # 行頭のリストの記号
    (re.compile(r"^\s*(?:[-+]|\d+[.)])\s+"), ""),
    # 表の区切りの行
    (re.compile(r"^\s*\|?\s*:?-{3,}.*$"), ""),
    # コードブロックのフェンスの行
    (re.compile(r"^\s*(?:`{3,}|~{3,}).*$"), ""),
    # 画像
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), ""),
    # リンク
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),
)

# コードブロックのフェンスの行
_FENCE_PATTERN = re.compile(r"^\s*(?:`{3,}|~{3,})")

# 行内のコード
_INLINE_CODE_PATTERN = re.compile(r"`[^`]*`")

# キーのパスの 1 段階が `name[{key}]` の構造のとき、名前と案の key に分ける
_INDEXED_STEP = re.compile(r"^([^\[\]]+)\[([^\]]*)\]$")

# 描いた文に出ない中身を持つ HTML の要素と、mdmark の `<mdmark-comments>` が文字を数えないコードの要素
_HIDDEN_TAGS = frozenset({"style", "script", "template", "title", "pre", "code"})


def migrate(root: Path) -> list[str]:
    """`text` を持つ `loc` を `quote`・`prefix`・`suffix` の形式へ書き換え、変えたファイルを返却する。"""
    records = root / RECORD_DIR
    paths = {name: records / name for name in _LOC_FILES}
    # 全てのファイルを読み込み終えてから書き込む（どれかが読み込めなければ、どれも書き換えない）
    loaded = {name: _load(path) if path.is_file() else None for name, path in paths.items()}
    items = _items_by_id(records)
    writes: dict[str, Any] = {}
    for name, data in loaded.items():
        converted = _with_quotes(root, data, items)
        # 書き換える箇所がある
        if converted is not None:
            writes[name] = converted
    for name, data in writes.items():
        _replace(paths[name], yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return [f"{RECORD_DIR}/{name}" for name in _LOC_FILES if name in writes]


def _items_by_id(records: Path) -> dict[str, dict[str, Any]]:
    """種類ごとの YAML の項目を `id` から引く索引を作る（無いファイルは飛ばす）。"""
    index: dict[str, dict[str, Any]] = {}
    for name in KIND_FILES:
        path = records / name
        # 無いファイル
        if not path.is_file():
            continue
        data = _load(path)
        entries = data.get("items") if isinstance(data, dict) else None
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict) and isinstance(entry.get("id"), str):
                index[entry["id"]] = entry
    return index


def _with_quotes(root: Path, data: Any, items: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """`items` の要素の `loc` のうち `text` を持つものを書き換えた並びを返却する。該当が無ければ None を返却する。"""
    # 無い・並びを持たない: 変えない
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    converted: list[Any] = []
    changed = False
    for entry in data["items"]:
        loc = entry.get("loc") if isinstance(entry, dict) else None
        # `text` を持たない箇所と、箇所を持たない要素はそのまま残す
        if not isinstance(loc, dict) or "text" not in loc:
            converted.append(entry)
            continue
        changed = True
        target = entry.get("target")
        prefix, suffix = _context_of(root, items.get(target) if isinstance(target, str) else None, loc)
        new_loc = {key: value for key, value in loc.items() if key not in ("start", "end", "text")}
        new_loc.update({"quote": loc["text"], "prefix": prefix, "suffix": suffix})
        converted.append({**entry, "loc": new_loc})
    if not changed:
        return None
    return {**data, "items": converted}


def _context_of(root: Path, item: dict[str, Any] | None, loc: dict[str, Any]) -> tuple[str, str]:
    """箇所を向けた項目の本文か値から、`text` の前後の記号と空白を除外した文字を `CONTEXT_CHARS` 文字まで取る。"""
    # 項目が無い
    if item is None:
        return "", ""
    lines = _body_lines(root, item) if loc.get("kind") == "body" else _value_lines(item, loc.get("key"))
    # 本文・キーが無い
    if lines is None:
        return "", ""
    normalized = [_normalize(line) for line in lines]
    # 行ごとの始まりの位置を控えてつなぐ
    starts: list[int] = []
    offset = 0
    for line in normalized:
        starts.append(offset)
        offset += len(line)
    joined = "".join(normalized)
    text = _normalize(str(loc.get("text", "")))
    if loc.get("kind") == "body":
        start, end = loc.get("start"), loc.get("end")
        # 行の範囲が本文に収まらない
        if not isinstance(start, int) or not isinstance(end, int) or not 1 <= start <= end <= len(lines):
            return "", ""
        # 本文は行の範囲の中で始まる位置だけを探す
        begin = starts[start - 1]
        limit = starts[end] if end < len(starts) else len(joined)
    else:
        # 値は全体から探す
        begin, limit = 0, len(joined)
    position = joined.find(text, begin) if text else -1
    # 見つからない
    if position < 0 or position > limit:
        return "", ""
    after = position + len(text)
    return joined[max(0, position - CONTEXT_CHARS) : position], joined[after : after + CONTEXT_CHARS]


def _body_lines(root: Path, item: dict[str, Any]) -> list[str] | None:
    """項目の本文を、描いた文に出る文の行に分ける。本文が無ければ None を返却する。"""
    name = item.get("body")
    # 本文を持たない
    if not isinstance(name, str):
        return None
    path = root / RECORD_DIR / name
    # 本文のファイルが無い
    if not path.is_file():
        return None
    source = path.read_text(encoding="utf-8")
    # HTML はタグを除外した文、それ以外は Markdown の書式を除外した文にする
    if path.suffix == ".html":
        return _html_lines(source)
    return _markdown_lines(source)


def _markdown_lines(source: str) -> list[str]:
    """Markdown の行ごとに、描いた文に出ない書式とコードを除外する。"""
    lines: list[str] = []
    in_fence = False
    for line in source.split("\n"):
        # フェンスの行: コードブロックの出入りを切り替えて空にする
        if _FENCE_PATTERN.match(line):
            in_fence = not in_fence
            lines.append("")
            continue
        # コードブロックの中の行: 空にする
        if in_fence:
            lines.append("")
            continue
        line = _INLINE_CODE_PATTERN.sub("", line)
        for pattern, replacement in LINE_MARKUP_PATTERNS:
            line = pattern.sub(replacement, line)
        lines.append(html.unescape(line))
    return lines


class _TextCollector(HTMLParser):
    """HTML の文の断片を、始まりの行の番号つきで集める。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: list[tuple[int, str]] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """描いた文に出ない要素の中に入る。"""
        if tag in _HIDDEN_TAGS:
            self._hidden += 1

    def handle_endtag(self, tag: str) -> None:
        """描いた文に出ない要素の外へ出る。"""
        if tag in _HIDDEN_TAGS and self._hidden > 0:
            self._hidden -= 1

    def handle_data(self, data: str) -> None:
        """描いた文に出る断片を控える。"""
        if self._hidden == 0:
            self.texts.append((self.getpos()[0], data))


def _html_lines(source: str) -> list[str]:
    """HTML の本文を、タグとコメントを除外した文の行に分ける。"""
    collector = _TextCollector()
    collector.feed(source)
    collector.close()
    lines = [""] * len(source.split("\n"))
    for first_line, data in collector.texts:
        # 断片は改行をまたぐので、行ごとに分けて控える
        for offset, part in enumerate(data.split("\n")):
            index = first_line - 1 + offset
            if index < len(lines):
                lines[index] += part
    return lines


def _value_lines(item: dict[str, Any], key: Any) -> list[str] | None:
    """キーのパスの値を 1 つの行にする（配列は要素を改行でつなぐ）。値が無ければ None を返却する。"""
    # キーが無い
    if not isinstance(key, str) or not key:
        return None
    current: Any = item
    for step in key.split("."):
        # 辞書でない: たどれない
        if not isinstance(current, dict):
            return None
        indexed = _INDEXED_STEP.match(step)
        if indexed is None:
            current = current.get(step)
        else:
            # `name[{key}]`: 配列のうち `key` が等しい要素を引く
            entries = current.get(indexed.group(1))
            candidates = entries if isinstance(entries, list) else []
            current = next(
                (entry for entry in candidates if isinstance(entry, dict) and entry.get("key") == indexed.group(2)),
                None,
            )
        # 途中で無くなった
        if current is None:
            return None
    joined = "\n".join(str(entry) for entry in current) if isinstance(current, list) else str(current)
    # 値は Markdown で描くため、本文と同じくコードを除外する
    return ["".join(_strip_code_lines(joined))]


def _strip_code_lines(source: str) -> list[str]:
    """Markdown の行ごとに、コードブロック（フェンスの行を含む）と行内のコードを除外する。"""
    lines: list[str] = []
    in_fence = False
    for line in source.split("\n"):
        # フェンスの行: コードブロックの出入りを切り替えて空にする
        if _FENCE_PATTERN.match(line):
            in_fence = not in_fence
            lines.append("")
            continue
        # コードブロックの中の行: 空にする
        lines.append("" if in_fence else _INLINE_CODE_PATTERN.sub("", line))
    return lines


def _normalize(text: str) -> str:
    """`MARK_CHARS` と空白・改行を除外する。"""
    return "".join(char for char in text if char not in MARK_CHARS and not char.isspace())


def _load(path: Path) -> Any:
    """YAML を読み込む。読み込めなければ RuntimeError を送出する。"""
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise RuntimeError(f"{path.name} を YAML として読めません") from error


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから置き換える。途中で失敗したら残った一時ファイルを削除する。"""
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
