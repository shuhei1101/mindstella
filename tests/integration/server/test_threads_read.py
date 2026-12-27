"""スレッドの読み取り（GET /api/threads）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_dict, as_dicts, as_list, as_str

from .http_helpers import http_request
from .thread_helpers import drop_thread_key, threads_path

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import (
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteThreads,
    )

# 読み取りのパス
THREADS_PATH = "/api/threads"


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
) -> None:
    """全てのスレッドを書き込みと状態の記録ごと返却し、AI の既読は変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="最初の問い"))
    closed_by_ai = {
        "kind": "closed",
        "author": "ai",
        "reason": "了解を受けた",
        "created": "2026-10-12T03:00:00+00:00",
    }
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A にする", created="2026-10-12T01:00:00+00:00"),
            target="D-1",
        ),
        make_thread(
            "TH-2",
            make_post(
                "TH-2-1",
                body="これは何？",
                read=True,
                seen=False,
                taken="2026-10-12T02:30:00+00:00",
                feedback={"status": "pending"},
                created="2026-10-12T02:00:00+00:00",
            ),
            status="closed",
            events=[closed_by_ai],
        ),
    )
    url = serve_preview(root)
    before = snapshot_tree(root)
    # 実行
    result = http_request(url, THREADS_PATH)
    # 検証
    assert result.status == 200
    assert result.headers["cache-control"] == "no-store"
    threads = result.json()["threads"]
    assert [thread["id"] for thread in as_dicts(threads)] == ["TH-2", "TH-1"]
    second = as_dict(as_list(threads)[1])
    assert (second["target_title"], as_dicts(second["posts"])[0]["body"]) == ("最初の問い", "案 A にする")
    assert [(event["author"], event["reason"]) for event in as_dicts(as_dicts(threads)[0]["events"])] == [
        ("ai", "了解を受けた")
    ]
    assert all({"read", "taken", "comment", "feedback"}.isdisjoint(post) for item in as_dicts(threads) for post in as_dicts(item["posts"]))
    # 書き込みごとに、threads.yaml と同じ利用者の既読を返却する
    assert [post["seen"] for item in as_dicts(threads) for post in as_dicts(item["posts"])] == [False, True]
    assert snapshot_tree(root) == before


def test_normal_when_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """threads.yaml が無ければ空を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = http_request(url, THREADS_PATH)
    # 検証
    assert result.status == 200
    assert result.json() == {"threads": []}
    assert not threads_path(root).exists()


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """手で崩した threads.yaml は読み込まずに、合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    drop_thread_key(root, "posts")
    url = serve_preview(root)
    # 実行
    result = http_request(url, THREADS_PATH)
    # 検証
    assert result.status == 422
    assert "threads.yaml" in as_str(result.json()["detail"])


def test_normal_when_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """commit の前の AI の書き込み・スレッド・状態の記録・要約を返さない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A と案 B のどちらにする？"),
            make_post("TH-1-2", author="ai", body="案 A にしました", published=False),
            target="D-1",
            status="closed",
            summary="案の決定",
            published_values={"summary": "案の相談", "tags": []},
            events=[
                {
                    "kind": "closed",
                    "author": "ai",
                    "reason": None,
                    "created": "2026-10-12T02:00:00+00:00",
                    "published": False,
                }
            ],
        ),
        make_thread("TH-2", make_post("TH-2-1", author="ai", body="質問です"), published=False),
    )
    url = serve_preview(root)
    # 実行
    result = http_request(url, THREADS_PATH)
    # 検証
    assert result.status == 200
    threads = result.json()["threads"]
    assert [thread["id"] for thread in as_dicts(threads)] == ["TH-1"]
    thread = as_list(threads)[0]
    assert (as_dict(thread)["status"], as_dict(thread)["summary"]) == ("open", "案の相談")
    assert [post["id"] for post in as_dicts(as_dict(thread)["posts"])] == ["TH-1-1"]
    assert as_dict(thread)["events"] == []


def test_normal_when_kept(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """公開済みで有効な残す指定だけを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    by_ai = {
        "author": "ai",
        "reason": "後で参照する一覧",
        "created": "2026-10-12T03:00:00+00:00",
    }
    by_user = {"author": "user", "reason": None, "created": "2026-10-12T03:00:00+00:00"}
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1"),
            make_post("TH-1-2", author="ai"),
            keep={**by_ai, "last_post": "TH-1-2"},
        ),
        make_thread(
            "TH-2",
            make_post("TH-2-1"),
            make_post("TH-2-2", author="ai"),
            keep={**by_ai, "last_post": "TH-2-2", "published": False},
        ),
        make_thread(
            "TH-3",
            make_post("TH-3-1"),
            make_post("TH-3-2", author="ai"),
            keep={**by_user, "last_post": "TH-3-1"},
        ),
        make_thread(
            "TH-4",
            make_post("TH-4-1"),
            make_post("TH-4-2", author="ai", published=False),
            keep={**by_user, "last_post": "TH-4-1"},
        ),
    )
    url = serve_preview(root)
    # 実行
    result = http_request(url, THREADS_PATH)
    # 検証
    assert result.status == 200
    keeps = {thread["id"]: thread["keep"] for thread in as_dicts(result.json()["threads"])}
    assert keeps == {"TH-1": by_ai, "TH-2": None, "TH-3": None, "TH-4": by_user}
