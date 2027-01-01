"""session_hook.py（MindStella のセッションのフック）の単体テスト。"""

from __future__ import annotations

import io
import json
import subprocess
import threading
from collections.abc import Callable, Iterator, Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, cast, override

import pytest
import yaml

from fakes import ignoring_args
from json_values import as_dict, as_dicts, as_str
from mindstella.launch import session_hook
from mindstella.shared.plugin_paths import ENTRYPOINTS_DIR, PROMPTS_DIR
from wait_helpers import set_env_waits

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.launch.session_hook import PostEvent, PostReadPoint, RequestResume

# 常駐サーバーのポート（post を差し替えるテストでは使用しない）
PORT = 8784

# 接続をやり直す案内（session_hook.RECONNECT_GUIDE と同じ値）
RECONNECT_GUIDE = (
    "MCP サーバーのツールを使用できない場合は、Bash で `mindstella session reconnect-mcp` を、"
    "時間切れを 600 秒（timeout: 600000）にして実行すると、このセッションの接続をやり直せます。"
)

# SessionStart の注入文のプロンプトファイル
PROMPT_FILE = PROMPTS_DIR / "session-start.yaml"

# 圧縮の後に参照し直す指示（session_hook.COMPACT_REREAD_LINE と同じ値）
COMPACT_REREAD_LINE = "圧縮でこれまでの指示が要約されています。進め方の文書とエージェントフローを参照し直してから作業を続けてください。"


# MindStella のセッションの環境変数
ENVIRON = {
    "MINDSTELLA_SESSION": "S-0123456789ab",
    "MINDSTELLA_PORT": str(PORT),
    "TMUX_PANE": "%3",
    "TMUX": "/tmp/tmux-1000/default,123,0",
}

# 再開の状況として返却する注入文
CONTEXT = "再開しました。取り込み待ちのコメントが 1 件あります。mindstella/startup を参照して先に進めてください。"

# 出来事の受け取りの応答（起動元・子の Claude・child_claude を持たない前のバージョン）
RECORDED: dict[str, object] = {"recorded": True, "child_claude": False}
CHILD_CLAUDE: dict[str, object] = {"recorded": False, "child_claude": True}
OLD_SERVER: dict[str, object] = {"recorded": True}

type ServeJson = Callable[[dict[str, object] | list[object] | None], tuple[int, list[tuple[str, object]]]]


def _posting(call: Callable[[int, str, dict[str, object]], dict[str, object]]) -> PostEvent:
    """打ち切る秒数を無視して call を呼ぶ、出来事の送信を作る。"""

    def _call(port: int, session: str, body: dict[str, object], /, *, timeout: float) -> dict[str, object]:
        """call の結果を返却する。"""
        return call(port, session, body)

    return _call


def _resuming(call: Callable[[int, str, str], dict[str, object]]) -> RequestResume:
    """打ち切る秒数を無視して call を呼ぶ、再開の状況の取得を作る。"""

    def _call(port: int, session: str, source: str, /, *, timeout: float) -> dict[str, object]:
        """call の結果を返却する。"""
        return call(port, session, source)

    return _call


def _advancing(call: Callable[[int, str, int], object]) -> PostReadPoint:
    """打ち切る秒数を無視して call を呼ぶ、前回参照した時点の更新を作る。"""

    def _call(port: int, session: str, until_seq: int, /, *, timeout: float) -> None:
        """call を呼ぶ。"""
        call(port, session, until_seq)

    return _call


@pytest.fixture(autouse=True)
def _outside_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    """テストを実行した Claude Code のプロセスを見つけないようにする。"""
    monkeypatch.setattr(session_hook, "find_claude_process", ignoring_args(lambda: None))


@pytest.fixture
def serve_json() -> Iterator[ServeJson]:
    """受けた経路と本文を記録し、決めた JSON を 200 で返却する HTTP のサーバーを空きポートで起動する関数を返却する。"""
    servers: list[ThreadingHTTPServer] = []

    def _serve(response: dict[str, object] | list[object] | None) -> tuple[int, list[tuple[str, object]]]:
        """サーバーを起動し、ポートと受けた要求の記録を返却する。"""
        received: list[tuple[str, object]] = []
        # None は空の本文にする
        payload = b"" if response is None else json.dumps(response).encode("utf-8")

        class Handler(BaseHTTPRequestHandler):
            """受けた経路と本文を記録して 200 を返却する。"""

            def do_POST(self) -> None:
                """記録して 200 を返却する。"""
                length = int(self.headers.get("Content-Length") or 0)
                received.append((self.path, cast("object", json.loads(self.rfile.read(length)))))
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """記録を出さない。"""

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server.server_address[1], received

    yield _serve
    for server in servers:
        server.shutdown()
        server.server_close()


def _resume_status(**changes: object) -> dict[str, object]:
    """注入文と until_seq を持ち、超えた件数が 0 の再開の状況に引き渡したキーを重ねて返却する。"""
    status: dict[str, object] = {
        "trigger": "resume",
        "awaiting_threads": 1,
        "changed_more": 0,
        "removed_more": 0,
        "until_seq": 7,
        "context": CONTEXT,
    }
    status.update(changes)
    return status


def _context_of(stdout: io.StringIO) -> str:
    """標準出力の JSON から additionalContext を取り出す。"""
    return as_str(as_dict(as_dict(cast("object", json.loads(stdout.getvalue())))["hookSpecificOutput"])["additionalContext"])


def test_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SessionStart で設定のフォルダとともに送信し、状況を注入してから時点を進める（正常系）。"""
    # 準備
    monkeypatch.setenv("HOME", str(tmp_path))
    calls: list[tuple[str, object]] = []
    advanced: list[tuple[int, str]] = []
    stdout = io.StringIO()

    def _advance(port: int, session: str, until_seq: int, *, timeout: float) -> None:
        """時点を進めた順と、その時点で書き込み終えていた標準出力を記録する。"""
        calls.append(("advance", until_seq))
        advanced.append((until_seq, stdout.getvalue()))

    # 実行
    code = session_hook.main(
        ["session-start"],
        environ={**ENVIRON, "HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": "~/c"},
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "compact"})),
        stdout=stdout,
        post=_posting(lambda port, session, body: calls.append(("post", body)) or {}),
        resume=_resuming(lambda port, session, source: calls.append(("resume", source)) or _resume_status()),
        advance=_advance,
    )
    # 検証
    assert code == 0
    assert [name for name, _value in calls] == ["post", "resume", "advance"]
    body = calls[0][1]
    assert as_dict(body)["event"] == "session_start"
    assert as_dict(body)["claude_session_id"] == "c1"
    assert as_dict(body)["source"] == "compact"
    assert as_dict(body)["pane"] == "%3"
    assert as_dict(body)["socket"] == "/tmp/tmux-1000/default"
    assert as_dict(body)["claude_config_dir"] == f"{tmp_path}/c"
    assert calls[1][1] == "compact"
    until_seq, written = advanced[0]
    assert until_seq == 7
    assert as_dict(as_dict(cast("object", json.loads(written)))["hookSpecificOutput"])["additionalContext"] == CONTEXT


def test_main_without_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """CLAUDE_CONFIG_DIR が無ければ ~/.claude の絶対パスを送信する（正常系）。"""
    # 準備
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    sent: list[tuple[int, str, dict[str, object]]] = []
    # 実行
    session_hook.main(
        ["session-start"],
        environ={**ENVIRON, "HOME": str(tmp_path)},
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "startup"})),
        stdout=io.StringIO(),
        post=_posting(lambda port, session, body: sent.append((port, session, body)) or {}),
        resume=_resuming(lambda port, session, source: _resume_status()),
        advance=_advancing(lambda port, session, until_seq: None),
    )
    # 検証
    assert sent[0][2]["claude_config_dir"] == f"{tmp_path}/.claude"


def test_main_ordinary_session() -> None:
    """MINDSTELLA_SESSION が無ければ何もしない（正常系）。"""
    # 準備
    calls: list[object] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["session-start"],
        environ={"MINDSTELLA_PORT": str(PORT)},
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "startup"})),
        stdout=stdout,
        post=_posting(lambda port, session, body: calls.append(("post", (port, session, body))) or {}),
        resume=_resuming(lambda port, session, source: calls.append(("resume", (port, session, source))) or {}),
        advance=_advancing(lambda port, session, seq: calls.append(("advance", (port, session, seq)))),
    )
    # 検証
    assert code == 0
    assert calls == []
    assert stdout.getvalue() == ""


def test_main_server_down(capsys: pytest.CaptureFixture[str]) -> None:
    """送信できなくても 0（異常系）。"""

    # 準備
    def fail(*_args: object, **_options: object) -> dict[str, object]:
        """つながらない送信。"""
        msg = "refused"
        raise OSError(msg)

    # 実行
    code = session_hook.main(
        ["stop"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1"})),
        stdout=io.StringIO(),
        post=fail,
    )
    # 検証
    assert code == 0
    assert "[mindstella]" in capsys.readouterr().err


def _unavailable(*_args: object, **_options: object) -> dict[str, object]:
    """つながらない再開の状況。"""
    msg = "refused"
    raise OSError(msg)


def test_main_when_resume_unavailable(capsys: pytest.CaptureFixture[str]) -> None:
    """状況を引けなければ、決まりと文書の注入文を注入し、時点を進めない（正常系）。"""
    # 準備
    advanced: list[int] = []
    rendered: list[tuple[str, Mapping[str, str]]] = []
    stdout = io.StringIO()

    def render(source: str, environ: Mapping[str, str]) -> str:
        """呼ばれた引数を記録して、代替の注入文を返却する。"""
        rendered.append((source, environ))
        return "代替の注入文"

    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "compact"})),
        stdout=stdout,
        post=ignoring_args(lambda: RECORDED),
        resume=_unavailable,
        advance=_advancing(lambda port, session, until_seq: advanced.append(until_seq)),
        render=render,
    )
    # 検証
    assert code == 0
    assert rendered == [("compact", ENVIRON)]
    assert _context_of(stdout) == "代替の注入文"
    assert advanced == []
    assert "[mindstella]" in capsys.readouterr().err


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(subprocess.TimeoutExpired("python", 9.0), id="timeout"),
        pytest.param(subprocess.CalledProcessError(1, "python"), id="exit-code"),
        pytest.param(FileNotFoundError("python"), id="no-python"),
        pytest.param(ValueError("empty"), id="empty"),
    ],
)
def test_main_when_fallback_failed(capsys: pytest.CaptureFixture[str], error: Exception) -> None:
    """決まりと文書の注入文も作れなければ、短い文を注入する（異常系）。"""
    # 準備
    advanced: list[int] = []
    stdout = io.StringIO()

    def fail(*_args: object, **_options: object) -> str:
        """失敗する注入文の作成。"""
        raise error

    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "compact"})),
        stdout=stdout,
        post=ignoring_args(lambda: RECORDED),
        resume=_unavailable,
        advance=_advancing(lambda port, session, until_seq: advanced.append(until_seq)),
        render=fail,
    )
    # 検証
    assert code == 0
    assert _context_of(stdout) == session_hook.fallback_context("compact", None)
    assert advanced == []
    assert capsys.readouterr().err.count("[mindstella]") == 2


def test_main_when_changes_overflow() -> None:
    """収まらない変更があれば時点を進めない（正常系）。"""
    # 準備
    advanced: list[int] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "compact"})),
        stdout=stdout,
        post=ignoring_args(lambda: RECORDED),
        resume=ignoring_args(lambda: _resume_status(changed_more=5)),
        advance=_advancing(lambda port, session, until_seq: advanced.append(until_seq)),
    )
    # 検証
    assert code == 0
    assert advanced == []
    assert _context_of(stdout) == CONTEXT


def test_main_when_fork() -> None:
    """fork では注入しない（正常系）。"""
    # 準備
    calls: list[str] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "fork"})),
        stdout=stdout,
        post=ignoring_args(lambda: calls.append("post") or {}),
        resume=ignoring_args(lambda: calls.append("resume") or _resume_status()),
        advance=ignoring_args(lambda: calls.append("advance")),
    )
    # 検証
    assert code == 0
    assert calls == ["post"]
    assert stdout.getvalue() == ""


def test_post_event(serve_json: ServeJson) -> None:
    """経路と本文（正常系）。"""
    # 準備
    port, received = serve_json({"recorded": False, "child_claude": True})
    # 実行
    result = session_hook.post_event(port, "S-1", {"event": "stop"}, timeout=10.0)
    # 検証
    assert received == [("/_admin/sessions/S-1/events", {"event": "stop"})]
    assert result == {"recorded": False, "child_claude": True}


@pytest.mark.parametrize(
    "response", [pytest.param(None, id="empty"), pytest.param([], id="array")]
)
def test_post_event_when_response_invalid(serve_json: ServeJson, response: list[object] | None) -> None:
    """応答がオブジェクトでなければ例外を送出する（異常系）。"""
    # 準備
    port, _received = serve_json(response)
    # 実行・検証
    with pytest.raises(ValueError, match="JSON のオブジェクト"):
        session_hook.post_event(port, "S-1", {"event": "stop"}, timeout=10.0)


def test_request_resume(serve_json: ServeJson) -> None:
    """経路と本文（正常系）。"""
    # 準備
    port, received = serve_json({"trigger": "resume"})
    # 実行
    result = session_hook.request_resume(port, "S-1", "compact", timeout=10.0)
    # 検証
    assert received == [("/_admin/sessions/S-1/resume", {"source": "compact"})]
    assert result == {"trigger": "resume"}


def test_post_read_point(serve_json: ServeJson) -> None:
    """経路と本文（正常系）。"""
    # 準備
    port, received = serve_json({"read_seq": 7})
    # 実行
    session_hook.post_read_point(port, "S-1", 7, timeout=10.0)
    # 検証
    assert received == [("/_admin/sessions/S-1/read_point", {"until_seq": 7})]


@pytest.mark.parametrize(
    ("source", "flow", "contained", "absent"),
    [
        pytest.param(
            "resume",
            "src#doc",
            ["再開", "src#doc", "mindstella/startup", RECONNECT_GUIDE],
            ["/mindstella:", COMPACT_REREAD_LINE],
            id="resume_flow",
        ),
        pytest.param(
            "startup",
            None,
            ["起動", "mindstella/startup", RECONNECT_GUIDE],
            ["進め方の文書", "/mindstella:", COMPACT_REREAD_LINE],
            id="startup",
        ),
        pytest.param(
            "compact",
            "src#doc",
            ["圧縮", "src#doc", "mindstella/startup", RECONNECT_GUIDE, COMPACT_REREAD_LINE],
            ["/mindstella:"],
            id="compact",
        ),
    ],
)
def test_fallback_context(
    source: str, flow: str | None, contained: list[str], absent: list[str]
) -> None:
    """契機と進め方の文書を埋める（正常系）。"""
    # 実行
    result = session_hook.fallback_context(source, flow)
    # 検証
    assert all(word in result for word in contained)
    assert not any(word in result for word in absent)


def test_fallback_context_when_reconnect_guide() -> None:
    """接続をやり直す案内が、プロンプトファイルの文と一致する（正常系）。"""
    # 準備
    prompt = as_dict(cast("object", yaml.safe_load(PROMPT_FILE.read_text(encoding="utf-8"))))
    parts = {as_str(part["id"]): part for part in as_dicts(prompt["parts"])}
    # 実行
    text = as_str(as_dicts(parts["guide"]["texts"])[0]["text"])
    # 検証
    assert session_hook.RECONNECT_GUIDE in text.splitlines()


def test_main_when_rate_limit() -> None:
    """stop-failure で error を送信する（正常系）。"""
    # 準備
    sent: list[dict[str, object]] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["stop-failure"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "error": "rate_limit"})),
        stdout=stdout,
        post=_posting(lambda _port, _session, body: sent.append(body) or {}),
    )
    # 検証
    assert code == 0
    assert [(body["event"], body.get("error")) for body in sent] == [("stop_failure", "rate_limit")]
    assert stdout.getvalue() == ""


def test_main_when_interrupt() -> None:
    """interrupt で止めた応答の ID を送信する（正常系）。"""
    # 準備
    sent: list[dict[str, object]] = []
    stdout = io.StringIO()
    hook_input = {"session_id": "c1", "source": "user", "reason": "stop", "prompt_id": "p1"}
    # 実行
    code = session_hook.main(
        ["interrupt"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps(hook_input)),
        stdout=stdout,
        post=_posting(lambda _port, _session, body: sent.append(body) or {}),
    )
    # 検証
    assert code == 0
    assert [
        (body["event"], body.get("source"), body.get("reason"), body.get("prompt_id")) for body in sent
    ] == [("interrupt", "user", "stop", "p1")]
    assert stdout.getvalue() == ""


def test_main_when_pre_compact(capsys: pytest.CaptureFixture[str]) -> None:
    """前のバージョンが登録した pre-compact は送信せず、0 で終えて圧縮を止めない（異常系）。"""
    # 準備
    stdout = io.StringIO()
    sent: list[dict[str, object]] = []
    # 実行
    code = session_hook.main(
        ["pre-compact"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "trigger": "auto"})),
        stdout=stdout,
        post=_posting(lambda _port, _session, body: sent.append(body) or {}),
    )
    # 検証
    assert code == 0
    assert stdout.getvalue() == ""
    assert sent == []
    errors = capsys.readouterr().err.splitlines()
    assert len(errors) == 1
    assert "pre-compact" in errors[0]


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        pytest.param(
            "ai_monitor_project=x,claude_balancer.client=mindstella,claude_balancer.account=sub6,claude_balancer.lease_id=l",
            "sub6",
            id="account",
        ),
        pytest.param("claude_balancer.account=dev%2Fa%20b%2Cc", "dev/a b,c", id="encoded"),
        pytest.param("claude_balancer.client=mindstella", None, id="no-item"),
        pytest.param("claude_balancer.account=", None, id="empty"),
        pytest.param(None, None, id="no-variable"),
    ],
)
def test_borrowed_account(
    capsys: pytest.CaptureFixture[str], attributes: str | None, expected: str | None
) -> None:
    """Claude Code のプロセスの環境変数から、デコードしたアカウント名を取り出す（正常系）。"""
    # 準備
    asked: list[tuple[int, str]] = []

    def _read_env(pid: int, name: str) -> str | None:
        """PID と変数の名前を記録して属性を返却する。"""
        asked.append((pid, name))
        return attributes

    # 実行
    result = session_hook.borrowed_account(42, read_env=_read_env)
    # 検証
    assert result == expected
    assert asked == [(42, "OTEL_RESOURCE_ATTRIBUTES")]
    assert capsys.readouterr().err == ""


def test_borrowed_account_when_unreadable(capsys: pytest.CaptureFixture[str]) -> None:
    """環境変数を読み込めなければ、標準エラーに 1 行出力して None（異常系）。"""
    # 準備
    def _read_env(_pid: int, _name: str) -> str | None:
        """権限が無い。"""
        msg = "denied"
        raise PermissionError(msg)

    # 実行
    result = session_hook.borrowed_account(42, read_env=_read_env)
    # 検証
    assert result is None
    errors = capsys.readouterr().err.splitlines()
    assert len(errors) == 1
    assert "[mindstella]" in errors[0]
    assert "denied" in errors[0]


@pytest.mark.parametrize(
    ("argument", "account", "expected"),
    [
        pytest.param("session-start", "sub6", {"balancer_account": "sub6"}, id="borrowed"),
        pytest.param("session-start", None, {}, id="not-borrowed"),
        pytest.param("stop", "sub6", {}, id="other-event"),
    ],
)
def test_main_when_balancer_account(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, argument: str, account: str | None, expected: dict[str, object]
) -> None:
    """SessionStart でのみ、借りたアカウント名を balancer_account で送信する（正常系）。"""
    # 準備（フック自身の環境変数の値は使用しない）
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(session_hook, "find_claude_process", ignoring_args(lambda: (42, "5000")))
    monkeypatch.setattr(session_hook, "borrowed_account", {42: account}.get)
    sent: list[dict[str, object]] = []
    # 実行
    session_hook.main(
        [argument],
        environ={
            **ENVIRON,
            "HOME": str(tmp_path),
            "OTEL_RESOURCE_ATTRIBUTES": "claude_balancer.account=hook",
        },
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "startup"})),
        stdout=io.StringIO(),
        post=_posting(lambda port, session, body: sent.append(body) or {}),
        resume=_resuming(lambda port, session, source: _resume_status()),
        advance=_advancing(lambda port, session, until_seq: None),
    )
    # 検証
    assert [{key: body[key] for key in ("balancer_account",) if key in body} for body in sent] == [expected]


def _make_venv(tmp_path: Path, script: str) -> Path:
    """`bin/python` がシェルのスクリプトの、仮想環境の代わりのフォルダを作る。"""
    python = tmp_path / "venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    python.chmod(0o755)
    return tmp_path / "venv"


def test_render_fallback(tmp_path: Path) -> None:
    """仮想環境の Python でスクリプトを起動し、標準出力を返却する（正常系）。"""
    # 準備
    venv = _make_venv(tmp_path, 'echo "注入文 $1 $2 $MINDSTELLA_WORKSPACE"')
    # 実行
    result = session_hook.render_fallback(
        "compact", {"MINDSTELLA_VENV": str(venv), "MINDSTELLA_WORKSPACE": "ws-1", "PATH": "/usr/bin:/bin"}
    )
    # 検証
    assert result == f"注入文 {session_hook.FALLBACK_SCRIPT} compact ws-1"
    assert session_hook.FALLBACK_SCRIPT == ENTRYPOINTS_DIR / "resume_fallback.py"
    assert session_hook.FALLBACK_SCRIPT.is_file()


@pytest.mark.parametrize(
    ("script", "error"),
    [
        pytest.param(None, FileNotFoundError, id="no-venv"),
        pytest.param("exec sleep 30", subprocess.TimeoutExpired, id="timeout"),
        pytest.param("exit 1", subprocess.CalledProcessError, id="exit-code"),
        pytest.param("exit 0", ValueError, id="empty"),
    ],
)
def test_render_fallback_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str | None, error: type[Exception]
) -> None:
    """起動できない・打ち切った・失敗した・出力が空なら例外を送出する（異常系）。"""
    # 準備
    set_env_waits(monkeypatch, {"MINDSTELLA_HOOK_PROMPT_TIMEOUT": 0.2})
    venv = tmp_path / "none" if script is None else _make_venv(tmp_path, script)
    environ = {"MINDSTELLA_VENV": str(venv), "PATH": "/usr/bin:/bin"}
    # 実行・検証
    with pytest.raises(error):
        session_hook.render_fallback("compact", environ)


def test_main_when_child_claude() -> None:
    """子の Claude には注入せず、時点も進めない（正常系）。"""
    # 準備
    calls: list[str] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c2", "source": "startup"})),
        stdout=stdout,
        post=ignoring_args(lambda: CHILD_CLAUDE),
        resume=ignoring_args(lambda: calls.append("resume") or _resume_status()),
        advance=ignoring_args(lambda: calls.append("advance")),
        render=ignoring_args(lambda: calls.append("render") or ""),
    )
    # 検証
    assert code == 0
    assert calls == []
    assert stdout.getvalue() == ""


def test_main_when_old_server() -> None:
    """応答に child_claude が無ければ、注入と時点の更新を続ける（正常系）。"""
    # 準備
    advanced: list[int] = []
    stdout = io.StringIO()
    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "resume"})),
        stdout=stdout,
        post=ignoring_args(lambda: OLD_SERVER),
        resume=ignoring_args(_resume_status),
        advance=_advancing(lambda port, session, until_seq: advanced.append(until_seq)),
    )
    # 検証
    assert code == 0
    assert _context_of(stdout) == CONTEXT
    assert advanced == [7]


@pytest.mark.parametrize(
    "error", [pytest.param(OSError("refused"), id="os_error"), pytest.param(ValueError("invalid"), id="value_error")]
)
def test_main_when_event_failed(capsys: pytest.CaptureFixture[str], error: Exception) -> None:
    """出来事の応答を取得できなければ、注入は続け、時点を進めない（異常系）。"""
    # 準備
    advanced: list[int] = []
    stdout = io.StringIO()

    def fail(*_args: object, **_options: object) -> dict[str, object]:
        """失敗する送信。"""
        raise error

    # 実行
    code = session_hook.main(
        ["session-start"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "resume"})),
        stdout=stdout,
        post=fail,
        resume=ignoring_args(_resume_status),
        advance=_advancing(lambda port, session, until_seq: advanced.append(until_seq)),
    )
    # 検証
    assert code == 0
    assert _context_of(stdout) == CONTEXT
    assert advanced == []
    assert "[mindstella]" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("found", "expected"),
    [
        pytest.param((42, "5000"), {"pid": 42, "pid_started_at": "5000"}, id="found"),
        pytest.param(None, {}, id="not_found"),
    ],
)
@pytest.mark.parametrize(
    "argument", ["session-start", "session-end", "prompt-submit", "stop", "stop-failure", "interrupt"]
)
def test_main_when_pid_sent(
    monkeypatch: pytest.MonkeyPatch, argument: str, found: tuple[int, str] | None, expected: dict[str, object]
) -> None:
    """どの出来事でも PID と起動時刻を送信する（正常系）。"""
    # 準備
    sent: list[dict[str, object]] = []
    monkeypatch.setattr(session_hook, "find_claude_process", ignoring_args(lambda: found))
    monkeypatch.setattr(session_hook, "borrowed_account", ignoring_args(lambda: None))
    # 実行
    session_hook.main(
        [argument],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", "source": "startup"})),
        stdout=io.StringIO(),
        post=_posting(lambda _port, _session, body: sent.append(body) or {}),
        resume=ignoring_args(_resume_status),
        advance=ignoring_args(lambda: None),
    )
    # 検証
    assert [{key: body[key] for key in ("pid", "pid_started_at") if key in body} for body in sent] == [expected]


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        pytest.param({}, 1.0, id="default"),
        pytest.param({"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "20000"}, 10.0, id="extended"),
    ],
)
def test_main_when_session_end(limit: dict[str, str], expected: float) -> None:
    """終了の送信は、Claude Code の上限より前に打ち切る（正常系）。"""
    # 準備
    timeouts: list[float] = []

    def _post(_port: int, _session: str, _body: dict[str, object], *, timeout: float) -> dict[str, object]:
        """打ち切る秒数を記録する。"""
        timeouts.append(timeout)
        return RECORDED

    # 実行
    code = session_hook.main(
        ["session-end"],
        environ={**ENVIRON, **limit},
        stdin=io.StringIO(json.dumps({"session_id": "c1", "reason": "exit"})),
        stdout=io.StringIO(),
        post=_post,
    )
    # 検証
    assert code == 0
    assert timeouts == [pytest.approx(expected)]


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        pytest.param({}, "1 秒（環境変数: CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS）", id="claude_limit"),
        pytest.param(
            {"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "20000"},
            "10 秒（環境変数: MINDSTELLA_HOOK_POST_TIMEOUT）",
            id="post_limit",
        ),
    ],
)
def test_main_when_session_end_timeout(
    capsys: pytest.CaptureFixture[str], limit: dict[str, str], expected: str
) -> None:
    """終了の送信の時間切れの理由に、先に来た上限の環境変数を示す（異常系）。"""

    # 準備
    def _post(_port: int, _session: str, _body: dict[str, object], *, timeout: float) -> dict[str, object]:
        """時間切れにする。"""
        raise TimeoutError(timeout)

    # 実行
    code = session_hook.main(
        ["session-end"],
        environ={**ENVIRON, **limit},
        stdin=io.StringIO(json.dumps({"session_id": "c1", "reason": "exit"})),
        stdout=io.StringIO(),
        post=_post,
    )
    # 検証
    assert code == 0
    assert expected in capsys.readouterr().err


def test_main_when_wait_invalid(capsys: pytest.CaptureFixture[str]) -> None:
    """待ちの上限の環境変数が誤っていれば、送信せずに 1 で終わる（異常系）。"""
    # 準備
    calls: list[str] = []
    # 実行
    code = session_hook.main(
        ["stop"],
        environ={**ENVIRON, "MINDSTELLA_HOOK_POST_TIMEOUT": "9"},
        stdin=io.StringIO(json.dumps({"session_id": "c1"})),
        stdout=io.StringIO(),
        post=ignoring_args(lambda: calls.append("post") or {}),
    )
    # 検証
    assert code == 1
    assert calls == []
    assert "MINDSTELLA_HOOK_POST_TIMEOUT は 10 から 86400 まで" in capsys.readouterr().err


# 応答の終了を止める場合に、常駐サーバーが返却する文
BLOCK_REASON = "取り込んでいないコメントが 2 件あります。"


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        pytest.param(
            {**RECORDED, "block_reason": BLOCK_REASON},
            [{"decision": "block", "reason": BLOCK_REASON}],
            id="blocked",
        ),
        pytest.param({**RECORDED, "block_reason": None}, [], id="not_blocked"),
        pytest.param(OLD_SERVER, [], id="old_server"),
        pytest.param(OSError("refused"), [], id="server_down"),
    ],
)
def test_main_when_stop_blocked(
    response: dict[str, object] | OSError, expected: list[dict[str, object]]
) -> None:
    """応答の終了を止める文を出力する（正常系）。"""
    # 準備
    stdout = io.StringIO()

    def _post(_port: int, _session: str, _body: dict[str, object]) -> dict[str, object]:
        """決めた応答を返却するか、例外を送出する。"""
        if isinstance(response, OSError):
            raise response
        return response

    # 実行
    code = session_hook.main(
        ["stop"],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1"})),
        stdout=stdout,
        post=_posting(_post),
    )
    # 検証
    assert code == 0
    assert [cast("object", json.loads(line)) for line in stdout.getvalue().splitlines()] == expected


def _sent_body(event: str, hook_input: dict[str, object]) -> dict[str, object]:
    """フックを実行し、常駐サーバーへ送信した本文を返却する。"""
    bodies: list[dict[str, object]] = []
    session_hook.main(
        [event],
        environ=ENVIRON,
        stdin=io.StringIO(json.dumps({"session_id": "c1", **hook_input})),
        stdout=io.StringIO(),
        post=_posting(lambda _port, _session, body: bodies.append(body) or RECORDED),
    )
    return bodies[0]


@pytest.mark.parametrize(
    "hook_input",
    [
        pytest.param(
            {
                "background_tasks": [{"id": "t1", "type": "shell", "command": "pytest"}],
                "session_crons": [{"id": "k1", "prompt": "確認", "recurring": True}],
                "stop_hook_active": False,
                "model": "claude-haiku-5-5",
                "context_window": {"context_window_size": 200_000},
            },
            id="sent",
        ),
        pytest.param({}, id="missing"),
    ],
)
def test_main_sends_waiting(hook_input: dict[str, object]) -> None:
    """stop で、待っている作業・モデル・コンテキストの上限を送信する（正常系）。"""
    # 実行
    body = _sent_body("stop", hook_input)
    # 検証
    keys = {"background_tasks", "session_crons", "stop_hook_active", "model", "context_window"}
    assert {key: value for key, value in body.items() if key in keys} == hook_input


# シェルの完了の通知
TASK_NOTICE = """<task-notification>
<task-id>t1</task-id>
<status>completed</status>
<summary>テストが完了した</summary>
</task-notification>"""

# 1000 文字を超える入力
LONG_PROMPT = "予約した確認を続ける。" * 120


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        pytest.param(
            TASK_NOTICE, {"finished_task_id": "t1", "prompt_head": TASK_NOTICE}, id="finished"
        ),
        pytest.param(LONG_PROMPT, {"prompt_head": LONG_PROMPT[:1000]}, id="long"),
    ],
)
def test_main_sends_prompt(prompt: str, expected: dict[str, object]) -> None:
    """prompt-submit で作業の ID とプロンプトの先頭を送信する（正常系）。"""
    # 実行
    body = _sent_body("prompt-submit", {"prompt": prompt})
    # 検証
    keys = {"finished_task_id", "prompt_head"}
    assert {key: value for key, value in body.items() if key in keys} == expected


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        pytest.param(TASK_NOTICE, "t1", id="completed"),
        pytest.param(TASK_NOTICE.replace("completed", "failed"), "t1", id="failed"),
        pytest.param('<agent-message from="a1">\n[Subagent hand-back]\n報告\n</agent-message>', "a1", id="agent"),
        pytest.param(
            "<task-notification>\n<task-id>t1</task-id>\n<summary>途中の出力</summary>\n</task-notification>",
            None,
            id="no_status",
        ),
        pytest.param('<agent-message from="a1">\n途中の報告\n</agent-message>', None, id="agent_message"),
        pytest.param(f"この文は何ですか。\n{TASK_NOTICE}", None, id="quoted"),
        pytest.param(
            "<task-notification>\n<task-id>t1</task-id>\n<status>completed</status>\n<summary>s</summary>\n"
            "<result>\n<task-id>t9</task-id>\n</result>\n</task-notification>",
            "t1",
            id="nested",
        ),
    ],
)
def test_finished_task_id_from(prompt: str, expected: str | None) -> None:
    """文頭の完了の通知のみを判定する（正常系）。"""
    # 実行
    result = session_hook.finished_task_id_from(prompt)
    # 検証
    assert result == expected
