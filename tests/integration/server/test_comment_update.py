"""レビュー中のコメントの書き換え（PATCH /api/comments/{id}）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts, as_list, as_str
from workspace_fixtures import RECORD_DIR

from .http_helpers import send_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeComment, MakeItem, MakeWorkspace, WriteComments


def _read_comments(root: Path) -> dict[str, object]:
    """ワークスペースの comments.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "comments.yaml").read_text(encoding="utf-8"))))


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """本文を書き換え、並びとほかのキーは変えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", body="案 A にする"), make_comment("C-2"))
    url = serve_preview(root)
    before = _read_comments(root)
    # 実行
    result = send_json(url, "PATCH", "/api/comments/C-1", {"body": "案 A に決める"})
    # 検証
    assert result.status == 200
    assert result.json()["body"] == "案 A に決める"
    saved = _read_comments(root)
    assert [item["id"] for item in as_dicts(saved["items"])] == ["C-1", "C-2"]
    assert as_list(saved["items"])[0] == {**as_dict(as_list(before["items"])[0]), "body": "案 A に決める"}
    assert as_list(saved["items"])[1] == as_list(before["items"])[1]


def test_normal_when_remove_location(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """箇所を解除して項目へのコメントにする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"), bodies={"A-1.mark.md": "1 行目\n2 行目\n3 行目\n4 行目\n5 行目"}
    )
    loc = {"kind": "body", "quote": "5 行目", "prefix": "4 行目", "suffix": ""}
    write_comments(root, make_comment("C-1", target="A-1", loc=loc))
    url = serve_preview(root)
    # 実行
    result = send_json(url, "PATCH", "/api/comments/C-1", {"loc": None})
    # 検証
    assert result.status == 200
    assert result.json()["loc"] is None
    item = as_dict(as_list(_read_comments(root)["items"])[0])
    assert "loc" not in item
    assert item["target"] == "A-1"


def test_error_when_body_empty(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """空白だけの本文には書き換えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = send_json(url, "PATCH", "/api/comments/C-1", {"body": "  "})
    # 検証
    assert result.status == 400
    assert "body" in as_str(result.json()["detail"])
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """別のサイトのページからの書き換えは受けない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = send_json(
        url,
        "PATCH",
        "/api/comments/C-1",
        {"body": "案 A に決める"},
        headers={"Origin": "https://attacker.example"},
    )
    # 検証
    assert result.status == 403
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_error_when_comment_not_found(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """レビュー中に無い ID は書き換えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1"))
    url = serve_preview(root)
    before = (root / RECORD_DIR / "comments.yaml").read_bytes()
    # 実行
    result = send_json(url, "PATCH", "/api/comments/C-9", {"body": "案 A に決める"})
    # 検証
    assert result.status == 404
    assert "C-9" in as_str(result.json()["detail"])
    assert (root / RECORD_DIR / "comments.yaml").read_bytes() == before


def test_normal_when_choice_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
    serve_preview: Callable[[Path], str],
) -> None:
    """案の選択の記号を書き換え、向けた検討事項は変えない（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    choice = make_comment("C-1", choice={"key": "A"})
    del choice["body"]
    write_comments(root, choice)
    url = serve_preview(root)
    decisions_before = (root / RECORD_DIR / "decisions.yaml").read_bytes()
    # 実行
    result = send_json(url, "PATCH", "/api/comments/C-1", {"choice": {"key": "B"}})
    # 検証
    assert result.status == 200
    assert as_dict(result.json()["choice"])["key"] == "B"
    [item] = as_list(_read_comments(root)["items"])
    assert (as_dict(item)["target"], as_dict(item)["choice"]) == ("D-1", {"key": "B"})
    assert "body" not in as_dict(item)
    assert (root / RECORD_DIR / "decisions.yaml").read_bytes() == decisions_before
