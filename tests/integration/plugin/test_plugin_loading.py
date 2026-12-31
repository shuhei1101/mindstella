"""プラグインの読み込み（plugins/mindstella/ の .claude-plugin/plugin.json・.mcp.json・hooks/・entrypoints/・schemas/・content/・LICENSE）の結合テスト。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import PORT_ENV, free_port

if TYPE_CHECKING:
    from conftest import RunClaude

PLUGIN_ID = "mindstella@mindstella"

# 取り込まれたプラグインのフォルダに無いこと（リポジトリの開発用のファイル）
OUTSIDE_PLUGIN_NAMES = ["dev", "docs", "tests", ".storybook", "package.json"]

# フックと起動スクリプトが起動するスクリプトの、プラグインのフォルダからのパス
PLUGIN_SCRIPT_PATTERN = re.compile(r"\$(?:\{CLAUDE_PLUGIN_ROOT\}|PLUGIN_DIR)/([\w/]+\.py)")

# 常駐サーバーへつなぐ MCP サーバーの設定
MCP_SERVER_CONFIG = {"type": "http", "url": "http://127.0.0.1:${MINDSTELLA_PORT:-8784}/mcp"}

# フックが呼ぶコマンド
RESET_UNREAD_COMMAND = (
    '"${MINDSTELLA_VENV:-$HOME/.mindmap/venv}/bin/python" '
    '"${CLAUDE_PLUGIN_ROOT}/entrypoints/reset_unread.py"'
)
ENSURE_SERVER_COMMAND = (
    'python3 "${CLAUDE_PLUGIN_ROOT}/entrypoints/ensure_server.py" --hook'
)
INJECT_SESSION_COMMAND = 'python3 "${CLAUDE_PLUGIN_ROOT}/entrypoints/inject_session.py"'

# Claude Code がフックを打ち切るまでの秒数の指定
HOOK_TIMEOUT_SEC = 600

# PreToolUse のフックを適用するツールの名前
INJECT_MATCHER = "mcp__plugin_mindstella_mindstella__.*"


def _find_installed_plugin(list_json: str) -> dict[str, object]:
    """claude plugin list --json の出力から mindstella@mindstella の行を取り出す。"""
    return next(plugin for plugin in as_dicts(cast("object", json.loads(list_json))) if plugin["id"] == PLUGIN_ID)


def _hook_events(details: str) -> list[str]:
    """claude plugin details の出力の部品の一覧から、hooks のイベントの名前を取り出す。"""
    match = re.search(r"Hooks \(\d+\)\s+([A-Za-z, ]+?)\s+\(", details)
    if match is None:
        msg = f"部品の一覧に hooks の行が無い: {details}"
        raise ValueError(msg)
    return [name.strip() for name in match.group(1).split(",")]


def _session_hook_command(event: str) -> str:
    """MindStella のセッションのフックのコマンド。"""
    return f'python3 "${{CLAUDE_PLUGIN_ROOT}}/entrypoints/session_hook.py" {event}'


def test_normal(run_claude: RunClaude, repo_root: Path) -> None:
    """プラグイン mindstella が、スキルを持たず、エージェントフローのフォルダと常駐サーバーへの接続の設定とフックを持って読み込まれる（正常系）。"""
    # 準備
    run_claude("plugin", "marketplace", "add", str(repo_root))

    # 実行
    run_claude("plugin", "install", PLUGIN_ID)
    plugin_list = run_claude("plugin", "list", "--json")
    details = run_claude("plugin", "details", PLUGIN_ID)

    # 検証
    installed = _find_installed_plugin(plugin_list.stdout)
    install_path = Path(str(installed["installPath"]))
    # claude plugin list で mindstella@mindstella が有効である
    assert installed["enabled"] is True
    # スキルのフォルダを持たず、起動専用のスクリプト・ソースコード・スキーマ・移し替えの手順・プレビュー・原本のフォルダを持つ
    assert not (install_path / "skills").exists()
    expected_dirs = ("entrypoints", "src/mindstella", "schemas", "migrations", "preview", "content")
    assert [name for name in expected_dirs if not (install_path / name).is_dir()] == []
    # フックと起動スクリプトが起動するスクリプトは、全て entrypoints/ にある
    launchers = "\n".join(
        (install_path / name).read_text(encoding="utf-8") for name in ("hooks/hooks.json", "bin/mindstella")
    ).replace("$ENTRYPOINTS_DIR/", "$PLUGIN_DIR/entrypoints/")
    launched = set(cast("list[str]", PLUGIN_SCRIPT_PATTERN.findall(launchers)))
    assert sorted(launched) == [
        "entrypoints/check_env.py",
        "entrypoints/ensure_server.py",
        "entrypoints/inject_session.py",
        "entrypoints/launch.py",
        "entrypoints/register.py",
        "entrypoints/reset_unread.py",
        "entrypoints/session_hook.py",
    ]
    assert [path for path in launched if not (install_path / path).is_file()] == []
    # content/agent-flows/ に 3 件のエージェントフローがある
    flows = sorted(
        as_str(as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["id"])
        for path in (install_path / "content" / "agent-flows").glob("*.yaml")
        if path.name != "project-index.yaml"
    )
    assert flows == ["mindstella/on-comment", "mindstella/record", "mindstella/startup"]
    # 取り込まれたプラグインのフォルダに config/defaults.yaml がある
    assert (install_path / "config" / "defaults.yaml").is_file()
    # 取り込まれたプラグインのフォルダに、実行の権限を持つ bin/mindstella がある
    assert os.access(install_path / "bin" / "mindstella", os.X_OK)
    # 取り込まれたプラグインのフォルダの直下に LICENSE があり、本文がリポジトリの直下の LICENSE と一致する
    assert (install_path / "LICENSE").is_file()
    assert (install_path / "LICENSE").read_bytes() == (repo_root / "LICENSE").read_bytes()
    # 取り込まれたプラグインのフォルダに .claude-plugin/plugin.json があり、リポジトリの開発用のファイルが無い
    assert (install_path / ".claude-plugin" / "plugin.json").is_file()
    assert [name for name in OUTSIDE_PLUGIN_NAMES if (install_path / name).exists()] == []
    # plugin.json が mcpServers を持たない
    manifest = as_dict(cast("object", json.loads(
        (install_path / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
    )))
    assert "mcpServers" not in manifest
    # 直下の .mcp.json が、常駐サーバーへ HTTP でつなぐ mindstella だけを持つ
    mcp = cast("object", json.loads((install_path / ".mcp.json").read_text(encoding="utf-8")))
    assert mcp == {"mcpServers": {"mindstella": MCP_SERVER_CONFIG}}
    # hooks/hooks.json が SessionStart の 3 つのコマンド、mindstella のツールの PreToolUse の 1 つ、
    # SessionEnd・UserPromptSubmit・Stop・StopFailure・Interrupt の MindStella のセッションのフックを持ち、PreCompact は持たない
    hooks = as_dict(as_dict(cast("object", json.loads((install_path / "hooks" / "hooks.json").read_text(encoding="utf-8"))))["hooks"])
    assert {
        event: [
            (group.get("matcher"), [hook["command"] for hook in as_dicts(group["hooks"])]) for group in as_dicts(groups)
        ]
        for event, groups in hooks.items()
    } == {
        "SessionStart": [
            (
                None,
                [
                    RESET_UNREAD_COMMAND,
                    ENSURE_SERVER_COMMAND,
                    _session_hook_command("session-start"),
                ],
            )
        ],
        "PreToolUse": [(INJECT_MATCHER, [INJECT_SESSION_COMMAND])],
        "SessionEnd": [(None, [_session_hook_command("session-end")])],
        "UserPromptSubmit": [(None, [_session_hook_command("prompt-submit")])],
        "Stop": [(None, [_session_hook_command("stop")])],
        "StopFailure": [(None, [_session_hook_command("stop-failure")])],
        "Interrupt": [(None, [_session_hook_command("interrupt")])],
    }
    # 上限は、延長の効かない SessionEnd と、通信しない PreToolUse を除いて 600 秒
    assert {
        event: {hook.get("timeout") for group in as_dicts(groups) for hook in as_dicts(group["hooks"])}
        for event, groups in hooks.items()
    } == {event: {None if event in ("SessionEnd", "PreToolUse") else HOOK_TIMEOUT_SEC} for event in hooks}
    assert sorted(_hook_events(details.stdout)) == sorted(hooks)
    # 待ち受けているプロセスの無いポートでは、claude mcp list の mindstella がつながらない
    port = free_port()
    listed = run_claude("mcp", "list", extra_env={PORT_ENV: str(port)}).stdout
    assert f"plugin:mindstella:mindstella: http://127.0.0.1:{port}/mcp (HTTP) - ✘" in listed
