"""store.py（読み込み・検証・採番・書き込み）の単体テスト。"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import stat
import subprocess
import sys
import threading
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict, cast

import pytest
import yaml
from jsonschema import Draft202012Validator

import payload_helpers
from fakes import ignoring_args
from json_values import as_dict, as_dicts, as_list, as_str
from mindstella.features.checks import checker
from mindstella.features.migration import migrator
from mindstella.server import wiring
from mindstella.shared import errors, kinds, store
from mindstella.shared.errors import (
    ConcurrentWriteError,
    ItemNotFoundError,
    SchemaMismatchError,
    WorkspaceExistsError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from workspace_fixtures import DEFAULT_TIMESTAMP, RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fixture_types import (
        FailingReplace,
        FailingUnlink,
        FailingWriteText,
        MakeEdit,
        MakeItem,
        MakeLegacyWorkspace,
        MakeThread,
        MakeWorkspace,
        SnapshotTree,
        WriteEdits,
        WriteThreads,
    )
    from mindstella.shared.record_types import EditsFileRecord, ThreadRecord

# 壊れた YAML（閉じていないフローの配列）
BROKEN_YAML = "items: [unclosed"


class _WrittenIds(TypedDict, total=False):
    """build_mismatch_error・is_legacy_problem へ指定する書き込む項目の ID。"""

    written_ids: frozenset[str]


def _prepare_target(target: Path, mode: int | None) -> None:
    """mode があれば、その権限を持つ置き換え先のファイルを作る（None なら作らない）。"""
    # 置き換え先が無い場合を作るときは何もしない
    if mode is None:
        return
    target.write_text("元の中身\n", encoding="utf-8")
    target.chmod(mode)


@pytest.fixture
def restore_umask() -> Iterator[None]:
    """テストの後で umask を元に戻す。"""
    original = os.umask(0)
    os.umask(original)
    yield
    os.umask(original)


def _fail_body_temp(
    real_write_temp: Callable[[Path, str], Path],
) -> Callable[[Path, str], Path]:
    """docs/ の本文の一時ファイルだけ書き込めない _write_temp の代わりを作る。"""

    def _write_temp(target: Path, text: str) -> Path:
        """置き換え先が docs/ の下なら OSError、それ以外は本物で書き込む。"""
        # 本文（docs/ の下）の一時ファイル
        if target.parent.name == "docs":
            msg = "書き込めません"
            raise OSError(msg)
        # YAML の一時ファイルは本物で書き込む
        return real_write_temp(target, text)

    return _write_temp


def test_load_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """設定と種類ごとの項目を読み込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    workspace = store.load_workspace(root)
    # 検証
    assert workspace.items == {
        "decisions": [make_item("D-1")],
        "tasks": [],
        "research": [],
        "docs": [],
        "terms": [],
        "notes": [],
        "logs": [],
    }
    assert workspace.load_problems == []
    assert workspace.digests["decisions.yaml"] != store.MISSING_DIGEST
    assert workspace.digests["config.yaml"] != store.MISSING_DIGEST
    assert workspace.digests["tasks.yaml"] == store.MISSING_DIGEST


def test_load_workspace_when_yaml_broken(make_workspace: MakeWorkspace) -> None:
    """読み込めない YAML を問題に記録して続ける（正常系）。"""
    # 準備
    root = make_workspace(raw_files={"tasks.yaml": BROKEN_YAML})
    # 実行
    workspace = store.load_workspace(root)
    # 検証
    assert workspace.items["tasks"] == []
    assert len(workspace.load_problems) == 1
    problem = workspace.load_problems[0]
    assert problem.file == "tasks.yaml"
    assert problem.kind == "schema"
    assert problem.key == "(全体)"


def test_load_workspace_when_settings_missing(tmp_path: Path) -> None:
    """config.yaml が無いフォルダは読み込まない（異常系）。"""
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError, match=re.escape(str(tmp_path))):
        store.load_workspace(tmp_path)


def test_load_workspace_when_top_level_list(make_workspace: MakeWorkspace) -> None:
    """一番上が配列のファイルは項目を空にし、読み込んだ値は raw に残す（正常系）。"""
    # 準備
    root = make_workspace(raw_files={"decisions.yaml": "- id: D-1\n"})
    # 実行
    workspace = store.load_workspace(root)
    # 検証
    assert workspace.items["decisions"] == []
    assert workspace.raw["decisions.yaml"] == [{"id": "D-1"}]
    assert workspace.load_problems == []


def test_load_workspace_when_settings_broken(make_workspace: MakeWorkspace) -> None:
    """設定が YAML として読み込めなければ問題に記録して空にする（正常系）。"""
    # 準備
    root = make_workspace(raw_files={"config.yaml": BROKEN_YAML})
    # 実行
    workspace = store.load_workspace(root)
    # 検証
    assert workspace.settings == {}
    assert len(workspace.load_problems) == 1
    problem = workspace.load_problems[0]
    assert problem.file == "config.yaml"
    assert problem.key == "(全体)"
    assert "config.yaml" not in workspace.raw


def test_validate_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """合うワークスペースは問題 0 件（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert problems == []


def test_validate_workspace_when_status_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """共通でない種類固有の値の誤りを検出する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2", status="完了"))
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert len(problems) == 1
    problem = problems[0]
    assert problem.kind == "schema"
    assert problem.file == "decisions.yaml"
    assert problem.key == "items[1].status"
    assert problem.id == "D-2"


def test_validate_workspace_when_common_key_invalid(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """共通のスキーマ側で決めたキーの誤りも検出する（ファイルをまたぐ $ref）（正常系）。"""
    # 準備
    root = make_workspace(make_item("T-1", tags="データ"))
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert len(problems) == 1
    assert problems[0].file == "tasks.yaml"
    assert problems[0].key == "items[0].tags"


@pytest.mark.parametrize(
    ("unchanged", "title", "expected_calls"),
    [
        pytest.param(["decisions.yaml"], "D-1の題", 0, id="unchanged"),
        pytest.param([], "D-1の題", 1, id="not_given"),
        pytest.param(["decisions.yaml"], "書き換えた題", 1, id="rewritten"),
    ],
)
def test_validate_workspace_when_unchanged(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    unchanged: list[str],
    title: str,
    expected_calls: int,
) -> None:
    """差し替えていないファイルは前回の検証の結果を使用する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    loaded = store.load_workspace(root)
    store.validate_workspace(loaded, unchanged=list(loaded.raw))
    write_yaml(
        root / RECORD_DIR / "decisions.yaml",
        {"items": [make_item("D-1", status="完了", title=title)]},
    )
    workspace = store.load_workspace(root)
    calls: list[str] = []
    real_file_problems = store._file_problems

    def _recording(file_name: str, value: object) -> list[store.Problem]:
        """呼ばれたファイル名を記録してから本物に任せる。"""
        calls.append(file_name)
        return real_file_problems(file_name, value)

    monkeypatch.setattr(store, "_file_problems", _recording)
    # 実行
    problems = store.validate_workspace(workspace, unchanged=unchanged)
    # 検証
    assert ("decisions.yaml", "items[0].status") in [(p.file, p.key) for p in problems]
    assert calls.count("decisions.yaml") == expected_calls


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(
            "items:\n  - id: D-1\n    title: 問い\n",
            {"items": [{"id": "D-1", "title": "問い"}]},
            id="nested",
        ),
        pytest.param("", None, id="empty"),
    ],
)
def test_load_yaml_text(text: str, expected: object) -> None:
    """日本語・入れ子の値を safe の範囲で読み込む（正常系）。"""
    # 実行
    value = store.load_yaml_text(text)
    # 検証
    assert value == expected


def test_load_yaml_text_when_unsafe_tag() -> None:
    """コードを動かすタグは読み込まない（異常系）。"""
    # 実行・検証
    with pytest.raises(yaml.YAMLError, match="python/object/apply"):
        store.load_yaml_text("!!python/object/apply:os.system [echo]")


@pytest.mark.parametrize(
    ("between", "expected_calls"),
    [
        pytest.param(ignoring_args(lambda: None), 1, id="held"),
        pytest.param(store.release_workspace, 2, id="released"),
    ],
)
def test_load_yaml_text_when_held(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    between: Callable[[Path], None],
    expected_calls: int,
) -> None:
    """配信しているワークスペースのファイルは、同じ中身を 1 回のみ読み込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    path = root / RECORD_DIR / "decisions.yaml"
    text = path.read_text(encoding="utf-8")
    calls: list[str] = []
    real_load = cast("Callable[..., object]", yaml.load)

    def _counting(stream: str, *, Loader: object) -> object:  # noqa: N803 -- yaml.load の引数の名前
        """読み込んだ文字列を記録して元の関数を呼ぶ。"""
        calls.append(stream)
        return real_load(stream, Loader=Loader)

    monkeypatch.setattr(yaml, "load", _counting)
    store.hold_workspace(root)
    # 実行
    first = store.load_yaml_text(text, path=path)
    between(root)
    second = store.load_yaml_text(text, path=path)
    store.release_workspace(root)
    # 検証
    assert len(calls) == expected_calls
    assert first == second


@pytest.mark.parametrize(
    ("with_item", "raw_files", "expected_ids"),
    [
        pytest.param(True, {}, ["D-1"], id="present"),
        pytest.param(False, {}, [], id="missing"),
        pytest.param(False, {"decisions.yaml": BROKEN_YAML}, [], id="broken"),
    ],
)
def test_read_kind_items(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    *,
    with_item: bool,
    raw_files: dict[str, str],
    expected_ids: list[str],
) -> None:
    """1 種類だけを読み込む（正常系）。"""
    # 準備
    items = [make_item("D-1")][: int(with_item)]
    root = make_workspace(*items, raw_files=raw_files)
    # 実行
    result = store.read_kind_items(root, "decisions")
    # 検証
    assert [item["id"] for item in result] == expected_ids


def test_validate_workspace_when_load_problem(make_workspace: MakeWorkspace) -> None:
    """読み込めなかったファイルの問題も含める（正常系）。"""
    # 準備
    root = make_workspace(raw_files={"notes.yaml": BROKEN_YAML})
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert workspace.load_problems[0] in problems


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("- id: D-1\n", id="top_level_list"),
        pytest.param("items: []\nextra: 1\n", id="extra_key"),
    ],
)
def test_validate_workspace_when_top_level_invalid(make_workspace: MakeWorkspace, text: str) -> None:
    """一番上の構造の誤りを検出する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(raw_files={"decisions.yaml": text}))
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert len(problems) == 1
    assert problems[0].file == "decisions.yaml"
    assert problems[0].kind == "schema"
    assert problems[0].key == "(全体)"


# 前のバージョンの形式の設定（題名の無い設定）
LEGACY_SETTINGS: dict[str, object] = {"field": "システム開発", "links": []}

# 前のバージョンの形式の設定（削除したキー `playbooks` を持つ。ほかは今の形式）
PLAYBOOKS_SETTINGS: dict[str, object] = {
    "summary": "要件出しのスキルを設計する",
    "playbooks": ["システム開発"],
    "links": [],
}

# 前のバージョンの形式の設定（タグの語彙 `tags` を持つ。ほかは今の形式）
TAGS_SETTINGS: dict[str, object] = {
    "summary": "要件出しのスキルを設計する",
    "links": [],
    "tags": [{"name": "保存"}],
}


@pytest.mark.parametrize(
    ("file_name", "item_id", "kind", "settings", "expected"),
    [
        pytest.param("config.yaml", None, "schema", LEGACY_SETTINGS, True, id="settings"),
        pytest.param("docs.yaml", "A-1", "schema", LEGACY_SETTINGS, True, id="legacy_doc"),
        pytest.param("decisions.yaml", "D-1", "schema", LEGACY_SETTINGS, False, id="decision"),
        pytest.param("docs.yaml", "A-1", "broken_ref", LEGACY_SETTINGS, False, id="broken_ref"),
        pytest.param(
            "config.yaml", None, "schema", PLAYBOOKS_SETTINGS, True, id="settings_with_playbooks"
        ),
        pytest.param("config.yaml", None, "schema", TAGS_SETTINGS, True, id="settings_with_tags"),
    ],
)
def test_is_legacy_problem(
    make_legacy_workspace: MakeLegacyWorkspace,
    make_item: MakeItem,
    file_name: str,
    item_id: str | None,
    kind: str,
    settings: dict[str, object],
    *,
    expected: bool,
) -> None:
    """前のバージョンの形式の問題を見分ける（正常系）。"""
    # 準備
    root = make_legacy_workspace(legacy_docs={"A-1": True})
    write_yaml(root / RECORD_DIR / "config.yaml", settings)
    # D-1 は v0.13.0 より前の構造のキーを持たない今の構造にする
    write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [make_item("D-1", status="完了")]})
    workspace = store.load_workspace(root)
    problems = store.validate_workspace(workspace)
    problem = next(p for p in problems if p.file == file_name and p.id == item_id)
    # 種類だけを差し替えた問題にする
    problem = dataclasses.replace(problem, kind=kind)
    # 実行
    result = store.is_legacy_problem(problem, workspace)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    "schema_name",
    [
        pytest.param("settings.schema.json", id="settings"),
        pytest.param("decisions.schema.json", id="decisions"),
        pytest.param("tasks.schema.json", id="tasks"),
        pytest.param("research.schema.json", id="research"),
        pytest.param("docs.schema.json", id="docs"),
        pytest.param("terms.schema.json", id="terms"),
        pytest.param("notes.schema.json", id="notes"),
        pytest.param("logs.schema.json", id="logs"),
    ],
)
def test_load_validators(schema_name: str) -> None:
    """同梱のスキーマから 8 つの検証器を作り、各スキーマがそれ自体として正しい（正常系）。"""
    # 実行
    validators = store.load_validators()
    # 検証
    assert len(validators) == 8
    assert schema_name in validators
    Draft202012Validator.check_schema(validators[schema_name].schema)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("A-1.mark.md", "markdown", id="markdown"),
        pytest.param("A-1.html", "html", id="html"),
        pytest.param(None, None, id="no_body"),
        pytest.param("A-1.txt", None, id="unknown_extension"),
    ],
)
def test_body_format(name: str | None, expected: str | None) -> None:
    """拡張子から形式を決める（正常系）。"""
    # 実行
    result = store.body_format(name)
    # 検証
    assert result == expected


def test_find_item(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """ID の項目と位置を返却する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1"), make_item("D-2")))
    # 実行
    ref = store.find_item(workspace, "D-2")
    # 検証
    assert ref.kind == "decisions"
    assert ref.index == 1
    assert ref.item == make_item("D-2")


def test_find_item_when_unknown_prefix(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類に該当しない ID は見つからない（異常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行・検証
    with pytest.raises(ItemNotFoundError, match="X-1"):
        store.find_item(workspace, "X-1")


def test_find_item_when_id_missing(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類に該当するが項目が無い ID は見つからない（異常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行・検証
    with pytest.raises(ItemNotFoundError, match="D-9"):
        store.find_item(workspace, "D-9")


def test_next_id(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """間が空いていても最大 + 1 を振る（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1"), make_item("D-3")))
    # 実行
    item_id = store.next_id(workspace, "decisions")
    # 検証
    assert item_id == "D-4"


def test_next_id_when_empty(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """項目が無ければ 1 を振る（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行
    item_id = store.next_id(workspace, "tasks")
    # 検証
    assert item_id == "T-1"


def test_next_id_skips_taken(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """削除した ID を振り直さない（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("N-1")))
    # 実行
    item_id = store.next_id(workspace, "notes", taken=["N-2", "D-5"])
    # 検証
    # ほかの種類の D-5 は見ない
    assert item_id == "N-3"


def test_save_change(make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree) -> None:
    """項目の並びと本文を書き込み、一時ファイルを残さない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    item = make_item("D-1", body="../docs/D-1.mark.md")
    change = store.Change(
        kind="decisions",
        items=[store.as_item(item)],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="## 経緯\n"),
    )
    # 実行
    store.save_change(workspace, change)
    # 検証
    saved = cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8")))
    assert saved == {"items": [item]}
    assert (root / "docs" / "D-1.mark.md").read_text(encoding="utf-8") == "## 経緯\n"
    assert list(root.rglob("*.tmp")) == []


def test_save_change_when_schema_mismatch(make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree) -> None:
    """スキーマに合わない変更は書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", body="../docs/D-1.mark.md", status="完了"))],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="本文\n"),
    )
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        store.save_change(workspace, change)
    assert exc_info.value.lines[0].startswith("decisions.yaml: items[0].status:")
    assert snapshot_tree(root) == before


def test_save_change_when_temp_write_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一時ファイルを書き込めなければ何も置き換えない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", body="../docs/D-1.mark.md"))],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="本文\n"),
    )
    # store モジュールの参照を、本文の一時ファイルだけ書き込めないものに差し替える
    monkeypatch.setattr(store, "_write_temp", _fail_body_temp(store._write_temp))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        store.save_change(workspace, change)
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_save_change_when_yaml_replace_fails_with_previous_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """YAML の置き換えに失敗したら前の本文に戻す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "前の本文\n"})
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", body="../docs/D-1.mark.md", answer="a"))],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="新しい本文\n"),
    )
    # store モジュールの参照を、decisions.yaml への置き換えだけ失敗するものに差し替える
    monkeypatch.setattr(store.os, "replace", failing_replace("decisions.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"decisions\.yaml"):
        store.save_change(workspace, change)
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_save_change_when_yaml_replace_fails_without_previous_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """YAML の置き換えに失敗したら新規に書き込んだ本文を削除する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", body="../docs/D-1.mark.md"))],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="新しい本文\n"),
    )
    # store モジュールの参照を、decisions.yaml への置き換えだけ失敗するものに差し替える
    monkeypatch.setattr(store.os, "replace", failing_replace("decisions.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        store.save_change(workspace, change)
    assert not (root / "docs" / "D-1.mark.md").exists()
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_save_change_when_changes_replace_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """まとまりの置き換えに失敗したら項目と本文を戻す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "前の本文\n"})
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", body="../docs/D-1.mark.md", answer="a"))],
        body=store.BodyWrite(name="../docs/D-1.mark.md", text="新しい本文\n"),
        changes={"last_seq": 1, "sets": [], "pending": {"added": [], "changed": ["D-1"]}},
    )
    # store モジュールの参照を、changes.yaml への置き換えだけ失敗するものに差し替える
    monkeypatch.setattr(store.os, "replace", failing_replace("changes.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"changes\.yaml"):
        store.save_change(workspace, change)
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def test_save_batch(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """複数の種類と本文とまとまりを書き込み、一時ファイルを残さない（正常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    decision = make_item("D-1", body="../docs/D-1.mark.md")
    task = make_item("T-1")
    changes: dict[str, object] = {"last_seq": 2, "sets": [], "pending": {"added": ["D-1", "T-1"], "changed": []}}
    change = store.BatchChange(
        items={"decisions": [store.as_item(decision)], "tasks": [store.as_item(task)]},
        bodies=[store.BodyWrite(name="../docs/D-1.mark.md", text="## 経緯\n")],
        changes=changes,
    )
    # 実行
    store.save_batch(workspace, change)
    # 検証
    records = root / RECORD_DIR
    assert cast("object", yaml.safe_load((records / "decisions.yaml").read_text(encoding="utf-8"))) == {
        "items": [decision]
    }
    assert cast("object", yaml.safe_load((records / "tasks.yaml").read_text(encoding="utf-8"))) == {"items": [task]}
    assert (records.parent / "docs" / "D-1.mark.md").read_text(encoding="utf-8") == "## 経緯\n"
    assert cast("object", yaml.safe_load((records / "changes.yaml").read_text(encoding="utf-8"))) == changes
    assert list(root.rglob("*.tmp")) == []


def test_save_batch_when_other_kind_unchanged(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """差し替えない種類は再検証せず、書き込んだ種類の結果を記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    store.validate_workspace(workspace, unchanged=list(workspace.raw))
    calls: list[str] = []
    real_file_problems = store._file_problems

    def _recording(file_name: str, value: object) -> list[store.Problem]:
        """呼ばれたファイル名を記録してから本物に任せる。"""
        calls.append(file_name)
        return real_file_problems(file_name, value)

    monkeypatch.setattr(store, "_file_problems", _recording)
    change = store.BatchChange(items={"tasks": [store.as_item(make_item("T-1"))]})
    # 実行
    store.save_batch(workspace, change)
    reloaded = store.load_workspace(root)
    problems = store.validate_workspace(reloaded, unchanged=list(reloaded.raw))
    # 検証
    assert problems == []
    assert calls == ["tasks.yaml"]


def test_save_batch_when_previous_batch_rejected(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """スキーマに合わずに止まった書き込みの後も、差し替えなかったファイルを誤った記録で止めない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    store.validate_workspace(workspace, unchanged=list(workspace.raw))
    rejected = store.BatchChange(items={"decisions": [store.as_item(make_item("D-1", status="完了"))]})
    with pytest.raises(SchemaMismatchError, match="スキーマに合いません"):
        store.save_batch(workspace, rejected)
    change = store.BatchChange(items={"tasks": [store.as_item(make_item("T-1"))]})
    # 実行
    store.save_batch(store.load_workspace(root), change)
    # 検証
    tasks = cast("object", yaml.safe_load((root / RECORD_DIR / "tasks.yaml").read_text(encoding="utf-8")))
    assert tasks == {"items": [make_item("T-1")]}


def test_save_batch_when_schema_mismatch(make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree) -> None:
    """1 つの種類でもスキーマに合わなければ何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace()
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.BatchChange(
        items={
            "tasks": [store.as_item(make_item("T-1"))],
            "decisions": [store.as_item(make_item("D-1", status="完了"))],
        }
    )
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        store.save_batch(workspace, change)
    assert snapshot_tree(root) == before


def test_save_batch_when_replace_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """途中の置き換えに失敗したら、置き換えたファイルを戻す（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("T-1"),
        bodies={"D-1.mark.md": "前の本文\n"},
    )
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.BatchChange(
        items={
            "decisions": [store.as_item(make_item("D-1", body="../docs/D-1.mark.md", answer="a"))],
            "tasks": [store.as_item(make_item("T-1", result="r"))],
        },
        bodies=[store.BodyWrite(name="../docs/D-1.mark.md", text="新しい本文\n")],
    )
    # store モジュールの参照を、tasks.yaml への置き換えだけ失敗するものに差し替える
    monkeypatch.setattr(store.os, "replace", failing_replace("tasks.yaml"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"tasks\.yaml"):
        store.save_batch(workspace, change)
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


# CLAUDE.md に書き込む本文
RULE_R1 = "| 区分 | ルール |\r\n| --- | --- |\r\n| 検討事項 | 案は 3 つまで |\r\n"


def test_save_batch_when_claude_md(make_workspace: MakeWorkspace) -> None:
    """CLAUDE.md の実体を一緒に書き込み、リンクと権限を残す（正常系）。"""
    # 準備
    root = make_workspace()
    ancestor = root.parent / "CLAUDE.md"
    ancestor.write_text("前の本文\n", encoding="utf-8")
    ancestor.chmod(0o600)
    original = root.parent / "original.md"
    original.write_text("原本\n", encoding="utf-8")
    (root / "CLAUDE.md").symlink_to(original)
    paths = [ancestor, original, root / "CLAUDE.local.md"]
    change = store.BatchChange(
        items={},
        claude_md=[store.TextWrite(path=path, text=RULE_R1) for path in paths],
        edits={"seq": 1, "new_seq": 0, "items": []},
    )
    # 実行
    result = store.save_batch(store.load_workspace(root), change)
    # 検証
    assert [path.read_bytes() for path in paths] == [RULE_R1.encode()] * 3
    assert (root / "CLAUDE.md").readlink() == original
    assert stat.S_IMODE(ancestor.stat().st_mode) == 0o600
    assert cast("object", yaml.safe_load((root / RECORD_DIR / "edits.yaml").read_text(encoding="utf-8"))) == {
        "seq": 1,
        "new_seq": 0,
        "items": [],
    }
    assert result == {}
    assert list(root.parent.rglob("*.tmp")) == []


@pytest.mark.parametrize(
    ("second", "failing", "message"),
    [
        pytest.param("none/b.md", None, r"none/b\.md", id="missing_folder"),
        pytest.param("b.md", "b.md", r"b\.md", id="replace_failed"),
        pytest.param("b.md", "edits.yaml", r"edits\.yaml", id="edits_failed"),
    ],
)
def test_save_batch_when_claude_md_failed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
    second: str,
    failing: str | None,
    message: str,
) -> None:
    """書き込めない CLAUDE.md があれば、どのファイルも変えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    for name in ("a.md", "b.md"):
        (root.parent / name).write_text("前の本文\n", encoding="utf-8")
    workspace = store.load_workspace(root)
    before = snapshot_tree(root.parent)
    change = store.BatchChange(
        items={"decisions": [store.as_item(make_item("D-1", answer="a"))]},
        claude_md=[store.TextWrite(path=root.parent / name, text=RULE_R1) for name in ("a.md", second)],
        edits={"seq": 1, "new_seq": 0, "items": []},
    )
    # store モジュールの参照を、指定したファイルへの置き換えだけ失敗するものに差し替える
    if failing is not None:
        monkeypatch.setattr(store.os, "replace", failing_replace(failing))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=message):
        store.save_batch(workspace, change)
    assert snapshot_tree(root.parent) == before
    assert not (root.parent / "none").exists()


def test_save_batch_removes_bodies(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """書き換えた後に削除する本文を削除する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("N-1"),
        make_item("N-2", body="../docs/N-2.mark.md"),
        bodies={"N-2.mark.md": "消す本文\n"},
    )
    workspace = store.load_workspace(root)
    change = store.BatchChange(items={"notes": [store.as_item(make_item("N-1"))]}, removed_bodies=["../docs/N-2.mark.md"])
    # 実行
    store.save_batch(workspace, change)
    # 検証
    records = root / RECORD_DIR
    assert cast("object", yaml.safe_load((records / "notes.yaml").read_text(encoding="utf-8"))) == {
        "items": [make_item("N-1")]
    }
    assert not (records.parent / "docs" / "N-2.mark.md").exists()


def test_save_batch_when_body_removal_fails(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree, failing_unlink: FailingUnlink
) -> None:
    """本文を削除できなければ、置き換えたファイルを戻す（異常系）。"""
    # 準備
    changes: dict[str, object] = {"last_seq": 2, "sets": [], "pending": {"added": [], "changed": []}}
    root = make_workspace(
        make_item("N-1"),
        make_item("N-2", body="../docs/N-2.mark.md"),
        bodies={"N-2.mark.md": "消す本文\n"},
        raw_files={"changes.yaml": yaml.safe_dump(changes, sort_keys=False)},
    )
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    removed = {"id": "N-2", "kind": "notes", "title": "N-2の題", "seq": 3, "added_seq": 2}
    change = store.BatchChange(
        items={"notes": [store.as_item(make_item("N-1"))]},
        changes={
            "last_seq": 3,
            "sets": [],
            "pending": {"added": [], "changed": [], "removed": [removed]},
        },
        removed_bodies=["../docs/N-2.mark.md"],
    )
    failing_unlink("N-2.mark.md")
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"N-2\.mark\.md"):
        store.save_batch(workspace, change)
    assert snapshot_tree(root) == before
    assert list(root.rglob("*.tmp")) == []


def _read_or_none(path: Path) -> object:
    """YAML を読み込んで返却する。ファイルが無ければ None。"""
    return cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))) if path.exists() else None


@pytest.mark.parametrize(
    ("replace_target", "expectation", "fails"),
    [
        pytest.param("", nullcontext(), False, id="written"),
        pytest.param(
            "edits.yaml",
            pytest.raises(WriteFailedError, match=r"edits\.yaml"),
            True,
            id="edits_replace_fails",
        ),
    ],
)
def test_save_batch_with_settings_and_edits(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    snapshot_tree: SnapshotTree,
    failing_replace: FailingReplace,
    monkeypatch: pytest.MonkeyPatch,
    valid_settings: dict[str, object],
    replace_target: str,
    expectation: AbstractContextManager[object],
    *,
    fails: bool,
) -> None:
    """設定・スレッド・保存待ちの編集も一緒に書き込み、途中で失敗すれば全て戻す（正常系）。"""
    # 準備
    root = make_workspace(settings=valid_settings)
    write_threads(root, make_thread("TH-1", tags=["通知"]))
    write_edits(root, make_edit("E-1"))
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    new_settings = store.as_settings({**valid_settings, "summary": "画面の編集"})
    new_threads: list[ThreadRecord] = [
        {
            "id": "TH-1",
            "status": "open",
            "tags": ["お知らせ"],
            "summary": None,
            "posts": [
                {
                    "id": "TH-1-1",
                    "author": "user",
                    "body": "TH-1-1の本文",
                    "created": DEFAULT_TIMESTAMP,
                    "read": False,
                    "seen": True,
                    "taken": None,
                }
            ],
            "events": [],
        }
    ]
    new_edits: EditsFileRecord = {"seq": 1, "new_seq": 0, "items": []}
    task = store.as_item(make_item("T-1"))
    change = store.BatchChange(
        items={"tasks": [task]}, settings=new_settings, threads=new_threads, edits=new_edits
    )
    # store モジュールの参照を、置き換え先が replace_target のときだけ失敗するものに差し替える
    monkeypatch.setattr(store.os, "replace", failing_replace(replace_target))
    # 実行
    with expectation:
        store.save_batch(workspace, change)
    # 検証
    records = root / RECORD_DIR
    assert (snapshot_tree(root) == before) is fails
    assert (_read_or_none(records / "tasks.yaml") == {"items": [task]}) is not fails
    assert (_read_or_none(records / "config.yaml") == new_settings) is not fails
    assert (_read_or_none(records / "threads.yaml") == {"items": new_threads}) is not fails
    assert (_read_or_none(records / "edits.yaml") == new_edits) is not fails
    assert list(root.rglob("*.tmp")) == []


def test_create_workspace(tmp_path: Path, valid_settings: dict[str, object]) -> None:
    """まだ無いフォルダにワークスペースを作る（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    # 実行
    files = store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=2)
    # 検証
    assert len(files) == 13
    assert set(files) == {
        "README.md",
        ".mindstella/config.yaml",
        ".mindstella/decisions.yaml",
        ".mindstella/tasks.yaml",
        ".mindstella/research.yaml",
        ".mindstella/docs.yaml",
        ".mindstella/terms.yaml",
        ".mindstella/notes.yaml",
        ".mindstella/logs.yaml",
        ".mindstella/mindstella-version.ini",
        ".mindstella/project-index.yaml",
        ".mindstella/schemas/",
        "docs/",
    }
    records = root / RECORD_DIR
    assert cast("object", yaml.safe_load((records / "config.yaml").read_text(encoding="utf-8"))) == valid_settings
    assert (records / "mindstella-version.ini").read_text(encoding="utf-8") == "v0.3.0\n2\n"
    # 直下には記録のフォルダと空の本文のフォルダと、自動で書き込んだマーカーで始まる README だけが並ぶ
    assert sorted(path.name for path in root.iterdir()) == [".mindstella", "README.md", "docs"]
    assert list((root / "docs").iterdir()) == []
    assert not (records / "docs").exists()
    first_line = (root / "README.md").read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "<!-- mindstella:readme -->"


# 前のバージョンの設定ファイル（mindmap.yaml）と検討事項 D-1 だけを持つフォルダの中身
LEGACY_WORKSPACE_FILES = {
    "mindmap.yaml": "field: システム開発\ntarget_label: システム\n",
    "decisions.yaml": "items:\n  - id: D-1\n    title: 前の版の検討事項\n",
}


@pytest.mark.parametrize(
    ("files", "expects_hint"),
    [
        pytest.param({".mindstella/config.yaml": "summary: 題名\n"}, False, id="record_config"),
        pytest.param({"config.yaml": "summary: 題名\n"}, True, id="top_config_yaml"),
        pytest.param(LEGACY_WORKSPACE_FILES, True, id="legacy_mindmap_yaml"),
    ],
)
def test_create_workspace_when_exists(
    tmp_path: Path,
    snapshot_tree: SnapshotTree,
    valid_settings: dict[str, object],
    files: dict[str, str],
    *,
    expects_hint: bool,
) -> None:
    """.mindstella/config.yaml か、直下の config.yaml・mindmap.yaml があるフォルダには作らない（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    root.mkdir()
    for file_name, text in files.items():
        (root / file_name).parent.mkdir(parents=True, exist_ok=True)
        (root / file_name).write_text(text, encoding="utf-8")
    before = snapshot_tree(root)
    entries_before = sorted(path.name for path in root.iterdir())
    # 実行・検証
    with pytest.raises(WorkspaceExistsError, match=re.escape(str(root))) as exc_info:
        store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    assert snapshot_tree(root) == before
    assert sorted(path.name for path in root.iterdir()) == entries_before
    # 直下の前のバージョンの設定ファイルには、移し替えの案内を続ける
    assert (store.UPGRADE_HINT.replace("{root}", str(root)) in exc_info.value.lines) is expects_hint


@pytest.mark.parametrize(
    ("folder", "file_name"),
    [
        pytest.param("docs", "memo.md", id="docs"),
        pytest.param("files", "memo.png", id="files"),
    ],
)
def test_create_workspace_when_root_folder_exists(
    tmp_path: Path,
    snapshot_tree: SnapshotTree,
    valid_settings: dict[str, object],
    folder: str,
    file_name: str,
) -> None:
    """直下に利用者の docs/ か files/ があるフォルダには作らない（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    (root / folder).mkdir(parents=True)
    (root / folder / file_name).write_text("利用者のファイル\n", encoding="utf-8")
    before = snapshot_tree(root)
    # 実行・検証
    with pytest.raises(errors.RootFolderExistsError, match=rf"{folder}/"):
        store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    assert snapshot_tree(root) == before
    assert not (root / RECORD_DIR).exists()
    assert not (root / "README.md").exists()


def test_create_workspace_when_settings_invalid(
    tmp_path: Path, valid_settings: dict[str, object]
) -> None:
    """設定がスキーマに合わなければフォルダも作らない（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    del valid_settings["summary"]
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    assert "config.yaml" in str(exc_info.value.lines)
    assert "summary" in str(exc_info.value.lines)
    assert not root.exists()


def test_create_workspace_when_write_fails(
    tmp_path: Path, valid_settings: dict[str, object], failing_write_text: FailingWriteText
) -> None:
    """途中で書き込めなくなったら作ったものを削除する（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    # 7 種類の YAML のうち最後の logs.yaml だけ書き込めないようにする
    failing_write_text("logs.yaml")
    # 実行・検証
    with pytest.raises(WriteFailedError):
        store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    assert not root.exists()


def test_create_workspace_when_user_readme_exists(
    tmp_path: Path, valid_settings: dict[str, object]
) -> None:
    """利用者の README があるフォルダには README を書き込まずに作る（正常系）。"""
    # 準備
    (tmp_path / "README.md").write_text("# 家計簿アプリの話し合い\n", encoding="utf-8")
    before = (tmp_path / "README.md").read_bytes()
    # 実行
    files = store.create_workspace(tmp_path, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    # 検証
    assert "README.md" not in files
    assert (tmp_path / RECORD_DIR / "config.yaml").is_file()
    assert (tmp_path / "README.md").read_bytes() == before


def test_create_workspace_when_readme_write_fails(
    tmp_path: Path, valid_settings: dict[str, object]
) -> None:
    """README を書き込めなければ作ったものを削除する（異常系）。"""
    # 準備
    (tmp_path / "README.md").mkdir()
    # 実行・検証
    with pytest.raises(WriteFailedError):
        store.create_workspace(tmp_path, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    assert not (tmp_path / RECORD_DIR).exists()
    assert (tmp_path / "README.md").is_dir()


def test_read_body(make_workspace: MakeWorkspace) -> None:
    """ある本文を読み込む（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(bodies={"D-1.mark.md": "本文\n"}))
    # 実行
    text = store.read_body(workspace, "../docs/D-1.mark.md")
    # 検証
    assert text == "本文\n"


def test_read_body_when_missing(make_workspace: MakeWorkspace) -> None:
    """無い本文は None を返却する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    # 実行
    text = store.read_body(workspace, "../docs/D-9.mark.md")
    # 検証
    assert text is None


@pytest.mark.parametrize(
    "name",
    [
        pytest.param("config.yaml", id="records_dir"),
        pytest.param("../docs/../.mindstella/config.yaml", id="parent"),
        pytest.param("docs/D-1.mark.md", id="records_docs"),
    ],
)
def test_read_body_when_outside(make_workspace: MakeWorkspace, name: str) -> None:
    """直下の docs/ の外を指す名前は読み込まない（正常系）。"""
    # 準備
    root = make_workspace()
    (root / RECORD_DIR / "docs").mkdir()
    (root / RECORD_DIR / "docs" / "D-1.mark.md").write_text("記録のフォルダの本文\n", encoding="utf-8")
    workspace = store.load_workspace(root)
    # 実行
    text = store.read_body(workspace, name)
    # 検証
    assert text is None


def test_body_reader_when_many(make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch) -> None:
    """項目の数によらず、フォルダのパスの解決を 1 回で済ませる（正常系）。"""
    # 準備
    workspace = store.load_workspace(
        make_workspace(bodies={"D-1.mark.md": "本文 1\n", "D-2.mark.md": "本文 2\n", "D-3.mark.md": "本文 3\n"})
    )
    resolved: list[Path] = []
    real_resolve = Path.resolve

    def _counting(path: Path, *, strict: bool = False) -> Path:
        """呼ばれたパスを記録して元の関数を呼ぶ。"""
        resolved.append(path)
        return real_resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", _counting)
    # 実行
    read = store.body_reader(workspace)
    texts = [read("../docs/D-1.mark.md"), read("../docs/D-2.mark.md"), read("../docs/D-3.mark.md")]
    # 検証
    assert texts == ["本文 1\n", "本文 2\n", "本文 3\n"]
    assert len(resolved) == 2


def _link_outside(root: Path) -> None:
    """D-1 の本文を、ワークスペースの外のファイルへのシンボリックリンクにする。"""
    outside = root.parent / "outside.md"
    outside.write_text("外の本文\n", encoding="utf-8")
    (root / "docs" / "D-1.mark.md").symlink_to(outside)


def _link_inside(root: Path) -> None:
    """D-1 の本文を、docs/ の中の別のファイルへのシンボリックリンクにする。"""
    (root / "docs" / "D-2.mark.md").write_text("D-2 の本文\n", encoding="utf-8")
    (root / "docs" / "D-1.mark.md").symlink_to(root / "docs" / "D-2.mark.md")


def _link_folder(root: Path) -> None:
    """docs/ を、D-1 の本文を持つ別のフォルダへのシンボリックリンクにする。"""
    folder = root.parent / "bodies"
    folder.mkdir()
    (folder / "D-1.mark.md").write_text("D-1 の本文\n", encoding="utf-8")
    (root / "docs").rmdir()
    (root / "docs").symlink_to(folder)


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        pytest.param(_link_outside, None, id="file_outside"),
        pytest.param(_link_inside, "D-2 の本文\n", id="file_inside"),
        pytest.param(_link_folder, "D-1 の本文\n", id="folder"),
    ],
)
def test_body_reader_when_symlink(
    make_workspace: MakeWorkspace, link: Callable[[Path], None], expected: str | None
) -> None:
    """実体が docs/ の外にあるファイルは読み込まない（正常系）。"""
    # 準備
    root = make_workspace()
    link(root)
    workspace = store.load_workspace(root)
    # 実行
    text = store.body_reader(workspace)("../docs/D-1.mark.md")
    # 検証
    assert text == expected


def test_body_reader_when_subfolder(make_workspace: MakeWorkspace) -> None:
    """docs/ の下のフォルダの中のファイルも読み込む（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "docs" / "sub").mkdir()
    (root / "docs" / "sub" / "A-1.mark.md").write_text("資料の本文\n", encoding="utf-8")
    workspace = store.load_workspace(root)
    # 実行
    text = store.body_reader(workspace)("../docs/sub/A-1.mark.md")
    # 検証
    assert text == "資料の本文\n"


def test_release_workspace(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """そのワークスペースの検証の結果のみを破棄する（正常系）。"""
    # 準備
    released = store.load_workspace(make_workspace(make_item("D-1"), name="released"))
    kept = store.load_workspace(make_workspace(make_item("D-1"), name="kept"))
    store.hold_workspace(released.root)
    store.hold_workspace(kept.root)
    store.validate_workspace(released, unchanged=list(released.raw))
    store.validate_workspace(kept, unchanged=list(kept.raw))
    calls: list[str] = []
    real_file_problems = store._file_problems

    def _recording(file_name: str, value: object) -> list[store.Problem]:
        """呼ばれたファイル名を記録してから本物に任せる。"""
        calls.append(file_name)
        return real_file_problems(file_name, value)

    monkeypatch.setattr(store, "_file_problems", _recording)
    # 実行
    store.release_workspace(released.root)
    store.validate_workspace(kept, unchanged=list(kept.raw))
    kept_calls = len(calls)
    store.validate_workspace(released, unchanged=list(released.raw))
    store.release_workspace(kept.root)
    # 検証
    assert kept_calls == 0
    assert len(calls) == len(released.raw)


def test_dump_yaml() -> None:
    """日本語とキーの並びを保つ（正常系）。"""
    # 実行
    text = store.dump_yaml({"title": "問い", "id": "D-1"})
    # 検証
    assert text == "title: 問い\nid: D-1\n"


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        pytest.param(["items", 0, "options", 1, "key"], "items[0].options[1].key", id="nested"),
        pytest.param([], "(全体)", id="empty"),
    ],
)
def test_format_path(path: list[str | int], expected: str) -> None:
    """キーと添字をつなぐ（正常系）。"""
    # 実行
    text = store._format_path(path)
    # 検証
    assert text == expected


@pytest.mark.parametrize(
    "broken_text",
    [
        pytest.param("- id: D-1\n", id="top_level_list"),
        pytest.param("items:\n- id: D-1\nextra: 1\n", id="extra_key"),
        pytest.param("items:\n- id: D-1\n- 文字列の要素\n", id="string_element"),
        pytest.param(BROKEN_YAML, id="yaml_unreadable"),
    ],
)
def test_save_change_when_file_shape_broken(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    broken_text: str,
) -> None:
    """書き戻すと中身を失うファイルには書き込まない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        make_item("D-2"),
        raw_files={"decisions.yaml": broken_text},
    )
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(kind="decisions", items=[store.as_item(make_item("D-1"))])
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        store.save_change(workspace, change)
    assert all(line.startswith("decisions.yaml: ") for line in exc_info.value.lines)
    assert len(exc_info.value.lines) >= 1
    assert snapshot_tree(root) == before


def test_save_change_when_item_value_fixed(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """項目の中の合わない値は、それを修正する変更なら書き込める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    workspace = store.load_workspace(root)
    change = store.Change(kind="decisions", items=[store.as_item(make_item("D-1", status="未決定"))])
    # 実行
    store.save_change(workspace, change)
    # 検証
    saved = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))
    assert as_dict(as_list(saved["items"])[0])["status"] == "未決定"


@pytest.mark.skipif(sys.platform == "win32", reason="権限のビットは Windows では効かない")
@pytest.mark.parametrize(
    ("target_mode", "expected_mode"),
    [
        pytest.param(0o640, 0o640, id="copy_from_target"),
        pytest.param(None, 0o644, id="from_umask"),
    ],
)
def test_write_temp_when_mode(
    tmp_path: Path,
    restore_umask: None,
    target_mode: int | None,
    expected_mode: int,
) -> None:
    """置き換え先の権限を一時ファイルにコピーする（正常系）。"""
    # 準備
    target = tmp_path / "target.yaml"
    _prepare_target(target, target_mode)
    os.umask(0o022)
    # 実行
    temp = store._write_temp(target, "新しい中身\n")
    # 検証
    assert stat.S_IMODE(temp.stat().st_mode) == expected_mode


def _try_lock_in_child(lock_file: Path) -> str:
    """別のプロセスで lock_file に flock(LOCK_EX | LOCK_NB) を試し、取れたら acquired、取れなければ blocked を返却する。"""
    code = (
        "import fcntl, sys\n"
        "stream = open(sys.argv[1], 'a')\n"
        "try:\n"
        "    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
        "    print('acquired')\n"
        "except BlockingIOError:\n"
        "    print('blocked')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(lock_file)],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def test_workspace_lock(tmp_path: Path) -> None:
    """鍵とロックを持ち、抜けたら放す（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    (tmp_path / RECORD_DIR / "config.yaml").write_text("", encoding="utf-8")
    process_lock = threading.Lock()
    lock_file = tmp_path / RECORD_DIR / ".mindstella.lock"
    # 実行
    with store.workspace_lock(tmp_path, process_lock):
        inside_child = _try_lock_in_child(lock_file)
        inside_locked = process_lock.locked()
    # 検証
    assert inside_child == "blocked"
    assert inside_locked is True
    assert _try_lock_in_child(lock_file) == "acquired"
    assert process_lock.locked() is False


def test_workspace_lock_when_raises(tmp_path: Path) -> None:
    """中の処理が例外でも放す（正常系）。"""
    # 準備
    (tmp_path / RECORD_DIR).mkdir()
    (tmp_path / RECORD_DIR / "config.yaml").write_text("", encoding="utf-8")
    process_lock = threading.Lock()
    error = ValueError("中で失敗")
    # 実行・検証
    with pytest.raises(ValueError, match="中で失敗"), store.workspace_lock(tmp_path, process_lock):
        raise error
    assert process_lock.locked() is False
    assert _try_lock_in_child(tmp_path / RECORD_DIR / ".mindstella.lock") == "acquired"


def test_workspace_lock_when_folder_missing(tmp_path: Path) -> None:
    """まだ無いフォルダも作って取る（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    # 実行
    with store.workspace_lock(root, threading.Lock(), create=True):
        pass
    # 検証
    assert (root / RECORD_DIR / ".mindstella.lock").exists()


@pytest.mark.parametrize(
    "relative",
    [
        pytest.param(Path(), id="empty_folder"),
        pytest.param(Path("typo") / "ws", id="missing_folder"),
    ],
)
def test_workspace_lock_when_not_workspace(tmp_path: Path, relative: Path) -> None:
    """ワークスペースでないフォルダでは何も作らずに止める（異常系）。"""
    # 準備
    root = tmp_path / relative
    process_lock = threading.Lock()
    # 実行・検証
    with (
        pytest.raises(WorkspaceNotFoundError, match="ワークスペースがありません"),
        store.workspace_lock(root, process_lock),
    ):
        pass
    assert process_lock.locked() is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("require", "expectation", "lock_file_exists"),
    [
        pytest.param(migrator.require_migratable, nullcontext(), True, id="require_migratable"),
        pytest.param(
            store.require_workspace,
            pytest.raises(WorkspaceNotFoundError, match="ワークスペースがありません"),
            False,
            id="default",
        ),
    ],
)
def test_workspace_lock_when_require_given(
    tmp_path: Path,
    require: Callable[[Path], None],
    expectation: AbstractContextManager[object],
    *,
    lock_file_exists: bool,
) -> None:
    """引き渡した確認の関数でワークスペースを確認する（正常系）。"""
    # 準備
    (tmp_path / "mindmap.yaml").write_text("", encoding="utf-8")
    process_lock = threading.Lock()
    # 実行・検証
    with expectation, store.workspace_lock(tmp_path, process_lock, require=require):
        pass
    assert (tmp_path / ".mindstella.lock").exists() is lock_file_exists
    assert process_lock.locked() is False


def test_require_workspace(make_workspace: MakeWorkspace) -> None:
    """.mindstella/config.yaml があれば通す（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証（例外にならない）
    store.require_workspace(root)


@pytest.mark.parametrize(
    ("files", "expects_hint"),
    [
        pytest.param({}, False, id="empty_folder"),
        pytest.param({"mindmap.yaml": "field: システム開発\n"}, True, id="legacy_settings_only"),
        pytest.param({"config.yaml": "summary: 題名\n"}, True, id="top_config_only"),
    ],
)
def test_require_workspace_when_missing(
    tmp_path: Path, files: dict[str, str], *, expects_hint: bool
) -> None:
    """無いフォルダと、前のバージョンの形式のフォルダを分けて例外を送出する（異常系）。"""
    # 準備
    for file_name, text in files.items():
        (tmp_path / file_name).write_text(text, encoding="utf-8")
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError, match=re.escape(str(tmp_path))) as exc_info:
        store.require_workspace(tmp_path)
    assert (len(exc_info.value.lines) == 1) is expects_hint
    assert (store.UPGRADE_HINT.replace("{root}", str(tmp_path)) in exc_info.value.lines) is expects_hint


def test_check_settings(make_workspace: MakeWorkspace, valid_settings: dict[str, object]) -> None:
    """合う設定は問題 0 件で、display も読み込む（正常系）。"""
    # 準備
    display = {"visible_kinds": ["decisions"]}
    root = make_workspace(settings={**valid_settings, "display": display})
    # 実行
    settings, problems = store.check_settings(root)
    # 検証
    assert settings.get("display", {}).get("visible_kinds") == ["decisions"]
    assert problems == []


@pytest.mark.parametrize(
    ("display", "raw_files", "expected_key"),
    [
        pytest.param({"network_look": "glow"}, {}, "display", id="removed_key"),
        pytest.param(
            {"visible_kinds": ["decisions", "decisions"]},
            {},
            "display.visible_kinds",
            id="duplicate_kinds",
        ),
        pytest.param({}, {"config.yaml": BROKEN_YAML}, "(全体)", id="broken_yaml"),
    ],
)
def test_check_settings_when_invalid(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    display: dict[str, object],
    raw_files: dict[str, str],
    expected_key: str,
) -> None:
    """合わない設定と読み込めない設定を問題にする（正常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "display": display}, raw_files=raw_files)
    # 実行
    _, problems = store.check_settings(root)
    # 検証
    assert expected_key in [problem.key for problem in problems]
    assert {problem.file for problem in problems} == {"config.yaml"}


@pytest.mark.parametrize(
    "items",
    [
        pytest.param(
            [{"id": "D-1", "status": "未決定", "options": [{"key": "A", "content": "案 A"}]}],
            id="undecided_with_options",
        ),
        pytest.param(
            [
                {
                    "id": "D-1",
                    "status": "決定済み",
                    "options": [
                        {"key": "A", "content": "案 A", "adopted": True},
                        {"key": "B", "content": "案 B"},
                    ],
                }
            ],
            id="decided_with_adopted",
        ),
        pytest.param(
            [
                {
                    "id": "D-1",
                    "status": "要見直し",
                    "options": [{"key": "A", "content": "案 A", "adopted": True}],
                }
            ],
            id="review_with_adopted",
        ),
        pytest.param(
            [
                {"id": "D-1", "status": "未整理"},
                {"id": "D-2", "status": "対象外", "options": list[dict[str, str]]()},
                {"id": "D-3", "status": "取り下げ"},
            ],
            id="optional_statuses_without_options",
        ),
        pytest.param(
            [
                {
                    "id": "D-1",
                    "status": "未決定",
                    "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
                    "user_choice": {"key": "B", "at": "2026-10-01T00:00:00+00:00"},
                }
            ],
            id="undecided_with_user_choice",
        ),
    ],
)
def test_check_decision_rules(items: list[dict[str, object]]) -> None:
    """決まりに合う検討事項は問題 0 件（正常系）。"""
    # 実行
    problems = store.check_decision_rules({"items": items})
    # 検証
    assert problems == []


def test_check_decision_rules_when_mismatch() -> None:
    """合わない決定を 1 件ずつ検出する（正常系）。"""
    # 準備
    decisions: dict[str, object] = {
        "items": [
            {"id": "D-1", "status": "未決定", "options": []},
            {
                "id": "D-2",
                "status": "決定済み",
                "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
            },
            {
                "id": "D-3",
                "status": "未決定",
                "options": [{"key": "A", "content": "案 A", "adopted": True}],
            },
        ]
    }
    # 実行
    problems = store.check_decision_rules(decisions)
    # 検証
    assert [(problem.id, problem.key) for problem in problems] == [
        ("D-1", "items[0].options"),
        ("D-2", "items[1].options"),
        ("D-3", "items[2].status"),
    ]
    assert {(problem.kind, problem.file) for problem in problems} == {
        ("decision_state", "decisions.yaml")
    }
    assert "A" in problems[2].detail
    assert "未決定" in problems[2].detail


def test_check_decision_rules_when_user_choice_mismatch() -> None:
    """利用者の選択が案と状態に合わない検討事項を検出する（正常系）。"""
    # 準備
    decisions = {
        "items": [
            {
                "id": "D-1",
                "status": "未決定",
                "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
                "user_choice": {"key": "Z", "at": "2026-10-01T00:00:00+00:00"},
            },
            {
                "id": "D-2",
                "status": "決定済み",
                "options": [
                    {"key": "A", "content": "案 A", "adopted": True},
                    {"key": "B", "content": "案 B"},
                ],
                "user_choice": {"key": "B", "at": "2026-10-01T00:00:00+00:00"},
            },
        ]
    }
    # 実行
    problems = store.check_decision_rules(decisions)
    # 検証
    assert [(problem.id, problem.key) for problem in problems] == [
        ("D-1", "items[0].user_choice"),
        ("D-2", "items[1].user_choice"),
    ]
    assert "Z" in problems[0].detail
    assert "adopt" in problems[1].detail


def test_check_decision_rules_when_malformed() -> None:
    """構造の崩れた要素は飛ばす（正常系）。"""
    # 準備
    decisions = {"items": ["文字列", {"id": "D-1", "status": "未決定", "options": "文字列"}]}
    # 実行
    problems = store.check_decision_rules(decisions)
    # 検証
    assert problems == []


@pytest.mark.parametrize(
    ("kwargs", "expected_legacy"),
    [
        pytest.param({"written_ids": frozenset({"D-1"})}, False, id="written"),
        pytest.param({}, True, id="not_written"),
    ],
)
def test_build_mismatch_error_when_decision_state(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    kwargs: _WrittenIds,
    *,
    expected_legacy: bool,
) -> None:
    """書き込む項目だけが案と状態に合わないときは前のバージョンの形式にしない（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    problem = store.Problem(
        kind="decision_state",
        file="decisions.yaml",
        id="D-1",
        key="items[0].options",
        detail="D-1 は状態 未決定 のため案を 1 つ以上持つ（options に案を書く）",
    )
    # 実行
    error = store.build_mismatch_error([problem], workspace, **kwargs)
    # 検証
    assert error.legacy is expected_legacy
    assert len(error.lines) == 1
    assert error.lines[0].startswith("decisions.yaml: items[0].options:")


def test_written_ids(make_item: MakeItem) -> None:
    """追加した項目と修正した項目だけを返却する（正常系）。"""
    # 準備
    before = [store.as_item(make_item("D-1")), store.as_item(make_item("D-2"))]
    after = [
        store.as_item(make_item("D-1")),
        store.as_item(make_item("D-2", status="保留")),
        store.as_item(make_item("D-3")),
    ]
    # 実行
    written = store._written_ids(before, after)
    # 検証
    assert written == frozenset({"D-2", "D-3"})


def test_validate_workspace_when_decision_state(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """案と状態の決まりに合わない検討事項も問題に含める（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1", options=[])))
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert len(problems) == 1
    problem = problems[0]
    assert problem.kind == "decision_state"
    assert problem.file == "decisions.yaml"
    assert problem.key == "items[0].options"
    assert problem.id == "D-1"


@pytest.mark.parametrize(
    ("docs_extra", "research_extra", "expected"),
    [
        pytest.param(
            {"aliases": ["特殊効果"], "description": "演出の説明"},
            {"aliases": ["特殊効果"], "description": "調査の説明"},
            [],
            id="with_aliases_and_description",
        ),
        pytest.param({}, {}, [], id="without_aliases_and_description"),
        pytest.param(
            {"aliases": ["特殊効果", ""]},
            {},
            [("docs.yaml", "items[0].aliases[1]")],
            id="empty_alias",
        ),
    ],
)
def test_validate_workspace_when_aliases(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    docs_extra: dict[str, object],
    research_extra: dict[str, object],
    expected: list[tuple[str, str]],
) -> None:
    """資料・調査の `aliases`・`description` を受け、空の単語を検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1", body="../docs/A-1.mark.md", **docs_extra), make_item("R-1", **research_extra)
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert [(problem.file, problem.key) for problem in problems] == expected


def test_validate_workspace_when_duplicated_tag(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """表記をそろえて同じ名前になるタグの 2 件目以降を検出する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", tags=[{"name": "API"}, {"name": "ａｐｉ", "main": True}])
    )
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert [
        (problem.file, problem.key, problem.id, problem.kind, problem.detail)
        for problem in problems
    ] == [("decisions.yaml", "items[0].tags[1]", "D-1", "schema", "同じタグが既にある")]


@pytest.mark.parametrize(
    ("kept_d2", "changed_d1", "expected_legacy", "expected_id"),
    [
        pytest.param({"options": []}, {"lead": "直した"}, True, "D-2", id="other_item_mismatch"),
        pytest.param({}, {"status": "決定済み"}, False, "D-1", id="written_item_mismatch"),
    ],
)
def test_save_change_when_decision_state(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    kept_d2: dict[str, object],
    changed_d1: dict[str, object],
    *,
    expected_legacy: bool,
    expected_id: str,
) -> None:
    """書き換える項目以外の案と状態の合わない検討事項があるときだけ、前のバージョンの形式とする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2", **kept_d2))
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.Change(
        kind="decisions",
        items=[store.as_item(make_item("D-1", **changed_d1)), store.as_item(make_item("D-2", **kept_d2))],
    )
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        store.save_change(workspace, change)
    assert exc_info.value.legacy is expected_legacy
    assert all(expected_id in line for line in exc_info.value.lines)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("kept_d2", "added_d3", "expected_legacy", "expected_id"),
    [
        pytest.param({"options": []}, {}, True, "D-2", id="other_item_mismatch"),
        pytest.param({}, {"options": []}, False, "D-3", id="written_item_mismatch"),
    ],
)
def test_save_batch_when_decision_state(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    snapshot_tree: SnapshotTree,
    kept_d2: dict[str, object],
    added_d3: dict[str, object],
    *,
    expected_legacy: bool,
    expected_id: str,
) -> None:
    """書き換える項目以外の案と状態の合わない検討事項があるときだけ、前のバージョンの形式とする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2", **kept_d2))
    workspace = store.load_workspace(root)
    before = snapshot_tree(root)
    change = store.BatchChange(
        items={
            "decisions": [
                store.as_item(make_item("D-1")),
                store.as_item(make_item("D-2", **kept_d2)),
                store.as_item(make_item("D-3", **added_d3)),
            ],
            "tasks": [store.as_item(make_item("T-1"))],
        }
    )
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        store.save_batch(workspace, change)
    assert exc_info.value.legacy is expected_legacy
    assert all(expected_id in line for line in exc_info.value.lines)
    assert snapshot_tree(root) == before


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        pytest.param({}, True, id="no_written_ids"),
        pytest.param({"written_ids": frozenset({"D-1"})}, False, id="written"),
        pytest.param({"written_ids": frozenset({"D-2"})}, True, id="other_written"),
    ],
)
def test_is_legacy_problem_when_decision_state(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    kwargs: _WrittenIds,
    *,
    expected: bool,
) -> None:
    """書き込む項目以外の案と状態の合わない検討事項だけを前のバージョンの形式とする（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1", options=[])))
    problem = store.Problem(
        kind="decision_state",
        file="decisions.yaml",
        id="D-1",
        key="items[0].options",
        detail="D-1 は状態 未決定 のため案を 1 つ以上持つ（options に案を書く）",
    )
    # 実行
    result = store.is_legacy_problem(problem, workspace, **kwargs)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        pytest.param({}, True, id="other_item"),
        pytest.param({"written_ids": frozenset({"D-1"})}, False, id="written_item"),
    ],
)
def test_is_legacy_problem_when_string_tag(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    kwargs: _WrittenIds,
    *,
    expected: bool,
) -> None:
    """書き込む項目以外の文字列のタグだけを前のバージョンの形式とする（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1", tags=["データ"])))
    problem = next(
        problem
        for problem in store.validate_workspace(workspace)
        if problem.key == "items[0].tags[0]"
    )
    # 実行
    result = store.is_legacy_problem(problem, workspace, **kwargs)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        pytest.param({}, True, id="other_item"),
        pytest.param({"written_ids": frozenset({"D-1"})}, False, id="written_item"),
    ],
)
def test_is_legacy_problem_when_legacy_item_form(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    kwargs: _WrittenIds,
    *,
    expected: bool,
) -> None:
    """書き込む項目以外の v0.13.0 より前の構造の項目だけを前のバージョンの形式とする（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1"), with_history=False))
    problem = next(
        problem
        for problem in store.validate_workspace(workspace)
        if problem.id == "D-1" and problem.kind == "schema"
    )
    # 実行
    result = store.is_legacy_problem(problem, workspace, **kwargs)
    # 検証
    assert result is expected


# 読み込んだ後にほかが書き込んだ decisions.yaml の中身
OTHER_DECISIONS = "items:\n- id: D-1\n  title: ほかで書いた題\n  status: 未決定\n"


def test_save_change_when_changed_by_other(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """置き換える直前に種類の YAML が読み込んだときと違えば書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    (root / RECORD_DIR / "decisions.yaml").write_text(OTHER_DECISIONS, encoding="utf-8")
    change = store.Change(kind="decisions", items=[store.as_item(make_item("D-1", answer="答え"))])
    # 実行・検証
    with pytest.raises(ConcurrentWriteError, match=r"decisions\.yaml"):
        store.save_change(workspace, change)
    assert (root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8") == OTHER_DECISIONS


def test_save_batch_when_changed_by_other(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """置き換える直前に種類の YAML が読み込んだときと違えば書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    workspace = store.load_workspace(root)
    (root / RECORD_DIR / "decisions.yaml").write_text(OTHER_DECISIONS, encoding="utf-8")
    change = store.BatchChange(items={"decisions": [store.as_item(make_item("D-1", answer="答え"))]})
    # 実行・検証
    with pytest.raises(ConcurrentWriteError, match=r"decisions\.yaml"):
        store.save_batch(workspace, change)
    assert (root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8") == OTHER_DECISIONS


def test_build_source_config() -> None:
    """種類ごとの 7 つの行と関連の種類を持つ（正常系）。"""
    # 実行
    config = store.build_source_config("mindstella-a-123456", "a")
    # 検証
    documents = payload_helpers.rows(config["documents"])
    assert len(documents) == 7
    decisions = next(row for row in documents if row["id"] == "decisions")
    assert config["paths_base"] == ".."
    assert decisions["paths"] == [".mindstella/decisions.yaml"]
    assert decisions["records"] == "items"
    assert decisions["body_file"] == "body"
    assert decisions["write_dates"] is False
    assert decisions["schema"] == "schemas/decisions.schema.json"
    assert payload_helpers.row(config["related"])["types"] == ["depends_on", "parent", "for", "see_also"]


def test_sync_source_schemas(tmp_path: Path, valid_settings: dict[str, object]) -> None:
    """違うファイルと無いファイルだけを書き直し、複製の側にだけあるファイルを残す（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    copies = root / ".mindstella" / "schemas"
    (copies / "docs.schema.json").write_text("{}\n", encoding="utf-8")
    (copies / "terms.schema.json").unlink()
    (copies / "legacy.schema.json").write_text('{"title": "前の版"}\n', encoding="utf-8")
    common_mtime = (copies / "common.schema.json").stat().st_mtime_ns
    legacy_mtime = (copies / "legacy.schema.json").stat().st_mtime_ns
    # 実行
    written = store.sync_source_schemas(root)
    # 検証
    assert written == [
        ".mindstella/schemas/docs.schema.json",
        ".mindstella/schemas/terms.schema.json",
    ]
    assert (copies / "docs.schema.json").read_bytes() == (
        store.SCHEMA_DIR / "docs.schema.json"
    ).read_bytes()
    assert (copies / "terms.schema.json").read_bytes() == (
        store.SCHEMA_DIR / "terms.schema.json"
    ).read_bytes()
    assert (copies / "legacy.schema.json").read_text(encoding="utf-8") == '{"title": "前の版"}\n'
    assert (copies / "legacy.schema.json").stat().st_mtime_ns == legacy_mtime
    assert (copies / "common.schema.json").stat().st_mtime_ns == common_mtime


def test_sync_source_schemas_when_same(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree
) -> None:
    """全て同じなら何も書き込まない（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    before = snapshot_tree(root)
    # 実行
    written = store.sync_source_schemas(root)
    # 検証
    assert written == []
    assert snapshot_tree(root) == before


def test_sync_source_schemas_when_write_fails(
    tmp_path: Path, valid_settings: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """置き換えられなければ例外を送出する（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    copies = root / ".mindstella" / "schemas"
    (copies / "docs.schema.json").write_text("{}\n", encoding="utf-8")

    def fail_replace(*_args: object, **_kwargs: object) -> None:
        """置き換えに失敗する。"""
        msg = "書けません"
        raise OSError(msg)

    # store モジュールの参照を、置き換えに失敗する関数に差し替える
    monkeypatch.setattr(store.os, "replace", fail_replace)
    # 実行・検証
    with pytest.raises(WriteFailedError, match="スキーマの複製を書けません"):
        store.sync_source_schemas(root)
    assert (copies / "docs.schema.json").read_text(encoding="utf-8") == "{}\n"
    assert sorted(path.name for path in copies.iterdir() if path.suffix != ".json") == []


def _strip_write_dates(root: Path, keep: dict[str, bool] | None = None) -> Path:
    """配信の設定の全ての行から write_dates を削除し、keep の行だけその値にして、設定のパスを返却する。"""
    path = root / ".mindstella" / "project-index.yaml"
    config = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    for row in as_dicts(config["documents"]):
        row.pop("write_dates", None)
        if keep and row["id"] in keep:
            row["write_dates"] = keep[as_str(row["id"])]
    path.write_text(yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def test_add_write_dates(tmp_path: Path, valid_settings: dict[str, object]) -> None:
    """write_dates を持たない種類の行だけに false を追加し、利用者が書き込んだ値を残す（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    path = _strip_write_dates(root, {"terms": True})
    before = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    # 実行
    written = store.add_write_dates(root)
    # 検証
    assert written == [".mindstella/project-index.yaml"]
    after = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    assert {row["id"]: row["write_dates"] for row in as_dicts(after["documents"])} == {
        "decisions": False,
        "tasks": False,
        "research": False,
        "docs": False,
        "terms": True,
        "notes": False,
        "logs": False,
    }
    assert [{k: v for k, v in row.items() if k != "write_dates"} for row in as_dicts(after["documents"])] == [
        {k: v for k, v in row.items() if k != "write_dates"} for row in as_dicts(before["documents"])
    ]
    assert {k: v for k, v in after.items() if k != "documents"} == {
        k: v for k, v in before.items() if k != "documents"
    }


@pytest.mark.parametrize("remove_config", [pytest.param(False, id="present"), pytest.param(True, id="no-config")])
def test_add_write_dates_when_present(
    tmp_path: Path, valid_settings: dict[str, object], snapshot_tree: SnapshotTree, *, remove_config: bool
) -> None:
    """全ての行が持つか設定が無ければ書き込まない（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    if remove_config:
        (root / ".mindstella" / "project-index.yaml").unlink()
    before = snapshot_tree(root)
    # 実行
    written = store.add_write_dates(root)
    # 検証
    assert written == []
    assert snapshot_tree(root) == before


def test_add_write_dates_when_write_fails(
    tmp_path: Path, valid_settings: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """置き換えられなければ例外を送出する（異常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    path = _strip_write_dates(root)
    before = path.read_bytes()

    def fail_replace(*_args: object, **_kwargs: object) -> None:
        """置き換えに失敗する。"""
        msg = "書けません"
        raise OSError(msg)

    # store モジュールの参照を、置き換えに失敗する関数に差し替える
    monkeypatch.setattr(store.os, "replace", fail_replace)
    # 実行・検証
    with pytest.raises(WriteFailedError, match="配信の設定を書けません"):
        store.add_write_dates(root)
    assert path.read_bytes() == before
    assert sorted(p.name for p in path.parent.iterdir() if p.name.endswith(store.TEMP_SUFFIX)) == []


@pytest.mark.parametrize(
    "text",
    [pytest.param("documents: [\n", id="unreadable"), pytest.param("documents: 文字列\n", id="not-list")],
)
def test_add_write_dates_when_unreadable(tmp_path: Path, valid_settings: dict[str, object], text: str) -> None:
    """読み込めない設定・documents が並びでない設定には書き込まない（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    store.create_workspace(root, store.as_settings(valid_settings), version="v0.3.0", applied=0)
    path = root / ".mindstella" / "project-index.yaml"
    path.write_text(text, encoding="utf-8")
    # 実行
    written = store.add_write_dates(root)
    # 検証
    assert written == []
    assert path.read_text(encoding="utf-8") == text


def _external_row(item_id: str, path: str = "docs/a.md") -> dict[str, object]:
    """ext の develop の path を指す、本文のパスを持たない外部の資料の行を作る。"""
    return {
        "id": item_id,
        "title": f"{item_id}の題",
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": "ext", "ref": "develop", "path": path},
    }


@pytest.mark.parametrize(
    ("items", "expected", "expected_detail"),
    [
        pytest.param([_external_row("A-1")], [], None, id="external"),
        pytest.param(
            [{**_external_row("A-1"), "body": "../docs/A-1.mark.md"}],
            [("schema", "items[0]")],
            None,
            id="body_and_external",
        ),
        pytest.param(
            [{key: value for key, value in _external_row("A-1").items() if key != "external"}],
            [("schema", "items[0]")],
            None,
            id="neither",
        ),
        pytest.param([_external_row("A-1", path="../a.md")], [("schema", "items[0].external.path")], None, id="parent"),
        pytest.param([_external_row("A-1"), _external_row("A-2")], [("schema", "items[1].external")], "A-1", id="duplicate"),
    ],
)
def test_validate_workspace_with_external(
    make_workspace: MakeWorkspace,
    items: list[dict[str, object]],
    expected: list[tuple[str, str]],
    expected_detail: str | None,
) -> None:
    """外部の資料の形式と重なりを問題にする（正常系）。"""
    # 準備
    root = make_workspace()
    write_yaml(root / RECORD_DIR / "docs.yaml", {"items": items})
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    docs_problems = [problem for problem in problems if problem.file == "docs.yaml"]
    assert [(problem.kind, problem.key) for problem in docs_problems] == expected
    assert expected_detail is None or expected_detail in docs_problems[-1].detail


def test_as_item() -> None:
    """同じ辞書を返却する（正常系）。"""
    # 準備
    value: dict[str, object] = {"id": "D-1", "title": "質問", "status": "未決定"}
    # 実行
    item = store.as_item(value)
    # 検証
    assert item is value


def test_as_option() -> None:
    """同じ辞書を返却する（正常系）。"""
    # 準備
    value: dict[str, object] = {"key": "A", "content": "案"}
    # 実行
    option = store.as_option(value)
    # 検証
    assert option is value


def test_as_settings() -> None:
    """同じ辞書を返却する（正常系）。"""
    # 準備
    value: dict[str, object] = {"summary": "題名"}
    # 実行
    settings = store.as_settings(value)
    # 検証
    assert settings is value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("D-1", "項目が辞書ではありません（種類: decisions）: str", id="string"),
        pytest.param(["D-1"], "項目が辞書ではありません（種類: decisions）: list", id="list"),
    ],
)
def test_as_item_when_not_dict(value: object, expected: str) -> None:
    """辞書でない値は TypeError を送出する（異常系）。"""
    # 実行
    with pytest.raises(TypeError) as raised:
        store.as_item(value, "decisions")
    # 検証
    assert str(raised.value) == expected


def test_as_option_when_not_dict() -> None:
    """辞書でない値は TypeError を送出する（異常系）。"""
    # 実行
    with pytest.raises(TypeError) as raised:
        store.as_option("A")
    # 検証
    assert str(raised.value) == "案が辞書ではありません: str"


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(None, id="none"),
        pytest.param(["summary"], id="list"),
    ],
)
def test_as_settings_when_not_dict(value: object) -> None:
    """辞書でない値は空の設定を返却する（正常系）。"""
    # 実行
    settings = store.as_settings(value)
    # 検証
    assert settings == {}


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param({"id": "D-1"}, True, id="str_keys"),
        pytest.param({}, True, id="empty"),
        pytest.param({1: "D-1"}, False, id="int_key"),
        pytest.param(["D-1"], False, id="list"),
        pytest.param(None, False, id="none"),
    ],
)
def test_is_dict(value: object, *, expected: bool) -> None:
    """キーを全て文字列で持つ辞書だけを辞書とする（正常系）。"""
    # 実行
    result = store.is_dict(value)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(["D-1"], True, id="list"),
        pytest.param([], True, id="empty"),
        pytest.param(("D-1",), False, id="tuple"),
        pytest.param({"id": "D-1"}, False, id="dict"),
    ],
)
def test_is_list(value: object, *, expected: bool) -> None:
    """配列だけを配列とする（正常系）。"""
    # 実行
    result = store.is_list(value)
    # 検証
    assert result is expected


def test_as_dict() -> None:
    """キーを文字列で持つ辞書は同じ辞書を返却する（正常系）。"""
    # 準備
    value: dict[str, object] = {"id": "D-1"}
    # 実行
    result = store.as_dict(value)
    # 検証
    assert result is value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(["D-1"], "辞書ではありません: list", id="list"),
        pytest.param({1: "D-1"}, "辞書ではありません: dict", id="int_key"),
    ],
)
def test_as_dict_when_not_dict(value: object, expected: str) -> None:
    """キーを文字列で持つ辞書でない値は送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=f"^{expected}$"):
        store.as_dict(value)


def test_as_list() -> None:
    """配列は同じ配列を返却する（正常系）。"""
    # 準備
    value: list[object] = ["D-1"]
    # 実行
    result = store.as_list(value)
    # 検証
    assert result is value


def test_as_list_when_not_list() -> None:
    """配列でない値は送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=r"^配列ではありません: dict$"):
        store.as_list({"id": "D-1"})


def test_as_dicts() -> None:
    """辞書の配列は同じ辞書を同じ並びで返却する（正常系）。"""
    # 準備
    first: dict[str, object] = {"id": "D-1"}
    second: dict[str, object] = {"id": "D-2"}
    # 実行
    result = store.as_dicts([first, second])
    # 検証
    assert result == [first, second]
    assert result[0] is first


def test_as_dicts_when_element_not_dict() -> None:
    """辞書でない要素があれば送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=r"^辞書ではありません: str$"):
        store.as_dicts([{"id": "D-1"}, "D-2"])


def test_as_str() -> None:
    """文字列は同じ文字列を返却する（正常系）。"""
    # 実行
    result = store.as_str("D-1")
    # 検証
    assert result == "D-1"


def test_as_str_when_not_str() -> None:
    """文字列でない値は送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=r"^文字列ではありません: int$"):
        store.as_str(1)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("D-1", "D-1", id="str"),
        pytest.param(None, None, id="none"),
    ],
)
def test_as_str_or_none(value: object, expected: str | None) -> None:
    """文字列はその文字列を、None は None を返却する（正常系）。"""
    # 実行
    result = store.as_str_or_none(value)
    # 検証
    assert result == expected


def test_as_str_or_none_when_not_str() -> None:
    """文字列でも None でもない値は送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=r"^文字列ではありません: int$"):
        store.as_str_or_none(1)


def test_as_int() -> None:
    """整数は同じ整数を返却する（正常系）。"""
    # 実行
    result = store.as_int(3)
    # 検証
    assert result == 3


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("1", "整数ではありません: str", id="str"),
        pytest.param(True, "整数ではありません: bool", id="bool"),
    ],
)
def test_as_int_when_not_int(value: object, expected: str) -> None:
    """整数でない値と真偽値は送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError, match=f"^{expected}$"):
        store.as_int(value)


def test_schema_errors() -> None:
    """スキーマに合わない値の違反を返却する（正常系）。"""
    # 準備
    validator = Draft202012Validator({"type": "object", "required": ["id"]})
    # 実行
    errors = [error.message for error in store.schema_errors(validator, {"title": "質問"})]
    # 検証
    assert errors == ["'id' is a required property"]


def test_unchecked_items() -> None:
    """同じ項目を同じ並びで返却する（正常系）。"""
    # 準備
    first = store.as_item({"id": "D-1"})
    second = store.as_item({"id": "D-2"})
    # 実行
    result = store.unchecked_items([first, second])
    # 検証
    assert result == [first, second]
    assert result[0] is first


def _check_rule_schemas(node: object) -> list[dict[str, object]]:
    """スキーマの中の、`$comment` が `CHECK_RULE_COMMENT` の部分スキーマを全て集める。"""
    found: list[dict[str, object]] = []
    if store.is_dict(node):
        if node.get("$comment") == store.CHECK_RULE_COMMENT:
            found.append(node)
        for value in node.values():
            found.extend(_check_rule_schemas(value))
    if store.is_list(node):
        for value in node:
            found.extend(_check_rule_schemas(value))
    return found


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        pytest.param(
            [
                {
                    "id": "D-1",
                    "status": "決定済み",
                    "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
                }
            ],
            [("decision_state", "items[0].options")],
            id="decided-without-adopted",
        ),
        pytest.param(
            [{"id": "A-1", "related": [{"to": "A-2", "type": "parent"}]}, {"id": "A-2"}],
            [],
            id="related-type-not-allowed",
        ),
    ],
)
def test_validate_workspace_when_check_rule_schema(
    items: list[dict[str, object]],
    expected: list[tuple[str, str]],
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
) -> None:
    """点検と同じ決まりのスキーマの違反は、理由つきの問題 1 件だけにする（正常系）。"""
    # 準備
    root = make_workspace(*[make_item(str(item["id"]), **item) for item in items])
    workspace = store.load_workspace(root)
    # 実行
    problems = store.validate_workspace(workspace)
    # 検証
    assert [(problem.kind, problem.key) for problem in problems] == expected


def _related_items(make_item: MakeItem) -> list[dict[str, object]]:
    """種類ごとに、`related[].type` を 4 つの種類それぞれにして D-3 を指す項目を作る。"""
    types = ["depends_on", "parent", "for", "see_also"]
    return [
        make_item(f"{prefix}-{10 + index}", related=[{"to": "D-3", "type": relation}])
        for prefix in ["D", "T", "R", "A", "G", "N", "L"]
        for index, relation in enumerate(types)
    ]


def _schema_rejected_ids(workspace: store.Workspace) -> set[str]:
    """各項目を 1 件だけの記録にして検証器へそのままかけ、違反になった項目の ID を返却する（書き込みの前の検査と同じ）。"""
    validators = store.load_validators()
    rejected: set[str] = set()
    for kind, spec in kinds.KINDS.items():
        for item in workspace.items[kind]:
            if list(store.schema_errors(validators[spec.schema], {"items": [item]})):
                rejected.add(str(item["id"]))
    return rejected


def _check_rejected_ids(workspace: store.Workspace) -> set[str]:
    """点検が `decision_state`・使えない関連の種類の `broken_ref` にした項目の ID を返却する。"""
    return {
        str(problem.id)
        for problem in checker.check_workspace(workspace, comment_files=wiring.COMMENT_FILES)
        if problem.kind == "decision_state"
        or (problem.kind == "broken_ref" and (problem.detail or "").startswith("使えない関連の種類"))
    }


def test_check_rule_schema_matches_check(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """書き込みの前の検査と点検が同じ記録を違反にする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            status="決定済み",
            options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        ),
        make_item("D-2", status="決定済み", options=[{"key": "A", "content": "案 A", "adopted": True}]),
        make_item("D-3"),
        *_related_items(make_item),
    )
    workspace = store.load_workspace(root)
    # 実行
    schema_rejected = _schema_rejected_ids(workspace)
    check_rejected = _check_rejected_ids(workspace)
    # 検証
    assert "D-1" in schema_rejected
    assert schema_rejected == check_rejected


def test_decision_schema_adopted_status() -> None:
    """スキーマの採用を求める状態が、採用で入る状態と同じ（正常系）。"""
    # 準備
    schema = cast("object", json.loads((store.SCHEMA_DIR / "decisions.schema.json").read_text(encoding="utf-8")))
    conditions = [node["if"] for node in _check_rule_schemas(schema) if "if" in node]
    # 実行
    statuses = [store.as_dict(store.as_dict(store.as_dict(condition)["properties"])["status"])["const"] for condition in conditions]
    # 検証
    assert statuses == [kinds.status_with("decisions", "adopted")]


# 本文のパスの、`body` の値
BODY_NAME = "docs/A-1.mark.md"


def _rewrite_body(root: Path) -> None:
    """本文をほかが書き換えた状態にする。"""
    (root / BODY_NAME).write_text("ほかで書いた本文\n", encoding="utf-8")


def _remove_body(root: Path) -> None:
    """本文をほかが削除した状態にする。"""
    (root / BODY_NAME).unlink()


def _break_body(root: Path) -> None:
    """本文をほかが UTF-8 として読み込めない中身にした状態にする。"""
    (root / BODY_NAME).write_bytes(b"\x89PNG\r\n")


def _keep_body(root: Path) -> None:
    """本文を変えない。"""


@pytest.mark.parametrize(
    ("bodies", "rewrite"),
    [
        pytest.param({BODY_NAME: "本文\n"}, _keep_body, id="same"),
        pytest.param({}, _remove_body, id="missing"),
        pytest.param(None, _rewrite_body, id="not_recorded"),
    ],
)
def test_require_same_bodies(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    bodies: dict[str, str] | None,
    rewrite: Callable[[Path], None],
) -> None:
    """本文が記録した時点と同じか、記録していなければ通す（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    workspace = dataclasses.replace(store.load_workspace(root), bodies=bodies)
    rewrite(root)
    # 実行・検証
    store._require_same_bodies(workspace, [BODY_NAME])


@pytest.mark.parametrize(
    ("bodies", "rewrite"),
    [
        pytest.param({BODY_NAME: "本文\n"}, _rewrite_body, id="changed"),
        pytest.param({BODY_NAME: "本文\n"}, _remove_body, id="removed"),
        pytest.param({BODY_NAME: "本文\n"}, _break_body, id="unreadable"),
        pytest.param({}, _keep_body, id="added"),
    ],
)
def test_require_same_bodies_when_changed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    bodies: dict[str, str],
    rewrite: Callable[[Path], None],
) -> None:
    """本文が記録した時点と違えば競合とする（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    workspace = dataclasses.replace(store.load_workspace(root), bodies=bodies)
    rewrite(root)
    # 実行・検証
    with pytest.raises(ConcurrentWriteError, match=r"A-1\.mark\.md"):
        store._require_same_bodies(workspace, [BODY_NAME])


def test_save_change_when_body_changed_by_other(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """置き換える直前に書き込む本文が記録した時点と違えば、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    workspace = dataclasses.replace(store.load_workspace(root), bodies={BODY_NAME: "本文\n"})
    _rewrite_body(root)
    docs_before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    files_before = sorted(path.name for path in (root / "docs").iterdir())
    change = store.Change(
        kind="docs",
        items=[store.as_item(make_item("A-1", title="新しい題"))],
        body=store.BodyWrite(name=str(make_item("A-1")["body"]), text="新しい本文\n"),
    )
    # 実行・検証
    with pytest.raises(ConcurrentWriteError, match=r"A-1\.mark\.md"):
        store.save_change(workspace, change)
    assert (root / BODY_NAME).read_text(encoding="utf-8") == "ほかで書いた本文\n"
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == docs_before
    assert sorted(path.name for path in (root / "docs").iterdir()) == files_before


@pytest.mark.parametrize("removes", [pytest.param(False, id="write"), pytest.param(True, id="remove")])
def test_save_batch_when_body_changed_by_other(
    make_workspace: MakeWorkspace, make_item: MakeItem, *, removes: bool
) -> None:
    """置き換える直前に、書き込むか削除する本文が記録した時点と違えば、何も書き込まない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    workspace = dataclasses.replace(store.load_workspace(root), bodies={BODY_NAME: "本文\n"})
    _rewrite_body(root)
    docs_before = (root / RECORD_DIR / "docs.yaml").read_bytes()
    name = str(make_item("A-1")["body"])
    change = (
        store.BatchChange(items={"docs": []}, removed_bodies=[name])
        if removes
        else store.BatchChange(
            items={"docs": [store.as_item(make_item("A-1", title="新しい題"))]},
            bodies=[store.BodyWrite(name=name, text="新しい本文\n")],
        )
    )
    # 実行・検証
    with pytest.raises(ConcurrentWriteError, match=r"A-1\.mark\.md"):
        store.save_batch(workspace, change)
    assert (root / BODY_NAME).read_text(encoding="utf-8") == "ほかで書いた本文\n"
    assert (root / RECORD_DIR / "docs.yaml").read_bytes() == docs_before
