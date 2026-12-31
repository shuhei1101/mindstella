"""スレッド（`threads.yaml`）を読み書きする。鍵は呼ぶ側が取る。"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, replace
from typing import TYPE_CHECKING, Literal, cast

import yaml
from jsonschema import Draft202012Validator

from mindstella.features.claude_md.claude_md import find_target
from mindstella.shared.errors import (
    ArgumentError,
    FeedbackTargetMissingError,
    ItemNotFoundError,
    MindmapError,
    SchemaMismatchError,
    ThreadClosedError,
    ThreadCloseRejectedError,
    ThreadKeepRejectedError,
    ThreadNotFoundError,
)
from mindstella.shared.kinds import Kind, kind_of_id, records_root
from mindstella.shared.store import (
    SCHEMA_DIR,
    THREADS_FILE,
    WHOLE_PATH,
    NowFn,
    Workspace,
    as_dict,
    as_dicts,
    as_list,
    as_str,
    as_str_or_none,
    dump_yaml,
    find_item,
    format_path,
    is_dict,
    is_list,
    load_yaml_text,
    now_utc,
    read_kind_items,
    remove_files,
    schema_errors,
    write_failed,
    write_temp,
)
from mindstella.shared.workspace_rule import (
    CLAUDE_MD_TARGET_PREFIX,
    claude_md_name,
    is_claude_md_target,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
    from pathlib import Path

    from mindstella.features.claude_md.claude_md import ClaudeMdFile, FindClaudeMd
    from mindstella.shared.record_types import LocationRecord

logger = logging.getLogger("threads")

# `SCHEMA_DIR` の下のスレッドのスキーマのファイル名
THREADS_SCHEMA = "threads.schema.json"

# 本文の上限（前後の空白を除いた文字数。非機能要件の「送信の本文の長さ」）
MAX_BODY_CHARS = 10000

# 要約と状態を変える理由の上限（前後の空白を除いた文字数。非機能要件の「スレッドの要約と理由の長さ」）
MAX_SUMMARY_CHARS = 400

# スレッドの ID の頭の文字（項目の種類とコメントの頭の文字と重ならない）
THREAD_ID_PREFIX = "TH"

# 一覧の `head`（最初の書き込みの先頭）の文字数
HEAD_CHARS = 80

# AI の書き込みの本文で、公開するときに追加したまとまりの差分へ書き換えるリンクの断片
NEXT_DIFF_FRAGMENT = "#diff=next"

# 状態の記録の種類（変えた後の状態ごと）
_EVENT_KINDS: dict[str, Literal["closed", "reopened"]] = {"closed": "closed", "open": "reopened"}


@dataclass(frozen=True, slots=True, kw_only=True)
class PostFeedback:
    """利用者の書き込みの、指摘をタスクに登録したかの指定。"""

    # pending は未指定、registered はタスクに登録した、none は登録する指摘が無い
    status: Literal["pending", "registered", "none"]
    # 登録したタスクの ID（registered 以外は None で、キーを書き込まない）
    tasks: list[str] | None = None
    # 指定した日時（pending では None で、キーを書き込まない）
    at: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class Post:
    """スレッドの書き込み 1 件。"""

    # `{スレッドの ID}-{連番}`
    id: str
    author: Literal["user", "ai"]
    # 前後の空白を除いた本文
    body: str
    created: str
    # AI の既読
    read: bool
    # 利用者の既読（AI の書き込みは偽で追加し、利用者の書き込みは真で追加する。画面で開くと真になる）
    seen: bool
    # 利用者の書き込みを AI が取り込んだ日時（取り込んでいなければ None。AI の書き込みはキーを書き込まない）
    taken: str | None = None
    # 送信したレビュー中のコメントの ID（まとめて送信する途中で落ちたとき二重に追加しないために持つ。無ければキーを書き込まない）
    comment: str | None = None
    # 利用者の画面に公開したか（AI の書き込みは偽で追加し、commit で真にする。真はキーを書き込まない）
    published: bool = True
    # 利用者の書き込みの、指摘の登録の指定（記録が無ければ None で、キーを書き込まない。AI の書き込みは常に None）
    feedback: PostFeedback | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ThreadEvent:
    """クローズかオープンへの戻しの 1 件。"""

    kind: Literal["closed", "reopened"]
    author: Literal["user", "ai"]
    # 理由（持たなければ None で、`null` と書き込む）
    reason: str | None
    created: str
    # 利用者の画面に公開したか（AI の記録は偽で追加し、commit で真にする。真はキーを書き込まない）
    published: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class PublishedValues:
    """公開済みのスレッドの、AI が書き換える前の要約とタグ。"""

    summary: str | None
    tags: list[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class Keep:
    """スレッドをオープンのまま残すと決めた指定。"""

    author: Literal["user", "ai"]
    # 理由（利用者の指定では None で、`null` と書き込む）
    reason: str | None
    created: str
    # 決めた時点の最後の書き込みの ID（AI は公開していないものを含めた最後、利用者は公開したものの最後）
    last_post: str
    # 利用者の画面に公開したか（AI の指定は偽で追加し、commit で真にする。真はキーを書き込まない）
    published: bool = True


@dataclass(frozen=True, slots=True, kw_only=True)
class StatusChange:
    """`set_thread_status` の結果。"""

    # 状態か残す指定を変えたか
    changed: bool
    # 呼んだ後に有効な残す指定を持つか（利用者には公開した範囲で決める）
    kept: bool
    # 取り込み済みにした書き込みの ID
    taken: list[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class ThreadReply:
    """`reply_thread` の結果。"""

    # 追加した書き込みの ID
    post: str
    created: str
    # 取り込み済みにした書き込みの ID
    taken: list[str]


@dataclass(frozen=True, slots=True, kw_only=True)
class Thread:
    """`threads.yaml` の 1 件。"""

    id: str
    status: Literal["open", "closed"]
    tags: list[str]
    # 要約（まだ書き込んでいなければ None で、`null` と書き込む）
    summary: str | None
    posts: list[Post]
    events: list[ThreadEvent]
    # 向けた項目の ID（項目に紐づかないスレッドは None で、キーを書き込まない）
    target: str | None = None
    # 最初の書き込みに添えた箇所（持たなければ None で、キーを書き込まない）
    loc: LocationRecord | None = None
    # 利用者の画面に公開したか（AI が立てたスレッドは偽で追加し、commit で真にする。真はキーを書き込まない）
    published: bool = True
    # 公開済みのスレッドの要約・タグを AI が書き換えたときの、書き換える前の値（利用者の画面はこれを出す）
    published_values: PublishedValues | None = None
    # 残す指定（無効になったものも持つ。有効かは valid_keep で決める。持たなければ None で、キーを書き込まない）
    keep: Keep | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class UserPostInput:
    """まとめて送信するレビュー中のコメント 1 件を、スレッドへ追加する構造にしたもの。"""

    # レビュー中のコメントの ID
    comment: str
    # 返信先のスレッドの ID（新規スレッドの最初の書き込みは None）
    thread: str | None
    # 新規スレッドの向けた項目の ID
    target: str | None
    # 新規スレッドの最初の書き込みに添えた箇所
    loc: LocationRecord | None
    body: str


@dataclass(frozen=True, slots=True, kw_only=True)
class SentPost:
    """まとめて送信するの `items[]` の 1 行。"""

    # 送信したレビュー中のコメントの ID
    comment: str
    thread: str
    post: str


def load_threads(root: Path) -> list[Thread]:
    """`threads.yaml` を読み込み、スキーマと突き合わせてスレッドの並びにする。"""
    path = records_root(root) / THREADS_FILE
    # ファイルが無い: スレッド 0 件として扱う
    if not path.is_file():
        return []
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として例外を送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{THREADS_FILE}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error

    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / THREADS_SCHEMA).read_text(encoding="utf-8"))))
    errors = sorted(
        schema_errors(Draft202012Validator(schema), value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って例外を送出する
    if errors:
        raise SchemaMismatchError(
            [
                f"{THREADS_FILE}: {format_path(error.absolute_path)}: {error.message}"
                for error in errors
            ]
        )
    # スキーマの検証を通った値は items にスレッドの辞書の並びを持つ
    items = value.get("items") if is_dict(value) else None
    return [_thread_of(item) for item in items if is_dict(item)] if is_list(items) else []


def raw_thread_targets(root: Path) -> list[tuple[str, str, bool]]:
    """スキーマに合わない `threads.yaml` から、項目を指すスレッドの（ID・向けた項目・取り込み待ちか）を読み込める範囲で取得する。"""
    path = records_root(root) / THREADS_FILE
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        # 読み込めない: 取得できるものが無い
        return []
    items = value.get("items") if is_dict(value) else None
    # スレッドの並びでない: 取得できるものが無い
    if not is_list(items):
        return []
    targets: list[tuple[str, str, bool]] = []
    for item in items:
        if not is_dict(item):
            continue
        thread_id = item.get("id")
        target = item.get("target")
        # ID と向けた項目が文字列のスレッドだけを取得する
        if not (isinstance(thread_id, str) and isinstance(target, str)):
            continue
        posts = item.get("posts")
        # 取り込んでいない利用者の書き込みを 1 件でも持つ
        waiting = is_list(posts) and any(
            is_dict(post) and post.get("author") == "user" and post.get("taken") is None
            for post in posts
        )
        targets.append((thread_id, target, waiting))
    return targets


def awaiting_posts(thread: Thread) -> list[Post]:
    """AI が取り込んでいない利用者の書き込みを書き込んだ順に返却する。"""
    return [post for post in thread.posts if post.author == "user" and post.taken is None]


def valid_keep(thread: Thread) -> Keep | None:
    """有効な残す指定（オープンで、決めた後に書き込みが無い）を返却する。無ければ None。"""
    keep = thread.keep
    # 指定が無い・クローズ済み・決めた後に書き込みがある: 無効
    if keep is None or thread.status != "open" or keep.last_post != thread.posts[-1].id:
        return None
    return keep


def undecided_threads(root: Path) -> list[Thread]:
    """利用者が既読で返信のないオープンのスレッドのうち、残すと決めていないものを ID の番号の順に返却する。"""
    found = [
        thread
        for thread in load_threads(root)
        if thread.status == "open"
        and thread.posts[-1].author == "ai"
        and _all_seen(thread)
        and valid_keep(thread) is None
    ]
    return sorted(found, key=thread_number)


def status_counts(root: Path) -> tuple[int, int, str | None]:
    """利用者が読み込んでいない AI の書き込みの数・取り込み待ちの利用者の書き込みの数・最後の書き込みの日時を返却する。何も書き込まない。"""
    loaded = load_threads(root)
    # 公開していないスレッドと書き込みは数えない
    posts = [post for thread in loaded if thread.published for post in thread.posts if post.published]
    unseen_ai = sum(1 for post in posts if post.author == "ai" and not post.seen)
    awaiting = sum(len(awaiting_posts(thread)) for thread in loaded)
    # 日時は UTC のタイムゾーン付き ISO 8601 で統一されているので、文字列の大小で新しい方を選ぶ
    latest = max((post.created for post in posts), default=None)
    return unseen_ai, awaiting, latest


def list_threads(
    workspace: Workspace,
    *,
    status: Literal["open", "closed", "all"] | None = None,
    tag: str | None = None,
    ai_unread: bool = False,
    awaiting: bool = False,
) -> list[dict[str, object]]:
    """スレッドを状態・タグ・未読・取り込み待ちで絞り、本文を含めないキーだけの行にする。"""
    # 状態を引き渡さない: 取り込み待ちを探すときはクローズも含め、そうでなければオープンだけ
    if status is None:
        status = "all" if awaiting else "open"
    rows: list[tuple[Thread, list[Post], int]] = []
    for thread in load_threads(workspace.root):
        waiting = awaiting_posts(thread)
        unread_count = sum(1 for post in thread.posts if not post.read)
        if status != "all" and thread.status != status:
            continue
        if tag is not None and tag not in thread.tags:
            continue
        # AI が未読のスレッドだけを求められた: 未読が無ければ除く
        if ai_unread and unread_count == 0:
            continue
        if awaiting and not waiting:
            continue
        rows.append((thread, waiting, unread_count))
    rows.sort(key=lambda row: _recency_key(row[0]), reverse=True)
    return [
        {
            "id": thread.id,
            "status": thread.status,
            "tags": thread.tags,
            "summary": thread.summary,
            "head": " ".join(thread.posts[0].body.splitlines())[:HEAD_CHARS],
            "target": thread.target,
            "target_title": _title_of(workspace, thread.target),
            "last_author": thread.posts[-1].author,
            "last_at": thread.posts[-1].created,
            "posts": len(thread.posts),
            "ai_unread": unread_count,
            "awaiting": len(waiting),
            "seen": _all_seen(thread),
            "keep": _keep_dict(valid_keep(thread)),
            "published": _fully_published(thread),
        }
        for thread, waiting, unread_count in rows
    ]


def titles_in(root: Path, targets: Collection[str]) -> dict[str, str | None]:
    """向けた項目の ID からタイトルへの対応を、必要な種類の YAML だけを 1 回ずつ読み込んで作る。"""
    # 種類が決まらない ID と、消えた項目はタイトルを持たない
    titles: dict[str, str | None] = dict.fromkeys(targets)
    # CLAUDE.md は記録の項目でないため、ファイルの名前をタイトルにする
    titles.update({target: claude_md_name(target) for target in titles if is_claude_md_target(target)})
    kinds: set[Kind | None] = {kind_of_id(target) for target in titles if not is_claude_md_target(target)}
    for kind in kinds:
        # ID の形式が種類に該当しない
        if kind is None:
            continue
        for item in read_kind_items(root, kind):
            item_id = as_str_or_none(item.get("id"))
            # 向けた項目: タイトルを入れる
            if item_id is not None and item_id in titles:
                titles[item_id] = as_str_or_none(item.get("title"))
    return titles


def view_thread(
    thread: Thread, titles: Mapping[str, str | None], *, unread_only: bool = True
) -> tuple[dict[str, object], list[str]]:
    """スレッド 1 件を読み込む構造にし、返却した書き込みのうち未読の ID を添える。"""
    shown = [post for post in thread.posts if not (unread_only and post.read)]
    view: dict[str, object] = {
        "id": thread.id,
        "status": thread.status,
        "tags": thread.tags,
        "summary": thread.summary,
        "target": thread.target,
        "target_title": None if thread.target is None else titles.get(thread.target),
        "loc": thread.loc,
        "published": thread.published,
        "posts": [
            {
                "id": post.id,
                "author": post.author,
                "body": post.body,
                "created": post.created,
                "read": post.read,
                "taken": post.taken,
                "published": post.published,
                "feedback": _feedback_dict(post.feedback),
            }
            for post in shown
        ],
        "omitted_posts": len(thread.posts) - len(shown),
        "events": [{**_event_dict(event), "published": event.published} for event in thread.events],
    }
    return view, [post.id for post in shown if not post.read]


def mark_read(root: Path, post_ids: Mapping[str, Collection[str]]) -> None:
    """スレッドごとに、引き渡した書き込みの `read` を真にし、1 回で書き込む。変わるものが無ければ書き込まない。"""
    current = load_threads(root)
    updated: list[Thread] = []
    changed = False
    for thread in current:
        ids = set(post_ids.get(thread.id, ()))
        # 引き渡した書き込みのうち、まだ未読のもの（鍵を取るまでに追加された書き込みは変えない）
        unread = {post.id for post in thread.posts if post.id in ids and not post.read}
        # 既読にする書き込みが無い: そのまま残す
        if not unread:
            updated.append(thread)
            continue
        changed = True
        posts = [replace(post, read=True) if post.id in unread else post for post in thread.posts]
        updated.append(replace(thread, posts=posts))
    # 変わったスレッドがある: 1 回で書き込む
    if changed:
        _write_threads(root, updated)


def edit_threads[T](
    root: Path, edits: Sequence[tuple[str, Callable[[Thread], tuple[Thread, T]]]]
) -> list[T | MindmapError]:
    """スレッドの ID と書き換えの並びを順に適用し、変わったスレッドを 1 回で書き込む。適用できない件は例外を結果に入れる。"""
    current = load_threads(root)
    by_id = {thread.id: thread for thread in current}
    results: list[T | MindmapError] = []
    changed: list[str] = []
    rejected = 0
    for thread_id, edit in edits:
        thread = by_id.get(thread_id)
        try:
            # ID のスレッドが無い: この件だけをエラーにする
            if thread is None:
                msg = f"スレッドがありません: {thread_id}"
                raise ThreadNotFoundError(msg)
            updated, result = edit(thread)
        except MindmapError as error:
            results.append(error)
            rejected += 1
            continue
        results.append(result)
        # 書き換えた: 同じ ID の次の件が続きから書き換えられるようにする
        if updated is not thread:
            by_id[thread_id] = updated
            changed.append(thread_id)
    # 変わったスレッドがある: 並びを保って 1 回で書き込む
    if changed:
        _write_threads(root, [by_id[thread.id] for thread in current])
        logger.info("スレッドを書き換えた: %s（適用できなかった件数 %d）", "、".join(changed), rejected)
    return results


def mark_seen(root: Path, thread_id: str) -> list[str]:
    """スレッドの `seen` が偽の書き込みを全て真にし、真にした書き込みの ID を返却する。未読が無ければ書き込まない。"""
    current = load_threads(root)
    thread = _find_published_thread(current, thread_id)
    # 公開していない書き込みは利用者がまだ読めない
    unseen = [post.id for post in thread.posts if not post.seen and post.published]
    # 未読が無い: 書き込まずに空を返却する
    if not unseen:
        return []
    ids = set(unseen)
    posts = [replace(post, seen=True) if post.id in ids else post for post in thread.posts]
    updated = replace(thread, posts=posts)
    _write_threads(root, [updated if one.id == thread_id else one for one in current])
    logger.info("利用者の既読にした: %s %d", thread_id, len(unseen))
    return unseen


def create_thread(
    workspace: Workspace,
    *,
    body: str,
    summary: str,
    tags: list[str] | None = None,
    target: str | None = None,
    now: NowFn = now_utc,
    find_claude_md: FindClaudeMd | None = None,
) -> tuple[str, str, str]:
    """AI の書き込みを最初の 1 件にしたオープンのスレッドを追加する。"""
    text = _check_text("body", body, MAX_BODY_CHARS)
    summary_text = _check_text("summary", summary, MAX_SUMMARY_CHARS)
    checked_tags = _check_tags([] if tags is None else tags)
    # 向ける項目がある: 無ければ ItemNotFoundError にする
    if target is not None and not is_claude_md_target(target):
        find_item(workspace, target)
    # 直下の 2 つ以外の CLAUDE.md: 適用されている一覧に無ければ ItemNotFoundError にする
    elif target is not None and target.startswith(CLAUDE_MD_TARGET_PREFIX):
        require_claude_md(target, () if find_claude_md is None else find_claude_md())

    root = workspace.root
    current = load_threads(root)
    created = now()
    thread_id = f"{THREAD_ID_PREFIX}-{_next_number(current)}"
    post_id = f"{thread_id}-1"
    thread = Thread(
        id=thread_id,
        status="open",
        tags=checked_tags,
        summary=summary_text,
        target=target,
        posts=[
            Post(
                id=post_id,
                author="ai",
                body=text,
                created=created,
                read=True,
                seen=False,
                published=False,
            )
        ],
        events=[],
        published=False,
    )
    _write_threads(root, [*current, thread])
    logger.info("スレッドを立てた: %s %s", thread_id, target)
    return thread_id, post_id, created


def require_claude_md(target: str, files: Sequence[ClaudeMdFile]) -> None:
    """CLAUDE.md の向け先が、適用されている一覧にあるかを確認する。無ければ ItemNotFoundError を送出する。"""
    if find_target(files, target) is None:
        msg = f"適用されている CLAUDE.md にありません: {target}"
        raise ItemNotFoundError(msg)


def reply_thread(
    thread: Thread, *, body: str, summary: str, take: bool = True, at: str
) -> tuple[Thread, ThreadReply]:
    """オープンのスレッドの末尾に AI の書き込みを追加し、要約を書き直し、既読の利用者の書き込みを取り込み済みにする。"""
    text = _check_text("body", body, MAX_BODY_CHARS)
    summary_text = _check_text("summary", summary, MAX_SUMMARY_CHARS)
    # クローズのスレッド: 返信せず、オープンに戻す手段を案内する
    if thread.status == "closed":
        msg = f"スレッド {thread.id} はクローズです。set_thread_status でオープンに戻してから返信してください"
        raise ThreadClosedError(msg)
    # 既読にした利用者の書き込みを取り込み済みにする（追加する書き込みと同じ日時）
    base, taken = _take_read(thread, at) if take else (thread, [])
    post_id = f"{thread.id}-{len(thread.posts) + 1}"
    post = Post(
        id=post_id, author="ai", body=text, created=at, read=True, seen=False, published=False
    )
    updated = replace(
        _keep_published_values(base), summary=summary_text, posts=[*base.posts, post]
    )
    return updated, ThreadReply(post=post_id, created=at, taken=taken)


def set_thread_status(
    thread: Thread,
    *,
    status: str,
    reason: str | None = None,
    author: Literal["user", "ai"],
    take: bool = False,
    at: str,
) -> tuple[Thread, StatusChange]:
    """スレッドをクローズにする・オープンに戻す・オープンのまま残すと決める。変えるものが無ければ引き渡したスレッドを返却する。

    AI がクローズにするか残すときは、取り込み待ちの書き込みが無いことを確認する（クローズでは利用者の未読も確認する）。
    """
    note = _check_status(status, reason, author)
    base = thread
    if author == "user":
        # 利用者からは公開していないスレッドが見えない
        if not thread.published:
            msg = f"スレッドがありません: {thread.id}"
            raise ThreadNotFoundError(msg)
        # 公開していない AI の記録を削除して、利用者が見ている状態から変える
        base = _drop_unpublished_events(thread)
    base, taken = _take_read(base, at) if take else (base, [])

    # 今の残す指定が有効かを、書き手が見ている範囲で決める
    current = _seen_keep(base, author)
    if status == "keep":
        # 同じ書き手が同じ理由で残している: 変えない
        if current is not None and (current.author, current.reason) == (author, note):
            return base, StatusChange(changed=False, kept=True, taken=taken)
        _check_keep(base, author=author)
        updated = _with_keep(base, author=author, reason=note, at=at)
        logger.info("スレッドを残すと決めた: %s %s", thread.id, author)
        return updated, StatusChange(changed=True, kept=True, taken=taken)

    # 利用者がオープンのスレッドの「保持」を解除する
    releases = author == "user" and status == "open" and current is not None
    if base.status == status:
        # 既にその状態: 状態の記録を追加せず、解除のときだけ残す指定を削除する
        updated = replace(base, keep=None) if releases else base
        kept = _seen_keep(updated, author) is not None
        return updated, StatusChange(changed=releases, kept=kept, taken=taken)
    # AI のクローズ: 取り込み待ちと利用者の未読が無いスレッドだけ
    if author == "ai" and status == "closed":
        _check_ai_close(base)
    event = ThreadEvent(
        kind=_EVENT_KINDS[status],
        author=author,
        reason=note,
        created=at,
        published=author != "ai",
    )
    updated = replace(
        base,
        status="closed" if status == "closed" else "open",
        events=[*base.events, event],
        # オープンに戻したら、クローズの前の残す指定を無効のまま残さない
        keep=base.keep if status == "closed" else None,
    )
    logger.info("スレッドの状態を変えた: %s %s %s", thread.id, status, author)
    return updated, StatusChange(changed=True, kept=False, taken=taken)


def update_thread(
    thread: Thread,
    *,
    summary: str | None = None,
    tags: list[str] | None = None,
    take: bool = False,
    at: str,
) -> tuple[Thread, list[str]]:
    """スレッドの要約とタグを置き換え、既読の利用者の書き込みを取り込み済みにする。クローズのスレッドも書き換える。"""
    # 変えるものを何も引き渡していない
    if summary is None and tags is None and not take:
        msg = "summary"
        raise ArgumentError(msg, "summary・tags・take・feedback のどれかを渡してください")
    summary_text = None if summary is None else _check_text("summary", summary, MAX_SUMMARY_CHARS)
    checked_tags = None if tags is None else _check_tags(tags)
    base, taken = _take_read(thread, at) if take else (thread, [])
    # 要約かタグを書き換える: 公開済みのスレッドなら書き換える前の値を残す
    if summary_text is not None or checked_tags is not None:
        base = _keep_published_values(base)
    updated = replace(
        base,
        summary=base.summary if summary_text is None else summary_text,
        tags=base.tags if checked_tags is None else checked_tags,
    )
    return updated, taken


def append_user_posts(
    root: Path, posts: list[UserPostInput], now: NowFn = now_utc
) -> tuple[str, list[SentPost]]:
    """まとめて送信する書き込みを並びの順に追加する。同じコメントの書き込みが既にあれば追加せずにそれを返却する。"""
    current = load_threads(root)
    sent_already = {
        post.comment: (thread.id, post.id)
        for thread in current
        for post in thread.posts
        if post.comment is not None
    }
    by_id = {thread.id: thread for thread in current}
    order = [thread.id for thread in current]
    # 連番は最大 + 1 から振り、削除した番号を再利用しない
    number = _next_number(current) - 1
    sent = ""
    added = False
    result: list[SentPost] = []
    for item in posts:
        existing = sent_already.get(item.comment)
        # 既に送信している: 追加せずにその書き込みを返却する
        if existing is not None:
            logger.warning("既に送っていたコメント: %s %s", item.comment, existing[1])
            result.append(SentPost(comment=item.comment, thread=existing[0], post=existing[1]))
            continue
        # この呼び出しの書き込みは 1 つの日時にそろえる
        if not sent:
            sent = now()
        added = True
        if item.thread is None:
            # 返信先を持たない: オープンのスレッドを作成して、その最初の書き込みにする
            number += 1
            thread_id = f"{THREAD_ID_PREFIX}-{number}"
            post = _user_post(f"{thread_id}-1", item, sent)
            by_id[thread_id] = Thread(
                id=thread_id,
                status="open",
                tags=[],
                summary=None,
                target=item.target,
                loc=item.loc,
                posts=[post],
                events=[],
            )
            order.append(thread_id)
        else:
            # 返信先を持つ: そのスレッドの末尾に追加する
            thread = by_id.get(item.thread)
            # 無いか、利用者からは見えない公開していないスレッド
            if thread is None or not thread.published:
                msg = f"スレッドがありません: {item.thread}"
                raise ThreadNotFoundError(msg)
            # 公開していない AI の状態の記録を削除して、利用者が見ている状態のまま追加する
            thread = _drop_unpublished_events(thread)
            thread_id = thread.id
            post = _user_post(f"{thread_id}-{len(thread.posts) + 1}", item, sent)
            by_id[thread_id] = replace(thread, posts=[*thread.posts, post])
        sent_already[item.comment] = (thread_id, post.id)
        result.append(SentPost(comment=item.comment, thread=thread_id, post=post.id))
    # 追加したものがある: 1 回で置き換える
    if added:
        _write_threads(root, [by_id[thread_id] for thread_id in order])
    return sent, result


def threads_for_preview(workspace: Workspace) -> dict[str, object]:
    """全てのスレッドを画面へ返却する構造にする。AI の既読と取り込み済みは含めず、利用者の既読は含める。"""
    public = [view for view in map(public_view, load_threads(workspace.root)) if view is not None]
    threads = sorted(public, key=_recency_key, reverse=True)
    return {
        "threads": [
            {
                "id": thread.id,
                "status": thread.status,
                "tags": thread.tags,
                "summary": thread.summary,
                "target": thread.target,
                "target_title": _title_of(workspace, thread.target),
                "loc": thread.loc,
                "posts": [
                    {
                        "id": post.id,
                        "author": post.author,
                        "body": post.body,
                        "created": post.created,
                        "seen": post.seen,
                    }
                    for post in thread.posts
                ],
                "events": [_event_dict(event) for event in thread.events],
                "keep": _keep_dict(valid_keep(thread)),
            }
            for thread in threads
        ]
    }


def public_view(thread: Thread) -> Thread | None:
    """スレッドを利用者の画面に出す範囲（公開したものだけ）にする。公開していないスレッドは `None`。"""
    if not thread.published:
        return None
    shown = _drop_unpublished_events(thread)
    values = thread.published_values
    return replace(
        shown,
        posts=[post for post in thread.posts if post.published],
        summary=shown.summary if values is None else values.summary,
        tags=shown.tags if values is None else list(values.tags),
        keep=thread.keep if thread.keep is not None and thread.keep.published else None,
    )


def publish_threads(root: Path, *, set_id: str | None) -> list[str]:
    """公開していないスレッド・書き込み・状態の記録・残す指定と書き換える前の要約とタグを公開し、そのスレッドの ID を返却する。"""
    current = load_threads(root)
    chosen = [thread.id for thread in current if not _fully_published(thread)]
    # 公開するものが無い: 書き込まずに空を返却する
    if not chosen:
        return []
    ids = set(chosen)
    _write_threads(
        root,
        [_published(thread, set_id) if thread.id in ids else thread for thread in current],
    )
    logger.info("スレッドを公開した: %s %s", "、".join(chosen), set_id)
    return chosen


def has_unpublished(root: Path) -> bool:
    """公開するもの（公開していないスレッド・書き込み・状態の記録・残す指定か、書き換える前の要約とタグ）があるかを返却する。"""
    return any(not _fully_published(thread) for thread in load_threads(root))


def reset_unread(root: Path) -> int:
    """全てのスレッドの書き込みの `read` を偽にし、未読に戻した件数を返却する。"""
    current = load_threads(root)
    count = sum(1 for thread in current for post in thread.posts if post.read)
    # 既読が無い: 書き込まずに 0 を返却する
    if count == 0:
        return 0
    _write_threads(
        root,
        [
            replace(thread, posts=[replace(post, read=False) for post in thread.posts])
            for thread in current
        ],
    )
    return count


def record_feedback(
    thread: Thread, feedback: PostFeedback | None, *, taken: Sequence[str], enabled: bool
) -> Thread:
    """取り込んだ書き込みと未指定の書き込みに、指摘の登録の指定を入れる。指定が無く確認が有効なら、取り込んだ書き込みを未指定にする。"""
    # 指定が無い: 確認が有効な場合のみ、取り込んだ書き込みを未指定にする
    if feedback is None:
        return _with_feedback(thread, taken, PostFeedback(status="pending")) if enabled else thread
    targets = [
        post.id
        for post in thread.posts
        if post.id in taken or (post.feedback is not None and post.feedback.status == "pending")
    ]
    # 取り込みも未指定も無い: 最後に取り込んだ書き込み（同じ日時なら後ろのもの）の指定を置き換える
    if not targets:
        done = [(post.taken, at, post.id) for at, post in enumerate(thread.posts) if post.taken is not None]
        if not done:
            raise FeedbackTargetMissingError(thread.id)
        targets = [max(done)[2]]
    return _with_feedback(thread, targets, feedback)


def has_pending_feedback(thread: Thread) -> bool:
    """指摘の登録の指定が無いまま残っている書き込みを持つかを返却する。"""
    return any(post.feedback is not None and post.feedback.status == "pending" for post in thread.posts)


def drop_pending_feedback(root: Path) -> None:
    """全てのスレッドの、未指定の記録を削除する。無ければ書き込まない。"""
    current = load_threads(root)
    if not any(has_pending_feedback(thread) for thread in current):
        return
    _write_threads(
        root,
        [
            _with_feedback(
                thread,
                [post.id for post in thread.posts if post.feedback is not None and post.feedback.status == "pending"],
                None,
            )
            for thread in current
        ],
    )


def _with_feedback(thread: Thread, post_ids: Collection[str], feedback: PostFeedback | None) -> Thread:
    """ID の書き込みの指定を置き換えたスレッドを返却する。該当する書き込みが無ければ、受けたスレッドを返却する。"""
    if not post_ids:
        return thread
    posts = [replace(post, feedback=feedback) if post.id in post_ids else post for post in thread.posts]
    return replace(thread, posts=posts)


def _take_read(thread: Thread, at: str) -> tuple[Thread, list[str]]:
    """既読にした取り込んでいない利用者の書き込みの `taken` に日時を入れ、その ID を返却する。未読の書き込みは取り込み待ちに残す。"""
    posts: list[Post] = []
    taken: list[str] = []
    for post in thread.posts:
        if post.author == "user" and post.read and post.taken is None:
            posts.append(replace(post, taken=at))
            taken.append(post.id)
        else:
            posts.append(post)
    # 取り込むものが無い: 書き換えたと扱わないよう、引き渡したスレッドを返却する
    return (replace(thread, posts=posts), taken) if taken else (thread, taken)


def _fully_published(thread: Thread) -> bool:
    """スレッド・全ての書き込み・状態の記録・残す指定を公開し、書き換える前の要約とタグを持たないかを返却する。"""
    return (
        thread.published
        and thread.published_values is None
        and all(post.published for post in thread.posts)
        and all(event.published for event in thread.events)
        and (thread.keep is None or thread.keep.published)
    )


def _published(thread: Thread, set_id: str | None) -> Thread:
    """スレッド・書き込み・状態の記録・残す指定を公開し、公開する書き込みの次のまとまりの差分のリンクをまとまりの ID にする。"""
    posts = [
        post
        if post.published
        else replace(
            post,
            published=True,
            body=post.body
            if set_id is None
            else post.body.replace(NEXT_DIFF_FRAGMENT, f"#diff={set_id}"),
        )
        for post in thread.posts
    ]
    events = [event if event.published else replace(event, published=True) for event in thread.events]
    keep = None if thread.keep is None else replace(thread.keep, published=True)
    return replace(
        thread, published=True, published_values=None, posts=posts, events=events, keep=keep
    )


def _keep_published_values(thread: Thread) -> Thread:
    """公開済みのスレッドで書き換える前の値をまだ持たなければ、今の要約とタグを書き換える前の値に入れる。"""
    if not thread.published or thread.published_values is not None:
        return thread
    return replace(
        thread, published_values=PublishedValues(summary=thread.summary, tags=list(thread.tags))
    )


def _drop_unpublished_events(thread: Thread) -> Thread:
    """公開していない状態の記録を除き、状態を除いた最初の記録の前の状態に戻す。除くものが無ければ渡したスレッドを返却する。"""
    first = next((index for index, event in enumerate(thread.events) if not event.published), None)
    if first is None:
        return thread
    # 前の記録がクローズならクローズ、オープンへの戻しか前の記録が無ければオープン
    before = thread.events[first - 1].kind if first > 0 else None
    return replace(
        thread,
        status="closed" if before == "closed" else "open",
        events=[event for event in thread.events if event.published],
    )


def _all_seen(thread: Thread) -> bool:
    """利用者が AI の書き込みを全て既読にしたかを返却する（AI の書き込みが無ければ真）。"""
    return all(post.seen for post in thread.posts if post.author == "ai")


def _seen_keep(thread: Thread, author: Literal["user", "ai"]) -> Keep | None:
    """書き手が見ている範囲（利用者は公開したものだけ）で有効な残す指定を返却する。"""
    shown = public_view(thread) if author == "user" else thread
    return None if shown is None else valid_keep(shown)


def _with_keep(
    thread: Thread, *, author: Literal["user", "ai"], reason: str | None, at: str
) -> Thread:
    """書き手が見ている最後の書き込みまでを対象に、残す指定を置き換えたスレッドを返却する。"""
    # 利用者は公開していない AI の書き込みを見ていない
    posts = [post for post in thread.posts if author == "ai" or post.published]
    keep = Keep(
        author=author,
        reason=reason,
        created=at,
        last_post=posts[-1].id,
        published=author != "ai",
    )
    return replace(thread, keep=keep)


def _awaiting_lines(thread: Thread) -> list[str]:
    """取り込み待ちの利用者の書き込みを、AI が既読のものと未読のものに分けた案内の行にする。"""
    waiting = awaiting_posts(thread)
    read = [post.id for post in waiting if post.read]
    unread = [post.id for post in waiting if not post.read]
    lines: list[str] = []
    # AI が既読: 取り込み済みにすれば進められる
    if read:
        lines.append(
            f"取り込み待ち: {'、'.join(read)}: take: true を指定して取り込み済みにしてください"
        )
    # AI が未読: 先に読み込む
    if unread:
        lines.append(f"AI が未読: {'、'.join(unread)}: thread で読み込んでから指定し直してください")
    return lines


def _check_ai_close(thread: Thread) -> None:
    """取り込み待ちの利用者の書き込みか、利用者が未読の AI の書き込みがあれば、AI のクローズを拒む。"""
    lines = _awaiting_lines(thread)
    unseen = [post.id for post in thread.posts if post.author == "ai" and not post.seen]
    if unseen:
        lines.append(f"利用者が未読: {'、'.join(unseen)}: 利用者が読むまでオープンのまま待ってください")
    # どちらかが残っている: 理由を並べて断る
    if lines:
        msg = f"スレッド {thread.id} はクローズにできません"
        raise ThreadCloseRejectedError(msg, lines)


def _check_keep(thread: Thread, *, author: Literal["user", "ai"]) -> None:
    """クローズか、AI が取り込んでいない利用者の書き込みがあれば、残す指定を拒む。"""
    # クローズのスレッドは、書き手によらず残せない
    if thread.status == "closed":
        msg = f"スレッド {thread.id} は残せません。オープンに戻してから指定してください"
        raise ThreadKeepRejectedError(msg)
    lines = _awaiting_lines(thread) if author == "ai" else []
    # 取り込み待ちが残っている: 理由を並べて断る
    if lines:
        msg = f"スレッド {thread.id} は残せません"
        raise ThreadKeepRejectedError(msg, lines)


def _check_status(status: str, reason: object, author: Literal["user", "ai"]) -> str | None:
    """状態と理由の組み合わせを確認し、空白だけを `None` にした理由を返却する。"""
    # 受け付けない状態
    if status != "keep" and status not in _EVENT_KINDS:
        msg = "status"
        raise ArgumentError(msg, "open・closed・keep のどれかを渡してください")
    note = _check_reason(reason)
    # AI が残すときは、利用者に理由を示す
    if status == "keep" and author == "ai" and note is None:
        msg = "reason"
        raise ArgumentError(msg, "keep では残す理由を渡してください")
    # 利用者の指定は理由を持たない
    if status == "keep" and author == "user" and note is not None:
        msg = "reason"
        raise ArgumentError(msg, "keep では渡せません")
    return note


def _check_text(argument: str, value: object, max_chars: int) -> str:
    """本文・要約が文字列で、前後の空白を除いて 1 文字以上・上限以下かを確認し、空白を除いた文を返却する。"""
    if not isinstance(value, str):
        raise ArgumentError(argument, "文字列を渡してください")
    text = value.strip()
    # 空白だけ
    if not text:
        raise ArgumentError(argument, "空白だけです")
    # 上限を超える
    if len(text) > max_chars:
        raise ArgumentError(argument, f"{max_chars} 文字までです")
    return text


def _check_tags(tags: object) -> list[str]:
    """タグが文字列の並びで、重なりと空の文字列を持たないかを確認する。"""
    if not is_list(tags):
        msg = "tags"
        raise ArgumentError(msg, "文字列の並びを渡してください")
    names = [tag for tag in tags if isinstance(tag, str)]
    if len(names) != len(tags):
        msg = "tags"
        raise ArgumentError(msg, "文字列の並びを渡してください")
    # 空の文字列
    if any(not name.strip() for name in names):
        msg = "tags"
        raise ArgumentError(msg, "空のタグがあります")
    # 重なり
    if len(set(names)) != len(names):
        msg = "tags"
        raise ArgumentError(msg, "同じタグが重なっています")
    return names


def _check_reason(reason: object) -> str | None:
    """状態を変える理由が `None` か上限以下の文字列かを確認し、空白だけは `None` にする。"""
    if reason is None:
        return None
    if not isinstance(reason, str):
        msg = "reason"
        raise ArgumentError(msg, "文字列を渡してください")
    text = reason.strip()
    # 上限を超える
    if len(text) > MAX_SUMMARY_CHARS:
        msg = "reason"
        raise ArgumentError(msg, f"{MAX_SUMMARY_CHARS} 文字までです")
    return text or None


def _find_thread(threads: list[Thread], thread_id: str) -> Thread:
    """ID のスレッドを返却する。無ければ `ThreadNotFoundError`。"""
    found = next((thread for thread in threads if thread.id == thread_id), None)
    if found is None:
        msg = f"スレッドがありません: {thread_id}"
        raise ThreadNotFoundError(msg)
    return found


def _find_published_thread(threads: list[Thread], thread_id: str) -> Thread:
    """ID の公開したスレッドを返却する。無いか公開していなければ `ThreadNotFoundError`。"""
    found = _find_thread(threads, thread_id)
    if not found.published:
        msg = f"スレッドがありません: {thread_id}"
        raise ThreadNotFoundError(msg)
    return found


def _next_number(threads: Iterable[Thread]) -> int:
    """次に振るスレッドの連番（最大 + 1。削除した番号を再利用しない）を返却する。"""
    return max((thread_number(thread) for thread in threads), default=0) + 1


def thread_number(thread: Thread) -> int:
    """スレッドの ID の連番を返却する。"""
    return int(thread.id.removeprefix(f"{THREAD_ID_PREFIX}-"))


def _recency_key(thread: Thread) -> tuple[str, int]:
    """最後の書き込みの日時、同じ日時は連番で並べるためのキーを返却する。"""
    return thread.posts[-1].created, thread_number(thread)


def _title_of(workspace: Workspace, item_id: str | None) -> str | None:
    """項目のタイトルを返却する（項目に紐づかないか、項目が消えていれば None。CLAUDE.md はファイル名）。"""
    # 項目に紐づかない
    if item_id is None:
        return None
    if is_claude_md_target(item_id):
        return claude_md_name(item_id)
    try:
        return find_item(workspace, item_id).item["title"]
    except ItemNotFoundError:
        # 向けた項目が消えている: タイトルは持たない
        return None


def _user_post(post_id: str, item: UserPostInput, created: str) -> Post:
    """まとめて送信するコメントから、AI が読み込んでいない、取り込んでいない利用者の既読の書き込みを作る。"""
    return Post(
        id=post_id,
        author="user",
        body=item.body,
        created=created,
        read=False,
        seen=True,
        taken=None,
        comment=item.comment,
    )


def _write_threads(root: Path, threads: list[Thread]) -> None:
    """スレッドの並びを一時ファイルに書き込んでから `threads.yaml` を置き換える。"""
    path = records_root(root) / THREADS_FILE
    text = dump_yaml({"items": [_thread_dict(thread) for thread in threads]})
    try:
        temp = write_temp(path, text)
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えに失敗: 一時ファイルを削除し、前のスレッドを残す
        remove_files([temp])
        raise write_failed(path, error) from error


def _thread_of(item: dict[str, object]) -> Thread:
    """`threads.yaml` の 1 要素をスレッドにする。"""
    # スキーマの検証を通った値（キーと値の型はスキーマが確認した）
    published_values = item.get("published_values")
    keep = item.get("keep")
    return Thread(
        id=as_str(item["id"]),
        status=_as_choice(item["status"], ("open", "closed")),
        tags=[as_str(tag) for tag in as_list(item["tags"])],
        summary=as_str_or_none(item["summary"]),
        target=as_str_or_none(item.get("target")),
        loc=None if item.get("loc") is None else _location_record(as_dict(item["loc"])),
        posts=[
            Post(
                id=as_str(post["id"]),
                author=_as_choice(post["author"], ("user", "ai")),
                body=as_str(post["body"]),
                created=as_str(post["created"]),
                read=_as_bool(post["read"]),
                seen=_as_bool(post["seen"]),
                taken=as_str_or_none(post.get("taken")),
                comment=as_str_or_none(post.get("comment")),
                published=_as_bool(post.get("published", True)),
                feedback=None if post.get("feedback") is None else _feedback_of(as_dict(post["feedback"])),
            )
            for post in as_dicts(item["posts"])
        ],
        events=[
            ThreadEvent(
                kind=_as_choice(event["kind"], ("closed", "reopened")),
                author=_as_choice(event["author"], ("user", "ai")),
                reason=as_str_or_none(event["reason"]),
                created=as_str(event["created"]),
                published=_as_bool(event.get("published", True)),
            )
            for event in as_dicts(item["events"])
        ],
        published=_as_bool(item.get("published", True)),
        published_values=None
        if published_values is None
        else PublishedValues(
            summary=as_str_or_none(as_dict(published_values)["summary"]),
            tags=[as_str(tag) for tag in as_list(as_dict(published_values)["tags"])],
        ),
        keep=None if keep is None else _keep_of(as_dict(keep)),
    )


def _feedback_of(value: dict[str, object]) -> PostFeedback:
    """検証を通った `feedback` を指摘の登録の指定にする。"""
    tasks = value.get("tasks")
    return PostFeedback(
        status=_as_choice(value["status"], ("pending", "registered", "none")),
        tasks=None if tasks is None else [as_str(task) for task in as_list(tasks)],
        at=as_str_or_none(value.get("at")),
    )


def _keep_of(value: dict[str, object]) -> Keep:
    """検証を通った `keep` を残す指定にする。"""
    return Keep(
        author=_as_choice(value["author"], ("user", "ai")),
        reason=as_str_or_none(value["reason"]),
        created=as_str(value["created"]),
        last_post=as_str(value["last_post"]),
        published=_as_bool(value.get("published", True)),
    )


def _as_choice[T: str](value: object, choices: tuple[T, ...]) -> T:
    """検証を通った値を、決まった文字列のどれかとして参照する。どれでもなければ TypeError を送出する。"""
    for choice in choices:
        if value == choice:
            return choice
    msg = f"{'・'.join(choices)} のどれでもありません: {value}"
    raise TypeError(msg)


def _location_record(value: dict[str, object]) -> LocationRecord:
    """検証を通った `loc` を、スレッドの箇所として参照する。"""
    kind: Literal["body", "value"] = _as_choice(value["kind"], ("body", "value"))

    quote, prefix, suffix = as_str(value["quote"]), as_str(value["prefix"]), as_str(value["suffix"])
    if "key" not in value:
        return {"kind": kind, "quote": quote, "prefix": prefix, "suffix": suffix}
    return {"kind": kind, "key": as_str(value["key"]), "quote": quote, "prefix": prefix, "suffix": suffix}


def _as_bool(value: object) -> bool:
    """検証を通った値を真偽値として参照する。真偽値でなければ TypeError を送出する。"""
    if not isinstance(value, bool):
        msg = f"真偽値ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value



def _thread_dict(thread: Thread) -> dict[str, object]:
    """スレッドを YAML に書き込む辞書にする（`target`・`loc` は無ければ書き込まず、`summary` は `null` のまま書き込む）。"""
    result: dict[str, object] = {"id": thread.id, "status": thread.status, "tags": thread.tags}
    result["summary"] = thread.summary
    if thread.target is not None:
        result["target"] = thread.target
    if thread.loc is not None:
        result["loc"] = thread.loc
    if not thread.published:
        result["published"] = False
    if thread.published_values is not None:
        result["published_values"] = asdict(thread.published_values)
    result["posts"] = [_post_dict(post) for post in thread.posts]
    result["events"] = [_event_yaml(event) for event in thread.events]
    if thread.keep is not None:
        # 公開済みはキーを書き込まない
        result["keep"] = {
            name: value
            for name, value in cast("dict[str, object]", asdict(thread.keep)).items()
            if name != "published" or not value
        }
    return result


def _post_dict(post: Post) -> dict[str, object]:
    """書き込みを YAML に書き込む辞書にする（利用者の書き込みの `taken` は `null` のまま書き込み、AI の書き込みと `comment` が無いものは書き込まない）。"""
    result = {
        name: value
        for name, value in cast("dict[str, object]", asdict(post)).items()
        if (name == "taken" and post.author == "user")
        or (name == "published" and not value)
        or (name not in ("taken", "published", "feedback") and value is not None)
    }
    if post.feedback is not None:
        result["feedback"] = _feedback_dict(post.feedback)
    return result


def _feedback_dict(feedback: PostFeedback | None) -> dict[str, object] | None:
    """指摘の登録の指定を、値の無い `tasks`・`at` を除いた辞書にする。指定が無ければ None。"""
    if feedback is None:
        return None
    return {
        name: value for name, value in cast("dict[str, object]", asdict(feedback)).items() if value is not None
    }


def _event_dict(event: ThreadEvent) -> dict[str, object]:
    """状態の記録を画面と YAML の辞書にする（`published` は含めない）。"""
    return {name: value for name, value in cast("dict[str, object]", asdict(event)).items() if name != "published"}


def _event_yaml(event: ThreadEvent) -> dict[str, object]:
    """状態の記録を YAML に書き込む辞書にする（公開していないときだけ `published: false` を書き込む）。"""
    result = _event_dict(event)
    if not event.published:
        result["published"] = False
    return result


def _keep_dict(keep: Keep | None) -> dict[str, object] | None:
    """残す指定を一覧と画面の辞書にする（公開したかと最後の書き込みの ID は含めない）。"""
    if keep is None:
        return None
    return {"author": keep.author, "reason": keep.reason, "created": keep.created}
