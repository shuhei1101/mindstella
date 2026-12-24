"""画面からのお気に入りの登録・解除（POST /api/favorites）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import RECORD_DIR

from .http_helpers import EventStream, HttpResult, http_request, send_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import LockDirs, MakeItem, MakeWorkspace, SnapshotTree

# 画面からのお気に入りの登録・解除のパス
FAVORITES_PATH = "/api/favorites"

# 書き換えてから通知が届くまでを待つ上限秒数
CHANGED_WITHIN_SEC = 2

# お気に入りのファイルの記録のフォルダからのパス
FAVORITES_FILE = "favorites.yaml"


def _post(url: str, payload: dict[str, object], **headers: str) -> HttpResult:
    """お気に入りの登録・解除を POST する。"""
    return send_json(url, "POST", FAVORITES_PATH, payload, headers=headers)


def _favorites_path(root: Path) -> Path:
    """ワークスペースの favorites.yaml のパスを返却する。"""
    return root / RECORD_DIR / FAVORITES_FILE


def _write_favorites(root: Path, ids: list[str]) -> None:
    """favorites.yaml に ID の並びを書き込む。"""
    items = [{"id": item_id, "added": "2026-11-28T00:00:00+00:00"} for item_id in ids]
    _favorites_path(root).write_text(yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _read_ids(root: Path) -> list[str]:
    """favorites.yaml の ID の並びを読み込む。"""
    return [as_str(row["id"]) for row in as_dicts(as_dict(cast("object", yaml.safe_load(_favorites_path(root).read_text(encoding="utf-8"))))["items"])]


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
    snapshot_tree: SnapshotTree,
) -> None:
    """項目を登録し、書き換えの通知を送信する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), make_item("A-2"), make_item("A-3"))
    _write_favorites(root, ["A-1"])
    before = snapshot_tree(root)
    url = serve_preview(root)
    stream = open_events(url)
    # 実行
    result = _post(url, {"id": "A-3", "favorite": True})
    # 検証
    assert result.status == 200
    assert result.json() == {"favorites": ["A-1", "A-3"]}
    assert _read_ids(root) == ["A-1", "A-3"]
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True
    after = snapshot_tree(root)
    unchanged = (".mindstella/docs.yaml", ".mindstella/history.yaml", ".mindstella/changes.yaml")
    assert {name: after.get(name) for name in unchanged} == {name: before.get(name) for name in unchanged}


@pytest.mark.parametrize(
    ("payload", "key"),
    [
        pytest.param({"id": "", "favorite": True}, "id", id="empty_id"),
        pytest.param({"id": "A-1", "favorite": "yes"}, "favorite", id="favorite_not_bool"),
        pytest.param({"id": "A-1", "favorite": True, "note": "メモ"}, "note", id="unknown_key"),
    ],
)
def test_error_when_value_invalid(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    payload: dict[str, object],
    key: str,
) -> None:
    """空の ID・真偽値でない favorite・受け付けないキーは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post(url, payload)
    # 検証
    assert result.status == 400
    assert key in as_str(result.json()["detail"])
    assert not _favorites_path(root).exists()


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """別のサイトのページからは書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post(url, {"id": "A-1", "favorite": True}, Origin="https://attacker.example")
    # 検証
    assert result.status == 403
    assert not _favorites_path(root).exists()


def test_error_when_item_not_found(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """記録に無い ID の登録を拒む（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    _write_favorites(root, ["A-1"])
    before = _favorites_path(root).read_bytes()
    url = serve_preview(root)
    # 実行
    result = _post(url, {"id": "A-9", "favorite": True})
    # 検証
    assert result.status == 404
    assert "A-9" in as_str(result.json()["detail"])
    assert _favorites_path(root).read_bytes() == before


def test_error_when_content_type_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """JSON でない本文は読み込まずに書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = http_request(
        url,
        FAVORITES_PATH,
        method="POST",
        headers={"Content-Type": "text/plain"},
        body='{"id": "A-1", "favorite": true}',
    )
    # 検証
    assert result.status == 415
    assert not _favorites_path(root).exists()


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    lock_dirs: LockDirs,
) -> None:
    """ワークスペースのフォルダに書き込めないと、理由を返却して何も変えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    lock_dirs(root / RECORD_DIR)
    # 実行
    result = _post(url, {"id": "A-1", "favorite": True})
    # 検証
    assert result.status == 500
    detail = as_str(result.json()["detail"])
    assert str(root) in detail
    assert "Traceback" not in detail
    assert not _favorites_path(root).exists()
