"""migrator.py（手順の読み込みと、並べる・適用する・値を入れる・バージョンを書き込む処理）の単体テスト。"""

from __future__ import annotations

import shutil
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

import payload_helpers
from json_values import as_dict, as_dicts
from migration_helpers import STEPS_FILE, make_step, snapshot_mtimes
from mindstella.features.migration import migrator
from mindstella.features.migration.migration_ops import DESTRUCTIVE_OPS
from mindstella.features.migration.migrator import MigrationStep, NeededValue
from mindstella.shared import store
from mindstella.shared.errors import (
    SchemaMismatchError,
    StepFailedError,
    StepsInvalidError,
    WorkspaceNewerError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.versions import Version
from workspace_fixtures import DEFAULT_TIMESTAMP, RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from fixture_types import (
        FailingReplace,
        MakeItem,
        MakeLegacyWorkspace,
        MakeWorkspace,
        PatchPluginVersion,
        SnapshotTree,
    )

# バージョンのファイル
VERSION_FILE = "mindstella-version.ini"

# v0.3.0 の手順のバージョン
V030 = Version(0, 3, 0)

# v0.5.0 の手順のバージョン（設定の分野をプレイブックの配列へ移す）
V050 = Version(0, 5, 0)

# v0.6.0 の手順のバージョン（設定ファイルの名前を改める）
V060 = Version(0, 6, 0)

# 手順を適用する前に値が要るキー（v0.3.0 の set_default の ask）
SUMMARY_NEEDED = NeededValue(file="mindmap.yaml", key="summary", description="話し合いの題名")

# 設定ファイルの名前を改めた後に値が要るキー（v0.6.0 の手順で改めて記録のフォルダへ移した先の名前）
RENAMED_SUMMARY_NEEDED = NeededValue(
    file=".mindstella/config.yaml", key="summary", description="話し合いの題名"
)

# v0.6.0 の手順の並び（設定ファイルの名前を改め、直下の記録を .mindstella/ へ移し、前のバージョンのファイルを削除する）
V060_STEPS = [
    make_step("rename_file", {"from": "mindmap.yaml", "to": "config.yaml"}),
    make_step("rename_file", {"from": "decisions.yaml", "to": ".mindstella/decisions.yaml"}),
    make_step("rename_file", {"from": "docs.yaml", "to": ".mindstella/docs.yaml"}),
    make_step("move_dir", {"from": "docs", "to": ".mindstella/docs"}),
    make_step("move_dir", {"from": "release", "to": ".mindstella/release"}),
    make_step("rename_file", {"from": "config.yaml", "to": ".mindstella/config.yaml"}),
    make_step("delete", {"path": "preview.html"}),
]

# 手順が読み込めない docs.yaml（閉じていないフローの配列）
BROKEN_DOCS = "items: [\n"


def _read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """ワークスペースの YAML を読み込んで、項目の並びを返却する。"""
    data = as_dict(cast("object", yaml.safe_load((root / file_name).read_text(encoding="utf-8"))))
    return as_dicts(data["items"])


def _keys_except(settings: dict[str, object], key: str) -> list[str]:
    """key を除いた設定のキーの名前を、並びのまま返却する。"""
    return [name for name in settings if name != key]


def _fail_restore(*args: object, **kwargs: object) -> None:
    """コピーから戻せないときの restore_backup の代わり。"""
    msg = "戻せません"
    raise OSError(msg)


def test_list_versions(tmp_path: Path) -> None:
    """バージョンのフォルダだけをバージョンの順に返却する（正常系）。"""
    # 準備
    (tmp_path / "v0.10.0").mkdir()
    (tmp_path / "v0.3.0").mkdir()
    (tmp_path / "notes").mkdir()
    (tmp_path / "v0.4.0").write_text("フォルダではない\n", encoding="utf-8")
    # 実行
    result = migrator.list_versions(migrations_dir=tmp_path)
    # 検証
    assert result == [Version(0, 3, 0), Version(0, 10, 0)]


def test_load_steps() -> None:
    """v0.3.0 の手順を読み込む（正常系）。"""
    # 実行
    steps = migrator.load_steps(V030)
    # 検証
    assert [step.version for step in steps] == [V030, V030, V030]
    assert [(step.index, step.op, step.args) for step in steps] == [
        (
            1,
            "rename_key",
            {"file": "docs.yaml", "each_item": True, "from": "done", "to": "status"},
        ),
        (
            2,
            "map_values",
            {
                "file": "docs.yaml",
                "each_item": True,
                "key": "status",
                "map": {True: "完成", False: "下書き"},
            },
        ),
        (
            3,
            "set_default",
            {
                "file": "mindmap.yaml",
                "each_item": False,
                "key": "summary",
                "ask": "話し合いの題名",
            },
        ),
    ]


def test_load_steps_when_v0_5_0() -> None:
    """v0.5.0 の手順は field_to_playbooks を呼ぶ 1 つだけを読み込む（正常系）。"""
    # 実行
    steps = migrator.load_steps(V050)
    # 検証
    assert [(step.version, step.index, step.op, step.args) for step in steps] == [
        (V050, 1, "call", {"script": "field_to_playbooks"})
    ]


def test_load_steps_when_invalid(tmp_path: Path) -> None:
    """定義の無い操作は例外を送出する（異常系）。"""
    # 準備
    folder = tmp_path / "v0.3.0"
    folder.mkdir()
    (folder / STEPS_FILE).write_text(
        "steps:\n  - op: rename_table\n    from: a\n    to: b\n", encoding="utf-8"
    )
    # 実行・検証
    with pytest.raises(StepsInvalidError):
        migrator.load_steps(V030, migrations_dir=tmp_path)


def test_plan_migration(
    make_legacy_workspace: MakeLegacyWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンを記録する前の形式に v0.3.0 の手順を並べる（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True}, without_summary=True, settings_file="mindmap.yaml", top=True
    )
    patch_plugin_version("v0.3.0")
    mtimes = snapshot_mtimes(root)
    # 実行
    report = migrator.plan_migration(root)
    # 検証
    assert report.workspace_version is None
    assert report.plugin_version == V030
    assert report.relation == "older"
    assert [(step.version, step.index, step.op) for step in report.steps] == [
        (V030, 1, "rename_key"),
        (V030, 2, "map_values"),
        (V030, 3, "set_default"),
    ]
    assert report.needs_values == [SUMMARY_NEEDED]
    assert snapshot_mtimes(root) == mtimes


def test_plan_migration_when_same(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンが同じなら手順は空（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v0.3.0\n3\n"})
    patch_plugin_version("v0.3.0")
    # 実行
    report = migrator.plan_migration(root)
    # 検証
    assert report.relation == "same"
    assert report.steps == []
    assert report.needs_values == []


def test_plan_migration_when_newer(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンが新しくても例外を送出せずに newer を返却する（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v99.0.0\n"})
    patch_plugin_version("v0.3.0")
    # 実行
    report = migrator.plan_migration(root)
    # 検証
    assert report.relation == "newer"
    assert report.steps == []


def test_plan_migration_when_workspace_missing(tmp_path: Path) -> None:
    """設定ファイルがどこにも無ければ例外を送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError):
        migrator.plan_migration(tmp_path)


def test_plan_migration_when_settings_renamed(
    make_legacy_workspace: MakeLegacyWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """後の手順で名前を改めるファイルの値が要るキーは、改めた先の名前で返却する（正常系）。"""
    # 準備
    root = make_legacy_workspace(without_summary=True, settings_file="mindmap.yaml", top=True)
    patch_plugin_version("v0.6.0")
    # 実行
    report = migrator.plan_migration(root)
    # 検証
    v060_steps = [step for step in report.steps if step.version == V060]
    assert report.steps[-1].version == V060
    assert (v060_steps[0].op, v060_steps[0].args) == (
        "rename_file",
        {"from": "mindmap.yaml", "to": "config.yaml"},
    )
    assert [step.op in DESTRUCTIVE_OPS for step in v060_steps] == [True] * len(v060_steps)
    assert report.needs_values == [RENAMED_SUMMARY_NEEDED]
    assert (root / "mindmap.yaml").exists()
    assert not (root / "config.yaml").exists()
    assert not (root / RECORD_DIR).exists()


def test_apply_migration(
    make_legacy_workspace: MakeLegacyWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """v0.3.0 の手順を適用して、値が要るキーを返却する（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True, "A-2": False},
        without_summary=True,
        settings_file="mindmap.yaml",
        top=True,
    )
    patch_plugin_version("v0.3.0")
    # 実行
    report = migrator.apply_migration(root)
    # 検証
    items = _read_items(root, "docs.yaml")
    assert [item["status"] for item in items] == ["完成", "下書き"]
    assert all("done" not in item for item in items)
    assert [item["updated"] for item in items] == [DEFAULT_TIMESTAMP, DEFAULT_TIMESTAMP]
    assert report.needs_values == [SUMMARY_NEEDED]
    assert report.backup is not None
    assert report.backup.kind == "copy"
    assert not (root / VERSION_FILE).exists()


def test_apply_migration_when_already_current(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """今の構造のワークスペースは何も変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", status="完成"))
    patch_plugin_version("v0.3.0")
    before = snapshot_tree(root)
    mtimes = snapshot_mtimes(root)
    # 実行
    report = migrator.apply_migration(root)
    # 検証
    assert report.needs_values == []
    assert snapshot_tree(root) == before
    assert snapshot_mtimes(root) == mtimes


def test_apply_migration_when_newer(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンが新しければコピーも取らずに例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v99.0.0\n"})
    patch_plugin_version("v0.3.0")
    # 実行・検証
    with pytest.raises(WorkspaceNewerError) as exc_info:
        migrator.apply_migration(root)
    assert "v99.0.0" in str(exc_info.value)
    assert "v0.3.0" in str(exc_info.value)
    assert list(root.parent.glob("workspace.before-*")) == []


def test_apply_migration_when_step_fails(
    make_workspace: MakeWorkspace,
    snapshot_tree: SnapshotTree,
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """手順が失敗したらコピーから戻して例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"docs.yaml": BROKEN_DOCS}, top=True)
    patch_plugin_version("v0.3.0")
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(StepFailedError) as exc_info:
        migrator.apply_migration(root)
    assert str(exc_info.value).startswith("v0.3.0 の手順 1（rename_key）: ")
    assert snapshot_tree(root) == before


def test_apply_migration_when_restore_fails(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """戻せなかったときはコピーの場所を添える（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"docs.yaml": BROKEN_DOCS}, top=True)
    patch_plugin_version("v0.3.0")
    # migrator モジュールの参照を、戻せない関数に差し替える
    monkeypatch.setattr(migrator, "restore_backup", _fail_restore)
    # 実行・検証
    with pytest.raises(StepFailedError) as exc_info:
        migrator.apply_migration(root)
    backup_dir = root.parent / "workspace.before-v0.3.0"
    assert f"写しから戻せませんでした。写しは {backup_dir} にあります" in exc_info.value.lines


def test_apply_migration_when_settings_renamed(
    make_legacy_workspace: MakeLegacyWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """前のバージョンの手順を適用してから設定ファイルの名前を改めて記録を .mindstella/ へ移し、値が要るキーを移した先で返却する（正常系）。"""
    # 準備
    root = make_legacy_workspace(
        legacy_docs={"A-1": True}, without_summary=True, settings_file="mindmap.yaml", top=True
    )
    legacy_settings = as_dict(cast("object", yaml.safe_load((root / "mindmap.yaml").read_text(encoding="utf-8"))))
    legacy_settings["field"] = "システム開発"
    write_yaml(root / "mindmap.yaml", legacy_settings)
    # 前のバージョンの画面と、直下のロックのファイル
    (root / "preview.html").write_text("<html></html>\n", encoding="utf-8")
    (root / ".mindstella.lock").write_text("", encoding="utf-8")
    patch_plugin_version("v0.6.0")
    # 実行
    report = migrator.apply_migration(root)
    # 検証
    records = root / RECORD_DIR
    settings = as_dict(cast("object", yaml.safe_load((records / "config.yaml").read_text(encoding="utf-8"))))
    assert [path.name for path in root.iterdir()] == [".mindstella"]
    assert settings["playbooks"] == ["システム開発"]
    assert "field" not in settings
    assert _read_items(records, "docs.yaml")[0]["status"] == "完成"
    assert (records / "docs" / "A-1.md").read_text(encoding="utf-8") == "資料の本文\n"
    assert report.needs_values == [RENAMED_SUMMARY_NEEDED]
    assert report.backup is not None
    assert (Path(report.backup.ref) / "mindmap.yaml").exists()


def test_apply_migration_when_config_current(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """バージョンのファイルを持たない今の構造（.mindstella/config.yaml）にも全ての手順を適用して何も変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", status="完成"))
    patch_plugin_version("v0.6.0")
    before = snapshot_tree(root)
    mtimes = snapshot_mtimes(root)
    # 実行
    report = migrator.apply_migration(root)
    # 検証
    assert report.needs_values == []
    assert snapshot_tree(root) == before
    assert snapshot_mtimes(root) == mtimes
    # 直下に記録のフォルダのほかのものが作られていない
    assert [path.name for path in root.iterdir()] == [".mindstella"]


def test_set_values(
    make_legacy_workspace: MakeLegacyWorkspace, valid_settings: dict[str, object]
) -> None:
    """題名を入れ、ほかのキーと並びを変えない（正常系）。"""
    # 準備
    root = make_legacy_workspace(without_summary=True)
    # 実行
    migrator.set_values(root, [(".mindstella/config.yaml", "summary", "題名")])
    # 検証
    settings = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    assert settings["summary"] == "題名"
    assert _keys_except(settings, "summary") == _keys_except(valid_settings, "summary")
    assert settings["links"] == valid_settings["links"]
    assert not (root / RECORD_DIR / VERSION_FILE).exists()


def test_set_values_when_write_fails(
    make_legacy_workspace: MakeLegacyWorkspace,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """置き換えられなければ例外を送出する（異常系）。"""
    # 準備
    root = make_legacy_workspace(without_summary=True)
    before = snapshot_tree(root)
    # migrator モジュールの参照を、config.yaml への置き換えが失敗するものに差し替える
    monkeypatch.setattr(migrator.os, "replace", failing_replace("config.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        migrator.set_values(root, [(".mindstella/config.yaml", "summary", "題名")])
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_record_version(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """合うワークスペースにバージョンを書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    recorded = migrator.record_version(root, to_version=V030)
    # 検証
    assert recorded == V030
    first_line = (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "v0.3.0"


def test_record_version_when_schema_mismatch(
    make_legacy_workspace: MakeLegacyWorkspace,
) -> None:
    """題名が無ければ書き込まない（異常系）。"""
    # 準備
    root = make_legacy_workspace(without_summary=True)
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        migrator.record_version(root, to_version=V030)
    assert any(
        line.startswith("config.yaml: ") and "summary" in line for line in exc_info.value.lines
    )
    assert not (root / RECORD_DIR / VERSION_FILE).exists()


def test_record_version_when_decision_state(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """案と状態の合わない検討事項が残っていれば書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[]))
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        migrator.record_version(root, to_version=V030)
    assert any(
        line.startswith("decisions.yaml: items[0].options:") for line in exc_info.value.lines
    )
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("files", "expectation"),
    [
        pytest.param([".mindstella/config.yaml"], nullcontext(), id="record_config_yaml_only"),
        pytest.param(["config.yaml"], nullcontext(), id="top_config_yaml_only"),
        pytest.param(["mindmap.yaml"], nullcontext(), id="legacy_mindmap_yaml_only"),
        pytest.param([], pytest.raises(WorkspaceNotFoundError), id="neither"),
    ],
)
def test_require_migratable(
    tmp_path: Path, files: list[str], expectation: AbstractContextManager[object]
) -> None:
    """どれかの設定ファイルがあれば通し、無ければ例外を送出する（正常系）。"""
    # 準備
    for file_name in files:
        (tmp_path / file_name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / file_name).write_text("", encoding="utf-8")
    # 実行・検証
    with expectation:
        migrator.require_migratable(tmp_path)


@pytest.mark.parametrize(
    ("file_name", "later_steps", "expected"),
    [
        pytest.param("mindmap.yaml", V060_STEPS, ".mindstella/config.yaml", id="renamed_later"),
        pytest.param("mindmap.yaml", [], "mindmap.yaml", id="no_later_steps"),
        pytest.param("docs.yaml", V060_STEPS, ".mindstella/docs.yaml", id="moved_later"),
    ],
)
def test_renamed_file(file_name: str, later_steps: list[MigrationStep], expected: str) -> None:
    """後の rename_file だけを辿る（正常系）。"""
    # 実行
    result = migrator.renamed_file(file_name, later_steps)
    # 検証
    assert result == expected


# migrate を確認する手順のバージョン
V0140 = "v0.14.0"

# プラグインが持つ v0.14.0 の手順を全て適用し終えたワークスペースのバージョンのファイル
V0140_APPLIED_ALL = f"{V0140}\n{migrator.count_steps(Version(0, 14, 0))}\n"

# 題名に仮の値を入れる v0.14.0 の手順
SUMMARY_STEPS = (
    "steps:\n"
    "  - op: set_default\n"
    "    file: .mindstella/config.yaml\n"
    "    each_item: false\n"
    "    key: summary\n"
    "    ask: 話し合いの題名\n"
)

# 移せなかった値を報告する変換を呼ぶ v0.14.0 の手順と、その変換
REPORT_STEPS = "steps:\n  - op: call\n    script: report_lines\n"
REPORT_SCRIPT = (
    '"""移せなかった値の報告の行だけを返す変換。"""\n'
    "from __future__ import annotations\n"
    "from pathlib import Path\n\n\n"
    "def migrate(root: Path) -> tuple[list[str], list[str]]:\n"
    '    """何も書かずに、報告の行を返す。"""\n'
    '    return [], ["D-1: scope: 社内", "その他の行"]\n'
)


def _migrations_dir(base: Path, steps: str, scripts: dict[str, str] | None = None) -> Path:
    """v0.14.0 の手順だけを持つ手順の配置先を base の下に作って返却する。"""
    folder = base / "migrations" / V0140
    (folder / "scripts").mkdir(parents=True)
    (folder / STEPS_FILE).write_text(steps, encoding="utf-8")
    for name, text in (scripts or {}).items():
        (folder / "scripts" / name).write_text(text, encoding="utf-8")
    return folder.parent


def test_migrate(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """手順を適用し、題名に仮の値を入れてバージョンを書き込む（正常系）。"""
    # 準備
    settings = {key: value for key, value in valid_settings.items() if key != "summary"}
    root = make_workspace(settings=settings, name="家計簿")
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", _migrations_dir(tmp_path, SUMMARY_STEPS))
    patch_plugin_version(V0140)
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.steps != []
    assert report.provisional == [{"file": ".mindstella/config.yaml", "key": "summary", "value": "家計簿"}]
    assert str(report.recorded) == V0140


def test_migrate_when_to_version_before_plugin(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """プラグインのバージョンより前までの手順だけを適用し、仮の値もバージョンも書き込まない（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v0.13.0\n"})
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", _migrations_dir(tmp_path, SUMMARY_STEPS))
    patch_plugin_version("v0.15.0")
    # 実行
    report = migrator.migrate(root, to_version=Version(0, 14, 0))
    # 検証
    assert {str(step.version) for step in report.steps} == {V0140}
    assert (report.recorded, report.provisional) == (None, [])
    assert (root / ".mindstella" / VERSION_FILE).read_text(encoding="utf-8") == "v0.13.0\n"


def test_migrate_when_same(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    snapshot_tree: SnapshotTree,
) -> None:
    """バージョンが同じなら何も書き込まない（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: V0140_APPLIED_ALL})
    # 作成で配置される、プラグインと同じ中身のスキーマの複製を持たせる
    _place_schema_copies(root, None)
    patch_plugin_version(V0140)
    before = snapshot_tree(root)
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.steps == []
    assert report.recorded is None
    assert snapshot_tree(root) == before


def test_migrate_when_schema_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    patch_plugin_version: PatchPluginVersion,
    snapshot_tree: SnapshotTree,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """適用した後にスキーマに合わなければコピーから戻す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", _migrations_dir(tmp_path, SUMMARY_STEPS))
    patch_plugin_version(V0140)
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        migrator.migrate(root)
    assert snapshot_tree(root) == before


def test_migrate_when_not_carried(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """手順の報告の行を移せなかった値にする（正常系）。"""
    # 準備
    root = make_workspace()
    migrations = _migrations_dir(tmp_path, REPORT_STEPS, {"report_lines.py": REPORT_SCRIPT})
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", migrations)
    patch_plugin_version(V0140)
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.not_carried == [
        {"item": "D-1", "key": "scope", "value": "社内"},
        {"item": "", "key": "", "value": "その他の行"},
    ]


# 残したファイルと、移せなかった値を報告する変換
KEPT_SCRIPT = """
def migrate(root):
    return [], ["kept_file: CLAUDE.md: 理由: 補足", "D-1: scope: 社内"]
"""


def test_migrate_when_kept_files(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """残したファイルの報告の行を `kept_files` にし、移せなかった値と混ぜない（正常系）。"""
    # 準備
    root = make_workspace()
    migrations = _migrations_dir(tmp_path, REPORT_STEPS, {"report_lines.py": KEPT_SCRIPT})
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", migrations)
    patch_plugin_version(V0140)
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.kept_files == [{"path": "CLAUDE.md", "reason": "理由: 補足"}]
    assert report.not_carried == [{"item": "D-1", "key": "scope", "value": "社内"}]


def test_migrate_when_settings_value_not_carried(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """設定の値の報告の行を `config.yaml` を項目にした `not_carried` にする（正常系）。"""
    # 準備
    root = make_workspace(
        settings={**valid_settings, "mdmark": {"version": "v0.15.0"}},
        raw_files={VERSION_FILE: f"{V0140}\n11\n"},
    )
    patch_plugin_version(V0140)
    # 実行
    report = migrator.migrate(root)
    # 検証
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))))
    assert report.not_carried == [{"item": "config.yaml", "key": "mdmark.version", "value": "v0.15.0"}]
    assert saved["mdmark"] == {"version": "latest"}


def _place_schema_copies(root: Path, stale: str | None) -> Path:
    """プラグインのスキーマを `.mindstella/schemas/` に複製し、stale のファイルがあればそれだけ別の中身にして、その場所を返却する。"""
    copies = root / RECORD_DIR / "schemas"
    copies.mkdir(parents=True, exist_ok=True)
    for name in store.source_schema_files():
        shutil.copyfile(store.SCHEMA_DIR / name, copies / name)
    # 別の中身にするファイルが無い: プラグインと同じ複製のまま
    if stale is None:
        return copies
    (copies / stale).write_text("{}\n", encoding="utf-8")
    return copies


def test_migrate_when_same_with_stale_schema(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンが同じでも、中身が違うスキーマの複製を書き直して返却する（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: V0140_APPLIED_ALL})
    copies = _place_schema_copies(root, "docs.schema.json")
    patch_plugin_version(V0140)
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.steps == []
    assert report.recorded is None
    assert report.source_files == [".mindstella/schemas/docs.schema.json"]
    assert (copies / "docs.schema.json").read_bytes() == (
        store.SCHEMA_DIR / "docs.schema.json"
    ).read_bytes()
    assert (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8") == V0140_APPLIED_ALL
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before


def test_migrate_when_schema_synced_after_steps(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """手順を適用してバージョンを書き込んだ後に、スキーマの複製をそろえる（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v0.13.0\n"})
    copies = _place_schema_copies(root, "docs.schema.json")
    monkeypatch.setattr(migrator, "MIGRATIONS_DIR", _migrations_dir(tmp_path, SUMMARY_STEPS))
    patch_plugin_version(V0140)
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert str(report.recorded) == V0140
    assert ".mindstella/schemas/docs.schema.json" in report.source_files
    assert (copies / "docs.schema.json").read_bytes() == (
        store.SCHEMA_DIR / "docs.schema.json"
    ).read_bytes()


def test_migrate_when_same_without_write_dates(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion
) -> None:
    """バージョンが同じでも、配信の設定の write_dates を持たない行に false を追加する（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: V0140_APPLIED_ALL})
    _place_schema_copies(root, None)
    config = store.build_source_config("mindstella-a-123456", "a")
    for row in payload_helpers.rows(config["documents"]):
        row.pop("write_dates")
    write_yaml(root / RECORD_DIR / "project-index.yaml", config)
    patch_plugin_version(V0140)
    config_before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    report = migrator.migrate(root)
    # 検証
    assert report.source_files == [".mindstella/project-index.yaml"]
    assert (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8") == V0140_APPLIED_ALL
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == config_before


# 何もしない手順 1 つ（計画と数えるだけに使用する）
NOOP_STEP = "  - op: set_default\n    file: .mindstella/config.yaml\n    each_item: false\n    key: summary\n    ask: 話し合いの題名\n"


def _versioned_migrations(base: Path, counts: dict[str, int]) -> Path:
    """バージョンごとに引き渡した数の手順を持つ手順の配置先を base の下に作って返却する。"""
    for version, count in counts.items():
        folder = base / "migrations" / version
        (folder / "scripts").mkdir(parents=True)
        (folder / STEPS_FILE).write_text("steps:\n" + NOOP_STEP * count, encoding="utf-8")
    return base / "migrations"


@pytest.mark.parametrize(
    ("version_text", "expected"),
    [
        pytest.param("v0.14.0\n1\n", [2, 3], id="applied_one"),
        pytest.param("v0.14.0\n", [1, 2, 3], id="no_second_line"),
        pytest.param("v0.14.0\n3\n", [], id="applied_all"),
    ],
)
def test_plan_migration_when_steps_added_to_same_version(
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
    tmp_path: Path,
    version_text: str,
    expected: list[int],
) -> None:
    """同じバージョンに後から追加した手順を集める（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: version_text})
    patch_plugin_version("v0.14.0")
    migrations = _versioned_migrations(tmp_path / "steps", {"v0.14.0": 3})
    # 実行
    report = migrator.plan_migration(root, migrations_dir=migrations)
    # 検証
    assert [(str(step.version), step.index) for step in report.steps] == [
        ("v0.14.0", index) for index in expected
    ]


def test_plan_migration_when_older_with_applied(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion, tmp_path: Path
) -> None:
    """旧バージョンの残りの手順の後に、後のバージョンの手順を並べる（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v0.1.0\n1\n"})
    patch_plugin_version("v0.2.0")
    migrations = _versioned_migrations(tmp_path / "steps", {"v0.1.0": 2, "v0.2.0": 1})
    # 実行
    report = migrator.plan_migration(root, migrations_dir=migrations)
    # 検証
    assert [(str(step.version), step.index) for step in report.steps] == [
        ("v0.1.0", 2),
        ("v0.2.0", 1),
    ]


def test_plan_migration_when_older_without_applied(
    make_workspace: MakeWorkspace, patch_plugin_version: PatchPluginVersion, tmp_path: Path
) -> None:
    """2 行目を持たない v0.14.0 より前のバージョンは、そのバージョンの手順を当て直さない（正常系）。"""
    # 準備
    root = make_workspace(raw_files={VERSION_FILE: "v0.13.0\n"})
    patch_plugin_version("v0.14.0")
    migrations = _versioned_migrations(tmp_path / "steps", {"v0.13.0": 2, "v0.14.0": 1})
    # 実行
    report = migrator.plan_migration(root, migrations_dir=migrations)
    # 検証
    assert [(str(step.version), step.index) for step in report.steps] == [("v0.14.0", 1)]


@pytest.mark.parametrize(("counts", "expected"), [({"v0.2.0": 3}, 3), ({}, 0)])
def test_count_steps(tmp_path: Path, counts: dict[str, int], expected: int) -> None:
    """手順の数を返却する（正常系）。"""
    # 準備
    migrations = _versioned_migrations(tmp_path / "steps", counts)
    migrations.mkdir(parents=True, exist_ok=True)
    # 実行
    count = migrator.count_steps(Version(0, 2, 0), migrations_dir=migrations)
    # 検証
    assert count == expected


def test_record_version_writes_applied(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """バージョンのフォルダの手順の数を 2 行目に書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    expected = migrator.count_steps(Version(0, 14, 0))
    missing = make_workspace(make_item("D-1"), name="missing")
    # 実行
    migrator.record_version(root, to_version=Version(0, 14, 0))
    migrator.record_version(missing, to_version=Version(99, 0, 0))
    # 検証
    lines = (root / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8").splitlines()
    assert lines == ["v0.14.0", str(expected)]
    assert expected == 24
    missing_lines = (missing / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8").splitlines()
    assert missing_lines == ["v99.0.0", "0"]
