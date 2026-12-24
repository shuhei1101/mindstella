"""set_favorite（お気に入りの登録・解除）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import CallTool, MakeItem, MakeWorkspace

# お気に入りのファイルの名前
FAVORITES_FILE = "favorites.yaml"

# 呼ぶ前と同じであるべき記録のファイル（記録のフォルダからのパス）
UNCHANGED_FILES = ("docs.yaml", "config.yaml", "history.yaml", "changes.yaml")


def _favorites_path(root: Path) -> Path:
    """ワークスペースの favorites.yaml のパスを返却する。"""
    return root / RECORD_DIR / FAVORITES_FILE


def _write_favorites(root: Path, ids: list[str]) -> None:
    """favorites.yaml に ID の並びを書き込む。"""
    items = [{"id": item_id, "added": "2026-11-28T00:00:00+00:00"} for item_id in ids]
    _favorites_path(root).write_text(yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _read_items(root: Path) -> list[dict[str, str]]:
    """favorites.yaml の行の並びを読み込む。"""
    items: list[dict[str, str]] = cast("list[dict[str, str]]", as_dict(cast("object", yaml.safe_load(_favorites_path(root).read_text(encoding="utf-8"))))["items"])
    return items


def _record_files(root: Path) -> dict[str, str | None]:
    """お気に入り以外の記録のファイルの中身を返却する（無いファイルは None）。"""
    records = root / RECORD_DIR
    return {name: (records / name).read_text(encoding="utf-8") if (records / name).is_file() else None for name in UNCHANGED_FILES}


def test_normal(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """項目を登録し、解除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    before = _record_files(root)
    # 実行
    first = call_tool("set_favorite", workspace=str(root), id="A-2", favorite=True)
    registered = _read_items(root)
    second = call_tool("set_favorite", workspace=str(root), id="A-2", favorite=False)
    # 検証
    assert first.is_error is False, first.text
    assert first.data == {"favorites": ["A-2"], "changed": True}
    assert [row["id"] for row in registered] == ["A-2"]
    assert second.is_error is False, second.text
    assert second.data == {"favorites": [], "changed": True}
    assert _read_items(root) == []
    assert _record_files(root) == before


def test_normal_when_unchanged(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """登録済みの登録と未登録の解除は書き込まずに結果を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    _write_favorites(root, ["A-1"])
    before = _favorites_path(root).read_bytes()
    # 実行
    registered = call_tool("set_favorite", workspace=str(root), id="A-1", favorite=True)
    unregistered = call_tool("set_favorite", workspace=str(root), id="A-2", favorite=False)
    # 検証
    assert registered.is_error is False, registered.text
    assert registered.data == {"favorites": ["A-1"], "changed": False}
    assert unregistered.is_error is False, unregistered.text
    assert unregistered.data == {"favorites": ["A-1"], "changed": False}
    assert _favorites_path(root).read_bytes() == before


def test_normal_when_unfavorite_missing(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """項目を削除した後も、残った行を解除できる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _write_favorites(root, ["A-1", "A-9"])
    # 実行
    result = call_tool("set_favorite", workspace=str(root), id="A-9", favorite=False)
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"favorites": ["A-1"], "changed": True}


def test_error_when_item_not_found(make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool) -> None:
    """記録に無い ID の登録を拒む（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _write_favorites(root, ["A-1"])
    before = _favorites_path(root).read_bytes()
    # 実行
    result = call_tool("set_favorite", workspace=str(root), id="A-9", favorite=True)
    # 検証
    assert result.is_error is True
    assert "A-9" in result.text
    assert _favorites_path(root).read_bytes() == before


def test_error_when_workspace_not_found(tmp_path: Path, call_tool: CallTool) -> None:
    """.mindstella/config.yaml が無いフォルダを指すと、何も書き込まずに終わる（異常系）。"""
    # 準備
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = call_tool("set_favorite", workspace=str(root), id="A-1", favorite=True)
    # 検証
    assert result.is_error is True
    assert f"ワークスペースがありません: {root}" in result.text
    assert list(root.iterdir()) == []
