"""変更の検知の結合テスト。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from external_source_fixtures import external_item
from json_values import as_dict, as_dicts, as_int, as_list, as_str, as_strs
from project_index_fixtures import (
    FAKE_DOC_PATH,
    ProjectIndex,
    StartSlowProjectIndex,
    WriteDocsRelay,
    running_project_index,
)
from record_write_helpers import write_items
from workspace_fixtures import (
    LISTEN_HOST,
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    PROJECT_INDEX_PORT_ENV,
    RECORD_DIR,
    STATE_HOME_ENV,
    STATE_SESSION_FILE,
    STATE_SESSION_PATH,
    TEST_CLAUDE_SESSION_ID,
    workspace_id_of,
)

from .fixture_types import (
    MakeEdit,
    MakeItem,
    MakeWorkspace,
    McpServer,
    StartServer,
    WriteEdits,
)
from .http_helpers import EventStream, http_request, post_json
from .response_helpers import CRON, STOP, TASK, replace_json, response_file, response_record

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path

    from claude_pane_fixtures import StartClaudePane

# 外部の変更を自動で commit するまでの秒数を縮める環境変数と、テストで引き渡す秒数
EXTERNAL_DELAY_ENV = "MINDSTELLA_EXTERNAL_COMMIT_DELAY_SEC"
EXTERNAL_DELAY_SEC = 1

# 記録されるのを待つ上限秒数と、確認する間隔
WAIT_SEC = 10
POLL_SEC = 0.05

# 記録されないことを確認するために待つ秒数（変更の検知が確認する間隔 250ms を数回過ぎる長さ）
QUIET_SEC = 1.5

# 残った index.lock を待つ上限秒数（`workspace.git.timeout_sec` の既定値）と、上限を過ぎて記録されるのを待つ秒数
GIT_TIMEOUT_SEC = 10
AFTER_GIT_TIMEOUT_SEC = GIT_TIMEOUT_SEC + WAIT_SEC

# 保存待ちの編集をまとめて保存する API のパス
SAVE_PATH = "/api/edits/save"

# 状態のフォルダに書き込む MindStella のセッションの ID
WRITTEN_SESSION_ID = "S-000000000001"

# 外部の変更のまとまりの説明
EXTERNAL_SUMMARY = "ほかのセッションの書き込み"

# 本文を持つ D-1 の書き換える前と後の本文
BODY_BEFORE = "# 概要\n\n最初の段落です。\n"
BODY_AFTER = "# 概要\n\n書き換えた段落です。\n\n足した段落です。\n"


def _start(start_server: StartServer) -> McpServer:
    """外部の変更を自動で commit するまでの時間を縮めた常駐サーバーを起動する。"""
    return start_server(extra_env={EXTERNAL_DELAY_ENV: str(EXTERNAL_DELAY_SEC)})


def _serve(server: McpServer, root: Path) -> str:
    """配信を起動して変更の検知を始め、配信の URL を返却する。"""
    result = server.call("preview_url", workspace=str(root))
    assert result.is_error is False, result.text
    assert result.data is not None
    return str(result.data["url"])


def _replace(path: Path, text: str) -> None:
    """project-index の write_docs と同じく、一時ファイルに書き込んで置き換える。"""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _write_decisions(root: Path, *items: dict[str, object]) -> str:
    """`decisions.yaml` を items で置き換え、書き込んだ中身を返却する。"""
    text = yaml.safe_dump({"items": list(items)}, allow_unicode=True, sort_keys=False)
    _replace(root / RECORD_DIR / "decisions.yaml", text)
    return text


def _read(root: Path, name: str) -> object:
    """記録のフォルダの YAML を読み込む（無ければ None）。"""
    path = root / RECORD_DIR / name
    return cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))) if path.is_file() else None


def _wait(condition: Callable[[], bool], *, limit_sec: float = WAIT_SEC) -> None:
    """condition が真になるまで待つ。上限を過ぎたらテストを止める。"""
    deadline = time.monotonic() + limit_sec
    while not condition():
        assert time.monotonic() < deadline, "変更の検知が記録しません"
        time.sleep(POLL_SEC)


def _history_of(root: Path, item_id: str) -> dict[str, object]:
    """`history.yaml` の項目の行を返却する（無ければ空）。"""
    return as_dict(as_dict(as_dict(_read(root, "history.yaml") or {}).get("items") or {}).get(item_id, {}))


def _last_seq(root: Path) -> int:
    """`changes.yaml` の `last_seq` を返却する（無ければ 0）。"""
    return int(as_int(as_dict(_read(root, "changes.yaml") or {}).get("last_seq", 0)))


def _write_session(state_home: Path, root: Path, **values: object) -> None:
    """状態のフォルダにワークスペースの MindStella のセッションを書き込む。"""
    path = state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), STATE_SESSION_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    session = {
        "session": WRITTEN_SESSION_ID,
        "status": "running",
        "started_at": "2026-11-15T00:00:00+00:00",
        "claude_session_id": TEST_CLAUDE_SESSION_ID,
        **values,
    }
    path.write_text(json.dumps(session, ensure_ascii=False), encoding="utf-8")


def _revert(body: str, hunks: list[dict[str, object]]) -> str:
    """書き換えた後の本文に変更履歴の `body_diff` を後ろの行から適用し、書き換える前の本文を返却する。"""
    lines = body.splitlines()
    for hunk in sorted(hunks, key=lambda entry: as_int(entry["line"]), reverse=True):
        start = as_int(hunk["line"]) - 1
        lines[start : start + len(as_list(hunk["now"]))] = [line for line in as_strs(hunk["before"])]
    return "".join(f"{line}\n" for line in lines)


def test_normal(make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer) -> None:
    """通常のセッションの書き込みを外部の変更として記録し、60 秒後にまとまりにする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = _start(start_server)
    _serve(server, root)
    # 実行
    written = _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: bool(as_dict(_read(root, "changes.yaml") or {}).get("sets")))
    # 検証
    row = _history_of(root, "D-1")
    assert [(entry["before"], entry["by"]) for entry in as_dicts(row["history"])] == [({"answer": None}, "external")]
    assert row["updated_by"] == "external"
    assert (root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8") == written
    changes = _read(root, "changes.yaml")
    first = as_dict(as_list(as_dict(changes)["sets"])[0])
    assert (first["by"], first["summary"], first["changed"]) == ("external", EXTERNAL_SUMMARY, ["D-1"])
    assert as_dict(changes)["pending"] == {"added": [], "changed": []}


def test_normal_when_page_connected(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    open_events: Callable[[str], EventStream],
) -> None:
    """書き換えの通知につないだ画面が、記録を取得した場合も取得しない場合も、変更を記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = _serve(_start(start_server), root)
    events = open_events(url)
    # 実行（通知を受けて記録を取得する）
    _write_decisions(root, make_item("D-1", answer="1 回目の答え"))
    assert events.wait_for_changed(WAIT_SEC) is True
    fetched = http_request(url, "/api/records")
    _wait(lambda: _last_seq(root) == 1)
    first = _history_of(root, "D-1")
    # 実行（記録を取得しない）
    _write_decisions(root, make_item("D-1", answer="2 回目の答え"))
    _wait(lambda: _last_seq(root) == 2)
    second = _history_of(root, "D-1")
    # 検証
    assert fetched.status == 200
    assert as_dicts(fetched.json()["decisions"])[0]["answer"] == "1 回目の答え"
    assert [(entry["before"], entry["by"]) for entry in as_dicts(first["history"])] == [({"answer": None}, "external")]
    assert [(entry["before"], entry["by"]) for entry in as_dicts(second["history"])] == [
        ({"answer": "1 回目の答え"}, "external"),
        ({"answer": None}, "external"),
    ]


def test_normal_when_external_doc_slow(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    start_slow_project_index: StartSlowProjectIndex,
    open_events: Callable[[str], EventStream],
) -> None:
    """書き換えの通知を受けた画面の記録の取得が project-index の応答を待っている間も、変更を記録する（正常系）。"""
    # 準備
    fake = start_slow_project_index(doc_delay_sec=5)
    root = make_workspace(make_item("D-1"), external_item("A-1", FAKE_DOC_PATH))
    server = start_server(extra_env={EXTERNAL_DELAY_ENV: str(EXTERNAL_DELAY_SEC), PROJECT_INDEX_PORT_ENV: str(fake.port)})
    url = _serve(server, root)
    events = open_events(url)
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    assert events.wait_for_changed(WAIT_SEC) is True
    with ThreadPoolExecutor(max_workers=1) as pool:
        fetching = pool.submit(http_request, url, "/api/records")
        _wait(lambda: fake.doc_requests == 1 and bool(_history_of(root, "D-1").get("history")))
        responses_when_recorded = fake.doc_responses
    # 検証
    assert responses_when_recorded == 0
    assert [entry["by"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == ["external"]
    assert fetching.result().status == 200


def test_normal_when_responding(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """MindStella のセッションの応答の途中の書き込みは、そのセッションのまだまとめていない変更にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = _start(start_server)
    # 実行
    server.write_as_ai(root, lambda records: _write_decisions(root, make_item("D-1", answer="直した答え")))
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    # 検証
    row = _history_of(root, "D-1")
    assert row["updated_by"] == "ai"
    assert [entry["by"] for entry in as_dicts(row["history"])] == ["ai"]
    changes = _read(root, "changes.yaml")
    assert (as_dict(as_dict(changes)["pending"])["changed"], as_dict(as_dict(changes)["pending"])["by"]) == (["D-1"], "ai")
    assert as_dict(changes)["sets"] == []


@pytest.mark.parametrize(
    ("tasks", "crons", "session_id", "written_by", "changed", "pending_by", "set_count"),
    [
        pytest.param((TASK,), (), WRITTEN_SESSION_ID, "ai", ["D-1"], "ai", 0, id="task"),
        pytest.param((), (CRON,), WRITTEN_SESSION_ID, "external", [], None, 1, id="cron"),
        pytest.param((TASK,), (), "S-ffffffffffff", "external", [], None, 1, id="other-session"),
    ],
)
def test_normal_when_background_waiting(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
    tasks: tuple[dict[str, object], ...],
    crons: tuple[dict[str, object], ...],
    session_id: str,
    written_by: str,
    changed: list[str],
    pending_by: str | None,
    set_count: int,
) -> None:
    """応答の途中でなくても、バックグラウンドタスクの動作中の書き込みはセッションの変更にし、予約のみを待つ間は外部の変更にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    pane = start_claude_pane(mode="silent", cwd=root)
    state_home = tmp_path / "state"
    _write_session(
        state_home,
        root,
        responding=False,
        pane=pane.session["tmux_pane"],
        socket=as_str(pane.session["tmux"]).split(",", 1)[0],
        pid=pane.session["claude_pid"],
        pid_started_at=pane.session["claude_started_at"],
    )
    session_file = state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), STATE_SESSION_FILE)
    replace_json(response_file(session_file), response_record(session_id, STOP, tasks=tasks, crons=crons))
    _serve(_start(start_server), root)
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    # 検証
    assert [entry["by"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == [written_by]
    changes = as_dict(_read(root, "changes.yaml"))
    pending = as_dict(changes["pending"])
    assert (pending["changed"], pending.get("by")) == (changed, pending_by)
    assert [entry["by"] for entry in as_dicts(changes["sets"])] == ["external"] * set_count


def test_normal_when_session_crashed(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """状態が応答の途中でも、ペインとプロセスが無ければ外部の変更にする（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    ended = subprocess.Popen(["true"])
    ended.wait()
    _write_session(
        tmp_path / "state",
        root,
        responding=True,
        pane="%9999",
        socket=str(tmp_path / "no-tmux-socket"),
        pid=ended.pid,
        pid_started_at="0",
    )
    server = _start(start_server)
    _serve(server, root)
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: bool(as_dict(_read(root, "changes.yaml") or {}).get("sets")))
    # 検証
    assert [entry["by"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == ["external"]
    assert as_dicts(as_dict(_read(root, "changes.yaml"))["sets"])[0]["changed"] == ["D-1"]


def test_normal_when_screen_save(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_edit: MakeEdit,
    write_edits: WriteEdits,
    start_server: StartServer,
) -> None:
    """画面の保存が書き込んだ変更を二重に記録しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_edits(root, make_edit("E-1", value="画面の答え"))
    server = _start(start_server)
    url = _serve(server, root)
    # 実行
    saved = post_json(url, SAVE_PATH, {})
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    # 検証
    assert saved.status == 200
    assert [entry["by"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == ["user"]
    assert [entry["by"] for entry in as_dicts(as_dict(_read(root, "changes.yaml"))["sets"])] == ["user"]


def test_normal_when_git_checkout(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """checkout による書き換えは記録しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="main の答え"))

    def _git(*args: str) -> None:
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)

    _git("init", "-b", "main")
    _git("config", "user.name", "テスト")
    _git("config", "user.email", "test@example.com")
    _git("add", "-A")
    _git("commit", "-m", "main")
    _git("checkout", "-b", "other")
    _write_decisions(root, make_item("D-1", answer="other の答え"))
    _git("commit", "-am", "other")
    _git("checkout", "main")
    server = _start(start_server)
    _serve(server, root)
    # 実行
    _git("checkout", "other")
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    checked_out = (_history_of(root, "D-1").get("history"), _read(root, "changes.yaml"))
    _write_decisions(root, make_item("D-1", answer="checkout の後に直した答え"))
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert checked_out[0] is None
    assert checked_out[1] is None or (
        as_dict(checked_out[1])["sets"] == [] and as_dict(checked_out[1])["pending"] == {"added": [], "changed": []}
    )
    assert [entry["before"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == [
        {"answer": "other の答え"}
    ]


def test_normal_when_duplicate_ids(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    start_claude_pane: StartClaudePane,
    open_events: Callable[[str], EventStream],
) -> None:
    """同じ ID の項目が 2 件になったら、画面とペインへ 1 回知らせる（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    pane = start_claude_pane(mode="silent", cwd=root)
    _write_session(
        tmp_path / "state",
        root,
        pane=pane.session["tmux_pane"],
        socket=as_str(pane.session["tmux"]).split(",", 1)[0],
        pid=pane.session["claude_pid"],
        pid_started_at=pane.session["claude_started_at"],
    )
    server = _start(start_server)
    stream = open_events(_serve(server, root))
    # 実行
    _write_decisions(root, make_item("D-1"), make_item("D-1", title="もう 1 件"))
    first = stream.collect(QUIET_SEC)
    _write_decisions(root, make_item("D-1", answer="答え"), make_item("D-1", title="もう 1 件"))
    second = stream.collect(QUIET_SEC)
    # 検証
    events = [entry for entry in [*first, *second] if entry[0] == "duplicate_ids"]
    # 接続の時点の 1 回は、書き換えの前に求め終えた場合のみ空の配列で先に届く
    notified = ("duplicate_ids", '["D-1"]')
    assert events in ([notified], [("duplicate_ids", "[]"), notified])
    # ペインは貼り付けの文字列を折り返して見せるので、行をつないで数える
    pasted = "".join(pane.capture().splitlines()).count("[mindstella] 同じ ID の項目が 2 件あります: D-1")
    assert pasted == 1, pane.capture()


def test_normal_when_history_limit_exceeded(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    start_server: StartServer,
) -> None:
    """保持する回数を超えた旧変更履歴を削除し、同じ中身の書き換えでは追加しない（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        settings={**valid_settings, "history_limit": 1},
        bodies={"D-1.mark.md": BODY_BEFORE},
    )
    server = _start(start_server)
    _serve(server, root)
    body = root / "docs" / "D-1.mark.md"
    # 実行
    _write_decisions(root, make_item("D-1", body="../docs/D-1.mark.md", answer="直した答え"))
    _wait(lambda: _last_seq(root) == 1)
    _replace(body, BODY_AFTER)
    _wait(lambda: _last_seq(root) == 2)
    after_body = (_history_of(root, "D-1"), _last_seq(root))
    _replace(body, BODY_AFTER)
    time.sleep(QUIET_SEC)
    # 検証
    history = as_dicts(after_body[0]["history"])
    assert [entry["seq"] for entry in history] == [2]
    assert _revert(BODY_AFTER, as_dicts(history[0]["body_diff"])) == BODY_BEFORE
    assert (_history_of(root, "D-1"), _last_seq(root)) == after_body


def test_normal_when_history_limit_zero(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    start_server: StartServer,
) -> None:
    """保持する回数が 0 なら、変更履歴を追加せずに通し番号だけ進める（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "history_limit": 0})
    server = _start(start_server)
    _serve(server, root)
    before = _last_seq(root)
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: _last_seq(root) == before + 1)
    # 検証
    row = _history_of(root, "D-1")
    assert "history" not in row
    assert row["seq"] == before + 1
    assert "D-1" not in as_list(as_dict(as_dict(_read(root, "changes.yaml"))["pending"])["changed"])


def test_normal_when_unread(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    start_server: StartServer,
) -> None:
    """AI がまだ読み込んでいない回は、保持する回数を超えても削除しない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), settings={**valid_settings, "history_limit": 1})
    server = _start(start_server)
    _serve(server, root)
    assert server.call("changes_since_read", workspace=str(root)).is_error is False
    # 実行
    _write_decisions(root, make_item("D-1", answer="1 回目"))
    _wait(lambda: _last_seq(root) == 1)
    _write_decisions(root, make_item("D-1", answer="1 回目", reason="2 回目"))
    _wait(lambda: _last_seq(root) == 2)
    unread = _history_of(root, "D-1")
    assert server.call("changes_since_read", workspace=str(root)).is_error is False
    _write_decisions(root, make_item("D-1", answer="3 回目", reason="2 回目"))
    _wait(lambda: _last_seq(root) == 3)
    # 検証
    assert [entry["seq"] for entry in as_dicts(unread["history"])] == [2, 1]
    assert "history_dropped_seq" not in unread
    row = _history_of(root, "D-1")
    assert [entry["seq"] for entry in as_dicts(row["history"])] == [3]
    assert row["history_dropped_seq"] == 2


def test_normal_when_server_was_stopped(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """常駐サーバーが止まっていた間の書き換えを、起動したときに外部の変更として記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    stopped = _start(start_server)
    _serve(stopped, root)
    stopped.stop()
    _write_decisions(root, make_item("D-1", answer="止まっている間の答え"))
    # 実行
    _serve(_start(start_server), root)
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert [entry["by"] for entry in as_dicts(_history_of(root, "D-1")["history"])] == ["external"]


def test_normal_when_partial_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """読み込めない YAML の回は飛ばし、読み込めるようになってから記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = _start(start_server)
    _serve(server, root)
    broken = "items: [\n  - id: D-1\n"
    # 実行
    _replace(root / RECORD_DIR / "decisions.yaml", broken)
    time.sleep(QUIET_SEC)
    during = ((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"), _read(root, "changes.yaml"))
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert during == (broken, None)
    assert len(as_list(_history_of(root, "D-1")["history"])) == 1


def _git_in(root: Path, *args: str) -> str:
    """ワークスペースのフォルダで git を実行し、標準出力を返却する。"""
    completed = subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True)
    return completed.stdout


def _records_snapshot(root: Path) -> tuple[str | None, str | None, str]:
    """`changes.yaml`・`history.yaml`・`decisions.yaml` の中身を返却する（無ければ None）。"""
    records = root / RECORD_DIR
    changes = records / "changes.yaml"
    history = records / "history.yaml"
    return (
        changes.read_text(encoding="utf-8") if changes.is_file() else None,
        history.read_text(encoding="utf-8") if history.is_file() else None,
        (records / "decisions.yaml").read_text(encoding="utf-8"),
    )


def test_normal_when_files_folder_written(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """ファイルのフォルダへの配置では何も記録しない（正常系）。"""
    # 準備
    in_git = make_workspace(make_item("D-1"), name="in-git")
    plain = make_workspace(make_item("D-1"), name="plain")
    _git_in(in_git, "init", "-b", "main")
    _git_in(in_git, "config", "user.name", "テスト")
    _git_in(in_git, "config", "user.email", "test@example.com")
    _git_in(in_git, "add", "-A")
    _git_in(in_git, "commit", "-m", "main")
    server = _start(start_server)
    _serve(server, in_git)
    _serve(server, plain)
    before_git = _records_snapshot(in_git)
    before_plain = _records_snapshot(plain)
    head = _git_in(in_git, "rev-parse", "HEAD")
    index = (in_git / ".git" / "index").read_bytes()
    # 実行
    (in_git / "files").mkdir()
    (in_git / "files" / "clip.mp4").write_bytes(b"mp4")
    (plain / "files").mkdir()
    (plain / "files" / "clip.mp4").write_bytes(b"mp4")
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    # 検証
    assert _records_snapshot(in_git) == before_git
    assert _records_snapshot(plain) == before_plain
    assert _git_in(in_git, "rev-parse", "HEAD") == head
    assert (in_git / ".git" / "index").read_bytes() == index


def _init_repository(folder: Path, added: str = ".") -> None:
    """フォルダを Git のリポジトリにし、added（省くと全てのファイル）を main ブランチへコミットする。"""
    _git_in(folder, "init", "-b", "main")
    _git_in(folder, "config", "user.name", "テスト")
    _git_in(folder, "config", "user.email", "test@example.com")
    _git_in(folder, "add", added)
    _git_in(folder, "commit", "-m", "最初のコミット")


def _write_tasks(root: Path, *items: dict[str, object]) -> None:
    """`tasks.yaml` を items で置き換える。"""
    text = yaml.safe_dump({"items": list(items)}, allow_unicode=True, sort_keys=False)
    _replace(root / RECORD_DIR / "tasks.yaml", text)


def _diverged_workspace(make_workspace: MakeWorkspace, make_item: MakeItem) -> Path:
    """D-1 の回答が競合する main と other のブランチと、T-1 を持つワークスペースを、main にして返却する。"""
    root = make_workspace(make_item("D-1", answer="元の答え"), make_item("T-1", title="元のタイトル"))
    _init_repository(root)
    _git_in(root, "checkout", "-b", "other")
    _write_decisions(root, make_item("D-1", answer="other の答え"))
    _git_in(root, "commit", "-am", "other の変更")
    _git_in(root, "checkout", "main")
    _write_decisions(root, make_item("D-1", answer="main の答え"))
    _git_in(root, "commit", "-am", "main の変更")
    return root


def _at_repository_top(make_workspace: MakeWorkspace, item: dict[str, object]) -> Path:
    """リポジトリの最上位のワークスペースを作る。"""
    root = make_workspace(item)
    _init_repository(root)
    return root


def _in_repository_folder(make_workspace: MakeWorkspace, item: dict[str, object]) -> Path:
    """リポジトリの中のフォルダのワークスペースを作る。"""
    root = make_workspace(item, name="repository/workspace")
    _init_repository(root.parent)
    return root


def _in_worktree(make_workspace: MakeWorkspace, item: dict[str, object]) -> Path:
    """worktree の中のワークスペースを作る。"""
    repository = _in_repository_folder(make_workspace, item).parent
    worktree = repository.with_name("worktree")
    _git_in(repository, "worktree", "add", "-b", "work", str(worktree))
    return worktree / "workspace"


def _write_as_external(server: McpServer, root: Path, item: dict[str, object]) -> None:
    """MindStella のセッションが無い状態で D-1 を書き換え、記録されるまで待つ。"""
    _serve(server, root)
    _write_decisions(root, item)
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))


def _write_while_responding(server: McpServer, root: Path, item: dict[str, object]) -> None:
    """MindStella のセッションの応答の途中として D-1 を書き換え、記録されるまで待つ。"""
    server.write_as_ai(root, lambda _records: _write_decisions(root, item))


@pytest.mark.parametrize(
    "place",
    [
        pytest.param(_at_repository_top, id="top"),
        pytest.param(_in_repository_folder, id="folder"),
        pytest.param(_in_worktree, id="worktree"),
    ],
)
@pytest.mark.parametrize(
    ("write", "written_by", "pending_changed"),
    [
        pytest.param(_write_as_external, "external", [], id="external"),
        pytest.param(_write_while_responding, "ai", ["D-1"], id="responding"),
    ],
)
def test_normal_when_written_after_git_commit(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
    place: Callable[[MakeWorkspace, dict[str, object]], Path],
    write: Callable[[McpServer, Path, dict[str, object]], None],
    written_by: str,
    pending_changed: list[str],
) -> None:
    """記録を書き換えずにコミットした後の、最初の書き込みを記録する（正常系）。"""
    # 準備
    root = place(make_workspace, make_item("D-1", answer="元の答え"))
    server = _start(start_server)
    _serve(server, root)
    # 実行
    _git_in(root, "commit", "--allow-empty", "-m", "記録を書き換えないコミット")
    write(server, root, make_item("D-1", answer="直した答え"))
    time.sleep(EXTERNAL_DELAY_SEC + QUIET_SEC)
    # 検証
    history = as_dicts(_history_of(root, "D-1")["history"])
    assert [(entry["before"], entry["by"]) for entry in history] == [({"answer": "元の答え"}, written_by)]
    assert as_dict(as_dict(_read(root, "changes.yaml"))["pending"])["changed"] == pending_changed


def test_normal_when_committed_before_detection(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """書き込みの直後に、その書き込みをコミットしても記録する（正常系）。"""
    # 準備
    root = _at_repository_top(make_workspace, make_item("D-1", answer="元の答え"))
    _serve(_start(start_server), root)
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _git_in(root, "commit", "-am", "書き込みのコミット")
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert _befores(root, "D-1") == [{"answer": "元の答え"}]


def test_normal_when_written_with_git_checkout(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """checkout で変わったファイルは記録せず、別のファイルへの書き込みのみを記録する（正常系）。"""
    # 準備
    root = _diverged_workspace(make_workspace, make_item)
    _serve(_start(start_server), root)
    # 実行
    _git_in(root, "checkout", "other")
    _write_tasks(root, make_item("T-1", title="直したタイトル"))
    _wait(lambda: bool(_history_of(root, "T-1").get("history")))
    time.sleep(QUIET_SEC)
    # 検証
    assert _befores(root, "T-1") == [{"title": "元のタイトル"}]
    assert _befores(root, "D-1") == []


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(("merge", "other"), id="merge"),
        pytest.param(("cherry-pick", "other"), id="cherry-pick"),
        pytest.param(("revert", "--no-edit", "other"), id="revert"),
        pytest.param(("rebase", "other"), id="rebase"),
    ],
)
def test_normal_when_git_conflict_in_progress(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer, operation: tuple[str, ...]
) -> None:
    """競合の解消の途中でも、競合していないファイルへの書き込みを記録する（正常系）。"""
    # 準備
    root = _diverged_workspace(make_workspace, make_item)
    _serve(_start(start_server), root)
    # 実行
    stopped = subprocess.run(["git", "-C", str(root), *operation], check=False, capture_output=True)
    conflicted = _git_in(root, "diff", "--name-only", "--diff-filter=U")
    _write_tasks(root, make_item("T-1", title="直したタイトル"))
    _wait(lambda: bool(_history_of(root, "T-1").get("history")))
    time.sleep(QUIET_SEC)
    # 検証
    assert (stopped.returncode, conflicted) == (1, f"{RECORD_DIR}/decisions.yaml\n")
    assert _befores(root, "T-1") == [{"title": "元のタイトル"}]
    assert _befores(root, "D-1") == []


def test_normal_when_git_index_locked(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """`index.lock` がある間は比較せず、無くなった後に記録する（正常系）。"""
    # 準備
    root = _in_repository_folder(make_workspace, make_item("D-1", answer="元の答え"))
    _serve(_start(start_server), root)
    before = (_read(root, "history.yaml"), _read(root, "changes.yaml"))
    lock = root.parent / ".git" / "index.lock"
    lock.touch()
    # 実行
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    time.sleep(QUIET_SEC)
    while_locked = (_read(root, "history.yaml"), _read(root, "changes.yaml"))
    lock.unlink()
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert while_locked == before
    assert _befores(root, "D-1") == [{"answer": "元の答え"}]


def test_normal_when_git_index_lock_remains(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """`index.lock` が上限を過ぎても残る場合は、待たずに記録する（正常系）。"""
    # 準備
    root = _at_repository_top(make_workspace, make_item("D-1", answer="元の答え"))
    server = _start(start_server)
    _serve(server, root)
    (root / ".git" / "index.lock").touch()
    # 実行
    started = time.monotonic()
    _write_decisions(root, make_item("D-1", answer="1 回目の答え"))
    _wait(lambda: len(_befores(root, "D-1")) == 1, limit_sec=AFTER_GIT_TIMEOUT_SEC)
    first_sec = time.monotonic() - started
    started = time.monotonic()
    _write_decisions(root, make_item("D-1", answer="2 回目の答え"))
    _wait(lambda: len(_befores(root, "D-1")) == 2)
    second_sec = time.monotonic() - started
    # 検証
    assert first_sec >= GIT_TIMEOUT_SEC
    assert second_sec < GIT_TIMEOUT_SEC
    assert _befores(root, "D-1") == [{"answer": "1 回目の答え"}, {"answer": "元の答え"}]
    timeouts = [line for line in server.stderr_text().splitlines() if "git_lock_timeout" in line]
    assert len(timeouts) == 1
    assert "workspace.git.timeout_sec" in timeouts[0]


@pytest.mark.parametrize(
    "ignored", [pytest.param("", id="untracked"), pytest.param("/workspace/\n", id="ignored-folder")]
)
def test_normal_when_records_not_tracked(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer, ignored: str
) -> None:
    """上位のリポジトリで checkout した後の、Git で管理していない記録への書き込みを記録する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", answer="元の答え"), name="repository/workspace")
    repository = root.parent
    (repository / ".gitignore").write_text(ignored, encoding="utf-8")
    _init_repository(repository, ".gitignore")
    _git_in(repository, "checkout", "-b", "other")
    _git_in(repository, "commit", "--allow-empty", "-m", "other の変更")
    _git_in(repository, "checkout", "main")
    _serve(_start(start_server), root)
    head = _git_in(repository, "rev-parse", "HEAD")
    # 実行
    _git_in(repository, "checkout", "other")
    _write_decisions(root, make_item("D-1", answer="直した答え"))
    _wait(lambda: bool(_history_of(root, "D-1").get("history")))
    # 検証
    assert _git_in(repository, "rev-parse", "HEAD") != head
    assert _befores(root, "D-1") == [{"answer": "元の答え"}]


def test_normal_when_reflog_missing(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """reflog が無い場合は、インデックスと違うファイルのみを記録する（正常系）。"""
    # 準備
    root = _diverged_workspace(make_workspace, make_item)
    _git_in(root, "config", "core.logAllRefUpdates", "false")
    shutil.rmtree(root / ".git" / "logs")
    _serve(_start(start_server), root)
    # 実行
    _git_in(root, "checkout", "other")
    _write_tasks(root, make_item("T-1", title="直したタイトル"))
    _wait(lambda: bool(_history_of(root, "T-1").get("history")))
    time.sleep(QUIET_SEC)
    # 検証
    assert not (root / ".git" / "logs").exists()
    assert _befores(root, "T-1") == [{"title": "元のタイトル"}]
    assert _befores(root, "D-1") == []


# 用語集の照合をやり直すまでの秒数を縮める環境変数と、テストで引き渡す秒数
GLOSSARY_RETRY_ENV = "MINDSTELLA_GLOSSARY_RETRY_SEC"
GLOSSARY_RETRY_SEC = 0.5

# 照合が失敗し続けるテストの、照合をやり直すまでの秒数・外部の変更を commit しない長さ・要求を数える秒数と、その間の要求の上限
FAILING_RETRY_SEC = 0.2
NO_EXTERNAL_COMMIT_SEC = 3600
FAILING_WATCH_SEC = 2
FAILING_MAX_REQUESTS = 11

# 用語集の表を持つ資料の ID・ワークスペースのフォルダの名前（project-index の配信元の ID の検査に合う英数字）
GLOSSARY_DOC_ID = "A-1"
GLOSSARY_FOLDER = "glossary"

# 用語集の表のマーカー（列 スキル・効き方。表から登録する用語にタグ スキル を付ける）
GLOSSARY_MARKER = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "効き方"}, "tags": ["スキル"]} -->'

# 意味の列に表に無い列名を指定した用語集の表のマーカー
GLOSSARY_MISSING_COLUMN_MARKER = '<!-- glossary: {"term": {"column": "スキル"}, "meaning": {"column": "説明"}} -->'

# 表の 2 行（名前・効き方）
SLEEPY = ("眠気のスキル", "相手を眠らせる")
WORKER = ("会社員のスキル", "書類を早く片付ける")


@dataclass
class GlossaryWorld:
    """実際の project-index と、write_docs の前に割り込む中継を通してつないだ常駐サーバーと、配信しているワークスペース。"""

    root: Path
    server: McpServer
    pi: ProjectIndex
    relay: WriteDocsRelay

    @property
    def source(self) -> str:
        """ワークスペースの配信元の ID。"""
        return workspace_id_of(self.root)

    def write_doc(self, marker: str, rows: list[tuple[str, str]], *, withdrawn: bool = False) -> None:
        """資料 A-1 の本文を用語集の表で書き換え、`docs.yaml` を A-1 だけにする（project-index の write_docs と同じ書き方）。"""
        table = "".join(f"| {name} | {meaning} |\n" for name, meaning in rows)
        body = f"# スキルの一覧\n\n{marker}\n\n| スキル | 効き方 |\n| --- | --- |\n{table}\n<!-- /glossary -->\n"
        (self.root / "docs").mkdir(exist_ok=True)
        _replace(self.root / "docs" / f"{GLOSSARY_DOC_ID}.mark.md", body)
        item: dict[str, object] = {
            "id": GLOSSARY_DOC_ID,
            "title": "スキルの一覧",
            "doc_type": "文書",
            "status": "下書き",
            "body": f"../docs/{GLOSSARY_DOC_ID}.mark.md",
        }
        if withdrawn:
            item.update(withdrawn=True, reason="一覧をやめた")
        text = yaml.safe_dump({"items": [item]}, allow_unicode=True, sort_keys=False)
        _replace(self.root / RECORD_DIR / "docs.yaml", text)

    def terms(self) -> dict[str, dict[str, object]]:
        """`terms.yaml` の用語を ID ごとに返却する（無ければ空）。"""
        return {as_str(item["id"]): item for item in as_dicts(as_dict(_read(self.root, "terms.yaml") or {}).get("items") or [])}

    def term_version(self, term_id: str) -> str:
        """project-index の search_docs で、用語のバージョンを返却する。"""
        client = self.pi.client()
        try:
            result = client.call(
                "search_docs",
                source=self.source,
                filter={"field": "id", "op": "eq", "values": [term_id]},
                view="ids",
                fields=["version"],
                format="json",
                cwd=str(self.root),
            )
        finally:
            client.close()
        assert result.is_error is False, result.text
        items = as_dicts(as_dict(cast("object", json.loads(result.text)))["items"])
        assert len(items) == 1, result.text
        values = as_dict(items[0].get("values") or {})
        return str(values.get("version") or items[0].get("version"))

    def write_terms(self, operations: list[dict[str, object]]) -> None:
        """ほかのセッションとして、project-index の write_docs で用語集を書き換える。"""
        client = self.pi.client()
        try:
            result = client.call("write_docs", source=self.source, operations=operations, cwd=str(self.root))
        finally:
            client.close()
        assert result.is_error is False, result.text


@contextmanager
def _running_glossary_world(tmp_path: Path, *, external_delay_sec: float, retry_sec: float) -> Generator[GlossaryWorld]:
    """実際の project-index・中継・常駐サーバーを起動し、許可するフォルダにワークスペースを作って配信する。

    external_delay_sec は外部の変更を自動で commit するまで、retry_sec は照合をやり直すまでの秒数。
    """
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    with running_project_index(tmp_path, allowed) as pi:
        relay = WriteDocsRelay(pi.port)
        server: McpServer | None = None
        try:
            server = McpServer(
                python=sys.executable,
                env={
                    **os.environ,
                    "PYTHONUTF8": "1",
                    STATE_HOME_ENV: str(tmp_path / "state"),
                    MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
                    PROJECT_INDEX_PORT_ENV: str(relay.port),
                    EXTERNAL_DELAY_ENV: str(external_delay_sec),
                    GLOSSARY_RETRY_ENV: str(retry_sec),
                },
                cwd=tmp_path,
            )
            root = allowed / GLOSSARY_FOLDER
            created = post_json(f"http://{LISTEN_HOST}:{server.port}", "/workspaces", {"folder": str(root)})
            assert created.status == 201, created.text
            _serve(server, root)
            yield GlossaryWorld(root=root, server=server, pi=pi, relay=relay)
        finally:
            if server is not None:
                server.stop()
            relay.close()


@pytest.fixture
def glossary_world(tmp_path: Path) -> Iterator[GlossaryWorld]:
    """外部の変更の自動の commit と照合のやり直しの間隔を縮めたワールドを起動する。"""
    with _running_glossary_world(tmp_path, external_delay_sec=EXTERNAL_DELAY_SEC, retry_sec=GLOSSARY_RETRY_SEC) as world:
        yield world


@pytest.fixture
def failing_glossary_world(tmp_path: Path) -> Iterator[GlossaryWorld]:
    """照合を 0.2 秒ごとにやり直し、記録が壊れている間に外部の変更を commit しないワールドを起動する。"""
    with _running_glossary_world(tmp_path, external_delay_sec=NO_EXTERNAL_COMMIT_SEC, retry_sec=FAILING_RETRY_SEC) as world:
        yield world


def _befores(root: Path, item_id: str) -> list[dict[str, object]]:
    """`history.yaml` の項目の変更履歴の書き換える前の値を、新しい順に返却する。"""
    return [as_dict(entry["before"]) for entry in as_dicts(_history_of(root, item_id).get("history") or [])]


def _registered(world: GlossaryWorld) -> None:
    """A-1 の用語集の表に 2 行を書き、G-1・G-2 が登録されるまで待つ。"""
    world.write_doc(GLOSSARY_MARKER, [SLEEPY, WORKER])
    _wait(lambda: {term["title"] for term in world.terms().values()} == {SLEEPY[0], WORKER[0]})


def test_normal_when_glossary_table_registered(glossary_world: GlossaryWorld) -> None:
    """資料の本文の用語集の表の行を用語として追加し、用語集の側の直接の書き換えを表の値に戻す（正常系）。"""
    # 準備
    world = glossary_world
    # 実行
    _registered(world)
    _wait(lambda: bool(_history_of(world.root, "G-1")) and bool(_history_of(world.root, "G-2")))
    registered = world.terms()
    doc_body = (world.root / "docs" / f"{GLOSSARY_DOC_ID}.mark.md").read_text(encoding="utf-8")
    docs_yaml = (world.root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8")
    world.write_terms(
        [{"op": "update", "id": "G-1", "expected_version": world.term_version("G-1"), "set": {"meaning": "直接書き換えた意味"}}]
    )
    _wait(lambda: _befores(world.root, "G-1")[:1] == [{"meaning": "直接書き換えた意味"}])
    # 検証
    assert {term["title"]: term["meaning"] for term in registered.values()} == dict([SLEEPY, WORKER])
    assert set(registered) == {"G-1", "G-2"}
    for term in registered.values():
        assert term["tags"] == [{"name": "スキル"}]
        assert term["source_doc"] == GLOSSARY_DOC_ID
    for term_id in ("G-1", "G-2"):
        assert _history_of(world.root, term_id)["updated_by"] == "external"
    assert set(as_list(as_dict(as_dict(_read(world.root, "changes.yaml") or {})["pending"])["added"])) >= {"G-1", "G-2"}
    assert world.terms()["G-1"]["meaning"] == SLEEPY[1]
    assert (world.root / "docs" / f"{GLOSSARY_DOC_ID}.mark.md").read_text(encoding="utf-8") == doc_body
    assert (world.root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8") == docs_yaml


def _by_title(world: GlossaryWorld) -> dict[str, dict[str, object]]:
    """`terms.yaml` の用語を名前ごとに返却する。"""
    return {as_str(term["title"]): term for term in world.terms().values()}


def _log_count(world: GlossaryWorld, text: str) -> int:
    """常駐サーバーのログで text を含む行の数を返却する。"""
    return sum(text in line for line in world.server.stderr_text().splitlines())


def test_normal_when_glossary_table_row_removed(glossary_world: GlossaryWorld) -> None:
    """行が消えた用語を取り下げにし、同じ名前の行が戻ると取り下げを解く（正常系）。"""
    # 準備
    world = glossary_world
    _registered(world)
    worker_id = _by_title(world)[WORKER[0]]["id"]
    sleepy_id = _by_title(world)[SLEEPY[0]]["id"]
    # 実行
    world.write_doc(GLOSSARY_MARKER, [SLEEPY])
    _wait(lambda: world.terms()[as_str(worker_id)].get("withdrawn") is True)
    removed = world.terms()
    world.write_doc(GLOSSARY_MARKER, [SLEEPY, WORKER])
    _wait(lambda: "withdrawn" not in world.terms()[as_str(worker_id)])
    restored = world.terms()
    world.write_doc(GLOSSARY_MARKER, [SLEEPY, WORKER], withdrawn=True)
    _wait(lambda: all(term.get("withdrawn") is True for term in world.terms().values()))
    # 検証
    assert removed[as_str(worker_id)]["reason"]
    assert "withdrawn" not in removed[as_str(sleepy_id)]
    assert set(restored) == {sleepy_id, worker_id}
    assert set(world.terms()) == {sleepy_id, worker_id}


def test_normal_when_glossary_table_row_renamed(glossary_world: GlossaryWorld) -> None:
    """同じ意味の行が別の名前で現れたら名前の変更とし、前の名前をやめた言い方に残す（正常系）。"""
    # 準備
    world = glossary_world
    _registered(world)
    worker_id = _by_title(world)[WORKER[0]]["id"]
    sleepy_id = _by_title(world)[SLEEPY[0]]["id"]
    renamed = ("勤め人のスキル", WORKER[1])
    # 実行
    world.write_doc(GLOSSARY_MARKER, [SLEEPY, renamed])
    _wait(lambda: world.terms()[as_str(worker_id)]["title"] == renamed[0])
    after_rename = world.terms()
    world.write_doc(GLOSSARY_MARKER, [(SLEEPY[0], "相手をぐっすり眠らせる"), renamed])
    _wait(lambda: world.terms()[as_str(sleepy_id)]["meaning"] == "相手をぐっすり眠らせる")
    # 検証
    assert WORKER[0] in as_list(after_rename[as_str(worker_id)]["avoid"])
    assert set(after_rename) == {sleepy_id, worker_id}
    assert WORKER[0] in as_list(world.terms()[as_str(worker_id)]["avoid"])


def test_normal_when_glossary_write_conflicts(glossary_world: GlossaryWorld) -> None:
    """照合の後にセッションが書き換えた用語の更新を write_docs が断り、次の回に照合し直す（正常系）。"""
    # 準備
    world = glossary_world
    world.write_doc(GLOSSARY_MARKER, [SLEEPY])
    _wait(lambda: [term["title"] for term in world.terms().values()] == [SLEEPY[0]])
    session_meaning = "セッションが書いた意味"
    table_meaning = "相手をぐっすり眠らせる"
    world.relay.before_next_write(
        lambda: world.write_terms(
            [{"op": "update", "id": "G-1", "expected_version": world.term_version("G-1"), "set": {"meaning": session_meaning}}]
        )
    )
    # 実行
    world.write_doc(GLOSSARY_MARKER, [(SLEEPY[0], table_meaning)])
    _wait(lambda: world.terms()["G-1"]["meaning"] == table_meaning)
    _wait(lambda: {"meaning": session_meaning} in _befores(world.root, "G-1"))
    # 検証
    befores = _befores(world.root, "G-1")
    assert befores[0] == {"meaning": session_meaning}
    assert {"meaning": SLEEPY[1]} in befores
    assert world.relay.write_docs_calls >= 2
    assert _log_count(world, f"[change-detection] {world.source} glossary_conflict: terms.yaml") == 1


def test_normal_when_glossary_table_column_missing(glossary_world: GlossaryWorld) -> None:
    """指定した列が表に無い表は照合せず、用語集を変えない（正常系）。"""
    # 準備
    world = glossary_world
    # 実行
    world.write_doc(GLOSSARY_MISSING_COLUMN_MARKER, [SLEEPY])
    _wait(lambda: bool(_history_of(world.root, GLOSSARY_DOC_ID)))
    time.sleep(QUIET_SEC)
    # 検証
    assert world.terms() == {}
    assert _history_of(world.root, GLOSSARY_DOC_ID)["updated_by"] == "external"
    changes = as_dict(_read(world.root, "changes.yaml") or {})
    added = list(as_list(as_dict(changes["pending"])["added"])) + [item_id for change_set in as_dicts(as_dict(changes)["sets"]) for item_id in as_list(change_set.get("added") or [])]
    assert GLOSSARY_DOC_ID in added


def test_normal_when_glossary_create_id_conflicts(glossary_world: GlossaryWorld) -> None:
    """照合の後にセッションが同じ ID で用語を追加していたら write_docs が断り、次の回に次の ID で追加し直す（正常系）。"""
    # 準備
    world = glossary_world
    manual = {"id": "G-1", "title": "手で追加した用語", "meaning": "手で書いた意味"}
    world.relay.before_next_write(lambda: world.write_terms([{"op": "create", "kind": "terms", "id": "G-1", "data": manual}]))
    # 実行
    world.write_doc(GLOSSARY_MARKER, [SLEEPY])
    _wait(lambda: set(world.terms()) == {"G-1", "G-2"})
    # 検証
    terms = world.terms()
    assert (terms["G-1"]["title"], terms["G-1"]["meaning"]) == (manual["title"], manual["meaning"])
    assert "source_doc" not in terms["G-1"]
    assert (terms["G-2"]["title"], terms["G-2"]["meaning"], terms["G-2"]["source_doc"]) == (*SLEEPY, GLOSSARY_DOC_ID)
    assert _log_count(world, f"[change-detection] {world.source} glossary_conflict: terms.yaml") == 1


def _set_last_seq(root: Path, value: object) -> object:
    """`changes.yaml` の `last_seq` を直接書き換え、書き換える前の値を返却する。"""
    path = root / RECORD_DIR / "changes.yaml"
    changes = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    before = changes["last_seq"]
    _replace(path, yaml.safe_dump({**changes, "last_seq": value}, allow_unicode=True, sort_keys=False))
    return before


def test_normal_when_glossary_keeps_failing(failing_glossary_world: GlossaryWorld) -> None:
    """同じ理由で失敗する照合を間隔ごとにやり直し、スタックトレースは 1 回だけ残す（正常系）。"""
    # 準備（資料を記録した後、最初の照合が用語の一覧を求めたところで last_seq を文字列にする）
    world = failing_glossary_world
    before: list[object] = []
    world.relay.before_next_call("search_docs", lambda: before.append(_set_last_seq(world.root, "壊れた値")))
    # 実行
    world.write_doc(GLOSSARY_MARKER, [SLEEPY])
    _wait(lambda: _log_count(world, "glossary_failed") == 1)
    first_requests = world.relay.tool_calls["search_docs"]
    time.sleep(FAILING_WATCH_SEC)
    requests = world.relay.tool_calls["search_docs"] - first_requests
    failed_lines = _log_count(world, "glossary_failed")
    tracebacks = _log_count(world, "Traceback (most recent call last):")
    terms_while_failing = world.terms()
    _set_last_seq(world.root, before[0])
    _wait(lambda: bool(world.terms()))
    # 検証
    assert 1 <= requests <= FAILING_MAX_REQUESTS
    assert (failed_lines, tracebacks) == (1, 1)
    assert terms_while_failing == {}
    assert [(term["title"], term["meaning"]) for term in world.terms().values()] == [SLEEPY]


def _open_decisions_path(state_home: Path, root: Path) -> Path:
    """状態のフォルダの、ワークスペースの `open_decisions.json` のパスを返却する。"""
    return state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), "open_decisions.json")


def test_normal_when_open_decisions_created(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """検知を始めるときに、記録が無いワークスペースだけに作る（正常系）。"""
    # 準備
    decisions = (
        make_item("D-1"),
        make_item("D-2", status="決定済み", options=[{"key": "A", "content": "案 A", "adopted": True}]),
        make_item("D-3", status="保留"),
    )
    without_record = make_workspace(*decisions, name="a")
    with_record = make_workspace(*decisions, name="b")
    server = _start(start_server)
    assert server.state_home is not None
    created = _open_decisions_path(server.state_home, without_record)
    existing = _open_decisions_path(server.state_home, with_record)
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text('{"decisions": ["D-2"]}', encoding="utf-8")
    # 実行
    _serve(server, with_record)
    _serve(server, without_record)
    _wait(created.is_file)
    # 検証
    assert cast("object", json.loads(created.read_text(encoding="utf-8"))) == {"decisions": ["D-1", "D-3"]}
    assert existing.read_text(encoding="utf-8") == '{"decisions": ["D-2"]}'


def _waiting(root: Path) -> list[str]:
    """`changes.yaml` の点検待ちの ID を、ID の順に返却する（無ければ空）。"""
    state = as_dict(as_dict(_read(root, "changes.yaml") or {}).get("body_check") or {"waiting": []})
    return sorted(as_str(entry["id"]) for entry in as_dicts(state["waiting"]))


@pytest.mark.parametrize("history_limit", [pytest.param(5, id="history"), pytest.param(0, id="no-history")])
def test_normal_when_body_check_waiting(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    start_server: StartServer,
    history_limit: int,
) -> None:
    """AI が本文の中身を変えた項目のみを点検待ちにする（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        make_item("A-3", body="../docs/A-3.html"),
        settings={**valid_settings, "history_limit": history_limit},
        bodies={"A-1.mark.md": "前\n", "A-2.mark.md": "前\n", "A-3.html": "<!DOCTYPE html><p>前</p>\n"},
    )
    server = _start(start_server)
    # 実行
    write_items(
        server.call,
        str(root),
        add=[("docs", {"title": "足した資料", "doc_type": "図", "status": "下書き", "body_markdown": "足した本文\n"})],
        update={
            "A-1": {"body_markdown": "後\n"},
            "A-2": {"status": "確認中"},
            "A-3": {"body_html": "<!DOCTYPE html><p>後</p>\n"},
        },
    )
    _wait(lambda: _waiting(root) == ["A-1", "A-4"])
    time.sleep(QUIET_SEC)
    after_write = _waiting(root)
    write_items(server.call, str(root), remove=["A-4"])
    # 検証
    assert after_write == ["A-1", "A-4"]
    _wait(lambda: _waiting(root) == ["A-1"])


def test_normal_when_external_keeps_waiting(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """外部の変更は点検待ちに追加せず、既にある点検待ちも残す（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2"),
        raw_files={
            "changes.yaml": "last_seq: 1\nsets: []\npending: {added: [], changed: [A-1], by: ai}\nbody_check: {waiting: [{id: A-1}]}\n"
        },
        bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "前\n"},
    )
    server = _start(start_server)
    _serve(server, root)
    # 実行
    _replace(root / "docs" / "A-2.mark.md", "後\n")
    _wait(lambda: len(as_list(as_dict(_read(root, "changes.yaml"))["sets"])) == 2)
    # 検証
    changes = as_dict(_read(root, "changes.yaml"))
    assert [entry["by"] for entry in as_dicts(changes["sets"])] == ["external", "ai"]
    assert changes["pending"] == {"added": [], "changed": []}
    assert _waiting(root) == ["A-1"]
