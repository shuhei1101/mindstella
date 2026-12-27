"""CLAUDE.md の本文の読み取り（GET /api/claude-md/{id}）の結合テスト。"""

from __future__ import annotations

import hashlib
import os
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest

from json_values import as_dict, as_str
from rule_file_helpers import LOCAL_RULE_FILE, ORIGINAL_BODY, WORKSPACE_RULE_FILE, link_original

from .applied_claude_md_helpers import CLAUDE_MD_PATH, file_at, link_file, list_files, write_file
from .http_helpers import http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .applied_claude_md_helpers import HomeServer
    from .fixture_types import MakeWorkspace, SnapshotTree

# 決まり R1 の 1 行の表を持つ CLAUDE.local.md
LOCAL_RULE_R1 = (
    "# ローカルルール\n\n"
    "| 区分 | ルール | 削除条件 |\n"
    "| --- | --- | --- |\n"
    "| 検討事項 | 案は 3 つまで | D-1 を決めた |\n"
)

# 決まり R3 を持つ、上のフォルダの CLAUDE.md の原本
ANCESTOR_BODY = "# 制作の決まり\r\n\r\n- 用語をそろえる\n"


@pytest.mark.parametrize(
    ("name", "content"),
    [
        pytest.param("ws/CLAUDE.local.md", LOCAL_RULE_R1, id="local"),
        pytest.param("ws/CLAUDE.md", ORIGINAL_BODY, id="workspace"),
        pytest.param("CLAUDE.md", ANCESTOR_BODY, id="ancestor"),
    ],
)
def test_normal(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    snapshot_tree: SnapshotTree,
    name: str,
    content: str,
) -> None:
    """指定したファイルの本文を、そのまま返却する（正常系）。"""
    # 準備
    home = home_server.home
    root = make_workspace(name="home/ws")
    write_file(root / LOCAL_RULE_FILE, LOCAL_RULE_R1)
    link_original(root, tmp_path / "repository")
    original = tmp_path / "originals" / "ancestor.md"
    original.parent.mkdir()
    original.write_bytes(ANCESTOR_BODY.encode())
    link_file(home / "CLAUDE.md", original)
    url = home_server.serve(root)
    listed = file_at(list_files(url), home / name)
    before = (snapshot_tree(home), snapshot_tree(tmp_path / "repository"), original.read_bytes())
    # 実行
    result = http_request(url, f"{CLAUDE_MD_PATH}/{listed['id']}")
    # 検証
    assert result.status == 200
    assert result.json() == {"file": listed, "content": content}
    assert (snapshot_tree(home), snapshot_tree(tmp_path / "repository"), original.read_bytes()) == before


@pytest.mark.parametrize(
    ("file_id", "file_name"),
    [
        pytest.param("local", LOCAL_RULE_FILE, id="local"),
        pytest.param("workspace", WORKSPACE_RULE_FILE, id="workspace"),
    ],
)
def test_normal_when_missing(
    make_workspace: MakeWorkspace, home_server: HomeServer, file_id: str, file_name: str
) -> None:
    """ファイルが無ければ missing を返却し、ファイルは作らない（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    url = home_server.serve(root)
    # 実行
    result = http_request(url, f"{CLAUDE_MD_PATH}/{file_id}")
    # 検証
    assert result.status == 200
    file = as_dict(result.json()["file"])
    assert (result.json()["content"], file["status"], file["path"]) == (None, "missing", f"{root}/{file_name}")
    assert not (root / LOCAL_RULE_FILE).exists()
    assert not (root / WORKSPACE_RULE_FILE).exists()


def test_normal_when_import_line(tmp_path: Path, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """取り込みの行を置き換えずに返却し、取り込むファイルは別の本文として返却する（正常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    shared = write_file(tmp_path / "shared.md", "- 決まり R1\n")
    body = f"@{shared}\n\n{LOCAL_RULE_R1}"
    write_file(root / LOCAL_RULE_FILE, body)
    url = home_server.serve(root)
    # 実行
    local = http_request(url, f"{CLAUDE_MD_PATH}/local")
    imported = http_request(url, f"{CLAUDE_MD_PATH}/{file_at(list_files(url), shared)['id']}")
    # 検証
    assert (local.status, imported.status) == (200, 200)
    assert local.json()["content"] == body
    assert "決まり R1" not in as_str(local.json()["content"])
    assert imported.json()["content"] == "- 決まり R1\n"


def _not_utf8(path: Path) -> None:
    """UTF-8 でないバイト列のファイルにする。"""
    path.write_bytes(b"\xff\xfe\x00broken")


def _broken_link(path: Path) -> None:
    """リンク先の無いリンクにする。"""
    link_file(path, path.parent / "missing.md")


@pytest.mark.parametrize(
    ("place", "reason"),
    [pytest.param(_not_utf8, "not_utf8", id="not-utf8"), pytest.param(_broken_link, "broken_link", id="broken-link")],
)
def test_error_when_unreadable(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    home_server: HomeServer,
    place: Callable[[Path], None],
    reason: str,
) -> None:
    """参照できないファイルは、本文を null にして理由を返却し、ほかのファイルは参照できる（異常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    place(root / LOCAL_RULE_FILE)
    link_original(root, tmp_path / "repository")
    url = home_server.serve(root)
    # 実行
    local = http_request(url, f"{CLAUDE_MD_PATH}/local")
    workspace = http_request(url, f"{CLAUDE_MD_PATH}/workspace")
    # 検証
    assert (local.status, workspace.status) == (200, 200)
    file = as_dict(local.json()["file"])
    assert (local.json()["content"], file["status"], file["reason"]) == (None, "unreadable", reason)
    assert workspace.json()["content"] == ORIGINAL_BODY


def _unknown(_path: Path) -> str:
    """決まりの無い文字列。"""
    return "unknown"


def _hashed(path: Path) -> str:
    """適用されない CLAUDE.md の実体のパスから、一覧と同じ方法で求めた `id`。"""
    return hashlib.sha256(os.fsencode(path)).hexdigest()[:12]


def _encoded(path: Path) -> str:
    """適用されない CLAUDE.md のパスをエンコードした値。"""
    return quote(str(path), safe="")


@pytest.mark.parametrize(
    "id_of",
    [pytest.param(_unknown, id="unknown"), pytest.param(_hashed, id="hashed"), pytest.param(_encoded, id="encoded")],
)
def test_error_when_not_listed(
    tmp_path: Path, make_workspace: MakeWorkspace, home_server: HomeServer, id_of: Callable[[Path], str]
) -> None:
    """適用されていないファイルは 404 を返却し、本文とパスを漏らさない（異常系）。"""
    # 準備
    root = make_workspace(name="home/ws")
    write_file(root / LOCAL_RULE_FILE)
    outside = write_file(tmp_path / "outside" / "CLAUDE.md", "- 適用されない決まり\n")
    url = home_server.serve(root)
    # 実行
    result = http_request(url, f"{CLAUDE_MD_PATH}/{id_of(outside)}")
    # 検証
    assert result.status == 404
    assert "適用されない決まり" not in result.text
    assert str(outside) not in result.text
