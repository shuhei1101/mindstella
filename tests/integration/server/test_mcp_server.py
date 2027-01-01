"""MCP サーバーの起動（常駐サーバーとして起動したときの、ツールの一覧・結果とエラー・相対パス・終わり方・排他・待ち受けのポート）の結合テスト。"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import pytest
import yaml

from external_access_helpers import read_hook_lines, read_settled_hook_lines, recording_hook
from json_values import as_dict, as_dicts, as_list, as_str
from launch_fixtures import PLUGIN_DIR, copy_plugin
from mcp_prompt_helpers import schema_descriptions
from session_fixtures import SOURCE_DIR, wait_until
from workspace_fixtures import (
    LISTEN_HOST,
    PORT_ENV,
    PROJECT_INDEX_PORT_ENV,
    RECORD_DIR,
    REPO_ROOT,
    SERVER_SCRIPT,
    McpServer,
    free_port,
    is_listening,
    read_server_status,
    unreachable_port,
    write_yaml,
)

from .http_helpers import http_request

if TYPE_CHECKING:
    from mcp.types import ToolAnnotations

    from session_fixtures import SessionWorld
    from workspace_fixtures import MakeThread, SnapshotTree, WriteThreads

    from .fixture_types import MakeItem, MakeWorkspace, StartServer

# サーバーが名乗る名前
SERVER_NAME = "mindstella"

# `server_status` の結果を作ってから合図のファイルを作り、返すまでに 1 秒待つ常駐サーバー
# （1 秒は、MCP の応答のストリームが終了の合図を確認する間隔の 0.5 秒より長く、処理中のツールを待つ上限の 2 秒より短い値）
SLOW_TOOL_SCRIPT = textwrap.dedent(
    """\
    import sys
    import time
    from pathlib import Path

    sys.path.insert(0, {source_dir!r})
    from mindstella.server import server

    call_tool = server.call_tool


    def call_tool_slowly(handler, **options):
        result = call_tool(handler, **options)
        if (result.structured_content or {{}}).get("name") == server.SERVER_NAME:
            Path({called!r}).touch()
            time.sleep(1)
        return result


    server.call_tool = call_tool_slowly
    sys.exit(server.main())
    """
)

# 登録するツールの名前（インターフェース定義『MCP サーバーの起動』）
TOOL_NAMES = [
    "next_id",
    "update_settings",
    "create_preset",
    "update_preset",
    "delete_preset",
    "set_favorite",
    "register_external_doc",
    "unregister_external_doc",
    "adopt",
    "edit_option",
    "changes_since_read",
    "user_choices",
    "commit",
    "pending",
    "check",
    "export",
    "preview_url",
    "readme",
    "threads",
    "thread",
    "new_thread",
    "reply",
    "set_thread_status",
    "update_thread",
    "workspaces",
    "workspace",
    "create_workspace",
    "create_session",
    "sessions",
    "stop_session",
    "restart_session",
    "reconnect_mcp",
    "close_workspace",
    "reopen_workspace",
    "delete_workspace",
    "update_workspace",
    "add_allowed_operation",
    "allowed_operations",
    "remove_allowed_operation",
    "server_status",
    "server_stop",
]

# MCP の説明文のファイル（プラグインのフォルダからの位置）
MCP_PROMPT_PATH = Path("content") / "prompts" / "mcp" / "mindstella.yaml"

# 待ち受けられずに終わる常駐サーバーを待つ上限秒数
EXIT_WAIT_SEC = 60

# プレビューの画面のパス
PREVIEW_PAGE = "/"

# 終了時のフックを引き渡す環境変数
STOP_HOOK_ENV = "MINDSTELLA_PREVIEW_STOP_HOOK"

# 2 つのプロセスがそれぞれ案を追加する検討事項の件数
EDITS_PER_PROCESS = 20

# 案を追加する検討事項の数（2 つのプロセスの合計）
DECISION_COUNT = 40

# 同時に呼ぶ前に書き込む検討事項の件数
DECISION_ADDED = 2

# 同じツールを同時に呼ぶ回数
REPEAT_COUNT = 5

# 追加する案
NEW_OPTION: dict[str, object] = {"content": "案 B"}


def _run_server(port: str, script: Path = SERVER_SCRIPT) -> subprocess.CompletedProcess[str]:
    """`MINDSTELLA_PORT` に port を引き渡して script の常駐サーバーを起動し、終わるまで待つ。"""
    with unreachable_port() as project_index_port:
        return subprocess.run(
            [sys.executable, str(script)],
            env={
                **os.environ,
                "PYTHONUTF8": "1",
                PORT_ENV: port,
                PROJECT_INDEX_PORT_ENV: project_index_port,
            },
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=EXIT_WAIT_SEC,
            check=False,
        )


def _load_yaml(path: Path) -> dict[str, object]:
    """YAML のファイルを読み込む。"""
    return as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))


def _prompt_text(node: dict[str, object]) -> str:
    """説明文のファイルの項目の本文を返却する。"""
    return as_str(as_dicts(node["texts"])[0]["text"])


def _prompt_descriptions(node: dict[str, object], key: str, path: str) -> dict[str, object]:
    """説明文のファイルの項目の `key` にある引数と入れ子の項目の、パス → 本文を返却する。"""
    result: dict[str, object] = {}
    for name, value in as_dict(node.get(key, {})).items():
        child = as_dict(value)
        result[f"{path}.{name}"] = _prompt_text(child)
        result |= _prompt_descriptions(child, "properties", f"{path}.{name}")
    return result


def _design_annotations(name: str) -> tuple[object, object, object]:
    """ツールのインターフェース定義の、タイトル・読み取りのみ・破壊的の値を返却する。読み取りのみのツールの破壊的は None。"""
    tools = as_dicts(_load_yaml(REPO_ROOT / "docs" / "mcp-server" / "MCP-1141-1.yaml")["tools"])
    interfaces = {as_str(tool["name"]): as_str(tool["interface"]).removesuffix("#") for tool in tools}
    design = _load_yaml(REPO_ROOT / "docs" / "interface" / f"{interfaces[name]}.yaml")
    return design["title"], design["read_only"], design.get("destructive")


def _listed_annotations(tool: dict[str, object]) -> tuple[object, object, object]:
    """ツールの一覧の、タイトル・`readOnlyHint`・`destructiveHint` の値を返却する。"""
    annotations = cast("ToolAnnotations", tool["annotations"])
    return tool["title"], annotations.read_only_hint, annotations.destructive_hint


def _edit_many(server: McpServer, root: Path, first: int, errors: list[str]) -> None:
    """D-{first} から EDITS_PER_PROCESS 件の検討事項へ案 B を追加し、エラーになった本文を errors に集める。"""
    for number in range(first, first + EDITS_PER_PROCESS):
        result = server.call(
            "edit_option",
            workspace=str(root),
            id=f"D-{number}",
            action="add",
            key="B",
            option=NEW_OPTION,
        )
        if result.is_error:
            errors.append(result.text)


def test_normal(start_server: StartServer) -> None:
    """起動したサーバーがツールの一覧を返却する（正常系）。"""
    # 準備
    server = start_server()
    # 実行
    tools = server.list_tools()
    # 検証
    assert server.server_name == SERVER_NAME
    assert [tool["name"] for tool in tools] == TOOL_NAMES
    assert all("session" in as_dict(as_dict(tool["inputSchema"])["properties"]) for tool in tools)
    assert all("session" not in as_list(as_dict(tool["inputSchema"]).get("required", [])) for tool in tools)
    assert [
        tool["name"] for tool in tools if "workspace" not in as_list(as_dict(tool["inputSchema"]).get("required", []))
    ] == [
        "workspaces",
        "workspace",
        "create_workspace",
        "create_session",
        "sessions",
        "stop_session",
        "restart_session",
        "reconnect_mcp",
        "close_workspace",
        "reopen_workspace",
        "delete_workspace",
        "update_workspace",
        "add_allowed_operation",
        "allowed_operations",
        "remove_allowed_operation",
        "server_status",
        "server_stop",
    ]
    # instructions と、全てのツール・引数・入れ子の項目の説明が、説明文のファイルと一致する
    prompts = _load_yaml(PLUGIN_DIR / MCP_PROMPT_PATH)
    texts = {name: as_dict(node) for name, node in as_dict(prompts["tools"]).items()}
    assert server.client.instructions == _prompt_text(as_dict(prompts["instructions"]))
    assert {as_str(tool["name"]): tool["description"] for tool in tools} == {name: _prompt_text(node) for name, node in texts.items()}
    # 全てのツールのタイトルと注釈が、ツールのインターフェース定義と一致する
    assert {name: _listed_annotations(tool) for name, tool in zip(TOOL_NAMES, tools, strict=True)} == {
        name: _design_annotations(name) for name in TOOL_NAMES
    }
    for tool in tools:
        name = as_str(tool["name"])
        assert schema_descriptions(as_dict(tool["inputSchema"]), name) == _prompt_descriptions(texts[name], "args", name)


def test_normal_when_launch_arguments(start_server: StartServer) -> None:
    """restart_session は省ける真偽の resume を、create_workspace・update_workspace は省ける文字列の並びの system_prompt_files を受ける（正常系）。"""
    # 準備
    server = start_server()
    # 実行
    schemas = {tool["name"]: as_dict(tool["inputSchema"]) for tool in server.list_tools()}
    # 検証
    restart = schemas["restart_session"]
    assert "resume" in as_dict(restart["properties"])
    assert "resume" not in as_list(restart.get("required", []))
    assert "boolean" in json.dumps(as_dict(restart["properties"])["resume"])
    for name in ("create_workspace", "update_workspace"):
        schema = schemas[name]
        assert "system_prompt_files" in as_dict(schema["properties"])
        assert "system_prompt_files" not in as_list(schema.get("required", []))


def test_normal_when_tool_fails(tmp_path: Path, start_server: StartServer) -> None:
    """ワークスペースが無いフォルダを引き渡すと、ツールのエラーで返却してサーバーは動き続ける（正常系）。"""
    # 準備
    server = start_server()
    root = tmp_path / "empty"
    root.mkdir()
    # 実行
    result = server.call("pending", workspace=str(root))
    tools = server.list_tools()
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: ")
    assert str(root) in result.text
    assert "Traceback" not in result.text
    assert [tool["name"] for tool in tools] == TOOL_NAMES


def test_normal_when_argument_missing(start_server: StartServer) -> None:
    """要る引数が無いと、引数の誤りのツールのエラーで返却する（正常系）。"""
    # 準備
    server = start_server()
    # 実行
    result = server.call("pending")
    # 検証
    assert result.is_error is True
    assert "workspace" in result.text


def test_normal_when_relative_path_with_session(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """2 つのクライアントが別々の作業フォルダを `session` で引き渡すと、同じ相対パスがそれぞれの作業フォルダのワークスペースを指す（正常系）。"""
    # 準備
    make_workspace(make_item("D-1"), name="a/talk")
    make_workspace(make_item("D-2"), name="b/talk")
    server = start_server()
    first = server.client
    second = server.connect()
    # 実行
    first_result = first.call(
        "next_id", workspace="talk", kind="decisions", session={"cwd": str(tmp_path / "a")}
    )
    second_result = second.call(
        "next_id", workspace="talk", kind="decisions", session={"cwd": str(tmp_path / "b")}
    )
    # 検証
    assert first_result.is_error is False, first_result.text
    assert first_result.data is not None
    assert first_result.data["ids"] == ["D-2"]
    assert second_result.is_error is False, second_result.text
    assert second_result.data is not None
    assert second_result.data["ids"] == ["D-3"]


def test_normal_when_relative_path_without_session(
    tmp_path: Path, make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """`session` を引き渡さずに相対パスを引き渡すと、引数の誤りのツールのエラーで返却する（正常系）。"""
    # 準備
    make_workspace(make_item("D-1"), name="talk")
    server = start_server(cwd=tmp_path)
    # 実行
    result = server.call("pending", workspace="talk")
    # 検証
    assert result.is_error is True
    assert result.text.startswith("エラー: 引数の誤り: workspace: ")
    assert "絶対パスで渡してください" in result.text
    assert "D-1" not in result.text


def test_normal_when_two_processes_write(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """2 つのプロセスが同じワークスペースへ同時に書き込んでも、どちらの書き換えも失わない（正常系）。"""
    # 準備
    root = make_workspace(*[make_item(f"D-{number}") for number in range(1, DECISION_COUNT + 1)])
    first = start_server()
    second = start_server()
    errors: list[str] = []
    threads = [
        threading.Thread(target=_edit_many, args=(server, root, start, errors))
        for server, start in ((first, 1), (second, EDITS_PER_PROCESS + 1))
    ]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 検証
    assert errors == []
    items = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))[
        "items"
    ])
    assert {item["id"]: [option["key"] for option in as_dicts(item["options"])] for item in items} == {
        f"D-{number}": ["A", "B"] for number in range(1, DECISION_COUNT + 1)
    }


def test_normal_when_sigterm(
    tmp_path: Path, make_workspace: MakeWorkspace, start_server: StartServer
) -> None:
    """SIGTERM を受けると、終了時のフックを呼び、配信を止めて終わる（正常系）。"""
    # 準備
    root = make_workspace(name="家計簿")
    record = tmp_path / "stop-hook.txt"
    server = start_server(extra_env={STOP_HOOK_ENV: recording_hook(record)})
    url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    parts = urlsplit(url)
    # 実行
    server.process.send_signal(signal.SIGTERM)
    exit_code = server.wait_exit()
    # 検証
    assert exit_code == 0
    assert is_listening(server.port) is False
    with pytest.raises(OSError, match=r"."):
        http_request(url)
    assert read_settled_hook_lines(record) == [f"{parts.port} 家計簿 {parts.path}"]
    assert read_hook_lines(record) == [f"{parts.port} 家計簿 {parts.path}"]


def test_normal_when_sigterm_during_tool(tmp_path: Path, start_server: StartServer) -> None:
    """処理中のツールの結果を返してから終わる（正常系）。"""
    # 準備
    script, called = tmp_path / "slow_tool_server.py", tmp_path / "tool-called"
    text = SLOW_TOOL_SCRIPT.format(source_dir=str(SOURCE_DIR), called=str(called))
    script.write_text(text, encoding="utf-8")
    server = start_server(script=script)
    # 実行
    with ThreadPoolExecutor() as pool:
        calling = pool.submit(server.call, "server_status")
        wait_until(called.exists)
        server.process.send_signal(signal.SIGTERM)
        exit_code = server.wait_exit()
        result = calling.result()
    # 検証
    assert as_dict(result.data)["name"] == SERVER_NAME
    assert exit_code == 0


def test_normal_when_client_disconnects(
    make_workspace: MakeWorkspace, start_server: StartServer
) -> None:
    """プレビューの URL を受けたクライアントが切れても、常駐サーバーと配信は止まらない（正常系）。"""
    # 準備
    root = make_workspace()
    server = start_server()
    url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    # 実行
    server.client.close()
    page = http_request(url, PREVIEW_PAGE)
    # 検証
    assert server.process.poll() is None
    assert read_server_status(server.port) is not None
    assert page.status == 200


def test_normal_when_read_only_tools_called_concurrently(
    session_world: SessionWorld,
    make_item: MakeItem,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    snapshot_tree: SnapshotTree,
) -> None:
    """読み取りのみのツールを同時に呼んでも、順に呼んだ場合と同じ結果を返却し、記録を変えない（正常系）。"""
    # 準備
    client = session_world.start().client
    workspace_id = session_world.create_workspace()["id"]
    root = session_world.folder()
    write_yaml(root / RECORD_DIR / "decisions.yaml", {"items": [make_item("D-1"), make_item("D-2")]})
    write_threads(root, make_thread("TH-1"))
    # 書き込んだ検討事項を、常駐サーバーの変更の検知が履歴に記録し終えるまで待つ
    history = root / RECORD_DIR / "history.yaml"
    wait_until(lambda: history.is_file() and "D-2" in history.read_text(encoding="utf-8"))
    wait_until(lambda: len(as_list(as_dict(client.call("pending", workspace=str(root)).data)["added"])) == DECISION_ADDED)
    calls: list[tuple[str, dict[str, object]]] = [
        ("user_choices", {"workspace": str(root)}),
        ("pending", {"workspace": str(root)}),
        ("check", {"workspace": str(root)}),
        ("threads", {"workspace": str(root)}),
        ("workspaces", {}),
        ("workspace", {"workspace_id": workspace_id}),
        ("sessions", {"workspace_id": workspace_id}),
        ("allowed_operations", {}),
        ("server_status", {}),
    ]
    next_id: tuple[str, dict[str, object]] = ("next_id", {"workspace": str(root), "kind": "decisions"})
    read_only = {as_str(tool["name"]) for tool in client.list_tools() if _listed_annotations(tool)[1] is True}
    records = snapshot_tree(root)
    # 実行
    in_order = [client.call_together(call)[0] for call in calls]
    together = client.call_together(*calls * REPEAT_COUNT, *[next_id] * REPEAT_COUNT)
    # 検証（読み取りのみのツールを全て呼んでいる）
    assert {name for name, _arguments in [*calls, next_id]} == read_only
    # 検証（next_id を除く結果が、順に呼んだ結果と一致する）
    assert [result.text for result in [*in_order, *together] if result.is_error] == []
    assert together[:-REPEAT_COUNT] == in_order * REPEAT_COUNT
    # 検証（next_id の ID が全て異なる）
    ids = [as_str(as_list(as_dict(result.data)["ids"])[0]) for result in together[-REPEAT_COUNT:]]
    assert len(set(ids)) == REPEAT_COUNT
    assert snapshot_tree(root) == records


def test_error_when_port_in_use() -> None:
    """`MINDSTELLA_PORT` のポートで待ち受けられないと、使用されているポートを示して終わる（異常系）。"""
    # 準備
    port = free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind((LISTEN_HOST, port))
        holder.listen()
        # 実行
        completed = _run_server(str(port))
        # 検証
        assert completed.returncode == 1
        assert f"ポート {port} は別のプロセスが使っています" in completed.stderr
        assert "MINDSTELLA_PORT で別のポートを渡してください" in completed.stderr
        assert is_listening(port) is True


def test_error_when_port_invalid() -> None:
    """`MINDSTELLA_PORT` が 1〜65535 の整数でないと、値を示して終わる（異常系）。"""
    # 実行
    completed = _run_server("abc")
    # 検証
    assert completed.returncode == 1
    assert "MINDSTELLA_PORT の値 abc は誤りです" in completed.stderr


def test_error_when_defaults_invalid(tmp_path: Path) -> None:
    """既定値のファイルのキーが無ければ、待ち受けずにファイルとキーを示して終わる（異常系）。"""
    # 準備
    plugin = copy_plugin(tmp_path / "plugin")
    defaults = plugin / "config" / "defaults.yaml"
    data = _load_yaml(defaults)
    del as_dict(as_dict(data["tmux"])["command"])["timeout_sec"]
    defaults.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    port = free_port()
    # 実行
    result = _run_server(str(port), plugin / "entrypoints" / "server.py")
    # 検証
    assert result.returncode == 1
    assert "defaults.yaml" in result.stderr
    assert "tmux.command.timeout_sec" in result.stderr
    assert is_listening(port) is False


def test_error_when_mcp_prompt_invalid(tmp_path: Path) -> None:
    """MCP の説明文のファイルに不足があれば、待ち受けずにファイルとツール・引数を示して終わる（異常系）。"""
    # 準備
    plugin = copy_plugin(tmp_path / "plugin")
    prompt = plugin / MCP_PROMPT_PATH
    data = _load_yaml(prompt)
    del as_dict(as_dict(as_dict(data["tools"])["next_id"])["args"])["kind"]
    prompt.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    port = free_port()
    # 実行
    result = _run_server(str(port), plugin / "entrypoints" / "server.py")
    # 検証
    assert result.returncode == 1
    assert str(prompt) in result.stderr
    assert "next_id" in result.stderr
    assert "kind" in result.stderr
    assert is_listening(port) is False
