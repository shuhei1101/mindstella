"""migrations/v0.14.0/scripts/rename_type_keys.py（タスク・資料の種類のキーを改名する変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_list

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "rename_type_keys.py"

# ワークスペースの直下からの記録のファイル
TASKS_PATH = Path(".mindstella") / "tasks.yaml"
DOCS_PATH = Path(".mindstella") / "docs.yaml"
HISTORY_PATH = Path(".mindstella") / "history.yaml"
EDITS_PATH = Path(".mindstella") / "edits.yaml"


@pytest.fixture
def rename_type_keys(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_rename_type_keys", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _write(root: Path, relative: Path, text: str | None) -> Path:
    """ワークスペースのファイルに中身を書き込んで、そのパスを返却する。text が None なら書き込まない。"""
    path = root / relative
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


def _edit(edit_id: str, target: str, op: str, key: str, value: object) -> dict[str, object]:
    """保存待ちの編集を 1 件作る。"""
    return {
        "id": edit_id,
        "target": target,
        "op": op,
        "key": key,
        "value": value,
        "created": "2026-12-01T00:00:00+00:00",
    }


# 改名するキーを持つワークスペースの記録（test_migrate と、その後にもう一度当てるケースで使用する）
TASKS = {"items": [{"id": "T-1", "title": "作業する", "kind": "作業", "status": "未着手"}]}
DOCS = {"items": [{"id": "A-1", "title": "構成図", "kind": "図", "status": "下書き"}]}
HISTORY = {
    "items": {
        "T-1": {
            "history": [
                {
                    "seq": 1,
                    "at": "2026-11-01T00:00:00+00:00",
                    "by": "ai",
                    "before": {"kind": "調査", "title": "旧"},
                }
            ]
        },
        "D-1": {
            "history": [
                {"seq": 2, "at": "2026-11-01T00:00:00+00:00", "by": "ai", "before": {"kind": "x"}}
            ]
        },
    }
}
EDITS = {
    "seq": 5,
    "new_seq": 1,
    "items": [
        _edit("E-1", "T-1", "set", "kind", "検証"),
        _edit("E-2", "A-1", "set", "kind", "表"),
        _edit("E-3", "D-1", "set", "kind", "x"),
        _edit("E-4", "new-1", "item-add", "tasks", {"title": "t", "kind": "検証"}),
        _edit("E-5", "new-1", "set", "kind", "作業"),
    ],
}


def _write_all(root: Path) -> tuple[Path, Path, Path, Path]:
    """改名するキーを持つ 4 つのファイルを書き込んで、そのパスを返却する。"""
    return (
        _write(root, TASKS_PATH, _dump(TASKS)),
        _write(root, DOCS_PATH, _dump(DOCS)),
        _write(root, HISTORY_PATH, _dump(HISTORY)),
        _write(root, EDITS_PATH, _dump(EDITS)),
    )


def test_migrate(rename_type_keys: MigrationScript, tmp_path: Path) -> None:
    """項目・変更履歴・保存待ちの編集の種類のキーを改名する（正常系）。"""
    # 準備
    tasks_path, docs_path, history_path, edits_path = _write_all(tmp_path)
    # 実行
    changed = rename_type_keys.migrate(tmp_path)
    # 検証
    saved_tasks = as_dict(cast("object", yaml.safe_load(tasks_path.read_text(encoding="utf-8"))))
    saved_docs = as_dict(cast("object", yaml.safe_load(docs_path.read_text(encoding="utf-8"))))
    saved_history = as_dict(cast("object", yaml.safe_load(history_path.read_text(encoding="utf-8"))))
    saved_edits = as_dict(cast("object", yaml.safe_load(edits_path.read_text(encoding="utf-8"))))
    assert changed == [
        ".mindstella/tasks.yaml",
        ".mindstella/docs.yaml",
        ".mindstella/history.yaml",
        ".mindstella/edits.yaml",
    ]
    # キーは `kind` と同じ位置に入る
    assert list(as_dict(as_list(saved_tasks["items"])[0]).items()) == [
        ("id", "T-1"),
        ("title", "作業する"),
        ("task_type", "作業"),
        ("status", "未着手"),
    ]
    assert list(as_dict(as_list(saved_docs["items"])[0]).items()) == [
        ("id", "A-1"),
        ("title", "構成図"),
        ("doc_type", "図"),
        ("status", "下書き"),
    ]
    assert list(as_dict(as_dict(as_list(as_dict(as_dict(saved_history["items"])["T-1"])["history"])[0])["before"]).items()) == [
        ("task_type", "調査"),
        ("title", "旧"),
    ]
    assert as_dict(saved_history["items"])["D-1"] == HISTORY["items"]["D-1"]
    assert saved_edits["items"] == [
        _edit("E-1", "T-1", "set", "task_type", "検証"),
        _edit("E-2", "A-1", "set", "doc_type", "表"),
        _edit("E-3", "D-1", "set", "kind", "x"),
        _edit("E-4", "new-1", "item-add", "tasks", {"title": "t", "task_type": "検証"}),
        _edit("E-5", "new-1", "set", "task_type", "作業"),
    ]
    assert list(as_dict(as_dict(as_list(saved_edits["items"])[3])["value"])) == ["title", "task_type"]


# 改名するキーを持たないワークスペースの記録
CURRENT_TEXTS = {
    TASKS_PATH: "items:\n- id: T-1\n  title: 作業する\n  task_type: 作業\n",
    DOCS_PATH: "items:\n- id: A-1\n  title: 構成図\n  doc_type: 図\n",
    HISTORY_PATH: "items:\n  T-1:\n    history:\n    - seq: 1\n      before:\n        title: 旧\n",
    EDITS_PATH: (
        "seq: 1\nnew_seq: 0\nitems:\n- id: E-1\n  target: T-1\n  op: set\n  key: title\n  value: t\n"
        "  created: '2026-12-01T00:00:00+00:00'\n"
    ),
}


def _prepare_current(module: MigrationScript, root: Path) -> list[Path]:
    """改名するキーを持たない 4 つのファイルを書き込む。"""
    return [_write(root, relative, text) for relative, text in CURRENT_TEXTS.items()]


def _prepare_missing(module: MigrationScript, root: Path) -> list[Path]:
    """記録のフォルダだけを作り、ファイルは書き込まない。"""
    return [_write(root, relative, None) for relative in CURRENT_TEXTS]


def _prepare_migrated(module: MigrationScript, root: Path) -> list[Path]:
    """改名するキーを持つ 4 つのファイルを書き込んで、1 回当てておく。"""
    paths = list(_write_all(root))
    module.migrate(root)
    return paths


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_current, id="without_kind"),
        pytest.param(_prepare_missing, id="without_files"),
        pytest.param(_prepare_migrated, id="already_migrated"),
    ],
)
def test_migrate_when_no_kind_keys(
    rename_type_keys: MigrationScript,
    tmp_path: Path,
    prepare: Callable[[MigrationScript, Path], list[Path]],
) -> None:
    """改名するキーが無ければ何も記載せず、もう一度当てても変わらない（正常系）。"""
    # 準備
    paths = prepare(rename_type_keys, tmp_path)
    before = [_read(path) for path in paths]
    # 実行
    changed = rename_type_keys.migrate(tmp_path)
    # 検証（無いファイルを作らない）
    assert changed == []
    assert [_read(path) for path in paths] == before


def test_migrate_when_invalid_yaml(rename_type_keys: MigrationScript, tmp_path: Path) -> None:
    """解析できない YAML では何も記載せずに失敗する（異常系）。"""
    # 準備
    tasks_text = _dump(TASKS)
    edits_text = "seq: [1\n"
    tasks_path = _write(tmp_path, TASKS_PATH, tasks_text)
    edits_path = _write(tmp_path, EDITS_PATH, edits_text)
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"edits\.yaml"):
        rename_type_keys.migrate(tmp_path)
    assert tasks_path.read_text(encoding="utf-8") == tasks_text
    assert edits_path.read_text(encoding="utf-8") == edits_text
