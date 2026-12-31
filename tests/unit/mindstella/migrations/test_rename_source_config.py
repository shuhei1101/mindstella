"""migrations/v0.14.0/scripts/rename_source_config.py（配信の設定を改名する変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "rename_source_config.py"

# ワークスペースの直下からの改名する前と後の配信の設定
OLD_PATH = Path(".mindstella") / "dev-docs.yaml"
NEW_PATH = Path(".mindstella") / "project-index.yaml"


@pytest.fixture
def rename_source_config(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_rename_source_config", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _write(root: Path, relative: Path, text: str | None) -> None:
    """ワークスペースのファイルに中身を書き込む。text が None なら記録のフォルダだけを作る。"""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    # 中身を持たないファイルは作らない
    if text is not None:
        path.write_text(text, encoding="utf-8")


def _read(root: Path, relative: Path) -> str | None:
    """ファイルの中身を返却する。ファイルが無ければ None を返却する。"""
    path = root / relative
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def test_migrate(rename_source_config: MigrationScript, tmp_path: Path) -> None:
    """配信の設定を中身を変えずに改名する（正常系）。"""
    # 準備
    _write(tmp_path, OLD_PATH, "documents:\n  - id: decisions\n")
    # 実行
    changed = rename_source_config.migrate(tmp_path)
    # 検証
    assert _read(tmp_path, NEW_PATH) == "documents:\n  - id: decisions\n"
    assert _read(tmp_path, OLD_PATH) is None
    assert changed == [".mindstella/dev-docs.yaml", ".mindstella/project-index.yaml"]


@pytest.mark.parametrize(
    "new_text",
    [
        pytest.param("documents: []\n", id="renamed"),
        pytest.param(None, id="no_config"),
    ],
)
def test_migrate_when_already_current(
    rename_source_config: MigrationScript, tmp_path: Path, new_text: str | None
) -> None:
    """もう一度当てても変わらない（正常系）。"""
    # 準備
    _write(tmp_path, NEW_PATH, new_text)
    # 実行
    changed = rename_source_config.migrate(tmp_path)
    # 検証
    assert changed == []
    assert _read(tmp_path, OLD_PATH) is None
    assert _read(tmp_path, NEW_PATH) == new_text


def test_migrate_when_both_exist(rename_source_config: MigrationScript, tmp_path: Path) -> None:
    """両方あれば何も改名せずに失敗する（異常系）。"""
    # 準備
    _write(tmp_path, OLD_PATH, "documents:\n  - id: old\n")
    _write(tmp_path, NEW_PATH, "documents:\n  - id: new\n")
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"dev-docs\.yaml.*project-index\.yaml"):
        rename_source_config.migrate(tmp_path)
    assert _read(tmp_path, OLD_PATH) == "documents:\n  - id: old\n"
    assert _read(tmp_path, NEW_PATH) == "documents:\n  - id: new\n"
