"""書き込みかけの保存（PUT /api/drafts）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import RECORD_DIR

from .http_helpers import http_request, send_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import (
        MakeDraft,
        MakeItem,
        MakeThread,
        MakeWorkspace,
        WriteDrafts,
        WriteThreads,
    )

# 書き込みかけの保存のパス
DRAFTS_PATH = "/api/drafts"


def _read_drafts(root: Path) -> list[dict[str, object]]:
    """ワークスペースの書き込みかけの並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "drafts.yaml").read_text(encoding="utf-8"))))["items"])


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """向けた先ごとに書き込みかけを保ち、同じ向けた先は上書きする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    first = send_json(url, "PUT", DRAFTS_PATH, {"target": "D-1", "body": "案 B"})
    second = send_json(url, "PUT", DRAFTS_PATH, {"target": "D-1", "body": "案 B も見たい"})
    # 検証
    assert (first.status, second.status) == (204, 204)
    drafts = _read_drafts(root)
    assert [(draft["target"], draft["body"]) for draft in drafts] == [("D-1", "案 B も見たい")]
    read = http_request(url, "/api/comments")
    assert [draft["body"] for draft in as_dicts(read.json()["drafts"])] == ["案 B も見たい"]


def test_normal_when_empty_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_draft: MakeDraft,
    write_drafts: WriteDrafts,
    serve_preview: Callable[[Path], str],
) -> None:
    """空の本文はその向けた先の書き込みかけを削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_drafts(root, make_draft(target="D-1"))
    url = serve_preview(root)
    # 実行
    result = send_json(url, "PUT", DRAFTS_PATH, {"target": "D-1", "body": ""})
    # 検証
    assert result.status == 204
    assert [draft for draft in _read_drafts(root) if draft.get("target") == "D-1"] == []


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """別のサイトのページからの書き込みかけは保たない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = send_json(
        url,
        "PUT",
        DRAFTS_PATH,
        {"target": "D-1", "body": "案 B"},
        headers={"Origin": "https://attacker.example"},
    )
    # 検証
    assert result.status == 403
    assert not (root / RECORD_DIR / "drafts.yaml").exists()


def test_error_when_target_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """ワークスペースに無い項目への書き込みかけは保たない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    # 実行
    result = send_json(url, "PUT", DRAFTS_PATH, {"target": "D-99", "body": "x"})
    # 検証
    assert result.status == 404
    assert "D-99" in as_str(result.json()["detail"])
    assert not (root / RECORD_DIR / "drafts.yaml").exists()


def test_normal_when_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    serve_preview: Callable[[Path], str],
) -> None:
    """スレッドごとに返信の書き込みかけを保つ（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1"), make_thread("TH-2"))
    url = serve_preview(root)
    # 実行
    first = send_json(url, "PUT", DRAFTS_PATH, {"thread": "TH-1", "body": "案 B も"})
    second = send_json(url, "PUT", DRAFTS_PATH, {"thread": "TH-2", "body": "後で読む"})
    # 検証
    assert (first.status, second.status) == (204, 204)
    drafts = _read_drafts(root)
    assert [(draft["thread"], draft["body"]) for draft in drafts] == [
        ("TH-1", "案 B も"),
        ("TH-2", "後で読む"),
    ]
    assert all({"target", "loc"}.isdisjoint(draft) for draft in drafts)
    read = http_request(url, "/api/comments")
    assert [(draft["thread"], draft["body"]) for draft in as_dicts(read.json()["drafts"])] == [
        ("TH-1", "案 B も"),
        ("TH-2", "後で読む"),
    ]
