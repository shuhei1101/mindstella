"""レビュー中のコメント（`comments.yaml`）と下書き（`drafts.yaml`）を読み書きし、チェックしたコメントをスレッドへ移す。鍵は呼ぶ側が取る。"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, cast

import yaml
from jsonschema import Draft202012Validator

from mindstella.features.change_detection.change_detection import accept_written
from mindstella.features.claude_md.claude_md import find_target
from mindstella.features.comments.locations import (
    ExternalBodyFn,
    Location,
    check_claude_md_location,
    check_location,
    location_to_dict,
    parse_location,
)
from mindstella.features.history.history import (
    EXTERNAL_SUMMARY,
    commit_pending,
    load_changes,
    load_item_history,
)
from mindstella.features.history.read_point import save_turn_point
from mindstella.features.records.staging import Staged, stage_update
from mindstella.features.threads.threads import (
    MAX_BODY_CHARS,
    THREADS_FILE,
    SentPost,
    Thread,
    UserPostInput,
    append_user_posts,
    load_threads,
    public_view,
    require_claude_md,
)
from mindstella.shared.errors import (
    CommentConflictError,
    CommentInvalidError,
    CommentNotFoundError,
    ItemNotFoundError,
    SchemaMismatchError,
    ThreadNotFoundError,
    WriteFailedError,
)
from mindstella.shared.kinds import HISTORY_FILE as HISTORY_FILE_NAME
from mindstella.shared.kinds import KINDS, records_root, statuses_with
from mindstella.shared.store import CHANGES_FILE as CHANGES_FILE_NAME
from mindstella.shared.store import (
    SCHEMA_DIR,
    WHOLE_PATH,
    BatchChange,
    NowFn,
    OnWritten,
    Workspace,
    as_dict,
    as_dicts,
    as_int,
    as_str,
    as_str_or_none,
    dump_yaml,
    find_item,
    format_path,
    is_dict,
    is_list,
    load_workspace,
    load_yaml_text,
    now_utc,
    remove_files,
    save_batch,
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
    from collections.abc import Mapping, Sequence
    from pathlib import Path

    from mindstella.features.claude_md.claude_md import ClaudeMdFile, FindClaudeMd
    from mindstella.shared.record_types import LocationRecord

logger = logging.getLogger("comments")

# ワークスペースのレビュー中のコメントのファイル名（無ければ 0 件）
COMMENTS_FILE = "comments.yaml"

# ワークスペースの下書きのファイル名（無ければ 0 件）
DRAFTS_FILE = "drafts.yaml"

# `SCHEMA_DIR` の下のレビュー中のコメントと下書きのスキーマのファイル名
COMMENTS_SCHEMA = "comments.schema.json"
DRAFTS_SCHEMA = "drafts.schema.json"

# コメントの ID の頭の文字（項目の種類とスレッドの頭の文字と重ならない）
COMMENT_ID_PREFIX = "C"

# コメントの ID の形式（`C-{連番}`）
_COMMENT_ID_PATTERN = re.compile(rf"^{COMMENT_ID_PREFIX}-(\d+)$")

# まとめて送信した案の選択を 1 つにしたまとまりの説明
CHOICE_SUMMARY = "画面からの案の選択"

# 案の選択を溜められる・送信できる検討事項の状態
CHOOSABLE_STATUSES = statuses_with("decisions", "choosable")

# 案の選択を記載する検討事項の種類と、利用者の選択のキー
DECISION_KIND = "decisions"
USER_CHOICE_KEY = "user_choice"

# まだまとめていない変更を先にまとまりにするときの説明（保存待ちの編集の保存と同じ）
AI_PENDING_SUMMARY = "まとめる前の AI の書き換え"

# 利用者の選択を書き込んだ項目と変更履歴の編集した人
USER_EDITOR = "user"


@dataclass(frozen=True, slots=True, kw_only=True)
class ReviewComment:
    """`comments.yaml` の 1 件。"""

    id: str
    # 向けた項目の ID（項目に紐づかないコメントは None）
    target: str | None
    # 選んだ箇所
    loc: Location | None
    # 前後の空白を除いた本文（案の選択は None で、キーを書き込まない）
    body: str | None
    # 溜めた日時
    created: str
    # 返信先のスレッドの ID（新規スレッドの最初の書き込みは None で、キーを書き込まない。持つときは target・loc を持たない）
    thread: str | None = None
    # 案の選択の選んだ案の記号（案の選択でないコメントは None で、キーを書き込まない。持つときは target が検討事項で、loc・thread を持たない）
    choice: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class CommentFile:
    """`comments.yaml` の中身。"""

    # 最後に振った連番（無ければ 0）
    seq: int
    # 連番の小さい順のコメント
    items: list[ReviewComment]


@dataclass(frozen=True, slots=True, kw_only=True)
class Draft:
    """`drafts.yaml` の 1 件。"""

    # 入力欄が向ける項目の ID
    target: str | None
    # 入力欄に添えた箇所
    loc: Location | None
    body: str
    # 書き込んだ日時
    updated: str
    # 返信の入力欄が向けるスレッドの ID（キーを書き込まないときは None。持つときは target・loc を持たない）
    thread: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class ReviewCommentView:
    """『レビュー中のコメントの読み取り』の `items[]` の 1 行。"""

    id: str
    target: str | None
    # 向けた項目のタイトル（項目に紐づかないか、消えていれば None）
    target_title: str | None
    loc: LocationRecord | None
    # 本文（案の選択は None）
    body: str | None
    created: str
    # 返信先のスレッドの ID（新規スレッドの最初の書き込みは None）
    thread: str | None
    # 案の選択（`{key}`。案の選択でないコメントは None）
    choice: dict[str, str] | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CommentInput:
    """`_parse_comment_input` が確認した溜める要求。"""

    target: str | None
    loc: Location | None
    thread: str | None
    # 前後の空白を除いた本文（案の選択は None）
    body: str | None
    # 元に戻すときのコメントの ID と溜めた日時
    id: str | None
    created: str | None
    # 案の選択の選んだ案の記号
    choice: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class SentItem:
    """『コメントをまとめて送信する』の `items[]` の 1 行。"""

    # 送信したレビュー中のコメントの ID
    comment: str
    # 書き込みを追加したスレッドと書き込みの ID（案の選択は None）
    thread: str | None
    post: str | None
    # 案の選択のとき、`user_choice` を記載した検討事項の ID（それ以外は None）
    decision: str | None


def load_comments(root: Path) -> CommentFile:
    """`comments.yaml` を読み込み、スキーマと突き合わせて `CommentFile` にする。"""
    value = read_validated(records_root(root) / COMMENTS_FILE, COMMENTS_SCHEMA)
    # ファイルが無い
    if value is None:
        return CommentFile(seq=0, items=[])
    # スキーマの検証を通った値（キーと値の型はスキーマが確認した）
    record = as_dict(value)
    items = [
        ReviewComment(
            id=as_str(item["id"]),
            target=as_str_or_none(item.get("target")),
            loc=parse_location(item["loc"]) if "loc" in item else None,
            body=as_str_or_none(item.get("body")),
            created=as_str(item["created"]),
            thread=as_str_or_none(item.get("thread")),
            choice=as_str(as_dict(item["choice"])["key"]) if "choice" in item else None,
        )
        for item in as_dicts(record["items"])
    ]
    return CommentFile(seq=as_int(record["seq"]), items=sorted(items, key=_number_of))


def load_drafts(root: Path) -> list[Draft]:
    """`drafts.yaml` を読み込み、スキーマと突き合わせて下書きの並びにする。"""
    value = read_validated(records_root(root) / DRAFTS_FILE, DRAFTS_SCHEMA)
    # ファイルが無い
    if value is None:
        return []
    # スキーマの検証を通った値（キーと値の型はスキーマが確認した）
    return [
        Draft(
            target=as_str_or_none(item.get("target")),
            loc=parse_location(item["loc"]) if "loc" in item else None,
            body=as_str(item["body"]),
            updated=as_str(item["updated"]),
            thread=as_str_or_none(item.get("thread")),
        )
        for item in as_dicts(as_dict(value)["items"])
    ]


def list_review(workspace: Workspace) -> dict[str, object]:
    """レビュー中のコメントに向けた項目のタイトルを付け、下書きと合わせて読み取りの構造にする。"""
    views = [
        ReviewCommentView(
            id=comment.id,
            target=comment.target,
            target_title=_title_of(workspace, comment.target),
            loc=None if comment.loc is None else location_to_dict(comment.loc),
            body=comment.body,
            created=comment.created,
            thread=comment.thread,
            choice=None if comment.choice is None else {"key": comment.choice},
        )
        for comment in load_comments(workspace.root).items
    ]
    drafts = [
        {
            "target": draft.target,
            "loc": None if draft.loc is None else location_to_dict(draft.loc),
            "thread": draft.thread,
            "body": draft.body,
        }
        for draft in load_drafts(workspace.root)
    ]
    return {"items": [asdict(view) for view in views], "drafts": drafts}


def add_comment(
    root: Path,
    data: Mapping[str, object],
    now: NowFn = now_utc,
    *,
    external_body: ExternalBodyFn | None = None,
    find_claude_md: FindClaudeMd | None = None,
) -> tuple[ReviewComment, int]:
    """向けた先（項目と箇所か、返信先のスレッド）と本文・案の選択を確認し、レビュー中のコメントを 1 件足す。`id` を引き渡されたら削除したコメントを同じ ID で戻す。"""
    parsed = _parse_comment_input(data)
    target, loc, thread, body = parsed.target, parsed.loc, parsed.thread, parsed.body
    comment_id, created, choice = parsed.id, parsed.created, parsed.choice
    workspace = load_workspace(root)
    if target is not None and is_claude_md_target(target):
        _check_claude_md(target, loc, _ClaudeMdLookup(find_claude_md))
    else:
        # 向けた項目が無ければ ItemNotFoundError が上がる
        item = None if target is None else find_item(workspace, target).item
        if loc is not None and item is not None:
            reason = check_location(workspace, item, loc, external_body=external_body)
            # 箇所が今の項目に合わない
            if reason is not None:
                raise CommentConflictError(reason)
    # 案の選択: 選べる検討事項の案か
    if choice is not None and target is not None:
        reason = _check_choice(workspace, target, choice)
        if reason is not None:
            raise CommentConflictError(reason)
    # 返信先のスレッドが無い・クローズ: 溜めない（元に戻すときも同じ）
    if thread is not None:
        found_thread = _find_thread(load_threads(root), thread)
        # 返信先のスレッドが無い
        if found_thread is None:
            msg = f"スレッドがありません: {thread}"
            raise ThreadNotFoundError(msg)
        reason = _closed_reason(found_thread)
        # 返信先のスレッドがクローズ
        if reason is not None:
            raise CommentConflictError(reason)

    current = load_comments(root)
    if choice is not None:
        existing = next(
            (
                comment
                for comment in current.items
                if comment.target == target and comment.choice is not None
            ),
            None,
        )
        # 同じ検討事項への案の選択は 1 件だけ
        if existing is not None:
            msg = f"{target} への案の選択は {existing.id} にあります"
            raise CommentConflictError(msg)
    if comment_id is not None:
        # 戻す ID が今のレビュー中にあるか、これまでに振った連番を超える
        if (
            any(comment.id == comment_id for comment in current.items)
            or _number_of_id(comment_id) > current.seq
        ):
            msg = f"元に戻せないコメントです: {comment_id}"
            raise CommentConflictError(msg)
        comment = ReviewComment(
            id=comment_id,
            target=target,
            loc=loc,
            body=body,
            created=created or "",
            thread=thread,
            choice=choice,
        )
        seq = current.seq
    else:
        # 連番は `seq` + 1 で振る
        seq = current.seq + 1
        comment = ReviewComment(
            id=f"{COMMENT_ID_PREFIX}-{seq}",
            target=target,
            loc=loc,
            body=body,
            created=now(),
            thread=thread,
            choice=choice,
        )
    items = sorted([*current.items, comment], key=_number_of)
    _write_comments(root, seq, items)
    # 新規に溜めたときは、同じ向けた先の下書きを削除する（案の選択は下書きを削除しない）
    if comment_id is None and choice is None:
        _remove_draft(root, target, loc, thread)
    return comment, len(items)


def update_comment(root: Path, comment_id: str, data: dict[str, object]) -> ReviewComment:
    """レビュー中のコメント 1 件の本文か案の選択の記号を書き換えるか、箇所を解除する。"""
    has_body, has_loc, has_choice = "body" in data, "loc" in data, "choice" in data
    # 書き換えるものが無い
    if not has_body and not has_loc and not has_choice:
        msg = "body: body か loc か choice を渡してください"
        raise CommentInvalidError(msg)
    body = None
    if has_body:
        # 本文を削除すること（null）は受けない
        if data["body"] is None:
            msg = "body: null は受けません"
            raise CommentInvalidError(msg)
        body = _validate_body(data["body"])
    # 箇所は解除すること（null）だけを受ける
    if has_loc and data["loc"] is not None:
        msg = "loc: null だけを受けます"
        raise CommentInvalidError(msg)
    choice = _parse_choice(data["choice"]) if has_choice else None

    current = load_comments(root)
    found = next((comment for comment in current.items if comment.id == comment_id), None)
    # その ID のコメントが無い
    if found is None:
        msg = f"コメントがありません: {comment_id}"
        raise CommentNotFoundError(msg)
    # 案の選択でないコメントは、選んだ案を受けない
    if found.choice is None and has_choice:
        msg = "choice: 案の選択のコメントだけが受けます"
        raise CommentInvalidError(msg)
    # 案の選択のコメントは、本文を受けない
    if found.choice is not None and has_body:
        msg = "body: 案の選択のコメントは本文を受けません"
        raise CommentInvalidError(msg)
    if choice is not None and found.target is not None:
        reason = _check_choice(load_workspace(root), found.target, choice)
        if reason is not None:
            raise CommentConflictError(reason)
    updated = ReviewComment(
        id=found.id,
        target=found.target,
        loc=None if has_loc else found.loc,
        body=(body if has_body else found.body),
        created=found.created,
        thread=found.thread,
        choice=found.choice if choice is None else choice,
    )
    items = [updated if comment.id == comment_id else comment for comment in current.items]
    _write_comments(root, current.seq, items)
    return updated


def delete_comment(root: Path, comment_id: str) -> tuple[ReviewComment, int]:
    """レビュー中のコメント 1 件を削除し、削除した中身と削除した後の件数を返却する。"""
    current = load_comments(root)
    found = next((comment for comment in current.items if comment.id == comment_id), None)
    # その ID のコメントが無い（既に削除した・送信したものを含む）
    if found is None:
        msg = f"コメントがありません: {comment_id}"
        raise CommentNotFoundError(msg)
    items = [comment for comment in current.items if comment.id != comment_id]
    _write_comments(root, current.seq, items)
    return found, len(items)


def save_draft(
    root: Path, data: dict[str, object], now: NowFn = now_utc, *, find_claude_md: FindClaudeMd | None = None
) -> None:
    """向けた先（`target` と `loc` の組か、`thread`）の下書きを上書きする。空の本文なら削除する。"""
    body = data.get("body")
    # 本文が無いか、文字列でないか、上限を超える
    if not isinstance(body, str) or len(body) > MAX_BODY_CHARS:
        msg = f"body: {MAX_BODY_CHARS} 文字以下の文字列で渡してください"
        raise CommentInvalidError(msg)
    target, loc, thread = _parse_destination(data)
    # 空でない本文は、向けた項目・スレッドがあるかを確認する（無ければ ItemNotFoundError・ThreadNotFoundError）
    if body != "":
        # CLAUDE.md は項目でないため、適用されている一覧で確認する
        if target is not None and is_claude_md_target(target):
            _check_claude_md(target, None, _ClaudeMdLookup(find_claude_md))
        elif target is not None:
            find_item(load_workspace(root), target)
        # 返信先のスレッドはクローズでも保つ
        if thread is not None and _find_thread(load_threads(root), thread) is None:
            msg = f"スレッドがありません: {thread}"
            raise ThreadNotFoundError(msg)

    kept = [
        draft
        for draft in load_drafts(root)
        if (draft.target, draft.loc, draft.thread) != (target, loc, thread)
    ]
    if body != "":
        kept.append(Draft(target=target, loc=loc, thread=thread, body=body, updated=now()))
    _write_drafts(root, kept)


def send_comments(
    root: Path,
    data: Mapping[str, object],
    now: NowFn = now_utc,
    *,
    on_written: OnWritten,
    external_body: ExternalBodyFn | None = None,
    find_claude_md: FindClaudeMd | None = None,
) -> tuple[str, list[SentItem]]:
    """引き渡した ID のコメントを全て確認してから、案の選択は検討事項の `user_choice` へ、ほかはスレッドへ追加し、レビュー中から除外する。1 件でも合わなければ何も書き換えない。"""
    raw_ids = data.get("ids")
    # ids が 1 件以上の文字列の配列でない、または重なりがある
    if not is_list(raw_ids) or not raw_ids or not all(isinstance(entry, str) for entry in raw_ids):
        msg = "ids: 1 件以上の文字列の配列で渡してください"
        raise CommentInvalidError(msg)
    ids = [entry for entry in raw_ids if isinstance(entry, str)]
    if len(set(ids)) != len(ids):
        msg = "ids: 重ならないように渡してください"
        raise CommentInvalidError(msg)

    current = load_comments(root)
    known = {comment.id for comment in current.items}
    missing = [comment_id for comment_id in ids if comment_id not in known]
    # レビュー中に無い ID がある
    if missing:
        msg = f"コメントがありません: {'、'.join(missing)}"
        raise CommentNotFoundError(msg)
    chosen = [comment for comment in current.items if comment.id in set(ids)]

    workspace = load_workspace(root)
    threads = load_threads(root)
    # 同じコメントの書き込みが既にあるものは確認しない（追加せずに除外するだけ）
    sent_already = {post.comment for thread in threads for post in thread.posts}
    claude_md = _ClaudeMdLookup(find_claude_md)
    stale = [
        (comment.id, reason)
        for comment in chosen
        if comment.id not in sent_already
        and (reason := _stale_reason(workspace, threads, comment, external_body, claude_md)) is not None
    ]
    # 向けた項目が消えた・箇所が合わない・返信先が無いかクローズのコメントがある
    if stale:
        msg = f"送信できない書き込みが {len(stale)} 件あります"
        raise CommentConflictError(msg, stale=stale)

    choices = [comment for comment in chosen if comment.choice is not None]
    posts_to_send = [comment for comment in chosen if comment.choice is None]
    records = records_root(root)
    choice_paths = [
        records / name for name in (KINDS[DECISION_KIND].file, HISTORY_FILE_NAME, CHANGES_FILE_NAME)
    ]
    choice_previous = {
        path: (path.read_bytes() if path.exists() else None) for path in choice_paths
    }
    at = now()
    wrote_choices = bool(choices) and _write_user_choices(workspace, choices, at=at)
    # 利用者の選択を書き込まなかった: まだまとめていない変更だけを今回の差分の始まりの前に 1 つのまとまりにする
    if not wrote_choices:
        wrote_choices = _commit_pending_set(workspace, at=at)

    threads_path = records / THREADS_FILE
    previous = threads_path.read_bytes() if threads_path.exists() else None
    sent_posts: list[SentPost] = []
    sent = at
    if posts_to_send:
        posts = [
            UserPostInput(
                comment=comment.id,
                thread=comment.thread,
                target=comment.target,
                loc=None if comment.loc is None else location_to_dict(comment.loc),
                body=str(comment.body),
            )
            for comment in posts_to_send
        ]
        try:
            sent, sent_posts = append_user_posts(root, posts, now=lambda: at)
        except WriteFailedError:
            # スレッドを書き込めなかった: 書き込んだ利用者の選択を書き戻す
            _restore_choice_files(root, choice_previous, wrote=wrote_choices)
            raise
    try:
        _write_comments(
            root, current.seq, [comment for comment in current.items if comment.id not in set(ids)]
        )
    except WriteFailedError:
        # レビュー中を書き込めなかった: 追加したスレッドと利用者の選択を書き戻し、どれも前のままにする
        if posts_to_send:
            _restore_file(threads_path, previous)
        _restore_choice_files(root, choice_previous, wrote=wrote_choices)
        raise
    # 送信した返信のスレッドの下書きは削除する
    for comment in posts_to_send:
        if comment.thread is not None:
            _remove_draft(root, None, None, comment.thread)
    # 送信を受け付けた時点を、今回の差分の始まりとして記録する（失敗しても送信は取り消さない）
    _record_turn_point(root, at)
    by_comment = {entry.comment: entry for entry in sent_posts}
    items = [
        SentItem(comment=comment.id, thread=None, post=None, decision=comment.target)
        if comment.choice is not None
        else SentItem(
            comment=comment.id,
            thread=by_comment[comment.id].thread,
            post=by_comment[comment.id].post,
            decision=None,
        )
        for comment in chosen
    ]
    logger.info(
        "コメントを送った: %d 件 %s 案の選択 %d 件",
        len(sent_posts),
        sorted({entry.thread for entry in sent_posts}),
        len(choices),
    )
    return sent, items


def _parse_comment_input(data: Mapping[str, object]) -> CommentInput:
    """溜める要求の `target`・`loc`・`thread`・`body`・`id`・`created`・`choice` の構造を確認する。"""
    has_choice = data.get("choice") is not None
    # 案の選択は本文を受けない
    if has_choice and data.get("body") is not None:
        msg = "body: 案の選択には本文を渡せません"
        raise CommentInvalidError(msg)
    body = None if has_choice else _validate_body(data.get("body"))
    target, loc, thread = _parse_destination(data)
    choice = None
    if has_choice:
        choice = _parse_choice(data["choice"])
        # 案の選択は検討事項に向け、箇所・返信先を持たない
        if target is None:
            msg = "choice: choice を渡すときは target も渡してください"
            raise CommentInvalidError(msg)
        if loc is not None or thread is not None:
            msg = "choice: loc・thread と一緒には渡せません"
            raise CommentInvalidError(msg)
        # CLAUDE.md は案を持たない
        if is_claude_md_target(target):
            msg = f"choice: {target} には案を選べません"
            raise CommentInvalidError(msg)
    comment_id, created = data.get("id"), data.get("created")
    if comment_id is not None:
        # `C-{数字}` の形式でない
        if not isinstance(comment_id, str) or _COMMENT_ID_PATTERN.match(comment_id) is None:
            msg = f"id: {COMMENT_ID_PREFIX}-{{連番}} の形で渡してください"
            raise CommentInvalidError(msg)
        # 元に戻す日時が無い
        if not isinstance(created, str):
            msg = "created: id を渡すときは created も渡してください"
            raise CommentInvalidError(msg)
    elif created is not None:
        msg = "id: created を渡すときは id も渡してください"
        raise CommentInvalidError(msg)
    return CommentInput(
        target=target,
        loc=loc,
        thread=thread,
        body=body,
        id=comment_id,
        created=created,
        choice=choice,
    )


def _parse_choice(value: object) -> str:
    """案の選択が `key` に文字列を持つオブジェクトかを確認し、選んだ案の記号を返却する。"""
    key = value.get("key") if is_dict(value) else None
    # 構造が崩れている
    if not isinstance(key, str) or not key:
        msg = "choice: {key} のオブジェクトで渡してください"
        raise CommentInvalidError(msg)
    return key


def _parse_destination(data: Mapping[str, object]) -> tuple[str | None, Location | None, str | None]:
    """要求の向けた先（`target` と `loc` の組か、`thread`）の構造を確認する。"""
    target = data.get("target")
    # 向ける項目が文字列でない
    if target is not None and not isinstance(target, str):
        msg = "target: 文字列で渡してください"
        raise CommentInvalidError(msg)
    loc = None
    if data.get("loc") is not None:
        # 箇所だけで項目が無い
        if target is None:
            msg = "target: loc を渡すときは target も渡してください"
            raise CommentInvalidError(msg)
        loc = parse_location(data["loc"])
        # CLAUDE.md は値のキーを持たない
        if is_claude_md_target(target) and loc.kind != "body":
            msg = f"loc: {target} には本文の箇所だけを指定できます"
            raise CommentInvalidError(msg)
    thread = data.get("thread")
    if thread is not None:
        # 返信先が文字列でない
        if not isinstance(thread, str):
            msg = "thread: 文字列で渡してください"
            raise CommentInvalidError(msg)
        # 返信先を項目・箇所と一緒に引き渡した
        if target is not None or loc is not None:
            msg = "thread: target・loc と一緒には渡せません"
            raise CommentInvalidError(msg)
    return target, loc, thread


def _validate_body(value: object) -> str:
    """本文が文字列で、前後の空白を除いて 1〜`MAX_BODY_CHARS` 文字かを確認し、空白を除いた本文を返却する。"""
    # 文字列でない
    if not isinstance(value, str):
        msg = "body: 文字列で渡してください"
        raise CommentInvalidError(msg)
    body = value.strip()
    # 空白だけか、上限を超える
    if not body or len(body) > MAX_BODY_CHARS:
        msg = f"body: 1〜{MAX_BODY_CHARS} 文字で渡してください"
        raise CommentInvalidError(msg)
    return body


def _stale_reason(
    workspace: Workspace,
    threads: list[Thread],
    comment: ReviewComment,
    external_body: ExternalBodyFn | None,
    claude_md: _ClaudeMdLookup,
) -> str | None:
    """向けた項目が消えた・箇所が今の項目に合わない・返信先が無いかクローズ・案を選べないときの理由を返却する（送信できれば None）。"""
    if comment.choice is not None and comment.target is not None:
        return _check_choice(workspace, comment.target, comment.choice)
    return _destination_reason(
        workspace, threads, comment.target, comment.loc, comment.thread, external_body, claude_md
    )


def _check_choice(workspace: Workspace, target: str, key: str) -> str | None:
    """案の選択が向けた検討事項に当てはまるかを確認し、合わない理由を返却する（当てはまれば None）。"""
    try:
        ref = find_item(workspace, target)
    except ItemNotFoundError:
        return f"{target} がありません"
    # 検討事項でない
    if ref.kind != DECISION_KIND:
        return f"{target} は検討事項ではありません"
    status = ref.item.get("status")
    # 案を選べる状態でない
    if status not in CHOOSABLE_STATUSES:
        return f"{target} は {status} のため案を選べません"
    options = ref.item.get("options")
    keys = {str(option.get("key")) for option in (options if is_list(options) else []) if is_dict(option)}
    # 選んだ記号の案が無い
    if key not in keys:
        return f"{target} に案 {key} がありません"
    return None


def _write_user_choices(workspace: Workspace, choices: list[ReviewComment], *, at: str) -> bool:
    """送信する案の選択を検討事項の `user_choice` に適用し、変更履歴とまとまりを追加して 1 回で書き込む。書き込んだかを返却する。"""
    updates: list[tuple[str, dict[str, object]]] = []
    for comment in choices:
        target = str(comment.target)
        current = find_item(workspace, target).item.get(USER_CHOICE_KEY) or {}
        # 同じ記号の利用者の選択を持つ: 書き換えない
        if current.get("key") == comment.choice:
            continue
        updates.append((target, {"key": comment.choice, "at": at}))
    # 書き換える検討事項が無い
    if not updates:
        return False
    loaded = load_changes(workspace.root)
    pending_by = loaded["pending"].get("by", "ai")
    record, _ = commit_pending(
        loaded,
        EXTERNAL_SUMMARY if pending_by == "external" else AI_PENDING_SUMMARY,
        at,
        by=pending_by,
    )
    staged = Staged(
        workspace=workspace,
        items=workspace.items,
        touched=frozenset(),
        bodies={},
        history=load_item_history(workspace.root),
        changes=record,
    )
    for target, chosen in updates:
        staged, _ = stage_update(
            staged, target, {USER_CHOICE_KEY: chosen}, lambda: at, editor=USER_EDITOR
        )
    record, _ = commit_pending(staged.changes, CHOICE_SUMMARY, at, by=USER_EDITOR)
    written = save_batch(
        workspace,
        BatchChange(
            items={kind: staged.items[kind] for kind in KINDS if kind in staged.touched},
            bodies=[],
            history=dict(staged.history),
            changes=dict(record),
        ),
    )
    accept_written(workspace.root, written)
    return True


def _commit_pending_set(workspace: Workspace, *, at: str) -> bool:
    """`changes.yaml` のまだまとめていない変更を 1 つのまとまりにして書き込む。まとめる変更が無ければ書き込まない。書き込んだかを返却する。"""
    loaded = load_changes(workspace.root)
    pending = loaded["pending"]
    # まとめる変更が無い
    if not pending["added"] and not pending["changed"] and not pending.get("removed"):
        return False
    pending_by = pending.get("by", "ai")
    record, _ = commit_pending(
        loaded,
        EXTERNAL_SUMMARY if pending_by == "external" else AI_PENDING_SUMMARY,
        at,
        by=pending_by,
    )
    written = save_batch(workspace, BatchChange(items={}, changes=dict(record)))
    accept_written(workspace.root, written)
    return True


def _record_turn_point(root: Path, at: str) -> None:
    """今の `last_seq` と受け付けた日時を今回の差分の始まりとして書き込む。書き込めなくても送信を取り消さない。"""
    try:
        save_turn_point(root, load_changes(root)["last_seq"], at)
    except (WriteFailedError, OSError) as error:
        # 巻き戻しの範囲に含めない: 理由を記録するだけにする
        logger.warning("今回の差分の始まりを記録できません: %s", error)


def _restore_choice_files(root: Path, previous: dict[Path, bytes | None], *, wrote: bool) -> None:
    """利用者の選択を書き込んだ `decisions.yaml`・`history.yaml`・`changes.yaml` を前の中身に戻し、変更の検知にも戻した中身を伝える。"""
    # 利用者の選択を書き込んでいない: 戻すものが無い
    if not wrote:
        return
    for path, content in previous.items():
        _restore_file(path, content)
    accept_written(
        root,
        {
            path.name: (None if content is None else content.decode("utf-8"))
            for path, content in previous.items()
        },
    )


def _destination_reason(
    workspace: Workspace,
    threads: list[Thread],
    target: str | None,
    loc: Location | None,
    thread: str | None,
    external_body: ExternalBodyFn | None,
    claude_md: _ClaudeMdLookup,
) -> str | None:
    """向けた先（項目と箇所か、返信先のスレッド）へ今送れないときの理由を返却する（送信できれば None）。"""
    # 返信: 返信先のスレッドが無いかクローズ
    if thread is not None:
        found = _find_thread(threads, thread)
        if found is None:
            return f"スレッド {thread} がありません"
        return _closed_reason(found)
    # 項目に紐づかないコメントは確認するものが無い
    if target is None:
        return None
    # CLAUDE.md: 一覧に無くても送信でき、箇所のみを今の本文で確認する
    if is_claude_md_target(target):
        return None if loc is None else check_claude_md_location(claude_md.find(target), target, loc)
    try:
        item = find_item(workspace, target).item
    except ItemNotFoundError:
        return f"{target} がありません"
    if loc is None:
        return None
    return check_location(workspace, item, loc, external_body=external_body)


class _ClaudeMdLookup:
    """適用されている CLAUDE.md の一覧を、最初に必要になったときに 1 回だけ検索して保持する。"""

    def __init__(self, find: FindClaudeMd | None) -> None:
        """検索する関数を受け取る。無ければ、空の一覧として扱う。"""
        self._find: FindClaudeMd | None = find
        self._files: Sequence[ClaudeMdFile] | None = None

    @property
    def files(self) -> Sequence[ClaudeMdFile]:
        """適用されている CLAUDE.md の一覧。"""
        if self._files is None:
            self._files = () if self._find is None else self._find()
        return self._files

    def find(self, target: str) -> ClaudeMdFile | None:
        """向け先のファイルを返却する。一覧に無ければ None。"""
        return find_target(self.files, target)


def _check_claude_md(target: str, loc: Location | None, claude_md: _ClaudeMdLookup) -> None:
    """CLAUDE.md を向け先にできるかと、箇所が今の本文に合うかを確認する。直下の 2 つは、ファイルの有無を確認しない。"""
    if target.startswith(CLAUDE_MD_TARGET_PREFIX):
        require_claude_md(target, claude_md.files)
    reason = None if loc is None else check_claude_md_location(claude_md.find(target), target, loc)
    if reason is not None:
        raise CommentConflictError(reason)


def _find_thread(threads: list[Thread], thread_id: str) -> Thread | None:
    """ID のスレッドを利用者の画面に出す範囲（`public_view`）で返却する（無いか公開していなければ None）。"""
    found = next((thread for thread in threads if thread.id == thread_id), None)
    return None if found is None else public_view(found)


def _closed_reason(thread: Thread) -> str | None:
    """スレッドがクローズのときの理由を返却する（オープンなら None）。"""
    if thread.status == "closed":
        return f"スレッド {thread.id} はクローズです"
    return None


def _title_of(workspace: Workspace, item_id: str | None) -> str | None:
    """項目のタイトルを返却する（項目に紐づかないか、消えていれば None。CLAUDE.md はファイル名）。"""
    if item_id is None:
        return None
    if is_claude_md_target(item_id):
        return claude_md_name(item_id)
    try:
        return find_item(workspace, item_id).item["title"]
    except ItemNotFoundError:
        return None


def _number_of(comment: ReviewComment) -> int:
    """コメントの ID の連番を返却する。"""
    return _number_of_id(comment.id)


def _number_of_id(comment_id: str) -> int:
    """コメントの ID の連番を返却する。"""
    return int(comment_id.removeprefix(f"{COMMENT_ID_PREFIX}-"))


def read_validated(path: Path, schema_name: str) -> object | None:
    """YAML を読み込んでスキーマと突き合わせる（ファイルが無ければ None）。"""
    # ファイルが無い: 0 件として扱う
    if not path.is_file():
        return None
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として例外を送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{path.name}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))))
    errors = sorted(
        schema_errors(Draft202012Validator(schema), value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って例外を送出する
    if errors:
        raise SchemaMismatchError(
            [
                f"{path.name}: {format_path(error.absolute_path)}: {error.message}"
                for error in errors
            ]
        )
    return value


def _comment_dict(comment: ReviewComment) -> dict[str, object]:
    """コメントを YAML に書き込む辞書にする（持たない `target`・`loc`・`thread`・`body`・`choice` は書き込まない）。"""
    result: dict[str, object] = {"id": comment.id}
    if comment.target is not None:
        result["target"] = comment.target
    if comment.loc is not None:
        result["loc"] = location_to_dict(comment.loc)
    if comment.body is not None:
        result["body"] = comment.body
    result["created"] = comment.created
    if comment.thread is not None:
        result["thread"] = comment.thread
    if comment.choice is not None:
        result["choice"] = {"key": comment.choice}
    return result


def _draft_dict(draft: Draft) -> dict[str, object]:
    """下書きを YAML に書き込む辞書にする（持たない `target`・`loc`・`thread` は書き込まない）。"""
    result: dict[str, object] = {}
    if draft.target is not None:
        result["target"] = draft.target
    if draft.loc is not None:
        result["loc"] = location_to_dict(draft.loc)
    result["body"] = draft.body
    result["updated"] = draft.updated
    if draft.thread is not None:
        result["thread"] = draft.thread
    return result


def _write_comments(root: Path, seq: int, items: list[ReviewComment]) -> None:
    """`seq` とコメントの並びを `comments.yaml` に書き込む。"""
    _write_yaml(
        records_root(root) / COMMENTS_FILE,
        {"seq": seq, "items": [_comment_dict(comment) for comment in items]},
    )


def _write_drafts(root: Path, drafts: list[Draft]) -> None:
    """下書きの並びを `drafts.yaml` に書き込む。"""
    _write_yaml(
        records_root(root) / DRAFTS_FILE, {"items": [_draft_dict(draft) for draft in drafts]}
    )


def _remove_draft(
    root: Path, target: str | None, loc: Location | None, thread: str | None
) -> None:
    """同じ向けた先の下書きがあれば削除する。削除できなくても溜めたコメントは残す。"""
    try:
        drafts = load_drafts(root)
        kept = [
            draft for draft in drafts if (draft.target, draft.loc, draft.thread) != (target, loc, thread)
        ]
        # 削除する下書きが無い
        if len(kept) == len(drafts):
            return
        _write_drafts(root, kept)
    except (WriteFailedError, SchemaMismatchError) as error:
        logger.warning("下書きを消せなかった: %s", error)


def _restore_file(path: Path, previous: bytes | None) -> None:
    """ファイルを前の中身に戻す（前が無かったときは削除する）。"""
    # 前は無かった: 追加したファイルを削除する
    if previous is None:
        path.unlink(missing_ok=True)
        return
    _write_yaml(path, previous.decode("utf-8"))


def _write_yaml(path: Path, data: dict[str, object] | str) -> None:
    """ワークスペースの 1 ファイルを一時ファイルから置き換える（文字列はそのまま書き込む）。"""
    text = data if isinstance(data, str) else dump_yaml(data)
    try:
        temp = write_temp(path, text)
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えに失敗: 一時ファイルを削除し、前の中身を残す
        remove_files([temp])
        raise write_failed(path, error) from error
