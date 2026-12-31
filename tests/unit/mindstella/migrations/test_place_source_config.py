"""migrations/v0.13.0/scripts/place_source_config.py（記録の配信の設定を配置する変換）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from migration_helpers import MigrationScript, load_migration_script
from mindstella.shared import store
from mindstella.shared.workspace_id import workspace_id_for
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import MakeWorkspace

# プラグインの種類ごとの 7 つのスキーマと共通のスキーマ
SCHEMA_NAMES = [
    "common.schema.json",
    "decisions.schema.json",
    "docs.schema.json",
    "logs.schema.json",
    "notes.schema.json",
    "research.schema.json",
    "tasks.schema.json",
    "terms.schema.json",
]

# 利用者が書き換えた配信の設定
EDITED_CONFIG = "version: '3'\nname: 書き換えた配信\n"


@pytest.fixture
def place_source_config(plugin_dir: Path) -> MigrationScript:
    """v0.13.0 の place_source_config.py を読み込んで返却する。"""
    return load_migration_script(plugin_dir, "v0.13.0", "place_source_config")


def _schema_texts(folder: Path) -> dict[str, str]:
    """フォルダの 8 つのスキーマの中身を返却する。"""
    return {name: (folder / name).read_text(encoding="utf-8") for name in SCHEMA_NAMES}


def test_place_source_config(
    place_source_config: MigrationScript, make_workspace: MakeWorkspace, plugin_dir: Path
) -> None:
    """設定が無ければ作り、スキーマを置き換える（正常系）。"""
    # 準備
    root = make_workspace(with_history=False)
    # 実行
    place_source_config.migrate(root)
    # 検証
    records = root / RECORD_DIR
    assert cast("object", yaml.safe_load((records / "dev-docs.yaml").read_text(encoding="utf-8"))) == (
        store.build_source_config(workspace_id_for(root), "要件出しのスキル mindmap を設計する")
    )
    assert sorted(path.name for path in (records / "schemas").iterdir()) == SCHEMA_NAMES
    assert _schema_texts(records / "schemas") == _schema_texts(plugin_dir / "schemas")


def test_place_source_config_when_config_exists(
    place_source_config: MigrationScript, make_workspace: MakeWorkspace, plugin_dir: Path
) -> None:
    """既にある設定は書き換えない（正常系）。"""
    # 準備
    root = make_workspace(raw_files={"dev-docs.yaml": EDITED_CONFIG}, with_history=False)
    # 実行
    place_source_config.migrate(root)
    # 検証
    records = root / RECORD_DIR
    assert (records / "dev-docs.yaml").read_text(encoding="utf-8") == EDITED_CONFIG
    assert _schema_texts(records / "schemas") == _schema_texts(plugin_dir / "schemas")


@pytest.mark.parametrize(
    ("has_id", "raw_files"),
    [
        pytest.param(False, {}, id="no-id"),
        pytest.param(False, {"dev-docs.yaml": EDITED_CONFIG}, id="no-id-with-config"),
        pytest.param(True, {}, id="with-id"),
    ],
)
def test_place_source_config_records_id(
    *,
    has_id: bool,
    raw_files: dict[str, str],
    place_source_config: MigrationScript,
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
) -> None:
    """設定に ID が無ければ記録する（正常系）。"""
    # 準備
    settings = {"id": "mindstella-既存-abcdef", **valid_settings} if has_id else valid_settings
    root = make_workspace(settings=settings, raw_files=raw_files, with_history=False)
    settings_path = root / RECORD_DIR / "config.yaml"
    before = settings_path.read_bytes()
    # 実行
    written = place_source_config.migrate(root)
    # 検証
    if has_id:
        assert settings_path.read_bytes() == before
        assert f"{RECORD_DIR}/config.yaml" not in written
    else:
        assert cast("object", yaml.safe_load(settings_path.read_text(encoding="utf-8"))) == {
            **valid_settings,
            "id": workspace_id_for(root),
        }
        assert f"{RECORD_DIR}/config.yaml" in written
