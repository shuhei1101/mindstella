"""常駐サーバーの起動の確認（SessionStart のフックと起動スクリプトが呼ぶ ensure_server.py）の結合テスト。"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from json_values import as_int
from launch_fixtures import PLUGIN_DIR, ServeFakeStatus, copy_plugin, process_env
from session_fixtures import FakeSystemctl, wait_until
from workspace_fixtures import PORT_ENV, free_port, is_listening, plugin_version, read_server_status

if TYPE_CHECKING:
    from .fixture_types import MakeVenv

# システムの python3 で起動の確認を呼ぶ関数（フックの入力・引数・ポートを受け、終了したプロセスを返却する）
type RunEnsure = Callable[..., subprocess.CompletedProcess[str]]

# 常駐サーバーの起動の確認のスクリプト
ENSURE_SCRIPT = PLUGIN_DIR / "entrypoints" / "ensure_server.py"

# 起動の確認 1 回を待つ上限秒数
COMMAND_TIMEOUT_SEC = 600

# 旧バージョンの常駐サーバーの代わりが返却する状態
OUTDATED_STATUS = {"name": "mindstella", "version": "0.0.1"}

# 起動の確認が呼び出しの間に、mindstella の常駐サーバーかを確認する状態の名前
SERVER_NAME = "mindstella"


# 呼び出し元の環境から除外する、ユニットの配置先・状態のフォルダ・mindstella の設定の環境変数
ISOLATED_PREFIXES = ("XDG_", "MINDSTELLA_", "PROJECT_INDEX_PORT")

# 起動スクリプトの再起動の手順（判定の不合格の出力に含まれる）
RESTART_COMMAND = "mindstella server restart"

# 判定に合格したときの行の一部
CHECK_PASSED = "常駐サーバーはインストールしたプラグインと同じコード"

# 待ち受けた後の再確認を続けない再起動の引数
RESTART_ONCE = ("--restart", "--unit-watch", "0")

# 判定する commit の代わりに、commit でない名前のプラグインのフォルダ
NOT_COMMIT_NAME = "0.12.1"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    """テストの一時フォルダのホーム（ユニットのファイルは `.config/systemd/user/` に書き込まれる）。"""
    folder = tmp_path / "home"
    folder.mkdir()
    return folder


@pytest.fixture
def run_ensure(home: Path, resident_port: int, fake_systemctl: FakeSystemctl) -> RunEnsure:
    """システムの python3 で起動の確認を呼ぶ関数を返却する。`PATH` は systemctl の Mock のフォルダだけにする。"""
    system_python = shutil.which("python3", path="/usr/bin:/bin")
    assert system_python is not None

    def _run(
        venv: Path,
        *,
        hook: bool = True,
        stdin: str | None = None,
        args: tuple[str, ...] = (),
        port: int | None = None,
        script: Path = ENSURE_SCRIPT,
        path: str | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """フックの入力（hook のときだけ）を標準入力に引き渡して起動の確認を呼び、終わるまで待つ。"""
        env = {
            key: value for key, value in os.environ.items() if not key.startswith(ISOLATED_PREFIXES)
        }
        env.update(
            {
                "HOME": str(home),
                "PATH": str(fake_systemctl.bin_dir) if path is None else path,
                "PYTHONUTF8": "1",
                PORT_ENV: str(resident_port if port is None else port),
                "MINDSTELLA_VENV": str(venv),
                **(extra_env or {}),
            }
        )
        return subprocess.run(
            [system_python, str(script), *(["--hook"] if hook else []), *args],
            input=stdin,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=COMMAND_TIMEOUT_SEC,
            check=False,
        )

    return _run


def _hook_input(cwd: Path) -> str:
    """SessionStart のフックの入力の JSON を返却する。"""
    return json.dumps({"hook_event_name": "SessionStart", "cwd": str(cwd), "source": "startup"})


def _server_pids(port: int) -> list[int]:
    """そのポートで待ち受けている mindstella の常駐サーバーの PID を返却する（無ければ空）。"""
    status = read_server_status(port)
    return [] if status is None else [int(as_int(status["pid"]))]


def _changes(fake_systemctl: FakeSystemctl) -> list[list[str]]:
    """systemctl の Mock が受けた引数のうち、状態を読み込むだけの is-active を除いたもの。"""
    return [call for call in fake_systemctl.calls() if call[:1] != ["is-active"]]


def _check_path(fake_systemctl: FakeSystemctl) -> str:
    """判定で git を呼べるように、systemctl の Mock のフォルダの後ろに git のフォルダを並べた `PATH`。"""
    git = shutil.which("git")
    assert git is not None
    return f"{fake_systemctl.bin_dir}:{Path(git).parent}"


def _make_commits(folder: Path) -> tuple[str, str]:
    """一時のリポジトリに commit A と、その後の commit B を作り、2 つの SHA を返却する。"""
    folder.mkdir()
    git = ["git", "-C", str(folder), "-c", "user.name=test", "-c", "user.email=test@example.test"]
    subprocess.run([*git, "init", "--quiet"], check=True)
    shas: list[str] = []
    for message in ("A", "B"):
        subprocess.run([*git, "commit", "--quiet", "--allow-empty", "-m", message], check=True)
        head = subprocess.run(
            [*git, "rev-parse", "HEAD"], check=True, capture_output=True, text=True
        )
        shas.append(head.stdout.strip())
    return shas[0], shas[1]


def _plugin_named(tmp_path: Path, name: str) -> Path:
    """末尾のフォルダ名が name のプラグインのフォルダを複製し、その起動の確認のスクリプトを返却する。"""
    plugin = copy_plugin(tmp_path / "plugins" / name)
    return plugin / "entrypoints" / "ensure_server.py"


def _running_status(folder_name: str) -> dict[str, str]:
    """末尾のフォルダ名が folder_name のプラグインで、同じバージョンの常駐サーバーが返却する状態。"""
    return {
        "name": SERVER_NAME,
        "version": plugin_version(),
        "plugin_root": f"/other/plugins/cache/mindstella/{folder_name}",
    }


def _unit(home: Path) -> Path:
    """ユニットのファイルのパス。"""
    return home / ".config" / "systemd" / "user" / "mindstella.service"


def _exec_start(home: Path) -> str:
    """ユニットのファイルの ExecStart の値。"""
    for line in _unit(home).read_text(encoding="utf-8").splitlines():
        if line.startswith("ExecStart="):
            return line.removeprefix("ExecStart=")
    msg = "ExecStart が無い"
    raise AssertionError(msg)


def test_normal(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """常駐サーバーが落ちていればユニットを書き込んで起動し、待ち受けを確認して、再接続する案内を出す（正常系）。"""
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert completed.returncode == 0, completed.stdout + completed.stderr
    status = read_server_status(resident_port)
    assert status is not None
    assert status["name"] == SERVER_NAME
    assert f"[mindstella] 常駐サーバーを起動しました（ポート {resident_port}）" in completed.stdout
    assert "/mcp で mindstella につなぎ直してください" in completed.stdout
    assert os.path.exists(f"/proc/{status['pid']}")
    assert (
        _exec_start(home)
        == f"{ready_venv}/bin/python {PLUGIN_DIR}/entrypoints/server.py"
    )
    assert _changes(fake_systemctl) == [
        ["show-environment"],
        ["daemon-reload"],
        ["start", "mindstella.service"],
    ]


def test_normal_when_running(
    tmp_path: Path, ready_venv: Path, resident_port: int, run_ensure: RunEnsure
) -> None:
    """同じバージョンの常駐サーバーが待ち受けていれば、起動せずに何も出さない（正常系）。"""
    # 準備
    first = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    assert first.returncode == 0, first.stdout + first.stderr
    before = _server_pids(resident_port)
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert (completed.returncode, completed.stdout) == (0, "")
    assert _server_pids(resident_port) == before


def test_normal_when_outdated(
    tmp_path: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """旧コードの常駐サーバーが待ち受けていれば、再起動せずに違いと手順を示す（正常系）。"""
    # 準備
    serve_fake_status(resident_port, 200, OUTDATED_STATUS)
    other_port = free_port()
    other_root = f"/other/plugins/cache/mindstella/{PLUGIN_DIR.name}-old"
    serve_fake_status(
        other_port,
        200,
        {"name": SERVER_NAME, "version": plugin_version(), "plugin_root": other_root},
    )
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    other = run_ensure(ready_venv, stdin=_hook_input(tmp_path), port=other_port)
    # 検証
    assert completed.returncode == 0
    assert "0.0.1" in completed.stdout
    assert plugin_version() in completed.stdout
    assert "mindstella server restart" in completed.stdout
    assert read_server_status(resident_port) == OUTDATED_STATUS
    assert other.returncode == 0
    assert f"{PLUGIN_DIR.name}-old" in other.stdout
    assert PLUGIN_DIR.name in other.stdout
    assert "mindstella server restart" in other.stdout
    assert fake_systemctl.calls() == []


def test_normal_when_called_by_launcher(
    ready_venv: Path, resident_port: int, run_ensure: RunEnsure
) -> None:
    """`--hook` を付けずに呼ぶと、標準入力を読み込まず、起動したことを標準エラーに出す（正常系）。"""
    # 実行
    completed = run_ensure(ready_venv, hook=False)
    # 検証
    assert (completed.returncode, completed.stdout) == (0, ""), completed.stderr
    assert f"[mindstella] 常駐サーバーを起動しました（ポート {resident_port}）" in completed.stderr


def test_normal_when_restarted(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--restart では、このスクリプトのプラグインのフォルダでユニットを書き直して再起動する（正常系）。"""
    # 準備
    old_plugin = copy_plugin(tmp_path / "old-plugin")
    old_script = old_plugin / "entrypoints" / "ensure_server.py"
    first = run_ensure(ready_venv, hook=False, script=old_script)
    assert first.returncode == 0, first.stderr
    assert str(old_plugin) in _exec_start(home)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=RESTART_ONCE)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert (
        _exec_start(home)
        == f"{ready_venv}/bin/python {PLUGIN_DIR}/entrypoints/server.py"
    )
    assert _changes(fake_systemctl)[-2:] == [["daemon-reload"], ["restart", "mindstella.service"]]
    status = read_server_status(resident_port)
    assert status is not None
    assert status["plugin_root"] == str(PLUGIN_DIR)


def test_error_when_port_in_use(
    tmp_path: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """ポートを mindstella でないプロセスが使用していれば、起動せずに使用されているポートを示す（異常系）。"""
    # 準備
    serve_fake_status(resident_port, 404, None)
    guide = (
        f"[mindstella] エラー: ポート {resident_port} は mindstella でないプロセスが使っています"
    )
    # 実行
    hooked = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    launched = run_ensure(ready_venv, hook=False)
    # 検証
    assert hooked.returncode == 0
    assert guide in hooked.stdout
    assert "環境変数 MINDSTELLA_PORT で別のポートを渡してください" in hooked.stdout
    assert is_listening(resident_port) is True
    assert launched.returncode == 1
    assert guide in launched.stderr
    assert not any(call[:1] == ["start"] for call in fake_systemctl.calls())


def test_error_when_dependency_missing(
    tmp_path: Path, make_venv: MakeVenv, resident_port: int, run_ensure: RunEnsure
) -> None:
    """仮想環境に依存がそろっていなければ、起動せずにそろえるコマンドを示す（異常系）。"""
    # 準備
    bare_venv = make_venv("bare-venv", with_libraries=False)
    # 実行
    completed = run_ensure(bare_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert completed.returncode == 0
    packages = ("PyYAML", "jsonschema", "mcp", "sse-starlette", "Jinja2")
    assert [package in completed.stdout for package in packages] == [True] * 5
    assert "-m pip install" in completed.stdout
    assert is_listening(resident_port) is False


def test_error_when_systemd_unavailable(
    tmp_path: Path, home: Path, ready_venv: Path, resident_port: int, run_ensure: RunEnsure
) -> None:
    """systemd --user が使用できなければ、ユニットを書き込まずに起動せず、要ることを示す（異常系）。"""
    # 準備
    empty = tmp_path / "empty-bin"
    empty.mkdir()
    # 実行
    hooked = run_ensure(ready_venv, stdin=_hook_input(tmp_path), path=str(empty))
    launched = run_ensure(ready_venv, hook=False, path=str(empty))
    # 検証
    assert hooked.returncode == 0
    assert "systemd --user" in hooked.stdout
    assert launched.returncode == 1
    assert "systemd --user" in launched.stderr
    assert not _unit(home).exists()
    assert is_listening(resident_port) is False


def test_normal_when_checked(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--check は、同じコードの常駐サーバーが待ち受けていれば、起動せずに合格を出して終了コード 0 で終わる（正常系）。"""
    # 準備
    repo = tmp_path / "repo"
    commit_a, commit_b = _make_commits(repo)
    script = _plugin_named(tmp_path, commit_b)
    status = _running_status(commit_b)
    serve_fake_status(resident_port, 200, status)
    # 実行
    completed = run_ensure(
        ready_venv,
        hook=False,
        args=("--check", "--contains", commit_a, "--repo", str(repo)),
        script=script,
        path=_check_path(fake_systemctl),
    )
    # 検証
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert CHECK_PASSED in completed.stdout
    assert fake_systemctl.calls() == []
    assert not _unit(home).exists()
    assert read_server_status(resident_port) == status


def test_error_when_checked_not_running(
    ready_venv: Path, resident_port: int, run_ensure: RunEnsure, fake_systemctl: FakeSystemctl
) -> None:
    """--check は、待ち受けているプロセスが無ければ起動せずに終了コード 1 で終わる（異常系）。"""
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=("--check",))
    # 検証
    assert completed.returncode == 1
    assert f"ポート {resident_port} で常駐サーバーが待ち受けていません" in completed.stdout
    assert RESTART_COMMAND in completed.stdout
    assert fake_systemctl.calls() == []
    assert is_listening(resident_port) is False


def test_error_when_checked_port_in_use(
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--check は、ポートを mindstella でないプロセスが使っていれば終了コード 1 で終わる（異常系）。"""
    # 準備
    serve_fake_status(resident_port, 404, None)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=("--check",))
    # 検証
    assert completed.returncode == 1
    assert f"ポート {resident_port} は mindstella でないプロセスが使っています" in completed.stdout
    assert "環境変数 MINDSTELLA_PORT で別のポートを渡してください" in completed.stdout
    assert fake_systemctl.calls() == []
    assert is_listening(resident_port) is True


def test_error_when_checked_outdated(
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--check は、待ち受けている常駐サーバーのフォルダが違えば、再起動せずに違いと手順を出して終了コード 1 で終わる（異常系）。"""
    # 準備
    status = _running_status(f"{PLUGIN_DIR.name}-old")
    serve_fake_status(resident_port, 200, status)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=("--check",))
    # 検証
    assert completed.returncode == 1
    assert (
        f"動いている {PLUGIN_DIR.name}-old / インストールした {PLUGIN_DIR.name}" in completed.stdout
    )
    assert RESTART_COMMAND in completed.stdout
    assert fake_systemctl.calls() == []
    assert read_server_status(resident_port) == status


def test_error_when_checked_commit_not_contained(
    tmp_path: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--check --contains は、動いているコードの commit が指定した commit を含まなければ終了コード 1 で終わる（異常系）。"""
    # 準備
    repo = tmp_path / "repo"
    commit_a, commit_b = _make_commits(repo)
    script = _plugin_named(tmp_path, commit_a)
    serve_fake_status(resident_port, 200, _running_status(commit_a))
    # 実行
    completed = run_ensure(
        ready_venv,
        hook=False,
        args=("--check", "--contains", commit_b, "--repo", str(repo)),
        script=script,
        path=_check_path(fake_systemctl),
    )
    # 検証
    assert completed.returncode == 1
    assert f"常駐サーバーのコード {commit_a} は {commit_b} を含みません" in completed.stdout
    assert RESTART_COMMAND in completed.stdout
    assert fake_systemctl.calls() == []


def test_error_when_checked_commit_unresolved(
    tmp_path: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """--check --contains は、動いているコードの commit をリポジトリで解決できなければ終了コード 1 で終わる（異常系）。"""
    # 準備
    repo = tmp_path / "repo"
    commit_a, _ = _make_commits(repo)
    script = _plugin_named(tmp_path, NOT_COMMIT_NAME)
    serve_fake_status(resident_port, 200, _running_status(NOT_COMMIT_NAME))
    # 実行
    completed = run_ensure(
        ready_venv,
        hook=False,
        args=("--check", "--contains", commit_a, "--repo", str(repo)),
        script=script,
        path=_check_path(fake_systemctl),
    )
    # 検証
    assert completed.returncode == 1
    assert (
        f"{commit_a} を含むかを判定できません（動いているコード {NOT_COMMIT_NAME}）"
        in completed.stdout
    )
    assert "fatal:" in completed.stdout
    assert "git fetch" in completed.stdout


# 常駐サーバーのログの上限（1 ファイルと、今のファイルと古い世代 3 つの合計）のバイト数と、用意するログの 1 行のバイト数
LOG_MAX_BYTES = 5_242_880
LOG_TOTAL_BYTES = 20_971_520
LOG_LINE_BYTES = 64

# 常駐サーバーのログの起動と停止の行の一部と、残さないロガーの行の頭
STARTED_LINE = "常駐サーバーが待ち受けを始めた"
STOPPED_LINE = "常駐サーバーを終えた"
QUIET_LINE_HEADS = ("INFO:uvicorn.access:", "INFO:httpx2:")

# mcp の読み込みだけを失敗させる起動時のモジュール（依存の確認はパッケージの情報だけを参照するため通る）
BLOCK_MCP = """\
import sys


class _BlockMcp:
    def find_spec(self, name, path=None, target=None):
        if name == "mcp":
            raise ModuleNotFoundError("No module named 'mcp'", name="mcp")
        return None


sys.meta_path.insert(0, _BlockMcp())
"""

# ユニットが起動した最初の常駐サーバーだけで、待ち受けた後に文言「確認用の例外」の例外をスレッドから送出する起動時のモジュール
RAISE_IN_THREAD = """\
import os
import socket
import threading
import time
from pathlib import Path

_marker = Path(__file__).with_name("raised")


def _raise_after_listening():
    port = int(os.environ["MINDSTELLA_PORT"])
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            break
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("確認用の例外")


if os.environ.get("MINDSTELLA_LOG_FILE") and not _marker.exists():
    _marker.touch()
    threading.Thread(target=_raise_after_listening, name="test-raise", daemon=True).start()
"""


# 仮想環境の Python が起動時に読み込むモジュールの名前
STARTUP_MODULE = "mindstella_test_startup"


def _write_startup_module(venv: Path, text: str) -> None:
    """仮想環境の Python が起動時に読み込むモジュールを書き込む。

    標準ライブラリのフォルダに sitecustomize.py を持つ Python でも読み込まれるように、`.pth` ファイルの import の行で読み込ませる。
    """
    folder = next(venv.glob("lib/python*/site-packages"))
    (folder / f"{STARTUP_MODULE}.py").write_text(text, encoding="utf-8")
    (folder / f"{STARTUP_MODULE}.pth").write_text(f"import {STARTUP_MODULE}\n", encoding="utf-8")


def _fill_logs(folder: Path, sizes: dict[str, int]) -> None:
    """ログのファイルごとに、世代の名前と 1 から始まる行の番号を含む行を、決めた大きさまで書き込む。"""
    folder.mkdir()
    for name, size in sizes.items():
        rows = (f"[{name}] {number:08d}" for number in range(1, size // LOG_LINE_BYTES + 1))
        (folder / name).write_text("".join(f"{row:<{LOG_LINE_BYTES - 1}}\n" for row in rows), encoding="utf-8")


def _last_line(path: Path) -> str:
    """ファイルの最後の行を、行末の空白を除いて返却する。"""
    return path.read_text(encoding="utf-8").splitlines()[-1].rstrip()


def _status_answers(port: int, count: int) -> list[bool]:
    """状態の取得を count 回呼び、それぞれ応答したかを返却する。"""
    return [read_server_status(port) is not None for _ in range(count)]


@pytest.mark.parametrize(
    ("sizes", "last_lines"),
    [
        pytest.param(
            {"server.log": 5_242_880, "server.log.1": 5_242_880, "server.log.2": 5_242_880, "server.log.3": 5_242_880},
            ["[server.log] 00081920", "[server.log.1] 00081920", "[server.log.2] 00081920"],
            id="at_limit",
        ),
        pytest.param(
            {"server.log": 20_971_520, "server.log.1": 5_242_880, "server.log.2": 20_971_520, "server.log.3": 5_242_880},
            ["[server.log] 00327680", "[server.log.1] 00081920", "[server.log.2] 00327680"],
            id="over_limit",
        ),
    ],
)
def test_normal_when_log_rotated(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
    sizes: dict[str, int],
    last_lines: list[str],
) -> None:
    """上限に届いたログの最も古い世代を削除して起動し、要求ごとの行を残さない（正常系）。"""
    # 準備
    folder = home / ".mindmap"
    _fill_logs(folder, sizes)
    logs = [folder / name for name in ("server.log", "server.log.1", "server.log.2", "server.log.3")]
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    answered = _status_answers(resident_port, 20)
    fake_systemctl.stop()
    wait_until(lambda: STOPPED_LINE in logs[0].read_text(encoding="utf-8"))
    # 検証
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert answered == [True] * 20
    lines = logs[0].read_text(encoding="utf-8").splitlines()
    assert any(STARTED_LINE in line for line in lines)
    assert [line for line in lines if line.startswith(QUIET_LINE_HEADS)] == []
    assert [_last_line(log) for log in logs[1:]] == last_lines
    assert [log.name for log in logs if "[server.log.3]" in log.read_text(encoding="utf-8")] == []
    log_sizes = [log.stat().st_size for log in logs]
    assert max(log_sizes) <= LOG_MAX_BYTES
    assert sum(log_sizes) <= LOG_TOTAL_BYTES
    assert not (folder / "server.log.4").exists()


@pytest.mark.parametrize(
    ("startup_module", "extra_env", "reason"),
    [
        pytest.param(BLOCK_MCP, {}, "ModuleNotFoundError", id="before_logging"),
        pytest.param("", {"MINDSTELLA_TRANSCRIBER": "unknown"}, "常駐サーバーを待ち受けられません", id="after_logging"),
    ],
)
def test_error_when_server_exits(
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    startup_module: str,
    extra_env: dict[str, str],
    reason: str,
) -> None:
    """待ち受ける前に終わった常駐サーバーの理由を、記録の設定の前と後のどちらの失敗でも示す（異常系）。"""
    # 準備
    _write_startup_module(ready_venv, startup_module)
    # 実行
    completed = run_ensure(ready_venv, hook=False, extra_env=extra_env)
    # 検証
    assert completed.returncode == 1, completed.stderr
    assert any(reason in line for line in completed.stderr.splitlines()), completed.stderr
    assert is_listening(resident_port) is False


def test_normal_when_uncaught_exception_logged(
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """スレッドの捕捉されない例外が、再起動の後もログに残る（正常系）。"""
    # 準備
    _write_startup_module(ready_venv, RAISE_IN_THREAD)
    log = home / ".mindmap" / "server.log"
    start_log = home / ".mindmap" / "server-start.log"
    # 実行
    started = run_ensure(ready_venv, hook=False)
    assert started.returncode == 0, started.stderr
    wait_until(lambda: "RuntimeError: 確認用の例外" in log.read_text(encoding="utf-8"))
    wait_until(lambda: "RuntimeError: 確認用の例外" in start_log.read_text(encoding="utf-8"))
    pids_after_exception = _server_pids(resident_port)
    first_pid = fake_systemctl.pid()
    restarted = run_ensure(ready_venv, hook=False, args=("--restart",))
    # 検証
    assert pids_after_exception == [first_pid]
    assert restarted.returncode == 0, restarted.stderr
    assert _server_pids(resident_port) != [first_pid]
    text = log.read_text(encoding="utf-8")
    assert text.count("mindstella.server.uncaught_exception") == 1
    assert "Traceback (most recent call last):" in text
    assert text.count("RuntimeError: 確認用の例外") == 1
    assert "確認用の例外" not in start_log.read_text(encoding="utf-8")


# 外から閲覧する設定の環境変数と、ユニットに書き込んだ値
ALLOWED_HOSTS_ENV = "MINDSTELLA_ALLOWED_HOSTS"
ALLOWED_HOST = "preview.example.com"

# ほかの再起動を待っていることを確認するために、終わらないことを見る秒数
STILL_WAITING_SEC = 2

# ユニットを読み込めなくする、UTF-8 でない内容
BROKEN_UNIT = b"[Service]\nEnvironment=\xff\xfe\n"


def _stop_server(fake_systemctl: FakeSystemctl, port: int) -> None:
    """起動した常駐サーバーを止め、プロセスが終わるまで待つ（終わる前は、systemctl の Mock が起動中とみなして起動しない）。"""
    pid = fake_systemctl.pid()
    fake_systemctl.stop()
    wait_until(lambda: not is_listening(port) and not Path(f"/proc/{pid}").exists())


def _plugin_root(port: int) -> object:
    """待ち受けている常駐サーバーのプラグインのフォルダ。"""
    status = read_server_status(port)
    assert status is not None
    return status["plugin_root"]


def _unit_env(home: Path) -> dict[str, str]:
    """ユニットのファイルを読み込んで起動した場合と同じく、`Environment=` の名前と値を返却する。"""
    lines = _unit(home).read_text(encoding="utf-8").splitlines()
    rows = [line.removeprefix("Environment=").strip('"') for line in lines if line.startswith("Environment=")]
    return dict(row.split("=", 1) for row in rows)


def _server_env(fake_systemctl: FakeSystemctl) -> dict[str, str]:
    """起動した常駐サーバーのプロセスの環境変数。"""
    pid = fake_systemctl.pid()
    assert pid is not None
    return process_env(pid)


def _count(fake_systemctl: FakeSystemctl, command: str) -> int:
    """systemctl の Mock が、そのサブコマンドを受けた回数。"""
    return sum(call[:1] == [command] for call in fake_systemctl.calls())


def test_normal_when_called_during_restart(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """再起動した常駐サーバーが待ち受けるまで待ち、何も書き込まずに終える（正常系）。"""
    # 準備
    fake_systemctl.hold_restart()
    with ThreadPoolExecutor() as pool:
        restarting = pool.submit(
            run_ensure,
            ready_venv,
            hook=False,
            args=("--restart", "--unit-watch", "5"),
            extra_env={ALLOWED_HOSTS_ENV: ALLOWED_HOST},
        )
        wait_until(lambda: _count(fake_systemctl, "restart") == 1)
        # 実行
        hooked = pool.submit(run_ensure, ready_venv, stdin=_hook_input(tmp_path))
        with pytest.raises(TimeoutError):
            hooked.result(timeout=STILL_WAITING_SEC)
        fake_systemctl.release_restart()
        completed = hooked.result()
        restart_finished = restarting.done()
        restarted = restarting.result()
    # 検証
    assert restart_finished is False
    assert restarted.returncode == 0, restarted.stderr
    assert (completed.returncode, completed.stdout) == (0, ""), completed.stderr
    assert (_count(fake_systemctl, "restart"), _count(fake_systemctl, "start")) == (1, 0)
    assert _unit_env(home)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    assert is_listening(resident_port) is True


def test_error_when_restart_not_finished(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """待つ上限を過ぎたら、ユニットを書き込まずに再起動の途中であることを示す（異常系）。"""
    # 準備
    lock = home / ".mindmap" / "server.lock"
    lock.parent.mkdir()
    timeout = ("--lock-timeout", "1")
    # 実行
    with lock.open("a", encoding="utf-8") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        hooked = run_ensure(ready_venv, stdin=_hook_input(tmp_path), args=timeout)
        launched = run_ensure(ready_venv, hook=False, args=timeout)
        restarted = run_ensure(ready_venv, hook=False, args=("--restart", *timeout))
    # 検証
    assert hooked.returncode == 0
    assert "再起動の途中" in hooked.stdout
    assert "/mcp" in hooked.stdout
    assert (launched.returncode, restarted.returncode) == (1, 1)
    assert "再起動の途中" in launched.stderr
    assert "再起動の途中" in restarted.stderr
    assert not _unit(home).exists()
    assert (_count(fake_systemctl, "start"), _count(fake_systemctl, "restart")) == (0, 0)


@pytest.mark.parametrize("hook", [pytest.param(True, id="hook"), pytest.param(False, id="launcher")])
def test_normal_when_unit_settings_inherited(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
    *,
    hook: bool,
) -> None:
    """停止中の起動は、既存のユニットの環境変数を維持し、ポートだけを呼び出し元に合わせる（正常系）。"""
    # 準備
    kept = {ALLOWED_HOSTS_ENV: ALLOWED_HOST, "MINDSTELLA_PREVIEW_START_HOOK": "echo 公開 を 始める"}
    old_port = free_port()
    first = run_ensure(ready_venv, hook=False, port=old_port, extra_env=kept)
    assert first.returncode == 0, first.stderr
    assert _unit_env(home)[PORT_ENV] == str(old_port)
    _stop_server(fake_systemctl, old_port)
    # 実行
    completed = run_ensure(
        ready_venv,
        hook=hook,
        stdin=_hook_input(tmp_path),
        extra_env={"MINDSTELLA_TRANSCRIBER": "unknown"},
    )
    # 検証
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "常駐サーバーを起動しました" in completed.stdout + completed.stderr
    unit_env, server_env = _unit_env(home), _server_env(fake_systemctl)
    assert {name: unit_env[name] for name in kept} == kept
    assert {name: server_env[name] for name in kept} == kept
    assert (unit_env[PORT_ENV], server_env[PORT_ENV]) == (str(resident_port), str(resident_port))
    assert "MINDSTELLA_TRANSCRIBER" not in unit_env
    assert "MINDSTELLA_TRANSCRIBER" not in server_env


def test_normal_when_restart_rebuilds_settings(
    home: Path, ready_venv: Path, run_ensure: RunEnsure, fake_systemctl: FakeSystemctl
) -> None:
    """--restart は、呼び出し元の環境変数だけでユニットを作り直す（正常系）。"""
    # 準備
    first = run_ensure(ready_venv, hook=False, extra_env={ALLOWED_HOSTS_ENV: ALLOWED_HOST})
    assert first.returncode == 0, first.stderr
    assert _server_env(fake_systemctl)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=RESTART_ONCE)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert ALLOWED_HOSTS_ENV not in _unit_env(home)
    assert ALLOWED_HOSTS_ENV not in _server_env(fake_systemctl)


def test_normal_when_plugin_dir_given(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """指定したフォルダで起動し、指定しない再起動まで維持する（正常系）。"""
    # 準備
    previous = copy_plugin(tmp_path / "previous-plugin")
    recorded = f"[X-MindStella]\nPluginDir={previous}\n"
    # 実行・検証（フォルダを指定した再起動）
    given = run_ensure(
        ready_venv, hook=False, args=(*RESTART_ONCE, "--plugin-dir", str(previous))
    )
    assert given.returncode == 0, given.stderr
    assert _plugin_root(resident_port) == str(previous)
    assert recorded in _unit(home).read_text(encoding="utf-8")
    # 実行・検証（起動中のフック）
    running = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    assert running.returncode == 0
    assert "フォルダを指定して起動しています" in running.stdout
    assert RESTART_COMMAND in running.stdout
    # 実行・検証（停止した後のフック）
    _stop_server(fake_systemctl, resident_port)
    hooked = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    assert hooked.returncode == 0, hooked.stdout
    assert _plugin_root(resident_port) == str(previous)
    assert recorded in _unit(home).read_text(encoding="utf-8")
    # 実行・検証（指定しない再起動）
    released = run_ensure(ready_venv, hook=False, args=RESTART_ONCE)
    assert released.returncode == 0, released.stderr
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert "PluginDir" not in _unit(home).read_text(encoding="utf-8")


def test_normal_when_recorded_plugin_dir_missing(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """記録したフォルダが無ければ、このスクリプトのプラグインのフォルダで起動する（正常系）。"""
    # 準備
    previous = copy_plugin(tmp_path / "previous-plugin")
    given = run_ensure(
        ready_venv, hook=False, args=("--restart", "--plugin-dir", str(previous))
    )
    assert given.returncode == 0, given.stderr
    _stop_server(fake_systemctl, resident_port)
    shutil.rmtree(previous)
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert completed.returncode == 0, completed.stdout
    assert str(previous) in completed.stdout
    assert "/mcp で mindstella につなぎ直してください" in completed.stdout
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert "PluginDir" not in _unit(home).read_text(encoding="utf-8")


# 前のバージョンのフォルダ構成の、常駐サーバーの起点（プラグインのフォルダからのパス）
PREVIOUS_ENTRY = "skills/mindmap/scripts/server.py"

# 前のバージョンの起点の代わり。同じフォルダのソースコードで常駐サーバーを起動する
PREVIOUS_SERVER_SCRIPT = """\
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))

from mindstella.server.server import main

sys.exit(main())
"""


def _previous_layout_plugin(folder: Path) -> Path:
    """起点を `skills/mindmap/scripts/server.py` に持ち、`entrypoints/` を持たない、前のバージョンのプラグインのフォルダを作る。"""
    plugin = copy_plugin(folder)
    shutil.rmtree(plugin / "entrypoints")
    entry = plugin / PREVIOUS_ENTRY
    entry.parent.mkdir(parents=True)
    entry.write_text(PREVIOUS_SERVER_SCRIPT, encoding="utf-8")
    return plugin


def _start_previous_unit(home: Path, venv: Path, plugin: Path, port: int, fake_systemctl: FakeSystemctl) -> None:
    """前のバージョンの起点を持つユニットを書き込んで起動し、待ち受けるまで待つ。"""
    log_dir = home / ".mindmap"
    rows = [
        "[Service]",
        "Type=exec",
        f"ExecStart={venv}/bin/python {plugin}/{PREVIOUS_ENTRY}",
        f"Environment={PORT_ENV}={port}",
        f"Environment={ALLOWED_HOSTS_ENV}={ALLOWED_HOST}",
        f"Environment=MINDSTELLA_LOG_FILE={log_dir / 'server.log'}",
        f"StandardOutput=truncate:{log_dir / 'server-start.log'}",
        "",
    ]
    _unit(home).parent.mkdir(parents=True)
    _unit(home).write_text("\n".join(rows), encoding="utf-8")
    subprocess.run(
        [str(fake_systemctl.bin_dir / "systemctl"), "--user", "start", "mindstella.service"],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    wait_until(lambda: read_server_status(port))


def test_normal_when_previous_layout(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """フォルダ構成の異なる前のバージョンから更新し、前のバージョンのフォルダへ切り戻す（正常系）。"""
    # 準備
    previous = _previous_layout_plugin(tmp_path / "previous-plugin")
    _start_previous_unit(home, ready_venv, previous, resident_port, fake_systemctl)
    assert _plugin_root(resident_port) == str(previous)
    hosts = {ALLOWED_HOSTS_ENV: ALLOWED_HOST}
    # 実行・検証（判定）
    checked = run_ensure(ready_venv, hook=False, args=("--check",), extra_env=hosts)
    assert checked.returncode == 1
    assert previous.name in checked.stdout
    assert PLUGIN_DIR.name in checked.stdout
    assert RESTART_COMMAND in checked.stdout
    # 実行・検証（更新）
    updated = run_ensure(ready_venv, hook=False, args=RESTART_ONCE, extra_env=hosts)
    assert updated.returncode == 0, updated.stderr
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert _exec_start(home).endswith(f"{PLUGIN_DIR}/entrypoints/server.py")
    assert _unit_env(home)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    # 実行・検証（切り戻し）
    restored = run_ensure(
        ready_venv, hook=False, args=(*RESTART_ONCE, "--plugin-dir", str(previous)), extra_env=hosts
    )
    assert restored.returncode == 0, restored.stderr
    assert _plugin_root(resident_port) == str(previous)
    assert _exec_start(home).endswith(f"{previous}/{PREVIOUS_ENTRY}")
    assert _unit_env(home)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    # 実行・検証（停止した後のフック）
    _stop_server(fake_systemctl, resident_port)
    hooked = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    assert hooked.returncode == 0, hooked.stdout
    assert _plugin_root(resident_port) == str(previous)
    assert _exec_start(home).endswith(f"{previous}/{PREVIOUS_ENTRY}")
    assert _unit_env(home)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST


def test_error_when_plugin_dir_invalid(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """常駐サーバーのコードを持たないフォルダを指定すると、止めずにエラーで終わる（異常系）。"""
    # 準備
    first = run_ensure(ready_venv, hook=False)
    assert first.returncode == 0, first.stderr
    pids = _server_pids(resident_port)
    before = _unit(home).read_bytes()
    empty, missing = tmp_path / "empty-plugin", tmp_path / "missing-plugin"
    empty.mkdir()
    # 実行
    on_empty = run_ensure(ready_venv, hook=False, args=("--restart", "--plugin-dir", str(empty)))
    on_missing = run_ensure(
        ready_venv, hook=False, args=("--restart", "--plugin-dir", str(missing))
    )
    without_restart = run_ensure(ready_venv, hook=False, args=("--plugin-dir", str(PLUGIN_DIR)))
    # 検証
    assert (on_empty.returncode, on_missing.returncode) == (1, 1)
    assert str(empty) in on_empty.stderr
    assert str(missing) in on_missing.stderr
    assert without_restart.returncode == 2
    assert _server_pids(resident_port) == pids
    assert _unit(home).read_bytes() == before
    assert _count(fake_systemctl, "restart") == 0


def test_error_when_unit_unreadable(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """読み込めないユニットは作り直さず、パスと理由を示す（異常系）。"""
    # 準備
    _unit(home).parent.mkdir(parents=True)
    _unit(home).write_bytes(BROKEN_UNIT)
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert completed.returncode == 0
    assert str(_unit(home)) in completed.stdout
    assert _unit(home).read_bytes() == BROKEN_UNIT
    assert _count(fake_systemctl, "start") == 0


# 書き換えられたユニットを修復したことの行の一部
REPAIRED_WITH_RESTART = "書き換えられたユニットを書き直して、1 回起動し直しました"
REPAIRED_WITHOUT_RESTART = "書き換えられたユニットを書き直しました"

# 再起動した常駐サーバーが待ち受けてから、ユニットを書き換えるまで待つ秒数（1 回目の確認が終わる長さ）
OVERWRITE_DELAY_SEC = 1


def _old_hook_unit(home: Path, venv: Path, plugin: Path, port: int) -> str:
    """更新前の起動フックが書き込む、venv の Python で plugin のコードを起動するユニットの内容（許可するホスト名を持たない）。"""
    log_dir = home / ".mindmap"
    return "\n".join(
        [
            "[Service]",
            "Type=exec",
            f"ExecStart={venv}/bin/python {plugin}/entrypoints/server.py",
            f"Environment={PORT_ENV}={port}",
            f"Environment=MINDSTELLA_LOG_FILE={log_dir / 'server.log'}",
            f"StandardOutput=truncate:{log_dir / 'server-start.log'}",
            "",
        ]
    )


def test_normal_when_unit_overwritten_while_stopped(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """書き換えられたユニットを書き直して再起動し、指定したコードと環境変数で動かす（正常系）。"""
    # 準備
    first = run_ensure(ready_venv, hook=False)
    assert first.returncode == 0, first.stderr
    previous = copy_plugin(tmp_path / "previous-plugin")
    fake_systemctl.overwrite_unit(_old_hook_unit(home, ready_venv, previous, resident_port))
    # 実行
    completed = run_ensure(
        ready_venv, hook=False, args=RESTART_ONCE, extra_env={ALLOWED_HOSTS_ENV: ALLOWED_HOST}
    )
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert REPAIRED_WITH_RESTART in completed.stderr
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert _server_env(fake_systemctl)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    assert _exec_start(home) == f"{ready_venv}/bin/python {PLUGIN_DIR}/entrypoints/server.py"
    assert _unit_env(home)[ALLOWED_HOSTS_ENV] == ALLOWED_HOST
    assert _changes(fake_systemctl)[-4:] == [
        ["restart", "mindstella.service"],
        ["daemon-reload"],
        ["reset-failed", "mindstella.service"],
        ["restart", "mindstella.service"],
    ]


def test_normal_when_unit_overwritten_after_ready(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """再確認を続けている間の書き換えは、再起動せずにユニットのみを書き直す（正常系）。"""
    # 準備
    previous = copy_plugin(tmp_path / "previous-plugin")
    with ThreadPoolExecutor() as pool:
        restarting = pool.submit(
            run_ensure, ready_venv, hook=False, args=("--restart", "--unit-watch", "3")
        )
        wait_until(lambda: read_server_status(resident_port) is not None)
        pids = _server_pids(resident_port)
        time.sleep(OVERWRITE_DELAY_SEC)
        before = _unit(home).read_text(encoding="utf-8")
        # 実行
        _unit(home).write_text(
            _old_hook_unit(home, ready_venv, previous, resident_port), encoding="utf-8"
        )
        completed = restarting.result()
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert REPAIRED_WITHOUT_RESTART in completed.stderr
    assert _unit(home).read_text(encoding="utf-8") == before
    assert _count(fake_systemctl, "restart") == 1
    assert fake_systemctl.calls()[-1] == ["daemon-reload"]
    assert _server_pids(resident_port) == pids


def test_normal_when_unit_overwritten_during_start(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """起動フックによる起動でも、書き換えられたユニットを書き直して再起動する（正常系）。"""
    # 準備
    previous = copy_plugin(tmp_path / "previous-plugin")
    fake_systemctl.overwrite_unit(_old_hook_unit(home, ready_venv, previous, resident_port))
    # 実行
    completed = run_ensure(ready_venv, stdin=_hook_input(tmp_path))
    # 検証
    assert completed.returncode == 0
    assert REPAIRED_WITH_RESTART in completed.stdout
    assert "/mcp で mindstella につなぎ直してください" in completed.stdout
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert _exec_start(home) == f"{ready_venv}/bin/python {PLUGIN_DIR}/entrypoints/server.py"


def test_error_when_unit_keeps_overwritten(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """修復の上限に届いたら、成功と示さずに終わる（異常系）。"""
    # 準備
    previous = copy_plugin(tmp_path / "previous-plugin")
    text = _old_hook_unit(home, ready_venv, previous, resident_port)
    fake_systemctl.overwrite_unit(text, times=10)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=RESTART_ONCE)
    # 検証
    assert completed.returncode == 1
    assert str(_unit(home)) in completed.stderr
    assert RESTART_COMMAND in completed.stderr
    assert "常駐サーバーを起動し直しました" not in completed.stderr
    assert _count(fake_systemctl, "restart") == 3


def test_error_when_checked_unit_mismatched(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    serve_fake_status: ServeFakeStatus,
    fake_systemctl: FakeSystemctl,
) -> None:
    """`--check` は、動いているコードが同じでも、ユニットが別のプラグインを指していれば終了コード 1 で終わる（異常系）。"""
    # 準備
    script = _plugin_named(tmp_path, "running-plugin")
    serve_fake_status(resident_port, 200, _running_status("running-plugin"))
    _unit(home).parent.mkdir(parents=True)
    other = _old_hook_unit(home, ready_venv, Path("/plugins/unit-plugin"), resident_port)
    same = _old_hook_unit(home, ready_venv, Path("/plugins/running-plugin"), resident_port)
    # 実行
    _unit(home).write_text(other, encoding="utf-8")
    mismatched = run_ensure(ready_venv, hook=False, args=("--check",), script=script)
    after_mismatched = _unit(home).read_text(encoding="utf-8")
    _unit(home).write_text(same, encoding="utf-8")
    matched = run_ensure(ready_venv, hook=False, args=("--check",), script=script)
    # 検証
    assert mismatched.returncode == 1
    assert "動いている running-plugin / ユニット unit-plugin" in mismatched.stdout
    assert RESTART_COMMAND in mismatched.stdout
    assert after_mismatched == other
    assert fake_systemctl.calls() == []
    assert matched.returncode == 0, matched.stdout


@pytest.mark.parametrize(
    "code", [pytest.param(0, id="restart_succeeds"), pytest.param(1, id="restart_fails")]
)
def test_normal_when_overwritten_unit_fails_to_start(
    home: Path,
    ready_venv: Path,
    make_venv: MakeVenv,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
    code: int,
) -> None:
    """待ち受けなかった場合もユニットを確認し、書き直して再起動する（正常系）。"""
    # 準備
    broken_venv = make_venv("broken-venv", with_libraries=False)
    text = _old_hook_unit(home, broken_venv, PLUGIN_DIR, resident_port)
    fake_systemctl.overwrite_unit(text, code=code)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=RESTART_ONCE)
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert REPAIRED_WITH_RESTART in completed.stderr
    assert _plugin_root(resident_port) == str(PLUGIN_DIR)
    assert _exec_start(home).startswith(f"{ready_venv}/bin/python ")
    assert _count(fake_systemctl, "restart") == 2
