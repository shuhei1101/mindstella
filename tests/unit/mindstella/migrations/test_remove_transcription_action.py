"""migrations/v0.14.0/scripts/remove_transcription_action.py（文字起こし後の挙動を削除する変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "remove_transcription_action.py"

# ワークスペースの直下からの、設定と保存待ちの編集のファイル
SETTINGS_PATH = Path(".mindstella") / "config.yaml"
EDITS_PATH = Path(".mindstella") / "edits.yaml"

# 題名を変える保存待ちの編集（変換の対象にならない）
SUMMARY_EDIT: dict[str, object] = {
    "id": "E-2",
    "target": "settings",
    "op": "setting",
    "key": "summary",
    "value": "新しい題名",
    "before": "題名",
}


@pytest.fixture
def remove_transcription_action(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location(
        "migration_v0_14_0_remove_transcription_action", path
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _dump(data: object) -> str:
    """記録と同じ記載方法の YAML にする。"""
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


def _write(root: Path, *, settings: str | None = None, edits: str | None = None) -> None:
    """設定と保存待ちの編集のファイルに中身を書き込む。None のファイルは書き込まない。"""
    # どちらのファイルも持たないワークスペースは、記録のフォルダだけを作る
    (root / SETTINGS_PATH).parent.mkdir(parents=True, exist_ok=True)
    if settings is not None:
        (root / SETTINGS_PATH).write_text(settings, encoding="utf-8")
    if edits is not None:
        (root / EDITS_PATH).write_text(edits, encoding="utf-8")


def _snapshot(root: Path) -> dict[str, str]:
    """記録のフォルダのファイルの名前と中身を返却する。"""
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted((root / SETTINGS_PATH).parent.iterdir())
    }


def _transcription_edit(value: object, before: object) -> dict[str, object]:
    """文字起こしの設定を変える保存待ちの編集を作る。"""
    return {
        "id": "E-1",
        "target": "settings",
        "op": "setting",
        "key": "transcription",
        "value": value,
        "before": before,
    }


def _edits(*items: dict[str, object]) -> str:
    """保存待ちの編集のファイルの中身を作る。"""
    return _dump({"seq": 2, "new_seq": 1, "items": list(items)})


@pytest.mark.parametrize(
    ("transcription", "expected"),
    [
        pytest.param(
            {"action": "send"},
            {"id": "ws", "summary": "題名", "history_limit": 50},
            id="action_only",
        ),
        pytest.param(
            {"action": "insert", "preset": "開発"},
            {
                "id": "ws",
                "transcription": {"preset": "開発"},
                "summary": "題名",
                "history_limit": 50,
            },
            id="with_preset",
        ),
    ],
)
def test_migrate(
    remove_transcription_action: MigrationScript,
    tmp_path: Path,
    transcription: dict[str, object],
    expected: dict[str, object],
) -> None:
    """設定から挙動を削除し、空になった設定のキーも削除する（正常系）。"""
    # 準備
    settings = {"id": "ws", "transcription": transcription, "summary": "題名", "history_limit": 50}
    _write(tmp_path, settings=_dump(settings))
    # 実行
    result = remove_transcription_action.migrate(tmp_path)
    # 検証（ほかのキーと並びは変えず、無い保存待ちの編集は作らない）
    assert result == [".mindstella/config.yaml"]
    assert _snapshot(tmp_path) == {"config.yaml": _dump(expected)}


@pytest.mark.parametrize(
    ("value", "before", "expected"),
    [
        pytest.param({"action": "insert"}, {"action": "send"}, [], id="same_after_removal"),
        pytest.param(
            {"action": "insert", "preset": "一般"},
            {"action": "insert", "preset": "開発"},
            [_transcription_edit({"preset": "一般"}, {"preset": "開発"})],
            id="preset_changed",
        ),
        pytest.param(
            {"action": "send", "preset": "一般"},
            None,
            [_transcription_edit({"preset": "一般"}, None)],
            id="without_before",
        ),
        pytest.param(
            {"action": "send"},
            {"action": "send", "preset": "開発"},
            [_transcription_edit(None, {"preset": "開発"})],
            id="preset_removed",
        ),
    ],
)
def test_migrate_when_pending_edits(
    remove_transcription_action: MigrationScript,
    tmp_path: Path,
    value: object,
    before: object,
    expected: list[dict[str, object]],
) -> None:
    """保存待ちの編集の値からも削除し、同じ値になった編集は削除する（正常系）。"""
    # 準備
    _write(tmp_path, edits=_edits(_transcription_edit(value, before), SUMMARY_EDIT))
    # 実行
    result = remove_transcription_action.migrate(tmp_path)
    # 検証（題名の編集と番号は変えない）
    assert result == [".mindstella/edits.yaml"]
    assert _snapshot(tmp_path) == {"edits.yaml": _edits(*expected, SUMMARY_EDIT)}


def _prepare_without_transcription(module: MigrationScript, root: Path) -> None:
    """文字起こしの設定を持たない設定を書き込む。"""
    _write(root, settings=_dump({"summary": "題名"}))


def _prepare_preset_only(module: MigrationScript, root: Path) -> None:
    """プリセットだけを持つ設定と保存待ちの編集を書き込む。"""
    _write(
        root,
        settings=_dump({"summary": "題名", "transcription": {"preset": "開発"}}),
        edits=_edits(_transcription_edit({"preset": "一般"}, {"preset": "開発"})),
    )


def _prepare_missing(module: MigrationScript, root: Path) -> None:
    """記録のフォルダだけを作り、ファイルは書き込まない。"""
    _write(root)


def _prepare_migrated(module: MigrationScript, root: Path) -> None:
    """挙動を持つ設定と保存待ちの編集を書き込んで、1 回当てておく。"""
    edit = _transcription_edit({"action": "send"}, {"action": "send", "preset": "開発"})
    _write(
        root,
        settings=_dump({"summary": "題名", "transcription": {"action": "send", "preset": "開発"}}),
        edits=_edits(edit, SUMMARY_EDIT),
    )
    module.migrate(root)


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_without_transcription, id="without_transcription"),
        pytest.param(_prepare_preset_only, id="preset_only"),
        pytest.param(_prepare_missing, id="without_file"),
        pytest.param(_prepare_migrated, id="already_migrated"),
    ],
)
def test_migrate_when_already_current(
    remove_transcription_action: MigrationScript,
    tmp_path: Path,
    prepare: Callable[[MigrationScript, Path], None],
) -> None:
    """挙動を持たない場合は何も記載せず、もう一度当てても変わらない（正常系）。"""
    # 準備
    prepare(remove_transcription_action, tmp_path)
    before = _snapshot(tmp_path)
    # 実行
    result = remove_transcription_action.migrate(tmp_path)
    # 検証（無いファイルを作らない）
    assert result == []
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize(
    ("settings", "edits", "broken"),
    [
        pytest.param(
            "transcription: [1\n",
            _edits(_transcription_edit({"action": "send"}, None)),
            "config.yaml",
            id="config",
        ),
        pytest.param(
            _dump({"transcription": {"action": "send"}}), "items: [1\n", "edits.yaml", id="edits"
        ),
    ],
)
def test_migrate_when_invalid_yaml(
    remove_transcription_action: MigrationScript,
    tmp_path: Path,
    settings: str,
    edits: str,
    broken: str,
) -> None:
    """解析できない YAML では、どちらのファイルも書き換えずに失敗する（異常系）。"""
    # 準備
    _write(tmp_path, settings=settings, edits=edits)
    before = _snapshot(tmp_path)
    # 実行・検証
    with pytest.raises(RuntimeError, match=broken):
        remove_transcription_action.migrate(tmp_path)
    assert _snapshot(tmp_path) == before
