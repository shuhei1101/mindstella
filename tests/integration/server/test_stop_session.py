"""MindStella のセッションの停止（DELETE /workspaces/{id}/sessions/{session}）の結合テスト。"""

from __future__ import annotations

import subprocess
import time
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from claude_pane_fixtures import started_at
from json_values import as_dict, as_dicts, as_str
from record_write_helpers import write_items
from session_fixtures import FIRST_INPUT, SessionWorld, wait_until

from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .response_helpers import (
    STOP,
    TASK,
    replace_json,
    response_failure_file,
    response_failure_record,
    response_file,
    response_record,
)
from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from workspace_fixtures import McpServer

# 待つ上限（テストで短くする）
STOP_WAIT_SEC = 2

# 停止して状態に記録されるまで待つ秒数
STOPPED_WAIT_SEC = 10

# 応答の終わりのフックが届かなかったと判定するまでの秒数（テストで短くする）
STALL_TIMEOUT_SEC = 2

# 判定するまでの時間を過ぎたとみなすまでに、追加で待つ秒数
PAST_STALL_SEC = 5

# 応答中の表示を出し続ける秒数
WORKING_SEC = 3.0

# SessionEnd の後にプロセスが残る秒数と、再起動で SessionStart を遅らせる秒数
LATE_SEC = 3

# 強制の停止へ切り替えてから、停止済みになるまで待つ秒数
FORCED_WAIT_SEC = 5


def _running(
    world: SessionWorld, *, responding: bool = False, before: Callable[[str], None] | None = None
) -> tuple[str, str]:
    """ワークスペースを作って MindStella のセッションを起動し、ワークスペースの ID と MindStella のセッションの ID を返却する。

    responding なら、偽の Claude Code の UserPromptSubmit が状態に入るまで待つ。before は、ワークスペースを作った後・MindStella のセッションを起動する前に呼ぶ。
    """
    workspace_id = str(world.create_workspace()["id"])
    if before is not None:
        before(workspace_id)
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    if responding:
        wait_until(lambda: (world.read_session(workspace_id) or {}).get("responding"))
    return workspace_id, str(body["session"])


def _add_pending(world: SessionWorld, server: McpServer, workspace_id: str) -> None:
    """まだまとめていない変更を作る。

    記録の書き込みが書き込んだテストの MindStella のセッションの状態は、起動の前の判定で落ちたとみなされないように停止済みにする。
    """
    write_items(server.call, str(world.folder()), add=[("notes", {"title": "予算の上限", "content": "月 3 万円まで"})])
    world.write_session(workspace_id, status="stopped")


def _summaries(folder: Path) -> list[str]:
    """changes.yaml のまとまりの説明。"""
    changes = as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "changes.yaml").read_text(encoding="utf-8"))))
    return [str(entry["summary"]) for entry in as_dicts(changes["sets"])]


def _status(world: SessionWorld, workspace_id: str) -> str | None:
    """session.json の status。"""
    session = world.read_session(workspace_id)
    return None if session is None else str(session["status"])


def test_normal(session_world: SessionWorld) -> None:
    """すぐに 202 を返却し、応答の途中でなければ止めて停止済みにする（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id, session_id = _running(world)
    response = response_file(world.session_file(workspace_id))
    replace_json(response, response_record(session_id, STOP, tasks=(TASK,)))
    failure = response_failure_file(world.session_file(workspace_id))
    replace_json(failure, response_failure_record(session_id, "c-1", 1))
    # 実行
    status, body = world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}")
    accepted = world.read_session(workspace_id)
    # 検証
    assert (status, body["status"]) == (202, "stopping"), body
    assert accepted is not None
    assert accepted["close_pending"] is True
    wait_until(lambda: _status(world, workspace_id) == "stopped", timeout=STOPPED_WAIT_SEC)
    wait_until(lambda: workspace_id not in world.sessions(), timeout=STOPPED_WAIT_SEC)
    assert (response.exists(), failure.exists()) == (False, False)


def test_normal_when_waiting_last_write(session_world: SessionWorld) -> None:
    """応答の途中なら Stop のフックの後に /exit を貼って止める（正常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("responding:2")
    world.start()
    workspace_id, session_id = _running(world, responding=True)
    # 実行
    status, _body = world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}")
    # 検証
    assert status == 202
    stopped, exited = world.wait_exit_after_stop(timeout=15)
    assert stopped is not None
    assert exited > stopped


def test_normal_when_session_crashed(session_world: SessionWorld) -> None:
    """落ちていれば止める工程を飛ばし、落ちていたことを添えて commit して 200 を返却する（正常系）。"""
    # 準備
    world = session_world
    server = world.start()
    workspace_id = str(world.create_workspace()["id"])
    _add_pending(world, server, workspace_id)
    world.write_session(workspace_id, session="S-0000000000aa")
    # 実行
    status, body = world.api("DELETE", f"/workspaces/{workspace_id}/sessions/S-0000000000aa")
    # 検証
    assert (status, body["status"]) == (200, "stopped"), body
    assert any("落ちていた" in summary for summary in _summaries(world.folder()))


def test_normal_when_forced(session_world: SessionWorld) -> None:
    """強制なら応答の途中でも止め、強制で止めたことを添えて commit する（正常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("responding")
    server = world.start()
    workspace_id, session_id = _running(
        world, responding=True, before=lambda workspace_id: _add_pending(world, server, workspace_id)
    )
    # 実行
    status, _body = world.api(
        "DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}?force=true"
    )
    # 検証
    assert status == 202
    wait_until(lambda: _status(world, workspace_id) == "stopped", timeout=STOPPED_WAIT_SEC + 10)
    assert world.noted("stop") == {}
    wait_until(lambda: world.alive_claude_pids() == [], timeout=STOPPED_WAIT_SEC)
    assert any("強制" in summary for summary in _summaries(world.folder()))


def test_error_when_wait_exceeds_limit(session_world: SessionWorld) -> None:
    """待つ上限を過ぎたら止めずに pending_write を真にする（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("responding")
    world.start({"MINDSTELLA_STOP_WAIT_TIMEOUT": str(STOP_WAIT_SEC)})
    workspace_id, session_id = _running(world, responding=True)
    # 実行
    status, _body = world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}")
    # 検証
    assert status == 202
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id)) and current["pending_write"] and current
        ),
        timeout=STOP_WAIT_SEC + 10,
    )
    assert as_dict(session)["status"] == "running"
    assert world.alive_claude_pids() != []


def _start_screen_claude(world: SessionWorld, view: PaneView) -> PaneClaude:
    """画面を描く偽の Claude Code で MindStella のセッションを起動し、最初の入力に応答し終えた後に view の画面を出す。"""
    install_screen_claude(world, FIRST_ANSWER_VIEW)
    world.start(
        {
            "CLAUDE_CONFIG_DIR": str(world.root / "account"),
            "MINDSTELLA_INPUT_STALL_TIMEOUT": str(STALL_TIMEOUT_SEC),
        }
    )
    return start_answering_claude(world, "家計簿", view)


def _stop(world: SessionWorld, claude: PaneClaude) -> int:
    """MindStella のセッションの停止を依頼し、ステータスを返却する。"""
    return world.api("DELETE", f"/workspaces/{claude.workspace_id}/sessions/{claude.session_id}")[0]


def _wait_stopped(world: SessionWorld, workspace_id: str) -> None:
    """停止済みになるまで待つ。"""
    wait_until(lambda: _status(world, workspace_id) == "stopped")


def _wait_past_stall(_world: SessionWorld, _workspace_id: str) -> None:
    """応答の終わりのフックが届かなかったと判定するまでの時間が、十分に過ぎるまで待つ。"""
    time.sleep(STALL_TIMEOUT_SEC + PAST_STALL_SEC)


@pytest.mark.parametrize(
    ("working", "wait", "status", "entered"),
    [
        pytest.param(False, _wait_stopped, "stopped", ["/exit"], id="no-display"),
        pytest.param(True, _wait_past_stall, "stopping", [], id="working"),
    ],
)
def test_normal_when_end_hook_lost(
    session_world: SessionWorld,
    *,
    working: bool,
    wait: Callable[[SessionWorld, str], None],
    status: str,
    entered: list[str],
) -> None:
    """応答中の表示が無い画面が続けば、応答が終わったとみなして止める（正常系）。"""
    # 準備（UserPromptSubmit の後に、Stop のフックが届かない）
    world = session_world
    claude = _start_screen_claude(world, PaneView(working=working))
    claude.send_hook("prompt-submit")
    # 実行
    accepted = _stop(world, claude)
    wait(world, claude.workspace_id)
    # 検証
    assert accepted == 202
    session = world.read_session(claude.workspace_id)
    assert session is not None
    assert (session["status"], session["pending_write"]) == (status, False)
    assert [text for text, _at in claude.entered()] == entered


def test_normal_when_start_hook_missing(session_world: SessionWorld) -> None:
    """割り込みの後に待ち行列の入力の応答が始まった場合は、応答中の表示がある間は止めない（正常系）。"""
    # 準備（割り込みで responding が偽になった後も、応答中の表示が続く）
    world = session_world
    claude = _start_screen_claude(world, PaneView(working=True))
    claude.send_hook("prompt-submit", prompt_id="p0")
    claude.send_hook("interrupt", source="user", reason="stop", prompt_id="p0")
    interrupted = world.read_session(claude.workspace_id)
    # 実行
    accepted = _stop(world, claude)
    time.sleep(WORKING_SEC)
    finished_at = time.monotonic()
    claude.send_hook("stop")
    claude.show(PaneView())
    entered = wait_until(claude.entered, timeout=STOPPED_WAIT_SEC + 10)
    # 検証
    assert interrupted is not None
    assert interrupted["responding"] is False
    assert accepted == 202
    [(text, at)] = entered
    assert text == "/exit"
    assert at > finished_at


@pytest.fixture
def child_claude() -> Iterator[dict[str, object]]:
    """子の Claude の代わりの動作中のプロセスを起動し、その出来事が持つ値を返却して、テストの後で止める。"""
    process = subprocess.Popen(["sleep", "300"])
    yield {"claude_session_id": "c-child", "pid": process.pid, "pid_started_at": started_at(process.pid)}
    process.kill()
    process.wait()


def test_normal_when_child_claude_ended_before_response(
    session_world: SessionWorld, child_claude: dict[str, object]
) -> None:
    """子の Claude の SessionEnd では待ちを終えず、起動元の応答の終わりを待ってから止める（正常系）。"""
    # 準備（最初の入力から 3 秒後に応答を始め、その 1 秒後に終える）
    world = session_world
    install_screen_claude(world, PaneView(answer="respond", answer_delay=3.0, answer_sec=1.0))
    world.start({"CLAUDE_CONFIG_DIR": str(world.root / "account")})
    workspace_id, session_id = _running(world)
    claude = PaneClaude(world=world, workspace_id=workspace_id, session_id=session_id)
    wait_until(claude.entered)
    # 実行
    ignored = world.api(
        "POST", f"/_admin/sessions/{session_id}/events", {"event": "session_end", "reason": "other", **child_claude}
    )
    accepted = _stop(world, claude)
    before_response = world.read_session(workspace_id)
    exited = wait_until(lambda: [at for text, at in claude.entered() if text == "/exit"])
    # 検証
    assert ignored == (200, {"recorded": False, "child_claude": True, "block_reason": None})
    assert accepted == 202
    assert before_response is not None
    assert before_response["responding"] is False
    [stopped_at] = claude.stopped()
    assert exited[0] > stopped_at


def test_normal_when_child_claude_started_while_idle(
    session_world: SessionWorld, child_claude: dict[str, object]
) -> None:
    """子の Claude の SessionStart では待ちを始めず、すぐに止める（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id, session_id = _running(world)
    # 実行
    ignored = world.api(
        "POST", f"/_admin/sessions/{session_id}/events", {"event": "session_start", "source": "startup", **child_claude}
    )
    status, _body = world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{session_id}")
    # 検証
    assert ignored == (200, {"recorded": False, "child_claude": True, "block_reason": None})
    assert status == 202
    wait_until(lambda: _status(world, workspace_id) == "stopped", timeout=STOPPED_WAIT_SEC)


def test_normal_when_stopped_concurrently(session_world: SessionWorld) -> None:
    """5 件のセッションを同時に停止しても、それぞれの Claude Code が /exit を 1 回のみ受けて終了する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    ids = [str(world.create_workspace(name)["id"]) for name in ("w1", "w2", "w3", "w4", "w5")]
    sessions = [str(world.create_session(workspace_id)[1]["session"]) for workspace_id in ids]
    # 実行
    results = world.request_together(
        *[("DELETE", f"/workspaces/{workspace_id}/sessions/{session}") for workspace_id, session in zip(ids, sessions, strict=True)]
    )
    # 検証
    assert [status for status, _body in results] == [202] * 5
    wait_until(lambda: [_status(world, workspace_id) for workspace_id in ids] == ["stopped"] * 5)
    wait_until(lambda: world.sessions() == [])
    # 作成の際の最初の入力の後は、/exit のみ
    assert [world.inputs_of(workspace_id) for workspace_id in ids] == [[[FIRST_INPUT, "/exit"]]] * 5
    # /exit を受けて自分で終了した記録が、5 件の Claude Code の全てにある
    assert len(world.noted("exit")) == 5
    assert world.paste_buffers() == []


def _statuses_while_alive(world: SessionWorld, workspace_id: str) -> list[str | None]:
    """偽の Claude Code のプロセスが終わるまで状態を参照し、参照した後もプロセスが残っていた分を返却する。"""
    statuses: list[str | None] = []

    def ended() -> bool:
        """状態を参照し、プロセスが終わっていれば、その状態を除外して真を返却する。"""
        status = _status(world, workspace_id)
        if world.alive_claude_pids() == []:
            return True
        statuses.append(status)
        return False

    wait_until(ended)
    return statuses


def test_normal_when_process_exits_late(session_world: SessionWorld) -> None:
    """SessionEnd が届いた後も、停止の処理が終わるまで stopping を返却する（正常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode(f"exit_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id = _running(world)
    # 実行
    world.stop_until_ended(workspace_id, session_id)
    listed = world.api("GET", f"/workspaces/{workspace_id}/sessions")[1]
    during = _statuses_while_alive(world, workspace_id)
    wait_until(lambda: _status(world, workspace_id) == "stopped", timeout=STOPPED_WAIT_SEC)
    left = (world.sessions(), world.alive_claude_pids())
    # 検証
    assert as_dicts(listed["sessions"])[0]["status"] == "stopping"
    assert len(during) > 1
    assert set(during) == {"stopping"}
    assert left == ([], [])


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def test_normal_when_forced_while_stopping(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """応答の終わりを待っている停止を、強制の停止に切り替える（正常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("responding")
    webhook_file = world.root / "webhook.ini"
    webhook_file.write_text(f"{webhook.url}\n", encoding="utf-8")
    server = world.start({WEBHOOK_FILE_ENV: str(webhook_file)})
    workspace_id, session_id = _running(
        world, responding=True, before=lambda workspace_id: _add_pending(world, server, workspace_id)
    )
    path = f"/workspaces/{workspace_id}/sessions/{session_id}"
    # 実行
    first = world.api("DELETE", path)
    before_forced = _status(world, workspace_id)
    second = world.api("DELETE", f"{path}?force=true")
    wait_until(lambda: _status(world, workspace_id) == "stopped", timeout=FORCED_WAIT_SEC)
    left = world.sessions()
    wait_until(lambda: webhook.requests)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    assert before_forced == "stopping"
    assert [(status, body["status"]) for status, body in (first, second)] == [(202, "stopping")] * 2
    assert left == []
    assert len([summary for summary in _summaries(world.folder()) if "強制" in summary]) == 1
    contents = [as_str(as_dict(request["body"])["content"]) for request in webhook.requests]
    assert [content.split("\n")[0] for content in contents] == ["家計簿: 停止しました（強制停止）"]


def test_error_when_restarting(session_world: SessionWorld) -> None:
    """再起動の途中は、強制でも 409 を返却し、再起動を妨げない（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode(f"restart_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id = _running(world)
    path = f"/workspaces/{workspace_id}/sessions/{session_id}"
    # 実行
    world.restart_until_launched(workspace_id, session_id)
    results = [world.api("DELETE", path), world.api("DELETE", f"{path}?force=true")]
    wait_until(lambda: _status(world, workspace_id) == "running")
    # 検証
    assert [(status, body["stage"]) for status, body in results] == [(409, "restarting")] * 2
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["close_pending"] is False
