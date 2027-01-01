"""常駐サーバーの起動時の照合（待ち受けの前の ID の一覧の作り直しと状態の照合、待ち受けの後のエージェントフローの配信元の確認）の結合テスト。"""

from __future__ import annotations

import http.client
import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from claude_pane_fixtures import started_at
from external_access_helpers import read_settled_hook_lines, recording_hook
from json_values import as_dict, as_dicts, as_list, as_str
from server_watchdog import spawn as spawn_watchdog
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import (
    CONFIG_HOME_ENV,
    LISTEN_HOST,
    MCP_PATH,
    MDMARK_COMMAND_ENV,
    NOOP_MDMARK_COMMAND,
    PORT_ENV,
    PROJECT_INDEX_PORT_ENV,
    REPO_ROOT,
    SERVER_SCRIPT,
    STATE_HOME_ENV,
    TEST_SESSION_ID,
    McpClient,
    McpServer,
    free_port,
    is_listening,
    read_server_status,
    unreachable_port,
)

from .http_helpers import http_request
from .registration_helpers import prepare_workspaces, screen_path
from .response_helpers import (
    STOP,
    TASK,
    replace_json,
    response_failure_file,
    response_failure_record,
    response_file,
    response_record,
)
from .test_work_done_notify import FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Iterator

    from .fixture_types import MakeWorkspace, StartServer

# Webhook の設定のファイルの場所を受ける環境変数
WEBHOOK_FILE_ENV = "MINDSTELLA_DISCORD_WEBHOOK_FILE"

# エージェントフローの配信元の ID と、起動した常駐サーバーのプラグインの配信の設定
AGENT_FLOWS_SOURCE = "mindstella-agent-flows"
CURRENT_AGENT_FLOWS_CONFIG = str(REPO_ROOT / "plugins" / "mindstella" / "content" / "agent-flows" / "project-index.yaml")

# 更新の前のプラグインの配信の設定
OLD_AGENT_FLOWS_CONFIG = "/old/plugin/agent-flows/dev-docs.yaml"

# 待ち受けの後のスレッドが要求を出し終えるまで、追加の要求が来ないことを確認して待つ秒数
SETTLE_SEC = 1.0

# 隔てた起動にする環境変数
ISOLATED_ENV = {"MINDSTELLA_ISOLATED": "1"}

# 隔てた起動で処理を飛ばしたときのログのイベント名と、飛ばす処理の数（ID の一覧の再作成・エージェントフローの配信元の確認・配り始め）
ISOLATED_SKIPPED_EVENT = "mindstella.startup.isolated_skipped"
ISOLATED_SKIPPED_COUNT = 3

# 別のフォルダのプラグインの配信の設定
OTHER_AGENT_FLOWS_CONFIG = "/other/plugin/agent-flows/project-index.yaml"

# project-index への書き込みを再試行し始めた・再試行して通った・要求が失敗したときのログのイベント名
PROJECT_INDEX_WAITING_EVENT = "mindstella.startup.project_index_waiting"
PROJECT_INDEX_RESPONDED_EVENT = "mindstella.startup.project_index_responded"
PROJECT_INDEX_REQUEST_FAILED_EVENT = "mindstella.project_index.request_failed"

# 配り始め・エージェントフローの配信元の確認を飛ばしたときのログのイベント名
SERVE_REGISTERED_SKIPPED_EVENT = "mindstella.startup.serve_registered_skipped"
AGENT_FLOWS_SKIPPED_EVENT = "mindstella.startup.agent_flows_skipped"

# 最初の失敗の後に、書き込みを 2 回以上再試行する（1 秒後と、その 2 秒後）まで待つ秒数
PROJECT_INDEX_RETRY_WAIT_SEC = 4.0

# 移し替え待ちが解けていれば、ツールが応答する秒数
RELEASED_RESPONSE_SEC = 30.0

# 配信の開始・終了のフックと、隔てた起動で監視する起動元のプロセスの ID を受ける環境変数
START_HOOK_ENV = "MINDSTELLA_PREVIEW_START_HOOK"
STOP_HOOK_ENV = "MINDSTELLA_PREVIEW_STOP_HOOK"
PARENT_PID_ENV = "MINDSTELLA_PARENT_PID"

# フックを飛ばした・フックが失敗した・起動元が止まった・起動元の ID が不正なときのログのイベント名
HOOK_SKIPPED_EVENT = "mindstella.preview.hook_skipped"
HOOK_FAILED_EVENT = "mindstella.preview.hook_failed"
PARENT_EXITED_EVENT = "mindstella.startup.parent_exited"
PARENT_PID_INVALID_EVENT = "mindstella.startup.parent_pid_invalid"

# 起動元が止まった・SIGTERM を送信した後に、常駐サーバーが終わるまで待つ秒数
STOP_WAIT_SEC = 10.0

# 起動に失敗する常駐サーバーが終わるまで待つ秒数
FAILED_START_TIMEOUT_SEC = 30.0

# 配信を確認するページのパスと、隔てた起動で配るワークスペースのフォルダの名前
PAGE_PATH = "/"
ISOLATED_FOLDER = "kakeibo"

# 常駐サーバーを直接起動し、そのプロセスの ID を標準出力へ 1 行出して待ち続ける親プロセスのスクリプト
# 引数: 常駐サーバーのスクリプト・常駐サーバーの記録のファイル
PARENT_SCRIPT = """
import subprocess
import sys
import time

with open(sys.argv[2], "ab") as log:
    server = subprocess.Popen(
        [sys.executable, sys.argv[1]], stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT
    )
print(server.pid, flush=True)
time.sleep(600)
"""


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _webhook_env(world: SessionWorld, webhook: FakeWebhook) -> dict[str, str]:
    """Webhook の URL を記載した設定のファイルを配置し、常駐サーバーへ指定する環境変数を返却する。"""
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    return {WEBHOOK_FILE_ENV: str(path)}


def _ids_file(world: SessionWorld) -> Path:
    """状態のフォルダの workspaces.yaml。"""
    return world.state_root / "workspaces.yaml"


def _status(world: SessionWorld, workspace_id: str) -> str | None:
    """session.json の status。"""
    session = world.read_session(workspace_id)
    return None if session is None else str(session["status"])


def _requests(world: SessionWorld, method: str) -> list[tuple[str, str, object]]:
    """project-index の Mock が受けた、指定のメソッドの要求。"""
    return [request for request in world.pi.requests if request[0] == method]


def test_normal(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """ID の一覧がある状態で、同じ tmux のサーバーにほかのセッションがあっても、ペインが無い running の MindStella のセッションを crashed にし、通知を 1 件送信する（正常系）。"""
    # 準備
    world = session_world
    alive_id, dead_id = prepare_workspaces(world, "a", "b")
    ids_before = _ids_file(world).read_text(encoding="utf-8")
    # A は同じ tmux のサーバーで動き続けている（ペインとその子プロセスがある）
    started = world.tmux("new-session", "-d", "-s", alive_id, "sleep", "600")
    assert started.returncode == 0, started.stderr
    pane_pid = int(world.tmux("display-message", "-p", "-t", f"{alive_id}:0.0", "#{pane_pid}").stdout.strip())
    world.write_session(alive_id, status="running", pid=pane_pid, pid_started_at=started_at(pane_pid))
    world.write_session(dead_id, status="running")
    # 実行
    server = world.start(_webhook_env(world, webhook))
    # 検証
    assert _status(world, dead_id) == "crashed", server.stderr_text()
    assert _status(world, alive_id) == "running"
    wait_until(lambda: webhook.requests)
    wait_until(lambda: _preview_status(world, alive_id) == 200)
    time.sleep(SETTLE_SEC)
    assert len(webhook.requests) == 1
    assert "異常終了" in str(as_dict(webhook.requests[0]["body"])["content"])
    # 停止の通知が B の行を引く 1 件だけ（配信元の行の確認と配り始めは project-index を呼ばない）
    assert world.pi.requests == [("GET", "/settings/sources", None)]
    assert _ids_file(world).read_text(encoding="utf-8") == ids_before


def _keep_pane(world: SessionWorld, workspace_id: str) -> None:
    """コマンドが終わってもペインが残る tmux のセッションを、動き続けるコマンドで作る。"""
    created = world.tmux("new-session", "-d", "-s", workspace_id, "sleep", "600")
    assert created.returncode == 0, created.stderr
    kept = world.tmux("set-option", "-w", "-t", f"={workspace_id}:", "remain-on-exit", "on")
    assert kept.returncode == 0, kept.stderr


def _pane_value(world: SessionWorld, workspace_id: str, name: str) -> str:
    """ペインの tmux の変数の値。"""
    return world.tmux("display-message", "-p", "-t", f"={workspace_id}:", f"#{{{name}}}").stdout.strip()


def test_normal_when_stopping_or_restarting_remains(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """残った stopping・restarting を、ペインとプロセスの有無から running か crashed にする（正常系）。"""
    # 準備
    world = session_world
    ids = prepare_workspaces(world, "a", "b", "c", "d", "e")
    alive_id, stopping_id, api_id, limited_id, ended_id = ids
    _keep_pane(world, alive_id)
    pane_pid = int(_pane_value(world, alive_id, "pane_pid"))
    world.write_session(
        alive_id, status="stopping", close_pending=True, pid=pane_pid, pid_started_at=started_at(pane_pid)
    )
    world.write_session(stopping_id, status="stopping")
    world.write_session(api_id, status="restarting", restart_reason="api", claude_session_id="c-api")
    world.write_session(limited_id, status="restarting", restart_reason="rate_limit", claude_session_id="c-limited")
    # E はコマンドが終わったペインが残っている
    _keep_pane(world, ended_id)
    world.tmux("respawn-pane", "-k", "-t", f"={ended_id}:", "true")
    wait_until(lambda: _pane_value(world, ended_id, "pane_dead") == "1")
    world.write_session(ended_id, status="restarting", restart_reason="rate_limit", claude_session_id="c-ended")
    responses = [response_file(world.session_file(workspace_id)) for workspace_id in ids]
    for response in responses:
        replace_json(response, response_record("S-0123456789ab", STOP, tasks=(TASK,)))
    failures = [response_failure_file(world.session_file(workspace_id)) for workspace_id in ids]
    for failure in failures:
        replace_json(failure, response_failure_record("S-0123456789ab", "c-1", 1))
    # 実行
    server = world.start(_webhook_env(world, webhook))
    sessions = [as_dict(world.read_session(workspace_id)) for workspace_id in ids]
    wait_until(lambda: len(webhook.requests) >= 4)
    time.sleep(SETTLE_SEC)
    # 検証
    assert [session["status"] for session in sessions] == ["running"] + ["crashed"] * 4, server.stderr_text()
    assert sessions[0]["close_pending"] is True
    assert [(session["restart_reason"], session["claude_session_id"]) for session in sessions[2:]] == [
        (None, "c-api"),
        (None, "c-limited"),
        (None, "c-ended"),
    ]
    contents = [as_str(as_dict(request["body"])["content"]).split("\n")[0] for request in webhook.requests]
    assert sorted(contents) == [
        "b: 停止しました（停止処理の失敗）",
        "c: 停止しました（起動し直しの失敗）",
        "d: 停止しました（起動し直しの失敗）",
        "e: 停止しました（起動し直しの失敗）",
    ]
    option = world.tmux("show-options", "-w", "-v", "-t", f"={alive_id}:", "remain-on-exit")
    assert option.stdout.strip() == "off"
    assert [response.exists() for response in responses] == [True] + [False] * 4
    assert [failure.exists() for failure in failures] == [True] + [False] * 4


def test_normal_when_ids_missing(session_world: SessionWorld) -> None:
    """ワークスペースの行の ID で workspaces.yaml を作り、作った ID の一覧で照合する（正常系）。"""
    # 準備
    world = session_world
    first_id, dead_id, closed_id = prepare_workspaces(world, "a", "b", "c")
    world.pi.rows[closed_id]["outsideRead"] = False
    world.pi.rows["knowledge"] = {
        "id": "knowledge",
        "config": ["/k/dev-docs.yaml"],
        "scope": {"read": ["/k"]},
        "outsideRead": True,
        "status": "served",
    }
    world.pi.save()
    _ids_file(world).unlink()
    world.write_session(dead_id, status="running")
    # 実行
    world.start()
    # 検証
    assert _ids_file(world).read_text(encoding="utf-8") == (
        f"ids:\n- {first_id}\n- {dead_id}\n- {closed_id}\n"
    )
    assert _status(world, dead_id) == "crashed"
    status, body = world.api("GET", "/workspaces")
    assert status == 200
    assert [entry["id"] for entry in as_dicts(body["workspaces"])] == [first_id, dead_id]
    wait_until(lambda: _preview_status(world, first_id) == 200)
    time.sleep(SETTLE_SEC)
    assert world.pi.requests == []


def test_normal_when_plugin_updated(session_world: SessionWorld) -> None:
    """mindstella-agent-flows の行の config を今のプラグインのパスへ書き換える（正常系）。"""
    # 準備
    world = session_world
    prepare_workspaces(world, "a")
    world.pi.rows[AGENT_FLOWS_SOURCE]["config"] = [OLD_AGENT_FLOWS_CONFIG]
    world.pi.save()
    original_patch = world.pi.patch
    patch_calls: list[int] = []

    def patch_once_conflict(path: str, body: object) -> tuple[int, object]:
        """最初の PATCH だけバージョンが更新前として 409 を返却し、2 回目からは Mock の処理に任せる。"""
        patch_calls.append(1)
        if len(patch_calls) == 1:
            return 409, {"current": str(world.pi.version)}
        return original_patch(path, body)

    world.pi.patch = patch_once_conflict
    # 実行
    world.start()
    # 検証
    wait_until(lambda: len(_requests(world, "PATCH")) >= 2)
    time.sleep(SETTLE_SEC)
    patches = _requests(world, "PATCH")
    assert len(patches) == 2
    assert as_dict(patches[0][2])["source"] == {"config": CURRENT_AGENT_FLOWS_CONFIG}
    assert as_dict(patches[1][2])["source"] == {"config": CURRENT_AGENT_FLOWS_CONFIG}
    assert set(as_dict(patches[1][2])) == {"expectedVersion", "source"}
    assert as_dict(patches[1][2])["expectedVersion"] == str(world.pi.version - 1)
    assert world.pi.rows[AGENT_FLOWS_SOURCE]["config"] == [CURRENT_AGENT_FLOWS_CONFIG]


def test_normal_when_agent_flows_missing(session_world: SessionWorld) -> None:
    """mindstella-agent-flows の行が無ければ追加しない（正常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    del world.pi.rows[AGENT_FLOWS_SOURCE]
    world.pi.save()
    # 実行
    world.start()
    # 検証
    wait_until(lambda: _preview_status(world, workspace_id) == 200)
    time.sleep(SETTLE_SEC)
    assert _requests(world, "POST") == []
    assert _requests(world, "PATCH") == []


def test_error_when_project_index_down(session_world: SessionWorld) -> None:
    """project-index がつながらなくても、ID の一覧を再作成して配り始め、書き込みは再試行を続ける（異常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    world.pi.rows[AGENT_FLOWS_SOURCE]["config"] = [OTHER_AGENT_FLOWS_CONFIG]
    world.pi.save()
    _ids_file(world).unlink()
    with unreachable_port() as project_index_port:
        # 実行
        server = world.start({PROJECT_INDEX_PORT_ENV: project_index_port})
        wait_until(lambda: _preview_status(world, first_id) == 200)
        wait_until(lambda: _preview_status(world, second_id) == 200)
        wait_until(lambda: PROJECT_INDEX_WAITING_EVENT in server.stderr_text())
        time.sleep(PROJECT_INDEX_RETRY_WAIT_SEC)
        server.process.send_signal(signal.SIGTERM)
        server.wait_exit(timeout=STOP_WAIT_SEC)
    # 検証
    assert _ids_file(world).read_text(encoding="utf-8") == f"ids:\n- {first_id}\n- {second_id}\n"
    log = server.stderr_text()
    assert len(_event_lines(log, PROJECT_INDEX_WAITING_EVENT)) == 1, log
    assert _event_lines(log, PROJECT_INDEX_REQUEST_FAILED_EVENT) == []
    assert not is_listening(server.port)


def _close_project_index(world: SessionWorld) -> ThreadingHTTPServer:
    """project-index の Mock の待ち受けを閉じ、同じポートを押さえた、まだ待ち受けていない Mock を返却する。"""
    handler = world.pi.server.RequestHandlerClass
    world.pi.close()
    # bind だけして listen しない間は、接続が即座に拒否される
    pending = ThreadingHTTPServer((LISTEN_HOST, world.pi.port), handler, bind_and_activate=False)
    pending.server_bind()
    return pending


def _open_project_index(world: SessionWorld, pending: ThreadingHTTPServer) -> None:
    """_close_project_index が返却した Mock で待ち受けを始める。"""
    pending.server_activate()
    threading.Thread(target=pending.serve_forever, daemon=True).start()
    world.pi.server = pending


def test_normal_when_project_index_responds_later(session_world: SessionWorld, tmp_path: Path) -> None:
    """配り始めは project-index を待たず、project-index が応答した後にエージェントフローの配信元の行を書き換える（正常系）。"""
    # 準備
    world = session_world
    record = tmp_path / "start-hook.txt"
    (workspace_id,) = prepare_workspaces(world, "a")
    world.pi.rows[AGENT_FLOWS_SOURCE]["config"] = [OLD_AGENT_FLOWS_CONFIG]
    world.pi.save()
    pending = _close_project_index(world)
    # 実行
    server = world.start({START_HOOK_ENV: recording_hook(record)})
    wait_until(lambda: _preview_status(world, workspace_id) == 200)
    wait_until(lambda: PROJECT_INDEX_WAITING_EVENT in server.stderr_text())
    _open_project_index(world, pending)
    wait_until(lambda: PROJECT_INDEX_RESPONDED_EVENT in server.stderr_text())
    time.sleep(SETTLE_SEC)
    # 検証
    assert [request[1] for request in _requests(world, "PATCH")] == [f"/settings/sources/{AGENT_FLOWS_SOURCE}"]
    assert world.pi.rows[AGENT_FLOWS_SOURCE]["config"] == [CURRENT_AGENT_FLOWS_CONFIG]
    assert read_settled_hook_lines(record) == [f"{server.port} a {screen_path(workspace_id)}"]
    log = server.stderr_text()
    assert len(_event_lines(log, PROJECT_INDEX_WAITING_EVENT)) == 1, log
    assert len(_event_lines(log, PROJECT_INDEX_RESPONDED_EVENT)) == 1, log


def test_error_when_settings_unreadable(session_world: SessionWorld) -> None:
    """グローバルの設定のファイルを参照できなければ、配り始めとエージェントフローの配信元の確認を飛ばして待ち受ける（異常系）。"""
    # 準備
    world = session_world
    (workspace_id,) = prepare_workspaces(world, "a")
    ids_before = _ids_file(world).read_text(encoding="utf-8")
    broken = world.root / "broken-settings.yaml"
    broken.write_text("sources: [a, b\n", encoding="utf-8")
    # 実行
    server = world.start({"PROJECT_INDEX_CONFIG": str(broken)})
    wait_until(lambda: SERVE_REGISTERED_SKIPPED_EVENT in server.stderr_text())
    wait_until(lambda: AGENT_FLOWS_SKIPPED_EVENT in server.stderr_text())
    started = time.monotonic()
    result = server.call("workspace", workspace_id=workspace_id)
    elapsed = time.monotonic() - started
    # 検証
    assert world.api("GET", "/_admin/status")[0] == 200
    assert _ids_file(world).read_text(encoding="utf-8") == ids_before
    log = server.stderr_text()
    assert len(_event_lines(log, SERVE_REGISTERED_SKIPPED_EVENT)) == 1, log
    assert len(_event_lines(log, AGENT_FLOWS_SKIPPED_EVENT)) == 1, log
    assert result.is_error is False, result.text
    # 移し替え待ちが解けていなければ、上限（300 秒）まで応答しない
    assert elapsed < RELEASED_RESPONSE_SEC


def test_error_when_ids_unreadable(session_world: SessionWorld) -> None:
    """読み込めない workspaces.yaml を書き換えず、照合を飛ばして待ち受ける（異常系）。"""
    # 準備
    world = session_world
    world.state_root.mkdir(parents=True, exist_ok=True)
    _ids_file(world).write_text("ids: [a, b\n", encoding="utf-8")
    # 実行
    server = world.start()
    # 検証
    assert world.api("GET", "/_admin/status")[0] == 200
    assert _ids_file(world).read_text(encoding="utf-8") == "ids: [a, b\n"
    assert "mindstella.startup.ids_unreadable" in server.stderr_text()


# 使用しなくなった決まりのファイルが残っているときのログのイベント名
OLD_RULES_REMAIN_EVENT = "mindstella.startup.old_rules_remain"


def _write_if_given(path: Path, text: str | None) -> None:
    """中身を引き渡したときだけファイルを書き込む。"""
    if text is not None:
        path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("text", "count"),
    [
        pytest.param("rules:\n  - content: 案は 3 つまで\n", 1, id="one-rule"),
        pytest.param("rules: [\n", 1, id="unreadable"),
        pytest.param("rules: []\n", 0, id="no-rules"),
        pytest.param("", 0, id="empty"),
        pytest.param(None, 0, id="missing"),
    ],
)
def test_normal_when_old_rules_remain(session_world: SessionWorld, text: str | None, count: int) -> None:
    """使用しない決まりが残っている場合のみログに記録し、どのファイルも変更しない（正常系）。"""
    # 準備
    world = session_world
    folder = world.root / "config" / "mindstella"
    folder.mkdir(parents=True)
    _write_if_given(folder / "rules.yaml", text)
    before = _snapshot(folder)
    # 実行
    server = world.start()
    # 検証
    status, _body = world.api("GET", "/workspaces")
    assert status == 200
    time.sleep(SETTLE_SEC)
    logged = _event_lines(server.stderr_text(), OLD_RULES_REMAIN_EVENT)
    assert len(logged) == count, server.stderr_text()
    assert all(str(folder / "rules.yaml") in line for line in logged)
    assert all("session-prompts.md" in line and "turn-prompts.md" in line for line in logged)
    assert _snapshot(folder) == before


def test_normal_when_isolated(session_world: SessionWorld) -> None:
    """ID の一覧が無くても再作成せず、project-index を呼ばずに待ち受ける（正常系）。"""
    # 準備
    world = session_world
    prepare_workspaces(world, "a")
    world.pi.rows[AGENT_FLOWS_SOURCE]["config"] = [OTHER_AGENT_FLOWS_CONFIG]
    world.pi.save()
    _ids_file(world).unlink()
    # 実行
    server = world.start(ISOLATED_ENV)
    # 検証
    wait_until(lambda: server.stderr_text().count(ISOLATED_SKIPPED_EVENT) >= ISOLATED_SKIPPED_COUNT)
    time.sleep(SETTLE_SEC)
    assert not _ids_file(world).exists()
    status, body = world.api("GET", "/workspaces")
    assert status == 200
    assert body["workspaces"] == []
    assert world.pi.requests == []
    assert server.stderr_text().count(ISOLATED_SKIPPED_EVENT) == ISOLATED_SKIPPED_COUNT
    assert world.pi.rows[AGENT_FLOWS_SOURCE]["config"] == [OTHER_AGENT_FLOWS_CONFIG]


def test_normal_when_isolated_with_ids(session_world: SessionWorld) -> None:
    """ID の一覧のワークスペースを配り始めず、README を書き換えない（正常系）。"""
    # 準備
    world = session_world
    prepare_workspaces(world, "a", "b")
    ids_before = _ids_file(world).read_text(encoding="utf-8")
    readmes = [world.folder(name) / "README.md" for name in ("a", "b")]
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in readmes]
    # 実行
    server = world.start(ISOLATED_ENV)
    # 検証
    wait_until(lambda: server.stderr_text().count(ISOLATED_SKIPPED_EVENT) >= ISOLATED_SKIPPED_COUNT)
    time.sleep(SETTLE_SEC)
    status, admin = world.api("GET", "/_admin/status")
    assert status == 200
    assert admin["previews"] == []
    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in readmes] == before
    assert world.pi.requests == []
    assert _ids_file(world).read_text(encoding="utf-8") == ids_before


def _isolated_env(record: Path, **extra: str) -> dict[str, str]:
    """隔てた起動にし、配信の開始・終了のフックに record へ追記するコマンドを指定した環境変数を返却する。"""
    return {**ISOLATED_ENV, START_HOOK_ENV: recording_hook(record), STOP_HOOK_ENV: recording_hook(record), **extra}


def _standalone_env(tmp_path: Path, port: int, extra: dict[str, str]) -> dict[str, str]:
    """McpServer を経ずに常駐サーバーを起動するときの環境変数（start_server と同じ隔て方）を返却する。"""
    base = {key: value for key, value in os.environ.items() if not key.startswith("MINDSTELLA_")}
    return {
        **base,
        "PYTHONUTF8": "1",
        MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
        PROJECT_INDEX_PORT_ENV: str(free_port()),
        STATE_HOME_ENV: str(tmp_path / "state"),
        CONFIG_HOME_ENV: str(tmp_path / "config-home"),
        PORT_ENV: str(port),
        **extra,
    }


def _event_lines(log: str, event: str) -> list[str]:
    """記録のうち、イベント名を持つ行。"""
    return [line for line in log.splitlines() if event in line]


def _is_gone(pid: int) -> bool:
    """プロセスが無いか、終わって引き取られるのを待つ状態（zombie）なら真。"""
    stat = Path(f"/proc/{pid}/stat")
    return not stat.exists() or stat.read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0] == "Z"


def _serve_isolated_folder(server: McpServer, make_workspace: MakeWorkspace) -> None:
    """ワークスペース C を作り、preview_url で配り始めて、ページが 200 を返却することを確かめる。"""
    root = make_workspace(name=ISOLATED_FOLDER)
    result = server.call("preview_url", workspace=str(root))
    assert result.is_error is False, result.text
    assert result.data is not None
    assert http_request(as_str(result.data["url"]), PAGE_PATH).status == 200


def test_normal_when_isolated_hooks_skipped(
    tmp_path: Path, start_server: StartServer, make_workspace: MakeWorkspace
) -> None:
    """隔てた起動で配り始め・止めても、配信の開始・終了のフックを呼ばずにログに記録する（正常系）。"""
    # 準備
    record = tmp_path / "hook.txt"
    server = start_server(extra_env=_isolated_env(record))
    # 実行
    _serve_isolated_folder(server, make_workspace)
    server.process.send_signal(signal.SIGTERM)
    server.wait_exit(timeout=STOP_WAIT_SEC)
    # 検証
    log = server.stderr_text()
    skipped = _event_lines(log, HOOK_SKIPPED_EVENT)
    assert len(skipped) == 2, log
    assert "kind=start" in skipped[0], log
    assert "kind=stop" in skipped[1], log
    assert f"name={ISOLATED_FOLDER}" in skipped[0], log
    assert f"name={ISOLATED_FOLDER}" in skipped[1], log
    assert _event_lines(log, HOOK_FAILED_EVENT) == []
    assert not record.exists()
    assert not is_listening(server.port)


def test_normal_when_isolated_parent_killed(
    tmp_path: Path, start_server: StartServer, make_workspace: MakeWorkspace
) -> None:
    """起動元のプロセスが強制終了されると、常駐サーバーがフックを呼ばずに自分で終わる（正常系）。"""
    # 準備
    record = tmp_path / "hook.txt"
    parent = subprocess.Popen(["sleep", "600"])
    server = start_server(extra_env=_isolated_env(record, **{PARENT_PID_ENV: str(parent.pid)}))
    _serve_isolated_folder(server, make_workspace)
    # 実行
    parent.kill()
    parent.wait()
    server.wait_exit(timeout=STOP_WAIT_SEC)
    # 検証
    log = server.stderr_text()
    exited = _event_lines(log, PARENT_EXITED_EVENT)
    assert len(exited) == 1, log
    assert f"pid={parent.pid}" in exited[0]
    assert not is_listening(server.port)
    assert not record.exists()


def test_error_when_parent_pid_invalid(tmp_path: Path) -> None:
    """MINDSTELLA_PARENT_PID が 1 以上の整数でなければ、待ち受けを始めずに終わる（異常系）。"""
    # 準備
    port = free_port()
    env = _standalone_env(tmp_path, port, {**ISOLATED_ENV, PARENT_PID_ENV: "abc"})
    # 実行
    completed = subprocess.run(
        [sys.executable, str(SERVER_SCRIPT)],
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=FAILED_START_TIMEOUT_SEC,
        check=False,
    )
    # 検証
    log = completed.stdout + completed.stderr
    assert completed.returncode == 1, log
    invalid = _event_lines(log, PARENT_PID_INVALID_EVENT)
    assert len(invalid) == 1, log
    assert "abc" in invalid[0]
    assert not is_listening(port)


def test_normal_when_isolated_parent_killed_without_pid(tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """MINDSTELLA_PARENT_PID が無い隔てた起動でも、親プロセスが強制終了されると常駐サーバーが自分で終わる（正常系）。"""
    # 準備
    record = tmp_path / "hook.txt"
    server_log = tmp_path / "server.log"
    port = free_port()
    parent = subprocess.Popen(
        [sys.executable, "-c", PARENT_SCRIPT, str(SERVER_SCRIPT), str(server_log)],
        env=_standalone_env(tmp_path, port, _isolated_env(record)),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert parent.stdout is not None
    server_pid = int(cast("str", parent.stdout.readline()))
    # pytest が後片付けの前に終わっても常駐サーバーが残らないよう、見張りを起動する
    spawn_watchdog(server_pid)
    wait_until(lambda: read_server_status(port))
    client = McpClient(f"http://{LISTEN_HOST}:{port}{MCP_PATH}")
    root = make_workspace(name=ISOLATED_FOLDER)
    served = client.call("preview_url", workspace=str(root))
    client.close()
    assert served.is_error is False, served.text
    # 実行
    parent.kill()
    parent.wait()
    wait_until(lambda: _is_gone(server_pid), timeout=STOP_WAIT_SEC)
    # 検証
    log = server_log.read_text(encoding="utf-8")
    exited = _event_lines(log, PARENT_EXITED_EVENT)
    assert len(exited) == 1, log
    assert f"pid={parent.pid}" in exited[0]
    assert "source=ppid" in exited[0]
    assert not is_listening(port)
    assert not record.exists()


# 起動時の移し替えのイベント名
MIGRATED_EVENT = "mindstella.startup.migrated"
MIGRATION_FAILED_EVENT = "mindstella.startup.migration_failed"

# 起動時に残りの手順を当てるワークスペースの、当て終えた手順の数（v0.14.0 の手順の数より少ない）
APPLIED_STEPS = 3

# 移し替えの手順の 1 つを遅らせる秒数（待ち受けからツールを呼ぶまでの間を見込んで、確かめる秒数より長くする）
STEP_DELAY_SEC = 3.0

# ツールを呼んでから応答を受けるまでに少なくともかかる秒数
MIN_WAIT_SEC = 2.0

# 移し替えの失敗の通知の 1 行目の、題名の後ろの文言
MIGRATION_FAILED_TEXT = "記録の移し替えに失敗したため、プレビューを配り始めませんでした"


def _workspace_folder(world: SessionWorld, workspace_id: str) -> Path:
    """配信元の行の config からワークスペースのフォルダを返却する。"""
    config = as_list(world.pi.rows[workspace_id]["config"])
    return Path(str(config[0])).parent.parent


def _version_lines(folder: Path) -> list[str]:
    """ワークスペースのバージョンのファイルの行を返却する。"""
    return (folder / ".mindstella" / "mindstella-version.ini").read_text(encoding="utf-8").splitlines()


def _set_applied_steps(folder: Path, count: int) -> None:
    """バージョンのファイルの当て終えた手順の数を count にする（1 行目のバージョンは変えない）。"""
    path = folder / ".mindstella" / "mindstella-version.ini"
    version = path.read_text(encoding="utf-8").splitlines()[0]
    path.write_text(f"{version}\n{count}\n", encoding="utf-8")


def _snapshot(folder: Path, *, skip: tuple[str, ...] = ()) -> dict[str, bytes]:
    """フォルダの下の全てのファイルのパスと中身を返却する。skip で始まる相対パスは含めない。"""
    return {
        str(path.relative_to(folder)): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and not str(path.relative_to(folder)).startswith(skip)
    }


def _preview_status(world: SessionWorld, workspace_id: str) -> int:
    """常駐サーバーのポートのワークスペースの画面の状態コードを返却する。"""
    return http_request(f"http://{LISTEN_HOST}:{world.port}/w/{workspace_id}/", PAGE_PATH).status


def test_normal_when_steps_added(session_world: SessionWorld) -> None:
    """当て終えた手順の数がそのバージョンの手順の数より少ないワークスペースに残りの手順を適用してから配り始める（正常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first = _workspace_folder(world, first_id)
    second = _workspace_folder(world, second_id)
    expected_lines = _version_lines(second)
    _set_applied_steps(first, APPLIED_STEPS)
    second_before = _snapshot(second / ".mindstella", skip=("schemas", "project-index.yaml"))
    # 実行
    server = world.start()
    # 検証（移し替えと配り始めはワークスペースごとに並行するため、両方を待つ）
    wait_until(lambda: _preview_status(world, second_id) == 200)
    wait_until(lambda: _preview_status(world, first_id) == 200)
    assert _version_lines(first) == expected_lines
    migrated = _event_lines(server.stderr_text(), MIGRATED_EVENT)
    assert len([line for line in migrated if first_id in line]) == 1, server.stderr_text()
    assert [line for line in migrated if second_id in line] == []
    assert _snapshot(second / ".mindstella", skip=("schemas", "project-index.yaml")) == second_before
    assert _requests(world, "PATCH") == []


def test_error_when_migration_fails(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """移し替えに失敗したワークスペースを配り始めずに通知し、ほかのワークスペースは配り始める（異常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first = _workspace_folder(world, first_id)
    _set_applied_steps(first, APPLIED_STEPS)
    (first / ".mindstella" / "docs.yaml").write_text("items: [壊れた\n", encoding="utf-8")
    first_before = _snapshot(first)
    # 実行
    server = world.start(_webhook_env(world, webhook))
    # 検証
    wait_until(lambda: _preview_status(world, second_id) == 200)
    wait_until(lambda: webhook.requests)
    time.sleep(SETTLE_SEC)
    log = server.stderr_text()
    assert _snapshot(first) == first_before
    assert _preview_status(world, first_id) != 200
    failed = [line for line in _event_lines(log, MIGRATION_FAILED_EVENT) if first_id in line]
    assert len(failed) == 1, log
    assert "error_type=" in failed[0]
    assert "v0.14.0" in failed[0]
    assert len(webhook.requests) == 1
    content = str(as_dict(webhook.requests[0]["body"])["content"])
    assert content.splitlines()[0] == f"a: {MIGRATION_FAILED_TEXT}"
    assert _requests(world, "PATCH") == []
    assert webhook.url not in log
    result = server.call("workspace", workspace_id=first_id)
    assert result.is_error is True
    assert result.text.startswith("エラー: 記録の移し替えに失敗しています: "), result.text


# 最初に適用する移し替えの手順だけを、決めた秒数待ってから適用する sitecustomize の中身（{delay_sec} は秒数）
SLOW_STEP_TEMPLATE = """\
import importlib.abc
import importlib.machinery
import sys
import time

_DELAY_SEC = {delay_sec!r}


class _SlowStepFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != "mindstella.features.migration.migrator":
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return spec
        execute = spec.loader.exec_module

        def _exec_module(module):
            execute(module)
            original = module.apply_step
            delays = [_DELAY_SEC]

            def apply_step(*args, **kwargs):
                if delays:
                    time.sleep(delays.pop())
                return original(*args, **kwargs)

            module.apply_step = apply_step

        spec.loader.exec_module = _exec_module
        return spec


sys.meta_path.insert(0, _SlowStepFinder())
"""


def _slow_step_env(world: SessionWorld, delay_sec: float) -> dict[str, str]:
    """最初に適用する移し替えの手順を delay_sec 秒遅らせる sitecustomize を通す環境変数を返却する。"""
    hook_dir = world.root / "slow-step"
    hook_dir.mkdir()
    (hook_dir / "sitecustomize.py").write_text(
        SLOW_STEP_TEMPLATE.format(delay_sec=delay_sec), encoding="utf-8"
    )
    return {"PYTHONPATH": os.pathsep.join(path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path)}


def test_normal_when_tool_waits_for_migration(session_world: SessionWorld) -> None:
    """待ち受けを始めた直後に移し替え待ちのワークスペースを指すツールは、移し替えた後の記録で処理する（正常系）。"""
    # 準備
    world = session_world
    (first_id,) = prepare_workspaces(world, "a")
    first = _workspace_folder(world, first_id)
    expected_lines = _version_lines(first)
    _set_applied_steps(first, APPLIED_STEPS)
    server = world.start(_slow_step_env(world, STEP_DELAY_SEC))
    started = time.monotonic()
    # 実行
    result = server.call("workspace", workspace_id=first_id)
    elapsed = time.monotonic() - started
    lines_at_response = _version_lines(first)
    log_at_response = server.stderr_text()
    # 検証
    assert result.is_error is False, result.text
    assert lines_at_response == expected_lines
    assert elapsed >= MIN_WAIT_SEC
    assert [line for line in _event_lines(log_at_response, MIGRATED_EVENT) if first_id in line], log_at_response


# 移し替えの遅いワークスペースで、合図のファイルが配置されるまで migrate を戻さない sitecustomize の中身（{settings} は JSON）
SLOW_MIGRATION_TEMPLATE = """\
import importlib.abc
import importlib.machinery
import json
import sys
import time
from pathlib import Path

_SETTINGS = json.loads({settings!r})


class _SlowMigrationFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name != "mindstella.features.migration.migrator":
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return spec
        execute = spec.loader.exec_module

        def _exec_module(module):
            execute(module)
            original = module.migrate

            def migrate(root, *args, **kwargs):
                if Path(root).resolve() == Path(_SETTINGS["slow_root"]).resolve():
                    deadline = time.monotonic() + _SETTINGS["limit_sec"]
                    while not Path(_SETTINGS["signal"]).exists() and time.monotonic() < deadline:
                        time.sleep(0.05)
                return original(root, *args, **kwargs)

            module.migrate = migrate

        spec.loader.exec_module = _exec_module
        return spec


sys.meta_path.insert(0, _SlowMigrationFinder())
"""

# 遅い移し替えが合図のファイルを待つ上限の秒数（テストが合図を配置しなかった場合に常駐サーバーを止めたままにしない）
SLOW_MIGRATION_LIMIT_SEC = 60.0


def _slow_migration_env(world: SessionWorld, slow_root: Path, signal_file: Path) -> dict[str, str]:
    """slow_root の移し替えを、signal_file が配置されるまで戻さない sitecustomize を通す環境変数を返却する。"""
    hook_dir = world.root / "slow-migration"
    hook_dir.mkdir(exist_ok=True)
    settings = {"slow_root": str(slow_root), "signal": str(signal_file), "limit_sec": SLOW_MIGRATION_LIMIT_SEC}
    (hook_dir / "sitecustomize.py").write_text(
        SLOW_MIGRATION_TEMPLATE.format(settings=json.dumps(settings, ensure_ascii=False)), encoding="utf-8"
    )
    return {"PYTHONPATH": os.pathsep.join(path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path)}


# 移し替え待ちのワークスペースの画面を問い合わせて、応答を待つ秒数（移し替え待ちの間は応答しない）
PENDING_PREVIEW_TIMEOUT_SEC = 2.0


def _preview_status_or_none(world: SessionWorld, workspace_id: str) -> int | None:
    """ワークスペースの画面の状態コードを返却する。PENDING_PREVIEW_TIMEOUT_SEC 秒で応答が無ければ None。"""
    connection = http.client.HTTPConnection(LISTEN_HOST, world.port, timeout=PENDING_PREVIEW_TIMEOUT_SEC)
    try:
        connection.request("GET", f"/w/{workspace_id}/")
        return connection.getresponse().status
    except TimeoutError:
        return None
    finally:
        connection.close()


def test_normal_when_one_migration_slow(session_world: SessionWorld) -> None:
    """移し替えが遅いワークスペースを待たずに、ほかのワークスペースを配り始める（正常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first = _workspace_folder(world, first_id)
    second = _workspace_folder(world, second_id)
    expected_lines = _version_lines(first)
    _set_applied_steps(first, APPLIED_STEPS)
    _set_applied_steps(second, APPLIED_STEPS)
    signal_file = world.root / "slow-migration-release"
    # 実行
    world.start(_slow_migration_env(world, first, signal_file))
    # 検証
    wait_until(lambda: _preview_status(world, second_id) == 200)
    assert _preview_status_or_none(world, first_id) != 200
    signal_file.write_text("", encoding="utf-8")
    wait_until(lambda: _preview_status(world, first_id) == 200)
    assert _version_lines(first) == expected_lines
    assert _version_lines(second) == expected_lines


def test_normal_when_stale_source_config_retargeted(session_world: SessionWorld) -> None:
    """改名前の dev-docs.yaml を指す行のみを今の配信の設定へ書き換え、どちらも配り始める（正常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first = _workspace_folder(world, first_id)
    second = _workspace_folder(world, second_id)
    world.pi.rows[first_id]["config"] = [str(first / ".mindstella" / "dev-docs.yaml")]
    world.pi.save()
    # 直下の README は配り始めるたびにその URL で書き直されるため、比べない
    before = {folder: _snapshot(folder, skip=("README.md",)) for folder in (first, second)}
    # 実行
    world.start()
    # 検証
    wait_until(lambda: _preview_status(world, first_id) == 200)
    wait_until(lambda: _preview_status(world, second_id) == 200)
    # 行の書き換えは配り始めた後に行う
    wait_until(lambda: _requests(world, "PATCH"))
    patches = _requests(world, "PATCH")
    assert [request[1] for request in patches] == [f"/settings/sources/{first_id}"]
    body = as_dict(patches[0][2])
    assert sorted(body) == ["expectedVersion", "source"]
    assert body["source"] == {"config": str(first / ".mindstella" / "project-index.yaml")}
    assert {folder: _snapshot(folder, skip=("README.md",)) for folder in (first, second)} == before


def _git(cwd: Path, *args: str) -> str:
    """cwd で git を呼び、標準出力を返却する。失敗したら例外にする。"""
    return subprocess.run(
        ["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def _commit_paths(repo: Path) -> list[list[str]]:
    """リポジトリの全てのコミットが持つパスの並びを、コミットごとに返却する。"""
    commits = _git(repo, "log", "--format=%H").split()
    return [
        _git(repo, "show", "--name-only", "--format=", commit).split()
        for commit in commits
    ]


def test_normal_when_same_repository_migrations_parallel(session_world: SessionWorld) -> None:
    """同じ git リポジトリの 2 つのワークスペースを並行で移し替えても、どちらも git のコミットのコピーを取る（正常系）。"""
    # 準備
    world = session_world
    first_id, second_id = prepare_workspaces(world, "a", "b")
    first = _workspace_folder(world, first_id)
    second = _workspace_folder(world, second_id)
    repo = first.parent
    assert second.parent == repo
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "テスト")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "commit.gpgsign", "false")
    _set_applied_steps(first, APPLIED_STEPS)
    _set_applied_steps(second, APPLIED_STEPS)
    # 実行
    server = world.start()
    # 検証
    wait_until(lambda: _preview_status(world, first_id) == 200)
    wait_until(lambda: _preview_status(world, second_id) == 200)
    log = server.stderr_text()
    migrated = _event_lines(log, MIGRATED_EVENT)
    assert [len([line for line in migrated if workspace_id in line]) for workspace_id in (first_id, second_id)] == [1, 1], log
    assert _event_lines(log, MIGRATION_FAILED_EVENT) == []
    owners = [
        {path.split("/", 1)[0] for path in paths}
        for paths in _commit_paths(repo)
    ]
    assert sorted(sorted(owner) for owner in owners) == [[first.name], [second.name]]
    assert sorted(path.name for path in repo.iterdir() if ".before-" in path.name) == []
    assert _git(repo, "diff", "--cached", "--name-only").strip() == ""


def test_normal_when_startup_migration_reported(session_world: SessionWorld) -> None:
    """起動時の移し替えでそのまま残したファイルの報告を状態のフォルダに残し、『再開の状況』が返却する（正常系）。"""
    # 準備
    world = session_world
    [workspace_id] = prepare_workspaces(world, "a")
    folder = _workspace_folder(world, workspace_id)
    (folder / ".mindstella" / "mindstella-version.ini").write_text("v0.14.0\n18\n", encoding="utf-8")
    claude_md = folder / "CLAUDE.md"
    old_rules = folder / ".mindstella" / "rules.yaml"
    claude_md.write_text("# 家計簿アプリ\n", encoding="utf-8")
    old_rules.write_text("rules:\n  - content: 案は 3 つまで\n", encoding="utf-8")
    world.write_session(workspace_id, session=TEST_SESSION_ID, status="stopped")
    report_path = world.state_root / "workspaces" / workspace_id / "migration.json"
    # 実行
    server = world.start()
    wait_until(lambda: _preview_status(world, workspace_id) == 200)
    report = as_dict(cast("object", json.loads(report_path.read_text(encoding="utf-8"))))
    status, body = world.api("POST", f"/_admin/sessions/{TEST_SESSION_ID}/resume", {"source": "startup"})
    server.stop()
    world.start()
    wait_until(lambda: _preview_status(world, workspace_id) == 200)
    report_again = as_dict(cast("object", json.loads(report_path.read_text(encoding="utf-8"))))
    # 検証
    kept = as_dicts(report["kept_files"])
    assert [entry["path"] for entry in kept] == ["CLAUDE.md", ".mindstella/rules.yaml"]
    assert all(entry["reason"] for entry in kept)
    assert status == 200, body
    assert as_dict(body["migration"])["kept_files"] == kept
    lines = as_str(body["context"]).splitlines()
    assert [
        len([line for line in lines if as_str(entry["path"]) in line and as_str(entry["reason"]) in line])
        for entry in kept
    ] == [1, 1]
    assert claude_md.read_text(encoding="utf-8") == "# 家計簿アプリ\n"
    assert old_rules.read_text(encoding="utf-8") == "rules:\n  - content: 案は 3 つまで\n"
    assert report_again["kept_files"] == kept
