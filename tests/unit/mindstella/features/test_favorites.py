"""favorites.py（ワークスペースのお気に入りの読み取りと登録・解除）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts
from mindstella.features import favorites
from mindstella.shared.errors import (
    ItemNotFoundError,
    SchemaMismatchError,
    SettingsInvalidError,
    WriteFailedError,
)
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import FailingReplace, MakeItem, MakeWorkspace

# お気に入りのファイルの名前
FAVORITES_NAME = "favorites.yaml"

# 行に入れる登録した日時
ADDED_AT = "2026-11-28T00:00:00+00:00"


def _favorites_path(root: Path) -> Path:
    """ワークスペースの favorites.yaml のパスを返却する。"""
    return root / RECORD_DIR / FAVORITES_NAME


def _write_favorites(root: Path, items: list[dict[str, object]]) -> None:
    """favorites.yaml に行の並びを書き込む。"""
    _favorites_path(root).write_text(
        yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def _write_favorites_if_given(root: Path, items: list[dict[str, object]] | None) -> None:
    """行の並びを引き渡されたときだけ favorites.yaml を書き込む（None はファイルを作らない）。"""
    if items is None:
        return
    _write_favorites(root, items)


def _read_items(root: Path) -> list[dict[str, object]]:
    """favorites.yaml の行の並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load(_favorites_path(root).read_text(encoding="utf-8"))))["items"])


def _row(item_id: str) -> dict[str, object]:
    """登録した日時を持つ 1 行を作る。"""
    return {"id": item_id, "added": ADDED_AT}


def _record_files(root: Path) -> dict[str, str]:
    """お気に入り以外の記録のファイルの中身を返却する。"""
    names = ("docs.yaml", "config.yaml", "changes.yaml")
    records = root / RECORD_DIR
    return {name: (records / name).read_text(encoding="utf-8") for name in names if (records / name).is_file()}


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        pytest.param(None, [], id="no_file"),
        pytest.param([_row("A-2"), _row("A-9"), _row("A-1")], ["A-2", "A-9", "A-1"], id="three_rows"),
    ],
)
def test_load_favorites(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    rows: list[dict[str, object]] | None,
    expected: list[str],
) -> None:
    """並びの順に返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    _write_favorites_if_given(root, rows)
    # 実行
    result = favorites.load_favorites(root)
    # 検証
    assert result == expected


def test_load_favorites_when_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """スキーマに合わない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _write_favorites(root, [{**_row("A-1"), "note": "メモ"}])
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as caught:
        favorites.load_favorites(root)
    assert any(FAVORITES_NAME in line for line in caught.value.lines)


def test_set_favorite(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """登録と解除（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    _write_favorites(root, [_row("A-1")])
    before = _record_files(root)
    # 実行
    first = favorites.set_favorite(root, item_id="A-2", favorite=True)
    added_first = _read_items(root)[1]["added"]
    second = favorites.set_favorite(root, item_id="A-1", favorite=False)
    # 検証
    assert first == {"favorites": ["A-1", "A-2"], "changed": True}
    assert second == {"favorites": ["A-2"], "changed": True}
    assert _read_items(root) == [{"id": "A-2", "added": added_first}]
    assert _record_files(root) == before


@pytest.mark.parametrize(
    ("item_id", "favorite"),
    [
        pytest.param("A-1", True, id="favorite_registered"),
        pytest.param("A-2", False, id="unfavorite_missing"),
    ],
)
def test_set_favorite_when_unchanged(
    make_workspace: MakeWorkspace, make_item: MakeItem, item_id: str, *, favorite: bool
) -> None:
    """登録済みの登録と未登録の解除は書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    _write_favorites(root, [_row("A-1")])
    mtime = _favorites_path(root).stat().st_mtime_ns
    # 実行
    result = favorites.set_favorite(root, item_id=item_id, favorite=favorite)
    # 検証
    assert result == {"favorites": ["A-1"], "changed": False}
    assert _favorites_path(root).stat().st_mtime_ns == mtime


def test_set_favorite_when_unfavorite_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """記録に無い ID を解除できる（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _write_favorites(root, [_row("A-1"), _row("A-9")])
    # 実行
    result = favorites.set_favorite(root, item_id="A-9", favorite=False)
    # 検証
    assert result == {"favorites": ["A-1"], "changed": True}


def test_set_favorite_when_item_not_found(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """記録に無い ID の登録を拒む（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    # 実行・検証
    with pytest.raises(ItemNotFoundError, match="A-9"):
        favorites.set_favorite(root, item_id="A-9", favorite=True)
    assert not _favorites_path(root).exists()


def test_set_favorite_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
) -> None:
    """置き換えに失敗しても前の中身を残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"))
    _write_favorites(root, [_row("A-1")])
    monkeypatch.setattr(favorites.os, "replace", failing_replace(FAVORITES_NAME))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        favorites.set_favorite(root, item_id="A-2", favorite=True)
    assert _read_items(root) == [_row("A-1")]
    assert sorted(path.name for path in (root / RECORD_DIR).glob(f"{FAVORITES_NAME}*")) == [FAVORITES_NAME]


def test_set_favorite_from_preview(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """登録して favorites だけを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-3"))
    _write_favorites(root, [_row("A-1")])
    # 実行
    result = favorites.set_favorite_from_preview(root, {"id": "A-3", "favorite": True})
    # 検証
    assert result == {"favorites": ["A-1", "A-3"]}


@pytest.mark.parametrize(
    ("body", "key"),
    [
        pytest.param({"id": "", "favorite": True}, "id", id="empty_id"),
        pytest.param({"id": "A-1", "favorite": "yes"}, "favorite", id="favorite_not_bool"),
        pytest.param({"id": "A-1", "favorite": True, "note": "メモ"}, "note", id="unknown_key"),
    ],
)
def test_set_favorite_from_preview_when_body_invalid(
    make_workspace: MakeWorkspace, make_item: MakeItem, body: dict[str, object], key: str
) -> None:
    """合わない本文は書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    # 実行・検証
    with pytest.raises(SettingsInvalidError, match=key):
        favorites.set_favorite_from_preview(root, body)
    assert not _favorites_path(root).exists()
