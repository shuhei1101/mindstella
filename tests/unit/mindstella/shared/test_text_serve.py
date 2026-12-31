"""text_serve.py（テキストのパスの解決・大きさと UTF-8 の確認・本文の読み込み）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from mindstella.shared import text_serve

if TYPE_CHECKING:
    from pathlib import Path

# png のファイルの先頭のバイト列（UTF-8 として読めない）
PNG_HEAD = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """`docs/`・`files/`・`.mindstella/` と、ワークスペースの外部のファイルを持つワークスペースの直下を返却する。"""
    root = tmp_path / "ws"
    (root / "docs" / "parts").mkdir(parents=True)
    (root / "files").mkdir()
    (root / ".mindstella").mkdir()
    (root / "docs" / "parts" / "overview.mark.md").write_text("# 概要\n", encoding="utf-8")
    (root / "docs" / "資料.md").write_text("本文\n", encoding="utf-8")
    (root / "files" / "prompt.txt").write_text("プロンプト\n", encoding="utf-8")
    (root / ".mindstella" / "decisions.yaml").write_text("items: []\n", encoding="utf-8")
    (root / "README.md").write_text("# ws\n", encoding="utf-8")
    (tmp_path / "outside.txt").write_text("外部\n", encoding="utf-8")
    # docs/ の外部のファイルを指すシンボリックリンク
    (root / "docs" / "outside.md").symlink_to(tmp_path / "outside.txt")
    return root


def test_resolve_text(workspace: Path) -> None:
    """docs/・files/ の配下のファイルを解決する（正常系）。"""
    # 準備
    expected_overview = (workspace / "docs" / "parts" / "overview.mark.md").resolve()
    expected_prompt = (workspace / "files" / "prompt.txt").resolve()
    expected_doc = (workspace / "docs" / "資料.md").resolve()
    # 実行
    overview = text_serve.resolve_text(workspace, "docs/parts/overview.mark.md")
    prompt = text_serve.resolve_text(workspace, "files/prompt.txt")
    doc = text_serve.resolve_text(workspace, "docs/%E8%B3%87%E6%96%99.md")
    # 検証
    assert overview == expected_overview
    assert prompt == expected_prompt
    assert doc == expected_doc


@pytest.mark.parametrize(
    "sub_path",
    [
        pytest.param(".mindstella/decisions.yaml", id="records"),
        pytest.param("docs/../.mindstella/decisions.yaml", id="parent"),
        pytest.param("docs/%2e%2e/%2e%2e/outside.txt", id="encoded_parent"),
        pytest.param("docs/outside.md", id="symlink"),
        pytest.param("README.md", id="root_file"),
        pytest.param("docs", id="folder_name_only"),
    ],
)
def test_resolve_text_when_outside(workspace: Path, sub_path: str) -> None:
    """範囲の外を指すパスは None（正常系）。"""
    # 準備
    root = workspace
    # 実行
    result = text_serve.resolve_text(root, sub_path)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "sub_path",
    [
        pytest.param("docs/missing.md", id="missing"),
        pytest.param("docs/parts", id="folder"),
        pytest.param("docs/", id="folder_slash"),
    ],
)
def test_resolve_text_when_not_file(workspace: Path, sub_path: str) -> None:
    """無い・フォルダは None（正常系）。"""
    # 準備
    root = workspace
    # 実行
    result = text_serve.resolve_text(root, sub_path)
    # 検証
    assert result is None


def test_read_text(tmp_path: Path) -> None:
    """本文を加工せずに読む（正常系）。"""
    # 準備
    content = '# 見出し\n\n日本語の本文\r\n<!-- include: {"path": "x.md"} -->\n'
    path = tmp_path / "doc.mark.md"
    path.write_bytes(content.encode("utf-8"))
    # 実行
    result = text_serve.read_text(path)
    # 検証
    assert result.kind == "ok"
    assert result.text == content


@pytest.mark.parametrize(
    ("size", "kind"),
    [
        pytest.param(8, "ok", id="at_limit"),
        pytest.param(9, "too_large", id="over_limit"),
    ],
)
def test_read_text_when_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int, kind: str
) -> None:
    """上限を超えるファイルは読まない（正常系）。"""
    # 準備
    monkeypatch.setattr(text_serve, "TEXT_MAX_BYTES", 8)
    path = tmp_path / "large.txt"
    path.write_bytes(b"a" * size)
    # 実行
    result = text_serve.read_text(path)
    # 検証
    assert result.kind == kind


def test_read_text_when_not_text(tmp_path: Path) -> None:
    """UTF-8 として読めないファイル（正常系）。"""
    # 準備
    path = tmp_path / "shot.png"
    path.write_bytes(PNG_HEAD)
    # 実行
    result = text_serve.read_text(path)
    # 検証
    assert result.kind == "not_text"
    assert result.text == ""
