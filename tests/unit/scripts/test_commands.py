"""commands.py（ツールごとの処理）の単体テスト。"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml

import builder
import commands
import migrator
import payload_helpers
from versions import parse_release_version
import errors
import history
from history import Pending, RemovedItem
from kinds import Kind
import read_point
import readme
import store
from errors import (
    ArgumentError,
    ItemNotFoundError,
    OptionNotFoundError,
    SchemaMismatchError,
    WorkspaceNotFoundError,
)
from export_helpers import (
    make_fetch,
    make_responses,
    mdmark_url,
    write_export_preview_dir,
)
from fixture_types import (
    FailingReplace,
    MakeItem,
    MakeLegacyWorkspace,
    MakePost,
    MakeThread,
    MakeWorkspace,
    SnapshotTree,
    WriteThreads,
)
from workspace_fixtures import RECORD_DIR, write_yaml

# now の代わりに返却する日時
FIXED_NOW = "2026-10-02T08:00:00+00:00"

# スレッドの書き換えで now の代わりに返却する日時
THREAD_NOW = "2026-10-13T03:00:00+00:00"

# 旧更新日時（書き換えたかを更新日時で確認するため、先にファイルをこの時刻へ戻す）
OLD_MTIME_SEC = 1_000_000_000

# make_item が項目に入れる既定の日時
DEFAULT_TIMESTAMP = "2026-10-01T00:00:00+00:00"

# 案の書き換えの単体テストで使用する案
OPTION_A = {"key": "A", "content": "案 A", "pros": "p", "cons": "c"}
OPTION_B = {"key": "B", "content": "案 B"}


def _fixed_now() -> str:
    """今の日時の代わりに、決めた日時を返却する。"""
    return FIXED_NOW


def _thread_now() -> str:
    """スレッドの書き換えで、今の日時の代わりに決めた日時を返却する。"""
    return THREAD_NOW


def _counting_lock(calls: list[int]) -> Callable[[], AbstractContextManager[None]]:
    """取られた回数を calls に記録する、何もしない鍵の文脈を返却する関数を作る。"""

    @contextmanager
    def _lock() -> Iterator[None]:
        """鍵を取った回数を 1 つ記録して、そのまま通す。"""
        calls.append(1)
        yield

    return _lock


def _read_threads(root: Path) -> list[dict[str, Any]]:
    """ワークスペースの threads.yaml のスレッドの並びを返却する。"""
    data = yaml.safe_load((root / RECORD_DIR / "threads.yaml").read_text(encoding="utf-8"))
    return data["items"]


def _make_staged(
    root: Path, last_seq: int, pending: Pending | None = None
) -> commands.Staged:
    """ワークスペースを読み込み、last_seq の記録を持つ、まだ何も適用していない Staged を作る。"""
    workspace = store.load_workspace(root)
    return commands.Staged(
        workspace=workspace,
        items=workspace.items,
        touched=frozenset(),
        bodies={},
        history=history.load_item_history(root),
        changes={
            "last_seq": last_seq,
            "sets": [],
            "pending": pending or {"added": [], "changed": []},
        },
    )


def _read_items(root: Path, file_name: str) -> list[dict[str, Any]]:
    """ワークスペースの YAML を読み込んで、項目の並びを返却する。"""
    data = yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))
    return data["items"]


def _read_history(root: Path) -> dict[str, Any]:
    """ワークスペースの項目の履歴（history.yaml）の行を読み込む。"""
    data = yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))
    return data["items"]


def _read_changes(root: Path) -> dict[str, Any]:
    """ワークスペースの書き換えのまとまり（changes.yaml）を読み込む。"""
    return yaml.safe_load((root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8"))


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


class _UrlRegistry:
    """url_of が、決めた URL（配っていなければ None）を返却する偽の配信の台帳。"""

    def __init__(self, url: str | None) -> None:
        """url_of が返却する URL を受け取る。"""
        self.url = url

    def url_of(self, root: Path) -> str | None:
        """決めた URL を返却する。"""
        return self.url


@pytest.mark.parametrize(
    ("kind", "data"),
    [
        pytest.param("decision", {"title": "t", "body_markdown": "b"}, id="decision"),
        pytest.param("task", {"title": "t", "body_markdown": "b"}, id="task"),
        pytest.param("note", {"content": "c", "body_markdown": "b"}, id="note"),
        pytest.param("doc", {"title": "t", "body_html": "<p>a</p>"}, id="doc_html_body"),
    ],
)
def test_validate_input_keys(kind: Kind, data: dict[str, object]) -> None:
    """引き渡せるキーだけなら何もしない（正常系）。"""
    # 実行
    result = commands.validate_input_keys(kind, data, index=0)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "key", ["id", "created", "updated", "updated_by", "body", "history", "history_dropped_seq"]
)
def test_validate_input_keys_when_reserved(key: str) -> None:
    """ツールが付けるキーを弾く（異常系）。"""
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.validate_input_keys("decision", {key: "x"}, index=0)
    assert key in exc_info.value.lines[0]


@pytest.mark.parametrize(
    ("kind", "data", "index", "expected_line"),
    [
        pytest.param(
            "task",
            {"title": "t", "body_html": "<p>a</p>"},
            0,
            "tasks.yaml: items[0].body_html: 資料だけが HTML の本文を持てる",
            id="not_doc",
        ),
        pytest.param(
            "doc",
            {"title": "t", "body_markdown": "a", "body_html": "<p>a</p>"},
            2,
            "docs.yaml: items[2].body_html: body_markdown と body_html は一緒に渡せない",
            id="both_bodies",
        ),
    ],
)
def test_validate_input_keys_when_html_body(
    kind: Kind, data: dict[str, object], index: int, expected_line: str
) -> None:
    """資料以外の body_html と、本文の両方の指定を弾く（異常系）。"""
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.validate_input_keys(kind, data, index=index)
    assert exc_info.value.lines == [expected_line]


def test_merge_changes() -> None:
    """置き換え・削除する・同じ値を見分ける（正常系）。"""
    # 準備
    item = {"id": "D-1", "status": "未決定", "reason": "r", "lead": "l"}
    changes = {"status": "決定済み", "reason": None, "lead": "l", "answer": "a"}
    # 実行
    merged, changed = commands.merge_changes(store.as_item(item), changes)
    # 検証
    assert merged == {"id": "D-1", "status": "決定済み", "lead": "l", "answer": "a"}
    assert changed == ["status", "reason", "answer"]
    assert item == {"id": "D-1", "status": "未決定", "reason": "r", "lead": "l"}


def test_switch_adopted() -> None:
    """採用を切り替え、前の記号を返却する（正常系）。"""
    # 準備
    item = {
        "options": [
            {"key": "A", "content": "案 A", "adopted": True},
            {"key": "B", "content": "案 B", "adopted": False},
        ]
    }
    # 実行
    switched, previous = commands.switch_adopted(store.as_item(item, "decision"), "B")
    # 検証
    assert switched.get("options") == [
        {"key": "A", "content": "案 A", "adopted": False},
        {"key": "B", "content": "案 B", "adopted": True},
    ]
    assert previous == "A"
    assert item["options"][0]["adopted"] is True


def test_switch_adopted_when_none_adopted() -> None:
    """採用が無ければ前の記号は None を返却する（正常系）。"""
    # 準備
    item = {
        "options": [
            {"key": "A", "content": "案 A", "adopted": False},
            {"key": "B", "content": "案 B", "adopted": False},
        ]
    }
    # 実行
    switched, previous = commands.switch_adopted(store.as_item(item, "decision"), "A")
    # 検証
    assert switched.get("options") == [
        {"key": "A", "content": "案 A", "adopted": True},
        {"key": "B", "content": "案 B", "adopted": False},
    ]
    assert previous is None


def test_switch_adopted_when_option_missing() -> None:
    """無い記号は切り替えない（異常系）。"""
    # 準備
    item = {
        "options": [
            {"key": "A", "content": "案 A", "adopted": True},
            {"key": "B", "content": "案 B", "adopted": False},
        ]
    }
    # 実行・検証
    with pytest.raises(OptionNotFoundError) as exc_info:
        commands.switch_adopted(store.as_item(item, "decision"), "Z")
    message = str(exc_info.value)
    assert "Z" in message
    assert "A" in message
    assert "B" in message


@pytest.mark.parametrize("status", ["未決定", "要見直し", "保留"])
def test_switch_adopted_when_undecided(status: str) -> None:
    """どの状態からも決定済みにし、推奨のマーカーは残す（正常系）。"""
    # 準備
    item = {
        "id": "D-1",
        "status": status,
        "options": [
            {"key": "A", "content": "案 A"},
            {"key": "B", "content": "案 B", "recommended": True},
        ],
    }
    # 実行
    switched, previous = commands.switch_adopted(store.as_item(item, "decision"), "B")
    # 検証
    assert switched["status"] == "決定済み"
    assert switched.get("options") == [
        {"key": "A", "content": "案 A", "adopted": False},
        {"key": "B", "content": "案 B", "recommended": True, "adopted": True},
    ]
    assert previous is None
    assert item["status"] == status
    assert item["options"][1] == {"key": "B", "content": "案 B", "recommended": True}


def test_run_init(tmp_path: Path, valid_settings: dict[str, Any], scripts_dir: Path) -> None:
    """作ったワークスペースとファイルを返却する（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    plugin_version = (scripts_dir.parents[2] / "version.ini").read_text(encoding="utf-8")
    # 実行
    payload = commands.run_init(root, valid_settings)
    # 検証
    assert payload["workspace"] == str(root)
    files = payload_helpers.entries(payload["files"])
    assert len(files) == 13
    assert "README.md" in files
    version = plugin_version.splitlines()[0]
    steps = len(list((scripts_dir.parent / "migrations" / version).glob("steps.yaml")))
    applied = len(migrator.load_steps(parse_release_version(version))) if steps else 0
    assert (root / RECORD_DIR / "mindstella-version.ini").read_text(
        encoding="utf-8"
    ) == f"{version}\n{applied}\n"


def test_stage_add(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """通し番号と編集した人を付けて追加する（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(make_item("D-1")), 3)
    item = {"title": "問い", "status": "未決定"}
    # 実行
    new_staged, result = commands.stage_add(staged, "decision", item, now=_fixed_now)
    # 検証
    assert result["id"] == "D-2"
    added = new_staged.items["decision"][1]
    assert new_staged.history["D-2"].get("seq") == 4
    assert new_staged.history["D-2"].get("added_seq") == 4
    assert new_staged.history["D-2"].get("updated_by") == "ai"
    assert "seq" not in added
    assert "updated_by" not in added
    assert new_staged.changes["last_seq"] == 4
    assert new_staged.changes["pending"]["added"] == ["D-2"]
    # 引き渡した Staged はそのまま
    assert len(staged.items["decision"]) == 1
    assert staged.changes["last_seq"] == 3
    assert staged.touched == frozenset()


def test_stage_add_when_note_has_body(make_workspace: MakeWorkspace) -> None:
    """メモにも本文を付ける（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "t", "content": "c", "body_markdown": "b"}
    # 実行
    new_staged, _ = commands.stage_add(staged, "note", item, now=_fixed_now)
    # 検証
    assert new_staged.items["note"][0]["id"] == "N-1"
    assert new_staged.items["note"][0].get("body") == "../docs/N-1.mark.md"
    assert new_staged.bodies["../docs/N-1.mark.md"].text == "b"


def test_stage_add_when_doc_has_html_body(make_workspace: MakeWorkspace) -> None:
    """資料の HTML の本文を `../docs/{ID}.html` の書き込みにする（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "t", "kind": "モック", "status": "下書き", "body_html": "<p>a</p>"}
    # 実行
    new_staged, result = commands.stage_add(staged, "doc", item, now=_fixed_now)
    # 検証
    added = new_staged.items["doc"][0]
    assert added["id"] == "A-1"
    assert added.get("body") == "../docs/A-1.html"
    assert "body_html" not in added
    assert new_staged.bodies["../docs/A-1.html"].text == "<p>a</p>"
    assert result["body"] == "docs/A-1.html"


def test_stage_add_skips_removed_id(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """削除した ID を振らない（正常系）。"""
    # 準備
    removed: RemovedItem = {"id": "N-2", "kind": "note", "title": "消したメモ", "seq": 2, "added_seq": 1}
    pending: Pending = {"added": [], "changed": [], "removed": [removed]}
    staged = _make_staged(make_workspace(make_item("N-1")), 2, pending)
    item = {"title": "t", "content": "c"}
    # 実行
    _, result = commands.stage_add(staged, "note", item, now=_fixed_now)
    # 検証
    assert result["id"] == "N-3"


def test_stage_add_when_user_editor(make_workspace: MakeWorkspace) -> None:
    """編集した人を引き渡すと、追加した項目の updated_by にその人を書き込む（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "画面を作る", "status": "未着手"}
    # 実行
    new_staged, _ = commands.stage_add(staged, "task", item, now=_fixed_now, editor="user")
    # 検証
    assert new_staged.items["task"][0]["id"] == "T-1"
    assert new_staged.history["T-1"].get("updated_by") == "user"


def test_stage_add_when_main_false(make_workspace: MakeWorkspace) -> None:
    """main が偽のタグは main を除いて書き込む（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {
        "title": "t",
        "status": "未決定",
        "tags": [{"name": "通知", "main": True}, {"name": "画面", "main": False}],
    }
    # 実行
    new_staged, _ = commands.stage_add(staged, "decision", item, now=_fixed_now)
    # 検証
    added = new_staged.items["decision"][0]
    assert added["id"] == "D-1"
    assert added.get("tags") == [{"name": "通知", "main": True}, {"name": "画面"}]


def test_stage_update_when_limit_zero(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, Any]
) -> None:
    """保持する回数が 0 でも通し番号を進める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "history_limit": 0})
    staged = _make_staged(root, 3)
    # 実行
    new_staged, _ = commands.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
    # 検証
    row = new_staged.history["D-1"]
    assert row.get("seq") == 4
    assert "history" not in row
    assert new_staged.changes["last_seq"] == 4
    assert new_staged.changes["pending"]["changed"] == []


def test_stage_update_sets_editor(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """編集した人を ai にし、変更履歴の回にも書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", updated_by="user"))
    staged = _make_staged(root, 3)
    # 実行
    new_staged, _ = commands.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
    # 検証
    row = new_staged.history["D-1"]
    assert row.get("updated_by") == "ai"
    assert row.get("history", [])[0].get("by") == "ai"
    assert "updated_by" not in row.get("history", [])[0]["before"]


def test_stage_update_when_user_editor(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """編集した人を引き渡すと、項目と変更履歴の回にその人を書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", updated_by="ai"))
    staged = _make_staged(root, 3)
    # 実行
    new_staged, _ = commands.stage_update(
        staged, "D-1", {"answer": "a"}, now=_fixed_now, editor="user"
    )
    # 検証
    row = new_staged.history["D-1"]
    assert row.get("updated_by") == "user"
    assert row.get("history", [])[0].get("by") == "user"


def test_stage_update_when_main_false(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """main が偽のタグは main を除いて置き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", tags=[{"name": "通知", "main": True}]))
    staged = _make_staged(root, 3)
    # 実行
    new_staged, result = commands.stage_update(
        staged, "D-1", {"tags": [{"name": "通知", "main": False}]}, now=_fixed_now
    )
    # 検証
    assert new_staged.items["decision"][0].get("tags") == [{"name": "通知"}]
    assert "tags" in payload_helpers.entries(result["changed"])


def test_stage_update_when_nothing_changed(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """変わったものが無ければ通し番号を進めない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="a", added_seq=1, seq=2))
    staged = _make_staged(root, 3)
    # 実行
    new_staged, result = commands.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
    # 検証
    assert result["changed"] == []
    assert new_staged.changes["last_seq"] == 3
    assert new_staged.history["D-1"].get("seq") == 2


def test_stage_update_when_body_format_changed(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """形式を替えると前の形式の本文を削除する書き込みにし、前の body を変更履歴に追加する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1", body="../docs/A-1.mark.md"), bodies={"A-1.mark.md": "a\nb\n"})
    staged = _make_staged(root, 3)
    # 実行（Markdown から HTML へ）
    to_html, to_html_result = commands.stage_update(
        staged, "A-1", {"body_html": "<p>a</p>\n"}, now=_fixed_now
    )
    # 検証
    html_item = to_html.items["doc"][0]
    assert html_item.get("body") == "../docs/A-1.html"
    assert "../docs/A-1.html" in to_html.bodies
    assert to_html.removed_bodies == ["../docs/A-1.mark.md"]
    assert to_html_result["changed"] == ["body", "body_html"]
    entry = to_html.history["A-1"].get("history", [])[0]
    assert entry["before"]["body"] == "../docs/A-1.mark.md"
    assert history.apply_body_diff("<p>a</p>\n", entry.get("body_diff", [])) == "a\nb\n"
    # 実行（続けて HTML から Markdown へ）
    to_markdown, _ = commands.stage_update(to_html, "A-1", {"body_markdown": "a\n"}, now=_fixed_now)
    # 検証
    assert to_markdown.items["doc"][0].get("body") == "../docs/A-1.mark.md"
    assert to_markdown.removed_bodies == ["../docs/A-1.html"]
    assert "../docs/A-1.html" not in to_markdown.bodies


@pytest.mark.parametrize(
    ("action", "key", "option", "expected"),
    [
        pytest.param(
            "add",
            "C",
            {"content": "案 C"},
            [OPTION_A, OPTION_B, {"key": "C", "content": "案 C"}],
            id="add",
        ),
        pytest.param(
            "update",
            "A",
            {"pros": "x", "cons": None},
            [{"key": "A", "content": "案 A", "pros": "x"}, OPTION_B],
            id="update",
        ),
        pytest.param("remove", "B", None, [OPTION_A], id="remove"),
    ],
)
def test_apply_option_edit(
    make_item: MakeItem,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, Any] | None,
    expected: list[dict[str, Any]],
) -> None:
    """追加する・修正する・削除するで指した案だけが変わる（正常系）。"""
    # 準備
    item = make_item("D-1", options=[OPTION_A, OPTION_B])
    # 実行
    options = commands.apply_option_edit(store.as_item(item, "decision"), action, key, option)
    # 検証
    assert options == expected


@pytest.mark.parametrize(
    ("action", "key", "option", "expected_error_name"),
    [
        pytest.param("add", "B", {"content": "x"}, "OptionExistsError", id="key_exists"),
        pytest.param("update", "Z", {"content": "x"}, "OptionNotFoundError", id="key_not_found"),
        pytest.param("remove", "A", None, "AdoptedOptionError", id="adopted"),
        pytest.param("update", "B", {"adopted": True}, "ArgumentError", id="adopted_in_option"),
    ],
)
def test_apply_option_edit_when_rejected(
    make_item: MakeItem,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, Any] | None,
    expected_error_name: str,
) -> None:
    """記号と採用と引数の誤りを拒む（異常系）。"""
    # 準備
    item = make_item(
        "D-1",
        options=[{"key": "A", "content": "案 A", "adopted": True}, {"key": "B", "content": "案 B"}],
    )
    expected_error = getattr(errors, expected_error_name)
    # 実行・検証
    with pytest.raises(expected_error):
        commands.apply_option_edit(store.as_item(item, "decision"), action, key, option)


@pytest.mark.parametrize(
    ("action", "key", "option", "expected"),
    [
        pytest.param(
            "update",
            "B",
            {"recommended": True},
            [
                {"key": "A", "content": "案 A"},
                {"key": "B", "content": "案 B", "recommended": True},
            ],
            id="move_to_b",
        ),
        pytest.param(
            "update",
            "A",
            {"recommended": False},
            [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
            id="clear",
        ),
        pytest.param(
            "add",
            "C",
            {"content": "案 C", "recommended": True},
            [
                {"key": "A", "content": "案 A"},
                {"key": "B", "content": "案 B"},
                {"key": "C", "content": "案 C", "recommended": True},
            ],
            id="add_recommended",
        ),
    ],
)
def test_apply_option_edit_when_recommended(
    make_item: MakeItem,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, Any],
    expected: list[dict[str, Any]],
) -> None:
    """推奨のマーカーを 1 つに付け替え、除外した案はキーを持たない（正常系）。"""
    # 準備
    item = make_item(
        "D-1",
        options=[
            {"key": "A", "content": "案 A", "recommended": True},
            {"key": "B", "content": "案 B"},
        ],
    )
    # 実行
    options = commands.apply_option_edit(store.as_item(item, "decision"), action, key, option)
    # 検証
    assert options == expected


@pytest.mark.parametrize(
    "status",
    [pytest.param("未決定", id="required"), pytest.param("未整理", id="optional")],
)
def test_apply_option_edit_when_last_option(make_item: MakeItem, status: str) -> None:
    """案を必須にする状態の最後の案は削除せず、必須でない状態では削除できる（異常系）。"""
    # 準備
    item = make_item("D-1", status=status, options=[{"key": "A", "content": "案 A"}])
    # 実行・検証
    if status == "未決定":
        with pytest.raises(errors.LastOptionError, match="D-1") as exc_info:
            commands.apply_option_edit(store.as_item(item, "decision"), "remove", "A", None)
        assert "A" in str(exc_info.value)
        assert "未決定" in str(exc_info.value)
    else:
        assert commands.apply_option_edit(store.as_item(item, "decision"), "remove", "A", None) == []


def test_run_edit_option(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """案を追加して変更履歴と通し番号を付ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[{"key": "A", "content": "案 A"}]))
    # 実行
    payload = commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)
    # 検証
    assert payload == {
        "id": "D-1",
        "file": ".mindstella/decisions.yaml",
        "options": [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        "changed": True,
    }
    row = _read_history(root)["D-1"]
    changes = _read_changes(root)
    assert row["history"][0]["before"] == {"options": [{"key": "A", "content": "案 A"}]}
    assert row["seq"] == changes["last_seq"]
    assert row["history"][0]["seq"] == changes["last_seq"]


def test_run_changes_since_read(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """変更を返却して読み込んだ時点を進める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1", added_seq=3, seq=3),
        raw_files={"changes.yaml": "last_seq: 4\nsets: []\npending:\n  added: []\n  changed: []\n"},
    )
    read_point.save_read_seq(root, 2)
    changes_before = _read_changes(root)
    # 実行
    payload = commands.run_changes_since_read(root)
    # 検証
    assert payload["added"] == [
        {"id": "T-1", "kind": "task", "title": "T-1の題", "updated_by": None}
    ]
    assert payload["until_seq"] == 4
    assert read_point.load_read_seq(root) == 4
    assert _read_changes(root) == changes_before


def test_run_changes_since_read_when_schema_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """ワークスペースにスキーマ違反があっても読み込んだ時点を進める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", status="完了"),
        raw_files={"changes.yaml": "last_seq: 3\nsets: []\npending:\n  added: []\n  changed: []\n"},
    )
    read_point.save_read_seq(root, 2)
    before = snapshot_tree(root)
    # 実行
    commands.run_changes_since_read(root)
    # 検証
    assert read_point.load_read_seq(root) == 3
    after = snapshot_tree(root)
    assert after[".mindstella/decisions.yaml"] == before[".mindstella/decisions.yaml"]


def test_run_adopt(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """切り替えて書き込む（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            status="決定済み",
            options=[
                {"key": "A", "content": "案 A", "adopted": True},
                {"key": "B", "content": "案 B", "adopted": False},
            ],
        )
    )
    # 実行
    payload = commands.run_adopt(root, "D-1", "B", now=_fixed_now)
    # 検証
    assert payload == {
        "id": "D-1",
        "adopted": "B",
        "previous": "A",
        "status": "決定済み",
        "previous_status": "決定済み",
        "user_choice": None,
    }
    options = _read_items(root, "decisions.yaml")[0]["options"]
    assert options[0]["adopted"] is False
    assert options[1]["adopted"] is True
    assert _read_history(root)["D-1"]["updated_by"] == "ai"


def test_run_adopt_when_not_decision(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """検討事項でない ID は切り替えない（異常系）。"""
    # 準備
    root = make_workspace(make_item("T-1"))
    # 実行・検証
    with pytest.raises(ItemNotFoundError, match="T-1"):
        commands.run_adopt(root, "T-1", "A", now=_fixed_now)


def test_run_adopt_when_undecided(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """未決定の検討事項を採用で決定済みにし、前の状態を変更履歴に追加する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=[{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}],
        )
    )
    # 実行
    payload = commands.run_adopt(root, "D-1", "B", now=_fixed_now)
    # 検証
    assert payload == {
        "id": "D-1",
        "adopted": "B",
        "previous": None,
        "status": "決定済み",
        "previous_status": "未決定",
        "user_choice": None,
    }
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["status"] == "決定済み"
    before = _read_history(root)["D-1"]["history"][0]["before"]
    assert before["status"] == "未決定"
    assert before["options"] == [
        {"key": "A", "content": "案 A"},
        {"key": "B", "content": "案 B"},
    ]


def test_run_commit(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """まだまとめていない変更をまとめる（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    # 実行
    payload = commands.run_commit(root, "  足す ", now=_fixed_now)
    # 検証
    assert payload == {
        "id": "V-1",
        "at": FIXED_NOW,
        "summary": "足す",
        "added": ["D-1"],
        "changed": [],
        "removed": [],
        "published": [],
    }
    assert _read_changes(root)["pending"] == {"added": [], "changed": []}


def test_run_commit_when_summary_blank(make_workspace: MakeWorkspace) -> None:
    """空白だけの説明は引数の誤り（異常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証
    with pytest.raises(ArgumentError, match="summary") as exc_info:
        commands.run_commit(root, "   ", now=_fixed_now)
    assert exc_info.value.argument == "summary"


def test_run_pending_when_empty(make_workspace: MakeWorkspace) -> None:
    """まとまりのファイルが無ければ空を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    payload = commands.run_pending(root)
    # 検証
    assert payload == {"added": [], "changed": [], "removed": []}
    assert not (root / RECORD_DIR / "changes.yaml").exists()


def test_run_check(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """問題が無ければ ok（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload == {"ok": True, "problems": [], "warnings": []}


def test_run_check_when_problems(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """問題があれば ok が偽（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", related=[{"to": "D-9", "type": "depends_on"}]))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    assert len(payload_helpers.entries(payload["problems"])) == 1


def test_run_check_when_legacy_format(make_legacy_workspace: MakeLegacyWorkspace) -> None:
    """前のバージョンの形式の問題に開き直しを案内する（正常系）。"""
    # 準備
    root = make_legacy_workspace(legacy_docs={"A-1": True})
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    details = [
        str(problem["detail"])
        for problem in payload_helpers.rows(payload["problems"])
        if problem["id"] == "A-1"
    ]
    assert details != []
    assert all(
        detail.endswith("（起動スクリプトでワークスペースを開き直すと今の形式に移せます）") for detail in details
    )


def test_run_check_when_decision_state(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """案と状態の合わない検討事項に開き直しを案内する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[]))
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    problem = next(
        row for row in payload_helpers.rows(payload["problems"]) if row["kind"] == "decision_state"
    )
    assert problem["file"] == ".mindstella/decisions.yaml"
    assert problem["key"] == "items[0].options"
    assert "開き直す" in str(problem["detail"])


def _patch_export_offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """配る書き出しを、通信せず小さな書き出し用のビルドと取る中身を差し込んだものに差し替える。"""
    # 差し替える前の本物を記録する
    real_export = builder.export_preview
    scripts = [("marked", b"/* marked */")]
    preview_dir = tmp_path / "preview"
    # mdmark のライセンスはプレビューのフォルダのファイルから読み込み、グループ化した依存のライセンスは取る
    write_export_preview_dir(preview_dir, scripts)
    responses = make_responses(scripts, mdmark=(b"/* mdmark */", b".mdmark{}"))
    responses[mdmark_url("THIRD_PARTY_LICENSES.txt")] = "束ねた本文".encode()
    fetch, _calls = make_fetch(responses)

    def _export_offline(workspace: Any, **kwargs: Any) -> Path:
        """プレビューのフォルダと取る関数だけを差し替えて、本物の書き出しを呼ぶ。"""
        options = {key: value for key, value in kwargs.items() if key not in ("preview_dir", "fetch")}
        return real_export(workspace, **options, preview_dir=preview_dir, fetch=fetch)

    # 書き出しのモジュールの関数と、ツールの処理が名前で取り込んだ関数の両方を差し替える
    monkeypatch.setattr(builder, "export_preview", _export_offline)
    monkeypatch.setattr(commands, "export_preview", _export_offline, raising=False)


def test_run_export(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """配る書き出しを書き込んでそのパスを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    out = tmp_path / "配る.html"
    _patch_export_offline(monkeypatch, tmp_path)
    # 実行
    payload = commands.run_export(root, out, now=_fixed_now)
    # 検証
    assert payload == {"path": str(out)}
    assert out.exists()


def test_run_export_when_out_invalid(tmp_path: Path) -> None:
    """.html で終わらない out はワークスペースを読み込む前に弾く（異常系）。"""
    # 準備
    root = tmp_path / "空のフォルダ"
    root.mkdir()
    # 実行・検証
    with pytest.raises(ArgumentError, match="out"):
        commands.run_export(root, root / "配る.txt", now=_fixed_now)


def test_run_preview_url(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """台帳の結果を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    previews = _FakeRegistry()
    # 実行
    payload = commands.run_preview_url(root, previews=previews)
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
    tmp_path: Path, files: dict[str, str], expects_hint: bool
) -> None:
    """ワークスペースでなければ配信を起動しない（異常系）。"""
    # 準備
    for file_name, text in files.items():
        (tmp_path / file_name).write_text(text, encoding="utf-8")
    previews = _FakeRegistry()
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError) as exc_info:
        commands.run_preview_url(tmp_path, previews=previews)
    assert (store.UPGRADE_HINT.replace("{root}", str(tmp_path)) in exc_info.value.lines) is expects_hint
    assert previews.started == []


def test_run_preview_url_when_started(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """起動したときだけ README に URL を書き込む（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _SequenceRegistry((url, True), (url, False))
    # 実行（1 回目は起動する。README を削除してから、立っている配信を引くだけの 2 回目を呼ぶ）
    commands.run_preview_url(root, previews=previews)
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    (root / "README.md").unlink()
    commands.run_preview_url(root, previews=previews)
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
        payload = commands.run_preview_url(root, previews=previews)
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
    first = commands.run_preview_url(root, previews=previews, diff="V-1")
    written_after_first = (root / "README.md").read_text(encoding="utf-8")
    second = commands.run_preview_url(root, previews=previews, diff="V-1")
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
        commands.run_preview_url(root, previews=previews, diff="V-99")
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
        commands.run_preview_url(root, previews=previews, diff="V-1")
    assert exc_info.value.lines[0].startswith("changes.yaml: ")
    assert previews.started == []


def test_run_readme(make_workspace: MakeWorkspace) -> None:
    """配っていなければ URL なしで書き込む（正常系）。"""
    # 準備
    root = make_workspace()
    previews = _UrlRegistry(None)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload == {"path": str(root / "README.md"), "written": True, "preview_url": None}
    text = (root / "README.md").read_text(encoding="utf-8")
    assert readme.PREVIEW_HINT in text


def test_run_readme_when_serving(make_workspace: MakeWorkspace) -> None:
    """配っていればその URL を書き込む（正常系）。"""
    # 準備
    root = make_workspace()
    url = "http://127.0.0.1:1/w/mindstella-x-1/"
    previews = _UrlRegistry(url)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload["preview_url"] == url
    assert url in (root / "README.md").read_text(encoding="utf-8")


def test_run_readme_when_user_file(make_workspace: MakeWorkspace) -> None:
    """利用者の README は書き込まず written を偽にする（正常系）。"""
    # 準備
    root = make_workspace()
    (root / "README.md").write_text("# 家計簿アプリの話し合い\n", encoding="utf-8")
    before = (root / "README.md").read_bytes()
    previews = _UrlRegistry(None)
    # 実行
    payload = commands.run_readme(root, previews=previews)
    # 検証
    assert payload["written"] is False
    assert (root / "README.md").read_bytes() == before


def test_run_readme_when_not_workspace(tmp_path: Path) -> None:
    """ワークスペースでなければ書き込まない（異常系）。"""
    # 準備
    previews = _UrlRegistry(None)
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError):
        commands.run_readme(tmp_path, previews=previews)
    assert not (tmp_path / "README.md").exists()


def test_run_threads(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """取り込み待ちのスレッドをキーだけで返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", title="最初の問い"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), target="D-1"),
        make_thread("TH-2", make_post("TH-2-1", taken="2026-10-12T00:00:00+00:00")),
    )
    # 実行
    payload = commands.run_threads(root, None, None, False, True)
    # 検証
    rows = payload_helpers.rows(payload["items"])
    assert [(row["id"], row["target"], row["target_title"], row["awaiting"]) for row in rows] == [
        ("TH-1", "D-1", "最初の問い", 1)
    ]
    assert "body" not in rows[0]


def test_run_threads_when_invalid_status(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """決定した値でない status は引数の誤り（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行・検証
    with pytest.raises(ArgumentError) as exc_info:
        commands.run_threads(root, "done", None, False, False)
    assert exc_info.value.argument == "status"


def test_run_thread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """未読を返却して既読にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1", read=True), make_post("TH-1-2", read=False)),
    )
    calls: list[int] = []
    # 実行
    payload = commands.run_thread(root, "TH-1", True, lock=_counting_lock(calls))
    # 検証
    assert [(post["id"], post["read"]) for post in payload_helpers.rows(payload["posts"])] == [
        ("TH-1-2", False)
    ]
    assert len(calls) == 1
    second = _read_threads(root)[0]["posts"][1]
    assert (second["read"], second["taken"]) == (True, None)


@pytest.mark.parametrize(
    ("unread_only", "expected_post_ids"),
    [
        pytest.param(True, [], id="unread_only"),
        pytest.param(False, ["TH-1-1"], id="all"),
    ],
)
def test_run_thread_when_nothing_unread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    unread_only: bool,
    expected_post_ids: list[str],
) -> None:
    """未読が無ければ鍵を取らず書き込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True)))
    path = root / RECORD_DIR / "threads.yaml"
    os.utime(path, (OLD_MTIME_SEC, OLD_MTIME_SEC))
    mtime_before = path.stat().st_mtime_ns
    calls: list[int] = []
    # 実行
    payload = commands.run_thread(root, "TH-1", unread_only, lock=_counting_lock(calls))
    # 検証
    assert [post["id"] for post in payload_helpers.rows(payload["posts"])] == expected_post_ids
    assert calls == []
    assert path.stat().st_mtime_ns == mtime_before


def test_run_set_thread_status(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """書き手を AI にして記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken="2026-10-12T01:00:00+00:00"),
            make_post("TH-1-2", author="ai", seen=True),
        ),
    )
    # 実行
    payload = commands.run_set_thread_status(root, "TH-1", "closed", "了解を受けた", now=_thread_now)
    # 検証
    assert payload == {"id": "TH-1", "status": "closed", "changed": True, "published": False}
    assert _read_threads(root)[0]["events"][-1]["author"] == "ai"


def _concurrent_once(
    real: Callable[..., Any], root: Path, item: dict[str, Any]
) -> Callable[..., Any]:
    """1 回目だけ decisions.yaml を item で書き換えて ConcurrentWriteError を送信し、2 回目からは本物を呼ぶ関数を返却する。"""
    calls: list[int] = []

    def _save(*args: Any, **kwargs: Any) -> Any:
        """呼ばれた回数で、書き換えて送信するか本物へ引き渡すかを分ける。"""
        calls.append(1)
        # 1 回目: project-index が間に書き込んだ構造にする
        if len(calls) == 1:
            write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [item]})
            raise errors.ConcurrentWriteError("decisions.yaml")
        return real(*args, **kwargs)

    return _save


def _always_concurrent(*args: Any, **kwargs: Any) -> None:
    """いつも ConcurrentWriteError を送信する。"""
    raise errors.ConcurrentWriteError("decisions.yaml")


def test_run_adopt_when_concurrent_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再読み込みして当て直す（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(
        commands,
        "save_change",
        _concurrent_once(
            commands.save_change, root, make_item("D-1", options=options, answer="ほかで書いた答え")
        ),
    )
    # 実行
    commands.run_adopt(root, "D-1", "B", now=_fixed_now)
    # 検証
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["answer"] == "ほかで書いた答え"
    assert saved["options"][1]["adopted"] is True


def test_run_adopt_when_concurrent_write_twice(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 回目も書き換えられていれば送信する（異常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(commands, "save_change", _always_concurrent)
    # 実行・検証
    with pytest.raises(errors.ConcurrentWriteError, match=r"decisions\.yaml"):
        commands.run_adopt(root, "D-1", "B", now=_fixed_now)


def test_run_edit_option_when_concurrent_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再読み込みして当て直す（正常系）。"""
    # 準備
    options = [{"key": "A", "content": "案 A"}]
    root = make_workspace(make_item("D-1", options=options))
    monkeypatch.setattr(
        commands,
        "save_batch",
        _concurrent_once(
            commands.save_batch, root, make_item("D-1", options=options, answer="ほかで書いた答え")
        ),
    )
    # 実行
    commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)
    # 検証
    saved = _read_items(root, "decisions.yaml")[0]
    assert saved["answer"] == "ほかで書いた答え"
    assert saved["options"] == [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


def test_run_edit_option_when_concurrent_write_twice(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """2 回目も書き換えられていれば送信する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=[{"key": "A", "content": "案 A"}]))
    monkeypatch.setattr(commands, "save_batch", _always_concurrent)
    # 実行・検証
    with pytest.raises(errors.ConcurrentWriteError, match=r"decisions\.yaml"):
        commands.run_edit_option(root, "D-1", "add", "B", {"content": "案 B"}, now=_fixed_now)


def test_run_commit_when_external_pending(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """外部の変更を先にまとめ、自分のまとまりは作らない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": "last_seq: 2\nsets: []\npending: {added: [], changed: [D-1], by: external}\n"
        },
    )
    # 実行
    payload = commands.run_commit(root, "a", now=_fixed_now)
    # 検証
    assert payload["id"] is None
    changes = _read_changes(root)
    assert changes["sets"][0]["by"] == "external"
    assert changes["sets"][0]["summary"] == "ほかのセッションの書き込み"
    assert changes["sets"][0]["changed"] == ["D-1"]
    assert changes["pending"] == {"added": [], "changed": []}


def test_run_next_id(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類の連番の最大の次から振る（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("D-2"))
    # 実行
    payload = commands.run_next_id(root, "decision", count=2)
    # 検証
    assert payload == {"ids": ["D-3", "D-4"]}


def test_run_next_id_when_kind_unknown(make_workspace: MakeWorkspace) -> None:
    """決めた種類でなければ振らない（異常系）。"""
    # 準備
    root = make_workspace()
    # 実行・検証
    with pytest.raises(ArgumentError, match="kind") as exc_info:
        commands.run_next_id(root, "thread")
    assert exc_info.value.argument == "kind"


@pytest.mark.parametrize(
    "tasks",
    [
        pytest.param(
            [
                {"status": "保留", "reason": "利用者が素材を置いたら"},
                {"status": "完了"},
                {"status": "中止", "reason": "やめた"},
            ],
            id="settled",
        ),
        pytest.param(None, id="no_tasks_file"),
        pytest.param([], id="no_tasks"),
    ],
)
def test_check_hand_back(
    make_workspace: MakeWorkspace, make_item: MakeItem, tasks: list[dict[str, Any]] | None
) -> None:
    """保留・完了・中止だけなら送出しない（正常系）。"""
    # 準備
    if tasks is None:
        root = make_workspace()
    elif tasks:
        root = make_workspace(*(make_item(f"T-{n}", **task) for n, task in enumerate(tasks, start=1)))
    else:
        root = make_workspace(raw_files={"tasks.yaml": "items: []\n"})
    # 実行・検証（例外を送出しない）
    commands.check_hand_back(root)


def test_check_hand_back_when_open_tasks(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """未着手・進行中のタスクを ID の番号の順に並べて拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-10", status="進行中"),
        make_item("T-2"),
        make_item("T-3", status="保留", reason="利用者が素材を置いたら"),
        make_item("T-4", status="完了"),
    )
    # 実行・検証
    with pytest.raises(errors.OpenTasksRemainError) as exc_info:
        commands.check_hand_back(root)
    assert exc_info.value.lines == ["T-2: 未着手: T-2の題", "T-10: 進行中: T-10の題"]


@pytest.mark.parametrize(
    "tasks_yaml",
    [
        pytest.param("items: [\n", id="not_yaml"),
        pytest.param(
            "items:\n  - id: T-1\n    title: T-1の題\n    kind: 作業\n    status: 済み\n", id="schema_mismatch"
        ),
    ],
)
def test_check_hand_back_when_tasks_invalid(make_workspace: MakeWorkspace, tasks_yaml: str) -> None:
    """読み込めない・スキーマに合わない tasks.yaml はスキーマの誤り（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"tasks.yaml": tasks_yaml})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.check_hand_back(root)
    assert exc_info.value.lines
    assert exc_info.value.lines[0].startswith("tasks.yaml: ")


def test_run_commit_when_hand_back_open_tasks(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """手番を返却する commit は、未着手のタスクが残っていれば外部の変更もまとめずに拒む（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("T-1"),
        raw_files={
            "changes.yaml": "last_seq: 2\nsets: []\npending: {added: [], changed: [T-1], by: external}\n"
        },
    )
    before = (root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8")
    # 実行・検証
    with pytest.raises(errors.OpenTasksRemainError):
        commands.run_commit(root, "a", now=_fixed_now, hand_back=True)
    assert (root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8") == before


def test_run_commit_when_hand_back_summary_blank(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """説明が空白だけなら、未着手のタスクがあっても引数の誤り（異常系）。"""
    # 準備
    root = make_workspace(make_item("T-1"))
    # 実行・検証
    with pytest.raises(ArgumentError, match="summary") as exc_info:
        commands.run_commit(root, "   ", now=_fixed_now, hand_back=True)
    assert exc_info.value.argument == "summary"


def test_run_commit_when_hand_back_no_workspace(tmp_path: Path) -> None:
    """ワークスペースが無ければ、tasks.yaml が壊れていてもワークスペースが無い誤り（異常系）。"""
    # 準備
    root = tmp_path / "workspace"
    (root / RECORD_DIR).mkdir(parents=True)
    (root / RECORD_DIR / "tasks.yaml").write_text("items: [\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(WorkspaceNotFoundError):
        commands.run_commit(root, "a", now=_fixed_now, hand_back=True)


# ===== 利用者の選択 =====

# 案 A・B を持つ検討事項の案（採用していない）
CHOICE_OPTIONS = [{"key": "A", "content": "案 A"}, {"key": "B", "content": "案 B"}]


@pytest.mark.parametrize(
    "chosen",
    [pytest.param("B", id="same_as_adopted"), pytest.param("A", id="different_from_adopted")],
)
def test_switch_adopted_when_user_choice(chosen: str) -> None:
    """利用者の選択を持つ検討事項は、選んだ案と採用した案が違っても選択を削除する（正常系）。"""
    # 準備
    item = {
        "status": "未決定",
        "options": [dict(option) for option in CHOICE_OPTIONS],
        "user_choice": {"key": chosen, "at": DEFAULT_TIMESTAMP},
    }
    # 実行
    switched, _previous = commands.switch_adopted(store.as_item(item, "decision"), "B")
    # 検証
    assert "user_choice" not in switched
    assert [option["key"] for option in switched.get("options", []) if option.get("adopted")] == ["B"]
    assert item["user_choice"] == {"key": chosen, "at": DEFAULT_TIMESTAMP}


def test_run_adopt_when_user_choice(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択を片付けて返却し、削除する前の選択を変更履歴に残す（正常系）。"""
    # 準備
    chosen = {"key": "B", "at": DEFAULT_TIMESTAMP}
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS, user_choice=chosen))
    # 実行
    payload = commands.run_adopt(root, "D-1", "B", now=_fixed_now)
    # 検証
    assert payload["user_choice"] == chosen
    decision = _read_items(root, "decisions.yaml")[0]
    assert "user_choice" not in decision
    assert decision["status"] == "決定済み"
    assert _read_history(root)["D-1"]["history"][-1]["before"]["user_choice"] == chosen


def test_run_adopt_when_no_user_choice(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択を持たなければ結果の user_choice は None（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    # 実行
    payload = commands.run_adopt(root, "D-1", "A", now=_fixed_now)
    # 検証
    assert "user_choice" in payload
    assert payload["user_choice"] is None


@pytest.mark.parametrize(
    ("removed", "expected_keys", "expected_choice"),
    [
        pytest.param("B", ["A", "C"], None, id="chosen_option"),
        pytest.param("C", ["A", "B"], "B", id="other_option"),
    ],
)
def test_run_edit_option_when_user_chosen_option_removed(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    removed: str,
    expected_keys: list[str],
    expected_choice: str | None,
) -> None:
    """利用者が選んだ案を削除すると利用者の選択も削除し、ほかの案の削除では残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=[*CHOICE_OPTIONS, {"key": "C", "content": "案 C"}],
            user_choice={"key": "B", "at": DEFAULT_TIMESTAMP},
        )
    )
    # 実行
    commands.run_edit_option(root, "D-1", "remove", removed, None, now=_fixed_now)
    # 検証
    decision = _read_items(root, "decisions.yaml")[0]
    assert [option["key"] for option in decision["options"]] == expected_keys
    assert decision.get("user_choice", {}).get("key") == expected_choice
    assert ("user_choice" in decision) == (expected_choice is not None)
    assert decision["status"] == "未決定"


def test_run_user_choices(
    make_workspace: MakeWorkspace, make_item: MakeItem, snapshot_tree: SnapshotTree
) -> None:
    """利用者の選択を持つ検討事項だけを送信した日時の古い順に返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item(
            "D-1",
            options=CHOICE_OPTIONS,
            user_choice={"key": "B", "at": "2026-10-01T10:00:00+00:00"},
        ),
        make_item(
            "D-2",
            options=CHOICE_OPTIONS,
            user_choice={"key": "A", "at": "2026-10-01T09:00:00+00:00"},
        ),
        make_item("D-3", options=CHOICE_OPTIONS),
    )
    write_yaml(
        root / RECORD_DIR / "comments.yaml",
        {
            "seq": 1,
            "items": [
                {"id": "C-1", "target": "D-3", "choice": {"key": "A"}, "created": DEFAULT_TIMESTAMP}
            ],
        },
    )
    before = snapshot_tree(root)
    # 実行
    payload = commands.run_user_choices(root)
    # 検証
    items = payload_helpers.rows(payload["items"])
    assert [item["id"] for item in items] == ["D-2", "D-1"]
    assert (items[0]["key"], items[0]["content"], "note" in items[0]) == ("A", "案 A", False)
    assert (items[1]["key"], items[1]["content"], "note" in items[1]) == ("B", "案 B", False)
    assert items[1]["at"] == "2026-10-01T10:00:00+00:00"
    assert snapshot_tree(root) == before


def test_run_user_choices_when_none(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択が無ければ空（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", options=CHOICE_OPTIONS))
    # 実行
    payload = commands.run_user_choices(root)
    # 検証
    assert payload == {"items": []}


def test_run_user_choices_when_rule_mismatch(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """利用者の選択が案に無い記号を指すと返却しない（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", options=CHOICE_OPTIONS, user_choice={"key": "Z", "at": "2026-10-01T10:00:00+00:00"})
    )
    # 実行
    with pytest.raises(SchemaMismatchError) as exc_info:
        commands.run_user_choices(root)
    # 検証
    assert exc_info.value.lines[0].startswith("decisions.yaml: items[0].user_choice:")


def test_run_commit_when_publish(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめた書き換えと一緒に、公開していない AI の書き込みと状態の記録を公開する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "changes.yaml": (
                "last_seq: 2\n"
                "sets:\n"
                "  - {id: V-1, at: '2026-10-12T00:00:00+00:00', summary: D-1 を足す,"
                " until_seq: 1, added: [D-1], changed: []}\n"
                "pending: {added: [], changed: [D-1]}\n"
            )
        },
    )
    write_threads(
        root,
        make_thread(
            "TH-1",
            make_post("TH-1-1", read=True, taken=DEFAULT_TIMESTAMP),
            make_post("TH-1-2", author="ai", body="[変更](#diff=next)", published=False),
            status="closed",
            events=[
                {
                    "kind": "closed",
                    "author": "ai",
                    "reason": None,
                    "created": DEFAULT_TIMESTAMP,
                    "published": False,
                }
            ],
        ),
    )
    # 実行
    payload = commands.run_commit(root, "D-1 を修正し、TH-1 に返信する", now=_fixed_now)
    # 検証
    assert (payload["id"], payload["changed"], payload["published"]) == ("V-2", ["D-1"], ["TH-1"])
    thread = _read_threads(root)[0]
    assert "published" not in thread["posts"][1]
    assert "published" not in thread["events"][0]
    assert thread["posts"][1]["body"] == "[変更](#diff=V-2)"


def test_run_commit_when_publish_only(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """まとめる書き換えが無くても公開だけをする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: []}\n"},
    )
    write_threads(
        root,
        make_thread("TH-1", published_values={"summary": "案の相談", "tags": []}),
        make_thread(
            "TH-2", make_post("TH-2-1", author="ai", body="[変更](#diff=next)"), published=False
        ),
    )
    changes_before = (root / RECORD_DIR / "changes.yaml").read_bytes()
    # 実行
    payload = commands.run_commit(root, "返信を公開する", now=_fixed_now)
    # 検証
    assert (payload["id"], payload["published"]) == (None, ["TH-1", "TH-2"])
    assert (root / RECORD_DIR / "changes.yaml").read_bytes() == changes_before
    assert _read_threads(root)[1]["posts"][0]["body"] == "[変更](#diff=next)"


def test_run_commit_when_publish_fails(
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """公開を書けなければ、まとまりを書いた後に書き込みの失敗にする（異常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={"changes.yaml": "last_seq: 1\nsets: []\npending: {added: [D-1], changed: []}\n"},
    )
    write_threads(
        root,
        make_thread("TH-1", make_post("TH-1-1"), make_post("TH-1-2", author="ai", published=False)),
    )
    monkeypatch.setattr(os, "replace", failing_replace("threads.yaml"))
    # 実行・検証
    with pytest.raises(errors.WriteFailedError):
        commands.run_commit(root, "足す", now=_fixed_now)
    assert _read_changes(root)["sets"][0]["added"] == ["D-1"]
    assert _read_threads(root)[0]["posts"][1]["published"] is False


def _external_doc(make_item: MakeItem, item_id: str) -> dict[str, Any]:
    """`body` を持たず、ext の develop の docs/a.md を指す外部の資料の行を作る。"""
    item = make_item(item_id, external={"source": "ext", "ref": "develop", "path": "docs/a.md"})
    del item["body"]
    return item


def test_run_check_with_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の資料の問題と警告を含める（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"))
    problem = store.Problem(
        kind="missing_external",
        file=".mindstella/docs.yaml",
        id="A-1",
        key="items[0].external",
        detail="doc: docs/a.md",
    )
    warning = {
        "kind": "uncommittable_external",
        "file": ".mindstella/docs.yaml",
        "key": "items[0].external",
        "detail": "BranchNotAllowedError: 直コミットを許可していないブランチです",
    }
    called: list[list[str]] = []

    def _check_external(items: list[dict[str, Any]], *, port: int, cwd: Path) -> tuple[list[store.Problem], list[dict[str, str]]]:
        """点検した資料の ID を記録して、問題 1 件と警告 1 件を返却する。"""
        called.append([item["id"] for item in items])
        return [problem], [warning]

    monkeypatch.setattr(commands, "check_external", _check_external)
    # 実行
    payload = commands.run_check(root)
    # 検証
    assert payload["ok"] is False
    problems = payload_helpers.rows(payload["problems"])
    assert {"kind": "missing_external", "key": "items[0].external"}.items() <= problems[0].items()
    assert warning in payload_helpers.entries(payload["warnings"])
    assert called == [["A-1"]]


@pytest.mark.parametrize(
    ("thread_target", "expected_target_external", "expected_calls"),
    [
        pytest.param("A-1", {"source": "ext", "ref": "develop", "path": "docs/a.md", "doc_id": "D1"}, 1, id="external"),
        pytest.param("A-2", None, 0, id="workspace_doc"),
    ],
)
def test_run_thread_with_external_target(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    monkeypatch: pytest.MonkeyPatch,
    thread_target: str,
    expected_target_external: dict[str, Any] | None,
    expected_calls: int,
) -> None:
    """外部の資料へのスレッドに target_external を付ける（正常系）。"""
    # 準備
    root = make_workspace(_external_doc(make_item, "A-1"), make_item("A-2"))
    write_threads(root, make_thread("TH-1", make_post("TH-1-1", read=True), target=thread_target))
    calls: list[Any] = []

    def _external_target(ref: Any, *, port: int, cwd: Path) -> dict[str, Any]:
        """呼ばれた外部の文書の指定を記録して、決めた値を返却する。"""
        calls.append(ref)
        return {"source": ref.source, "ref": ref.ref, "path": ref.path, "doc_id": "D1"}

    monkeypatch.setattr(commands, "external_target", _external_target)
    # 実行
    payload = commands.run_thread(root, "TH-1", False, lock=_counting_lock([]))
    # 検証
    assert payload["target_external"] == expected_target_external
    assert len(calls) == expected_calls

