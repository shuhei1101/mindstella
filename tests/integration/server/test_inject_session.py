"""セッションの値の注入（PreToolUse のフックの inject_session.py）の結合テスト。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from json_values import as_dict, as_str
from workspace_fixtures import REPO_ROOT

# `claude` の子としてフックを起動する関数（入力の JSON・環境変数を受け、フックの出力の JSON を返却する）
type RunHook = Callable[[str, dict[str, str]], dict[str, object]]

# PreToolUse のフックが呼ぶスクリプト
INJECT_SCRIPT = (
    REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts" / "inject_session.py"
)

# フックが受け継ぐ tmux のサーバーとペインの値
TMUX_VALUE = "/tmp/tmux-1000/default,1234,0"
TMUX_PANE_VALUE = "%3"

# 子プロセス 1 回を待つ上限秒数
COMMAND_TIMEOUT_SEC = 600

# Claude Code の代わりに起動するプロセスのコード。スクリプトを子として起動し、自分の PID・起動時刻（`/proc/{PID}/stat` の starttime）と子の出力を JSON で出す
CLAUDE_CODE = """\
import json, os, subprocess, sys
script, payload = sys.argv[1:3]
child = subprocess.run(
    [sys.executable, script], input=payload, capture_output=True, text=True, encoding="utf-8"
)
with open("/proc/%d/stat" % os.getpid(), encoding="utf-8") as stat:
    started = stat.read().rpartition(")")[2].split()[19]
print(json.dumps({
    "pid": os.getpid(),
    "started_at": started,
    "returncode": child.returncode,
    "stdout": child.stdout,
}))
"""


@pytest.fixture
def run_hook(tmp_path: Path) -> RunHook:
    """`claude` の名前のプロセスの子としてフックのスクリプトを起動し、結果を返却する関数を返却する。"""
    # 実行ファイルを `claude` という名前のリンクにして、`ps -o comm=` が claude になるプロセスを起動する
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.symlink_to(sys.executable)
    base_env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("TMUX", "TMUX_PANE", "CLAUDE_CONFIG_DIR")
    }

    def _run(payload: str, env: dict[str, str]) -> dict[str, object]:
        """payload を標準入力に引き渡してフックを起動し、Claude Code の代わりの PID と出力を返却する。"""
        completed = subprocess.run(
            [str(claude), "-c", CLAUDE_CODE, str(INJECT_SCRIPT), payload],
            env={**base_env, "PYTHONUTF8": "1", **env},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=COMMAND_TIMEOUT_SEC,
            check=True,
        )
        return as_dict(cast("object", json.loads(completed.stdout)))

    return _run


def _payload(cwd: Path, tool_input: dict[str, object]) -> str:
    """PreToolUse のフックの入力の JSON を返却する。"""
    return json.dumps(
        {"hook_event_name": "PreToolUse", "cwd": str(cwd), "tool_input": tool_input},
        ensure_ascii=False,
    )


def test_normal(tmp_path: Path, run_hook: RunHook) -> None:
    """tmux の中のセッションの値を `session` に入れた入力を返却する（正常系）。"""
    # 準備
    env = {"TMUX": TMUX_VALUE, "TMUX_PANE": TMUX_PANE_VALUE, "CLAUDE_CONFIG_DIR": str(tmp_path)}
    # 実行
    result = run_hook(_payload(tmp_path, {"workspace": "talk"}), env)
    # 検証
    assert result["returncode"] == 0
    output = as_dict(as_dict(cast("object", json.loads(as_str(result["stdout"]))))["hookSpecificOutput"])
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "allow"
    assert output["permissionDecisionReason"] != ""
    assert output["updatedInput"] == {
        "workspace": "talk",
        "session": {
            "cwd": str(tmp_path),
            "tmux": TMUX_VALUE,
            "tmux_pane": TMUX_PANE_VALUE,
            "claude_config_dir": str(tmp_path),
            "claude_pid": result["pid"],
            "claude_started_at": result["started_at"],
        },
    }


def test_normal_when_outside_tmux(tmp_path: Path, run_hook: RunHook) -> None:
    """`TMUX`・`TMUX_PANE` が無ければ、`cwd` と `claude_config_dir` だけを入れる（正常系）。"""
    # 実行
    result = run_hook(_payload(tmp_path, {"workspace": "talk"}), {})
    # 検証
    assert result["returncode"] == 0
    session = as_dict(as_dict(as_dict(cast("object", json.loads(as_str(result["stdout"]))))["hookSpecificOutput"])["updatedInput"])["session"]
    assert session == {"cwd": str(tmp_path), "claude_config_dir": str(Path.home() / ".claude")}


def test_normal_when_session_given(tmp_path: Path, run_hook: RunHook) -> None:
    """AI が `session` を書き込んで呼んでも、フックの値で置き換える（正常系）。"""
    # 実行
    result = run_hook(_payload(tmp_path, {"workspace": "talk", "session": {"cwd": "/etc"}}), {})
    # 検証
    assert result["returncode"] == 0
    session = as_dict(as_dict(as_dict(as_dict(cast("object", json.loads(as_str(result["stdout"]))))["hookSpecificOutput"])["updatedInput"])["session"])
    assert session["cwd"] == str(tmp_path)


def test_normal_when_input_invalid(run_hook: RunHook) -> None:
    """JSON でない入力では何も出さずに終わり、ツールの呼び出しを止めない（正常系）。"""
    # 実行
    result = run_hook("not json", {})
    # 検証
    assert (result["returncode"], result["stdout"]) == (0, "")
