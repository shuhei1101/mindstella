"""MindStella のセッションのフックで、出来事を常駐サーバーへ送信し、SessionStart では再開の状況を注入する。

依存が全て入る前のシステムの `python3` で起動するため、Python 3.8 で読み込める構文と標準ライブラリだけで書き込む。
環境変数 `MINDSTELLA_SESSION` が無い通常のセッションでは何もしない。
使用方法（Claude Code がフックの入力の JSON を標準入力へ引き渡す）:
python3 entrypoints/session_hook.py {session-start | session-end | prompt-submit | stop | stop-failure | interrupt}
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, cast

from mindstella.launch.check_env import default_venv_dir, venv_python_path
from mindstella.shared import wait_limits
from mindstella.shared.inject_session import find_claude_process, process_env_value
from mindstella.shared.plugin_paths import ENTRYPOINTS_DIR
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from http.client import HTTPResponse
    from typing import Protocol

    class PostEvent(Protocol):
        """出来事を常駐サーバーへ送信し、応答を返却する関数。"""

        def __call__(
            self, port: int, session_id: str, body: dict[str, object], /, *, timeout: float
        ) -> dict[str, object]:
            """`timeout` 秒で打ち切る。"""
            ...

    class RequestResume(Protocol):
        """再開の状況を取得する関数。"""

        def __call__(self, port: int, session_id: str, source: str, /, *, timeout: float) -> dict[str, object]:
            """`timeout` 秒で打ち切る。"""
            ...

    class PostReadPoint(Protocol):
        """前回参照した時点を進める関数。"""

        def __call__(self, port: int, session_id: str, until_seq: int, /, *, timeout: float) -> None:
            """`timeout` 秒で打ち切る。"""
            ...

# 常駐サーバーがホームの設定の値を引き渡す、待ちの上限の環境変数（出来事の送信・再開の状況の取得・注入文の作成）
_POST_ENV = "MINDSTELLA_HOOK_POST_TIMEOUT"
_RESUME_ENV = "MINDSTELLA_HOOK_RESUME_TIMEOUT"
_PROMPT_ENV = "MINDSTELLA_HOOK_PROMPT_TIMEOUT"

# 再開の状況を取れないときに、決まりと文書の注入文を作るスクリプト（仮想環境の Python で起動する）
FALLBACK_SCRIPT = ENTRYPOINTS_DIR / "resume_fallback.py"

# claude-balancer の exec が Claude Code のプロセスに引き渡す OpenTelemetry の属性の環境変数
_OTEL_ATTRIBUTES_ENV = "OTEL_RESOURCE_ATTRIBUTES"

# 属性のうち、claude-balancer が貸したアカウント名のキー
_BALANCER_ACCOUNT_KEY = "claude_balancer.account"

# コマンドの引数から本文の `event` への対応
EVENTS = {
    "session-start": "session_start",
    "session-end": "session_end",
    "prompt-submit": "prompt_submit",
    "stop": "stop",
    "stop-failure": "stop_failure",
    "interrupt": "interrupt",
}

# フックの入力から本文へコピーするキー
_FORWARDED_KEYS = ("source", "reason", "error", "prompt_id")

# Stop のフックの入力から、受けた値のまま本文へコピーするキー（待っている作業・終了を止めた後の応答か・モデルとコンテキストの上限）
_STOP_KEYS = ("background_tasks", "session_crons", "stop_hook_active", "model", "context_window")

# UserPromptSubmit の prompt のうち、予約と照合するために送信する先頭の文字数
_PROMPT_HEAD_CHARS = 1000

# バックグラウンドタスクの完了の通知（途中の出力の通知は status を持たない。summary より後は作業の出力を含むため参照しない）
_TASK_NOTICE = re.compile(
    r"\s*<task-notification>\s*<task-id>([^<]+)</task-id>(?:(?!<summary>|<result>).)*?<status>", re.DOTALL
)

# サブエージェントの完了の通知（途中の報告は、次の行が異なる）
_AGENT_NOTICE = re.compile(r'\s*<agent-message from="([^"]+)"[^>]*>\s*\[Subagent hand-back\]')

# SessionStart の出力のフックの名前
_SESSION_START_HOOK = "SessionStart"

# 再開の状況を取れず、決まりと文書の注入文も作れないときだけ注入する行（`{flow}` の行は進め方の文書があるときだけ入れる）
FALLBACK_LINES = (
    "MindStella のセッションを{trigger}しました。再開の状況を取得できなかったため、状況は含みません。",
    "進め方の文書: {flow}",
    "エージェントフロー mindstella/startup を参照して先に進めてください。",
)

# 上の行の後ろに加える、MCP サーバーへの接続をやり直す案内（プロンプトファイル session-start の部品 guide と同じ文）
RECONNECT_GUIDE = (
    "MCP サーバーのツールを使用できない場合は、Bash で `mindstella session reconnect-mcp` を、"
    "時間切れを 600 秒（timeout: 600000）にして実行すると、このセッションの接続をやり直せます。"
)

# 進め方の文書の行（FALLBACK_LINES の 2 行目）
_FLOW_LINE_INDEX = 1

# 上の行を注入する圧縮のときだけ、FALLBACK_LINES の後ろに加える 1 行
COMPACT_REREAD_LINE = "圧縮でこれまでの指示が要約されています。進め方の文書とエージェントフローを参照し直してから作業を続けてください。"

# 契機の source → 注入する行の契機の言葉（ほかの source は再開）
_TRIGGER_WORDS = {"startup": "起動", "compact": "圧縮"}

# 代理を通さずに 127.0.0.1 へつなぐ開き方
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    event: str


def main(
    argv: list[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    post: PostEvent | None = None,
    resume: RequestResume | None = None,
    advance: PostReadPoint | None = None,
    render: Callable[[str, Mapping[str, str]], str] | None = None,
) -> int:
    """`MINDSTELLA_SESSION` があれば出来事を送信し、SessionStart では再開の状況を注入して前回参照した時点を進める。待ちの上限の環境変数が誤っていれば 1、ほかの結末は 0 を返却する。"""
    env = os.environ if environ is None else environ
    out = sys.stdout if stdout is None else stdout
    draw = render_fallback if render is None else render
    parser = argparse.ArgumentParser(
        description="MindStella のセッションの出来事を常駐サーバーへ送る"
    )
    parser.add_argument("event")
    args = parser.parse_args(argv, namespace=_CliArgs())
    raw = (sys.stdin if stdin is None else stdin).read()
    # 知らない出来事（前のバージョンの hooks.json が登録した pre-compact など）: 終了コード 2 はフックの操作を止めるため、1 行だけ残して 0 で終える
    if args.event not in EVENTS:
        print(f"[mindstella] 知らない出来事のため送信しません（{args.event}）", file=sys.stderr)
        return 0
    session_id = env.get("MINDSTELLA_SESSION")
    # 通常のセッション: 入力を読み捨てて何もしない
    if not session_id:
        return 0
    # 待ちの上限を検証する（誤っていれば、既定値へ切り替えずに理由を示す）
    try:
        post_sec = wait_limits.env_sec(env, _POST_ENV)
        resume_sec = wait_limits.env_sec(env, _RESUME_ENV)
        wait_limits.env_sec(env, _PROMPT_ENV)
        post_env = _POST_ENV
        # 終了の送信は、Claude Code がフックを打ち切る前に終える（短くした場合は、原因の環境変数を示す）
        if EVENTS[args.event] == "session_end" and (end_sec := wait_limits.session_end_sec(env)) < post_sec:
            post_sec, post_env = end_sec, wait_limits.SESSION_END_LIMIT_ENV
    except wait_limits.WaitLimitError as error:
        print(f"[mindstella] {error}", file=sys.stderr)
        return 1
    send = functools.partial(post_event if post is None else post, timeout=post_sec)
    fetch = functools.partial(request_resume if resume is None else resume, timeout=resume_sec)
    move = functools.partial(post_read_point if advance is None else advance, timeout=post_sec)
    try:
        loaded = cast("object", json.loads(raw))
    except ValueError:
        loaded = {}
    # JSON のオブジェクトのキーは文字列
    hook_input = cast("dict[str, object]", loaded) if isinstance(loaded, dict) else {}

    body = _build_body(EVENTS[args.event], hook_input, env)
    port = _read_port(env)
    # 出来事の応答（取得できなければ None）
    received: dict[str, object] | None = None
    try:
        received = send(port, session_id, body)
    except (OSError, ValueError) as error:
        # 常駐サーバーへ送信できない: 会話を止めずに 1 行だけ残す
        print(
            f"[mindstella] 常駐サーバーへ出来事を送信できません（{body['event']}）: "
            f"{_failure_text(error, post_sec, post_env)}",
            file=sys.stderr,
        )
    # 子の Claude（起動元の環境変数を引き継いだ別の Claude Code）: 起動元向けの状況を注入しない
    if received is not None and received.get("child_claude"):
        return 0
    # 届いた通知のコメントを取り込まずに応答を終えようとした: 終了を止めて、残っている件数を伝える
    block_reason = None if received is None else received.get("block_reason")
    if body["event"] == "stop" and isinstance(block_reason, str) and block_reason:
        out.write(json.dumps({"decision": "block", "reason": block_reason}, ensure_ascii=False))
        return 0
    source = str(hook_input.get("source") or "")
    # SessionStart で fork でない: 再開の状況を注入する
    if body["event"] == "session_start" and source != "fork":
        # 応答を取得できない: 子の Claude かが分からないため、起動元の前回参照した時点を進めない
        _inject(out, port, session_id, source, env, fetch, None if received is None else move, draw)
    return 0


def _inject(
    out: TextIO,
    port: int,
    session_id: str,
    source: str,
    environ: Mapping[str, str],
    fetch: Callable[[int, str, str], dict[str, object]],
    move: Callable[[int, str, int], None] | None,
    draw: Callable[[str, Mapping[str, str]], str],
) -> None:
    """再開の状況の注入文を書き込み、収まる状況のときだけ前回参照した時点を進める（`move` が None なら進めない）。"""
    status: dict[str, object] | None
    try:
        status = fetch(port, session_id, source)
    except (OSError, ValueError) as error:
        # 状況を取れない: 決まりと文書だけを注入し、時点を進めない
        print(f"[mindstella] 再開の状況を取得できません: {_failure_text(error, wait_limits.env_sec(environ, _RESUME_ENV), _RESUME_ENV)}", file=sys.stderr)
        status = None
    context = status["context"] if status is not None else _context_without_status(source, environ, draw)
    out.write(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": _SESSION_START_HOOK,
                    "additionalContext": context,
                }
            },
            ensure_ascii=False,
        )
    )
    out.flush()
    # 収まらない変更が無い: 注入を書き込み終えた後に前回参照した時点を進める
    if (
        move is not None
        and status is not None
        and not status.get("changed_more")
        and not status.get("removed_more")
    ):
        try:
            move(port, session_id, int(str(status["until_seq"])))
        except (OSError, ValueError) as error:
            print(f"[mindstella] 前回参照した時点を進められません: {error}", file=sys.stderr)


def _context_without_status(
    source: str, environ: Mapping[str, str], draw: Callable[[str, Mapping[str, str]], str]
) -> str:
    """決まりと文書の注入文を返却する。作れなければ、標準ライブラリだけで組み立てる短い文にする。"""
    try:
        return draw(source, environ)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        print(f"[mindstella] 決まりと文書の注入文を作れません: {error}", file=sys.stderr)
        return fallback_context(source, environ.get("MINDSTELLA_FLOW") or None)


def render_fallback(source: str, environ: Mapping[str, str]) -> str:
    """仮想環境の Python で `FALLBACK_SCRIPT` を起動し、標準出力の注入文を返却する（`MINDSTELLA_HOOK_PROMPT_TIMEOUT` の値で打ち切る）。"""
    venv_dir = environ.get("MINDSTELLA_VENV")
    python = venv_python_path(Path(venv_dir).expanduser() if venv_dir else default_venv_dir())
    # 標準エラーはつながず、続けられた失敗の理由をフックの標準エラーへそのまま出させる
    done = subprocess.run(
        [str(python), str(FALLBACK_SCRIPT), source],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        encoding="utf-8",
        env={**environ, "PYTHONUTF8": "1"},
        timeout=wait_limits.env_sec(environ, _PROMPT_ENV),
        check=True,
    )
    context = done.stdout.strip()
    # 何も出力しない: 注入する文が無い
    if not context:
        msg = "注入文が空です"
        raise ValueError(msg)
    return context


def post_event(port: int, session_id: str, body: dict[str, object], *, timeout: float) -> dict[str, object]:
    """`POST /_admin/sessions/{session}/events` に JSON を送信し、応答の JSON を返却する（`timeout` 秒で打ち切る）。"""
    result = _post_json(port, f"/_admin/sessions/{session_id}/events", body, timeout=timeout)
    # オブジェクトでない応答では、記録されたかが分からない
    if not isinstance(result, dict):
        msg = "出来事の受け取りの応答が JSON のオブジェクトではありません"
        raise ValueError(msg)
    # JSON のオブジェクトのキーは文字列
    return cast("dict[str, object]", result)


def request_resume(port: int, session_id: str, source: str, *, timeout: float) -> dict[str, object]:
    """`POST /_admin/sessions/{session}/resume` に `source` を送信し、応答の JSON を返却する（`timeout` 秒で打ち切る）。"""
    result = _post_json(
        port, f"/_admin/sessions/{session_id}/resume", {"source": source}, timeout=timeout
    )
    # オブジェクトでない応答は状況として使用できない
    if not isinstance(result, dict):
        msg = "再開の状況の応答が JSON のオブジェクトではありません"
        raise ValueError(msg)
    # JSON のオブジェクトのキーは文字列
    return cast("dict[str, object]", result)


def post_read_point(port: int, session_id: str, until_seq: int, *, timeout: float) -> None:
    """`POST /_admin/sessions/{session}/read_point` に `until_seq` を送信する（`timeout` 秒で打ち切る）。"""
    _post_json(port, f"/_admin/sessions/{session_id}/read_point", {"until_seq": until_seq}, timeout=timeout)


def fallback_context(source: str, flow: str | None) -> str:
    """`FALLBACK_LINES` を起動の契機と進め方の文書の場所で埋めて `RECONNECT_GUIDE` と一緒に改行でつなぐ（圧縮のときは `COMPACT_REREAD_LINE` もつなぐ）。"""
    trigger = _TRIGGER_WORDS.get(source, "再開")
    lines = [
        line
        for index, line in enumerate(FALLBACK_LINES)
        if flow is not None or index != _FLOW_LINE_INDEX
    ]
    lines.append(RECONNECT_GUIDE)
    # 圧縮: 要約で失った指示を参照し直させる
    if source == "compact":
        lines.append(COMPACT_REREAD_LINE)
    return "\n".join(line.format(trigger=trigger, flow=flow) for line in lines)


def _post_json(port: int, path: str, body: dict[str, object], *, timeout: float) -> object:
    """常駐サーバーへ JSON を POST し、応答の JSON を返却する（`timeout` 秒で打ち切る。200 以外は OSError）。"""
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with cast("HTTPResponse", _OPENER.open(request, timeout=timeout)) as response:
        text = response.read()
    return cast("object", json.loads(text)) if text else None


def _failure_text(error: Exception, seconds: float, name: str) -> str:
    """送信の失敗の理由を返却する。時間切れなら、上限の秒数と環境変数の名前を添える。"""
    return wait_limits.failure_reason(error, wait_limits.describe_env(seconds, name))


def _build_body(
    event: str, hook_input: dict[str, object], environ: Mapping[str, str]
) -> dict[str, object]:
    """出来事・Claude Code の session_id・ペイン・PID・設定のフォルダの本文を作る。"""
    body: dict[str, object] = {
        "event": event,
        "claude_session_id": str(hook_input.get("session_id") or ""),
    }
    for key in _FORWARDED_KEYS:
        if isinstance(hook_input.get(key), str):
            body[key] = hook_input[key]
    # 応答の終わり: 待っている作業を送信する（無い項目は、判定できないことが分かるよう送信しない）
    if event == "stop":
        body.update({key: hook_input[key] for key in _STOP_KEYS if key in hook_input})
    # 応答の始まり: 作業の完了か予約の実行かを、常駐サーバーが判定できるようにする
    if event == "prompt_submit":
        body.update(_prompt_values(hook_input.get("prompt")))
    pane = environ.get("TMUX_PANE")
    if pane:
        body["pane"] = pane
    # TMUX は `{ソケット},{PID},{番号}`。ペインへ貼る先のソケットを送信する
    socket = (environ.get("TMUX") or "").split(",", 1)[0]
    if socket:
        body["socket"] = socket
    # 出来事を発生させた Claude Code のプロセス（常駐サーバーが、起動元か子の Claude かの判定に使用する）
    found = find_claude_process(os.getppid())
    if found is not None:
        body["pid"], body["pid_started_at"] = found
    # SessionStart だけ、起動したアカウントを送信する
    if event == "session_start":
        # 起動したアカウント: Claude Code が使用する設定のフォルダの絶対パス（無ければ既定の ~/.claude）
        config_dir = environ.get("CLAUDE_CONFIG_DIR") or os.path.join("~", ".claude")
        body["claude_config_dir"] = os.path.abspath(os.path.expanduser(config_dir))
        # claude-balancer が貸したアカウント名があれば送信する（claude-balancer を通さなければ無い）。
        # Claude Code は `OTEL_` で始まる環境変数をフックに引き継がないため、Claude Code のプロセスから取得する
        account = None if found is None else borrowed_account(found[0])
        if account is not None:
            body["balancer_account"] = account
    return body


def _prompt_values(prompt: object) -> dict[str, object]:
    """入力されたプロンプトから、予約と照合する先頭の文字列と、終了した作業の ID（あれば）を取り出す。"""
    if not isinstance(prompt, str):
        return {}
    head: dict[str, object] = {"prompt_head": prompt[:_PROMPT_HEAD_CHARS]}
    finished = finished_task_id_from(prompt)
    return head if finished is None else {**head, "finished_task_id": finished}


def finished_task_id_from(prompt: str) -> str | None:
    """入力されたプロンプトがバックグラウンドタスクの完了の通知なら、終了した作業の ID を返却する。"""
    found = _TASK_NOTICE.match(prompt) or _AGENT_NOTICE.match(prompt)
    return None if found is None else found.group(1).strip()


def borrowed_account(pid: int, *, read_env: Callable[[int, str], str | None] = process_env_value) -> str | None:
    """Claude Code のプロセスの環境変数から、claude-balancer が貸したアカウント名のみを取り出す。読み込めなければ標準エラーに 1 行出力して None。"""
    try:
        attributes = read_env(pid, _OTEL_ATTRIBUTES_ENV)
    except OSError as error:
        print(f"[mindstella] 借りたアカウント名を取得できません: {error}", file=sys.stderr)
        return None
    # `{キー}={値}` を `,` で並べた値。値はパーセントエンコードされている
    for item in (attributes or "").split(","):
        key, _, value = item.partition("=")
        # 貸したアカウント名の項目: 空でなければ返却する
        if key.strip() == _BALANCER_ACCOUNT_KEY:
            return urllib.parse.unquote(value.strip()) or None
    return None


def _read_port(environ: Mapping[str, str]) -> int:
    """送信先のポートを返却する。"""
    value = environ.get("MINDSTELLA_PORT")
    return int(value) if value else MINDSTELLA_DEFAULT_PORT
