"""migrations/v0.14.0/scripts/removed_kinds_to_plural.py（削除した項目の種類を複数形にする変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_list

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "removed_kinds_to_plural.py"

# ワークスペースの直下からの書き換えのまとまりのファイル
CHANGES_PATH = Path(".mindstella") / "changes.yaml"

# 単数形の種類を持つ書き換えのまとまり
CHANGES = {
    "pending": {
        "added": [],
        "changed": [],
        "removed": [{"id": "N-2", "kind": "note", "title": "重複したメモ"}],
    },
    "sets": [
        {"id": "V-1", "at": "2026-11-01T00:00:00+00:00", "added": ["D-1"]},
        {
            "id": "V-2",
            "at": "2026-11-02T00:00:00+00:00",
            "removed": [
                {"id": "D-3", "kind": "decision", "title": "削除した検討事項"},
                {"id": "R-1", "kind": "research", "title": "削除した調査"},
            ],
        },
    ],
}


@pytest.fixture
def removed_kinds_to_plural(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_removed_kinds_to_plural", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _write(root: Path, text: str | None) -> Path:
    """書き換えのまとまりのファイルに中身を書き込んで、そのパスを返却する。text が None なら書き込まない。"""
    path = root / CHANGES_PATH
    # ファイルを持たないワークスペースは、記録のフォルダだけを作る
    path.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


def _read(path: Path) -> str | None:
    """ファイルの中身を返却する。ファイルが無ければ None を返却する。"""
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def _dump(data: object) -> str:
    """記録と同じ記載方法の YAML にする。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def test_migrate(removed_kinds_to_plural: MigrationScript, tmp_path: Path) -> None:
    """まだまとめていない変更とまとまりの削除した項目の種類を複数形にする（正常系）。"""
    # 準備
    path = _write(tmp_path, _dump(CHANGES))
    # 実行
    changed = removed_kinds_to_plural.migrate(tmp_path)
    # 検証（ほかのキーと並びは変えない）
    saved = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    assert changed == [".mindstella/changes.yaml"]
    assert saved == {
        "pending": {
            "added": [],
            "changed": [],
            "removed": [{"id": "N-2", "kind": "notes", "title": "重複したメモ"}],
        },
        "sets": [
            {"id": "V-1", "at": "2026-11-01T00:00:00+00:00", "added": ["D-1"]},
            {
                "id": "V-2",
                "at": "2026-11-02T00:00:00+00:00",
                "removed": [
                    {"id": "D-3", "kind": "decisions", "title": "削除した検討事項"},
                    {"id": "R-1", "kind": "research", "title": "削除した調査"},
                ],
            },
        ],
    }
    assert list(as_dict(as_list(as_dict(saved["pending"])["removed"])[0])) == ["id", "kind", "title"]


def _prepare_without_removed(module: MigrationScript, root: Path) -> Path:
    """削除した項目を持たない書き換えのまとまりを書き込む。"""
    return _write(
        root,
        "pending:\n  added: []\n  changed: []\n  removed: []\nsets:\n- id: V-1\n  added:\n  - D-1\n",
    )


def _prepare_missing(module: MigrationScript, root: Path) -> Path:
    """記録のフォルダだけを作り、ファイルは書き込まない。"""
    return _write(root, None)


def _prepare_migrated(module: MigrationScript, root: Path) -> Path:
    """単数形の種類を持つ書き換えのまとまりを書き込んで、1 回当てておく。"""
    path = _write(root, _dump(CHANGES))
    module.migrate(root)
    return path


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_without_removed, id="without_removed"),
        pytest.param(_prepare_missing, id="without_file"),
        pytest.param(_prepare_migrated, id="already_migrated"),
    ],
)
def test_migrate_when_no_singular_kinds(
    removed_kinds_to_plural: MigrationScript,
    tmp_path: Path,
    prepare: Callable[[MigrationScript, Path], Path],
) -> None:
    """単数形の種類が無ければ何も記載せず、もう一度当てても変わらない（正常系）。"""
    # 準備
    path = prepare(removed_kinds_to_plural, tmp_path)
    before = _read(path)
    # 実行
    changed = removed_kinds_to_plural.migrate(tmp_path)
    # 検証（無いファイルを作らない）
    assert changed == []
    assert _read(path) == before


def test_migrate_when_invalid_yaml(removed_kinds_to_plural: MigrationScript, tmp_path: Path) -> None:
    """解析できない YAML では何も記載せずに失敗する（異常系）。"""
    # 準備
    text = "pending: [1\n"
    path = _write(tmp_path, text)
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"changes\.yaml"):
        removed_kinds_to_plural.migrate(tmp_path)
    assert path.read_text(encoding="utf-8") == text
