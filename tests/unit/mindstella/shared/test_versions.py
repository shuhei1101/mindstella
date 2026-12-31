"""versions.py（バージョンの解釈・比較・読み書き）の単体テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from mindstella.shared.errors import SchemaMismatchError, WriteFailedError
from mindstella.shared.versions import Version

from mindstella.shared import versions
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import FailingReplace

# ワークスペースのバージョンを持つファイルの名前
VERSION_FILE = "mindstella-version.ini"


def test_parse_release_version() -> None:
    """バージョンを解釈し、整数で比べる（正常系）。"""
    # 実行
    parsed = versions.parse_release_version(" v0.10.2\n")
    # 検証
    assert parsed == Version(0, 10, 2)
    assert parsed > versions.parse_release_version("v0.9.9")
    assert str(parsed) == "v0.10.2"


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("0.3.0", id="no_prefix"),
        pytest.param("v0.3", id="two_parts"),
        pytest.param("v0.3.0-rc1", id="suffix"),
        pytest.param("", id="empty"),
    ],
)
def test_parse_release_version_when_invalid(text: str) -> None:
    """バージョンの形式でなければ例外を送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(ValueError, match=re.escape("v{メジャー}")):
        versions.parse_release_version(text)


@pytest.mark.parametrize(
    ("workspace", "plugin", "expected"),
    [
        pytest.param(None, Version(0, 3, 0), "older", id="unrecorded"),
        pytest.param(Version(0, 2, 0), Version(0, 3, 0), "older", id="older"),
        pytest.param(Version(0, 3, 0), Version(0, 3, 0), "same", id="same"),
        pytest.param(Version(0, 10, 0), Version(0, 3, 0), "newer", id="newer"),
    ],
)
def test_compare_versions(workspace: Version | None, plugin: Version, expected: str) -> None:
    """古い・同じ・新しいのどれかを返却する（正常系）。"""
    # 実行
    result = versions.compare_versions(workspace, plugin)
    # 検証
    assert result == expected


def test_read_workspace_version(tmp_path: Path) -> None:
    """1 行目のバージョンを読み込む（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    (tmp_path / RECORD_DIR / VERSION_FILE).write_text("v0.3.0\nほかの文字\n", encoding="utf-8")
    # 実行
    result = versions.read_workspace_version(tmp_path)
    # 検証
    assert result == Version(0, 3, 0)


def test_read_workspace_version_when_missing(tmp_path: Path) -> None:
    """バージョンのファイルが無ければ None を返却する（正常系）。"""
    # 実行
    result = versions.read_workspace_version(tmp_path)
    # 検証
    assert result is None


def test_read_workspace_version_when_invalid(tmp_path: Path) -> None:
    """1 行目がバージョンの形式でなければ例外を送出する（異常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    (tmp_path / RECORD_DIR / VERSION_FILE).write_text("0.3\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        versions.read_workspace_version(tmp_path)
    assert len(exc_info.value.lines) == 1
    assert exc_info.value.lines[0].startswith(f"{VERSION_FILE}: ")


@pytest.mark.parametrize(
    ("top_version", "record_version", "expected"),
    [
        pytest.param("v0.5.0\n", None, Version(0, 5, 0), id="top_only"),
        pytest.param("v0.5.0\n", "v0.6.0\n", Version(0, 6, 0), id="record_wins"),
    ],
)
def test_read_workspace_version_when_at_top(
    tmp_path: Path, top_version: str, record_version: str | None, expected: Version
) -> None:
    """記録のフォルダに無ければ直下のバージョンのファイルを読み込む（正常系）。"""
    # 準備
    (tmp_path / VERSION_FILE).write_text(top_version, encoding="utf-8")
    if record_version is not None:
        (tmp_path / RECORD_DIR).mkdir()
        (tmp_path / RECORD_DIR / VERSION_FILE).write_text(record_version, encoding="utf-8")
    # 実行
    result = versions.read_workspace_version(tmp_path)
    # 検証
    assert result == expected


def test_read_plugin_version(tmp_path: Path) -> None:
    """プラグインのバージョンを読み込む（正常系）。"""
    # 準備
    path = tmp_path / "version.ini"
    path.write_text("v0.3.0\n", encoding="utf-8")
    # 実行
    result = versions.read_plugin_version(path=path)
    # 検証
    assert result == Version(0, 3, 0)


def test_write_workspace_version(tmp_path: Path) -> None:
    """バージョンと適用し終えた手順の数を 2 行で書き込む（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    # 実行
    versions.write_workspace_version(tmp_path, Version(0, 3, 0), applied=3)
    # 検証
    assert (tmp_path / RECORD_DIR / VERSION_FILE).read_text(encoding="utf-8") == "v0.3.0\n3\n"


def test_write_workspace_version_when_write_fails(
    tmp_path: Path, failing_replace: FailingReplace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """置き換えられなければ例外を送出する（異常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    # versions モジュールの参照を、バージョンのファイルへの置き換えが失敗するものに差し替える
    monkeypatch.setattr(versions.os, "replace", failing_replace(VERSION_FILE))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        versions.write_workspace_version(tmp_path, Version(0, 3, 0), applied=0)
    assert not (tmp_path / RECORD_DIR / VERSION_FILE).exists()
    assert list(tmp_path.rglob("*.tmp")) == []


def test_read_applied_steps(tmp_path: Path) -> None:
    """2 行目の数を返却する（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    (tmp_path / RECORD_DIR / VERSION_FILE).write_text("v0.14.0\n3\n", encoding="utf-8")
    # 実行
    applied = versions.read_applied_steps(tmp_path)
    # 検証
    assert applied == 3


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="missing"),
        pytest.param("v0.14.0\n", id="one_line"),
        pytest.param("v0.14.0\nx\n", id="not_number"),
        pytest.param("v0.14.0\n-1\n", id="negative"),
    ],
)
def test_read_applied_steps_when_missing(tmp_path: Path, text: str | None) -> None:
    """数を読み込めなければ None（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    if text is not None:
        (tmp_path / RECORD_DIR / VERSION_FILE).write_text(text, encoding="utf-8")
    # 実行
    applied = versions.read_applied_steps(tmp_path)
    # 検証
    assert applied is None
