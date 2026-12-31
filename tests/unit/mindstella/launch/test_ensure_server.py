"""ensure_server.py（常駐サーバーの起動の確認：状態を読み込む・ユニットを書き込んで起動する・待ち受けるまで待つ）の単体テスト。"""

from __future__ import annotations

import ast
import fcntl
import io
import json
import re
import subprocess
import threading
import time
from contextlib import AbstractContextManager, contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, override

import pytest
from mindstella.launch import check_env, ensure_server

from fakes import ignoring_args
from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator

# インストールしたプラグインのバージョン（テストの中で配置する version.ini の 1 行目）
CURRENT_VERSION = "v0.12.0"

# 待ち受けている常駐サーバーが返却する、同じバージョンの状態（plugin_root は fixture が追加する）
RUNNING_STATUS: dict[str, object] = {"name": "mindstella", "version": CURRENT_VERSION}

# プラグインのフォルダの末尾のフォルダ名（インストールの単位）
PLUGIN_TAIL = "c938"

# SessionStart のフックが標準入力へ引き渡す入力
HOOK_INPUT = json.dumps({"hook_event_name": "SessionStart"})

# 依存がそろっているときの依存の確認の結果
GOOD_REPORT: dict[str, object] = {
    "venv_ok": True,
    "python_ok": True,
    "python_path": "/v/bin/python",
    "packages": [
        {"name": "PyYAML", "ok": True},
        {"name": "jsonschema", "ok": True},
        {"name": "mcp", "ok": True},
    ],
    "install": None,
}

# mcp が足りないときの依存の確認の結果
MISSING_MCP_REPORT: dict[str, object] = {
    "venv_ok": True,
    "python_ok": True,
    "python_path": "/v/bin/python",
    "packages": [
        {"name": "PyYAML", "ok": True},
        {"name": "jsonschema", "ok": True},
        {"name": "mcp", "ok": False},
    ],
    "install": '"/v/bin/python" -m pip install "mcp>=2.3.0"',
}

# 起動してから記録のファイルに追記される 30 行と、そのうち示す末尾の 20 行
APPENDED_LOG_LINES = [f"line {number}" for number in range(1, 31)]
TAIL_LOG_LINES = [f"line {number}" for number in range(11, 31)]


class _FakeTime:
    """時刻を記録し、待つと待った分だけ進む偽の時計と待ち。"""

    def __init__(self) -> None:
        """時刻を 0 から始め、待った秒を記録する入れ物を作る。"""
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        """今の時刻を返却する。"""
        return self.now

    def sleep(self, seconds: float) -> None:
        """待たずに、待った秒を記録して時刻を進める。"""
        self.sleeps.append(seconds)
        self.now += seconds


class _Recorder[T]:
    """呼ばれた引数を記録し、決めた値を順に返却する偽の関数。最後の値は繰り返す。"""

    def __init__(self, *results: T) -> None:
        """返却する値を呼ばれる順に受け取る。"""
        self.calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
        self._results = list(results)

    def __call__(self, *args: object, **kwargs: object) -> T:
        """引数を記録し、次の値を返却する。"""
        self.calls.append((args, kwargs))
        index = min(len(self.calls), len(self._results)) - 1
        return self._results[index]


@pytest.fixture
def installed_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """プラグインのフォルダを version.ini に CURRENT_VERSION を書き込んだ一時フォルダに差し替え、そのバージョンを返却する。"""
    plugin_root = tmp_path / "plugin" / PLUGIN_TAIL
    plugin_root.mkdir(parents=True)
    (plugin_root / "version.ini").write_text(f"{CURRENT_VERSION}\n", encoding="utf-8")
    monkeypatch.setattr(ensure_server, "PLUGIN_ROOT", plugin_root)
    return CURRENT_VERSION


@pytest.fixture
def running_status(installed_version: str) -> dict[str, object]:
    """同じバージョンと同じプラグインのフォルダで待ち受けている常駐サーバーの状態。"""
    return {**RUNNING_STATUS, "plugin_root": str(ensure_server.PLUGIN_ROOT)}


def _patch_check_env(monkeypatch: pytest.MonkeyPatch, run: Callable[..., dict[str, object]]) -> None:
    """依存の確認を run に差し替える（モジュールの関数と、名前で取り込んだ関数の両方）。"""
    monkeypatch.setattr(check_env, "run_check_env", run)
    monkeypatch.setattr(ensure_server, "run_check_env", run, raising=False)


def _raising(error: Exception) -> Callable[..., dict[str, object]]:
    """呼ばれると error を送出する関数を作る。"""

    def _raise(*args: object, **kwargs: object) -> dict[str, object]:
        """何もせずに決めた例外を送出する。"""
        raise error

    return _raise


class _Systemctl:
    """systemctl --user の引数を記録し、show-environment だけ決めた終了コードを返却する偽の関数。"""

    def __init__(self, show_environment: int = 0) -> None:
        """show-environment の終了コードを受け取る。"""
        self.calls: list[list[str]] = []
        self.timeouts: list[float] = []
        self._show_environment = show_environment

    def __call__(self, args: list[str], *, timeout: float) -> int:
        """引数を記録し、終了コードを返却する。"""
        self.calls.append(list(args))
        self.timeouts.append(timeout)
        return self._show_environment if args[:1] == ["show-environment"] else 0

    def commands(self) -> list[str]:
        """記録した呼び出しを 1 つの文字列ずつにして返却する。"""
        return [" ".join(call) for call in self.calls]


def _unit_path(config_home: Path) -> Path:
    """ユニットのファイルのパス。"""
    return config_home / "systemd" / "user" / ensure_server.UNIT_NAME


def _run_main(
    argv: list[str],
    *,
    fetch: Callable[[int], dict[str, object] | str | None],
    systemctl: _Systemctl,
    log_file: Path,
    environ: dict[str, str] | None = None,
) -> tuple[int, dict[str, str]]:
    """main を呼び、終了コードと、標準出力・標準エラーに出た文字列を返却する。"""
    stdout = io.StringIO()
    stderr = io.StringIO()
    code = ensure_server.main(
        argv,
        environ={"XDG_CONFIG_HOME": str(log_file.parent / "config")}
        if environ is None
        else environ,
        stdin=io.StringIO(HOOK_INPUT),
        stdout=stdout,
        stderr=stderr,
        fetch=fetch,
        systemctl=systemctl,
        log_file=log_file,
    )
    return code, {"stdout": stdout.getvalue(), "stderr": stderr.getvalue()}


def test_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running_status: dict[str, object]
) -> None:
    """落ちていればユニットを書き込んで起動し、再接続する案内を出す（正常系）。"""
    # 準備
    # ロックの前とロックの後の 2 回は落ちていて、起動の後に応答する
    fetch = _Recorder(None, None, running_status)
    systemctl = _Systemctl()
    _patch_check_env(monkeypatch, ignoring_args(lambda: GOOD_REPORT))
    monkeypatch.setattr("time.sleep", ignoring_args(lambda: None))
    # 実行
    code, output = _run_main(
        ["--hook"], fetch=fetch, systemctl=systemctl, log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == 0
    assert _unit_path(tmp_path / "config").is_file()
    assert systemctl.commands() == [
        "show-environment",
        "daemon-reload",
        f"start {ensure_server.UNIT_NAME}",
    ]
    assert "ポート 8784" in output["stdout"]
    assert "/mcp" in output["stdout"]


def test_main_when_running(tmp_path: Path, running_status: dict[str, object]) -> None:
    """同じバージョンと同じプラグインのフォルダで待ち受けていれば何もしない（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    code, output = _run_main(
        ["--hook"],
        fetch=_Recorder(running_status),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == 0
    assert systemctl.calls == []
    assert output["stdout"] == ""


@pytest.mark.parametrize(
    ("changes", "expected_texts"),
    [
        pytest.param({"version": "v0.0.1"}, ["v0.0.1", CURRENT_VERSION], id="version"),
        pytest.param({"plugin_root": "/p/mindstella/0fd2"}, ["0fd2", PLUGIN_TAIL], id="plugin"),
    ],
)
def test_main_when_outdated(
    tmp_path: Path,
    running_status: dict[str, object],
    changes: dict[str, str],
    expected_texts: list[str],
) -> None:
    """旧コードで待ち受けていれば再起動せずに違いと手順を示す（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    code, output = _run_main(
        ["--hook"],
        fetch=_Recorder({**running_status, **changes}),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == 0
    assert not any(call[0] in ("start", "restart") for call in systemctl.calls)
    assert all(text in output["stdout"] for text in expected_texts)
    assert "mindstella server restart" in output["stdout"]


@pytest.mark.parametrize(
    ("argv", "expected_code", "stream"),
    [
        pytest.param(["--hook"], 0, "stdout", id="hook"),
        pytest.param([], 1, "stderr", id="launcher"),
    ],
)
def test_main_when_port_invalid(
    tmp_path: Path, argv: list[str], expected_code: int, stream: str
) -> None:
    """ポートの値が誤りなら確認せずに案内する（異常系）。"""
    # 準備
    fetch = _Recorder(None)
    systemctl = _Systemctl()
    # 実行
    code, output = _run_main(
        argv,
        fetch=fetch,
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
        environ={"MINDSTELLA_PORT": "abc"},
    )
    # 検証
    assert code == expected_code
    assert "abc" in output[stream]
    assert fetch.calls == []
    assert systemctl.calls == []


@pytest.mark.parametrize(
    ("argv", "expected_code", "stream"),
    [
        pytest.param(["--hook"], 0, "stdout", id="hook"),
        pytest.param([], 1, "stderr", id="launcher"),
    ],
)
def test_main_when_dependency_missing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    expected_code: int,
    stream: str,
) -> None:
    """依存が足りなければ起動せずにそろえるコマンドを示す（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    _patch_check_env(monkeypatch, _raising(check_env.DependencyMissingError(MISSING_MCP_REPORT)))
    # 実行
    code, output = _run_main(
        argv, fetch=_Recorder(None), systemctl=systemctl, log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == expected_code
    assert "mcp" in output[stream]
    assert str(MISSING_MCP_REPORT["install"]) in output[stream]
    assert not any(call[0] == "start" for call in systemctl.calls)


def test_main_when_port_in_use(tmp_path: Path, installed_version: str) -> None:
    """ポートが別のプロセスに使用されていれば起動せずに示す（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    code, output = _run_main(
        ["--hook"],
        fetch=_Recorder(ensure_server.PORT_IN_USE),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == 0
    assert systemctl.calls == []
    assert "8784" in output["stdout"]
    assert "MINDSTELLA_PORT" in output["stdout"]


@pytest.mark.parametrize(
    ("argv", "expected_code", "stream"),
    [
        pytest.param(["--hook"], 0, "stdout", id="hook"),
        pytest.param([], 1, "stderr", id="launcher"),
    ],
)
def test_main_when_systemd_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    installed_version: str,
    argv: list[str],
    expected_code: int,
    stream: str,
) -> None:
    """systemd --user が使用できなければユニットを書き込まずに示す（異常系）。"""
    # 準備
    systemctl = _Systemctl(show_environment=1)
    _patch_check_env(monkeypatch, ignoring_args(lambda: GOOD_REPORT))
    # 実行
    code, output = _run_main(
        argv, fetch=_Recorder(None), systemctl=systemctl, log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == expected_code
    assert not _unit_path(tmp_path / "config").exists()
    assert "systemd --user" in output[stream]


def test_main_when_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running_status: dict[str, object]
) -> None:
    """--restart では待ち受けていてもユニットを書き直して再起動する（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    _patch_check_env(monkeypatch, ignoring_args(lambda: GOOD_REPORT))
    monkeypatch.setattr("time.sleep", ignoring_args(lambda: None))
    # 実行
    code, _output = _run_main(
        ["--restart"],
        fetch=_Recorder(running_status),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == 0
    unit = _unit_path(tmp_path / "config").read_text(encoding="utf-8")
    assert (
        f"ExecStart=/v/bin/python {ensure_server.PLUGIN_ROOT}/entrypoints/server.py"
        in unit
    )
    commands = systemctl.commands()
    assert commands.index("daemon-reload") < commands.index(f"restart {ensure_server.UNIT_NAME}")


def test_main_when_start_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed_version: str
) -> None:
    """起動した常駐サーバーが待ち受ける前に終われば、記録の末尾を示す（異常系）。"""
    # 準備
    _patch_check_env(monkeypatch, ignoring_args(lambda: GOOD_REPORT))
    monkeypatch.setattr(
        ensure_server,
        "wait_until_ready",
        _raising(ensure_server.ServerExitedError("failed", ["ImportError: x"])),
    )
    # 実行
    code, output = _run_main(
        [], fetch=_Recorder(None), systemctl=_Systemctl(), log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == 1
    assert "ImportError: x" in output["stderr"]


def test_main_when_old_syntax(plugin_dir: Path) -> None:
    """Python 3.8 の構文で読み込め、型注釈を実行時に評価しない（正常系）。"""
    # 準備
    source = (plugin_dir / "src" / "mindstella" / "launch" / "ensure_server.py").read_text(encoding="utf-8")
    # 実行
    tree = ast.parse(source, feature_version=(3, 8))
    # 検証
    # 先頭は docstring で、その次の文が `from __future__ import annotations`
    statement = tree.body[1]
    assert isinstance(statement, ast.ImportFrom)
    assert statement.module == "__future__"
    assert len(statement.names) == 1
    assert statement.names[0].name == "annotations"


class _StatusHandler(BaseHTTPRequestHandler):
    """決めた終了コードと本文を、どのパスの GET にも返却する偽の常駐サーバー。"""

    # テストごとに差し替える、返却する終了コードと本文
    status_code = 200
    body = b""

    def do_GET(self) -> None:
        """決めた終了コードと本文を返却する。"""
        self.send_response(self.status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(self.body)))
        self.end_headers()
        self.wfile.write(self.body)

    @override
    def log_message(self, format: str, *args: object) -> None:
        """要求の記録を出さない。"""


@pytest.fixture
def status_server() -> Iterator[Callable[[int, bytes], int]]:
    """決めた応答を返却する HTTP のサーバーを空きポートで起動する関数を返却し、テストの後に止める。"""
    servers: list[ThreadingHTTPServer] = []

    def _start(status_code: int, body: bytes) -> int:
        """status_code と body を返却するサーバーを起動し、そのポートを返却する。"""
        handler = type("_Handler", (_StatusHandler,), {"status_code": status_code, "body": body})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return int(server.server_address[1])

    yield _start
    for server in servers:
        server.shutdown()
        server.server_close()


def _status_port(
    response: tuple[int, bytes] | None,
    status_server: Callable[[int, bytes], int],
    free_port: int,
) -> int:
    """response があればそれを返却するサーバーを起動してそのポートを、無ければ待ち受けていないポートを返却する。"""
    # 応答を決めていない: 待ち受けていないポート
    if response is None:
        return free_port
    # 応答を決めた: その応答を返却するサーバーのポート
    return status_server(*response)


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        pytest.param(
            (200, b'{"name": "mindstella", "version": "v1.0.0"}'),
            {"name": "mindstella", "version": "v1.0.0"},
            id="mindstella",
        ),
        pytest.param((404, b"{}"), ensure_server.PORT_IN_USE, id="not_found"),
        pytest.param((200, b'{"name": "other"}'), ensure_server.PORT_IN_USE, id="other_server"),
        pytest.param((200, b"x"), ensure_server.PORT_IN_USE, id="not_json"),
        pytest.param(None, None, id="not_listening"),
    ],
)
def test_fetch_status(
    status_server: Callable[[int, bytes], int],
    free_port: int,
    response: tuple[int, bytes] | None,
    expected: dict[str, object] | str | None,
) -> None:
    """mindstella の状態を返却し、つながるのに mindstella でなければ PORT_IN_USE を返却する（正常系）。"""
    # 準備
    port = _status_port(response, status_server, free_port)
    # 実行
    result = ensure_server.fetch_status(port)
    # 検証
    assert result == expected


def test_read_installed_version(tmp_path: Path) -> None:
    """1 行目を返却する（正常系）。"""
    # 準備
    (tmp_path / "version.ini").write_text("v0.12.0\n", encoding="utf-8")
    # 実行
    result = ensure_server.read_installed_version(tmp_path)
    # 検証
    assert result == "v0.12.0"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        pytest.param({}, None, id="same"),
        pytest.param({"version": "v0.0.1"}, [("version", "v0.0.1", CURRENT_VERSION)], id="version"),
        pytest.param(
            {"plugin_root": f"/other/.claude-sub1/plugins/cache/mindstella/{PLUGIN_TAIL}"},
            None,
            id="other-profile",
        ),
        pytest.param(
            {"plugin_root": "/p/mindstella/0fd2"}, [("plugin", "0fd2", PLUGIN_TAIL)], id="plugin"
        ),
    ],
)
def test_is_outdated(
    running_status: dict[str, object],
    status: dict[str, str],
    expected: list[tuple[str, str, str]] | None,
) -> None:
    """バージョンとプラグインのフォルダの末尾のフォルダ名の違う組を返却する（正常系）。"""
    # 実行
    result = ensure_server.is_outdated({**running_status, **status}, ensure_server.PLUGIN_ROOT)
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("pinned", "expected_tail"),
    [
        pytest.param(False, [], id="installed"),
        pytest.param(True, ["", "[X-MindStella]", "PluginDir=/p/c938"], id="pinned"),
    ],
)
def test_unit_text(tmp_path: Path, *, pinned: bool, expected_tail: list[str]) -> None:
    """ExecStart・環境変数の行・記録の出力先・指定したフォルダを持つユニットを返却する（正常系）。"""
    # 準備
    log_file = tmp_path / "server.log"
    env_lines = ["Environment=MINDSTELLA_PORT=9000", "Environment=PATH=/h/.local/bin:/usr/bin"]
    # 実行
    text = ensure_server.unit_text(
        "/v/bin/python", Path("/p/c938"), env_lines, log_file, pinned=pinned, stop_timeout=120.0
    )
    # 検証
    lines = text.splitlines()
    assert "ExecStart=/v/bin/python /p/c938/entrypoints/server.py" in lines
    assert [line for line in lines if line.startswith("Environment=")] == env_lines
    assert f"StandardOutput=truncate:{tmp_path / 'server-start.log'}" in lines
    assert "StandardError=inherit" in lines
    assert "Type=exec" in lines
    assert "Restart=on-failure" in lines
    assert "TimeoutStopSec=120" in lines
    assert lines[lines.index("WantedBy=default.target") + 1 :] == expected_tail


def test_write_unit(tmp_path: Path) -> None:
    """中身が変わったときだけ書き込む（正常系）。"""
    # 準備
    environ = {"XDG_CONFIG_HOME": str(tmp_path)}
    # 実行
    first = ensure_server.write_unit("[Service]\n", environ)
    written_at = _unit_path(tmp_path).stat().st_mtime_ns
    second = ensure_server.write_unit("[Service]\n", environ)
    # 検証
    assert first is True
    assert second is False
    assert _unit_path(tmp_path).stat().st_mtime_ns == written_at


def test_run_systemctl(monkeypatch: pytest.MonkeyPatch) -> None:
    """systemctl --user を呼び、終了コードを返却する（正常系）。"""
    # 準備
    calls: list[list[str]] = []

    def run(args: list[str], **kwargs: object) -> SimpleNamespace:
        """引数を記録して 3 を返却する。"""
        calls.append(args)
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(subprocess, "run", run)
    # 実行
    code = ensure_server.run_systemctl(["daemon-reload"])
    # 検証
    assert calls == [["systemctl", "--user", "daemon-reload"]]
    assert code == 3


def test_wait_until_ready(tmp_path: Path) -> None:
    """応答したら状態を返却する（正常系）。"""
    # 準備
    fake = _FakeTime()
    fetch = _Recorder(None, None, RUNNING_STATUS)
    # 実行
    result = ensure_server.wait_until_ready(
        8784,
        log_file=tmp_path / "server.log",
        log_offset=0,
        fetch=fetch,
        unit_state=lambda: "active",
        clock=fake.clock,
        sleep=fake.sleep,
    )
    # 検証
    assert result == RUNNING_STATUS
    assert len(fake.sleeps) == 2


def _write_exit_log(log_file: Path) -> int:
    """起動前の 1 行を書き込んで大きさを記録し、起動してから追記された 30 行を追加して、記録した大きさを返却する。"""
    log_file.write_text("before start\n", encoding="utf-8")
    offset = log_file.stat().st_size
    with log_file.open("a", encoding="utf-8") as stream:
        stream.write("\n".join(APPENDED_LOG_LINES) + "\n")
    return offset


@pytest.mark.parametrize(
    "unit_state", [pytest.param("failed", id="failed"), pytest.param("activating", id="activating")]
)
def test_wait_until_ready_when_exited(tmp_path: Path, unit_state: str) -> None:
    """ユニットが落ちたら、追記された記録の末尾を持つ ServerExitedError（異常系）。"""
    # 準備
    log_file = tmp_path / "server.log"
    offset = _write_exit_log(log_file)
    fake = _FakeTime()
    # 実行・検証
    with pytest.raises(ensure_server.ServerExitedError) as raised:
        ensure_server.wait_until_ready(
            8784,
            log_file=log_file,
            log_offset=offset,
            fetch=_Recorder(None),
            unit_state=lambda: unit_state,
            clock=fake.clock,
            sleep=fake.sleep,
        )
    assert raised.value.state == unit_state
    assert raised.value.log_tail == TAIL_LOG_LINES


def _write_file(path: Path, text: str | None) -> None:
    """ファイルを書き込む（None なら作らない）。"""
    if text is not None:
        path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("log_text", "log_offset", "expected"),
    [
        pytest.param("前の行\n記録 1\n記録 2\n記録 3\n", 10, ["起動 1", "起動 2", "記録 1", "記録 2", "記録 3"], id="both"),
        pytest.param(None, 0, ["起動 1", "起動 2"], id="start_log_only"),
        pytest.param(
            "記録 1\n記録 2\n記録 3\n", 100000, ["起動 1", "起動 2", "記録 1", "記録 2", "記録 3"], id="rotated"
        ),
    ],
)
def test_wait_until_ready_when_exited_log(
    tmp_path: Path, log_text: str | None, log_offset: int, expected: list[str]
) -> None:
    """起動の際の出力と追記された記録を合わせて示す（異常系）。"""
    # 準備
    log_file = tmp_path / "server.log"
    _write_file(log_file, log_text)
    (tmp_path / "server-start.log").write_text("起動 1\n起動 2\n", encoding="utf-8")
    fake = _FakeTime()
    # 実行・検証
    with pytest.raises(ensure_server.ServerExitedError) as raised:
        ensure_server.wait_until_ready(
            8784,
            log_file=log_file,
            log_offset=log_offset,
            fetch=_Recorder(None),
            unit_state=lambda: "failed",
            clock=fake.clock,
            sleep=fake.sleep,
        )
    assert raised.value.log_tail == expected


def test_wait_until_ready_when_timeout(tmp_path: Path) -> None:
    """上限までに応答しなければ ServerStartTimeoutError（異常系）。"""
    # 準備
    fake = _FakeTime()
    # 実行・検証
    with pytest.raises(ensure_server.ServerStartTimeoutError):
        ensure_server.wait_until_ready(
            8784,
            log_file=tmp_path / "server.log",
            log_offset=0,
            fetch=_Recorder(None),
            unit_state=lambda: "active",
            clock=fake.clock,
            sleep=fake.sleep,
        )
    assert sum(fake.sleeps) <= wait_limits.ENV_WAITS["MINDSTELLA_SERVER_START_TIMEOUT"]


def test_wait_until_ready_when_deadline(tmp_path: Path) -> None:
    """全体の上限が先に来れば、起動の上限を待たない（異常系）。"""
    # 準備
    fake = _FakeTime()
    # 実行・検証
    with pytest.raises(ensure_server.ServerStartTimeoutError):
        ensure_server.wait_until_ready(
            8784,
            log_file=tmp_path / "server.log",
            log_offset=0,
            fetch=_Recorder(None),
            unit_state=lambda: "active",
            clock=fake.clock,
            sleep=fake.sleep,
            deadline=fake.now + 5.0,
        )
    assert sum(fake.sleeps) <= 5.0


def test_main_when_wait_invalid(tmp_path: Path) -> None:
    """待ちの上限の環境変数が誤っていれば、起動せずに 1 で終わる（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    environ = {"XDG_CONFIG_HOME": str(tmp_path / "config"), "MINDSTELLA_SERVER_START_TIMEOUT": "9"}
    # 実行
    code, output = _run_main(
        ["--hook"], fetch=_Recorder(None), systemctl=systemctl, log_file=tmp_path / "server.log", environ=environ
    )
    # 検証
    assert code == 1
    assert "MINDSTELLA_SERVER_START_TIMEOUT は 10 から 86400 まで" in output["stdout"]
    assert systemctl.calls == []


def test_main_when_hook_total_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """フックは、全体の上限で待ちを打ち切る（正常系）。"""
    # 準備（別のファイル記述子で起動のロックを持ったまま呼ぶ）
    monkeypatch.setattr(wait_limits, "HOOK_TOTAL_SEC", 0.3)
    started = time.monotonic()
    with (tmp_path / "server.lock").open("a", encoding="utf-8") as holder:
        fcntl.flock(holder, fcntl.LOCK_EX)
        # 実行
        code, output = _run_main(
            ["--hook"], fetch=_Recorder(None), systemctl=_Systemctl(), log_file=tmp_path / "server.log"
        )
    # 検証
    assert code == 0
    assert time.monotonic() - started < 1.0
    assert "全体の上限の 0.3 秒を過ぎた" in output["stdout"]


def test_main_when_hook_deadline_while_starting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, installed_version: str
) -> None:
    """起動の待ちの途中で全体の上限を過ぎたら、案内を出して終える（正常系）。"""
    # 準備
    monkeypatch.setattr(wait_limits, "HOOK_TOTAL_SEC", 0.3)
    monkeypatch.setattr(ensure_server, "read_unit_state", lambda: "active")
    _patch_check_env(monkeypatch, ignoring_args(lambda: GOOD_REPORT))
    started = time.monotonic()
    # 実行
    code, output = _run_main(
        ["--hook"], fetch=_Recorder(None), systemctl=_Systemctl(), log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == 0
    assert time.monotonic() - started < 1.0
    assert "全体の上限の 0.3 秒を過ぎた" in output["stdout"]


# 前提の commit（--contains に指定する値）
REQUIRED_COMMIT = "565853980825"


class _Git:
    """git の引数とフォルダを記録し、決めた終了コードと標準エラーを返却する偽の関数。"""

    def __init__(self, returncode: int = 0, stderr: str = "", error: Exception | None = None) -> None:
        """返却する終了コードと標準エラー、または送出する例外を受け取る。"""
        self.calls: list[tuple[list[str], Path]] = []
        self._returncode = returncode
        self._stderr = stderr
        self._error = error

    def __call__(self, args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
        """引数を記録し、決めた結果を返却する（例外を受け取っていれば送出する）。"""
        self.calls.append((list(args), cwd))
        if self._error is not None:
            raise self._error
        return subprocess.CompletedProcess(["git", *args], self._returncode, "", self._stderr)


def _check(
    fetch: Callable[[int], dict[str, object] | str | None], git: _Git, *, contains: str | None, repo: Path
) -> tuple[int, list[str]]:
    """check_running をこのテストの既定の引数で呼ぶ。"""
    return ensure_server.check_running(
        ensure_server.MINDSTELLA_DEFAULT_PORT,
        plugin_root=ensure_server.PLUGIN_ROOT,
        contains=contains,
        repo=repo,
        fetch=fetch,
        git=git,
        environ={"XDG_CONFIG_HOME": str(repo / "config")},
    )


@pytest.mark.parametrize(
    ("contains", "expected_git_calls"),
    [
        pytest.param(None, 0, id="without-contains"),
        pytest.param(REQUIRED_COMMIT, 1, id="contained"),
    ],
)
def test_check_running(
    tmp_path: Path,
    running_status: dict[str, object],
    contains: str | None,
    expected_git_calls: int,
) -> None:
    """同じコードで、指定した commit を含めば合格の行を返却する（正常系）。"""
    # 準備
    git = _Git(returncode=0)
    # 実行
    code, lines = _check(_Recorder(running_status), git, contains=contains, repo=tmp_path)
    # 検証
    assert code == 0
    assert len(lines) == 1
    assert PLUGIN_TAIL in lines[0]
    assert len(git.calls) == expected_git_calls


def test_check_running_when_not_running(tmp_path: Path, installed_version: str) -> None:
    """待ち受けていなければ、ポートと起動の手順を返却する（異常系）。"""
    # 実行
    code, lines = _check(_Recorder(None), _Git(), contains=None, repo=tmp_path)
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert str(ensure_server.MINDSTELLA_DEFAULT_PORT) in text
    assert "mindstella server restart" in text


def test_check_running_when_port_in_use(tmp_path: Path, installed_version: str) -> None:
    """ポートを mindstella でないプロセスが使っていれば、ポートの案内を返却する（異常系）。"""
    # 実行
    code, lines = _check(
        _Recorder(ensure_server.PORT_IN_USE), _Git(), contains=None, repo=tmp_path
    )
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert str(ensure_server.MINDSTELLA_DEFAULT_PORT) in text
    assert "MINDSTELLA_PORT" in text


def test_check_running_when_outdated(tmp_path: Path, running_status: dict[str, object]) -> None:
    """旧コードで待ち受けていれば、違う組と再起動の手順を返却し、git を呼ばない（異常系）。"""
    # 準備
    git = _Git()
    status = {**running_status, "plugin_root": "/p/mindstella/0fd2"}
    # 実行
    code, lines = _check(_Recorder(status), git, contains=REQUIRED_COMMIT, repo=tmp_path)
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert "0fd2" in text
    assert PLUGIN_TAIL in text
    assert "mindstella server restart" in text
    assert git.calls == []


def test_check_running_when_unit_mismatched(tmp_path: Path, running_status: dict[str, object]) -> None:
    """ユニットが別のプラグインを指していれば、違う組と再起動の手順を返却する（異常系）。"""
    # 準備
    git = _Git()
    _write_unit_file(tmp_path / "config", server_root=Path("/p/mindstella/0fd2"))
    # 実行
    code, lines = _check(_Recorder(running_status), git, contains=REQUIRED_COMMIT, repo=tmp_path)
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert "0fd2" in text
    assert PLUGIN_TAIL in text
    assert "mindstella server restart" in text
    assert git.calls == []


def test_check_running_when_unit_unreadable(tmp_path: Path, running_status: dict[str, object]) -> None:
    """ユニットを読み込めなければ、パスと理由を返却する（異常系）。"""
    # 準備
    path = _unit_path(tmp_path / "config")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe")
    # 実行
    code, lines = _check(_Recorder(running_status), _Git(), contains=None, repo=tmp_path)
    # 検証
    assert code == 1
    assert str(path) in "\n".join(lines)


def test_check_running_when_commit_not_contained(
    tmp_path: Path, running_status: dict[str, object]
) -> None:
    """動いているコードが指定した commit を含まなければ、更新の案内を返却する（異常系）。"""
    # 実行
    code, lines = _check(
        _Recorder(running_status), _Git(returncode=1), contains=REQUIRED_COMMIT, repo=tmp_path
    )
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert REQUIRED_COMMIT in text
    assert PLUGIN_TAIL in text
    assert ensure_server.UPDATE_GUIDE in text


def test_check_running_when_commit_unresolved(
    tmp_path: Path, running_status: dict[str, object]
) -> None:
    """commit を判定できなければ、git の出力と取り込みの案内を返却する（異常系）。"""
    # 準備
    git = _Git(returncode=128, stderr="fatal: Not a valid commit name 0.12.1\n")
    # 実行
    code, lines = _check(_Recorder(running_status), git, contains=REQUIRED_COMMIT, repo=tmp_path)
    # 検証
    assert code == 1
    text = "\n".join(lines)
    assert "fatal: Not a valid commit name 0.12.1" in text
    assert ensure_server.FETCH_GUIDE in text


@pytest.mark.parametrize(
    ("returncode", "expected"),
    [pytest.param(0, True, id="contained"), pytest.param(1, False, id="not-contained")],
)
def test_is_contained(tmp_path: Path, returncode: int, *, expected: bool) -> None:
    """merge-base --is-ancestor の終了コード 0 で含む、1 で含まない（正常系）。"""
    # 準備
    git = _Git(returncode=returncode)
    # 実行
    result = ensure_server.is_contained(REQUIRED_COMMIT, PLUGIN_TAIL, tmp_path, git=git)
    # 検証
    assert result is expected
    assert git.calls == [(["merge-base", "--is-ancestor", REQUIRED_COMMIT, PLUGIN_TAIL], tmp_path)]


def test_is_contained_when_git_failed(tmp_path: Path) -> None:
    """終了コードが 0・1 以外なら、標準エラーの行を持つ CommitCheckError を送出する（異常系）。"""
    # 準備
    git = _Git(returncode=128, stderr="fatal: bad object\n")
    # 実行・検証
    with pytest.raises(ensure_server.CommitCheckError) as caught:
        ensure_server.is_contained(REQUIRED_COMMIT, PLUGIN_TAIL, tmp_path, git=git)
    assert caught.value.output == ["fatal: bad object"]


def test_is_contained_when_git_missing(tmp_path: Path) -> None:
    """git を起動できなければ、output が空の CommitCheckError を送出する（異常系）。"""
    # 準備
    git = _Git(error=FileNotFoundError("git"))
    # 実行・検証
    with pytest.raises(ensure_server.CommitCheckError) as caught:
        ensure_server.is_contained(REQUIRED_COMMIT, PLUGIN_TAIL, tmp_path, git=git)
    assert caught.value.output == []


def test_run_git(tmp_path: Path) -> None:
    """一時のリポジトリで git を呼び、終了コードと標準出力を返却する（正常系）。"""
    # 準備
    env_args = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", "-C", str(tmp_path), *env_args, "commit", "-q", "--allow-empty", "-m", "a"],
        check=True,
    )
    head = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    # 実行
    result = ensure_server.run_git(["rev-parse", "HEAD"], tmp_path)
    # 検証
    assert result.returncode == 0
    assert result.stdout.strip() == head


@pytest.mark.parametrize(
    ("argv_tail", "status_changes", "git_returncode", "expected_code", "expected_texts"),
    [
        pytest.param([], {}, 0, 0, [PLUGIN_TAIL], id="same-code"),
        pytest.param(
            ["--contains", "abc", "--repo"], {}, 1, 1, ["abc", "UPDATE_GUIDE"], id="not-contained"
        ),
    ],
)
def test_main_when_check(
    tmp_path: Path,
    running_status: dict[str, object],
    argv_tail: list[str],
    status_changes: dict[str, str],
    git_returncode: int,
    expected_code: int,
    expected_texts: list[str],
) -> None:
    """--check は判定の行を標準出力に出し、その終了コードを返却する（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    git = _Git(returncode=git_returncode)
    argv = ["--check", *argv_tail, *([str(tmp_path)] if argv_tail else [])]
    stdout = io.StringIO()
    # 実行
    code = ensure_server.main(
        argv,
        environ={"XDG_CONFIG_HOME": str(tmp_path / "config")},
        stdout=stdout,
        stderr=io.StringIO(),
        fetch=_Recorder({**running_status, **status_changes}),
        systemctl=systemctl,
        git=git,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == expected_code
    output = stdout.getvalue()
    for text in expected_texts:
        expected = ensure_server.UPDATE_GUIDE if text == "UPDATE_GUIDE" else text
        assert expected in output
    assert systemctl.calls == []
    assert all(cwd == tmp_path for _args, cwd in git.calls)


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param(["--check", "--hook"], id="check-hook"),
        pytest.param(["--check", "--restart"], id="check-restart"),
        pytest.param(["--contains", "abc"], id="contains-without-check"),
        pytest.param(["--check", "--repo", "d"], id="repo-without-contains"),
        pytest.param(["--plugin-dir", "d"], id="plugin-dir-without-restart"),
        pytest.param(["--check", "--lock-timeout", "1"], id="lock-timeout-with-check"),
        pytest.param(["--lock-timeout", "-1"], id="lock-timeout-negative"),
        pytest.param(["--unit-watch", "1"], id="unit-watch-without-restart"),
        pytest.param(["--check", "--unit-watch", "1"], id="unit-watch-with-check"),
        pytest.param(["--restart", "--unit-watch", "-1"], id="unit-watch-negative"),
    ],
)
def test_main_when_check_args_invalid(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], argv: list[str]
) -> None:
    """--check と組み合わせられない引数は、終了コード 2 の引数の誤りにする（異常系）。"""
    # 準備
    fetch = _Recorder(None)
    # 実行・検証
    with pytest.raises(SystemExit) as caught:
        ensure_server.main(
            argv,
            environ={},
            stdin=io.StringIO(HOOK_INPUT),
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            fetch=fetch,
            systemctl=_Systemctl(),
            log_file=tmp_path / "server.log",
        )
    assert caught.value.code == 2
    assert fetch.calls == []
    # 知らない引数ではなく、組み合わせの誤りとして止める
    assert "unrecognized arguments" not in capsys.readouterr().err


@contextmanager
def _held_lock(path: Path) -> Generator[int]:
    """別のファイル記述子で起動のロックを持ち、そのファイル記述子を返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield stream.fileno()


def _is_lock_free(path: Path) -> bool:
    """別のファイル記述子で起動のロックを試み、取れるかを返却する（取れたらすぐに解放する）。"""
    with path.open("a", encoding="utf-8") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


# 今のバージョンと、前のバージョンのフォルダ構成の、プラグインのフォルダから起点へのパス
CURRENT_ENTRY = "entrypoints/server.py"
PREVIOUS_ENTRY = "skills/mindmap/scripts/server.py"


def _write_plugin(folder: Path, *entries: str) -> Path:
    """version.ini と起点（省くと今のバージョンの起点）を持つプラグインのフォルダを作り、そのパスを返却する。"""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "version.ini").write_text(f"{CURRENT_VERSION}\n", encoding="utf-8")
    for entry in entries or (CURRENT_ENTRY,):
        (folder / entry).parent.mkdir(parents=True, exist_ok=True)
        (folder / entry).write_text("", encoding="utf-8")
    return folder


def _write_unit_file(
    config_home: Path, *env: str, plugin_dir: Path | None = None, server_root: Path | None = None, entry: str = CURRENT_ENTRY
) -> None:
    """env の Environment= の行（と、PluginDir の記録・server_root の entry を起動する ExecStart）を持つ既存のユニットを書き込む。"""
    exec_start = (
        [] if server_root is None else [f"ExecStart=/v/bin/python {server_root}/{entry}"]
    )
    pinned = [] if plugin_dir is None else ["", "[X-MindStella]", f"PluginDir={plugin_dir}"]
    lines = ["[Service]", "Type=exec", *exec_start, *(f"Environment={row}" for row in env), *pinned, ""]
    path = _unit_path(config_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


@pytest.mark.parametrize(
    ("argv", "expected_code", "stream", "expected_guides"),
    [
        pytest.param(["--hook"], 0, "stdout", 1, id="hook"),
        pytest.param([], 1, "stderr", 0, id="launcher"),
        pytest.param(["--restart"], 1, "stderr", 0, id="restart"),
    ],
)
def test_main_when_lock_timeout(
    tmp_path: Path,
    installed_version: str,
    argv: list[str],
    expected_code: int,
    stream: str,
    expected_guides: int,
) -> None:
    """ロックを取れなければ、ユニットを書かずに再起動の途中であることを示す（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    with _held_lock(tmp_path / ensure_server.LOCK_FILE_NAME):
        code, output = _run_main(
            [*argv, "--lock-timeout", "0"],
            fetch=_Recorder(None),
            systemctl=systemctl,
            log_file=tmp_path / "server.log",
        )
    # 検証
    assert code == expected_code
    assert "再起動の途中" in output[stream]
    assert output[stream].count("/mcp") == expected_guides
    assert not _unit_path(tmp_path / "config").exists()
    assert systemctl.calls == []


def test_main_when_running_after_lock(tmp_path: Path, running_status: dict[str, object]) -> None:
    """ロックを待つ間に待ち受けたら、起動せずに終える（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    code, output = _run_main(
        ["--hook"],
        fetch=_Recorder(None, running_status),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert (code, output["stdout"]) == (0, "")
    assert not _unit_path(tmp_path / "config").exists()
    assert systemctl.calls == []


@pytest.mark.parametrize(
    ("changes", "expected_texts"),
    [
        pytest.param({}, [], id="same"),
        pytest.param({"version": "v0.0.1"}, ["v0.0.1", CURRENT_VERSION, "mindstella server restart"], id="outdated"),
    ],
)
def test_main_when_ready_while_locked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    changes: dict[str, str],
    expected_texts: list[str],
) -> None:
    """ロックを待つ間に mindstella が応答したら、ロックを取らずに終える（正常系）。"""
    # 準備
    systemctl = _Systemctl()
    _patch_report(monkeypatch)
    monkeypatch.setattr("time.sleep", ignoring_args(lambda: None))
    # 実行
    with _held_lock(tmp_path / ensure_server.LOCK_FILE_NAME):
        code, output = _run_main(
            ["--hook", "--lock-timeout", "0"],
            fetch=_Recorder(None, {**running_status, **changes}),
            systemctl=systemctl,
            log_file=tmp_path / "server.log",
        )
    # 検証
    assert code == 0
    assert bool(output["stdout"]) is bool(expected_texts)
    assert all(text in output["stdout"] for text in expected_texts)
    assert systemctl.calls == []
    assert not _unit_path(tmp_path / "config").exists()


def test_main_when_restart_while_locked(tmp_path: Path, running_status: dict[str, object]) -> None:
    """再起動は、ロックを待つ間に mindstella が応答しても待ち続ける（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    # 実行
    with _held_lock(tmp_path / ensure_server.LOCK_FILE_NAME):
        code, output = _run_main(
            ["--restart", "--lock-timeout", "0"],
            fetch=_Recorder(running_status),
            systemctl=systemctl,
            log_file=tmp_path / "server.log",
        )
    # 検証
    assert code == 1
    assert "再起動の途中" in output["stderr"]


@pytest.mark.parametrize(
    ("argv", "expected_code", "stream"),
    [
        pytest.param(["--hook"], 0, "stdout", id="hook"),
        pytest.param(["--restart"], 1, "stderr", id="restart"),
    ],
)
def test_main_when_unit_overwritten(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    installed_version: str,
    argv: list[str],
    expected_code: int,
    stream: str,
) -> None:
    """ユニットが書き換えられ続けたら、成功と示さずに手順を示す（異常系）。"""
    # 準備
    path = _unit_path(tmp_path / "config")
    monkeypatch.setattr(
        ensure_server, "launch_unit", _raising(ensure_server.UnitOverwrittenError(path, 2))
    )
    # 実行
    code, output = _run_main(
        argv, fetch=_Recorder(None), systemctl=_Systemctl(), log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == expected_code
    assert str(path) in output[stream]
    assert "mindstella server restart" in output[stream]
    assert "起動しました" not in output[stream]
    assert "起動し直しました" not in output[stream]


def test_main_when_plugin_dir_invalid(tmp_path: Path, installed_version: str) -> None:
    """プラグインでないフォルダは、ロックを取る前に断る（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    folder = tmp_path / "empty"
    folder.mkdir()
    # 実行
    code, output = _run_main(
        ["--restart", "--plugin-dir", str(folder)],
        fetch=_Recorder(None),
        systemctl=systemctl,
        log_file=tmp_path / "server.log",
    )
    # 検証
    assert code == 1
    assert str(folder) in output["stderr"]
    assert "version.ini" in output["stderr"]
    assert not (tmp_path / ensure_server.LOCK_FILE_NAME).exists()
    assert systemctl.calls == []


def test_main_when_unit_unreadable(tmp_path: Path, installed_version: str) -> None:
    """読み込めないユニットは作り直さない（異常系）。"""
    # 準備
    systemctl = _Systemctl()
    path = _unit_path(tmp_path / "config")
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe")
    # 実行
    code, output = _run_main(
        ["--hook"], fetch=_Recorder(None), systemctl=systemctl, log_file=tmp_path / "server.log"
    )
    # 検証
    assert code == 0
    assert str(path) in output["stdout"]
    assert path.read_bytes() == b"\xff\xfe"
    assert not any(call[0] == "start" for call in systemctl.calls)


def _raise_in_lock(path: Path) -> None:
    """ロックを持つ間に例外を送出する。"""
    with ensure_server.server_lock(path, timeout=0):
        msg = "途中の失敗"
        raise RuntimeError(msg)


def test_server_lock(tmp_path: Path) -> None:
    """取って解放し、次に取れる（正常系）。"""
    # 準備
    path = tmp_path / "state" / "server.lock"
    # 実行・検証
    with pytest.raises(RuntimeError, match="途中の失敗"):
        _raise_in_lock(path)
    with ensure_server.server_lock(path, timeout=0) as locked:
        assert path.read_bytes() == b""
        assert locked is True
    assert path.exists()


def test_server_lock_when_held(tmp_path: Path) -> None:
    """持つ側が解放したら取れる（正常系）。"""
    # 準備
    path = tmp_path / "server.lock"
    fake = _FakeTime()
    with _held_lock(path) as descriptor:

        def sleep(seconds: float) -> None:
            """2 回目に待つときに、持つ側のロックを解放する。"""
            fake.sleep(seconds)
            fcntl.flock(descriptor, [fcntl.LOCK_EX, fcntl.LOCK_UN][len(fake.sleeps) - 1])

        # 実行
        with ensure_server.server_lock(path, timeout=10, clock=fake.clock, sleep=sleep):
            waits = list(fake.sleeps)
    # 検証
    assert waits == [ensure_server.LOCK_POLL_SEC, ensure_server.LOCK_POLL_SEC]


def test_server_lock_when_timeout(tmp_path: Path) -> None:
    """上限を過ぎたら断る（異常系）。"""
    # 準備
    path = tmp_path / "server.lock"
    fake = _FakeTime()
    # 実行・検証
    with (
        _held_lock(path),
        pytest.raises(ensure_server.ServerLockTimeoutError, match="再起動の途中"),
        ensure_server.server_lock(path, timeout=1, clock=fake.clock, sleep=fake.sleep),
    ):
        pass
    assert sum(fake.sleeps) == pytest.approx(1, abs=ensure_server.LOCK_POLL_SEC)


def test_server_lock_when_waiting_stopped(tmp_path: Path) -> None:
    """待つ間に stop_waiting が真になったら、ロックを取らずに戻る（正常系）。"""
    # 準備
    path = tmp_path / "server.lock"
    fake = _FakeTime()
    stop_waiting = _Recorder(*(False, True))
    # 実行
    with (
        _held_lock(path),
        ensure_server.server_lock(
            path, timeout=10, clock=fake.clock, sleep=fake.sleep, stop_waiting=stop_waiting
        ) as locked,
    ):
        lock_free = _is_lock_free(path)
    # 検証
    assert locked is False
    assert len(fake.sleeps) == 1
    assert lock_free is False


def test_server_lock_when_not_openable(tmp_path: Path) -> None:
    """開けないファイルはパスと理由を示す（異常系）。"""
    # 準備
    path = tmp_path / "server.lock"
    path.mkdir()
    # 実行・検証
    with (
        pytest.raises(ensure_server.ServerFileError, match=re.escape(str(path))),
        ensure_server.server_lock(path, timeout=0),
    ):
        pass


@pytest.fixture
def launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, running_status: dict[str, object]
) -> Callable[..., tuple[bool, list[str]]]:
    """依存の確認と待ちを差し替え、落ちている状態から起動する launch_unit を呼ぶ関数を返却する。"""
    monkeypatch.setattr("time.sleep", ignoring_args(lambda: None))

    def _launch(
        *,
        systemctl: _Systemctl | None = None,
        fetch: Callable[[int], dict[str, object] | str | None] | None = None,
        environ: dict[str, str] | None = None,
        restart: bool = False,
        plugin_dir: Path | None = None,
        unit_watch: float = 0,
        deadline: float | None = None,
    ) -> tuple[bool, list[str]]:
        """ポート 8784 と一時フォルダの設定・記録で launch_unit を呼ぶ。"""
        return ensure_server.launch_unit(
            8784,
            environ={"XDG_CONFIG_HOME": str(tmp_path / "config"), **(environ or {})},
            log_file=tmp_path / "server.log",
            fetch=_Recorder(None, running_status) if fetch is None else fetch,
            systemctl=_Systemctl() if systemctl is None else systemctl,
            restart=restart,
            plugin_dir=plugin_dir,
            unit_watch=unit_watch,
            deadline=deadline,
        )

    return _launch


def _patch_report(monkeypatch: pytest.MonkeyPatch) -> _Recorder[dict[str, object]]:
    """依存がそろっている結果を返却し、確認した仮想環境を記録する偽の関数に差し替える。"""
    recorder = _Recorder(GOOD_REPORT)
    _patch_check_env(monkeypatch, recorder)
    return recorder


def _unit_lines(config_home: Path) -> list[str]:
    """ユニットのファイルの行。"""
    return _unit_path(config_home).read_text(encoding="utf-8").splitlines()


def test_launch_unit_when_unit_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]]
) -> None:
    """停止中の起動は、既存のユニットの環境変数を維持し、ポートだけを合わせる（正常系）。"""
    # 準備
    check = _patch_report(monkeypatch)
    _write_unit_file(
        tmp_path / "config",
        "MINDSTELLA_ALLOWED_HOSTS=a.example",
        "MINDSTELLA_PORT=9000",
        "MINDSTELLA_VENV=/v",
    )
    # 実行
    started, _lines = launch(environ={"MINDSTELLA_TRANSCRIBER": "x", "MINDSTELLA_VENV": "/w"})
    # 検証
    assert started is True
    assert [line for line in _unit_lines(tmp_path / "config") if line.startswith("Environment=")] == [
        "Environment=MINDSTELLA_ALLOWED_HOSTS=a.example",
        "Environment=MINDSTELLA_VENV=/v",
        "Environment=MINDSTELLA_PORT=8784",
        f"Environment=MINDSTELLA_LOG_FILE={tmp_path / 'server.log'}",
    ]
    assert [args for args, _kwargs in check.calls] == [(Path("/v"),)]


@pytest.mark.parametrize(
    ("unit_value", "restart", "expected"),
    [
        pytest.param("MINDSTELLA_SERVER_STOP_TIMEOUT=600", False, "TimeoutStopSec=600", id="unit"),
        pytest.param("MINDSTELLA_PORT=8784", False, "TimeoutStopSec=90", id="caller_ignored"),
        pytest.param("MINDSTELLA_PORT=8784", True, "TimeoutStopSec=600", id="restart"),
    ],
)
def test_launch_unit_when_stop_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
    unit_value: str,
    *,
    restart: bool,
    expected: str,
) -> None:
    """停止の上限は、ユニットへ引き継いだ値にする（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    _write_unit_file(tmp_path / "config", unit_value)
    caller = {True: {"MINDSTELLA_SERVER_STOP_TIMEOUT": "600"}, False: {"MINDSTELLA_SERVER_STOP_TIMEOUT": "700"}}
    # 実行
    launch(restart=restart, environ=caller[restart])
    # 検証
    assert expected in _unit_lines(tmp_path / "config")


@pytest.mark.parametrize(
    ("environ", "remaining", "expected"),
    [
        pytest.param({"MINDSTELLA_SERVER_STOP_TIMEOUT": "600"}, None, 900.0, id="extended"),
        pytest.param({"MINDSTELLA_SERVER_STOP_TIMEOUT": "600"}, 100.0, 100.0, id="deadline"),
        pytest.param({}, None, 135.0, id="default"),
    ],
)
def test_launch_unit_when_systemctl_timeout(
    monkeypatch: pytest.MonkeyPatch,
    launch: Callable[..., tuple[bool, list[str]]],
    environ: dict[str, str],
    remaining: float | None,
    expected: float,
) -> None:
    """systemctl の待ちは、引き継いだ停止の上限の 1.5 倍と残り時間の短い方にする（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    systemctl = _Systemctl()
    deadline = None if remaining is None else time.monotonic() + remaining
    # 実行
    launch(restart=True, environ=environ, systemctl=systemctl, deadline=deadline)
    # 検証
    index = systemctl.commands().index(f"restart {ensure_server.UNIT_NAME}")
    assert systemctl.timeouts[index] == pytest.approx(expected, abs=5.0)
    assert systemctl.timeouts[index] <= expected


def test_launch_unit_when_unit_without_venv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]]
) -> None:
    """既存のユニットに仮想環境の行が無ければ、呼び出し元の値ではなく既定のフォルダで確認する（正常系）。"""
    # 準備
    check = _patch_report(monkeypatch)
    _write_unit_file(tmp_path / "config", "MINDSTELLA_PORT=8784")
    # 実行
    launch(environ={"MINDSTELLA_VENV": "/w"})
    # 検証
    assert [args for args, _kwargs in check.calls] == [(check_env.default_venv_dir(),)]


def test_launch_unit_when_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
) -> None:
    """再起動は、呼び出し元の環境変数で作り直し、記録したフォルダを削除する（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    pinned = _write_plugin(tmp_path / "old")
    _write_unit_file(tmp_path / "config", "MINDSTELLA_ALLOWED_HOSTS=a.example", plugin_dir=pinned)
    systemctl = _Systemctl()
    # 実行
    launch(restart=True, fetch=_Recorder(running_status), systemctl=systemctl)
    # 検証
    text = _unit_path(tmp_path / "config").read_text(encoding="utf-8")
    assert ("MINDSTELLA_ALLOWED_HOSTS" in text, "PluginDir" in text) == (False, False)
    assert f"{ensure_server.PLUGIN_ROOT}/entrypoints/server.py" in text
    assert systemctl.commands()[-1] == f"restart {ensure_server.UNIT_NAME}"


@pytest.mark.parametrize(
    "entry", [pytest.param(CURRENT_ENTRY, id="current"), pytest.param(PREVIOUS_ENTRY, id="previous_layout")]
)
def test_launch_unit_when_plugin_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]], entry: str
) -> None:
    """指定したフォルダで起動し、停止中の起動でも維持する（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    pinned = _write_plugin(tmp_path / "old", entry)
    expected = [
        f"ExecStart=/v/bin/python {pinned}/{entry}",
        f"PluginDir={pinned}",
    ]
    # 実行
    launch(restart=True, plugin_dir=pinned)
    after_restart = _unit_lines(tmp_path / "config")
    launch()
    after_start = _unit_lines(tmp_path / "config")
    # 検証
    assert [line for line in after_restart if line.startswith(("ExecStart=", "PluginDir="))] == expected
    assert [line for line in after_start if line.startswith(("ExecStart=", "PluginDir="))] == expected


def test_launch_unit_when_pinned_dir_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]]
) -> None:
    """記録したフォルダが無ければ、このプラグインで起動する（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    gone = tmp_path / "gone"
    _write_unit_file(tmp_path / "config", "MINDSTELLA_PORT=8784", plugin_dir=gone)
    # 実行
    _started, lines = launch()
    # 検証
    text = _unit_path(tmp_path / "config").read_text(encoding="utf-8")
    assert f"{ensure_server.PLUGIN_ROOT}/entrypoints/server.py" in text
    assert "PluginDir" not in text
    assert str(gone) in "\n".join(lines)


@pytest.mark.parametrize("restart", [pytest.param(True, id="restart"), pytest.param(False, id="start")])
def test_launch_unit_when_port_in_use(
    tmp_path: Path, launch: Callable[..., tuple[bool, list[str]]], *, restart: bool
) -> None:
    """別のプロセスがポートを使用していれば書かない（異常系）。"""
    # 実行・検証
    with pytest.raises(ensure_server.PortInUseError, match="8784"):
        launch(restart=restart, fetch=_Recorder(ensure_server.PORT_IN_USE))
    assert not _unit_path(tmp_path / "config").exists()


class _FailingSystemctl(_Systemctl):
    """決めたサブコマンドだけ終了コード 1 を返却する偽の関数。"""

    def __init__(self, failing: str) -> None:
        """失敗させるサブコマンドを受け取る。"""
        super().__init__()
        self._failing = failing

    @override
    def __call__(self, args: list[str], *, timeout: float) -> int:
        """引数を記録し、決めたサブコマンドなら 1 を返却する。"""
        super().__call__(args, timeout=timeout)
        return int(args[0] == self._failing)


@pytest.mark.parametrize(
    "failing", [pytest.param("daemon-reload", id="daemon-reload"), pytest.param("restart", id="restart")]
)
def test_launch_unit_when_systemctl_failed(
    monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]], failing: str
) -> None:
    """ユニットが書き換えられていなければ、systemctl の失敗は、待ち受けを待たずに送出する（異常系）。"""
    # 準備
    _patch_report(monkeypatch)
    fetch = _Recorder(None)
    # 実行・検証
    with pytest.raises(ensure_server.SystemctlError, match=rf"{failing}.*終了コード 1"):
        launch(restart=True, fetch=fetch, systemctl=_FailingSystemctl(failing))
    assert len(fetch.calls) == 1


# ユニットを書き換えた、更新前の起動フックが書き込む内容
OVERWRITTEN_UNIT = "[Service]\nExecStart=/v/bin/python /p/old/skills/mindmap/scripts/server.py\n"


class _OverwritingSystemctl(_Systemctl):
    """決めた回数の起動・再起動で、ユニットを書き換える偽の関数。"""

    def __init__(self, unit: Path, *, times: int = 1, content: str | None = OVERWRITTEN_UNIT, code: int = 0) -> None:
        """書き換えるユニットと回数・内容（None なら削除する）、書き換えた起動が返却する終了コードを受け取る。"""
        super().__init__()
        self._unit = unit
        self._times = times
        self._content = content
        self._code = code
        self.starts = 0

    @override
    def __call__(self, args: list[str], *, timeout: float) -> int:
        """引数を記録し、起動か再起動なら、決めた回数までユニットを書き換える。"""
        code = super().__call__(args, timeout=timeout)
        if args[0] not in ("start", "restart"):
            return code
        self.starts += 1
        # 決めた回数を過ぎた: 書き換えずに起動する
        if self.starts > self._times:
            return code
        if self._content is None:
            self._unit.unlink()
        else:
            self._unit.write_text(self._content, encoding="utf-8")
        return self._code


def _expected_unit(tmp_path: Path) -> str:
    """launch の既定の引数で launch_unit が書き込むユニットの内容。"""
    log_file = tmp_path / "server.log"
    env_lines = [f"Environment=MINDSTELLA_LOG_FILE={log_file}"]
    return ensure_server.unit_text("/v/bin/python", ensure_server.PLUGIN_ROOT, env_lines, log_file, stop_timeout=90.0)


@pytest.mark.parametrize("restart", [pytest.param(True, id="restart"), pytest.param(False, id="start")])
@pytest.mark.parametrize(
    ("ready", "content", "code"),
    [
        pytest.param(True, OVERWRITTEN_UNIT, 0, id="ready"),
        pytest.param(False, OVERWRITTEN_UNIT, 0, id="failed"),
        pytest.param(False, OVERWRITTEN_UNIT, 1, id="command_failed"),
        pytest.param(True, None, 0, id="deleted"),
    ],
)
def test_launch_unit_when_overwritten_while_starting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
    *,
    restart: bool,
    ready: bool,
    content: str | None,
    code: int,
) -> None:
    """起動の途中に書き換えられたら、待ち受けたかによらず書き直して再起動する（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    monkeypatch.setattr(ensure_server, "read_unit_state", lambda: "failed")
    unit = _unit_path(tmp_path / "config")
    systemctl = _OverwritingSystemctl(unit, content=content, code=code)

    def fetch(port: int, **_options: object) -> dict[str, object] | None:
        """書き直した後の再起動（と、ready なら最初の起動）で待ち受ける。"""
        return running_status if systemctl.starts > (0 if ready else 1) else None

    # 実行
    started, lines = launch(restart=restart, fetch=fetch, systemctl=systemctl)
    # 検証
    assert started is True
    assert unit.read_text(encoding="utf-8") == _expected_unit(tmp_path)
    assert systemctl.commands()[3:] == [
        "daemon-reload",
        "reset-failed mindstella.service",
        "restart mindstella.service",
    ]
    assert "[mindstella] 書き換えられたユニットを書き直して、1 回起動し直しました" in lines


def test_launch_unit_when_overwritten_repeatedly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
) -> None:
    """修復の上限を超えたら断る（異常系）。"""
    # 準備
    _patch_report(monkeypatch)
    unit = _unit_path(tmp_path / "config")
    systemctl = _OverwritingSystemctl(unit, times=10)
    # 実行・検証
    with pytest.raises(ensure_server.UnitOverwrittenError, match=re.escape(str(unit))):
        launch(restart=True, fetch=_Recorder(running_status), systemctl=systemctl)
    assert systemctl.commands().count("restart mindstella.service") == 3


def test_launch_unit_when_not_ready(
    monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]]
) -> None:
    """ユニットが書き換えられていなければ、待ち受けなかった理由をそのまま送出する（異常系）。"""
    # 準備
    _patch_report(monkeypatch)
    monkeypatch.setattr(ensure_server, "read_unit_state", lambda: "failed")
    systemctl = _Systemctl()
    # 実行・検証
    with pytest.raises(ensure_server.ServerExitedError, match="failed"):
        launch(fetch=_Recorder(None), systemctl=systemctl)
    assert not any(call[0] == "reset-failed" for call in systemctl.calls)


def _overwrite_on_second_sleep(monkeypatch: pytest.MonkeyPatch, unit: Path) -> list[float]:
    """待つ関数を、2 回目に呼ばれたときにユニットを書き換えるものに差し替え、待った秒の記録を返却する。"""
    sleeps: list[float] = []

    def _sleep(seconds: float) -> None:
        """待たずに記録し、2 回目ならユニットを書き換える。"""
        sleeps.append(seconds)
        if len(sleeps) == 2:
            unit.write_text(OVERWRITTEN_UNIT, encoding="utf-8")

    monkeypatch.setattr("time.sleep", _sleep)
    return sleeps


def test_launch_unit_when_overwritten_after_ready(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
) -> None:
    """待ち受けた後の書き換えは、同じプロセスなら再起動せずに書き直す（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    unit = _unit_path(tmp_path / "config")
    sleeps = _overwrite_on_second_sleep(monkeypatch, unit)
    systemctl = _Systemctl()
    # 実行
    _started, lines = launch(
        restart=True, unit_watch=1.0, fetch=_Recorder({**running_status, "pid": 10}), systemctl=systemctl
    )
    # 検証
    assert unit.read_text(encoding="utf-8") == _expected_unit(tmp_path)
    assert systemctl.commands().count("restart mindstella.service") == 1
    assert systemctl.commands()[-1] == "daemon-reload"
    assert len(sleeps) == 5
    assert "[mindstella] 書き換えられたユニットを書き直しました" in lines


@pytest.mark.parametrize(
    "replaced", [pytest.param({"pid": 11}, id="other_pid"), pytest.param(None, id="not_running")]
)
def test_launch_unit_when_process_replaced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
    replaced: dict[str, object] | None,
) -> None:
    """書き換えられた後にプロセスが替わっていれば、再起動して修復する（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    unit = _unit_path(tmp_path / "config")
    _overwrite_on_second_sleep(monkeypatch, unit)
    systemctl = _Systemctl()
    first = {**running_status, "pid": 10}
    fetch = _Recorder(
        first, first, None if replaced is None else {**running_status, **replaced}, {**running_status, "pid": 12}
    )
    # 実行
    launch(restart=True, unit_watch=1.0, fetch=fetch, systemctl=systemctl)
    # 検証
    assert systemctl.commands().count("restart mindstella.service") == 2
    assert unit.read_text(encoding="utf-8") == _expected_unit(tmp_path)


class _FailingRepairSystemctl(_OverwritingSystemctl):
    """最初の起動でユニットを書き換え、その後の決めたサブコマンドだけ終了コード 1 を返却する偽の関数。"""

    def __init__(self, unit: Path, failing: str) -> None:
        """書き換えるユニットと、失敗させるサブコマンドを受け取る。"""
        super().__init__(unit)
        self._failing = failing

    @override
    def __call__(self, args: list[str], *, timeout: float) -> int:
        """引数を記録し、最初の起動の後の決めたサブコマンドなら 1 を返却する。"""
        repairing = self.starts > 0
        code = super().__call__(args, timeout=timeout)
        return 1 if repairing and args[0] == self._failing else code


@pytest.mark.parametrize(
    ("failing", "expectation", "expected_starts"),
    [
        pytest.param("reset-failed", nullcontext(), 2, id="reset-failed"),
        pytest.param(
            "daemon-reload",
            pytest.raises(ensure_server.SystemctlError, match="daemon-reload"),
            1,
            id="daemon-reload",
        ),
    ],
)
def test_launch_unit_when_repair_command_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    running_status: dict[str, object],
    launch: Callable[..., tuple[bool, list[str]]],
    failing: str,
    expectation: AbstractContextManager[object],
    expected_starts: int,
) -> None:
    """修復の reset-failed の失敗は無視し、daemon-reload の失敗は送出する（異常系）。"""
    # 準備
    _patch_report(monkeypatch)
    systemctl = _FailingRepairSystemctl(_unit_path(tmp_path / "config"), failing)
    # 実行・検証
    with expectation:
        launch(restart=True, fetch=_Recorder(running_status), systemctl=systemctl)
    assert systemctl.starts == expected_starts


def test_launch_unit_when_start_not_watched(
    monkeypatch: pytest.MonkeyPatch, launch: Callable[..., tuple[bool, list[str]]]
) -> None:
    """再起動でない起動は、1 回のみ確認して終える（正常系）。"""
    # 準備
    _patch_report(monkeypatch)
    sleeps: list[float] = []
    monkeypatch.setattr("time.sleep", sleeps.append)
    # 実行
    started, _lines = launch(restart=False, unit_watch=1.0)
    # 検証
    assert started is True
    assert sleeps == []


def test_write_unit_when_not_writable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """記載できなければ、前のユニットを残して送出する（異常系）。"""
    # 準備
    environ = {"XDG_CONFIG_HOME": str(tmp_path)}
    ensure_server.write_unit("前のユニット\n", environ)

    def _replace(src: str, dst: str) -> None:
        """置き換えに失敗させる。"""
        msg = "書き込めません"
        raise PermissionError(msg)

    monkeypatch.setattr(ensure_server.os, "replace", _replace)
    # 実行・検証
    with pytest.raises(ensure_server.ServerFileError, match=re.escape(str(_unit_path(tmp_path)))):
        ensure_server.write_unit("新規のユニット\n", environ)
    assert _unit_path(tmp_path).read_text(encoding="utf-8") == "前のユニット\n"


@pytest.mark.parametrize(
    "folder_name", [pytest.param("plug in", id="with_space"), pytest.param("plugin", id="without_space")]
)
def test_read_unit(tmp_path: Path, folder_name: str) -> None:
    """unit_text が書いた値を読み戻す（正常系）。"""
    # 準備
    environ = {
        "XDG_CONFIG_HOME": str(tmp_path),
        "MINDSTELLA_PREVIEW_START_HOOK": 'my "gate" 100% \\ add',
        "MINDSTELLA_VENV": "/a b",
    }
    log_file = tmp_path / "server.log"
    env_lines = ensure_server.caller_env_lines(environ, log_file)
    plugin_root = tmp_path / folder_name
    text = ensure_server.unit_text("/v/bin/python", plugin_root, env_lines, log_file, pinned=True, stop_timeout=90.0)
    ensure_server.write_unit(text, environ)
    # 実行
    result = ensure_server.read_unit(environ)
    # 検証
    assert result is not None
    assert list(result.env_lines) == env_lines
    assert result.env == {
        "MINDSTELLA_PREVIEW_START_HOOK": 'my "gate" 100% \\ add',
        "MINDSTELLA_VENV": "/a b",
        "MINDSTELLA_LOG_FILE": str(log_file),
    }
    assert result.plugin_dir == plugin_root
    assert result.server_root == plugin_root


@pytest.mark.parametrize(
    "entry", [pytest.param(CURRENT_ENTRY, id="current"), pytest.param(PREVIOUS_ENTRY, id="previous_layout")]
)
def test_read_unit_when_entry(tmp_path: Path, entry: str) -> None:
    """どちらのバージョンの起点の ExecStart からも、プラグインのフォルダを取得する（正常系）。"""
    # 準備
    _write_unit_file(tmp_path, server_root=Path("/p/mindstella/0fd2"), entry=entry)
    # 実行
    result = ensure_server.read_unit({"XDG_CONFIG_HOME": str(tmp_path)})
    # 検証
    assert result is not None
    assert result.server_root == Path("/p/mindstella/0fd2")


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        pytest.param([CURRENT_ENTRY], CURRENT_ENTRY, id="current"),
        pytest.param([PREVIOUS_ENTRY], PREVIOUS_ENTRY, id="previous_layout"),
        pytest.param([PREVIOUS_ENTRY, CURRENT_ENTRY], CURRENT_ENTRY, id="both"),
    ],
)
def test_find_server_entry(tmp_path: Path, entries: list[str], expected: str) -> None:
    """プラグインのフォルダにある起点を、今のバージョンの起点から順に探す（正常系）。"""
    # 準備
    folder = _write_plugin(tmp_path / "plugin", *entries)
    # 実行
    result = ensure_server.find_server_entry(folder)
    # 検証
    assert result == Path(expected)


def test_find_server_entry_when_missing(tmp_path: Path) -> None:
    """どちらの起点も無ければ None（正常系）。"""
    # 実行
    result = ensure_server.find_server_entry(tmp_path)
    # 検証
    assert result is None


def test_missing_plugin_files_when_previous_layout(tmp_path: Path) -> None:
    """前のバージョンのフォルダ構成のプラグインでは、無いファイルが無い（正常系）。"""
    # 準備
    folder = _write_plugin(tmp_path / "plugin", PREVIOUS_ENTRY)
    # 実行
    result = ensure_server.missing_plugin_files(folder)
    # 検証
    assert result == []


def test_missing_plugin_files_when_empty(tmp_path: Path) -> None:
    """どちらの起点も無ければ、今のバージョンの起点を無いファイルとして返却する（正常系）。"""
    # 実行
    result = ensure_server.missing_plugin_files(tmp_path)
    # 検証
    assert result == ["version.ini", "entrypoints/server.py"]


@pytest.mark.parametrize(
    "rows",
    [
        pytest.param([], id="no_exec_start"),
        pytest.param(["ExecStart=/usr/bin/python3 /tmp/other.py"], id="other_script"),
    ],
)
def test_read_unit_when_exec_start_unknown(tmp_path: Path, rows: list[str]) -> None:
    """ExecStart からプラグインのフォルダを取得できなければ None（正常系）。"""
    # 準備
    path = _unit_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text("\n".join(["[Service]", *rows, ""]), encoding="utf-8")
    # 実行
    result = ensure_server.read_unit({"XDG_CONFIG_HOME": str(tmp_path)})
    # 検証
    assert result is not None
    assert result.server_root is None


def test_read_unit_when_missing(tmp_path: Path) -> None:
    """ファイルが無ければ None（正常系）。"""
    # 実行
    result = ensure_server.read_unit({"XDG_CONFIG_HOME": str(tmp_path)})
    # 検証
    assert result is None


def test_read_unit_when_invalid(tmp_path: Path) -> None:
    """読み込めなければ断る（異常系）。"""
    # 準備
    path = _unit_path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe")
    # 実行・検証
    with pytest.raises(ensure_server.ServerFileError, match=re.escape(str(path))):
        ensure_server.read_unit({"XDG_CONFIG_HOME": str(tmp_path)})


def test_caller_env_lines() -> None:
    """引き継ぐ名前だけを行にする（正常系）。"""
    # 準備
    environ = {
        "PROJECT_INDEX_PORT": "8786",
        "MINDSTELLA_PORT": "9000",
        "HOME": "/h",
        "MINDSTELLA_LOG_FILE": "/other",
        "MINDSTELLA_TRANSCRIBER": "",
    }
    # 実行
    result = ensure_server.caller_env_lines(environ, Path("/l/server.log"))
    # 検証
    assert result == [
        "Environment=MINDSTELLA_PORT=9000",
        "Environment=PROJECT_INDEX_PORT=8786",
        "Environment=MINDSTELLA_LOG_FILE=/l/server.log",
    ]


def _settings(*rows: tuple[str, str]) -> ensure_server.UnitSettings:
    """名前と値の並びから、行と対応を持つ既存のユニットの設定を作る。"""
    lines = tuple(f"Environment={ensure_server._unit_quote(f'{name}={value}')}" for name, value in rows)
    return ensure_server.UnitSettings(env_lines=lines, env=dict(rows), plugin_dir=None)


@pytest.mark.parametrize(
    "port_rows",
    [pytest.param([("MINDSTELLA_PORT", "9000")], id="with_port"), pytest.param([], id="without_port")],
)
def test_inherited_env_lines(port_rows: list[tuple[str, str]]) -> None:
    """ポートと記録のファイル以外の行を変えない（正常系）。"""
    # 準備
    unit = _settings(
        ("PATH", "/a b"), *port_rows, ("MINDSTELLA_LOG_FILE", "/old"), ("MINDSTELLA_VENV", "/v")
    )
    # 実行
    result = ensure_server.inherited_env_lines(unit, 8784, Path("/l/server.log"))
    # 検証
    assert result == [
        'Environment="PATH=/a b"',
        "Environment=MINDSTELLA_VENV=/v",
        "Environment=MINDSTELLA_PORT=8784",
        "Environment=MINDSTELLA_LOG_FILE=/l/server.log",
    ]


def test_restart_environ() -> None:
    """ユニットの値に置き換え、ユニットに記載しない名前は残す（正常系）。"""
    # 準備
    unit = _settings(
        ("MINDSTELLA_ALLOWED_HOSTS", "a.example"), ("PATH", "/u"), ("MINDSTELLA_LOG_FILE", "/l")
    )
    environ = {"MINDSTELLA_TRANSCRIBER": "x", "PATH": "/e", "XDG_CONFIG_HOME": "/c"}
    # 実行
    result = ensure_server.restart_environ(unit, environ)
    # 検証
    assert result == {"MINDSTELLA_ALLOWED_HOSTS": "a.example", "PATH": "/u", "XDG_CONFIG_HOME": "/c"}


def _write_folder(folder: Path, files: list[str] | None) -> Path:
    """空のファイルを持つフォルダを作り（files が None なら作らない）、そのパスを返却する。"""
    if files is not None:
        folder.mkdir()
        for name in files:
            (folder / name).write_text("", encoding="utf-8")
    return folder


def test_require_plugin_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """相対パスを絶対パスにする（正常系）。"""
    # 準備
    _write_plugin(tmp_path / "old")
    monkeypatch.chdir(tmp_path)
    # 実行
    result = ensure_server.require_plugin_dir("old")
    # 検証
    assert result == tmp_path / "old"


@pytest.mark.parametrize(
    ("files", "expected_words"),
    [
        pytest.param(None, ["version.ini", "server.py"], id="missing_folder"),
        pytest.param([], ["version.ini", "server.py"], id="empty_folder"),
        pytest.param(["version.ini"], ["server.py"], id="without_server"),
    ],
)
def test_require_plugin_dir_when_invalid(
    tmp_path: Path, files: list[str] | None, expected_words: list[str]
) -> None:
    """無いファイルを示す（異常系）。"""
    # 準備
    folder = _write_folder(tmp_path / "old", files)
    # 実行・検証
    with pytest.raises(ensure_server.PluginFolderInvalidError) as caught:
        ensure_server.require_plugin_dir(str(folder))
    assert all(word in str(caught.value) for word in [str(folder), *expected_words])


@pytest.mark.parametrize(
    ("running_root", "pinned_root", "expected_lines", "expected_pinned"),
    [
        pytest.param(None, None, 0, False, id="same"),
        pytest.param("/p/0fd2", None, 3, False, id="outdated"),
        pytest.param("/p/0fd2", "/p/0fd2", 4, True, id="pinned"),
        pytest.param("/p/0fd2", "/p/other", 3, False, id="pinned_elsewhere"),
    ],
)
def test_outdated_lines(
    tmp_path: Path,
    running_status: dict[str, object],
    running_root: str | None,
    pinned_root: str | None,
    expected_lines: int,
    *,
    expected_pinned: bool,
) -> None:
    """指定したフォルダで動いているときだけ、そのことを添える（正常系）。"""
    # 準備
    status = running_status if running_root is None else {**running_status, "plugin_root": running_root}
    _write_unit_file(tmp_path, plugin_dir=None if pinned_root is None else Path(pinned_root))
    # 実行
    lines = ensure_server.outdated_lines(
        status, ensure_server.PLUGIN_ROOT, {"XDG_CONFIG_HOME": str(tmp_path)}
    )
    # 検証
    assert len(lines) == expected_lines
    assert any("フォルダを指定して" in line for line in lines) is expected_pinned
    assert all("mindstella server restart" in line for line in lines[-1:])


@pytest.mark.parametrize(
    ("server_root", "has_unit", "expected_texts"),
    [
        pytest.param(None, False, [], id="no_unit"),
        pytest.param(Path("/other") / PLUGIN_TAIL, True, [], id="other_profile"),
        pytest.param(Path("/p/0fd2"), True, [PLUGIN_TAIL, "0fd2", "mindstella server restart"], id="mismatched"),
        pytest.param(None, True, [PLUGIN_TAIL, "不明"], id="no_exec_start"),
    ],
)
def test_unit_mismatch_lines(
    tmp_path: Path,
    running_status: dict[str, object],
    server_root: Path | None,
    *,
    has_unit: bool,
    expected_texts: list[str],
) -> None:
    """末尾の名前が違う場合のみ行を返却する（正常系）。"""
    # 準備
    _write_unit_file(tmp_path / ("config" if has_unit else "unused"), server_root=server_root)
    # 実行
    lines = ensure_server.unit_mismatch_lines(running_status, {"XDG_CONFIG_HOME": str(tmp_path / "config")})
    # 検証
    text = "\n".join(lines)
    assert bool(lines) is bool(expected_texts)
    assert all(expected in text for expected in expected_texts)
