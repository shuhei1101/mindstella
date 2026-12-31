"""migrations/v0.14.0/scripts/reset_unsupported_mdmark_version.py（受け付けない mdmark のタグを latest へ戻す変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import ReportingMigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "reset_unsupported_mdmark_version.py"

# ワークスペースの直下からの設定のファイル
SETTINGS_PATH = Path(".mindstella") / "config.yaml"


@pytest.fixture
def reset_unsupported_mdmark_version(scripts_dir: Path) -> ReportingMigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location(
        "migration_v0_14_0_reset_unsupported_mdmark_version", path
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("ReportingMigrationScript", module)


def _write(root: Path, text: str | None) -> Path:
    """設定のファイルに中身を書き込んで、そのパスを返却する。text が None なら書き込まない。"""
    path = root / SETTINGS_PATH
    # ファイルを持たないワークスペースは、記録のフォルダだけを作る
    path.parent.mkdir(parents=True, exist_ok=True)
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


def _read(path: Path) -> str | None:
    """ファイルの中身を返却する。ファイルが無ければ None を返却する。"""
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def _dump(data: object) -> str:
    """記録と同じ記載方法の YAML にする。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


@pytest.mark.parametrize(
    "tag",
    [pytest.param("v0.15.0", id="last_unsupported"), pytest.param("v0.9.10", id="numeric")],
)
def test_migrate(reset_unsupported_mdmark_version: ReportingMigrationScript, tmp_path: Path, tag: str) -> None:
    """受け付けないタグを latest へ書き換え、戻したタグを報告する（正常系）。"""
    # 準備
    settings = {
        "id": "ws",
        "summary": "題名",
        "mdmark": {"version": tag, "map": {"kinds": {"llm": {"shape": "rounded"}}}},
        "history_limit": 50,
    }
    path = _write(tmp_path, _dump(settings))
    # 実行
    result = reset_unsupported_mdmark_version.migrate(tmp_path)
    # 検証（map とほかのキーと並びは変えない）
    saved = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    assert result == ([".mindstella/config.yaml"], [f"config.yaml: mdmark.version: {tag}"])
    assert saved == {
        "id": "ws",
        "summary": "題名",
        "mdmark": {"version": "latest", "map": {"kinds": {"llm": {"shape": "rounded"}}}},
        "history_limit": 50,
    }
    assert list(saved) == ["id", "summary", "mdmark", "history_limit"]
    assert list(as_dict(saved["mdmark"])) == ["version", "map"]


def _prepare_latest(module: ReportingMigrationScript, root: Path) -> Path:
    """`latest` を持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"version": "latest"}}))


def _prepare_supported_tag(module: ReportingMigrationScript, root: Path) -> Path:
    """受け付けるタグを持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"version": "v0.16.0"}}))


def _prepare_without_mdmark(module: ReportingMigrationScript, root: Path) -> Path:
    """mdmark の設定を持たない設定を書き込む。"""
    return _write(root, _dump({"summary": "題名"}))


def _prepare_map_only(module: ReportingMigrationScript, root: Path) -> Path:
    """mdmark の設定が map のみを持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"map": {"kinds": {}}}}))


def _prepare_missing(module: ReportingMigrationScript, root: Path) -> Path:
    """記録のフォルダだけを作り、ファイルは書き込まない。"""
    return _write(root, None)


def _prepare_migrated(module: ReportingMigrationScript, root: Path) -> Path:
    """受け付けないタグを持つ設定を書き込んで、1 回当てておく。"""
    path = _write(root, _dump({"summary": "題名", "mdmark": {"version": "v0.15.0"}}))
    module.migrate(root)
    return path


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_latest, id="latest"),
        pytest.param(_prepare_supported_tag, id="supported_tag"),
        pytest.param(_prepare_without_mdmark, id="without_mdmark"),
        pytest.param(_prepare_map_only, id="map_only"),
        pytest.param(_prepare_missing, id="without_file"),
        pytest.param(_prepare_migrated, id="already_migrated"),
    ],
)
def test_migrate_when_supported(
    reset_unsupported_mdmark_version: ReportingMigrationScript,
    tmp_path: Path,
    prepare: Callable[[ReportingMigrationScript, Path], Path],
) -> None:
    """受け付ける値と mdmark の設定が無い場合は何も記載せず、もう一度当てても変わらない（正常系）。"""
    # 準備
    path = prepare(reset_unsupported_mdmark_version, tmp_path)
    before = _read(path)
    # 実行
    result = reset_unsupported_mdmark_version.migrate(tmp_path)
    # 検証（無いファイルを作らない）
    assert result == ([], [])
    assert _read(path) == before


def test_migrate_when_invalid_yaml(
    reset_unsupported_mdmark_version: ReportingMigrationScript, tmp_path: Path
) -> None:
    """解析できない YAML では何も記載せずに失敗する（異常系）。"""
    # 準備
    text = "mdmark: [1\n"
    path = _write(tmp_path, text)
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"config\.yaml"):
        reset_unsupported_mdmark_version.migrate(tmp_path)
    assert path.read_text(encoding="utf-8") == text
