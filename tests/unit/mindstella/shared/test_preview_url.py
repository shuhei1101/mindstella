"""preview_url.py（配信の起動と画面の URL の取得）の単体テスト。"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest

from mindstella.server import commands
from mindstella.shared import preview_url, store
from mindstella.shared.errors import (
    ArgumentError,
    SchemaMismatchError,
    WorkspaceNotFoundError,
)
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from fixture_types import (
        MakeItem,
        MakeWorkspace,
    )

# now の代わりに返却する日時
FIXED_NOW = "2026-10-02T08:00:00+00:00"


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


class _FakeRegistry:
    """start の呼び出しを記録し、決めた URL を返却する偽の配信の台帳。"""

    def __init__(self) -> None:
        """start に引き渡されたワークスペースを記録する入れ物を作る。"""
        self.started: list[Path] = []

    def start(self, root: Path) -> tuple[str, bool]:
        """引き渡されたワークスペースを記録して、決めた URL と今立てたことを返却する。"""
        self.started.append(root)
        return "http://127.0.0.1:1/w/mindstella-x-1/", True


class _SequenceRegistry:
    """start が、決めた結果を呼ばれた順に 1 つずつ返却する偽の配信の台帳。"""

    def __init__(self, *results: tuple[str, bool]) -> None:
        """start が返却する結果を、返却する順に受け取る。"""
        self._results = iter(results)

    def start(self, root: Path) -> tuple[str, bool]:
        """次の結果を返却する。"""
        return next(self._results)


def test_run_preview_url(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """台帳の結果を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    previews = _FakeRegistry()
    # 実行
    payload = preview_url.run_preview_url(root, previews=previews)
    # 検証
    assert payload == {
        "url": "http://127.0.0.1:1/w/mindstella-x-1/",
        "workspace": str(root),
        "started": True,
    }
    assert previews.started == [root]


@pytest.mark.parametrize(
    ("files", "expects_hint"),
    [
        pytest.param({}, False, id="empty_folder"),
        pytest.param({"mindmap.yaml": "field: システム開発\n"}, True, id="legacy_settings_only"),
    ],
)
def test_run_preview_url_when_not_workspace(
    tmp_path: Path, files: dict[str, str], *, expects_hint: bool
) -> None:
    """ワークスペースでなければ配信を起動しない（異常系）。"""
    # 準備
    for file_name, text in files.items():
        (tmp_path / file_name).write_text(text, encoding="utf-8")
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError) as exc_info:
        preview_url.run_preview_url(tmp_path, previews=previews)
    assert (store.UPGRADE_HINT.replace("{root}", str(tmp_path)) in exc_info.value.lines) is expects_hint
    assert previews.started == []


def test_run_preview_url_when_started(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """起動したときだけ README に URL を書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _SequenceRegistry((url, True), (url, False))
    # 実行（1 回目は起動する。README を削除してから、立っている配信を引くだけの 2 回目を呼ぶ）
    preview_url.run_preview_url(root, previews=previews)
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    (root / "README.md").unlink()
    preview_url.run_preview_url(root, previews=previews)
    # 検証
    assert url in written_after_first
    assert not (root / "README.md").exists()


def test_run_preview_url_when_readme_write_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, caplog: pytest.LogCaptureFixture
) -> None:
    """README を書き込めなくても URL を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    (root / "README.md").mkdir()
    previews = _SequenceRegistry(("http://127.0.0.1:1/w/mindstella-x-1/", True))
    # 実行
    with caplog.at_level(logging.WARNING):
        payload = preview_url.run_preview_url(root, previews=previews)
    # 検証
    assert payload["started"] is True
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


def _make_workspace_with_set(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """検討事項 D-1 を追加して commit し、まとまり V-1 を持つワークスペースを作る。"""
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    commands.run_commit(root, "足す", now=_fixed_now)
    return root


def test_run_preview_url_when_diff_given(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まとまりを指す URL を返却し、README には search を書き込まない（正常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _SequenceRegistry((url, True), (url, False))
    # 実行（1 回目は起動して README を書き込む。2 回目は立っている配信を引く）
    first = preview_url.run_preview_url(root, previews=previews, diff="V-1")
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    second = preview_url.run_preview_url(root, previews=previews, diff="V-1")
    # 検証
    assert first["url"] == f"{url}?diff=V-1"
    assert second["url"] == f"{url}?diff=V-1"
    assert url in written_after_first
    assert "?diff=" not in written_after_first


def test_run_preview_url_when_diff_not_found(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """記録に無いまとまりでは配信を起動しない（異常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(ArgumentError, match=r"^引数の誤り: diff: .*V-99") as exc_info:
        preview_url.run_preview_url(root, previews=previews, diff="V-99")
    assert exc_info.value.argument == "diff"
    assert previews.started == []


def test_run_preview_url_when_changes_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """changes.yaml が読み込めなければ配信を起動しない（異常系）。"""
    # 準備
    root = _make_workspace_with_set(make_workspace, make_item)
    (root / RECORD_DIR / "changes.yaml").write_text("sets: [\n", encoding="utf-8")
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        preview_url.run_preview_url(root, previews=previews, diff="V-1")
    assert exc_info.value.lines[0].startswith("changes.yaml: ")
    assert previews.started == []
