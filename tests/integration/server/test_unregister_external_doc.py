"""unregister_external_doc（外部の資料の登録の解除）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from external_source_fixtures import external_item
from json_values import as_dict, as_dicts
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import CallTool, MakeItem, MakeWorkspace

# 呼ぶ前と同じであるべき記録のファイル（記録のフォルダからのパス）
UNCHANGED_FILES = ("docs.yaml", "favorites.yaml")


def _write_favorites(root: Path, ids: list[str]) -> None:
    """favorites.yaml に ID の並びを書き込む。"""
    items = [{"id": item_id, "added": "2026-12-11T00:00:00+00:00"} for item_id in ids]
    (root / RECORD_DIR / "favorites.yaml").write_text(
        yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _record_files(root: Path) -> dict[str, bytes]:
    """docs.yaml と favorites.yaml の中身を返却する。"""
    return {name: (root / RECORD_DIR / name).read_bytes() for name in UNCHANGED_FILES}


def _workspace(make_workspace: MakeWorkspace, make_item: MakeItem, *extra: dict[str, object]) -> Path:
    """外部の資料 A-1・ワークスペースの資料 A-2 を持ち、A-1 をお気に入りにしたワークスペースを作る。"""
    root = make_workspace(external_item("A-1"), make_item("A-2"), *extra, bodies={"A-2.mark.md": "資料の本文\n"})
    _write_favorites(root, ["A-1"])
    return root


def test_normal(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """外部の資料とお気に入りの行を削除する（正常系）。"""
    # 準備
    root = _workspace(make_workspace, make_item)
    # 実行
    result = call_tool("unregister_external_doc", workspace=str(root), id="A-1")
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"id": "A-1", "unfavorited": True}
    docs = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8"))))["items"])
    assert [item["id"] for item in docs] == ["A-2"]
    favorites = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "favorites.yaml").read_text(encoding="utf-8"))))["items"]
    assert favorites == []


def test_error_when_not_external(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """本文を持つ資料の解除を断る（異常系）。"""
    # 準備
    root = _workspace(make_workspace, make_item)
    before = _record_files(root)
    # 実行
    result = call_tool("unregister_external_doc", workspace=str(root), id="A-2")
    # 検証
    assert result.is_error is True
    assert "A-2" in result.text
    assert "delete_docs" in result.text
    assert _record_files(root) == before


def test_error_when_referenced(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """ほかの項目が指している外部の資料の解除を断る（異常系）。"""
    # 準備
    root = _workspace(make_workspace, make_item, make_item("D-1", related=[{"to": "A-1", "type": "see_also"}]))
    before = _record_files(root)
    # 実行
    result = call_tool("unregister_external_doc", workspace=str(root), id="A-1")
    # 検証
    assert result.is_error is True
    assert "D-1" in result.text
    assert _record_files(root) == before


def test_error_when_item_not_found(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """無い ID を断る（異常系）。"""
    # 準備
    root = _workspace(make_workspace, make_item)
    before = _record_files(root)
    # 実行
    result = call_tool("unregister_external_doc", workspace=str(root), id="A-9")
    # 検証
    assert result.is_error is True
    assert "A-9" in result.text
    assert _record_files(root) == before
