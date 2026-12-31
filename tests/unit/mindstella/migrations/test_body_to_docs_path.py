"""migrations/v0.13.0/scripts/body_to_docs_path.py（本文のパスを docs/ から書き込む変換）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml
from migration_helpers import MigrationScript, load_migration_script

from json_values import as_dict, as_dicts
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import MakeItem, MakeWorkspace, SnapshotTree


@pytest.fixture
def body_to_docs_path(scripts_dir: Path) -> MigrationScript:
    """v0.13.0 の body_to_docs_path.py を読み込んで返却する。"""
    return load_migration_script(scripts_dir, "v0.13.0", "body_to_docs_path")


def _items(root: Path) -> list[dict[str, object]]:
    """decisions.yaml の items を読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))["items"])


def test_body_to_docs_path(
    body_to_docs_path: MigrationScript,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
) -> None:
    """ファイル名だけの body を docs/ からのパスにする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="D-1.md"),
        make_item("D-2", body="docs/D-2.md"),
        make_item("D-3"),
        with_history=False,
    )
    # 実行
    changed = body_to_docs_path.migrate(root)
    after_first = snapshot_tree(root)
    changed_twice = body_to_docs_path.migrate(root)
    # 検証
    assert changed == [f"{RECORD_DIR}/decisions.yaml"]
    d1, d2, d3 = _items(root)
    assert d1["body"] == "docs/D-1.md"
    assert d2["body"] == "docs/D-2.md"
    assert "body" not in d3
    assert changed_twice == []
    assert snapshot_tree(root) == after_first
