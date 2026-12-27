"""書き換えの通知（GET /api/events）の結合テスト。"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

import pytest
import yaml

from record_write_helpers import write_tool
from rule_file_helpers import (
    LOCAL_RULE_FILE,
    ORIGINAL_BODY,
    ORIGINAL_PATH,
    WORKSPACE_RULE_FILE,
    link_original,
    write_original,
)
from workspace_fixtures import RECORD_DIR, STATE_SESSION_PATH, McpServer, workspace_id_of

from .http_helpers import http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeItem, MakeWorkspace, StartServer
    from .http_helpers import EventStream

# 書き換えてから通知が届くまでを待つ上限秒数
CHANGED_WITHIN_SEC = 1

# 書き換えが無いことを確認する間の秒数
QUIET_SEC = 2

# 追加する検討事項
NEW_DECISION = {
    "title": "新しい問い",
    "status": "未決定",
    "options": [{"key": "A", "content": "案 A"}],
}


def _add_decision(server: McpServer, root: Path) -> None:
    """検討事項を 1 件足す。エラーならテストを止める。"""
    result = write_tool(server.call, "add", workspace=str(root), kind="decisions", item=NEW_DECISION)
    assert result.is_error is False, result.text


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    mcp_server: McpServer,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """ツールで書き換えると changed を通知する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    stream = open_events(serve_preview(root))
    # 実行
    _add_decision(mcp_server, root)
    # 検証
    assert stream.status == 200
    assert stream.headers["content-type"] == "text/event-stream"
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True


def test_normal_when_other_process_writes(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """同じワークスペースを別の MCP サーバーのツールで書き換えても通知する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    stream = open_events(serve_preview(root))
    other = start_server()
    # 実行
    _add_decision(other, root)
    # 検証
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True


def test_normal_when_unchanged(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """書き換えが無ければ changed を送信しない（正常系）。"""
    # 準備
    stream = open_events(serve_preview(make_workspace(make_item("D-1"))))
    # 実行・検証
    assert stream.wait_for_changed(QUIET_SEC) is False


def test_normal_when_html_body_rewritten(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """YAML を書き換えずに HTML の本文のファイルだけが変わっても通知する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.html"), bodies={"A-1.html": "<p>一覧の画面</p>\n"}
    )
    stream = open_events(serve_preview(root))
    # 実行
    (root / "docs" / "A-1.html").write_text("<p>書き換えた画面</p>\n", encoding="utf-8")
    # 検証
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True


def test_normal_when_include_target_rewritten(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """資料の本文を書き換えずに docs/ の部品や files/ のテキストだけが変わっても通知し、動画の書き換えでは通知しない（正常系）。"""
    # 準備
    body = '<!-- include: {"path": "parts/overview.mark.md"} -->\n<!-- include: {"path": "../files/prompt.txt"} -->\n'
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": body})
    (root / "docs" / "parts").mkdir(parents=True)
    (root / "docs" / "parts" / "overview.mark.md").write_text("# 部品\n", encoding="utf-8")
    (root / "files").mkdir()
    (root / "files" / "prompt.txt").write_text("指示\n", encoding="utf-8")
    (root / "files" / "clip.mp4").write_bytes(b"\x00" * 16)
    stream = open_events(serve_preview(root))
    # 実行・検証（docs/ の部品）
    (root / "docs" / "parts" / "overview.mark.md").write_text("# 書き換えた部品\n", encoding="utf-8")
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True
    # 実行・検証（files/ のテキスト）
    (root / "files" / "prompt.txt").write_text("書き換えた指示\n", encoding="utf-8")
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True
    # 実行・検証（files/ の動画は通知しない）
    (root / "files" / "clip.mp4").write_bytes(b"\x00" * 64)
    assert stream.wait_for_changed(QUIET_SEC) is False


def test_normal_when_duplicate_ids(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """同じ ID の項目が 2 件になったら duplicate_ids を通知する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    items = [make_item("D-1"), make_item("D-1", title="もう 1 件")]
    stream = open_events(serve_preview(root))
    # 実行
    (root / RECORD_DIR / "decisions.yaml").write_text(
        yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    events = stream.collect(CHANGED_WITHIN_SEC)
    # 検証
    assert ("duplicate_ids", '["D-1"]') in events


def test_normal_when_no_duplicate_ids(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """重なった ID が無くても、接続ごとに空の集まりを 1 回通知する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    events = open_events(serve_preview(root)).collect(QUIET_SEC)
    # 検証
    assert [entry for entry in events if entry[0] == "duplicate_ids"] == [("duplicate_ids", "[]")]


def test_normal_when_already_duplicated(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """既に重なっている ID を、接続ごとに 1 回通知する（正常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1"), make_item("D-1", title="もう 1 件")))
    # 実行（1 本目をつないだまま、2 本目をつなぐ）
    first = open_events(url).collect(QUIET_SEC)
    second = open_events(url).collect(QUIET_SEC)
    # 検証
    assert [entry for entry in first if entry[0] == "duplicate_ids"] == [("duplicate_ids", '["D-1"]')]
    assert [entry for entry in second if entry[0] == "duplicate_ids"] == [("duplicate_ids", '["D-1"]')]


def test_normal_when_session_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    mcp_server: McpServer,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """session.json の書き換えで event: session を送信する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    assert mcp_server.state_home is not None
    session_path = mcp_server.state_home.joinpath(
        *STATE_SESSION_PATH, workspace_id_of(root), "session.json"
    )
    session_path.parent.mkdir(parents=True, exist_ok=True)
    stream = open_events(serve_preview(root))
    # 実行
    session_path.write_text('{"status": "restarting"}', encoding="utf-8")
    events = stream.collect(CHANGED_WITHIN_SEC)
    # 検証
    assert "session" in [name for name, _data in events], events


# ルールの読み取りのパス
LOCAL_RULE_API = "/api/rules/local"
WORKSPACE_RULE_API = "/api/rules/workspace"


def _rewrite_local(root: Path, _repositories: tuple[Path, Path]) -> None:
    """CLAUDE.local.md の中身を書き換える。"""
    (root / LOCAL_RULE_FILE).write_text("- 書き換えた決まり\n", encoding="utf-8")


def _delete_local(root: Path, _repositories: tuple[Path, Path]) -> None:
    """CLAUDE.local.md を削除する。"""
    (root / LOCAL_RULE_FILE).unlink()


def _rewrite_original(_root: Path, repositories: tuple[Path, Path]) -> None:
    """原本 1 の中身を書き換える。"""
    write_original(repositories[0], "- 書き換えた決まり\n")


def _switch_original(root: Path, repositories: tuple[Path, Path]) -> None:
    """CLAUDE.md を、中身・大きさ・更新日時が原本 1 と同じ原本 2 を指すリンクに置き換える。"""
    first = repositories[0] / ORIGINAL_PATH
    second = write_original(repositories[1])
    shutil.copystat(first, second)
    (root / "new-link").symlink_to(second)
    (root / "new-link").replace(root / WORKSPACE_RULE_FILE)


@pytest.mark.parametrize(
    ("change", "path", "state", "content", "link_repository"),
    [
        pytest.param(_rewrite_local, LOCAL_RULE_API, "file", "- 書き換えた決まり\n", None, id="local-rewritten"),
        pytest.param(_delete_local, LOCAL_RULE_API, "missing", None, None, id="local-deleted"),
        pytest.param(_rewrite_original, WORKSPACE_RULE_API, "linked", "- 書き換えた決まり\n", 0, id="original-rewritten"),
        pytest.param(_switch_original, WORKSPACE_RULE_API, "linked", ORIGINAL_BODY, 1, id="link-switched"),
    ],
)
def test_normal_when_rule_file_changed(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
    change: Callable[[Path, tuple[Path, Path]], None],
    path: str,
    state: str,
    content: str | None,
    link_repository: int | None,
) -> None:
    """ローカルルールの中身・ワークスペースルールの原本の中身・リンクの向き先のどれが変わっても通知する（正常系）。"""
    # 準備
    repositories = (tmp_path / "repository-1", tmp_path / "repository-2")
    links = {None: None, 0: str(repositories[0] / ORIGINAL_PATH), 1: str(repositories[1] / ORIGINAL_PATH)}
    root = make_workspace(make_item("D-1"))
    (root / LOCAL_RULE_FILE).write_text("- 決まり\n", encoding="utf-8")
    link_original(root, repositories[0])
    url = serve_preview(root)
    stream = open_events(url)
    # 実行
    change(root, repositories)
    changed = stream.wait_for_changed(CHANGED_WITHIN_SEC)
    rule = http_request(url, path)
    # 検証
    assert changed is True
    assert rule.status == 200
    assert (rule.json()["state"], rule.json()["content"], rule.json()["link_to"]) == (state, content, links[link_repository])
