"""migration_ops.py（操作ごとの適用方法と、手順の 1 行の説明）の単体テスト。"""

from __future__ import annotations

import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts
from migration_helpers import StepOp, make_step, snapshot_mtimes
from mindstella.features.migration import migration_ops
from mindstella.features.migration.migration_ops import StepError
from mindstella.features.migration.migrator import MigrationStep, NeededValue

if TYPE_CHECKING:
    from fixture_types import MakeItem, MakeLegacyWorkspace, MakeWorkspace, SnapshotTree

# v0.3.0 の 3 つの手順の引数（steps.yaml の中身を YAML で読み込んだ構造。true・false は真偽値になる）
RENAME_DONE_ARGS: dict[str, object] = {
    "file": "docs.yaml",
    "each_item": True,
    "from": "done",
    "to": "status",
}
MAP_STATUS_ARGS: dict[str, object] = {
    "file": "docs.yaml",
    "each_item": True,
    "key": "status",
    "map": {True: "完成", False: "下書き"},
}
ASK_SUMMARY_ARGS: dict[str, object] = {
    "file": "mindmap.yaml",
    "each_item": False,
    "key": "summary",
    "ask": "話し合いの題名",
}

# 変換のスクリプト（notes.yaml を書き込んで、変えたファイルを返却する migrate を持つ）
CONVERT_SCRIPT = """\
from pathlib import Path


def migrate(root: Path) -> list[str]:
    \"\"\"notes.yaml を書いて、変えたファイルを返す。\"\"\"
    (root / "notes.yaml").write_text("items: []\\n", encoding="utf-8")
    return ["notes.yaml"]
"""


def _read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """ワークスペースの YAML を読み込んで、項目の並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / file_name).read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def test_apply_step_when_rename_key(make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """キーの名前を位置を保って変える（正常系）。"""
    # 準備
    root = make_legacy_workspace(legacy_docs={"A-1": True}, top=True)
    # 実行
    changed, _ = migration_ops.apply_step(root, make_step("rename_key", RENAME_DONE_ARGS))
    # 検証
    item = _read_items(root, "docs.yaml")[0]
    assert list(item) == [
        "id",
        "title",
        "kind",
        "status",
        "body",
        "created",
        "updated",
    ]
    assert item["status"] is True
    assert changed == ["docs.yaml"]


def test_apply_step_when_rename_key_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """from が無い項目は飛ばし、ファイルを書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", status="完成"), top=True)
    before = snapshot_tree(root)
    mtimes = snapshot_mtimes(root)
    # 実行
    changed, _ = migration_ops.apply_step(root, make_step("rename_key", RENAME_DONE_ARGS))
    # 検証
    assert changed == []
    assert snapshot_tree(root) == before
    assert snapshot_mtimes(root) == mtimes


def test_apply_step_when_rename_key_conflict(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """from と to の両方を持つ項目は例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", done=True), top=True)
    # 実行・検証
    with pytest.raises(StepError) as exc_info:
        migration_ops.apply_step(root, make_step("rename_key", RENAME_DONE_ARGS))
    message = str(exc_info.value)
    assert "status" in message
    assert any(token in message for token in ("A-1", "items[0]"))


def test_apply_step_when_map_values(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """map にある値だけを置き換える（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", status=True),
        make_item("A-2", status=False),
        make_item("A-3", status="確認中"),
        top=True,
    )
    # 実行
    migration_ops.apply_step(root, make_step("map_values", MAP_STATUS_ARGS))
    # 検証
    statuses = [item["status"] for item in _read_items(root, "docs.yaml")]
    assert statuses == ["完成", "下書き", "確認中"]


def test_apply_step_when_set_default_ask(
    make_legacy_workspace: MakeLegacyWorkspace, snapshot_tree: SnapshotTree
) -> None:
    """ask は何も書き込まない（正常系）。"""
    # 準備
    root = make_legacy_workspace(without_summary=True, settings_file="mindmap.yaml", top=True)
    before = snapshot_tree(root)
    # 実行
    changed, _ = migration_ops.apply_step(root, make_step("set_default", ASK_SUMMARY_ARGS))
    # 検証
    assert changed == []
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    "step",
    [
        pytest.param(
            make_step("set_default", ASK_SUMMARY_ARGS),
            id="set_default",
        ),
        pytest.param(
            make_step(
                "rename_key",
                {"file": "mindmap.yaml", "each_item": False, "from": "field", "to": "playbooks"},
            ),
            id="rename_key",
        ),
        pytest.param(
            make_step(
                "map_values",
                {"file": "mindmap.yaml", "each_item": False, "key": "field", "map": {}},
            ),
            id="map_values",
        ),
    ],
)
def test_apply_step_when_file_missing(make_workspace: MakeWorkspace, step: MigrationStep) -> None:
    """対象のファイルが無ければ飛ばし、ファイルを作らない（正常系）。"""
    # 準備
    root = make_workspace(top=True)
    # 実行
    changed, _ = migration_ops.apply_step(root, step)
    # 検証
    assert changed == []
    assert not (root / "mindmap.yaml").exists()


def test_apply_step_when_set_default_value(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """キーが無い項目にだけ既定の値を追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", tags=["既存"]), make_item("D-2"), top=True)
    step = make_step(
        "set_default",
        {"file": "decisions.yaml", "each_item": True, "key": "tags", "value": []},
    )
    # 実行
    migration_ops.apply_step(root, step)
    # 検証
    items = _read_items(root, "decisions.yaml")
    assert items[0]["tags"] == ["既存"]
    assert items[1]["tags"] == []


@pytest.mark.parametrize(
    (
        "files",
        "expectation",
        "expected_changed",
        "expected_a_exists",
        "expected_b_text",
    ),
    [
        pytest.param(
            {"a.yaml": "a\n"},
            nullcontext(),
            ["a.yaml", "b.yaml"],
            False,
            "a\n",
            id="move",
        ),
        pytest.param(
            {"a.yaml": "a\n", "b.yaml": "b\n"},
            pytest.raises(StepError),
            None,
            True,
            "b\n",
            id="destination_exists",
        ),
    ],
)
def test_apply_step_when_rename_file(
    make_workspace: MakeWorkspace,
    files: dict[str, str],
    expectation: AbstractContextManager[object],
    expected_changed: list[str] | None,
    *,
    expected_a_exists: bool,
    expected_b_text: str,
) -> None:
    """ファイルを動かし、動かす先があれば例外を送出する（正常系・異常系）。"""
    # 準備
    root = make_workspace(raw_files=files, top=True)
    step = make_step("rename_file", {"from": "a.yaml", "to": "b.yaml"})
    changed: list[str] | None = None
    # 実行・検証
    with expectation:
        changed, _ = migration_ops.apply_step(root, step)
    assert changed == expected_changed
    assert (root / "a.yaml").exists() is expected_a_exists
    assert (root / "b.yaml").read_text(encoding="utf-8") == expected_b_text


@pytest.mark.parametrize(
    ("op", "source", "destination", "moved_file"),
    [
        pytest.param(
            "rename_file",
            "decisions.yaml",
            ".mindstella/decisions.yaml",
            ".mindstella/decisions.yaml",
            id="file",
        ),
        pytest.param("move_dir", "docs", ".mindstella/docs", ".mindstella/docs/A-1.md", id="dir"),
    ],
)
def test_apply_step_when_rename_file_into_record_dir(
    tmp_path: Path, op: StepOp, source: str, destination: str, moved_file: str
) -> None:
    """動かす先の親のフォルダが無ければ作って動かす（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "A-1.md").write_text("本文\n", encoding="utf-8")
    (root / "decisions.yaml").write_text("items: []\n", encoding="utf-8")
    step = make_step(op, {"from": source, "to": destination})
    # 実行
    changed, _ = migration_ops.apply_step(root, step)
    # 検証
    assert changed == [source, destination]
    assert (root / moved_file).exists()
    assert not (root / source).exists()


def test_apply_step_when_delete_missing(make_workspace: MakeWorkspace) -> None:
    """削除する対象が無ければ飛ばす（正常系）。"""
    # 準備
    root = make_workspace(top=True)
    # 実行
    changed, _ = migration_ops.apply_step(root, make_step("delete", {"path": "old/"}))
    # 検証
    assert changed == []


def test_apply_step_when_call(make_workspace: MakeWorkspace, tmp_path: Path) -> None:
    """変換のスクリプトの migrate を呼ぶ（正常系）。"""
    # 準備
    root = make_workspace(top=True)
    folder = tmp_path / "v0.3.0"
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "convert.py").write_text(CONVERT_SCRIPT, encoding="utf-8")
    step = make_step("call", {"script": "convert"}, folder=folder)
    # 実行
    result = migration_ops.apply_step(root, step)
    # 検証
    assert result == (["notes.yaml"], [])
    assert (root / "notes.yaml").exists()


LEGACY_IMPORT_SCRIPT = """\
from store import write_temp
from kinds import KINDS
from tag_text import tag_name
from workspace_id import workspace_id_for


def migrate(root):
    names = (write_temp, KINDS, tag_name, workspace_id_for)
    return [name.__module__ if hasattr(name, "__module__") else "kinds" for name in names]
"""


def test_apply_step_when_legacy_import(
    make_workspace: MakeWorkspace, tmp_path: Path, clean_import_path: None
) -> None:
    """適用済みのスクリプトが移動前の名前で import するモジュールを、移動後のモジュールで解決する（正常系）。"""
    # 準備
    root = make_workspace(top=True)
    folder = tmp_path / "v0.4.0"
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "legacy.py").write_text(LEGACY_IMPORT_SCRIPT, encoding="utf-8")
    # 実行
    changed, _report = migration_ops.apply_step(root, make_step("call", {"script": "legacy"}, folder=folder))
    # 検証
    assert changed == [
        "mindstella.shared.store",
        "kinds",
        "mindstella.shared.tag_text",
        "mindstella.shared.workspace_id",
    ]


@pytest.fixture
def clean_import_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """import の起点から移動前の名前のフォルダを除き、テストの後に元へ戻す。"""
    monkeypatch.setattr(sys, "path", [path for path in sys.path if not path.endswith("legacy_imports")])


def test_add_legacy_import_path(clean_import_path: None) -> None:
    """並行して繰り返し呼んでも、import の起点を 1 つだけ末尾に追加する（正常系）。"""
    # 準備
    before = list(sys.path)
    # 実行
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(migration_ops.add_legacy_import_path) for _ in range(32)]
    # 検証
    assert [future.exception() for future in futures] == [None] * 32
    assert sys.path[:-1] == before
    assert Path(sys.path[-1]).name == "legacy_imports"
    assert (Path(sys.path[-1]) / "store.py").is_file()


REPORT_LINE = "  docs/A-1.md:5: flow: scope: 範囲: map の範囲に写す先がありません"

REPORTING_SCRIPT = f"""\
from pathlib import Path


def migrate(root: Path) -> tuple[list[str], list[str]]:
    \"\"\"変えたファイルと報告の行を返す。\"\"\"
    return ["docs/A-1.md"], [{REPORT_LINE!r}]
"""


def test_apply_step_when_call_reports(make_workspace: MakeWorkspace, tmp_path: Path) -> None:
    """変換のスクリプトが返却した報告の行を手順の報告にする（正常系）。"""
    # 準備
    root = make_workspace(top=True)
    folder = tmp_path / "v0.13.0"
    (folder / "scripts").mkdir(parents=True)
    (folder / "scripts" / "convert.py").write_text(REPORTING_SCRIPT, encoding="utf-8")
    step = make_step("call", {"script": "convert"}, folder=folder)
    # 実行
    result = migration_ops.apply_step(root, step)
    # 検証
    assert result == (["docs/A-1.md"], [REPORT_LINE])


def test_apply_step_when_unreadable(make_workspace: MakeWorkspace) -> None:
    """YAML として読み込めなければ例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"docs.yaml": "items: [\n"}, top=True)
    # 実行・検証
    with pytest.raises(StepError) as exc_info:
        migration_ops.apply_step(root, make_step("rename_key", RENAME_DONE_ARGS))
    assert str(exc_info.value).startswith("docs.yaml を読めません")


@pytest.mark.parametrize(
    ("step", "expected"),
    [
        pytest.param(
            make_step("rename_key", RENAME_DONE_ARGS),
            "docs.yaml の items[].done を status に名前を変える",
            id="rename_key",
        ),
        pytest.param(
            make_step("map_values", MAP_STATUS_ARGS),
            "docs.yaml の items[].status の値を置き換える（true → 完成、false → 下書き）",
            id="map_values",
        ),
        pytest.param(
            make_step("set_default", ASK_SUMMARY_ARGS),
            "mindmap.yaml の summary を利用者に聞く（話し合いの題名）",
            id="set_default_ask",
        ),
    ],
)
def test_describe_step(step: MigrationStep, expected: str) -> None:
    """操作ごとの 1 行を作る（正常系）。"""
    # 実行
    result = migration_ops.describe_step(step)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("without_summary", "expected"),
    [
        pytest.param(
            True,
            [NeededValue(file="mindmap.yaml", key="summary", description="話し合いの題名")],
            id="missing",
        ),
        pytest.param(False, [], id="present"),
    ],
)
def test_list_needed_values(
    make_legacy_workspace: MakeLegacyWorkspace,
    *,
    without_summary: bool,
    expected: list[NeededValue],
) -> None:
    """キーが無ければ返却し、あれば返却しない（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        without_summary=without_summary, settings_file="mindmap.yaml", top=True
    )
    # 実行
    result = migration_ops.list_needed_values(root, make_step("set_default", ASK_SUMMARY_ARGS))
    # 検証
    assert result == expected
