"""reset_unread.py（SessionStart のフックが呼ぶ、スレッドの書き込みを未読へ戻すスクリプト）の結合テスト。"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

from json_values import as_dicts
from launch_fixtures import copy_plugin
from workspace_fixtures import LOCK_FILE_NAME, RECORD_DIR, REPO_ROOT

from .registration_helpers import override_env
from .thread_helpers import drop_thread_key, find_thread, threads_path

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteThreads,
    )

# フックが起動するスクリプト
RESET_SCRIPT = (
    REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts" / "reset_unread.py"
)

# 子プロセス 1 回を待つ上限秒数
COMMAND_TIMEOUT_SEC = 600

# 取り込んだ日時
TAKEN_AT = "2026-10-12T00:30:00+00:00"

# AI がクローズにした記録
AI_CLOSED = {
    "kind": "closed",
    "author": "ai",
    "reason": "了解を受けた",
    "created": "2026-10-12T02:00:00+00:00",
}


def _run_hook(
    cwd: Path, extra_env: dict[str, str] | None = None, script: Path = RESET_SCRIPT
) -> subprocess.CompletedProcess[str]:
    """フックと同じく、標準入力に `cwd` と `source` の JSON を引き渡して script を起動する。"""
    return subprocess.run(
        [sys.executable, str(script)],
        input=json.dumps({"cwd": str(cwd), "source": "clear"}),
        capture_output=True,
        text=True,
        env={**os.environ, **(extra_env or {})},
        timeout=COMMAND_TIMEOUT_SEC,
        check=False,
    )


def test_normal(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    call_tool: CallTool,
) -> None:
    """作業フォルダとその直下のワークスペースの全ての書き込みを未読に戻し、取り込み済みは残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="talk")
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=TAKEN_AT),
            make_post("TH-1-2", author="ai", seen=False),
            summary="相談",
            tags=["画面"],
        ),
        make_thread(
            "TH-2",
            make_post("TH-2-1", read=True, taken=TAKEN_AT),
            status="closed",
            events=[AI_CLOSED],
        ),
    )
    # 実行
    result = _run_hook(tmp_path)
    # 検証
    assert result.returncode == 0
    assert result.stdout == ""
    first, second = find_thread(root, "TH-1"), find_thread(root, "TH-2")
    posts = as_dicts(first["posts"]) + as_dicts(second["posts"])
    assert [post["read"] for post in posts] == [False, False, False]
    # 利用者の既読は戻さない
    assert [post["seen"] for post in posts] == [True, False, True]
    assert [post["taken"] for post in as_dicts(first["posts"])[:1] + as_dicts(second["posts"])] == [TAKEN_AT, TAKEN_AT]
    assert (first["summary"], first["tags"], first["status"]) == ("相談", ["画面"], "open")
    assert (second["status"], second["events"]) == ("closed", [AI_CLOSED])
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data == {"items": []}


def test_normal_when_no_workspace(tmp_path: Path, snapshot_tree: SnapshotTree) -> None:
    """ワークスペースを持たないフォルダでは何も書き込まずに終わる（正常系）。"""
    # 準備
    before = snapshot_tree(tmp_path)
    # 実行
    result = _run_hook(tmp_path)
    # 検証
    assert result.returncode == 0
    assert result.stdout == ""
    assert snapshot_tree(tmp_path) == before


def test_normal_when_schema_mismatch(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """読み込めない threads.yaml は書き換えず、会話の始まりを止めない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), name="talk")
    write_threads(root, make_thread("TH-1"))
    drop_thread_key(root, "posts")
    before = threads_path(root).read_bytes()
    # 実行
    result = _run_hook(tmp_path)
    # 検証
    assert result.returncode == 0
    assert result.stdout == ""
    assert "threads.yaml" in result.stderr
    assert threads_path(root).read_bytes() == before


def _read_post_workspace(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    name: str,
) -> Path:
    """既読の書き込みを 1 件持つワークスペースを作る。"""
    root = make_workspace(make_item("D-1"), name=name)
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT)))
    return root


def test_normal_when_total_limit_exceeded(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """複数のワークスペースのロックを取得できなければ、全体の上限で打ち切り、飛ばした理由を示して終わる（正常系）。"""
    # 準備
    cwd = tmp_path / "cwd"
    first, second = (
        _read_post_workspace(make_workspace, make_item, make_post, make_thread, write_threads, f"cwd/{name}")
        for name in ("a", "b")
    )
    before = [threads_path(root).read_bytes() for root in (first, second)]
    with (first / RECORD_DIR / LOCK_FILE_NAME).open("a") as held_a, (second / RECORD_DIR / LOCK_FILE_NAME).open("a") as held_b:
        fcntl.flock(held_a, fcntl.LOCK_EX)
        fcntl.flock(held_b, fcntl.LOCK_EX)
        # 実行
        result = _run_hook(cwd, override_env(tmp_path, {"wait_limits": {"HOOK_TOTAL_SEC": 1.0}}))
    # 検証
    assert result.returncode == 0
    assert result.stdout == ""
    lines = result.stderr.splitlines()
    assert [str(root) in line for root, line in zip((first, second), lines, strict=True)] == [True, True]
    assert ["全体の上限の 1 秒" in line for line in lines] == [True, True]
    assert [threads_path(root).read_bytes() for root in (first, second)] == before


def test_error_when_setting_out_of_range(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """ロックの上限の設定が範囲外なら、未読へ戻さずに理由を示す（異常系）。"""
    # 準備
    root = _read_post_workspace(make_workspace, make_item, make_post, make_thread, write_threads, "cwd/talk")
    before = threads_path(root).read_bytes()
    settings = tmp_path / "config" / "mindstella" / "settings.yaml"
    settings.parent.mkdir(parents=True)
    settings.write_text("unread:\n  lock:\n    timeout_sec: 1\n", encoding="utf-8")
    # 実行
    result = _run_hook(tmp_path / "cwd", {"XDG_CONFIG_HOME": str(tmp_path / "config")})
    # 検証
    assert result.returncode == 1
    assert result.stdout == ""
    assert "unread.lock.timeout_sec" in result.stderr
    assert "10" in result.stderr
    assert "86400" in result.stderr
    assert threads_path(root).read_bytes() == before


def test_error_when_defaults_invalid(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """既定値のファイルを YAML として読み込めなければ、未読へ戻さずに理由を示す（異常系）。"""
    # 準備
    root = _read_post_workspace(make_workspace, make_item, make_post, make_thread, write_threads, "cwd/talk")
    before = threads_path(root).read_bytes()
    plugin = copy_plugin(tmp_path / "plugin")
    (plugin / "config" / "defaults.yaml").write_text("tmux: [\n", encoding="utf-8")
    # 実行
    result = _run_hook(tmp_path / "cwd", script=plugin / "skills" / "mindmap" / "scripts" / "reset_unread.py")
    # 検証
    assert result.returncode == 1
    assert "defaults.yaml" in result.stderr
    assert threads_path(root).read_bytes() == before
