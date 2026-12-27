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
from collections import Counter
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import IO, cast, override
from urllib.parse import unquote, urlsplit

import pytest
import yaml

from json_values import as_dict, as_str, is_dict
from port_helpers import LISTEN_HOST, free_port, listener_pids
from workspace_fixtures import McpClient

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
        loaded: object = cast("object", yaml.safe_load(settings.read_text(encoding="utf-8"))) if settings.is_file() else None
        clone = loaded.get("clone") if is_dict(loaded) else None
    command = Path(str(clone)) / ".venv" / "bin" / "project-index" if clone else None
    if command is None or not command.is_file():
        pytest.skip(f"project-index のクローンが無い（{CLONE_ENV} か端末の設定の clone で指す）")
    return command


def wait_project_index(port: int, process: subprocess.Popen[str]) -> None:
    """起動した project-index の `GET /settings/sources` が返るまで待つ。別のプロセスが応答したときはテストを止める。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    deadline = time.monotonic() + PI_START_TIMEOUT_SEC
    while True:
        assert process.poll() is None, "project-index が終わりました"
        try:
            with opener.open(f"http://{LISTEN_HOST}:{port}/settings/sources", timeout=PI_POLL_SEC):
                break
        except OSError:
            assert time.monotonic() < deadline, "project-index が待ち受けません"
            time.sleep(PI_POLL_SEC)
    # 応答に PID が無いため、待ち受けているソケットを持つプロセスで照合する
    owners = listener_pids(port)
    assert process.pid in owners, (
        f"ポート {port} で別のプロセスが応答しました（起動した PID {process.pid}・待ち受けている PID {sorted(owners)}）"
    )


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
    """project-index の前に立つ HTTP の中継。文書の MCP のツールの要求を数え、指定したツールの次の要求を送信する前に 1 回だけ関数を呼ぶ。

    照合の途中に、ほかのセッションが書き込んだ状況や記録が壊れた状況を作るために使用する。
    """

    def __init__(self, target_port: int) -> None:
        """空きポートで待ち受けを始める。"""
        self.target_port = target_port
        self.port = free_port()
        # ツールの名前 → 受けた要求の数
        self.tool_calls: Counter[str] = Counter()
        # ツールの名前 → 次の要求を送信する前に呼ぶ関数
        self._before_calls: dict[str, Callable[[], None]] = {}
        self._lock = threading.Lock()
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                relay._forward(self)

            def do_POST(self) -> None:
                relay._forward(self)

            def do_DELETE(self) -> None:
                relay._forward(self)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """中継の要求のログを出さない。"""

        self._server = ThreadingHTTPServer((LISTEN_HOST, self.port), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    @property
    def write_docs_calls(self) -> int:
        """write_docs の要求の数。"""
        return self.tool_calls["write_docs"]

    def before_next_write(self, run: Callable[[], None]) -> None:
        """次の write_docs の要求を project-index へ送信する前に、1 回だけ run を呼ばせる。"""
        self.before_next_call("write_docs", run)

    def before_next_call(self, tool: str, run: Callable[[], None]) -> None:
        """次の tool の要求を project-index へ送信する前に、1 回だけ run を呼ばせる。"""
        with self._lock:
            self._before_calls[tool] = run

    def close(self) -> None:
        """待ち受けを止める。"""
        self._server.shutdown()
        self._server.server_close()

    def _forward(self, handler: BaseHTTPRequestHandler) -> None:
        """受けた要求を project-index へ送信し、応答を届いた分ずつ返却する。"""
        length = int(handler.headers.get("Content-Length") or 0)
        body = handler.rfile.read(length) if length else None
        tool = None if body is None else _called_tool(body)
        # ツールの呼び出し: 数え、割り込む関数があれば、送信する前に呼ぶ
        if tool is not None:
            with self._lock:
                self.tool_calls[tool] += 1
                run = self._before_calls.pop(tool, None)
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


def _called_tool(body: bytes) -> str | None:
    """JSON-RPC の要求の本文が呼ぶツールの名前を返却する。ツールの呼び出しでなければ None。"""
    try:
        message = cast("object", json.loads(body))
    except ValueError:
        return None
    if not is_dict(message) or message.get("method") != "tools/call":
        return None
    return as_str(as_dict(message["params"])["name"])


# 代役の配信元が持つ文書の ID・パス・本文
FAKE_DOC_ID = "s1"
FAKE_DOC_PATH = "content/scripts/s1.mark.md"
FAKE_DOC_BODY = "# 台本 1\n\n代役の台詞\n"


@dataclass
class FakeSlowProjectIndex:
    """project-index の代役。文書の取得と write_docs の要求・文書の取得の待ちを終えた回数を数え、決めた秒数だけ待ってから成功を返却する。

    文書の一覧と、文書の MCP の初期化・ツールの一覧も返却する。ほかのパス（ブランチの一覧など）は 404 を返却するため、
    外部の資料の見回りは配信元に届かないものとして何も通知しない。
    """

    doc_delay_sec: float = 0
    write_delay_sec: float = 0
    port: int = field(default_factory=free_port)
    doc_requests: int = 0
    doc_responses: int = 0
    write_docs_requests: int = 0

    def __post_init__(self) -> None:
        """待ち受けを始める。"""
        self._lock = threading.Lock()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                status, payload = fake._read(unquote(urlsplit(self.path).path))
                self._send(status, payload)

            def do_POST(self) -> None:
                message = as_dict(cast("object", json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                # 通知（id が無い）: 本文の無い 202
                if "id" not in message:
                    self._send(202, None)
                    return
                self._send(200, {"jsonrpc": "2.0", "id": message["id"], **fake._call(message)})

            def do_DELETE(self) -> None:
                self._send(200, None)

            def _send(self, status: int, payload: dict[str, object] | None) -> None:
                """JSON の応答を返却する（payload が None なら本文は空）。"""
                body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """代役の要求のログを出さない。"""

        self._server = ThreadingHTTPServer((LISTEN_HOST, self.port), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        """待ち受けを止める。"""
        self._server.shutdown()
        self._server.server_close()

    def _read(self, path: str) -> tuple[int, dict[str, object]]:
        """読み取り API の応答を返却する。文書の取得は、数えてから決めた秒数だけ待つ。"""
        if path.endswith(f"/docs/{FAKE_DOC_PATH}"):
            with self._lock:
                self.doc_requests += 1
            time.sleep(self.doc_delay_sec)
            with self._lock:
                self.doc_responses += 1
            return 200, {"id": FAKE_DOC_ID, "path": FAKE_DOC_PATH, "body": FAKE_DOC_BODY, "markdown": None}
        if path.endswith("/docs"):
            row = {"id": FAKE_DOC_ID, "path": FAKE_DOC_PATH, "version": "v1", "name": "台本 1"}
            return 200, {"documents": [row]}
        if path == "/settings/sources":
            return 200, {"settingsPath": "", "sources": [], "version": "1"}
        return 404, {"detail": f"代役が持たないパスです: {path}"}

    def _call(self, message: dict[str, object]) -> dict[str, object]:
        """文書の MCP の要求の結果を返却する。write_docs は、数えてから決めた秒数だけ待つ。"""
        method = message["method"]
        if method == "initialize":
            version = as_dict(message["params"])["protocolVersion"]
            server = {"name": "project-index", "version": "0"}
            return {"result": {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": server}}
        if method == "tools/list":
            return {"result": {"tools": [{"name": "write_docs", "inputSchema": {"type": "object"}}]}}
        if method == "tools/call":
            with self._lock:
                self.write_docs_requests += 1
            time.sleep(self.write_delay_sec)
            return {"result": {"content": [{"type": "text", "text": "書き込めます"}], "isError": False}}
        return {"error": {"code": -32601, "message": f"代役が持たないメソッドです: {method}"}}


# 代役を起動する関数（文書の取得と write_docs を待たせる秒数）
type StartSlowProjectIndex = Callable[..., FakeSlowProjectIndex]


@pytest.fixture
def start_slow_project_index() -> Iterator[StartSlowProjectIndex]:
    """要求を数えて待たせる project-index の代役を起動する関数を返却し、テストの後で全て止める。"""
    started: list[FakeSlowProjectIndex] = []

    def _start(*, doc_delay_sec: float = 0, write_delay_sec: float = 0) -> FakeSlowProjectIndex:
        """代役を空きポートで起動する。"""
        fake = FakeSlowProjectIndex(doc_delay_sec=doc_delay_sec, write_delay_sec=write_delay_sec)
        started.append(fake)
        return fake

    yield _start
    for fake in started:
        fake.close()
