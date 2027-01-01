"""state.py（常駐サーバーの状態のフォルダの読み書き）の単体テスト。"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from fakes import fake_like
from json_values import as_dict, as_str
from mindstella.shared import state
from mindstella.shared.state import LaunchOptions, SessionState

if TYPE_CHECKING:
    from collections.abc import Callable

# テストのワークスペースの ID
WORKSPACE_ID = "mindstella-家計簿-3f2a9c"

# 読み込み直しの記録の開いた回の ID
PAGE_ID = "3f2a9c1e-8b7d-4c2a-9e1f-0a1b2c3d4e5f"

# 読み込み直しの記録を受け付けた日時
RECEIVED_AT = "2026-12-03T05:50:01+00:00"


def _session(**changes: object) -> SessionState:
    """既定の値の MindStella のセッションの状態を作る。"""
    default = SessionState(
        session="S-0123456789ab", status="running", started_at="2026-11-15T00:00:00+00:00"
    )
    return replace(default, **changes)


@pytest.mark.parametrize(
    ("environ", "relative"),
    [
        pytest.param({"XDG_STATE_HOME": "/tmp/x"}, None, id="xdg"),
        pytest.param({}, ".local/state/mindstella", id="home"),
    ],
)
def test_state_root(
    environ: dict[str, str], relative: str | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """XDG_STATE_HOME があればその下、無ければ ~/.local/state の下の mindstella を返却する。"""
    monkeypatch.setattr(Path, "home", fake_like(Path.home)(lambda: tmp_path))
    expected = Path("/tmp/x/mindstella") if relative is None else tmp_path / relative
    assert state.state_root(environ) == expected


def test_read_ids(tmp_path: Path) -> None:
    """ファイルが無ければ空の並び、あれば ids を返却する。"""
    assert state.read_ids(tmp_path) == []
    (tmp_path / state.IDS_FILE).write_text("ids:\n  - a\n  - b\n", encoding="utf-8")
    assert state.read_ids(tmp_path) == ["a", "b"]


@pytest.mark.parametrize(
    ("text", "error"),
    [
        pytest.param("ids: [a, b\n", yaml.YAMLError, id="broken_yaml"),
        pytest.param("ids: a\n", ValueError, id="not_list"),
    ],
)
def test_read_ids_when_unreadable(text: str, error: type[Exception], tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """読めない一覧は traceback を付けずに記録して送出する（異常系）。"""
    # 準備
    (tmp_path / state.IDS_FILE).write_text(text, encoding="utf-8")
    caplog.set_level(logging.ERROR, logger="mindstella.state")
    # 実行
    with pytest.raises(error):
        state.read_ids(tmp_path)
    # 検証
    records = [record for record in caplog.records if record.getMessage() == "mindstella.state.read_failed"]
    assert len(records) == 1
    assert records[0].levelno == logging.ERROR
    assert records[0].exc_info is None


def _write_ids_text(text: str) -> Callable[[Path], None]:
    """状態のフォルダに workspaces.yaml を書き込む関数を返却する。"""

    def write(root: Path) -> None:
        """workspaces.yaml に text を書き込む。"""
        (root / state.IDS_FILE).write_text(text, encoding="utf-8")

    return write


def _leave_empty(root: Path) -> None:
    """状態のフォルダに何も書き込まない。"""


@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        pytest.param(_leave_empty, False, id="missing"),
        pytest.param(_write_ids_text(""), True, id="empty"),
        pytest.param(_write_ids_text("ids: [a, b\n"), True, id="unreadable"),
    ],
)
def test_ids_exist(prepare: Callable[[Path], None], *, expected: bool, tmp_path: Path) -> None:
    """ファイルの有無を返却する（正常系）。"""
    # 準備
    prepare(tmp_path)
    # 実行
    result = state.ids_exist(tmp_path)
    # 検証
    assert result is expected


@pytest.mark.parametrize(
    ("prepare", "expected_created", "expected_ids"),
    [
        pytest.param(_leave_empty, True, ["a", "b"], id="missing"),
        pytest.param(_write_ids_text("ids:\n  - c\n"), False, ["c"], id="exists"),
    ],
)
def test_create_ids_if_missing(
    prepare: Callable[[Path], None],
    *,
    expected_created: bool,
    expected_ids: list[str],
    tmp_path: Path,
) -> None:
    """無ければ書き込み、あれば書き込まない（正常系）。"""
    # 準備
    prepare(tmp_path)
    # 実行
    created = state.create_ids_if_missing(tmp_path, ["a", "b"])
    # 検証
    assert created is expected_created
    assert state.read_ids(tmp_path) == expected_ids


def test_add_id(tmp_path: Path) -> None:
    """同じ ID を 2 回足しても 1 件だけになる。"""
    state.add_id(tmp_path, WORKSPACE_ID)
    state.add_id(tmp_path, WORKSPACE_ID)
    assert state.read_ids(tmp_path) == [WORKSPACE_ID]


def test_add_id_concurrent(tmp_path: Path) -> None:
    """2 つのスレッドから別の ID を 50 回ずつ追加しても失わない。"""

    def add_many(prefix: str) -> None:
        """頭の文字を付けた ID を 50 個足す。"""
        for number in range(50):
            state.add_id(tmp_path, f"{prefix}-{number}")

    threads = [threading.Thread(target=add_many, args=(prefix,)) for prefix in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(state.read_ids(tmp_path)) == 100


def test_read_session(tmp_path: Path) -> None:
    """無ければ None、書き込んだ後は書き込んだ値を返却する。"""
    assert state.read_session(tmp_path, WORKSPACE_ID) is None
    written = _session(pane="mindstella-家計簿-3f2a9c:0.0")
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: written)
    assert state.read_session(tmp_path, WORKSPACE_ID) == written


@pytest.mark.parametrize(
    ("sessions", "expected"),
    [
        pytest.param([_session(responding=True)], True, id="responding"),
        pytest.param([_session(responding=False)], False, id="not-responding"),
        pytest.param([_session(session="S-other", responding=True)], False, id="other-session"),
        pytest.param([], False, id="no-session"),
    ],
)
def test_is_responding(tmp_path: Path, sessions: list[SessionState], *, expected: bool) -> None:
    """指定したセッションの、応答の途中の記録だけを真にする（正常系）。"""
    # 準備
    _write_sessions(tmp_path, sessions)
    # 実行
    result = state.is_responding(tmp_path, WORKSPACE_ID, _session().session)
    # 検証
    assert result is expected


def _write_sessions(root: Path, sessions: list[SessionState]) -> None:
    """セッションの状態を順に書き込む（空なら書き込まない）。"""
    for session in sessions:
        state.update_session(root, WORKSPACE_ID, lambda _current, value=session: value)


def test_update_session(tmp_path: Path) -> None:
    """引き渡した関数で書き換え、None を返却するとファイルを削除する。"""
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session())
    updated = state.update_session(
        tmp_path,
        WORKSPACE_ID,
        lambda current: None if current is None else _session(responding=True),
    )
    assert updated is not None
    assert updated.responding is True
    path = tmp_path / "workspaces" / WORKSPACE_ID / state.SESSION_FILE
    assert as_dict(cast("object", json.loads(path.read_text(encoding="utf-8"))))["responding"] is True
    assert state.update_session(tmp_path, WORKSPACE_ID, lambda _current: None) is None
    assert not path.exists()


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        pytest.param("stopped", None, id="stopped"),
        pytest.param("crashed", None, id="crashed"),
        pytest.param("running", {"session": "S-1"}, id="running"),
        pytest.param("restarting", {"session": "S-1"}, id="restarting"),
    ],
)
def test_update_session_deletes_response(
    tmp_path: Path, status: str, expected: dict[str, object] | None
) -> None:
    """止まった状態にすると、応答の記録と再開の状況を削除する（正常系）。"""
    # 準備
    state.write_response(tmp_path, WORKSPACE_ID, {"session": "S-1"})
    state.write_response_failure(tmp_path, WORKSPACE_ID, {"session": "S-1"})
    # 実行
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session(status=status))
    # 検証
    assert state.read_response(tmp_path, WORKSPACE_ID) == expected
    assert state.read_response_failure(tmp_path, WORKSPACE_ID) == expected


def test_update_session_concurrent(tmp_path: Path) -> None:
    """2 つのスレッドから別のキーを切り替えても、両方の切り替えが残る。"""
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session())

    def toggle(key: str) -> None:
        """キーを 50 回切り替え、最後に真にする。"""
        for number in range(51):
            value = number % 2 == 0

            def change(current: SessionState | None, *, value: bool = value) -> SessionState | None:
                """1 つのキーだけを書き換える。"""
                assert current is not None
                return current.replace(**{key: value})

            state.update_session(tmp_path, WORKSPACE_ID, change)

    threads = [
        threading.Thread(target=toggle, args=(key,)) for key in ("pending_write", "responding")
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    final = state.read_session(tmp_path, WORKSPACE_ID)
    assert final is not None
    assert final.pending_write is True
    assert final.responding is True


def _write_launch_json(root: Path, content: dict[str, object] | None) -> None:
    """`launch.json` に JSON をそのまま書き込む。`None` なら作らない。"""
    if content is None:
        return
    folder = state.workspace_dir(root, WORKSPACE_ID)
    folder.mkdir(parents=True)
    (folder / state.LAUNCH_FILE).write_text(json.dumps(content), encoding="utf-8")


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(None, None, id="missing"),
        pytest.param(
            {"mcp_config": None, "plugin_dirs": []},
            LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=[]),
            id="without_system_prompt_files",
        ),
        pytest.param(
            {"mcp_config": None, "plugin_dirs": [], "system_prompt_files": ["/a.md"]},
            LaunchOptions(mcp_config=None, plugin_dirs=[], system_prompt_files=["/a.md"]),
            id="with_system_prompt_files",
        ),
    ],
)
def test_read_launch(tmp_path: Path, content: dict[str, object] | None, expected: LaunchOptions | None) -> None:
    """無ければ None、空の指定は空の LaunchOptions を返却する（正常系）。"""
    # 準備
    _write_launch_json(tmp_path, content)
    # 実行
    result = state.read_launch(tmp_path, WORKSPACE_ID)
    # 検証
    assert result == expected


def test_write_launch(tmp_path: Path) -> None:
    """書き込んだものを読み込める（正常系）。"""
    # 準備
    options = LaunchOptions(
        mcp_config={"mcpServers": {"aituber": {"command": "a"}}},
        plugin_dirs=["/p"],
        system_prompt_files=["/s.md"],
    )
    # 実行
    state.write_launch(tmp_path, WORKSPACE_ID, options)
    # 検証
    assert state.read_launch(tmp_path, WORKSPACE_ID) == options


def test_delete_workspace_state(tmp_path: Path) -> None:
    """フォルダを中身ごと削除し、ids は変えない（正常系）。"""
    # 準備
    state.add_id(tmp_path, WORKSPACE_ID)
    folder = state.workspace_dir(tmp_path, WORKSPACE_ID)
    (folder / "snapshot").mkdir(parents=True)
    (folder / "session.json").write_text("{}", encoding="utf-8")
    # 実行
    state.delete_workspace_state(tmp_path, WORKSPACE_ID)
    # 検証
    assert not folder.exists()
    assert state.read_ids(tmp_path) == [WORKSPACE_ID]


def test_delete_workspace_state_when_missing(tmp_path: Path) -> None:
    """フォルダが無ければ何もしない（正常系）。"""
    # 実行
    state.delete_workspace_state(tmp_path, WORKSPACE_ID)
    # 検証
    assert not state.workspace_dir(tmp_path, WORKSPACE_ID).exists()


def test_delete_launch(tmp_path: Path) -> None:
    """あっても無くても、削除した後はファイルが無い。"""
    state.delete_launch(tmp_path, WORKSPACE_ID)
    state.write_launch(tmp_path, WORKSPACE_ID, LaunchOptions(mcp_config=None, plugin_dirs=[]))
    state.delete_launch(tmp_path, WORKSPACE_ID)
    assert state.read_launch(tmp_path, WORKSPACE_ID) is None


def test_read_specified_account(tmp_path: Path) -> None:
    """無ければ None、書き込んだ後は書き込んだ値を返却する（正常系）。"""
    # 準備・実行・検証: ファイルが無い
    assert state.read_specified_account(tmp_path, WORKSPACE_ID) is None
    # 準備
    state.set_specified_account(tmp_path, WORKSPACE_ID, "/c")
    # 実行・検証: 書き込んだ値
    assert state.read_specified_account(tmp_path, WORKSPACE_ID) == "/c"
    # 準備
    state.set_specified_account(tmp_path, WORKSPACE_ID, None)
    # 実行・検証: 解除した後
    assert state.read_specified_account(tmp_path, WORKSPACE_ID) is None


@pytest.mark.parametrize(
    ("has_session", "account", "expected_session"),
    [
        pytest.param(True, "/c", "/c", id="session-and-account"),
        pytest.param(True, None, None, id="session-and-release"),
        pytest.param(False, "/c", None, id="no-session"),
    ],
)
def test_set_specified_account(
    *,
    has_session: bool, account: str | None, expected_session: str | None, tmp_path: Path
) -> None:
    """account.json と session.json の両方を書き換え、session.json が無ければ作らない（正常系）。"""
    # 準備
    if has_session:
        state.update_session(
            tmp_path, WORKSPACE_ID, lambda _current: _session(specified_account="/old")
        )
    # 実行
    written = state.set_specified_account(tmp_path, WORKSPACE_ID, account)
    # 検証
    account_path = tmp_path / "workspaces" / WORKSPACE_ID / state.ACCOUNT_FILE
    stored = as_dict(cast("object", json.loads(account_path.read_text(encoding="utf-8"))))
    assert stored["specified_account"] == account
    assert as_str(stored["updated_at"]).endswith("+00:00")
    session = state.read_session(tmp_path, WORKSPACE_ID)
    assert (written.specified_account if written else None) == expected_session
    assert (session.specified_account if session else None) == expected_session


def test_set_specified_account_concurrent(tmp_path: Path) -> None:
    """update_session と並行しても失わず、session.json の指定が account.json と同じになる（正常系）。"""
    # 準備
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session())

    def set_accounts() -> None:
        """指定を 50 回書き換え、最後に /last にする。"""
        for number in range(50):
            state.set_specified_account(tmp_path, WORKSPACE_ID, f"/a{number}")
        state.set_specified_account(tmp_path, WORKSPACE_ID, "/last")

    def toggle_responding() -> None:
        """responding を 50 回切り替え、最後に真にする。"""
        for number in range(51):
            value = number % 2 == 0

            def change(current: SessionState | None, *, value: bool = value) -> SessionState | None:
                """responding だけを書き換える。"""
                assert current is not None
                return current.replace(responding=value)

            state.update_session(tmp_path, WORKSPACE_ID, change)

    threads = [threading.Thread(target=set_accounts), threading.Thread(target=toggle_responding)]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 検証
    final = state.read_session(tmp_path, WORKSPACE_ID)
    assert final is not None
    assert final.responding is True
    assert final.specified_account == "/last"
    assert state.read_specified_account(tmp_path, WORKSPACE_ID) == "/last"


def _reload_entry(seq: int) -> state.ReloadLogEntry:
    """開いた回 PAGE_ID の連番 seq の読み込み直しの記録を作る。"""
    return state.ReloadLogEntry(
        page_id=PAGE_ID,
        seq=seq,
        at="2026-12-03T05:50:00.123Z",
        event="pagehide",
        phase="recording",
        recording_id="9b1d2e3f-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
        detail={"persisted": False},
    )


def _reload_log_path(root: Path) -> Path:
    """ワークスペースの読み込み直しの記録のファイルのパス。"""
    return state.workspace_dir(root, WORKSPACE_ID) / state.RELOAD_LOG_FILE


def _write_reload_log(root: Path, text: str) -> Path:
    """読み込み直しの記録のファイルを text の中身で作る。"""
    path = _reload_log_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _reload_log_lines(root: Path) -> list[dict[str, object]]:
    """読み込み直しの記録のファイルの全行を JSON として読む。"""
    return [as_dict(cast("object", json.loads(line))) for line in _reload_log_path(root).read_text(encoding="utf-8").splitlines()]


def test_append_reload_log(tmp_path: Path) -> None:
    """ファイルと同じ呼び出しの中の重複を除いて追記する（正常系）。"""
    # 準備
    _write_reload_log(
        tmp_path, json.dumps({"page_id": PAGE_ID, "seq": 1, "received_at": "2026-12-03T05:00:00+00:00"}) + "\n"
    )
    # 実行
    result = state.append_reload_log(
        tmp_path,
        WORKSPACE_ID,
        [_reload_entry(1), _reload_entry(2), _reload_entry(2), _reload_entry(3)],
        received_at=RECEIVED_AT,
    )
    # 検証
    assert result == state.ReloadLogAppend(appended=2, duplicates=2)
    lines = _reload_log_lines(tmp_path)
    assert [line["seq"] for line in lines] == [1, 2, 3]
    assert lines[1] == {
        "page_id": PAGE_ID,
        "seq": 2,
        "at": "2026-12-03T05:50:00.123Z",
        "event": "pagehide",
        "phase": "recording",
        "recording_id": "9b1d2e3f-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
        "detail": {"persisted": False},
        "received_at": RECEIVED_AT,
    }
    assert lines[2]["received_at"] == RECEIVED_AT


def test_append_reload_log_when_over_limit(tmp_path: Path) -> None:
    """上限を超えたら先頭の行から削除する（正常系）。"""
    # 準備（1 行の大きさは連番が 1 桁のあいだ同じ）
    state.append_reload_log(tmp_path, WORKSPACE_ID, [_reload_entry(1)], received_at=RECEIVED_AT)
    line_size = _reload_log_path(tmp_path).stat().st_size
    limit = line_size * 2
    # 実行
    state.append_reload_log(tmp_path, WORKSPACE_ID, [_reload_entry(2)], received_at=RECEIVED_AT, limit=limit)
    state.append_reload_log(tmp_path, WORKSPACE_ID, [_reload_entry(3)], received_at=RECEIVED_AT, limit=limit)
    # 検証
    assert [line["seq"] for line in _reload_log_lines(tmp_path)] == [2, 3]
    assert _reload_log_path(tmp_path).stat().st_size <= limit


def test_append_reload_log_when_broken_line(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """壊れた行があっても追記する（正常系）。"""
    # 準備
    path = _write_reload_log(tmp_path, "{broken\n")
    caplog.set_level(logging.WARNING, logger="mindstella.state")
    # 実行
    result = state.append_reload_log(tmp_path, WORKSPACE_ID, [_reload_entry(1)], received_at=RECEIVED_AT)
    # 検証
    assert result == state.ReloadLogAppend(appended=1, duplicates=0)
    assert path.read_text(encoding="utf-8").splitlines()[0] == "{broken"
    assert len([record for record in caplog.records if record.levelno == logging.WARNING]) == 1


def test_append_reload_log_concurrent(tmp_path: Path) -> None:
    """並行して呼んでも重複しない（正常系）。"""
    # 準備
    entries = [_reload_entry(seq) for seq in range(1, 21)]
    results: list[state.ReloadLogAppend] = []

    def append() -> None:
        """同じ 20 件を追記し、結果を記録する。"""
        results.append(state.append_reload_log(tmp_path, WORKSPACE_ID, entries, received_at=RECEIVED_AT))

    threads = [threading.Thread(target=append), threading.Thread(target=append)]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 検証
    assert len(_reload_log_lines(tmp_path)) == 20
    assert sum(result.appended for result in results) == 20


def test_append_reload_log_when_unwritable(tmp_path: Path) -> None:
    """書き込めなければ OSError を送出する（異常系）。"""
    # 準備
    path = _write_reload_log(tmp_path, "")
    path.chmod(0o400)
    path.parent.chmod(0o500)
    try:
        # 実行・検証
        with pytest.raises(OSError, match="Permission denied"):
            state.append_reload_log(tmp_path, WORKSPACE_ID, [_reload_entry(1)], received_at=RECEIVED_AT)
        assert path.read_text(encoding="utf-8") == ""
    finally:
        path.parent.chmod(0o700)
        path.chmod(0o600)


def test_write_system_prompt(tmp_path: Path) -> None:
    """上書き保存すると後の本文だけが残る（正常系）。"""
    # 準備
    state.write_system_prompt(tmp_path, WORKSPACE_ID, "a")
    # 実行
    path = state.write_system_prompt(tmp_path, WORKSPACE_ID, "b")
    # 検証
    assert path == state.workspace_dir(tmp_path, WORKSPACE_ID) / "system-prompt.md"
    assert path.read_text(encoding="utf-8") == "b"
    assert sorted(entry.name for entry in path.parent.iterdir()) == ["system-prompt.md"]


def _write_watch(root: Path, before: dict[str, object] | None) -> None:
    """入力の状況を書き込む（None なら作らない）。"""
    state.update_input_watch(root, WORKSPACE_ID, lambda _current: before)


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(None, {"session": "S-1"}, id="created"),
        pytest.param({"session": "S-1"}, None, id="removed"),
        pytest.param(None, None, id="kept_missing"),
    ],
)
def test_update_input_watch(
    tmp_path: Path, before: dict[str, object] | None, after: dict[str, object] | None
) -> None:
    """鍵の中で書き換え、None で削除する（正常系）。"""
    # 準備
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session())
    _write_watch(tmp_path, before)
    seen: list[dict[str, object] | None] = []

    def _change(current: dict[str, object] | None) -> dict[str, object] | None:
        """引き渡された今の中身を記録し、決めた中身を返却する。"""
        seen.append(current)
        return after

    # 実行
    result = state.update_input_watch(tmp_path, WORKSPACE_ID, _change)
    # 検証
    assert result == after
    assert seen == [before]
    assert state.read_input_watch(tmp_path, WORKSPACE_ID) == after
    path = state.workspace_dir(tmp_path, WORKSPACE_ID) / "input-watch.json"
    assert path.exists() is (after is not None)
    assert state.read_session(tmp_path, WORKSPACE_ID) == _session()


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(None, {"session": "S-1"}, id="created"),
        pytest.param({"session": "S-1"}, None, id="removed"),
    ],
)
def test_update_permission_dialog(
    tmp_path: Path, before: dict[str, object] | None, after: dict[str, object] | None
) -> None:
    """鍵の中で書き換え、None で削除する（正常系）。"""
    # 準備
    state.update_session(tmp_path, WORKSPACE_ID, lambda _current: _session())
    _write_watch(tmp_path, {"session": "S-1"})
    state.update_permission_dialog(tmp_path, WORKSPACE_ID, lambda _current: before)
    # 実行
    result = state.update_permission_dialog(tmp_path, WORKSPACE_ID, lambda _current: after)
    # 検証
    assert result == after
    assert state.read_permission_dialog(tmp_path, WORKSPACE_ID) == after
    path = state.workspace_dir(tmp_path, WORKSPACE_ID) / "permission-dialog.json"
    assert path.exists() is (after is not None)
    assert state.read_session(tmp_path, WORKSPACE_ID) == _session()
    assert state.read_input_watch(tmp_path, WORKSPACE_ID) == {"session": "S-1"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(None, {"session": "S-1"}, id="created"),
        pytest.param({"session": "S-1"}, None, id="removed"),
    ],
)
def test_update_first_message(
    tmp_path: Path, before: dict[str, object] | None, after: dict[str, object] | None
) -> None:
    """鍵の中で書き換え、None で削除する（正常系）。"""
    # 準備
    _write_watch(tmp_path, {"session": "S-1"})
    state.update_first_message(tmp_path, WORKSPACE_ID, lambda _current: before)
    # 実行
    result = state.update_first_message(tmp_path, WORKSPACE_ID, lambda _current: after)
    # 検証
    assert result == after
    assert state.read_first_message(tmp_path, WORKSPACE_ID) == after
    path = state.workspace_dir(tmp_path, WORKSPACE_ID) / "first-message.json"
    assert path.exists() is (after is not None)
    assert state.read_input_watch(tmp_path, WORKSPACE_ID) == {"session": "S-1"}


@pytest.mark.parametrize(
    ("before", "after"),
    [
        pytest.param(None, {"session": "S-1"}, id="created"),
        pytest.param({"session": "S-1"}, None, id="removed"),
    ],
)
def test_update_response_failure(
    tmp_path: Path, before: dict[str, object] | None, after: dict[str, object] | None
) -> None:
    """鍵の中で書き換え、None で削除する（正常系）。"""
    # 準備
    state.update_response_failure(tmp_path, WORKSPACE_ID, lambda _current: before)
    seen: list[dict[str, object] | None] = []

    def _change(current: dict[str, object] | None) -> dict[str, object] | None:
        """今の値を記録し、決めた値を返却する。"""
        seen.append(current)
        return after

    # 実行
    result = state.update_response_failure(tmp_path, WORKSPACE_ID, _change)
    # 検証
    assert (seen, result) == ([before], after)
    assert state.read_response_failure(tmp_path, WORKSPACE_ID) == after
    path = state.workspace_dir(tmp_path, WORKSPACE_ID) / "response-failure.json"
    assert path.exists() is (after is not None)


def test_update_input_watch_when_concurrent(tmp_path: Path) -> None:
    """同時の書き換えを失わない（正常系）。"""
    # 準備
    def _write(key: str) -> None:
        """key の値だけを 1 から 50 まで書き換える。"""
        for value in range(1, 51):
            state.update_input_watch(
                tmp_path, WORKSPACE_ID, lambda current, value=value: {**(current or {}), key: value}
            )

    threads = [threading.Thread(target=_write, args=(key,)) for key in ("a", "b")]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 検証
    assert state.read_input_watch(tmp_path, WORKSPACE_ID) == {"a": 50, "b": 50}


@pytest.mark.parametrize(
    "data", [pytest.param({"session": "S-1", "last_end": None}, id="written"), pytest.param(None, id="removed")]
)
def test_write_response(tmp_path: Path, data: dict[str, object] | None) -> None:
    """書き換えの関数の中から書き込み、None で削除する（正常系）。"""
    # 準備
    state.write_response(tmp_path, WORKSPACE_ID, {"session": "S-0"})

    def _change(_current: SessionState | None) -> SessionState:
        """session.json の鍵の中で、応答の記録を書き込む。"""
        state.write_response(tmp_path, WORKSPACE_ID, data)
        return _session()

    writing = threading.Thread(target=state.update_session, args=(tmp_path, WORKSPACE_ID, _change), daemon=True)
    # 実行
    writing.start()
    writing.join(timeout=10)
    # 検証
    assert not writing.is_alive()
    assert state.read_response(tmp_path, WORKSPACE_ID) == data


@pytest.mark.parametrize("data", [pytest.param({"session": "S-1"}, id="written"), pytest.param(None, id="removed")])
def test_write_response_failure(tmp_path: Path, data: dict[str, object] | None) -> None:
    """書き換えの関数の中から書き込み、None で削除する（正常系）。"""
    # 準備
    state.write_response_failure(tmp_path, WORKSPACE_ID, {"session": "S-0"})

    def _change(_current: SessionState | None) -> SessionState:
        """session.json の鍵の中で、再開の状況を書き込む。"""
        state.write_response_failure(tmp_path, WORKSPACE_ID, data)
        return _session()

    writing = threading.Thread(target=state.update_session, args=(tmp_path, WORKSPACE_ID, _change), daemon=True)
    # 実行
    writing.start()
    writing.join(timeout=10)
    # 検証
    assert not writing.is_alive()
    assert state.read_response_failure(tmp_path, WORKSPACE_ID) == data


def test_allowlist_lock(tmp_path: Path) -> None:
    """鍵を放すまで、ほかのスレッドを待たせる（正常系）。"""
    # 準備
    order: list[str] = []
    entered = threading.Event()

    def other() -> None:
        """鍵を取って記録する。"""
        entered.set()
        with state.allowlist_lock(tmp_path):
            order.append("other")

    thread = threading.Thread(target=other)
    # 実行
    with state.allowlist_lock(tmp_path):
        thread.start()
        entered.wait(timeout=10)
        thread.join(timeout=0.2)
        order.append("first")
    thread.join(timeout=10)
    # 検証
    assert order == ["first", "other"]
    assert (tmp_path / "allowed-operations.json.lock").exists()


def test_read_allowlist_record(tmp_path: Path) -> None:
    """書き込んだ値を読み込み、無ければ None（正常系）。"""
    # 実行
    before = state.read_allowlist_record(tmp_path / "s")
    state.write_allowlist_record(tmp_path / "s", {"status": "valid", "理由": "あ"})
    # 検証
    assert before is None
    assert state.read_allowlist_record(tmp_path / "s") == {"status": "valid", "理由": "あ"}
    assert "あ" in (tmp_path / "s" / "allowed-operations.json").read_text(encoding="utf-8")
