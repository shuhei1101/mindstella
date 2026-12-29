"""画面の MindStella のセッションの状態（GET /w/{workspace}/api/session）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from json_values import as_dict

from .response_helpers import CRON, STOP, TASK, replace_json, response_file, response_record

if TYPE_CHECKING:
    from session_fixtures import SessionWorld

    from .fixture_types import MakePost, MakeThread, WriteThreads

# 再起動に失敗したことにする理由
RESTART_ERROR = "account: 空いたアカウントがありません"

# 次の実行予定が分からない予約
UNSCHEDULED_CRON: dict[str, object] = {**CRON, "id": "C2", "next_at": None}

# 見回りが、テストの書き込んだ入力の状況を書き換えないようにする間隔（秒）
WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"
NO_WATCH_SEC = "600"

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
