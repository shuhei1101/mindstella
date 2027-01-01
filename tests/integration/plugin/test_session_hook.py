"""MindStella のセッションのフック（session_hook.py）の結合テスト。"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, cast, override

import pytest

from claude_pane_fixtures import started_at
from integration.server.registration_helpers import override_env
from json_values import as_dict, as_str
from session_fixtures import HOOK_SCRIPT, SYSTEM_PATH
from workspace_fixtures import LISTEN_HOST, RECORD_DIR, MakeWorkspace, free_port, write_yaml

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

# フック 1 回を待つ上限秒数
HOOK_TIMEOUT_SEC = 600

# MindStella のセッションの ID と進め方の文書
SESSION_ID = "S-0123456789ab"
FLOW = "aituber#flow-script"

# 端末の設定のファイルに登録するワークスペースの ID
WORKSPACE_ID = "mindstella-ws-1"

# 圧縮の後に参照し直す指示の行
COMPACT_REREAD_LINE = "圧縮でこれまでの指示が要約されています。進め方の文書とエージェントフローを参照し直してから作業を続けてください。"

# 時間切れのテストで差し替える再開の状況の取得の上限の秒数と、それより長く `/resume` の応答を遅らせる秒数
RESUME_LIMIT_SEC = 1.0
SLOW_RESUME_SEC = 5.0

# Claude Code が SessionEnd のフックを打ち切るミリ秒数・フックが終わるまでの秒数の上限・それより長く `/events` の応答を遅らせる秒数
SESSION_END_LIMIT_MS = "3000"
SESSION_END_WITHIN_SEC = 3.0
SLOW_EVENTS_SEC = 10.0

# 注入文の長さの上限（文字）
CONTEXT_LIMIT = 8_000


# `/resume` の既定の応答（起動の注入文の見本と、通し番号 0）
STARTUP_RESUME: dict[str, object] = {"context": "起動しました。次は mindstella/startup を参照して先に進めます。", "until_seq": 0, "changed_more": 0, "removed_more": 0}

# 再開の `/resume` の応答（取り込み待ち 1 件・変わった D-1・要見直し D-1・進行中 T-1）
RESUMED_RESUME: dict[str, object] = {
    "trigger": "resume",
    "awaiting_threads": 1,
    "changed": [{"id": "D-1", "kind": "decisions", "title": "問い", "updated_by": "user"}],
    "changed_more": 0,
    "removed": [],
    "removed_more": 0,
    "needs_review": [{"id": "D-1", "title": "問い"}],
    "in_progress": [{"id": "T-1", "title": "作業"}],
    "context": "再開しました。取り込み待ちのコメントのスレッドは 1 件です。\n- D-1 問い\n- T-1 作業",
    "until_seq": 7,
}

# 注入に収まらない変更を持つ `/resume` の応答
OVERFLOW_RESUME: dict[str, object] = {
    "trigger": "resume",
    "changed": [{"id": f"D-{number}", "kind": "decisions", "title": "問い", "updated_by": "ai"} for number in range(1, 21)],
    "changed_more": 5,
    "removed": [],
    "removed_more": 0,
    "context": "ほかに、変えた項目が 5 件あります。残りと前の値は changes_since_read で取得できます。",
    "until_seq": 30,
}


class _Recorder:
    """受けた要求を記録し、`/events` と `/resume` には決めた応答を、ほかには 200 を返却する、常駐サーバーの代わりの HTTP のサーバー。"""

    def __init__(self) -> None:
        """空きポートで待ち受ける。"""
        self.received: list[tuple[str, object]] = []
        self.events_status = 200
        self.events_body: dict[str, object] = {"recorded": True, "child_claude": False, "block_reason": None}
        self.resume_status = 200
        self.resume_body: dict[str, object] = STARTUP_RESUME
        # `/resume` の応答を遅らせる秒数。テストの終わりに released で待ちを解く
        self.resume_delay_sec = 0.0
        # `/events` の応答を遅らせる秒数
        self.events_delay_sec = 0.0
        self.released = threading.Event()
        recorder = self

        class Handler(BaseHTTPRequestHandler):
            """経路と本文を記録する。"""

            def do_POST(self) -> None:
                """記録して応答する。"""
                length = int(self.headers.get("Content-Length") or 0)
                recorder.received.append((self.path, cast("object", json.loads(self.rfile.read(length)))))
                # 再開の状況: 決めた応答
                if self.path.endswith("/resume"):
                    recorder.released.wait(recorder.resume_delay_sec)
                    status, payload = recorder.resume_status, recorder.resume_body
                # 出来事の受け取り: 決めた応答
                elif self.path.endswith("/events"):
                    recorder.released.wait(recorder.events_delay_sec)
                    status, payload = recorder.events_status, recorder.events_body
                else:
                    status, payload = 200, {}
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                # 上限で打ち切ったフックは接続を閉じている
                with contextlib.suppress(ConnectionError):
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """記録を出さない。"""

        self.server = ThreadingHTTPServer((LISTEN_HOST, 0), Handler)
        self.port = int(self.server.server_address[1])
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def paths(self) -> list[str]:
        """受けた要求の経路の最後の部分を、受けた順に返却する。"""
        return [path.rsplit("/", 1)[-1] for path, _body in self.received]

    def body_of(self, last: str) -> object:
        """経路の最後の部分が last の要求の本文を返却する。"""
        return next(body for path, body in self.received if path.endswith(f"/{last}"))


@pytest.fixture
def recorder() -> Iterator[_Recorder]:
    """常駐サーバーの代わりを起動し、テストの後で止める。"""
    started = _Recorder()
    yield started
    started.released.set()
    started.server.shutdown()
    started.server.server_close()


def _run(
    event: str,
    port: int,
    *,
    with_session: bool = True,
    source: str = "startup",
    flow: bool = True,
    home: str | None = None,
    config_dir: str | None = None,
    extra_env: dict[str, str] | None = None,
    extra_input: dict[str, object] | None = None,
) -> subprocess.CompletedProcess[str]:
    """システムの python3 でフックを呼ぶ。extra_input は、フックの入力に加える値。"""
    python = shutil.which("python3", path=SYSTEM_PATH)
    assert python is not None
    env = {
        "PATH": SYSTEM_PATH,
        "HOME": home or os.environ.get("HOME", "/tmp"),
        "MINDSTELLA_PORT": str(port),
        "TMUX_PANE": "%3",
    }
    # 起動したアカウントの設定のフォルダを引き渡すとき
    if config_dir is not None:
        env["CLAUDE_CONFIG_DIR"] = config_dir
    # MindStella のセッション: ID と、引き渡すときは進め方の文書の場所
    if with_session:
        env["MINDSTELLA_SESSION"] = SESSION_ID
        if flow:
            env["MINDSTELLA_FLOW"] = FLOW
    env.update(extra_env or {})
    return subprocess.run(
        [python, str(HOOK_SCRIPT), event],
        input=json.dumps({"session_id": "c-1", "source": source, **(extra_input or {})}),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=HOOK_TIMEOUT_SEC,
        check=False,
    )


def _context(completed: subprocess.CompletedProcess[str]) -> str:
    """標準出力の注入文を返却する。"""
    return as_str(as_dict(as_dict(cast("object", json.loads(completed.stdout)))["hookSpecificOutput"])["additionalContext"])


def _write_common_prompt(tmp_path: Path) -> None:
    """共通のセッションプロンプトのファイルに本文 S1 を書き込む。"""
    path = tmp_path / "xdg" / "mindstella" / "session-prompts.md"
    path.parent.mkdir(parents=True)
    path.write_text("- 共通の S1\n", encoding="utf-8")


def _write_sources(tmp_path: Path, folders: dict[str, Path]) -> None:
    """project-index の端末の設定のファイルに、ID とワークスペースのフォルダの行を書き込む。"""
    path = tmp_path / "xdg" / "project-index" / "settings.yaml"
    path.parent.mkdir(parents=True)
    write_yaml(path, {"sources": [{"id": source, "config": [str(folder / RECORD_DIR / "project-index.yaml")]} for source, folder in folders.items()]})


def _fallback_env(tmp_path: Path, *, venv: str = sys.prefix) -> dict[str, str]:
    """セッションプロンプトと文書をファイルから読み込むための環境変数を返却する。"""
    return {"MINDSTELLA_WORKSPACE": WORKSPACE_ID, "XDG_CONFIG_HOME": str(tmp_path / "xdg"), "MINDSTELLA_VENV": venv}


def test_normal(recorder: _Recorder, tmp_path: Path) -> None:
    """SessionStart で出来事を設定のフォルダとともに送信し、『再開の状況』の注入文を注入する（正常系）。"""
    # 実行
    completed = _run(
        "session-start", recorder.port, home=str(tmp_path), config_dir="~/claude-sub1"
    )
    # 検証
    assert completed.returncode == 0, completed.stderr
    path, body = recorder.received[0]
    assert path == f"/_admin/sessions/{SESSION_ID}/events"
    assert (as_dict(body)["event"], as_dict(body)["claude_session_id"], as_dict(body)["pane"], as_dict(body)["source"]) == (
        "session_start",
        "c-1",
        "%3",
        "startup",
    )
    assert as_dict(body)["claude_config_dir"] == f"{tmp_path}/claude-sub1"
    assert _context(completed) == STARTUP_RESUME["context"]
    assert recorder.paths() == ["events", "resume", "read_point"]
    assert recorder.body_of("resume") == {"source": "startup"}
    assert recorder.body_of("read_point") == {"until_seq": 0}


def test_normal_when_config_dir_not_set(recorder: _Recorder, tmp_path: Path) -> None:
    """CLAUDE_CONFIG_DIR が無ければ ~/.claude の絶対パスを送信する（正常系）。"""
    # 実行
    completed = _run("session-start", recorder.port, home=str(tmp_path))
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert as_dict(recorder.received[0][1])["claude_config_dir"] == f"{tmp_path}/.claude"


def test_normal_when_ordinary_session(recorder: _Recorder) -> None:
    """MINDSTELLA_SESSION が無ければ何もしない（正常系）。"""
    # 実行
    completed = _run("session-start", recorder.port, with_session=False)
    # 検証
    assert (completed.returncode, completed.stdout) == (0, "")
    assert recorder.received == []


def test_error_when_server_down() -> None:
    """常駐サーバーへつながらなければ、標準エラーに 1 行書いて終了コード 0（異常系）。"""
    # 実行
    completed = _run("stop", free_port())
    # 検証
    assert completed.returncode == 0
    assert "[mindstella]" in completed.stderr


def test_normal_when_resumed(recorder: _Recorder) -> None:
    """SessionStart の compact で、再開の状況を注入し、注入文を書き込んだ後に前回参照した時点を進める（正常系）。"""
    # 準備
    recorder.resume_body = RESUMED_RESUME
    # 実行
    completed = _run("session-start", recorder.port, source="compact", flow=False)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert recorder.paths() == ["events", "resume", "read_point"]
    assert recorder.body_of("resume") == {"source": "compact"}
    assert recorder.body_of("read_point") == {"until_seq": 7}
    assert _context(completed) == RESUMED_RESUME["context"]


def test_normal_when_resume_unavailable(recorder: _Recorder, tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """再開の状況が 200 でないと、セッションプロンプトをファイルから読み込んで注入し、前回参照した時点を進めない（正常系）。"""
    # 準備
    recorder.resume_status = 500
    recorder.resume_body = {"detail": "描けません"}
    _write_common_prompt(tmp_path)
    root = make_workspace(raw_files={"session-prompts.md": "- ワークスペースの S2\n"})
    _write_sources(tmp_path, {WORKSPACE_ID: root})
    # 実行
    completed = _run("session-start", recorder.port, source="resume", home=str(tmp_path), extra_env=_fallback_env(tmp_path))
    # 検証
    assert completed.returncode == 0
    context = _context(completed)
    assert "再開しました" in context
    assert context.index("セッションプロンプト") < context.index("- 共通の S1") < context.index("- ワークスペースの S2")
    assert "mindstella/startup" in context
    assert "配信元 aituber の flow-script" in context
    assert "再開の状況を取得できなかった" in context
    assert "件です" not in context
    assert "前回参照した後に追加した・変えた項目" not in context
    assert recorder.paths() == ["events", "resume"]
    assert "[mindstella] 再開の状況を取得できません" in completed.stderr


def test_error_when_resume_timeout(recorder: _Recorder, tmp_path: Path, make_workspace: MakeWorkspace, valid_settings: dict[str, object]) -> None:
    """再開の状況の応答が上限を超えると打ち切り、セッションプロンプトと圧縮の後に注入する文書をファイルから読み込んで注入する（異常系）。"""
    # 準備
    recorder.resume_delay_sec = SLOW_RESUME_SEC
    _write_common_prompt(tmp_path)
    root = make_workspace(settings={**valid_settings, "compact_docs": ["docs/M1.md"]}, bodies={"M1.md": "M1 の本文"})
    _write_sources(tmp_path, {WORKSPACE_ID: root})
    # 実行
    limits: dict[str, object] = {"ENV_WAITS": {"MINDSTELLA_HOOK_RESUME_TIMEOUT": RESUME_LIMIT_SEC}}
    completed = _run(
        "session-start",
        recorder.port,
        source="compact",
        home=str(tmp_path),
        extra_env={**_fallback_env(tmp_path), **override_env(tmp_path, {"mindstella.shared.wait_limits": limits})},
    )
    # 検証
    assert completed.returncode == 0
    context = _context(completed)
    assert "圧縮しました" in context
    assert context.index("セッションプロンプト") < context.index("- 共通の S1")
    assert COMPACT_REREAD_LINE in context
    assert "## docs/M1.md" in context
    assert "M1 の本文" in context
    assert len(context) <= CONTEXT_LIMIT
    assert recorder.paths() == ["events", "resume"]
    assert "[mindstella] 再開の状況を取得できません" in completed.stderr
    assert "時間切れ: 1 秒（環境変数: MINDSTELLA_HOOK_RESUME_TIMEOUT）" in completed.stderr


def test_error_when_session_end_timeout(recorder: _Recorder) -> None:
    """SessionEnd の送信は、Claude Code の上限より前に打ち切って終了コード 0 で終わる（異常系）。"""
    # 準備
    recorder.events_delay_sec = SLOW_EVENTS_SEC
    # 実行
    started = time.monotonic()
    completed = _run(
        "session-end", recorder.port, extra_env={"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": SESSION_END_LIMIT_MS}
    )
    elapsed = time.monotonic() - started
    # 検証
    assert completed.returncode == 0
    assert elapsed < SESSION_END_WITHIN_SEC
    assert recorder.paths() == ["events"]
    assert "時間切れ: 2 秒（環境変数: CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS）" in completed.stderr


def test_error_when_workspace_unresolved(tmp_path: Path) -> None:
    """project-index の端末の設定のファイルに行が無いと、共通のセッションプロンプトと進め方の文書の場所を注入する（異常系）。"""
    # 準備
    _write_common_prompt(tmp_path)
    _write_sources(tmp_path, {})
    # 実行
    completed = _run("session-start", free_port(), source="compact", home=str(tmp_path), extra_env=_fallback_env(tmp_path))
    # 検証
    assert completed.returncode == 0
    context = _context(completed)
    assert "圧縮しました" in context
    assert context.index("セッションプロンプト") < context.index("- 共通の S1")
    assert COMPACT_REREAD_LINE in context
    assert "配信元 aituber の flow-script" in context
    assert f"ワークスペースの行がありません: {WORKSPACE_ID}" in completed.stderr


def test_error_when_session_prompts_unavailable(tmp_path: Path) -> None:
    """仮想環境が無く子プロセスを起動できないと、フックが持つ短い文のみを注入する（異常系）。"""
    # 準備
    _write_common_prompt(tmp_path)
    # 実行
    completed = _run("session-start", free_port(), source="compact", home=str(tmp_path), extra_env=_fallback_env(tmp_path, venv=str(tmp_path / "missing")))
    # 検証
    assert completed.returncode == 0
    context = _context(completed)
    assert "圧縮しました" in context
    assert FLOW in context
    assert "mindstella/startup" in context
    assert COMPACT_REREAD_LINE in context
    assert "セッションプロンプト" not in context
    assert "[mindstella] 決まりと文書の注入文を作れません" in completed.stderr


def test_normal_when_changes_overflow(recorder: _Recorder) -> None:
    """再開の状況に超えた分があると、注入文を注入し、前回参照した時点を進めない（正常系）。"""
    # 準備
    recorder.resume_body = OVERFLOW_RESUME
    # 実行
    completed = _run("session-start", recorder.port, source="compact")
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert _context(completed) == OVERFLOW_RESUME["context"]
    assert "read_point" not in recorder.paths()


def test_normal_when_interrupted(recorder: _Recorder) -> None:
    """Interrupt の source・reason・prompt_id を送信する（正常系）。"""
    # 実行
    completed = _run(
        "interrupt", recorder.port, source="user", extra_input={"reason": "stop", "prompt_id": "p1"}
    )
    # 検証
    assert (completed.returncode, completed.stdout) == (0, "")
    [(path, received)] = recorder.received
    assert path == f"/_admin/sessions/{SESSION_ID}/events"
    body = as_dict(received)
    assert (body["event"], body["source"], body["reason"], body["prompt_id"]) == (
        "interrupt",
        "user",
        "stop",
        "p1",
    )


def test_normal_when_child_claude(recorder: _Recorder) -> None:
    """常駐サーバーが子の Claude と判定すれば、注入しない（正常系）。"""
    # 準備
    recorder.events_body = {"recorded": False, "child_claude": True, "block_reason": None}
    # 実行
    completed = _run("session-start", recorder.port)
    # 検証
    assert (completed.returncode, completed.stdout) == (0, "")
    assert recorder.paths() == ["events"]


@pytest.fixture
def claude_process(tmp_path: Path) -> Iterator[subprocess.Popen[str]]:
    """名前が `claude` の代わりのプロセスを起動する。標準入力で受けた引数と環境変数でフックを起動し、終了コードを出力する。"""
    python = shutil.which("python3", path=SYSTEM_PATH)
    assert python is not None
    path = tmp_path / "claude"
    path.write_text(
        f"""#!{python}
import json, subprocess, sys
for line in sys.stdin:
    wanted = json.loads(line)
    completed = subprocess.run(wanted["args"], input="{{}}", env=wanted["env"], text=True, stdout=subprocess.DEVNULL, check=False)
    print(completed.returncode, flush=True)
""",
        encoding="utf-8",
    )
    path.chmod(0o755)
    process = subprocess.Popen(
        [str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    )
    yield process
    process.kill()
    process.communicate()


@pytest.mark.parametrize(
    "event", ["session-start", "session-end", "prompt-submit", "stop", "stop-failure", "interrupt"]
)
def test_normal_when_pid_sent(
    recorder: _Recorder, claude_process: subprocess.Popen[str], event: str
) -> None:
    """どの出来事でも、フックを呼んだ Claude Code のプロセスの PID を送信する（正常系）。"""
    # 準備
    python = shutil.which("python3", path=SYSTEM_PATH)
    env = {"PATH": SYSTEM_PATH, "MINDSTELLA_SESSION": SESSION_ID, "MINDSTELLA_PORT": str(recorder.port)}
    assert claude_process.stdin is not None
    assert claude_process.stdout is not None
    # 実行
    claude_process.stdin.write(json.dumps({"args": [python, str(HOOK_SCRIPT), event], "env": env}) + "\n")
    claude_process.stdin.flush()
    returncode = cast("str", claude_process.stdout.readline())
    # 検証
    assert returncode == "0\n"
    body = as_dict(recorder.body_of("events"))
    assert (body["pid"], body["pid_started_at"]) == (claude_process.pid, started_at(claude_process.pid))


def test_error_when_event_response_unavailable(recorder: _Recorder) -> None:
    """出来事の送信に失敗すれば、注入は続け、前回参照した時点を進めない（異常系）。"""
    # 準備
    recorder.events_status = 500
    recorder.events_body = {"detail": "記録できません"}
    recorder.resume_body = RESUMED_RESUME
    # 実行
    completed = _run("session-start", recorder.port, source="resume")
    # 検証
    assert completed.returncode == 0
    assert _context(completed) == RESUMED_RESUME["context"]
    assert recorder.paths() == ["events", "resume"]
    assert "[mindstella]" in completed.stderr


# 借りたアカウント名（エンコードが必要な文字を含む）と、送信も出力もしてはいけない値の見本
BORROWED_ACCOUNT = "サブ 1,main"
PRIVATE_SAMPLE = "private-sample-0123456789"

# claude-balancer の exec が Claude Code のプロセスに引き渡す属性
BORROWED_ATTRIBUTES = "claude_balancer.account=%E3%82%B5%E3%83%96%201%2Cmain,claude_balancer.client=mindstella,claude_balancer.lease_id=L-1"


def _run_from_claude(tmp_path: Path, port: int, process_env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """名前が `claude` の代わりのプロセスを process_env で起動し、本物と同じく `OTEL_` で始まる環境変数を除いて SessionStart のフックを呼ぶ。"""
    python = shutil.which("python3", path=SYSTEM_PATH)
    assert python is not None
    path = tmp_path / "claude"
    path.write_text(
        f"""#!{python}
import os, subprocess, sys
env = {{name: value for name, value in os.environ.items() if not name.startswith("OTEL_")}}
sys.exit(subprocess.run(sys.argv[1:], env=env, check=False).returncode)
""",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return subprocess.run(
        [str(path), python, str(HOOK_SCRIPT), "session-start"],
        input=json.dumps({"session_id": "c-1", "source": "startup"}),
        env={"PATH": SYSTEM_PATH, "HOME": str(tmp_path), "MINDSTELLA_SESSION": SESSION_ID, "MINDSTELLA_PORT": str(port), **process_env},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=HOOK_TIMEOUT_SEC,
        check=False,
    )


def test_normal_when_account_borrowed(recorder: _Recorder, tmp_path: Path) -> None:
    """Claude Code のプロセスの環境変数から、借りたアカウント名のみをデコードして送信する（正常系）。"""
    # 準備（`OTEL_EXPORTER_OTLP_HEADERS` は、フックに引き継がれない環境変数の例）
    process_env = {
        "OTEL_RESOURCE_ATTRIBUTES": BORROWED_ATTRIBUTES,
        "OTEL_EXPORTER_OTLP_HEADERS": f"authorization={PRIVATE_SAMPLE}",
        "CLAUDE_CODE_OAUTH_TOKEN": PRIVATE_SAMPLE,
    }
    # 実行
    completed = _run_from_claude(tmp_path, recorder.port, process_env)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert as_dict(recorder.body_of("events"))["balancer_account"] == BORROWED_ACCOUNT
    assert PRIVATE_SAMPLE not in json.dumps(recorder.received, ensure_ascii=False)
    assert PRIVATE_SAMPLE not in completed.stdout + completed.stderr


@pytest.mark.parametrize(
    "process_env",
    [
        pytest.param({}, id="no-variable"),
        pytest.param({"OTEL_RESOURCE_ATTRIBUTES": "service.name=claude-code"}, id="no-account"),
    ],
)
def test_normal_when_account_not_found(recorder: _Recorder, tmp_path: Path, process_env: dict[str, str]) -> None:
    """借りたアカウント名を取得できなければ、送信せずに注入を続ける（正常系）。"""
    # 実行
    completed = _run_from_claude(tmp_path, recorder.port, process_env)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert "balancer_account" not in as_dict(recorder.body_of("events"))
    assert "resume" in recorder.paths()
    assert _context(completed) == STARTUP_RESUME["context"]


# 待っている作業の、Claude Code のフックの入力の値
RAW_TASK: dict[str, object] = {"id": "b1", "type": "shell", "status": "running", "description": "", "command": "pytest"}
RAW_CRON: dict[str, object] = {"id": "k1", "prompt": "確認", "schedule": "*/15 * * * *", "recurring": True, "next_fire_at": 1798544700000}

# 待っている作業・終了を止めた後の応答か・モデルとコンテキストの上限のキー
STOP_KEYS = ("background_tasks", "session_crons", "stop_hook_active", "model", "context_window")


@pytest.mark.parametrize(
    "stop_input",
    [
        pytest.param({"background_tasks": [RAW_TASK], "session_crons": [RAW_CRON], "stop_hook_active": False}, id="waiting"),
        pytest.param({"background_tasks": [], "session_crons": [], "stop_hook_active": True}, id="empty"),
        pytest.param(
            {
                "background_tasks": [],
                "session_crons": [],
                "stop_hook_active": False,
                "model": "claude-haiku-5-5",
                "context_window": {"context_window_size": 200_000, "used_percentage": 12.5},
            },
            id="context",
        ),
        pytest.param({}, id="missing"),
    ],
)
def test_normal_when_stopped(recorder: _Recorder, stop_input: dict[str, object]) -> None:
    """待っている作業・モデル・コンテキストの上限を送信し、block_reason が無ければ応答の終了を止めない（正常系）。"""
    # 実行
    completed = _run("stop", recorder.port, extra_input=stop_input)
    # 検証
    assert (completed.returncode, completed.stdout) == (0, ""), completed.stderr
    body = as_dict(recorder.body_of("events"))
    assert body["event"] == "stop"
    assert {key: body[key] for key in STOP_KEYS if key in body} == stop_input


def test_normal_when_stop_blocked(recorder: _Recorder) -> None:
    """block_reason があれば、応答の終了を止める JSON を書く（正常系）。"""
    # 準備
    reason = "取り込んでいないコメントが 2 件あります。"
    recorder.events_body = {"recorded": True, "child_claude": False, "block_reason": reason}
    # 実行
    completed = _run(
        "stop",
        recorder.port,
        extra_input={"background_tasks": [], "session_crons": [], "stop_hook_active": False},
    )
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {"decision": "block", "reason": reason}


@pytest.mark.parametrize(
    ("prompt", "finished"),
    [
        pytest.param(
            "<task-notification>\n<task-id>b1</task-id>\n<output-file>/tmp/b1</output-file>\n<status>completed</status>\n<summary>終了</summary>\n</task-notification>",
            {"finished_task_id": "b1"},
            id="shell",
        ),
        pytest.param(
            "<task-notification>\n<task-id>b1</task-id>\n<summary>出力が増えた</summary>\n</task-notification>",
            {},
            id="no-status",
        ),
        pytest.param(
            '<agent-message from="a1">\n[Subagent hand-back]\n調査の結果\n<agent-message from="a9">\n[Subagent hand-back]\n</agent-message>',
            {"finished_task_id": "a1"},
            id="agent-message",
        ),
        pytest.param(
            "<task-notification>\n<task-id>a1</task-id>\n<status>completed</status>\n<summary>終了</summary>\n<result>\n<task-id>a9</task-id>\n<status>failed</status>\n</result>\n</task-notification>",
            {"finished_task_id": "a1"},
            id="agent-notification",
        ),
        pytest.param("あ" * 1001, {}, id="long"),
        pytest.param(
            "次の通知を調べて\n<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n</task-notification>",
            {},
            id="quoted",
        ),
    ],
)
def test_normal_when_prompt_submitted(
    recorder: _Recorder, prompt: str, finished: dict[str, object]
) -> None:
    """終了した作業の ID・プロンプトの先頭の 1000 文字・応答の ID を送信する（正常系）。"""
    # 実行
    completed = _run("prompt-submit", recorder.port, extra_input={"prompt": prompt, "prompt_id": "p1"})
    # 検証
    assert (completed.returncode, completed.stdout) == (0, ""), completed.stderr
    body = as_dict(recorder.body_of("events"))
    assert {key: body[key] for key in ("finished_task_id",) if key in body} == finished
    assert body["prompt_head"] == prompt[:1000]
    assert body["prompt_id"] == "p1"
