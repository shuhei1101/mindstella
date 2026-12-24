"""adopt（採用する案の切り替え）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list, as_str
from workspace_fixtures import RECORD_DIR

from .history_helpers import add_item, commit, read_changes, read_history, read_items
from .thread_helpers import OVER_LIMIT_COUNT, only_error, only_item, result_items

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import CallTool, LockDirs, MakeItem, MakeWorkspace, SnapshotTree


@pytest.fixture
def two_options() -> list[dict[str, object]]:
    """案 A（採用）と案 B を持つ検討事項の案を返却する。"""
    return [
        {"key": "A", "content": "種類ごとに分ける", "adopted": True},
        {"key": "B", "content": "1 つにまとめる", "adopted": False},
    ]


def test_normal(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    two_options: list[dict[str, object]],
) -> None:
    """案 A から案 B へ採用を切り替え、変更履歴を 1 回分積む（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(
        call_tool,
        root,
        "decisions",
        {
            "title": "D-1の題",
            "status": "決定済み",
            "answer": "案 A に決めた",
            "options": two_options,
        },
    )
    commit(call_tool, root, "足す")
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    # 検証
    assert only_item(result) == {
        "id": "D-1",
        "error": None,
        "adopted": "B",
        "previous": "A",
        "status": "決定済み",
        "previous_status": "決定済み",
        "user_choice": None,
    }
    adopted = as_dict(as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])[0])
    assert adopted["options"] == [
        {"key": "A", "content": "種類ごとに分ける", "adopted": False},
        {"key": "B", "content": "1 つにまとめる", "adopted": True},
    ]
    assert adopted["status"] == "決定済み"
    assert adopted["answer"] == "案 A に決めた"
    history = read_history(root)["D-1"]["history"]
    assert len(as_list(history)) == 1
    assert as_dict(as_dicts(history)[0]["before"])["options"] == two_options
    assert "status" not in as_dict(as_dicts(history)[0]["before"])
    assert as_dict(read_changes(root)["pending"])["changed"] == ["D-1"]


def test_normal_when_undecided_adopted(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """未決定と要見直しの検討事項の案を採用すると、どちらも決定済みになる（正常系）。"""
    # 準備
    option_a = {"key": "A", "content": "種類ごとに分ける"}
    option_b = {"key": "B", "content": "1 つにまとめる", "recommended": True}
    root = make_workspace(
        make_item("D-1", status="未決定", answer="仮の答え", options=[option_a, option_b]),
        make_item(
            "D-2",
            status="要見直し",
            options=[{**option_a, "adopted": True}, {**option_b, "adopted": False}],
        ),
    )
    commit(call_tool, root, "足す")
    # 実行
    first = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    second = call_tool("adopt", workspace=str(root), items=[{"id": "D-2", "key": "A"}])
    # 検証
    assert only_item(first) == {
        "id": "D-1",
        "error": None,
        "adopted": "B",
        "previous": None,
        "status": "決定済み",
        "previous_status": "未決定",
        "user_choice": None,
    }
    assert only_item(second) == {
        "id": "D-2",
        "error": None,
        "adopted": "A",
        "previous": "A",
        "status": "決定済み",
        "previous_status": "要見直し",
        "user_choice": None,
    }
    decided, reviewed = as_dicts(
        as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))["items"]
    )
    # 未決定だった D-1: 案 B だけが採用で、推奨のマーカーと回答は残り、変更履歴は状態と案の並びを持つ
    assert decided["status"] == "決定済み"
    assert decided["options"] == [
        {**option_a, "adopted": False},
        {**option_b, "adopted": True},
    ]
    assert decided["answer"] == "仮の答え"
    history = read_history(root)
    assert as_dicts(history["D-1"]["history"])[0]["before"] == {
        "status": "未決定",
        "options": [option_a, option_b],
    }
    # 要見直しだった D-2: 案 A が採用のまま、変更履歴は状態だけを持つ
    assert reviewed["status"] == "決定済み"
    assert [option.get("adopted") for option in as_dicts(reviewed["options"])] == [True, False]
    assert as_dicts(history["D-2"]["history"])[0]["before"] == {"status": "要見直し"}


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """config.yaml が無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    # 検証
    assert result.is_error is True
    assert str(root) in result.text


def test_error_when_id_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
) -> None:
    """存在しない検討事項は切り替えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-9", "key": "A"}])
    # 検証
    assert "D-9" in only_error(result)
    assert snapshot_tree(root) == before


def test_error_when_option_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    two_options: list[dict[str, object]],
) -> None:
    """検討事項が持たない記号は切り替えず、持っている記号を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=two_options))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "Z"}])
    # 検証
    error = only_error(result)
    assert "Z" in error
    assert "A" in error
    assert "B" in error
    assert snapshot_tree(root) == before


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    two_options: list[dict[str, object]],
) -> None:
    """手で崩した YAML が残っていると切り替えず、合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=two_options), make_item("D-2", status="完了"))
    before = snapshot_tree(root)
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    # 検証
    assert result.is_error is True
    assert "decisions.yaml: items[1].status:" in result.text
    assert snapshot_tree(root) == before


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    lock_dirs: LockDirs,
    two_options: list[dict[str, object]],
) -> None:
    """書き込めないワークスペースでは切り替えず、エラーの行を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=two_options))
    before = snapshot_tree(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert "Traceback" not in result.text
    assert snapshot_tree(root) == before


def test_normal_when_user_choice_cleared(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """利用者の選択を持つ検討事項の案を採用すると、選択を削除して片付けた選択を返却する（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "種類ごとに分ける"}, {"key": "B", "content": "1 つにまとめる"}]
    user_choice = {"key": "B", "at": "2026-11-01T00:00:00+00:00"}
    root = make_workspace(
        make_item("D-1", status="未決定", options=options, user_choice=user_choice)
    )
    commit(call_tool, root, "足す")
    # 実行
    result = call_tool("adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}])
    # 検証
    assert only_item(result)["adopted"] == "B"
    assert only_item(result)["user_choice"] == user_choice
    decided = as_dict(as_list(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])[0])
    assert decided["status"] == "決定済み"
    assert [option.get("adopted") for option in as_dicts(decided["options"])] == [False, True]
    assert "user_choice" not in decided
    assert as_dict(as_dicts(read_history(root)["D-1"]["history"])[0]["before"])["user_choice"] == user_choice
    check = call_tool("check", workspace=str(root))
    assert check.data is not None
    assert [row for row in as_dicts(check.data["problems"]) if row["kind"] == "schema"] == []


def test_normal_when_multiple_items(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool
) -> None:
    """複数の検討事項を 1 回で切り替え、案が無い件だけをエラーにする（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "種類ごとに分ける"}, {"key": "B", "content": "1 つにまとめる"}]
    root = make_workspace(
        make_item("D-1", status="未決定", options=options),
        make_item("D-2", status="未決定", options=options),
        make_item("D-3", status="未決定", options=options),
    )
    commit(call_tool, root, "足す")
    untouched = read_items(root, "decisions.yaml")[1]
    # 実行
    result = call_tool(
        "adopt",
        workspace=str(root),
        items=[{"id": "D-1", "key": "A"}, {"id": "D-2", "key": "Z"}, {"id": "D-3", "key": "B"}],
    )
    # 検証
    items = result_items(result)
    assert [item["id"] for item in items] == ["D-1", "D-2", "D-3"]
    assert (items[0]["error"], items[2]["error"]) == (None, None)
    error = as_str(items[1]["error"])
    assert "Z" in error
    assert "A" in error
    assert "B" in error
    first, second, third = read_items(root, "decisions.yaml")
    assert (first["status"], third["status"]) == ("決定済み", "決定済み")
    assert [option.get("adopted") for option in as_dicts(first["options"])] == [True, False]
    assert [option.get("adopted") for option in as_dicts(third["options"])] == [False, True]
    assert second == untouched
    history = read_history(root)
    assert len(as_list(history["D-1"]["history"])) == 1
    assert len(as_list(history["D-3"]["history"])) == 1
    assert as_dict(read_changes(root)["pending"])["changed"] == ["D-1", "D-3"]


def test_error_when_too_many_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    snapshot_tree: SnapshotTree,
    two_options: list[dict[str, object]],
) -> None:
    """101 件を指定すると、何も書き込まずにエラーで終わる（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=two_options))
    before = snapshot_tree(root)
    # 実行
    result = call_tool(
        "adopt", workspace=str(root), items=[{"id": "D-1", "key": "B"}] * OVER_LIMIT_COUNT
    )
    # 検証
    assert result.is_error is True
    assert "エラー: 引数の誤り: items:" in result.text
    assert "100" in result.text
    assert snapshot_tree(root) == before
