"""コメントをまとめて送信（POST /api/comments/send）の結合テスト。"""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_int, as_list, as_str
from session_fixtures import FIRST_INPUT, PASTE_BUFFER_PREFIX
from workspace_fixtures import (
    CONFIG_HOME_ENV,
    RECORD_DIR,
    STATE_SESSION_PATH,
    McpServer,
    StartServer,
    workspace_id_for,
    workspace_id_of,
)

from .history_helpers import DECISION_ITEM, add_item, commit, read_changes, update_item
from .http_helpers import HttpResult, http_request, post_json
from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .registration_helpers import override_env
from .response_helpers import (
    first_message_record,
    read_first_message,
    replace_json,
    write_first_message,
)
from .thread_helpers import read_threads, threads_path
from .transcriber_helpers import wait_overrides

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from claude_pane_fixtures import StartClaudePane
    from session_fixtures import SessionWorld

    from .fixture_types import (
        CallTool,
        LockDirs,
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteComments,
        WriteThreads,
    )

# まとめて送信のパス
SEND_PATH = "/api/comments/send"

# 利用者が記載する 2 つのプロンプトのファイル名
PROMPT_FILES = ("turn-prompts.md", "session-prompts.md")

# 資料 A-1 の本文
A_BODY = "1 行目\n言い換えたい文\n3 行目"

# 入力が入ったと確認して返るまでの上限秒数と、入らないと分かって返るまでの上限秒数（到達の確認の上限 10 秒に余裕を追加する）
ENTERED_RESPONSE_SEC = 0.5
NOT_ENTERED_RESPONSE_SEC = 11.0

# 偽のコマンドが追記した行を待つ上限秒数と、確認する間隔
TRANSCRIPT_WAIT_SEC = 10
POLL_INTERVAL_SEC = 0.05

# 通知の本文の、届いたコメントの件数
NOTICE_COUNT = re.compile(r"ユーザーからのコメントが (\d+) 件届きました")

# 会話の記録に入らなかった場合に、常駐サーバーが標準エラーに出す行
NOT_ENTERED_LOG = "Claude Code の会話の記録に入力が入りません（10 秒（設定のキー: claude_input.confirm.timeout_sec））"

# 応答の後に、標準エラーの行が届くまで待つ秒数
LOG_SETTLE_SEC = 1.0


def _read(root: Path, name: str) -> dict[str, object]:
    """ワークスペースの YAML を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / name).read_text(encoding="utf-8"))))


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """チェックしたコメントだけをスレッドへ移し、残りはレビュー中に残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    loc = {"kind": "body", "quote": "言い換えたい文", "prefix": "1 行目", "suffix": "3 行目"}
    no_target = make_comment("C-3", body="全体に目を通した")
    del no_target["target"]
    write_comments(
        root,
        make_comment("C-1", body="案 A にする"),
        make_comment("C-2", target="A-1", loc=loc, body="ここは言い換える"),
        no_target,
    )
    url = serve_preview(root)
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    docs_before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-2", "C-1"]})
    # 検証
    assert result.status == 201
    assert result.json()["items"] == [
        {"comment": "C-1", "thread": "TH-1", "post": "TH-1-1", "decision": None},
        {"comment": "C-2", "thread": "TH-2", "post": "TH-2-1", "decision": None},
    ]
    # tmux の外で起動したサーバーなので、入力しない
    assert result.json()["entered"] is False
    threads = read_threads(root)
    assert [(item["id"], item["status"], item["target"], item["summary"]) for item in threads] == [
        ("TH-1", "open", "D-1", None),
        ("TH-2", "open", "A-1", None),
    ]
    assert "loc" not in threads[0]
    assert threads[1]["loc"] == loc
    first_post = as_dict(as_list(threads[0]["posts"])[0])
    assert (
        first_post["author"],
        first_post["read"],
        first_post["taken"],
        first_post["comment"],
    ) == (
        "user",
        False,
        None,
        "C-1",
    )
    # 利用者が書き込んだものは利用者の既読
    assert [as_dicts(thread["posts"])[0]["seen"] for thread in threads] == [True, True]
    assert [item["id"] for item in as_dicts(_read(root, "comments.yaml")["items"])] == ["C-3"]
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == docs_before


def test_normal_when_reply(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_post: MakePost,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
) -> None:
    """返信は向けたスレッドの末尾に追加し、新規スレッドは作らない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", author="ai", body="D-1 を起票してよいですか"),
            summary="起票の確認",
        ),
    )
    reply = make_comment("C-1", body="起票してよい", thread="TH-1")
    del reply["target"]
    write_comments(root, reply)
    url = serve_preview(root)
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201
    assert result.json()["items"] == [{"comment": "C-1", "thread": "TH-1", "post": "TH-1-2", "decision": None}]
    threads = read_threads(root)
    assert [item["id"] for item in threads] == ["TH-1"]
    ai_post, user_post = as_list(threads[0]["posts"])
    assert as_dict(ai_post)["author"] == "ai"
    assert (as_dict(user_post)["author"], as_dict(user_post)["body"], as_dict(user_post)["read"], as_dict(user_post)["taken"]) == (
        "user",
        "起票してよい",
        False,
        None,
    )
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data is not None
    assert [item["id"] for item in as_dicts(awaiting.data["items"])] == ["TH-1"]


def test_error_when_ids_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """チェックが 0 件の送信は受けない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    # 実行
    result = post_json(url, SEND_PATH, {"ids": []})
    # 検証
    assert result.status == 400
    assert "ids" in as_str(result.json()["detail"])
    assert not threads_path(root).exists()


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """別のサイトのページからの送信は受けない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = post_json(
        url, SEND_PATH, {"ids": ["C-1"]}, headers={"Origin": "https://attacker.example"}
    )
    # 検証
    assert result.status == 403
    assert not threads_path(root).exists()
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_comment_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """消えたコメントを含むと、どれも送信しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1", "C-9"]})
    # 検証
    assert result.status == 404
    assert "C-9" in as_str(result.json()["detail"])
    assert not threads_path(root).exists()
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_location_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """本文が書き換わって箇所が合わないコメントがあれば、どれも送信しない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": "1 行目\n2 行目\n3 行目"}
    )
    stale_loc = {"kind": "body", "quote": "5 行目", "prefix": "4 行目", "suffix": ""}
    write_comments(root, make_comment("C-1"), make_comment("C-2", target="A-1", loc=stale_loc))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1", "C-2"]})
    # 検証
    assert result.status == 409
    stale = as_dicts(result.json()["stale"])
    assert [item["id"] for item in stale] == ["C-2"]
    assert stale[0]["reason"] != ""
    assert not threads_path(root).exists()
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_html_body_location_stale(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """HTML の本文が書き換わって選んだ文が無くなったコメントがあれば、どれも送信しない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="docs/A-1.html"),
        bodies={"A-1.html": "<style>p { color: red; }</style>\n\n\n<p>書き直した文</p>\n"},
    )
    loc = {"kind": "body", "quote": "言い換えたい文", "prefix": "", "suffix": ""}
    write_comments(root, make_comment("C-1", target="A-1", loc=loc))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 409
    assert [item["id"] for item in as_dicts(result.json()["stale"])] == ["C-1"]
    assert not threads_path(root).exists()
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_thread_closed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """送信する前にクローズになったスレッドへの返信があれば、どれも送信しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", status="closed"))
    reply = make_comment("C-1", body="了解", thread="TH-1")
    del reply["target"]
    free = make_comment("C-2", body="全体に目を通した")
    del free["target"]
    write_comments(root, reply, free)
    url = serve_preview(root)
    comments_before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    threads_before = threads_path(root).read_bytes()
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1", "C-2"]})
    # 検証
    assert result.status == 409
    stale = as_dicts(result.json()["stale"])
    assert [item["id"] for item in stale] == ["C-1"]
    assert "クローズ" in as_str(stale[0]["reason"])
    assert threads_path(root).read_bytes() == threads_before
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == comments_before


def test_error_when_not_json(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """フォームの形式の本文は受けない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    # 実行
    result = http_request(
        url,
        SEND_PATH,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body="ids=C-1",
    )
    # 検証
    assert result.status == 415
    assert not threads_path(root).exists()


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    make_thread: MakeThread,
    write_comments: WriteComments,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
) -> None:
    """書き込めないワークスペースでは、スレッドもレビュー中も前のままにする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = snapshot_tree(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 500
    detail = as_str(result.json()["detail"])
    assert str(root) in detail
    assert "Traceback" not in detail
    assert snapshot_tree(root) == before


def test_normal_when_entered_to_claude_code(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """tmux の中で起動したとき、届いた件数を Claude Code のペインへ 1 回の入力として貼り、会話の記録で確認する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("A-1"), bodies={"A-1.mark.md": A_BODY})
    loc = {"kind": "body", "quote": "言い換えたい文", "prefix": "1 行目", "suffix": "3 行目"}
    no_target = make_comment("C-3", body="全体に目を通した\n2 行目")
    del no_target["target"]
    write_comments(
        root,
        make_comment("C-1", body="案 A にする"),
        make_comment("C-2", target="A-1", loc=loc, body="ここは言い換える"),
        no_target,
    )
    pane = start_claude_pane(mode="user", cwd=root)
    server = start_server()
    opened = server.call("preview_url", workspace=str(root), session=pane.session)
    assert opened.data is not None
    started = time.monotonic()
    # 実行
    result = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1", "C-2", "C-3"]})
    elapsed = time.monotonic() - started
    # 検証
    assert result.status == 201
    assert result.json()["entered"] is True
    assert len(pane.lines()) == 1
    assert (
        '"content": "[mindstella] ユーザーからのコメントが 3 件届きました。再読み込みしてください。'
        in pane.lines()[0]
    )
    threads = read_threads(root)
    assert [(item["id"], as_dicts(item["posts"])[0]["taken"]) for item in threads] == [
        ("TH-1", None),
        ("TH-2", None),
        ("TH-3", None),
    ]
    assert elapsed <= ENTERED_RESPONSE_SEC


def test_normal_when_queued(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """Claude Code が処理中で入力が待ち行列に入ったときも、入力したと返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", body="案 A にする"))
    pane = start_claude_pane(mode="queue", cwd=root)
    server = start_server()
    opened = server.call("preview_url", workspace=str(root), session=pane.session)
    assert opened.data is not None
    # 実行
    result = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201
    assert result.json()["entered"] is True
    threads = read_threads(root)
    assert [(item["id"], as_dicts(item["posts"])[0]["taken"]) for item in threads] == [("TH-1", None)]


def test_normal_when_not_entered(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """上限までに会話の記録に入らなければ、スレッドを残したまま入力できなかったと返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", body="案 A にする"))
    pane = start_claude_pane(mode="silent", cwd=root)
    server = start_server()
    opened = server.call("preview_url", workspace=str(root), session=pane.session)
    assert opened.data is not None
    started = time.monotonic()
    # 実行
    result = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    elapsed = time.monotonic() - started
    # 検証
    assert result.status == 201
    assert result.json()["entered"] is False
    threads = read_threads(root)
    assert [(item["id"], as_dicts(item["posts"])[0]["taken"]) for item in threads] == [("TH-1", None)]
    assert _read(root, "comments.yaml")["items"] == []
    assert elapsed <= NOT_ENTERED_RESPONSE_SEC
    # 標準エラーの読み取りは別のスレッドなので、理由の行が届くまで少し待つ
    deadline = time.monotonic() + TRANSCRIPT_WAIT_SEC
    while NOT_ENTERED_LOG not in server.stderr_text() and time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SEC)
    assert NOT_ENTERED_LOG in server.stderr_text()


def test_normal_when_two_sessions(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """別々のペインのセッションが別々のワークスペースのプレビューを開くと、それぞれから送信したコメントがそれぞれのペインに貼られる（正常系）。"""
    # 準備
    first_root = make_workspace(make_item("D-1"), name="a")
    second_root = make_workspace(make_item("D-1"), name="b")
    write_comments(first_root, make_comment("C-1", body="案 A にする"))
    write_comments(second_root, make_comment("C-1", body="案 B にする"))
    first_pane = start_claude_pane(mode="user", cwd=first_root)
    second_pane = start_claude_pane(mode="user", cwd=second_root)
    server = start_server()
    first = server.call("preview_url", workspace=str(first_root), session=first_pane.session)
    second = server.call("preview_url", workspace=str(second_root), session=second_pane.session)
    assert first.data is not None
    assert second.data is not None
    # 実行
    first_result = post_json(str(first.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    second_result = post_json(str(second.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert (first_result.status, first_result.json()["entered"]) == (201, True)
    assert (second_result.status, second_result.json()["entered"]) == (201, True)
    assert len(first_pane.lines()) == 1
    assert f'"cwd": "{first_root.resolve()}"' in first_pane.lines()[0]
    assert len(second_pane.lines()) == 1
    assert f'"cwd": "{second_root.resolve()}"' in second_pane.lines()[0]


def test_normal_when_panes_entered_concurrently(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """別々のペインへ同時に送信しても、それぞれのワークスペースの通知のみが貼られる（正常系）。"""
    # 準備（W1 から順に、レビュー中のコメントを 1〜5 件にする）
    ids = [[f"C-{number}" for number in range(1, count + 1)] for count in range(1, 6)]
    roots = [make_workspace(make_item("D-1"), name=f"w{len(comment_ids)}") for comment_ids in ids]
    for root, comment_ids in zip(roots, ids, strict=True):
        write_comments(root, *[make_comment(comment_id, body="案 A にする") for comment_id in comment_ids])
    panes = [start_claude_pane(mode="user", cwd=root) for root in roots]
    server = start_server()
    opened = [
        server.call("preview_url", workspace=str(root), session=pane.session) for root, pane in zip(roots, panes, strict=True)
    ]
    urls = [str(as_dict(result.data)["url"]) for result in opened]
    # 実行
    with ThreadPoolExecutor(max_workers=5) as pool:
        sent = [pool.submit(post_json, url, SEND_PATH, {"ids": comment_ids}) for url, comment_ids in zip(urls, ids, strict=True)]
        results = [future.result() for future in sent]
    # 検証
    assert [(result.status, result.json()["entered"]) for result in results] == [(201, True)] * 5
    assert [[NOTICE_COUNT.findall(line) for line in pane.lines()] for pane in panes] == [
        [["1"]],
        [["2"]],
        [["3"]],
        [["4"]],
        [["5"]],
    ]
    assert [name for pane in panes for name in pane.buffers() if name.startswith(PASTE_BUFFER_PREFIX)] == []


def test_normal_when_other_pane_not_entered(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """一方のペインへの入力が届かずに確認を待つ間も、別のペインへの送信は待たずに入力して返る（正常系）。"""
    # 準備
    first_root = make_workspace(make_item("D-1"), name="a")
    second_root = make_workspace(make_item("D-1"), name="b")
    write_comments(first_root, make_comment("C-1", body="案 A にする"))
    write_comments(second_root, make_comment("C-1", body="案 B にする"))
    first_pane = start_claude_pane(mode="silent", cwd=first_root)
    second_pane = start_claude_pane(mode="user", cwd=second_root)
    server = start_server()
    first = server.call("preview_url", workspace=str(first_root), session=first_pane.session)
    second = server.call("preview_url", workspace=str(second_root), session=second_pane.session)
    assert first.data is not None
    assert second.data is not None
    first_results: list[HttpResult] = []
    returned: list[str] = []

    def _send_first() -> None:
        """A へ送信し、応答と返った順を記録する。"""
        first_results.append(post_json(str(as_dict(first.data)["url"]), SEND_PATH, {"ids": ["C-1"]}))
        returned.append("a")

    first_started = time.monotonic()
    sender = threading.Thread(target=_send_first)
    sender.start()
    # A の入力が P1 に貼られるまで待つ
    deadline = time.monotonic() + TRANSCRIPT_WAIT_SEC
    while "ユーザーからのコメント" not in first_pane.capture() and time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SEC)
    assert "ユーザーからのコメント" in first_pane.capture()
    second_started = time.monotonic()
    # 実行
    second_result = post_json(str(second.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    second_elapsed = time.monotonic() - second_started
    returned.append("b")
    sender.join(timeout=NOT_ENTERED_RESPONSE_SEC + TRANSCRIPT_WAIT_SEC)
    first_elapsed = time.monotonic() - first_started
    # 検証
    assert (second_result.status, second_result.json()["entered"]) == (201, True)
    assert second_elapsed <= ENTERED_RESPONSE_SEC
    assert len(first_results) == 1
    assert (first_results[0].status, first_results[0].json()["entered"]) == (201, False)
    assert first_elapsed <= NOT_ENTERED_RESPONSE_SEC
    assert returned == ["b", "a"]


def test_normal_when_session_ended(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """宛先の Claude Code のプロセスが終わっていれば、ペインへ貼らずに入力できなかったと返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", body="案 A にする"))
    pane = start_claude_pane(mode="user", cwd=root)
    server = start_server()
    opened = server.call("preview_url", workspace=str(root), session=pane.session)
    assert opened.data is not None
    pane.end_claude()
    # 実行
    result = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201
    assert result.json()["entered"] is False
    assert "ユーザーからのコメント" not in pane.capture()
    assert [item["id"] for item in read_threads(root)] == ["TH-1"]
    # 標準エラーの読み取りは別のスレッドなので、理由の行が届くまで少し待つ
    deadline = time.monotonic() + TRANSCRIPT_WAIT_SEC
    while "プロセス" not in server.stderr_text() and time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL_SEC)
    assert f"Claude Code のプロセス {pane.session['claude_pid']} が無い" in server.stderr_text()


def _workspace_id(root: Path) -> str:
    """記録の設定に id の無いワークスペースの ID（フォルダ名とシンボリックリンクを解いた絶対パスのハッシュ）。"""
    return workspace_id_for(root)


def test_normal_when_mindstella_session(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
) -> None:
    """MindStella のセッションがあればそのペインへ入力し、クローズ待ちなら入力せずにスレッドに残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(
        root, make_comment("C-1", body="案 A にする"), make_comment("C-2", body="案 B も見る")
    )
    pane = start_claude_pane(mode="user", cwd=root)
    state_home = tmp_path / "state"
    session_file = state_home / "mindstella" / "workspaces" / _workspace_id(root) / "session.json"
    session_file.parent.mkdir(parents=True)
    values = {
        "session": "S-0123456789ab",
        "status": "running",
        "started_at": "2026-11-15T00:00:00+00:00",
        "claude_session_id": "c-1",
        "pane": pane.session["tmux_pane"],
        "socket": as_str(pane.session["tmux"]).split(",", 1)[0],
        "pid": pane.session["claude_pid"],
        "pid_started_at": pane.session["claude_started_at"],
        "close_pending": False,
    }
    session_file.write_text(json.dumps(values), encoding="utf-8")
    server = start_server(extra_env={"XDG_STATE_HOME": str(state_home)})
    # session を引き渡さずに配信を起動する（最後にツールを呼んだセッションの宛先を持たない）
    opened = server.call("preview_url", workspace=str(root))
    assert opened.data is not None
    # 実行
    first = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    session_file.write_text(json.dumps({**values, "close_pending": True}), encoding="utf-8")
    second = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-2"]})
    # 検証
    assert first.status == 201
    assert first.json()["entered"] is True
    assert len(pane.lines()) == 1
    assert second.status == 201
    assert second.json()["entered"] is False
    assert len(pane.lines()) == 1
    assert [item["id"] for item in read_threads(root)] == ["TH-1", "TH-2"]


def test_normal_when_choices_sent(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """案の選択を検討事項の利用者の選択へ移し、スレッドは作らない（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options), make_item("D-2", options=options))
    first_choice = make_comment("C-1", choice={"key": "B"})
    second_choice = make_comment("C-2", target="D-2", choice={"key": "B"})
    for choice in (first_choice, second_choice):
        del choice["body"]
    write_comments(root, first_choice, second_choice)
    url = serve_preview(root)
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1", "C-2"]})
    # 検証
    assert result.status == 201
    payload = result.json()
    assert [(row["comment"], row["decision"], row["thread"], row["post"]) for row in as_dicts(payload["items"])] == [
        ("C-1", "D-1", None, None),
        ("C-2", "D-2", None, None),
    ]
    first, second = as_list(_read(root, "decisions.yaml")["items"])
    for item in (first, second):
        assert as_dict(item)["user_choice"] == {"key": "B", "at": payload["sent"]}
    for item in (first, second):
        assert as_dict(item)["status"] == "未決定"
        assert not any(option.get("adopted") for option in as_dicts(as_dict(item)["options"]))
    assert not threads_path(root).exists()
    assert _read(root, "comments.yaml")["items"] == []


def test_normal_when_turn_point_recorded(
    make_workspace: MakeWorkspace,
    make_comment: MakeComment,
    write_comments: WriteComments,
    call_tool: CallTool,
    mcp_server: McpServer,
    serve_preview: Callable[[Path], str],
) -> None:
    """まだまとめていない変更を先にまとまりにしてから、送信を受け付けた時点の連番を turn_point.json に記録する（正常系）。"""
    # 準備（まとまり V-1 と、まだまとめていない D-1 の書き換えと、レビュー中のコメント C-1）
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "1 回目")
    update_item(call_tool, root, "D-1", {"title": "書き換えた問い"})
    last_seq = int(as_int(read_changes(root)["last_seq"]))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    # 実行
    sent_after = time.time()
    result = post_json(url, SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201, result.text
    changes = read_changes(root)
    assert as_dicts(changes["sets"])[0]["until_seq"] == last_seq
    pending = as_dict(changes["pending"])
    assert pending["added"] == []
    assert pending["changed"] == []
    assert not pending.get("removed")
    assert mcp_server.state_home is not None
    point_path = mcp_server.state_home.joinpath(
        *STATE_SESSION_PATH, workspace_id_of(root), "turn_point.json"
    )
    point = as_dict(cast("object", json.loads(point_path.read_text(encoding="utf-8"))))
    assert point["turn_seq"] == last_seq
    assert datetime.fromisoformat(as_str(point["at"])).timestamp() >= int(sent_after) - 1


def test_normal_when_ai_close_unpublished(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
    call_tool: CallTool,
) -> None:
    """AI がクローズして commit していないスレッドへの返信は、AI のクローズを削除してオープンのまま追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", author="ai", body="D-1 を決めました"),
            status="closed",
            events=[
                {
                    "kind": "closed",
                    "author": "ai",
                    "reason": None,
                    "created": "2026-10-12T01:00:00+00:00",
                    "published": False,
                }
            ],
        ),
    )
    reply = make_comment("C-1", body="まだ残っている", thread="TH-1")
    del reply["target"]
    write_comments(root, reply)
    url = serve_preview(root)
    # 実行
    result = post_json(url, SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201
    assert [(item["comment"], item["thread"]) for item in as_dicts(result.json()["items"])] == [
        ("C-1", "TH-1")
    ]
    thread = read_threads(root)[0]
    assert thread["status"] == "open"
    assert all(event["author"] != "ai" for event in as_dicts(thread["events"]))
    assert (as_dicts(thread["posts"])[-1]["author"], as_dicts(thread["posts"])[-1]["body"]) == (
        "user",
        "まだ残っている",
    )
    awaiting = call_tool("threads", workspace=str(root), awaiting=True)
    assert awaiting.data is not None
    assert [item["id"] for item in as_dicts(awaiting.data["items"])] == ["TH-1"]


@pytest.mark.parametrize(
    ("common_body", "expected_prompts", "unreadable_count"),
    [
        pytest.param("- 共通の T1\n- 2 行目\n".encode(), "- 共通の T1\n- 2 行目\n\n- ワークスペースの T2", 0, id="readable"),
        pytest.param(b"\xff\xfe\x00broken", "- ワークスペースの T2", 1, id="not-utf8"),
    ],
)
def test_normal_when_turn_prompts(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
    snapshot_tree: SnapshotTree,
    common_body: bytes,
    expected_prompts: str,
    unreadable_count: int,
) -> None:
    """件数の行の後に、共通とワークスペースのターンプロンプトを続けて、1 回の入力にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"turn-prompts.md": "- ワークスペースの T2\n", "session-prompts.md": "- ワークスペースの S2\n"},
    )
    write_comments(root, make_comment("C-1", body="案 A にする"))
    config_home = tmp_path / "xdg"
    common = config_home / "mindstella" / "turn-prompts.md"
    common.parent.mkdir(parents=True)
    common.write_bytes(common_body)
    (common.parent / "session-prompts.md").write_text("- 共通の S1\n", encoding="utf-8")
    pane = start_claude_pane(mode="user", cwd=root)
    server = start_server(extra_env={CONFIG_HOME_ENV: str(config_home)})
    opened = server.call("preview_url", workspace=str(root), session=pane.session)
    assert opened.data is not None
    prompts_before = (snapshot_tree(config_home), [(root / RECORD_DIR / name).read_bytes() for name in PROMPT_FILES])
    # 実行
    result = post_json(str(opened.data["url"]), SEND_PATH, {"ids": ["C-1"]})
    # 検証
    assert result.status == 201
    assert result.json()["entered"] is True
    [line] = pane.lines()
    entered = as_str(as_dict(as_dict(cast("object", json.loads(line)))["message"])["content"])
    first_line, _separator, prompts = entered.partition("\n\n## ターンプロンプト\n\n")
    assert first_line == "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"
    assert prompts == expected_prompts
    assert "S1" not in entered
    assert "S2" not in entered
    # 標準エラーの読み取りは別のスレッドなので、応答の後に行が届くまで少し待つ
    time.sleep(LOG_SETTLE_SEC)
    logged = [row for row in server.stderr_text().splitlines() if "mindstella.prompt_files.unreadable" in row]
    assert len(logged) == unreadable_count
    assert all(f"path={common} reason=UnicodeDecodeError" in row for row in logged)
    assert (snapshot_tree(config_home), [(root / RECORD_DIR / name).read_bytes() for name in PROMPT_FILES]) == prompts_before


# 起動の最初の入力の後に、偽の Claude Code が受ける通知
NOTICE_LINE = "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"

# ターンプロンプト 1 行を続けた通知（改行が 4 つ）と、入力欄に省略される表示
LONG_NOTICE = f"{NOTICE_LINE}\n\n## ターンプロンプト\n\n一行目"
COLLAPSED_NOTICE = "[Pasted text #1 +4 lines]"

# 貼り付けの上限の秒数と、代わりの tmux が貼った後に待つ秒数
PASTE_LIMIT_SEC = 1
SLOW_PASTE_SEC = 1.5

# `paste-buffer` を本物の tmux で実行した後に、貼り付けの上限を超えて待ってから終わる tmux
SLOW_PASTE_TMUX = """#!/bin/sh
unset TMUX TMUX_PANE
case " $* " in
  *" paste-buffer "*) {tmux} -u "$@"; code=$?; sleep {seconds}; exit $code ;;
esac
exec {tmux} -u "$@"
"""


def _start_screen_claude(world: SessionWorld, view: PaneView, **limits: float) -> PaneClaude:
    """入力欄を描く偽の Claude Code で MindStella のセッションを起動し、最初の入力に応答し終えた後に view の画面を出す。

    limits があれば、常駐サーバーの待ちの上限の既定値を差し替える。
    """
    install_screen_claude(world, FIRST_ANSWER_VIEW)
    overrides = override_env(world.root, wait_overrides(**limits)) if limits else {}
    world.start({"CLAUDE_CONFIG_DIR": str(world.root / "account"), **overrides})
    return start_answering_claude(world, "家計簿", view)


def _send_comment(
    world: SessionWorld, claude: PaneClaude, write_comments: WriteComments, make_comment: MakeComment
) -> tuple[int, object]:
    """向けた項目の無いコメント C-1 をレビュー中に溜め、まとめて送信して、ステータスと `entered` を返却する。"""
    comment = make_comment("C-1", body="全体に目を通した")
    del comment["target"]
    write_comments(world.folder(), comment)
    status, body = world.api("POST", f"/w/{claude.workspace_id}{SEND_PATH}", {"ids": ["C-1"]})
    return status, body.get("entered")


def _input_watch(world: SessionWorld, claude: PaneClaude) -> Path:
    """取り込んでいない送信の入力の状況のファイルを返却する。"""
    return world.session_file(claude.workspace_id).with_name("input-watch.json")


def test_normal_when_copy_mode(
    session_world: SessionWorld, make_comment: MakeComment, write_comments: WriteComments
) -> None:
    """端末の画面をさかのぼっている間も、解除してから入力して確定する（正常系）。"""
    # 準備
    claude = _start_screen_claude(session_world, PaneView(answer="respond"))
    session_world.tmux("copy-mode", "-t", f"={claude.workspace_id}:")
    before = claude.in_mode()
    # 実行
    result = _send_comment(session_world, claude, write_comments, make_comment)
    # 検証
    assert before is True
    assert result == (201, True)
    assert claude.events() == [("paste", NOTICE_LINE), ("enter", NOTICE_LINE)]
    assert claude.in_mode() is False


def test_normal_when_paste_exceeds_limit(
    session_world: SessionWorld, make_comment: MakeComment, write_comments: WriteComments
) -> None:
    """paste-buffer の後に貼り付けの上限を過ぎても、Enter を送信して確定する（正常系）。"""
    # 準備
    world = session_world
    claude = _start_screen_claude(world, PaneView(answer="respond"), claude_input__paste=PASTE_LIMIT_SEC)
    (world.tools_dir / "tmux").write_text(
        SLOW_PASTE_TMUX.format(tmux=world.real_tmux, seconds=SLOW_PASTE_SEC), encoding="utf-8"
    )
    # 実行
    result = _send_comment(world, claude, write_comments, make_comment)
    # 検証
    assert result == (201, True)
    assert claude.events() == [("paste", NOTICE_LINE), ("enter", NOTICE_LINE)]


# `paste-buffer` のみ貼らずに failure を実行し、ほかは本物を呼ぶ tmux
FAILING_PASTE_TMUX = """#!/bin/sh
unset TMUX TMUX_PANE
case " $* " in
  *" paste-buffer "*) {failure} ;;
esac
exec {tmux} -u "$@"
"""

# 入力の確定（Enter とバッファーの削除）の上限と、到達の確認の上限（秒）
ENTER_LIMIT_SEC = 5
CONFIRM_LIMIT_SEC = 5


@pytest.mark.parametrize(
    ("failure", "events", "within"),
    [
        pytest.param("exit 1", [], PASTE_LIMIT_SEC + ENTER_LIMIT_SEC, id="exit-1"),
        pytest.param(
            "exec sleep 600", [("enter", "")], PASTE_LIMIT_SEC + ENTER_LIMIT_SEC + CONFIRM_LIMIT_SEC, id="never-ends"
        ),
    ],
)
def test_normal_when_paste_fails(
    session_world: SessionWorld,
    make_comment: MakeComment,
    write_comments: WriteComments,
    failure: str,
    events: list[tuple[str, str]],
    within: int,
) -> None:
    """貼り付けに失敗すれば、バッファーを残さずに入力できなかったと返却する（正常系）。"""
    # 準備
    world = session_world
    claude = _start_screen_claude(
        world,
        PaneView(answer="swallow"),
        claude_input__paste=PASTE_LIMIT_SEC,
        claude_input__enter=ENTER_LIMIT_SEC,
        claude_input__confirm=CONFIRM_LIMIT_SEC,
    )
    (world.tools_dir / "tmux").write_text(FAILING_PASTE_TMUX.format(tmux=world.real_tmux, failure=failure), encoding="utf-8")
    started = time.monotonic()
    # 実行
    result = _send_comment(world, claude, write_comments, make_comment)
    elapsed = time.monotonic() - started
    # 検証
    assert result == (201, False)
    assert elapsed <= within
    assert world.paste_buffers() == []
    assert claude.events() == events
    assert [thread["id"] for thread in read_threads(world.folder())] == ["TH-1"]


@pytest.mark.parametrize(
    ("typed", "pasted", "newlines", "delivered", "interrupt"),
    [
        pytest.param(NOTICE_LINE, "", 0, False, None, id="line"),
        pytest.param(COLLAPSED_NOTICE, LONG_NOTICE, 4, False, None, id="collapsed-not-entered"),
        pytest.param(COLLAPSED_NOTICE, LONG_NOTICE, 4, True, {"prompt_id": "p1"}, id="collapsed-interrupted"),
    ],
)
def test_normal_when_previous_notice_remains(
    session_world: SessionWorld,
    make_comment: MakeComment,
    write_comments: WriteComments,
    typed: str,
    pasted: str,
    newlines: int,
    *,
    delivered: bool,
    interrupt: dict[str, str] | None,
) -> None:
    """入力欄に前の通知が残っていれば、貼らずに Enter のみを送信する（正常系）。"""
    # 準備（前の通知を入力した後に、ターンプロンプトの行数が変わっている）
    claude = _start_screen_claude(session_world, PaneView(typed=typed, pasted=pasted, answer="respond"))
    prompt = session_world.folder() / RECORD_DIR / "turn-prompts.md"
    prompt.write_text("一行目\n二行目\n三行目\n", encoding="utf-8")
    session = session_world.read_session(claude.workspace_id)
    assert session is not None
    record: dict[str, object] = {
        "session": claude.session_id,
        "last_input": {
            "claude_session_id": session["claude_session_id"],
            "sends": [{"type": "comment", "comment": {"id": "TH-0-1"}}],
            "newlines": newlines,
            "delivered": delivered,
            "prompt_id": "p1",
        },
        "last_interrupt": interrupt,
        "notifications": [],
    }
    _input_watch(session_world, claude).write_text(json.dumps(record), encoding="utf-8")
    # 実行
    result = _send_comment(session_world, claude, write_comments, make_comment)
    # 検証
    assert result == (201, True)
    assert claude.events() == [("enter", pasted or typed)]


@pytest.mark.parametrize(
    ("status", "is_responding"),
    [
        pytest.param("pending", False, id="pending"),
        pytest.param("interrupted", False, id="interrupted"),
        pytest.param(None, False, id="no-file"),
        # 割り込みのフックが届かず、応答の途中の記録だけが残っている
        pytest.param("delivered", True, id="interrupt-lost"),
    ],
)
def test_normal_when_first_message_remains(
    session_world: SessionWorld,
    make_comment: MakeComment,
    write_comments: WriteComments,
    status: str | None,
    *,
    is_responding: bool,
) -> None:
    """入力欄に起動メッセージが残っていれば、貼らずに Enter のみを送信する（正常系）。"""
    # 準備
    world = session_world
    claude = _start_screen_claude(world, PaneView(typed=FIRST_INPUT, answer="respond"))
    session_file = world.session_file(claude.workspace_id)
    record = None if status is None else first_message_record(claude.session_id, status)
    write_first_message(session_file, record)
    session = as_dict(world.read_session(claude.workspace_id))
    replace_json(session_file, {**session, "responding": is_responding})
    # 実行
    result = _send_comment(world, claude, write_comments, make_comment)
    # 検証
    assert result == (201, True)
    assert claude.events() == [("enter", FIRST_INPUT)]
    first_message = read_first_message(session_file)
    # 起動の時点の応答が p-1 で、今回の確定で始まった応答が p-2 になる
    assert (first_message["status"], first_message["response"]) == ("delivered", {"prompt_id": "p-2"})
    watched = as_dict(cast("object", json.loads(_input_watch(world, claude).read_text(encoding="utf-8"))))
    assert as_dict(watched["last_input"])["delivered"] is False


@pytest.mark.parametrize(
    "view",
    [
        pytest.param(PaneView(typed="あとで書く"), id="draft"),
        pytest.param(PaneView(typed="[Pasted text #1 +9 lines]"), id="other-paste"),
        pytest.param(PaneView(selection=True), id="selection"),
    ],
)
def test_normal_when_input_not_available(
    session_world: SessionWorld, make_comment: MakeComment, write_comments: WriteComments, view: PaneView
) -> None:
    """書きかけの文があるか、選択を待つ画面が開いていれば、何も入力せずに入力できなかったと返却する（正常系）。"""
    # 準備
    claude = _start_screen_claude(session_world, view)
    # 実行
    result = _send_comment(session_world, claude, write_comments, make_comment)
    # 検証
    assert result == (201, False)
    assert claude.events() == []
    threads = read_threads(session_world.folder())
    assert [as_dicts(item["posts"])[0]["taken"] for item in threads] == [None]
    record = as_dict(cast("object", json.loads(_input_watch(session_world, claude).read_text(encoding="utf-8"))))
    assert as_dict(record["last_input"])["delivered"] is False
