"""migrations/v0.14.0/scripts/move_workspace_rule_to_local.py（直下の決まりのファイルを CLAUDE.local.md へ改名する変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import ReportingMigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "move_workspace_rule_to_local.py"

# 見出しと、改行が CRLF の表
RULE_TABLE = "\r\n\r\n| 区分 | ルール |\r\n| --- | --- |\r\n| 記録 | 案は 3 つまで |\r\n"
RULE_BODY = f"# ワークスペースルール{RULE_TABLE}"

# 原本を指すリンクの向き先
ORIGINAL = "/srv/mindstella/plugins/mindstella/content/workspace-rules.md"


@pytest.fixture
def move_workspace_rule_to_local(scripts_dir: Path) -> ReportingMigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    spec = importlib.util.spec_from_file_location(
        "migration_v0_14_0_move_workspace_rule_to_local", scripts_dir.parent / SCRIPT_PATH
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("ReportingMigrationScript", module)


def _snapshot(root: Path) -> dict[str, str | bytes | None]:
    """直下の名前ごとに、リンクの向き先かファイルの中身（フォルダは None）を返却する。"""
    return {path.name: _content(path) for path in sorted(root.iterdir())}


def _content(path: Path) -> str | bytes | None:
    """リンクをたどらずに中身を返却する。"""
    if path.is_symlink():
        return os.readlink(path)
    return None if path.is_dir() else path.read_bytes()


def _file(text: str | bytes) -> Callable[[Path], None]:
    """CLAUDE.md を、決めた中身の通常のファイルにする関数を作る。"""

    def prepare(root: Path) -> None:
        """改行を変えずに書き込む。"""
        (root / "CLAUDE.md").write_bytes(text if isinstance(text, bytes) else text.encode())

    return prepare


def _link(link_to: str) -> Callable[[Path], None]:
    """CLAUDE.md を、決めた向き先のリンクにする関数を作る。"""

    def prepare(root: Path) -> None:
        """リンクを作る。"""
        (root / "CLAUDE.md").symlink_to(link_to)

    return prepare


def _folder(root: Path) -> None:
    """CLAUDE.md という名前のフォルダを作る。"""
    (root / "CLAUDE.md").mkdir()


def _nothing(_root: Path) -> None:
    """何も配置しない。"""


def _link_to_rule(root: Path) -> None:
    """CLAUDE.md を、見出しを持つほかのファイルを指すリンクにする。"""
    other = root.parent / "other.md"
    other.write_bytes(RULE_BODY.encode())
    (root / "CLAUDE.md").symlink_to(other)


def _with_local_file(root: Path) -> None:
    """決まりのファイルと、通常のファイルの CLAUDE.local.md を配置する。"""
    (root / "CLAUDE.md").write_bytes(RULE_BODY.encode())
    (root / "CLAUDE.local.md").write_bytes("利用者の文".encode())


def _with_local_link(root: Path) -> None:
    """決まりのファイルと、向き先の無いリンクの CLAUDE.local.md を配置する。"""
    (root / "CLAUDE.md").write_bytes(RULE_BODY.encode())
    (root / "CLAUDE.local.md").symlink_to("/none.md")


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(RULE_BODY, id="workspace_heading"),
        pytest.param(f"@~/共通.md\r\n@/b.md\r\n\r\n# ローカルルール{RULE_TABLE}", id="imports_and_local_heading"),
        pytest.param("@/a.md\r\n@~/b.md\r\n", id="imports_only"),
        pytest.param(f"\ufeff{RULE_BODY}", id="bom"),
    ],
)
def test_migrate(move_workspace_rule_to_local: ReportingMigrationScript, tmp_path: Path, body: str) -> None:
    """決まりのファイルを、中身を変えずに改名する（正常系）。"""
    # 準備
    _file(body)(tmp_path)
    # 実行
    result = move_workspace_rule_to_local.migrate(tmp_path)
    # 検証
    assert result == (["CLAUDE.md", "CLAUDE.local.md"], [])
    assert _snapshot(tmp_path) == {"CLAUDE.local.md": body.encode()}


NOT_RULE = "MindStella の決まりのファイルでないため"
LINK = "ほかのファイルを指すリンクのため"
LOCAL_EXISTS = "CLAUDE.local.md が既にあるため"


@pytest.mark.parametrize(
    ("prepare", "reason"),
    [
        pytest.param(_file("このリポジトリの説明\n"), NOT_RULE, id="description"),
        pytest.param(_file(f"説明\n\n{RULE_BODY}"), NOT_RULE, id="heading_after_description"),
        pytest.param(_file("@AGENTS.md\n"), NOT_RULE, id="agents_only"),
        pytest.param(_file(f"@./rules.md\n{RULE_BODY}"), NOT_RULE, id="relative_import"),
        pytest.param(_file(""), NOT_RULE, id="empty"),
        pytest.param(_file(b"\xff\xfe"), "参照できないため", id="not_utf8"),
        pytest.param(_folder, "ファイルでないため", id="folder"),
        pytest.param(_link_to_rule, LINK, id="other_link"),
        pytest.param(_link("/none.md"), LINK, id="other_broken_link"),
        pytest.param(_with_local_file, LOCAL_EXISTS, id="local_file"),
        pytest.param(_with_local_link, LOCAL_EXISTS, id="local_broken_link"),
    ],
)
def test_migrate_when_kept(
    move_workspace_rule_to_local: ReportingMigrationScript,
    tmp_path: Path,
    prepare: Callable[[Path], None],
    reason: str,
) -> None:
    """改名しないファイルは変えずに理由を報告する（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    root.mkdir()
    prepare(root)
    before = _snapshot(root)
    # 実行
    changed, [report] = move_workspace_rule_to_local.migrate(root)
    # 検証
    assert changed == []
    assert report.startswith(f"kept_file: CLAUDE.md: {reason}")
    assert _snapshot(root) == before


def _link_to_original(root: Path) -> None:
    """CLAUDE.md を、ある原本を指すリンクにする。"""
    original = root.parent / "ms" / "plugins" / "mindstella" / "content" / "workspace-rules.md"
    original.parent.mkdir(parents=True)
    original.write_bytes(RULE_BODY.encode())
    (root / "CLAUDE.md").symlink_to(original)


def _already_moved(root: Path) -> None:
    """改名を終えた後と同じに、CLAUDE.local.md のみを配置する。"""
    (root / "CLAUDE.local.md").write_bytes(RULE_BODY.encode())


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_nothing, id="missing"),
        pytest.param(_link_to_original, id="original"),
        pytest.param(_link(ORIGINAL), id="original_missing"),
        pytest.param(_already_moved, id="again"),
    ],
)
def test_migrate_when_nothing(
    move_workspace_rule_to_local: ReportingMigrationScript, tmp_path: Path, prepare: Callable[[Path], None]
) -> None:
    """対象が無ければ何もせず、もう一度当てても変わらない（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    root.mkdir()
    prepare(root)
    before = _snapshot(root)
    # 実行
    result = move_workspace_rule_to_local.migrate(root)
    # 検証
    assert result == ([], [])
    assert _snapshot(root) == before
