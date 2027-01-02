"""doc_completion.py（検討事項が決まった資料の自動の完成と、決まっていない検討事項の記録）の単体テスト。"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts
from mindstella.shared.errors import ConcurrentWriteError, SchemaMismatchError, WriteFailedError
from mindstella.shared.records import doc_completion
from mindstella.shared.records.doc_completion import DocCompletion
from mindstella.shared.state import workspace_dir
from mindstella.shared.store import save_change
from mindstella.shared.workspace_id import workspace_id_of
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import FailingReplace, MakeItem, MakeWorkspace
    from mindstella.shared.store import RecordPrior, Workspace

# 書き換えの日時
FIXED_NOW = "2026-10-02T08:00:00+00:00"

# 判定を飛ばしたときの記録のイベント名
SKIPPED_EVENT = "mindstella.docs.completion_skipped"

# YAML として読めない中身
BROKEN_YAML = "items: [\n"

# 変更履歴の回が無い
NO_ENTRIES: list[tuple[object, object]] = []

# まとめていない変更が無い
NO_CHANGED: list[str] = []

# 採用した案（決定済みの検討事項が持つ）
ADOPTED_OPTIONS = [{"key": "A", "content": "案 A", "adopted": True}]


def _fixed_now() -> str:
    """固定の日時を返却する。"""
    return FIXED_NOW


def _ignore_written(root: Path, written: dict[str, str | None]) -> None:
    """書き込んだ中身を受け取るだけにする。"""


@pytest.fixture
def state_root(tmp_path: Path) -> Path:
    """状態のフォルダを返却する。"""
    return tmp_path / "state"


def _record_path(root: Path, state_root: Path) -> Path:
    """決まっていない検討事項の記録のパスを返却する。"""
    return workspace_dir(state_root, workspace_id_of(root)) / "open_decisions.json"


def _write_record(root: Path, state_root: Path, text: str) -> None:
    """決まっていない検討事項の記録を、引き渡した中身のまま書き込む。"""
    path = _record_path(root, state_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _record_file(root: Path, name: str) -> Path:
    """ワークスペースの記録のファイルのパスを返却する。"""
    return root / RECORD_DIR / name


def _read_yaml(root: Path, name: str) -> dict[str, object]:
    """ワークスペースの記録の YAML を読み込む。"""
    return as_dict(cast("object", yaml.safe_load(_record_file(root, name).read_text(encoding="utf-8"))))


def _decision(make_item: MakeItem, item_id: str, status: str, *targets: str) -> dict[str, object]:
    """状態と、指す資料を決めた検討事項を作る（決定済みには採用した案を持たせる）。"""
    options: dict[str, object] = {"options": ADOPTED_OPTIONS} if status == "決定済み" else {}
    return make_item(
        item_id, status=status, related=[{"to": target, "type": "see_also"} for target in targets], **options
    )


def _skipped(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """判定を飛ばした記録を返却する。"""
    return [record for record in caplog.records if record.getMessage().startswith(SKIPPED_EVENT)]


def _nothing_prior(workspace: Workspace) -> Workspace:
    """先の書き込みが無いものとして、ワークスペースをそのまま返却する。"""
    return workspace


def _complete(
    root: Path, state_root: Path, record_prior: RecordPrior = _nothing_prior
) -> DocCompletion | None:
    """固定の日時で判定する。"""
    return doc_completion.complete_settled_docs(
        root, _fixed_now, on_written=_ignore_written, record_prior=record_prior, state_root=state_root
    )


def test_load_open_decisions(make_workspace: MakeWorkspace, state_root: Path) -> None:
    """書いた ID を読む（正常系）。"""
    # 準備
    root = make_workspace()
    before = doc_completion.load_open_decisions(root, state_root=state_root)
    doc_completion.save_open_decisions(root, ["D-1"], state_root=state_root)
    # 実行
    after = doc_completion.load_open_decisions(root, state_root=state_root)
    # 検証
    assert before is None
    assert after == ["D-1"]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("{", id="not_json"),
        pytest.param("{}", id="no_decisions"),
        pytest.param('{"decisions": "D-1"}', id="string"),
        pytest.param('{"decisions": ["D-1", 2]}', id="number_element"),
    ],
)
def test_load_open_decisions_when_broken(make_workspace: MakeWorkspace, state_root: Path, text: str) -> None:
    """壊れたファイルは読まない（異常系）。"""
    # 準備
    root = make_workspace()
    _write_record(root, state_root, text)
    # 実行・検証
    with pytest.raises(SchemaMismatchError) as caught:
        doc_completion.load_open_decisions(root, state_root=state_root)
    assert caught.value.lines[0].startswith("open_decisions.json: decisions")


def test_save_open_decisions_when_write_fails(
    make_workspace: MakeWorkspace,
    state_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    failing_replace: FailingReplace,
) -> None:
    """書けなければ前の中身を残す（異常系）。"""
    # 準備
    root = make_workspace()
    doc_completion.save_open_decisions(root, ["D-1"], state_root=state_root)
    monkeypatch.setattr(os, "replace", failing_replace("open_decisions.json"))
    # 実行・検証
    with pytest.raises(WriteFailedError):
        doc_completion.save_open_decisions(root, ["D-2"], state_root=state_root)
    assert doc_completion.load_open_decisions(root, state_root=state_root) == ["D-1"]


def _no_record(root: Path, state_root: Path) -> None:
    """記録を作らない。"""


def _record_with_d9(root: Path, state_root: Path) -> None:
    """D-9 だけの記録を作る。"""
    _write_record(root, state_root, '{"decisions": ["D-9"]}')


@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        pytest.param(_no_record, ["D-1", "D-3"], id="missing"),
        pytest.param(_record_with_d9, ["D-9"], id="existing"),
    ],
)
def test_ensure_open_decisions(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    state_root: Path,
    prepare: Callable[[Path, Path], None],
    expected: list[str],
) -> None:
    """無ければ作り、あれば変えない（正常系）。"""
    # 準備
    root = make_workspace(
        _decision(make_item, "D-1", "未決定"),
        _decision(make_item, "D-2", "決定済み"),
        _decision(make_item, "D-3", "要見直し"),
    )
    prepare(root, state_root)
    # 実行
    doc_completion.ensure_open_decisions(root, state_root=state_root)
    # 検証
    assert doc_completion.load_open_decisions(root, state_root=state_root) == expected


def test_ensure_open_decisions_when_unreadable(make_workspace: MakeWorkspace, state_root: Path) -> None:
    """decisions.yaml が読めなければ作らない（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"decisions.yaml": BROKEN_YAML})
    # 実行
    doc_completion.ensure_open_decisions(root, state_root=state_root)
    # 検証
    assert not _record_path(root, state_root).exists()


def _doc_state(root: Path) -> tuple[object, list[tuple[object, object]], object]:
    """A-1 の状態、AI の変更履歴の（作成者, 前の状態）の並び、まとめていない変更の `changed` を返却する。"""
    status = as_dicts(_read_yaml(root, "docs.yaml")["items"])[0]["status"]
    row = as_dict(as_dict(_read_yaml(root, "history.yaml")["items"])["A-1"])
    history = [
        (entry["by"], as_dict(entry["before"]).get("status")) for entry in as_dicts(row.get("history", []))
    ]
    pending = as_dict(_read_yaml(root, "changes.yaml")["pending"])
    return status, history, pending["changed"]


@pytest.mark.parametrize(
    ("d1_targets", "d2_targets", "d3_targets", "doc", "completed", "expected_state", "written"),
    [
        pytest.param(
            ("A-1",), ("A-1",), (), {"status": "確認中"}, ("A-1",), ("完成", [("ai", "確認中")], ["A-1"]), True, id="settled"
        ),
        pytest.param(("A-1",), (), ("A-1",), {"status": "確認中"}, (), ("確認中", NO_ENTRIES, NO_CHANGED), False, id="open_decision_left"),
        pytest.param((), ("A-1",), (), {"status": "確認中"}, (), ("確認中", NO_ENTRIES, NO_CHANGED), False, id="not_recorded"),
        pytest.param(("A-1",), (), (), {"status": "下書き"}, (), ("下書き", NO_ENTRIES, NO_CHANGED), False, id="draft"),
        pytest.param(
            ("A-1",),
            (),
            (),
            {"status": "確認中", "withdrawn": True, "reason": "使わない"},
            (),
            ("確認中", NO_ENTRIES, NO_CHANGED),
            False,
            id="withdrawn",
        ),
        pytest.param(("A-1",), (), (), {"status": "完成"}, (), ("完成", NO_ENTRIES, NO_CHANGED), False, id="completed"),
    ],
)
def test_complete_settled_docs(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    state_root: Path,
    d1_targets: tuple[str, ...],
    d2_targets: tuple[str, ...],
    d3_targets: tuple[str, ...],
    doc: dict[str, object],
    completed: tuple[str, ...],
    expected_state: tuple[object, list[tuple[object, object]], object],
    *,
    written: bool,
) -> None:
    """決まった検討事項が指す確認中の資料だけを完成にする（正常系）。"""
    # 準備
    root = make_workspace(
        _decision(make_item, "D-1", "決定済み", *d1_targets),
        _decision(make_item, "D-2", "決定済み", *d2_targets),
        _decision(make_item, "D-3", "未決定", *d3_targets),
        make_item("A-1", **doc),
        bodies={"A-1.mark.md": "本文\n"},
        raw_files={"changes.yaml": "last_seq: 0\nsets: []\npending: {added: [], changed: []}\n"},
    )
    _write_record(root, state_root, '{"decisions": ["D-1", "D-3"]}')
    before = [_record_file(root, name).read_bytes() for name in ("docs.yaml", "changes.yaml")]
    # 実行
    result = _complete(root, state_root)
    # 検証
    assert result == DocCompletion(completed=completed, open_decisions=("D-3",))
    assert _doc_state(root) == expected_state
    after = [_record_file(root, name).read_bytes() for name in ("docs.yaml", "changes.yaml")]
    assert (after != before) is written


@pytest.mark.parametrize(
    ("decision_status", "expected"),
    [
        pytest.param("対象外", "完成", id="out_of_scope"),
        pytest.param("取り下げ", "完成", id="withdrawn"),
        pytest.param("要見直し", "確認中", id="review"),
    ],
)
def test_complete_settled_docs_when_settled_roles(
    make_workspace: MakeWorkspace, make_item: MakeItem, state_root: Path, decision_status: str, expected: str
) -> None:
    """対象外・取り下げも決まった検討事項として扱う（正常系）。"""
    # 準備
    root = make_workspace(
        _decision(make_item, "D-1", decision_status, "A-1"),
        make_item("A-1", status="確認中"),
        bodies={"A-1.mark.md": "本文\n"},
    )
    _write_record(root, state_root, '{"decisions": ["D-1"]}')
    # 実行
    _complete(root, state_root)
    # 検証
    assert as_dicts(_read_yaml(root, "docs.yaml")["items"])[0]["status"] == expected


def _settled_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """決定済みの D-1 が確認中の A-1 を指すワークスペースを作る。"""
    return make_workspace(
        _decision(make_item, "D-1", "決定済み", "A-1"),
        make_item("A-1", status="確認中"),
        bodies={"A-1.mark.md": "本文\n"},
    )


def test_complete_settled_docs_when_no_record(
    make_workspace: MakeWorkspace, make_item: MakeItem, state_root: Path
) -> None:
    """記録が無ければ、決まっている検討事項があっても変えない（正常系）。"""
    # 準備
    root = _settled_workspace(make_workspace, make_item)
    # 実行
    result = _complete(root, state_root)
    # 検証
    assert result == DocCompletion(completed=(), open_decisions=())


def _conflicting_save(times: int) -> Callable[..., dict[str, str | None]]:
    """始めの `times` 回だけ ConcurrentWriteError を送出し、後は本物を呼ぶ save_change を作る。"""
    left = [times]

    def _save(*args: object, **kwargs: object) -> dict[str, str | None]:
        """残りの回数だけ、ほかから書き換えられたとする。"""
        if left[0] > 0:
            left[0] -= 1
            msg = "docs.yaml"
            raise ConcurrentWriteError(msg)
        real: Callable[..., dict[str, str | None]] = save_change
        return real(*args, **kwargs)

    return _save


def test_complete_settled_docs_when_concurrent_once(
    make_workspace: MakeWorkspace, make_item: MakeItem, state_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1 回重なったら読み直して完成にする（正常系）。"""
    # 準備
    root = _settled_workspace(make_workspace, make_item)
    _write_record(root, state_root, '{"decisions": ["D-1"]}')
    monkeypatch.setattr(doc_completion, "save_change", _conflicting_save(1))
    # 実行
    result = _complete(root, state_root)
    # 検証
    assert result == DocCompletion(completed=("A-1",), open_decisions=())
    history = as_dict(as_dict(_read_yaml(root, "history.yaml")["items"])["A-1"])
    assert len(as_dicts(history["history"])) == 1


def _break_docs(root: Path, state_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """スキーマに合わない docs.yaml にする。"""
    _record_file(root, "docs.yaml").write_text("items:\n  - {id: A-1}\n", encoding="utf-8")


def _break_decisions(root: Path, state_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """YAML として読めない decisions.yaml にする。"""
    _record_file(root, "decisions.yaml").write_text(BROKEN_YAML, encoding="utf-8")


def _break_record(root: Path, state_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """壊れた記録にする。"""
    _write_record(root, state_root, "{")


def _always_conflict(root: Path, state_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """書き込みが 2 回ともほかの書き込みと重なるようにする。"""
    monkeypatch.setattr(doc_completion, "save_change", _conflicting_save(2))


@pytest.mark.parametrize(
    ("break_it", "reason"),
    [
        pytest.param(_break_docs, "docs.yaml: items[0]", id="docs_schema"),
        pytest.param(_break_decisions, "decisions.yaml: ", id="decisions_yaml"),
        pytest.param(_break_record, "open_decisions.json: decisions", id="record"),
        pytest.param(_always_conflict, "docs.yaml", id="concurrent_twice"),
    ],
)
def test_complete_settled_docs_when_skipped(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    state_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    break_it: Callable[[Path, Path, pytest.MonkeyPatch], None],
    reason: str,
) -> None:
    """判定できなければ変えずに理由を記録する（異常系）。"""
    # 準備
    root = _settled_workspace(make_workspace, make_item)
    _write_record(root, state_root, '{"decisions": ["D-1"]}')
    break_it(root, state_root, monkeypatch)
    paths = [_record_file(root, "docs.yaml"), _record_path(root, state_root)]
    before = [path.read_bytes() for path in paths]
    # 実行
    with caplog.at_level(logging.WARNING):
        result = _complete(root, state_root)
    # 検証
    assert result is None
    skipped = _skipped(caplog)
    assert len(skipped) == 1
    assert f"workspace_id={workspace_id_of(root)} reason=" in skipped[0].getMessage()
    assert reason in skipped[0].getMessage()
    assert "\n" not in skipped[0].getMessage()
    assert [path.read_bytes() for path in paths] == before


def test_add_open_decisions(make_workspace: MakeWorkspace, make_item: MakeItem, state_root: Path) -> None:
    """決まった検討事項を残したまま加え、削除されたものを除く（正常系）。"""
    # 準備
    root = make_workspace(_decision(make_item, "D-1", "決定済み"), _decision(make_item, "D-2", "未決定"))
    _write_record(root, state_root, '{"decisions": ["D-1", "D-9"]}')
    # 実行
    doc_completion.add_open_decisions(root, state_root=state_root)
    # 検証
    assert doc_completion.load_open_decisions(root, state_root=state_root) == ["D-1", "D-2"]


def test_add_open_decisions_when_broken(
    make_workspace: MakeWorkspace, make_item: MakeItem, state_root: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """壊れた記録は変えない（異常系）。"""
    # 準備
    root = make_workspace(_decision(make_item, "D-1", "未決定"))
    _write_record(root, state_root, "{")
    # 実行
    with caplog.at_level(logging.WARNING):
        doc_completion.add_open_decisions(root, state_root=state_root)
    # 検証
    assert _record_path(root, state_root).read_text(encoding="utf-8") == "{"
    assert len(_skipped(caplog)) == 1


@pytest.mark.parametrize(
    ("record", "expected_calls", "expected_rows"),
    [
        pytest.param('{"decisions": ["D-1"]}', 1, ["A-1", "D-9"], id="target"),
        pytest.param('{"decisions": []}', 0, [], id="no_target"),
    ],
)
def test_complete_settled_docs_when_record_prior(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    state_root: Path,
    record: str,
    expected_calls: int,
    expected_rows: list[str],
) -> None:
    """完成にする資料がある場合のみ、履歴を読み込む前に先の書き込みを記録する（正常系）。"""
    # 準備
    root = _settled_workspace(make_workspace, make_item)
    _write_record(root, state_root, record)
    _record_file(root, "history.yaml").write_text("items: {}\n", encoding="utf-8")
    calls: list[Workspace] = []

    def _record_prior(workspace: Workspace) -> Workspace:
        """呼ばれたことを記録し、D-9 の履歴を書き込む。"""
        calls.append(workspace)
        _record_file(root, "history.yaml").write_text("items: {D-9: {updated_by: external}}\n", encoding="utf-8")
        return workspace

    # 実行
    _complete(root, state_root, _record_prior)
    # 検証
    assert len(calls) == expected_calls
    assert sorted(as_dict(_read_yaml(root, "history.yaml")["items"])) == expected_rows
