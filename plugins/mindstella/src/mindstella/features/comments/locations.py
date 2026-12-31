"""コメントが指す箇所（本文か項目の値のキーと、選んだ文とその前後の文）の構造を確認し、今の項目に合うかを確認する。"""

from __future__ import annotations

import html
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from mindstella.features.threads.threads import MAX_BODY_CHARS
from mindstella.shared.errors import CommentInvalidError
from mindstella.shared.html_body import text_of_lines
from mindstella.shared.record_types import Item, LocationRecord
from mindstella.shared.store import Workspace, body_format, is_dict, is_list, read_body
from mindstella.shared.workspace_rule import claude_md_name

if TYPE_CHECKING:
    from mindstella.features.claude_md.claude_md import ClaudeMdFile

# 外部の資料の行から、配信元から取得した本文を返却する関数（取得できなければ None）
type ExternalBodyFn = Callable[[Item], str | None]

# 比べる前に、選んだ文と元の文の両方から除外する Markdown の書式の記号
MARK_CHARS = "*_~`\\|#>"

# 本文の元の文から、記号を除外する前に行ごとに並びの順で適用する正規表現と置き換え先（画像はリンクより先に適用する）
LINE_MARKUP_PATTERNS = (
    # 行頭のリストの記号
    (re.compile(r"^\s*(?:[-+]|\d+[.)])\s+"), ""),
    # 表の区切りの行
    (re.compile(r"^\s*\|?\s*:?-{3,}.*$"), ""),
    # 画像（描いた文では代わりの文が選んだ文に入らない）
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), ""),
    # リンク（描いた文には括弧と URL が出ない）
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),
)

# コードブロックのフェンスの行
FENCE_PATTERN = re.compile(r"^\s*(?:`{3,}|~{3,})")

# 行内のコード
INLINE_CODE_PATTERN = re.compile(r"`[^`]*`")

# `prefix`・`suffix` の文字数の上限（mdmark の `<mdmark-comments>` と同じ）
CONTEXT_CHARS = 32

# キーのパスの 1 段階が `name[{key}]` の形式のとき、名前と案の key に分ける
INDEXED_STEP = re.compile(r"^([^\[\]]+)\[([^\]]*)\]$")


@dataclass(frozen=True, slots=True, kw_only=True)
class Location:
    """コメント・下書き・スレッドが持つ `loc`。"""

    # `body` は本文の文、`value` は項目の値
    kind: Literal["body", "value"]
    # `value` のときの項目のキーのパス
    key: str | None = None
    # 画面で選んだ文（前後の空白を除いたもの）
    quote: str
    # 選んだ文の直前の描いた文（`CONTEXT_CHARS` 文字まで）
    prefix: str
    # 選んだ文の直後の描いた文（`CONTEXT_CHARS` 文字まで）
    suffix: str


def parse_location(value: object) -> Location:
    """要求の `loc` の構造を確認し、`Location` にする。"""
    # オブジェクトでない
    if not is_dict(value):
        msg = "loc: オブジェクトで渡してください"
        raise CommentInvalidError(msg)
    kind = value.get("kind")
    key = None
    if kind == "value":
        key = value.get("key")
        # キーが空でない文字列でない
        if not isinstance(key, str) or not key:
            msg = "loc.key: 空でない文字列で渡してください"
            raise CommentInvalidError(msg)
    elif kind != "body":
        msg = "loc.kind: body か value で渡してください"
        raise CommentInvalidError(msg)
    location_kind: Literal["body", "value"] = "value" if kind == "value" else "body"
    quote = value.get("quote")
    # 選んだ文が文字列でない
    if not isinstance(quote, str):
        msg = "loc.quote: 文字列で渡してください"
        raise CommentInvalidError(msg)
    quote = quote.strip()
    # 空白だけか、上限を超える
    if not quote or len(quote) > MAX_BODY_CHARS:
        msg = f"loc.quote: 1〜{MAX_BODY_CHARS} 文字で渡してください"
        raise CommentInvalidError(msg)
    context: dict[str, str] = {}
    for name in ("prefix", "suffix"):
        text = value.get(name)
        # 前後の文が文字列でないか、上限を超える
        if not isinstance(text, str) or len(text) > CONTEXT_CHARS:
            msg = f"loc.{name}: {CONTEXT_CHARS} 文字以下の文字列で渡してください"
            raise CommentInvalidError(msg)
        context[name] = text
    return Location(kind=location_kind, key=key, quote=quote, prefix=context["prefix"], suffix=context["suffix"])


def location_to_dict(location: Location) -> LocationRecord:
    """`Location` を YAML・JSON に書き込む辞書にする（`None` のキーは書き込まない）。"""
    if location.key is None:
        return {
            "kind": location.kind,
            "quote": location.quote,
            "prefix": location.prefix,
            "suffix": location.suffix,
        }
    return {
        "kind": location.kind,
        "key": location.key,
        "quote": location.quote,
        "prefix": location.prefix,
        "suffix": location.suffix,
    }


def check_location(
    workspace: Workspace,
    item: Item,
    location: Location,
    *,
    external_body: ExternalBodyFn | None = None,
) -> str | None:
    """箇所が今の項目に合うかを確認し、合わなければ理由を返却する。外部の資料は `external_body` の本文と照らす。"""
    item_id = item["id"]
    if location.kind == "body":
        external = item.get("external")
        # 外部の資料: 配信元から取得した本文と、外部の文書のパスの形式で照らす
        if is_dict(external):
            text = external_body(item) if external_body is not None else None
            if text is None:
                return f"{item_id} の本文を配信元から取得できません"
            name = str(external.get("path") or "")
        else:
            name = item.get("body")
            text = read_body(workspace, name) if isinstance(name, str) else None
        # 本文を持たない
        if text is None:
            return f"{item_id} は本文を持ちません"
        # Markdown は本文の書式を除外した文、HTML は本文の描いた文を元の文にする
        if body_format(name) == "html":
            source = normalize_selected(text_of_lines(text, 1, len(text.splitlines()), exclude_code=True))
        else:
            source = normalize_source(text)
        where = "本文"
    else:
        value = value_at(item, location.key or "")
        # キーが無い
        if value is None:
            return f"{item_id} にキー {location.key} がありません"
        # 配列は要素を改行でつなぎ、それ以外は文字列にする
        joined = "\n".join(str(entry) for entry in value) if is_list(value) else str(value)
        source = normalize_selected(strip_code(joined))
        where = str(location.key)
    if _match_quote(source, location):
        return None
    return f"選んだ文が {item_id} の {where} にありません"


def check_claude_md_location(file: ClaudeMdFile | None, target: str, location: Location) -> str | None:
    """CLAUDE.md の本文の箇所が、今の本文に合うかを確認し、合わなければ理由を返却する。"""
    name = claude_md_name(target)
    # 適用されている一覧に無いか、まだ作成していない
    if file is None or file.status == "missing":
        return f"{name} がありません"
    if file.text is None:
        return f"{name} を参照できません"
    if _match_quote(normalize_source(file.text), location):
        return None
    return f"選んだ文が {name} の本文にありません"


def _match_quote(source: str, location: Location) -> bool:
    """選んだ文が元の文に合うか（前後の文と合わせて含まれるか、選んだ文がちょうど 1 か所だけあるか）を返却する。"""
    quote = normalize_selected(location.quote)
    # 前後の文と合わせて元の文に含まれる
    if normalize_selected(location.prefix) + quote + normalize_selected(location.suffix) in source:
        return True
    # 前後の文が合わなくても、選んだ文が元の文にちょうど 1 か所だけある
    return source.count(quote) == 1


def value_at(item: Item, key: str) -> object:
    """`.` で区切ったキーのパスをたどる。`name[{key}]` は配列のうち `key` が等しい要素を引く。"""
    current: object = item
    for step in key.split("."):
        indexed = INDEXED_STEP.match(step)
        # 辞書でない: たどれない
        if not is_dict(current):
            return None
        if indexed is None:
            current = current.get(step)
        else:
            entries = current.get(indexed.group(1))
            # 配列でない: たどれない
            if not is_list(entries):
                return None
            current = next(
                (
                    entry
                    for entry in entries
                    if is_dict(entry) and entry.get("key") == indexed.group(2)
                ),
                None,
            )
        # 途中で無くなった
        if current is None:
            return None
    return current


def normalize_selected(text: str) -> str:
    """`MARK_CHARS` と空白・改行を除外する。"""
    return "".join(char for char in text if char not in MARK_CHARS and not char.isspace())


def strip_code(markdown: str) -> str:
    """Markdown のコードブロック（フェンスの行を含む）と行内のコードを除外する（mdmark の `<mdmark-comments>` はコードの中の文字を数えない）。"""
    lines: list[str] = []
    in_fence = False
    for line in markdown.split("\n"):
        # フェンスの行: コードブロックの出入りを切り替えて除外する
        if FENCE_PATTERN.match(line):
            in_fence = not in_fence
            continue
        # コードブロックの中の行
        if in_fence:
            continue
        lines.append(INLINE_CODE_PATTERN.sub("", line))
    return "\n".join(lines)


def normalize_source(markdown: str) -> str:
    """本文の Markdown からコードを除外し、行から描いた文に現れない書式を除外してから記号と空白を除外する。"""
    lines: list[str] = []
    for line in strip_code(markdown).split("\n"):
        # 行ごとに並びの順で書式を除外する
        for pattern, replacement in LINE_MARKUP_PATTERNS:
            line = pattern.sub(replacement, line)
        lines.append(line)
    return normalize_selected(html.unescape("\n".join(lines)))
