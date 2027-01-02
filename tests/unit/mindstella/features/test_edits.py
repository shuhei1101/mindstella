"""edits.py（保存待ちの編集の読み書き・取り消し・まとめて保存）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

import payload_helpers
from claude_md_helpers import Finder
from json_values import as_dict, as_dicts, as_list
from mindstella.features import edits
from mindstella.features.change_detection.change_detection import accept_written, record_prior
from mindstella.server import wiring
from mindstella.shared.errors import (
    EditConflictError,
    EditInvalidError,
    EditNotFoundError,
    EditsBlockedError,
    SchemaMismatchError,
)
from record_helpers import ai_update
from workspace_fixtures import DEFAULT_TIMESTAMP, RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import (
        MakeEdit,
        MakeItem,
        MakeWorkspace,
        SnapshotTree,
        StartDetector,
        WriteEdits,
    )

# now の代わりに返却する日時
FIXED_NOW = "2026-10-21T05:02:00+00:00"


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


def _read_edits(root: Path) -> dict[str, object]:
    """ワークスペースの edits.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "edits.yaml").read_text(encoding="utf-8"))))


def _read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """ワークスペースの YAML を読み込んで、項目の並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _read_history(root: Path) -> dict[str, object]:
    """ワークスペースの項目の履歴（history.yaml）の行を読み込む。"""
    data = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))))
    return as_dict(data["items"])


def _read_changes(root: Path) -> dict[str, object]:
    """ワークスペースの書き換えのまとまり（changes.yaml）を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8"))))


def _find(items: list[dict[str, object]], item_id: str) -> dict[str, object]:
    """項目の並びから、ID の項目を返却する。"""
    return next(item for item in items if item["id"] == item_id)


def _no_rewrite(root: Path) -> None:
    """保存待ちを溜めた後に、ワークスペースを書き換えない。"""


def _rewrite_title_of_d1(root: Path) -> None:
    """保存待ちを溜めた後に、MCP のツールの書き込みで D-1 のタイトルを書き換える。"""
    ai_update(root, "D-1", {"title": "AI が書き換えた題"}, now=_fixed_now)


def _with_settings(settings: dict[str, object], **overrides: object) -> dict[str, object]:
    """設定に、引き渡したキーを重ねた設定を返却する。"""
    return {**settings, **overrides}


def test_load_edits(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """連番の順に読み込む（正常系）。"""
    # 準備
    root = make_workspace()
    write_edits(root, make_edit("E-3"), make_edit("E-1"), seq=3, new_seq=1)
    # 実行
    loaded = edits.load_edits(root)
    # 検証
    assert loaded.seq == 3
    assert loaded.new_seq == 1
    assert [edit.id for edit in loaded.items] == ["E-1", "E-3"]


def test_load_edits_when_missing(make_workspace: MakeWorkspace) -> None:
    """ファイルが無ければ空（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    loaded = edits.load_edits(root)
    # 検証
    assert loaded == edits.EditFile(seq=0, new_seq=0, items=[])


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("items: [\n", id="broken_yaml"),
        pytest.param(
            "seq: 1\nnew_seq: 0\nitems:\n"
            "  - {id: E-1, target: D-1, op: rename, key: answer, value: a, before: null,"
            " base: '2026-10-01T00:00:00+00:00', created: '2026-10-01T00:00:00+00:00'}\n",
            id="unknown_op",
        ),
    ],
)
def test_load_edits_when_invalid(make_workspace: MakeWorkspace, text: str) -> None:
    """読み込めない・合わないファイルは読み込まない（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"edits.yaml": text})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as raised:
        edits.load_edits(root)
    assert raised.value.lines
    assert all(line.startswith("edits.yaml: ") for line in raised.value.lines)


def test_list_edits(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """記録のキーを除いて溜めた順に返却する（正常系）。"""
    # 準備
    root = make_workspace()
    write_edits(
        root,
        make_edit("E-1"),
        make_edit(
            "E-2",
            target="settings",
            op="setting",
            key="summary",
            value="新しい題名",
            before="前の題名",
            base=None,
        ),
    )
    # 実行
    listed = edits.list_edits(root)
    # 検証
    items = payload_helpers.rows(listed["items"])
    assert [item["id"] for item in items] == ["E-1", "E-2"]
    assert all("base" not in item for item in items)
    assert listed["count"] == 2


def test_add_edit(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """新規に溜め、元の値と更新日時を記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", updated=DEFAULT_TIMESTAMP))
    data = {"op": "set", "target": "D-1", "key": "answer", "value": "案 A"}
    # 実行
    body, created = edits.add_edit(root, data, now=_fixed_now)
    # 検証
    assert (body, created) == ({"id": "E-1", "target": "D-1", "count": 1}, True)
    saved = _read_edits(root)
    assert saved["seq"] == 1
    assert as_dicts(saved["items"])[0]["before"] is None
    assert as_dicts(saved["items"])[0]["base"] == DEFAULT_TIMESTAMP
    assert as_dicts(saved["items"])[0]["created"] == FIXED_NOW


def test_add_edit_when_same_key(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """同じ項目の同じキーは書き換え、ID と記録を変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1", value="案 A"))
    data = {"op": "set", "target": "D-1", "key": "answer", "value": "案 B"}
    # 実行
    body, created = edits.add_edit(root, data, now=_fixed_now)
    # 検証
    assert (body, created) == ({"id": "E-1", "target": "D-1", "count": 1}, False)
    saved = _read_edits(root)
    assert saved["seq"] == 1
    assert saved["items"] == [make_edit("E-1", value="案 B")]


def test_add_edit_when_reverted(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """元の値に戻すと除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1", status="未着手"))
    write_edits(
        root,
        make_edit("E-1", target="T-1", key="status", value="中止", before="未着手"),
    )
    data = {"op": "set", "target": "T-1", "key": "status", "value": "未着手"}
    # 実行
    body, created = edits.add_edit(root, data, now=_fixed_now)
    # 検証
    assert (body, created) == ({"id": None, "target": "T-1", "count": 0}, False)
    saved = _read_edits(root)
    assert saved["items"] == []
    assert saved["seq"] == 1


def test_add_edit_when_item_add(make_workspace: MakeWorkspace) -> None:
    """追加する項目に仮の ID を振り、続くキーは同じ編集の値を書き換える（正常系）。"""
    # 準備
    root = make_workspace()
    first = {"op": "item-add", "key": "tasks", "value": {"title": "画面を作る", "status": "未着手"}}
    # 実行
    first_result = edits.add_edit(root, first, now=_fixed_now)
    second = {
        "op": "item-add",
        "target": "new-1",
        "key": "tasks",
        "value": {"title": "画面を作る", "status": "進行中"},
    }
    second_result = edits.add_edit(root, second, now=_fixed_now)
    # 検証
    assert first_result == ({"id": "E-1", "target": "new-1", "count": 1}, True)
    assert second_result == ({"id": "E-1", "target": "new-1", "count": 1}, False)
    saved = _read_edits(root)
    assert saved["new_seq"] == 1
    assert as_dict(as_dicts(saved["items"])[0]["value"])["status"] == "進行中"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"op": "rename"}, id="unknown_op"),
        pytest.param(
            {"op": "set", "target": "D-1", "key": "updated_by", "value": "user"},
            id="uneditable_key",
        ),
        pytest.param(
            {"op": "set", "target": "D-1", "key": "title", "value": "  "}, id="blank_title"
        ),
    ],
)
def test_add_edit_when_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    data: dict[str, object],
) -> None:
    """構造の合わない編集は何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditInvalidError):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("data", "missing"),
    [
        pytest.param(
            {"op": "set", "target": "D-99", "key": "answer", "value": "a"}, "D-99", id="item"
        ),
        pytest.param(
            {"op": "option-edit", "target": "D-1", "key": "Z", "value": {"content": "案 Z"}},
            "Z",
            id="option",
        ),
        pytest.param(
            {"op": "item-add", "target": "new-5", "key": "tasks", "value": {"title": "t"}},
            "new-5",
            id="temporary_id",
        ),
    ],
)
def test_add_edit_when_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    data: dict[str, object],
    missing: str,
) -> None:
    """無い項目・案には溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditNotFoundError, match=missing):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(
            {"op": "option-add", "target": "D-1", "key": "A", "value": {"content": "重なる案"}},
            id="option_symbol_exists",
        ),
        pytest.param(
            {"op": "set", "target": "N-1", "key": "title", "value": "新しい題"},
            id="edit_of_removing_item",
        ),
    ],
)
def test_add_edit_when_conflict(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    snapshot_tree: SnapshotTree,
    data: dict[str, object],
) -> None:
    """既にある案の記号・削除を溜めた項目への編集は溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("N-1"))
    write_edits(root, make_edit("E-1", target="N-1", op="item-remove", key=None, value=None))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditConflictError):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


def test_add_edit_when_item_add_with_options(make_workspace: MakeWorkspace) -> None:
    """追加する検討事項の案を `value` の `options` で溜める（正常系）。"""
    # 準備
    root = make_workspace()
    data = {
        "op": "item-add",
        "key": "decisions",
        "value": {
            "title": "保存の単位",
            "status": "決定済み",
            "options": [
                {"key": "A", "content": "項目ごと"},
                {"key": "B", "content": "まとめて", "adopted": True},
            ],
        },
    }
    # 実行
    body, created = edits.add_edit(root, data, now=_fixed_now)
    # 検証
    assert (body, created) == ({"id": "E-1", "target": "new-1", "count": 1}, True)
    saved = as_dict(as_list(_read_edits(root)["items"])[0])
    assert saved["id"] == "E-1"
    assert as_dict(saved["value"])["options"] == [
        {"key": "A", "content": "項目ごと"},
        {"key": "B", "content": "まとめて", "adopted": True},
    ]
    assert "A" not in as_dict(saved["value"])
    assert "B" not in as_dict(saved["value"])


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(
            {
                "op": "item-add",
                "key": "decisions",
                "value": {
                    "title": "保存の単位",
                    "status": "未決定",
                    "options": [
                        {"key": "A", "content": "項目ごと"},
                        {"key": "A", "content": "まとめて"},
                    ],
                },
            },
            id="duplicate_symbol",
        ),
        pytest.param(
            {
                "op": "item-add",
                "key": "decisions",
                "value": {"title": "保存の単位", "status": "未決定", "options": [{"key": "A"}]},
            },
            id="content_missing",
        ),
        pytest.param(
            {
                "op": "item-add",
                "key": "tasks",
                "value": {
                    "title": "画面を作る",
                    "status": "未着手",
                    "options": [{"key": "A", "content": "項目ごと"}],
                },
            },
            id="kind_without_options",
        ),
        pytest.param(
            {
                "op": "set",
                "target": "D-1",
                "key": "options",
                "value": [{"key": "A", "content": "項目ごと"}],
            },
            id="set_options",
        ),
    ],
)
def test_add_edit_when_item_add_options_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    data: dict[str, object],
) -> None:
    """追加する項目の案が合わないときは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditInvalidError, match="options"):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


def test_add_edit_when_tags(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """主題を持つタグの並びを溜める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", tags=[{"name": "画面"}]))
    value = [{"name": "画面", "main": True}, {"name": "データ"}]
    data = {"op": "set", "target": "D-1", "key": "tags", "value": value}
    # 実行
    body, created = edits.add_edit(root, data, now=_fixed_now)
    # 検証
    assert (body, created) == ({"id": "E-1", "target": "D-1", "count": 1}, True)
    saved = _read_edits(root)
    assert as_dicts(saved["items"])[0]["before"] == [{"name": "画面"}]
    assert as_dicts(saved["items"])[0]["value"] == value


@pytest.mark.parametrize(
    ("data", "pattern"),
    [
        pytest.param(
            {
                "op": "set",
                "target": "D-1",
                "key": "tags",
                "value": [{"name": "API"}, {"name": "ａｐｉ"}],
            },
            r"tags.*ａｐｉ",
            id="duplicated",
        ),
        pytest.param(
            {"op": "set", "target": "D-1", "key": "tags", "value": ["画面"]},
            "tags",
            id="string_tag",
        ),
        pytest.param(
            {
                "op": "item-add",
                "key": "tasks",
                "value": {
                    "title": "t",
                    "status": "未着手",
                    "tags": [{"name": "画面"}, {"name": "画面"}],
                },
            },
            r"tags.*画面",
            id="item_add_duplicated",
        ),
    ],
)
def test_add_edit_when_tags_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    data: dict[str, object],
    pattern: str,
) -> None:
    """重なるタグ・文字列のタグは溜めない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditInvalidError, match=pattern):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


def test_delete_edit(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """1 件を除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("T-1"))
    write_edits(
        root,
        make_edit("E-1"),
        make_edit("E-2", target="T-1", key="status", value="中止", before="未着手"),
    )
    # 実行
    result = edits.delete_edit(root, "E-2")
    # 検証
    assert result == {"removed": ["E-2"], "count": 1}
    saved = _read_edits(root)
    assert [item["id"] for item in as_dicts(saved["items"])] == ["E-1"]
    assert saved["seq"] == 2


def test_delete_edit_when_option_add(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """追加した案の取り消しはその採用も除外する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(
        root,
        make_edit("E-1", op="option-add", key="C", value={"content": "案 C"}),
        make_edit("E-2", op="adopt", key="C", value="C", before="A"),
    )
    # 実行
    result = edits.delete_edit(root, "E-1")
    # 検証
    assert result == {"removed": ["E-1", "E-2"], "count": 0}
    assert _read_edits(root)["items"] == []


def test_delete_edit_when_missing(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    snapshot_tree: SnapshotTree,
) -> None:
    """無い ID は何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1"))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditNotFoundError, match="E-9"):
        edits.delete_edit(root, "E-9")
    assert snapshot_tree(root) == before


def test_save_edits(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    valid_settings: dict[str, object],
) -> None:
    """キー・案・採用を適用し、編集した人を利用者にして 1 つのまとまりにする（まだ使用されていないタグも書き込む）（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            status="未決定",
            tags=[{"name": "画面"}],
            options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        ),
        settings=valid_settings,
    )
    write_edits(
        root,
        make_edit("E-1", value="案 C にする"),
        make_edit(
            "E-2",
            key="tags",
            value=[{"name": "画面"}, {"name": "記録の形"}],
            before=[{"name": "画面"}],
        ),
        make_edit("E-3", op="option-add", key="C", value={"content": "案 C"}, before=None),
        make_edit("E-4", op="adopt", key="C", value="C"),
    )
    # 実行
    result = edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["set"] == "V-1"
    assert result["changed"] == ["D-1"]
    decision = _find(_read_items(root, "decisions.yaml"), "D-1")
    assert decision["answer"] == "案 C にする"
    assert decision["tags"] == [{"name": "画面"}, {"name": "記録の形"}]
    assert [option["key"] for option in as_dicts(decision["options"])] == ["A", "B", "C"]
    assert [option["key"] for option in as_dicts(decision["options"]) if option.get("adopted")] == ["C"]
    row = as_dict(_read_history(root)["D-1"])
    assert row["updated_by"] == "user"
    assert len(as_list(row["history"])) == 1
    assert as_dicts(row["history"])[0]["by"] == "user"
    changes = _read_changes(root)
    assert as_dicts(changes["sets"])[0]["summary"] == "画面からの編集"
    assert as_dict(changes["pending"])["added"] == []
    assert as_dict(changes["pending"])["changed"] == []
    assert _read_edits(root)["items"] == []


def test_save_edits_when_add_remove_settings(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    valid_settings: dict[str, object],
) -> None:
    """設定 → 追加 → 削除の順に適用し、仮の ID を振った ID に置き換える（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1"),
        make_item("N-1"),
        settings={**valid_settings, "summary": "話し合い"},
    )
    task = {"task_type": "作業", "status": "未着手"}
    write_edits(
        root,
        make_edit(
            "E-1",
            target="new-1",
            op="item-add",
            key="tasks",
            value={
                "title": "画面を作る",
                **task,
                "related": [{"to": "new-2", "type": "depends_on"}],
            },
            base=None,
        ),
        make_edit(
            "E-2",
            target="new-2",
            op="item-add",
            key="tasks",
            value={"title": "部品を作る", **task},
            base=None,
        ),
        make_edit("E-3", target="N-1", op="item-remove", key=None, value=None),
        make_edit(
            "E-4",
            target="settings",
            op="setting",
            key="summary",
            value="画面の編集",
            before="話し合い",
            base=None,
        ),
    )
    # 実行
    result = edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["added"] == [{"temp": "new-1", "id": "T-2"}, {"temp": "new-2", "id": "T-3"}]
    assert result["removed"] == ["N-1"]
    assert result["settings"] == ["summary"]
    added = _find(_read_items(root, "tasks.yaml"), "T-2")
    assert added["related"] == [{"to": "T-3", "type": "depends_on"}]
    assert as_dict(_read_history(root)["T-2"])["updated_by"] == "user"


def test_save_edits_when_item_add_with_options(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """案を持つ追加する検討事項を、案ごと書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(
        root,
        make_edit(
            "E-1",
            target="new-1",
            op="item-add",
            key="decisions",
            value={
                "title": "保存の単位",
                "status": "決定済み",
                "options": [
                    {"key": "A", "content": "項目ごと"},
                    {"key": "B", "content": "まとめて", "adopted": True},
                ],
            },
            base=None,
        ),
    )
    # 実行
    result = edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["added"] == [{"temp": "new-1", "id": "D-2"}]
    added = _find(_read_items(root, "decisions.yaml"), "D-2")
    assert [option["key"] for option in as_dicts(added["options"])] == ["A", "B"]
    assert [option["key"] for option in as_dicts(added["options"]) if option.get("adopted")] == ["B"]
    assert added["status"] == "決定済み"
    assert as_dict(_read_history(root)["D-2"])["updated_by"] == "user"
    assert _read_edits(root)["items"] == []


def test_save_edits_when_ai_pending(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """まだまとめていない AI の書き換えを先に別のまとまりにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("T-1"))
    ai_update(root, "T-1", {"status": "進行中"}, now=_fixed_now)
    write_edits(root, make_edit("E-1", value="答え"))
    # 実行
    result = edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["set"] == "V-2"
    changes = _read_changes(root)
    assert [(entry["id"], entry["summary"], entry["changed"]) for entry in as_dicts(changes["sets"])] == [
        ("V-2", "画面からの編集", ["D-1"]),
        ("V-1", "まとめる前の AI の書き換え", ["T-1"]),
    ]
    assert as_dict(changes["pending"])["changed"] == []
    assert as_dicts(as_dict(_read_history(root)["T-1"])["history"])[0]["by"] == "ai"


def test_save_edits_drops_edits_of_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
) -> None:
    """削除する項目へのほかの編集は捨てる（正常系）。"""
    # 準備
    root = make_workspace(make_item("N-1"))
    write_edits(
        root,
        make_edit("E-1", target="N-1", key="title", value="新しい題"),
        make_edit("E-2", target="N-1", op="item-remove", key=None, value=None),
    )
    # 実行
    result = edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["removed"] == ["N-1"]
    assert result["changed"] == []


@pytest.mark.parametrize(
    ("rewrite", "items", "settings_overrides", "staged", "expected_blocked", "detail_part"),
    [
        pytest.param(
            _rewrite_title_of_d1,
            [("D-1", dict[str, object]())],
            {},
            [("E-1", dict[str, object]())],
            [("E-1", "changed", list[str]())],
            "",
            id="changed",
        ),
        pytest.param(
            _no_rewrite,
            [("D-1", dict[str, object]()), ("D-2", {"related": [{"to": "D-1", "type": "depends_on"}]})],
            {},
            [("E-1", {"op": "item-remove", "key": None, "value": None})],
            [("E-1", "referenced", ["D-2"])],
            "",
            id="referenced",
        ),
        pytest.param(
            _no_rewrite,
            [("D-1", dict[str, object]())],
            {},
            [("E-1", {"key": "related", "value": [{"to": "D-99", "type": "depends_on"}]})],
            [("E-1", "invalid", list[str]())],
            "D-99",
            id="invalid_reference",
        ),
        pytest.param(
            _no_rewrite,
            [("D-1", dict[str, object]())],
            {},
            [
                (
                    "E-1",
                    {
                        "target": "settings",
                        "op": "setting",
                        "key": "history_limit",
                        "value": -1,
                        "before": None,
                        "base": None,
                    },
                )
            ],
            [("E-1", "invalid", list[str]())],
            "",
            id="invalid_history_limit",
        ),
    ],
)
def test_save_edits_when_blocked(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    snapshot_tree: SnapshotTree,
    valid_settings: dict[str, object],
    rewrite: Callable[[Path], None],
    items: list[tuple[str, dict[str, object]]],
    settings_overrides: dict[str, object],
    staged: list[tuple[str, dict[str, object]]],
    expected_blocked: list[tuple[str, str, list[str]]],
    detail_part: str,
) -> None:
    """書き込めない編集を全て集め、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(
        *(make_item(item_id, **overrides) for item_id, overrides in items),
        settings=_with_settings(valid_settings, **settings_overrides),
    )
    write_edits(root, *(make_edit(edit_id, **overrides) for edit_id, overrides in staged))
    rewrite(root)
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditsBlockedError) as raised:
        edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    blocked = [(entry.id, entry.reason, entry.refs) for entry in raised.value.blocked]
    assert blocked == expected_blocked
    assert detail_part in raised.value.blocked[0].detail
    assert snapshot_tree(root) == before


def test_save_edits_when_empty(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """保存待ちが空なら何もしない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ai_update(root, "D-1", {"answer": "a"}, now=_fixed_now)
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditInvalidError):
        edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("edit", "expected_choice", "expected_status"),
    [
        pytest.param(
            {"op": "option-remove", "key": "B", "value": None, "before": {"key": "B", "content": "案 B"}},
            None,
            "未決定",
            id="chosen_option_removed",
        ),
        pytest.param(
            {"op": "adopt", "key": "A", "value": "A", "before": None},
            None,
            "決定済み",
            id="adopted",
        ),
        pytest.param(
            {"op": "option-remove", "key": "C", "value": None, "before": {"key": "C", "content": "案 C"}},
            "B",
            "未決定",
            id="other_option_removed",
        ),
    ],
)
def test_save_edits_when_user_choice(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    edit: dict[str, object],
    expected_choice: str | None,
    expected_status: str,
) -> None:
    """利用者が選んだ案の削除と採用で利用者の選択を削除する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            status="未決定",
            options=[
                {"key": "A", "content": "案 A"},
                {"key": "B", "content": "案 B"},
                {"key": "C", "content": "案 C"},
            ],
            user_choice={"key": "B", "at": DEFAULT_TIMESTAMP},
        )
    )
    write_edits(root, make_edit("E-1", **edit))
    # 実行（EditsBlockedError にならない）
    edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    decision = _find(_read_items(root, "decisions.yaml"), "D-1")
    assert as_dict(decision.get("user_choice", {})).get("key") == expected_choice
    assert ("user_choice" in decision) == (expected_choice is not None)
    assert decision["status"] == expected_status


# CLAUDE.md の本文。R1・R2・R3 は表の行
RULE_R1 = "# ローカルルール\n\n| 対象 | 決まり | 出典 |\n| --- | --- | --- |\n| 検討事項 | 案は 3 つまで | D-1 |\n"
RULE_R1_R2 = RULE_R1 + "| タスク | 完了の前に結果を記載する | D-2 |\n"
RULE_R1_R3 = RULE_R1 + "| 資料 | 出典の URL を添える | D-3 |\n"


def _edit_claude_md(target: str, value: object = RULE_R1_R2) -> dict[str, object]:
    """CLAUDE.md の本文全体を書き換える編集の本文。"""
    return {"op": "set", "target": target, "key": "body", "value": value}


def _ancestor_file(root: Path, body: str = RULE_R1) -> tuple[str, Path]:
    """ワークスペースの外部のフォルダに CLAUDE.md を作り、向け先とパスを返却する。"""
    path = root.parent / f"{root.name}-up" / "CLAUDE.md"
    path.parent.mkdir()
    path.write_text(body, encoding="utf-8")
    return f"claude-md:{path}", path


def _link_original(root: Path, body: str = RULE_R1) -> Path:
    """直下の CLAUDE.md を、ワークスペースの外部の原本へのリンクにして、原本のパスを返却する。"""
    original = root.parent / f"{root.name}-original.md"
    original.write_text(body, encoding="utf-8")
    (root / "CLAUDE.md").symlink_to(original)
    return original


def _local_edit_target(root: Path) -> tuple[str, Path, str | None]:
    """本文を持つ CLAUDE.local.md。"""
    (root / "CLAUDE.local.md").write_text(RULE_R1, encoding="utf-8")
    return "local-rule", root / "CLAUDE.local.md", RULE_R1


def _workspace_edit_target(root: Path) -> tuple[str, Path, str | None]:
    """原本へのリンクの CLAUDE.md。"""
    _link_original(root)
    return "workspace-rule", root / "CLAUDE.md", RULE_R1


def _ancestor_edit_target(root: Path) -> tuple[str, Path, str | None]:
    """上のフォルダの CLAUDE.md。"""
    target, path = _ancestor_file(root)
    return target, path, RULE_R1


def _missing_edit_target(root: Path) -> tuple[str, Path, str | None]:
    """無い CLAUDE.local.md。"""
    return "local-rule", root / "CLAUDE.local.md", None


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_local_edit_target, id="local"),
        pytest.param(_workspace_edit_target, id="workspace"),
        pytest.param(_ancestor_edit_target, id="ancestor"),
        pytest.param(_missing_edit_target, id="missing"),
    ],
)
def test_add_edit_when_claude_md(
    make_workspace: MakeWorkspace, prepare: Callable[[Path], tuple[str, Path, str | None]]
) -> None:
    """CLAUDE.md の編集を、今の本文と実体を記録して溜める（正常系）。"""
    # 準備
    root = make_workspace()
    target, path, body = prepare(root)
    find = Finder({target: path})
    # 実行
    result, created = edits.add_edit(root, _edit_claude_md(target), now=_fixed_now, find_claude_md=find)
    # 検証
    assert (result, created) == ({"id": "E-1", "target": target, "count": 1}, True)
    [saved] = as_dicts(_read_edits(root)["items"])
    assert (saved["before"], saved["base"]) == (body, None)
    assert saved["file"] == {"real_path": str(path.resolve())}
    assert (path.read_text(encoding="utf-8") if path.exists() else None) == body
    assert find.calls == 1


def test_add_edit_when_claude_md_reverted(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """今の本文に戻すと取り消す（正常系）。"""
    # 準備
    root = make_workspace()
    target, path = _ancestor_file(root)
    write_edits(
        root,
        make_edit(
            "E-1",
            target=target,
            key="body",
            value=RULE_R1_R2,
            before=RULE_R1,
            base=None,
            file={"real_path": str(path)},
        ),
    )
    # 実行
    result, created = edits.add_edit(
        root, _edit_claude_md(target, RULE_R1), now=_fixed_now, find_claude_md=Finder({target: path})
    )
    # 検証
    assert (result, created) == ({"id": None, "target": target, "count": 0}, False)
    assert _read_edits(root)["items"] == []


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"op": "setting", "target": "local-rule", "key": "body", "value": "本文"}, id="setting"),
        pytest.param({"op": "set", "target": "local-rule", "key": "title", "value": "本文"}, id="key"),
        pytest.param({"op": "set", "target": "local-rule", "key": "body", "value": 1}, id="value"),
        pytest.param({"op": "item-remove", "target": "local-rule", "key": None, "value": None}, id="item_remove"),
    ],
)
def test_add_edit_when_claude_md_invalid(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, data: dict[str, object]
) -> None:
    """CLAUDE.md に合わない編集は溜めない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    find = Finder({"local-rule": root / "CLAUDE.local.md"})
    # 実行・検証
    with pytest.raises(EditInvalidError):
        edits.add_edit(root, data, now=_fixed_now, find_claude_md=find)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    "find", [pytest.param(Finder({}), id="not_in_list"), pytest.param(None, id="without_finder")]
)
def test_add_edit_when_claude_md_not_applied(
    make_workspace: MakeWorkspace, snapshot_tree: SnapshotTree, find: Finder | None
) -> None:
    """適用されていない CLAUDE.md には溜めない（異常系）。"""
    # 準備
    root = make_workspace()
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(EditNotFoundError):
        edits.add_edit(root, _edit_claude_md("claude-md:/a/CLAUDE.md"), now=_fixed_now, find_claude_md=find)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize("same_file", [pytest.param(False, id="read_only"), pytest.param(True, id="same_file")])
def test_add_edit_when_claude_md_conflict(
    make_workspace: MakeWorkspace,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    snapshot_tree: SnapshotTree,
    *,
    same_file: bool,
) -> None:
    """編集できないファイルと、同じ実体の別の向け先には溜めない（異常系）。"""
    # 準備
    root = make_workspace()
    original = _link_original(root)
    original.chmod(0o644 if same_file else 0o444)
    (root / "CLAUDE.local.md").symlink_to(original)
    saved = make_edit(
        "E-1",
        target="local-rule",
        key="body",
        value=RULE_R1_R3,
        before=RULE_R1,
        base=None,
        file={"real_path": str(original)},
    )
    write_edits(root, *([saved] if same_file else []))
    before = snapshot_tree(root)
    find = Finder({"workspace-rule": root / "CLAUDE.md", "local-rule": root / "CLAUDE.local.md"})
    # 実行・検証
    with pytest.raises(EditConflictError, match=r"original\.md|CLAUDE\.md"):
        edits.add_edit(root, _edit_claude_md("workspace-rule"), now=_fixed_now, find_claude_md=find)
    assert snapshot_tree(root) == before


def test_save_edits_when_claude_md(
    make_workspace: MakeWorkspace, make_item: MakeItem, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """CLAUDE.md だけの保存では、まとまりを作らない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ai_update(root, "D-1", {"answer": "AI の答え"}, now=_fixed_now)
    target, path = _ancestor_file(root)
    original = _link_original(root)
    local = root / "CLAUDE.local.md"
    write_edits(
        root,
        make_edit(
            "E-1", target=target, key="body", value="1\r\n", before=RULE_R1, base=None, file={"real_path": str(path)}
        ),
        make_edit(
            "E-2",
            target="workspace-rule",
            key="body",
            value="2\n",
            before=RULE_R1,
            base=None,
            file={"real_path": str(original)},
        ),
        make_edit(
            "E-3", target="local-rule", key="body", value="3\n", before=None, base=None, file={"real_path": str(local)}
        ),
    )
    records = root / RECORD_DIR
    before = [(records / name).read_bytes() for name in ("changes.yaml", "history.yaml")]
    find = Finder({target: path, "workspace-rule": root / "CLAUDE.md", "local-rule": local})
    # 実行
    result = edits.save_edits(root, now=_fixed_now, find_claude_md=find, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert (result["set"], result["changed"]) == (None, [])
    assert result["claude_md"] == [target, "workspace-rule", "local-rule"]
    assert [file.read_bytes() for file in (path, original, local)] == [b"1\r\n", b"2\n", b"3\n"]
    assert (root / "CLAUDE.md").readlink() == original
    assert [(records / name).read_bytes() for name in ("changes.yaml", "history.yaml")] == before
    assert _read_edits(root)["items"] == []
    assert find.calls == 1


def test_save_edits_when_claude_md_with_items(
    make_workspace: MakeWorkspace, make_item: MakeItem, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """CLAUDE.md と項目の編集を一緒に書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    local = root / "CLAUDE.local.md"
    write_edits(
        root,
        make_edit(
            "E-1",
            target="local-rule",
            key="body",
            value=RULE_R1,
            before=None,
            base=None,
            file={"real_path": str(local)},
        ),
        make_edit("E-2", value="答え"),
    )
    # 実行
    result = edits.save_edits(root, now=_fixed_now, find_claude_md=Finder({"local-rule": local}), on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert (result["set"], result["changed"], result["claude_md"]) == ("V-1", ["D-1"], ["local-rule"])
    assert local.read_text(encoding="utf-8") == RULE_R1
    assert _find(_read_items(root, "decisions.yaml"), "D-1")["answer"] == "答え"


def test_save_edits_when_claude_md_legacy(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits
) -> None:
    """実体のパスを持たない前のバージョンの編集は、本文のみを比べる（正常系）。"""
    # 準備
    root = make_workspace()
    local = root / "CLAUDE.local.md"
    local.write_text(RULE_R1, encoding="utf-8")
    write_edits(root, make_edit("E-1", target="local-rule", key="body", value=RULE_R1_R2, before=RULE_R1, base=None))
    # 実行
    result = edits.save_edits(root, now=_fixed_now, find_claude_md=Finder({"local-rule": local}), on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    assert result["claude_md"] == ["local-rule"]
    assert local.read_text(encoding="utf-8") == RULE_R1_R2


def _rewrite_original(original: Path, _link: Path) -> None:
    """本文を書き換える。"""
    original.write_text(RULE_R1_R3, encoding="utf-8")


def _switch_link(original: Path, link: Path) -> None:
    """リンクの向き先を、本文が同じほかのファイルに変える。"""
    other = original.with_name("same-body.md")
    other.write_text(RULE_R1, encoding="utf-8")
    link.unlink()
    link.symlink_to(other)


def _remove_link(_original: Path, link: Path) -> None:
    """ファイルを削除する。"""
    link.unlink()


def _make_read_only(original: Path, _link: Path) -> None:
    """書き込む権限を外す。"""
    original.chmod(0o444)


@pytest.mark.parametrize(
    ("change", "missing", "reason"),
    [
        pytest.param(_rewrite_original, [], "changed", id="body"),
        pytest.param(_switch_link, [], "changed", id="link"),
        pytest.param(_remove_link, ["workspace-rule"], "missing", id="missing"),
        pytest.param(_make_read_only, [], "unwritable", id="read_only"),
    ],
)
def test_save_edits_when_claude_md_blocked(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    snapshot_tree: SnapshotTree,
    change: Callable[[Path, Path], None],
    missing: list[str],
    reason: str,
) -> None:
    """書き込めない CLAUDE.md があれば、どの編集も適用しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    original = _link_original(root)
    write_edits(
        root,
        make_edit(
            "E-1",
            target="workspace-rule",
            key="body",
            value=RULE_R1_R2,
            before=RULE_R1,
            base=None,
            file={"real_path": str(original)},
        ),
        make_edit("E-2", value="答え"),
    )
    change(original, root / "CLAUDE.md")
    before = snapshot_tree(root.parent)
    find = Finder({"workspace-rule": root / "CLAUDE.md"}, missing=missing)
    # 実行・検証
    with pytest.raises(EditsBlockedError) as raised:
        edits.save_edits(root, now=_fixed_now, find_claude_md=find, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    assert [(entry.id, entry.reason) for entry in raised.value.blocked] == [("E-1", reason)]
    assert snapshot_tree(root.parent) == before


def test_save_edits_when_claude_md_same_file(
    make_workspace: MakeWorkspace, make_edit: MakeEdit, write_edits: WriteEdits, snapshot_tree: SnapshotTree
) -> None:
    """同じ実体への 2 件の編集は保存しない（異常系）。"""
    # 準備
    root = make_workspace()
    original = _link_original(root)
    (root / "CLAUDE.local.md").symlink_to(original)
    write_edits(
        root,
        make_edit("E-1", target="local-rule", key="body", value=RULE_R1_R2, before=RULE_R1, base=None),
        make_edit("E-2", target="workspace-rule", key="body", value=RULE_R1_R3, before=RULE_R1, base=None),
    )
    before = snapshot_tree(root.parent)
    find = Finder({"workspace-rule": root / "CLAUDE.md", "local-rule": root / "CLAUDE.local.md"})
    # 実行・検証
    with pytest.raises(EditsBlockedError) as raised:
        edits.save_edits(root, now=_fixed_now, find_claude_md=find, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    assert [(entry.id, entry.reason) for entry in raised.value.blocked] == [("E-1", "invalid"), ("E-2", "invalid")]
    assert [str(original) in entry.detail for entry in raised.value.blocked] == [True, True]
    assert snapshot_tree(root.parent) == before


def _external_doc(make_item: MakeItem, item_id: str, path: str = "docs/a.md") -> dict[str, object]:
    """`body` を持たず、ext の develop の path を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": "develop", "path": path})
    del item["body"]
    return item


def test_add_edit_when_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """外部の資料への編集を断る（異常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    before = snapshot_tree(root)
    data = {"op": "set", "target": "A-1", "key": "title", "value": "書き換えた題"}
    # 実行・検証
    with pytest.raises(EditInvalidError, match="A-1 は外部の資料のため画面から編集できません"):
        edits.add_edit(root, data, now=_fixed_now)
    assert snapshot_tree(root) == before


def test_save_edits_when_written_before(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    start_detector: StartDetector,
) -> None:
    """検知の前のほかの項目への書き込みを、先に外部の変更として記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2", answer="前の答え"))
    write_edits(root, make_edit("E-1", value="利用者の答え"))
    start_detector(root)
    write_yaml(
        root / RECORD_DIR / "decisions.yaml",
        {"items": [make_item("D-1"), make_item("D-2", answer="先の答え")]},
    )
    # 実行
    edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    # 検証
    rows = _read_history(root)
    assert as_dict(rows["D-1"])["updated_by"] == "user"
    assert as_dict(rows["D-2"])["updated_by"] == "external"
    assert [(row["by"], row["changed"]) for row in as_dicts(_read_changes(root)["sets"])] == [
        ("user", ["D-1"]),
        ("external", ["D-2"]),
    ]


def test_save_edits_when_same_item_written_before(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    start_detector: StartDetector,
) -> None:
    """編集を溜めた後に同じ項目が書き換わっていれば、検知の前でも保存しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1", value="利用者の答え"))
    start_detector(root)
    write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [make_item("D-1", title="先の題")]})
    # 実行・検証
    with pytest.raises(EditsBlockedError) as raised:
        edits.save_edits(root, now=_fixed_now, on_written=accept_written, record_prior=record_prior, find_referrers=wiring.find_referrers)
    assert [(entry.id, entry.reason) for entry in raised.value.blocked] == [("E-1", "changed")]
    assert as_dict(_read_history(root)["D-1"])["updated_by"] == "external"
    assert _read_items(root, "decisions.yaml")[0]["title"] == "先の題"
