"""prompt_files.py（セッションプロンプトとターンプロンプトの読み込み）の単体テスト。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import pytest

from mindstella.shared import prompt_files
from mindstella.shared.prompt_files import TextFile

if TYPE_CHECKING:
    from collections.abc import Callable


def _write(path: Path, content: bytes) -> Path:
    """フォルダを作ってファイルに中身を書き込み、そのパスを返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _common(tmp_path: Path, name: str) -> Path:
    """`XDG_CONFIG_HOME` が tmp_path の config のときの、共通のファイルを返却する。"""
    return tmp_path / "config" / "mindstella" / name


def _environ(tmp_path: Path) -> dict[str, str]:
    """共通のファイルを一時フォルダから読み込む環境変数を返却する。"""
    return {"XDG_CONFIG_HOME": str(tmp_path / "config")}


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({"XDG_CONFIG_HOME": "/x", "HOME": "/h"}, Path("/x/mindstella/session-prompts.md"), id="xdg"),
        pytest.param({"HOME": "/h"}, Path("/h/.config/mindstella/session-prompts.md"), id="home"),
    ],
)
def test_common_file_path(environ: dict[str, str], expected: Path) -> None:
    """XDG_CONFIG_HOME があればその下、無ければホームの .config の下（正常系）。"""
    # 実行
    result = prompt_files.common_file_path(environ, "session-prompts.md")
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("name", "other"),
    [
        pytest.param("session-prompts.md", "turn-prompts.md", id="session"),
        pytest.param("turn-prompts.md", "session-prompts.md", id="turn"),
    ],
)
def test_load_prompts(
    tmp_path: Path,
    name: Literal["session-prompts.md", "turn-prompts.md"],
    other: Literal["session-prompts.md", "turn-prompts.md"],
) -> None:
    """共通の後にワークスペースのファイルを並べ、前後の空白のみを除く（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    common = _write(_common(tmp_path, name), "\n共通 {{ x }}\r\n".encode())
    workspace = _write(root / ".mindstella" / name, "固有\n\n続き\n".encode())
    _write(_common(tmp_path, other), "別の文".encode())
    _write(root / ".mindstella" / other, "別の文".encode())
    # 実行
    result = prompt_files.load_prompts(name, root, environ=_environ(tmp_path))
    # 検証
    assert result == [
        TextFile(path=str(common), body="共通 {{ x }}", reason=None),
        TextFile(path=str(workspace), body="固有\n\n続き", reason=None),
    ]


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({}, id="missing"),
        pytest.param({"config/mindstella": b"", "ws/.mindstella": b" \r\n\n"}, id="blank"),
    ],
)
def test_load_prompts_when_missing_or_blank(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, files: dict[str, bytes]
) -> None:
    """無いファイルと空白のみのファイルは記録せずに除外する（正常系）。"""
    # 準備
    for folder, content in files.items():
        _write(tmp_path / folder / "session-prompts.md", content)
    before = sorted(tmp_path.rglob("*"))
    # 実行
    result = prompt_files.load_prompts("session-prompts.md", tmp_path / "ws", environ=_environ(tmp_path))
    # 検証
    assert result == []
    assert caplog.records == []
    assert sorted(tmp_path.rglob("*")) == before


def _invalid_bytes(path: Path) -> None:
    """UTF-8 でないバイト列のファイルを作る。"""
    _write(path, b"\xff\xfe")


def _folder(path: Path) -> None:
    """ファイルの名前のフォルダを作る。"""
    path.mkdir(parents=True)


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        pytest.param(_invalid_bytes, "UnicodeDecodeError", id="not_utf8"),
        pytest.param(_folder, "IsADirectoryError", id="folder"),
    ],
)
def test_load_prompts_when_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, prepare: Callable[[Path], None], reason: str
) -> None:
    """読み込めないファイルは記録して理由を持たせ、もう片方は読み込む（異常系）。"""
    # 準備
    common = _common(tmp_path, "session-prompts.md")
    prepare(common)
    _write(tmp_path / "ws" / ".mindstella" / "session-prompts.md", "固有".encode())
    # 実行
    first, second = prompt_files.load_prompts("session-prompts.md", tmp_path / "ws", environ=_environ(tmp_path))
    # 検証
    assert (first.path, first.body, reason in str(first.reason)) == (str(common), None, True)
    assert second.body == "固有"
    [record] = caplog.records
    assert (record.levelno, str(common) in record.getMessage()) == (logging.WARNING, True)


def test_load_prompts_when_root_missing(tmp_path: Path) -> None:
    """ワークスペースが無ければ共通のファイルのみを返却する（正常系）。"""
    # 準備
    _write(_common(tmp_path, "session-prompts.md"), "共通".encode())
    # 実行
    result = prompt_files.load_prompts("session-prompts.md", None, environ=_environ(tmp_path))
    # 検証
    assert [prompt.body for prompt in result] == ["共通"]


@pytest.mark.parametrize(
    ("bodies", "expected"),
    [
        pytest.param(["a\r\nb", "c"], "a\nb\n\nc", id="two"),
        pytest.param([None, "c"], "c", id="unreadable"),
        pytest.param([], "", id="empty"),
    ],
)
def test_join_prompts(bodies: list[str | None], expected: str) -> None:
    """読み込めた本文のみをつなぐ（正常系）。"""
    # 準備
    prompts = [TextFile(path="/p.md", body=body, reason=None if body else "理由") for body in bodies]
    # 実行
    result = prompt_files.join_prompts(prompts)
    # 検証
    assert result == expected


def _crlf_file(path: Path) -> None:
    """日本語と CRLF を持つファイルを作る。"""
    _write(path, "一行目\r\n二行目\r\n".encode())


def _nothing(_path: Path) -> None:
    """何も配置しない。"""


@pytest.mark.parametrize(
    ("prepare", "body", "reason"),
    [
        pytest.param(_crlf_file, "一行目\r\n二行目\r\n", "None", id="file"),
        pytest.param(_nothing, None, "FileNotFoundError", id="missing"),
        pytest.param(_folder, None, "IsADirectoryError", id="folder"),
        pytest.param(_invalid_bytes, None, "UnicodeDecodeError", id="not_utf8"),
    ],
)
def test_read_text_file(tmp_path: Path, prepare: Callable[[Path], None], body: str | None, reason: str) -> None:
    """読み込めた本文か理由を返却する（正常系）。"""
    # 準備
    prepare(tmp_path / "a.md")
    # 実行
    result = prompt_files.read_text_file(tmp_path / "a.md", path="docs/a.md")
    # 検証
    assert (result.path, result.body) == ("docs/a.md", body)
    assert str(result.reason).startswith(reason)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(None, False, id="missing"),
        pytest.param(b"", False, id="empty"),
        pytest.param(b"rules: []\n", False, id="no_rules"),
        pytest.param(b"rules:\n  - content: a\n", True, id="one_rule"),
        pytest.param(b"rules: [\n", True, id="not_yaml"),
        pytest.param(b"\xff\xfe", True, id="not_utf8"),
        pytest.param(b"memo: x\n", True, id="other_key"),
    ],
)
def test_has_old_rules(tmp_path: Path, content: bytes | None, *, expected: bool) -> None:
    """決まりの有無で判定し、ファイルを変えない（正常系）。"""
    # 準備
    path = tmp_path / "rules.yaml"
    if content is not None:
        path.write_bytes(content)
    # 実行
    result = prompt_files.has_old_rules(path)
    # 検証
    assert result is expected
    assert (path.read_bytes() if path.exists() else None) == content
