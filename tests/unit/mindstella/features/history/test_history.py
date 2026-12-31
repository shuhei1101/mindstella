"""history.py（変更履歴・書き換えのまとまり・前回開いた日時）の単体テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Literal

import pytest
import yaml
from mindstella.features.history import history, read_point
from mindstella.shared.errors import SchemaMismatchError

import payload_helpers
from mindstella.shared import store

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.history.history import HistoryEntry, ItemHistory
    from mindstella.shared.kinds import Kind

    from fixture_types import MakeItem, MakeWorkspace

# まとめた日時・書き換えた日時
NOW = "2026-10-02T08:00:00+00:00"

# 前回開いた時点として 1 回目・2 回目に引き渡す日時と通し番号
FIRST_OPENED = {"at": "2026-10-04T13:05:00+00:00", "seq": 3}
SECOND_OPENED = {"at": "2026-10-04T14:45:00+00:00", "seq": 7}

# 大きな本文の行数と、空行を挟む間隔（3 行に 1 行が空行）
LARGE_LINE_COUNT = 5000
BLANK_LINE_PERIOD = 4

# 大きな書き換えの差分を作る時間の上限（秒）
LARGE_DIFF_LIMIT_SEC = 1.0

# 3 行の本文の 2 行目を書き換え、4 行目を追加する前後
BEFORE_BODY = "# 見出し\n元の段落\n末尾の段落\n"
AFTER_BODY = "# 見出し\n書き換えた段落\n末尾の段落\n足した段落\n"


def _empty_changes() -> history.Changes:
    """まとまりも、まだまとめていない変更も持たない記録を作る。"""
    return {"last_seq": 0, "sets": [], "pending": {"added": [], "changed": []}}


def _removed(item_id: str, seq: int, added_seq: int, title: str = "重複したメモ") -> history.RemovedItem:
    """削除した項目の記録（changes.yaml の removed の 1 要素）を作る。種類は ID の頭の文字から決める。"""
    kinds: dict[str, Kind] = {
        "D": "decisions",
        "T": "tasks",
        "R": "research",
        "A": "docs",
        "G": "terms",
        "N": "notes",
        "L": "logs",
    }
    return {
        "id": item_id,
        "kind": kinds[item_id[0]],
        "title": title,
        "seq": seq,
        "added_seq": added_seq,
    }


def _without_none(data: dict[str, object]) -> dict[str, object]:
    """値が None のキーを除いた辞書を返却する。"""
    return {key: value for key, value in data.items() if value is not None}


def _save_read_point(root: Path, read_seq: int | None) -> None:
    """read_seq があれば、状態のフォルダの read_point.json に書き込む。"""
    if read_seq is not None:
        read_point.save_read_seq(root, read_seq)


def _markdown_of(prefix: str) -> str:
    """3 行に 1 行が空行の 5000 行の Markdown を作る（空行でない行は prefix で始まる）。"""
    lines = [
        "" if index % BLANK_LINE_PERIOD == BLANK_LINE_PERIOD - 1 else f"{prefix} {index}"
        for index in range(LARGE_LINE_COUNT)
    ]
    return "\n".join(lines) + "\n"


def test_load_changes_when_missing(make_workspace: MakeWorkspace) -> None:
    """ファイルが無ければ空の記録を返却する（正常系）。"""
    # 準備
    root = make_workspace()
    # 実行
    changes = history.load_changes(root)
    # 検証
    assert changes == _empty_changes()


def test_load_changes_when_schema_mismatch(make_workspace: MakeWorkspace) -> None:
    """崩れたファイルは読み込まず、合わない箇所を返却する（異常系）。"""
    # 準備
    broken = "last_seq: 0\nsets: []\npending:\n  changed: []\n"
    root = make_workspace(raw_files={"changes.yaml": broken})
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as exc_info:
        history.load_changes(root)
    assert exc_info.value.lines[0].startswith("changes.yaml: pending")


@pytest.mark.parametrize(
    ("read_point_seq", "changes_read_seq", "expected"),
    [
        pytest.param(4, 2, 4, id="read_point"),
        pytest.param(None, 2, 2, id="previous_version"),
        pytest.param(None, None, None, id="none"),
    ],
)
def test_load_changes_reads_read_point(
    make_workspace: MakeWorkspace,
    read_point_seq: int | None,
    changes_read_seq: int | None,
    expected: int | None,
) -> None:
    """前回参照した時点を状態のフォルダから読み込む（正常系）。"""
    # 準備
    changes: dict[str, object] = {"last_seq": 5, "sets": [], "pending": {"added": [], "changed": []}, "read_seq": changes_read_seq}
    root = make_workspace(
        raw_files={"changes.yaml": yaml.safe_dump(_without_none(changes), allow_unicode=True)}
    )
    _save_read_point(root, read_point_seq)
    # 実行
    loaded = history.load_changes(root)
    # 検証
    assert loaded.get("read_seq") == expected


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        pytest.param({}, 5, id="missing"),
        pytest.param({"history_limit": 0}, 0, id="zero"),
        pytest.param({"history_limit": 3}, 3, id="three"),
    ],
)
def test_history_limit(settings: dict[str, object], expected: int) -> None:
    """設定が無ければ既定の 5 を返却し、あればその回数を返却する（正常系）。"""
    # 実行
    limit = history.history_limit(store.as_settings(settings))
    # 検証
    assert limit == expected


def test_diff_body() -> None:
    """変えた行だけを持ち、適用すると前の本文になる（正常系）。"""
    # 実行
    hunks = history.diff_body(BEFORE_BODY, AFTER_BODY)
    # 検証
    assert hunks == [
        {"line": 2, "now": ["書き換えた段落"], "before": ["元の段落"]},
        {"line": 4, "now": ["足した段落"], "before": []},
    ]
    assert history.apply_body_diff(AFTER_BODY, hunks) == BEFORE_BODY


def test_diff_body_when_large_rewrite() -> None:
    """空行を挟む大きな本文を丸ごと書き換えても速く、戻せる（正常系）。"""
    # 準備
    before = _markdown_of("前の段落")
    after = _markdown_of("後の段落")
    # 実行
    started = time.perf_counter()
    hunks = history.diff_body(before, after)
    elapsed = time.perf_counter() - started
    # 検証
    assert elapsed < LARGE_DIFF_LIMIT_SEC
    assert history.apply_body_diff(after, hunks) == before


def test_apply_body_diff_when_text_rewritten() -> None:
    """手で書き換えた本文には該当しない（正常系）。"""
    # 準備
    hunks = history.diff_body(BEFORE_BODY, AFTER_BODY)
    rewritten = "手で書いた 1\n手で書いた 2\n手で書いた 3\n手で書いた 4\n"
    # 実行
    result = history.apply_body_diff(rewritten, hunks)
    # 検証
    assert result is None


def test_make_entry() -> None:
    """変わった・消えた・追加したキーを前の値で持つ（正常系）。"""
    # 準備
    before_item = {
        "id": "D-1",
        "title": "問い",
        "status": "未決定",
        "lead": "l",
        "updated": "2026-10-01T00:00:00+00:00",
    }
    after_item = {
        "id": "D-1",
        "title": "問い",
        "status": "決定済み",
        "answer": "a",
        "updated": NOW,
    }
    # 実行
    entry = history.make_entry(
        store.as_item(before_item),
        store.as_item(after_item),
        before_body="本文\n",
        after_body="本文\n",
        seq=1,
        at=NOW,
        by="ai",
    )
    # 検証
    assert entry is not None
    assert entry["seq"] == 1
    assert entry["at"] == NOW
    assert entry["before"] == {"answer": None, "status": "未決定", "lead": "l"}
    assert "body_diff" not in entry


def test_make_entry_when_nothing_changed() -> None:
    """変わったものが無ければ作らない（正常系）。"""
    # 準備
    before_item = {"id": "D-1", "title": "問い", "updated": "2026-10-01T00:00:00+00:00"}
    after_item = {"id": "D-1", "title": "問い", "updated": NOW}
    # 実行
    entry = history.make_entry(
        store.as_item(before_item),
        store.as_item(after_item),
        before_body="本文\n",
        after_body="本文\n",
        seq=1,
        at=NOW,
        by="ai",
    )
    # 検証
    assert entry is None


@pytest.mark.parametrize(
    ("before_item", "after_item", "expected"),
    [
        pytest.param(
            {"id": "D-1", "title": "問い", "updated": "2026-10-01T00:00:00+00:00"},
            {"id": "D-1", "title": "問い", "answer": "a", "updated": NOW, "updated_by": "ai"},
            {"seq": 1, "at": NOW, "by": "ai", "before": {"answer": None}},
            id="value_changed",
        ),
        pytest.param(
            {"id": "D-1", "title": "問い", "updated_by": "user"},
            {"id": "D-1", "title": "問い", "updated": NOW, "updated_by": "ai"},
            None,
            id="only_editor_changed",
        ),
    ],
)
def test_make_entry_records_editor(
    before_item: dict[str, object], after_item: dict[str, object], expected: dict[str, object] | None
) -> None:
    """書き換えた人を持ち、updated_by の違いだけでは作らない（正常系）。"""
    # 実行
    entry = history.make_entry(
        store.as_item(before_item),
        store.as_item(after_item),
        before_body="本文\n",
        after_body="本文\n",
        seq=1,
        at=NOW,
        by="ai",
    )
    # 検証
    assert entry == expected


def test_make_entry_when_body_format_changed() -> None:
    """本文の形式を替えた回は前の body を before に入れる（正常系）。"""
    # 準備
    before_item = {"id": "A-1", "title": "モック", "body": "A-1.mark.md"}
    after_item = {"id": "A-1", "title": "モック", "body": "A-1.html"}
    # 実行
    entry = history.make_entry(
        store.as_item(before_item),
        store.as_item(after_item),
        before_body="a\n",
        after_body="<p>a</p>\n",
        seq=1,
        at=NOW,
        by="ai",
    )
    # 検証
    assert entry is not None
    assert entry["before"] == {"body": "A-1.mark.md"}
    assert history.apply_body_diff("<p>a</p>\n", entry.get("body_diff", [])) == "a\n"


def test_stack_history() -> None:
    """保持する回数を超えた古いものを削除し、削除した回の seq を残す（正常系）。"""
    # 準備
    old_entry: HistoryEntry = {"seq": 5, "at": "2026-10-01T00:00:00+00:00", "before": {"answer": None}}
    new_entry: HistoryEntry = {"seq": 9, "at": NOW, "before": {"status": "未決定"}}
    item: ItemHistory = {"seq": 5, "history": [old_entry], "history_dropped_seq": 3}
    # 実行
    stacked = history.stack_history(item, new_entry, 1, read_seq=None)
    # 検証
    assert stacked.get("history") == [new_entry]
    assert stacked.get("history_dropped_seq") == 5
    assert item.get("history") == [old_entry]
    assert item.get("history_dropped_seq") == 3


def test_stack_history_when_not_dropped() -> None:
    """削除しなければ削除した回の seq を付けない（正常系）。"""
    # 準備
    new_entry: HistoryEntry = {"seq": 1, "at": NOW, "before": {"status": "未決定"}}
    item: ItemHistory = {"seq": 0}
    # 実行
    stacked = history.stack_history(item, new_entry, 1, read_seq=None)
    # 検証
    assert stacked.get("history") == [new_entry]
    assert "history_dropped_seq" not in stacked


def test_stack_history_when_limit_zero() -> None:
    """回数が 0 なら変更履歴と削除した回の seq を削除する（正常系）。"""
    # 準備
    old_entry: HistoryEntry = {"seq": 1, "at": "2026-10-01T00:00:00+00:00", "before": {"answer": None}}
    new_entry: HistoryEntry = {"seq": 2, "at": NOW, "before": {"status": "未決定"}}
    item: ItemHistory = {"seq": 1, "history": [old_entry], "history_dropped_seq": 1}
    # 実行
    stacked = history.stack_history(item, new_entry, 0, read_seq=None)
    # 検証
    assert "history" not in stacked
    assert "history_dropped_seq" not in stacked


def test_stack_history_keeps_unread() -> None:
    """読み込んでいない回は保持する回数を超えても残す（正常系）。"""
    # 準備
    entry_4: HistoryEntry = {"seq": 4, "at": "2026-10-01T00:00:00+00:00", "before": {"answer": None}}
    entry_2: HistoryEntry = {"seq": 2, "at": "2026-10-01T00:00:00+00:00", "before": {"weight": "大"}}
    new_entry: HistoryEntry = {"seq": 6, "at": NOW, "before": {"status": "未決定"}}
    item: ItemHistory = {"seq": 4, "history": [entry_4, entry_2]}
    # 実行
    stacked = history.stack_history(item, new_entry, 1, read_seq=3)
    # 検証
    assert stacked.get("history") == [new_entry, entry_4]
    assert stacked.get("history_dropped_seq") == 2


def test_note_pending() -> None:
    """追加した項目は変えても changed に入らず、通し番号は進めない（正常系）。"""
    # 準備
    added = history.note_pending(_empty_changes(), "D-1", "added")
    # 実行
    noted = history.note_pending(added, "D-1", "changed")
    # 検証
    assert noted["pending"] == {"added": ["D-1"], "changed": [], "by": "ai"}
    assert noted["last_seq"] == 0


def test_commit_pending() -> None:
    """まだまとめていない変更をまとまりにする（正常系）。"""
    # 準備
    changes: history.Changes = {
        "last_seq": 3,
        "sets": [
            {
                "id": "V-1",
                "at": "2026-10-01T00:00:00+00:00",
                "summary": "最初",
                "until_seq": 1,
                "added": [],
                "changed": ["D-1"],
            }
        ],
        "pending": {"added": ["T-1"], "changed": ["D-1"]},
    }
    # 実行
    committed, change_set = history.commit_pending(changes, "決める", NOW)
    # 検証
    assert change_set == {
        "id": "V-2",
        "at": NOW,
        "summary": "決める",
        "until_seq": 3,
        "added": ["T-1"],
        "changed": ["D-1"],
        "by": "ai",
    }
    assert committed["sets"][0] == change_set
    assert committed["sets"][1]["id"] == "V-1"
    assert committed["pending"] == {"added": [], "changed": []}


def test_commit_pending_when_empty() -> None:
    """まとめるものが無ければ何もしない（正常系）。"""
    # 準備
    changes = _empty_changes()
    # 実行
    committed, change_set = history.commit_pending(changes, "決める", NOW)
    # 検証
    assert change_set is None
    assert committed == changes


def test_commit_pending_when_only_removed() -> None:
    """削除した項目だけでもまとまりにする（正常系）。"""
    # 準備
    removed = _removed("N-2", seq=3, added_seq=2)
    changes: history.Changes = {
        "last_seq": 3,
        "sets": [],
        "pending": {"added": [], "changed": [], "removed": [removed]},
    }
    # 実行
    committed, change_set = history.commit_pending(changes, "重複した N-2 を消す", NOW)
    # 検証
    assert change_set is not None
    assert change_set.get("removed") == [removed]
    assert committed["sets"][0] == change_set
    assert committed["pending"]["added"] == []
    assert committed["pending"]["changed"] == []
    assert committed["pending"].get("removed", []) == []


def test_pending_view(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """変えたキーをまとめて返却する（正常系）。"""
    # 準備
    entries = [
        {"seq": 3, "at": NOW, "before": {"answer": None}},
        {
            "seq": 2,
            "at": NOW,
            "before": {"status": "未決定"},
            "body_diff": [{"line": 1, "now": ["新しい行"], "before": ["元の行"]}],
        },
    ]
    root = make_workspace(make_item("D-1", history=entries), make_item("T-1"))
    workspace = store.load_workspace(root)
    changes: history.Changes = {
        "last_seq": 3,
        "sets": [
            {
                "id": "V-1",
                "at": "2026-10-01T00:00:00+00:00",
                "summary": "最初",
                "until_seq": 1,
                "added": [],
                "changed": [],
            }
        ],
        "pending": {"added": ["T-1"], "changed": ["D-1"]},
    }
    # 実行
    view = history.pending_view(workspace, changes)
    # 検証
    changed = payload_helpers.rows(view["changed"])
    assert view["added"] == [{"id": "T-1", "title": "T-1の題"}]
    assert len(changed) == 1
    assert changed[0]["id"] == "D-1"
    assert changed[0]["title"] == "D-1の題"
    assert sorted(map(str, payload_helpers.entries(changed[0]["keys"]))) == ["answer", "body_markdown", "status"]


def test_pending_view_when_removed(make_workspace: MakeWorkspace) -> None:
    """削除した項目を removed で返却する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    changes: history.Changes = {
        "last_seq": 3,
        "sets": [],
        "pending": {"added": [], "changed": [], "removed": [_removed("N-2", seq=3, added_seq=2)]},
    }
    # 実行
    view = history.pending_view(workspace, changes)
    # 検証
    assert view["removed"] == [{"id": "N-2", "kind": "notes", "title": "重複したメモ"}]
    assert view["added"] == []
    assert view["changed"] == []


def test_advance_seq() -> None:
    """番号を 1 進め、引き渡した記録は書き換えない（正常系）。"""
    # 準備
    changes: history.Changes = {"last_seq": 3, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    advanced, seq = history.advance_seq(changes)
    # 検証
    assert advanced["last_seq"] == 4
    assert seq == 4
    assert changes["last_seq"] == 3


def test_values_at_read(make_item: MakeItem) -> None:
    """読み込んだ時点の値と本文の差分を組み立てる（正常系）。"""
    # 準備
    entries: list[HistoryEntry] = [
        {
            "seq": 5,
            "at": NOW,
            "before": {"title": "問い B"},
            "body_diff": [{"line": 2, "now": ["書き換えた段落"], "before": ["元の段落"]}],
        },
        {"seq": 4, "at": NOW, "before": {"title": "問い A"}},
    ]
    item = make_item("D-1", title="問い C")
    body = "# 見出し\n書き換えた段落\n末尾の段落\n"
    # 実行
    before, hunks = history.values_at_read(item, entries, body, 3)
    # 検証
    assert before == {"title": "問い A"}
    assert hunks == [{"line": 2, "now": ["書き換えた段落"], "before": ["元の段落"]}]
    assert hunks is not None
    assert history.apply_body_diff(body, hunks) == "# 見出し\n元の段落\n末尾の段落\n"


def test_values_at_read_when_changed_back(make_item: MakeItem) -> None:
    """元の値に戻したキーは返却しない（正常系）。"""
    # 準備
    entries: list[HistoryEntry] = [
        {"seq": 5, "at": NOW, "before": {"answer": "b"}},
        {"seq": 4, "at": NOW, "before": {"answer": "a"}},
    ]
    item = make_item("D-1", answer="a")
    # 実行
    before, hunks = history.values_at_read(item, entries, None, 3)
    # 検証
    assert before == {}
    assert hunks is None


def test_changes_since(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """読み込んだ時点より後の追加と変更を分けて返却する（正常系）。"""
    # 準備
    entry = {"seq": 5, "at": NOW, "before": {"answer": None}}
    root = make_workspace(
        make_item("D-1", answer="新しい答え", added_seq=1, seq=5, history=[entry]),
        make_item("D-2", added_seq=2, seq=2),
        make_item("T-1", added_seq=4, seq=4),
    )
    workspace = store.load_workspace(root)
    changes: history.Changes = {"last_seq": 5, "read_seq": 3, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    result = history.changes_since(workspace, changes)
    # 検証
    assert result["had_read_point"] is True
    assert result["read_seq"] == 3
    assert result["until_seq"] == 5
    assert result["added"] == [
        {"id": "T-1", "kind": "tasks", "title": "T-1の題", "updated_by": None}
    ]
    assert result["changed"] == [
        {
            "id": "D-1",
            "kind": "decisions",
            "title": "D-1の題",
            "updated_by": None,
            "by": [],
            "before": {"answer": None},
            "body_diff": None,
        }
    ]


def test_changes_since_when_no_read_point(
    make_workspace: MakeWorkspace, make_item: MakeItem
) -> None:
    """読み込んだ時点が無ければ差分を返却しない（正常系）。"""
    # 準備
    entry = {"seq": 2, "at": NOW, "before": {"answer": None}}
    root = make_workspace(make_item("D-1", answer="答え", added_seq=1, seq=2, history=[entry]))
    workspace = store.load_workspace(root)
    changes: history.Changes = {"last_seq": 2, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    result = history.changes_since(workspace, changes)
    # 検証
    assert result == {
        "had_read_point": False,
        "read_seq": None,
        "until_seq": 2,
        "added": [],
        "changed": [],
        "removed": [],
    }


def test_changes_since_when_limit_zero(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """保持する回数が 0 なら前の値を組み立てない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", added_seq=1, seq=5),
        settings={**valid_settings, "history_limit": 0},
    )
    workspace = store.load_workspace(root)
    changes: history.Changes = {"last_seq": 5, "read_seq": 3, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    result = history.changes_since(workspace, changes)
    # 検証
    assert result["added"] == []
    assert result["changed"] == [
        {
            "id": "D-1",
            "kind": "decisions",
            "title": "D-1の題",
            "updated_by": None,
            "by": [],
            "before": None,
            "body_diff": None,
        }
    ]


def test_changes_since_reports_editors(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """読み込んだ後に利用者と AI が修正した項目で、両方を返却する（正常系）。"""
    # 準備
    entries = [
        {"seq": 5, "at": NOW, "by": "ai", "before": {"answer": "b"}},
        {"seq": 4, "at": NOW, "by": "user", "before": {"answer": "a"}},
        {"seq": 2, "at": NOW, "by": "user", "before": {"answer": None}},
    ]
    root = make_workspace(
        make_item("D-1", answer="c", added_seq=1, seq=5, updated_by="ai", history=entries)
    )
    workspace = store.load_workspace(root)
    changes: history.Changes = {"last_seq": 5, "read_seq": 3, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    result = history.changes_since(workspace, changes)
    # 検証
    changed = payload_helpers.rows(result["changed"])
    assert len(changed) == 1
    assert changed[0]["id"] == "D-1"
    assert changed[0]["updated_by"] == "ai"
    # seq 2 の回は読み込んだ時点より前なので数えない
    assert changed[0]["by"] == ["user", "ai"]


def test_changes_since_when_removed(make_workspace: MakeWorkspace) -> None:
    """読み込んだ時点に有って後で削除した項目だけを返却する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace())
    changes: history.Changes = {
        "last_seq": 6,
        "read_seq": 3,
        "sets": [
            {
                "id": "V-1",
                "at": NOW,
                "summary": "最初",
                "until_seq": 2,
                "added": [],
                "changed": [],
                "removed": [_removed("N-1", seq=2, added_seq=1)],
            }
        ],
        "pending": {
            "added": [],
            "changed": [],
            "removed": [_removed("N-2", seq=4, added_seq=2), _removed("N-3", seq=6, added_seq=5)],
        },
    }
    # 実行
    result = history.changes_since(workspace, changes)
    # 検証
    # N-1 は読み込む前に削除した、N-3 は読み込んだ後に追加して削除したので返却しない
    assert result["removed"] == [{"id": "N-2", "kind": "notes", "title": "重複したメモ"}]


def test_note_removed() -> None:
    """変えた項目を削除すると changed から除き removed に追加する（正常系）。"""
    # 準備
    changes: history.Changes = {
        "last_seq": 5,
        "sets": [],
        "pending": {"added": [], "changed": ["D-1", "D-2"]},
    }
    removed = _removed("D-1", seq=5, added_seq=1, title="D-1の題")
    # 実行
    noted = history.note_removed(changes, removed)
    # 検証
    assert noted["pending"]["changed"] == ["D-2"]
    assert noted["pending"].get("removed") == [removed]
    # 引き渡した記録は書き換えない
    assert changes["pending"] == {"added": [], "changed": ["D-1", "D-2"]}


def test_note_removed_when_added_since_commit() -> None:
    """まとめる前に追加した項目も removed に記録する（正常系）。"""
    # 準備
    changes: history.Changes = {"last_seq": 1, "sets": [], "pending": {"added": ["N-1"], "changed": []}}
    removed = _removed("N-1", seq=2, added_seq=1)
    # 実行
    noted = history.note_removed(changes, removed)
    # 検証
    assert noted["pending"]["added"] == []
    assert noted["pending"].get("removed") == [removed]


def test_removed_items() -> None:
    """まとまりとまだまとめていない変更の記録を削除した順に返却する（正常系）。"""
    # 準備
    first = _removed("N-1", seq=3, added_seq=1)
    second = _removed("N-2", seq=5, added_seq=2)
    changes: history.Changes = {
        "last_seq": 5,
        "sets": [
            {
                "id": "V-2",
                "at": NOW,
                "summary": "消す",
                "until_seq": 4,
                "added": [],
                "changed": [],
                "removed": [first],
            },
            {"id": "V-1", "at": NOW, "summary": "最初", "until_seq": 2, "added": [], "changed": []},
        ],
        "pending": {"added": [], "changed": [], "removed": [second]},
    }
    # 実行
    items = history.removed_items(changes)
    # 検証
    assert items == [first, second]


def test_load_item_history(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """行を読み込み、無ければ空（正常系）。"""
    # 準備
    with_rows = make_workspace(make_item("D-1", updated=NOW), name="with_rows")
    without_rows = make_workspace(name="without_rows")
    # 実行
    rows = history.load_item_history(with_rows)
    empty = history.load_item_history(without_rows)
    # 検証
    assert rows == {"D-1": {"created": "2026-10-01T00:00:00+00:00", "updated": NOW}}
    assert empty == {}


def test_merge_item_history(make_item: MakeItem) -> None:
    """行のキーを追加する（正常系）。"""
    # 準備
    item = make_item("D-1")
    entry: HistoryEntry = {"seq": 1, "at": NOW, "by": "ai", "before": {"answer": None}}
    rows: dict[str, ItemHistory] = {"D-1": {"updated": NOW, "history": [entry]}}
    # 実行
    merged = history.merge_item_history(store.as_item(item), rows)
    # 検証
    assert merged == {**item, "updated": NOW, "history": [entry]}
    assert list(merged) == [*item, "updated", "history"]


@pytest.mark.parametrize(
    ("by", "expected_sets", "expected_pending"),
    [
        pytest.param(
            "ai",
            [
                {
                    "id": "V-1",
                    "at": NOW,
                    "summary": "ほかのセッションの書き込み",
                    "until_seq": 1,
                    "added": [],
                    "changed": ["D-1"],
                    "by": "external",
                }
            ],
            {"added": [], "changed": []},
            id="other_writer",
        ),
        pytest.param(
            "external",
            [],
            {"added": [], "changed": ["D-1"], "by": "external"},
            id="same_writer",
        ),
    ],
)
def test_flush_pending(
    by: Literal["ai", "external"], expected_sets: list[dict[str, object]], expected_pending: dict[str, object]
) -> None:
    """書き込んだ元が違えば先にまとめ、同じならまとめない（正常系）。"""
    # 準備
    changes: history.Changes = {
        "last_seq": 1,
        "sets": [],
        "pending": {"added": [], "changed": ["D-1"], "by": "external"},
    }
    # 実行
    flushed = history.flush_pending(changes, by, NOW)
    # 検証
    assert flushed["sets"] == expected_sets
    assert flushed["pending"] == expected_pending


def test_last_updated(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """最も新しい updated を返却し、行が無ければ None を返却する（正常系）。"""
    # 準備
    with_rows = make_workspace(
        make_item("D-1", updated="2026-10-01T00:00:00+00:00"),
        make_item("D-2", updated=NOW),
        name="with_rows",
    )
    without_rows = make_workspace(name="without_rows")
    # 実行
    latest = history.last_updated(with_rows)
    missing = history.last_updated(without_rows)
    # 検証
    assert latest == NOW
    assert missing is None


# ===== 確認済み =====



def test_as_changes() -> None:
    """辞書を同じ辞書の変更の記録として返却する（正常系）。"""
    # 準備
    value: dict[str, object] = {"last_seq": 0, "sets": [], "pending": {"added": [], "changed": []}}
    # 実行
    result = history.as_changes(value)
    # 検証
    assert result is value


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param(None, "変更の記録が辞書ではありません: NoneType", id="None"),
        pytest.param([], "変更の記録が辞書ではありません: list", id="並び"),
    ],
)
def test_as_changes_when_not_dict(value: object, message: str) -> None:
    """辞書でない値は TypeError を送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError) as excinfo:
        history.as_changes(value)
    assert str(excinfo.value) == message


def test_as_item_history() -> None:
    """辞書を同じ辞書の項目の ID → 行の辞書として返却する（正常系）。"""
    # 準備
    value = {"D-1": {"updated": NOW}}
    # 実行
    result = history.as_item_history(value)
    # 検証
    assert result is value


@pytest.mark.parametrize(
    ("value", "message"),
    [
        pytest.param("D-1", "項目の履歴が辞書ではありません: str", id="文字列"),
        pytest.param(["D-1"], "項目の履歴が辞書ではありません: list", id="並び"),
    ],
)
def test_as_item_history_when_not_dict(value: object, message: str) -> None:
    """辞書でない値は TypeError を送出する（異常系）。"""
    # 実行・検証
    with pytest.raises(TypeError) as excinfo:
        history.as_item_history(value)
    assert str(excinfo.value) == message


@pytest.mark.parametrize("changed", [pytest.param(["D-1"], id="pending"), pytest.param([], id="empty")])
def test_commit_pending_when_forced(changed: list[str]) -> None:
    """強制でまとめた記録をまとまりに入れる（正常系）。"""
    # 準備
    changes: history.Changes = {"last_seq": 1, "sets": [], "pending": {"added": [], "changed": changed}}
    recorded: history.SetBodyCheck = {
        "forced": True,
        "warnings": [{"id": "A-1", "file": "docs/A-1.mark.md", "line": 3, "message": "誤り"}],
    }
    # 実行
    committed, change_set = history.commit_pending(changes, "強制", NOW, body_check=recorded)
    # 検証
    assert change_set is not None
    assert change_set.get("body_check") == recorded
    assert (change_set["added"], change_set["changed"]) == ([], changed)
    assert committed["sets"] == [change_set]


@pytest.mark.parametrize(
    ("waiting", "expected"),
    [pytest.param(["A-2", "A-1"], ["A-2", "A-1"], id="waiting"), pytest.param(None, [], id="none")],
)
def test_waiting_bodies(waiting: list[str] | None, expected: list[str]) -> None:
    """点検待ちの ID を並べる（正常系）。"""
    # 準備
    changes = _empty_changes() if waiting is None else _with_waiting(*waiting)
    # 実行
    ids = history.waiting_bodies(changes)
    # 検証
    assert ids == expected


def _with_waiting(*item_ids: str) -> history.Changes:
    """点検待ちを持つ記録を作る。"""
    return {**_empty_changes(), "body_check": {"waiting": [{"id": item_id} for item_id in item_ids]}}


def test_note_body_waiting() -> None:
    """同じ ID を二度追加しない（正常系）。"""
    # 準備
    changes = _empty_changes()
    # 実行
    noted = history.note_body_waiting(history.note_body_waiting(changes, "A-1"), "A-1")
    # 検証
    assert noted == _with_waiting("A-1")
    assert changes == _empty_changes()


@pytest.mark.parametrize(
    ("item_ids", "expected"),
    [
        pytest.param(["A-1"], _with_waiting("A-2"), id="one"),
        pytest.param(["A-1", "A-2"], _empty_changes(), id="all"),
        pytest.param(["A-9"], _with_waiting("A-1", "A-2"), id="unknown"),
    ],
)
def test_drop_body_waiting(item_ids: list[str], expected: history.Changes) -> None:
    """空になればキーごと除く（正常系）。"""
    # 実行
    dropped = history.drop_body_waiting(_with_waiting("A-1", "A-2"), item_ids)
    # 検証
    assert dropped == expected
