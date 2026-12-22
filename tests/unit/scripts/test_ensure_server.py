"""ensure_server.py（常駐サーバーの起動の確認：状態を読み込む・ユニットを書き込んで起動する・待ち受けるまで待つ）の単体テスト。"""

from __future__ import annotations

import ast
import io
import json
import subprocess
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import check_env
import ensure_server
import pytest
from fakes import ignoring_args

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
    """呼ばれると error を送信する関数を作る。"""

    def _raise(*args: object, **kwargs: object) -> dict[str, object]:
        """何もせずに決めた例外を送信する。"""
        raise error

    return _raise


class _Systemctl:
    """systemctl --user の引数を記録し、show-environment だけ決めた終了コードを返却する偽の関数。"""

    def __init__(self, show_environment: int = 0) -> None:
        """show-environment の終了コードを受け取る。"""
        self.calls: list[list[str]] = []
        self._show_environment = show_environment

    def __call__(self, args: list[str]) -> int:
        """引数を記録し、終了コードを返却する。"""
        self.calls.append(list(args))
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
    """落ちていればユニットを書き込んで起動し、つなぎ修正する案内を出す（正常系）。"""
    # 準備
    fetch = _Recorder(None, running_status)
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
        f"ExecStart=/v/bin/python {ensure_server.PLUGIN_ROOT}/skills/mindmap/scripts/server.py"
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


def test_main_when_old_syntax(scripts_dir: Path) -> None:
    """Python 3.8 の構文で読み込め、型注釈を実行時に評価しない（正常系）。"""
    # 準備
    source = (scripts_dir / "ensure_server.py").read_text(encoding="utf-8")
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


def test_unit_text(tmp_path: Path) -> None:
    """ExecStart・引き渡す環境変数・記録の出力先を持つユニットを返却する（正常系）。"""
    # 準備
    log_file = tmp_path / "server.log"
    plugin_root = tmp_path / "plugin"
    # 実行
    text = ensure_server.unit_text(
        "/v/bin/python",
        plugin_root,
        {
            "MINDSTELLA_PORT": "9000",
            "PROJECT_INDEX_PORT": "8786",
            "PATH": "/h/.local/bin:/usr/bin",
            "HOME": "/h",
            "MINDSTELLA_LOG_FILE": "/other",
        },
        log_file,
    )
    # 検証
    lines = text.splitlines()
    assert f"ExecStart=/v/bin/python {plugin_root}/skills/mindmap/scripts/server.py" in lines
    assert "Environment=MINDSTELLA_PORT=9000" in lines
    assert "Environment=PROJECT_INDEX_PORT=8786" in lines
    assert "Environment=PATH=/h/.local/bin:/usr/bin" in lines
    assert not any("HOME=" in line for line in lines)
    assert [line for line in lines if "MINDSTELLA_LOG_FILE" in line] == [f"Environment=MINDSTELLA_LOG_FILE={log_file}"]
    assert f"StandardOutput=truncate:{tmp_path / 'server-start.log'}" in lines
    assert "StandardError=inherit" in lines
    assert "Type=exec" in lines
    assert "Restart=on-failure" in lines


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
    assert sum(fake.sleeps) <= ensure_server.START_TIMEOUT_SEC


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
def test_is_contained(tmp_path: Path, returncode: int, expected: bool) -> None:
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
        environ={},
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
