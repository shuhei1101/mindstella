"""MindStella のセッションの再起動（POST /workspaces/{id}/sessions/{session}/restart）の結合テスト。"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import TYPE_CHECKING, cast

import pytest

from json_values import as_dict, as_dicts, as_list, as_str
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, write_original
from session_fixtures import FIRST_INPUT, FakeBalancerApi, SessionWorld, wait_until

from .response_helpers import first_message_record, read_first_message, write_first_message
from .test_work_done_notify import FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# 再起動が終わるまで待つ秒数
RESTARTED_WAIT_SEC = 30.0

# 状態に書き込む MindStella のセッションの ID（落ちていることにする）
CRASHED_SESSION_ID = "S-0123456789ab"

# SessionEnd の後にプロセスが残る秒数
LATE_SEC = 3

# 状態に書き込む Claude Code の session_id
RECORDED_CLAUDE_SESSION_ID = "c-recorded"

# Webhook の設定のファイルの場所を受ける環境変数
WEBHOOK_FILE_ENV = "MINDSTELLA_DISCORD_WEBHOOK_FILE"

# 見回る間隔を上書きする環境変数とテストの値（秒）
USAGE_WATCH_INTERVAL_ENV = "MINDSTELLA_USAGE_WATCH_INTERVAL"
USAGE_WATCH_INTERVAL_SEC = 1

# 応答の始まりが届く前に見回らせる間隔（秒）
SHORT_USAGE_WATCH_INTERVAL_SEC = 0.5

# 停止の通知の本文の止まった理由の文言
USAGE_THRESHOLD_TEXT = "利用枠の残りが少ないため切り替え"
RATE_LIMITED_TEXT = "（利用上限）"


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _transcript(config_dir: Path, folder: Path, claude_session_id: str) -> Path:
    """Claude Code と同じ名前の作り方で、会話の記録のファイルを作る。"""
    name = re.sub(
        r"[^A-Za-z0-9]",
        "-",
        "".join("--" if ord(char) > 0xFFFF else char for char in str(folder.resolve())),
    )
    path = config_dir / "projects" / name / f"{claude_session_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}\n", encoding="utf-8")
    return path


def _restart(
    world: SessionWorld, workspace_id: str, session_id: str, body: dict[str, object] | None = None
) -> tuple[int, dict[str, object]]:
    """再起動の API を呼ぶ。body があれば本文に入れる。"""
    path = f"/workspaces/{workspace_id}/sessions/{session_id}/restart"
    if body is None:
        return world.api("POST", path)
    return world.api("POST", path, body)


def _session(world: SessionWorld, workspace_id: str) -> dict[str, object]:
    """session.json を読み込む（無ければテストを止める）。"""
    session = world.read_session(workspace_id)
    assert session is not None
    return session


def _running(world: SessionWorld, config_dir: Path | None = None) -> tuple[str, str, str]:
    """MindStella のセッションを起動し、ワークスペースの ID・MindStella のセッションの ID・Claude Code の session_id を返却する。

    config_dir があれば、そのアカウントを指定して起動する。
    """
    workspace_id = str(world.create_workspace()["id"])
    body_args = {} if config_dir is None else {"claude_config_dir": str(config_dir)}
    status, body = world.create_session(workspace_id, **body_args)
    assert status == 201, body
    claude_session_id = str(_session(world, workspace_id)["claude_session_id"])
    return workspace_id, str(body["session"]), claude_session_id


def _crashed(world: SessionWorld, config_dir: Path, **values: object) -> str:
    """ワークスペースを作り、落ちた MindStella のセッションの状態を書き込んで、ワークスペースの ID を返却する。"""
    workspace_id = str(world.create_workspace()["id"])
    world.write_session(
        workspace_id,
        session=CRASHED_SESSION_ID,
        status="crashed",
        claude_session_id=RECORDED_CLAUDE_SESSION_ID,
        claude_config_dir=str(config_dir),
        **values,
    )
    return workspace_id


def _webhook_env(world: SessionWorld, webhook: FakeWebhook) -> dict[str, str]:
    """Webhook の URL を記載した設定のファイルを作り、常駐サーバーに引き渡す環境変数を返却する。"""
    path = world.root / "webhook.ini"
    path.write_text(f"{webhook.url}\n", encoding="utf-8")
    return {WEBHOOK_FILE_ENV: str(path)}


def _contents(webhook: FakeWebhook) -> list[str]:
    """Webhook が受けた本文の content。"""
    return [str(as_dict(request["body"])["content"]) for request in webhook.requests]


def test_normal(session_world: SessionWorld) -> None:
    """起動中の MindStella のセッションを止め、前の会話を引き継いで同じ ID のまま再起動する（正常系）。"""
    # 準備
    world = session_world
    config_dir = world.root / "account"
    # アカウントを指定せずに起動する（Claude Code の設定のフォルダは常駐サーバーから受け継ぐ）
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    workspace_id, session_id, first_claude = _running(world)
    _transcript(config_dir, world.folder(), first_claude)
    session_file = world.session_file(workspace_id)
    write_first_message(session_file, first_message_record(session_id, "interrupted", "p1"))
    # 実行
    status, body = _restart(world, workspace_id, session_id)
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != first_claude
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert (status, body["session"], body["status"]) == (202, session_id, "restarting"), body
    second = world.balancer_calls()[1]
    assert second[second.index("--") + 1 :][-2:] == ["--resume", first_claude]
    assert "--account" not in second
    assert as_dict(session)["session"] == session_id
    assert read_first_message(session_file)["status"] != "interrupted"


def test_normal_when_responding(session_world: SessionWorld) -> None:
    """応答の終了を待ってから止め、待つ間の一覧は restarting を返却する（正常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("responding:2")
    world.start()
    workspace_id, session_id, _claude = _running(world, world.root / "account")
    wait_until(lambda: _session(world, workspace_id).get("responding"))
    # 実行
    status, _body = _restart(world, workspace_id, session_id)
    listed_status, listed = world.api("GET", f"/workspaces/{workspace_id}/sessions")
    stopped, exited = world.wait_exit_after_stop()
    # 検証
    assert status == 202
    assert (listed_status, as_dicts(listed["sessions"])[0]["status"]) == (200, "restarting"), listed
    assert stopped is not None
    assert exited > stopped


def test_normal_when_transcript_missing(session_world: SessionWorld) -> None:
    """会話の記録のファイルが無ければ --resume を付けずに起動する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _crashed(world, world.root / "account")
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    wait_until(
        lambda: _session(world, workspace_id)["status"] == "running", timeout=RESTARTED_WAIT_SEC
    )
    # 検証
    assert status == 202
    calls = world.balancer_calls()
    assert len(calls) == 1
    assert "--resume" not in calls[0]


def test_error_when_plugin_dir_missing(session_world: SessionWorld) -> None:
    """記録したプラグインのフォルダが無ければ起動せず、last_error に記録する（異常系）。"""
    # 準備
    world = session_world
    world.start()
    plugin = world.root / "plugin"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    workspace_id = str(world.create_workspace(plugin_dirs=[str(plugin)])["id"])
    world.write_session(workspace_id, session=CRASHED_SESSION_ID, status="crashed")
    (plugin / ".claude-plugin" / "plugin.json").unlink()
    (plugin / ".claude-plugin").rmdir()
    plugin.rmdir()
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "crashed"
            and current["last_error"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    listed_status, listed = world.api("GET", f"/workspaces/{workspace_id}/sessions")
    # 検証
    assert status == 202
    assert world.balancer_calls() == []
    assert as_str(as_dict(session)["last_error"]).startswith("launch_options:")
    assert str(plugin) in as_str(as_dict(session)["last_error"])
    assert (listed_status, as_dicts(listed["sessions"])[0]["last_error"]) == (200, as_dict(session)["last_error"])


def test_error_when_no_account(session_world: SessionWorld) -> None:
    """exec が 125 で終わればペインを閉じ、last_error に記録する（異常系）。"""
    # 準備
    world = session_world
    world.set_balancer_exit(125)
    world.start()
    workspace_id = _crashed(world, world.root / "account")
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "crashed"
            and current["last_error"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    assert as_str(as_dict(session)["last_error"]).startswith("account:")
    assert "借りられるアカウントがありません" in as_str(as_dict(session)["last_error"])
    assert workspace_id not in world.sessions()


def test_error_when_closed(session_world: SessionWorld) -> None:
    """クローズ済みなら 409 を返却し、状態を変えない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = str(world.create_workspace()["id"])
    close_status, close_body = world.api("POST", f"/workspaces/{workspace_id}/close")
    assert close_status == 200, close_body
    before = world.write_session(workspace_id, session=CRASHED_SESSION_ID, status="stopped")
    # 実行
    status, body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    # 検証
    assert (status, body.get("stage")) == (409, "closed"), body
    assert world.read_session(workspace_id) == before


def test_normal_when_usage_over_threshold(
    session_world: SessionWorld, balancer_api: FakeBalancerApi, webhook: FakeWebhook
) -> None:
    """応答の終了を待って止め、usage_threshold で通知してから前の会話を引き継いで再起動する（正常系）。"""
    # 準備（応答の途中で、再起動した後はしきい値の下のアカウント B を借りる）
    world = session_world
    config_dir = world.root / "account"
    world.set_claude_mode("responding:2")
    world.set_balancer_accounts("A", "B")
    balancer_api.accounts = [
        {"account": "A", "unavailableReason": "five_hour_over_threshold", "lease": {"available": False}},
        {"account": "B", "unavailableReason": None, "lease": {"available": True}},
    ]
    world.write_home_settings(f"claude_balancer:\n  url: {balancer_api.url}\n")
    world.start(
        {
            "CLAUDE_CONFIG_DIR": str(config_dir),
            USAGE_WATCH_INTERVAL_ENV: str(USAGE_WATCH_INTERVAL_SEC),
            **_webhook_env(world, webhook),
        }
    )
    workspace_id, _session_id, first_claude = _running(world)
    _transcript(config_dir, world.folder(), first_claude)
    # 実行（見回りが契機 usage_threshold で再起動する）
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["balancer_account"] == "B"
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    stopped, exited = world.wait_exit_after_stop()
    assert stopped is not None
    assert exited > stopped
    contents = _contents(webhook)
    assert len([content for content in contents if USAGE_THRESHOLD_TEXT in content]) == 1, contents
    second = world.balancer_calls()[1]
    assert "--resume" in second
    assert "--account" not in second


def test_normal_when_background_waiting_after_response(
    session_world: SessionWorld, balancer_api: FakeBalancerApi, webhook: FakeWebhook
) -> None:
    """応答の終わりを待つ間に待っている作業ができれば、再起動を取りやめる（正常系）。"""
    # 準備（応答の途中で、バックグラウンドタスク 1 件を残して応答を終える）
    world = session_world
    world.set_claude_mode("responding_background:4")
    world.set_balancer_accounts("A", "B")
    balancer_api.accounts = [
        {"account": "A", "unavailableReason": "five_hour_over_threshold", "lease": {"available": False}},
        {"account": "B", "unavailableReason": None, "lease": {"available": True}},
    ]
    world.write_home_settings(f"claude_balancer:\n  url: {balancer_api.url}\n")
    server = world.start(
        {USAGE_WATCH_INTERVAL_ENV: str(USAGE_WATCH_INTERVAL_SEC), **_webhook_env(world, webhook)}
    )
    workspace_id, _session_id, _claude = _running(world)
    # 実行（見回りが契機 usage_threshold で再起動を始め、応答の終わりを待つ）
    wait_until(lambda: _session(world, workspace_id)["status"] == "restarting")
    wait_until(lambda: "mindstella.session.restart_skipped" in server.stderr_text())
    time.sleep(USAGE_WATCH_INTERVAL_SEC * 3)
    # 検証
    assert world.noted("stop") != {}
    assert world.noted("exit") == {}
    assert len(world.balancer_calls()) == 1
    session = _session(world, workspace_id)
    assert (session["status"], session["restart_reason"]) == ("running", None)
    assert webhook.requests == []


def test_normal_when_usage_over_threshold_before_response(
    session_world: SessionWorld, balancer_api: FakeBalancerApi
) -> None:
    """入力を確定してから応答の始まりが届くまでの間も、応答の終わりを待って止める（正常系）。"""
    # 準備（最初の入力から 3 秒後に応答を始め、その 1 秒後に終える。再起動した後はしきい値の下のアカウント B を借りる）
    world = session_world
    world.set_claude_mode("responding_late:3:1")
    world.set_balancer_accounts("A", "B")
    balancer_api.accounts = [
        {"account": "A", "unavailableReason": "five_hour_over_threshold", "lease": {"available": False}},
        {"account": "B", "unavailableReason": None, "lease": {"available": True}},
    ]
    world.write_home_settings(f"claude_balancer:\n  url: {balancer_api.url}\n")
    world.start({USAGE_WATCH_INTERVAL_ENV: str(SHORT_USAGE_WATCH_INTERVAL_SEC)})
    # 実行（見回りが、応答の始まりが届く前に、契機 usage_threshold で再起動する）
    workspace_id, _session_id, _claude = _running(world)
    during = wait_until(
        lambda: (current := _session(world, workspace_id))["status"] == "restarting" and current
    )
    stopped, exited = world.wait_exit_after_stop()
    # 検証
    assert as_dict(during)["responding"] is False
    assert stopped is not None
    assert exited > stopped


def test_normal_with_specified_account(session_world: SessionWorld) -> None:
    """specified_account があれば、そのアカウントを --account で借りて再起動する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    config_dir = world.root / "account-a"
    workspace_id, session_id, _claude = _running(world, config_dir)
    # 実行
    status, _body = _restart(world, workspace_id, session_id)
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    second = world.balancer_calls()[1]
    assert second[second.index("--account") + 1] == str(config_dir)
    assert as_dict(session)["specified_account"] == str(config_dir)


def test_normal_when_specified_account_unavailable(session_world: SessionWorld) -> None:
    """--account 付きの exec が 125 で終われば、指定を解除して --account を付けずに 1 回だけ再起動する（正常系）。"""
    # 準備
    world = session_world
    world.set_balancer_account_exit(125)
    world.start()
    config_dir = world.root / "account-a"
    workspace_id = _crashed(world, config_dir, specified_account=str(config_dir))
    world.write_account(workspace_id, str(config_dir))
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    calls = world.balancer_calls()
    assert len(calls) == 2, calls
    assert "--account" in calls[0]
    assert "--account" not in calls[1]
    assert as_dict(session)["specified_account"] is None


def test_error_when_rate_limited_with_release_off(
    session_world: SessionWorld, webhook: FakeWebhook
) -> None:
    """release_on_limit が偽で利用上限の契機なら、止めて通知し、再起動せずに crashed にする（異常系）。"""
    # 準備
    world = session_world
    world.write_home_settings("account:\n  release_on_limit: false\n")
    world.start(_webhook_env(world, webhook))
    config_dir = world.root / "account-a"
    workspace_id, session_id, claude_session_id = _running(world, config_dir)
    # 実行（Claude Code が利用上限のエラーで応答を終える）
    status, _body = world.api(
        "POST",
        f"/_admin/sessions/{session_id}/events",
        {"event": "stop_failure", "claude_session_id": claude_session_id, "error": "rate_limit"},
    )
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "crashed"
            and current["last_error"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    wait_until(lambda: webhook.requests)
    # 検証
    assert status == 200
    assert len(world.balancer_calls()) == 1
    assert as_str(as_dict(session)["last_error"]).startswith("account:")
    contents = _contents(webhook)
    assert len([content for content in contents if RATE_LIMITED_TEXT in content]) == 1, contents
    assert workspace_id not in world.sessions()


def _account_folder(world: SessionWorld, name: str) -> Path:
    """端末にあるアカウントの設定のフォルダを作る。"""
    folder = world.root / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def test_normal_when_account_switched(session_world: SessionWorld) -> None:
    """account と resume: false を受け、指定を書き換えてそのアカウントを --account で借り、--resume を付けずに再起動する（正常系）。"""
    # 準備
    world = session_world
    config_dir = world.root / "account"
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    workspace_id, session_id, first_claude = _running(world)
    _transcript(config_dir, world.folder(), first_claude)
    account_b = _account_folder(world, "account-b")
    # 実行
    status, body = _restart(
        world, workspace_id, session_id, {"account": str(account_b), "resume": False}
    )
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != first_claude
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202, body
    second = world.balancer_calls()[1]
    assert second[second.index("--account") + 1] == str(account_b)
    assert "--resume" not in second
    assert as_dict(session)["specified_account"] == str(account_b)
    assert world.read_account(workspace_id) == str(account_b)


def test_normal_when_account_switched_with_resume(session_world: SessionWorld) -> None:
    """account と resume: true を受け、切り替えたアカウントで前の会話を引き継ぎ、以後の再起動もそのアカウントで借りる（正常系）。"""
    # 準備
    world = session_world
    world.start()
    account_a = world.root / "account-a"
    workspace_id, session_id, first_claude = _running(world, account_a)
    account_b = _account_folder(world, "account-b")
    _transcript(account_a, world.folder(), first_claude)
    # 実行
    status, body = _restart(
        world, workspace_id, session_id, {"account": str(account_b), "resume": True}
    )
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != first_claude
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    again_status, again_body = _restart(world, workspace_id, session_id)
    wait_until(lambda: len(world.balancer_calls()) == 3, timeout=RESTARTED_WAIT_SEC)
    # 検証
    assert status == 202, body
    assert again_status == 202, again_body
    second = world.balancer_calls()[1]
    assert second[second.index("--account") + 1] == str(account_b)
    assert second[second.index("--") + 1 :][-2:] == ["--resume", first_claude]
    third = world.balancer_calls()[2]
    assert third[third.index("--account") + 1] == str(account_b)


def test_error_when_account_missing(session_world: SessionWorld) -> None:
    """account のフォルダが無ければ再起動せず、指定も変えない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    account_a = world.root / "account-a"
    workspace_id, session_id, _claude = _running(world, account_a)
    # 実行
    status, body = _restart(
        world, workspace_id, session_id, {"account": str(world.root / "missing")}
    )
    # 検証
    assert (status, body.get("stage")) == (422, "account"), body
    assert len(world.balancer_calls()) == 1
    assert world.noted("exit") == {}
    session = _session(world, workspace_id)
    assert (session["status"], session["specified_account"]) == ("running", str(account_a))
    assert world.read_account(workspace_id) == str(account_a)


def test_error_when_switch_account_unavailable(session_world: SessionWorld) -> None:
    """切り替え先を借りられなければ、指定を切り替えの前に戻して前の指定で 1 回だけ再起動し、last_error に残す（異常系）。"""
    # 準備
    world = session_world
    world.start()
    account_a = world.root / "account-a"
    workspace_id, session_id, _claude = _running(world, account_a)
    account_b = _account_folder(world, "account-b")
    world.set_balancer_account_exit(125, account_b)
    # 実行
    status, body = _restart(world, workspace_id, session_id, {"account": str(account_b)})
    wait_until(lambda: len(world.balancer_calls()) == 3, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["last_error"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    listed_status, listed = world.api("GET", f"/workspaces/{workspace_id}/sessions")
    # 検証
    assert status == 202, body
    calls = world.balancer_calls()
    assert calls[1][calls[1].index("--account") + 1] == str(account_b)
    assert calls[2][calls[2].index("--account") + 1] == str(account_a)
    assert as_dict(session)["specified_account"] == str(account_a)
    assert world.read_account(workspace_id) == str(account_a)
    last_error = as_str(as_dicts(listed["sessions"])[0]["last_error"])
    assert listed_status == 200
    assert last_error.startswith("account_switch:")
    assert str(account_b) in last_error
    assert "借りられるアカウントがありません" in last_error


def test_normal_when_no_balancer(session_world: SessionWorld) -> None:
    """claude-balancer が無い端末では、起動の前に ~/.claude.json へ信頼と取り込みの承認を書き込んでから再起動する（正常系）。"""
    # 準備
    world = session_world
    world.remove_balancer()
    home = world.root / "home"
    home.mkdir()
    before = {
        "numStartups": 3,
        "projects": {"/other": {"hasTrustDialogAccepted": False, "allowedTools": ["Bash"]}},
    }
    (home / ".claude.json").write_text(json.dumps(before), encoding="utf-8")
    world.start({"HOME": str(home)})
    workspace_id = _crashed(world, world.root / "account")
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    wait_until(
        lambda: _session(world, workspace_id)["status"] == "running", timeout=RESTARTED_WAIT_SEC
    )
    # 検証
    assert status == 202
    after = as_dict(cast("object", json.loads((home / ".claude.json").read_text(encoding="utf-8"))))
    row = as_dict(as_dict(after["projects"]).pop(str(world.folder().resolve())))
    assert all(
        row[key] is True
        for key in (
            "hasTrustDialogAccepted",
            "hasClaudeMdExternalIncludesApproved",
            "hasClaudeMdExternalIncludesWarningShown",
        )
    )
    assert after == before


def test_error_when_claude_json_missing(session_world: SessionWorld) -> None:
    """起動するアカウントに .claude.json が無ければ、起動せずに crashed にする（異常系）。"""
    # 準備
    world = session_world
    world.remove_balancer()
    home = world.root / "home"
    home.mkdir()
    world.start({"HOME": str(home)})
    workspace_id = _crashed(world, world.root / "account")
    # 実行
    status, _body = _restart(world, workspace_id, CRASHED_SESSION_ID)
    listed = wait_until(
        lambda: (
            (result := world.api("GET", f"/workspaces/{workspace_id}/sessions"))[1]["sessions"]
            and as_str(as_dicts(result[1]["sessions"])[0].get("last_error") or "").startswith("trust:")
            and result[1]
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    entry = as_dict(as_list(as_dict(listed)["sessions"])[0])
    assert entry["status"] == "crashed"
    assert str(home / ".claude.json") in as_str(entry["last_error"])
    assert "`claude` を起動して" in as_str(entry["last_error"])
    assert world.claude_records() == []
    assert not (home / ".claude.json").exists()


def _with_system_prompt(world: SessionWorld, prompt: Path) -> tuple[str, str, str]:
    """追加のシステムプロンプトを記録したワークスペースで MindStella のセッションを起動し、_running と同じ 3 つの ID を返却する。"""
    workspace_id = str(world.create_workspace(system_prompt_files=[str(prompt)])["id"])
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    claude_session_id = str(_session(world, workspace_id)["claude_session_id"])
    return workspace_id, str(body["session"]), claude_session_id


def _system_prompt_path(world: SessionWorld, workspace_id: str) -> Path:
    """状態のフォルダの重ねたシステムプロンプトのパス。"""
    return world.state_root / "workspaces" / workspace_id / "system-prompt.md"


def test_normal_when_new_conversation(session_world: SessionWorld) -> None:
    """account を省いて resume: false を受けると、アカウントを変えずに --resume を付けずに同じ ID のまま再起動する（正常系）。"""
    # 準備
    world = session_world
    config_dir = world.root / "account"
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    workspace_id, session_id, first_claude = _running(world)
    _transcript(config_dir, world.folder(), first_claude)
    # 実行
    status, body = _restart(world, workspace_id, session_id, {"resume": False})
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != first_claude
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert (status, body["session"]) == (202, session_id), body
    second = world.balancer_calls()[1]
    assert "--resume" not in second
    assert "--account" not in second
    assert as_dict(session)["session"] == session_id


def test_normal_when_system_prompt_changed(session_world: SessionWorld) -> None:
    """追加のシステムプロンプトのファイルを書き換えて再起動すると、重ね直した文で起動して前の会話を引き継がず、重ね直した文のハッシュを記録する（正常系）。"""
    # 準備
    world = session_world
    config_dir = world.root / "account"
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    prompt = world.root / "prompt.md"
    prompt.write_text("前の決まり", encoding="utf-8")
    workspace_id, session_id, first_claude = _with_system_prompt(world, prompt)
    _transcript(config_dir, world.folder(), first_claude)
    before_hash = _session(world, workspace_id)["system_prompt_hash"]
    prompt.write_text("書き換えた決まり", encoding="utf-8")
    # 実行
    status, _body = _restart(world, workspace_id, session_id)
    wait_until(lambda: len(world.balancer_calls()) == 2, timeout=RESTARTED_WAIT_SEC)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != first_claude
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    assert "--resume" not in world.balancer_calls()[1]
    path = _system_prompt_path(world, workspace_id)
    assert path.read_text(encoding="utf-8").endswith("\n\n書き換えた決まり")
    assert as_dict(session)["system_prompt_hash"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert as_dict(session)["system_prompt_hash"] != before_hash


def test_error_when_system_prompt_unreadable(session_world: SessionWorld) -> None:
    """追加のシステムプロンプトのファイルが無くなっていれば起動せず、crashed にして last_error に記録し、ハッシュを変えない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    prompt = world.root / "prompt.md"
    prompt.write_text("決まり", encoding="utf-8")
    workspace_id, session_id, _first_claude = _with_system_prompt(world, prompt)
    before_hash = _session(world, workspace_id)["system_prompt_hash"]
    prompt.unlink()
    # 実行
    status, _body = _restart(world, workspace_id, session_id)
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "crashed"
            and current["last_error"]
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    # 検証
    assert status == 202
    assert len(world.balancer_calls()) == 1
    last_error = as_str(as_dict(session)["last_error"])
    assert last_error.startswith("system_prompt:")
    assert str(prompt) in last_error
    assert as_dict(session)["system_prompt_hash"] == before_hash


def _restarted(world: SessionWorld, workspace_id: str, previous: str) -> str:
    """Claude Code の session_id が previous から変わって起動中になるまで待ち、新しい session_id を返却する。"""
    session = wait_until(
        lambda: (
            (current := world.read_session(workspace_id))
            and current["status"] == "running"
            and current["claude_session_id"] != previous
            and current
        ),
        timeout=RESTARTED_WAIT_SEC,
    )
    return str(as_dict(session)["claude_session_id"])


def _claude_md_link_of(world: SessionWorld, claude_session_id: str) -> object:
    """Mock の Claude Code が、起動した時点に記録した CLAUDE.md のリンクの向き先を返却する。"""
    links = {f"c-{record['pid']}": record["claude_md_link"] for record in world.claude_records()}
    return links[claude_session_id]


def test_normal_when_workspace_rule_linked(session_world: SessionWorld) -> None:
    """前のセッションを止めた後、起動する前に、CLAUDE.md を原本へのリンクとして配置する（正常系）。"""
    # 準備: 起動した後に原本を配置し、起動時にはリンクを配置させない
    world = session_world
    world.write_home_settings(f"repository:\n  path: {world.root}/repository\n")
    world.start()
    workspace_id, session_id, first_claude = _running(world)
    folder = world.folder()
    (folder / LOCAL_RULE_FILE).write_text("- 決まり\n", encoding="utf-8")
    original = write_original(world.root / "repository")
    # 実行
    status, body = _restart(world, workspace_id, session_id)
    second_claude = _restarted(world, workspace_id, first_claude)
    again_status, again = _restart(world, workspace_id, session_id)
    third_claude = _restarted(world, workspace_id, second_claude)
    # 検証
    assert (status, again_status) == (202, 202), (body, again)
    assert _claude_md_link_of(world, first_claude) is None
    assert _claude_md_link_of(world, second_claude) == str(original)
    assert _claude_md_link_of(world, third_claude) == str(original)
    assert (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8") == "- 決まり\n"


def test_normal_when_workspace_rule_not_linkable(session_world: SessionWorld) -> None:
    """CLAUDE.md が利用者のファイルなら、変更せずに再起動を続け、ログに記録する（正常系）。"""
    # 準備
    world = session_world
    world.write_home_settings(f"repository:\n  path: {world.root}/repository\n")
    server = world.start()
    workspace_id, session_id, first_claude = _running(world)
    claude_md = world.folder() / WORKSPACE_RULE_FILE
    claude_md.write_text("# 家計簿アプリ\n", encoding="utf-8")
    original = write_original(world.root / "repository")
    # 実行
    status, body = _restart(world, workspace_id, session_id)
    _restarted(world, workspace_id, first_claude)
    # 検証
    assert status == 202, body
    session = _session(world, workspace_id)
    assert (session["status"], session["last_error"]) == ("running", None)
    assert not claude_md.is_symlink()
    assert claude_md.read_text(encoding="utf-8") == "# 家計簿アプリ\n"
    expected = f"original={original} reason=user_file"
    wait_until(
        lambda: [
            line
            for line in server.stderr_text().splitlines()
            if "mindstella.workspace.workspace_rule_link_skipped" in line and expected in line
        ]
    )


def test_normal_when_restarted_concurrently(session_world: SessionWorld) -> None:
    """5 件のセッションを同時に再起動しても、それぞれの Claude Code が自身への入力のみを受ける（正常系）。"""
    # 準備
    world = session_world
    world.start({"CLAUDE_CONFIG_DIR": str(world.root / "account")})
    ids = [str(world.create_workspace(name)["id"]) for name in ("w1", "w2", "w3", "w4", "w5")]
    sessions = [str(world.create_session(workspace_id)[1]["session"]) for workspace_id in ids]
    # 実行
    results = world.request_together(
        *[
            ("POST", f"/workspaces/{workspace_id}/sessions/{session}/restart")
            for workspace_id, session in zip(ids, sessions, strict=True)
        ]
    )
    # 検証
    assert [(status, body["status"]) for status, body in results] == [(202, "restarting")] * 5
    wait_until(
        lambda: all(len(started) == 2 and started[1] for started in map(world.inputs_of, ids)),
        timeout=RESTARTED_WAIT_SEC,
    )
    wait_until(
        lambda: [_session(world, workspace_id)["status"] for workspace_id in ids] == ["running"] * 5,
        timeout=RESTARTED_WAIT_SEC,
    )
    assert [_session(world, workspace_id)["session"] for workspace_id in ids] == sessions
    # 作成の際の最初の入力の後は、再起動の前が /exit のみ、再起動の後が最初の入力のみ
    assert [world.inputs_of(workspace_id) for workspace_id in ids] == [[[FIRST_INPUT, "/exit"], [FIRST_INPUT]]] * 5
    assert world.paste_buffers() == []


def test_error_when_stopping(session_world: SessionWorld) -> None:
    """SessionEnd が届いた後でも、停止の処理が終わるまで 409 を返却し、アカウントの指定を変えない（異常系）。"""
    # 準備
    world = session_world
    account_a, account_b = _account_folder(world, "a"), _account_folder(world, "b")
    world.set_claude_mode(f"exit_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id, _claude = _running(world, account_a)
    # 実行
    world.stop_until_ended(workspace_id, session_id)
    status, body = _restart(world, workspace_id, session_id, {"account": str(account_b)})
    wait_until(lambda: _session(world, workspace_id)["status"] != "stopping")
    # 検証
    assert (status, body["stage"]) == (409, "stopping"), body
    assert world.read_account(workspace_id) == str(account_a)
    session = _session(world, workspace_id)
    assert (session["status"], session["specified_account"]) == ("stopped", str(account_a))
    assert len(world.balancer_calls()) == 1
