"""temp_server.py（反映作業から起動する一時の常駐サーバー）の単体テスト。"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from typing import TYPE_CHECKING, cast

import pytest
from mindstella.launch import ensure_server
from mindstella.reflection import temp_server

from json_values import as_dict
from wait_helpers import set_env_waits

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

# 受けた環境変数を書き込むファイルのパスを、テストのスクリプトへ指定する環境変数の名前
ENV_DUMP_ENV = "TEMP_SERVER_TEST_ENV_DUMP"

# 自分のプロセスの ID を書き込むファイルのパスを、テストのスクリプトへ指定する環境変数の名前
PID_FILE_ENV = "TEMP_SERVER_TEST_PID_FILE"

# 先に待ち受けさせるテストのスクリプトが応答するまで待つ上限の秒数
STATUS_WAIT_SEC = 10.0

# MINDSTELLA_PORT で待ち受け、状態の GET に mindstella の状態を返却し、受けた環境変数を書き込むテストのスクリプト
FAKE_SERVER_SCRIPT = f"""
import http.server
import json
import os

dump = os.environ.get("{ENV_DUMP_ENV}")
if dump:
    with open(dump, "w", encoding="utf-8") as file:
        json.dump(dict(os.environ), file)


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"name": "mindstella", "pid": os.getpid()}}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


http.server.HTTPServer(("127.0.0.1", int(os.environ["MINDSTELLA_PORT"])), Handler).serve_forever()
"""

# MINDSTELLA_PORT を bind できずに終了コード 1 で終わるテストのスクリプト
BINDING_SCRIPT = """
import os
import socket

socket.socket().bind(("127.0.0.1", int(os.environ["MINDSTELLA_PORT"])))
"""

# 標準エラーに 1 行書き込んで終了コード 1 で終わるテストのスクリプト
EXITING_SCRIPT = """
import sys

print("起動できませんでした", file=sys.stderr)
sys.exit(1)
"""

# 自分のプロセスの ID を書き込み、準備ができた 1 行を出して、待ち受けずに眠り続けるテストのスクリプト
SLEEPING_SCRIPT = f"""
import os
import time

with open(os.environ["{PID_FILE_ENV}"], "w", encoding="utf-8") as file:
    file.write(str(os.getpid()))
print("ready", flush=True)
time.sleep(60)
"""

# SIGTERM を無視して眠り続けるテストのスクリプト
IGNORING_SCRIPT = """
import signal
import sys
import time

signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("ready", flush=True)
time.sleep(60)
"""


def _write_script(folder: Path, name: str, text: str) -> Path:
    """テストのスクリプトを folder に書き込んでパスを返却する。"""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def _run_temp_server(
    state_dir: Path, started: list[subprocess.Popen[bytes]], body: Callable[[], None]
) -> None:
    """一時の常駐サーバーを `with` で起動し、子プロセスを started に入れてから body を呼ぶ。"""
    with temp_server.temp_server(state_dir, environ={"PATH": os.environ["PATH"]}) as server:
        started.append(server.process)
        body()


def _wait_status(port: int) -> None:
    """そのポートの状態の GET が応答するまで待つ。上限を過ぎたらテストを止める。"""
    deadline = time.monotonic() + STATUS_WAIT_SEC
    while ensure_server.fetch_status(port) is None:
        assert time.monotonic() < deadline, f"ポート {port} の状態の GET が応答しません"
        time.sleep(ensure_server.START_POLL_SEC)


def _raise_runtime_error() -> None:
    """`with` の本体の失敗の代わりに RuntimeError を送出する。"""
    msg = "本体で失敗"
    raise RuntimeError(msg)


def _send_sigterm_to_self() -> None:
    """自分のプロセスへ SIGTERM を送信する。"""
    os.kill(os.getpid(), signal.SIGTERM)


@pytest.fixture
def processes() -> Iterator[list[subprocess.Popen[bytes]]]:
    """テストで起動した子プロセスを入れる並びを返却し、使用し終えたら残った子プロセスを止める。"""
    started: list[subprocess.Popen[bytes]] = []
    yield started
    for process in started:
        if process.poll() is None:
            process.kill()
            process.wait()


def test_build_temp_environ(tmp_path: Path) -> None:
    """フックと記録のファイルを除き、隔てる値を入れ、ほかの値を残す（正常系）。"""
    # 準備
    environ = {
        "MINDSTELLA_PREVIEW_START_HOOK": "pub add",
        "MINDSTELLA_PREVIEW_STOP_HOOK": "pub rm",
        "MINDSTELLA_PREVIEW_CHECK_HOOK": "pub check",
        "MINDSTELLA_LOG_FILE": "/h/.mindmap/server.log",
        "MINDSTELLA_PORT": "8784",
        "PATH": "/usr/bin",
        "PROJECT_INDEX_PORT": "8786",
    }
    before = dict(environ)
    # 実行
    result = temp_server.build_temp_environ(environ, tmp_path, 12345, 99)
    # 検証
    assert result == {
        "MINDSTELLA_PORT": "12345",
        "PATH": "/usr/bin",
        "PROJECT_INDEX_PORT": "8786",
        "XDG_STATE_HOME": str(tmp_path / "state"),
        "XDG_CONFIG_HOME": str(tmp_path / "config"),
        "MINDSTELLA_ISOLATED": "1",
        "MINDSTELLA_PARENT_PID": "99",
    }
    assert environ == before


def test_start_temp_server(tmp_path: Path, processes: list[subprocess.Popen[bytes]]) -> None:
    """状態の GET に応答するまで待ち、隔てた環境変数で起動する（正常系）。"""
    # 準備
    script = _write_script(tmp_path / "scripts", "server.py", FAKE_SERVER_SCRIPT)
    dump = tmp_path / "environ.json"
    environ = {"PATH": os.environ["PATH"], "MINDSTELLA_PREVIEW_START_HOOK": "pub add", ENV_DUMP_ENV: str(dump)}
    # 実行
    server = temp_server.start_temp_server(tmp_path / "temp", environ=environ, script=script)
    processes.append(server.process)
    # 検証
    status = ensure_server.fetch_status(server.port)
    assert isinstance(status, dict)
    assert status["name"] == "mindstella"
    received = as_dict(cast("object", json.loads(dump.read_text(encoding="utf-8"))))
    assert received["MINDSTELLA_ISOLATED"] == "1"
    assert received["MINDSTELLA_PARENT_PID"] == str(os.getpid())
    assert "MINDSTELLA_PREVIEW_START_HOOK" not in received
    assert server.log_file == tmp_path / "temp" / "server.log"
    temp_server.stop_temp_server(server.process)


def test_start_temp_server_when_exited(tmp_path: Path) -> None:
    """待ち受ける前に終わったら記録のファイルを添えて送出する（異常系）。"""
    # 準備
    script = _write_script(tmp_path / "scripts", "server.py", EXITING_SCRIPT)
    # 実行・検証
    with pytest.raises(temp_server.TempServerExitedError) as raised:
        temp_server.start_temp_server(tmp_path / "temp", environ={"PATH": os.environ["PATH"]}, script=script)
    assert raised.value.returncode == 1
    assert "起動できませんでした" in raised.value.log_file.read_text(encoding="utf-8")
    assert str(raised.value.log_file) in str(raised.value)


def test_start_temp_server_when_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """上限まで応答しなければ止めて送出する（異常系）。"""
    # 準備
    set_env_waits(monkeypatch, {"MINDSTELLA_SERVER_START_TIMEOUT": 0.5})
    script = _write_script(tmp_path / "scripts", "server.py", SLEEPING_SCRIPT)
    pid_file = tmp_path / "pid.txt"
    environ = {"PATH": os.environ["PATH"], PID_FILE_ENV: str(pid_file)}
    # 実行・検証
    with pytest.raises(temp_server.TempServerStartTimeoutError):
        temp_server.start_temp_server(tmp_path / "temp", environ=environ, script=script)
    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_start_temp_server_when_other_server_responds(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    free_port: int,
    processes: list[subprocess.Popen[bytes]],
) -> None:
    """同じポートで別の常駐サーバーが応答しても、待ち受けたとみなさない（異常系）。"""
    # 準備（先に待ち受けた側は、起動したプロセスと異なる pid を返却する）
    other_script = _write_script(tmp_path / "scripts", "other.py", FAKE_SERVER_SCRIPT)
    script = _write_script(tmp_path / "scripts", "server.py", BINDING_SCRIPT)
    other = subprocess.Popen(
        [sys.executable, str(other_script)],
        env={"PATH": os.environ["PATH"], "MINDSTELLA_PORT": str(free_port)},
    )
    processes.append(other)
    _wait_status(free_port)
    monkeypatch.setattr(temp_server, "_free_port", lambda: free_port)
    # 実行・検証
    with pytest.raises(temp_server.TempServerExitedError) as raised:
        temp_server.start_temp_server(tmp_path / "temp", environ={"PATH": os.environ["PATH"]}, script=script)
    assert raised.value.returncode == 1
    status = ensure_server.fetch_status(free_port)
    assert isinstance(status, dict)
    assert status["pid"] == other.pid


@pytest.mark.parametrize(
    "script",
    [
        pytest.param(SLEEPING_SCRIPT, id="sleeping"),
        pytest.param(IGNORING_SCRIPT, id="ignoring_sigterm"),
        pytest.param(EXITING_SCRIPT, id="exited"),
    ],
)
def test_stop_temp_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    processes: list[subprocess.Popen[bytes]],
    script: str,
) -> None:
    """SIGTERM で止め、止まらなければ SIGKILL で止める（正常系）。"""
    # 準備
    monkeypatch.setattr(temp_server, "STOP_TIMEOUT_SEC", 0.5)
    path = _write_script(tmp_path / "scripts", "child.py", script)
    process = subprocess.Popen(
        [sys.executable, str(path)],
        env={"PATH": os.environ["PATH"], PID_FILE_ENV: str(tmp_path / "pid.txt")},
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )
    processes.append(process)
    # 子プロセスが起動し終える（SIGTERM を無視する設定を終える・終わる）まで 1 行または終了を待つ
    assert process.stdout is not None
    process.stdout.readline()
    # 実行
    temp_server.stop_temp_server(process)
    # 検証
    assert process.poll() is not None


def test_temp_server_when_body_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """本体が例外で抜けても止め、例外を伝える（正常系）。"""
    # 準備
    script = _write_script(tmp_path / "scripts", "server.py", FAKE_SERVER_SCRIPT)
    monkeypatch.setattr(temp_server, "SERVER_SCRIPT", script)
    handler_before = signal.getsignal(signal.SIGTERM)
    started: list[subprocess.Popen[bytes]] = []
    # 実行
    with pytest.raises(RuntimeError, match="本体で失敗"):
        _run_temp_server(tmp_path / "temp", started, _raise_runtime_error)
    # 検証
    assert len(started) == 1
    assert started[0].poll() is not None
    assert signal.getsignal(signal.SIGTERM) == handler_before


def test_temp_server_when_sigterm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SIGTERM を受けても止めてから終わる（正常系）。"""
    # 準備
    script = _write_script(tmp_path / "scripts", "server.py", FAKE_SERVER_SCRIPT)
    monkeypatch.setattr(temp_server, "SERVER_SCRIPT", script)
    started: list[subprocess.Popen[bytes]] = []
    # 実行
    with pytest.raises(SystemExit) as raised:
        _run_temp_server(tmp_path / "temp", started, _send_sigterm_to_self)
    # 検証
    assert raised.value.code == 143
    assert len(started) == 1
    assert started[0].poll() is not None
