"""startup.py（常駐サーバーの起動時の照合）の単体テスト。"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast, override

import pytest
import yaml
from mindstella.features import workspaces
from mindstella.features.migration import migrator
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.preview import serve
from mindstella.integrations import notify
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import (
    ProjectIndexError,
    ProjectIndexUnreachableError,
)
from mindstella.server import startup
from mindstella.shared.errors import ApiError, StepFailedError, WorkspaceIdConflictError
from mindstella.shared.workspace_id import workspace_id_of

from context_fixtures import FakeContext
from fakes import fake_like, ignoring_args
from json_values import as_dict
from mindstella.shared import readme, state, versions
from mindstella.shared.plugin_paths import PLUGIN_ROOT

if TYPE_CHECKING:
    from fixture_types import MakeItem, MakeWorkspace, PatchPluginVersion, SnapshotTree

# 記録を見分けるロガーの名前
LOGGER_NAME = "mindstella.startup"

# テストのワークスペースの ID
WORKSPACE_A = "mindstella-家計簿-3f2a9c"
WORKSPACE_B = "mindstella-台本-7b1e04"
WORKSPACE_C = "mindstella-旅行-0c9d55"


def _context(state_root: Path, rows: list[dict[str, object]] | None = None) -> FakeContext:
    """起動時の照合に引き渡す常駐サーバーの文脈の代わりを作る。rows はグローバルの設定のファイルの配信元の行。"""
    if rows is None:
        return FakeContext(state_root=state_root, pi_port=1)
    return FakeContext(state_root=state_root, pi_port=1, settings_file=_write_sources(state_root, rows))


def _write_sources(folder: Path, rows: list[dict[str, object]]) -> Path:
    """配信元の行を持つグローバルの設定のファイルを folder に書き、パスを返却する。"""
    path = folder / "settings.yaml"
    path.write_text(yaml.safe_dump({"sources": rows}, allow_unicode=True), encoding="utf-8")
    return path


def _row(source_id: str, config: str, *, outside_read: bool = True) -> dict[str, object]:
    """グローバルの設定のファイルの配信元の行を作る。"""
    return {"id": source_id, "config": config, "outside_read": outside_read}


def _current_agent_flows_config() -> str:
    """起動した常駐サーバーのプラグインの、エージェントフローの配信の設定のパスを返却する。"""
    return str(PLUGIN_ROOT / workspaces.AGENT_FLOWS_CONFIG)


def _errors(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """起動時の照合のロガーが出した、指定のレベルの記録を返却する。"""
    return [r for r in caplog.records if r.name == LOGGER_NAME and r.levelno == level]


def _skipped(caplog: pytest.LogCaptureFixture, step: str) -> list[logging.LogRecord]:
    """隔てた起動で指定の処理を飛ばした `INFO` の記録を返却する。"""
    return [r for r in _errors(caplog, logging.INFO) if getattr(r, "step", None) == step]


def test_reconcile_before_listen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """決まりの確認・再作成の後に、残った途中の記録・落ちたものの順に照合する（正常系）。"""
    # 準備
    called: list[str] = []
    monkeypatch.setattr(startup.prompt_files, "has_old_rules", ignoring_args(lambda: called.append("rules") or False))
    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: called.append("rebuild")))
    monkeypatch.setattr(startup.sessions, "reconcile_interrupted", ignoring_args(lambda: called.append("interrupted") or 2))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", ignoring_args(lambda: called.append("watch") or 1))
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert called == ["rules", "rebuild", "interrupted", "watch"]
    counts = [getattr(r, "crashed", None) for r in caplog.records if r.getMessage() == "mindstella.startup.reconciled"]
    assert counts == [3]


@pytest.mark.parametrize(
    ("content", "count"),
    [
        pytest.param("rules:\n  - content: a\n", 1, id="one_rule"),
        pytest.param("rules: []\n", 0, id="no_rules"),
        pytest.param(None, 0, id="missing"),
    ],
)
def test_reconcile_before_listen_when_old_rules_remain(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    snapshot_tree: SnapshotTree,
    content: str | None,
    count: int,
) -> None:
    """前のバージョンの決まりが残っていれば記録し、ファイルを作らない・変えない（正常系）。"""
    # 準備
    config_home = tmp_path / "config"
    path = config_home / "mindstella" / "rules.yaml"
    path.parent.mkdir(parents=True)
    if content is not None:
        path.write_text(content, encoding="utf-8")
    before = snapshot_tree(config_home)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_home))
    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: None))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", ignoring_args(lambda: 0))
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    messages = [record.getMessage() for record in _errors(caplog, logging.WARNING)]
    remains = [message for message in messages if message.startswith("mindstella.startup.old_rules_remain")]
    assert len(remains) == count
    assert all(word in message for message in remains for word in (str(path), "session-prompts.md", "turn-prompts.md"))
    assert snapshot_tree(config_home) == before


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), (None, False), ("", False), ("0", False), ("true", False)],
)
def test_is_isolated(value: str | None, *, expected: bool) -> None:
    """`1` のときだけ真を返す（正常系）。"""
    # 準備
    environ = {} if value is None else {startup.ISOLATED_ENV: value}
    # 実行・検証
    assert startup.is_isolated(environ) is expected


def test_reconcile_before_listen_when_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """隔てた起動では再作成を飛ばして照合する（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ISOLATED", "1")
    called: list[str] = []
    monkeypatch.setattr(startup.prompt_files, "has_old_rules", ignoring_args(lambda: called.append("rules") or False))
    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: called.append("rebuild")))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", ignoring_args(lambda: called.append("watch") or 0))
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert called == ["rules", "watch"]
    assert len(_skipped(caplog, "rebuild_ids")) == 1


def test_reconcile_before_listen_when_ids_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ID の一覧が読み込めなければ照合を飛ばして戻る（正常系）。"""
    # 準備
    ids_file = tmp_path / state.IDS_FILE
    ids_file.write_text("ids: [a, b\n", encoding="utf-8")
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert [r.getMessage() for r in _errors(caplog, logging.ERROR)] == [
        "mindstella.startup.ids_unreadable",
        "mindstella.startup.gate_skipped",
    ]
    assert ids_file.read_text(encoding="utf-8") == "ids: [a, b\n"


def test_reconcile_before_listen_when_ids_unreadable_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """ID の一覧を読めない記録は traceback を付けずに 1 件（正常系）。"""
    # 準備
    (tmp_path / state.IDS_FILE).write_text("ids: [a, b\n", encoding="utf-8")
    monkeypatch.setattr(startup.prompt_files, "has_old_rules", ignoring_args(lambda: False))
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    records = [r for r in _errors(caplog, logging.ERROR) if r.getMessage() == "mindstella.startup.ids_unreadable"]
    assert len(records) == 1
    assert records[0].exc_info is None
    assert "line 1, column 6" in str(getattr(records[0], "reason", ""))


def test_reconcile_before_listen_when_rebuild_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """作り直しが失敗しても照合して戻る（正常系）。"""
    # 準備
    watched: list[object] = []

    def fail(ctx: object) -> None:
        """workspaces.yaml を書き込めなかったことにする。"""
        msg = "書けません"
        raise OSError(msg)

    monkeypatch.setattr(startup, "rebuild_ids_if_missing", fail)
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", fake_like(startup.sessions.watch_crashes_once)(lambda ctx: watched.append(ctx) or 0))
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert len(watched) == 1
    assert len(_errors(caplog, logging.ERROR)) == 1


def test_reconcile_before_listen_when_watch_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """照合が想定外の例外で失敗しても戻る（正常系）。"""
    # 準備
    def fail(ctx: object) -> int:
        """workspaces.yaml を読み込めなかったことにする。"""
        msg = "読めません"
        raise PermissionError(msg)

    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: None))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", fail)
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert len(_errors(caplog, logging.ERROR)) == 1


def test_reconcile_before_listen_when_reconcile_interrupted_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """残った途中の記録の照合が想定外の例外で失敗しても戻る（正常系）。"""
    # 準備
    def fail(ctx: object) -> int:
        """workspaces.yaml を読み込めなかったことにする。"""
        msg = "読めません"
        raise PermissionError(msg)

    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: None))
    monkeypatch.setattr(startup.sessions, "reconcile_interrupted", fail)
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert [r.getMessage() for r in _errors(caplog, logging.ERROR)] == ["mindstella.startup.reconcile_failed"]


def test_rebuild_ids_if_missing(tmp_path: Path) -> None:
    """一覧が無ければ、グローバルの設定のファイルのワークスペースの行の ID で作る（正常系）。"""
    # 準備
    ctx = _context(
        tmp_path,
        [
            _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml"),
            _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
            _row(WORKSPACE_B, "/w/b/.mindstella/dev-docs.yaml"),
        ],
    )
    # 実行
    result = startup.rebuild_ids_if_missing(ctx)
    # 検証
    assert result == 2
    assert state.read_ids(tmp_path) == [WORKSPACE_A, WORKSPACE_B]


def test_rebuild_ids_if_missing_when_ids_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一覧があればグローバルの設定のファイルを参照しない（正常系）。"""
    # 準備
    called: list[Path] = []
    (tmp_path / state.IDS_FILE).write_text(f"ids:\n  - {WORKSPACE_A}\n", encoding="utf-8")
    monkeypatch.setattr(
        project_index,
        "read_source_rows",
        fake_like(project_index.read_source_rows)(lambda settings_path: called.append(settings_path) or []),
    )
    # 実行
    result = startup.rebuild_ids_if_missing(_context(tmp_path))
    # 検証
    assert result is None
    assert called == []
    assert state.read_ids(tmp_path) == [WORKSPACE_A]


@pytest.mark.parametrize(
    "settings_text",
    [
        pytest.param(None, id="missing"),
        pytest.param("sources: [a, b\n", id="broken"),
        pytest.param("sources: {}\n", id="not_list"),
    ],
)
def test_rebuild_ids_if_missing_when_settings_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, settings_text: str | None
) -> None:
    """グローバルの設定のファイルを参照できなければ作らない（正常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path, settings_file=_settings_with(tmp_path, settings_text))
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.rebuild_ids_if_missing(ctx)
    # 検証
    assert result is None
    assert not (tmp_path / state.IDS_FILE).exists()
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.rebuild_skipped")) == 1


def _settings_with(folder: Path, text: str | None) -> Path:
    """text を中身にしたグローバルの設定のファイルのパスを返却する（None ならファイルを作らない）。"""
    path = folder / "settings.yaml"
    if text is not None:
        path.write_text(text, encoding="utf-8")
    return path


def test_workspace_ids() -> None:
    """ワークスペースの行だけを並び順で返却する（正常系）。"""
    # 準備
    rows: list[object] = [
        _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml", outside_read=True),
        _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
        _row("knowledge", "/k/dev-docs.yaml"),
        _row(WORKSPACE_C, "/w/c/.mindstella/dev-docs.yaml", outside_read=False),
        {"id": "no-config"},
        "not-a-row",
    ]
    # 実行
    result = startup.workspace_ids(rows)
    # 検証
    assert result == [WORKSPACE_A, WORKSPACE_C]


def test_workspace_ids_when_config_list() -> None:
    """config が並びの行は先頭の要素で見分ける（正常系）。"""
    # 準備
    rows: list[object] = [
        {"id": WORKSPACE_A, "config": ["/w/a/.mindstella/project-index.yaml"], "outside_read": True},
        {
            "id": "mindstella-agent-flows",
            "config": ["/p/agent-flows/project-index.yaml"],
            "outside_read": True,
        },
    ]
    # 実行
    result = startup.workspace_ids(rows)
    # 検証
    assert result == [WORKSPACE_A]


def test_workspace_ids_when_legacy_config() -> None:
    """移し替えの前の名前の行もワークスペースの行として返却する（正常系）。"""
    # 準備
    rows: list[object] = [
        _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml"),
        _row(WORKSPACE_B, "/w/b/.mindstella/project-index.yaml"),
        _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
    ]
    # 実行
    result = startup.workspace_ids(rows)
    # 検証
    assert result == [WORKSPACE_A, WORKSPACE_B]


def test_check_agent_flows_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """前のプラグインを指していれば config だけを書き換える（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    rows: list[dict[str, object]] = [_row("mindstella-agent-flows", "/old/plugin/agent-flows/dev-docs.yaml")]
    monkeypatch.setattr(
        project_index,
        "patch_source",
        fake_like(project_index.patch_source)(lambda port, source_id, changes, *, log_failures=True: patched.append((port, source_id, changes))),
    )
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path, rows), threading.Event())
    # 検証
    assert result is True
    assert patched == [(1, "mindstella-agent-flows", {"config": _current_agent_flows_config()})]


def test_check_agent_flows_source_when_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """今のプラグインを指していれば書き換えない（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    rows: list[dict[str, object]] = [_row("mindstella-agent-flows", _current_agent_flows_config())]
    monkeypatch.setattr(project_index, "patch_source", fake_like(project_index.patch_source)(lambda port, source_id, changes, *, log_failures=True: patched.append((port, source_id, changes))))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path, rows), threading.Event())
    # 検証
    assert result is False
    assert patched == []


def test_check_agent_flows_source_when_config_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """config が今のパス 1 つの並びなら書き換えない（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    rows: list[dict[str, object]] = [
        {
            "id": "mindstella-agent-flows",
            "config": [_current_agent_flows_config()],
            "outside_read": True,
        }
    ]
    monkeypatch.setattr(project_index, "patch_source", fake_like(project_index.patch_source)(lambda port, source_id, changes, *, log_failures=True: patched.append((port, source_id, changes))))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path, rows), threading.Event())
    # 検証
    assert result is False
    assert patched == []


def test_check_agent_flows_source_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """行が無ければ追加しない（正常系）。"""
    # 準備
    called: list[str] = []
    rows = [_row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml")]
    monkeypatch.setattr(project_index, "patch_source", ignoring_args(lambda: called.append("patch")))
    monkeypatch.setattr(project_index, "add_source", ignoring_args(lambda: called.append("add")))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path, rows), threading.Event())
    # 検証
    assert result is False
    assert called == []


@pytest.mark.parametrize(
    ("readable", "patched"), [pytest.param(False, 0, id="settings"), pytest.param(True, 1, id="patch")]
)
def test_check_agent_flows_source_when_not_retryable(
    *,
    readable: bool,
    patched: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """グローバルの設定のファイルを参照できないか、再試行しない失敗なら、記録して終える（異常系）。"""
    # 準備
    rows = [_row("mindstella-agent-flows", "/old/plugin/agent-flows/dev-docs.yaml")]
    ctx = _context(tmp_path, rows if readable else None)
    patch = _FailingWrite(ProjectIndexError(404, "行がありません"), failures=10)
    monkeypatch.setattr(project_index, "patch_source", patch)
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.check_agent_flows_source(ctx, threading.Event())
    # 検証
    assert result is False
    assert patch.calls == patched
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.agent_flows_skipped")) == 1


class _FailingWrite:
    """決めた回数だけ error を送出し、その後は通る project-index への書き込みの代わり。"""

    def __init__(
        self, error: Exception, *, failures: int, on_failure: Callable[[], object] | None = None
    ) -> None:
        """送出する例外・送出する回数・送出する前に呼ぶ関数を受け取る。"""
        self.error = error
        self.failures = failures
        self.on_failure = on_failure
        self.calls = 0

    def __call__(self, *_args: object, **_kwargs: object) -> bool:
        """呼ばれた回数を数え、決めた回数までは例外を送出する。"""
        self.calls += 1
        if self.calls <= self.failures:
            if self.on_failure is not None:
                self.on_failure()
            raise self.error
        return True


def test_check_agent_flows_source_when_updated_while_waiting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """再試行を待つ間に行が今のパスになれば、送信せずに終える（正常系）。"""
    # 準備
    monkeypatch.setattr(startup, "PROJECT_INDEX_RETRY_FIRST_SEC", 0.01)
    ctx = _context(tmp_path, [_row("mindstella-agent-flows", "/old/plugin/agent-flows/dev-docs.yaml")])
    current = [_row("mindstella-agent-flows", _current_agent_flows_config())]
    patch = _FailingWrite(
        ProjectIndexUnreachableError(None, "つながりません"),
        failures=10,
        on_failure=lambda: _write_sources(tmp_path, current),
    )
    monkeypatch.setattr(project_index, "patch_source", patch)
    # 実行
    result = startup.check_agent_flows_source(ctx, threading.Event())
    # 検証
    assert result is False
    assert patch.calls == 1


class _RecordingStop(threading.Event):
    """待たずに、待つように指定された秒数を記録する、立たない停止のマーカー。"""

    def __init__(self) -> None:
        """記録する入れ物を作る。"""
        super().__init__()
        self.waited: list[float | None] = []

    @override
    def wait(self, timeout: float | None = None) -> bool:
        """秒数を記録し、立っていないことを返却する。"""
        self.waited.append(timeout)
        return False


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(ProjectIndexUnreachableError(None, "つながりません"), id="unreachable"),
        pytest.param(ProjectIndexError(503, "起動中です"), id="server_error"),
        pytest.param(ProjectIndexError(409, "バージョンが古い"), id="conflict"),
    ],
)
def test_retry_project_index(caplog: pytest.LogCaptureFixture, error: ProjectIndexError) -> None:
    """再試行できる失敗の後に通れば、待ちと復旧を 1 件ずつ記録する（正常系）。"""
    # 準備
    stop = _RecordingStop()
    send = _FailingWrite(error, failures=3)
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.retry_project_index("agent_flows", send, stop)
    # 検証
    assert result is True
    assert send.calls == 4
    assert stop.waited == [1.0, 2.0, 4.0]
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.project_index_waiting")) == 1
    assert len(_events(caplog, logging.INFO, "mindstella.startup.project_index_responded")) == 1


def test_retry_project_index_when_first_succeeds(caplog: pytest.LogCaptureFixture) -> None:
    """1 回目で通れば何も記録しない（正常系）。"""
    # 準備
    called: list[str] = []
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.retry_project_index(
        "source_reload", lambda: called.append("send") is not None, threading.Event()
    )
    # 検証
    assert result is False
    assert called == ["send"]
    assert caplog.records == []


def test_retry_project_index_when_interval_capped() -> None:
    """間隔は最大を超えない（正常系）。"""
    # 準備
    stop = _RecordingStop()
    send = _FailingWrite(ProjectIndexUnreachableError(None, "つながりません"), failures=7)
    # 実行
    startup.retry_project_index("agent_flows", send, stop)
    # 検証
    assert stop.waited == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0]


def test_retry_project_index_when_stopped() -> None:
    """常駐サーバーの停止で終える（正常系）。"""
    # 準備
    stop = threading.Event()
    failed = threading.Event()
    send = _FailingWrite(
        ProjectIndexUnreachableError(None, "つながりません"), failures=1000, on_failure=failed.set
    )
    results: list[bool | None] = []
    worker = threading.Thread(
        target=lambda: results.append(startup.retry_project_index("agent_flows", send, stop))
    )
    # 実行
    worker.start()
    failed.wait(timeout=10)
    stop.set()
    worker.join(timeout=10)
    # 検証
    assert worker.is_alive() is False
    assert results == [None]


@pytest.mark.parametrize(
    "status",
    [
        pytest.param(404, id="not_found"),
        pytest.param(400, id="bad_request"),
        pytest.param(None, id="settings_unreadable"),
    ],
)
def test_retry_project_index_when_not_retryable(
    caplog: pytest.LogCaptureFixture, status: int | None
) -> None:
    """再試行しない失敗はそのまま送出する（異常系）。"""
    # 準備
    send = _FailingWrite(ProjectIndexError(status, "失敗しました"), failures=10)
    caplog.set_level(logging.INFO)
    # 実行・検証
    with pytest.raises(ProjectIndexError, match="失敗しました"):
        startup.retry_project_index("agent_flows", send, threading.Event())
    assert send.calls == 1
    assert _events(caplog, logging.WARNING, "mindstella.startup.project_index_waiting") == []


def test_start_agent_flows_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """daemon のスレッドで 1 回呼ぶ（正常系）。"""
    # 準備
    called: list[object] = []
    monkeypatch.setattr(startup, "check_agent_flows_source", fake_like(startup.check_agent_flows_source)(lambda ctx, stop: called.append((ctx, stop)) or False))
    ctx = _context(tmp_path)
    stop = threading.Event()
    # 実行
    thread = startup.start_agent_flows_check(ctx, stop)
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert called == [(ctx, stop)]


def test_start_agent_flows_check_when_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """隔てた起動ではスレッドを始めない（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ISOLATED", "1")
    called: list[object] = []
    monkeypatch.setattr(startup, "check_agent_flows_source", fake_like(startup.check_agent_flows_source)(lambda ctx, stop: called.append((ctx, stop)) or False))
    caplog.set_level(logging.INFO)
    # 実行
    thread = startup.start_agent_flows_check(_context(tmp_path), threading.Event())
    # 検証
    assert thread is None
    assert called == []
    assert len(_skipped(caplog, "agent_flows_check")) == 1


def _stamp_current_version(folder: Path) -> Path:
    """記録にプラグインのバージョンとその手順を全て当てた数を記載し（起動時に移し替える手順が無い記録にし）、フォルダを返却する。"""
    version = versions.read_plugin_version()
    (folder / ".mindstella" / "mindstella-version.ini").write_text(
        f"{version}\n{migrator.count_steps(version)}\n", encoding="utf-8"
    )
    return folder


@pytest.fixture
def reloaded_ports(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """配信元の再読み込みを差し替え、呼ばれたポートを記録する。"""
    ports: list[int] = []
    monkeypatch.setattr(
        project_index,
        "reload_sources",
        fake_like(project_index.reload_sources)(lambda port, *, log_failures=True: ports.append(port)),
    )
    return ports


def _served_registry() -> serve.PreviewRegistry:
    """常駐サーバーのポートを 8784 にした配信の台帳を作る。"""
    return serve.PreviewRegistry(threading.Lock(), port=8784)


def test_serve_registered(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    reloaded_ports: list[int],
) -> None:
    """ID の一覧のうち配信元の行があるワークスペースを配り、配れないものを飛ばして README を書き直す（正常系）。"""
    # 準備
    first = _stamp_current_version(make_workspace(make_item("D-1"), name="first"))
    broken = _stamp_current_version(
        make_workspace(
            settings={**valid_settings, "display": {"visible_kinds": ["rainbow"]}}, name="broken"
        )
    )
    readme.write_readme(first, preview_url="http://127.0.0.1:47800/w/mindstella-x-1/")
    first_id = workspace_id_of(first)
    broken_id = workspace_id_of(broken)
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [first_id, WORKSPACE_B, broken_id])
    settings_file = _write_sources(
        tmp_path,
        [
            _row(first_id, str(first / ".mindstella" / "project-index.yaml")),
            _row(broken_id, str(broken / ".mindstella" / "project-index.yaml")),
        ],
    )
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, previews=previews, settings_file=settings_file)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.serve_registered(ctx, threading.Event())
        first_url = previews.url_of(first)
        broken_url = previews.url_of(broken)
    finally:
        previews.stop_all()
    # 検証
    assert result == 1
    assert first_url is not None
    assert broken_url is None
    readme_text = (first / readme.README_FILE).read_text(encoding="utf-8")
    assert first_url in readme_text
    assert "47800" not in readme_text
    warnings = [r.getMessage() for r in _errors(caplog, logging.WARNING)]
    assert any(broken_id in message or str(broken) in message for message in warnings)


def test_serve_registered_when_settings_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """グローバルの設定のファイルを参照できなければ配らずに終える（異常系）。"""
    # 準備
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [WORKSPACE_A])
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, previews=previews, settings_file=tmp_path / "missing.yaml")
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.serve_registered(ctx, threading.Event())
        served = previews.listing()
    finally:
        previews.stop_all()
    # 検証
    assert result is None
    assert served == []
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.serve_registered_skipped")) == 1


def test_serve_registered_when_ids_unreadable(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ID の一覧を読めなければ配らずに終え、例外を送出しない（異常系）。"""
    # 準備
    state_root = tmp_path / "state"
    state_root.mkdir()
    (state_root / state.IDS_FILE).write_text("ids: [a, b\n", encoding="utf-8")
    ctx = _gated_context(state_root, settings_file=_write_sources(tmp_path, []))
    ctx.migration_gate.arm([WORKSPACE_A])
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.serve_registered(ctx, threading.Event())
    # 検証
    assert result is None
    records = [r for r in _errors(caplog, logging.WARNING) if r.getMessage() == "mindstella.startup.serve_registered_skipped"]
    assert len(records) == 1
    assert records[0].exc_info is None
    assert _is_waiting(ctx, WORKSPACE_A) is False


def test_start_serve_registered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """daemon のスレッドで 1 回呼ぶ（正常系）。"""
    # 準備
    called: list[object] = []
    monkeypatch.setattr(startup, "serve_registered", fake_like(startup.serve_registered)(lambda ctx, stop: called.append((ctx, stop)) or 0))
    ctx = _context(tmp_path)
    stop = threading.Event()
    # 実行
    thread = startup.start_serve_registered(ctx, stop)
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert called == [(ctx, stop)]


def test_start_serve_registered_when_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """隔てた起動ではスレッドを始めない（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ISOLATED", "1")
    called: list[object] = []
    monkeypatch.setattr(startup, "serve_registered", fake_like(startup.serve_registered)(lambda ctx, stop: called.append((ctx, stop)) or 0))
    caplog.set_level(logging.INFO)
    # 実行
    thread = startup.start_serve_registered(_context(tmp_path), threading.Event())
    # 検証
    assert thread is None
    assert called == []
    assert len(_skipped(caplog, "serve_registered")) == 1


@pytest.mark.parametrize(
    ("environ", "pid", "source"),
    [
        pytest.param({"MINDSTELLA_ISOLATED": "1", "MINDSTELLA_PARENT_PID": "1234"}, 1234, "env", id="env"),
        pytest.param({"MINDSTELLA_ISOLATED": "1"}, 5678, "ppid", id="ppid"),
    ],
)
def test_resolve_parent(environ: dict[str, str], pid: int, source: Literal["env", "ppid"]) -> None:
    """隔てた起動の起動元を環境変数か親プロセスから決める（正常系）。"""
    # 実行
    result = startup.resolve_parent(environ, getppid=lambda: 5678)
    # 検証
    assert result == startup.ParentTarget(pid=pid, source=source)


@pytest.mark.parametrize(
    ("environ", "ppid"),
    [
        pytest.param({"MINDSTELLA_PARENT_PID": "abc"}, 5678, id="not_isolated"),
        pytest.param({"MINDSTELLA_ISOLATED": "1"}, 1, id="ppid_is_init"),
    ],
)
def test_resolve_parent_when_not_watched(environ: dict[str, str], ppid: int) -> None:
    """普段の起動と親プロセスが 1 のときは監視しない（正常系）。"""
    # 実行
    result = startup.resolve_parent(environ, getppid=lambda: ppid)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    "value",
    [
        pytest.param("abc", id="not_integer"),
        pytest.param("0", id="zero"),
        pytest.param("-1", id="negative"),
        pytest.param("", id="empty"),
    ],
)
def test_resolve_parent_when_invalid(value: str) -> None:
    """起動元のプロセスの ID が 1 以上の整数でなければ送出する（異常系）。"""
    # 準備
    environ = {"MINDSTELLA_ISOLATED": "1", "MINDSTELLA_PARENT_PID": value}
    # 実行・検証
    with pytest.raises(startup.InvalidParentPidError) as raised:
        startup.resolve_parent(environ, getppid=lambda: 5678)
    assert raised.value.value == value


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(None, True, id="alive"),
        pytest.param(ProcessLookupError(), False, id="exited"),
        pytest.param(PermissionError(), True, id="permission"),
    ],
)
def test_is_parent_alive_when_env(error: OSError | None, *, expected: bool) -> None:
    """指定した ID のプロセスにシグナル 0 を送信して判定する（正常系）。"""
    # 準備
    sent: list[tuple[int, int]] = []

    def _kill(pid: int, signal_number: int) -> None:
        """受けた引数を記録し、指定された例外を送出する。"""
        sent.append((pid, signal_number))
        if error is not None:
            raise error

    target = startup.ParentTarget(pid=1234, source="env")
    # 実行
    result = startup.is_parent_alive(target, kill=_kill)
    # 検証
    assert result is expected
    assert sent == [(1234, 0)]


@pytest.mark.parametrize(
    ("ppid", "expected"),
    [
        pytest.param(5678, True, id="same"),
        pytest.param(1, False, id="reparented"),
    ],
)
def test_is_parent_alive_when_ppid(ppid: int, *, expected: bool) -> None:
    """親プロセスの ID が変わったら止まったと判定する（正常系）。"""
    # 準備
    sent: list[tuple[int, int]] = []
    target = startup.ParentTarget(pid=5678, source="ppid")
    # 実行
    result = startup.is_parent_alive(
        target, getppid=lambda: ppid, kill=lambda pid, signal_number: sent.append((pid, signal_number))
    )
    # 検証
    assert result is expected
    assert sent == []


def test_start_parent_watch(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """起動元が止まったら記録して 1 回だけ終え始める（正常系）。"""
    # 準備
    monkeypatch.setattr(startup, "PARENT_WATCH_INTERVAL_SEC", 0.01)
    answers = iter([True, False, False, False])
    exits: list[str] = []
    target = startup.ParentTarget(pid=1234, source="env")
    caplog.set_level(logging.INFO)
    # 実行
    thread = startup.start_parent_watch(
        target, threading.Event(), lambda: exits.append("exit"), is_alive=lambda _target: next(answers)
    )
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert thread.is_alive() is False
    assert exits == ["exit"]
    messages = [r.getMessage() for r in _errors(caplog, logging.INFO)]
    assert messages.count("mindstella.startup.parent_exited pid=1234 source=env") == 1


def test_start_parent_watch_when_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    """合図がセットされたら終え始めずに監視をやめる（正常系）。"""
    # 準備
    monkeypatch.setattr(startup, "PARENT_WATCH_INTERVAL_SEC", 0.01)
    exits: list[str] = []
    stop = threading.Event()
    target = startup.ParentTarget(pid=1234, source="env")
    # 実行
    thread = startup.start_parent_watch(
        target, stop, lambda: exits.append("exit"), is_alive=lambda _target: True
    )
    stop.set()
    thread.join(timeout=10)
    # 検証
    assert thread.is_alive() is False
    assert exits == []


# 移し替え待ちの待つ上限を短くした秒数（待つと 503 になることを短い時間で確かめる）
SHORT_WAIT_SEC = 0.05


def _gated_context(
    state_root: Path,
    *,
    pi_port: int = 1,
    previews: serve.PreviewRegistry | None = None,
    settings_file: Path = Path("/nonexistent/settings.yaml"),
) -> FakeContext:
    """待つ上限を短くした移し替え待ちを持つ常駐サーバーの文脈の代わりを作る。"""
    gate = MigrationGate(limit_sec=SHORT_WAIT_SEC)
    ctx = FakeContext(
        state_root=state_root, pi_port=pi_port, migration_gate=gate, settings_file=settings_file
    )
    if previews is not None:
        ctx.previews = previews
    return ctx


def _legacy_workspace(parent: Path, name: str) -> Path:
    """v0.13.0 の記録を持ち、設定に v0.14.0 の手順で削除するキー playbooks を持つワークスペースを作る。"""
    folder = parent / name
    records = folder / ".mindstella"
    (records / "docs").mkdir(parents=True)
    (records / "config.yaml").write_text(
        f"summary: {name}\nplaybooks: [システム開発]\nlinks: []\n", encoding="utf-8"
    )
    (records / "mindstella-version.ini").write_text("v0.13.0\n", encoding="utf-8")
    return folder


def _version_lines(folder: Path) -> list[str]:
    """バージョンのファイルの行を返却する。"""
    return (folder / ".mindstella" / "mindstella-version.ini").read_text(encoding="utf-8").splitlines()


def _events(caplog: pytest.LogCaptureFixture, level: int, event: str) -> list[logging.LogRecord]:
    """起動時の照合のロガーが出した、指定のレベルとイベント名（メッセージの先頭の語）の記録を返却する。"""
    return [r for r in _errors(caplog, level) if r.getMessage().split(" ")[0] == event]


@pytest.mark.parametrize(
    ("isolated", "ids_text", "watch_error", "gated"),
    [
        pytest.param(None, f"ids: [{WORKSPACE_A}, {WORKSPACE_B}]\n", None, True, id="armed"),
        pytest.param("1", f"ids: [{WORKSPACE_A}, {WORKSPACE_B}]\n", None, False, id="isolated"),
        pytest.param(None, "ids: [a, b\n", None, False, id="ids-unreadable"),
        pytest.param(
            None,
            f"ids: [{WORKSPACE_A}, {WORKSPACE_B}]\n",
            PermissionError(13, "権限がありません"),
            True,
            id="watch-fails",
        ),
    ],
)
def test_reconcile_before_listen_when_arms_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    isolated: str | None,
    ids_text: str,
    watch_error: Exception | None,
    *,
    gated: bool,
) -> None:
    """ID の一覧の全ての ID を移し替え待ちにする（隔てた起動・ID の一覧を読めないときはしない）（正常系）。"""
    # 準備
    _set_isolated(monkeypatch, isolated)
    (tmp_path / state.IDS_FILE).write_text(ids_text, encoding="utf-8")
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", _watch_raising(watch_error))
    ctx = _gated_context(tmp_path)
    # 実行
    startup.reconcile_before_listen(ctx)
    # 検証
    assert _is_waiting(ctx, WORKSPACE_A) is gated
    assert _is_waiting(ctx, WORKSPACE_B) is gated


def _set_isolated(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    """隔てた起動の環境変数を value にする（None は外す）。"""
    # 値を指定した: 環境変数に入れる
    if value is not None:
        monkeypatch.setenv(startup.ISOLATED_ENV, value)
        return
    # 指定しない: 外す
    monkeypatch.delenv(startup.ISOLATED_ENV, raising=False)


def _watch_raising(error: Exception | None) -> object:
    """状態の照合の代わりを作る。error を指定すれば送出し、しなければ何もせずに 0 を返却する。"""

    def _watch(_ctx: object) -> int:
        """照合せずに、指定の例外を送出するか 0 を返却する。"""
        # 例外を指定した: 照合の失敗にする
        if error is not None:
            raise error
        return 0

    return _watch


def _is_waiting(ctx: FakeContext, workspace_id: str) -> bool:
    """ID が移し替え待ちで、待つと上限を超えて 503 になるかを返却する。"""
    try:
        ctx.migration_gate.wait(workspace_id)
    except ApiError as error:
        # 上限を超えた: 移し替え待ち
        return (error.status, error.stage) == (503, "migration_pending")
    return False


def test_migrate_registered(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, patch_plugin_version: PatchPluginVersion
) -> None:
    """前のバージョンの記録を移し替え、移し替え待ちを終えて配信元の書き直したファイルを返却する（正常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = _legacy_workspace(tmp_path, "kakeibo")
    ctx = _gated_context(tmp_path / "state")
    ctx.migration_gate.arm([WORKSPACE_A])
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.migrate_registered(ctx, WORKSPACE_A, folder)
    # 検証
    assert result is not None
    assert result != []
    assert _version_lines(folder)[0] == "v0.14.0"
    assert _is_waiting(ctx, WORKSPACE_A) is False
    assert len(_events(caplog, logging.INFO, "mindstella.startup.migrated")) == 1


def test_migrate_registered_when_not_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """フォルダが無ければ移し替え待ちを終えて空の並びを返却し、通知しない（正常系）。"""
    # 準備
    notified: list[object] = []
    monkeypatch.setattr(notify, "notify_migration_failed", ignoring_args(lambda: notified.append("called")))
    ctx = _gated_context(tmp_path / "state")
    ctx.migration_gate.arm([WORKSPACE_A])
    # 実行
    result = startup.migrate_registered(ctx, WORKSPACE_A, tmp_path / "missing")
    # 検証
    assert result == []
    assert _is_waiting(ctx, WORKSPACE_A) is False
    assert notified == []


def _fail_step(*_args: object, **_kwargs: object) -> None:
    """手順のスクリプトの失敗を送出する。"""
    msg = "v0.14.0 の手順 9（call）: 手順が失敗しました"
    raise StepFailedError(msg)


@pytest.mark.parametrize(
    ("version", "migrate", "error_type"),
    [
        pytest.param("v0.13.0", _fail_step, "StepFailedError", id="step-failed"),
        pytest.param("v9.0.0", migrator.migrate, "WorkspaceNewerError", id="newer"),
    ],
)
def test_migrate_registered_when_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    patch_plugin_version: PatchPluginVersion,
    snapshot_tree: SnapshotTree,
    version: str,
    migrate: Callable[..., object],
    error_type: str,
) -> None:
    """移し替えに失敗したら記録を変えずに失敗にし、名前と例外のメッセージで通知する（異常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = _legacy_workspace(tmp_path, "kakeibo")
    (folder / ".mindstella" / "mindstella-version.ini").write_text(f"{version}\n", encoding="utf-8")
    monkeypatch.setattr(migrator, "migrate", migrate)
    notified: list[tuple[str, str]] = []
    monkeypatch.setattr(
        notify,
        "notify_migration_failed",
        fake_like(notify.notify_migration_failed)(
            lambda name, message, environ=os.environ, send=notify.send_webhook: notified.append(
                (name, message)
            )
        ),
    )
    ctx = _gated_context(tmp_path / "state")
    ctx.migration_gate.arm([WORKSPACE_A])
    before = snapshot_tree(folder)
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.migrate_registered(ctx, WORKSPACE_A, folder)
    # 検証
    assert result is None
    assert snapshot_tree(folder) == before
    with pytest.raises(ApiError, match="記録の移し替えに失敗しています") as caught:
        ctx.migration_gate.wait(WORKSPACE_A)
    assert caught.value.status == 409
    assert [name for name, _message in notified] == ["kakeibo"]
    failures = _events(caplog, logging.ERROR, "mindstella.startup.migration_failed")
    assert [getattr(r, "error_type", None) for r in failures] == [error_type]


def _sources_file(parent: Path, *folders: Path, config: str = "project-index.yaml") -> Path:
    """folders のワークスペースの配信元の行を持つグローバルの設定のファイルを作り、パスを返却する。"""
    rows = [_row(workspace_id_of(folder), str(folder / ".mindstella" / config)) for folder in folders]
    return _write_sources(parent, rows)


def test_serve_registered_when_migrated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, patch_plugin_version: PatchPluginVersion
) -> None:
    """配り始める前に移し替え、全て配った後に配信元を 1 回だけ再読み込みさせる（正常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    first = _legacy_workspace(tmp_path, "kakeibo")
    second = _legacy_workspace(tmp_path, "daihon")
    ids = [workspace_id_of(first), workspace_id_of(second)]
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, ids)
    settings_file = _sources_file(tmp_path, first, second, config="dev-docs.yaml")
    reloaded: list[int] = []
    monkeypatch.setattr(
        project_index,
        "reload_sources",
        fake_like(project_index.reload_sources)(lambda port, *, log_failures=True: reloaded.append(port)),
    )
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    ctx.migration_gate.arm(ids)
    # 実行
    try:
        result = startup.serve_registered(ctx, threading.Event())
        urls = [previews.url_of(first), previews.url_of(second)]
    finally:
        previews.stop_all()
    # 検証
    assert result == 2
    assert None not in urls
    assert [_version_lines(first)[0], _version_lines(second)[0]] == ["v0.14.0", "v0.14.0"]
    assert reloaded == [1]
    assert [_is_waiting(ctx, ids[0]), _is_waiting(ctx, ids[1])] == [False, False]


def test_serve_registered_when_migration_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_workspace: MakeWorkspace
) -> None:
    """移し替えに失敗したワークスペースは配らず、README も書き換えずに続ける（異常系）。"""
    # 準備
    first = make_workspace(name="first")
    second = make_workspace(name="second")
    readme.write_readme(first, preview_url="http://127.0.0.1:47800/w/mindstella-x-1/")
    first_readme = (first / readme.README_FILE).read_text(encoding="utf-8")
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(first), workspace_id_of(second)])
    settings_file = _sources_file(tmp_path, first, second)
    results: dict[Path, list[str] | None] = {first: None, second: []}
    monkeypatch.setattr(
        startup,
        "migrate_registered",
        fake_like(startup.migrate_registered)(lambda ctx, workspace_id, root: results[root]),
    )
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    # 実行
    try:
        result = startup.serve_registered(ctx, threading.Event())
        urls = [previews.url_of(first), previews.url_of(second)]
    finally:
        previews.stop_all()
    # 検証
    assert result == 1
    assert urls[0] is None
    assert urls[1] is not None
    assert (first / readme.README_FILE).read_text(encoding="utf-8") == first_readme


def test_serve_registered_when_reload_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
) -> None:
    """配信元を再読み込みさせられなくても、記録して続ける（異常系）。"""
    # 準備
    first = make_workspace(name="first")
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(first)])
    settings_file = _sources_file(tmp_path, first)
    monkeypatch.setattr(startup, "migrate_registered", ignoring_args(lambda: ["glossary.yaml"]))

    def _reload_fails(port: int, *, log_failures: bool = True) -> None:
        """再読み込みの失敗を送出する。"""
        raise ProjectIndexError(400, "再読み込みできません")

    monkeypatch.setattr(project_index, "reload_sources", _reload_fails)
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.serve_registered(ctx, threading.Event())
    finally:
        previews.stop_all()
    # 検証
    assert result == 1
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.source_reload_failed")) == 1


def test_serve_registered_when_reload_fails_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
) -> None:
    """配信元の再読み込みの失敗の記録が理由を持つ（正常系）。"""
    # 準備
    first = make_workspace(name="first")
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(first)])
    settings_file = _sources_file(tmp_path, first)
    monkeypatch.setattr(startup, "migrate_registered", ignoring_args(lambda: ["glossary.yaml"]))

    def _reload_rejected(port: int, *, log_failures: bool = True) -> None:
        """再試行しない失敗を送出する。"""
        raise ProjectIndexError(400, "行が不正")

    monkeypatch.setattr(project_index, "reload_sources", _reload_rejected)
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        startup.serve_registered(ctx, threading.Event())
    finally:
        previews.stop_all()
    # 検証
    messages = [r.getMessage() for r in _events(caplog, logging.WARNING, "mindstella.startup.source_reload_failed")]
    assert len(messages) == 1
    assert "400" in messages[0]
    assert "行が不正" in messages[0]


class _SlowMigration:
    """slow のフォルダでは合図が立つまで戻らず、ほかのフォルダはすぐ配信元のファイルの並び（指定しなければ空）を返却する移し替えの代わり。"""

    def __init__(self, slow: Path, source_files: list[str] | None = None) -> None:
        self.slow = slow
        self.source_files = source_files or []
        self.release = threading.Event()

    def __call__(self, ctx: object, workspace_id: str, root: Path) -> list[str]:
        if root == self.slow:
            self.release.wait(timeout=30)
        return list(self.source_files)


def _wait_served(previews: serve.PreviewRegistry, folder: Path) -> str | None:
    """folder が配られるまで最大 10 秒待ち、配信の URL を返却する（配られなければ None）。"""
    deadline = threading.Event()
    for _ in range(200):
        url = previews.url_of(folder)
        if url is not None:
            return url
        deadline.wait(0.05)
    return None


def test_serve_registered_when_one_slow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_workspace: MakeWorkspace
) -> None:
    """1 つのワークスペースの移し替えが終わるのを待たずにほかを配り始める（正常系）。"""
    # 準備
    first = make_workspace(name="first")
    second = make_workspace(name="second")
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(first), workspace_id_of(second)])
    settings_file = _sources_file(tmp_path, first, second)
    migration = _SlowMigration(first)
    monkeypatch.setattr(startup, "migrate_registered", fake_like(startup.migrate_registered)(migration))
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    results: list[int | None] = []
    worker = threading.Thread(target=lambda: results.append(startup.serve_registered(ctx, threading.Event())))
    # 実行
    try:
        worker.start()
        second_url = _wait_served(previews, second)
        first_url_before = previews.url_of(first)
        migration.release.set()
        worker.join(timeout=30)
        first_url_after = previews.url_of(first)
    finally:
        migration.release.set()
        previews.stop_all()
    # 検証
    assert second_url is not None
    assert first_url_before is None
    assert results == [2]
    assert first_url_after is not None


def test_serve_registered_when_project_index_down(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    free_port: int,
) -> None:
    """project-index がつながらなくても配り始め、書き込みは停止するまで再試行する（正常系）。"""
    # 準備
    monkeypatch.setattr(startup, "PROJECT_INDEX_RETRY_FIRST_SEC", 0.01)
    folder = _stamp_current_version(make_workspace(name="first"))
    (folder / ".mindstella" / "project-index.yaml").write_text('version: "3"\n', encoding="utf-8")
    workspace_id = workspace_id_of(folder)
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id])
    settings_file = _sources_file(tmp_path, folder, config="dev-docs.yaml")
    previews = _served_registry()
    ctx = _gated_context(state_root, pi_port=free_port, previews=previews, settings_file=settings_file)
    ctx.migration_gate.arm([workspace_id])
    stop = threading.Event()
    results: list[int | None] = []
    worker = threading.Thread(target=lambda: results.append(startup.serve_registered(ctx, stop)))
    caplog.set_level(logging.INFO)
    # 実行
    try:
        worker.start()
        url = _wait_served(previews, folder)
        _wait_event(caplog, "mindstella.startup.project_index_waiting")
        waiting = _is_waiting(ctx, workspace_id)
        returned_before_stop = list(results)
        stop.set()
        worker.join(timeout=10)
    finally:
        stop.set()
        previews.stop_all()
    # 検証
    assert url is not None
    assert waiting is False
    assert returned_before_stop == []
    assert results == [1]
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.project_index_waiting")) == 1
    assert "mindstella.project_index.request_failed" not in caplog.text


def _wait_event(caplog: pytest.LogCaptureFixture, event: str) -> None:
    """イベント名の記録が出るまで最大 10 秒待つ。"""
    pause = threading.Event()
    for _ in range(200):
        if event in caplog.text:
            return
        pause.wait(0.05)


def test_serve_registered_when_writes_after_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, make_workspace: MakeWorkspace
) -> None:
    """全てを配り始めた後に、行の付け替え → 再読み込みの順に書き込む（正常系）。"""
    # 準備
    first = make_workspace(name="first")
    second = make_workspace(name="second")
    (first / ".mindstella" / "project-index.yaml").write_text('version: "3"\n', encoding="utf-8")
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(first), workspace_id_of(second)])
    settings_file = _sources_file(tmp_path, first, second, config="dev-docs.yaml")
    migration = _SlowMigration(second, source_files=["glossary.yaml"])
    monkeypatch.setattr(startup, "migrate_registered", fake_like(startup.migrate_registered)(migration))
    writes: list[str] = []
    monkeypatch.setattr(
        project_index,
        "patch_source",
        fake_like(project_index.patch_source)(
            lambda port, source_id, changes, *, log_failures=True: writes.append(source_id)
        ),
    )
    monkeypatch.setattr(
        project_index,
        "reload_sources",
        fake_like(project_index.reload_sources)(lambda port, *, log_failures=True: writes.append("reload")),
    )
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    worker = threading.Thread(target=startup.serve_registered, args=(ctx, threading.Event()))
    # 実行
    try:
        worker.start()
        _wait_served(previews, first)
        writes_before = list(writes)
        migration.release.set()
        worker.join(timeout=30)
    finally:
        migration.release.set()
        previews.stop_all()
    # 検証
    assert writes_before == []
    assert writes == [workspace_id_of(first), "reload"]


def _folder_with(root: Path, names: list[str]) -> Path:
    """記録のフォルダに names の配信の設定のファイルを配置したフォルダを作って返却する。"""
    records = root / ".mindstella"
    records.mkdir(parents=True)
    for name in names:
        (records / name).write_text("version: \"3\"\n", encoding="utf-8")
    return root


@pytest.mark.parametrize(
    ("names", "row_config", "expected"),
    [
        pytest.param(["project-index.yaml"], "dev-docs.yaml", 1, id="renamed"),
        pytest.param(["dev-docs.yaml"], "dev-docs.yaml", 0, id="not_renamed"),
        pytest.param(["project-index.yaml", "dev-docs.yaml"], "dev-docs.yaml", 0, id="both"),
        pytest.param([], "dev-docs.yaml", 0, id="neither"),
        pytest.param(["project-index.yaml"], "project-index.yaml", 0, id="already_retargeted"),
    ],
)
def test_retarget_legacy_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: list[str], row_config: str, expected: int
) -> None:
    """改名済みのフォルダの行のみを付け替える（正常系）。"""
    # 準備
    root = _folder_with(tmp_path / "ws", names)
    calls: list[tuple[int, str, dict[str, object]]] = []

    def _record(
        port: int, source_id: str, changes: dict[str, object], *, log_failures: bool = True
    ) -> None:
        """呼ばれた引数を記録する。"""
        calls.append((port, source_id, changes))

    monkeypatch.setattr(project_index, "patch_source", _record)
    rows = [_row(WORKSPACE_A, str(root / ".mindstella" / row_config))]
    ctx = FakeContext(state_root=tmp_path / "state", pi_port=7, settings_file=_write_sources(tmp_path, rows))
    # 実行
    startup._retarget_legacy_source(ctx, WORKSPACE_A, root, threading.Event())
    # 検証
    assert calls == [(7, WORKSPACE_A, {"config": str(root / ".mindstella" / "project-index.yaml")})][:expected]


def test_retarget_legacy_source_when_patch_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """付け替えに失敗しても例外を送出せずに記録する（異常系）。"""
    # 準備
    root = _folder_with(tmp_path / "ws", ["project-index.yaml"])

    def _fails(
        port: int, source_id: str, changes: dict[str, object], *, log_failures: bool = True
    ) -> None:
        """付け替えの失敗を送出する。"""
        raise ProjectIndexError(404, "行がありません")

    monkeypatch.setattr(project_index, "patch_source", _fails)
    rows = [_row(WORKSPACE_A, str(root / ".mindstella" / "dev-docs.yaml"))]
    ctx = FakeContext(state_root=tmp_path / "state", pi_port=7, settings_file=_write_sources(tmp_path, rows))
    caplog.set_level(logging.INFO)
    # 実行
    startup._retarget_legacy_source(ctx, WORKSPACE_A, root, threading.Event())
    # 検証
    assert len(_events(caplog, logging.WARNING, "mindstella.startup.source_retarget_failed")) == 1


def _raise_unexpected(*_args: object, **_kwargs: object) -> list[str]:
    """想定していない例外を送出する。"""
    msg = "想定していない失敗"
    raise RuntimeError(msg)


def _gate_settings(parent: Path, folder: Path, *, readable: bool) -> Path:
    """folder の行を持つグローバルの設定のファイルか、YAML として読めないファイルを作り、パスを返却する。"""
    if readable:
        return _sources_file(parent, folder)
    return _settings_with(parent, "sources: [a, b\n")


def _outcome(call: Callable[[], object]) -> object:
    """call の戻り値か、送出した RuntimeError の名前を返却する。"""
    try:
        return call()
    except RuntimeError as error:
        return type(error).__name__


@pytest.mark.parametrize(
    ("readable", "migrate", "expected"),
    [
        pytest.param(False, ignoring_args(lambda: []), None, id="settings-unreadable"),
        pytest.param(True, _raise_unexpected, 0, id="unexpected-error"),
    ],
)
def test_serve_registered_when_releases_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    *,
    readable: bool,
    migrate: Callable[..., list[str] | None],
    expected: object,
) -> None:
    """配り始めがどこで終わっても、残りの移し替え待ちを解く（異常系）。"""
    # 準備
    first = make_workspace(name="first")
    ids = [workspace_id_of(first), WORKSPACE_B]
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, ids)
    settings_file = _gate_settings(tmp_path, first, readable=readable)
    monkeypatch.setattr(startup, "migrate_registered", migrate)
    previews = _served_registry()
    ctx = _gated_context(state_root, previews=previews, settings_file=settings_file)
    ctx.migration_gate.arm(ids)
    # 実行
    try:
        result = _outcome(lambda: startup.serve_registered(ctx, threading.Event()))
    finally:
        previews.stop_all()
    # 検証
    assert result == expected
    assert [_is_waiting(ctx, ids[0]), _is_waiting(ctx, ids[1])] == [False, False]


def test_resume_serving(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    reloaded_ports: list[int],
) -> None:
    """ID の一覧にあり配信元の行と記録の ID が合うワークスペースを配り始める（正常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1"), name="resumed"))
    workspace_id = workspace_id_of(folder)
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id])
    settings_file = _sources_file(tmp_path, folder)
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, previews=previews, settings_file=settings_file)
    # 実行
    try:
        first = startup.resume_serving(ctx, workspace_id)
        second = startup.resume_serving(ctx, workspace_id)
        url = previews.url_of(folder)
    finally:
        previews.stop_all()
    # 検証
    assert (first, second) == (True, True)
    assert url is not None
    assert url in (folder / readme.README_FILE).read_text(encoding="utf-8")


# 配信を再開できない場合を作る関数の引数（一時フォルダ・ワークスペースのフォルダ）
type ResumeCase = Callable[[Path, Path], tuple[FakeContext, serve.PreviewRegistry]]


def _resume_not_in_ids(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """ID の一覧に無いワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [WORKSPACE_A])
    settings_file = _sources_file(tmp_path, folder)
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


def _resume_no_source_row(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """配信元の行が無いワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path)
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


def _resume_no_folder(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """配信元の行を残したままフォルダを削除したワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path, folder)
    shutil.rmtree(folder)
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


def _resume_id_mismatch(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """記録の ID を別の ID で置き換えたワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path, folder)
    config = folder / ".mindstella" / "config.yaml"
    config.write_text(config.read_text(encoding="utf-8") + f"id: {WORKSPACE_C}\n", encoding="utf-8")
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


def _resume_broken_config(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """記録の設定が YAML として読めないワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path, folder)
    (folder / ".mindstella" / "config.yaml").write_text("id: [broken\n", encoding="utf-8")
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


def _resume_settings_unreadable(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """グローバルの設定のファイルを参照できない文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=tmp_path / "missing.yaml"), previews


def _resume_migration_failed(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """移し替えに失敗しているワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path, folder)
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, previews=previews, settings_file=settings_file)
    ctx.migration_gate.fail(workspace_id_of(folder), "手順に失敗した")
    return ctx, previews


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_resume_not_in_ids, id="not_in_ids"),
        pytest.param(_resume_no_source_row, id="no_source_row"),
        pytest.param(_resume_no_folder, id="no_folder"),
        pytest.param(_resume_id_mismatch, id="id_mismatch"),
        pytest.param(_resume_broken_config, id="broken_config"),
        pytest.param(_resume_settings_unreadable, id="settings_unreadable"),
        pytest.param(_resume_migration_failed, id="migration_failed"),
    ],
)
def test_resume_serving_not_resumable(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    prepare: ResumeCase,
) -> None:
    """配信を再開できないワークスペースは配らずに偽を返却する（異常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1"), name="unresumable"))
    workspace_id = workspace_id_of(folder)
    ctx, previews = prepare(tmp_path, folder)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.resume_serving(ctx, workspace_id)
        served = previews.url_of(folder)
    finally:
        previews.stop_all()
    # 検証
    assert result is False
    assert served is None
    assert len(_events(caplog, logging.WARNING, "mindstella.preview.resume_skipped")) == 1


def _resume_config_invalid(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """記録の設定がスキーマに合わないワークスペースの文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    settings_file = _sources_file(tmp_path, folder)
    config = folder / ".mindstella" / "config.yaml"
    settings = as_dict(cast("object", yaml.safe_load(config.read_text(encoding="utf-8"))))
    config.write_text(
        yaml.safe_dump({**settings, "display": {"visible_kinds": ["rainbow"]}}, allow_unicode=True),
        encoding="utf-8",
    )
    previews = _served_registry()
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file), previews


class _ConflictingRegistry(serve.PreviewRegistry):
    """配り始めようとすると、同じ ID の別のフォルダを配っていることにする配信の台帳。"""

    @override
    def start(self, root: Path) -> tuple[str, bool]:
        """ID の重なりを送出する。"""
        msg = f"ワークスペースの ID が配っている別のフォルダと重なります: {root}"
        raise WorkspaceIdConflictError(msg)


def _resume_id_conflicts(
    tmp_path: Path, folder: Path
) -> tuple[FakeContext, serve.PreviewRegistry]:
    """同じ ID の別のフォルダを配っている文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    previews = _ConflictingRegistry(threading.Lock(), port=8784)
    ctx = FakeContext(
        state_root=state_root, previews=previews, settings_file=_sources_file(tmp_path, folder)
    )
    return ctx, previews


@pytest.mark.parametrize(
    ("prepare", "status", "stage", "message"),
    [
        pytest.param(_resume_not_in_ids, 404, "workspace", "ID の一覧にありません", id="not_in_ids"),
        pytest.param(_resume_no_source_row, 404, "workspace", "配信元の行がありません", id="no_source_row"),
        pytest.param(_resume_no_folder, 404, "workspace", "フォルダか記録が無い", id="no_folder"),
        pytest.param(_resume_id_mismatch, 404, "workspace", "記録の ID が一致しません", id="id_mismatch"),
        pytest.param(_resume_broken_config, 422, "settings", "記録の設定が読めません", id="broken_config"),
        pytest.param(_resume_config_invalid, 422, "settings", "display.visible_kinds", id="config_invalid"),
        pytest.param(_resume_settings_unreadable, 500, "source", "端末の設定のファイルを読めません", id="settings_unreadable"),
        pytest.param(_resume_migration_failed, 409, "migration", "記録の移し替えに失敗しています", id="migration_failed"),
        pytest.param(_resume_id_conflicts, 409, "duplicate", "別のフォルダと重なります", id="id_conflicts"),
    ],
)
def test_resume_when_error(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    prepare: ResumeCase,
    status: int,
    stage: str,
    message: str,
) -> None:
    """再開できない理由ごとの ApiError を送出する（異常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1"), name="unresumable"))
    workspace_id = workspace_id_of(folder)
    ctx, previews = prepare(tmp_path, folder)
    # 実行・検証
    with pytest.raises(ApiError, match=message) as raised:
        startup._resume(ctx, workspace_id)
    assert (raised.value.status, raised.value.stage) == (status, stage)
    assert previews.url_of(folder) is None


class _RegistrationRegistry(serve.PreviewRegistry):
    """登録の確認と、配り始めたときのフックの待ちを、呼ばれたことの記録に差し替えた配信の台帳。"""

    def __init__(self, error: ApiError | None = None) -> None:
        """登録の確認で送出する例外を受け取る。"""
        super().__init__(threading.Lock(), port=8784)
        self.error = error
        self.called: list[str] = []

    @override
    def ensure_registered(
        self, workspace_id: str, *, wait_sec: float | None = None
    ) -> Literal["present", "registered", "unchecked"]:
        """確認せずに、登録があることにする。"""
        self.called.append("ensure")
        if self.error is not None:
            raise self.error
        return "present"

    @override
    def wait_start_hook(self, workspace_id: str) -> Literal["present", "registered", "unchecked"]:
        """待たずに、登録したことにする。"""
        self.called.append("wait")
        return "registered"


@pytest.fixture
def registration_previews() -> Iterator[_RegistrationRegistry]:
    """登録の確認を差し替えた配信の台帳を作り、使用し終わったら配信を全て止める。"""
    created = _RegistrationRegistry()
    yield created
    created.stop_all()


def _restorable_context(
    tmp_path: Path, folder: Path, previews: serve.PreviewRegistry, settings_file: Path
) -> FakeContext:
    """folder が ID の一覧にある文脈を作る。"""
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [workspace_id_of(folder)])
    return FakeContext(state_root=state_root, previews=previews, settings_file=settings_file)


def test_restore_preview(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    registration_previews: _RegistrationRegistry,
) -> None:
    """配っていれば、グローバルの設定のファイルを参照せずに登録を確認する（正常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1")))
    url, _started = registration_previews.start(folder)
    ctx = _restorable_context(tmp_path, folder, registration_previews, tmp_path / "missing.yaml")
    # 実行
    result = startup.restore_preview(ctx, workspace_id_of(folder))
    # 検証
    assert result == {
        "id": workspace_id_of(folder),
        "url": url,
        "started": False,
        "registration": "present",
    }
    assert registration_previews.called == ["ensure"]


def test_restore_preview_when_not_serving(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    registration_previews: _RegistrationRegistry,
    reloaded_ports: list[int],
) -> None:
    """配っていなければ、配り始めたときのフックの結果を返却する（正常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1")))
    ctx = _restorable_context(tmp_path, folder, registration_previews, _sources_file(tmp_path, folder))
    # 実行
    result = startup.restore_preview(ctx, workspace_id_of(folder))
    # 検証
    assert result == {
        "id": workspace_id_of(folder),
        "url": registration_previews.url_of(folder),
        "started": True,
        "registration": "registered",
    }
    assert registration_previews.called == ["wait"]


def test_restore_preview_when_started_by_other(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    registration_previews: _RegistrationRegistry,
) -> None:
    """ほかの要求が先に配り始めていれば、登録を確認する（正常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1")))
    ctx = _restorable_context(tmp_path, folder, registration_previews, tmp_path / "missing.yaml")

    def _resume(ctx: object, workspace_id: str) -> bool:
        """ほかの要求が配り始めたことにする。"""
        registration_previews.start(folder)
        return False

    monkeypatch.setattr(startup, "_resume", _resume)
    # 実行
    result = startup.restore_preview(ctx, workspace_id_of(folder))
    # 検証
    assert result["started"] is False
    assert registration_previews.called == ["ensure"]


def test_restore_preview_when_unknown(
    tmp_path: Path, registration_previews: _RegistrationRegistry
) -> None:
    """ID の一覧に無ければ 404（異常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path, previews=registration_previews)
    # 実行・検証
    with pytest.raises(ApiError, match="ワークスペースがありません") as raised:
        startup.restore_preview(ctx, WORKSPACE_A)
    assert (raised.value.status, raised.value.stage) == (404, "workspace")
    assert registration_previews.called == []


def test_restore_preview_when_hook_fails(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    registration_previews: _RegistrationRegistry,
) -> None:
    """フックの失敗のエラーをそのまま送出し、配信は続ける（異常系）。"""
    # 準備
    folder = _stamp_current_version(make_workspace(make_item("D-1")))
    registration_previews.start(folder)
    registration_previews.error = ApiError(502, "hook", "起動時のフックが失敗しました")
    ctx = _restorable_context(tmp_path, folder, registration_previews, tmp_path / "missing.yaml")
    # 実行・検証
    with pytest.raises(ApiError, match="起動時のフックが失敗しました") as raised:
        startup.restore_preview(ctx, workspace_id_of(folder))
    assert raised.value.status == 502
    assert registration_previews.url_of(folder) is not None
