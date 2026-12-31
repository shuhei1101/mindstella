"""検証・反映作業のスクリプトが、本物のワークスペースと本番のゲートウェイから隔てた一時の常駐サーバーを起動し、終了・例外・シグナルのどれでも止める。

スキル専用の仮想環境の Python で、プラグインのフォルダの `src/` を `sys.path` に追加してから、`from mindstella.reflection import temp_server` で読み込む。

    with temp_server.temp_server(Path(tmp) / "mindstella") as server:
        ...  # server.port の常駐サーバーへ送信する
"""

from __future__ import annotations

import contextlib
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from mindstella.features.preview import serve
from mindstella.launch import ensure_server
from mindstella.server import server, server_log, startup
from mindstella.shared import wait_limits
from mindstella.shared.plugin_paths import ENTRYPOINTS_DIR

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping
    from pathlib import Path
    from types import FrameType

# 一時の常駐サーバーとして起動するスクリプト
SERVER_SCRIPT = ENTRYPOINTS_DIR / "server.py"

# SIGTERM を送信してから終わるまで待つ秒数。超えたら SIGKILL を送信する
# （隔てた起動はフックを待たずに終わるため、これを超えるのは止まったときだけ）
STOP_TIMEOUT_SEC = 10.0

# 一時の常駐サーバーの標準出力と標準エラーを追記する、state_dir の直下のファイルの名前
LOG_FILE_NAME = "server.log"

# 空きポートを OS に割り当てさせる待ち受けのホスト
_LISTEN_HOST = "127.0.0.1"


@dataclass(frozen=True, slots=True, kw_only=True)
class TempServer:
    """起動した一時の常駐サーバーのプロセス・ポート・フォルダ。"""

    process: subprocess.Popen[bytes]
    port: int
    # 一時の状態・設定のフォルダ（state/・config/）を配置するフォルダ
    state_dir: Path
    # 標準出力と標準エラーを追記するファイル（state_dir / LOG_FILE_NAME）
    log_file: Path


class TempServerExitedError(Exception):
    """起動したプロセスが待ち受ける前に終わった。"""

    def __init__(self, returncode: int, log_file: Path) -> None:
        """終了コードと記録のファイルを持たせる。"""
        super().__init__(
            f"一時の常駐サーバーが待ち受ける前に終わりました（終了コード {returncode}）。記録: {log_file}"
        )
        self.returncode = returncode
        self.log_file = log_file


class TempServerStartTimeoutError(Exception):
    """起動したプロセスが終わらないまま上限の秒数までに状態の GET へ応答しない。"""

    def __init__(self, timeout: float, log_file: Path) -> None:
        """待った秒数をメッセージに入れ、記録のファイルを持たせる。"""
        super().__init__(
            f"一時の常駐サーバーが {timeout} 秒までに応答しませんでした。記録: {log_file}"
        )
        self.log_file = log_file


def build_temp_environ(
    environ: Mapping[str, str], state_dir: Path, port: int, parent_pid: int
) -> dict[str, str]:
    """呼ぶ側の環境変数からフックと記録のファイルを除き、ポート・一時のフォルダ・隔てた起動・起動元を指定した環境変数を返却する。"""
    # 本番のゲートウェイへ届かず、本番の記録のファイルへ書き込まないよう、フックと記録のファイルの環境変数を受け継がない
    result = {
        key: value
        for key, value in environ.items()
        if key not in (serve.START_HOOK_ENV, serve.STOP_HOOK_ENV, serve.CHECK_HOOK_ENV, server_log.LOG_FILE_ENV)
    }
    result[server.PORT_ENV] = str(port)
    # 本物のワークスペースの台帳・設定を参照しない一時のフォルダ
    result["XDG_STATE_HOME"] = str(state_dir / "state")
    result["XDG_CONFIG_HOME"] = str(state_dir / "config")
    result[startup.ISOLATED_ENV] = "1"
    # 呼ぶ側が SIGKILL で終わっても、常駐サーバーが起動元の監視で終わる
    result[startup.PARENT_PID_ENV] = str(parent_pid)
    return result


def start_temp_server(
    state_dir: Path,
    *,
    environ: Mapping[str, str] | None = None,
    python: str = sys.executable,
    script: Path = SERVER_SCRIPT,
) -> TempServer:
    """空きポートと一時のフォルダで隔てた常駐サーバーを起動し、状態の GET に応答するまで待つ。"""
    state_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    log_file = state_dir / LOG_FILE_NAME
    env = build_temp_environ(os.environ if environ is None else environ, state_dir, port, os.getpid())
    with log_file.open("ab") as log:
        process = subprocess.Popen(
            [python, str(script)],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    try:
        _wait_until_listening(process, port, log_file)
    except BaseException:
        # 待ち受けなかった・待つ間にシグナルを受けた: 起動したプロセスを残さない
        stop_temp_server(process)
        raise
    return TempServer(process=process, port=port, state_dir=state_dir, log_file=log_file)


def stop_temp_server(process: subprocess.Popen[bytes]) -> None:
    """一時の常駐サーバーに SIGTERM を送信して終わるまで待ち、STOP_TIMEOUT_SEC を超えたら SIGKILL を送信する。"""
    # 既に終わっている: 何もしない
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=STOP_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        # SIGTERM で止まらない: SIGKILL で止める
        process.kill()
        process.wait()


@contextlib.contextmanager
def temp_server(
    state_dir: Path, *, environ: Mapping[str, str] | None = None, python: str = sys.executable
) -> Generator[TempServer]:
    """with の間だけ一時の常駐サーバーを起動し、抜けるとき（正常・例外・SIGTERM・SIGINT）に止める。"""
    # SIGTERM を SystemExit にして finally まで進める（メインスレッドでしかハンドラーを配置できない）
    in_main = threading.current_thread() is threading.main_thread()
    previous = signal.signal(signal.SIGTERM, _exit_on_sigterm) if in_main else None
    started: TempServer | None = None
    try:
        started = start_temp_server(state_dir, environ=environ, python=python, script=SERVER_SCRIPT)
        yield started
    finally:
        if started is not None:
            stop_temp_server(started.process)
        if in_main:
            signal.signal(signal.SIGTERM, signal.SIG_DFL if previous is None else previous)


def _wait_until_listening(process: subprocess.Popen[bytes], port: int, log_file: Path) -> None:
    """START_POLL_SEC ごとに状態の GET を送信し、起動したプロセスの mindstella の状態が返るまで待つ。"""
    # 上限は呼ぶたびに参照する（テストが差し替える）
    timeout = wait_limits.ENV_WAITS["MINDSTELLA_SERVER_START_TIMEOUT"]
    deadline = time.monotonic() + timeout
    while True:
        status = ensure_server.fetch_status(port)
        # 起動したプロセスの状態が返った: 待ち受けている（同じポートの別の常駐サーバーの応答では待ち続ける）
        if isinstance(status, dict) and status.get("pid") == process.pid:
            return
        returncode = process.poll()
        # 待ち受ける前に終わった: 記録のファイルを添えて送出する
        if returncode is not None:
            raise TempServerExitedError(returncode, log_file)
        # 上限を超えた: 呼ぶ側が止めて送出する
        if time.monotonic() >= deadline:
            raise TempServerStartTimeoutError(timeout, log_file)
        time.sleep(ensure_server.START_POLL_SEC)


def _exit_on_sigterm(signum: int, frame: FrameType | None) -> None:
    """SIGTERM を受けたら、終了コード 128 + SIGTERM の SystemExit を送出する。"""
    raise SystemExit(128 + signal.SIGTERM)


def _free_port() -> int:
    """127.0.0.1 のポート 0 を bind して OS が割り当てた空きポートを返却する（ソケットは閉じる）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((_LISTEN_HOST, 0))
        return cast("tuple[str, int]", probe.getsockname())[1]
