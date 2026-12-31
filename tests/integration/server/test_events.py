"""書き換えの通知（GET /api/events）の結合テスト。"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
import yaml

from record_write_helpers import write_tool
from rule_file_helpers import (
    LOCAL_RULE_FILE,
    ORIGINAL_BODY,
    WORKSPACE_RULE_FILE,
    link_original,
    write_original,
)
from workspace_fixtures import RECORD_DIR, STATE_SESSION_PATH, McpServer, workspace_id_of

from .activity_helpers import (
    IDLE_VIEW,
    WORKING_VIEW,
    assistant_row,
    start_activity_pane,
    start_activity_server,
)
from .applied_claude_md_helpers import CLAUDE_MD_PATH, file_at, link_file, list_files, write_file
from .http_helpers import http_request
from .response_helpers import NOTHING_WAITING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from session_fixtures import SessionWorld

    from .applied_claude_md_helpers import HomeServer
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


def _write_session_status(folder: Path) -> None:
    """MindStella のセッションの状態を書き換える。"""
    (folder / "session.json").write_text('{"status": "restarting"}', encoding="utf-8")


def _create_response(folder: Path) -> None:
    """応答の記録を新規作成する。"""
    (folder / "response.json").write_text("{}", encoding="utf-8")


def _delete_response(folder: Path) -> None:
    """応答の記録を削除する。"""
    (folder / "response.json").unlink()


def _write_input_watch(folder: Path) -> None:
    """入力の状況を書き換える。"""
    (folder / "input-watch.json").write_text('{"notifications": []}', encoding="utf-8")


@pytest.mark.parametrize(
    ("existing", "change"),
    [
        pytest.param([], _write_session_status, id="session"),
        pytest.param([], _create_response, id="response-created"),
        pytest.param(["response.json"], _delete_response, id="response-deleted"),
        pytest.param(["input-watch.json"], _write_input_watch, id="input-watch"),
    ],
)
def test_normal_when_session_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    mcp_server: McpServer,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
    existing: list[str],
    change: Callable[[Path], None],
) -> None:
    """状態のフォルダのファイルの書き換えで event: session を送信する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    assert mcp_server.state_home is not None
    folder = mcp_server.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root))
    folder.mkdir(parents=True, exist_ok=True)
    for name in existing:
        (folder / name).write_text("{}", encoding="utf-8")
    stream = open_events(serve_preview(root))
    # 実行
    change(folder)
    events = stream.collect(CHANGED_WITHIN_SEC)
    # 検証
    assert "session" in [name for name, _data in events], events


def test_normal_when_transcript_written_after_stop(
    session_world: SessionWorld, open_events: Callable[[str], EventStream]
) -> None:
    """応答の終了の後に書き込まれた会話の記録を通知する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=WORKING_VIEW)
    pane.claude.send_hook("prompt-submit")
    pane.claude.append_transcript(assistant_row(100_000))
    stream = open_events(f"http://127.0.0.1:{session_world.port}/w/{pane.workspace_id}/")
    stream.collect(CHANGED_WITHIN_SEC)
    # 実行（応答の途中の行 → 応答の終了 → 最後の応答の行）
    pane.claude.append_transcript(assistant_row(200_000))
    responding = stream.collect(QUIET_SEC)
    pane.claude.show(IDLE_VIEW)
    pane.claude.send_hook(
        "stop", **NOTHING_WAITING, model="claude-opus-5-6", context_window={"context_window_size": 1_000_000}
    )
    stopped = stream.collect(QUIET_SEC)
    pane.claude.append_transcript(assistant_row(420_000))
    written = stream.collect(CHANGED_WITHIN_SEC)
    body = pane.info()
    # 検証
    assert "session" not in [name for name, _data in responding]
    assert "session" in [name for name, _data in stopped]
    assert "session" in [name for name, _data in written]
    assert body["context"] == {"used_tokens": 420_000, "max_tokens": 1_000_000, "used_percentage": 42}
    assert body["model"] == {"name": "claude-opus-5-6", "effort": "high"}


@dataclass(frozen=True)
class RuleFiles:
    """通知を確認する CLAUDE.md の配置。"""

    root: Path
    upper: Path
    shared: Path
    originals: tuple[Path, Path]
    accounts: tuple[Path, Path]
    server: HomeServer


def _rewrite_local(files: RuleFiles) -> None:
    """CLAUDE.local.md の中身を書き換える。"""
    write_file(files.root / LOCAL_RULE_FILE, CHANGED_BODY)


def _delete_local(files: RuleFiles) -> None:
    """CLAUDE.local.md を削除する。"""
    (files.root / LOCAL_RULE_FILE).unlink()


def _rewrite_original(files: RuleFiles) -> None:
    """原本 1 の中身を書き換える。"""
    write_file(files.originals[0], CHANGED_BODY)


def _switch_original(files: RuleFiles) -> None:
    """CLAUDE.md を、中身・大きさ・更新日時が原本 1 と同じ原本 2 を指すリンクに置き換える。"""
    shutil.copystat(*files.originals)
    link_file(files.root / "new-link", files.originals[1]).replace(files.root / WORKSPACE_RULE_FILE)


def _rewrite_upper(files: RuleFiles) -> None:
    """上のフォルダの CLAUDE.md の中身を書き換える。"""
    write_file(files.upper, CHANGED_BODY)


def _rewrite_shared(files: RuleFiles) -> None:
    """取り込むファイルの中身を書き換える（無ければ作成する）。"""
    write_file(files.shared, CHANGED_BODY)


def _delete_shared(files: RuleFiles) -> None:
    """取り込むファイルを削除する。"""
    files.shared.unlink()


def _create_upper_local(files: RuleFiles) -> None:
    """上のフォルダに CLAUDE.local.md を作成する。"""
    write_file(files.upper.with_name(LOCAL_RULE_FILE), CHANGED_BODY)


def _rewrite_account(files: RuleFiles) -> None:
    """アカウントの設定フォルダの CLAUDE.md の中身を書き換える。"""
    write_file(files.accounts[0] / "CLAUDE.md", CHANGED_BODY)


def _switch_account(files: RuleFiles) -> None:
    """セッションの記録の設定フォルダを、CLAUDE.md を持つ別のフォルダに変更する。"""
    files.server.record_config_dir(files.root, files.accounts[1])


def _leave_missing(_path: Path) -> None:
    """接続する前に、取り込むファイルを配置しない。"""


# 変更した後の本文
CHANGED_BODY = "- 書き換えた決まり\n"


@pytest.mark.parametrize(
    ("change", "place_shared", "changed_file", "content", "real_of", "shared_listed"),
    [
        pytest.param(_rewrite_local, write_file, "upper/ws/CLAUDE.local.md", CHANGED_BODY, None, True, id="local-rewritten"),
        pytest.param(_delete_local, write_file, "upper/ws/CLAUDE.local.md", None, None, True, id="local-deleted"),
        pytest.param(
            _rewrite_original, write_file, "upper/ws/CLAUDE.md", CHANGED_BODY, 0, True, id="original-rewritten"
        ),
        pytest.param(_switch_original, write_file, "upper/ws/CLAUDE.md", ORIGINAL_BODY, 1, True, id="link-switched"),
        pytest.param(_rewrite_upper, write_file, "upper/CLAUDE.md", CHANGED_BODY, None, False, id="ancestor-rewritten"),
        pytest.param(_rewrite_shared, write_file, "upper/shared.md", CHANGED_BODY, None, True, id="import-rewritten"),
        pytest.param(_delete_shared, write_file, "upper/CLAUDE.md", "@shared.md\n", None, False, id="import-deleted"),
        pytest.param(_rewrite_shared, _leave_missing, "upper/shared.md", CHANGED_BODY, None, True, id="import-created"),
        pytest.param(
            _create_upper_local, write_file, "upper/CLAUDE.local.md", CHANGED_BODY, None, True, id="ancestor-created"
        ),
        pytest.param(_rewrite_account, write_file, ".claude-sub/CLAUDE.md", CHANGED_BODY, None, True, id="user-rewritten"),
        pytest.param(_switch_account, write_file, ".claude-other/CLAUDE.md", "- 別の設定\n", None, True, id="user-switched"),
    ],
)
def test_normal_when_claude_md_changed(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    open_events: Callable[[str], EventStream],
    change: Callable[[RuleFiles], None],
    place_shared: Callable[[Path], object],
    changed_file: str,
    content: str | None,
    real_of: int | None,
    *,
    shared_listed: bool,
) -> None:
    """適用されている CLAUDE.md の中身・有無・リンクの向き先のどれが変わっても通知する（正常系）。"""
    # 準備
    home = home_server.home
    root = make_workspace(name="home/upper/ws")
    files = RuleFiles(
        root=root,
        upper=write_file(root.parent / "CLAUDE.md", "@shared.md\n"),
        shared=root.parent / "shared.md",
        originals=(link_original(root, tmp_path / "repository-1"), write_original(tmp_path / "repository-2")),
        accounts=(home / ".claude-sub", home / ".claude-other"),
        server=home_server,
    )
    write_file(root / LOCAL_RULE_FILE)
    place_shared(files.shared)
    write_file(files.accounts[0] / "CLAUDE.md")
    write_file(files.accounts[1] / "CLAUDE.md", "- 別の設定\n")
    home_server.record_config_dir(root, files.accounts[0])
    url = home_server.serve(root)
    stream = open_events(url)
    # 実行
    change(files)
    changed = stream.wait_for_changed(CHANGED_WITHIN_SEC)
    listed = list_files(url)
    # 検証
    assert changed is True
    file = file_at(listed, home / changed_file)
    reals = {None: None, 0: str(files.originals[0]), 1: str(files.originals[1])}
    assert file["real_path"] == reals[real_of]
    assert http_request(url, f"{CLAUDE_MD_PATH}/{file['id']}").json()["content"] == content
    # 取り込みの行かファイルが無くなると、一覧から除外される
    assert (str(files.shared) in [row["path"] for row in listed]) is shared_listed
