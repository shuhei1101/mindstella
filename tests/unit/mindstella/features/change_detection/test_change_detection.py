"""change_detection.py（記録のファイルの書き換えの検知と履歴への記録）の単体テスト。"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
from typing import TYPE_CHECKING, Literal

import pytest
import yaml

from fakes import fake_like, ignoring_args
from json_values import as_dict, as_dicts, as_list
from mindstella.features.change_detection import change_detection
from mindstella.features.change_detection.build_gate import BuildGate
from mindstella.features.change_detection.change_detection import (
    ChangeDetector,
    ItemDiff,
    Snapshot,
    Writer,
)
from mindstella.features.sessions.claude_input import response_records
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    ResponseRecord,
    SessionCron,
)
from mindstella.integrations.project_index.project_index import ProjectIndexError
from mindstella.server import wiring
from mindstella.shared import store
from mindstella.shared.errors import ConcurrentWriteError, GitLockedError, WriteFailedError
from mindstella.shared.history import read_point
from mindstella.shared.state import SessionState, update_session
from mindstella.shared.workspace_id import workspace_id_for
from wait_helpers import set_waits
from workspace_fixtures import RECORD_DIR, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager
    from pathlib import Path

    from fixture_types import MakeItem, MakeWorkspace
    from mindstella.features.change_detection.types import EnterNotice

# 記録した日時
NOW = "2026-11-15T08:00:00+00:00"

# 時計の始まり（秒）と、外部の変更をまとめるまでの秒数を過ぎた時刻
CLOCK_START = 1000.0
CLOCK_AFTER_DELAY = 1060.0

# 重なった ID の貼り付ける文の始まり
DUPLICATE_PREFIX = "[mindstella] 同じ ID の項目が 2 件あります: D-1（decisions.yaml）"

# 組み立ての間に検知が待っていることを確認するまで置く秒数と、検知が終わるのを待つ上限秒数
BUILD_HOLD_SEC = 0.2
DETECT_TIMEOUT_SEC = 10.0

# 用語集を書き込む project-index のポート（テストでは呼び出しを差し替える）
PROJECT_INDEX_PORT = 18786

# 用語集の表を持つ資料の本文
GLOSSARY_BODY = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->\n\n| スキル | 説明 |\n| --- | --- |\n| 眠気 | 眠くする |\n\n<!-- /glossary -->\n'


_REAL_THREAD = threading.Thread


class _IdleThread:
    """start を呼んでも何もしないスレッドの代わり（poll はテストから呼ぶ）。"""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """引き渡した引数は使用しない。"""

    def start(self) -> None:
        """何もしない。"""

    def join(self, timeout: float | None = None) -> None:
        """何もしない。"""

    def is_alive(self) -> bool:
        """動いていないことを返す。"""
        return False


def _ignore_notice(_root: Path, _text: str) -> str | None:
    """宛先が無いものとして、何も入力しない。"""
    return None


def _records(root: Path) -> Path:
    """記録のフォルダを返却する。"""
    return root / RECORD_DIR


def _read(root: Path, name: str) -> object:
    """記録のフォルダの YAML を読み込む。無ければ None。"""
    path = _records(root) / name
    return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None


def _snapshot_dir(state_dir: Path, root: Path) -> Path:
    """そのワークスペースの前回の中身のフォルダを返却する。"""
    return state_dir / "workspaces" / workspace_id_for(root) / "snapshot"


def _started(
    root: Path,
    state_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    enter_notice: EnterNotice = _ignore_notice,
    on_changed: Callable[[], None] | None = None,
) -> ChangeDetector:
    """スレッドを起動せずに始めた変更の検知を返却する。"""
    monkeypatch.setattr(change_detection.threading, "Thread", _IdleThread)
    # 用語集の照合で project-index へつながないよう、用語集は空・書き込みは受け取るだけにする
    monkeypatch.setattr(change_detection, "list_terms", ignoring_args(lambda: []))
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "written"))
    detector = ChangeDetector(
        root,
        state_dir,
        threading.Lock(),
        enter_notice=enter_notice,
        has_background_work=wiring.has_background_work,
        on_changed=on_changed,
        project_index_port=PROJECT_INDEX_PORT,
    )
    detector.start()
    return detector


def _failing_once(record: Callable[..., None]) -> Callable[..., None]:
    """1 回目のみ書き込めないとし、2 回目からは元の記録を呼ぶ関数を作る。"""
    calls: list[str] = []

    def _record(*args: object, **kwargs: object) -> None:
        """1 回目は WriteFailedError を送出し、以後は記録する。"""
        calls.append("record")
        # 1 回目: 書き込めない
        if len(calls) == 1:
            msg = "書き込めませんでした: history.yaml（置き換えできません）"
            raise WriteFailedError(msg)
        record(*args, **kwargs)

    return _record


def _write_items(root: Path, name: str, *items: dict[str, object]) -> None:
    """種類の YAML を引き渡した項目で書き換える。"""
    write_yaml(_records(root) / name, {"items": list(items)})


def _snapshot(files: dict[str, str]) -> Snapshot:
    """Git の作業ツリーでない中身を作る。"""
    return Snapshot(files=files, git_head=None)


def _write_session(state_dir: Path, root: Path, session: SessionState | None) -> None:
    """そのワークスペースの session.json を配置する（None なら配置しない）。"""
    if session is not None:
        update_session(state_dir, workspace_id_for(root), lambda _: session)


def _set_git(
    monkeypatch: pytest.MonkeyPatch,
    *,
    lock: Callable[[], Path | None] = lambda: None,
    stopped: Callable[[], bool] = lambda: False,
    changed: frozenset[str] = frozenset(),
) -> None:
    """インデックスのロック・止まった操作・Git の操作で変わったファイルを差し替える。"""
    monkeypatch.setattr(change_detection.git_changes, "find_index_lock", ignoring_args(lock))
    monkeypatch.setattr(change_detection.git_changes, "has_stopped_operation", ignoring_args(stopped))
    monkeypatch.setattr(change_detection.git_changes, "files_changed_by_git", ignoring_args(lambda: changed))


def _not_work_tree(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
    """Git の作業ツリーでないときの git の結果を返却する。"""
    return subprocess.CompletedProcess(args=[str(arg) for arg in args], returncode=128, stdout="", stderr="not a git repository")


def test_start_when_no_snapshot(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """snapshot が無ければ今の中身で作り、記録しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    state_dir = tmp_path / "state"
    history_before = _read(root, "history.yaml")
    # 実行
    _started(root, state_dir, monkeypatch)
    # 検証
    assert (_snapshot_dir(state_dir, root) / "decisions.yaml").read_text(encoding="utf-8") == (
        _records(root) / "decisions.yaml"
    ).read_text(encoding="utf-8")
    assert _read(root, "history.yaml") == history_before
    assert _read(root, "changes.yaml") is None


def test_start_when_changed_while_stopped(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """snapshot と違えば外部の変更として記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="今の答え"))
    state_dir = tmp_path / "state"
    snapshot_dir = _snapshot_dir(state_dir, root)
    snapshot_dir.mkdir(parents=True)
    write_yaml(snapshot_dir / "decisions.yaml", {"items": [make_item("D-1", answer="前の答え")]})
    # 実行
    _started(root, state_dir, monkeypatch)
    # 検証
    assert as_dicts(as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])["D-1"])["history"])[0]["by"] == "external"


def _read_open_decisions(state_dir: Path, root: Path) -> object:
    """決まっていない検討事項の記録を読み込む。無ければ None。"""
    path = state_dir / "workspaces" / workspace_id_for(root) / "open_decisions.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _keep_open_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """記録の作成を差し替えない。"""


def _fail_open_decisions(monkeypatch: pytest.MonkeyPatch) -> None:
    """記録を書けないとする。"""

    def _ensure(*_args: object, **_kwargs: object) -> None:
        """書き込めないとして WriteFailedError を送出する。"""
        msg = "書き込めませんでした: open_decisions.json（置き換えできません）"
        raise WriteFailedError(msg)

    monkeypatch.setattr(change_detection, "ensure_open_decisions", _ensure)


@pytest.mark.parametrize(
    ("arrange", "expected"),
    [
        pytest.param(_keep_open_decisions, {"decisions": ["D-1"]}, id="created"),
        pytest.param(_fail_open_decisions, None, id="write_failed"),
    ],
)
def test_start_when_open_decisions(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    arrange: Callable[[pytest.MonkeyPatch], None],
    expected: dict[str, list[str]] | None,
) -> None:
    """決まっていない検討事項の記録を作り、書けなくても検知を始める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    arrange(monkeypatch)
    started: list[str] = []
    monkeypatch.setattr(_IdleThread, "start", ignoring_args(lambda: started.append("start")))
    # 実行
    _started(root, tmp_path / "state", monkeypatch)
    # 検証
    assert _read_open_decisions(tmp_path / "state", root) == expected
    assert started == ["start"]


def test_poll_when_external(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MindStella のセッションが応答の途中でなければ外部の変更として記録し、時間が過ぎたらまとめる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: Writer.EXTERNAL))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="ほかで書いた答え"))
    edited = (_records(root) / "decisions.yaml").read_text(encoding="utf-8")
    # 実行
    detector.poll()
    first_history = _read(root, "history.yaml")
    first_changes = _read(root, "changes.yaml")
    clock[0] = CLOCK_AFTER_DELAY
    detector.poll()
    # 検証
    assert as_dict(as_dict(as_dict(first_history)["items"])["D-1"])["updated_by"] == "external"
    assert as_dict(as_dict(first_changes)["pending"])["by"] == "external"
    changes = _read(root, "changes.yaml")
    assert as_dicts(as_dict(changes)["sets"])[0]["by"] == "external"
    assert as_dicts(as_dict(changes)["sets"])[0]["summary"] == "ほかのセッションの書き込み"
    assert as_dict(changes)["pending"] == {"added": [], "changed": []}
    assert (_records(root) / "decisions.yaml").read_text(encoding="utf-8") == edited


def test_poll_when_session(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """応答の途中の書き換えは ai の変更としてまとめない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: Writer.AI))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="応答の途中の答え"))
    # 実行
    detector.poll()
    clock[0] = CLOCK_AFTER_DELAY
    detector.poll()
    # 検証
    assert as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])["D-1"])["updated_by"] == "ai"
    changes = _read(root, "changes.yaml")
    assert as_dict(as_dict(changes)["pending"])["by"] == "ai"
    assert as_dict(changes)["sets"] == []


def test_detect(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """書き換えを間隔を待たずに記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: Writer.AI))
    changed: list[str] = []
    detector = _started(root, tmp_path / "state", monkeypatch, on_changed=lambda: changed.append("changed"))
    (root / "docs" / "A-1.mark.md").write_text("本文\n", encoding="utf-8")
    _write_items(root, "docs.yaml", make_item("A-1"))
    # 実行
    detector.detect()
    detector.detect()
    # 検証
    changes = as_dict(_read(root, "changes.yaml"))
    assert as_dict(changes["pending"])["added"] == ["A-1"]
    assert changes["body_check"] == {"waiting": [{"id": "A-1"}]}
    assert changed == ["changed"]


def test_detect_when_building(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """組み立ての間は比較せず、待つ間は書き換えの鍵を取らない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: Writer.EXTERNAL))
    detector = _started(root, tmp_path / "state", monkeypatch)
    history_before = _read(root, "history.yaml")
    _write_items(root, "decisions.yaml", make_item("D-1", answer="書き換えた答え"))
    waiting = _REAL_THREAD(target=detector.detect, daemon=True)
    # 実行
    with detector._gate.building():
        waiting.start()
        waiting.join(BUILD_HOLD_SEC)
        lock_taken = detector._write_lock.acquire(blocking=False)
        detector._write_lock.release()
        history_while_building = _read(root, "history.yaml")
    waiting.join(DETECT_TIMEOUT_SEC)
    # 検証
    assert lock_taken is True
    assert history_while_building == history_before
    assert waiting.is_alive() is False
    entries = as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])["D-1"])
    assert entries["updated_by"] == "external"


def _poll(detector: ChangeDetector, _root: Path) -> None:
    """間隔ごとの確認を 1 回実行する。"""
    detector.poll()


def _detect_now(_detector: ChangeDetector, root: Path) -> None:
    """ツールが呼ぶ検知を 1 回実行する。"""
    change_detection.detect_now(root)


@pytest.mark.parametrize(
    ("run", "expected"),
    [
        pytest.param(_poll, True, id="poll"),
        pytest.param(_detect_now, False, id="detect_now"),
    ],
)
def test_detect_wait_build(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    run: Callable[[ChangeDetector, Path], None],
    *,
    expected: bool,
) -> None:
    """間隔ごとの確認のみ、組み立てが始まるのを待つ（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="書き換えた答え"))
    waits: list[bool] = []
    comparing = BuildGate.comparing

    def _recording(gate: BuildGate, *, wait_build: bool) -> AbstractContextManager[None]:
        """引数を記録して元の関数を呼ぶ。"""
        waits.append(wait_build)
        return comparing(gate, wait_build=wait_build)

    monkeypatch.setattr(BuildGate, "comparing", _recording)
    # 実行
    run(detector, root)
    # 検証
    assert waits == [expected]


@pytest.mark.parametrize(
    ("running", "expected"), [pytest.param(True, 1, id="running"), pytest.param(False, 0, id="stopped")]
)
def test_detect_now(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    expected: int,
    *,
    running: bool,
) -> None:
    """動いている検知のみを実行する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    if not running:
        detector.stop()
    calls: list[str] = []
    monkeypatch.setattr(ChangeDetector, "detect", ignoring_args(lambda: calls.append("detect")))
    # 実行
    change_detection.detect_now(root)
    # 検証
    assert len(calls) == expected


def test_detect_now_when_unreadable(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """読み込めない本文があっても例外を送出せずにログに残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    _started(root, tmp_path / "state", monkeypatch)
    (root / "docs" / "A-1.mark.md").write_bytes(b"\x89PNG\r\n")
    # 実行
    with caplog.at_level(logging.ERROR):
        change_detection.detect_now(root)
    # 検証
    assert len(caplog.records) == 1
    assert "detect_failed" in caplog.records[0].getMessage()


def test_poll_when_git(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git の操作で変わったファイルは記録せず、前回の中身のみ置き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    state_dir = tmp_path / "state"
    _set_git(monkeypatch, changed=frozenset({".mindstella/decisions.yaml"}))
    detector = _started(root, state_dir, monkeypatch)
    history_before = _read(root, "history.yaml")
    _write_items(root, "decisions.yaml", make_item("D-1", answer="切り替えたブランチの答え"))
    # 実行
    detector.poll()
    # 検証
    assert _read(root, "history.yaml") == history_before
    assert _read(root, "changes.yaml") is None
    assert (_snapshot_dir(state_dir, root) / "decisions.yaml").read_text(encoding="utf-8") == (
        _records(root) / "decisions.yaml"
    ).read_text(encoding="utf-8")


def test_poll_when_git_and_written(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Git の操作で変わったファイルを除き、書き込みのみを記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _set_git(monkeypatch, changed=frozenset({".mindstella/decisions.yaml"}))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="切り替えたブランチの答え"))
    _write_items(root, "notes.yaml", make_item("N-1"))
    # 実行
    detector.poll()
    # 検証
    assert as_dict(as_dict(_read(root, "changes.yaml"))["pending"]) == {"added": ["N-1"], "changed": [], "by": "external"}


def test_poll_when_index_locked(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """インデックスのロックがある間は記録せず、無くなった後に記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="前の答え"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    locks: list[Path | None] = [lock]
    _set_git(monkeypatch, lock=lambda: locks[0])
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="ロックの間の答え"))
    # 実行
    detector.poll()
    while_locked = _read(root, "changes.yaml")
    locks[0] = None
    detector.poll()
    # 検証
    assert while_locked is None
    history = as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])["D-1"])["history"]
    assert [entry["before"] for entry in as_dicts(history)] == [{"answer": "前の答え"}]


def test_poll_when_index_locked_before_reading(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ロックがある間に始めた回では、中身と HEAD を読み込まない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    reads: list[str] = []
    monkeypatch.setattr(change_detection, "take_snapshot", ignoring_args(lambda: reads.append("read")))
    _write_items(root, "decisions.yaml", make_item("D-1", answer="切り替えの途中の答え"))
    # 実行
    detector.poll()
    # 検証
    assert reads == []


def test_poll_when_changed_while_reading(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """読み込みの間に checkout が終わった回は比較せず、次の回に切り替えの前の HEAD から判定する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _set_git(monkeypatch)
    heads = ["a" * 40]
    monkeypatch.setattr(change_detection.git_changes, "head_commit", ignoring_args(lambda: heads[0]))
    detector = _started(root, tmp_path / "state", monkeypatch)
    judged: list[tuple[object, object]] = []

    def _changed_by_git(_root: Path, paths: frozenset[str], **heads_of: object) -> frozenset[str]:
        """判定に使用した HEAD を記録し、全て Git の操作とする。"""
        judged.append((heads_of["before_head"], heads_of["after_head"]))
        return paths

    monkeypatch.setattr(change_detection.git_changes, "files_changed_by_git", _changed_by_git)
    read = change_detection.take_snapshot

    def _checkout_while_reading(target: Path, *, previous: Snapshot | None = None) -> tuple[Snapshot, list[str]]:
        """ファイルを読み込んだ後に checkout が終わり、HEAD のみ切り替えの後の値になる。"""
        monkeypatch.setattr(change_detection, "take_snapshot", read)
        heads[0] = "b" * 40
        result = read(target, previous=previous)
        _write_items(root, "decisions.yaml", make_item("D-1", answer="切り替えたブランチの答え"))
        return result

    monkeypatch.setattr(change_detection, "take_snapshot", _checkout_while_reading)
    _write_items(root, "notes.yaml", make_item("N-1"))
    # 実行
    detector.poll()
    first = list(judged)
    detector.poll()
    # 検証
    assert first == []
    assert judged == [("a" * 40, "b" * 40)]
    assert _read(root, "changes.yaml") is None


def test_poll_when_index_lock_remains(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """残ったロックは上限を過ぎたら待たず、ログを 1 回のみ残す（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    set_waits(monkeypatch, {"workspace.git": 10.0})
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    detector = _started(root, tmp_path / "state", monkeypatch)
    caplog.set_level(logging.WARNING)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="1 回目"))
    # 実行
    detector.poll()
    clock[0] = CLOCK_START + 9.9
    detector.poll()
    before_limit = _read(root, "changes.yaml")
    clock[0] = CLOCK_START + 10.0
    detector.poll()
    after_limit = as_dict(_read(root, "changes.yaml"))["last_seq"]
    _write_items(root, "decisions.yaml", make_item("D-1", answer="2 回目"))
    detector.poll()
    # 検証
    assert before_limit is None
    assert after_limit == 1
    assert as_dict(_read(root, "changes.yaml"))["last_seq"] == 2
    assert caplog.text.count("git_lock_timeout") == 1
    assert f"{lock} 10 秒（設定のキー: workspace.git.timeout_sec）" in caplog.text


def test_poll_when_index_lock_replaced(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """上限を過ぎた後でも、別のロックに変わっていれば待ち直す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    os.utime(lock, ns=(1, 1))
    _set_git(monkeypatch, lock=lambda: lock)
    set_waits(monkeypatch, {"workspace.git": 10.0})
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="1 回目"))
    detector.poll()
    clock[0] = CLOCK_START + 10.0
    detector.poll()
    os.utime(lock, ns=(2, 2))
    _write_items(root, "decisions.yaml", make_item("D-1", answer="2 回目"))
    # 実行
    detector.poll()
    # 検証
    assert as_dict(_read(root, "changes.yaml"))["last_seq"] == 1


@pytest.mark.parametrize(
    ("locked", "stopped"),
    [pytest.param(True, False, id="index_lock"), pytest.param(False, True, id="stopped_operation")],
)
def test_poll_when_glossary_during_git(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch, *, locked: bool, stopped: bool
) -> None:
    """Git の操作の途中は用語集を照合せず、再試行の間隔を過ぎるまで確認しない（正常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    monkeypatch.setattr(change_detection.threading, "Thread", _InlineThread)
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    busy = [True]
    checks: list[str] = []

    def _find_lock(*_args: object) -> Path | None:
        """確認したことを記録し、途中の間のみロックの場所を返却する。"""
        checks.append("lock")
        return tmp_path / "index.lock" if busy[0] and locked else None

    monkeypatch.setattr(change_detection.git_changes, "find_index_lock", _find_lock)
    monkeypatch.setattr(
        change_detection.git_changes, "has_stopped_operation", ignoring_args(lambda: busy[0] and stopped)
    )
    synced: list[str] = []
    monkeypatch.setattr(detector, "sync_glossary", lambda: synced.append("sync"))
    # 実行
    detector.poll()
    detector.poll()
    during = (list(checks), list(synced))
    busy[0] = False
    clock[0] += change_detection.GLOSSARY_RETRY_SEC
    detector.poll()
    # 検証
    assert during == (["lock"], [])
    assert synced == ["sync"]


def test_poll_when_unreadable(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """読み込めない種類の YAML は飛ばし、ログを 1 回だけ残す（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    history_before = _read(root, "history.yaml")
    caplog.set_level(logging.WARNING)
    # 実行
    (_records(root) / "decisions.yaml").write_text("items: [\n", encoding="utf-8")
    detector.poll()
    (_records(root) / "decisions.yaml").write_text("items: [{\n", encoding="utf-8")
    detector.poll()
    # 検証
    assert _read(root, "history.yaml") == history_before
    assert _read(root, "changes.yaml") is None
    assert caplog.text.count("unreadable: decisions.yaml") == 1


def test_poll_when_duplicate(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重なった ID の集まりが変わったときだけ貼り付ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    pasted: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        change_detection,
        "paste_duplicates",
        fake_like(change_detection.paste_duplicates)(lambda root, duplicates, enter_notice: pasted.append(duplicates)),
    )
    detector = _started(root, tmp_path / "state", monkeypatch)
    # 実行
    _write_items(root, "decisions.yaml", make_item("D-1"), make_item("D-1", title="同じ ID の検討事項"))
    detector.poll()
    _write_items(
        root, "decisions.yaml", make_item("D-1"), make_item("D-1", title="同じ ID の検討事項を直した")
    )
    detector.poll()
    # 検証
    assert pasted == [("D-1",)]
    assert detector.duplicate_ids() == ("D-1",)


def test_duplicate_ids_when_not_detected(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """重なった ID を求めるまで None を返却し、重なりが無いと分かった後は空を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="今の答え"))
    state_dir = tmp_path / "state"
    snapshot_dir = _snapshot_dir(state_dir, root)
    snapshot_dir.mkdir(parents=True)
    write_yaml(snapshot_dir / "decisions.yaml", {"items": [make_item("D-1", answer="前の答え")]})
    monkeypatch.setattr(change_detection, "record_diff", _failing_once(change_detection.record_diff))
    # 実行
    detector = _started(root, state_dir, monkeypatch)
    before = detector.duplicate_ids()
    detector.poll()
    after = detector.duplicate_ids()
    # 検証
    assert before is None
    assert after == ()


def test_accept_own_write(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """受け取った後の poll は自分の書き込みを記録せず、間に書き込まれたほかのファイルは記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("N-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "notes.yaml", make_item("N-1", content="ほかで書いたメモ"))
    _write_items(
        root, "decisions.yaml", make_item("D-1", options=[{"key": "A", "content": "書き換えた案"}])
    )
    written = (_records(root) / "decisions.yaml").read_text(encoding="utf-8")
    # 実行
    detector.accept_own_write({"decisions.yaml": written})
    detector.poll()
    # 検証
    rows = as_dict(as_dict(_read(root, "history.yaml"))["items"])
    assert "history" not in as_dict(rows["D-1"])
    assert len(as_list(as_dict(rows["N-1"])["history"])) == 1


def _rename_body(root: Path, make_item: MakeItem) -> None:
    """D-1 の本文を `docs/D-1.mark.md` へ移し替える（『記録の形式の移行』の書き換えの代わり）。"""
    docs = root / "docs"
    (docs / "D-1.md").rename(docs / "D-1.mark.md")
    _write_items(root, "decisions.yaml", make_item("D-1", body="../docs/D-1.mark.md"))


def test_rebase_snapshot(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """移し替えの後に検知を始めても記録しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", body="../docs/D-1.md"), bodies={"D-1.md": "本文\n"})
    state_dir = tmp_path / "state"
    snapshot_dir = _snapshot_dir(state_dir, root)
    (snapshot_dir / "docs").mkdir(parents=True)
    (snapshot_dir / "decisions.yaml").write_text(
        (_records(root) / "decisions.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (snapshot_dir / "docs" / "D-1.md").write_text("本文\n", encoding="utf-8")
    _rename_body(root, make_item)
    history_before = _read(root, "history.yaml")
    changes_before = _read(root, "changes.yaml")
    # 実行
    change_detection.rebase_snapshot(root, state_dir)
    _started(root, state_dir, monkeypatch)
    # 検証
    assert (snapshot_dir / "docs" / "D-1.mark.md").read_text(encoding="utf-8") == "本文\n"
    assert not (snapshot_dir / "docs" / "D-1.md").exists()
    assert _read(root, "history.yaml") == history_before
    assert _read(root, "changes.yaml") == changes_before


def test_rebase_snapshot_when_detecting(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """動いている検知の前回の中身も置き換える（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", body="../docs/D-1.md"), bodies={"D-1.md": "本文\n"})
    state_dir = tmp_path / "state"
    detector = _started(root, state_dir, monkeypatch)
    _rename_body(root, make_item)
    history_before = _read(root, "history.yaml")
    changes_before = _read(root, "changes.yaml")
    # 実行
    change_detection.rebase_snapshot(root, state_dir)
    detector.poll()
    # 検証
    assert _read(root, "history.yaml") == history_before
    assert _read(root, "changes.yaml") == changes_before


def test_take_snapshot(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """種類の YAML と本文を読み込み、読み込めないファイルは前回の中身で埋める（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        bodies={"D-1.mark.md": "本文\n"},
        raw_files={"notes.yaml": "items: [\n"},
    )
    previous = _snapshot({"notes.yaml": "items: []\n"})
    # 実行
    snapshot, unreadable = change_detection.take_snapshot(root, previous=previous, run=_not_work_tree)
    # 検証
    assert sorted(snapshot.files) == ["decisions.yaml", "docs/D-1.mark.md", "notes.yaml"]
    assert snapshot.files["notes.yaml"] == "items: []\n"
    assert snapshot.files["docs/D-1.mark.md"] == "本文\n"
    assert unreadable == ["notes.yaml"]
    assert snapshot.git_head is None


def test_changed_paths() -> None:
    """中身が違う・追加した・無くなったファイルの、ワークスペースの直下からのパスを返却する（正常系）。"""
    # 準備
    before = _snapshot({"decisions.yaml": "a", "tasks.yaml": "a", "docs/D-1.md": "a", "docs/D-2.md": "a"})
    after = _snapshot({"decisions.yaml": "b", "tasks.yaml": "a", "docs/D-1.md": "b", "docs/D-3.md": "a"})
    # 実行
    result = change_detection.changed_paths(before, after)
    # 検証
    assert result == {".mindstella/decisions.yaml", "docs/D-1.md", "docs/D-2.md", "docs/D-3.md"}


def test_accept_git_changes() -> None:
    """Git の操作で変わったファイルのみを、追加と削除を含めて今の中身にする（正常系）。"""
    # 準備
    before = Snapshot(files={"decisions.yaml": "a", "tasks.yaml": "a", "docs/D-1.md": "a"}, git_head="a" * 40)
    after = Snapshot(files={"decisions.yaml": "b", "tasks.yaml": "b", "docs/D-2.md": "b"}, git_head="b" * 40)
    git_paths = frozenset({".mindstella/decisions.yaml", "docs/D-1.md", "docs/D-2.md"})
    # 実行
    result = change_detection.accept_git_changes(before, after, git_paths)
    # 検証
    assert result.files == {"decisions.yaml": "b", "tasks.yaml": "a", "docs/D-2.md": "b"}


def test_diff_snapshots(make_item: MakeItem) -> None:
    """追加・変更・削除と、本文だけの変更を見分ける（正常系）。"""
    # 準備
    d1_before = make_item("D-1", answer="前の答え")
    d1_after = make_item("D-1", answer="今の答え")
    d2 = make_item("D-2", body="../docs/D-2.md")
    d3 = make_item("D-3")
    d4 = make_item("D-4")
    before = _snapshot(
        {
            "decisions.yaml": yaml.safe_dump({"items": [d1_before, d2, d3]}, allow_unicode=True),
            "docs/D-2.md": "前の本文\n",
        }
    )
    after = _snapshot(
        {
            "decisions.yaml": yaml.safe_dump({"items": [d1_after, d2, d4]}, allow_unicode=True),
            "docs/D-2.md": "今の本文\n",
        }
    )
    # 実行
    diff = change_detection.diff_snapshots(before, after)
    # 検証
    assert diff == ItemDiff(
        added=[("decisions", store.as_item(d4))],
        changed=[
            ("decisions", store.as_item(d1_before), store.as_item(d1_after), None, None),
            ("decisions", store.as_item(d2), store.as_item(d2), "前の本文\n", "今の本文\n"),
        ],
        removed=[("decisions", store.as_item(d3))],
    )


def test_diff_snapshots_when_same(make_item: MakeItem) -> None:
    """同じ中身なら違いが無い（正常系）。"""
    # 準備
    text = yaml.safe_dump({"items": [make_item("D-1")]}, allow_unicode=True)
    # 実行
    diff = change_detection.diff_snapshots(
        _snapshot({"decisions.yaml": text}), _snapshot({"decisions.yaml": text})
    )
    # 検証
    assert diff == ItemDiff(added=[], changed=[], removed=[])


@pytest.mark.parametrize(
    ("session", "alive", "expected"),
    [
        pytest.param(
            SessionState(session="s", status="running", started_at=NOW, responding=True),
            True,
            Writer.AI,
            id="responding_alive",
        ),
        pytest.param(
            SessionState(session="s", status="running", started_at=NOW, responding=True),
            False,
            Writer.EXTERNAL,
            id="responding_dead",
        ),
        pytest.param(None, True, Writer.EXTERNAL, id="no_session"),
    ],
)
def test_classify_writer(
    tmp_path: Path,
    session: SessionState | None,
    *,
    alive: bool,
    expected: Writer,
) -> None:
    """応答の途中と、それ以外を見分ける（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    root.mkdir()
    state_dir = tmp_path / "state"
    _write_session(state_dir, root, session)
    # 実行
    writer = change_detection.classify_writer(root, state_dir, alive=lambda _: alive, has_background_work=wiring.has_background_work)
    # 検証
    assert writer == expected


# 待っている作業
TASK = BackgroundTask(id="t1", name="調査", started_at=NOW)
CRON = SessionCron(id="c1", prompt="確認", schedule="*/15 * * * *", recurring=True, next_at=None)


@pytest.mark.parametrize(
    ("tasks", "crons", "alive", "expected"),
    [
        pytest.param((TASK,), (), True, Writer.AI, id="task"),
        pytest.param((), (CRON,), True, Writer.EXTERNAL, id="cron"),
        pytest.param((TASK,), (), False, Writer.EXTERNAL, id="task_dead"),
    ],
)
def test_classify_writer_when_background_waiting(
    tmp_path: Path,
    tasks: tuple[BackgroundTask, ...],
    crons: tuple[SessionCron, ...],
    *,
    alive: bool,
    expected: Writer,
) -> None:
    """バックグラウンドタスクの動作中のみ、セッションの変更にする（正常系）。"""
    # 準備
    root = tmp_path / "ws"
    root.mkdir()
    state_dir = tmp_path / "state"
    _write_session(state_dir, root, SessionState(session="s", status="running", started_at=NOW))
    response_records.write_response_record(
        state_dir,
        workspace_id_for(root),
        ResponseRecord(session="s", last_end=None, background_tasks=tasks, session_crons=crons),
    )
    # 実行
    writer = change_detection.classify_writer(root, state_dir, alive=lambda _: alive, has_background_work=wiring.has_background_work)
    # 検証
    assert writer == expected


@pytest.mark.parametrize(
    ("returncode", "stdout", "started_at", "expected"),
    [
        pytest.param(0, "4321\n", "100", True, id="alive"),
        pytest.param(1, "", "100", False, id="no_pane"),
        pytest.param(0, "4321\n", "200", False, id="restarted"),
        pytest.param(0, "", "100", False, id="blank_output"),
    ],
)
def test_session_alive(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str, started_at: str, *, expected: bool
) -> None:
    """ペインとプロセスの有無を見分ける（正常系）。"""
    # 準備
    session = {"pane": "%1", "socket": "/tmp/tmux-1000/default", "pid": 4321, "pid_started_at": "100"}
    monkeypatch.setattr(change_detection, "process_started_at", ignoring_args(lambda: started_at))

    def run(*args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        """tmux の結果を返却する。"""
        return subprocess.CompletedProcess(args=[str(arg) for arg in args], returncode=returncode, stdout=stdout, stderr="")

    # 実行
    result = change_detection.session_alive(session, run=run)
    # 検証
    assert result is expected


def test_record_diff(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """追加・変更・削除をそれぞれ記録する（正常系）。"""
    # 準備
    d1_before = make_item("D-1", answer="前の答え")
    root = make_workspace(
        d1_before,
        make_item("D-2", title="消した検討事項"),
        raw_files={"changes.yaml": "last_seq: 3\nsets: []\npending: {added: [], changed: []}\n"},
    )
    diff = ItemDiff(
        added=[("decisions", store.as_item(make_item("D-4")))],
        changed=[
            (
                "decisions",
                store.as_item(d1_before),
                store.as_item(make_item("D-1", answer="今の答え")),
                None,
                None,
            )
        ],
        removed=[("decisions", store.as_item(make_item("D-2", title="消した検討事項")))],
    )
    # 実行
    change_detection.record_diff(root, diff, "external", now=lambda: NOW)
    # 検証
    rows = as_dict(as_dict(_read(root, "history.yaml"))["items"])
    assert as_dict(rows["D-4"])["added_seq"] == 4
    assert as_dicts(as_dict(rows["D-1"])["history"])[0]["by"] == "external"
    assert as_dicts(as_dict(rows["D-1"])["history"])[0]["before"] == {"answer": "前の答え"}
    assert "D-2" not in rows
    assert as_dict(_read(root, "changes.yaml"))["pending"] == {
        "added": ["D-4"],
        "changed": ["D-1"],
        "removed": [
            {"id": "D-2", "kind": "decisions", "title": "消した検討事項", "seq": 6, "added_seq": 0}
        ],
        "by": "external",
    }


def test_record_diff_when_writer_differs(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """書き込んだ元が違う変更が入っていれば先にまとめる（正常系）。"""
    # 準備
    d1_before = make_item("D-1", answer="前の答え")
    root = make_workspace(
        d1_before,
        make_item("D-3"),
        raw_files={
            "changes.yaml": "last_seq: 3\nsets: []\npending: {added: [], changed: [D-3], by: ai}\n"
        },
    )
    diff = ItemDiff(
        added=[],
        changed=[
            (
                "decisions",
                store.as_item(d1_before),
                store.as_item(make_item("D-1", answer="今の答え")),
                None,
                None,
            )
        ],
        removed=[],
    )
    # 実行
    change_detection.record_diff(root, diff, "external", now=lambda: NOW)
    # 検証
    changes = _read(root, "changes.yaml")
    assert as_dicts(as_dict(changes)["sets"])[0]["summary"] == "まとめる前の AI の書き換え"
    assert as_dicts(as_dict(changes)["sets"])[0]["changed"] == ["D-3"]
    assert as_dict(changes)["pending"] == {"added": [], "changed": ["D-1"], "by": "external"}


def test_record_diff_keeps_unread_after_read_point(
    make_workspace: MakeWorkspace, make_item: MakeItem, valid_settings: dict[str, object]
) -> None:
    """前回参照した時点より後の回を残す（正常系）。"""
    # 準備
    entries = [
        {"seq": 5, "at": NOW, "by": "ai", "before": {"answer": "5 の前"}},
        {"seq": 3, "at": NOW, "by": "ai", "before": {"answer": "3 の前"}},
    ]
    d1_before = make_item("D-1", answer="今の前の答え", seq=5, history=entries)
    root = make_workspace(
        d1_before,
        settings={**valid_settings, "history_limit": 1},
        raw_files={"changes.yaml": "last_seq: 5\nread_seq: 1\nsets: []\npending: {added: [], changed: []}\n"},
    )
    read_point.save_read_seq(root, 4)
    diff = ItemDiff(
        added=[],
        changed=[
            (
                "decisions",
                store.as_item(d1_before),
                store.as_item(make_item("D-1", answer="今の答え")),
                None,
                None,
            )
        ],
        removed=[],
    )
    # 実行
    change_detection.record_diff(root, diff, "external", now=lambda: NOW)
    # 検証
    row = as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])["D-1"])
    assert [entry["seq"] for entry in as_dicts(row["history"])] == [6, 5]
    assert row["history_dropped_seq"] == 3


@pytest.mark.parametrize(
    ("before", "after", "bodies", "limit", "writer", "expected"),
    [
        pytest.param(None, {}, (None, "本文"), 5, "ai", True, id="added"),
        pytest.param(None, {"body": "../docs/A-1.html"}, (None, "本文"), 5, "ai", False, id="added-html"),
        pytest.param({}, {}, ("前", "後"), 5, "ai", True, id="body"),
        pytest.param({}, {"title": "変えた題"}, ("本文", "本文"), 5, "ai", False, id="title"),
        pytest.param({"body": "../docs/A-1.html"}, {}, ("本文", "本文"), 5, "ai", True, id="html-to-markdown"),
        pytest.param({}, {}, ("前", "後"), 0, "ai", True, id="no-history"),
        pytest.param({}, {}, ("前", "後"), 5, "external", False, id="external"),
    ],
)
def test_record_diff_when_body_waiting(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    before: dict[str, object] | None,
    after: dict[str, object],
    bodies: tuple[str | None, str],
    limit: int,
    writer: Literal["ai", "external"],
    *,
    expected: bool,
) -> None:
    """AI が Markdown の本文を追加・変更した項目のみを点検待ちにする（正常系）。"""
    # 準備
    item = store.as_item(make_item("A-1", **after))
    root = make_workspace(settings={**valid_settings, "history_limit": limit})
    diff = (
        ItemDiff(added=[("docs", item)], changed=[], removed=[])
        if before is None
        else ItemDiff(
            added=[], changed=[("docs", store.as_item(make_item("A-1", **before)), item, *bodies)], removed=[]
        )
    )
    # 実行
    change_detection.record_diff(root, diff, writer, now=lambda: NOW)
    # 検証
    waiting = {"waiting": [{"id": "A-1"}]} if expected else None
    assert as_dict(_read(root, "changes.yaml")).get("body_check") == waiting


def test_record_diff_when_waiting_removed(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """削除した項目を点検待ちから除く（正常系）。"""
    # 準備
    root = make_workspace(
        raw_files={
            "changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: []}\nbody_check: {waiting: [{id: A-1}]}\n"
        },
    )
    diff = ItemDiff(added=[], changed=[], removed=[("docs", store.as_item(make_item("A-1")))])
    # 実行
    change_detection.record_diff(root, diff, "external", now=lambda: NOW)
    # 検証
    assert "body_check" not in as_dict(_read(root, "changes.yaml"))


def test_find_duplicate_ids(make_item: MakeItem) -> None:
    """種類をまたいでも数える（正常系）。"""
    # 準備
    snapshot = _snapshot(
        {
            "decisions.yaml": yaml.safe_dump(
                {"items": [make_item("D-1"), make_item("D-1", title="同じ ID")]}, allow_unicode=True
            ),
            "notes.yaml": yaml.safe_dump({"items": [make_item("N-1")]}, allow_unicode=True),
        }
    )
    # 実行
    duplicates = change_detection.find_duplicate_ids(snapshot)
    # 検証
    assert duplicates == ("D-1",)


def test_paste_duplicates(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """重なった ID の文を 1 回入力し、入力できればログに残さない（正常系）。"""
    # 準備
    entered: list[tuple[Path, str]] = []

    def _enter(root: Path, text: str) -> str | None:
        """入力した文を記録する。"""
        entered.append((root, text))
        return None

    # 実行
    change_detection.paste_duplicates(tmp_path, ("D-1",), _enter)
    # 検証
    assert [root for root, _text in entered] == [tmp_path]
    assert entered[0][1].startswith(DUPLICATE_PREFIX)
    assert caplog.messages == []


def test_paste_duplicates_when_no_duplicates(tmp_path: Path) -> None:
    """重なった ID が無ければ入力しない（正常系）。"""
    # 準備
    entered: list[str] = []
    # 実行
    change_detection.paste_duplicates(tmp_path, (), lambda _root, text: entered.append(text))
    # 検証
    assert entered == []


def test_paste_duplicates_when_enter_failed(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """入力できなければ、ペインの ID と結果を警告のログに残す（異常系）。"""
    # 実行
    change_detection.paste_duplicates(tmp_path, ("D-1",), lambda _root, _text: "%3（failed）")
    # 検証
    assert len(caplog.messages) == 1
    assert caplog.messages[0].endswith("paste_failed: %3（failed）")


def _glossary_detector(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> tuple[ChangeDetector, Path]:
    """用語集の表を持つ資料 A-1 のワークスペースで始めた変更の検知を返却する。"""
    root = make_workspace()
    _write_items(root, "docs.yaml", {"id": "A-1", "title": "スキルの一覧", "doc_type": "文書", "status": "下書き", "body": "../docs/A-1.mark.md"})
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "A-1.mark.md").write_text(GLOSSARY_BODY, encoding="utf-8")
    detector = _started(root, tmp_path / "state", monkeypatch)
    return detector, root


def test_sync_glossary_when_written(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """表の行を用語集へ書き込み、照合を済ませる（正常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    calls: list[list[dict[str, object]]] = []
    monkeypatch.setattr(change_detection, "list_terms", ignoring_args(lambda: []))
    monkeypatch.setattr(change_detection, "write_docs", fake_like(change_detection.write_docs)(lambda port, source, cwd, operations: calls.append(operations) or "written"))
    # 実行
    detector.sync_glossary()
    # 検証
    assert len(calls) == 1
    assert [(operation["op"], as_dict(operation["data"])["title"], as_dict(operation["data"])["source_doc"]) for operation in calls[0]] == [("create", "眠気", "A-1")]
    assert detector._glossary_pending is False


def test_sync_glossary_when_nothing(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """変わる用語が無ければ書き込まない（正常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    calls: list[object] = []
    term = change_detection.TermRecord(item={"id": "G-1", "title": "眠気", "meaning": "眠くする", "source_doc": "A-1"}, version="v1")
    monkeypatch.setattr(change_detection, "list_terms", ignoring_args(lambda: [term]))
    monkeypatch.setattr(
        change_detection,
        "write_docs",
        fake_like(change_detection.write_docs)(
            lambda port, source, cwd, operations: calls.append((port, source, cwd, operations)) or "written"
        ),
    )
    # 実行
    detector.sync_glossary()
    # 検証
    assert calls == []
    assert detector._glossary_pending is False


def test_sync_glossary_when_conflict(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """断られたら書き込まずに次の回に照合をやり直す（正常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: CLOCK_START))
    monkeypatch.setattr(change_detection, "list_terms", ignoring_args(lambda: []))
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "conflict"))
    # 実行
    detector.sync_glossary()
    # 検証
    assert detector._glossary_pending is True
    assert detector._glossary_retry_at == CLOCK_START + change_detection.GLOSSARY_RETRY_SEC
    assert caplog.text.count("glossary_conflict: terms.yaml") == 1


def test_sync_glossary_when_unreachable(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """届かない間のログは 1 回だけで、届いたら書き込む（異常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: CLOCK_START))
    results: list[ProjectIndexError | list[object]] = [ProjectIndexError(None, "つながりません"), ProjectIndexError(None, "つながりません"), []]

    def _list_terms(*args: object) -> list[object]:
        result = results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(change_detection, "list_terms", _list_terms)
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "written"))
    # 実行
    detector.sync_glossary()
    detector.sync_glossary()
    detector.sync_glossary()
    # 検証
    assert caplog.text.count("glossary_unreachable: terms.yaml") == 1
    assert detector._glossary_pending is False
    assert detector._glossary_unreachable_logged is False


def test_sync_glossary_when_rejected(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """重なりでないエラーは同じ本文なら 1 回だけログに残す（異常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    caplog.set_level(logging.WARNING)
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: CLOCK_START))
    errors = [ProjectIndexError(422, "書き込めない配信元"), ProjectIndexError(422, "書き込めない配信元"), ProjectIndexError(422, "別の理由")]

    def _write_docs(*args: object) -> str:
        raise errors.pop(0)

    monkeypatch.setattr(change_detection, "list_terms", ignoring_args(lambda: []))
    monkeypatch.setattr(change_detection, "write_docs", _write_docs)
    # 実行
    detector.sync_glossary()
    detector.sync_glossary()
    detector.sync_glossary()
    # 検証
    assert caplog.text.count("glossary_rejected:") == 2
    assert detector._glossary_pending is True


class _InlineThread:
    """start を呼んだときに、別のスレッドを立てずにその場で実行するスレッドの代わり。"""

    def __init__(self, *, target: Callable[[], None], **_kwargs: object) -> None:
        """実行する処理を持つ。"""
        self._target = target

    def start(self) -> None:
        """その場で実行する。"""
        self._target()

    def is_alive(self) -> bool:
        """動いていないことを返す。"""
        return False


def test_poll_when_glossary_keeps_failing(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """照合が失敗し続けても、待ってからやり直し、同じ失敗は 1 回だけログに残す（異常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    monkeypatch.setattr(change_detection.threading, "Thread", _InlineThread)
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    reasons = ["同じ理由"]
    calls: list[str] = []

    def _sync() -> None:
        """今の理由の ValueError を送出する。"""
        calls.append(reasons[0])
        raise ValueError(reasons[0])

    monkeypatch.setattr(detector, "sync_glossary", _sync)
    # 実行
    with caplog.at_level(logging.WARNING):
        detector.poll()
        detector.poll()
        clock[0] += change_detection.GLOSSARY_RETRY_SEC
        detector.poll()
        clock[0] += change_detection.GLOSSARY_RETRY_SEC
        reasons[0] = "違う理由"
        detector.poll()
    # 検証
    assert calls == ["同じ理由", "同じ理由", "違う理由"]
    assert caplog.text.count("glossary_failed") == 2


# 照合の失敗をログに残した印
FAILED_MARK = ("ValueError", "同じ理由")


def _without_tables(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """照合する表を無くす。"""
    (root / "docs" / "A-1.mark.md").write_text("表の無い本文\n", encoding="utf-8")


def _without_changes(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """変わる用語が無いとする。"""
    monkeypatch.setattr(change_detection, "plan_glossary", ignoring_args(lambda: []))


def _written_terms(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """用語を書き込めたとする。"""
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "written"))


def _conflicting_terms(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """用語の書き込みが重なったとする。"""
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "conflict"))


@pytest.mark.parametrize(
    ("arrange", "expected"),
    [
        pytest.param(_without_tables, None, id="no_tables"),
        pytest.param(_without_changes, None, id="no_changes"),
        pytest.param(_written_terms, None, id="written"),
        pytest.param(_conflicting_terms, FAILED_MARK, id="conflict"),
    ],
)
def test_sync_glossary_resets_failed(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    arrange: Callable[[pytest.MonkeyPatch, Path], None],
    expected: tuple[str, str] | None,
) -> None:
    """照合に成功したら、同じ失敗を再びログに残せるようにする（正常系）。"""
    # 準備
    detector, root = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    arrange(monkeypatch, root)
    detector.poll()
    detector._glossary_failed_logged = FAILED_MARK
    # 実行
    detector.sync_glossary()
    # 検証
    assert detector._glossary_failed_logged == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("docs/A-1.mark.md", True, id="markdown_body"),
        pytest.param("terms.yaml", True, id="terms"),
        pytest.param("docs/A-2.html", False, id="html_body"),
        pytest.param("decisions.yaml", False, id="decisions"),
    ],
)
def test_touches_glossary(name: str, *, expected: bool) -> None:
    """資料・用語集・本文の変更だけを検出する（正常系）。"""
    # 準備
    before = _snapshot({"decisions.yaml": "items: []\n", "terms.yaml": "items: []\n", "docs/A-1.mark.md": "前\n", "docs/A-2.html": "<p>前</p>\n"})
    after = _snapshot({**before.files, name: "変えた\n"})
    # 実行・検証
    assert change_detection.touches_glossary(before, after) is expected


def test_sync_glossary_when_no_tables(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """用語集の表も表から登録した用語も無ければ project-index を呼ばない（正常系）。"""
    # 準備
    root = make_workspace()
    detector = _started(root, tmp_path / "state", monkeypatch)
    calls: list[object] = []
    monkeypatch.setattr(
        change_detection,
        "list_terms",
        fake_like(change_detection.list_terms)(lambda port, source, cwd: calls.append((port, source, cwd)) or []),
    )
    detector._glossary_pending = True
    # 実行
    detector.sync_glossary()
    # 検証
    assert calls == []
    assert detector._glossary_pending is False


def test_poll_when_glossary_slow(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """project-index の応答を待つ間も、照合のスレッドと別に書き換えを記録する（正常系）。"""
    # 準備（用語集の表を持つ資料と D-1 のワークスペースで、list_terms が合図まで返らない）
    detector, root = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1"))
    detector.poll()
    released = threading.Event()
    entered = threading.Event()

    def _slow_list_terms(*args: object) -> list[object]:
        entered.set()
        released.wait(10)
        return []

    monkeypatch.setattr(change_detection, "list_terms", _slow_list_terms)
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: Writer.EXTERNAL))
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "written"))
    monkeypatch.setattr(change_detection.threading, "Thread", _REAL_THREAD)
    detector._glossary_pending = True
    # 実行（照合のスレッドが待っている間に D-1 を書き換えて poll を呼ぶ）
    detector.poll()
    assert entered.wait(10)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="待ちの間に書いた答え"))
    detector.poll()
    history = _read(root, "history.yaml")
    released.set()
    assert detector._glossary_thread is not None
    detector._glossary_thread.join(10)
    # 検証
    assert as_dict(as_dict(as_dict(history)["items"])["D-1"])["updated_by"] == "external"


def test_sync_glossary_when_changed_during(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """照合の途中に照合が要る書き換えがあれば、書き込んでも次の回で照合し直す（正常系）。"""
    # 準備
    detector, _ = _glossary_detector(tmp_path, make_workspace, monkeypatch)

    def _list_terms(*args: object) -> list[object]:
        detector._glossary_generation += 1
        return []

    monkeypatch.setattr(change_detection, "list_terms", _list_terms)
    monkeypatch.setattr(change_detection, "write_docs", ignoring_args(lambda: "written"))
    # 実行
    detector.sync_glossary()
    # 検証
    assert detector._glossary_pending is True


def _history_of(root: Path, item_id: str) -> dict[str, object]:
    """項目の履歴の行を返却する。"""
    return as_dict(as_dict(as_dict(_read(root, "history.yaml"))["items"])[item_id])


def _fix_clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """時計を、返却した並びの先頭の値に差し替える。"""
    clock = [CLOCK_START]
    monkeypatch.setattr(change_detection.time, "monotonic", fake_like(change_detection.time.monotonic)(lambda: clock[0]))
    return clock


@pytest.mark.parametrize(
    ("writer", "expected"),
    [pytest.param(Writer.EXTERNAL, "external", id="external"), pytest.param(Writer.AI, "ai", id="ai")],
)
def test_record_prior_writes(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    writer: Writer,
    expected: str,
) -> None:
    """未記録の YAML と本文の書き換えを、判定した書き込み元で記録し、比べた時点の本文を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="前の答え"), make_item("A-1"), bodies={"A-1.mark.md": "前の本文\n"})
    detector = _started(root, tmp_path / "state", monkeypatch)
    monkeypatch.setattr(change_detection, "classify_writer", ignoring_args(lambda: writer))
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    (root / "docs" / "A-1.mark.md").write_text("先の本文\n", encoding="utf-8")
    # 実行
    bodies = detector.record_prior_writes()
    # 検証
    assert dict(bodies) == {"docs/A-1.mark.md": "先の本文\n"}
    decision = _history_of(root, "D-1")
    assert decision["updated_by"] == expected
    assert as_dicts(decision["history"])[0]["before"] == {"answer": "前の答え"}
    assert _history_of(root, "A-1")["updated_by"] == expected


def test_record_prior_writes_when_detected_after(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """記録した書き込みは後の検知で重複して記録せず、書き換えの通知は行う（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    notified: list[str] = []
    detector = _started(root, tmp_path / "state", monkeypatch, on_changed=lambda: notified.append("changed"))
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    detector.record_prior_writes()
    # 実行
    detector.poll()
    # 検証
    assert len(as_list(_history_of(root, "D-1")["history"])) == 1
    assert notified == ["changed"]


def test_record_prior_writes_when_not_changed(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """書き換えのマーカーが同じなら、ファイルを読み込まずに前回の本文を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    detector = _started(root, tmp_path / "state", monkeypatch)
    reads: list[str] = []
    monkeypatch.setattr(change_detection, "take_snapshot", ignoring_args(lambda: reads.append("read")))
    before = _read(root, "history.yaml")
    # 実行
    bodies = detector.record_prior_writes()
    # 検証
    assert dict(bodies) == {"docs/A-1.mark.md": "本文\n"}
    assert reads == []
    assert _read(root, "history.yaml") == before


def test_record_prior_writes_when_git_changed(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git の操作で変わったファイルは記録しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _set_git(monkeypatch, changed=frozenset({f"{RECORD_DIR}/decisions.yaml"}))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="切り替えた後の答え"))
    # 実行
    detector.record_prior_writes()
    # 検証
    assert _read(root, "changes.yaml") is None


def test_record_prior_writes_when_external_aborted(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """外部の変更を記録した後に何も書き込まなくても、時間が過ぎたら外部の変更のまとまりにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    clock = _fix_clock(monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    detector.record_prior_writes()
    # 実行
    clock[0] = CLOCK_AFTER_DELAY
    detector.poll()
    # 検証
    sets = as_dicts(as_dict(_read(root, "changes.yaml"))["sets"])
    assert [(row["by"], row["changed"]) for row in sets] == [("external", ["D-1"])]


def test_record_prior_writes_when_glossary(
    tmp_path: Path, make_workspace: MakeWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    """本文の用語集の表が変わっていれば、用語集の照合も予約する（正常系）。"""
    # 準備
    detector, root = _glossary_detector(tmp_path, make_workspace, monkeypatch)
    detector._glossary_pending = False
    (root / "docs" / "A-1.mark.md").write_text(GLOSSARY_BODY.replace("眠くする", "眠らせる"), encoding="utf-8")
    # 実行
    detector.record_prior_writes()
    # 検証
    assert detector._glossary_pending is True


def test_record_prior_writes_when_index_locked(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未記録の書き込みがある間にロックがあれば、記録せずに待つ合図を送出する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    # 実行・検証
    with pytest.raises(GitLockedError, match=r"index\.lock"):
        detector.record_prior_writes()
    assert _read(root, "changes.yaml") is None


def test_record_prior_writes_when_index_locked_without_changes(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ロックがあっても、中身が前回と同じなら待たせない（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    detector = _started(root, tmp_path / "state", monkeypatch)
    os.utime(root / "docs" / "A-1.mark.md", (1, 1))
    # 実行
    bodies = detector.record_prior_writes()
    # 検証
    assert dict(bodies) == {"docs/A-1.mark.md": "本文\n"}


def test_record_prior_writes_when_index_lock_remains(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """待つ上限を過ぎた同じロックは無いものとし、次の書き込みを待たせない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    set_waits(monkeypatch, {"workspace.git": 10.0})
    clock = _fix_clock(monkeypatch)
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    with pytest.raises(GitLockedError):
        detector.record_prior_writes()
    clock[0] = CLOCK_START + 10.0
    # 実行
    detector.record_prior_writes()
    # 検証
    assert _history_of(root, "D-1")["updated_by"] == "external"


def test_ignoring_index_lock(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """中ではロックがあっても記録し、抜けた後は再び待つ合図を送出する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock = tmp_path / "index.lock"
    lock.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock)
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    # 実行
    with detector.ignoring_index_lock():
        detector.record_prior_writes()
    # 検証
    assert _history_of(root, "D-1")["updated_by"] == "external"
    _write_items(root, "decisions.yaml", make_item("D-1", answer="次の答え"))
    with pytest.raises(GitLockedError):
        detector.record_prior_writes()


def test_record_prior_writes_when_changed_while_reading(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """読み込みの間に書き換わったら、記録せずに競合とする（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    real = change_detection.take_snapshot

    def _take(target: Path, *, previous: Snapshot | None = None) -> tuple[Snapshot, list[str]]:
        """読み込んだ直後に、ほかが書き込んだ状態にする。"""
        taken = real(target, previous=previous)
        _write_items(root, "decisions.yaml", make_item("D-1", answer="読み込みの間に書いた長い答え"))
        return taken

    monkeypatch.setattr(change_detection, "take_snapshot", _take)
    # 実行・検証
    with pytest.raises(ConcurrentWriteError):
        detector.record_prior_writes()
    assert _read(root, "changes.yaml") is None


def test_record_prior_writes_when_write_fails(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """履歴に書き込めなければ例外を送出し、次の呼び出しで記録する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    detector = _started(root, tmp_path / "state", monkeypatch)
    monkeypatch.setattr(change_detection, "record_diff", _failing_once(change_detection.record_diff))
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    # 実行・検証
    with pytest.raises(WriteFailedError, match=r"history\.yaml"):
        detector.record_prior_writes()
    detector.record_prior_writes()
    assert _history_of(root, "D-1")["updated_by"] == "external"


def test_record_prior(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """検知が動いていれば先の書き込みを記録し、比べた時点の本文を加える（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    _started(root, tmp_path / "state", monkeypatch)
    (root / "docs" / "A-1.mark.md").write_text("先の本文\n", encoding="utf-8")
    # 実行
    result = change_detection.record_prior(store.load_workspace(root))
    # 検証
    assert result.bodies == {"docs/A-1.mark.md": "先の本文\n"}
    assert _history_of(root, "A-1")["updated_by"] == "external"


def test_record_prior_when_not_detecting(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """検知が動いていなければ、ワークスペースをそのまま返却する（正常系）。"""
    # 準備
    workspace = store.load_workspace(make_workspace(make_item("D-1")))
    # 実行
    result = change_detection.record_prior(workspace)
    # 検証
    assert result is workspace


def test_record_prior_when_unreadable(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """UTF-8 として読み込めない本文があれば、ログに残して記録を省略する（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"})
    _started(root, tmp_path / "state", monkeypatch)
    (root / "docs" / "A-1.mark.md").write_bytes(b"\x89PNG\r\n")
    workspace = store.load_workspace(root)
    # 実行
    with caplog.at_level(logging.ERROR):
        result = change_detection.record_prior(workspace)
    # 検証
    assert result is workspace
    assert ["record_prior_failed" in record.getMessage() for record in caplog.records] == [True]


def _locked_times(times: int, calls: list[bool], lock: threading.Lock) -> Callable[[], str]:
    """始めの times 回は待つ合図を送出し、その後は結果を返却する処理を作る。呼ばれたときに鍵を持つかを calls に記録する。"""

    def _write() -> str:
        """鍵の有無を記録し、回数で分ける。"""
        calls.append(lock.locked())
        # 決めた回数まで: Git の操作の途中とする
        if len(calls) <= times:
            msg = "/x/index.lock"
            raise GitLockedError(msg)
        return "written"

    return _write


def test_run_write(tmp_path: Path) -> None:
    """鍵を取った中で 1 回呼び、結果を返却する（正常系）。"""
    # 準備
    lock = threading.Lock()
    calls: list[bool] = []
    # 実行
    result = change_detection.run_write(tmp_path, lambda: lock, _locked_times(0, calls, lock))
    # 検証
    assert (result, calls, lock.locked()) == ("written", [True], False)


def test_run_write_when_locked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ロックがある間は鍵を解除して待ち、無くなったら鍵を取り直して初めから呼ぶ（正常系）。"""
    # 準備
    lock = threading.Lock()
    calls: list[bool] = []
    waits: list[bool] = []
    _fix_clock(monkeypatch)
    _set_git(monkeypatch, lock=lambda: tmp_path / "index.lock" if len(waits) < 2 else None)
    monkeypatch.setattr(change_detection.time, "sleep", ignoring_args(lambda: waits.append(lock.locked())))
    # 実行
    result = change_detection.run_write(tmp_path, lambda: lock, _locked_times(1, calls, lock))
    # 検証
    assert (result, calls) == ("written", [True, True])
    assert waits == [False, False]


def test_run_write_when_lock_remains(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ロックが上限まで残れば、無いものとして記録し、書き込みを続ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    lock_file = tmp_path / "index.lock"
    lock_file.write_text("", encoding="utf-8")
    _set_git(monkeypatch, lock=lambda: lock_file)
    set_waits(monkeypatch, {"workspace.git": 10.0})
    clock = _fix_clock(monkeypatch)

    def _sleep(seconds: float) -> None:
        """時計を進め、待つたびに別のロックになった状態にする。"""
        clock[0] += seconds
        os.utime(lock_file, (clock[0], clock[0]))

    monkeypatch.setattr(change_detection.time, "sleep", _sleep)
    detector = _started(root, tmp_path / "state", monkeypatch)
    _write_items(root, "decisions.yaml", make_item("D-1", answer="先の答え"))
    write_lock = threading.Lock()
    # 実行
    change_detection.run_write(root, lambda: write_lock, detector.record_prior_writes)
    # 検証
    assert _history_of(root, "D-1")["updated_by"] == "external"
    assert clock[0] == CLOCK_START + 10.0


def test_run_write_when_error(tmp_path: Path) -> None:
    """ほかの例外は、やり直さずにそのまま送出し、鍵を解除する（異常系）。"""
    # 準備
    lock = threading.Lock()
    calls: list[str] = []

    def _write() -> None:
        """書き込めないとする。"""
        calls.append("write")
        msg = "書き込めませんでした"
        raise WriteFailedError(msg)

    # 実行・検証
    with pytest.raises(WriteFailedError, match="書き込めませんでした"):
        change_detection.run_write(tmp_path, lambda: lock, _write)
    assert (calls, lock.locked()) == (["write"], False)


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        pytest.param({}, 0.25, id="default"),
        pytest.param({"MINDSTELLA_CHANGE_POLL_INTERVAL_SEC": "30"}, 30.0, id="env"),
    ],
)
def test_run_when_poll_interval(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
    env: dict[str, str],
    expected: float,
) -> None:
    """確認する間隔を環境変数で変更できる（正常系）。"""
    # 準備
    monkeypatch.setattr(change_detection.os, "environ", env)
    detector = _started(make_workspace(make_item("D-1")), tmp_path / "state", monkeypatch)
    waits: list[float] = []

    def _wait(timeout: float | None = None) -> bool:
        """待つ秒数を記録し、止める合図が立ったとする。"""
        waits.append(timeout or 0.0)
        return True

    monkeypatch.setattr(detector._stop, "wait", _wait)
    # 実行
    detector._run()
    # 検証
    assert waits == [expected]
