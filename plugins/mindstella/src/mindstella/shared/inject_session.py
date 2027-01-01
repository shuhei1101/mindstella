"""PreToolUse のフックで、mindstella のツールを呼んだセッションの値をツールの入力の `session` に入れて返却する。

ツールを呼ぶたびにシステムの `python3` で起動するため、Python 3.8 で読み込める構文と標準ライブラリだけで書き込む。
使用方法（Claude Code がフックの入力の JSON を標準入力へ引き渡す）:
python3 entrypoints/inject_session.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, TextIO, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# 親をたどるときに Claude Code とみなす `ps -o comm=` の値
CLAUDE_COMMAND = "claude"

# フックのプロセスの親から `ps` でたどる段階の上限
PARENT_DEPTH_MAX = 32

# `CLAUDE_CONFIG_DIR` が無いか空のときの Claude Code の設定のフォルダ
DEFAULT_CONFIG_DIR = Path.home() / ".claude"

# 起動時刻の starttime を読み込む /proc（無い OS では `ps -o lstart=` を使用する）
PROC_DIR = Path("/proc")

# `/proc/{PID}/stat` のコマンドの名前を閉じる最後の `)` より後ろを空白で分けたときの、22 番目の欄 starttime の位置
STAT_STARTTIME_INDEX = 19

# これ以下の PID に着いたら、親をたどるのをやめる（init）
INIT_PID = 1

# 書き換えた入力での呼び出しを許可するときの理由（出力の permissionDecisionReason）
PERMISSION_REASON = "mindstella のツールの呼び出しにセッションの値を入れた"


def main(
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    environ: Mapping[str, str] | None = None,
    find_claude: Callable[[int], tuple[int, str] | None] | None = None,
) -> int:
    """フックの入力の `tool_input` の `session` を、このセッションの値で上書きした `updatedInput` を、`permissionDecision` の `allow` と一緒に出す。"""
    env = os.environ if environ is None else environ
    search = find_claude_process if find_claude is None else find_claude
    try:
        hook_input = cast("object", json.loads((sys.stdin if stdin is None else stdin).read()))
    except ValueError:
        hook_input = None
    # 読み込めない入力: ツールの呼び出しを止めないよう、何も出さずに終える
    if not isinstance(hook_input, dict):
        return 0
    # JSON のオブジェクトのキーは文字列
    fields = cast("dict[str, object]", hook_input)
    cwd = fields.get("cwd")
    tool_input = fields.get("tool_input")
    if not isinstance(cwd, str) or not isinstance(tool_input, dict):
        return 0

    # tmux の中だけ、入力を貼る先の Claude Code のプロセスを探す
    claude = search(os.getppid()) if _inside_tmux(env) else None
    updated = dict(cast("dict[str, object]", tool_input))
    session_id = fields.get("session_id")
    updated["session"] = build_session(
        cwd, env, claude, session_id=session_id if isinstance(session_id, str) else None
    )
    # 書き換えた入力のまま呼ばせるため allow を付ける（付けないと auto モードで拒否されうる）
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": PERMISSION_REASON,
            "updatedInput": updated,
        }
    }
    print(json.dumps(output, ensure_ascii=False), file=sys.stdout if stdout is None else stdout)
    return 0


def _inside_tmux(environ: Mapping[str, str]) -> bool:
    """`TMUX`・`TMUX_PANE` がどちらも空でなければ真を返却する。"""
    return bool(environ.get("TMUX")) and bool(environ.get("TMUX_PANE"))


def build_session(
    cwd: str,
    environ: Mapping[str, str],
    claude: tuple[int, str] | None,
    *,
    session_id: str | None = None,
) -> dict[str, object]:
    """作業フォルダ・環境変数・Claude Code のプロセス・セッションの ID から、ツールの引数 `session` の辞書を作る。"""
    config_dir = environ.get("CLAUDE_CONFIG_DIR") or ""
    session: dict[str, object] = {
        "cwd": cwd,
        "claude_config_dir": str(Path(config_dir).expanduser().absolute())
        if config_dir
        else str(DEFAULT_CONFIG_DIR),
    }
    # Claude Code のセッションの ID（MindStella のセッションに限るツールの確認に使用する）
    if session_id is not None:
        session["claude_session_id"] = session_id
    # tmux の外: 入力を貼る先を持たない
    if not _inside_tmux(environ):
        return session
    session["tmux"] = environ["TMUX"]
    session["tmux_pane"] = environ["TMUX_PANE"]
    # Claude Code のプロセスが見つかった: 終わったかを見分けるための PID と起動時刻を入れる
    if claude is not None:
        session["claude_pid"] = claude[0]
        session["claude_started_at"] = claude[1]
    return session


def find_claude_process(
    pid: int, run: Callable[..., Any] = subprocess.run, proc_dir: Path = PROC_DIR  # pyright: ignore[reportExplicitAny] subprocess.run を差し替える引数で、subprocess.run の多重定義の型を 1 つの Callable で表せない
) -> tuple[int, str] | None:
    """引き渡した PID から親へたどり、最初に名前が `CLAUDE_COMMAND` のプロセスの PID と起動時刻を返却する。"""
    current = pid
    for _ in range(PARENT_DEPTH_MAX):
        result = cast(
            "subprocess.CompletedProcess[str]",
            run(
                ["ps", "-o", "ppid=,comm=", "-p", str(current)],
                capture_output=True,
                text=True,
                check=False,
            ),
        )
        words = (result.stdout or "").split() if result.returncode == 0 else []
        # 親の PID とコマンドの名前がそろわない: 読み込めない
        if len(words) <= 1 or not words[0].isdigit():
            return None
        parent = int(words[0])
        command = Path(words[-1]).name
        if command == CLAUDE_COMMAND:
            started = process_started_at(current, run=run, proc_dir=proc_dir)
            return None if started is None else (current, started)
        # init に着いた: Claude Code の外から呼ばれている
        if parent <= INIT_PID:
            return None
        current = parent
    return None



def process_started_at(
    pid: int, run: Callable[..., Any] = subprocess.run, proc_dir: Path = PROC_DIR  # pyright: ignore[reportExplicitAny] subprocess.run を差し替える引数で、subprocess.run の多重定義の型を 1 つの Callable で表せない
) -> str | None:
    """同じ PID の再利用を見分ける、時計の補正で変わらない起動時刻の文字列を返却する。プロセスが無ければ None。"""
    # /proc がある: OS の起動からの clock ticks（`ps -o lstart=` は時計の補正で変わる）
    if proc_dir.is_dir():
        try:
            stat = (proc_dir / str(pid) / "stat").read_bytes()
        except OSError:
            return None
        # コマンドの名前は UTF-8 とは限らないため、バイト列のまま後ろの欄だけを取り出す
        fields = stat.rpartition(b")")[2].split()
        if len(fields) <= STAT_STARTTIME_INDEX:
            return None
        return fields[STAT_STARTTIME_INDEX].decode("ascii")
    result = cast(
        "subprocess.CompletedProcess[str]",
        run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, check=False),
    )
    started = " ".join((result.stdout or "").split())
    return started if result.returncode == 0 and started else None


def process_env_value(pid: int, name: str, *, proc_dir: Path = PROC_DIR) -> str | None:
    """プロセスの環境変数のうち、指定した 1 つの値のみを返却する。無いか空なら None、読み込めなければ OSError。"""
    wanted = os.fsencode(name)
    # `{名前}={値}` を NUL で区切った値
    for entry in (proc_dir / str(pid) / "environ").read_bytes().split(b"\0"):
        key, _, value = entry.partition(b"=")
        # 指定した変数: 空でなければ返却する
        if key == wanted:
            return value.decode("utf-8", errors="replace") or None
    return None
