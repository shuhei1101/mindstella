"""local_rule.py（ワークスペースの直下の CLAUDE.md の参照）の単体テスト。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

import local_rule
from errors import LocalRuleUnreadableError
from fixture_types import MakeWorkspace


def _write_invalid_bytes(root: Path) -> None:
    """直下の CLAUDE.md に UTF-8 でないバイト列を書き込む。"""
    (root / "CLAUDE.md").write_bytes(b"\xff\xfe\x00broken")


def _make_folder(root: Path) -> None:
    """直下に CLAUDE.md という名前のフォルダを作る。"""
    (root / "CLAUDE.md").mkdir()


def test_read_local_rule(make_workspace: MakeWorkspace) -> None:
    """本文を一字一句そのまま返却する（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "CLAUDE.md").write_bytes(
        "# ローカルルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n| 検討事項 | 案は 3 つまで | D-1 |\r\n".encode()
    )
    # 実行
    result = local_rule.read_local_rule(root)
    # 検証
    assert result == (
        "# ローカルルール\r\n\r\n| 対象 | 決まり | 出典 |\r\n| --- | --- | --- |\r\n| 検討事項 | 案は 3 つまで | D-1 |\r\n"
    )


def test_read_local_rule_when_missing(make_workspace: MakeWorkspace) -> None:
    """無ければ None を返却し、ファイルを作らない（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    result = local_rule.read_local_rule(root)
    # 検証
    assert result is None
    assert not (root / "CLAUDE.md").exists()


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_write_invalid_bytes, id="not_utf8"),
        pytest.param(_make_folder, id="folder"),
    ],
)
def test_read_local_rule_when_unreadable(
    make_workspace: MakeWorkspace, prepare: Callable[[Path], None]
) -> None:
    """参照できない CLAUDE.md は LocalRuleUnreadableError にする（異常系）。"""
    # 準備
    root = make_workspace()
    prepare(root)
    # 実行・検証
    with pytest.raises(LocalRuleUnreadableError, match=r"CLAUDE\.md"):
        local_rule.read_local_rule(root)
