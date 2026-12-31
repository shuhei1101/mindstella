"""launch.py（起動の手助け：プラグインのフォルダ・MindStella の API の呼び出し）の単体テスト。"""

from __future__ import annotations

import http.client
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, override

import pytest

from fakes import ignoring_args
from mindstella.launch import launch
from wait_helpers import break_defaults

if TYPE_CHECKING:
    from collections.abc import Iterator

# claude plugin list --json の、mindstella 以外のプラグインの要素
OTHER_PLUGIN: dict[str, object] = {"id": "other@market", "installPath": "/o/1.0.0"}

# claude plugin list --json の、mindstella の要素
MINDSTELLA_PLUGIN: dict[str, object] = {"id": "mindstella@mindstella", "installPath": "/p/0.0.2"}

# 画面の URL
PREVIEW_URL = "http://127.0.0.1:9100/w/mindstella-x-1/"

# ワークスペースの作成の応答
CREATED: dict[str, object] = {
    "id": "mindstella-家計簿-3f2a9c",
    "url": PREVIEW_URL,
    "result": "created",
}


# 待つ上限を持つ、常駐サーバーの状態の応答
LIMITS: dict[str, object] = {"create_session_sec": 500.0, "list_sessions_sec": 20.0, "reconnect_mcp_sec": 300.0}
STATUS: tuple[int, dict[str, object]] = (200, {"name": "mindstella", "request_limits": LIMITS})


class _Requests:
    """MindStella の API の呼び出しを記録し、決めた応答を順に返却する偽の request。"""

    def __init__(
        self,
        *responses: tuple[int, dict[str, object]] | Exception,
        status: tuple[int, dict[str, object]] | Exception = STATUS,
    ) -> None:
        """返却する応答（例外なら送出する）を呼ばれる順に、状態の応答を別に受け取る。"""
        self.calls: list[tuple[str, str, dict[str, object] | None]] = []
        self.timeouts: list[float] = []
        self._responses = list(responses)
        self._status = status

    def __call__(
        self,
        port: int,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        timeout: float = 0,
    ) -> tuple[int, dict[str, object]]:
        """状態の GET には決めた状態を返却し、ほかは呼び出しを記録して次の応答を返却する。"""
        if path == "/_admin/status":
            return _reply(self._status)
        self.calls.append((method, path, body))
        self.timeouts.append(timeout)
        return _reply(self._responses[len(self.calls) - 1])


def _reply(response: tuple[int, dict[str, object]] | Exception) -> tuple[int, dict[str, object]]:
    """応答を返却する。例外なら送出する。"""
    if isinstance(response, Exception):
        raise response
    return response


def _run_start(
    argv: list[str], request: _Requests, environ: dict[str, str] | None = None
) -> tuple[int, str, str]:
    """run_start を呼び、終了コードと標準出力・標準エラーを返却する。"""
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = launch.run_start(
        argv, environ=environ or {}, stdout=stdout, stderr=stderr, request=request
    )
    return code, stdout.getvalue(), stderr.getvalue()


def test_find_plugin_dir() -> None:
    """mindstella の installPath を返却する（正常系）。"""
    # 実行
    result = launch.find_plugin_dir([OTHER_PLUGIN, MINDSTELLA_PLUGIN])
    # 検証
    assert result == Path("/p/0.0.2")


def test_find_plugin_dir_when_missing() -> None:
    """mindstella が無ければ PluginNotInstalledError（異常系）。"""
    # 実行・検証
    with pytest.raises(launch.PluginNotInstalledError):
        launch.find_plugin_dir([])


def test_run_launch(capsys: pytest.CaptureFixture[str]) -> None:
    """--find-plugin でプラグインのフォルダを 1 行出す（正常系）。"""
    # 準備
    stdin = io.StringIO(json.dumps([OTHER_PLUGIN, MINDSTELLA_PLUGIN]))
    # 実行
    exit_code = launch.run_launch(["--find-plugin"], stdin=stdin)
    # 検証
    assert exit_code == 0
    assert capsys.readouterr().out.splitlines() == ["/p/0.0.2"]


def test_run_launch_when_plugin_missing(capsys: pytest.CaptureFixture[str]) -> None:
    """プラグインが無ければ案内して 1（正常系）。"""
    # 実行
    exit_code = launch.run_launch(["--find-plugin"], stdin=io.StringIO("[]"))
    # 検証
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "mindstella@mindstella" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize(
    "text", [pytest.param("{", id="not_json"), pytest.param("{}", id="not_array")]
)
def test_run_launch_when_listing_invalid(capsys: pytest.CaptureFixture[str], text: str) -> None:
    """一覧を読み込めなければ 1（正常系）。"""
    # 実行
    exit_code = launch.run_launch(["--find-plugin"], stdin=io.StringIO(text))
    # 検証
    assert exit_code == 1
    assert capsys.readouterr().err.startswith("[mindstella] エラー: ")


class _ApiHandler(BaseHTTPRequestHandler):
    """パスで 201 か 409 の problem+json を返却し、受けた Host を記録する偽の常駐サーバー。"""

    # 受けた Host
    hosts: ClassVar[list[str]] = []

    def do_POST(self) -> None:
        """/conflict なら 409、ほかは 201 を返却する。"""
        self.hosts.append(self.headers["Host"])
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/conflict":
            status, body, kind = (
                409,
                {"status": 409, "stage": "exists", "pane": "w:0.0"},
                "application/problem+json",
            )
        else:
            status, body, kind = 201, {"id": "w"}, "application/json"
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    @override
    def log_message(self, format: str, *args: object) -> None:
        """要求の記録を出さない。"""


@pytest.fixture
def api_port() -> Iterator[int]:
    """偽の常駐サーバーを空きポートで起動し、そのポートを返却する。"""
    _ApiHandler.hosts = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ApiHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield int(server.server_address[1])
    server.shutdown()
    server.server_close()


def test_api_request(api_port: int) -> None:
    """ステータスと JSON の本文を返却し、Host を 127.0.0.1:{port} で送信する（正常系）。"""
    # 実行
    created = launch.api_request(api_port, "POST", "/workspaces", {"folder": "/w"}, 5.0)
    conflict = launch.api_request(api_port, "POST", "/conflict", {}, 5.0)
    # 検証
    assert created == (201, {"id": "w"})
    assert conflict[0] == 409
    assert conflict[1]["stage"] == "exists"
    assert _ApiHandler.hosts == [f"127.0.0.1:{api_port}"] * 2


def test_run_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """ワークスペースと MindStella のセッションを作り、URL とペインを出す（正常系）。"""
    # 準備
    monkeypatch.chdir(tmp_path)
    (tmp_path / "m.json").write_text(
        json.dumps({"mcpServers": {"a": {"command": "a"}}}), encoding="utf-8"
    )
    request = _Requests(
        (201, CREATED),
        (201, {"session": "S-1", "pane": "w:0.0", "url": PREVIEW_URL, "account": "/c"}),
    )
    argv = ["/w/家計簿", "--flow", "aituber#flow-1", "--mcp-config", "m.json", "--plugin-dir", "p"]
    # 実行
    code, stdout, stderr = _run_start(argv, request, {"CLAUDE_CONFIG_DIR": "/c"})
    # 検証
    assert code == 0
    assert request.calls[0] == (
        "POST",
        "/workspaces",
        {
            "folder": "/w/家計簿",
            "flow": {"source": "aituber", "doc": "flow-1"},
            "mcp_config": {"mcpServers": {"a": {"command": "a"}}},
            "plugin_dirs": [str(tmp_path / "p")],
        },
    )
    assert request.calls[1] == (
        "POST",
        f"/workspaces/{CREATED['id']}/sessions",
        {"claude_config_dir": "/c"},
    )
    assert stdout.splitlines() == [PREVIEW_URL, "w:0.0"]
    assert "[mindstella] 起動したアカウント: /c" in stderr.splitlines()


def test_run_start_exists() -> None:
    """MindStella のセッションが既にあれば、そのペインを出す（正常系）。"""
    # 準備
    request = _Requests(
        (200, CREATED), (409, {"status": 409, "stage": "exists", "session": "S-1", "pane": "w:0.0"})
    )
    # 実行
    code, stdout, stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 0
    assert stdout.splitlines() == [PREVIEW_URL, "w:0.0"]
    assert "既に" in stderr


@pytest.mark.parametrize(
    ("responses", "texts"),
    [
        pytest.param(
            [(403, {"status": 403, "stage": "folder", "detail": "許可していないフォルダです"})],
            ["許可していないフォルダです"],
            id="create",
        ),
        pytest.param(
            [
                (201, CREATED),
                (503, {"status": 503, "stage": "account", "detail": "借りられません"}),
            ],
            ["借りられません", PREVIEW_URL],
            id="session",
        ),
    ],
)
def test_run_start_error(responses: list[tuple[int, dict[str, object]]], texts: list[str]) -> None:
    """作成に失敗したら 1 を返却し、理由を出す（異常系）。"""
    # 実行
    code, _stdout, stderr = _run_start(["/w/家計簿"], _Requests(*responses))
    # 検証
    assert code == 1
    assert all(text in stderr for text in texts)


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        pytest.param(STATUS, 500.0, id="given"),
        pytest.param((200, {"name": "mindstella"}), 127.5, id="old_server"),
        pytest.param((200, {"request_limits": {"list_sessions_sec": 20.0}}), 127.5, id="name_missing"),
        pytest.param((200, {"request_limits": {"create_session_sec": 500.0}}), 500.0, id="other_name_missing"),
    ],
)
def test_run_start_when_limits(status: tuple[int, dict[str, object]], expected: float) -> None:
    """2 つの作成を、状態の応答の上限で打ち切り、応答に無い上限は既定値から計算する（正常系）。"""
    # 準備
    request = _Requests((201, CREATED), (201, {"session": "S-1", "pane": "w:0.0"}), status=status)
    # 実行
    code, _stdout, _stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 0
    assert request.timeouts == [expected, expected]


def test_run_start_when_defaults_unused(monkeypatch: pytest.MonkeyPatch) -> None:
    """状態の応答に上限があれば、既定値のファイルを参照しない（正常系）。"""
    # 準備
    break_defaults(monkeypatch)
    request = _Requests((201, CREATED), (201, {"session": "S-1", "pane": "w:0.0"}))
    # 実行
    code, _stdout, _stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 0


def test_run_start_when_defaults_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    """上限が無い応答で既定値のファイルも読み込めなければ、何もせずに理由を出す（異常系）。"""
    # 準備
    break_defaults(monkeypatch)
    request = _Requests(status=(200, {"name": "mindstella"}))
    # 実行
    code, _stdout, stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 1
    assert "defaults.yaml" in stderr
    assert request.calls == []


# 本文の無い応答
NO_BODY: dict[str, object] = {}

# 状態を取得できない応答
STATUS_FAILURES = [
    pytest.param(OSError("refused"), id="os_error"),
    pytest.param(http.client.IncompleteRead(b""), id="disconnected"),
    pytest.param((500, NO_BODY), id="server_error"),
]


@pytest.mark.parametrize("status", STATUS_FAILURES)
def test_run_start_when_status_fails(status: tuple[int, dict[str, object]] | Exception) -> None:
    """状態を取得できなければ、何もせずに案内を出す（異常系）。"""
    # 準備
    request = _Requests(status=status)
    # 実行
    code, _stdout, stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 1
    assert "もう一度実行" in stderr
    assert request.calls == []


def test_run_start_when_create_timeout() -> None:
    """作成の応答が上限を過ぎたら、再実行で接続できることを示す（異常系）。"""
    # 準備
    request = _Requests((201, CREATED), TimeoutError("timed out"))
    # 実行
    code, _stdout, stderr = _run_start(["/w/家計簿"], request)
    # 検証
    assert code == 1
    assert "500 秒" in stderr
    assert "移し替えの途中" in stderr
    assert "もう一度実行" in stderr


@pytest.mark.parametrize("status", STATUS_FAILURES)
def test_run_reconnect_mcp_when_status_fails(status: tuple[int, dict[str, object]] | Exception) -> None:
    """状態を取得できなければ、何もせずに案内を出す（異常系）。"""
    # 準備
    request = _Replies(status=status)
    # 実行
    code, _stdout, stderr = _run_reconnect([], request, OWN_SESSION)
    # 検証
    assert code == 1
    assert "入力していません" in stderr
    assert "もう一度実行" in stderr
    assert request.calls == []


def test_run_reconnect_mcp_when_defaults_invalid(monkeypatch: pytest.MonkeyPatch) -> None:
    """上限が無い応答で既定値のファイルも読み込めなければ、入力せずに理由を出す（異常系）。"""
    # 準備
    break_defaults(monkeypatch)
    request = _Replies(status=(200, {"name": "mindstella"}))
    # 実行
    code, _stdout, stderr = _run_reconnect([], request, OWN_SESSION)
    # 検証
    assert code == 1
    assert "defaults.yaml" in stderr
    assert request.calls == []


def test_run_server_status() -> None:
    """常駐サーバーの状態を出し、つながらなければ 1（正常系）。"""
    # 準備
    status: dict[str, object] = {
        "name": "mindstella",
        "version": "v0.12.0",
        "port": 8784,
        "plugin_root": "/p/c938",
        "previews": [],
    }

    def unreachable(*_args: object, **_kwargs: object) -> tuple[int, dict[str, object]]:
        """つながらない。"""
        msg = "refused"
        raise OSError(msg)

    # 実行
    stdout = io.StringIO()
    code = launch.run_server_status({}, stdout, request=ignoring_args(lambda: (200, status)))
    failed = launch.run_server_status({}, io.StringIO(), request=unreachable)
    # 検証
    assert code == 0
    assert "v0.12.0" in stdout.getvalue()
    assert "/p/c938" in stdout.getvalue()
    assert failed == 1


# 理由の無い応答の本文と、MindStella のセッションが無い一覧
EMPTY_BODY: dict[str, object] = {}
NO_SESSIONS: dict[str, object] = {"sessions": []}

# 自身の MindStella のセッションを指す環境変数
OWN_SESSION = {"MINDSTELLA_WORKSPACE": "w", "MINDSTELLA_SESSION": "S-1"}


class _Replies:
    """メソッドごとに決めた応答を返却するか例外を送出し、呼び出しを記録する偽の request。"""

    def __init__(
        self,
        *,
        status: tuple[int, dict[str, object]] | Exception = STATUS,
        **replies: tuple[int, dict[str, object]] | Exception,
    ) -> None:
        """GET・POST の応答か例外と、状態の応答を受け取る。"""
        self.calls: list[tuple[str, str, float]] = []
        self.status_calls = 0
        self._replies = replies
        self._status = status

    def __call__(
        self, port: int, method: str, path: str, body: dict[str, object] | None = None, timeout: float = 0
    ) -> tuple[int, dict[str, object]]:
        """状態の GET には決めた状態を返却し、ほかは呼び出しを記録してメソッドの応答を返却する。"""
        if path == "/_admin/status":
            self.status_calls += 1
            return _reply(self._status)
        self.calls.append((method, path, timeout))
        return _reply(self._replies[method])


def _run_reconnect(argv: list[str], request: _Replies, environ: dict[str, str]) -> tuple[int, str, str]:
    """run_reconnect_mcp を呼び、終了コードと標準出力・標準エラーを返却する。"""
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = launch.run_reconnect_mcp(argv, environ=environ, stdout=stdout, stderr=stderr, request=request)
    return code, stdout.getvalue(), stderr.getvalue()


@pytest.mark.parametrize(
    ("response", "contained", "absent"),
    [
        pytest.param(
            {"result": "reconnected", "line": "Reconnected 1 of 1 MCP server", "hint": None},
            ["再接続しました", "Reconnected 1 of 1 MCP server"],
            "必要な",
            id="reconnected",
        ),
        pytest.param(
            {"result": "not_needed", "line": "No MCP servers need reconnecting", "hint": "時間をおいて"},
            ["必要な MCP サーバーはありません", "No MCP servers need reconnecting", "時間をおいて"],
            "再接続しました",
            id="not_needed",
        ),
    ],
)
def test_run_reconnect_mcp(response: dict[str, object], contained: list[str], absent: str) -> None:
    """環境変数の自身のセッションを対象にする（正常系）。"""
    # 準備
    request = _Replies(POST=(200, response))
    # 実行
    code, stdout, _stderr = _run_reconnect([], request, OWN_SESSION)
    # 検証
    assert code == 0
    assert request.calls == [("POST", "/workspaces/w/sessions/S-1/reconnect-mcp", 300.0)]
    assert all(text in stdout for text in contained)
    assert absent not in stdout


@pytest.mark.parametrize("by_folder", [pytest.param(True, id="folder"), pytest.param(False, id="id")])
def test_run_reconnect_mcp_when_workspace_given(tmp_path: Path, *, by_folder: bool) -> None:
    """指定したワークスペースの最後のセッションを対象にする（正常系）。"""
    # 準備
    (tmp_path / ".mindstella").mkdir()
    (tmp_path / ".mindstella" / "config.yaml").write_text("id: mindstella-given-1\n", encoding="utf-8")
    argument = {True: str(tmp_path), False: "mindstella-given-1"}[by_folder]
    request = _Replies(GET=(200, {"sessions": [{"id": "S-9"}]}), POST=(200, {"result": "reconnected", "line": "x"}))
    # 実行
    code, _stdout, _stderr = _run_reconnect([argument], request, OWN_SESSION)
    # 検証
    assert code == 0
    assert [(method, path) for method, path, _timeout in request.calls] == [
        ("GET", "/workspaces/mindstella-given-1/sessions"),
        ("POST", "/workspaces/mindstella-given-1/sessions/S-9/reconnect-mcp"),
    ]


@pytest.mark.parametrize(
    ("argv", "replies", "texts"),
    [
        pytest.param(
            [],
            {"POST": (200, {"result": "failed", "line": "Reconnected 0 of 1 MCP server", "hint": "起動を確認"})},
            ["Reconnected 0 of 1 MCP server", "起動を確認"],
            id="failed",
        ),
        pytest.param(
            [],
            {"POST": (200, {"result": "unconfirmed", "line": None, "hint": "結果を確認できません"})},
            ["結果を確認できません"],
            id="unconfirmed",
        ),
        pytest.param([], {"POST": (409, {"detail": "書きかけの文字があります"})}, ["書きかけの文字があります"], id="conflict"),
        pytest.param([], {"POST": (404, EMPTY_BODY)}, ["404", "mindstella server restart"], id="old_server"),
        pytest.param([], {"POST": TimeoutError("timed out")}, ["入力済みかを確認できません"], id="timeout"),
        pytest.param([], {"POST": http.client.IncompleteRead(b"")}, ["入力済みかを確認できません"], id="disconnected"),
        pytest.param(["w2"], {"GET": (200, NO_SESSIONS)}, ["MindStella のセッションがありません"], id="no_session"),
    ],
)
def test_run_reconnect_mcp_when_failed(
    argv: list[str], replies: dict[str, tuple[int, dict[str, object]] | Exception], texts: list[str]
) -> None:
    """確認できない場合は理由を出して 1 を返却する（異常系）。"""
    # 実行
    code, stdout, stderr = _run_reconnect(argv, _Replies(**replies), OWN_SESSION)
    # 検証
    assert code == 1
    assert stdout == ""
    assert stderr.startswith("[mindstella] エラー: ")
    assert all(text in stderr for text in texts)


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(TimeoutError("timed out"), id="timeout"),
        pytest.param(ConnectionRefusedError("refused"), id="refused"),
        pytest.param(http.client.IncompleteRead(b""), id="disconnected"),
    ],
)
def test_run_reconnect_mcp_when_list_fails(error: Exception) -> None:
    """セッションの一覧を取得できなければ、再接続を依頼せずに 1 を返却する（異常系）。"""
    # 準備
    request = _Replies(GET=error)
    # 実行
    code, _stdout, stderr = _run_reconnect(["w2"], request, {})
    # 検証
    assert code == 1
    assert stderr.startswith("[mindstella] エラー: ")
    assert "入力していません" in stderr
    assert "もう一度実行" in stderr
    assert request.calls == [("GET", "/workspaces/w2/sessions", 20.0)]


@pytest.mark.parametrize(
    "environ",
    [
        pytest.param({"MINDSTELLA_SESSION": "S-1"}, id="no_workspace"),
        pytest.param({"MINDSTELLA_WORKSPACE": "w"}, id="no_session"),
        pytest.param({}, id="nothing"),
    ],
)
def test_run_reconnect_mcp_when_no_target(environ: dict[str, str]) -> None:
    """対象が無ければ 2 を返却する（異常系）。"""
    # 準備
    request = _Replies()
    # 実行
    code, _stdout, stderr = _run_reconnect([], request, environ)
    # 検証
    assert code == 2
    assert "ワークスペースを指定してください" in stderr
    assert (request.calls, request.status_calls) == ([], 0)
