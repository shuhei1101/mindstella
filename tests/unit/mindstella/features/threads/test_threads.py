"""threads.py（スレッドの読み書き）の単体テスト。"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypedDict, cast

import pytest
import yaml
from mindstella.features.threads import threads
from mindstella.shared.errors import (
    ArgumentError,
    FeedbackTargetMissingError,
    ItemNotFoundError,
    SchemaMismatchError,
    ThreadClosedError,
    ThreadCloseRejectedError,
    ThreadKeepRejectedError,
    ThreadNotFoundError,
    WriteFailedError,
)

import payload_helpers
from claude_md_helpers import Finder
from json_values import as_dict, as_dicts, as_list, as_str
from mindstella.shared import store
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.shared.kinds import Kind

    from fixture_types import (
        FailingReplace,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteThreads,
    )

# now の代わりに返却する日時
FIXED_NOW = "2026-10-13T03:00:00+00:00"

# 本文の文を指す箇所（資料 A-1 の本文 `A_BODY` の 2 行目の文）
LINE2_LOC = {"kind": "body", "quote": "言い換えたい文", "prefix": "1 行目", "suffix": "3 行目"}

# 資料 A-1 の本文
A_BODY = "1 行目\n言い換えたい文\n3 行目"

# 一覧の head の文字数（設計書の定数 HEAD_CHARS）
HEAD_CHARS = 80

# 本文の上限・要約と理由の上限（設計書の定数 MAX_BODY_CHARS・MAX_SUMMARY_CHARS）
MAX_BODY_CHARS = 10000
MAX_SUMMARY_CHARS = 400

# 時刻の違う書き込みに使用する日時
T_0030 = "2026-10-12T00:30:00+00:00"
T_0100 = "2026-10-12T01:00:00+00:00"
T_0200 = "2026-10-12T02:00:00+00:00"

# 旧更新日時（書き換えたかを更新日時で確認するため、先にファイルをこの時刻へ戻す）
OLD_MTIME_SEC = 1_000_000_000


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


def _read_threads(root: Path) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml を読み込んで、スレッドの並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _find(raw: list[dict[str, object]], thread_id: str) -> dict[str, object]:
    """スレッドの並びから、ID のスレッドを返却する。"""
    return next(thread for thread in raw if thread["id"] == thread_id)


class _ListArgs(TypedDict, total=False):
    """`list_threads` へ引き渡すキーワード引数。"""

    status: Literal["open", "closed", "all"] | None
    tag: str | None
    ai_unread: bool
    awaiting: bool


class _ViewArgs(TypedDict, total=False):
    """`view_thread` へ引き渡すキーワード引数。"""

    unread_only: bool


class _CreateArgs(TypedDict, total=False):
    """`create_thread` へ引き渡すキーワード引数。"""

    body: str
    summary: str
    tags: list[str] | None
    target: str | None


class _UpdateArgs(TypedDict, total=False):
    """`update_thread` へ引き渡すキーワード引数。"""

    summary: str | None
    tags: list[str] | None
    take: bool


def _without_seen(posts: list[dict[str, object]]) -> list[dict[str, object]]:
    """書き込みの並びから、利用者の既読のキーを除いた並びを返却する。"""
    return [{key: value for key, value in post.items() if key != "seen"} for post in posts]


def _post(post_id: str, *, author: Literal["user", "ai"] = "user", **overrides: object) -> threads.Post:
    """書き込みを作る（AI が読み込んでいない、取り込んでいない利用者の書き込みが既定。利用者の既読は利用者の書き込みだけが真）。"""
    post = threads.Post(
        id=post_id,
        author=author,
        body=f"{post_id}の本文",
        created=T_0100,
        read=author == "ai",
        seen=author == "user",
    )
    return replace(post, **overrides)


def _thread(**overrides: object) -> threads.Thread:
    """オープン・要約 `決着`・タグなし・公開した利用者の書き込み TH-1-1 だけのスレッド TH-1 に、引き渡したキーを重ねて作る。"""
    thread = threads.Thread(id="TH-1", status="open", tags=[], summary="決着", posts=[_post("TH-1-1")], events=[])
    return replace(thread, **overrides)


def _event(kind: Literal["closed", "reopened"], *, published: bool = True) -> threads.ThreadEvent:
    """AI の状態の記録を作る。"""
    return threads.ThreadEvent(kind=kind, author="ai", reason=None, created=T_0200, published=published)


def _keep(**overrides: object) -> threads.Keep:
    """公開済みの AI の残す指定（理由 `一覧`・最後の書き込み TH-1-1）に、引き渡したキーを重ねて作る。"""
    keep = threads.Keep(author="ai", reason="一覧", created=T_0200, last_post="TH-1-1")
    return replace(keep, **overrides)


# 公開していない AI の残す指定（threads.yaml の keep）
UNPUBLISHED_AI_KEEP = {
    "author": "ai",
    "reason": "一覧",
    "created": T_0200,
    "last_post": "TH-1-1",
    "published": False,
}


def _mtime(path: Path) -> int | None:
    """ファイルの更新日時を返却する。ファイルが無ければ None。"""
    return path.stat().st_mtime_ns if path.exists() else None


def _age(path: Path) -> int | None:
    """ファイルがあれば更新日時を旧時刻へ戻し、その更新日時を返却する。ファイルが無ければ None。"""
    # ファイルが無い場合は戻すものが無い
    if path.exists():
        os.utime(path, (OLD_MTIME_SEC, OLD_MTIME_SEC))
    return _mtime(path)


def test_load_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """並びの順に読み込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai"),
            target="D-1",
            loc=LINE2_LOC,
            events=[
                {"kind": "closed", "author": "ai", "reason": None, "created": T_0100},
            ],
        ),
        make_thread("TH-2"),
    )
    # 実行
    result = threads.load_threads(root)
    # 検証
    assert [thread.id for thread in result] == ["TH-1", "TH-2"]
    assert (len(result[0].posts), len(result[0].events)) == (2, 1)
    assert (result[1].target, result[1].loc) == (None, None)


def test_load_threads_when_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ファイルが無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = threads.load_threads(root)
    # 検証
    assert result == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("items: [", id="unreadable"),
        pytest.param(
            "items:\n  - id: TH-1\n    status: open\n    tags: []\n    summary: null\n    events: []\n",
            id="posts_removed",
        ),
        pytest.param(
            "items:\n  - id: TH-1\n    status: done\n    tags: []\n    summary: null\n"
            "    posts:\n      - id: TH-1-1\n        author: user\n        body: 本文\n"
            "        created: 2026-10-12T00:00:00+00:00\n        read: false\n        seen: true\n        taken: null\n"
            "    events: []\n",
            id="status_done",
        ),
    ],
)
def test_load_threads_when_invalid(
    make_workspace: MakeWorkspace, make_item: MakeItem, text: str
) -> None:
    """読み込めない・合わないファイルは読み込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": text})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        threads.load_threads(root)
    assert exc_info.value.lines[0].startswith("threads.yaml: ")


def test_write_threads(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """持たないキーを書き込まず、再読み込みすると同じになる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    written = [
        threads.Thread(
            id="TH-1",
            status="open",
            tags=[],
            summary=None,
            posts=[_post("TH-1-1"), _post("TH-1-2", author="ai")],
            events=[],
        )
    ]
    # 実行
    threads._write_threads(root, written)
    # 検証
    assert threads.load_threads(root) == written
    raw = _find(_read_threads(root), "TH-1")
    assert ("target" in raw, "loc" in raw, raw["summary"]) == (False, False, None)
    user_post, ai_post = as_list(raw["posts"])
    assert as_dict(user_post)["taken"] is None
    assert "taken" not in as_dict(ai_post)
    assert ("comment" in as_dict(user_post), "comment" in as_dict(ai_post)) == (False, False)


def test_write_threads_when_write_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """置き換えに失敗したら前のスレッドを残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    monkeypatch.setattr(threads.os, "replace", failing_replace("threads.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        threads._write_threads(root, threads.load_threads(root))
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before
    assert list(root.rglob("*.tmp")) == []


RAW_THREADS = (
    "items:\n"
    "  - id: TH-1\n    status: waiting\n    target: D-9\n"
    "    posts:\n      - {author: user, taken: null}\n"
    "  - id: TH-2\n    status: closed\n    target: D-1\n"
    "    posts:\n      - {author: user, taken: '2026-10-12T00:30:00+00:00'}\n"
    "  - id: TH-3\n    status: open\n"
    "  - id: 4\n    target: D-1\n"
    "  - id: TH-5\n    target: 7\n"
)


def test_raw_thread_targets(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """合わないファイルから、ID と向けた項目が文字列のスレッドだけを、取り込み待ちかを添えて取得する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": RAW_THREADS})
    # 実行
    result = threads.raw_thread_targets(root)
    # 検証
    assert result == [("TH-1", "D-9", True), ("TH-2", "D-1", False)]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(": : :\n  - [", id="not_yaml"),
        pytest.param("items: 3\n", id="items_not_list"),
        pytest.param("- id: TH-1\n", id="not_mapping"),
    ],
)
def test_raw_thread_targets_when_unreadable(
    make_workspace: MakeWorkspace, make_item: MakeItem, text: str
) -> None:
    """読み込めない・スレッドの並びでないファイルは、取得できるものが無い（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": text})
    # 実行
    result = threads.raw_thread_targets(root)
    # 検証
    assert result == []


def test_awaiting_posts() -> None:
    """取り込んでいない利用者の書き込みだけを返却する（正常系）。"""
    # 準備
    with_awaiting = threads.Thread(
        id="TH-1",
        status="open",
        tags=[],
        summary=None,
        posts=[
            _post("TH-1-1", taken=T_0100),
            _post("TH-1-2", author="ai"),
            _post("TH-1-3"),
        ],
        events=[],
    )
    only_ai = threads.Thread(
        id="TH-2",
        status="open",
        tags=[],
        summary=None,
        posts=[_post("TH-2-1", author="ai")],
        events=[],
    )
    # 実行
    result = (threads.awaiting_posts(with_awaiting), threads.awaiting_posts(only_ai))
    # 検証
    assert [post.id for post in result[0]] == ["TH-1-3"]
    assert result[1] == []


def test_list_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既定はオープンだけを最後の書き込みの新しい順に返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="写しの取り方"))
    two_lines = "a" * 49 + "\n" + "b" * 50
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", created=T_0030),
            make_post("TH-1-2", author="ai", created=T_0100),
            target="D-1",
            summary="写しの話",
        ),
        make_thread("TH-2", status="closed"),
        make_thread(
            "TH-3",
            make_post("TH-3-1", body=two_lines, created=T_0200),
        ),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace)
    # 検証
    assert [row["id"] for row in result] == ["TH-3", "TH-1"]
    by_id = {row["id"]: row for row in result}
    assert (by_id["TH-1"]["target_title"], by_id["TH-1"]["last_author"]) == ("写しの取り方", "ai")
    assert by_id["TH-3"]["summary"] is None
    assert by_id["TH-3"]["head"] == "a" * 49 + " " + "b" * (HEAD_CHARS - 50)


@pytest.mark.parametrize(
    ("kwargs", "expected_ids"),
    [
        pytest.param({"awaiting": True}, ["TH-1", "TH-2"], id="status_omitted"),
        pytest.param({"awaiting": True, "status": "open"}, ["TH-1"], id="status_open"),
    ],
)
def test_list_threads_when_awaiting(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    kwargs: _ListArgs,
    expected_ids: list[str],
) -> None:
    """取り込み待ちは状態を引き渡さなければクローズも返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", created=T_0100)),
        make_thread("TH-2", make_post("TH-2-1", created=T_0030), status="closed"),
        make_thread("TH-3", make_post("TH-3-1", taken=T_0100)),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace, **kwargs)
    # 検証
    assert sorted(str(row["id"]) for row in result) == expected_ids
    assert all(isinstance(row["awaiting"], int) and row["awaiting"] >= 1 for row in result)


def test_list_threads_when_tag_and_unread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """タグと未読を両方満たすものだけ返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True),
            make_post("TH-1-2", read=False),
            tags=["画面"],
        ),
        make_thread("TH-2", make_post("TH-2-1", read=True), tags=["画面"]),
        make_thread("TH-3", make_post("TH-3-1", read=False), tags=["起票"]),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace, tag="画面", ai_unread=True)
    # 検証
    assert [(row["id"], row["ai_unread"]) for row in result] == [("TH-1", 1)]


@pytest.mark.parametrize(
    ("raw_files", "expected"),
    [
        pytest.param(
            {
                "threads.yaml": (
                    "items:\n"
                    "  - {id: TH-2, status: open, tags: [], summary: null, events: [],\n"
                    "     posts: [{id: TH-2-1, author: user, body: 本文, created: '2026-10-12T01:00:00+00:00', read: false, seen: true, taken: null}]}\n"
                    "  - {id: TH-10, status: open, tags: [], summary: null, events: [],\n"
                    "     posts: [{id: TH-10-1, author: user, body: 本文, created: '2026-10-12T01:00:00+00:00', read: false, seen: true, taken: null}]}\n"
                )
            },
            [("TH-10", None, None), ("TH-2", None, None)],
            id="same_time",
        ),
        pytest.param({}, [], id="missing_file"),
        pytest.param(
            {
                "threads.yaml": (
                    "items:\n"
                    "  - {id: TH-1, status: open, tags: [], summary: null, events: [], target: D-9,\n"
                    "     posts: [{id: TH-1-1, author: user, body: 本文, created: '2026-10-12T01:00:00+00:00', read: false, seen: true, taken: null}]}\n"
                )
            },
            [("TH-1", "D-9", None)],
            id="removed_target",
        ),
    ],
)
def test_list_threads_when_same_time_or_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    raw_files: dict[str, str],
    expected: list[tuple[str, str | None, str | None]],
) -> None:
    """同じ日時は連番の大きい順。ファイルが無ければ空。消えた項目はタイトルを None にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files=raw_files)
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace)
    # 検証
    assert [(row["id"], row["target"], row["target_title"]) for row in result] == expected


@pytest.mark.parametrize(
    ("kwargs", "expected_post_ids", "expected_omitted"),
    [
        pytest.param({}, ["TH-1-3"], 2, id="unread_only"),
        pytest.param({"unread_only": False}, ["TH-1-1", "TH-1-2", "TH-1-3"], 0, id="all"),
    ],
)
def test_view_thread(kwargs: _ViewArgs, expected_post_ids: list[str], expected_omitted: int) -> None:
    """未読だけか全部かを選ぶ（正常系）。"""
    # 準備
    thread = _thread(
        posts=[
            _post("TH-1-1", read=True, taken=T_0100),
            _post("TH-1-2", author="ai"),
            _post("TH-1-3", read=False),
        ],
        events=[_event("closed")],
    )
    # 実行
    view, unread_ids = threads.view_thread(thread, {}, **kwargs)
    # 検証
    posts = payload_helpers.rows(view["posts"])
    assert [post["id"] for post in posts] == expected_post_ids
    assert (view["omitted_posts"], unread_ids) == (expected_omitted, ["TH-1-3"])
    assert len(payload_helpers.entries(view["events"])) == 1
    assert next(post for post in posts if post["id"] == "TH-1-3")["read"] is False


@pytest.mark.parametrize(
    ("titles", "expected_title"),
    [pytest.param({"D-1": "問い"}, "問い", id="found"), pytest.param({}, None, id="missing")],
)
def test_view_thread_when_target(titles: dict[str, str | None], expected_title: str | None) -> None:
    """向けた項目のタイトルを対応から引く（正常系）。"""
    # 準備
    thread = _thread(target="D-1")
    # 実行
    view, _ = threads.view_thread(thread, titles)
    # 検証
    assert view["target_title"] == expected_title


def test_mark_read(
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """引き渡した書き込みだけを既読にし、1 回で書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2")),
        make_thread("TH-2", make_post("TH-2-1")),
    )
    calls = _count_replace(monkeypatch)
    # 実行
    threads.mark_read(root, {"TH-1": ["TH-1-1"], "TH-2": ["TH-2-1"]})
    # 検証
    raw = _read_threads(root)
    first, second = as_dicts(_find(raw, "TH-1")["posts"])
    other = as_dicts(_find(raw, "TH-2")["posts"])[0]
    assert (first["read"], second["read"], other["read"]) == (True, False, True)
    assert (first["taken"], second["taken"], other["taken"]) == (None, None, None)
    assert len(calls) == 1


def test_mark_read_when_nothing_changes(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既に既読なら書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    mtime_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    threads.mark_read(root, {"TH-1": ["TH-1-1"]})
    # 検証
    assert (root / RECORD_DIR / "threads.yaml").stat().st_mtime_ns == mtime_before


def test_mark_seen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読を全て既読にし、ほかは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    events = [{"kind": "closed", "author": "ai", "reason": None, "created": T_0200}]
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai", seen=False),
            make_post("TH-1-3", author="ai", read=False, seen=False),
            status="closed",
            summary="要約",
            tags=["画面"],
            events=events,
        ),
        make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False)),
    )
    before = _read_threads(root)
    # 実行
    result = threads.mark_seen(root, "TH-1")
    # 検証
    assert result == ["TH-1-2", "TH-1-3"]
    raw = _read_threads(root)
    first = _find(raw, "TH-1")
    assert [post["seen"] for post in as_dicts(first["posts"])] == [True, True, True]
    # 利用者の既読以外は呼ぶ前と同じ
    assert _without_seen(as_dicts(first["posts"])) == _without_seen(as_dicts(_find(before, "TH-1")["posts"]))
    assert (first["status"], first["summary"], first["tags"], first["events"]) == (
        "closed",
        "要約",
        ["画面"],
        events,
    )
    assert _find(raw, "TH-2") == _find(before, "TH-2")


def test_mark_seen_when_nothing_unseen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読が無ければ書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", seen=True)))
    mtime_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    result = threads.mark_seen(root, "TH-1")
    # 検証
    assert result == []
    assert _mtime(root / RECORD_DIR / "threads.yaml") == mtime_before


def test_mark_seen_when_thread_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """無いスレッドは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-9"):
        threads.mark_seen(root, "TH-9")
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_create_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """連番を振って AI の既読の書き込みで立てる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"), make_thread("TH-3"))
    workspace = store.load_workspace(root)
    # 実行
    result = threads.create_thread(
        workspace,
        body=" 起票してよいですか ",
        summary="起票の確認",
        tags=["起票"],
        target="D-1",
        now=_fixed_now,
    )
    # 検証
    assert result == ("TH-4", "TH-4-1", FIXED_NOW)
    created = _find(_read_threads(root), "TH-4")
    assert (created["status"], created["tags"], created["events"]) == ("open", ["起票"], [])
    assert (created["summary"], created["target"]) == ("起票の確認", "D-1")
    post = as_dict(as_list(created["posts"])[0])
    assert (post["author"], post["read"], post["seen"], post["body"]) == (
        "ai",
        True,
        False,
        "起票してよいですか",
    )
    assert "taken" not in post
    assert (created["published"], post["published"]) == (False, False)


def test_create_thread_when_first(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ファイルが無ければ作って TH-1。項目を指さないスレッドは target を書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    # 実行
    thread_id, _, _ = threads.create_thread(
        workspace, body="お知らせ", summary="知らせ", now=_fixed_now
    )
    # 検証
    assert thread_id == "TH-1"
    assert "target" not in _find(_read_threads(root), "TH-1")


@pytest.mark.parametrize(
    ("params", "exception", "argument"),
    [
        pytest.param({"body": "  "}, ArgumentError, "body", id="blank_body"),
        pytest.param(
            {"summary": "あ" * (MAX_SUMMARY_CHARS + 1)}, ArgumentError, "summary", id="long_summary"
        ),
        pytest.param({"tags": ["a", "a"]}, ArgumentError, "tags", id="duplicated_tags"),
        pytest.param({"tags": [""]}, ArgumentError, "tags", id="empty_tag"),
        pytest.param({"target": "D-99"}, ItemNotFoundError, None, id="missing_target"),
    ],
)
def test_create_thread_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    params: _CreateArgs,
    exception: type[Exception],
    argument: str | None,
) -> None:
    """構造の誤りと無い項目は作成しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    kwargs: _CreateArgs = {"body": "本文", "summary": "要約", **params}
    # 実行・検証
    with pytest.raises(exception) as exc_info:
        threads.create_thread(workspace, now=_fixed_now, **kwargs)
    assert getattr(exc_info.value, "argument", None) == argument
    assert not (root / RECORD_DIR / "threads.yaml").exists()


def test_create_thread_when_boundary(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ちょうど上限の本文と要約を受ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    # 実行
    threads.create_thread(
        workspace,
        body="あ" * MAX_BODY_CHARS,
        summary="い" * MAX_SUMMARY_CHARS,
        now=_fixed_now,
    )
    # 検証
    created = _find(_read_threads(root), "TH-1")
    assert len(as_str(as_dicts(created["posts"])[0]["body"])) == MAX_BODY_CHARS
    assert len(as_str(created["summary"])) == MAX_SUMMARY_CHARS


def test_reply_thread() -> None:
    """返信を追加し、要約を書き直し、既読の書き込みだけを取り込み済みにする（正常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", read=True), _post("TH-1-2", read=False)])
    # 実行
    updated, result = threads.reply_thread(thread, body="返信です", summary="書き直した要約", at=FIXED_NOW)
    # 検証
    assert (result.post, result.created, result.taken) == ("TH-1-3", FIXED_NOW, ["TH-1-1"])
    first, second, reply = updated.posts
    assert updated.summary == "書き直した要約"
    assert (first.taken, second.taken) == (FIXED_NOW, None)
    assert (reply.author, reply.read, reply.seen) == ("ai", True, False)


def test_reply_thread_when_no_take() -> None:
    """take が偽なら取り込み済みにしない（正常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", read=True)])
    # 実行
    updated, result = threads.reply_thread(thread, body="返信です", summary="要約", take=False, at=FIXED_NOW)
    # 検証
    assert result.taken == []
    assert updated.posts[0].taken is None


@pytest.mark.parametrize(
    ("status", "body", "summary", "exception", "message"),
    [
        pytest.param("closed", "返信", "要約", ThreadClosedError, "set_thread_status", id="closed"),
        pytest.param("open", "", "要約", ArgumentError, "body", id="empty_body"),
        pytest.param(
            "open", "返信", "あ" * (MAX_SUMMARY_CHARS + 1), ArgumentError, "summary", id="long_summary"
        ),
    ],
)
def test_reply_thread_when_rejected(
    status: str, body: str, summary: str, exception: type[Exception], message: str
) -> None:
    """クローズ・形式の誤りは断る（異常系）。"""
    # 準備
    thread = _thread(status=status)
    # 実行・検証
    with pytest.raises(exception, match=message):
        threads.reply_thread(thread, body=body, summary=summary, at=FIXED_NOW)


def test_set_thread_status() -> None:
    """クローズにして記録を追加し、取り込み待ちは変えない（正常系）。"""
    # 準備
    thread = _thread()
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="closed", reason=" 案 A で決着 ", author="user", at=FIXED_NOW
    )
    # 検証
    assert change.changed is True
    assert updated.status == "closed"
    assert updated.events[-1] == threads.ThreadEvent(
        kind="closed", author="user", reason="案 A で決着", created=FIXED_NOW
    )
    assert updated.posts[0].taken is None


def test_set_thread_status_when_reopen() -> None:
    """オープンに戻す。空白だけの理由は持たない（正常系）。"""
    # 準備
    thread = _thread(status="closed")
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="open", reason="  ", author="user", at=FIXED_NOW
    )
    # 検証
    assert change.changed is True
    last = updated.events[-1]
    assert (last.kind, last.author, last.reason) == ("reopened", "user", None)


def test_set_thread_status_when_same() -> None:
    """既にその状態なら書き換えない（正常系）。"""
    # 準備
    thread = _thread()
    # 実行
    updated, change = threads.set_thread_status(thread, status="open", author="ai", at=FIXED_NOW)
    # 検証
    assert change.changed is False
    assert updated is thread


@pytest.mark.parametrize(
    ("author", "status", "reason", "argument"),
    [
        pytest.param("ai", "done", None, "status", id="bad_status"),
        pytest.param("ai", "closed", "あ" * (MAX_SUMMARY_CHARS + 1), "reason", id="long_reason"),
        pytest.param("ai", "keep", " ", "reason", id="ai_keep_without_reason"),
        pytest.param("user", "keep", "a", "reason", id="user_keep_with_reason"),
    ],
)
def test_set_thread_status_when_rejected(
    author: Literal["user", "ai"], status: str, reason: str | None, argument: str
) -> None:
    """構造の誤りは断る（異常系）。"""
    # 準備
    thread = _thread()
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        threads.set_thread_status(thread, status=status, reason=reason, author=author, at=FIXED_NOW)
    assert exc_info.value.argument == argument


def test_set_thread_status_when_ai_closes() -> None:
    """AI は取り込み済みで利用者が既読のスレッドをクローズにできる。最後の書き込みが利用者でも確認しない（正常系）。"""
    # 準備
    thread = _thread(
        posts=[
            _post("TH-1-1", read=True, taken=T_0100),
            _post("TH-1-2", author="ai", seen=True),
            _post("TH-1-3", read=True, taken=T_0200),
        ]
    )
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="closed", reason="了解を受けた", author="ai", at=FIXED_NOW
    )
    # 検証
    assert change.changed is True
    assert (updated.status, updated.events[-1].author) == ("closed", "ai")


@pytest.mark.parametrize(
    ("posts", "expected_lines"),
    [
        pytest.param([_post("TH-1-1", read=True)], [("TH-1-1", "take: true")], id="awaiting_read"),
        pytest.param([_post("TH-1-1")], [("TH-1-1", "thread")], id="awaiting_unread"),
        pytest.param(
            [_post("TH-1-1", read=True, taken=T_0100), _post("TH-1-2", author="ai")],
            [("TH-1-2", "利用者が読むまで")],
            id="unseen",
        ),
        pytest.param(
            [_post("TH-1-1", read=True), _post("TH-1-2", author="ai")],
            [("TH-1-1", "take: true"), ("TH-1-2", "利用者が読むまで")],
            id="both",
        ),
    ],
)
def test_set_thread_status_when_close_rejected(
    posts: list[threads.Post], expected_lines: list[tuple[str, str]]
) -> None:
    """取り込み待ちか利用者の未読があれば、AI はクローズにできない（異常系）。"""
    # 準備
    thread = _thread(posts=posts)
    # 実行・検証
    with pytest.raises(ThreadCloseRejectedError, match="TH-1") as exc_info:
        threads.set_thread_status(thread, status="closed", reason="話が済んだ", author="ai", at=FIXED_NOW)
    lines = exc_info.value.lines
    assert [(post_id in line, guide in line) for line, (post_id, guide) in zip(lines, expected_lines, strict=True)] == [
        (True, True)
    ] * len(expected_lines)


def test_set_thread_status_when_ai_reopens() -> None:
    """AI がオープンに戻すときは取り込み待ちと利用者の未読を確認しない（正常系）。"""
    # 準備
    thread = _thread(status="closed", posts=[_post("TH-1-1"), _post("TH-1-2", author="ai")])
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="open", reason="質問に答える", author="ai", at=FIXED_NOW
    )
    # 検証
    assert change.changed is True
    assert updated.status == "open"


def test_set_thread_status_when_already_closed() -> None:
    """既にクローズのスレッドは、取り込み待ちがあっても確認せずに書き換えない（正常系）。"""
    # 準備
    thread = _thread(status="closed")
    # 実行
    updated, change = threads.set_thread_status(thread, status="closed", author="ai", at=FIXED_NOW)
    # 検証
    assert change.changed is False
    assert updated is thread


def test_update_thread() -> None:
    """クローズのスレッドの既読の書き込みを取り込み済みにし、要約を書き直す（正常系）。"""
    # 準備
    thread = _thread(
        status="closed",
        tags=["画面"],
        posts=[_post("TH-1-1", author="ai"), _post("TH-1-2", read=True)],
        events=[_event("closed")],
    )
    # 実行
    updated, taken = threads.update_thread(thread, summary="書き直した要約", take=True, at=FIXED_NOW)
    # 検証
    assert taken == ["TH-1-2"]
    assert (updated.summary, updated.posts[1].taken) == ("書き直した要約", FIXED_NOW)
    assert (updated.tags, updated.status, len(updated.events)) == (["画面"], "closed", 1)


@pytest.mark.parametrize(
    "tags", [pytest.param(["起票", "資料"], id="replace"), pytest.param([], id="clear")]
)
def test_update_thread_when_tags(tags: list[str]) -> None:
    """タグを置き換える・削除する（正常系）。"""
    # 準備
    thread = _thread(tags=["画面"], summary="前の要約")
    # 実行
    updated, taken = threads.update_thread(thread, tags=tags, at=FIXED_NOW)
    # 検証
    assert taken == []
    assert (updated.tags, updated.summary) == (tags, "前の要約")


@pytest.mark.parametrize(
    ("kwargs", "argument"),
    [
        pytest.param({}, "summary", id="nothing"),
        pytest.param({"summary": " "}, "summary", id="blank_summary"),
        pytest.param({"tags": ["a", "a"]}, "tags", id="duplicated_tags"),
    ],
)
def test_update_thread_when_rejected(kwargs: _UpdateArgs, argument: str) -> None:
    """変えるものが無い・構造の誤りは断る（異常系）。"""
    # 準備
    thread = _thread()
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        threads.update_thread(thread, at=FIXED_NOW, **kwargs)
    assert exc_info.value.argument == argument


def _input(comment: str, **overrides: object) -> threads.UserPostInput:
    """追加する利用者の書き込みを作る（新規スレッドの最初の書き込みで項目 D-1 を指すのが既定）。"""
    post = threads.UserPostInput(comment=comment, thread=None, target="D-1", loc=None, body=f"{comment}の本文")
    return replace(post, **overrides)


def test_append_user_posts(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """新規スレッドを作成し、返信を末尾に追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.md": A_BODY})
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2")),
        make_thread("TH-3", make_post("TH-3-1"), make_post("TH-3-2")),
    )
    posts = [
        _input("C-1"),
        _input("C-2", target="A-1", loc=LINE2_LOC),
        _input("C-3", target=None),
        _input("C-4", thread="TH-1", target=None),
    ]
    # 実行
    sent_at, sent = threads.append_user_posts(root, posts, now=_fixed_now)
    # 検証
    assert sent_at == FIXED_NOW
    assert [(item.comment, item.thread, item.post) for item in sent] == [
        ("C-1", "TH-4", "TH-4-1"),
        ("C-2", "TH-5", "TH-5-1"),
        ("C-3", "TH-6", "TH-6-1"),
        ("C-4", "TH-1", "TH-1-3"),
    ]
    raw = _read_threads(root)
    new_thread = _find(raw, "TH-4")
    assert (new_thread["status"], new_thread["tags"], new_thread["summary"]) == ("open", [], None)
    assert new_thread["target"] == "D-1"
    assert _find(raw, "TH-5")["loc"] == LINE2_LOC
    assert ("target" in _find(raw, "TH-6"), "loc" in _find(raw, "TH-6")) == (False, False)
    reply = as_dict(as_list(_find(raw, "TH-1")["posts"])[2])
    assert (reply["author"], reply["read"], reply["seen"], reply["taken"], reply["comment"]) == (
        "user",
        False,
        True,
        None,
        "C-4",
    )
    assert (reply["created"], reply["body"]) == (FIXED_NOW, "C-4の本文")
    # 追加した書き込みはどれも利用者の既読
    added = [as_list(_find(raw, thread_id)["posts"])[-1] for thread_id in ("TH-4", "TH-5", "TH-6", "TH-1")]
    assert [as_dict(post)["seen"] for post in added] == [True, True, True, True]


def test_append_user_posts_when_first(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ファイルが無ければ作って TH-1（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    _, sent = threads.append_user_posts(root, [_input("C-1")], now=_fixed_now)
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent] == [
        ("C-1", "TH-1", "TH-1-1")
    ]
    assert (root / RECORD_DIR / "threads.yaml").exists()


def test_append_user_posts_when_already_sent(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既に送信したコメントは追加せずにその書き込みを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", comment="C-1")))
    # 実行
    _, sent = threads.append_user_posts(root, [_input("C-1"), _input("C-2")], now=_fixed_now)
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent] == [
        ("C-1", "TH-1", "TH-1-1"),
        ("C-2", "TH-2", "TH-2-1"),
    ]
    raw = _read_threads(root)
    assert (len(raw), len(as_list(_find(raw, "TH-1")["posts"]))) == (2, 1)


def test_append_user_posts_when_write_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """置き換えに失敗したら前のスレッドを残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    monkeypatch.setattr(threads.os, "replace", failing_replace("threads.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        threads.append_user_posts(root, [_input("C-1")], now=_fixed_now)
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_threads_for_preview(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """クローズも含めて返却し、AI の既読と取り込み済みを含めず、利用者の既読を含める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="写しの取り方"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", created=T_0100), target="D-1"),
        make_thread(
            "TH-2",
            make_post("TH-2-1", created=T_0200, comment="C-1", seen=False),
            status="closed",
            target="D-9",
            events=[{"kind": "closed", "author": "user", "reason": None, "created": T_0200}],
        ),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.threads_for_preview(workspace)
    # 検証
    thread_rows = payload_helpers.rows(result["threads"])
    assert [thread["id"] for thread in thread_rows] == ["TH-2", "TH-1"]
    second, first = thread_rows
    assert (first["target_title"], second["target_title"]) == ("写しの取り方", None)
    assert len(payload_helpers.entries(second["events"])) == 1
    posts = payload_helpers.rows(first["posts"]) + payload_helpers.rows(second["posts"])
    for post in posts:
        assert {"read", "taken", "comment"}.isdisjoint(post)
    assert [post["seen"] for post in posts] == [True, False]


def test_threads_for_preview_when_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """ファイルが無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    # 実行
    result = threads.threads_for_preview(workspace)
    # 検証
    assert result == {"threads": []}


def test_reset_unread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既読を全て未読に戻し、ほかは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    events = [{"kind": "closed", "author": "ai", "reason": None, "created": T_0200}]
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai", seen=False),
            make_post("TH-1-3", read=True),
            make_post("TH-1-4", read=False),
            status="closed",
            summary="要約",
            tags=["画面"],
            events=events,
        ),
    )
    # 実行
    count = threads.reset_unread(root)
    # 検証
    assert count == 3
    raw = _find(_read_threads(root), "TH-1")
    assert [post["read"] for post in as_dicts(raw["posts"])] == [False, False, False, False]
    # 利用者の既読は戻さない
    assert [post["seen"] for post in as_dicts(raw["posts"])] == [True, False, True, True]
    assert as_dicts(raw["posts"])[0]["taken"] == T_0100
    assert (raw["status"], raw["summary"], raw["tags"], raw["events"]) == (
        "closed",
        "要約",
        ["画面"],
        events,
    )


@pytest.mark.parametrize(
    "raw_files",
    [
        pytest.param(
            {
                "threads.yaml": (
                    "items:\n"
                    "  - {id: TH-1, status: open, tags: [], summary: null, events: [],\n"
                    "     posts: [{id: TH-1-1, author: user, body: 本文, created: '2026-10-12T01:00:00+00:00', read: false, seen: true, taken: null}]}\n"
                )
            },
            id="all_unread",
        ),
        pytest.param({}, id="missing_file"),
    ],
)
def test_reset_unread_when_nothing(
    make_workspace: MakeWorkspace, make_item: MakeItem, raw_files: dict[str, str]
) -> None:
    """全て未読かファイルが無ければ書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files=raw_files)
    state_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    count = threads.reset_unread(root)
    # 検証
    assert count == 0
    assert _mtime(root / RECORD_DIR / "threads.yaml") == state_before


def _write_status_threads(
    root: Path,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    *,
    written: bool,
) -> None:
    """状態の取得の数え方を確認するスレッドを 2 つ書き込む（written が偽なら threads.yaml を作らない）。"""
    if not written:
        return
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", author="ai", seen=False, created=T_0030),
            make_post("TH-1-2", author="ai", seen=True, created=T_0100),
        ),
        make_thread(
            "TH-2",
            make_post("TH-2-1", author="ai", seen=False, created=T_0100),
            make_post("TH-2-2", created=T_0200),
        ),
    )


def _read_threads_text(root: Path) -> str | None:
    """threads.yaml の中身。無ければ None。"""
    path = root / RECORD_DIR / "threads.yaml"
    return path.read_text(encoding="utf-8") if path.is_file() else None


@pytest.mark.parametrize(
    ("written", "expected"),
    [
        pytest.param(True, (2, 1, T_0200), id="threads"),
        pytest.param(False, (0, 0, None), id="missing"),
    ],
)
def test_status_counts(
    *,
    written: bool,
    expected: tuple[int, int, str | None],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """2 つの数と最後の日時を数え、何も書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _write_status_threads(root, make_post, make_thread, write_threads, written=written)
    before = _read_threads_text(root)
    # 実行
    counts = threads.status_counts(root)
    # 検証
    assert counts == expected
    assert _read_threads_text(root) == before


def _write_if(root: Path, write_threads: WriteThreads, *items: dict[str, object], written: bool) -> None:
    """written が真ならスレッドを threads.yaml に書き込む（偽なら threads.yaml を作らない）。"""
    # 書き込まない場合は threads.yaml が無いワークスペースのまま
    if written:
        write_threads(root, *items)


# 公開していない AI のクローズの記録（threads.yaml の events の 1 件）
UNPUBLISHED_AI_CLOSE = {
    "kind": "closed",
    "author": "ai",
    "reason": None,
    "created": T_0200,
    "published": False,
}


def test_list_threads_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないものも返却し、公開したかを添える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai", seen=False, published=False),
        ),
        make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False),
        make_thread("TH-3", published_values={"summary": "案の相談", "tags": ["案"]}),
        make_thread("TH-4"),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace, status="all")
    # 検証
    by_id = {str(row["id"]): row for row in result}
    assert sorted(by_id) == ["TH-1", "TH-2", "TH-3", "TH-4"]
    assert [by_id[key]["published"] for key in ["TH-1", "TH-2", "TH-3", "TH-4"]] == [
        False,
        False,
        False,
        True,
    ]
    assert by_id["TH-1"]["posts"] == 2


def test_view_thread_when_unpublished() -> None:
    """公開していないものも公開したかを添えて返却する（正常系）。"""
    # 準備
    thread = _thread(
        status="closed",
        posts=[
            _post("TH-1-1", read=True, taken=T_0100),
            _post("TH-1-2", author="ai", published=False),
        ],
        events=[_event("closed", published=False)],
    )
    # 実行
    view, _ = threads.view_thread(thread, {}, unread_only=False)
    # 検証
    assert view["published"] is True
    assert [(post["id"], post["published"]) for post in payload_helpers.rows(view["posts"])] == [
        ("TH-1-1", True),
        ("TH-1-2", False),
    ]
    assert payload_helpers.rows(view["events"])[0]["published"] is False
    assert view["status"] == "closed"


@pytest.mark.parametrize(
    ("overrides", "expected_values"),
    [
        pytest.param({}, threads.PublishedValues(summary="案の相談", tags=["案"]), id="published"),
        # 1 回返信した後と同じ状態（2 回目の返信を確認する）
        pytest.param(
            {
                "summary": "1 回目の要約",
                "published_values": threads.PublishedValues(summary="案の相談", tags=["案"]),
            },
            threads.PublishedValues(summary="案の相談", tags=["案"]),
            id="twice",
        ),
        pytest.param({"published": False}, None, id="unpublished_thread"),
    ],
)
def test_reply_thread_when_published_values(
    overrides: dict[str, object], expected_values: threads.PublishedValues | None
) -> None:
    """公開済みのスレッドの要約を書き直すときだけ、前の要約とタグを残す（正常系）。"""
    # 準備
    thread = _thread(**{"summary": "案の相談", "tags": ["案"], **overrides})
    # 実行
    updated, _ = threads.reply_thread(thread, body="返信", summary="書き直した要約", at=FIXED_NOW)
    # 検証
    assert updated.posts[-1].published is False
    assert updated.published_values == expected_values


def test_set_thread_status_when_ai_unpublished() -> None:
    """AI の状態の記録を公開していない状態で追加する（正常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", read=True, taken=T_0100)])
    # 実行
    updated, change = threads.set_thread_status(thread, status="closed", author="ai", at=FIXED_NOW)
    # 検証
    assert change.changed is True
    assert (updated.events[-1].author, updated.events[-1].published) == ("ai", False)


@pytest.mark.parametrize(
    ("status", "reason", "expected_changed", "expected_status", "expected_events"),
    [
        pytest.param(
            "closed",
            "案 A で決着",
            True,
            "closed",
            [threads.ThreadEvent(kind="closed", author="user", reason="案 A で決着", created=FIXED_NOW)],
            id="user_closes",
        ),
        pytest.param("open", None, False, "open", [], id="user_reopens"),
    ],
)
def test_set_thread_status_when_user_drops_unpublished(
    status: str,
    reason: str | None,
    *,
    expected_changed: bool,
    expected_status: str,
    expected_events: list[threads.ThreadEvent],
) -> None:
    """利用者は公開していない AI の記録を削除してから状態を決める（正常系）。"""
    # 準備
    thread = _thread(status="closed", events=[_event("closed", published=False)])
    # 実行
    updated, change = threads.set_thread_status(
        thread, status=status, reason=reason, author="user", at=FIXED_NOW
    )
    # 検証
    assert change.changed is expected_changed
    assert (updated.status, updated.events) == (expected_status, expected_events)


def test_set_thread_status_when_user_unpublished_thread() -> None:
    """利用者からは公開していないスレッドが無い（異常系）。"""
    # 準備
    thread = _thread(id="TH-2", posts=[_post("TH-2-1", author="ai")], published=False)
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-2"):
        threads.set_thread_status(thread, status="closed", author="user", at=FIXED_NOW)


@pytest.mark.parametrize(
    ("overrides", "expected_values"),
    [
        pytest.param({}, threads.PublishedValues(summary="案の相談", tags=["案"]), id="published"),
        pytest.param(
            {"published_values": threads.PublishedValues(summary="前の要約", tags=["前"])},
            threads.PublishedValues(summary="前の要約", tags=["前"]),
            id="already_kept",
        ),
        pytest.param({"published": False}, None, id="unpublished_thread"),
    ],
)
def test_update_thread_when_published_values(
    overrides: dict[str, object], expected_values: threads.PublishedValues | None
) -> None:
    """公開済みのスレッドの要約・タグを書き換えるときだけ、前の値を残す（正常系）。"""
    # 準備
    thread = _thread(**{"summary": "案の相談", "tags": ["案"], **overrides})
    # 実行
    updated, _ = threads.update_thread(thread, tags=["決着"], at=FIXED_NOW)
    # 検証
    assert updated.published_values == expected_values


def test_append_user_posts_when_unpublished_ai_close(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していない AI のクローズがあるスレッドへの返信は、クローズを削除してオープンのまま追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSE],
        ),
    )
    post = threads.UserPostInput(comment="C-1", thread="TH-1", target=None, loc=None, body="続き")
    # 実行
    threads.append_user_posts(root, [post], now=_fixed_now)
    # 検証
    raw = _find(_read_threads(root), "TH-1")
    assert (raw["status"], raw["events"]) == ("open", [])
    assert (as_dicts(raw["posts"])[-1]["comment"], as_dicts(raw["posts"])[-1]["body"]) == ("C-1", "続き")


def test_append_user_posts_when_unpublished_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないスレッドへは返信できない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False)
    )
    before = _read_threads_text(root)
    post = threads.UserPostInput(comment="C-1", thread="TH-2", target=None, loc=None, body="続き")
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-2"):
        threads.append_user_posts(root, [post], now=_fixed_now)
    assert _read_threads_text(root) == before


def test_threads_for_preview_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していない AI の書き込み・スレッド・状態の記録・要約を返却しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", created=T_0030),
            make_post("TH-1-2", author="ai", seen=False, created=T_0200, published=False),
            status="closed",
            summary="決着",
            events=[UNPUBLISHED_AI_CLOSE],
            published_values={"summary": "案の相談", "tags": []},
        ),
        make_thread(
            "TH-2", make_post("TH-2-1", author="ai", seen=False, created=T_0200), published=False
        ),
        make_thread("TH-3", make_post("TH-3-1", created=T_0100)),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.threads_for_preview(workspace)
    # 検証
    thread_rows = payload_helpers.rows(result["threads"])
    assert [thread["id"] for thread in thread_rows] == ["TH-3", "TH-1"]
    first = thread_rows[1]
    assert (first["status"], first["summary"]) == ("open", "案の相談")
    assert [post["id"] for post in payload_helpers.rows(first["posts"])] == ["TH-1-1"]
    assert first["events"] == []


def test_mark_seen_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していない AI の書き込みは既読にしない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai", seen=False),
            make_post("TH-1-3", author="ai", seen=False, published=False),
        ),
    )
    # 実行
    result = threads.mark_seen(root, "TH-1")
    # 検証
    assert result == ["TH-1-2"]
    assert as_dicts(_find(_read_threads(root), "TH-1")["posts"])[2]["seen"] is False


def test_mark_seen_when_unpublished_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないスレッドは無いものとして扱う（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False)
    )
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-2"):
        threads.mark_seen(root, "TH-2")


def test_status_counts_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していない AI の書き込みを未読の数と最後の日時に入れない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0030, created=T_0030),
            make_post("TH-1-2", author="ai", seen=False, created=T_0100),
            make_post("TH-1-3", author="ai", seen=False, created=T_0200, published=False),
        ),
        make_thread(
            "TH-2", make_post("TH-2-1", author="ai", seen=False, created=T_0200), published=False
        ),
    )
    # 実行
    counts = threads.status_counts(root)
    # 検証
    assert counts == (1, 0, T_0100)


def _events(specs: list[tuple[Literal["closed", "reopened"], bool]]) -> list[threads.ThreadEvent]:
    """(種類, 公開したか) の並びから AI の状態の記録の並びを作る。"""
    return [_event(kind, published=published) for kind, published in specs]


def test_public_view() -> None:
    """公開していない書き込みと状態の記録を除き、前の状態と公開した要約にする（正常系）。"""
    # 準備
    thread = _thread(
        status="closed",
        posts=[_post("TH-1-1"), _post("TH-1-2", author="ai", published=False)],
        events=[_event("closed", published=False)],
        published_values=threads.PublishedValues(summary="案の相談", tags=["案"]),
    )
    # 実行
    result = threads.public_view(thread)
    # 検証
    assert result is not None
    assert [post.id for post in result.posts] == ["TH-1-1"]
    assert (result.events, result.status, result.summary, result.tags) == ([], "open", "案の相談", ["案"])


@pytest.mark.parametrize(
    ("status", "event_specs", "expected_status"),
    [
        pytest.param("open", [("closed", True), ("reopened", False)], "closed", id="reopen_unpublished"),
        pytest.param("closed", [("reopened", True), ("closed", False)], "open", id="close_unpublished"),
    ],
)
def test_public_view_when_reopened_before(
    status: str, event_specs: list[tuple[Literal["closed", "reopened"], bool]], expected_status: str
) -> None:
    """公開していない記録の前の記録から状態を決める（正常系）。"""
    # 準備
    thread = _thread(status=status, events=_events(event_specs))
    # 実行
    result = threads.public_view(thread)
    # 検証
    assert result is not None
    assert (result.status, len(result.events)) == (expected_status, 1)


def test_public_view_when_unpublished_thread() -> None:
    """公開していないスレッドは出さない（正常系）。"""
    # 準備
    thread = _thread(id="TH-2", posts=[_post("TH-2-1", author="ai")], published=False)
    # 実行
    result = threads.public_view(thread)
    # 検証
    assert result is None


def test_public_view_when_all_published() -> None:
    """全て公開済みならそのまま（正常系）。"""
    # 準備
    thread = _thread(events=[_event("closed")], status="closed")
    # 実行
    result = threads.public_view(thread)
    # 検証
    assert result == thread


def test_publish_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないものを全て公開し、差分のリンクを追加したまとまりへ書き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai", body="[変更](#diff=next)", published=False),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSE],
        ),
        make_thread("TH-2", make_post("TH-2-1", author="ai"), published=False),
        make_thread("TH-3", published_values={"summary": "案の相談", "tags": []}),
        make_thread("TH-4"),
    )
    th4_before = _find(_read_threads(root), "TH-4")
    # 実行
    result = threads.publish_threads(root, set_id="V-2")
    # 検証
    assert result == ["TH-1", "TH-2", "TH-3"]
    raw = _read_threads(root)
    th1, th2, th3 = _find(raw, "TH-1"), _find(raw, "TH-2"), _find(raw, "TH-3")
    assert "published" not in as_dicts(th1["posts"])[1]
    assert "published" not in as_dicts(th1["events"])[0]
    assert "published" not in th2
    assert "published_values" not in th3
    assert as_dicts(th1["posts"])[1]["body"] == "[変更](#diff=V-2)"
    assert _find(raw, "TH-4") == th4_before


def test_publish_threads_when_no_set(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとまりを追加しなかったときは差分のリンクを書き換えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai", body="[変更](#diff=next)", published=False),
        ),
    )
    # 実行
    result = threads.publish_threads(root, set_id=None)
    # 検証
    assert result == ["TH-1"]
    post = as_dict(as_list(_find(_read_threads(root), "TH-1")["posts"])[1])
    assert "published" not in post
    assert post["body"] == "[変更](#diff=next)"


@pytest.mark.parametrize("written", [pytest.param(True, id="all_published"), pytest.param(False, id="missing")])
def test_publish_threads_when_nothing(
    *,
    written: bool,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開するものが無ければ書かない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    threads_path = root / RECORD_DIR / "threads.yaml"
    _write_if(root, write_threads, make_thread("TH-1"), written=written)
    before = _age(threads_path)
    # 実行
    result = threads.publish_threads(root, set_id="V-2")
    # 検証
    assert result == []
    assert _mtime(threads_path) == before


@pytest.mark.parametrize(
    ("thread_overrides", "post_overrides", "written", "expected"),
    [
        pytest.param({}, {"published": False}, True, True, id="post"),
        pytest.param({"events": [UNPUBLISHED_AI_CLOSE], "status": "closed"}, {}, True, True, id="event"),
        pytest.param({"published": False}, {}, True, True, id="thread"),
        pytest.param({"keep": UNPUBLISHED_AI_KEEP}, {}, True, True, id="keep"),
        pytest.param({"published_values": {"summary": None, "tags": []}}, {}, True, True, id="values"),
        pytest.param({}, {}, True, False, id="all_published"),
        pytest.param({}, {}, False, False, id="missing"),
    ],
)
def test_has_unpublished(
    thread_overrides: dict[str, object],
    post_overrides: dict[str, object],
    *,
    written: bool,
    expected: bool,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないものがあれば真（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    thread = make_thread("TH-1", make_post("TH-1-1", author="ai", **post_overrides), **thread_overrides)
    _write_if(root, write_threads, thread, written=written)
    # 実行
    result = threads.has_unpublished(root)
    # 検証
    assert result is expected


# CLAUDE.md の向け先と、そのファイル名の組
CLAUDE_MD_PARAMS = [
    pytest.param("local-rule", "CLAUDE.local.md", id="local"),
    pytest.param("workspace-rule", "CLAUDE.md", id="workspace"),
    pytest.param("claude-md:/a/rules.md", "rules.md", id="other"),
]


@pytest.mark.parametrize(("target", "_file"), CLAUDE_MD_PARAMS)
def test_create_thread_when_claude_md(
    make_workspace: MakeWorkspace, make_item: MakeItem, target: str, _file: str
) -> None:
    """CLAUDE.md へ向けたスレッドは項目を検索せずに立てる（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行
    thread_id, _, _ = threads.create_thread(
        workspace,
        body="表を 3 列にしました",
        summary="ルールの表",
        target=target,
        now=_fixed_now,
        find_claude_md=Finder({target: Path("/a/rules.md")}),
    )
    # 検証
    assert _find(_read_threads(workspace.root), thread_id)["target"] == target


def test_create_thread_when_claude_md_not_applied(make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree) -> None:
    """一覧に無い CLAUDE.md へのスレッドは立てない（異常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    before = snapshot_tree(workspace.root)
    # 実行・検証
    with pytest.raises(ItemNotFoundError):
        threads.create_thread(
            workspace,
            body="表を 3 列にしました",
            summary="ルールの表",
            target="claude-md:/a/rules.md",
            now=_fixed_now,
            find_claude_md=Finder({}),
        )
    assert snapshot_tree(workspace.root) == before


@pytest.mark.parametrize(("target", "file"), CLAUDE_MD_PARAMS)
def test_list_threads_when_claude_md(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    target: str,
    file: str,
) -> None:
    """CLAUDE.md へ向けたスレッドのタイトルはファイル名にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-7", target=target))
    # 実行
    result = threads.list_threads(store.load_workspace(root))
    # 検証
    assert [(row["id"], row["target_title"]) for row in result] == [("TH-7", file)]


@pytest.mark.parametrize(("target", "file"), CLAUDE_MD_PARAMS)
def test_view_thread_when_claude_md(tmp_path: Path, target: str, file: str) -> None:
    """CLAUDE.md へ向けたスレッドのタイトルはファイル名にする（正常系）。"""
    # 準備
    thread = _thread(target=target)
    # 実行
    result, _ = threads.view_thread(thread, titles=threads.titles_in(tmp_path, [target]))
    # 検証
    assert (result["target"], result["target_title"]) == (target, file)


@pytest.mark.parametrize(("target", "file"), CLAUDE_MD_PARAMS)
def test_threads_for_preview_when_claude_md(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    target: str,
    file: str,
) -> None:
    """CLAUDE.md へ向けたスレッドのタイトルはファイル名にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-7", target=target))
    # 実行
    result = threads.threads_for_preview(store.load_workspace(root))
    # 検証
    assert [(thread["id"], thread["target_title"]) for thread in payload_helpers.rows(result["threads"])] == [
        ("TH-7", file)
    ]


@pytest.mark.parametrize(
    ("keep", "expected_raw"),
    [
        pytest.param(
            _keep(published=False),
            {"author": "ai", "reason": "一覧", "created": T_0200, "last_post": "TH-1-1", "published": False},
            id="ai_unpublished",
        ),
        pytest.param(
            _keep(author="user", reason=None),
            {"author": "user", "reason": None, "created": T_0200, "last_post": "TH-1-1"},
            id="user",
        ),
        pytest.param(None, None, id="none"),
    ],
)
def test_write_threads_when_keep(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    keep: threads.Keep | None,
    expected_raw: dict[str, object] | None,
) -> None:
    """残す指定を書き込んで読み戻す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    written = [_thread(keep=keep)]
    # 実行
    threads._write_threads(root, written)
    # 検証
    assert threads.load_threads(root) == written
    assert _find(_read_threads(root), "TH-1").get("keep") == expected_raw


def test_list_threads_when_seen_and_keep(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """利用者の既読と有効な残す指定を添える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    keep = {"author": "ai", "reason": "一覧", "created": T_0200}
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", author="ai", seen=False)),
        make_thread("TH-2", make_post("TH-2-1", author="ai", seen=True)),
        make_thread("TH-3", make_post("TH-3-1")),
        make_thread(
            "TH-4", make_post("TH-4-1", author="ai", seen=True), keep={**keep, "last_post": "TH-4-1"}
        ),
        make_thread(
            "TH-5",
            make_post("TH-5-1", author="ai", seen=True),
            make_post("TH-5-2", author="ai", seen=True),
            keep={**keep, "last_post": "TH-5-1"},
        ),
    )
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace)
    # 検証
    assert {row["id"]: (row["seen"], row["keep"]) for row in result} == {
        "TH-1": (False, None),
        "TH-2": (True, None),
        "TH-3": (True, None),
        "TH-4": (True, keep),
        "TH-5": (True, None),
    }


def test_set_thread_status_when_take() -> None:
    """取り込み済みにしてから、クローズの条件を確認する（正常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", read=True)])
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="closed", author="ai", take=True, at=FIXED_NOW
    )
    # 検証
    assert (change.changed, change.taken) == (True, ["TH-1-1"])
    assert (updated.status, updated.posts[0].taken) == ("closed", FIXED_NOW)


@pytest.mark.parametrize(
    ("author", "reason", "expected"),
    [
        pytest.param("ai", "一覧", ("ai", "一覧", "TH-1-3", False), id="ai"),
        pytest.param("user", None, ("user", None, "TH-1-2", True), id="user"),
    ],
)
def test_set_thread_status_when_keep(
    author: Literal["user", "ai"], reason: str | None, expected: tuple[str, str | None, str, bool]
) -> None:
    """オープンのまま残す指定を書き、状態の記録を加えない（正常系）。"""
    # 準備
    thread = _thread(
        posts=[
            _post("TH-1-1", read=True, taken=T_0100),
            _post("TH-1-2", author="ai"),
            _post("TH-1-3", author="ai", published=False),
        ]
    )
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="keep", reason=reason, author=author, at=FIXED_NOW
    )
    # 検証
    assert updated.keep is not None
    keep = updated.keep
    assert (keep.author, keep.reason, keep.last_post, keep.published) == expected
    assert (keep.created, change.changed, change.kept) == (FIXED_NOW, True, True)
    assert (updated.status, updated.events) == ("open", [])


@pytest.mark.parametrize(
    ("author", "reason", "expected_changed", "expected_keep"),
    [
        pytest.param("ai", "一覧", False, ("ai", "一覧"), id="same"),
        pytest.param("ai", "別の理由", True, ("ai", "別の理由"), id="other_reason"),
        pytest.param("user", None, True, ("user", None), id="other_author"),
    ],
)
def test_set_thread_status_when_keep_same_or_replaced(
    author: Literal["user", "ai"],
    reason: str | None,
    *,
    expected_changed: bool,
    expected_keep: tuple[str, str | None],
) -> None:
    """同じ指定は変えず、違う指定は全て置き換える（正常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", read=True, taken=T_0100)], keep=_keep())
    # 実行
    updated, change = threads.set_thread_status(
        thread, status="keep", reason=reason, author=author, at=FIXED_NOW
    )
    # 検証
    assert (change.changed, change.kept) == (expected_changed, True)
    assert (updated is thread) is not expected_changed
    assert updated.keep is not None
    assert (updated.keep.author, updated.keep.reason) == expected_keep


def test_set_thread_status_when_user_keep_same() -> None:
    """利用者の指定が有効かは公開した範囲で決め、公開していない AI の書き込みがあっても変えない（正常系）。"""
    # 準備
    thread = _thread(
        posts=[_post("TH-1-1"), _post("TH-1-2", author="ai", published=False)],
        keep=_keep(author="user", reason=None),
    )
    # 実行
    updated, change = threads.set_thread_status(thread, status="keep", author="user", at=FIXED_NOW)
    # 検証
    assert (change.changed, change.kept) == (False, True)
    assert updated is thread


@pytest.mark.parametrize(
    ("status", "author", "expected_words"),
    [
        pytest.param("closed", "ai", [], id="closed_ai"),
        pytest.param("closed", "user", [], id="closed_user"),
        pytest.param("open", "ai", ["TH-1-1"], id="awaiting"),
    ],
)
def test_set_thread_status_when_keep_rejected(
    status: str, author: Literal["user", "ai"], expected_words: list[str]
) -> None:
    """クローズと取り込み待ちは残せない（異常系）。"""
    # 準備
    thread = _thread(status=status)
    # 実行・検証
    with pytest.raises(ThreadKeepRejectedError, match="TH-1") as exc_info:
        threads.set_thread_status(
            thread,
            status="keep",
            reason={"ai": "一覧", "user": None}[author],
            author=author,
            at=FIXED_NOW,
        )
    assert len(exc_info.value.lines) == len(expected_words)
    assert all(word in line for word, line in zip(expected_words, exc_info.value.lines, strict=True))


@pytest.mark.parametrize(
    ("overrides", "author", "expected_changed", "expected_kept"),
    [
        pytest.param({"keep": _keep()}, "user", True, False, id="user_releases_ai"),
        pytest.param({"keep": _keep(published=False)}, "user", False, True, id="user_unpublished"),
        pytest.param({"keep": _keep(author="user", reason=None)}, "ai", False, True, id="ai_keeps_user"),
        pytest.param({"keep": _keep(), "status": "closed"}, "ai", True, False, id="ai_reopens"),
    ],
)
def test_set_thread_status_when_keep_released(
    overrides: dict[str, object],
    author: Literal["user", "ai"],
    *,
    expected_changed: bool,
    expected_kept: bool,
) -> None:
    """利用者のオープンは、画面に出ている残す指定を解除する（正常系）。"""
    # 準備
    thread = _thread(**overrides)
    # 実行
    updated, change = threads.set_thread_status(thread, status="open", author=author, at=FIXED_NOW)
    # 検証
    assert change.changed is expected_changed
    assert (updated.keep is not None) is expected_kept


def _append_summary(word: str) -> Callable[[threads.Thread], tuple[threads.Thread, str]]:
    """要約の末尾へ word を加え、加えた後の要約を結果にする書き換えを作る。"""

    def _edit(thread: threads.Thread) -> tuple[threads.Thread, str]:
        """要約の末尾へ文字を加える。"""
        summary = f"{thread.summary}{word}"
        return replace(thread, summary=summary), summary

    return _edit


def _reject_closed(thread: threads.Thread) -> tuple[threads.Thread, str]:
    """どのスレッドもクローズとして断る。"""
    raise ThreadClosedError(thread.id)


def _unchanged(thread: threads.Thread) -> tuple[threads.Thread, str]:
    """スレッドを変えずに返却する。"""
    return thread, ""


def _count_replace(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """os.replace の呼び出しを記録して元の関数を呼ぶように差し替え、記録の並びを返却する。"""
    calls: list[int] = []
    original = os.replace

    def _replace(src: str | Path, dst: str | Path) -> None:
        """呼び出しを記録して、元の関数で置き換える。"""
        calls.append(1)
        original(src, dst)

    monkeypatch.setattr(threads.os, "replace", _replace)
    return calls


def test_edit_threads(
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """並びの順に適用し、1 回で書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, *(make_thread(f"TH-{number}", summary="要約") for number in (1, 2, 3)))
    calls = _count_replace(monkeypatch)
    # 実行
    result = threads.edit_threads(
        root,
        [("TH-3", _append_summary("a")), ("TH-1", _append_summary("b")), ("TH-3", _append_summary("c"))],
    )
    # 検証
    assert result == ["要約a", "要約b", "要約ac"]
    assert [(thread["id"], thread["summary"]) for thread in _read_threads(root)] == [
        ("TH-1", "要約b"),
        ("TH-2", "要約"),
        ("TH-3", "要約ac"),
    ]
    assert len(calls) == 1


def test_edit_threads_when_some_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """適用できない件を結果に入れ、ほかの件は書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", summary="要約"), make_thread("TH-2", summary="要約"))
    # 実行
    result = threads.edit_threads(
        root, [("TH-1", _append_summary("a")), ("TH-9", _append_summary("b")), ("TH-2", _reject_closed)]
    )
    # 検証
    assert result[0] == "要約a"
    assert [type(error) for error in result[1:]] == [ThreadNotFoundError, ThreadClosedError]
    assert "TH-9" in str(result[1])
    assert [thread["summary"] for thread in _read_threads(root)] == ["要約a", "要約"]


@pytest.mark.parametrize(
    "edits",
    [
        pytest.param([("TH-1", _unchanged)], id="unchanged"),
        pytest.param([("TH-9", _append_summary("a"))], id="only_missing"),
        pytest.param([], id="empty"),
    ],
)
def test_edit_threads_when_nothing_changes(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    edits: list[tuple[str, Callable[[threads.Thread], tuple[threads.Thread, str]]]],
) -> None:
    """変わるものが無ければ書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    mtime_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    threads.edit_threads(root, edits)
    # 検証
    assert _mtime(root / RECORD_DIR / "threads.yaml") == mtime_before


def test_edit_threads_when_write_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """書き込めなければ何も残さず送出する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", summary="要約"))
    before = _read_threads_text(root)
    monkeypatch.setattr(threads.os, "replace", failing_replace("threads.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        threads.edit_threads(root, [("TH-1", _append_summary("a"))])
    assert _read_threads_text(root) == before


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        pytest.param({}, False, id="none"),
        pytest.param({"keep": _keep()}, True, id="valid"),
        pytest.param({"keep": _keep(last_post="TH-1-0")}, False, id="posted_after"),
        pytest.param({"keep": _keep(), "status": "closed"}, False, id="closed"),
        pytest.param({"keep": _keep(published=False)}, True, id="unpublished"),
    ],
)
def test_valid_keep(overrides: dict[str, object], *, expected: bool) -> None:
    """状態と最後の書き込みで決める（正常系）。"""
    # 準備
    thread = _thread(**overrides)
    # 実行
    result = threads.valid_keep(thread)
    # 検証
    assert result == {True: thread.keep, False: None}[expected]


def test_undecided_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """条件を全て満たすスレッドだけを番号の順に返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    keep = {"author": "ai", "reason": "一覧", "created": T_0200}
    write_threads(
        root,
        make_thread("TH-10", make_post("TH-10-1", author="ai", seen=True)),
        make_thread("TH-2", make_post("TH-2-1", author="ai", seen=True)),
        make_thread("TH-3", make_post("TH-3-1", author="ai", seen=False)),
        make_thread("TH-4", make_post("TH-4-1", author="ai", seen=True), make_post("TH-4-2")),
        make_thread(
            "TH-5", make_post("TH-5-1", author="ai", seen=True), keep={**keep, "last_post": "TH-5-1"}
        ),
        make_thread("TH-6", make_post("TH-6-1", author="ai", seen=True), status="closed"),
        make_thread(
            "TH-7",
            make_post("TH-7-1", author="ai", seen=True),
            make_post("TH-7-2", author="ai", seen=True),
            keep={**keep, "last_post": "TH-7-1"},
        ),
    )
    # 実行
    result = threads.undecided_threads(root)
    # 検証
    assert [thread.id for thread in result] == ["TH-2", "TH-7", "TH-10"]


def test_undecided_threads_when_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ファイルが無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = threads.undecided_threads(root)
    # 検証
    assert result == []


def test_undecided_threads_when_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """崩れたファイルは断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), raw_files={"threads.yaml": "items: ["})
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        threads.undecided_threads(root)


def test_titles_in(
    monkeypatch: pytest.MonkeyPatch, make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """必要な種類だけを 1 回ずつ読み込む（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", title="問い"),
        make_item("D-2", title="別"),
        raw_files={"docs.yaml": "items: [unclosed"},
    )
    calls: list[object] = []
    original = threads.read_kind_items

    def _read_kind_items(folder: Path, kind: Kind) -> object:
        """読み込んだ種類を記録して、元の関数を呼ぶ。"""
        calls.append(kind)
        return original(folder, kind)

    monkeypatch.setattr(threads, "read_kind_items", _read_kind_items)
    # 実行
    result = threads.titles_in(root, ["D-1", "D-2", "D-9", "X-1", "local-rule", "workspace-rule", "claude-md:/a/rules.md"])
    # 検証
    assert result == {
        "D-1": "問い",
        "D-2": "別",
        "D-9": None,
        "X-1": None,
        "local-rule": "CLAUDE.local.md",
        "workspace-rule": "CLAUDE.md",
        "claude-md:/a/rules.md": "rules.md",
    }
    assert calls == ["decisions"]


@pytest.mark.parametrize(
    ("published", "expected"), [pytest.param(False, False, id="hidden"), pytest.param(True, True, id="shown")]
)
def test_public_view_when_keep(*, published: bool, expected: bool) -> None:
    """公開していない残す指定を出さない（正常系）。"""
    # 準備
    thread = _thread(keep=_keep(published=published))
    # 実行
    result = threads.public_view(thread)
    # 検証
    assert result is not None
    assert (result.keep is not None) is expected


def test_publish_threads_when_keep(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """残す指定だけが公開していないスレッドも公開する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", keep=UNPUBLISHED_AI_KEEP))
    before = _find(_read_threads(root), "TH-1")
    # 実行
    result = threads.publish_threads(root, set_id=None)
    # 検証
    assert result == ["TH-1"]
    after = _find(_read_threads(root), "TH-1")
    assert after["keep"] == {
        "author": "ai",
        "reason": "一覧",
        "created": T_0200,
        "last_post": "TH-1-1",
    }
    assert {**after, "keep": None} == {**before, "keep": None}


@pytest.mark.parametrize(
    ("keep", "extra_posts", "expected"),
    [
        pytest.param(_keep(), [], True, id="valid"),
        pytest.param(_keep(published=False), [], False, id="unpublished"),
        pytest.param(_keep(), [_post("TH-1-2")], False, id="posted_after"),
        pytest.param(
            _keep(), [_post("TH-1-2", author="ai", published=False)], True, id="unpublished_post_after"
        ),
    ],
)
def test_threads_for_preview_when_keep(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    keep: threads.Keep,
    extra_posts: list[threads.Post],
    *,
    expected: bool,
) -> None:
    """公開した範囲で有効な残す指定だけを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    threads._write_threads(root, [_thread(posts=[_post("TH-1-1"), *extra_posts], keep=keep)])
    workspace = store.load_workspace(root)
    # 実行
    result = threads.threads_for_preview(workspace)
    # 検証
    row = payload_helpers.rows(result["threads"])[0]
    assert row["keep"] == {True: {"author": "ai", "reason": "一覧", "created": T_0200}, False: None}[expected]


def _feedback(status: Literal["pending", "registered", "none"], *tasks: str) -> threads.PostFeedback:
    """指摘の登録の指定を作る（未指定は日時を持たない）。"""
    return threads.PostFeedback(
        status=status, tasks=list(tasks) or None, at=None if status == "pending" else T_0200
    )


@pytest.mark.parametrize(
    "feedback",
    [
        pytest.param({"status": "registered"}, id="registered_only"),
        pytest.param({"status": "registered", "tasks": [], "at": T_0200}, id="empty_tasks"),
        pytest.param({"status": "none", "tasks": ["T-1"], "at": T_0200}, id="none_with_tasks"),
        pytest.param({"status": "none"}, id="none_without_at"),
        pytest.param({"status": "pending", "at": T_0200}, id="pending_with_at"),
        pytest.param({"status": "done"}, id="unknown"),
    ],
)
def test_load_threads_when_feedback_invalid(
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    feedback: dict[str, object],
) -> None:
    """状態と合わない指摘の登録の指定は受け付けない（異常系）。"""
    # 準備
    root = make_workspace()
    write_threads(root, make_thread("TH-1", {**make_post("TH-1-1"), "feedback": feedback}))
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        threads.load_threads(root)
    assert exc_info.value.lines[0].startswith("threads.yaml: items[0].posts[0].feedback")


@pytest.mark.parametrize(
    ("status", "tasks", "expected"),
    [
        pytest.param("registered", ["T-1"], {"status": "registered", "tasks": ["T-1"], "at": T_0200}, id="registered"),
        pytest.param("none", [], {"status": "none", "at": T_0200}, id="none"),
        pytest.param("pending", [], {"status": "pending"}, id="pending"),
        pytest.param(None, [], None, id="missing"),
    ],
)
def test_write_threads_when_feedback(
    make_workspace: MakeWorkspace,
    status: Literal["pending", "registered", "none"] | None,
    tasks: list[str],
    expected: dict[str, object] | None,
) -> None:
    """指摘の登録の指定を記載して読み戻す（正常系）。"""
    # 準備
    root = make_workspace()
    feedback = None if status is None else _feedback(status, *tasks)
    written = [_thread(posts=[_post("TH-1-1", read=True, taken=T_0200, feedback=feedback)])]
    # 実行
    threads._write_threads(root, written)
    # 検証
    assert threads.load_threads(root) == written
    assert as_dicts(_read_threads(root)[0]["posts"])[0].get("feedback") == expected


def test_view_thread_when_feedback() -> None:
    """指摘の登録の指定を書き込みごとに返却する（正常系）。"""
    # 準備
    thread = _thread(
        posts=[
            _post("TH-1-1", feedback=_feedback("registered", "T-1")),
            _post("TH-1-2", feedback=_feedback("pending")),
            _post("TH-1-3"),
            _post("TH-1-4", author="ai"),
        ]
    )
    # 実行
    result, _ = threads.view_thread(thread, titles={}, unread_only=False)
    # 検証
    assert [post["feedback"] for post in payload_helpers.rows(result["posts"])] == [
        {"status": "registered", "tasks": ["T-1"], "at": T_0200},
        {"status": "pending"},
        None,
        None,
    ]


@pytest.mark.parametrize("enabled", [pytest.param(True, id="enabled"), pytest.param(False, id="disabled")])
def test_record_feedback(*, enabled: bool) -> None:
    """取り込んだ書き込みと未指定の書き込みの全てに記録する（正常系）。"""
    # 準備
    kept, registered = _feedback("none"), _feedback("registered", "T-1")
    thread = _thread(
        posts=[
            _post("TH-1-1", read=True, taken=T_0100, feedback=kept),
            _post("TH-1-2", read=True, taken=T_0100, feedback=_feedback("pending")),
            _post("TH-1-3", read=True, taken=T_0200),
            _post("TH-1-4"),
        ]
    )
    # 実行
    result = threads.record_feedback(thread, registered, taken=["TH-1-3"], enabled=enabled)
    # 検証
    assert [post.feedback for post in result.posts] == [kept, registered, registered, None]


@pytest.mark.parametrize(
    ("taken_at", "expected"),
    [
        pytest.param([T_0200, T_0100], [True, False], id="first_is_newer"),
        pytest.param([T_0100, T_0100], [False, True], id="same"),
        pytest.param([T_0100], [True], id="single"),
    ],
)
def test_record_feedback_when_replaced(taken_at: list[str], expected: list[bool]) -> None:
    """取り込みも未指定も無ければ、最後に取り込んだ書き込みの指定を置き換える（正常系）。"""
    # 準備
    thread = _thread(
        posts=[_post(f"TH-1-{number}", read=True, taken=at) for number, at in enumerate(taken_at, start=1)]
    )
    # 実行
    result = threads.record_feedback(thread, _feedback("none"), taken=[], enabled=True)
    # 検証
    assert [post.feedback is not None for post in result.posts] == expected


@pytest.mark.parametrize(
    ("enabled", "taken", "changed"),
    [
        pytest.param(True, ["TH-1-1"], True, id="enabled"),
        pytest.param(False, ["TH-1-1"], False, id="disabled"),
        pytest.param(True, [], False, id="nothing_taken"),
    ],
)
def test_record_feedback_when_not_given(*, enabled: bool, taken: list[str], changed: bool) -> None:
    """指定が無ければ、確認が有効な場合のみ未指定にする（正常系）。"""
    # 準備
    none = _feedback("none")
    thread = _thread(
        posts=[
            _post("TH-1-1", read=True, taken=T_0200),
            _post("TH-1-2", read=True, taken=T_0100, feedback=none),
        ]
    )
    # 実行
    result = threads.record_feedback(thread, None, taken=taken, enabled=enabled)
    # 検証
    assert (result is not thread) is changed
    assert [post.feedback for post in result.posts] == [_feedback("pending") if changed else None, none]


@pytest.mark.parametrize("author", [pytest.param("user", id="unread_user"), pytest.param("ai", id="ai")])
def test_record_feedback_when_target_missing(author: Literal["user", "ai"]) -> None:
    """取り込み済みの書き込みが無ければ断る（異常系）。"""
    # 準備
    thread = _thread(posts=[_post("TH-1-1", author=author)])
    # 実行・検証
    with pytest.raises(FeedbackTargetMissingError, match=r"TH-1.*take"):
        threads.record_feedback(thread, _feedback("none"), taken=[], enabled=True)


@pytest.mark.parametrize(
    ("feedbacks", "expected", "changed"),
    [
        pytest.param(
            [["pending", "registered"], ["pending"]], [[None, "registered"], [None]], True, id="pending"
        ),
        pytest.param([["registered", "none"]], [["registered", "none"]], False, id="no_pending"),
        pytest.param([], [], False, id="no_file"),
    ],
)
def test_drop_pending_feedback(
    make_workspace: MakeWorkspace,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
    feedbacks: list[list[str]],
    expected: list[list[str | None]],
    *,
    changed: bool,
) -> None:
    """未指定のみを削除し、無ければ書き込まない（正常系）。"""
    # 準備
    root = make_workspace()
    values: dict[str, dict[str, object]] = {
        "pending": {"status": "pending"},
        "registered": {"status": "registered", "tasks": ["T-1"], "at": T_0200},
        "none": {"status": "none", "at": T_0200},
    }
    path = root / RECORD_DIR / "threads.yaml"
    if feedbacks:
        write_threads(
            root,
            *(
                make_thread(
                    f"TH-{number}",
                    *(
                        make_post(f"TH-{number}-{index}", read=True, taken=T_0100, feedback=values[status])
                        for index, status in enumerate(statuses, start=1)
                    ),
                    status="open" if number == 1 else "closed",
                )
                for number, statuses in enumerate(feedbacks, start=1)
            ),
        )
    before = _age(path)
    # 実行
    threads.drop_pending_feedback(root)
    # 検証
    assert [
        [None if post.feedback is None else post.feedback.status for post in thread.posts]
        for thread in threads.load_threads(root)
    ] == expected
    assert (_mtime(path) != before) is changed
