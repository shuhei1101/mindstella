"""資料の Markdown の本文から用語集の表を取り出し、用語集と照合して write_docs の操作を求める（ファイルは読み書きしない）。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from mindstella.shared.markdown_code import FENCE_OPEN
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from mindstella.shared.record_types import DocItem, TermItem

# 1 行が `<!-- glossary: {JSON} -->` だけの行
GLOSSARY_OPEN = re.compile(r"^\s*<!--\s*glossary:\s*(?P<args>.*?)\s*-->\s*$")

# 1 行が `<!-- /glossary -->` だけの行
GLOSSARY_CLOSE = re.compile(r"^\s*<!--\s*/glossary\s*-->\s*$")

# 別名とやめた言い方のセルを区切る文字
WORD_SEPARATOR = re.compile(r"[、,]")

# 行が無くなった用語の取り下げの理由
ROW_REMOVED_REASON = "元の表から行が削除された"

# 元の資料が無くなった用語の取り下げの理由
SOURCE_REMOVED_REASON = "元の資料が取り下げ・削除されたか、用語集の表が無くなった"

# 追加する用語の種類（ワークスペースの配信元の用語集の種類）
TERMS_KIND = "terms"

# 表の区切りの行のセル（`---`・`:---:` など）
_DELIMITER_CELL = re.compile(r"^:?-+:?$")

# `\|` でない `|`
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


@dataclass(frozen=True, slots=True, kw_only=True)
class GlossaryRow:
    """表の 1 行を用語の値にしたもの。"""

    name: str
    meaning: str
    aliases: tuple[str, ...]
    avoid: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class GlossaryTable:
    """資料の本文の用語集の表のマーカー 1 つ分。"""

    doc_id: str
    # 本文の中のマーカーの順番（1 から。alias_row を持つマーカーは数えない）
    order: int
    rows: tuple[GlossaryRow, ...]
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TableIssue:
    """変更の検知が写さない表・行と理由。"""

    doc_id: str
    # 記録のフォルダからの本文のパス
    file: str
    order: int
    detail: str
    # その資料を照合しない問題か（名前の重なりは偽）
    blocking: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class GlossarySources:
    """全ての資料の用語集の表と、照合しない資料と、写さない表・行。"""

    tables: dict[str, tuple[GlossaryTable, ...]]
    blocked: frozenset[str]
    issues: tuple[TableIssue, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class TermRecord:
    """project-index から参照した用語 1 件と、その用語のバージョン。"""

    item: TermItem
    version: str


def split_words(cell: str) -> tuple[str, ...]:
    """セルを区切り、前後の空白を除いて空の単語と重なりを除いた単語を並びの順で返却する。"""
    words: list[str] = []
    for word in (part.strip() for part in WORD_SEPARATOR.split(cell)):
        if word and word not in words:
            words.append(word)
    return tuple(words)


def parse_glossary_tables(doc_id: str, file: str, markdown: str) -> tuple[list[GlossaryTable], list[TableIssue]]:
    """1 つの資料の本文から、用語集の表のマーカーごとの表と、写さない表を返却する。"""
    tables: list[GlossaryTable] = []
    issues: list[TableIssue] = []
    for args, lines in _marker_ranges(markdown):
        # JSON のオブジェクトとして解析する
        try:
            spec = cast("object", json.loads(args))
        except ValueError as error:
            spec = error
        # alias_row を持つマーカー: 用語集の行を指すだけなので数えない
        if is_dict(spec) and "alias_row" in spec:
            continue
        order = len(tables) + len(issues) + 1

        def issue(detail: str, order: int = order) -> None:
            issues.append(TableIssue(doc_id=doc_id, file=file, order=order, detail=detail, blocking=True))

        if not is_dict(spec):
            issue(f"JSON を読めません: {spec}")
            continue
        table = _first_table(lines)
        # 範囲に表が無い
        if table is None:
            issue("範囲に表がありません")
            continue
        header, body = table
        columns = _columns(spec)
        missing = [name for name in columns.values() if name is not None and name not in header]
        # マーカーが指定した列が表に無い
        if missing:
            issue(f"列がありません: {'、'.join(missing)}")
            continue
        tables.append(
            GlossaryTable(doc_id=doc_id, order=order, rows=tuple(_rows(header, body, columns)), tags=_tags(spec))
        )
    return tables, issues


def collect_glossary_tables(docs: Sequence[DocItem], bodies: dict[str, str]) -> GlossarySources:
    """取り下げていない資料の Markdown の本文から用語集の表を集め、先の表と同じ名前の行を除く。"""
    tables: dict[str, tuple[GlossaryTable, ...]] = {}
    blocked: set[str] = set()
    issues: list[TableIssue] = []
    seen: dict[str, str] = {}
    for doc in sorted(docs, key=_id_number):
        body = doc.get("body")
        # 取り下げた資料・HTML の本文は照合しない
        if doc.get("withdrawn") is True or not isinstance(body, str) or not body.endswith(".md"):
            continue
        doc_id = str(doc.get("id"))
        found, doc_issues = parse_glossary_tables(doc_id, body, bodies.get(body, ""))
        issues.extend(doc_issues)
        # 使用できない表を持つ資料: 照合せず、紐づく用語も変えない
        if doc_issues:
            blocked.add(doc_id)
            continue
        kept: list[GlossaryTable] = []
        for table in found:
            rows: list[GlossaryRow] = []
            for row in table.rows:
                # 先の表と同じ名前の行: 写さずに点検が通知する
                if row.name in seen:
                    issues.append(
                        TableIssue(
                            doc_id=doc_id,
                            file=body,
                            order=table.order,
                            detail=f"{row.name} は {seen[row.name]} の表の行と重なります",
                            blocking=False,
                        )
                    )
                    continue
                seen[row.name] = doc_id
                rows.append(row)
            kept.append(GlossaryTable(doc_id=doc_id, order=table.order, rows=tuple(rows), tags=table.tags))
        if kept:
            tables[doc_id] = tuple(kept)
    return GlossarySources(tables=tables, blocked=frozenset(blocked), issues=tuple(issues))


def plan_glossary(
    sources: GlossarySources, terms: list[TermRecord], new_ids: Callable[[int], list[str]]
) -> list[dict[str, object]]:
    """用語集の表と用語集を照合し、変わる用語だけの write_docs の操作を返却する。"""
    operations: list[dict[str, object]] = []
    pending_rows: list[tuple[str, GlossaryRow, tuple[str, ...]]] = []
    unbound = {_title(record.item): record for record in terms if not record.item.get("source_doc")}
    for doc_id, tables in sources.tables.items():
        rows = [(row, table.tags) for table in tables for row in table.rows]
        bound = {_title(record.item): record for record in terms if record.item.get("source_doc") == doc_id}
        unmatched: list[tuple[GlossaryRow, tuple[str, ...]]] = []
        # 1. 名前で照合し、手で追加した同じ名前の用語に紐づける
        for row, tags in rows:
            record = bound.pop(row.name, None)
            if record is None and row.name in unbound:
                record = unbound.pop(row.name)
            if record is None:
                unmatched.append((row, tags))
                continue
            # 2. 名前が一致した用語を表の値にする
            _append(operations, _update(record, row, tags, doc_id=doc_id))
        # 3. 行が無くなった用語: 意味が同じ行が 1 つだけなら名前の変更、それ以外は取り下げ
        for record in bound.values():
            same = [(row, tags) for row, tags in unmatched if row.meaning == record.item.get("meaning")]
            if len(same) == 1:
                row, tags = same[0]
                unmatched.remove(same[0])
                _append(operations, _update(record, row, tags, doc_id=doc_id, renamed_from=_title(record.item)))
            else:
                _append(operations, _withdraw(record, ROW_REMOVED_REASON))
        pending_rows.extend((doc_id, row, tags) for row, tags in unmatched)
    # 4. 残った行を追加する
    if pending_rows:
        for new_id, (doc_id, row, tags) in zip(new_ids(len(pending_rows)), pending_rows, strict=True):
            operations.append({"op": "create", "kind": TERMS_KIND, "id": new_id, "data": _new_term(new_id, row, tags, doc_id)})
    # 5. 元の資料が無くなった用語を取り下げにする（使用できない表を持つ資料の用語は変えない）
    for record in terms:
        source = record.item.get("source_doc")
        if source and source not in sources.tables and source not in sources.blocked:
            _append(operations, _withdraw(record, SOURCE_REMOVED_REASON))
    return operations


def _marker_ranges(markdown: str) -> list[tuple[str, list[str]]]:
    """コードブロックの外の用語集の表のマーカーごとに、JSON の部分と範囲の行を返却する。"""
    ranges: list[tuple[str, list[str]]] = []
    fence: str | None = None
    current: tuple[str, list[str]] | None = None
    for line in markdown.splitlines():
        opened = FENCE_OPEN.match(line.strip())
        # コードブロックの中: 閉じる行まで飛ばす
        if fence is not None:
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence):
                fence = None
            continue
        if opened:
            fence = opened.group(1)
            continue
        # 範囲の中: 終了のマーカーまで行を集める
        if current is not None:
            if GLOSSARY_CLOSE.match(line):
                ranges.append(current)
                current = None
            else:
                current[1].append(line)
            continue
        start = GLOSSARY_OPEN.match(line)
        if start:
            current = (start.group("args"), [])
    # 終了のマーカーが無い: 本文の末尾までを範囲にする
    if current is not None:
        ranges.append(current)
    return ranges


def _cells(line: str) -> list[str]:
    """表の行をセルに区切る。"""
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return [cell.strip().replace("\\|", "|") for cell in _CELL_SPLIT.split(text)]


def _first_table(lines: list[str]) -> tuple[list[str], list[list[str]]] | None:
    """範囲の最初の表の見出しと本体の行を返却する。無ければ None。"""
    for index in range(len(lines) - 1):
        if not lines[index].strip().startswith("|"):
            continue
        delimiter = _cells(lines[index + 1])
        # 見出しの次が区切りの行でない: 表でない
        if not lines[index + 1].strip().startswith("|") or not all(_DELIMITER_CELL.match(cell) for cell in delimiter):
            continue
        body: list[list[str]] = []
        for line in lines[index + 2 :]:
            if not line.strip().startswith("|"):
                break
            body.append(_cells(line))
        return _cells(lines[index]), body
    return None


def _columns(spec: dict[str, object]) -> dict[str, str | None]:
    """マーカーの JSON から、名前・意味・別名・やめた言い方の列名を返却する（指定が無い列は None）。"""

    def column(key: str) -> str | None:
        value = spec.get(key)
        return str(value["column"]) if is_dict(value) and "column" in value else None

    return {"term": column("term"), "meaning": column("meaning"), "aliases": column("aliases"), "avoid": column("avoid")}


def _rows(header: list[str], body: list[list[str]], columns: dict[str, str | None]) -> list[GlossaryRow]:
    """本体の行から、名前が空でない行を GlossaryRow にする。"""

    def cell(cells: list[str], name: str | None) -> str:
        if name is None:
            return ""
        index = header.index(name)
        return cells[index] if index < len(cells) else ""

    rows: list[GlossaryRow] = []
    for cells in body:
        name = cell(cells, columns["term"])
        if not name:
            continue
        rows.append(
            GlossaryRow(
                name=name,
                meaning=cell(cells, columns["meaning"]),
                aliases=split_words(cell(cells, columns["aliases"])),
                avoid=split_words(cell(cells, columns["avoid"])),
            )
        )
    return rows


def _tags(spec: dict[str, object]) -> tuple[str, ...]:
    """マーカーの tags のうち空でない文字列を返却する。"""
    values = spec.get("tags")
    if not is_list(values):
        return ()
    return tuple(value for value in values if isinstance(value, str) and value)


def _id_number(doc: Mapping[str, object]) -> int:
    """`A-12` の構造の ID の番号を返却する（読めなければ 0）。"""
    match = re.match(r"^[A-Z]+-(\d+)$", str(doc.get("id")))
    return int(match.group(1)) if match else 0


def _title(item: Mapping[str, object]) -> str:
    """用語の名前を前後の空白を除いて返却する。"""
    return str(item.get("title", "")).strip()


def _merged(first: list[str], second: list[str]) -> list[str]:
    """重なりを除いて 2 つの並びをつなぐ。"""
    result = list(first)
    for value in second:
        if value not in result:
            result.append(value)
    return result


def _tag_names(values: object) -> list[str]:
    """用語のタグ（名前の文字列か、project-index が返却する名前のオブジェクトの並び）を名前の並びにする。"""
    names: list[str] = []
    for value in values if is_list(values) else []:
        name = value.get("name") if is_dict(value) else value
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names


def _update(
    record: TermRecord,
    row: GlossaryRow,
    tags: tuple[str, ...],
    *,
    doc_id: str,
    renamed_from: str | None = None,
) -> dict[str, object]:
    """用語を表の行の値にする update の操作を返却する（変わらなければ set・unset が空）。"""
    item = record.item
    renamed = list(item.get("renamed_from") or [])
    if renamed_from is not None and renamed_from not in renamed:
        renamed.append(renamed_from)
    wanted: dict[str, object] = {
        "title": row.name,
        "meaning": row.meaning,
        "aliases": list(row.aliases),
        "avoid": _merged(list(row.avoid), renamed),
        "tags": _merged(_tag_names(item.get("tags")), list(tags)),
        "source_doc": doc_id,
        "renamed_from": renamed,
    }
    changes: dict[str, object] = {}
    unset: list[str] = []
    for key, value in wanted.items():
        # タグは project-index が名前のオブジェクトで返却するので、名前の並びで比べる
        current = _tag_names(item.get(key)) if key == "tags" else item.get(key)
        # 空の並びはキーを持たない
        if value == []:
            if current not in (None, []):
                unset.append(key)
            continue
        if current != value:
            changes[key] = value
    # 取り下げていれば取り下げを解く
    unset.extend(key for key in ("withdrawn", "reason") if key in item)
    return {"op": "update", "id": item["id"], "expected_version": record.version, "set": changes, "unset": unset}


def _withdraw(record: TermRecord, reason: str) -> dict[str, object] | None:
    """用語を取り下げにする update の操作を返却する（取り下げ済みなら None）。"""
    if record.item.get("withdrawn") is True:
        return None
    return {
        "op": "update",
        "id": record.item["id"],
        "expected_version": record.version,
        "set": {"withdrawn": True, "reason": reason},
        "unset": [],
    }


def _append(operations: list[dict[str, object]], operation: dict[str, object] | None) -> None:
    """変わるものがある操作だけを追加する。"""
    if operation is not None and (operation["set"] or operation["unset"]):
        operations.append(operation)


def _new_term(new_id: str, row: GlossaryRow, tags: tuple[str, ...], doc_id: str) -> dict[str, object]:
    """表の行から追加する用語を作る（空の並びはキーを持たない）。"""
    data: dict[str, object] = {"id": new_id, "title": row.name, "meaning": row.meaning}
    if row.aliases:
        data["aliases"] = list(row.aliases)
    if row.avoid:
        data["avoid"] = list(row.avoid)
    if tags:
        data["tags"] = list(tags)
    data["source_doc"] = doc_id
    return data
