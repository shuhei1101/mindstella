"""startup.py（常駐サーバーの起動時の照合）の単体テスト。"""

from __future__ import annotations

import logging
import socket
import threading
from pathlib import Path
from typing import Literal

import project_index
import pytest
import readme
import serve
import startup
import state
import workspaces
from context_fixtures import FakeContext
from fakes import fake_like, ignoring_args
from fixture_types import MakeItem, MakeWorkspace
from project_index import ProjectIndexError
from workspace_id import workspace_id_of

# 記録を見分けるロガーの名前
LOGGER_NAME = "mindstella.startup"

# テストのワークスペースの ID
WORKSPACE_A = "mindstella-家計簿-3f2a9c"
WORKSPACE_B = "mindstella-台本-7b1e04"
WORKSPACE_C = "mindstella-旅行-0c9d55"


def _context(state_root: Path) -> FakeContext:
    """起動時の照合に引き渡す常駐サーバーの文脈の代わりを作る。"""
    return FakeContext(state_root=state_root, pi_port=1)


def _row(source_id: str, config: str, *, outside_read: bool = True) -> dict[str, object]:
    """`GET /settings/sources` の応答の行を作る。"""
    return {"id": source_id, "config": config, "outsideRead": outside_read}


def _current_agent_flows_config() -> str:
    """起動した常駐サーバーのプラグインの、エージェントフローの配信の設定のパスを返却する。"""
    return str(workspaces.PLUGIN_DIR / workspaces.AGENT_FLOWS_CONFIG)


def _errors(caplog: pytest.LogCaptureFixture, level: int) -> list[logging.LogRecord]:
    """起動時の照合のロガーが出した、指定のレベルの記録を返却する。"""
    return [r for r in caplog.records if r.name == LOGGER_NAME and r.levelno == level]


def _skipped(caplog: pytest.LogCaptureFixture, step: str) -> list[logging.LogRecord]:
    """隔てた起動で指定の処理を飛ばした `INFO` の記録を返却する。"""
    return [r for r in _errors(caplog, logging.INFO) if getattr(r, "step", None) == step]


def test_reconcile_before_listen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """決まりのファイルの用意・作り直しの後に照合する（正常系）。"""
    # 準備
    called: list[str] = []
    monkeypatch.setattr(startup.rules, "ensure_common_rules", ignoring_args(lambda: called.append("rules") or False))
    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: called.append("rebuild")))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", ignoring_args(lambda: called.append("watch") or 0))
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert called == ["rules", "rebuild", "watch"]


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1", True), (None, False), ("", False), ("0", False), ("true", False)],
)
def test_is_isolated(value: str | None, expected: bool) -> None:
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
    monkeypatch.setattr(startup.rules, "ensure_common_rules", ignoring_args(lambda: called.append("rules") or False))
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
    assert len(_errors(caplog, logging.ERROR)) == 1
    assert ids_file.read_text(encoding="utf-8") == "ids: [a, b\n"


def test_reconcile_before_listen_when_rebuild_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """作り直しが失敗しても照合して戻る（正常系）。"""
    # 準備
    watched: list[object] = []

    def fail(ctx: object) -> None:
        """workspaces.yaml を書き込めなかったことにする。"""
        raise OSError("書けません")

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
        raise PermissionError("読めません")

    monkeypatch.setattr(startup, "rebuild_ids_if_missing", ignoring_args(lambda: None))
    monkeypatch.setattr(startup.sessions, "watch_crashes_once", fail)
    caplog.set_level(logging.INFO)
    # 実行
    startup.reconcile_before_listen(_context(tmp_path))
    # 検証
    assert len(_errors(caplog, logging.ERROR)) == 1


def test_rebuild_ids_if_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """一覧が無ければワークスペースの行の ID で作る（正常系）。"""
    # 準備
    timeouts: list[float] = []

    def fake_get_settings(port: int, *, timeout: float = 10.0) -> dict[str, object]:
        """ワークスペース A・B の行とエージェントフローの行を返却する。"""
        timeouts.append(timeout)
        return {
            "version": "v1",
            "sources": [
                _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml"),
                _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
                _row(WORKSPACE_B, "/w/b/.mindstella/dev-docs.yaml"),
            ],
        }

    monkeypatch.setattr(project_index, "get_settings", fake_get_settings)
    # 実行
    result = startup.rebuild_ids_if_missing(_context(tmp_path))
    # 検証
    assert result == 2
    assert state.read_ids(tmp_path) == [WORKSPACE_A, WORKSPACE_B]
    assert timeouts == [startup.STARTUP_GET_TIMEOUT_SEC]


def test_rebuild_ids_if_missing_when_ids_exist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一覧があれば project-index を呼ばない（正常系）。"""
    # 準備
    called: list[int] = []
    (tmp_path / state.IDS_FILE).write_text(f"ids:\n  - {WORKSPACE_A}\n", encoding="utf-8")

    def _get_settings(port: int, **_kwargs: object) -> dict[str, object]:
        called.append(port)
        return {}

    monkeypatch.setattr(project_index, "get_settings", _get_settings)
    # 実行
    result = startup.rebuild_ids_if_missing(_context(tmp_path))
    # 検証
    assert result is None
    assert called == []
    assert state.read_ids(tmp_path) == [WORKSPACE_A]


def test_rebuild_ids_if_missing_when_project_index_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """project-index に失敗したら作らない（正常系）。"""
    # 準備
    def fail(port: int, **kwargs: object) -> dict[str, object]:
        """つながらなかったことにする。"""
        raise ProjectIndexError(None, "つながりません")

    monkeypatch.setattr(project_index, "get_settings", fail)
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.rebuild_ids_if_missing(_context(tmp_path))
    # 検証
    assert result is None
    assert not (tmp_path / state.IDS_FILE).exists()
    assert len(_errors(caplog, logging.WARNING)) == 1


def test_workspace_ids() -> None:
    """ワークスペースの行だけを並び順で返却する（正常系）。"""
    # 準備
    settings: dict[str, object] = {
        "sources": [
            _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml", outside_read=True),
            _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
            _row("knowledge", "/k/dev-docs.yaml"),
            _row(WORKSPACE_C, "/w/c/.mindstella/dev-docs.yaml", outside_read=False),
            {"id": "no-config"},
            "not-a-row",
        ]
    }
    # 実行
    result = startup.workspace_ids(settings)
    # 検証
    assert result == [WORKSPACE_A, WORKSPACE_C]


def test_workspace_ids_when_config_list() -> None:
    """config が並びの行は先頭の要素で見分ける（正常系）。"""
    # 準備
    settings: dict[str, object] = {
        "sources": [
            {"id": WORKSPACE_A, "config": ["/w/a/.mindstella/project-index.yaml"], "outsideRead": True},
            {
                "id": "mindstella-agent-flows",
                "config": ["/p/agent-flows/project-index.yaml"],
                "outsideRead": True,
            },
        ]
    }
    # 実行
    result = startup.workspace_ids(settings)
    # 検証
    assert result == [WORKSPACE_A]


def test_workspace_ids_when_legacy_config() -> None:
    """移し替えの前の名前の行もワークスペースの行として返却する（正常系）。"""
    # 準備
    settings: dict[str, object] = {
        "sources": [
            _row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml"),
            _row(WORKSPACE_B, "/w/b/.mindstella/project-index.yaml"),
            _row("mindstella-agent-flows", "/p/agent-flows/dev-docs.yaml"),
        ]
    }
    # 実行
    result = startup.workspace_ids(settings)
    # 検証
    assert result == [WORKSPACE_A, WORKSPACE_B]


def test_check_agent_flows_source(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """前のプラグインを指していれば config だけを書き換える（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    settings = {
        "version": "v1",
        "sources": [_row("mindstella-agent-flows", "/old/plugin/agent-flows/dev-docs.yaml")],
    }
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: settings))
    monkeypatch.setattr(
        project_index,
        "patch_source",
        fake_like(project_index.patch_source)(lambda port, source_id, changes: patched.append((port, source_id, changes))),
    )
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path))
    # 検証
    assert result is True
    assert patched == [(1, "mindstella-agent-flows", {"config": _current_agent_flows_config()})]


def test_check_agent_flows_source_when_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """今のプラグインを指していれば書き換えない（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    settings = {
        "version": "v1",
        "sources": [_row("mindstella-agent-flows", _current_agent_flows_config())],
    }
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: settings))
    monkeypatch.setattr(project_index, "patch_source", fake_like(project_index.patch_source)(lambda port, source_id, changes: patched.append((port, source_id, changes))))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path))
    # 検証
    assert result is False
    assert patched == []


def test_check_agent_flows_source_when_config_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """config が今のパス 1 つの並びなら書き換えない（正常系）。"""
    # 準備
    patched: list[tuple[int, str, dict[str, object]]] = []
    settings = {
        "version": "v1",
        "sources": [
            {
                "id": "mindstella-agent-flows",
                "config": [_current_agent_flows_config()],
                "outsideRead": True,
            }
        ],
    }
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: settings))
    monkeypatch.setattr(project_index, "patch_source", fake_like(project_index.patch_source)(lambda port, source_id, changes: patched.append((port, source_id, changes))))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path))
    # 検証
    assert result is False
    assert patched == []


def test_check_agent_flows_source_when_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """行が無ければ追加しない（正常系）。"""
    # 準備
    called: list[str] = []
    settings = {"version": "v1", "sources": [_row(WORKSPACE_A, "/w/a/.mindstella/dev-docs.yaml")]}
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: settings))
    monkeypatch.setattr(project_index, "patch_source", ignoring_args(lambda: called.append("patch")))
    monkeypatch.setattr(project_index, "add_source", ignoring_args(lambda: called.append("add")))
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path))
    # 検証
    assert result is False
    assert called == []


@pytest.mark.parametrize(
    "failing",
    [pytest.param("get_settings", id="get"), pytest.param("patch_source", id="patch")],
)
def test_check_agent_flows_source_when_project_index_fails(
    failing: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """project-index に失敗しても例外を送信しない（正常系）。"""
    # 準備
    settings = {
        "version": "v1",
        "sources": [_row("mindstella-agent-flows", "/old/plugin/agent-flows/dev-docs.yaml")],
    }

    def fail(*args: object, **kwargs: object) -> None:
        """つながらなかったことにする。"""
        raise ProjectIndexError(None, "つながりません")

    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: settings))
    monkeypatch.setattr(project_index, "patch_source", ignoring_args(lambda: None))
    monkeypatch.setattr(project_index, failing, fail)
    caplog.set_level(logging.INFO)
    # 実行
    result = startup.check_agent_flows_source(_context(tmp_path))
    # 検証
    assert result is False
    assert len(_errors(caplog, logging.WARNING)) == 1


def test_start_agent_flows_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """daemon のスレッドで 1 回呼ぶ（正常系）。"""
    # 準備
    called: list[object] = []
    monkeypatch.setattr(startup, "check_agent_flows_source", fake_like(startup.check_agent_flows_source)(lambda ctx: called.append(ctx) or False))
    ctx = _context(tmp_path)
    # 実行
    thread = startup.start_agent_flows_check(ctx)
    assert thread is not None
    thread.join(timeout=5)
    # 検証
    assert thread.daemon is True
    assert called == [ctx]


def test_start_agent_flows_check_when_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """隔てた起動ではスレッドを始めない（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ISOLATED", "1")
    called: list[object] = []
    monkeypatch.setattr(startup, "check_agent_flows_source", fake_like(startup.check_agent_flows_source)(lambda ctx: called.append(ctx) or False))
    caplog.set_level(logging.INFO)
    # 実行
    thread = startup.start_agent_flows_check(_context(tmp_path))
    # 検証
    assert thread is None
    assert called == []
    assert len(_skipped(caplog, "agent_flows_check")) == 1


def _served_registry() -> serve.PreviewRegistry:
    """常駐サーバーのポートを 8784 にした配信の台帳を作る。"""
    return serve.PreviewRegistry(threading.Lock(), port=8784)


def test_serve_registered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
) -> None:
    """ID の一覧のうち配信元の行があるワークスペースを配り、配れないものを飛ばして README を書き直す（正常系）。"""
    # 準備
    first = make_workspace(make_item("D-1"), name="first")
    broken = make_workspace(
        settings={**valid_settings, "display": {"visible_kinds": ["rainbow"]}}, name="broken"
    )
    readme.write_readme(first, preview_url="http://127.0.0.1:47800/w/mindstella-x-1/")
    first_id = workspace_id_of(first)
    broken_id = workspace_id_of(broken)
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [first_id, WORKSPACE_B, broken_id])

    def fake_get_settings(port: int, **kwargs: object) -> dict[str, object]:
        """A と C（broken）の行だけを返却する。"""
        return {
            "version": "v1",
            "sources": [
                _row(first_id, str(first / ".mindstella" / "dev-docs.yaml")),
                _row(broken_id, str(broken / ".mindstella" / "dev-docs.yaml")),
            ],
        }

    monkeypatch.setattr(project_index, "get_settings", fake_get_settings)
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, pi_port=1, previews=previews)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.serve_registered(ctx)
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


def test_serve_registered_when_project_index_down(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """project-index に問い合わせられなければ配らずに None を返却する（異常系）。"""
    # 準備
    state_root = tmp_path / "state"
    state.create_ids_if_missing(state_root, [WORKSPACE_A])
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        free_port = int(probe.getsockname()[1])
    previews = _served_registry()
    ctx = FakeContext(state_root=state_root, pi_port=free_port, previews=previews)
    caplog.set_level(logging.INFO)
    # 実行
    try:
        result = startup.serve_registered(ctx)
        served = previews.listing()
    finally:
        previews.stop_all()
    # 検証
    assert result is None
    assert served == []
    assert len(_errors(caplog, logging.WARNING)) == 1


def test_start_serve_registered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """daemon のスレッドで 1 回呼ぶ（正常系）。"""
    # 準備
    called: list[object] = []
    monkeypatch.setattr(startup, "serve_registered", fake_like(startup.serve_registered)(lambda ctx: called.append(ctx) or 0))
    ctx = _context(tmp_path)
    # 実行
    thread = startup.start_serve_registered(ctx)
    assert thread is not None
    thread.join(timeout=5)
    # 検証
    assert thread.daemon is True
    assert called == [ctx]


def test_start_serve_registered_when_isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """隔てた起動ではスレッドを始めない（正常系）。"""
    # 準備
    monkeypatch.setenv("MINDSTELLA_ISOLATED", "1")
    called: list[object] = []
    monkeypatch.setattr(startup, "serve_registered", fake_like(startup.serve_registered)(lambda ctx: called.append(ctx) or 0))
    caplog.set_level(logging.INFO)
    # 実行
    thread = startup.start_serve_registered(_context(tmp_path))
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
def test_is_parent_alive_when_env(error: OSError | None, expected: bool) -> None:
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
def test_is_parent_alive_when_ppid(ppid: int, expected: bool) -> None:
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
    thread.join(timeout=5)
    # 検証
    assert thread.daemon is True
    assert thread.is_alive() is False
    assert exits == ["exit"]
    records = [r for r in _errors(caplog, logging.INFO) if r.getMessage() == "mindstella.startup.parent_exited"]
    assert len(records) == 1
    assert getattr(records[0], "pid", None) == 1234
    assert getattr(records[0], "source", None) == "env"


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
    thread.join(timeout=5)
    # 検証
    assert thread.is_alive() is False
    assert exits == []
