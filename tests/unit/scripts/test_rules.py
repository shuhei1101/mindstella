"""rules.py（毎回守らせる決まりの読み込みと最初の決まりのファイルの用意）の単体テスト。"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

import rules
from rules import Rule

# 最初の決まり 5 件（要件の #734 の本文の 3 件と、#871 の本文の 2 件（1 件目は #885 で文言を変えた）と同じ文言）
INITIAL_CONTENTS = [
    "利用者が決めること・確認することは、返信で聞かず、全て検討事項に挙げる。返信には、したことだけを記載する",
    "オープンのスレッドを毎回全て確認し、話が済んだものはクローズにし、残すものは理由を付けて残す。利用者が返信を読むまで決められないものは、次のターンで確認し直す",
    "未着手のタスクを毎回確認し、着手できるものは着手し、着手できないものは保留にする",
    "利用者が見るのは、スレッドのコメントと未決定の検討事項だけで、タスクは見ない。利用者にしてもらうこと・確認してほしいことは、タスクの保留だけにせず、未決定の検討事項にも挙げる",
    "返信で伝えていないことがあれば、手番を返す前に報告のスレッドを 1 件立て、したことと利用者が次にすることを記載する",
]


def _common_path(config_home: Path) -> Path:
    """`XDG_CONFIG_HOME` が config_home のときの共通の決まりのファイルを返却する。"""
    return config_home / "mindstella" / "rules.yaml"


def _write(path: Path, text: str) -> None:
    """フォルダを作ってファイルに中身を書き込む。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _write_all(base: Path, files: dict[str, str]) -> None:
    """base からの相対パスと中身の組を全て書き込む。"""
    for relative, text in files.items():
        _write(base / relative, text)


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({"XDG_CONFIG_HOME": "/x", "HOME": "/h"}, Path("/x/mindstella/rules.yaml"), id="xdg"),
        pytest.param({"HOME": "/h"}, Path("/h/.config/mindstella/rules.yaml"), id="home"),
    ],
)
def test_common_rules_path(environ: dict[str, str], expected: Path) -> None:
    """XDG_CONFIG_HOME があればその下、無ければホームの .config の下（正常系）。"""
    # 実行
    result = rules.common_rules_path(environ)
    # 検証
    assert result == expected


def test_load_rules(tmp_path: Path) -> None:
    """共通の決まりの後にワークスペースだけの決まりを並べる（正常系）。"""
    # 準備
    config_home = tmp_path / "config"
    root = tmp_path / "ws"
    _write(
        _common_path(config_home),
        "rules:\n  - content: 共通の 1\n    note: 補足の 1\n  - content: 共通の 2\n",
    )
    _write(root / ".mindstella" / "rules.yaml", "rules:\n  - content: ワークスペースの 1\n")
    # 実行
    result = rules.load_rules(root, environ={"XDG_CONFIG_HOME": str(config_home)})
    # 検証
    assert result == [
        Rule(content="共通の 1", note="補足の 1"),
        Rule(content="共通の 2", note=None),
        Rule(content="ワークスペースの 1", note=None),
    ]


def test_load_rules_without_root(tmp_path: Path) -> None:
    """ワークスペースが無ければ共通の決まりのみを返却する（正常系）。"""
    # 準備
    _write(_common_path(tmp_path), "rules:\n  - content: 共通の 1\n  - content: 共通の 2\n")
    # 実行
    result = rules.load_rules(None, environ={"XDG_CONFIG_HOME": str(tmp_path)})
    # 検証
    assert result == [Rule(content="共通の 1", note=None), Rule(content="共通の 2", note=None)]


@pytest.mark.parametrize(
    "common_files",
    [
        pytest.param({}, id="missing"),
        pytest.param({"mindstella/rules.yaml": ""}, id="empty"),
    ],
)
def test_load_rules_when_missing_or_empty(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, common_files: dict[str, str]
) -> None:
    """無いファイルと空のファイルは記録せずに 0 件（正常系）。"""
    # 準備
    config_home = tmp_path / "config"
    root = tmp_path / "ws"
    (root / ".mindstella").mkdir(parents=True)
    _write_all(config_home, common_files)
    caplog.set_level(logging.WARNING)
    # 実行
    result = rules.load_rules(root, environ={"XDG_CONFIG_HOME": str(config_home)})
    # 検証
    assert result == []
    assert caplog.records == []


@pytest.mark.parametrize(
    "common_text",
    [
        pytest.param("rules: [\n", id="unreadable"),
        pytest.param("memo: x\n", id="no_rules"),
        pytest.param('rules:\n  - content: ""\n', id="empty_content"),
    ],
)
def test_load_rules_when_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, common_text: str
) -> None:
    """読めない・スキーマに合わないファイルは記録して 0 件にし、もう片方は読む（異常系）。"""
    # 準備
    config_home = tmp_path / "config"
    root = tmp_path / "ws"
    _write(_common_path(config_home), common_text)
    _write(root / ".mindstella" / "rules.yaml", "rules:\n  - content: ワークスペースの 1\n")
    caplog.set_level(logging.WARNING)
    # 実行
    result = rules.load_rules(root, environ={"XDG_CONFIG_HOME": str(config_home)})
    # 検証
    assert result == [Rule(content="ワークスペースの 1", note=None)]
    assert [record.levelno for record in caplog.records] == [logging.WARNING]
    assert str(_common_path(config_home)) in caplog.records[0].getMessage()


def test_ensure_common_rules(tmp_path: Path) -> None:
    """無ければ最初の決まりで作る（正常系）。"""
    # 準備
    config_home = tmp_path / "config"
    environ = {"XDG_CONFIG_HOME": str(config_home)}
    root = tmp_path / "ws"
    (root / ".mindstella").mkdir(parents=True)
    # 実行
    created = rules.ensure_common_rules(environ, initial=rules.INITIAL_RULES_FILE)
    # 検証
    assert created is True
    assert _common_path(config_home).read_bytes() == rules.INITIAL_RULES_FILE.read_bytes()
    assert rules.load_rules(root, environ=environ) == [
        Rule(content=INITIAL_CONTENTS[0], note=None),
        Rule(content=INITIAL_CONTENTS[1], note=None),
        Rule(content=INITIAL_CONTENTS[2], note=None),
        Rule(content=INITIAL_CONTENTS[3], note=None),
        Rule(content=INITIAL_CONTENTS[4], note=None),
    ]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty"),
        pytest.param("rules: [\n", id="unreadable"),
        pytest.param("rules:\n  - content: 利用者が書いた 1\n", id="user"),
    ],
)
def test_ensure_common_rules_when_exists(tmp_path: Path, text: str) -> None:
    """あれば中身を問わず書き換えない（正常系）。"""
    # 準備
    config_home = tmp_path / "config"
    path = _common_path(config_home)
    _write(path, text)
    before_mtime = path.stat().st_mtime_ns
    # 実行
    created = rules.ensure_common_rules({"XDG_CONFIG_HOME": str(config_home)}, initial=rules.INITIAL_RULES_FILE)
    # 検証
    assert created is False
    assert path.read_text(encoding="utf-8") == text
    assert path.stat().st_mtime_ns == before_mtime


def test_ensure_common_rules_when_unwritable(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """作れなければ記録して偽（異常系）。"""
    # 準備
    config_home = tmp_path / "config"
    config_home.write_text("フォルダでない", encoding="utf-8")
    caplog.set_level(logging.ERROR)
    # 実行
    created = rules.ensure_common_rules({"XDG_CONFIG_HOME": str(config_home)}, initial=rules.INITIAL_RULES_FILE)
    # 検証
    assert created is False
    assert [record.levelno for record in caplog.records] == [logging.ERROR]
    assert list(tmp_path.iterdir()) == [config_home]
