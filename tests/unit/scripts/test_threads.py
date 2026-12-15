"""threads.py（スレッドの読み書き）の単体テスト。"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from typing import Literal, TypedDict

import payload_helpers
import pytest
import store
import threads
import yaml
from errors import (
    ArgumentError,
    ItemNotFoundError,
    SchemaMismatchError,
    ThreadClosedError,
    ThreadCloseRejectedError,
    ThreadNotFoundError,
    WriteFailedError,
)
from fixture_types import (
    FailingReplace,
    MakeItem,
    MakePost,
    MakeThread,
    MakeWorkspace,
    WriteThreads,
)
from json_values import as_dict, as_dicts, as_list, as_str
from workspace_fixtures import RECORD_DIR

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


def _unexpected_now() -> str:
    """呼ばれてはいけない now の代わり。呼ばれたら失敗させる。"""
    raise AssertionError("now は呼ばれないはず")


def _read_threads(root: Path) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml を読み込んで、スレッドの並びを返却する。"""
    data = yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))
    return data["items"]


def _find(raw: list[dict[str, object]], thread_id: str) -> dict[str, object]:
    """スレッドの並びから、ID のスレッドを返却する。"""
    return next(thread for thread in raw if thread["id"] == thread_id)


class _ListArgs(TypedDict, total=False):
    """`list_threads` へ引き渡すキーワード引数。"""

    status: Literal["open", "closed", "all"] | None
    tag: str | None
    unread: bool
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
    result = threads.list_threads(workspace, tag="画面", unread=True)
    # 検証
    assert [(row["id"], row["unread"]) for row in result] == [("TH-1", 1)]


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
    ("kwargs", "expected_post_ids"),
    [
        pytest.param({}, ["TH-1-3"], id="unread_only"),
        pytest.param({"unread_only": False}, ["TH-1-1", "TH-1-2", "TH-1-3"], id="all"),
    ],
)
def test_view_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    kwargs: _ViewArgs,
    expected_post_ids: list[str],
) -> None:
    """未読だけか全部かを選ぶ（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai"),
            make_post("TH-1-3", read=False),
            events=[{"kind": "closed", "author": "ai", "reason": None, "created": T_0200}],
        ),
    )
    # 実行
    view, unread_ids = threads.view_thread(root, "TH-1", **kwargs)
    # 検証
    posts = payload_helpers.rows(view["posts"])
    assert [post["id"] for post in posts] == expected_post_ids
    assert unread_ids == ["TH-1-3"]
    assert len(payload_helpers.entries(view["events"])) == 1
    assert next(post for post in posts if post["id"] == "TH-1-3")["read"] is False


def test_view_thread_when_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """無い ID は読み込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-9"):
        threads.view_thread(root, "TH-9")


@pytest.mark.parametrize(
    ("item_id", "raw_files", "expected_title"),
    [
        pytest.param("D-1", {}, "問い", id="found"),
        pytest.param("D-2", {}, None, id="missing"),
        pytest.param("D-1", {"docs.yaml": "items: [unclosed"}, "問い", id="other_kind_broken"),
    ],
)
def test_view_thread_when_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    item_id: str,
    raw_files: dict[str, str],
    expected_title: str | None,
) -> None:
    """向けた項目のタイトルを、その種類の YAML だけから引く（正常系）。"""
    # 準備
    root = make_workspace(make_item(item_id, title="問い"), raw_files=raw_files)
    write_threads(root, make_thread("TH-1", target="D-1"))
    # 実行
    view, _ = threads.view_thread(root, "TH-1")
    # 検証
    assert view["target_title"] == expected_title


def test_mark_read(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """引き渡した書き込みだけを既読にし、取り込み済みは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2"))
    )
    # 実行
    threads.mark_read(root, "TH-1", ["TH-1-1"])
    # 検証
    first, second = as_list(_find(_read_threads(root), "TH-1")["posts"])
    assert (as_dict(first)["read"], as_dict(second)["read"]) == (True, False)
    assert (as_dict(first)["taken"], as_dict(second)["taken"]) == (None, None)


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
    threads.mark_read(root, "TH-1", ["TH-1-1"])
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
    post = as_list(created["posts"])[0]
    assert (as_dict(post)["author"], as_dict(post)["read"], as_dict(post)["seen"], as_dict(post)["body"]) == (
        "ai",
        True,
        False,
        "起票してよいですか",
    )
    assert "taken" not in as_dict(post)
    assert (created["published"], as_dict(post)["published"]) == (False, False)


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
    """構造の誤りと無い項目は起動しない（異常系）。"""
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


def test_reply_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """返信を追加し、要約を書き直し、既読の書き込みだけを取り込み済みにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True),
            make_post("TH-1-2", read=False),
        ),
    )
    # 実行
    result = threads.reply_thread(
        root, "TH-1", body="返信です", summary="書き直した要約", now=_fixed_now
    )
    # 検証
    assert result == ("TH-1-3", FIXED_NOW, ["TH-1-1"])
    raw = _find(_read_threads(root), "TH-1")
    assert raw["summary"] == "書き直した要約"
    first, second, reply = as_list(raw["posts"])
    assert (as_dict(first)["taken"], as_dict(second)["taken"]) == (FIXED_NOW, None)
    assert (as_dict(reply)["author"], as_dict(reply)["read"], as_dict(reply)["seen"]) == ("ai", True, False)


def test_reply_thread_when_no_take(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """take が偽なら取り込み済みにしない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    # 実行
    _, _, taken = threads.reply_thread(
        root, "TH-1", body="返信です", summary="要約", take=False, now=_fixed_now
    )
    # 検証
    assert taken == []
    assert as_dicts(_find(_read_threads(root), "TH-1")["posts"])[0]["taken"] is None


@pytest.mark.parametrize(
    ("thread_id", "body", "summary", "exception", "message"),
    [
        pytest.param("TH-2", "返信", "要約", ThreadClosedError, "set_thread_status", id="closed"),
        pytest.param("TH-9", "返信", "要約", ThreadNotFoundError, "TH-9", id="not_found"),
        pytest.param("TH-1", "", "要約", ArgumentError, "body", id="empty_body"),
        pytest.param(
            "TH-1", "返信", "あ" * (MAX_SUMMARY_CHARS + 1), ArgumentError, "summary", id="long_summary"
        ),
    ],
)
def test_reply_thread_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_id: str,
    body: str,
    summary: str,
    exception: type[Exception],
    message: str,
) -> None:
    """クローズ・無い ID・構造の誤りは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"), make_thread("TH-2", status="closed"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(exception, match=message):
        threads.reply_thread(root, thread_id, body=body, summary=summary, now=_fixed_now)
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_set_thread_status(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """クローズにして記録を追加し、取り込み待ちは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="closed", reason=" 案 A で決着 ", author="user", now=_fixed_now
    )
    # 検証
    assert changed is True
    raw = _find(_read_threads(root), "TH-1")
    assert raw["status"] == "closed"
    assert as_list(raw["events"])[-1] == {
        "kind": "closed",
        "author": "user",
        "reason": "案 A で決着",
        "created": FIXED_NOW,
    }
    assert as_dicts(raw["posts"])[0]["taken"] is None


def test_set_thread_status_when_reopen(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """オープンに戻す。空白だけの理由は持たない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", status="closed"))
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="open", reason="  ", author="user", now=_fixed_now
    )
    # 検証
    assert changed is True
    last = as_list(_find(_read_threads(root), "TH-1")["events"])[-1]
    assert (as_dict(last)["kind"], as_dict(last)["author"], as_dict(last)["reason"]) == ("reopened", "user", None)


def test_set_thread_status_when_same(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既にその状態なら書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    mtime_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="open", author="ai", now=_unexpected_now
    )
    # 検証
    assert changed is False
    assert (root / RECORD_DIR / "threads.yaml").stat().st_mtime_ns == mtime_before


@pytest.mark.parametrize(
    ("thread_id", "status", "reason", "exception", "argument"),
    [
        pytest.param("TH-1", "done", None, ArgumentError, "status", id="bad_status"),
        pytest.param(
            "TH-1", "closed", "あ" * (MAX_SUMMARY_CHARS + 1), ArgumentError, "reason", id="long_reason"
        ),
        pytest.param("TH-9", "closed", None, ThreadNotFoundError, None, id="not_found"),
    ],
)
def test_set_thread_status_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_id: str,
    status: str,
    reason: str | None,
    exception: type[Exception],
    argument: str | None,
) -> None:
    """構造の誤りと無い ID は書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(exception) as exc_info:
        threads.set_thread_status(
            root, thread_id, status=status, reason=reason, author="ai", now=_fixed_now
        )
    assert getattr(exc_info.value, "argument", None) == argument
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_set_thread_status_when_ai_closes(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """AI は取り込み済みで利用者が既読のスレッドをクローズにできる。最後の書き込みが利用者でも確認しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai", seen=True),
            make_post("TH-1-3", read=True, taken=T_0200),
        ),
    )
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="closed", reason="了解を受けた", author="ai", now=_fixed_now
    )
    # 検証
    assert changed is True
    raw = _find(_read_threads(root), "TH-1")
    assert raw["status"] == "closed"
    assert as_dicts(raw["events"])[-1]["author"] == "ai"


@pytest.mark.parametrize(
    ("awaiting", "unseen", "expected_lines"),
    [
        pytest.param(True, False, [("TH-1-1", "update_thread")], id="awaiting"),
        pytest.param(False, True, [("TH-1-2",)], id="unseen"),
        pytest.param(True, True, [("TH-1-1", "update_thread"), ("TH-1-2",)], id="both"),
    ],
)
def test_set_thread_status_when_close_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    awaiting: bool,
    unseen: bool,
    expected_lines: list[tuple[str, ...]],
) -> None:
    """取り込み待ちか利用者の未読があれば、AI はクローズにできない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    user_post = (
        make_post("TH-1-1", read=True)
        if awaiting
        else make_post("TH-1-1", read=True, taken=T_0100)
    )
    ai_post = make_post("TH-1-2", author="ai", seen=not unseen)
    write_threads(root, make_thread("TH-1", user_post, ai_post))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(ThreadCloseRejectedError, match="TH-1") as exc_info:
        threads.set_thread_status(
            root, "TH-1", status="closed", reason="話が済んだ", author="ai", now=_fixed_now
        )
    lines = exc_info.value.lines
    assert len(lines) == len(expected_lines)
    for line, words in zip(lines, expected_lines, strict=True):
        assert all(word in line for word in words)
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def test_set_thread_status_when_ai_reopens(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """AI がオープンに戻すときは取り込み待ちと利用者の未読を確認しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai", seen=False),
            status="closed",
        ),
    )
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="open", reason="質問に答える", author="ai", now=_fixed_now
    )
    # 検証
    assert changed is True
    assert _find(_read_threads(root), "TH-1")["status"] == "open"


def test_set_thread_status_when_already_closed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既にクローズのスレッドは、取り込み待ちがあっても確認せずに書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1"), status="closed"))
    mtime_before = _age(root / RECORD_DIR / "threads.yaml")
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status="closed", author="ai", now=_unexpected_now
    )
    # 検証
    assert changed is False
    assert (root / RECORD_DIR / "threads.yaml").stat().st_mtime_ns == mtime_before


def test_update_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """クローズのスレッドの既読の書き込みを取り込み済みにし、要約を書き直す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", author="ai"),
            make_post("TH-1-2", read=True),
            status="closed",
            tags=["画面"],
            events=[{"kind": "closed", "author": "user", "reason": None, "created": T_0100}],
        ),
    )
    # 実行
    taken = threads.update_thread(root, "TH-1", summary="書き直した要約", take=True, now=_fixed_now)
    # 検証
    assert taken == ["TH-1-2"]
    raw = _find(_read_threads(root), "TH-1")
    assert (raw["summary"], as_dicts(raw["posts"])[1]["taken"]) == ("書き直した要約", FIXED_NOW)
    assert (raw["tags"], raw["status"], len(as_list(raw["events"]))) == (["画面"], "closed", 1)


@pytest.mark.parametrize(
    "tags",
    [
        pytest.param(["起票", "資料"], id="replace"),
        pytest.param([], id="clear"),
    ],
)
def test_update_thread_when_tags(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    tags: list[str],
) -> None:
    """タグを置き換える・除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", tags=["画面"], summary="前の要約"))
    # 実行
    taken = threads.update_thread(root, "TH-1", tags=tags, now=_fixed_now)
    # 検証
    assert taken == []
    raw = _find(_read_threads(root), "TH-1")
    assert (raw["tags"], raw["summary"]) == (tags, "前の要約")


@pytest.mark.parametrize(
    ("thread_id", "kwargs", "exception", "argument"),
    [
        pytest.param("TH-1", {}, ArgumentError, "summary", id="nothing"),
        pytest.param("TH-1", {"summary": " "}, ArgumentError, "summary", id="blank_summary"),
        pytest.param("TH-1", {"tags": ["a", "a"]}, ArgumentError, "tags", id="duplicated_tags"),
        pytest.param("TH-9", {"take": True}, ThreadNotFoundError, None, id="not_found"),
    ],
)
def test_update_thread_when_rejected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_id: str,
    kwargs: _UpdateArgs,
    exception: type[Exception],
    argument: str | None,
) -> None:
    """変えるものが無い・構造の誤り・無い ID は書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = (root / RECORD_DIR / "threads.yaml").read_bytes()
    # 実行・検証
    with pytest.raises(exception) as exc_info:
        threads.update_thread(root, thread_id, now=_fixed_now, **kwargs)
    assert getattr(exc_info.value, "argument", None) == argument
    assert (root / RECORD_DIR / "threads.yaml").read_bytes() == before


def _input(comment: str | None, **overrides: object) -> threads.UserPostInput:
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
    """新規スレッドを起動し、返信を末尾に追加する（正常系）。"""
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
    reply = as_list(_find(raw, "TH-1")["posts"])[2]
    assert (as_dict(reply)["author"], as_dict(reply)["read"], as_dict(reply)["seen"], as_dict(reply)["taken"], as_dict(reply)["comment"]) == (
        "user",
        False,
        True,
        None,
        "C-4",
    )
    assert (as_dict(reply)["created"], as_dict(reply)["body"]) == (FIXED_NOW, "C-4の本文")
    # 追加した書き込みはどれも利用者の既読
    added = [as_list(_find(raw, thread_id)["posts"])[-1] for thread_id in ("TH-4", "TH-5", "TH-6", "TH-1")]
    assert [as_dict(post)["seen"] for post in added] == [True, True, True, True]


def test_append_user_posts_when_no_comment(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """レビュー中を経ない書き込みは比べずに追加し、comment を書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1")))
    # 実行
    _, sent = threads.append_user_posts(
        root, [_input(None, thread="TH-1", target=None, body="案 A にする")], now=_fixed_now
    )
    # 検証
    assert [(item.comment, item.thread, item.post) for item in sent] == [(None, "TH-1", "TH-1-2")]
    saved = yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))
    assert "comment" not in saved["items"][0]["posts"][1]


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
    written: bool,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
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
    _write_status_threads(root, written, make_post, make_thread, write_threads)
    before = _read_threads_text(root)
    # 実行
    counts = threads.status_counts(root)
    # 検証
    assert counts == expected
    assert _read_threads_text(root) == before


def _write_if(root: Path, written: bool, write_threads: WriteThreads, *items: dict[str, object]) -> None:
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


def test_view_thread_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開していないものも公開したかを添えて返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=T_0100),
            make_post("TH-1-2", author="ai", seen=False, published=False),
            status="closed",
            events=[UNPUBLISHED_AI_CLOSE],
        ),
    )
    # 実行
    view, _ = threads.view_thread(root, "TH-1", unread_only=False)
    # 検証
    assert view["published"] is True
    assert [(post["id"], post["published"]) for post in payload_helpers.rows(view["posts"])] == [
        ("TH-1-1", True),
        ("TH-1-2", False),
    ]
    assert payload_helpers.rows(view["events"])[0]["published"] is False
    assert view["status"] == "closed"


@pytest.mark.parametrize(
    ("thread_id", "expected_values"),
    [
        pytest.param("TH-1", {"summary": "案の相談", "tags": ["案"]}, id="published"),
        pytest.param("TH-3", {"summary": "案の相談", "tags": ["案"]}, id="twice"),
        pytest.param("TH-2", None, id="unpublished_thread"),
    ],
)
def test_reply_thread_when_published_values(
    thread_id: str,
    expected_values: dict[str, object] | None,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開済みのスレッドの要約を書き直すときだけ、前の要約とタグを残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", summary="案の相談", tags=["案"]),
        make_thread(
            "TH-2",
            make_post("TH-2-1", author="ai", seen=False),
            summary="起票の確認",
            published=False,
        ),
        # TH-1 に 1 回返信した後と同じ状態（2 回目の返信を確かめる）
        make_thread(
            "TH-3",
            make_post("TH-3-1"),
            make_post("TH-3-2", author="ai", seen=False, published=False),
            summary="1 回目の要約",
            tags=["案"],
            published_values={"summary": "案の相談", "tags": ["案"]},
        ),
    )
    # 実行
    threads.reply_thread(root, thread_id, body="返信", summary="書き直した要約", now=_fixed_now)
    # 検証
    raw = _find(_read_threads(root), thread_id)
    assert as_dicts(raw["posts"])[-1]["published"] is False
    assert raw.get("published_values") == expected_values


def test_set_thread_status_when_ai_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """AI の状態の記録を公開していない状態で追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True, taken=T_0100)))
    # 実行
    changed = threads.set_thread_status(root, "TH-1", status="closed", author="ai", now=_fixed_now)
    # 検証
    assert changed is True
    event = as_list(_find(_read_threads(root), "TH-1")["events"])[-1]
    assert (as_dict(event)["author"], as_dict(event)["published"]) == ("ai", False)


@pytest.mark.parametrize(
    ("status", "reason", "expected_changed", "expected_status", "expected_events"),
    [
        pytest.param(
            "closed",
            "案 A で決着",
            True,
            "closed",
            [{"kind": "closed", "author": "user", "reason": "案 A で決着", "created": FIXED_NOW}],
            id="user_closes",
        ),
        pytest.param("open", None, False, "open", [], id="user_reopens"),
    ],
)
def test_set_thread_status_when_user_drops_unpublished(
    status: str,
    reason: str | None,
    expected_changed: bool,
    expected_status: str,
    expected_events: list[dict[str, object]],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """利用者は公開していない AI の記録を削除してから状態を決める（正常系）。"""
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
    # 実行
    changed = threads.set_thread_status(
        root, "TH-1", status=status, reason=reason, author="user", now=_fixed_now
    )
    # 検証
    assert changed is expected_changed
    raw = _find(_read_threads(root), "TH-1")
    assert raw["status"] == expected_status
    assert raw["events"] == expected_events


def test_set_thread_status_when_user_unpublished_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """利用者からは公開していないスレッドが無い（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root, make_thread("TH-2", make_post("TH-2-1", author="ai", seen=False), published=False)
    )
    before = _read_threads_text(root)
    # 実行・検証
    with pytest.raises(ThreadNotFoundError, match="TH-2"):
        threads.set_thread_status(root, "TH-2", status="closed", author="user", now=_fixed_now)
    assert _read_threads_text(root) == before


@pytest.mark.parametrize(
    ("thread_id", "expected_values"),
    [
        pytest.param("TH-1", {"summary": "案の相談", "tags": ["案"]}, id="published"),
        pytest.param("TH-3", {"summary": "前の要約", "tags": ["前"]}, id="already_kept"),
        pytest.param("TH-2", None, id="unpublished_thread"),
    ],
)
def test_update_thread_when_published_values(
    thread_id: str,
    expected_values: dict[str, object] | None,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開済みのスレッドの要約・タグを書き換えるときだけ、前の値を残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", summary="案の相談", tags=["案"]),
        make_thread(
            "TH-2",
            make_post("TH-2-1", author="ai", seen=False),
            summary="起票の確認",
            published=False,
        ),
        make_thread(
            "TH-3",
            summary="案の相談",
            tags=["案"],
            published_values={"summary": "前の要約", "tags": ["前"]},
        ),
    )
    # 実行
    threads.update_thread(root, thread_id, tags=["決着"], now=_fixed_now)
    # 検証
    assert _find(_read_threads(root), thread_id).get("published_values") == expected_values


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


def _thread(**overrides: object) -> threads.Thread:
    """オープン・要約 `決着`・タグなし・公開した利用者の書き込み TH-1-1 だけのスレッド TH-1 に、引き渡したキーを重ねて作る。"""
    thread = threads.Thread(id="TH-1", status="open", tags=[], summary="決着", posts=[_post("TH-1-1")], events=[])
    return replace(thread, **overrides)


def _event(kind: Literal["closed", "reopened"], *, published: bool = True) -> threads.ThreadEvent:
    """AI の状態の記録を作る。"""
    return threads.ThreadEvent(kind=kind, author="ai", reason=None, created=T_0200, published=published)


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
    post = as_list(_find(_read_threads(root), "TH-1")["posts"])[1]
    assert "published" not in as_dict(post)
    assert as_dict(post)["body"] == "[変更](#diff=next)"


@pytest.mark.parametrize("written", [pytest.param(True, id="all_published"), pytest.param(False, id="missing")])
def test_publish_threads_when_nothing(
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
    _write_if(root, written, write_threads, make_thread("TH-1"))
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
        pytest.param({"published_values": {"summary": None, "tags": []}}, {}, True, True, id="values"),
        pytest.param({}, {}, True, False, id="all_published"),
        pytest.param({}, {}, False, False, id="missing"),
    ],
)
def test_has_unpublished(
    thread_overrides: dict[str, object],
    post_overrides: dict[str, object],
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
    _write_if(root, written, write_threads, thread)
    # 実行
    result = threads.has_unpublished(root)
    # 検証
    assert result is expected


def test_new_thread_when_local_rule(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ローカルルールへ向けたスレッドは項目を検索せずに立てる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    # 実行
    thread_id, _, _ = threads.create_thread(
        workspace, body="表を 3 列にしました", summary="ローカルルールの表", target="local-rule", now=_fixed_now
    )
    # 検証
    assert _find(_read_threads(root), thread_id)["target"] == "local-rule"


def test_list_threads_when_local_rule(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """ローカルルールへ向けたスレッドのタイトルは CLAUDE.md にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-7", target="local-rule"))
    workspace = store.load_workspace(root)
    # 実行
    result = threads.list_threads(workspace)
    # 検証
    assert [(row["id"], row["target_title"]) for row in result] == [("TH-7", "CLAUDE.md")]


def test_view_thread_when_local_rule(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """ローカルルールへ向けたスレッドのタイトルは CLAUDE.md にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-7", target="local-rule"))
    # 実行
    view, _ = threads.view_thread(root, "TH-7")
    # 検証
    assert (view["target"], view["target_title"]) == ("local-rule", "CLAUDE.md")


def test_threads_for_preview_when_local_rule(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """ローカルルールへ向けたスレッドのタイトルは CLAUDE.md にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-7", target="local-rule"))
    workspace = store.load_workspace(root)
    # 実行
    result = threads.threads_for_preview(workspace)
    # 検証
    assert [(thread["id"], thread["target_title"]) for thread in payload_helpers.rows(result["threads"])] == [
        ("TH-7", "CLAUDE.md")
    ]
