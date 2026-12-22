"""常駐サーバーの起動の確認（SessionStart のフックと起動スクリプトが呼ぶ ensure_server.py）の結合テスト。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from json_values import as_int
from launch_fixtures import PLUGIN_DIR, ServeFakeStatus, copy_plugin
from session_fixtures import FakeSystemctl, wait_until
from workspace_fixtures import PORT_ENV, free_port, is_listening, plugin_version, read_server_status

from .fixture_types import MakeVenv

# システムの python3 で起動の確認を呼ぶ関数（フックの入力・引数・ポートを受け、終了したプロセスを返却する）
type RunEnsure = Callable[..., subprocess.CompletedProcess[str]]

# 常駐サーバーの起動の確認のスクリプト
ENSURE_SCRIPT = PLUGIN_DIR / "skills" / "mindmap" / "scripts" / "ensure_server.py"

# 起動の確認 1 回を待つ上限秒数（常駐サーバーが待ち受けるまでの上限 10 秒を含む）
COMMAND_TIMEOUT_SEC = 60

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
    return plugin / "skills" / "mindmap" / "scripts" / "ensure_server.py"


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
    raise AssertionError("ExecStart が無い")


def test_normal(
    tmp_path: Path,
    home: Path,
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    fake_systemctl: FakeSystemctl,
) -> None:
    """常駐サーバーが落ちていればユニットを書き込んで起動し、待ち受けを確認して、つなぎ修正する案内を出す（正常系）。"""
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
        == f"{ready_venv}/bin/python {PLUGIN_DIR}/skills/mindmap/scripts/server.py"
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
    old_script = old_plugin / "skills" / "mindmap" / "scripts" / "ensure_server.py"
    first = run_ensure(ready_venv, hook=False, script=old_script)
    assert first.returncode == 0, first.stderr
    assert str(old_plugin) in _exec_start(home)
    # 実行
    completed = run_ensure(ready_venv, hook=False, args=("--restart",))
    # 検証
    assert completed.returncode == 0, completed.stderr
    assert (
        _exec_start(home)
        == f"{ready_venv}/bin/python {PLUGIN_DIR}/skills/mindmap/scripts/server.py"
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
    assert [package in completed.stdout for package in ("PyYAML", "jsonschema", "mcp")] == [
        True,
        True,
        True,
    ]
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

# mcp の読み込みだけを失敗させる sitecustomize（依存の確認はパッケージの情報だけを参照するため通る）
BLOCK_MCP = """\
import sys


class _BlockMcp:
    def find_spec(self, name, path=None, target=None):
        if name == "mcp":
            raise ModuleNotFoundError("No module named 'mcp'", name="mcp")
        return None


sys.meta_path.insert(0, _BlockMcp())
"""

# ユニットが起動した最初の常駐サーバーだけで、待ち受けた後に文言「確認用の例外」の例外をスレッドから送出する sitecustomize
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


def _write_sitecustomize(venv: Path, text: str) -> None:
    """仮想環境のライブラリのフォルダに sitecustomize.py を書き込む。"""
    folder = next(venv.glob("lib/python*/site-packages"))
    (folder / "sitecustomize.py").write_text(text, encoding="utf-8")


def _fill_logs(folder: Path, sizes: dict[str, int]) -> None:
    """ログのファイルごとに、世代の名前と 1 から始まる行の番号を含む行を、決めた大きさまで書き込む。"""
    folder.mkdir()
    for name, size in sizes.items():
        rows = (f"[{name}] {number:08d}" for number in range(1, size // LOG_LINE_BYTES + 1))
        (folder / name).write_text("".join(f"{row:<{LOG_LINE_BYTES - 1}}\n" for row in rows), encoding="utf-8")


def _last_line(path: Path) -> str:
    """ファイルの最後の行を、行末の空白を除いて返却する。"""
    return path.read_text(encoding="utf-8").splitlines()[-1].rstrip()


def _get_status_times(port: int, count: int) -> list[bool]:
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
    answered = _get_status_times(resident_port, 20)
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
    ("sitecustomize", "extra_env", "reason"),
    [
        pytest.param(BLOCK_MCP, {}, "ModuleNotFoundError", id="before_logging"),
        pytest.param("", {"MINDSTELLA_TRANSCRIBER": "unknown"}, "常駐サーバーを待ち受けられません", id="after_logging"),
    ],
)
def test_error_when_server_exits(
    ready_venv: Path,
    resident_port: int,
    run_ensure: RunEnsure,
    sitecustomize: str,
    extra_env: dict[str, str],
    reason: str,
) -> None:
    """待ち受ける前に終わった常駐サーバーの理由を、記録の設定の前と後のどちらの失敗でも示す（異常系）。"""
    # 準備
    _write_sitecustomize(ready_venv, sitecustomize)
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
    _write_sitecustomize(ready_venv, RAISE_IN_THREAD)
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
