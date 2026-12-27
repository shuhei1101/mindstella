"""ルールの読み取り（GET /api/rules/{rule}）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from json_values import as_str
from rule_file_helpers import (
    LOCAL_RULE_FILE,
    ORIGINAL_BODY,
    ORIGINAL_PATH,
    WORKSPACE_RULE_FILE,
    link_original,
)

from .http_helpers import http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeWorkspace, SnapshotTree

# ローカルルールとワークスペースルールの読み取りのパス
LOCAL_PATH = "/api/rules/local"
WORKSPACE_PATH = "/api/rules/workspace"

# 決まり R1 の 1 行の表を持つ CLAUDE.local.md
LOCAL_RULE_R1 = (
    "# ローカルルール\n\n"
    "| 区分 | ルール | 削除条件 |\n"
    "| --- | --- | --- |\n"
    "| 検討事項 | 案は 3 つまで | D-1 を決めた |\n"
)


def test_normal(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    snapshot_tree: SnapshotTree,
) -> None:
    """指定したルールのファイルの本文を、そのまま返却する（正常系）。"""
    # 準備
    root = make_workspace()
    (root / LOCAL_RULE_FILE).write_text(LOCAL_RULE_R1, encoding="utf-8")
    original = link_original(root, tmp_path / "repository")
    url = serve_preview(root)
    before = snapshot_tree(root)
    # 実行
    local = http_request(url, LOCAL_PATH)
    workspace = http_request(url, WORKSPACE_PATH)
    # 検証
    assert (local.status, workspace.status) == (200, 200)
    assert local.json() == {
        "content": LOCAL_RULE_R1,
        "path": f"{root}/CLAUDE.local.md",
        "state": "file",
        "link_to": None,
    }
    assert workspace.json() == {
        "content": ORIGINAL_BODY,
        "path": f"{root}/CLAUDE.md",
        "state": "linked",
        "link_to": str(original),
    }
    assert snapshot_tree(root) == before
    assert original.read_text(encoding="utf-8") == ORIGINAL_BODY


@pytest.mark.parametrize(
    ("path", "file_name"),
    [
        pytest.param(LOCAL_PATH, LOCAL_RULE_FILE, id="local"),
        pytest.param(WORKSPACE_PATH, WORKSPACE_RULE_FILE, id="workspace"),
    ],
)
def test_normal_when_missing(
    make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str], path: str, file_name: str
) -> None:
    """ファイルが無ければ missing を返却し、ファイルは作らない（正常系）。"""
    # 準備
    root = make_workspace()
    url = serve_preview(root)
    # 実行
    result = http_request(url, path)
    # 検証
    assert result.status == 200
    assert result.json() == {"content": None, "path": f"{root}/{file_name}", "state": "missing", "link_to": None}
    assert not (root / LOCAL_RULE_FILE).exists()
    assert not (root / WORKSPACE_RULE_FILE).exists()


def _regular_file(root: Path, _outside: Path) -> None:
    """直下の CLAUDE.md を通常のファイルにする。"""
    (root / WORKSPACE_RULE_FILE).write_text("# 家計簿アプリ\n", encoding="utf-8")


def _other_link(root: Path, outside: Path) -> None:
    """直下の CLAUDE.md を、原本でないファイルを指すリンクにする。"""
    outside.mkdir()
    (outside / "other.md").write_text("# 別の決まり\n", encoding="utf-8")
    (root / WORKSPACE_RULE_FILE).symlink_to(outside / "other.md")


def _broken_link(root: Path, outside: Path) -> None:
    """直下の CLAUDE.md を、無くなった原本を指すリンクにする。"""
    link_original(root, outside).unlink()


@pytest.mark.parametrize(
    ("place", "state", "content", "link_name"),
    [
        pytest.param(_regular_file, "file", "# 家計簿アプリ\n", None, id="regular-file"),
        pytest.param(_other_link, "file", "# 別の決まり\n", "other.md", id="other-link"),
        pytest.param(_broken_link, "broken", None, ORIGINAL_PATH, id="broken-link"),
    ],
)
def test_normal_when_not_linked(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    place: Callable[[Path, Path], None],
    state: str,
    content: str | None,
    link_name: str | None,
) -> None:
    """通常のファイルとほかのファイルを指すリンクは file、参照先の無いリンクは broken を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    outside = tmp_path / "outside"
    place(root, outside)
    url = serve_preview(root)
    # 実行
    result = http_request(url, WORKSPACE_PATH)
    # 検証
    assert result.status == 200
    assert result.json() == {
        "content": content,
        "path": f"{root}/CLAUDE.md",
        "state": state,
        "link_to": link_name and f"{outside}/{link_name}",
    }


def test_normal_when_import_line(
    tmp_path: Path, make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """取り込みの行を、取り込み先の本文に置き換えずに返却する（正常系）。"""
    # 準備
    root = make_workspace()
    shared = tmp_path / "shared.md"
    shared.write_text("- 決まり R1\n", encoding="utf-8")
    body = f"@{shared}\n\n{LOCAL_RULE_R1}"
    (root / LOCAL_RULE_FILE).write_text(body, encoding="utf-8")
    url = serve_preview(root)
    # 実行
    result = http_request(url, LOCAL_PATH)
    # 検証
    assert result.status == 200
    assert result.json()["content"] == body
    assert "決まり R1" not in as_str(result.json()["content"])


def test_error_when_not_utf8(
    tmp_path: Path, make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """UTF-8 として解釈できないファイルは返却せず、参照できない理由を返却する。もう一方のルールは参照できる（異常系）。"""
    # 準備
    root = make_workspace()
    (root / LOCAL_RULE_FILE).write_bytes(b"\xff\xfe\x00broken")
    link_original(root, tmp_path / "repository")
    url = serve_preview(root)
    # 実行
    local = http_request(url, LOCAL_PATH)
    workspace = http_request(url, WORKSPACE_PATH)
    # 検証
    assert local.status == 500
    assert local.headers["content-type"].startswith("application/problem+json")
    detail = as_str(local.json()["detail"])
    assert str(root / LOCAL_RULE_FILE) in detail
    assert "utf-8" in detail
    assert "Traceback" not in detail
    assert workspace.status == 200
    assert workspace.json()["content"] == ORIGINAL_BODY


def test_error_when_unknown_rule(
    tmp_path: Path, make_workspace: MakeWorkspace, serve_preview: Callable[[Path], str]
) -> None:
    """受け付けない rule には 404 を返却し、ファイルを参照しない（異常系）。"""
    # 準備
    root = make_workspace()
    (root / LOCAL_RULE_FILE).write_text(LOCAL_RULE_R1, encoding="utf-8")
    link_original(root, tmp_path / "repository")
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/rules/unknown")
    # 検証
    assert result.status == 404
    assert "unknown" in as_str(result.json()["detail"])
