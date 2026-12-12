"""スレッド（`threads.yaml`）を読み書きする。鍵は呼ぶ側が取る。"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Literal

import yaml
from errors import (
    ArgumentError,
    ItemNotFoundError,
    SchemaMismatchError,
    ThreadClosedError,
    ThreadCloseRejectedError,
    ThreadNotFoundError,
)
from jsonschema import Draft202012Validator
from kinds import kind_of_id, records_root
from local_rule import LOCAL_RULE_FILE, LOCAL_RULE_TARGET
from record_types import LocationRecord
from store import (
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

logger = logging.getLogger(__name__)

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


@dataclass(frozen=True, slots=True, kw_only=True)
class UserPostInput:
    """まとめて送信するレビュー中のコメント 1 件を、スレッドへ追加する構造にしたもの。"""

    # レビュー中のコメントの ID（すぐ送信する書き込みはレビュー中を経ないため None）
    comment: str | None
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

    # 送信したレビュー中のコメントの ID（すぐ送信した書き込みは None）
    comment: str | None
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
        # YAML として読み込めない: 全体の問題として送信する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{THREADS_FILE}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error

    schema = json.loads((SCHEMA_DIR / THREADS_SCHEMA).read_text(encoding="utf-8"))
    errors = sorted(
        schema_errors(Draft202012Validator(schema), value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って送信する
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


def status_counts(root: Path) -> tuple[int, int, str | None]:
    """利用者が読み込んでいない AI の書き込みの数・取り込み待ちの利用者の書き込みの数・最後の書き込みの日時を返却する。何も書き込まない。"""
    loaded = load_threads(root)
    # 公開していないスレッドと書き込みは数えない
    posts = [post for thread in loaded if thread.published for post in thread.posts if post.published]
    unseen_ai = sum(1 for post in posts if post.author == "ai" and not post.seen)
    awaiting = sum(len(awaiting_posts(thread)) for thread in loaded)
    # 日時は UTC のタイムゾーン付き ISO 8601 で統一されているので、文字列の大小で新規の方を選ぶ
    latest = max((post.created for post in posts), default=None)
    return unseen_ai, awaiting, latest


def list_threads(
    workspace: Workspace,
    *,
    status: Literal["open", "closed", "all"] | None = None,
    tag: str | None = None,
    unread: bool = False,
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
        if unread and unread_count == 0:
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
            "unread": unread_count,
            "awaiting": len(waiting),
            "published": _fully_published(thread),
        }
        for thread, waiting, unread_count in rows
    ]


def view_thread(
    root: Path, thread_id: str, *, unread_only: bool = True
) -> tuple[dict[str, object], list[str]]:
    """スレッド 1 件を読み込む構造にし、返却した書き込みのうち未読の ID を添える。ワークスペース全体は読み込まない。"""
    thread = _find_thread(load_threads(root), thread_id)
    shown = [post for post in thread.posts if not (unread_only and post.read)]
    view: dict[str, object] = {
        "id": thread.id,
        "status": thread.status,
        "tags": thread.tags,
        "summary": thread.summary,
        "target": thread.target,
        "target_title": _title_in(root, thread.target),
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
            }
            for post in shown
        ],
        "events": [{**_event_dict(event), "published": event.published} for event in thread.events],
    }
    return view, [post.id for post in shown if not post.read]


def mark_read(root: Path, thread_id: str, post_ids: list[str]) -> None:
    """スレッドの引き渡した書き込みの `read` を真にする。変わるものが無ければ書き込まない。"""
    current = load_threads(root)
    thread = _find_thread(current, thread_id)
    ids = set(post_ids)
    # 引き渡した書き込みのうち、まだ未読のもの（鍵を取るまでに追加された書き込みは変えない）
    unread = [post for post in thread.posts if post.id in ids and not post.read]
    # 変わるものが無い: 書き込まない
    if not unread:
        return
    posts = [replace(post, read=True) if post.id in ids else post for post in thread.posts]
    _replace_thread(root, current, replace(thread, posts=posts))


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
    _replace_thread(root, current, replace(thread, posts=posts))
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
) -> tuple[str, str, str]:
    """AI の書き込みを最初の 1 件にしたオープンのスレッドを追加する。"""
    text = _check_text("body", body, MAX_BODY_CHARS)
    summary_text = _check_text("summary", summary, MAX_SUMMARY_CHARS)
    checked_tags = _check_tags([] if tags is None else tags)
    # 向ける項目がある: 無ければ ItemNotFoundError にする（ローカルルールは項目でないため検索しない）
    if target is not None and target != LOCAL_RULE_TARGET:
        find_item(workspace, target)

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


def reply_thread(
    root: Path,
    thread_id: str,
    *,
    body: str,
    summary: str,
    take: bool = True,
    now: NowFn = now_utc,
) -> tuple[str, str, list[str]]:
    """オープンのスレッドの末尾に AI の書き込みを追加し、要約を書き直し、既読の利用者の書き込みを取り込み済みにする。"""
    text = _check_text("body", body, MAX_BODY_CHARS)
    summary_text = _check_text("summary", summary, MAX_SUMMARY_CHARS)
    current = load_threads(root)
    thread = _find_thread(current, thread_id)
    # クローズのスレッド: 返信せず、オープンに戻す手段を案内する
    if thread.status == "closed":
        raise ThreadClosedError(
            f"スレッド {thread_id} はクローズです。set_thread_status でオープンに戻してから返信してください"
        )

    created = now()
    taken: list[str] = []
    # 既読にした利用者の書き込みを取り込み済みにする（追加する書き込みと同じ日時）
    if take:
        thread, taken = _take_read(thread, created)
    post_id = f"{thread_id}-{len(thread.posts) + 1}"
    post = Post(
        id=post_id, author="ai", body=text, created=created, read=True, seen=False, published=False
    )
    updated = replace(
        _keep_published_values(thread), summary=summary_text, posts=[*thread.posts, post]
    )
    _replace_thread(root, current, updated)
    logger.info("返信した: %s %s %d", thread_id, post_id, len(taken))
    return post_id, created, taken


def set_thread_status(
    root: Path,
    thread_id: str,
    *,
    status: str,
    reason: str | None = None,
    author: Literal["user", "ai"],
    now: NowFn = now_utc,
) -> bool:
    """スレッドをクローズにするかオープンに戻し、作成者・理由・日時を状態の記録に追加する。既にその状態なら書き込まない。

    AI がクローズにするときは、取り込み待ちの書き込みと利用者が未読の AI の書き込みが無いことを確認する。
    """
    # 状態は open・closed のどちらか
    if status not in _EVENT_KINDS:
        raise ArgumentError("status", "open か closed を渡してください")
    note = _check_reason(reason)
    current = load_threads(root)
    thread = _find_thread(current, thread_id)
    dropped = False
    if author == "user":
        # 利用者からは公開していないスレッドが見えない
        if not thread.published:
            raise ThreadNotFoundError(f"スレッドがありません: {thread_id}")
        # 公開していない AI の記録を削除して、利用者が見ている状態から変える
        kept = _drop_unpublished_events(thread)
        dropped = kept is not thread
        thread = kept
    # 既にその状態: 書き込まずに偽を返却する（記録を削除したときは削除したスレッドを書き込む）
    if thread.status == status:
        if dropped:
            _replace_thread(root, current, thread)
        return False
    # AI のクローズ: 取り込み待ちと利用者の未読が無いスレッドだけ
    if author == "ai" and status == "closed":
        _check_ai_close(thread)

    event = ThreadEvent(
        kind=_EVENT_KINDS[status],
        author=author,
        reason=note,
        created=now(),
        published=author != "ai",
    )
    updated = replace(
        thread,
        status="closed" if status == "closed" else "open",
        events=[*thread.events, event],
    )
    _replace_thread(root, current, updated)
    logger.info("スレッドの状態を変えた: %s %s %s", thread_id, status, author)
    return True


def update_thread(
    root: Path,
    thread_id: str,
    *,
    summary: str | None = None,
    tags: list[str] | None = None,
    take: bool = False,
    now: NowFn = now_utc,
) -> list[str]:
    """スレッドの要約とタグを置き換え、既読の利用者の書き込みを取り込み済みにする。クローズのスレッドも書き換える。"""
    # 変えるものを何も引き渡していない
    if summary is None and tags is None and not take:
        raise ArgumentError("summary", "summary・tags・take のどれかを渡してください")
    summary_text = None if summary is None else _check_text("summary", summary, MAX_SUMMARY_CHARS)
    checked_tags = None if tags is None else _check_tags(tags)
    current = load_threads(root)
    thread = _find_thread(current, thread_id)

    taken: list[str] = []
    if take:
        thread, taken = _take_read(thread, now())
    # 要約かタグを書き換える: 公開済みのスレッドなら書き換える前の値を残す
    if summary_text is not None or checked_tags is not None:
        thread = _keep_published_values(thread)
    updated = replace(
        thread,
        summary=thread.summary if summary_text is None else summary_text,
        tags=thread.tags if checked_tags is None else checked_tags,
    )
    _replace_thread(root, current, updated)
    return taken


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
        # レビュー中を経ない書き込みは二重に送信したかを比べない
        existing = None if item.comment is None else sent_already.get(item.comment)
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
            # 返信先を持たない: オープンのスレッドを起動して、その最初の書き込みにする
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
                raise ThreadNotFoundError(f"スレッドがありません: {item.thread}")
            # 公開していない AI の状態の記録を削除して、利用者が見ている状態のまま追加する
            thread = _drop_unpublished_events(thread)
            thread_id = thread.id
            post = _user_post(f"{thread_id}-{len(thread.posts) + 1}", item, sent)
            by_id[thread_id] = replace(thread, posts=[*thread.posts, post])
        if item.comment is not None:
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
    )


def publish_threads(root: Path, *, set_id: str | None) -> list[str]:
    """公開していないスレッド・書き込み・状態の記録と書き換える前の要約とタグを公開し、そのスレッドの ID を返却する。"""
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
    """公開するもの（公開していないスレッド・書き込み・状態の記録か、書き換える前の要約とタグ）があるかを返却する。"""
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
    return replace(thread, posts=posts), taken


def _fully_published(thread: Thread) -> bool:
    """スレッド・全ての書き込み・状態の記録を公開し、書き換える前の要約とタグを持たないかを返却する。"""
    return (
        thread.published
        and thread.published_values is None
        and all(post.published for post in thread.posts)
        and all(event.published for event in thread.events)
    )


def _published(thread: Thread, set_id: str | None) -> Thread:
    """スレッド・書き込み・状態の記録を公開し、公開する書き込みの次のまとまりの差分のリンクをまとまりの ID にする。"""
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
    return replace(thread, published=True, published_values=None, posts=posts, events=events)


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


def _check_ai_close(thread: Thread) -> None:
    """取り込み待ちの利用者の書き込みか、利用者が未読の AI の書き込みがあれば、AI のクローズを拒む。"""
    awaiting = [post.id for post in awaiting_posts(thread)]
    unseen = [post.id for post in thread.posts if post.author == "ai" and not post.seen]
    if not awaiting and not unseen:
        return
    lines: list[str] = []
    if awaiting:
        lines.append(
            f"取り込み待ち: {'、'.join(awaiting)}: "
            "update_thread（take: true）で取り込み済みにしてからクローズにしてください"
        )
    if unseen:
        lines.append(f"利用者が未読: {'、'.join(unseen)}: 利用者が読むまでオープンのまま待ってください")
    raise ThreadCloseRejectedError(f"スレッド {thread.id} はクローズにできません", lines)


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
        raise ArgumentError("tags", "文字列の並びを渡してください")
    names = [tag for tag in tags if isinstance(tag, str)]
    if len(names) != len(tags):
        raise ArgumentError("tags", "文字列の並びを渡してください")
    # 空の文字列
    if any(not name.strip() for name in names):
        raise ArgumentError("tags", "空のタグがあります")
    # 重なり
    if len(set(names)) != len(names):
        raise ArgumentError("tags", "同じタグが重なっています")
    return names


def _check_reason(reason: object) -> str | None:
    """状態を変える理由が `None` か上限以下の文字列かを確認し、空白だけは `None` にする。"""
    if reason is None:
        return None
    if not isinstance(reason, str):
        raise ArgumentError("reason", "文字列を渡してください")
    text = reason.strip()
    # 上限を超える
    if len(text) > MAX_SUMMARY_CHARS:
        raise ArgumentError("reason", f"{MAX_SUMMARY_CHARS} 文字までです")
    return text or None


def _find_thread(threads: list[Thread], thread_id: str) -> Thread:
    """ID のスレッドを返却する。無ければ `ThreadNotFoundError`。"""
    found = next((thread for thread in threads if thread.id == thread_id), None)
    if found is None:
        raise ThreadNotFoundError(f"スレッドがありません: {thread_id}")
    return found


def _find_published_thread(threads: list[Thread], thread_id: str) -> Thread:
    """ID の公開したスレッドを返却する。無いか公開していなければ `ThreadNotFoundError`。"""
    found = _find_thread(threads, thread_id)
    if not found.published:
        raise ThreadNotFoundError(f"スレッドがありません: {thread_id}")
    return found


def _next_number(threads: Iterable[Thread]) -> int:
    """次に振るスレッドの連番（最大 + 1。削除した番号を再利用しない）を返却する。"""
    return max((_number_of(thread) for thread in threads), default=0) + 1


def _number_of(thread: Thread) -> int:
    """スレッドの ID の連番を返却する。"""
    return int(thread.id.removeprefix(f"{THREAD_ID_PREFIX}-"))


def _recency_key(thread: Thread) -> tuple[str, int]:
    """最後の書き込みの日時、同じ日時は連番で並べるためのキーを返却する。"""
    return thread.posts[-1].created, _number_of(thread)


def _title_of(workspace: Workspace, item_id: str | None) -> str | None:
    """項目のタイトルを返却する（項目に紐づかないか、項目が消えていれば None。ローカルルールは CLAUDE.md）。"""
    # 項目に紐づかない
    if item_id is None:
        return None
    if item_id == LOCAL_RULE_TARGET:
        return LOCAL_RULE_FILE
    try:
        return find_item(workspace, item_id).item["title"]
    except ItemNotFoundError:
        # 向けた項目が消えている: タイトルは持たない
        return None


def _title_in(root: Path, item_id: str | None) -> str | None:
    """項目のタイトルを、その ID の種類の YAML だけから返却する（項目に紐づかないか、項目が無ければ None）。"""
    # 項目に紐づかない
    if item_id is None:
        return None
    if item_id == LOCAL_RULE_TARGET:
        return LOCAL_RULE_FILE
    kind = kind_of_id(item_id)
    # ID の構造が種類に該当しない: タイトルは持たない
    if kind is None:
        return None
    for item in read_kind_items(root, kind):
        if item.get("id") == item_id:
            return item.get("title")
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


def _replace_thread(root: Path, current: list[Thread], updated: Thread) -> None:
    """並びの中の同じ ID のスレッドを置き換えて書き込む。"""
    _write_threads(root, [updated if thread.id == updated.id else thread for thread in current])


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
    )


def _as_choice[T: str](value: object, choices: tuple[T, ...]) -> T:
    """検証を通った値を、決まった文字列のどれかとして参照する。どれでもなければ TypeError を送出する。"""
    for choice in choices:
        if value == choice:
            return choice
    raise TypeError(f"{'・'.join(choices)} のどれでもありません: {value}")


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
        raise TypeError(f"真偽値ではありません: {type(value).__name__}")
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
    return result


def _post_dict(post: Post) -> dict[str, object]:
    """書き込みを YAML に書き込む辞書にする（利用者の書き込みの `taken` は `null` のまま書き込み、AI の書き込みと `comment` が無いものは書き込まない）。"""
    return {
        name: value
        for name, value in asdict(post).items()
        if (name == "taken" and post.author == "user")
        or (name == "published" and not value)
        or (name not in ("taken", "published") and value is not None)
    }


def _event_dict(event: ThreadEvent) -> dict[str, object]:
    """状態の記録を画面と YAML の辞書にする（`published` は含めない）。"""
    return {name: value for name, value in asdict(event).items() if name != "published"}


def _event_yaml(event: ThreadEvent) -> dict[str, object]:
    """状態の記録を YAML に書き込む辞書にする（公開していないときだけ `published: false` を書き込む）。"""
    result = _event_dict(event)
    if not event.published:
        result["published"] = False
    return result
