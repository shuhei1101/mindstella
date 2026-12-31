"""resume_fallback.py（再開の状況を取得できない場合の注入文を作る子プロセス）の単体テスト。"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
import yaml

from mindstella.features.sessions import resume_fallback

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import MakeWorkspace

# 端末の設定のファイルに登録するワークスペースの ID
WORKSPACE_ID = "mindstella-ws-1"

# 圧縮の後に参照し直す指示（session_hook.COMPACT_REREAD_LINE と同じ値）
COMPACT_REREAD_LINE = "圧縮でこれまでの指示が要約されています。進め方の文書とエージェントフローを参照し直してから作業を続けてください。"

# UTF-8 として読み込めないバイト列
NOT_UTF8 = b"\xff\xfe\x00"


def _config_home(tmp_path: Path) -> Path:
    """`XDG_CONFIG_HOME` にする一時フォルダを返却する。"""
    return tmp_path / "xdg"


def _settings_path(tmp_path: Path) -> Path:
    """端末の設定のファイルの場所を返却し、親のフォルダを作る。"""
    path = _config_home(tmp_path) / "project-index" / "settings.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_sources(tmp_path: Path, folders: dict[str, Path]) -> None:
    """端末の設定のファイルに、ID とワークスペースのフォルダの行を書き込む。"""
    rows = [
        {"id": source_id, "config": [str(folder / ".mindstella" / "project-index.yaml")]}
        for source_id, folder in folders.items()
    ]
    _settings_path(tmp_path).write_text(yaml.safe_dump({"sources": rows}), encoding="utf-8")


def _environ(tmp_path: Path) -> dict[str, str]:
    """MindStella のセッションの環境変数を返却する。"""
    return {
        "XDG_CONFIG_HOME": str(_config_home(tmp_path)),
        "HOME": str(tmp_path),
        "MINDSTELLA_WORKSPACE": WORKSPACE_ID,
        "MINDSTELLA_FLOW": "src#doc",
    }


def _make_ready(tmp_path: Path, make_workspace: MakeWorkspace, *, raw_files: dict[str, str] | None = None) -> Path:
    """共通のセッションプロンプト R1、ワークスペースのセッションプロンプト R2 と compact_docs を持つワークスペース、その行を持つ端末の設定のファイルを作る。"""
    common = _config_home(tmp_path) / "mindstella" / "session-prompts.md"
    common.parent.mkdir(parents=True)
    common.write_text("共通 R1\n", encoding="utf-8")
    root = make_workspace(
        raw_files={"session-prompts.md": "固有 R2\n", **(raw_files or {})},
        bodies={"M1.md": "M1 の本文"},
    )
    config = root / ".mindstella" / "config.yaml"
    config.write_text(f"{config.read_text(encoding='utf-8')}\ncompact_docs: [docs/M1.md]\n", encoding="utf-8")
    _write_sources(tmp_path, {WORKSPACE_ID: root})
    return root


def _contents(root: Path) -> dict[Path, bytes]:
    """フォルダの下の全てのファイルの中身を返却する。"""
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


def test_main(tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """圧縮では、セッションプロンプト・文書・進め方の文書の場所を持つ注入文を出力する（正常系）。"""
    # 準備
    root = _make_ready(tmp_path, make_workspace)
    before = _contents(root)
    stdout = io.StringIO()
    # 実行
    code = resume_fallback.main(["compact"], environ=_environ(tmp_path), stdout=stdout)
    # 検証
    text = stdout.getvalue()
    assert code == 0
    assert "圧縮しました" in text
    assert text.index("共通 R1") < text.index("固有 R2")
    assert "M1 の本文" in text
    assert "配信元 src の doc" in text
    assert _contents(root) == before


@pytest.mark.parametrize(
    ("source", "word"),
    [
        pytest.param("resume", "再開しました", id="resume"),
        pytest.param("startup", "起動しました", id="startup"),
    ],
)
def test_main_when_resume(tmp_path: Path, make_workspace: MakeWorkspace, source: str, word: str) -> None:
    """圧縮でない契機では文書を入れない（正常系）。"""
    # 準備
    _make_ready(tmp_path, make_workspace)
    stdout = io.StringIO()
    # 実行
    code = resume_fallback.main([source], environ=_environ(tmp_path), stdout=stdout)
    # 検証
    text = stdout.getvalue()
    assert code == 0
    assert all(part in text for part in (word, "共通 R1", "固有 R2"))
    assert "M1 の本文" not in text
    assert COMPACT_REREAD_LINE not in text


def _remove_settings(tmp_path: Path, _environ: dict[str, str]) -> None:
    """端末の設定のファイルを削除する。"""
    _settings_path(tmp_path).unlink()


def _break_settings(tmp_path: Path, _environ: dict[str, str]) -> None:
    """端末の設定のファイルを UTF-8 でない中身にする。"""
    _settings_path(tmp_path).write_bytes(NOT_UTF8)


def _remove_row(tmp_path: Path, _environ: dict[str, str]) -> None:
    """端末の設定のファイルを、別の ID の行だけにする。"""
    _write_sources(tmp_path, {"other": tmp_path / "other"})


def _remove_workspace_env(_tmp_path: Path, environ: dict[str, str]) -> None:
    """ワークスペースの ID の環境変数を削除する。"""
    del environ["MINDSTELLA_WORKSPACE"]


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_remove_settings, id="no-settings"),
        pytest.param(_break_settings, id="settings-not-utf8"),
        pytest.param(_remove_row, id="no-row"),
        pytest.param(_remove_workspace_env, id="no-environ"),
    ],
)
def test_main_when_workspace_unresolved(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    capsys: pytest.CaptureFixture[str],
    change: Callable[[Path, dict[str, str]], None],
) -> None:
    """ワークスペースを特定できなければ共通のセッションプロンプトのみで続ける（異常系）。"""
    # 準備
    _make_ready(tmp_path, make_workspace)
    environ = _environ(tmp_path)
    change(tmp_path, environ)
    stdout = io.StringIO()
    # 実行
    code = resume_fallback.main(["compact"], environ=environ, stdout=stdout)
    # 検証
    text = stdout.getvalue()
    assert code == 0
    assert "共通 R1" in text
    assert "配信元 src の doc" in text
    assert "固有 R2" not in text
    assert "M1" not in text
    assert "[mindstella]" in capsys.readouterr().err


def test_main_when_records_broken(tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """記録が壊れていても注入文を出力する（正常系）。"""
    # 準備
    broken = "items: [\n"
    _make_ready(
        tmp_path,
        make_workspace,
        raw_files={"decisions.yaml": broken, "threads.yaml": broken, "changes.yaml": broken},
    )
    stdout = io.StringIO()
    # 実行
    code = resume_fallback.main(["compact"], environ=_environ(tmp_path), stdout=stdout)
    # 検証
    assert code == 0
    assert all(part in stdout.getvalue() for part in ("共通 R1", "固有 R2", "M1 の本文"))


def test_find_root(tmp_path: Path) -> None:
    """ID の行のフォルダを返却する（正常系）。"""
    # 準備
    _write_sources(tmp_path, {"other": tmp_path / "first", WORKSPACE_ID: tmp_path / "second"})
    # 実行
    result = resume_fallback.find_root(_environ(tmp_path))
    # 検証
    assert result == tmp_path / "second"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("compact_docs: [docs/M2.md, docs/M1.md]\n", ["docs/M2.md", "docs/M1.md"], id="two"),
        pytest.param("title: 題\n", [], id="missing"),
        pytest.param("compact_docs: docs/M1.md\n", [], id="not-list"),
    ],
)
def test_compact_paths(tmp_path: Path, text: str, expected: list[str]) -> None:
    """文字列の要素のみを並びの順に返却する（正常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / ".mindstella" / "config.yaml").write_text(text, encoding="utf-8")
    # 実行
    result = resume_fallback.compact_paths(tmp_path)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    "files",
    [
        pytest.param({}, id="missing"),
        pytest.param({"config.yaml": b"compact_docs: [\n"}, id="broken"),
        pytest.param({"config.yaml": NOT_UTF8}, id="not-utf8"),
    ],
)
def test_compact_paths_when_unreadable(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], files: dict[str, bytes]
) -> None:
    """設定を読み込めなければ理由を出力して空の並び（異常系）。"""
    # 準備
    records = tmp_path / ".mindstella"
    records.mkdir()
    for name, data in files.items():
        (records / name).write_bytes(data)
    # 実行
    result = resume_fallback.compact_paths(tmp_path)
    # 検証
    assert result == []
    assert "[mindstella]" in capsys.readouterr().err
