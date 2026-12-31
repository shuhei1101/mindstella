"""staging.py（書き込む前の項目の追加・更新・案の書き換えと変更履歴の積み上げ）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

import pytest
from mindstella.features.history import history
from mindstella.features.records import staging
from mindstella.shared.errors import OptionNotFoundError, SchemaMismatchError

import payload_helpers
from mindstella.shared import errors, store

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.history.history import Changes, ItemHistory, Pending, RemovedItem
    from mindstella.shared.kinds import Kind

    from fixture_types import MakeItem, MakeWorkspace

# now の代わりに返却する日時
FIXED_NOW = "2026-10-02T08:00:00+00:00"

# 既定の日時
DEFAULT_TIMESTAMP = "2026-10-01T00:00:00+00:00"

# 検討事項の案
OPTION_A = {"key": "A", "content": "案 A", "pros": "p", "cons": "c"}
OPTION_B = {"key": "B", "content": "案 B"}


def _fixed_now() -> str:
    """固定の日時を返却する。"""
    return FIXED_NOW


def _make_staged(
    root: Path, last_seq: int, pending: Pending | None = None
) -> staging.Staged:
    """ワークスペースを読み込み、last_seq の記録を持つ、まだ何も適用していない Staged を作る。"""
    workspace = store.load_workspace(root)
    return staging.Staged(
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



@pytest.mark.parametrize(
    ("kind", "data"),
    [
        pytest.param("decisions", {"title": "t", "body_markdown": "b"}, id="decision"),
        pytest.param("tasks", {"title": "t", "body_markdown": "b"}, id="task"),
        pytest.param("notes", {"content": "c", "body_markdown": "b"}, id="note"),
        pytest.param("docs", {"title": "t", "body_html": "<p>a</p>"}, id="doc_html_body"),
    ],
)
def test_validate_input_keys(kind: Kind, data: dict[str, object]) -> None:
    """引き渡せるキーだけなら何もしない（正常系）。"""
    # 実行
    result = staging.validate_input_keys(kind, data, index=0)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "key", ["id", "created", "updated", "updated_by", "body", "history", "history_dropped_seq"]
)
def test_validate_input_keys_when_reserved(key: str) -> None:
    """ツールが付けるキーを弾く（異常系）。"""
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        staging.validate_input_keys("decisions", {key: "x"}, index=0)
    assert key in exc_info.value.lines[0]


@pytest.mark.parametrize(
    ("kind", "data", "index", "expected_line"),
    [
        pytest.param(
            "tasks",
            {"title": "t", "body_html": "<p>a</p>"},
            0,
            "tasks.yaml: items[0].body_html: 資料だけが HTML の本文を持てる",
            id="not_doc",
        ),
        pytest.param(
            "docs",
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
        staging.validate_input_keys(kind, data, index=index)
    assert exc_info.value.lines == [expected_line]


def test_merge_changes() -> None:
    """置き換え・削除する・同じ値を見分ける（正常系）。"""
    # 準備
    item = {"id": "D-1", "status": "未決定", "reason": "r", "lead": "l"}
    changes = {"status": "決定済み", "reason": None, "lead": "l", "answer": "a"}
    # 実行
    merged, changed = staging.merge_changes(store.as_item(item), changes)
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
    switched, previous = staging.switch_adopted(store.as_item(item, "decisions"), "B")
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
    switched, previous = staging.switch_adopted(store.as_item(item, "decisions"), "A")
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
        staging.switch_adopted(store.as_item(item, "decisions"), "Z")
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
    switched, previous = staging.switch_adopted(store.as_item(item, "decisions"), "B")
    # 検証
    assert switched["status"] == "決定済み"
    assert switched.get("options") == [
        {"key": "A", "content": "案 A", "adopted": False},
        {"key": "B", "content": "案 B", "recommended": True, "adopted": True},
    ]
    assert previous is None
    assert item["status"] == status
    assert item["options"][1] == {"key": "B", "content": "案 B", "recommended": True}



def test_stage_add(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """通し番号と編集した人を付けて追加する（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(make_item("D-1")), 3)
    item = {"title": "問い", "status": "未決定"}
    # 実行
    new_staged, result = staging.stage_add(staged, "decisions", item, now=_fixed_now)
    # 検証
    assert result["id"] == "D-2"
    added = new_staged.items["decisions"][1]
    assert new_staged.history["D-2"].get("seq") == 4
    assert new_staged.history["D-2"].get("added_seq") == 4
    assert new_staged.history["D-2"].get("updated_by") == "ai"
    assert "seq" not in added
    assert "updated_by" not in added
    assert new_staged.changes["last_seq"] == 4
    assert new_staged.changes["pending"]["added"] == ["D-2"]
    # 引き渡した Staged はそのまま
    assert len(staged.items["decisions"]) == 1
    assert staged.changes["last_seq"] == 3
    assert staged.touched == frozenset()


def test_stage_add_when_note_has_body(make_workspace: MakeWorkspace) -> None:
    """メモにも本文を付ける（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "t", "content": "c", "body_markdown": "b"}
    # 実行
    new_staged, _ = staging.stage_add(staged, "notes", item, now=_fixed_now)
    # 検証
    assert new_staged.items["notes"][0]["id"] == "N-1"
    assert new_staged.items["notes"][0].get("body") == "../docs/N-1.mark.md"
    assert new_staged.bodies["../docs/N-1.mark.md"].text == "b"


def test_stage_add_when_doc_has_html_body(make_workspace: MakeWorkspace) -> None:
    """資料の HTML の本文を `../docs/{ID}.html` の書き込みにする（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "t", "kind": "モック", "status": "下書き", "body_html": "<p>a</p>"}
    # 実行
    new_staged, result = staging.stage_add(staged, "docs", item, now=_fixed_now)
    # 検証
    added = new_staged.items["docs"][0]
    assert added["id"] == "A-1"
    assert added.get("body") == "../docs/A-1.html"
    assert "body_html" not in added
    assert new_staged.bodies["../docs/A-1.html"].text == "<p>a</p>"
    assert result["body"] == "docs/A-1.html"


def test_stage_add_skips_removed_id(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """削除した ID を振らない（正常系）。"""
    # 準備
    removed: RemovedItem = {"id": "N-2", "kind": "notes", "title": "消したメモ", "seq": 2, "added_seq": 1}
    pending: Pending = {"added": [], "changed": [], "removed": [removed]}
    staged = _make_staged(make_workspace(make_item("N-1")), 2, pending)
    item = {"title": "t", "content": "c"}
    # 実行
    _, result = staging.stage_add(staged, "notes", item, now=_fixed_now)
    # 検証
    assert result["id"] == "N-3"


def test_stage_add_when_user_editor(make_workspace: MakeWorkspace) -> None:
    """編集した人を引き渡すと、追加した項目の updated_by にその人を書き込む（正常系）。"""
    # 準備
    staged = _make_staged(make_workspace(), 0)
    item = {"title": "画面を作る", "status": "未着手"}
    # 実行
    new_staged, _ = staging.stage_add(staged, "tasks", item, now=_fixed_now, editor="user")
    # 検証
    assert new_staged.items["tasks"][0]["id"] == "T-1"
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
    new_staged, _ = staging.stage_add(staged, "decisions", item, now=_fixed_now)
    # 検証
    added = new_staged.items["decisions"][0]
    assert added["id"] == "D-1"
    assert added.get("tags") == [{"name": "通知", "main": True}, {"name": "画面"}]


def test_stage_update_when_limit_zero(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """保持する回数が 0 でも通し番号を進める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "history_limit": 0})
    staged = _make_staged(root, 3)
    # 実行
    new_staged, _ = staging.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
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
    new_staged, _ = staging.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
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
    new_staged, _ = staging.stage_update(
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
    new_staged, result = staging.stage_update(
        staged, "D-1", {"tags": [{"name": "通知", "main": False}]}, now=_fixed_now
    )
    # 検証
    assert new_staged.items["decisions"][0].get("tags") == [{"name": "通知"}]
    assert "tags" in payload_helpers.entries(result["changed"])


def test_stage_update_when_nothing_changed(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """変わったものが無ければ通し番号を進めない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="a", added_seq=1, seq=2))
    staged = _make_staged(root, 3)
    # 実行
    new_staged, result = staging.stage_update(staged, "D-1", {"answer": "a"}, now=_fixed_now)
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
    to_html, to_html_result = staging.stage_update(
        staged, "A-1", {"body_html": "<p>a</p>\n"}, now=_fixed_now
    )
    # 検証
    html_item = to_html.items["docs"][0]
    assert html_item.get("body") == "../docs/A-1.html"
    assert "../docs/A-1.html" in to_html.bodies
    assert to_html.removed_bodies == ["../docs/A-1.mark.md"]
    assert to_html_result["changed"] == ["body", "body_html"]
    entry = to_html.history["A-1"].get("history", [])[0]
    assert entry["before"]["body"] == "../docs/A-1.mark.md"
    assert history.apply_body_diff("<p>a</p>\n", entry.get("body_diff", [])) == "a\nb\n"
    # 実行（続けて HTML から Markdown へ）
    to_markdown, _ = staging.stage_update(to_html, "A-1", {"body_markdown": "a\n"}, now=_fixed_now)
    # 検証
    assert to_markdown.items["docs"][0].get("body") == "../docs/A-1.mark.md"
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
    option: dict[str, object] | None,
    expected: list[dict[str, object]],
) -> None:
    """追加する・修正する・削除するで指した案だけが変わる（正常系）。"""
    # 準備
    item = make_item("D-1", options=[OPTION_A, OPTION_B])
    # 実行
    options = staging.apply_option_edit(store.as_item(item, "decisions"), action, key, option)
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
    option: dict[str, object] | None,
    expected_error_name: str,
) -> None:
    """記号と採用と引数の誤りを拒む（異常系）。"""
    # 準備
    item = make_item(
        "D-1",
        options=[{"key": "A", "content": "案 A", "adopted": True}, {"key": "B", "content": "案 B"}],
    )
    expected_error = cast("type[Exception]", getattr(errors, expected_error_name))
    # 実行・検証
    with pytest.raises(expected_error):
        staging.apply_option_edit(store.as_item(item, "decisions"), action, key, option)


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
    option: dict[str, object],
    expected: list[dict[str, object]],
) -> None:
    """推奨のマーカーを 1 つに付け替え、マーカーを取り消した案はキーを持たない（正常系）。"""
    # 準備
    item = make_item(
        "D-1",
        options=[
            {"key": "A", "content": "案 A", "recommended": True},
            {"key": "B", "content": "案 B"},
        ],
    )
    # 実行
    options = staging.apply_option_edit(store.as_item(item, "decisions"), action, key, option)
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
            staging.apply_option_edit(store.as_item(item, "decisions"), "remove", "A", None)
        assert "A" in str(exc_info.value)
        assert "未決定" in str(exc_info.value)
    else:
        assert staging.apply_option_edit(store.as_item(item, "decisions"), "remove", "A", None) == []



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
    switched, _previous = staging.switch_adopted(store.as_item(item, "decisions"), "B")
    # 検証
    assert "user_choice" not in switched
    assert [option["key"] for option in switched.get("options", []) if option.get("adopted")] == ["B"]
    assert item["user_choice"] == {"key": chosen, "at": DEFAULT_TIMESTAMP}


def _record(last_seq: int) -> Changes:
    """last_seq を持ち、まだまとめていない変更が無いまとまりの記録を作る。"""
    return {"last_seq": last_seq, "sets": [], "pending": {"added": [], "changed": []}}


def test_stack_changes(make_workspace: MakeWorkspace) -> None:
    """変わったキーがあれば連番を振って変更履歴を積む（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    row: ItemHistory = {"seq": 3}
    before_item = store.as_item({"id": "D-1", "answer": "a"}, "decisions")
    after_item = store.as_item({"id": "D-1", "answer": "b"}, "decisions")
    # 実行
    stacked, record = staging.stack_changes(
        workspace,
        _record(3),
        row=row,
        before_item=before_item,
        after_item=after_item,
        before_body=None,
        after_body=None,
        at=FIXED_NOW,
        editor="user",
    )
    # 検証
    assert stacked.get("seq") == 4
    assert stacked.get("history", [])[0].get("by") == "user"
    assert record["last_seq"] == 4
    assert record["pending"]["changed"] == ["D-1"]


def test_stack_changes_when_nothing_changed(make_workspace: MakeWorkspace) -> None:
    """変わったものが無ければ連番を進めない（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    record = _record(3)
    row: ItemHistory = {"seq": 2}
    item = store.as_item({"id": "D-1", "answer": "a"}, "decisions")
    # 実行
    stacked, new_record = staging.stack_changes(
        workspace,
        record,
        row=row,
        before_item=item,
        after_item=item,
        before_body="本文",
        after_body="本文",
        at=FIXED_NOW,
    )
    # 検証
    assert new_record == record
    assert stacked.get("seq") == 2
