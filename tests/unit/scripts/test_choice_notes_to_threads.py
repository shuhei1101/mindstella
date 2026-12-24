"""migrations/v0.14.0/scripts/choice_notes_to_threads.py（案の選択の一言をスレッドへ移す変換）の単体テスト。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_list

if TYPE_CHECKING:
    from collections.abc import Callable

    from migration_helpers import MigrationScript

# 変換のスクリプトの、プラグインの `skills/mindmap/` からの場所
SCRIPT_PATH = Path("migrations") / "v0.14.0" / "scripts" / "choice_notes_to_threads.py"

# ワークスペースの直下からの記録のファイル
DECISIONS = Path(".mindstella") / "decisions.yaml"
THREADS = Path(".mindstella") / "threads.yaml"
COMMENTS = Path(".mindstella") / "comments.yaml"

# 送信した日時（T1・T2）と溜めた日時（T3）
T1 = "2026-11-27T09:00:00+00:00"
T2 = "2026-11-27T10:00:00+00:00"
T3 = "2026-11-28T09:00:00+00:00"

# 案 A・B を持つ未決定の検討事項の案
OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


@pytest.fixture
def choice_notes_to_threads(scripts_dir: Path) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = scripts_dir.parent / SCRIPT_PATH
    spec = importlib.util.spec_from_file_location("migration_v0_14_0_choice_notes_to_threads", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)


def _decision(decision_id: str, user_choice: dict[str, object] | None) -> dict[str, object]:
    """案 A・B を持つ未決定の検討事項を作る。user_choice が None なら利用者の選択を持たない。"""
    item: dict[str, object] = {
        "id": decision_id,
        "title": f"{decision_id} のタイトル",
        "status": "未決定",
        "options": OPTIONS,
        "created": T1,
        "updated": T1,
    }
    # 利用者の選択を持つ検討事項だけ user_choice を付ける
    if user_choice is not None:
        item["user_choice"] = user_choice
    return item


def _thread(thread_id: str) -> dict[str, object]:
    """項目を指さないオープンのスレッドを作る。"""
    return {
        "id": thread_id,
        "target": None,
        "status": "open",
        "tags": [],
        "summary": None,
        "events": [],
        "posts": [
            {
                "id": f"{thread_id}-1",
                "author": "user",
                "body": "前からあるスレッド",
                "created": T1,
                "read": True,
                "taken": T1,
                "seen": True,
            }
        ],
    }


def _write(root: Path, relative: Path, data: dict[str, object]) -> None:
    """記録のファイルに YAML を書き込む。"""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _read(root: Path, relative: Path) -> object:
    """記録のファイルの YAML を読み込む。"""
    return cast("object", yaml.safe_load((root / relative).read_text(encoding="utf-8")))


def _snapshot(root: Path) -> dict[str, bytes]:
    """ワークスペースの全てのファイルの中身を、直下からの相対パスごとに返却する。"""
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def _write_sample(root: Path) -> None:
    """一言を持つ送信済みの選択 D-1・一言の無い D-2・TH-1 と、一言を持つレビュー中の案の選択 C-1 を書き込む。"""
    _write(
        root,
        DECISIONS,
        {
            "items": [
                _decision("D-1", {"key": "B", "note": "費用を優先する", "at": T1}),
                _decision("D-2", {"key": "A", "at": T2}),
                _decision("D-3", None),
            ]
        },
    )
    _write(root, THREADS, {"items": [_thread("TH-1")]})
    _write(
        root,
        COMMENTS,
        {
            "seq": 1,
            "items": [
                {"id": "C-1", "target": "D-3", "choice": {"key": "A"}, "body": "後で決める", "created": T3}
            ],
        },
    )


def test_migrate(choice_notes_to_threads: MigrationScript, tmp_path: Path) -> None:
    """送信済みの一言をスレッドへ、レビュー中の一言を新規スレッドへ移す（正常系）。"""
    # 準備
    _write_sample(tmp_path)
    # 実行
    changed = choice_notes_to_threads.migrate(tmp_path)
    # 検証
    decisions = {item["id"]: item for item in as_dicts(as_dict(_read(tmp_path, DECISIONS))["items"])}
    assert as_dict(decisions["D-1"])["user_choice"] == {"key": "B", "at": T1}
    assert as_dict(decisions["D-2"])["user_choice"] == {"key": "A", "at": T2}
    assert as_dict(decisions["D-1"])["updated"] == T1
    threads = as_dict(_read(tmp_path, THREADS))["items"]
    assert [thread["id"] for thread in as_dicts(threads)] == ["TH-1", "TH-2"]
    assert as_list(threads)[1] == {
        "id": "TH-2",
        "target": "D-1",
        "status": "open",
        "tags": [],
        "summary": None,
        "events": [],
        "posts": [
            {
                "id": "TH-2-1",
                "author": "user",
                "body": "費用を優先する",
                "created": T1,
                "read": False,
                "taken": None,
                "seen": True,
            }
        ],
    }
    comments = _read(tmp_path, COMMENTS)
    assert as_dict(comments)["seq"] == 2
    assert as_dict(comments)["items"] == [
        {"id": "C-1", "target": "D-3", "choice": {"key": "A"}, "created": T3},
        {"id": "C-2", "target": "D-3", "body": "後で決める", "created": T3},
    ]
    assert changed == [
        ".mindstella/decisions.yaml",
        ".mindstella/threads.yaml",
        ".mindstella/comments.yaml",
    ]


def _prepare_no_notes(root: Path, _module: MigrationScript) -> None:
    """一言を持たない利用者の選択と、本文を持たないレビュー中の案の選択だけを書き込む。"""
    _write(root, DECISIONS, {"items": [_decision("D-1", {"key": "A", "at": T2})]})
    _write(
        root,
        COMMENTS,
        {"seq": 1, "items": [{"id": "C-1", "target": "D-1", "choice": {"key": "B"}, "created": T3}]},
    )


def _prepare_no_files(root: Path, _module: MigrationScript) -> None:
    """記録のファイルを持たない記録のフォルダだけを作る。"""
    (root / ".mindstella").mkdir()


def _prepare_again(root: Path, module: MigrationScript) -> None:
    """test_migrate と同じ記録に一度当てた後の状態にする。"""
    _write_sample(root)
    module.migrate(root)


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_prepare_no_notes, id="no_notes"),
        pytest.param(_prepare_no_files, id="no_files"),
        pytest.param(_prepare_again, id="again"),
    ],
)
def test_migrate_when_no_notes(
    choice_notes_to_threads: MigrationScript,
    tmp_path: Path,
    prepare: Callable[[Path, MigrationScript], None],
) -> None:
    """一言が無ければ何も書かず、もう一度当てても変わらない（正常系）。"""
    # 準備
    prepare(tmp_path, choice_notes_to_threads)
    before = _snapshot(tmp_path)
    # 実行
    changed = choice_notes_to_threads.migrate(tmp_path)
    # 検証
    assert changed == []
    assert _snapshot(tmp_path) == before


def test_migrate_when_invalid_yaml(choice_notes_to_threads: MigrationScript, tmp_path: Path) -> None:
    """読めない YAML では何も書かずに失敗する（異常系）。"""
    # 準備
    _write(tmp_path, DECISIONS, {"items": [_decision("D-1", {"key": "B", "note": "費用を優先する", "at": T1})]})
    (tmp_path / COMMENTS).write_text("items: [\n", encoding="utf-8")
    before = _snapshot(tmp_path)
    # 実行・検証
    with pytest.raises(RuntimeError, match=r"comments\.yaml"):
        choice_notes_to_threads.migrate(tmp_path)
    assert _snapshot(tmp_path) == before
