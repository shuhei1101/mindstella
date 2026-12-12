"""実際の project-index を起動する結合テストの共通の関数と、文書の MCP の write_docs の前に割り込む中継。

project-index は、手元のクローンの `project-index serve` をテストごとの一時フォルダの端末の設定で起動する。
"""

from __future__ import annotations

import http.client
import json
import os
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import IO

import pytest
import yaml
from json_values import as_dict, is_dict
from workspace_fixtures import LISTEN_HOST, McpClient, free_port

# project-index のクローンを指す環境変数（無ければ利用者の端末の設定の `clone` を読み込む）
CLONE_ENV = "MINDSTELLA_TEST_PROJECT_INDEX_CLONE"

# project-index が待ち受けるまで待つ上限秒数と、確認する間隔
PI_START_TIMEOUT_SEC = 60
PI_POLL_SEC = 0.5

# project-index を止めるのを待つ上限秒数
PI_STOP_TIMEOUT_SEC = 10

# 中継が project-index の応答を待つ上限秒数
RELAY_TIMEOUT_SEC = 30

# 中継が応答の本文を 1 回に読み込む上限のバイト数
RELAY_CHUNK_BYTES = 65536

# 中継が project-index へ送信しないヘッダ（中継の接続ごとに決定するもの）
HOP_HEADERS = frozenset({"host", "connection", "keep-alive", "transfer-encoding", "content-length"})


@dataclass
class ProjectIndex:
    """起動した project-index の待ち受けのポートと出力のログ。"""

    port: int
    log_path: Path

    def client(self) -> McpClient:
        """project-index の文書の MCP へつなぐ。"""
        return McpClient(f"http://{LISTEN_HOST}:{self.port}/mcp")


def project_index_command() -> Path:
    """project-index のクローンの `project-index` を返却する。見つからなければ skip する。"""
    clone = os.environ.get(CLONE_ENV)
    if not clone:
        config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        settings = config_home / "project-index" / "settings.yaml"
        loaded: object = yaml.safe_load(settings.read_text(encoding="utf-8")) if settings.is_file() else None
        clone = loaded.get("clone") if is_dict(loaded) else None
    command = Path(str(clone)) / ".venv" / "bin" / "project-index" if clone else None
    if command is None or not command.is_file():
        pytest.skip(f"project-index のクローンが無い（{CLONE_ENV} か端末の設定の clone で指す）")
    return command


def wait_project_index(port: int, process: subprocess.Popen[str]) -> None:
    """project-index の `GET /settings/sources` が返るまで待つ。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + PI_START_TIMEOUT_SEC
    while True:
        assert process.poll() is None, "project-index が終わりました"
        try:
            with opener.open(f"http://{LISTEN_HOST}:{port}/settings/sources", timeout=PI_POLL_SEC):
                return
        except OSError:
            assert time.monotonic() < deadline, "project-index が待ち受けません"
            time.sleep(PI_POLL_SEC)


@contextmanager
def running_project_index(base: Path, allowed: Path) -> Generator[ProjectIndex]:
    """base の下の端末の設定で、allowed をワークスペースを作ってよいフォルダにした project-index を起動し、抜けるときに止める。"""
    command = project_index_command()
    settings = base / "pi" / "settings.yaml"
    settings.parent.mkdir(parents=True)
    settings.write_text(
        yaml.safe_dump(
            {
                "version": "1",
                "clone": str(command.parents[2]),
                "sources": [],
                "mindstella": {"allowed_dirs": [str(allowed)]},
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )
    port = free_port()
    log_path = base / "pi" / "serve.log"
    log: IO[str] = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(
        [str(command), "serve"],
        env={
            **os.environ,
            "PROJECT_INDEX_CONFIG": str(settings),
            "PROJECT_INDEX_PORT": str(port),
            "XDG_STATE_HOME": str(base / "pi-state"),
        },
        stdout=log,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        wait_project_index(port, process)
        yield ProjectIndex(port=port, log_path=log_path)
    finally:
        process.terminate()
        process.wait(timeout=PI_STOP_TIMEOUT_SEC)
        log.close()


class WriteDocsRelay:
    """project-index の前に立つ HTTP の中継。文書の MCP の write_docs の要求を送信する前に、1 回だけ指定した関数を呼ぶ。

    照合を終えてから write_docs を呼ぶまでの間に、ほかのセッションが書き込んだ状況を作るために使用する。
    """

    def __init__(self, target_port: int) -> None:
        """空きポートで待ち受けを始める。"""
        self.target_port = target_port
        self.port = free_port()
        self.write_docs_calls = 0
        self._before_write: Callable[[], None] | None = None
        self._lock = threading.Lock()
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                relay._forward(self)

            def do_POST(self) -> None:
                relay._forward(self)

            def do_DELETE(self) -> None:
                relay._forward(self)

            def log_message(self, format: str, *args: object) -> None:
                """中継の要求のログを出さない。"""

        self._server = ThreadingHTTPServer((LISTEN_HOST, self.port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def before_next_write(self, run: Callable[[], None]) -> None:
        """次の write_docs の要求を project-index へ送信する前に、1 回だけ run を呼ばせる。"""
        with self._lock:
            self._before_write = run

    def close(self) -> None:
        """待ち受けを止める。"""
        self._server.shutdown()
        self._server.server_close()

    def _forward(self, handler: BaseHTTPRequestHandler) -> None:
        """受けた要求を project-index へ送信し、応答を届いた分ずつ返却する。"""
        length = int(handler.headers.get("Content-Length") or 0)
        body = handler.rfile.read(length) if length else None
        # write_docs の呼び出し: 割り込む関数があれば、送信する前に呼ぶ
        if body is not None and _is_write_docs(body):
            with self._lock:
                self.write_docs_calls += 1
                run, self._before_write = self._before_write, None
            if run is not None:
                run()
        connection = http.client.HTTPConnection(LISTEN_HOST, self.target_port, timeout=RELAY_TIMEOUT_SEC)
        headers = {name: value for name, value in handler.headers.items() if name.lower() not in HOP_HEADERS}
        connection.request(handler.command, handler.path, body=body, headers=headers)
        response = connection.getresponse()
        handler.send_response(response.status)
        for name, value in response.getheaders():
            if name.lower() not in HOP_HEADERS:
                handler.send_header(name, value)
        handler.send_header("Connection", "close")
        handler.end_headers()
        # 応答の終わりは接続を閉じて通知する（SSE の応答も届いた分ずつ返却する）
        while chunk := response.read1(RELAY_CHUNK_BYTES):
            handler.wfile.write(chunk)
            handler.wfile.flush()
        handler.close_connection = True
        connection.close()


def _is_write_docs(body: bytes) -> bool:
    """JSON-RPC の要求の本文が、ツール write_docs の呼び出しかを返却する。"""
    try:
        message: object = json.loads(body)
    except ValueError:
        return False
    return (
        is_dict(message)
        and message.get("method") == "tools/call"
        and is_dict(message.get("params"))
        and as_dict(message["params"]).get("name") == "write_docs"
    )
