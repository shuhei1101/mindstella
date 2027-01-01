"""inject_session.py（PreToolUse のフックでツールの引数 session にセッションの値を入れる）の単体テスト。"""

from __future__ import annotations

import ast
import io
import json
import subprocess
from pathlib import Path
from typing import cast

import pytest

from fakes import ignoring_args
from json_values import as_dict
from mindstella.shared import inject_session

# tmux の中のセッションの環境変数
TMUX_ENVIRON = {
    "TMUX": "/tmp/tmux-1000/default,1234,0",
    "TMUX_PANE": "%3",
    "CLAUDE_CONFIG_DIR": "/c",
}

# 見つけた Claude Code のプロセスの PID と起動時刻
CLAUDE_PROCESS = (42, "Mon Nov 2 10:00:00 2026")

# フックが受け取るツールの呼び出し（session は Claude が書き込んだ値で、フックが置き換える）
HOOK_INPUT = {"cwd": "/w", "tool_input": {"workspace": "talk", "session": {"cwd": "/etc"}}}


class _FindRecorder:
    """呼ばれた PID を記録し、決めたプロセスを返却する偽の find_claude。"""

    def __init__(self, result: tuple[int, str] | None) -> None:
        """返却するプロセス（見つからなければ None）を受け取る。"""
        self.calls: list[int] = []
        self._result = result

    def __call__(self, pid: int) -> tuple[int, str] | None:
        """PID を記録して、決めたプロセスを返却する。"""
        self.calls.append(pid)
        return self._result


class _PsRunner:
    """`ps -o ... -p {PID}` に、PID ごとに決めた行を返却する偽の run。"""

    def __init__(self, rows: dict[str, str], *, returncode: int = 0) -> None:
        """PID（文字列）→ 出力の行と、終了コードを受け取る。"""
        self.commands: list[list[str]] = []
        self._rows = rows
        self._returncode = returncode

    def __call__(self, command: list[str], **kwargs: object) -> subprocess.CompletedProcess[object]:
        """引数を記録し、`-p` の次の PID の行を返却する（text か encoding があれば文字列、無ければバイト列）。"""
        self.commands.append(command)
        line = self._rows.get(command[-1], "")
        is_text = bool(kwargs.get("text") or kwargs.get("encoding") or kwargs.get("universal_newlines"))
        stdout: object = line if is_text else line.encode("utf-8")
        return subprocess.CompletedProcess(args=command, returncode=self._returncode, stdout=stdout)


def _run_main(
    text: str, environ: dict[str, str], find_claude: _FindRecorder
) -> tuple[int, str]:
    """main を呼び、終了コードと標準出力を返却する。"""
    stdout = io.StringIO()
    code = inject_session.main(
        stdin=io.StringIO(text), stdout=stdout, environ=environ, find_claude=find_claude
    )
    return code, stdout.getvalue()


def test_main() -> None:
    """session を入れた updatedInput を出す（正常系）。"""
    # 準備
    find_claude = _FindRecorder(CLAUDE_PROCESS)
    # 実行
    code, out = _run_main(json.dumps(HOOK_INPUT), TMUX_ENVIRON, find_claude)
    # 検証
    output = as_dict(as_dict(cast("object", json.loads(out)))["hookSpecificOutput"])
    assert code == 0
    assert output["hookEventName"] == "PreToolUse"
    assert output["permissionDecision"] == "allow"
    assert output["permissionDecisionReason"] == "mindstella のツールの呼び出しにセッションの値を入れた"
    assert as_dict(output["updatedInput"])["workspace"] == "talk"
    assert as_dict(output["updatedInput"])["session"] == {
        "cwd": "/w",
        "claude_config_dir": "/c",
        "tmux": "/tmp/tmux-1000/default,1234,0",
        "tmux_pane": "%3",
        "claude_pid": 42,
        "claude_started_at": "Mon Nov 2 10:00:00 2026",
    }


def test_main_when_outside_tmux() -> None:
    """tmux の外では Claude Code のプロセスを探さない（正常系）。"""
    # 準備
    find_claude = _FindRecorder(CLAUDE_PROCESS)
    # 実行
    code, out = _run_main(json.dumps(HOOK_INPUT), {"CLAUDE_CONFIG_DIR": "/c"}, find_claude)
    # 検証
    session = as_dict(as_dict(as_dict(as_dict(cast("object", json.loads(out)))["hookSpecificOutput"])["updatedInput"])["session"])
    assert code == 0
    assert set(session) == {"cwd", "claude_config_dir"}
    assert find_claude.calls == []


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("not json", id="not_json"),
        pytest.param("[]", id="not_object"),
        pytest.param('{"cwd": "/w"}', id="no_tool_input"),
        pytest.param('{"cwd": 1, "tool_input": {}}', id="cwd_not_string"),
    ],
)
def test_main_when_input_invalid(text: str) -> None:
    """読み込めない入力では何も出さない（正常系）。"""
    # 準備
    find_claude = _FindRecorder(CLAUDE_PROCESS)
    # 実行
    code, out = _run_main(text, TMUX_ENVIRON, find_claude)
    # 検証
    assert code == 0
    assert out == ""


def test_main_when_old_syntax(plugin_dir: Path) -> None:
    """Python 3.8 の構文で読み込め、型注釈を実行時に評価しない（正常系）。"""
    # 準備
    source = (plugin_dir / "src" / "mindstella" / "shared" / "inject_session.py").read_text(encoding="utf-8")
    # 実行
    tree = ast.parse(source, feature_version=(3, 8))
    # 検証
    # 先頭は docstring で、その次の文が `from __future__ import annotations`
    statement = tree.body[1]
    assert isinstance(statement, ast.ImportFrom)
    assert statement.module == "__future__"
    assert len(statement.names) == 1
    assert statement.names[0].name == "annotations"


@pytest.mark.parametrize(
    ("environ", "claude", "expected"),
    [
        pytest.param(
            TMUX_ENVIRON,
            CLAUDE_PROCESS,
            {
                "cwd": "/w",
                "claude_config_dir": "/c",
                "tmux": "/tmp/tmux-1000/default,1234,0",
                "tmux_pane": "%3",
                "claude_pid": 42,
                "claude_started_at": "Mon Nov 2 10:00:00 2026",
            },
            id="inside_tmux",
        ),
        pytest.param(
            TMUX_ENVIRON,
            None,
            {
                "cwd": "/w",
                "claude_config_dir": "/c",
                "tmux": "/tmp/tmux-1000/default,1234,0",
                "tmux_pane": "%3",
            },
            id="claude_not_found",
        ),
        pytest.param(
            {**TMUX_ENVIRON, "TMUX_PANE": ""},
            CLAUDE_PROCESS,
            {"cwd": "/w", "claude_config_dir": "/c"},
            id="pane_empty",
        ),
        pytest.param({}, None, {"cwd": "/w", "claude_config_dir": "/h/.claude"}, id="nothing_set"),
    ],
)
def test_build_session(
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    claude: tuple[int, str] | None,
    expected: dict[str, object],
) -> None:
    """tmux の中と外で入れるキーを分ける（正常系）。"""
    # 準備（既定の設定のフォルダは読み込んだ時点のホームで決定するため、ホームと合わせて差し替える）
    monkeypatch.setattr(Path, "home", ignoring_args(lambda: Path("/h")))
    monkeypatch.setattr(inject_session, "DEFAULT_CONFIG_DIR", Path("/h") / ".claude")
    # 実行
    result = inject_session.build_session("/w", environ, claude)
    # 検証
    assert result == expected


def _write_stat(proc_dir: Path, pid: int, text: str | bytes) -> None:
    """偽の `/proc/{pid}/stat` を書き込む。"""
    (proc_dir / str(pid)).mkdir(parents=True)
    (proc_dir / str(pid) / "stat").write_bytes(text if isinstance(text, bytes) else text.encode())


def _make_proc(proc_dir: Path, stats: dict[int, str] | dict[int, bytes] | None) -> None:
    """stats が None でなければ偽の `/proc` を作り、PID ごとの stat を書き込む（None なら `/proc` を作らない）。"""
    if stats is None:
        return
    proc_dir.mkdir()
    for pid, text in stats.items():
        _write_stat(proc_dir, pid, text)


def test_find_claude_process(tmp_path: Path) -> None:
    """間に別のコマンドが挟まっても claude で止まる（正常系）。"""
    # 準備
    run = _PsRunner(
        {
            "100": "   90 bash\n",
            "90": "   80 claude-balancer\n",
            "80": "   70 /usr/bin/claude\n",
        }
    )
    _make_proc(
        tmp_path / "proc",
        {80: "80 (claude) S 70 80 80 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 5000 0 0\n"},
    )
    # 実行
    result = inject_session.find_claude_process(100, run=run, proc_dir=tmp_path / "proc")
    # 検証
    assert result == (80, "5000")


@pytest.mark.parametrize(
    ("rows", "returncode", "expected_calls"),
    [
        pytest.param({"100": "    1 bash\n"}, 0, 1, id="reached_init"),
        pytest.param({}, 1, 1, id="ps_failed"),
        pytest.param(
            {"100": "  100 bash\n"},
            0,
            inject_session.PARENT_DEPTH_MAX,
            id="depth_limit",
        ),
    ],
)
def test_find_claude_process_when_not_found(
    rows: dict[str, str], returncode: int, expected_calls: int, tmp_path: Path
) -> None:
    """見つからなければ None（正常系）。"""
    # 準備
    run = _PsRunner(rows, returncode=returncode)
    # 実行
    result = inject_session.find_claude_process(100, run=run, proc_dir=tmp_path)
    # 検証
    assert result is None
    assert len(run.commands) == expected_calls


@pytest.mark.parametrize(
    ("stats", "ps_output", "expected", "expected_calls"),
    [
        pytest.param(
            {40: b"40 (cl) a\xffude) S 1 40 40 0 -1 4194560 0 0 0 0 0 0 0 0 20 0 1 0 5000 0 0\n"},
            "",
            "5000",
            0,
            id="proc",
        ),
        pytest.param(None, "Mon Nov  2 10:00:00 2026\n", "Mon Nov 2 10:00:00 2026", 1, id="ps"),
    ],
)
def test_process_started_at(
    stats: dict[int, bytes] | None, ps_output: str, expected: str, expected_calls: int, tmp_path: Path
) -> None:
    """/proc があれば starttime、無ければ ps の lstart（正常系）。"""
    # 準備
    proc_dir = tmp_path / "proc"
    _make_proc(proc_dir, stats)
    run = _PsRunner({"40": ps_output})
    # 実行
    result = inject_session.process_started_at(40, run=run, proc_dir=proc_dir)
    # 検証
    assert result == expected
    assert len(run.commands) == expected_calls


@pytest.mark.parametrize(
    ("stats", "returncode"),
    [
        pytest.param({}, 0, id="stat_missing"),
        pytest.param(None, 1, id="ps_failed"),
    ],
)
def test_process_started_at_when_missing(
    stats: dict[int, str] | None, returncode: int, tmp_path: Path
) -> None:
    """プロセスが無ければ None（異常系）。"""
    # 準備
    proc_dir = tmp_path / "proc"
    _make_proc(proc_dir, stats)
    run = _PsRunner({}, returncode=returncode)
    # 実行
    result = inject_session.process_started_at(40, run=run, proc_dir=proc_dir)
    # 検証
    assert result is None


def test_build_session_when_session_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """Claude Code の session_id を claude_session_id に入れる（正常系）。"""
    # 準備
    monkeypatch.setattr(Path, "home", ignoring_args(lambda: Path("/h")))
    monkeypatch.setattr(inject_session, "DEFAULT_CONFIG_DIR", Path("/h") / ".claude")
    # 実行
    result = inject_session.build_session("/w", {}, None, session_id="abc")
    # 検証
    assert result == {
        "cwd": "/w",
        "claude_config_dir": "/h/.claude",
        "claude_session_id": "abc",
    }


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param(b"HOME=/h\0TARGET=a=b,c\0TOKEN=secret\0", "a=b,c", id="found"),
        pytest.param(b"HOME=/h\0TARGET_OTHER=x\0", None, id="not-found"),
        pytest.param(b"TARGET=\0", None, id="empty"),
        pytest.param(b"", None, id="no-environ"),
        pytest.param(b"TARGET=\xff\0", "\ufffd", id="not-utf8"),
    ],
)
def test_process_env_value(tmp_path: Path, environ: bytes, expected: str | None) -> None:
    """プロセスの環境変数のうち、指定した名前の値のみを返却する（正常系）。"""
    # 準備
    (tmp_path / "42").mkdir()
    (tmp_path / "42" / "environ").write_bytes(environ)
    # 実行
    result = inject_session.process_env_value(42, "TARGET", proc_dir=tmp_path)
    # 検証
    assert result == expected


def test_process_env_value_when_unreadable(tmp_path: Path) -> None:
    """プロセスが無ければ OSError（異常系）。"""
    # 実行・検証
    with pytest.raises(FileNotFoundError, match="environ"):
        inject_session.process_env_value(42, "TARGET", proc_dir=tmp_path)
