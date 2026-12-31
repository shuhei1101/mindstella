"""migrations/v0.14.0/scripts/report_old_rules.py（残っている前のバージョンの決まりを報告する変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from migration_helpers import ReportingMigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "report_old_rules.py"


@pytest.fixture
def report_old_rules(scripts_dir: Path) -> ReportingMigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_report_old_rules", scripts_dir.parent / SCRIPT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("ReportingMigrationScript", module)


@pytest.mark.parametrize(
    ("content", "reported"),
    [
        pytest.param(b"rules:\n  - content: a\n", 1, id="one_rule"),
        pytest.param(b"rules: [\n", 1, id="not_yaml"),
        pytest.param(b"\xff\xfe", 1, id="not_utf8"),
        pytest.param(b"rules: []\n", 0, id="no_rules"),
        pytest.param(b"", 0, id="empty"),
        pytest.param(None, 0, id="missing"),
    ],
)
def test_migrate(
    report_old_rules: ReportingMigrationScript, tmp_path: Path, content: bytes | None, reported: int
) -> None:
    """決まりが残っている場合のみ報告し、ファイルを変えない（正常系）。"""
    # 準備
    path = tmp_path / ".mindstella" / "rules.yaml"
    path.parent.mkdir()
    if content is not None:
        path.write_bytes(content)
    # 実行
    first = report_old_rules.migrate(tmp_path)
    second = report_old_rules.migrate(tmp_path)
    # 検証
    changed, reports = first
    assert (changed, len(reports)) == ([], reported)
    assert all(report.startswith("kept_file: .mindstella/rules.yaml: ") for report in reports)
    assert all(name in report for report in reports for name in ("session-prompts.md", "turn-prompts.md"))
    assert second == first
    assert (path.read_bytes() if path.exists() else None) == content
