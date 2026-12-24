"""migrations/v0.14.0/scripts/raise_mdmark_version_with_fill.py（fill を持たない mdmark のタグを v0.17.0 へ書き換える変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
import yaml

# 変換の関数（ワークスペースの直下を受け、変えたファイルと報告の行を返却する）
type Migrate = Callable[[Path], tuple[list[str], list[str]]]

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "raise_mdmark_version_with_fill.py"

# ワークスペースの直下からの設定のファイル
SETTINGS_PATH = Path(".mindstella") / "config.yaml"


@pytest.fixture
def migrate(scripts_dir: Path) -> Migrate:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込み、変換の関数を返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location(
        "migration_v0_14_0_raise_mdmark_version_with_fill", path
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("Migrate", vars(module)["migrate"])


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


def test_migrate(migrate: Migrate, tmp_path: Path) -> None:
    """fill を持たないタグを書き換え、書き換える前のタグを報告する（正常系）。"""
    # 準備
    settings = {
        "id": "ws",
        "summary": "題名",
        "mdmark": {"version": "v0.16.0", "map": {"kinds": {"llm": {"shape": "rounded"}}}},
        "history_limit": 50,
    }
    path = _write(tmp_path, _dump(settings))
    # 実行
    result = migrate(tmp_path)
    # 検証（map とほかのキーと並びは変えない）
    saved = cast("dict[str, object]", yaml.safe_load(path.read_text(encoding="utf-8")))
    assert result == ([".mindstella/config.yaml"], ["config.yaml: mdmark.version: v0.16.0"])
    assert saved == {
        "id": "ws",
        "summary": "題名",
        "mdmark": {"version": "v0.17.0", "map": {"kinds": {"llm": {"shape": "rounded"}}}},
        "history_limit": 50,
    }
    assert list(saved) == ["id", "summary", "mdmark", "history_limit"]
    assert list(cast("dict[str, object]", saved["mdmark"])) == ["version", "map"]


def _prepare_latest(migrate: Migrate, root: Path) -> Path:
    """`latest` を持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"version": "latest"}}))


def _prepare_supported_tag(migrate: Migrate, root: Path) -> Path:
    """`fill` を持つ最初のタグを持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"version": "v0.17.0"}}))


def _prepare_newer_tag(migrate: Migrate, root: Path) -> Path:
    """`fill` を持つ最初のタグより後のタグを持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"version": "v0.17.1"}}))


def _prepare_without_mdmark(migrate: Migrate, root: Path) -> Path:
    """mdmark の設定を持たない設定を書き込む。"""
    return _write(root, _dump({"summary": "題名"}))


def _prepare_map_only(migrate: Migrate, root: Path) -> Path:
    """mdmark の設定が map のみを持つ設定を書き込む。"""
    return _write(root, _dump({"summary": "題名", "mdmark": {"map": {"kinds": {}}}}))


def _prepare_missing(migrate: Migrate, root: Path) -> Path:
    """記録のフォルダだけを作り、ファイルは書き込まない。"""
    return _write(root, None)


def _prepare_migrated(migrate: Migrate, root: Path) -> Path:
    """`fill` を持たないタグを持つ設定を書き込んで、1 回当てておく。"""
    path = _write(root, _dump({"summary": "題名", "mdmark": {"version": "v0.16.0"}}))
    migrate(root)
    return path


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_latest, id="latest"),
        pytest.param(_prepare_supported_tag, id="supported_tag"),
        pytest.param(_prepare_newer_tag, id="newer_tag"),
        pytest.param(_prepare_without_mdmark, id="without_mdmark"),
        pytest.param(_prepare_map_only, id="map_only"),
        pytest.param(_prepare_missing, id="without_file"),
        pytest.param(_prepare_migrated, id="already_migrated"),
    ],
)
def test_migrate_when_supported(
    migrate: Migrate,
    tmp_path: Path,
    prepare: Callable[[Migrate, Path], Path],
) -> None:
    """受け付ける値と mdmark の設定が無い場合は何も記載せず、もう一度当てても変わらない（正常系）。"""
    # 準備
    path = prepare(migrate, tmp_path)
    before = _read(path)
    # 実行
    result = migrate(tmp_path)
    # 検証（無いファイルを作らない）
    assert result == ([], [])
    assert _read(path) == before


def test_migrate_when_invalid_yaml(
    migrate: Migrate, tmp_path: Path
) -> None:
    """解析できない YAML では何も記載せずに失敗する（異常系）。"""
    # 準備
    text = "mdmark: [1\n"
    path = _write(tmp_path, text)
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"config\.yaml"):
        migrate(tmp_path)
    assert path.read_text(encoding="utf-8") == text
