"""MindStella のセッションの作成（POST /workspaces/{id}/sessions）の結合テスト。"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import cast

import yaml

from claude_pane_fixtures import transcript_folder_name
from json_values import as_dict, as_list, as_str, as_strs
from launch_fixtures import PLUGIN_DIR
from rule_file_helpers import LOCAL_RULE_FILE, WORKSPACE_RULE_FILE, write_original
from session_fixtures import FIRST_INPUT, SessionWorld, wait_until

from .response_helpers import read_first_message

# 進め方の文書
FLOW = {"source": "aituber", "doc": "flow-script"}

# 土台のシステムプロンプトのプロンプトファイル
BASE_PROMPT_FILE = PLUGIN_DIR / "content" / "prompts" / "session-system-prompt.yaml"

# 準備を待つ上限（テストで短くする）
READY_TIMEOUT_SEC = 3

# 停止の処理が終わるまで待つ秒数
STOPPED_WAIT_SEC = 10

# SessionEnd の後にプロセスが残る秒数と、再起動で SessionStart を遅らせる秒数
LATE_SEC = 3

# Claude Code の終了を待つ上限（設定できる最小の秒数）
EXIT_TIMEOUT_SEC = 10


# 作業フォルダの信頼と取り込みの承認で true にするキー
TRUST_KEYS = (
    "hasTrustDialogAccepted",
    "hasClaudeMdExternalIncludesApproved",
    "hasClaudeMdExternalIncludesWarningShown",
)


def _write_claude_json(config_dir: Path) -> dict[str, object]:
    """ほかのフォルダの projects の行と最上位のキーを持つ .claude.json を配置し、書いた内容を返却する。"""
    config_dir.mkdir(parents=True, exist_ok=True)
    data: dict[str, object] = {
        "numStartups": 3,
        "projects": {"/other": {"hasTrustDialogAccepted": False, "allowedTools": ["Bash"]}},
    }
    (config_dir / ".claude.json").write_text(json.dumps(data), encoding="utf-8")
    return data


def _assert_trusted(config_dir: Path, folder: Path, before: dict[str, object]) -> None:
    """ワークスペースの行の 3 つのキーが true で、ほかの行と最上位のキーが呼ぶ前と同じことを確かめる。"""
    after = as_dict(cast("object", json.loads((config_dir / ".claude.json").read_text(encoding="utf-8"))))
    projects = as_dict(after.pop("projects"))
    row = as_dict(projects.pop(str(folder.resolve())))
    assert all(row[key] is True for key in TRUST_KEYS)
    expected = dict(before)
    expected_projects = expected.pop("projects")
    assert projects == expected_projects
    assert after == expected


def _workspace(world: SessionWorld, **body: object) -> str:
    """ワークスペースを作り、ID を返却する。"""
    return str(world.create_workspace(name="家計簿", **body)["id"])


def _with_options(world: SessionWorld) -> str:
    """mcp_config・plugin_dirs・flow を記録したワークスペースを作る。"""
    plugin = world.root / "plugins" / "aituber"
    (plugin / ".claude-plugin").mkdir(parents=True)
    (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "aituber"}', encoding="utf-8")
    world.pi.rows["aituber"] = {
        "id": "aituber",
        "config": ["/repo/aituber/project-index.yaml"],
        "scope": {"read": [f"{world.allowed}/**"]},
        "outsideRead": True,
    }
    world.pi.docs["aituber"] = [{"id": "flow-script", "path": "docs/flow/flow-script.yaml"}]
    return _workspace(
        world,
        flow=FLOW,
        mcp_config={"mcpServers": {"aituber": {"command": "aituber-mcp"}}},
        plugin_dirs=[str(plugin)],
    )


def _base_prompt() -> str:
    """土台のシステムプロンプトの本文（変数と条件を持たない 1 つの部品の文）。"""
    data = as_dict(cast("object", yaml.safe_load(BASE_PROMPT_FILE.read_text(encoding="utf-8"))))
    return str(as_dict(as_list(as_dict(as_list(data["parts"])[0])["texts"])[0])["text"])


def _system_prompt_path(world: SessionWorld, workspace_id: str) -> Path:
    """状態のフォルダの重ねたシステムプロンプトのパス。"""
    return world.state_root / "workspaces" / workspace_id / "system-prompt.md"


def _system_prompt_args(record: dict[str, object]) -> list[str]:
    """Mock の Claude Code が受けた引数のうち、--append-system-prompt-file に続く値の並び。"""
    args = [value for value in as_strs(record["args"])]
    return [args[index + 1] for index, value in enumerate(args) if value == "--append-system-prompt-file"]


def _no_session_left(world: SessionWorld, workspace_id: str) -> bool:
    """tmux のセッションと session.json が残っていないか。"""
    return workspace_id not in world.sessions() and world.read_session(workspace_id) is None


def _recorded(world: SessionWorld, workspace_id: str) -> dict[str, object]:
    """session.json を読み込む（無ければテストを止める）。"""
    session = world.read_session(workspace_id)
    assert session is not None
    return session


def _stopped(world: SessionWorld, config_dir: Path) -> tuple[str, dict[str, object]]:
    """起動した MindStella のセッションを止め、会話の記録のファイルを配置して、ワークスペースの ID と停止済みの記録を返却する。"""
    server = world.start({"CLAUDE_CONFIG_DIR": str(config_dir)})
    workspace_id = _workspace(world)
    status, body = world.create_session(workspace_id)
    assert status == 201, body
    assert world.api("DELETE", f"/workspaces/{workspace_id}/sessions/{body['session']}")[0] == 202
    # 停止のスレッドが最後に出す記録を待つ（状態が停止済みになった後も、tmux のセッションを閉じる処理が続くため）
    wait_until(lambda: "mindstella.session.stopped" in server.stderr_text(), timeout=STOPPED_WAIT_SEC)
    session = _recorded(world, workspace_id)
    transcripts = config_dir / "projects" / transcript_folder_name(world.folder())
    transcripts.mkdir(parents=True)
    (transcripts / f"{session['claude_session_id']}.jsonl").write_text("{}\n", encoding="utf-8")
    return workspace_id, session


def test_normal(session_world: SessionWorld) -> None:
    """claude-balancer exec で起動し、フックの登録の後に ID・ペイン・URL を返却する（正常系）。"""
    # 準備
    world = session_world
    # Mock の Claude Code の設定のフォルダと HOME に .claude.json を配置し、書き換えられないことを確かめる
    config_dir = world.root / "account"
    home = world.root / "home"
    _write_claude_json(config_dir)
    _write_claude_json(home)
    claude_jsons = {path: path.read_bytes() for path in (config_dir / ".claude.json", home / ".claude.json")}
    world.start({"CLAUDE_CONFIG_DIR": str(config_dir), "HOME": str(home)})
    workspace_id = _with_options(world)
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert status == 201, body
    assert as_str(body["session"]).startswith("S-")
    assert body["pane"] == f"{workspace_id}:0.0"
    assert world.balancer_calls()[0][:4] == ["exec", "--client", "mindstella", "--"]
    record = world.claude_records()[0]
    for option in ("--mcp-config", "--plugin-dir"):
        assert option in as_list(record["args"])
    # 起動の指示は SessionStart の注入で引き渡し、システムプロンプトは重ねたファイル 1 つだけを指定する
    assert "--append-system-prompt" not in as_list(record["args"])
    assert _system_prompt_args(record) == [str(_system_prompt_path(world, workspace_id))]
    assert as_dict(record["env"])["MINDSTELLA_SESSION"] == body["session"]
    assert as_dict(record["env"])["MINDSTELLA_WORKSPACE"] == workspace_id
    assert as_dict(record["env"])["MINDSTELLA_FLOW"] == "aituber#flow-script"
    # 常駐サーバーは、テストを動かす Python の仮想環境で起動している
    assert as_dict(record["env"])["MINDSTELLA_VENV"] == sys.prefix
    # フックの待ちの上限（終了のフックは、終了を待つ上限 30 秒の 3 分の 2）
    waits = ("MINDSTELLA_HOOK_POST_TIMEOUT", "MINDSTELLA_HOOK_RESUME_TIMEOUT", "MINDSTELLA_HOOK_PROMPT_TIMEOUT")
    assert [as_dict(record["env"])[name] for name in waits] == ["10", "10", "10"]
    assert as_dict(record["env"])["CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS"] == "20000"
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["status"] == "running"
    assert session["claude_session_id"]
    assert session["pane"]
    assert session["pid"] == record["pid"]
    # 起動したアカウントは、Mock の Claude Code が使用する設定のフォルダ（CLAUDE_CONFIG_DIR か ~/.claude）の絶対パス
    expected_account = os.path.abspath(
        os.path.expanduser(as_str(as_dict(record["env"]).get("CLAUDE_CONFIG_DIR", "~/.claude")))
    )
    assert body["account"] == session["claude_config_dir"] == expected_account
    wait_until(lambda: FIRST_INPUT in world.inputs())
    assert read_first_message(world.session_file(workspace_id))["session"] == body["session"]
    assert {path: path.read_bytes() for path in claude_jsons} == claude_jsons


def test_normal_when_no_balancer(session_world: SessionWorld) -> None:
    """claude を直接起動し、claude_config_dir を CLAUDE_CONFIG_DIR に入れる（正常系）。"""
    # 準備
    world = session_world
    world.remove_balancer()
    world.start()
    workspace_id = _workspace(world)
    config_dir = str(world.root / "claude-sub1")
    before = _write_claude_json(Path(config_dir))
    # 実行
    status, body = world.create_session(workspace_id, claude_config_dir=config_dir)
    # 検証
    assert status == 201, body
    assert as_dict(world.claude_records()[0]["env"])["CLAUDE_CONFIG_DIR"] == config_dir
    assert body["account"] == config_dir
    _assert_trusted(Path(config_dir), world.folder(), before)


def test_normal_when_account_specified(session_world: SessionWorld) -> None:
    """claude_config_dir を claude-balancer exec の --account に引き渡して起動し、そのアカウントを返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _workspace(world)
    config_dir = str(world.root / "claude-sub2")
    # 実行
    status, body = world.create_session(workspace_id, claude_config_dir=config_dir)
    # 検証
    assert status == 201, body
    assert world.balancer_calls()[0][:6] == [
        "exec",
        "--client",
        "mindstella",
        "--account",
        config_dir,
        "--",
    ]
    assert body["account"] == config_dir


def test_error_when_session_exists(session_world: SessionWorld) -> None:
    """起動中の MindStella のセッションがあれば 409 と起動中の ID・ペインを返却する（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _workspace(world)
    _status, first = world.create_session(workspace_id)
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (409, "exists"), body
    assert (body["session"], body["pane"]) == (first["session"], first["pane"])
    assert len(world.balancer_calls()) == 1


def test_error_when_workspace_closed(session_world: SessionWorld) -> None:
    """クローズしたワークスペースは 409（異常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _workspace(world)
    assert world.api("POST", f"/workspaces/{workspace_id}/close")[0] == 200
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (409, "closed"), body
    assert world.sessions() == []


def test_error_when_no_account(session_world: SessionWorld) -> None:
    """claude-balancer が借りられずに 125 で終われば、ペインを閉じて 503（異常系）。"""
    # 準備
    world = session_world
    world.set_balancer_exit(125)
    world.start({"MINDSTELLA_SESSION_READY_TIMEOUT": "20"})
    workspace_id = _workspace(world)
    started = time.monotonic()
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (503, "account"), body
    assert "借りられるアカウントがありません" in as_str(body["detail"])
    assert time.monotonic() - started < 20
    assert _no_session_left(world, workspace_id)


def test_error_when_specified_account_unavailable(session_world: SessionWorld) -> None:
    """指定したアカウントを claude-balancer が貸せず 125 で終われば、ほかのアカウントで再起動せず 503（異常系）。"""
    # 準備
    world = session_world
    world.set_balancer_exit(125)
    world.start({"MINDSTELLA_SESSION_READY_TIMEOUT": "20"})
    workspace_id = _workspace(world)
    config_dir = str(world.root / "claude-sub3")
    # 実行
    status, body = world.create_session(workspace_id, claude_config_dir=config_dir)
    # 検証
    assert (status, body["stage"]) == (503, "account"), body
    assert "借りられるアカウントがありません" in as_str(body["detail"])
    assert len(world.balancer_calls()) == 1
    assert world.balancer_calls()[0][3:5] == ["--account", config_dir]
    assert _no_session_left(world, workspace_id)


def test_error_when_launch_exits(session_world: SessionWorld) -> None:
    """ペインのコマンドが 125 以外で先に終われば 502（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("exit:1")
    world.start()
    workspace_id = _workspace(world)
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (502, "launch"), body
    assert "終了コード 1" in as_str(body["detail"])
    assert _no_session_left(world, workspace_id)


def test_error_when_session_not_ready(session_world: SessionWorld) -> None:
    """上限までにフックが登録しなければ、止めてペインを閉じて 504（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("no_hook")
    world.start({"MINDSTELLA_SESSION_READY_TIMEOUT": str(READY_TIMEOUT_SEC)})
    workspace_id = _workspace(world)
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (504, "ready"), body
    assert _no_session_left(world, workspace_id)
    wait_until(lambda: world.alive_claude_pids() == [], timeout=10)


def test_normal_with_kept_account(session_world: SessionWorld) -> None:
    """claude_config_dir を省くと、account.json に保った指定を --account で借りて起動する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _workspace(world)
    config_dir = str(world.root / "claude-sub-b")
    world.write_account(workspace_id, config_dir)
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert status == 201, body
    first = world.balancer_calls()[0]
    assert first[first.index("--account") + 1] == config_dir
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["specified_account"] == config_dir
    assert world.read_account(workspace_id) == config_dir


def test_error_when_claude_json_missing(session_world: SessionWorld) -> None:
    """起動するアカウントに .claude.json が無ければ、ペインを作らずに 502 を返却する（異常系）。"""
    # 準備
    world = session_world
    world.remove_balancer()
    world.start()
    workspace_id = _workspace(world)
    config_dir = world.root / "claude-sub-empty"
    config_dir.mkdir()
    # 実行
    status, body = world.create_session(workspace_id, claude_config_dir=str(config_dir))
    # 検証
    assert (status, body["stage"]) == (502, "trust"), body
    assert str(config_dir / ".claude.json") in as_str(body["detail"])
    assert f"CLAUDE_CONFIG_DIR={config_dir} claude" in as_str(body["detail"])
    assert world.claude_records() == []
    assert world.sessions() == []
    assert world.read_session(workspace_id) is None
    assert not (config_dir / ".claude.json").exists()


def test_normal_when_system_prompt_files_given(session_world: SessionWorld) -> None:
    """土台の後ろへ追加のシステムプロンプトを並びの順に空行で区切って重ねて保存し、そのファイルを指定して起動して、本文のハッシュを記録する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    first = world.root / "prompts" / "first.md"
    second = world.root / "prompts" / "second.md"
    first.parent.mkdir(parents=True)
    first.write_text("一つ目の決まり", encoding="utf-8")
    second.write_text("二つ目の決まり", encoding="utf-8")
    workspace_id = _workspace(world, system_prompt_files=[str(first), str(second)])
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert status == 201, body
    path = _system_prompt_path(world, workspace_id)
    assert _system_prompt_args(world.claude_records()[0]) == [str(path)]
    assert path.read_text(encoding="utf-8") == f"{_base_prompt()}\n\n一つ目の決まり\n\n二つ目の決まり"
    session = world.read_session(workspace_id)
    assert session is not None
    assert session["system_prompt_hash"] == hashlib.sha256(path.read_bytes()).hexdigest()


def test_normal_when_launch_record_missing(session_world: SessionWorld) -> None:
    """launch.json が無ければ土台のシステムプロンプトだけを重ねて起動し、launch_record_missing を返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    workspace_id = _workspace(world)
    (world.state_root / "workspaces" / workspace_id / "launch.json").unlink()
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert status == 201, body
    assert "launch_record_missing" in as_list(body["warnings"])
    assert _system_prompt_path(world, workspace_id).read_text(encoding="utf-8") == _base_prompt()
    assert not (world.state_root / "workspaces" / workspace_id / "launch.json").exists()


def test_error_when_system_prompt_file_missing(session_world: SessionWorld) -> None:
    """launch.json の追加のシステムプロンプトのファイルが無くなっていれば、ペインも session.json も作らずに 422 を返却する（異常系）。"""
    # 準備
    world = session_world
    world.start()
    prompt = world.root / "prompt.md"
    prompt.write_text("決まり", encoding="utf-8")
    workspace_id = _workspace(world, system_prompt_files=[str(prompt)])
    prompt.unlink()
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert (status, body["stage"]) == (422, "system_prompt"), body
    assert str(prompt) in as_str(body["detail"])
    assert world.claude_records() == []
    assert _no_session_left(world, workspace_id)


def test_normal_when_workspace_rule_linked(session_world: SessionWorld) -> None:
    """Claude Code を起動する前に、作成済みのワークスペースの CLAUDE.md を原本へのリンクとして配置する（正常系）。"""
    # 準備: ワークスペースを作った後に原本を配置し、作成時にはリンクを配置させない
    world = session_world
    world.write_home_settings(f"repository:\n  path: {world.root}/repository\n")
    world.start()
    workspace_id = _workspace(world)
    folder = world.folder()
    (folder / LOCAL_RULE_FILE).write_text("- 決まり\n", encoding="utf-8")
    original = write_original(world.root / "repository")
    assert not (folder / WORKSPACE_RULE_FILE).exists()
    # 実行
    status, body = world.create_session(workspace_id)
    # 検証
    assert status == 201, body
    assert [record["claude_md_link"] for record in world.claude_records()] == [str(original)]
    assert (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8") == "- 決まり\n"


def test_normal_when_other_sessions_operated(session_world: SessionWorld) -> None:
    """ほかのセッションの停止・再起動と重なっても、それぞれの Claude Code が自身への入力のみを受ける（正常系）。"""
    # 準備
    world = session_world
    world.start({"CLAUDE_CONFIG_DIR": str(world.root / "account")})
    ids = [str(world.create_workspace(name)["id"]) for name in ("w1", "w2", "w3", "w4", "w5", "w6")]
    sessions = [str(world.create_session(workspace_id)[1]["session"]) for workspace_id in ids[:4]]
    # 実行（W1・W2 の停止、W3・W4 の再起動、W5・W6 の作成）
    results = world.request_together(
        ("DELETE", f"/workspaces/{ids[0]}/sessions/{sessions[0]}"),
        ("DELETE", f"/workspaces/{ids[1]}/sessions/{sessions[1]}"),
        ("POST", f"/workspaces/{ids[2]}/sessions/{sessions[2]}/restart"),
        ("POST", f"/workspaces/{ids[3]}/sessions/{sessions[3]}/restart"),
        ("POST", f"/workspaces/{ids[4]}/sessions"),
        ("POST", f"/workspaces/{ids[5]}/sessions"),
    )
    # 検証
    assert [status for status, _body in results] == [202, 202, 202, 202, 201, 201]
    # 作成の際の最初の入力の後に受けた入力が、停止は /exit のみ、再起動は /exit と最初の入力になる
    stopped, restarted, created = [[FIRST_INPUT, "/exit"]], [[FIRST_INPUT, "/exit"], [FIRST_INPUT]], [[FIRST_INPUT]]
    expected = [stopped, stopped, restarted, restarted, created, created]
    wait_until(lambda: [world.inputs_of(workspace_id) for workspace_id in ids] == expected)
    statuses = ["stopped", "stopped", "running", "running", "running", "running"]
    wait_until(lambda: [(world.read_session(workspace_id) or {}).get("status") for workspace_id in ids] == statuses)
    assert [world.inputs_of(workspace_id) for workspace_id in ids] == expected
    assert world.paste_buffers() == []


def test_error_when_recreated_after_failure(session_world: SessionWorld) -> None:
    """失敗した場合は停止済みの記録へ戻し、次の作成で前の会話を引き継ぐ（異常系）。"""
    # 準備
    world = session_world
    workspace_id, stopped = _stopped(world, world.root / "account")
    # 実行
    world.set_balancer_exit(125)
    failed_status, failed = world.create_session(workspace_id)
    sessions_after_failure = world.sessions()
    restored = _recorded(world, workspace_id)
    (world.record_dir / "claude-balancer-exit").unlink()
    status, body = world.create_session(workspace_id)
    # 検証
    assert (failed_status, failed["stage"]) == (503, "account"), failed
    assert workspace_id not in sessions_after_failure
    assert stopped["status"] == "stopped"
    assert restored == stopped
    assert status == 201, body
    assert len(world.balancer_calls()) == 3
    assert world.balancer_calls()[2][-2:] == ["--resume", stopped["claude_session_id"]]


def test_error_when_crashed_session_recreated(session_world: SessionWorld) -> None:
    """`running` のまま落ちていた記録は、`crashed` と今回のアカウントの指定を持つ値へ戻す（異常系）。"""
    # 準備
    world = session_world
    world.set_claude_mode("exit:1")
    world.start()
    workspace_id = _workspace(world)
    before = world.root / "claude-sub-a"
    specified = str(world.root / "claude-sub-b")
    world.write_account(workspace_id, str(before))
    world.write_session(
        workspace_id,
        session="S-0000000000aa",
        status="running",
        claude_session_id="c-before",
        claude_config_dir=str(before),
        specified_account=str(before),
        system_prompt_hash="h-before",
    )
    # 実行
    status, body = world.create_session(workspace_id, claude_config_dir=specified)
    # 検証
    assert (status, body["stage"]) == (502, "launch"), body
    session = _recorded(world, workspace_id)
    assert session["status"] == "crashed"
    assert session["session"] == "S-0000000000aa"
    assert session["claude_session_id"] == "c-before"
    assert session["claude_config_dir"] == str(before)
    assert session["system_prompt_hash"] == "h-before"
    assert session["specified_account"] == specified
    assert world.read_account(workspace_id) == specified
    assert workspace_id not in world.sessions()


def _running_with_account(world: SessionWorld, account: Path) -> tuple[str, str]:
    """アカウントを指定して MindStella のセッションを起動し、ワークスペースの ID と MindStella のセッションの ID を返却する。"""
    workspace_id = _workspace(world)
    status, body = world.create_session(workspace_id, claude_config_dir=str(account))
    assert status == 201, body
    return workspace_id, as_str(body["session"])


def test_error_when_stopping(session_world: SessionWorld) -> None:
    """停止の処理が終わるまで 409 を返却し、終わった後に作成したセッションは残る（異常系）。"""
    # 準備
    world = session_world
    account_a, account_b = world.root / "a", world.root / "b"
    world.set_claude_mode(f"exit_late:{LATE_SEC}")
    world.write_home_settings(f"session:\n  exit:\n    timeout_sec: {EXIT_TIMEOUT_SEC}\n")
    world.start()
    workspace_id, session_id = _running_with_account(world, account_a)
    # 実行
    world.stop_until_ended(workspace_id, session_id)
    refused, refused_body = world.create_session(workspace_id, claude_config_dir=str(account_b))
    account_after_refused = world.read_account(workspace_id)
    wait_until(lambda: _recorded(world, workspace_id)["status"] == "stopped", timeout=STOPPED_WAIT_SEC)
    created, created_body = world.create_session(workspace_id)
    before = _recorded(world, workspace_id)
    time.sleep(EXIT_TIMEOUT_SEC)
    # 検証
    assert (refused, refused_body["stage"]) == (409, "stopping"), refused_body
    assert (refused_body["session"], refused_body["pane"]) == (session_id, f"{workspace_id}:0.0")
    assert account_after_refused == str(account_a)
    assert created == 201, created_body
    assert created_body["session"] != session_id
    assert _recorded(world, workspace_id) == before
    assert (before["session"], before["status"]) == (created_body["session"], "running")
    assert world.sessions() == [workspace_id]
    assert world.alive_claude_pids() == [before["pid"]]


def test_error_when_restarting(session_world: SessionWorld) -> None:
    """再起動の途中は 409 を返却し、再起動を妨げない（異常系）。"""
    # 準備
    world = session_world
    account_a, account_b = world.root / "a", world.root / "b"
    world.set_claude_mode(f"restart_late:{LATE_SEC}")
    world.start()
    workspace_id, session_id = _running_with_account(world, account_a)
    # 実行
    world.restart_until_launched(workspace_id, session_id)
    status, body = world.create_session(workspace_id, claude_config_dir=str(account_b))
    wait_until(lambda: _recorded(world, workspace_id)["status"] == "running")
    # 検証
    assert (status, body["stage"]) == (409, "restarting"), body
    assert (body["session"], body["pane"]) == (session_id, f"{workspace_id}:0.0")
    assert world.read_account(workspace_id) == str(account_a)
    assert _recorded(world, workspace_id)["session"] == session_id
    assert len(world.balancer_calls()) == 2
