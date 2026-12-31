"""ask_rules.py（ファイルの編集を確認の対象にする設定の判定）の単体テスト。"""

from __future__ import annotations

import json
import logging
import subprocess
from typing import TYPE_CHECKING

import pytest

from mindstella.features.dialogs import ask_rules

if TYPE_CHECKING:
    from pathlib import Path


def _git(folder: Path, *args: str) -> None:
    """一時フォルダのリポジトリで git を実行する。"""
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com")
    subprocess.run(["git", "-C", str(folder), *identity, *args], check=True, capture_output=True)


@pytest.mark.parametrize("kind", ["repository", "worktree", "outside"])
def test_ask_setting_files(tmp_path: Path, kind: str) -> None:
    """設定の場所を全て並べる（正常系）。"""
    # 準備
    main, tree, plain = tmp_path / "main", tmp_path / "tree", tmp_path / "plain"
    for folder in (main, plain / "ws"):
        folder.mkdir(parents=True)
    _git(main, "init", "-q")
    _git(main, "commit", "-q", "--allow-empty", "-m", "first")
    _git(main, "worktree", "add", "-q", str(tree))
    (main / "ws").mkdir()
    (tree / "ws").mkdir()
    managed = tmp_path / "managed"
    (managed / "managed-settings.d").mkdir(parents=True)
    for name in ("a.json", "b.json"):
        (managed / "managed-settings.d" / name).write_text("{}", encoding="utf-8")
    config = tmp_path / "config"
    workspace = {"repository": main, "worktree": tree, "outside": plain}[kind] / "ws"
    repository = {"outside": set[str]()}.get(kind, {str(main / ".claude" / "settings.local.json")})
    # 実行
    files = ask_rules.ask_setting_files(config, workspace, (managed,))
    # 検証
    assert {str(path) for path in files} == repository | {
        str(config / "settings.json"),
        str(config / "remote-settings.json"),
        str(workspace / ".claude" / "settings.json"),
        str(workspace / ".claude" / "settings.local.json"),
        str(managed / "managed-settings.json"),
        str(managed / "managed-settings.d" / "a.json"),
        str(managed / "managed-settings.d" / "b.json"),
    }


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(["Edit"], True, id="edit"),
        pytest.param(["Write(src/**)"], True, id="write-path"),
        pytest.param(["*"], True, id="all"),
        pytest.param(["Notebook*"], True, id="wildcard"),
        pytest.param(["Bash(rm *)"], False, id="bash"),
        pytest.param(["Editor"], False, id="longer"),
        pytest.param(["mcp__*"], False, id="mcp"),
        pytest.param(None, False, id="no-ask"),
    ],
)
def test_has_edit_ask_rule(tmp_path: Path, rules: list[str] | None, expected: bool) -> None:  # noqa: FBT001
    """ツール名の部分を照合する（正常系）。"""
    # 準備
    path = tmp_path / "settings.json"
    permissions: dict[str, object] = {"allow": ["Edit"]} if rules is None else {"ask": rules}
    path.write_text(json.dumps({"permissions": permissions}), encoding="utf-8")
    # 実行・検証（無いファイルは参照しない）
    assert ask_rules.has_edit_ask_rule([tmp_path / "missing.json", path]) is expected


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        pytest.param("{", 0o600, id="not-json"),
        pytest.param('{"permissions": {"ask": "Edit"}}', 0o600, id="ask-string"),
        pytest.param("[]", 0o600, id="not-object"),
        pytest.param("{}", 0o000, id="unreadable"),
    ],
)
def test_has_edit_ask_rule_when_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, text: str, mode: int
) -> None:
    """参照できない設定は、ルールがあるものとして扱う（正常系）。"""
    # 準備
    path = tmp_path / "settings.json"
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)
    # 実行
    with caplog.at_level(logging.WARNING, logger="mindstella.ask_rules"):
        result = ask_rules.has_edit_ask_rule([path])
    # 検証
    assert result is True
    assert [record.message for record in caplog.records] == ["mindstella.ask_rules.unreadable"]


def test_has_edit_ask_rule_when_remote(tmp_path: Path) -> None:
    """配信された管理設定は、階層によらず探す（正常系）。"""
    # 準備
    path = tmp_path / "remote-settings.json"
    data = {"a": [{"b": {"permissions": {"ask": ["Edit"]}}}]}
    path.write_text(json.dumps(data), encoding="utf-8")
    # 実行・検証
    assert ask_rules.has_edit_ask_rule([path]) is True
