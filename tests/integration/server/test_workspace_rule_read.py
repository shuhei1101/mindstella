"""ワークスペースルールの読み取り（GET /api/workspace-rule）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from json_values import as_str

from .http_helpers import http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeWorkspace, SnapshotTree

# 読み取りのパス
WORKSPACE_RULE_PATH = "/api/workspace-rule"

# 決まり R1・R2 の 2 行の表を持つ CLAUDE.md
WORKSPACE_RULE_R1_R2 = (
    "# ワークスペースルール\n\n"
    "| 対象 | 決まり | 出典 |\n"
    "| --- | --- | --- |\n"
    "| 検討事項 | 案は 3 つまで | D-1 |\n"
    "| 図 | 図は左から右へ描く | S-1 |\n"
)


def test_normal(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
) -> None:
    """CLAUDE.md の本文をそのまま返却し、CLAUDE.md の絶対パスを返却する（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_text(WORKSPACE_RULE_R1_R2, encoding="utf-8")
    url = serve_preview(root)
    before = snapshot_tree(root)
    # 実行
    result = http_request(url, WORKSPACE_RULE_PATH)
    # 検証
    assert result.status == 200
    assert result.json() == {"content": WORKSPACE_RULE_R1_R2, "path": f"{root}/CLAUDE.md"}
    assert snapshot_tree(root) == before


def test_normal_when_missing(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
) -> None:
    """CLAUDE.md が無ければ null と作る場所の絶対パスを返却し、ファイルは作らない（正常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    # 実行
    result = http_request(url, WORKSPACE_RULE_PATH)
    # 検証
    assert result.status == 200
    assert result.json() == {"content": None, "path": f"{root}/CLAUDE.md"}
    assert not (root / "CLAUDE.md").exists()


def test_error_when_not_utf8(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
) -> None:
    """UTF-8 として解釈できない CLAUDE.md は返却せず、参照できない理由を返却する（異常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_bytes(b"\xff\xfe\x00broken")
    url = serve_preview(root)
    # 実行
    result = http_request(url, WORKSPACE_RULE_PATH)
    # 検証
    assert result.status == 500
    assert result.headers["content-type"].startswith("application/problem+json")
    detail = as_str(result.json()["detail"])
    assert str(root / "CLAUDE.md") in detail
    assert "utf-8" in detail
    assert "Traceback" not in detail
