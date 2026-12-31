"""Markdown の本文から、コードブロックと行内のコードを除いた行を取得する純粋関数。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

# フェンスを開く行の記号（字下げと、引用・リストの記号を除いた行の先頭にある、3 つ以上のバッククォートかチルダ）
FENCE_OPEN = re.compile(r"^(`{3,}|~{3,})")

# 同じ数のバッククォートで囲んだ、行内のコード（行をまたぐものを含む）
_INLINE_CODE = re.compile(r"(?<!`)(`+)(?!`).*?(?<!`)\1(?!`)", re.DOTALL)

# リストの記号と、その後ろの空白
_LIST_MARKER = re.compile(r"([-*+]|\d{1,9}[.)])( +|$)")

# 段落を終える行（見出しと区切り線）
_HEADING = re.compile(r"#{1,6}(?:\s|$)")
_THEMATIC_BREAK = re.compile(r"(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")

# 字下げのコードブロックになる、内容の開始位置からの空白の数
_CODE_INDENT = 4


def lines_outside_code(markdown: str) -> Iterator[tuple[int, str]]:
    """フェンスと字下げのコードブロックの行・空行を飛ばし、1 始まりの行の番号と、行内のコードを除いた行を返却する。"""
    for block in _blocks_outside_code(markdown):
        text = "\n".join(line for _, line in block)
        # 行をまたぐ行内のコードを除いても、改行を残して行の番号を保つ
        kept = _INLINE_CODE.sub(lambda matched: "\n" * matched[0].count("\n"), text)
        for (number, _), line in zip(block, kept.split("\n"), strict=True):
            if line.strip():
                yield number, line


def _blocks_outside_code(markdown: str) -> Iterator[list[tuple[int, str]]]:  # noqa: C901 CommonMark の行の種類ごとの分岐を 1 か所で判定する
    """コードブロックの外部の行を、段落ごとに、行の番号を付けて返却する。"""
    # 開いているリスト項目の、内容の開始位置（外側から順）
    offsets: list[int] = []
    # 開いているフェンスの記号・閉じるのに必要な数・フェンスを開いたリスト項目の内容の開始位置
    fence: tuple[str, int, int] | None = None
    in_comment = False
    block: list[tuple[int, str]] = []
    for number, raw in enumerate(markdown.split("\n"), start=1):
        # HTML コメントの続き: `-->` を含む行までを、コードと判定しない
        if in_comment:
            block.append((number, raw))
            if "-->" in raw:
                in_comment = False
                yield block
                block = []
            continue
        line = raw.expandtabs(_CODE_INDENT)
        # 空行: 段落を終える（フェンスとリスト項目は開いたまま）
        if not line.strip():
            if block:
                yield block
            block = []
            continue
        if fence is not None:
            symbol, count, offset = fence
            # フェンスを開いたリスト項目の外部の行でなければ、フェンスの中か、閉じる行
            if len(line) - len(line.lstrip(" ")) >= offset:
                if re.fullmatch(rf"{re.escape(symbol)}{{{count},}} *", line.lstrip(" >")):
                    fence = None
                continue
            fence = None
        text, indent, started = _strip_containers(line, offsets, in_paragraph=bool(block))
        # 新規の項目か引用が始まる行: 前の段落を終える
        if started and block:
            yield block
            block = []
        if indent >= _CODE_INDENT:
            # 段落の続きでなければ、字下げのコードブロック
            if block:
                block.append((number, raw))
            continue
        opened = FENCE_OPEN.match(text)
        # 後ろにバッククォートがある行は、フェンスではなく行内のコード
        is_fence = opened is not None and not (opened[1][0] == "`" and "`" in text[opened.end() :])
        is_comment = text.startswith("<!--")
        # フェンスと HTML コメントは、段落の途中でも始まる
        if (is_fence or is_comment) and block:
            yield block
            block = []
        if opened is not None and is_fence:
            fence = (opened[1][0], len(opened[1]), offsets[-1] if offsets else 0)
            continue
        block.append((number, raw))
        # 閉じていないコメント: 次の行からも続ける
        if is_comment and "-->" not in text:
            in_comment = True
        elif is_comment or _HEADING.match(text) or _THEMATIC_BREAK.match(text):
            yield block
            block = []
    if block:
        yield block


def _strip_containers(line: str, offsets: list[int], *, in_paragraph: bool) -> tuple[str, int, bool]:
    """引用とリストの記号を除いた行・内容の開始位置からの字下げ・新規の項目か引用が始まったかを返却し、`offsets` を更新する。"""
    lead = len(line) - len(line.lstrip(" "))
    # 段落の途中の行は、字下げが少なくても項目を終えない
    if not in_paragraph or _LIST_MARKER.match(line[lead:]):
        while offsets and offsets[-1] > lead:
            offsets.pop()
    position = min(offsets[-1] if offsets else 0, lead)
    started = False
    while True:
        rest = line[position:]
        body = rest.lstrip(" ")
        indent = len(rest) - len(body)
        if indent >= _CODE_INDENT:
            break
        # 引用の記号と、その後ろの空白 1 つ
        if body.startswith(">"):
            position += indent + (2 if body.startswith("> ") else 1)
            started = True
            continue
        marker = _LIST_MARKER.match(body)
        if marker is None or _THEMATIC_BREAK.match(body):
            break
        # 記号の後ろの空白が 5 つ以上か内容が空なら、内容の開始位置は記号の 1 文字後ろ
        spaces = len(marker[2])
        position += indent + len(marker[1]) + (spaces if 0 < spaces <= _CODE_INDENT and marker.end() < len(body) else 1)
        offsets.append(position)
        started = True
    return body, indent, started
