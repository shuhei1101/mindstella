"""ワークスペースの作成（POST /workspaces）の結合テスト。"""

from __future__ import annotations

import json
import shutil
import socket
import urllib.request
from http.client import HTTPResponse
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_str, as_strs
from launch_fixtures import PLUGIN_DIR
from rule_file_helpers import (
    LOCAL_RULE_FILE,
    ORIGINAL_BODY,
    ORIGINAL_PATH,
    WORKSPACE_RULE_FILE,
    link_original,
    write_original,
)
from session_fixtures import HTTP_TIMEOUT_SEC, SessionWorld, wait_until
from workspace_fixtures import LISTEN_HOST

from ..plugin.test_agent_flows import AgentFlowWorld, agent_flow_world

if TYPE_CHECKING:
    from collections.abc import Callable

# ほかのファイルから読み込んだ fixture（読み込んだ名前を pytest が fixture として登録する）
__all__ = ["agent_flow_world"]

# 進め方の文書
FLOW = {"source": "aituber", "doc": "flow-script"}

# 追加の MCP の定義
MCP_CONFIG: dict[str, object] = {"mcpServers": {"aituber": {"command": "aituber-mcp"}}}


def _plugin_dir(world: SessionWorld, *, manifest: bool = True) -> Path:
    """追加のプラグインのフォルダを作る。"""
    folder = world.root / "plugins" / "aituber"
    (folder / ".claude-plugin").mkdir(parents=True)
    if manifest:
        (folder / ".claude-plugin" / "plugin.json").write_text(
            '{"name": "aituber"}', encoding="utf-8"
        )
    return folder


def _serve_flow(world: SessionWorld) -> None:
    """進め方の文書の配信元を、許可するフォルダが読み込める scope で Mock に配置する。"""
    world.pi.rows["aituber"] = {
        "id": "aituber",
        "config": ["/repo/aituber/project-index.yaml"],
        "scope": {"read": [str(world.allowed), f"{world.allowed}/**"]},
        "outsideRead": True,
    }
    world.pi.docs["aituber"] = [{"id": "flow-script", "path": "docs/flow/flow-script.yaml"}]


def _launch_json(world: SessionWorld, workspace_id: str) -> dict[str, object] | None:
    """状態のフォルダの launch.json を読み込む。"""
    path = world.state_root / "workspaces" / workspace_id / "launch.json"
    return as_dict(cast("object", json.loads(path.read_text(encoding="utf-8")))) if path.exists() else None


def _ids(world: SessionWorld) -> list[str]:
    """状態のフォルダの ID の一覧。"""
    path = world.state_root / "workspaces.yaml"
    return as_strs(as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["ids"]) if path.exists() else []


def _post_at_once(world: SessionWorld, path: str, body: object, *, host: str) -> tuple[int, dict[str, object]]:
    """ヘッダーと本文を 1 回で送信する POST を呼び、ステータスと JSON の本文を返却する。

    本文を参照せずに拒否する応答では、本文が応答の後に届くと接続がリセットされるため、分けて送信しない。
    """
    payload = json.dumps(body).encode("utf-8")
    head = (
        f"POST {path} HTTP/1.1\r\nHost: {host}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
    )
    with socket.create_connection((LISTEN_HOST, world.port), timeout=HTTP_TIMEOUT_SEC) as connection:
        connection.sendall(head.encode("ascii") + payload)
        with HTTPResponse(connection, method="POST") as response:
            response.begin()
            return response.status, as_dict(cast("object", json.loads(response.read())))


def _wait_until_recorded(records: Path, item_id: str) -> None:
    """変更の検知が、項目の追加を changes.yaml と history.yaml に記録するまで待つ。"""
    paths = [records / "changes.yaml", records / "history.yaml"]
    wait_until(lambda: all(path.is_file() and item_id in path.read_text(encoding="utf-8") for path in paths))


def test_normal(session_world: SessionWorld) -> None:
    """記録が無いフォルダに記録を作り、配信元に登録して ID と URL を返却する（正常系）。"""
    # 準備
    world = session_world
    _serve_flow(world)
    plugin = _plugin_dir(world)
    world.start()
    folder = world.folder()
    # 実行
    status, body = world.api(
        "POST",
        "/workspaces",
        {
            "folder": str(folder),
            "flow": FLOW,
            "mcp_config": MCP_CONFIG,
            "plugin_dirs": [str(plugin)],
        },
    )
    # 検証
    assert status == 201, body
    assert (body["result"], body["launch_options_recorded"]) == ("created", True)
    config = as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8"))))
    assert (config["id"], config["flow"]) == (body["id"], FLOW)
    # 記録を配信する設定は種類ごとの 7 つの文書の行と関連の種類を持ち、行が指すスキーマが schemas/ にある
    source = as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "project-index.yaml").read_text(encoding="utf-8"))))
    documents = as_dicts(source["documents"])
    assert len(documents) == 7
    assert {(row["records"], row["body_file"]) for row in documents} == {("items", "body")}
    assert as_dict(source["related"])["types"]
    assert all((folder / ".mindstella" / as_str(as_dict(row)["schema"])).is_file() for row in documents)
    assert _launch_json(world, as_str(body["id"])) == {
        "mcp_config": MCP_CONFIG,
        "plugin_dirs": [str(plugin)],
        "system_prompt_files": [],
    }
    assert body["id"] in _ids(world)
    # 行の追加は、GET /settings/sources が返却した version を expectedVersion に添える（ワークスペースの行・エージェントフローの行の順）
    assert [as_dict(request[2])["expectedVersion"] for request in world.pi.changes()] == ["1", "2"]
    posts = [as_dict(request[2])["source"] for request in world.pi.changes() if request[0] == "POST"]
    resolved = folder.resolve()
    assert posts == [
        {
            "id": body["id"],
            "config": f"{resolved}/.mindstella/project-index.yaml",
            "scope": {
                "read": [str(resolved), f"{resolved}/**"],
                "write": [str(resolved), f"{resolved}/**"],
            },
            "outside_read": True,
        },
        # エージェントフローの配信元（行が無いので追加する。書き込みの範囲を持たない）
        {
            "id": "mindstella-agent-flows",
            "config": str(PLUGIN_DIR / "agent-flows" / "project-index.yaml"),
            "scope": {"read": [str(world.allowed), f"{world.allowed}/**"]},
            "outside_read": True,
        },
    ]
    # 取り込むファイルも原本の場所も指定していないので、2 つのルールのファイルを作らない
    assert not (folder / WORKSPACE_RULE_FILE).exists()
    assert not (folder / LOCAL_RULE_FILE).exists()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with cast("HTTPResponse", opener.open(as_str(body["url"]), timeout=60)) as response:
        assert response.status == 200


def test_normal_when_records_exist(session_world: SessionWorld) -> None:
    """残っている記録を開き、状態のフォルダに記録が無いので今回の指定を記録する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    created = world.create_workspace()
    config_path = world.folder() / ".mindstella" / "config.yaml"
    before = config_path.read_bytes()
    world.pi.rows.clear()
    world.pi.requests.clear()
    (world.state_root / "workspaces" / as_str(created["id"]) / "launch.json").unlink()
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(world.folder()), "mcp_config": MCP_CONFIG}
    )
    # 検証
    assert (status, body["result"]) == (200, "opened"), body
    assert config_path.read_bytes() == before
    assert _launch_json(world, as_str(created["id"])) == {
        "mcp_config": MCP_CONFIG,
        "plugin_dirs": [],
        "system_prompt_files": [],
    }
    # ワークスペースの行と、エージェントフローの配信元の行
    assert [request[0] for request in world.pi.changes()] == ["POST", "POST"]


def test_normal_when_already_open(session_world: SessionWorld) -> None:
    """記録・配信元の行・状態のフォルダの記録を変えずに、既にある ID を返却する（正常系）。"""
    # 準備
    world = session_world
    world.start()
    created = world.create_workspace(mcp_config=MCP_CONFIG)
    config_path = world.folder() / ".mindstella" / "config.yaml"
    before = (config_path.read_bytes(), _launch_json(world, as_str(created["id"])))
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(world.folder())})
    # 検証
    assert status == 200, body
    assert (body["id"], body["result"], body["launch_options_recorded"]) == (
        created["id"],
        "already_open",
        False,
    )
    assert (config_path.read_bytes(), _launch_json(world, as_str(created["id"]))) == before
    assert world.pi.changes() == []


def test_normal_when_closed(session_world: SessionWorld) -> None:
    """配信元の行の outside_read を真に戻し、クローズ待ちを解く（正常系）。"""
    # 準備
    world = session_world
    world.start()
    created = world.create_workspace()
    world.pi.rows[as_str(created["id"])]["outsideRead"] = False
    world.write_session(as_str(created["id"]), status="stopped", close_pending=True, pane=None)
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(world.folder())})
    # 検証
    assert (status, body["result"]) == (200, "reopened"), body
    assert [as_dict(request[2])["source"] for request in world.pi.changes()] == [{"outside_read": True}]
    session = world.read_session(as_str(created["id"]))
    assert session is not None
    assert session["close_pending"] is False


def test_normal_when_folder_moved(session_world: SessionWorld) -> None:
    """配信元の行が記録の無い前のフォルダを指していれば、行の config・scope を移した先へ変える（正常系）。"""
    # 準備
    world = session_world
    world.start()
    created = world.create_workspace(mcp_config=MCP_CONFIG)
    moved = world.folder("家計簿-移動後")
    world.folder().rename(moved)
    launch_before = _launch_json(world, as_str(created["id"]))
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(moved)})
    # 検証
    assert (status, body["id"], body["result"]) == (200, created["id"], "opened"), body
    resolved = moved.resolve()
    assert [(request[0], as_dict(request[2])["source"]) for request in world.pi.changes()] == [
        (
            "PATCH",
            {
                "config": f"{resolved}/.mindstella/project-index.yaml",
                "scope": {
                    "read": [str(resolved), f"{resolved}/**"],
                    "write": [str(resolved), f"{resolved}/**"],
                },
            },
        )
    ]
    assert _launch_json(world, as_str(created["id"])) == launch_before


def _files_of(folder: Path) -> dict[str, bytes]:
    """フォルダの下の全てのファイルの中身を、相対パス → 中身で返却する。"""
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def test_normal_when_stale_source_config_retargeted(session_world: SessionWorld) -> None:
    """配信元の行が同じフォルダの改名前の dev-docs.yaml を指していれば、409 にせずに行の config・scope を変える（正常系）。"""
    # 準備
    world = session_world
    world.start()
    created = world.create_workspace()
    folder = world.folder()
    resolved = folder.resolve()
    world.pi.rows[as_str(created["id"])]["config"] = [f"{resolved}/.mindstella/dev-docs.yaml"]
    files_before = _files_of(folder)
    siblings_before = sorted(path.name for path in folder.parent.iterdir())
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    # 検証
    assert (status, body["id"], body["result"]) == (200, created["id"], "opened"), body
    assert [(request[0], as_dict(request[2])["source"]) for request in world.pi.changes()] == [
        (
            "PATCH",
            {
                "config": f"{resolved}/.mindstella/project-index.yaml",
                "scope": {
                    "read": [str(resolved), f"{resolved}/**"],
                    "write": [str(resolved), f"{resolved}/**"],
                },
            },
        )
    ]
    assert _files_of(folder) == files_before
    assert sorted(path.name for path in folder.parent.iterdir()) == siblings_before


def test_error_when_duplicate_id(session_world: SessionWorld) -> None:
    """配信元の行が指す別のフォルダに同じ ID の記録が残っていれば 409 を返却し、行を変えない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    world.create_workspace()
    original = world.folder()
    copied = world.folder("家計簿-コピー")
    shutil.copytree(original, copied)
    before = {
        folder: (folder / ".mindstella" / "config.yaml").read_bytes()
        for folder in (original, copied)
    }
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(copied)})
    # 検証
    assert (status, body["stage"]) == (409, "duplicate"), body
    assert str(original.resolve()) in as_str(body["detail"])
    assert world.pi.changes() == []
    assert {
        folder: (folder / ".mindstella" / "config.yaml").read_bytes()
        for folder in (original, copied)
    } == before


def test_error_when_folder_not_allowed(session_world: SessionWorld) -> None:
    """許可するフォルダの外は 403 を返却し、記録もワークスペースの登録も書き込まない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    folder = world.root / "outside" / "家計簿"
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    # 検証
    assert (status, body["stage"]) == (403, "folder"), body
    assert not (folder / ".mindstella").exists()
    # 状態のフォルダの workspaces.yaml は起動時の照合が作るため、登録が増えないことを確認する
    assert _ids(world) == []
    assert not (world.state_root / "workspaces").exists()
    assert world.pi.changes() == []


def test_error_when_root_docs_exists(session_world: SessionWorld) -> None:
    """記録が無く直下に利用者の docs/ か files/ があれば 409 を返却し、何も書き込まない（異常系）。"""
    world = session_world
    world.start()
    for folder_name, file_name in (("docs", "memo.md"), ("files", "memo.png")):
        # 準備
        folder = world.folder(f"家計簿-{folder_name}")
        (folder / folder_name).mkdir(parents=True)
        user_file = folder / folder_name / file_name
        user_file.write_text("利用者のファイル\n", encoding="utf-8")
        # 実行
        status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
        # 検証
        assert (status, body["stage"]) == (409, "root_folder"), body
        assert f"{folder_name}/" in as_str(body["detail"])
        assert "改名" in as_str(body["detail"])
        assert not (folder / ".mindstella").exists()
        assert not (folder / "README.md").exists()
        assert not (world.state_root / "workspaces").exists()
        assert world.pi.changes() == []
        assert user_file.read_text(encoding="utf-8") == "利用者のファイル\n"


def test_normal_when_system_prompt_files_given(session_world: SessionWorld) -> None:
    """追加のシステムプロンプトを ~ から始まるパスで受け、~ を展開した絶対パスで launch.json に記録する（正常系）。"""
    # 準備
    world = session_world
    home = world.root / "home"
    prompt = home / "prompts" / "aituber.md"
    prompt.parent.mkdir(parents=True)
    prompt.write_text("配信の台本の決まり\n", encoding="utf-8")
    world.start({"HOME": str(home)})
    # 実行
    status, body = world.api(
        "POST",
        "/workspaces",
        {"folder": str(world.folder()), "system_prompt_files": ["~/prompts/aituber.md"]},
    )
    # 検証
    assert (status, body["result"], body["launch_options_recorded"]) == (201, "created", True), body
    assert _launch_json(world, as_str(body["id"])) == {
        "mcp_config": None,
        "plugin_dirs": [],
        "system_prompt_files": [str(prompt)],
    }


@pytest.mark.parametrize(
    "system_prompt_files",
    [
        pytest.param(["prompts/aituber.md"], id="relative_path"),
        pytest.param("~/prompts/aituber.md", id="not_list"),
    ],
)
def test_error_when_system_prompt_files_invalid(session_world: SessionWorld, system_prompt_files: object) -> None:
    """system_prompt_files が / か ~/ から始まる文字列の並びでなければ 400 を返却し、何も書き込まない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(world.folder()), "system_prompt_files": system_prompt_files}
    )
    # 検証
    assert status == 400, body
    assert "system_prompt_files" in as_str(body["detail"])
    assert not (world.folder() / ".mindstella").exists()
    assert not (world.state_root / "workspaces").exists()
    assert world.pi.changes() == []


def test_error_when_options_invalid(session_world: SessionWorld) -> None:
    """読み込めない mcp_config・plugin_dirs・system_prompt_files・flow は 422 を返却し、何も書き込まない（異常系）。"""
    # 準備
    world = session_world
    _serve_flow(world)
    plugin = _plugin_dir(world, manifest=False)
    world.start()
    folder = str(world.folder())
    cases = [
        ({"mcp_config": {"mcpServers": {"mindstella": {"command": "x"}}}}, "mcp_config"),
        ({"plugin_dirs": [str(plugin)]}, "plugin_dirs"),
        ({"system_prompt_files": [str(world.root / "no-such-prompt.md")]}, "system_prompt_files"),
        ({"flow": {"source": "aituber", "doc": "no-such-doc"}}, "flow"),
    ]
    for extra, stage in cases:
        # 実行
        status, body = world.api("POST", "/workspaces", {"folder": folder, **extra})
        # 検証
        assert (status, body["stage"]) == (422, stage), body
    assert not (world.folder() / ".mindstella").exists()
    assert not (world.state_root / "workspaces").exists()
    assert world.pi.changes() == []


def test_error_when_source_registration_fails(session_world: SessionWorld) -> None:
    """配信元の登録に失敗したら 502 を返却し、この依頼で作った記録と状態のフォルダの記録を削除する（異常系）。"""
    # 準備
    world = session_world
    world.pi.post_status = 500
    world.start()
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(world.folder()), "mcp_config": MCP_CONFIG}
    )
    # 検証
    assert (status, body["stage"]) == (502, "source"), body
    assert not (world.folder() / ".mindstella").exists()
    assert list((world.state_root / "workspaces").glob("*/launch.json")) == []
    assert _ids(world) == []


def test_error_when_host_not_local(session_world: SessionWorld) -> None:
    """Host が端末の中の値でなければ 403（異常系）。"""
    # 準備
    world = session_world
    world.start({"MINDSTELLA_ALLOWED_HOSTS": "example.test"})
    world.pi.requests.clear()
    # 実行
    status, body = _post_at_once(world, "/workspaces", {"folder": str(world.folder())}, host="example.test")
    # 検証
    assert (status, body["stage"]) == (403, "host"), body
    assert not world.folder().exists()
    assert world.pi.requests == []


def test_normal_when_schema_copy_rewritten(session_world: SessionWorld) -> None:
    """今のバージョンの記録のスキーマの複製を書き直し、端末の設定の行を送信する PUT で project-index に配信元を再読み込みさせる（正常系）。"""
    # 準備（直コミットの重なりの扱い on_conflict を持つほかの配信元を登録しておく）
    world = session_world
    other: dict[str, object] = {"id": "other", "config": ["/other/project-index.yaml"], "scope": {"read": ["/other/**"]}}
    world.pi.rows["other"] = {
        **other,
        "outsideRead": True,
        "directCommit": {"kinds": ["scripts"], "on_conflict": {"command": ["true"]}},
        "status": "not_served",
    }
    world.pi.save()
    world.start()
    world.create_workspace()
    (world.folder() / ".mindstella" / "schemas" / "docs.schema.json").write_text(
        "{}\n", encoding="utf-8"
    )
    plugin_schema = PLUGIN_DIR / "skills" / "mindmap" / "schemas" / "docs.schema.json"
    settings_before = world.pi.settings_path.read_bytes()
    mindstella_rows = [row for row in as_dicts(as_dict(cast("object", yaml.safe_load(settings_before)))["sources"]) if row["id"] != "other"]
    world.pi.requests.clear()
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(world.folder())})
    # 検証
    assert status == 200, body
    assert (
        world.folder() / ".mindstella" / "schemas" / "docs.schema.json"
    ).read_bytes() == plugin_schema.read_bytes()
    puts = [request for request in world.pi.requests if request[0] == "PUT"]
    assert [(path, as_dict(request)["sources"]) for _method, path, request in puts] == [
        ("/settings/sources", [{**other, "outside_read": True, "direct_commit": {"kinds": ["scripts"]}}, *mindstella_rows])
    ]
    assert "expectedVersion" in as_dict(puts[0][2])
    assert world.pi.changes() == []
    assert world.pi.settings_path.read_bytes() == settings_before


def _call(world: AgentFlowWorld, folder: Path, tool: str, **arguments: object) -> dict[str, object]:
    """project-index の文書の MCP のツールを、ワークスペースのフォルダを作業場所にして呼び、JSON の結果を返却する。"""
    client = world.pi_client()
    result = client.call(tool, cwd=str(folder), format="json", **arguments)
    client.close()
    assert result.is_error is False, result.text
    return as_dict(cast("object", json.loads(result.text)))


def _reload_pi(world: AgentFlowWorld) -> None:
    """端末の設定のファイルの行をそのまま `PUT /settings/sources` に送信し、project-index に全ての配信元を再読み込みさせる。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    url = f"http://127.0.0.1:{world.pi_port}/settings/sources"
    with cast("HTTPResponse", opener.open(url, timeout=60)) as response:
        settings = as_dict(cast("object", json.loads(response.read())))
    rows = as_dict(cast("object", yaml.safe_load(Path(as_str(settings["settingsPath"])).read_text(encoding="utf-8"))))["sources"]
    request = urllib.request.Request(
        url,
        data=json.dumps({"expectedVersion": settings["version"], "sources": rows}).encode("utf-8"),
        method="PUT",
        headers={"Content-Type": "application/json"},
    )
    with cast("HTTPResponse", opener.open(request, timeout=60)) as response:
        assert response.status == 200


def test_normal_when_real_project_index(agent_flow_world: AgentFlowWorld) -> None:
    """作った Git 管理外のワークスペースを実際の project-index で配信し、記録の作成・更新、本文を持たない項目の検索・更新、スキーマの複製を更新前に戻した後の開き直しを通す（正常系）。"""
    # 準備
    world = agent_flow_world
    # 日本語のフォルダ名は project-index の配信元の ID の検査に違反する（#544）
    folder = world.allowed / "kakeibo"
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    assert status == 201, body
    source = body["id"]
    records = folder / ".mindstella"
    (records / "terms.yaml").write_text(
        yaml.safe_dump(
            {"items": [{"id": "G-1", "title": "用語", "meaning": "意味"}]}, allow_unicode=True
        ),
        encoding="utf-8",
    )
    # 実行（不具合 1: 検討事項の作成と更新）
    _call(
        world,
        folder,
        "write_docs",
        source=source,
        operations=[
            {
                "op": "create",
                "kind": "decisions",
                "id": "D-1",
                "data": {"title": "確認", "status": "未整理"},
            },
            {
                "op": "create",
                "kind": "docs",
                "id": "A-1",
                "data": {
                    "title": "資料",
                    "doc_type": "文書",
                    "status": "下書き",
                    "body": "../docs/A-1.mark.md",
                    "@body": "本文",
                },
            },
        ],
    )
    decision = _call(
        world,
        folder,
        "search_docs",
        source=source,
        filter={"field": "id", "op": "eq", "values": ["D-1"]},
    )
    _call(
        world,
        folder,
        "write_docs",
        source=source,
        operations=[
            {
                "op": "update",
                "id": "D-1",
                "expected_version": as_dict(as_dicts(decision["items"])[0]["values"])["version"],
                "set": {"status": "未決定"},
            }
        ],
    )
    # 実行（不具合 3: 本文を持たない G-1 の検索と更新）
    term = _call(
        world,
        folder,
        "search_docs",
        source=source,
        filter={"field": "id", "op": "eq", "values": ["G-1"]},
    )
    _call(
        world,
        folder,
        "write_docs",
        source=source,
        operations=[
            {
                "op": "update",
                "id": "G-1",
                "expected_version": as_dict(as_dicts(term["items"])[0]["values"])["version"],
                "set": {"meaning": "意味 2"},
            }
        ],
    )
    # 実行（不具合 2: スキーマの複製を更新前に戻して開き直す）
    (records / "schemas" / "docs.schema.json").write_text(
        json.dumps(
            {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {"type": "object", "required": ["deliverable"]},
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    # 旧スキーマを project-index に読み込ませる
    _reload_pi(world)
    stale = _call(
        world,
        folder,
        "search_docs",
        source=source,
        filter={"field": "id", "op": "eq", "values": ["A-1"]},
    )
    reopened_status, reopened = world.api("POST", "/workspaces", {"folder": str(folder)})
    doc = _call(
        world,
        folder,
        "search_docs",
        source=source,
        filter={"field": "id", "op": "eq", "values": ["A-1"]},
    )
    # 検証
    items = as_dicts(as_dict(cast("object", yaml.safe_load((records / "decisions.yaml").read_text(encoding="utf-8"))))["items"])
    assert [(item["id"], item["status"]) for item in items] == [("D-1", "未決定")]
    assert {"created", "updated"} & set(as_dict(items[0])) == set()
    assert [item["id"] for item in as_dicts(term["items"])] == ["G-1"]
    assert "読み込めない" not in json.dumps(term, ensure_ascii=False)
    terms = as_dict(cast("object", yaml.safe_load((records / "terms.yaml").read_text(encoding="utf-8"))))["items"]
    assert terms == [{"id": "G-1", "title": "用語", "meaning": "意味 2"}]
    assert "deliverable" in json.dumps(stale, ensure_ascii=False)
    assert reopened_status == 200, reopened
    assert [item["id"] for item in as_dicts(doc["items"])] == ["A-1"]
    assert "deliverable" not in json.dumps(doc, ensure_ascii=False)


@pytest.mark.parametrize(
    "operation",
    [
        pytest.param(
            {
                "op": "create",
                "kind": "decisions",
                "id": "D-2",
                "data": {
                    "title": "決めた検討事項",
                    "status": "決定済み",
                    "options": [{"key": "A", "content": "案 A", "adopted": False}],
                },
            },
            id="decided_without_adopted",
        ),
        pytest.param(
            {
                "op": "create",
                "kind": "docs",
                "id": "A-2",
                "data": {
                    "title": "資料",
                    "doc_type": "文書",
                    "status": "下書き",
                    "body": "../docs/A-2.mark.md",
                    "@body": "本文",
                    "related": [{"to": "A-1", "type": "parent"}],
                },
            },
            id="related_type_not_allowed",
        ),
    ],
)
def test_error_when_real_project_index_rejects(agent_flow_world: AgentFlowWorld, operation: dict[str, object]) -> None:
    """実際の project-index の write_docs は、採用した案を持たない決定済みと、種類が持てない関連の種類を書き込む前に拒否し、記録を変えない（異常系）。"""
    # 準備
    world = agent_flow_world
    folder = world.allowed / "kakeibo"
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    assert status == 201, body
    source = body["id"]
    _call(
        world,
        folder,
        "write_docs",
        source=source,
        operations=[
            {
                "op": "create",
                "kind": "docs",
                "id": "A-1",
                "data": {"title": "親", "doc_type": "文書", "status": "下書き", "body": "../docs/A-1.mark.md", "@body": "本文"},
            }
        ],
    )
    records = folder / ".mindstella"
    _wait_until_recorded(records, "A-1")
    before = {path.name: path.read_bytes() for path in records.glob("*.yaml")}
    # 実行
    client = world.pi_client()
    result = client.call("write_docs", cwd=str(folder), format="json", source=source, operations=[operation])
    client.close()
    # 検証
    assert result.is_error is True, result.text
    assert result.text.startswith("ValidationFailedError: "), result.text
    assert {path.name: path.read_bytes() for path in records.glob("*.yaml")} == before


def _import_files(world: SessionWorld) -> tuple[Path, list[str]]:
    """許可するフォルダの外に取り込む 2 つのファイルを作り、HOME と指定するパス（絶対パス・~/ で始まるパス）を返却する。"""
    home = world.root / "home"
    (home / "rules").mkdir(parents=True)
    (home / "rules" / "home.md").write_text("# 共有の決まり\n", encoding="utf-8")
    shared = world.root / "shared" / "rules.md"
    shared.parent.mkdir(parents=True)
    shared.write_text("# 共有の決まり\n", encoding="utf-8")
    return home, [str(shared), "~/rules/home.md"]


def test_normal_when_claude_md_imports_given(session_world: SessionWorld) -> None:
    """記録を作った後に CLAUDE.local.md を作り、指定の順に @{パス} の行を記載する（正常系）。"""
    # 準備
    world = session_world
    home, imports = _import_files(world)
    world.start({"HOME": str(home)})
    folder = world.folder()
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(folder), "claude_md_imports": imports}
    )
    # 検証
    assert (status, body["result"]) == (201, "created"), body
    assert (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8") == "".join(
        f"@{path}\n" for path in imports
    )


def test_normal_when_already_open_with_claude_md_imports(session_world: SessionWorld) -> None:
    """記録・配信元の行・状態のフォルダの記録を変えずに、CLAUDE.local.md に無い @{パス} の行だけを先頭へ追加する（正常系）。"""
    # 準備
    world = session_world
    home, imports = _import_files(world)
    world.start({"HOME": str(home)})
    created = world.create_workspace(mcp_config=MCP_CONFIG)
    folder = world.folder()
    rest = f"@{imports[0]}\n# 決まり\n\n本文\n"
    (folder / LOCAL_RULE_FILE).write_text(rest, encoding="utf-8")
    config_path = folder / ".mindstella" / "config.yaml"
    before = (config_path.read_bytes(), _launch_json(world, as_str(created["id"])))
    world.pi.requests.clear()
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(folder), "claude_md_imports": imports}
    )
    # 検証
    assert (status, body["result"]) == (200, "already_open"), body
    text = (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8")
    assert text == f"@{imports[1]}\n" + rest
    assert text.splitlines().count(f"@{imports[0]}") == 1
    assert (config_path.read_bytes(), _launch_json(world, as_str(created["id"]))) == before
    assert world.pi.changes() == []


def _relative_import(_root: Path) -> str:
    """相対のパスを返却する。"""
    return "rules.md"


def _import_with_space(root: Path) -> str:
    """空白を含む絶対パスを返却する。"""
    return str(root / "my rules.md")


def _missing_import(root: Path) -> str:
    """無いファイルの絶対パスを返却する。"""
    return str(root / "no-such.md")


@pytest.mark.parametrize(
    ("make_path", "expected_status"),
    [
        pytest.param(_relative_import, 400, id="relative"),
        pytest.param(_import_with_space, 400, id="with-space"),
        pytest.param(_missing_import, 422, id="missing-file"),
    ],
)
def test_error_when_claude_md_import_invalid(
    session_world: SessionWorld, make_path: Callable[[Path], str], expected_status: int
) -> None:
    """形式が違うパスは 400、ファイルが無いパスは 422 を返却し、何も書き込まない（異常系）。"""
    # 準備
    world = session_world
    world.start()
    folder = world.folder()
    path = make_path(world.root)
    # 実行
    status, body = world.api(
        "POST", "/workspaces", {"folder": str(folder), "claude_md_imports": [path]}
    )
    # 検証
    assert (status, body["stage"]) == (expected_status, "claude_md_imports"), body
    assert path in as_str(body["detail"])
    assert not (folder / ".mindstella").exists()
    assert not (folder / LOCAL_RULE_FILE).exists()
    assert not (world.state_root / "workspaces").exists()
    assert world.pi.changes() == []


def test_normal_when_local_rule_linked_with_claude_md_imports(session_world: SessionWorld) -> None:
    """CLAUDE.local.md がほかのファイルを指すリンクなら、リンクを残して向き先に取り込みの行を追加する（正常系）。"""
    # 準備
    world = session_world
    home, imports = _import_files(world)
    world.start({"HOME": str(home)})
    world.create_workspace()
    folder = world.folder()
    outside = world.root / "outside.md"
    rest = "# 決まり\n\n本文\n"
    outside.write_text(rest, encoding="utf-8")
    (folder / LOCAL_RULE_FILE).symlink_to(outside)
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder), "claude_md_imports": imports})
    # 検証
    assert (status, body["result"]) == (200, "already_open"), body
    assert (folder / LOCAL_RULE_FILE).readlink() == outside
    assert outside.read_text(encoding="utf-8") == f"@{imports[0]}\n@{imports[1]}\n{rest}"


# 端末の設定の repository.path に記載する、HOME から始まる場所と、HOME からの相対パス
REPOSITORY_SETTING = "repository:\n  path: ~/repo/mindstella\n"
REPOSITORY_FOLDER = Path("repo/mindstella")

# 原本へのリンクを配置しなかったときのログのイベント名
LINK_SKIPPED_EVENT = "mindstella.workspace.workspace_rule_link_skipped"


def _start_with_repository(world: SessionWorld) -> Path:
    """端末の設定に原本の場所を記載し、HOME を一時フォルダにして常駐サーバーを起動して、リポジトリの代わりのフォルダを返却する。"""
    home = world.root / "home"
    home.mkdir(exist_ok=True)
    world.write_home_settings(REPOSITORY_SETTING)
    world.start({"HOME": str(home)})
    return home / REPOSITORY_FOLDER


def _closed_workspace(world: SessionWorld) -> Path:
    """記録があり、開いていないワークスペースを作り、そのフォルダを返却する。"""
    workspace_id = as_str(world.create_workspace()["id"])
    closed_status, closed = world.api("POST", f"/workspaces/{workspace_id}/close")
    assert closed_status == 200, closed
    status, body = world.api("DELETE", f"/workspaces/{workspace_id}")
    assert status == 200, body
    return world.folder()


def test_normal_when_workspace_rule_linked(session_world: SessionWorld) -> None:
    """端末の設定に原本の場所があれば、CLAUDE.md を原本へのリンクとして配置し、呼ぶ側の指定は CLAUDE.local.md に記載する（正常系）。"""
    # 準備
    world = session_world
    original = write_original(_start_with_repository(world))
    shared = world.root / "rules.md"
    shared.write_text("# 共有の決まり\n", encoding="utf-8")
    folder = world.folder()
    # 実行
    created_status, created = world.api("POST", "/workspaces", {"folder": str(folder), "claude_md_imports": [str(shared)]})
    first = ((folder / WORKSPACE_RULE_FILE).readlink(), (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8"))
    opened_status, opened = world.api("POST", "/workspaces", {"folder": str(folder)})
    second = ((folder / WORKSPACE_RULE_FILE).readlink(), (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8"))
    # 検証
    assert (created_status, created["result"]) == (201, "created"), created
    assert (opened_status, opened["result"]) == (200, "already_open"), opened
    assert first == (original, f"@{shared}\n")
    assert second == first
    assert original.read_text(encoding="utf-8") == ORIGINAL_BODY


def _keep_old_original(_original: Path) -> None:
    """変更前の場所の原本を残す。"""


def _delete_old_original(original: Path) -> None:
    """変更前の場所の原本を削除する。"""
    original.unlink()


@pytest.mark.parametrize(
    ("prepare_old", "old_body"),
    [
        pytest.param(_keep_old_original, "# 変更前の原本\n", id="old-exists"),
        pytest.param(_delete_old_original, None, id="old-missing"),
    ],
)
def test_normal_when_workspace_rule_path_changed(
    session_world: SessionWorld, prepare_old: Callable[[Path], None], old_body: str | None
) -> None:
    """変更前の場所の原本を指すリンクを、変更後の原本へのリンクに置き換える（正常系）。"""
    # 準備
    world = session_world
    repository = _start_with_repository(world)
    folder = _closed_workspace(world)
    old_original = link_original(folder, world.root / "old", "# 変更前の原本\n")
    prepare_old(old_original)
    original = write_original(repository)
    (folder / LOCAL_RULE_FILE).write_text("- 決まり\n", encoding="utf-8")
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    # 検証
    assert (status, body["result"]) == (200, "opened"), body
    assert (folder / WORKSPACE_RULE_FILE).readlink() == original
    assert (folder / LOCAL_RULE_FILE).read_text(encoding="utf-8") == "- 決まり\n"
    assert _text_or_none(old_original) == old_body


def _text_or_none(path: Path) -> str | None:
    """ファイルの中身を返却する。無ければ None。"""
    return path.read_text(encoding="utf-8") if path.exists() else None


def _original_missing(_folder: Path, _repository: Path) -> None:
    """原本のファイルを作らない。"""


def _user_file(folder: Path, repository: Path) -> None:
    """直下の CLAUDE.md を通常のファイルにする。"""
    write_original(repository)
    (folder / WORKSPACE_RULE_FILE).write_text("# 家計簿アプリ\n", encoding="utf-8")


def _other_link(folder: Path, repository: Path) -> None:
    """直下の CLAUDE.md を、ほかのファイルを指すリンクにする。"""
    write_original(repository)
    (repository / "other.md").write_text("# 別の決まり\n", encoding="utf-8")
    (folder / WORKSPACE_RULE_FILE).symlink_to(repository / "other.md")


def _claude_md_state(folder: Path) -> tuple[bool, Path | None, str | None]:
    """直下の CLAUDE.md の有無・リンクの向き先・中身を返却する。"""
    path = folder / WORKSPACE_RULE_FILE
    return path.exists(), path.readlink() if path.is_symlink() else None, _text_or_none(path)


@pytest.mark.parametrize(
    ("place", "reason"),
    [
        pytest.param(_original_missing, "original_missing", id="original-missing"),
        pytest.param(_user_file, "user_file", id="user-file"),
        pytest.param(_other_link, "other_link", id="other-link"),
    ],
)
def test_normal_when_workspace_rule_not_linkable(
    session_world: SessionWorld, place: Callable[[Path, Path], None], reason: str
) -> None:
    """原本が無いか、CLAUDE.md が利用者のファイルなら、変更せずに作成を続け、ログに記録する（正常系）。"""
    # 準備
    world = session_world
    repository = _start_with_repository(world)
    folder = _closed_workspace(world)
    place(folder, repository)
    before = _claude_md_state(folder)
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    # 検証
    assert (status, body["result"]) == (200, "opened"), body
    assert _claude_md_state(folder) == before
    original = repository / ORIGINAL_PATH
    wait_until(
        lambda: [
            line
            for line in world.servers[0].stderr_text().splitlines()
            if LINK_SKIPPED_EVENT in line and f"original={original} reason={reason}" in line
        ]
    )


def test_normal_when_migration_kept_files(session_world: SessionWorld) -> None:
    """改名しなかった CLAUDE.md と残っている rules.yaml を、応答と状態のフォルダの報告に載せる（正常系）。"""
    # 準備
    world = session_world
    world.start()
    folder = _closed_workspace(world)
    records = folder / ".mindstella"
    (records / "mindstella-version.ini").write_text("v0.14.0\n18\n", encoding="utf-8")
    kept = {folder / WORKSPACE_RULE_FILE: "# 家計簿アプリ\n", records / "rules.yaml": "rules:\n  - content: 案は 3 つまで\n"}
    for path, text in kept.items():
        path.write_text(text, encoding="utf-8")
    # 実行
    status, body = world.api("POST", "/workspaces", {"folder": str(folder)})
    report_path = world.state_root / "workspaces" / as_str(body["id"]) / "migration.json"
    report = report_path.read_bytes()
    again_status, again = world.api("POST", "/workspaces", {"folder": str(folder)})
    # 検証
    assert (status, body["result"]) == (200, "opened"), body
    files = as_dicts(as_dict(body["migration"])["kept_files"])
    assert [entry["path"] for entry in files] == ["CLAUDE.md", ".mindstella/rules.yaml"]
    assert all(entry["reason"] for entry in files)
    assert as_dict(cast("object", json.loads(report)))["kept_files"] == files
    assert {path: path.read_text(encoding="utf-8") for path in kept} == kept
    assert (again_status, again["migration"]) == (200, None), again
    assert report_path.read_bytes() == report
