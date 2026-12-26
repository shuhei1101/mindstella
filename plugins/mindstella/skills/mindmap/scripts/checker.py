"""スキーマ違反・ID の重複・参照切れ・本文のずれ・変更履歴のずれの点検（読み込むだけで、ファイルを書き込まない）。"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import quote, unquote

from comments import COMMENTS_FILE, DRAFTS_FILE, load_comments, load_drafts
from errors import ItemNotFoundError, SchemaMismatchError
from glossary_tables import FENCE_OPEN, collect_glossary_tables
from history import (
    CHANGES_FILE,
    Changes,
    apply_body_diff,
    load_changes,
    load_item_history,
    removed_items,
)
from kinds import BODY_REF_PREFIX, KINDS, body_root, kind_of_id, workspace_path
from store import (
    Problem,
    Workspace,
    as_ids,
    as_item,
    find_item,
    is_dict,
    is_list,
    read_body,
    related_ids,
    unchecked_items,
    validate_workspace,
)
from text_serve import read_text, resolve_text
from threads import THREADS_FILE, awaiting_posts, load_threads, raw_thread_targets
from workspace_rule import WORKSPACE_RULE_TARGET

if TYPE_CHECKING:
    from collections.abc import Iterator, Mapping
    from collections.abc import Set as AbstractSet
    from pathlib import Path

# 関連の種類を表すキーの頭（`related.depends_on` など）
_RELATED_PREFIX = "related."

# リストの記号・引用の `>` を除いた行の頭（フェンスの行を見分けるため）
_LINE_PREFIX = re.compile(r"^(?:[ \t]*(?:>|[-*+]|\d+[.)])[ \t]?)*[ \t]*")

# インラインコード（同じ数のバッククォートで囲んだ範囲）
_INLINE_CODE = re.compile(r"(`+)(?!`).*?(?<!`)\1(?!`)")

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

# （参照する側の種類, `related` の種類かキー）→ 指してよい種類。表に無い組は持たない
REF_RULES: dict[tuple[str, str], frozenset[str]] = {
    **{
        (kind, f"{_RELATED_PREFIX}{relation}"): frozenset(targets)
        for kind, spec in KINDS.items()
        for relation, targets in spec.relations.items()
    },
    ("decisions", "sources"): frozenset({"logs"}),
    **{(kind, f"{_RELATED_PREFIX}see_also"): frozenset(KINDS) for kind in KINDS},
}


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



def check_workspace(workspace: Workspace) -> list[Problem]:
    """全ての問題をファイル名の順、同じファイルの中は検出した順に返却する。"""
    problems = [
        *validate_workspace(workspace),
        *_check_duplicate_ids(workspace),
        *_check_refs(workspace),
        *_check_bodies(workspace),
        *_check_embedded_files(workspace),
        *_check_threads(workspace),
        *_check_comments(workspace),
        *_check_history(workspace),
        *_check_glossary_tables(workspace),
    ]
    # ワークスペースからの相対パスにしてから、その順に並べる（sorted は安定なので、同じファイルの中は検出した順を保つ）
    relative = [replace(problem, file=workspace_path(problem.file)) for problem in problems]
    return sorted(relative, key=lambda problem: problem.file)


def find_referrers(workspace: Workspace, item_id: str) -> list[str]:
    """1 項目を指している記録を `{ファイル名}: {指している側の ID かキーのパス}: {キー}` の行で返却する（読み込むだけ）。"""
    lines: list[str] = []
    # 種類の順に、ほかの項目の参照のキーが指しているものを検出する
    for kind, spec in KINDS.items():
        for item in workspace.items[kind]:
            # 自分自身の参照は、消えるので指しているうちに入れない
            if item.get("id") == item_id:
                continue
            for rule_kind, key in REF_RULES:
                if rule_kind == kind and item_id in _refs_of(item, key):
                    lines.append(f"{spec.file}: {item.get('id')}: {key}")
    # レビュー中のコメントと下書きが向けている
    lines.extend(
        f"{COMMENTS_FILE}: {comment.id}: target"
        for comment in load_comments(workspace.root).items
        if comment.target == item_id
    )
    lines.extend(
        f"{DRAFTS_FILE}: items[{index}]: target"
        for index, draft in enumerate(load_drafts(workspace.root))
        if draft.target == item_id
    )
    # 取り込み待ちのスレッドが向けている（オープンでもクローズでも。取り込み済みだけのスレッドは記録として残るので取得しない）
    lines.extend(
        f"{THREADS_FILE}: {thread.id}: target"
        for thread in load_threads(workspace.root)
        if awaiting_posts(thread) and thread.target == item_id
    )
    return lines


def _removed_ids(root: Path) -> set[str]:
    """`changes.yaml` に記録した、削除した項目の ID を返却する。読み込めない `changes.yaml` は、削除した項目なしとして扱う（その問題は履歴の点検が返却する）。"""
    try:
        return {removed["id"] for removed in removed_items(load_changes(root))}
    except SchemaMismatchError:
        return set()


def _check_duplicate_ids(workspace: Workspace) -> list[Problem]:
    """同じ ID を 2 つ目以降に持つ項目を `duplicate_id` にする。"""
    problems: list[Problem] = []
    seen: set[str] = set()
    for kind, spec in KINDS.items():
        for index, item in enumerate(unchecked_items(workspace.items[kind])):
            item_id = item.get("id")
            if not isinstance(item_id, str):
                continue
            # 既に出た ID: 2 つ目以降の項目を問題にする
            if item_id in seen:
                problems.append(
                    Problem(
                        kind="duplicate_id",
                        file=spec.file,
                        id=item_id,
                        key=f"items[{index}].id",
                        detail=f"ID が重複しています: {item_id}",
                    )
                )
            seen.add(item_id)
    return problems


def _check_refs(workspace: Workspace) -> list[Problem]:
    """存在しない ID と、`REF_RULES` に合わない種類の ID を指す参照を `broken_ref` にする。"""
    existing = {kind: {item.get("id") for item in workspace.items[kind]} for kind in KINDS}
    problems: list[Problem] = []
    for kind, spec in KINDS.items():
        for item in unchecked_items(workspace.items[kind]):
            raw_id = item.get("id")
            item_id = raw_id if isinstance(raw_id, str) else None
            related = item.get("related")
            # 関連は要素ごとに、種類の組で指してよい種類を引く
            for index, entry in enumerate(related if is_list(related) else []):
                if not is_dict(entry):
                    continue
                to = entry.get("to")
                if not isinstance(to, str):
                    continue
                allowed = REF_RULES.get((kind, f"{_RELATED_PREFIX}{entry.get('type')}"))
                # その種類が持てない関連の種類
                if allowed is None:
                    detail: str | None = f"使えない関連の種類: {entry.get('type')}"
                else:
                    detail = _ref_error(to, allowed, existing)
                if detail is not None:
                    problems.append(
                        Problem(
                            kind="broken_ref",
                            file=spec.file,
                            id=item_id,
                            key=f"related[{index}].to",
                            detail=detail,
                        )
                    )
            # 出典（sources）は種類の組でそのまま引く
            sources_allowed = REF_RULES.get((kind, "sources"))
            if sources_allowed is None:
                continue
            for ref in as_ids(item.get("sources")):
                detail = _ref_error(ref, sources_allowed, existing)
                if detail is not None:
                    problems.append(
                        Problem(
                            kind="broken_ref",
                            file=spec.file,
                            id=item_id,
                            key="sources",
                            detail=detail,
                        )
                    )
    return problems


def _check_bodies(workspace: Workspace) -> list[Problem]:
    """指す本文が無い項目と、どこからも指されない `docs/*.md`・`docs/*.html` を検出する。"""
    problems: list[Problem] = []
    referenced: set[str] = set()
    for kind, spec in KINDS.items():
        for index, item in enumerate(workspace.items[kind]):
            body = item.get("body")
            if not isinstance(body, str):
                continue
            # 前のバージョンの形式（docs/ の無いファイル名）はスキーマの問題として検出するので、本文の有無は見ない
            if "/" not in body:
                referenced.add(f"{BODY_REF_PREFIX}{body}")
                continue
            referenced.add(body)
            # body が指す本文のファイルが無い
            if read_body(workspace, body) is None:
                problems.append(
                    Problem(
                        kind="missing_body",
                        file=spec.file,
                        id=item.get("id"),
                        key=f"items[{index}].body",
                        detail=f"本文がありません: {body}",
                    )
                )
    body_dir = body_root(workspace.root)
    # どの項目の body にも無い本文は、どこからも指されていない
    paths = [*body_dir.glob("*.md"), *body_dir.glob("*.html")] if body_dir.is_dir() else []
    for path in sorted(paths):
        if f"{BODY_REF_PREFIX}{path.name}" not in referenced:
            problems.append(
                Problem(
                    kind="orphan_body",
                    file=f"{BODY_REF_PREFIX}{path.name}",
                    id=None,
                    key=None,
                    detail="どの項目の body からも指されていません",
                )
            )
    return problems


def _check_glossary_tables(workspace: Workspace) -> list[Problem]:
    """資料の用語集の表のうち、変更の検知が用語を登録しない表・行を検出する。"""
    docs = [as_item(item, "docs") for item in workspace.items["docs"]]
    bodies: dict[str, str] = {}
    for item in docs:
        body = item.get("body")
        # Markdown の本文だけを照合の材料にする（無い本文は空の本文として扱う）
        if isinstance(body, str) and body.endswith(".md"):
            bodies[body] = read_body(workspace, body) or ""
    sources = collect_glossary_tables(docs, bodies)
    return [
        Problem(kind="glossary_table", file=issue.file, id=issue.doc_id, key=f"glossary[{issue.order}]", detail=issue.detail)
        for issue in sources.issues
    ]


def _refs_of(item: Mapping[str, object], key: str) -> list[str]:
    """`related.{種類}` はその種類の関連の相手、それ以外はそのキーの ID の並びを返却する。"""
    if key.startswith(_RELATED_PREFIX):
        return related_ids(item, key.removeprefix(_RELATED_PREFIX))
    return as_ids(item.get(key))


def _ref_error(ref: str, allowed: frozenset[str], existing: Mapping[str, AbstractSet[object]]) -> str | None:
    """参照が指してはいけない種類か、存在しない ID なら理由を返却する（正しければ None）。"""
    ref_kind = kind_of_id(ref)
    # 指してよい種類でない
    if ref_kind is None or ref_kind not in allowed:
        return f"指してはいけない種類: {ref}"
    # その種類に ID が無い
    if ref not in existing[ref_kind]:
        return f"存在しない ID: {ref}"
    return None


def _check_comments(workspace: Workspace) -> list[Problem]:
    """`comments.yaml`・`drafts.yaml` のスキーマ違反を `schema` にする（向けた項目は確認しない）。"""
    problems: list[Problem] = []
    for file, load in ((COMMENTS_FILE, load_comments), (DRAFTS_FILE, load_drafts)):
        try:
            load(workspace.root)
        except SchemaMismatchError as error:
            # 読み込めない・合わない: `{ファイル名}: {キーのパス}: {理由}` の行を、パスと理由に分けて `schema` にする
            problems.extend(
                Problem(
                    kind="schema",
                    file=file,
                    id=None,
                    key=line.split(": ", 2)[1],
                    detail=line.split(": ", 2)[2],
                )
                for line in error.lines
            )
    return problems


def _check_embedded_files(workspace: Workspace) -> list[Problem]:
    """Markdown の本文が画像の記法で指すワークスペースの中のファイルが無いものを `missing_file` にする。"""
    problems: list[Problem] = []
    body_dir = body_root(workspace.root)
    for kind in KINDS:
        for item in workspace.items[kind]:
            body = item.get("body")
            # Markdown の本文だけを確認する（前のバージョンの形式の body はスキーマの問題として検出する）
            if not isinstance(body, str) or not body.endswith(".md") or "/" not in body:
                continue
            markdown = read_body(workspace, body)
            # 本文が無いものは _check_bodies が missing_body にする
            if markdown is None:
                continue
            for written in embedded_paths(markdown):
                # `#`・`?` より後ろは再生位置などで、ファイルのパスに含めない
                file_part = re.split(r"[#?]", written, maxsplit=1)[0]
                if (body_dir / unquote(file_part)).is_file():
                    continue
                problems.append(
                    Problem(
                        kind="missing_file",
                        file=body,
                        id=item.get("id"),
                        key=None,
                        detail=written,
                    )
                )
    return problems


def _lines_outside_code(markdown: str) -> Iterator[tuple[int, str]]:
    """Markdown のフェンス・字下げのコードの行と空行を飛ばし、1 始まりの行の番号と、行内のコードを除いた行を返却する。"""
    # 開いているフェンスの記号と、閉じるのに要る数
    fence: tuple[str, int] | None = None
    # 直前の行が空行か字下げのコードの行（字下げのコードを始められる）
    code_may_start = True
    for number, line in enumerate(markdown.split("\n"), start=1):
        stripped = _LINE_PREFIX.sub("", line, count=1)
        # フェンスの中と、フェンスを閉じる行は飛ばす
        if fence is not None:
            symbol, count = fence
            if re.fullmatch(rf"{re.escape(symbol)}{{{count},}}[ \t]*", stripped):
                fence = None
            continue
        opened = FENCE_OPEN.match(stripped)
        # フェンスを開く行は飛ばす
        if opened is not None:
            fence = (opened[1][0], len(opened[1]))
            continue
        indented = code_may_start and re.match(r"^( {4}|\t)", line) is not None
        code_may_start = line.strip() == "" or indented
        # 字下げのコードの行と空行は飛ばす
        if indented or line.strip() == "":
            continue
        yield number, _INLINE_CODE.sub("", line)


def embedded_paths(markdown: str) -> list[str]:
    """Markdown から、コードの外部の画像の記法 `![…](パス)` の相対パスを、記載した順に取得する。"""
    paths: list[str] = []
    for _, line in _lines_outside_code(markdown):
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
    outside = list(_lines_outside_code(markdown))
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


def _check_threads(workspace: Workspace) -> list[Problem]:
    """`threads.yaml` のスキーマ違反を `schema`、無い項目への `target` を `broken_ref` にする。"""
    try:
        threads = load_threads(workspace.root)
    except SchemaMismatchError as error:
        # 読み込めない・合わない: `{ファイル名}: {キーのパス}: {理由}` の行を、パスと理由に分けて `schema` にし、読み込める範囲のスレッドの参照切れも検出する
        return [
            Problem(
                kind="schema",
                file=THREADS_FILE,
                id=None,
                key=line.split(": ", 2)[1],
                detail=line.split(": ", 2)[2],
            )
            for line in error.lines
        ] + _check_thread_targets(workspace, raw_thread_targets(workspace.root))
    # 項目を指すスレッドだけを確認する
    return _check_thread_targets(
        workspace,
        [
            (thread.id, thread.target, bool(awaiting_posts(thread)))
            for thread in threads
            if thread.target is not None
        ],
    )


def _check_thread_targets(
    workspace: Workspace, targets: list[tuple[str, str, bool]]
) -> list[Problem]:
    """（スレッドの ID・向けた項目・取り込み待ちか）のうち、向けた項目が無いものを `broken_ref` にする。"""
    problems: list[Problem] = []
    removed_ids = _removed_ids(workspace.root)
    for thread_id, target, waiting in targets:
        # 取り込み待ちでないスレッドが削除した項目を指す: 記録として残るので取得しない
        if not waiting and target in removed_ids:
            continue
        # ワークスペースルールへ向けたスレッドは項目を指さない
        if target == WORKSPACE_RULE_TARGET:
            continue
        try:
            find_item(workspace, target)
        except ItemNotFoundError:
            # 向けた項目が無い: 参照切れにする
            problems.append(
                Problem(
                    kind="broken_ref",
                    file=THREADS_FILE,
                    id=thread_id,
                    key="target",
                    detail=f"存在しない ID: {target}",
                )
            )
    return problems


def _check_history(workspace: Workspace) -> list[Problem]:
    """`changes.yaml` のスキーマ違反・参照切れと、今の本文に該当しない変更履歴を検出する。"""
    problems: list[Problem] = []
    try:
        changes = load_changes(workspace.root)
    except SchemaMismatchError as error:
        # 読み込めない・合わない: 行を `schema` にして、参照切れは確認しない
        problems.extend(
            Problem(
                kind="schema",
                file=CHANGES_FILE,
                id=None,
                key=line.split(": ", 2)[1],
                detail=line.split(": ", 2)[2],
            )
            for line in error.lines
        )
    else:
        problems.extend(_missing_change_refs(workspace, changes))
    problems.extend(_stale_histories(workspace))
    return problems


def _missing_change_refs(workspace: Workspace, changes: Changes) -> list[Problem]:
    """まとまりと、まだまとめていない変更が指す ID のうち、項目が無いものを `broken_ref` にする。"""
    existing = {item.get("id") for kind in KINDS for item in workspace.items[kind]}
    # 削除した項目の ID は、項目が無くても参照切れにしない
    existing.update(removed["id"] for removed in removed_items(changes))
    groups = [
        *(
            (change_set["id"], f"sets[{index}].{key}", change_set[key])
            for index, change_set in enumerate(changes["sets"])
            for key in ("added", "changed")
        ),
        *((None, f"pending.{key}", changes["pending"][key]) for key in ("added", "changed")),
    ]
    return [
        Problem(
            kind="broken_ref",
            file=CHANGES_FILE,
            id=owner,
            key=key,
            detail=f"存在しない ID: {ref}",
        )
        for owner, key, ids in groups
        for ref in ids
        if ref not in existing
    ]


def _stale_histories(workspace: Workspace) -> list[Problem]:
    """本文を持つ項目の変更履歴を今の本文へ新しい順に適用し、該当しなくなる回を `stale_history` にする。"""
    problems: list[Problem] = []
    rows = load_item_history(workspace.root)
    for kind, spec in KINDS.items():
        for item in workspace.items[kind]:
            name = item.get("body")
            text = read_body(workspace, name) if isinstance(name, str) else None
            history = rows.get(str(item.get("id")), {}).get("history")
            # 本文か変更履歴が無い項目は確認するものが無い
            if text is None or not isinstance(history, list):
                continue
            for position, entry in enumerate(history):
                # 本文を変えていない回は、本文を戻さない
                if "body_diff" not in entry:
                    continue
                restored = apply_body_diff(text, entry["body_diff"])
                # 差分が本文に該当しない: この回より前の本文を出せない
                if restored is None:
                    problems.append(
                        Problem(
                            kind="stale_history",
                            file=spec.file,
                            id=item.get("id"),
                            key=f"history[{position}].body_diff",
                            detail=f"本文に当たりません。この回より前の本文の差分を出せません: {name}",
                        )
                    )
                    break
                text = restored
    return problems
