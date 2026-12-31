"""画面の MindStella のセッションの状態（GET /w/{workspace}/api/session）の結合テスト。"""

from __future__ import annotations

import json
import os
from dataclasses import replace
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict
from session_fixtures import wait_until

from .activity_helpers import (
    IDLE_VIEW,
    QUESTION_VIEW,
    ActivityPane,
    assistant_row,
    start_activity_pane,
    start_activity_server,
)
from .response_helpers import CRON, STOP, TASK, replace_json, response_file, response_record

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from session_fixtures import SessionWorld

    from .fixture_types import MakeComment, MakePost, MakeThread, WriteComments, WriteThreads
    from .http_helpers import EventStream

# 再起動に失敗したことにする理由
RESTART_ERROR = "account: 空いたアカウントがありません"

# 次の実行予定が分からない予約
UNSCHEDULED_CRON: dict[str, object] = {**CRON, "id": "C2", "next_at": None}

# 見回りが、テストの書き込んだ入力の状況を書き換えないようにする間隔（秒）
WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"
NO_WATCH_SEC = "600"

# 状態が変わってから通知が届くまでを待つ秒数
NOTIFIED_SEC = 1.0

# 受けないホスト名
REJECTED_HOST = "attacker.example"


def _session_path(workspace_id: str) -> str:
    """画面の MindStella のセッションの状態の経路。"""
    return f"/w/{workspace_id}/api/session"


def test_normal(session_world: SessionWorld) -> None:
    """起動中の MindStella のセッションの状態を返却する（正常系）。"""
    # 準備
    world = session_world
    config_dir = world.root / "account"
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id)
    assert status == 201, created
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert body == {
        "status": "running",
        "last_error": None,
        "waiting": 0,
        "warnings": [],
        "account": str(config_dir),
        "specified_account": None,
        "closed": False,
        "background_tasks": [],
        "session_crons": [],
        "unidentified": False,
        "activity": "idle",
        "balancer_account": None,
        "context": None,
        "model": None,
        "current_work": None,
        "tmux": {"session": workspace_id, "attach_command": f"tmux attach-session -t '={workspace_id}'"},
    }


def test_normal_when_restart_failed(
    session_world: SessionWorld, make_post: MakePost, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """落ちた状態と失敗の理由と、取り込み待ちの書き込みの数を返却する（正常系）。"""
    # 準備（取り込み待ちの利用者の書き込みを 2 件持つ）
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    write_threads(
        world.folder(),
        make_thread("TH-1", make_post("TH-1-1")),
        make_thread("TH-2", make_post("TH-2-1")),
    )
    world.write_session(workspace_id, status="crashed", last_error=RESTART_ERROR)
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert (body["status"], body["last_error"], body["waiting"]) == ("crashed", RESTART_ERROR, 2)


def test_normal_when_launch_record_missing(session_world: SessionWorld) -> None:
    """launch.json が無ければ launch_record_missing を返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id)
    assert status == 201, created
    (world.state_root / "workspaces" / workspace_id / "launch.json").unlink()
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert body["warnings"] == ["launch_record_missing"]


def test_normal_when_closed(session_world: SessionWorld) -> None:
    """クローズしたワークスペースで closed を真で返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(workspace_id, status="stopped", pane=None)
    status, closed = world.api("POST", f"/workspaces/{workspace_id}/close")
    assert status == 200, closed
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert (body["closed"], body["warnings"]) == (True, [])


def _running(world: SessionWorld) -> tuple[str, str]:
    """見回りの間隔を延ばした常駐サーバーで MindStella のセッションを起動し、ワークスペースの ID と MindStella のセッションの ID を返却する。"""
    world.start({WATCH_INTERVAL_ENV: NO_WATCH_SEC})
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id)
    assert status == 201, created
    return workspace_id, str(created["session"])


def _set_responding(world: SessionWorld, workspace_id: str, *, responding: bool) -> None:
    """session.json の、応答の途中かを書き換える。"""
    session = as_dict(world.read_session(workspace_id))
    replace_json(world.session_file(workspace_id), {**session, "responding": responding})


def _shown(entry: dict[str, object], *keys: str) -> dict[str, object]:
    """記録した作業のうち、応答に含めるキーの値を返却する。"""
    return {key: entry[key] for key in keys}


@pytest.mark.parametrize(
    ("responding", "recorded_session", "tasks", "crons"),
    [
        pytest.param(
            False,
            None,
            [_shown(TASK, "id", "name", "started_at")],
            [_shown(cron, "id", "prompt", "schedule", "next_at") for cron in (CRON, UNSCHEDULED_CRON)],
            id="waiting",
        ),
        pytest.param(True, None, [], [], id="responding"),
        pytest.param(False, "S-ffffffffffff", [], [], id="other-session"),
    ],
)
def test_normal_when_background_waiting(
    session_world: SessionWorld,
    recorded_session: str | None,
    tasks: list[dict[str, object]],
    crons: list[dict[str, object]],
    *,
    responding: bool,
) -> None:
    """応答の途中でない間のみ、待っている作業を返却する（正常系）。"""
    # 準備
    world = session_world
    workspace_id, session_id = _running(world)
    record = response_record(
        recorded_session or session_id, STOP, tasks=(TASK,), crons=(CRON, UNSCHEDULED_CRON)
    )
    replace_json(response_file(world.session_file(workspace_id)), record)
    _set_responding(world, workspace_id, responding=responding)
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert (body["status"], body["unidentified"]) == ("running", False)
    assert (body["background_tasks"], body["session_crons"]) == (tasks, crons)


@pytest.mark.parametrize(
    ("responding", "reason", "expected"),
    [
        pytest.param(False, "unidentified", True, id="unidentified"),
        pytest.param(True, "unidentified", False, id="responding"),
        pytest.param(False, "draft", False, id="draft"),
    ],
)
def test_normal_when_unidentified(
    session_world: SessionWorld, reason: str, *, responding: bool, expected: bool
) -> None:
    """止まった理由を特定できない記録があれば、unidentified を真で返却する（正常系）。"""
    # 準備
    world = session_world
    workspace_id, session_id = _running(world)
    record: dict[str, object] = {
        "session": session_id,
        "last_input": {
            "claude_session_id": as_dict(world.read_session(workspace_id))["claude_session_id"],
            "sends": [{"type": "comment", "comment": {"id": "TH-1-1"}}],
            "newlines": 0,
            "delivered": True,
            "prompt_id": "p1",
        },
        "last_interrupt": None,
        "notifications": [{"reason": reason}],
    }
    replace_json(world.session_file(workspace_id).with_name("input-watch.json"), record)
    _set_responding(world, workspace_id, responding=responding)
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert (body["status"], body["unidentified"]) == ("running", expected)


# 今の作業を始めた日時と、コンテキストの上限
WORK_STARTED_AT = "2026-12-31T05:22:00+00:00"
CONTEXT: dict[str, object] = {"model": "claude-opus-5-6", "max_tokens": 1_000_000}

# 動作中のセッションが無い場合の情報
NO_INFO: dict[str, object] = {"context": None, "model": None, "current_work": None, "tmux": None}


def _set_status(status: str, *, responding: bool = False) -> Callable[[ActivityPane], None]:
    """session.json の状態と、応答の途中かを書き換える関数を返却する。"""

    def _arrange(pane: ActivityPane) -> None:
        """書き換える。"""
        pane.update_session(status=status, responding=responding)

    return _arrange


def _remove_session(pane: ActivityPane) -> None:
    """セッションの無いワークスペースにする。"""
    pane.session_file.unlink()


def _ask_question(pane: ActivityPane) -> None:
    """応答の途中で、質問の選択の画面を出し、見回りが記録するまで待つ。"""
    pane.update_session(responding=True)
    pane.claude.show(QUESTION_VIEW)
    wait_until(lambda: pane.info()["activity"] == "idle")


def _wait_task(pane: ActivityPane) -> None:
    """バックグラウンドタスクの完了を待っている状態にする。"""
    pane.write_response(response_record("", STOP, tasks=(TASK,)))


def _wait_cron(pane: ActivityPane) -> None:
    """予約の実行を待っている状態にする。"""
    pane.write_response(response_record("", STOP, crons=(CRON,)))


def _keep(_pane: ActivityPane) -> None:
    """応答を終えたままにする。"""


@pytest.mark.parametrize(
    ("arrange", "expected"),
    [
        pytest.param(_remove_session, "stopped", id="none"),
        pytest.param(_set_status("stopped"), "stopped", id="stopped"),
        pytest.param(_set_status("crashed", responding=True), "stopped", id="crashed"),
        pytest.param(_set_status("stopping"), "stopped", id="stopping"),
        pytest.param(_set_status("restarting", responding=True), "working", id="restarting-responding"),
        pytest.param(_ask_question, "idle", id="choice"),
        pytest.param(_set_status("running", responding=True), "working", id="responding"),
        pytest.param(_wait_task, "background", id="task"),
        pytest.param(_wait_cron, "background", id="cron"),
        pytest.param(_keep, "idle", id="idle"),
    ],
)
def test_normal_when_activity_derived(
    session_world: SessionWorld, arrange: Callable[[ActivityPane], None], expected: str
) -> None:
    """記録の組み合わせごとに、4 つの状態のどれかを返却する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world)
    # 実行
    arrange(pane)
    # 検証
    assert pane.info()["activity"] == expected


def test_normal_when_input_confirmed(
    session_world: SessionWorld,
    make_comment: MakeComment,
    write_comments: WriteComments,
    open_events: Callable[[str], EventStream],
) -> None:
    """応答の始まりのフックが届く前から、作業中を返却する（正常系）。"""
    # 準備（貼り付けを受けても、応答の始まりのフックを叩かない）
    start_activity_server(session_world)
    pane = start_activity_pane(session_world, view=replace(IDLE_VIEW, answer="swallow"))
    comment = make_comment("C-1", body="本文")
    del comment["target"]
    write_comments(session_world.folder(), comment)
    stream = open_events(f"http://127.0.0.1:{session_world.port}/w/{pane.workspace_id}/")
    stream.collect(NOTIFIED_SEC)
    # 実行
    status, body = session_world.api("POST", f"/w/{pane.workspace_id}/api/comments/send", {"ids": ["C-1"]})
    # 検証
    assert status == 201, body
    assert pane.info()["activity"] == "working"
    assert "session" in [name for name, _data in stream.collect(NOTIFIED_SEC)]


def _default_socket(world: SessionWorld) -> Path:
    """テストの tmux の既定のソケット。"""
    return world.tmux_tmpdir / f"tmux-{os.getuid()}" / "default"


def _linked_socket(world: SessionWorld) -> Path:
    """既定のソケットを、別のパスで指すシンボリックリンク。"""
    path = world.tmux_tmpdir / "other"
    path.symlink_to(_default_socket(world))
    return path


@pytest.mark.parametrize(
    ("socket", "has_option"),
    [pytest.param(_default_socket, False, id="default"), pytest.param(_linked_socket, True, id="other")],
)
def test_normal_when_session_info_available(
    session_world: SessionWorld, socket: Callable[[SessionWorld], Path], *, has_option: bool
) -> None:
    """モデルとコンテキスト・今の作業・tmux のコマンドを返却する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world)
    path = socket(session_world)
    pane.update_session(responding=True, balancer_account="A", socket=str(path))
    pane.write_response(response_record("", None, work_started_at=WORK_STARTED_AT, context=CONTEXT))
    pane.claude.append_transcript(assistant_row(420_000, model="claude-opus-5-6[1m]", text="会話の本文"))
    pane.claude.append_transcript(assistant_row(99, model="claude-haiku-5-5", text="会話の本文", isSidechain=True))
    pane.claude.append_transcript({"type": "user", "message": {"role": "user", "content": "会話の本文"}})
    # 実行
    body = pane.info()
    # 検証
    option = f" -S '{path}'" if has_option else ""
    assert {key: body[key] for key in ("activity", "balancer_account", *NO_INFO)} == {
        "activity": "working",
        "balancer_account": "A",
        "context": {"used_tokens": 420_000, "max_tokens": 1_000_000, "used_percentage": 42},
        "model": {"name": "claude-opus-5-6[1m]", "effort": "high"},
        "current_work": {"started_at": WORK_STARTED_AT},
        "tmux": {
            "session": pane.workspace_id,
            "attach_command": f"tmux{option} attach-session -t '={pane.workspace_id}'",
        },
    }
    text = json.dumps(body, ensure_ascii=False)
    assert "会話の本文" not in text
    assert str(pane.claude.transcript()) not in text


# 全ての値を取得できる場合の情報
FULL_INFO: dict[str, object] = {
    "context": {"used_tokens": 420_000, "max_tokens": 1_000_000, "used_percentage": 42},
    "model": {"name": "claude-opus-5-6", "effort": "high"},
    "current_work": {"started_at": WORK_STARTED_AT},
}
NO_LIMIT: dict[str, object] = {"used_tokens": 420_000, "max_tokens": None, "used_percentage": None}


@pytest.mark.parametrize(
    ("rows", "record", "missing"),
    [
        pytest.param(None, {}, {"context": None, "model": None}, id="no-transcript"),
        pytest.param([{"type": "user"}], {}, {"context": None, "model": None}, id="no-reply"),
        pytest.param([assistant_row(420_000)], {"context": None}, {"context": NO_LIMIT}, id="no-limit"),
        pytest.param(
            [assistant_row(420_000, model="claude-haiku-5-5")],
            {},
            {"context": NO_LIMIT, "model": {"name": "claude-haiku-5-5", "effort": "high"}},
            id="model-changed",
        ),
        pytest.param(
            [assistant_row(420_000, effort=None)],
            {},
            {"model": {"name": "claude-opus-5-6", "effort": None}},
            id="no-effort",
        ),
        pytest.param([assistant_row(420_000)], {"current_work": None}, {"current_work": {"started_at": None}}, id="no-work"),
    ],
)
def test_normal_when_info_missing(
    session_world: SessionWorld,
    rows: list[dict[str, object]] | None,
    record: dict[str, object],
    missing: dict[str, object],
) -> None:
    """取得できない値のみを null で返却する（正常系）。"""
    # 準備
    start_activity_server(session_world)
    pane = start_activity_pane(session_world)
    pane.update_session(responding=True)
    pane.write_response({**response_record("", None, work_started_at=WORK_STARTED_AT, context=CONTEXT), **record})
    pane.claude.transcript().unlink(missing_ok=True)
    for row in rows or []:
        pane.claude.append_transcript(row)
    # 実行
    body = pane.info()
    # 検証
    assert {key: body[key] for key in FULL_INFO} == {**FULL_INFO, **missing}


@pytest.mark.parametrize(
    "arrange",
    [
        pytest.param(_set_status("stopped"), id="stopped"),
        pytest.param(_set_status("stopping"), id="stopping"),
        pytest.param(_set_status("restarting"), id="restarting"),
        pytest.param(_remove_session, id="none"),
    ],
)
def test_normal_when_no_live_session(
    session_world: SessionWorld, arrange: Callable[[ActivityPane], None]
) -> None:
    """動作中のセッションが無ければ、前のセッションの値を返却しない（正常系）。"""
    # 準備（ペインと会話の記録は残る）
    start_activity_server(session_world)
    pane = start_activity_pane(session_world)
    pane.write_response(response_record("", STOP, work_started_at=WORK_STARTED_AT, context=CONTEXT))
    pane.claude.append_transcript(assistant_row(420_000))
    # 実行
    arrange(pane)
    body = pane.info()
    # 検証
    assert {key: body[key] for key in ("activity", *NO_INFO)} == {"activity": "stopped", **NO_INFO}


def test_normal_when_source_unreachable(session_world: SessionWorld) -> None:
    """project-index へつながらなければ closed を偽にして source_unreachable を返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    status, created = world.create_session(workspace_id)
    assert status == 201, created
    world.pi.settings_get_status = 500
    # 実行
    status, body = world.api("GET", _session_path(workspace_id))
    # 検証
    assert status == 200, body
    assert (body["closed"], body["warnings"]) == (False, ["source_unreachable"])


def test_error_when_host_rejected(session_world: SessionWorld) -> None:
    """受けないホストの要求を断る（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    # 実行
    status, _body = world.api("GET", _session_path(workspace_id), host=f"{REJECTED_HOST}:{world.port}")
    # 検証
    assert status == 403
