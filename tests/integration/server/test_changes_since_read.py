"""changes_since_read（前回読んだ時点からの変更）の結合テスト。"""

from __future__ import annotations

import json
import os
import stat
import time
from typing import TYPE_CHECKING

import yaml

from json_values import as_dict, as_dicts, as_list
from workspace_fixtures import RECORD_DIR, STATE_SESSION_PATH, McpServer, workspace_id_of

from .history_helpers import (
    OPTIONS,
    add_item,
    read_changes,
    remove_item,
    update_item,
    write_settings,
)

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        LockDirs,
        MakeItem,
        MakeWorkspace,
        SnapshotTree,
        StartServer,
    )

# 3 行の本文（2 行目だけを書き換える）
BODY = "1 行目\n2 行目\n3 行目\n"
REWRITTEN_BODY = "1 行目\n書き換えた 2 行目\n3 行目\n"


def _state_dir(server: McpServer, root: Path) -> Path:
    """状態のフォルダの、ワークスペースのフォルダ。"""
    assert server.state_home is not None
    return server.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root))


def _read_seq(server: McpServer, root: Path) -> int | None:
    """状態のフォルダの `read_point.json` の `read_seq`（無ければ None）。"""
    path = _state_dir(server, root) / "read_point.json"
    return json.loads(path.read_text(encoding="utf-8"))["read_seq"] if path.is_file() else None


def test_normal(
    make_workspace: MakeWorkspace, call_tool: CallTool, snapshot_tree: SnapshotTree, mcp_server: McpServer
) -> None:
    """読み込んだ時点より後の追加と変更を、読み込んだ時点の値つきで返却し、読み込んだ時点を進める（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(
        call_tool,
        root,
        "decisions",
        {"title": "問い A", "status": "未決定", "options": OPTIONS, "body_markdown": BODY},
    )
    first = call_tool("changes_since_read", workspace=str(root))
    assert first.is_error is False
    update_item(call_tool, root, "D-1", {"title": "問い B"})
    update_item(call_tool, root, "D-1", {"title": "問い C", "body_markdown": REWRITTEN_BODY})
    add_item(call_tool, root, "tasks", {"title": "調べる", "task_type": "調査", "status": "未着手"})
    before = snapshot_tree(root)
    # 実行
    result = call_tool("changes_since_read", workspace=str(root))
    again = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["had_read_point"] is True
    assert result.data["added"] == [
        {"id": "T-1", "kind": "tasks", "title": "調べる", "updated_by": "ai"}
    ]
    assert len(as_list(result.data["changed"])) == 1
    changed = as_dict(as_list(result.data["changed"])[0])
    assert changed["id"] == "D-1"
    assert changed["before"] == {"title": "問い A"}
    # 読み込んだ後の 2 回の書き換えは AI がした
    assert changed["updated_by"] == "ai"
    assert changed["by"] == ["ai"]
    # 本文は変えた 2 行目だけの差分で、1 行目・3 行目を含まない
    assert changed["body_diff"] == [{"line": 2, "now": ["書き換えた 2 行目"], "before": ["2 行目"]}]
    # 読み込んだ後、状態のフォルダの読み込んだ時点が last_seq と同じ
    assert _read_seq(mcp_server, root) == read_changes(root)["last_seq"] == result.data["until_seq"]
    # 2 回目は空
    assert again.data is not None
    assert again.data["added"] == []
    assert again.data["changed"] == []
    # 項目の YAML と本文は書き換えない
    after = snapshot_tree(root)
    assert {name: text for name, text in after.items() if name != ".mindstella/changes.yaml"} == {
        name: text for name, text in before.items() if name != ".mindstella/changes.yaml"
    }


def test_normal_when_no_read_point(
    make_workspace: MakeWorkspace, call_tool: CallTool, mcp_server: McpServer
) -> None:
    """読み込んだ時点が無ければ差分を返却せず、今の last_seq を記録する（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", {"title": "問い", "status": "未決定", "options": OPTIONS})
    update_item(call_tool, root, "D-1", {"answer": "答え"})
    # 実行
    result = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["had_read_point"] is False
    assert result.data["read_seq"] is None
    assert result.data["added"] == []
    assert result.data["changed"] == []
    assert _read_seq(mcp_server, root) == read_changes(root)["last_seq"]


def test_normal_when_history_limit_zero(make_workspace: MakeWorkspace, call_tool: CallTool) -> None:
    """変更履歴が無いときは、変えた項目を ID だけで返却する（正常系）。"""
    # 準備
    root = make_workspace()
    write_settings(root, history_limit=0)
    add_item(call_tool, root, "decisions", {"title": "問い", "status": "未決定", "options": OPTIONS})
    call_tool("changes_since_read", workspace=str(root))
    update_item(call_tool, root, "D-1", {"answer": "答え"})
    add_item(call_tool, root, "tasks", {"title": "調べる", "task_type": "調査", "status": "未着手"})
    # 実行
    result = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert [entry["id"] for entry in as_dicts(result.data["added"])] == ["T-1"]
    assert len(as_list(result.data["changed"])) == 1
    changed = as_dict(as_list(result.data["changed"])[0])
    assert changed["id"] == "D-1"
    assert changed["before"] is None
    assert changed["body_diff"] is None


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is True
    assert str(root) in result.text
    assert not (root / RECORD_DIR / "changes.yaml").exists()


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
    mcp_server: McpServer,
) -> None:
    """読み込んだ時点を書き込めないときは書き換えず、次に呼んだときに同じ変更を返却する（異常系）。"""
    # 準備
    root = make_workspace()
    call_tool("changes_since_read", workspace=str(root))
    add_item(call_tool, root, "decisions", {"title": "問い", "status": "未決定", "options": OPTIONS})
    read_before = _read_seq(mcp_server, root)
    before = snapshot_tree(root)
    state = _state_dir(mcp_server, root)
    lock_dirs(state)
    # 実行
    failed = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert failed.is_error is True
    assert failed.text.startswith("エラー: ")
    assert "Traceback" not in failed.text
    assert snapshot_tree(root) == before
    # 権限を戻して呼び直すと、同じ変更が返る
    state.chmod(stat.S_IRWXU)
    assert _read_seq(mcp_server, root) == read_before
    retry = call_tool("changes_since_read", workspace=str(root))
    assert retry.is_error is False
    assert retry.data is not None
    assert [entry["id"] for entry in as_dicts(retry.data["added"])] == ["D-1"]


def test_normal_when_item_removed(
    make_workspace: MakeWorkspace, call_tool: CallTool, mcp_server: McpServer
) -> None:
    """読み込んだ時点に有って後で削除した項目だけを、削除した項目として返却する（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "notes", {"title": "メモ", "content": "中身"})
    add_item(call_tool, root, "notes", {"title": "重複したメモ", "content": "中身"})
    first = call_tool("changes_since_read", workspace=str(root))
    assert first.is_error is False
    remove_item(call_tool, root, "N-2")
    add_item(call_tool, root, "notes", {"title": "読んだ後に足すメモ", "content": "中身"})
    remove_item(call_tool, root, "N-3")
    # 実行
    result = call_tool("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert result.data["removed"] == [{"id": "N-2", "kind": "notes", "title": "重複したメモ"}]
    # 読み込んだ後に追加して削除した N-3 は、どこにも出ない
    returned = [
        entry["id"]
        for key in ("added", "changed", "removed")
        for entry in as_dicts(result.data[key])
    ]
    assert "N-3" not in returned
    assert _read_seq(mcp_server, root) == read_changes(root)["last_seq"]


# 外部の変更を自動で commit するまでの秒数を縮める環境変数と、テストで引き渡す秒数
EXTERNAL_DELAY_ENV = "MINDSTELLA_EXTERNAL_COMMIT_DELAY_SEC"
EXTERNAL_DELAY_SEC = 1

# 外部の変更のまとまりができるのを待つ上限秒数と、確認する間隔
EXTERNAL_WAIT_SEC = 10
EXTERNAL_POLL_SEC = 0.05


def test_normal_when_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """MindStella のセッションの応答の途中でない間の変更を、外部の変更として返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="読んだ答え"))
    server = start_server(extra_env={EXTERNAL_DELAY_ENV: str(EXTERNAL_DELAY_SEC)})
    assert server.call("preview_url", workspace=str(root)).is_error is False
    assert server.call("changes_since_read", workspace=str(root)).is_error is False
    path = root / RECORD_DIR / "decisions.yaml"
    temporary = path.with_name(".decisions.yaml.tmp")
    temporary.write_text(
        yaml.safe_dump({"items": [make_item("D-1", answer="直した答え")]}, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    os.replace(temporary, path)
    deadline = time.monotonic() + EXTERNAL_WAIT_SEC
    changes_file = root / RECORD_DIR / "changes.yaml"
    while not (changes_file.is_file() and read_changes(root).get("sets")):
        assert time.monotonic() < deadline, "外部の変更のまとまりができません"
        time.sleep(EXTERNAL_POLL_SEC)
    # 実行
    result = server.call("changes_since_read", workspace=str(root))
    # 検証
    assert result.is_error is False
    assert result.data is not None
    assert len(as_list(result.data["changed"])) == 1
    changed = as_dict(as_list(result.data["changed"])[0])
    assert (changed["id"], changed["before"]) == ("D-1", {"answer": "読んだ答え"})
    assert (changed["updated_by"], changed["by"]) == ("external", ["external"])
