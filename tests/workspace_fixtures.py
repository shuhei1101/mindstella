"""単体・結合のテストが共有する、ワークスペースと MCP サーバーの起動の fixture。

fixture は `tests/conftest.py` が読み込み、`tests/` の下の全てのテストが使用できる。
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import copy
import hashlib
import json
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Awaitable, Callable, Generator, Iterator
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from json_values import as_dict, as_list, as_str, is_dict
from port_helpers import LISTEN_HOST, free_port
from server_watchdog import spawn as spawn_watchdog

if TYPE_CHECKING:
    from http.client import HTTPResponse

    from mcp.types import CallToolResult

    from mdmark_cdn_fixtures import FakeMdmarkCdn

# このファイルを基準にしたリポジトリの直下（tests の 1 つ上）
REPO_ROOT_PARENT_DEPTH = 1
REPO_ROOT = Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH]

# MCP サーバーの起点（起動スクリプトが MCP の設定に書き込むスクリプト）
SERVER_SCRIPT = REPO_ROOT / "plugins" / "mindstella" / "entrypoints" / "server.py"

# 子プロセス 1 回を待つ上限秒数
COMMAND_TIMEOUT_SEC = 600

# 常駐サーバーが project-index を呼ぶポートを読み込む環境変数
PROJECT_INDEX_PORT_ENV = "PROJECT_INDEX_PORT"

# 常駐サーバーが待ち受けのポートを読み込む環境変数の名前
PORT_ENV = "MINDSTELLA_PORT"

# 常駐サーバーの MCP の起点と、状態を返却する GET のパス
MCP_PATH = "/mcp"
STATUS_PATH = "/_admin/status"

# 状態の GET 1 回を打ち切る秒数
STATUS_TIMEOUT_SEC = 60

# 常駐サーバーが待ち受けるまで待つ上限秒数と、確認する間隔
SERVER_START_TIMEOUT_SEC = 60
START_POLL_SEC = 0.1

# MCP のクライアントがつなぐ・1 回のリクエストを待つ上限秒数
CLIENT_TIMEOUT_SEC = 60

# 常駐サーバーが終わり始めてから終わるまで待つ上限秒数
SERVER_EXIT_TIMEOUT_SEC = 10

# サーバーの出力のうち、失敗の報告に残す直近の行数（残りは読み捨てる）
STDERR_KEEP_LINES = 200

# サーバーの出力を 1 回に読み込むバイト数
OUTPUT_READ_BYTES = 65536

# 標準エラーを読み切るのを待つ上限秒数
STDERR_JOIN_TIMEOUT_SEC = 10

# 書き換えるツールが配置する排他ロックのファイル（中身は空）。書き込みの前後の比べからは除外する
LOCK_FILE_NAME = ".mindstella.lock"

# ワークスペースの直下に配置する、記録を全てまとめるフォルダ
RECORD_DIR = ".mindstella"

# 項目の履歴に入れる既定の日時（UTC のタイムゾーン付き ISO 8601）
DEFAULT_TIMESTAMP = "2026-10-01T00:00:00+00:00"

# 項目の履歴のファイル（データ『項目の履歴』）と、項目に持たずそこへ移すキー
HISTORY_FILE = "history.yaml"
HISTORY_KEYS = ("created", "updated", "updated_by", "seq", "added_seq", "history", "history_dropped_seq")

# ID の頭の文字 → 書き込む YAML のファイル名（並びは D・T・R・A・G・N・L）
KIND_FILES = {
    "D": "decisions.yaml",
    "T": "tasks.yaml",
    "R": "research.yaml",
    "A": "docs.yaml",
    "G": "terms.yaml",
    "N": "notes.yaml",
    "L": "logs.yaml",
}

# 決定済みの検討事項に付ける、案 A を採用した案
ADOPTED_OPTIONS: list[dict[str, object]] = [{"key": "A", "content": "案 A", "adopted": True}]

# ID の頭の文字 → スキーマが必須にしているキーの既定値
KIND_DEFAULTS: dict[str, dict[str, object]] = {
    "D": {"status": "未決定", "options": [{"key": "A", "content": "案 A"}]},
    "T": {"task_type": "作業", "status": "未着手"},
    "R": {"question": "何を調べたか"},
    "A": {"doc_type": "図", "status": "下書き"},
    "G": {"meaning": "用語の意味"},
    "N": {"content": "メモの中身"},
    "L": {"date": "2026-10-01"},
}

# MindStella のセッションだけが呼べるツール（インターフェース定義『MCP サーバーの起動』の「MindStella のセッションに限るツール」）
MINDSTELLA_ONLY_TOOLS = frozenset({"commit", "new_thread", "reply", "set_thread_status", "update_thread"})

# 常駐サーバーが状態のフォルダを配置する場所を読み込む環境変数の名前と、その下のフォルダ
STATE_HOME_ENV = "XDG_STATE_HOME"

# MindStella の設定のフォルダ（共通の毎回守らせる決まり・ホームの設定）を決める環境変数
CONFIG_HOME_ENV = "XDG_CONFIG_HOME"

# ホームのフォルダを引き渡す環境変数
HOME_ENV = "HOME"

# 移し替えが呼ぶ mdmark の CLI を差し替える環境変数と、既定の差し替え（何もせず終了コード 0 で終わる。資料の変換を確認するテストだけ空で指定して実際の CLI を呼ぶ）
MDMARK_COMMAND_ENV = "MINDSTELLA_MDMARK_COMMAND"
NOOP_MDMARK_COMMAND = f"{sys.executable} -c pass"
STATE_SESSION_PATH = ("mindstella", "workspaces")
STATE_SESSION_FILE = "session.json"

# 変更の検知が記録し終えるのを待つ上限秒数と、確認する間隔
DETECTION_WAIT_SEC = 10
DETECTION_POLL_SEC = 0.05

# 応答の途中の MindStella のセッションに見せる tmux のセッションの名前・ペインで動かすコマンドと、tmux の 1 コマンドを待つ上限秒数
AI_PANE_SESSION = "mindstella-ai"
AI_PANE_COMMAND = "exec sleep 86400"
AI_PANE_TMUX_TIMEOUT_SEC = 10

# `/proc/{PID}/stat` のコマンドの名前を閉じる最後の `)` より後ろの、starttime の位置（0 始まり）
PROC_STARTTIME_INDEX = 19

# テストが状態に登録する MindStella のセッションの値
TEST_SESSION_ID = "S-000000000000"
TEST_CLAUDE_SESSION_ID = "c-mindstella-test"

# 記録の設定に id の無いワークスペースの ID の頭と、フォルダ名で `-` にまとめる文字の並び・パスのハッシュの桁数
WORKSPACE_ID_PREFIX = "mindstella"
WORKSPACE_ID_UNSAFE_PATTERN = re.compile(r"[^a-z0-9]+")
WORKSPACE_ID_HASH_DIGITS = 6

type StartServer = Callable[..., McpServer]
type CallTool = Callable[..., ToolResult]
type MakeItem = Callable[..., dict[str, object]]
type MakeSubmission = Callable[..., dict[str, object]]
type WriteSubmissions = Callable[..., None]
type MakePost = Callable[..., dict[str, object]]
type MakeThread = Callable[..., dict[str, object]]
type WriteThreads = Callable[..., None]
type MakeComment = Callable[..., dict[str, object]]
type WriteComments = Callable[..., None]
type MakeDraft = Callable[..., dict[str, object]]
type WriteDrafts = Callable[..., None]
type MakeEdit = Callable[..., dict[str, object]]
type WriteEdits = Callable[..., None]
type MakeLegacyItem = Callable[..., dict[str, object]]
type MakeWorkspace = Callable[..., Path]
type MakeLegacyWorkspace = Callable[..., Path]
type SnapshotTree = Callable[[Path], dict[str, bytes]]
type MakeVenv = Callable[..., Path]


@contextlib.contextmanager
def unreachable_port() -> Generator[str]:
    """待ち受けるプロセスの無い `127.0.0.1` のポートを返却し、抜けるまでその番号を押さえる。

    bind だけして listen しないソケットを持ち続けるため、接続は即座に拒否され、ほかのテストがその番号で待ち受けることも無い。
    `1` は端末によって拒否されずに待たされる。
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as holder:
        holder.bind((LISTEN_HOST, 0))
        yield str(cast("tuple[str, int]", holder.getsockname())[1])


def is_listening(port: int) -> bool:
    """`127.0.0.1` のそのポートへつながるかを返却する。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex((LISTEN_HOST, port)) == 0


def read_server_status(port: int, timeout: float = STATUS_TIMEOUT_SEC) -> dict[str, object] | None:
    """`GET /_admin/status` の JSON を返却する。つながらなければ None。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with cast("HTTPResponse", opener.open(f"http://{LISTEN_HOST}:{port}{STATUS_PATH}", timeout=timeout)) as response:
            return cast("dict[str, object] | None", json.loads(response.read().decode("utf-8")))
    except OSError:
        return None


@dataclass(frozen=True)
class ToolResult:
    """MCP のツールの結果。`data` は構造化の結果（JSON のオブジェクト）で、エラーのときは None。"""

    is_error: bool
    text: str
    data: dict[str, object] | None


class McpClient:
    """常駐サーバーの `/mcp` へ MCP の SDK のクライアントでつなぎ、ツールを同期で呼ぶ。

    SDK のクライアントは非同期で、つないだタスクの中で使用し続ける必要があるため、専用のスレッドのイベントループの 1 つのタスクで動かす。
    """

    def __init__(self, url: str) -> None:
        """つないで初期化を済ませ、サーバーの名前と instructions を記録する。"""
        self._loop = asyncio.new_event_loop()
        self._requests: asyncio.Queue[Callable[[ClientSession], Awaitable[None]] | None]
        ready: Future[tuple[str, str | None]] = Future()
        self._thread = threading.Thread(target=self._run, args=(url, ready), daemon=True)
        self._thread.start()
        self.server_name, self.instructions = ready.result(timeout=CLIENT_TIMEOUT_SEC)

    def _run(self, url: str, ready: Future[tuple[str, str | None]]) -> None:
        """イベントループを動かし、つないだクライアントでリクエストを待つ。"""
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._serve(url, ready))

    async def _serve(self, url: str, ready: Future[tuple[str, str | None]]) -> None:
        """つないで初期化し、閉じるまで届いたリクエストを順に呼ぶ。"""
        self._requests = asyncio.Queue()
        try:
            async with (
                streamable_http_client(url) as (read_stream, write_stream, *_),
                ClientSession(read_stream, write_stream) as session,
            ):
                initialized = await session.initialize()
                # 出力のスキーマが無いと call_tool が結果の後に一覧を取得するため、停止を始めたサーバーへ送信しないよう先に取得する
                await session.list_tools()
                ready.set_result((initialized.server_info.name, initialized.instructions))
                while (call := await self._requests.get()) is not None:
                    await call(session)
        except BaseException as error:
            # つなぐ前に失敗した: 呼び出し元へ通知する
            if not ready.done():
                ready.set_exception(error)
            raise

    def _request[T](self, run: Callable[[ClientSession], Awaitable[T]]) -> T:
        """クライアントのスレッドで run を呼び、結果を返却する。"""
        result: Future[T] = Future()

        async def _call(session: ClientSession) -> None:
            """run を呼び、結果か例外を result に記録する。"""
            try:
                result.set_result(await run(session))
            except Exception as error:  # noqa: BLE001 - 呼び出し元のスレッドで再送出する
                result.set_exception(error)

        self._loop.call_soon_threadsafe(self._requests.put_nowait, _call)
        return result.result(timeout=CLIENT_TIMEOUT_SEC)

    def list_tools(self) -> list[dict[str, object]]:
        """ツールの一覧（名前・タイトル・説明・注釈・入力のスキーマ）を返却する。"""
        listed = self._request(lambda session: session.list_tools())
        return [
            {
                "name": tool.name,
                "title": tool.title,
                "description": tool.description,
                "annotations": tool.annotations,
                "inputSchema": tool.input_schema,
            }
            for tool in listed.tools
        ]

    def call(self, name: str, /, **arguments: object) -> ToolResult:
        """ツールを呼び、結果の本文・エラーかどうか・構造化の結果を返却する。"""
        return self.call_together((name, arguments))[0]

    def call_together(self, *calls: tuple[str, dict[str, object]]) -> list[ToolResult]:
        """ツールの名前と引数の組を、応答を待たずに続けて呼び、結果を組の並びのまま返却する。"""

        async def _call(session: ClientSession) -> list[CallToolResult]:
            """全てのツールを同時に呼ぶ。"""
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(session.call_tool(name, arguments)) for name, arguments in calls]
            return [task.result() for task in tasks]

        return [
            ToolResult(
                is_error=bool(result.is_error),
                text="".join(part.text for part in result.content if part.type == "text"),
                data=cast("dict[str, object] | None", result.structured_content),
            )
            for result in self._request(_call)
        ]

    def close(self) -> None:
        """セッションを閉じて、クライアントのスレッドを終える（既に閉じていれば何もしない）。"""
        if not self._thread.is_alive():
            return
        self._loop.call_soon_threadsafe(self._requests.put_nowait, None)
        self._thread.join(timeout=CLIENT_TIMEOUT_SEC)


@dataclass(frozen=True)
class AiPane:
    """応答の途中の MindStella のセッションに見せる、専用の tmux のサーバーのペインと、その中で動くプロセス。"""

    socket: str
    pane: str
    pid: int
    pid_started_at: str
    tmux: str

    @classmethod
    def start(cls) -> AiPane:
        """専用のソケットで tmux のセッションを起動し、ペインのプロセスの PID と起動時刻を記録する。"""
        tmux = shutil.which("tmux")
        if tmux is None:
            pytest.skip("tmux が無い")
        # ソケットのパスが長いとつながらないため、短い一時フォルダに配置する
        socket_path = str(Path(tempfile.mkdtemp(prefix="msai", dir="/tmp")) / "s")
        pane = _run_tmux(tmux, socket_path, "new-session", "-d", "-s", AI_PANE_SESSION, "-P", "-F", "#{pane_id}", AI_PANE_COMMAND)
        pid = int(_run_tmux(tmux, socket_path, "display-message", "-p", "-t", pane, "#{pane_pid}"))
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        started_at = stat.rpartition(")")[2].split()[PROC_STARTTIME_INDEX]
        return cls(socket=socket_path, pane=pane, pid=pid, pid_started_at=started_at, tmux=tmux)

    def stop(self) -> None:
        """起動した専用の tmux のセッションを落とす（最後のセッションなので専用のサーバーも終わる）。"""
        subprocess.run(
            [self.tmux, "-S", self.socket, "kill-session", "-t", AI_PANE_SESSION],
            capture_output=True,
            timeout=AI_PANE_TMUX_TIMEOUT_SEC,
            check=False,
        )


def _run_tmux(tmux: str, socket_path: str, *args: str) -> str:
    """専用のソケットで tmux を呼び、標準出力を返却する（呼び出し元の tmux の環境変数を引き渡さない）。"""
    env = {key: value for key, value in os.environ.items() if key not in ("TMUX", "TMUX_PANE")}
    completed = subprocess.run(
        [tmux, "-S", socket_path, *args],
        env=env,
        capture_output=True,
        text=True,
        timeout=AI_PANE_TMUX_TIMEOUT_SEC,
        check=True,
    )
    return completed.stdout.strip()


class McpServer:
    """常駐サーバーを空きポートで子プロセスとして起動し、MCP のクライアントでつないでツールを呼ぶ。"""

    def __init__(
        self, *, python: str, env: dict[str, str], cwd: Path | None, script: Path = SERVER_SCRIPT
    ) -> None:
        """常駐サーバーを起動して待ち受けを待ち、クライアントを 1 つつなぐ。"""
        self.port = int(env.get(PORT_ENV) or free_port())
        # 状態のフォルダ（MindStella のセッションを登録する先）。環境変数が無ければ登録しない
        self.state_home = Path(env[STATE_HOME_ENV]) if env.get(STATE_HOME_ENV) else None
        self.url = f"http://{LISTEN_HOST}:{self.port}{MCP_PATH}"
        self.process = subprocess.Popen(
            [python, str(script)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env={**env, PORT_ENV: str(self.port)},
            cwd=cwd,
        )
        # pytest が後片付けの前に終わっても常駐サーバーが残らないよう、見張りを起動する
        spawn_watchdog(self.process.pid)
        # 出力のパイプは満杯になるとサーバーの書き込みが止まるので、別のスレッドで読み込み続ける
        self._output_lines: deque[str] = deque(maxlen=STDERR_KEEP_LINES)
        self._output_rest = ""
        self._output_decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._output_lock = threading.Lock()
        self._output_reader = threading.Thread(target=self._drain_output, daemon=True)
        self._output_reader.start()
        self._wait_listening()
        self._clients: list[McpClient] = []
        self._ai_pane: AiPane | None = None
        self.client = self.connect()
        self.server_name = self.client.server_name

    def _drain_output(self) -> None:
        """サーバーの標準出力と標準エラーを終わりまで読み込み、直近の行だけを残す。"""
        assert self.process.stdout is not None
        ended = False
        while not ended:
            select.select([self.process.stdout], [], [])
            ended = self._read_arrived_output()

    def _read_arrived_output(self) -> bool:
        """パイプに届いている出力を全て読み込み、出力の終わりに達したかを返却する。"""
        assert self.process.stdout is not None
        with self._output_lock:
            while select.select([self.process.stdout], [], [], 0)[0]:
                chunk = os.read(self.process.stdout.fileno(), OUTPUT_READ_BYTES)
                if not chunk:
                    return True
                *lines, self._output_rest = (self._output_rest + self._output_decoder.decode(chunk)).split("\n")
                self._output_lines.extend(f"{line}\n" for line in lines)
        return False

    def _wait_listening(self) -> None:
        """起動したプロセスから `GET /_admin/status` が返るまで待つ。先に終わる・上限を過ぎる・別のサーバーが応答するときはテストを止める。"""
        deadline = time.monotonic() + SERVER_START_TIMEOUT_SEC
        while (status := read_server_status(self.port, max(deadline - time.monotonic(), START_POLL_SEC))) is None:
            assert self.process.poll() is None, f"常駐サーバーが終わりました: {self.stderr_text()}"
            assert time.monotonic() < deadline, f"常駐サーバーが待ち受けません: {self.stderr_text()}"
            time.sleep(START_POLL_SEC)
        assert status.get("pid") == self.process.pid, (
            f"ポート {self.port} で別の常駐サーバーが応答しました"
            f"（起動した PID {self.process.pid}・応答した PID {status.get('pid')}）"
        )

    def stderr_text(self) -> str:
        """サーバーが呼び出しの時点までに標準エラーへ書き込んだ直近の行を返却する。"""
        # 出力のパイプを閉じた後は、読み込み済みの行のみを返却する
        if self.process.stdout is not None and not self.process.stdout.closed:
            self._read_arrived_output()
        with self._output_lock:
            return "".join(self._output_lines) + self._output_rest

    def connect(self) -> McpClient:
        """同じ常駐サーバーへ、もう 1 つのクライアントをつなぐ。"""
        client = McpClient(self.url)
        self._clients.append(client)
        return client

    def list_tools(self) -> list[dict[str, object]]:
        """最初につないだクライアントでツールの一覧を返却する。"""
        return self.client.list_tools()

    def call(self, name: str, /, **arguments: object) -> ToolResult:
        """最初につないだクライアントでツールを呼ぶ。

        MindStella のセッションに限るツールを `session` を引き渡さずに呼んだときは、ワークスペースの
        MindStella のセッションを状態に登録し、その `claude_session_id` を `session` に入れて呼ぶ。
        """
        if name in MINDSTELLA_ONLY_TOOLS and "session" not in arguments and self.state_home is not None:
            arguments["session"] = mindstella_session(self.state_home, Path(as_str(arguments["workspace"])))
        return self.client.call(name, **arguments)

    def write_as_ai(self, root: Path, change: Callable[[Path], object]) -> None:
        """MindStella のセッションの応答の途中として root の記録を書き換え、変更の検知が記録し終えるまで待つ。

        配信を起動して変更の検知を始め、`session.json` を応答の途中（ペインとプロセスがある）にしてから、
        change に記録のフォルダ（`.mindstella/`）を引き渡して書き換えさせる。change は project-index の
        `write_docs` と同じく、一時ファイルに書き込んで置き換える。
        """
        assert self.state_home is not None, "状態のフォルダを持たない常駐サーバーです"
        if self._ai_pane is None:
            self._ai_pane = AiPane.start()
        self.call("preview_url", workspace=str(root))
        path = self.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), STATE_SESSION_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "session": TEST_SESSION_ID,
                    "status": "running",
                    "started_at": DEFAULT_TIMESTAMP,
                    "claude_session_id": TEST_CLAUDE_SESSION_ID,
                    "pane": self._ai_pane.pane,
                    "socket": self._ai_pane.socket,
                    "pid": self._ai_pane.pid,
                    "pid_started_at": self._ai_pane.pid_started_at,
                    "responding": True,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        changes = root / RECORD_DIR / "changes.yaml"
        before = changes.read_text(encoding="utf-8") if changes.is_file() else None
        change(root / RECORD_DIR)
        # 変更の検知は history.yaml の後に changes.yaml を書き込むので、changes.yaml が変わるまで待つ
        deadline = time.monotonic() + DETECTION_WAIT_SEC
        while (changes.read_text(encoding="utf-8") if changes.is_file() else None) == before:
            assert time.monotonic() < deadline, f"変更の検知が記録しません: {self.stderr_text()}"
            time.sleep(DETECTION_POLL_SEC)

    def wait_exit(self, timeout: float = SERVER_EXIT_TIMEOUT_SEC) -> int:
        """プロセスが終わるのを待ち、終了コードを返却する。"""
        return self.process.wait(timeout=timeout)

    def stop(self) -> None:
        """クライアントを閉じ、まだ動いていれば SIGTERM で終わらせ、動いたままなら止める。"""
        for client in self._clients:
            client.close()
        if self._ai_pane is not None:
            self._ai_pane.stop()
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=SERVER_EXIT_TIMEOUT_SEC)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        # 出力は読み込むスレッドが終わりまで読み込むので、読み切ってから閉じる
        self._output_reader.join(timeout=STDERR_JOIN_TIMEOUT_SEC)
        if self.process.stdout is not None:
            self.process.stdout.close()


@pytest.fixture
def start_server(tmp_path: Path, fake_mdmark_cdn: FakeMdmarkCdn) -> Iterator[StartServer]:
    """常駐サーバーを空きポートで子プロセスとして起動する関数を返却し、テストの後で全て止める。"""
    with unreachable_port() as project_index_port:
        # 子プロセスの入出力を UTF-8 に統一する（既定の文字コードに左右されないため）
        # mdmark の取得元は偽のサーバーへ向ける（extra_env の PYTHONPATH で別の sitecustomize に差し替えられる）
        base_env = {
            **os.environ,
            "PYTHONUTF8": "1",
            MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
            PROJECT_INDEX_PORT_ENV: project_index_port,
            **fake_mdmark_cdn.override_env(tmp_path / "mdmark-cdn-hook"),
        }
        started: list[McpServer] = []

        def _start(
            *,
            python: str = sys.executable,
            extra_env: dict[str, str] | None = None,
            cwd: Path | None = None,
            script: Path = SERVER_SCRIPT,
        ) -> McpServer:
            """常駐サーバーを起動してクライアントをつなぐ。cwd は常駐サーバーの作業フォルダ。"""
            # 状態のフォルダはテストごとの一時フォルダにし、利用者の状態に触れない
            # 状態のフォルダと MindStella の設定のフォルダはテストごとの一時フォルダにし、利用者の状態と設定に触れない
            # ホームも一時フォルダにし、利用者の CLAUDE.md を、適用されている CLAUDE.md の一覧に含めない
            env = {
                **base_env,
                HOME_ENV: str(tmp_path / "server-home"),
                STATE_HOME_ENV: str(tmp_path / "state"),
                CONFIG_HOME_ENV: str(tmp_path / "config-home"),
                **(extra_env or {}),
            }
            server = McpServer(python=python, env=env, cwd=cwd or tmp_path, script=script)
            started.append(server)
            return server

        yield _start
        for server in started:
            server.stop()


@pytest.fixture(scope="module")
def mcp_server(
    tmp_path_factory: pytest.TempPathFactory, fake_mdmark_cdn: FakeMdmarkCdn
) -> Iterator[McpServer]:
    """テストのファイルごとに常駐サーバーを 1 つ起動して返却する（配信ごとの変更の検知が積み上がらないようにする）。"""
    with unreachable_port() as project_index_port:
        server = McpServer(
            python=sys.executable,
            env={
                **os.environ,
                "PYTHONUTF8": "1",
                # 利用者の CLAUDE.md を、適用されている CLAUDE.md の一覧に含めない
                HOME_ENV: str(tmp_path_factory.mktemp("mcp-server-home")),
                STATE_HOME_ENV: str(tmp_path_factory.mktemp("mcp-server-state")),
                CONFIG_HOME_ENV: str(tmp_path_factory.mktemp("mcp-server-config-home")),
                MDMARK_COMMAND_ENV: NOOP_MDMARK_COMMAND,
                PROJECT_INDEX_PORT_ENV: project_index_port,
                # mdmark の取得元は偽のサーバーへ向ける
                **fake_mdmark_cdn.override_env(
                    tmp_path_factory.mktemp("mcp-server-mdmark-cdn-hook")
                ),
            },
            cwd=tmp_path_factory.mktemp("mcp-server-cwd"),
        )
        yield server
        server.stop()


@pytest.fixture
def call_tool(mcp_server: McpServer) -> CallTool:
    """起動した MCP サーバーでツールを呼ぶ関数を返却する。"""
    return mcp_server.call


@pytest.fixture
def valid_settings() -> dict[str, object]:
    """設定のスキーマに合う設定（config.yaml の中身）を返却する。"""
    return {
        "summary": "要件出しのスキル mindmap を設計する",
        "links": [],
    }


@pytest.fixture
def make_item() -> MakeItem:
    """ID の頭の文字に合う必須のキーを持つ項目を作る関数を返却する。"""

    def _make(item_id: str, **overrides: object) -> dict[str, object]:
        """ID・タイトル・種類ごとの必須のキーに、引き渡したキーを重ねた項目を返却する。"""
        item: dict[str, object] = {"id": item_id, "title": f"{item_id}の題"}
        # 案の配列などの入れ子は、項目どうしで共有しないようコピーしてから入れる
        item.update(copy.deepcopy(KIND_DEFAULTS[item_id[0]]))
        # 資料は本文が必須なので、ID に合わせた本文のパス（YAML からの相対パス）を既定にする
        if item_id[0] == "A":
            item["body"] = f"../docs/{item_id}.mark.md"
        item.update(overrides)
        return item

    return _make


@pytest.fixture
def make_submission() -> MakeSubmission:
    """送信（submissions.yaml の 1 件）を作る関数を返却する。"""

    def _make(submission_id: str, **overrides: object) -> dict[str, object]:
        """ID・向けた項目・本文・送信した日時・取り込んだ日時（未取り込み）に、引き渡したキーを重ねた送信を返却する。"""
        submission: dict[str, object] = {
            "id": submission_id,
            "target": "D-1",
            "body": f"{submission_id}の本文",
            "sent": DEFAULT_TIMESTAMP,
            "taken": None,
        }
        submission.update(overrides)
        return submission

    return _make


@pytest.fixture
def write_submissions() -> WriteSubmissions:
    """ワークスペースに submissions.yaml を書き込む関数を返却する。"""

    def _write(root: Path, *submissions: dict[str, object]) -> None:
        """引き渡した送信を並びのまま items に入れて、root の記録のフォルダの submissions.yaml に書き込む。"""
        write_yaml(root / RECORD_DIR / "submissions.yaml", {"items": list(submissions)})

    return _write


@pytest.fixture
def make_post() -> MakePost:
    """スレッドの書き込み（threads.yaml の posts の 1 件）を作る関数を返却する。"""

    def _make(post_id: str, **overrides: object) -> dict[str, object]:
        """ID・作成者・本文・書き込んだ日時・AI の既読・利用者の既読・取り込んだ日時に、引き渡したキーを重ねた書き込みを返却する。

        既定は AI が読み込んでいない、取り込んでいない利用者の書き込み。AI の書き込みは、引き渡さない限り AI の既読で、
        取り込んだ日時のキーを持たない。どちらも利用者の既読が既定で、利用者の未読にするときは `seen=False` を引き渡す。
        """
        post: dict[str, object] = {
            "id": post_id,
            "author": "user",
            "body": f"{post_id}の本文",
            "created": DEFAULT_TIMESTAMP,
            "read": False,
            "seen": True,
            "taken": None,
        }
        # AI の書き込みは取り込みの対象ではないので、既読にして taken を持たせない
        if overrides.get("author") == "ai":
            post["read"] = True
            del post["taken"]
        post.update(overrides)
        return post

    return _make


@pytest.fixture
def make_thread(make_post: MakePost) -> MakeThread:
    """スレッド（threads.yaml の 1 件）を作る関数を返却する。"""

    def _make(thread_id: str, *posts: dict[str, object], **overrides: object) -> dict[str, object]:
        """ID・オープン・タグなし・要約なし・引き渡した書き込み（無ければ 1 件）・状態の記録なしに、引き渡したキーを重ねたスレッドを返却する。"""
        thread: dict[str, object] = {
            "id": thread_id,
            "status": "open",
            "tags": [],
            "summary": None,
            "posts": list(posts) if posts else [make_post(f"{thread_id}-1")],
            "events": [],
        }
        thread.update(overrides)
        return thread

    return _make


@pytest.fixture
def write_threads() -> WriteThreads:
    """ワークスペースに threads.yaml を書き込む関数を返却する。"""

    def _write(root: Path, *threads: dict[str, object]) -> None:
        """引き渡したスレッドを並びのまま items に入れて、root の記録のフォルダの threads.yaml に書き込む。"""
        write_yaml(root / RECORD_DIR / "threads.yaml", {"items": list(threads)})

    return _write


@pytest.fixture
def make_comment() -> MakeComment:
    """レビュー中のコメント（comments.yaml の 1 件）を作る関数を返却する。"""

    def _make(comment_id: str, **overrides: object) -> dict[str, object]:
        """ID・向けた項目・本文・溜めた日時に、引き渡したキーを重ねたコメントを返却する。"""
        comment: dict[str, object] = {
            "id": comment_id,
            "target": "D-1",
            "body": f"{comment_id}の本文",
            "created": DEFAULT_TIMESTAMP,
        }
        comment.update(overrides)
        return comment

    return _make


@pytest.fixture
def write_comments() -> WriteComments:
    """ワークスペースに comments.yaml を書き込む関数を返却する。"""

    def _write(root: Path, *comments: dict[str, object], seq: int | None = None) -> None:
        """seq と引き渡したコメントを並びのまま書き込む。seq を引き渡さなければコメントの ID の連番の最大にする。"""
        last = max((int(as_str(comment["id"]).split("-")[1]) for comment in comments), default=0)
        write_yaml(
            root / RECORD_DIR / "comments.yaml",
            {"seq": last if seq is None else seq, "items": list(comments)},
        )

    return _write


@pytest.fixture
def make_draft() -> MakeDraft:
    """書き込みかけ（drafts.yaml の 1 件）を作る関数を返却する。"""

    def _make(**overrides: object) -> dict[str, object]:
        """向けた項目・本文・書き込んだ日時に、引き渡したキーを重ねた書き込みかけを返却する。"""
        draft: dict[str, object] = {"target": "D-1", "body": "書きかけ", "updated": DEFAULT_TIMESTAMP}
        draft.update(overrides)
        return draft

    return _make


@pytest.fixture
def write_drafts() -> WriteDrafts:
    """ワークスペースに drafts.yaml を書き込む関数を返却する。"""

    def _write(root: Path, *drafts: dict[str, object]) -> None:
        """引き渡した書き込みかけを並びのまま items に入れて、root の記録のフォルダの drafts.yaml に書き込む。"""
        write_yaml(root / RECORD_DIR / "drafts.yaml", {"items": list(drafts)})

    return _write


@pytest.fixture
def make_edit() -> MakeEdit:
    """保存待ちの編集（edits.yaml の 1 件）を作る関数を返却する。"""

    def _make(edit_id: str, **overrides: object) -> dict[str, object]:
        """ID・向け先・編集の種類・キー・後の値・元の値・溜めたときの更新日時・溜めた日時に、引き渡したキーを重ねた編集を返却する。

        既定は D-1 の `answer` を書き換える `set`。付け替えの対応 `map` は、引き渡したときだけ持つ。
        """
        edit: dict[str, object] = {
            "id": edit_id,
            "target": "D-1",
            "op": "set",
            "key": "answer",
            "value": "答え",
            "before": None,
            "base": DEFAULT_TIMESTAMP,
            "created": DEFAULT_TIMESTAMP,
        }
        edit.update(overrides)
        return edit

    return _make


@pytest.fixture
def write_edits() -> WriteEdits:
    """ワークスペースに edits.yaml を書き込む関数を返却する。"""

    def _write(
        root: Path, *edits: dict[str, object], seq: int | None = None, new_seq: int | None = None
    ) -> None:
        """seq・new_seq と引き渡した編集を並びのまま書き込む。

        seq を引き渡さなければ編集の ID の連番の最大、new_seq を引き渡さなければ仮の ID の連番の最大にする。
        """
        last = max((int(as_str(edit["id"]).split("-")[1]) for edit in edits), default=0)
        last_new = max(
            (
                int(as_str(edit["target"]).split("-")[1])
                for edit in edits
                if str(edit["target"]).startswith("new-")
            ),
            default=0,
        )
        write_yaml(
            root / RECORD_DIR / "edits.yaml",
            {
                "seq": last if seq is None else seq,
                "new_seq": last_new if new_seq is None else new_seq,
                "items": list(edits),
            },
        )

    return _write


@pytest.fixture
def make_workspace(tmp_path: Path, valid_settings: dict[str, object]) -> MakeWorkspace:
    """一時フォルダにワークスペースを書き込む関数を返却する。項目は ID の頭の文字で YAML に振り分ける。"""

    def _make(
        *items: dict[str, object],
        settings: dict[str, object] | None = None,
        raw_files: dict[str, str] | None = None,
        bodies: dict[str, str] | None = None,
        name: str = "workspace",
        settings_file: str = "config.yaml",
        top: bool = False,
        with_history: bool = True,
        legacy_bodies: bool = False,
    ) -> Path:
        """項目のある種類の YAML だけを配置したワークスペースを作り、そのフォルダを返却する。

        記録は直下の `.mindstella/` の下に配置する。top を真にすると、v0.6.0 より前の形式として
        記録を直下に配置する。設定のファイル名は settings_file で決める（v0.6.0 より前は mindmap.yaml）。
        raw_files と bodies のキーは、記録を配置するフォルダからの相対パス。
        項目に引き渡した履歴のキー（HISTORY_KEYS）は項目から除外して `history.yaml` に書き込み、作成日時・
        更新日時の無い項目には既定の日時を入れる。with_history を偽にすると、履歴のキーを項目に
        残したまま `history.yaml` を配置しない（v0.13.0 より前の形式）。
        本文は直下の `docs/` に配置する。legacy_bodies か top を真にすると、v0.14.0 より前の形式として
        記録を配置するフォルダの下の `docs/` に配置する。
        """
        root = tmp_path / name
        base = root if top else root / RECORD_DIR
        body_dir = base / "docs" if top or legacy_bodies else root / "docs"
        base.mkdir(parents=True)
        body_dir.mkdir(parents=True, exist_ok=True)
        write_yaml(base / settings_file, valid_settings if settings is None else settings)
        if with_history:
            items, item_history = split_history(items)
            if item_history:
                write_yaml(base / HISTORY_FILE, {"items": item_history})
        else:
            # v0.13.0 より前の形式は、作成日時・更新日時を項目に持つ
            items = tuple(_with_stamps(item) for item in items)
        # 項目のある種類だけ、引き渡した並びのまま 1 つの YAML にまとめる
        for prefix, file_name in KIND_FILES.items():
            kind_items = [item for item in items if as_str(item["id"])[0] == prefix]
            if kind_items:
                write_yaml(base / file_name, {"items": kind_items})
        # 壊れた YAML や一番上が配列のファイルなど、そのまま書き込みたいファイルは上書きする
        for file_name, text in (raw_files or {}).items():
            (base / file_name).write_text(text, encoding="utf-8")
        for body_name, text in (bodies or {}).items():
            (body_dir / body_name).write_text(text, encoding="utf-8")
        return root

    return _make


@pytest.fixture
def make_legacy_item(make_item: MakeItem) -> MakeLegacyItem:
    """前のバージョンの形式（状態の代わりに done を持つ）の資料を作る関数を返却する。"""

    def _make(item_id: str, *, done: bool) -> dict[str, object]:
        """status の位置に done、doc_type の位置に kind を配置した資料を返却する（キーの並びは今の形式のまま）。"""
        # 前のバージョンの本文は docs/ からのファイル名で持つ
        item = make_item(item_id, body=f"{item_id}.md")
        legacy_keys = {"status": "done", "doc_type": "kind"}
        return {
            legacy_keys.get(key, key): (done if key == "status" else value)
            for key, value in item.items()
        }

    return _make


@pytest.fixture
def make_legacy_workspace(
    tmp_path: Path, make_workspace: MakeWorkspace, make_legacy_item: MakeLegacyItem
) -> MakeLegacyWorkspace:
    """前のバージョンの形式（資料の done・題名の無い設定）で書き込んだワークスペースを作る関数を返却する。"""

    def _make(
        *items: dict[str, object],
        legacy_docs: dict[str, bool] | None = None,
        without_summary: bool = False,
        settings_file: str = "config.yaml",
        top: bool = False,
    ) -> Path:
        """items は今の形式の項目、legacy_docs は資料の ID → done。設定の題名は without_summary で除外する。

        記録を配置する場所と設定のファイル名は make_workspace の top・settings_file と同じ。
        """
        # 前のバージョンの資料は作成日時・更新日時を項目に持つ
        legacy_items = [
            _with_stamps(make_legacy_item(doc_id, done=done))
            for doc_id, done in (legacy_docs or {}).items()
        ]
        root = make_workspace(
            *items,
            bodies={f"{item['id']}.md": "資料の本文\n" for item in legacy_items},
            settings_file=settings_file,
            top=top,
            with_history=False,
        )
        base = root if top else root / RECORD_DIR
        # 前の形式の資料を docs.yaml に直接書く（今の形式の資料の後ろに並べる）
        if legacy_items:
            docs_path = base / "docs.yaml"
            current = (
                as_list(as_dict(cast("object", yaml.safe_load(docs_path.read_text(encoding="utf-8"))))["items"])
                if docs_path.exists()
                else []
            )
            write_yaml(docs_path, {"items": [*current, *legacy_items]})
        # 題名を持たない設定にする
        if without_summary:
            settings = as_dict(cast("object", yaml.safe_load((base / settings_file).read_text(encoding="utf-8"))))
            del settings["summary"]
            write_yaml(base / settings_file, settings)
        return root

    return _make


@pytest.fixture
def snapshot_tree() -> SnapshotTree:
    """フォルダの下の全てのファイルを、相対パス → 中身にして返却する関数を返却する。"""

    def _snapshot(root: Path) -> dict[str, bytes]:
        """書き込みの前後で何も変わっていないことを比べるためのコピーを作る（排他ロックのファイルは除く）。"""
        return {
            path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*"))
            if path.is_file() and path.name != LOCK_FILE_NAME
        }

    return _snapshot


@pytest.fixture
def make_venv(tmp_path: Path) -> MakeVenv:
    """一時フォルダに仮想環境を作る関数を返却する。ライブラリはテストを動かす Python のものを見せる。"""

    def _make(name: str, *, python: str = sys.executable, with_libraries: bool = True) -> Path:
        """pip の無い仮想環境を作る。with_libraries なら PyYAML・jsonschema を見せる（通信しない）。"""
        venv_dir = tmp_path / name
        subprocess.run([python, "-m", "venv", "--without-pip", str(venv_dir)], check=True)
        # 仮想環境の Python の場所
        python_path = venv_dir / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        if with_libraries:
            site_packages = subprocess.run(
                [
                    str(python_path),
                    "-c",
                    "import sysconfig; print(sysconfig.get_paths()['purelib'])",
                ],
                capture_output=True,
                text=True,
                check=True,
            ).stdout.strip()
            # テストを動かす Python のライブラリの配置先を、`.pth` で仮想環境に追加する
            library_dirs = [
                entry for entry in sys.path if entry.endswith(("site-packages", "dist-packages"))
            ]
            (Path(site_packages) / "mindmap_test.pth").write_text(
                "\n".join(library_dirs) + "\n", encoding="utf-8"
            )
        return venv_dir

    return _make


def _with_stamps(item: dict[str, object]) -> dict[str, object]:
    """作成日時・更新日時を持たない項目の末尾に、既定の日時を追加して返却する。"""
    return {
        **item,
        "created": item.get("created", DEFAULT_TIMESTAMP),
        "updated": item.get("updated", DEFAULT_TIMESTAMP),
    }


def split_history(
    items: tuple[dict[str, object], ...],
) -> tuple[tuple[dict[str, object], ...], dict[str, dict[str, object]]]:
    """項目から履歴のキーを除外し、除外した項目と、ID → 履歴（作成日時・更新日時の既定を追加する）を返却する。"""
    stripped = tuple(
        {key: value for key, value in item.items() if key not in HISTORY_KEYS} for item in items
    )
    item_history: dict[str, dict[str, object]] = {
        as_str(item["id"]): {
            "created": DEFAULT_TIMESTAMP,
            "updated": DEFAULT_TIMESTAMP,
            **{key: value for key, value in item.items() if key in HISTORY_KEYS},
        }
        for item in items
    }
    return stripped, item_history


def write_yaml(path: Path, data: object) -> None:
    """日本語をそのままにして、キーの並びを保って YAML を書き込む。"""
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")


def plugin_version() -> str:
    """プラグインのバージョン（`plugins/mindstella/version.ini` の 1 行目）を返却する。"""
    path = REPO_ROOT / "plugins" / "mindstella" / "version.ini"
    return path.read_text(encoding="utf-8").splitlines()[0]


# 移し替えの手順のバージョンのフォルダの名前（`v{major}.{minor}.{patch}`）
STEP_VERSION_PATTERN = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


def _version_key(version: str) -> tuple[int, ...]:
    """`v0.5.0` の構造のバージョンを、大小を比べられる数の並びにする。"""
    return tuple(int(part) for part in version.removeprefix("v").split("."))


def step_versions_after(version: str | None) -> set[str]:
    """`version` より新しく、プラグインのバージョン以下の移し替えの手順のバージョンの集まりを返却する。`None` は全てのバージョン。"""
    migrations = REPO_ROOT / "plugins" / "mindstella" / "migrations"
    plugin = _version_key(plugin_version())
    return {
        folder.name
        for folder in migrations.iterdir()
        if folder.is_dir()
        and STEP_VERSION_PATTERN.fullmatch(folder.name)
        and (version is None or _version_key(version) < _version_key(folder.name))
        and _version_key(folder.name) <= plugin
    }


def workspace_id_of(root: Path) -> str:
    """ワークスペースの ID（記録の設定の id。無ければフォルダ名とシンボリックリンクを解いた絶対パスのハッシュ）。"""
    for settings in (root / RECORD_DIR / "config.yaml", root / "config.yaml"):
        if settings.is_file():
            loaded = cast("object", yaml.safe_load(settings.read_text(encoding="utf-8")))
            if is_dict(loaded) and loaded.get("id"):
                return str(loaded["id"])
            break
    return workspace_id_for(root)


def workspace_id_for(root: Path) -> str:
    """記録の設定に id の無いワークスペースの ID（小文字にして英小文字・数字以外をまとめたフォルダ名と、シンボリックリンクを解いた絶対パスのハッシュ）。"""
    resolved = root.resolve()
    name = WORKSPACE_ID_UNSAFE_PATTERN.sub("-", resolved.name.lower()).strip("-")
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:WORKSPACE_ID_HASH_DIGITS]
    return "-".join(part for part in (WORKSPACE_ID_PREFIX, name, digest) if part)


def mindstella_session(state_home: Path, root: Path) -> dict[str, object]:
    """root の MindStella のセッションを状態に登録し、ツールに引き渡す `session` を返却する。

    既に `session.json` があり `claude_session_id` を持てばその値を使用し、無ければテストの値で書き込む。
    """
    path = state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(root), STATE_SESSION_FILE)
    recorded = as_dict(cast("object", json.loads(path.read_text(encoding="utf-8")))) if path.is_file() else None
    if recorded is None or not recorded.get("claude_session_id"):
        recorded = {
            **(recorded or {"session": TEST_SESSION_ID, "status": "running", "started_at": DEFAULT_TIMESTAMP}),
            "claude_session_id": TEST_CLAUDE_SESSION_ID,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(recorded, ensure_ascii=False), encoding="utf-8")
    return {"cwd": str(root), "claude_session_id": recorded["claude_session_id"]}
