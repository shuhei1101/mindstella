"""thread（スレッドを読み込む）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from external_source_fixtures import (
    DEVELOP,
    EXT_BODY,
    EXT_DOC_PATH,
    EXT_PROMPT_PATH,
    EXT_SOURCE,
    MakeExternalWorld,
    external_item,
)
from json_values import as_dict, as_dicts, as_str
from rule_file_helpers import LOCAL_RULE_FILE
from workspace_fixtures import RECORD_DIR

from .applied_claude_md_helpers import commit_all, link_file, target_of, write_file
from .thread_helpers import (
    OVER_LIMIT_COUNT,
    drop_post_key,
    find_thread,
    only_error,
    only_item,
    posts_of,
    result_items,
    threads_path,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .applied_claude_md_helpers import HomeServer
    from .fixture_types import (
        CallTool,
        LockDirs,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteThreads,
    )

# 取り込んだ日時
TAKEN_AT = "2026-10-12T00:30:00+00:00"

# クローズとオープンへの戻しの記録
EVENTS = [
    {"kind": "closed", "author": "user", "reason": None, "created": "2026-10-12T01:30:00+00:00"},
    {"kind": "reopened", "author": "user", "reason": None, "created": "2026-10-12T01:40:00+00:00"},
]


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """未読の書き込みだけを返却し、返却した書き込みを既読にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", body="案 A にする", read=True, taken=TAKEN_AT),
            make_post("TH-1-2", author="ai", body="案 A で進めます"),
            make_post("TH-1-3", body="了解"),
            target="D-1",
            events=EVENTS,
        ),
    )
    # 実行
    first = call_tool("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    item = only_item(first)
    assert [(post["id"], post["body"], post["read"], post["taken"]) for post in as_dicts(item["posts"])] == [
        ("TH-1-3", "了解", False, None)
    ]
    assert [(event["kind"], event["author"]) for event in as_dicts(item["events"])] == [
        ("closed", "user"),
        ("reopened", "user"),
    ]
    assert all(event["created"] for event in as_dicts(item["events"]))
    assert item["omitted_posts"] == 2
    saved = as_dicts(find_thread(root, "TH-1")["posts"])
    assert [post["read"] for post in saved] == [True, True, True]
    assert saved[2]["taken"] is None
    second = call_tool("thread", workspace=str(root), ids=["TH-1"])
    assert (only_item(second)["posts"], only_item(second)["omitted_posts"]) == ([], 3)


def test_normal_when_all_posts(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """未読だけに絞らなければ既読の書き込みも返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=TAKEN_AT),
            make_post("TH-1-2", author="ai"),
            make_post("TH-1-3"),
        ),
    )
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"], unread_only=False)
    # 検証
    item = only_item(result)
    assert [post["id"] for post in as_dicts(item["posts"])] == ["TH-1-1", "TH-1-2", "TH-1-3"]
    assert item["omitted_posts"] == 0
    assert [post["read"] for post in as_dicts(find_thread(root, "TH-1")["posts"])] == [True, True, True]


def test_error_when_thread_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """無い ID を指すと何も書き込まずに終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-9"])
    # 検証
    assert "TH-9" in only_error(result)
    assert threads_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すとエラーで終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    lock_dirs: LockDirs,
) -> None:
    """既読を書き込めないときは既読にせずエラーで終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = threads_path(root).read_bytes()
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "Traceback" not in result.text
    assert threads_path(root).read_bytes() == before


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """手で崩した threads.yaml は読み込まずに、合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    drop_post_key(root, "author")
    before = threads_path(root).read_bytes()
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    assert result.is_error is True
    assert any(line.startswith("threads.yaml: items[0]") for line in result.text.splitlines())
    assert threads_path(root).read_bytes() == before


def test_normal_when_external_target(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """外部の資料に向けたスレッドは、直コミットに使用する配信元・ブランチ・パス・文書の ID・バージョン・本文を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", body="台詞を直して"), target="A-1"))
    row = world.doc_row()
    # 実行
    result = world.server.call("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    assert only_item(result)["target_external"] == {
        "source": EXT_SOURCE,
        "ref": DEVELOP,
        "path": EXT_DOC_PATH,
        "doc_id": row["id"],
        "version": row["version"],
        "body": EXT_BODY,
        "body_format": "markdown",
        "uncommittable": None,
        "error": None,
    }


def test_normal_when_converted_external_target(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """変換で表示する外部の資料に向けたスレッドは、変換の結果を本文にして `body_format: converted` を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", EXT_PROMPT_PATH))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", body="指示を直して"), target="A-1"))
    row = world.doc_row(path=EXT_PROMPT_PATH)
    markdown = world.fetch_doc(EXT_PROMPT_PATH)["markdown"]
    # 実行
    result = world.server.call("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    assert isinstance(markdown, str)
    assert only_item(result)["target_external"] == {
        "source": EXT_SOURCE,
        "ref": DEVELOP,
        "path": EXT_PROMPT_PATH,
        "doc_id": row["id"],
        "version": row["version"],
        "body": markdown,
        "body_format": "converted",
        "uncommittable": None,
        "error": None,
    }


def test_normal_when_external_target_without_body(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """配信元の変換が失敗する外部の資料に向けたスレッドは、`target_external.error` に変換の失敗の理由を入れて返却する（正常系）。"""
    # 準備
    world = make_external_world(converter_fails=True)
    root = make_workspace(external_item("A-1", EXT_PROMPT_PATH))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", body="指示を直して"), target="A-1"))
    conversion_error = as_dict(world.fetch_doc(EXT_PROMPT_PATH)["conversionError"])
    # 実行
    result = world.server.call("thread", workspace=str(root), ids=["TH-1"])
    # 検証
    target = as_dict(only_item(result)["target_external"])
    assert target["path"] == EXT_PROMPT_PATH
    assert (target["body"], target["body_format"], target["uncommittable"]) == (None, None, None)
    assert as_str(conversion_error["detail"]) in as_str(target["error"])


def test_normal_when_multiple_ids(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """複数のスレッドを 1 回で読み込み、無いスレッドの件だけをエラーにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1")),
        make_thread("TH-2", make_post("TH-2-1")),
    )
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-2", "TH-9", "TH-1"])
    # 検証
    second, missing, first = result_items(result)
    assert (second["id"], missing["id"], first["id"]) == ("TH-2", "TH-9", "TH-1")
    assert [post["id"] for post in as_dicts(second["posts"])] == ["TH-2-1"]
    assert [post["id"] for post in as_dicts(first["posts"])] == ["TH-1-1"]
    assert as_dicts(find_thread(root, "TH-1")["posts"])[0]["read"] is True
    assert as_dicts(find_thread(root, "TH-2")["posts"])[0]["read"] is True
    assert "TH-9" in as_str(missing["error"])


def test_error_when_too_many_ids(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """101 件を指定すると、何も書き込まずにエラーで終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"] * OVER_LIMIT_COUNT)
    # 検証
    assert result.is_error is True
    assert "エラー: 引数の誤り: ids:" in result.text
    assert "100" in result.text
    assert snapshot_tree(root) == before


def test_normal_when_feedback_recorded(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """利用者の書き込みごとに、指摘の登録の指定を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    registered = {"status": "registered", "tasks": ["T-1"], "at": TAKEN_AT}
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=TAKEN_AT, feedback=registered),
            make_post("TH-1-2", read=True, taken=TAKEN_AT, feedback={"status": "pending"}),
            make_post("TH-1-3", read=True, taken=TAKEN_AT),
            make_post("TH-1-4", author="ai"),
        ),
    )
    # 実行
    result = call_tool("thread", workspace=str(root), ids=["TH-1"], unread_only=False)
    # 検証
    feedbacks = [post["feedback"] for post in as_dicts(only_item(result)["posts"])]
    assert feedbacks[0] == posts_of(root, "TH-1")[0]["feedback"]
    assert feedbacks[0] == registered
    assert feedbacks[1] == {"status": "pending"}
    assert feedbacks[2:] == [None, None]


def _keep(_path: Path) -> None:
    """スレッドを作成した後も、CLAUDE.md を残す。"""


def _delete(path: Path) -> None:
    """スレッドを作成した後に、CLAUDE.md を削除する。"""
    path.unlink()


@pytest.mark.parametrize(
    ("change", "link_name", "status", "git_tracked"),
    [
        pytest.param(_keep, "home/CLAUDE.md", "ok", True, id="applied"),
        pytest.param(_delete, "originals/ancestor.md", "not_applied", False, id="deleted"),
    ],
)
def test_normal_when_claude_md_target(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    home_server: HomeServer,
    change: Callable[[Path], None],
    link_name: str,
    status: str,
    *,
    git_tracked: bool,
) -> None:
    """CLAUDE.md へのスレッドは、修正するファイルのパスと状態を付けて返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="home/ws")
    original = write_file(tmp_path / "originals" / "ancestor.md")
    commit_all(original.parent)
    link = link_file(home_server.home / "CLAUDE.md", original)
    write_file(root / LOCAL_RULE_FILE)
    write_threads(
        root,
        make_thread("TH-1", target=target_of(original)),
        make_thread("TH-2", target="local-rule"),
        make_thread("TH-3", target="D-1"),
    )
    home_server.serve(root)
    change(link)
    # 実行
    result = home_server.server.call("thread", workspace=str(root), ids=["TH-1", "TH-2", "TH-3"])
    # 検証
    ancestor, local, decision = result_items(result)
    assert ancestor["error"] is None
    assert [post["id"] for post in as_dicts(ancestor["posts"])] == ["TH-1-1"]
    assert ancestor["target_file"] == {
        "path": str(tmp_path / link_name),
        "real_path": str(original),
        "status": status,
        "git_tracked": git_tracked,
    }
    assert as_dict(local["target_file"])["path"] == str(root / LOCAL_RULE_FILE)
    assert decision["target_file"] is None
