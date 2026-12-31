"""reflection_restart.py（再起動の反映作業の共通処理）の単体テスト。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast

import pytest

from mindstella.launch import ensure_server
from mindstella.reflection import reflection_restart
from mindstella.reflection.reflection_restart import PluginUpdateError, ReflectionWork

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# 差し替える前の、コマンドの実行（git だけは本物を実行する）
REAL_RUN_COMMAND = reflection_restart.run_command

# テストのリポジトリの、反映作業のフォルダ
REFLECTION_DIR = Path("docs") / "pr" / "1" / "反映作業"

# ユニットの環境変数（値は出力と記録に含めない）
SECRET_VALUE = "secret-token-value"

# どのリポジトリにも無い commit
UNKNOWN_COMMIT = "0123456789ab"


def _completed(code: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    """コマンドの結果を作る。"""
    return subprocess.CompletedProcess([], code, stdout, stderr)


def _git(repo: Path, *args: str) -> str:
    """リポジトリで git を実行し、標準出力を返却する。"""
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _commit(repo: Path, name: str) -> str:
    """ファイルを 1 つ追加した commit を作り、短い SHA を返却する。"""
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(name, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "--short=12", "HEAD")


def _init(repo: Path) -> None:
    """作者を持つ、develop のリポジトリを作る。"""
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "develop")
    _git(repo, "config", "user.name", "test")
    _git(repo, "config", "user.email", "test@example.com")


@dataclass
class Clock:
    """眠った分だけ進む時計。"""

    now: float = 0.0
    slept: list[float] = field(default_factory=list)

    def sleep(self, seconds: float) -> None:
        """眠らずに時刻を進める。"""
        self.slept.append(seconds)
        self.now += seconds

    def monotonic(self) -> float:
        """今の時刻を返却する。"""
        return self.now


@dataclass
class Machine:
    """反映作業を実行する端末（git のリポジトリ・プラグインのフォルダ・ユニット・常駐サーバー）の代わり。"""

    root: Path
    repo: Path
    # 変更を含まないフォルダ・変更を含むフォルダ
    before: Path
    changed: Path
    # user の範囲に登録されたフォルダ（None なら行が無い）
    installed: Path | None
    # `plugin update` の後に登録されるフォルダ
    updated: Path
    # 待ち受けているフォルダ（None なら応答しない）
    running: Path | None
    workspaces: list[Path] = field(default_factory=list)
    foreign: bool = False
    marketplace: subprocess.CompletedProcess[str] = field(default_factory=_completed)
    update: subprocess.CompletedProcess[str] = field(default_factory=_completed)
    restarted: subprocess.CompletedProcess[str] = field(default_factory=_completed)
    calls: list[list[str]] = field(default_factory=list)
    restart_environ: Mapping[str, str] | None = None

    @property
    def folder(self) -> Path:
        """反映作業のスクリプトのフォルダ。"""
        return self.repo / REFLECTION_DIR / "再起動"

    @property
    def unit_file(self) -> Path:
        """ユニットのファイル。"""
        return self.root / "config-home" / "systemd" / "user" / ensure_server.UNIT_NAME

    @property
    def record_file(self) -> Path:
        """前の状態の記録のファイル。"""
        return self.root / "state-home" / "mindstella" / "reflection" / "pr1-再起動.json"

    def add_plugin(self, commit: str) -> Path:
        """commit の名前の、プラグインのフォルダを作る。"""
        folder = self.root / "cache" / commit
        for name in ("version.ini", "entrypoints/server.py"):
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text("", encoding="utf-8")
        return folder

    def write_unit(self, plugin: Path, token: str = SECRET_VALUE) -> None:
        """プラグインのフォルダを起動するユニットを書き込む。"""
        self.unit_file.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "[Service]",
            'Environment="MINDSTELLA_PORT=18999"',
            f'Environment="MINDSTELLA_TOKEN={token}"',
            f'Environment="MINDSTELLA_LOG_FILE={self.root / "server.log"}"',
            f"ExecStart=/usr/bin/python3 {plugin}/entrypoints/server.py",
        ]
        self.unit_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def listing(self) -> str:
        """`claude plugin list --json` の出力（project の範囲の行を先に並べる）。"""
        rows = [{"id": "mindstella@mindstella", "scope": "project", "installPath": str(self.before)}]
        if self.installed is not None:
            rows.append({"id": "mindstella@mindstella", "scope": "user", "installPath": str(self.installed)})
        return json.dumps(rows)

    def fetch_status(self, port: int, **_options: object) -> dict[str, object] | str | None:
        """常駐サーバーの状態を返却する。"""
        if self.foreign:
            return ensure_server.PORT_IN_USE
        if self.running is None:
            return None
        previews = [{"workspace": str(one)} for one in self.workspaces]
        return {"name": "mindstella", "port": port, "plugin_root": str(self.running), "previews": previews}

    def run_command(
        self,
        args: Sequence[str],
        *,
        timeout: float,
        environ: Mapping[str, str] | None = None,
        attempts: int = 1,
    ) -> subprocess.CompletedProcess[str]:
        """git は本物を実行し、`claude` と常駐サーバーの再起動は、端末の状態を書き換えて結果を返却する。"""
        if args[0] == "git":
            return REAL_RUN_COMMAND(args, timeout=timeout, environ=environ, attempts=attempts)
        command = list(args)
        if command == ["claude", "plugin", "list", "--json"]:
            return _completed(stdout=self.listing())
        self.calls.append(command)
        if command[:4] == ["claude", "plugin", "marketplace", "update"]:
            return self.marketplace
        if command[:3] == ["claude", "plugin", "update"]:
            if self.update.returncode == 0:
                self.installed = self.updated
            return self.update
        self.restart_environ = environ
        if self.restarted.returncode == 0:
            self.running = Path(command[-1]) if "--plugin-dir" in command else Path(command[0]).parents[1]
            self.write_unit(self.running)
        return self.restarted

    def called(self) -> list[str]:
        """`claude plugin list` を除く、実行したコマンドの種類。"""
        return [_kind_of(call) for call in self.calls]


def _kind_of(call: list[str]) -> str:
    """コマンドの種類の名前。"""
    if call[0] == "claude":
        return " ".join(call[1:4]) if call[2] == "marketplace" else " ".join(call[1:3])
    return " ".join(call[1:3])


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
    """変更を含まないプラグインで待ち受けている端末を作る。"""
    repo = tmp_path / "repo"
    _init(repo)
    before = _commit(repo, "base.txt")
    changed = _commit(repo, (REFLECTION_DIR / "index.yaml").as_posix())
    _commit(repo, "later.txt")
    made = Machine(
        root=tmp_path,
        repo=repo,
        before=tmp_path / "cache" / before,
        changed=tmp_path / "cache" / changed,
        installed=tmp_path / "cache" / before,
        updated=tmp_path / "cache" / changed,
        running=tmp_path / "cache" / before,
    )
    made.folder.mkdir(parents=True)
    made.add_plugin(before)
    made.add_plugin(changed)
    made.write_unit(made.before)
    made.workspaces = [tmp_path / "ws-1", tmp_path / "ws-2"]
    for workspace in made.workspaces:
        workspace.mkdir()
    monkeypatch.setattr(reflection_restart, "run_command", made.run_command)
    monkeypatch.setattr(ensure_server, "fetch_status", made.fetch_status)
    return made


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """眠らずに時刻だけを進める時計に差し替える。"""
    made = Clock()
    # モジュールの参照だけを差し替える（本物の git を待つ subprocess は、実際の時刻で待たせる）
    monkeypatch.setattr(reflection_restart, "time", SimpleNamespace(sleep=made.sleep, monotonic=made.monotonic))
    return made


def _deadline() -> float:
    """30 秒後の、待ちを打ち切る時刻を返却する。"""
    return time.monotonic() + 30.0


def _work(
    machine: Machine,
    *,
    snapshot: Callable[[Path], object] | None = None,
    restore: Callable[[Path, object], list[str]] | None = None,
    verify: Callable[[Path], str | None] | None = None,
    read_check: Callable[[Path], str | None] | None = None,
) -> ReflectionWork:
    """端末の反映作業を作る。"""
    return ReflectionWork(
        pr_number=1,
        name="再起動",
        folder=machine.folder,
        snapshot=snapshot,
        restore=restore,
        verify=verify,
        read_check=read_check,
    )


def _write_record(machine: Machine, previous: Path, installed: Path) -> str:
    """前の実行の記録を、実際に再起動して作り、書き込んだ文字列を返却する。"""
    machine.installed, machine.running = installed, previous
    machine.write_unit(previous)
    assert reflection_restart.restart(_work(machine, snapshot=lambda one: one.name), []) == 0
    machine.calls.clear()
    return machine.record_file.read_text(encoding="utf-8")


def _raise(*_args: object, **_kwargs: object) -> object:
    """作業に固有の処理の失敗。"""
    msg = "設定を読み込めません"
    raise ValueError(msg)


# --- probe ---


@pytest.mark.parametrize(
    ("outdated", "shown"), [pytest.param(False, False, id="current"), pytest.param(True, True, id="outdated")]
)
def test_probe(machine: Machine, capsys: pytest.CaptureFixture[str], *, outdated: bool, shown: bool) -> None:
    """更新が必要でも、更新せずに成功で終える（正常系）。"""
    # 準備
    machine.installed = {True: machine.before, False: machine.changed}[outdated]
    # 実行
    code = reflection_restart.probe(_work(machine))
    # 検証
    output = capsys.readouterr().out
    assert code == 0
    assert ("claude plugin update mindstella@mindstella --scope user" in output) is shown
    assert ("更新が必要" in output) is shown
    assert machine.called() == []


def _drop_user_row(machine: Machine) -> None:
    """user の範囲の行を無くす。"""
    machine.installed = None


def _drop_unit(machine: Machine) -> None:
    """ユニットを無くす。"""
    machine.unit_file.unlink()


def _reply_foreign(machine: Machine) -> None:
    """mindstella でないプロセスが待ち受けている。"""
    machine.foreign = True


def _corrupt_unit(machine: Machine) -> None:
    """ユニットを、文字として読み込めない内容にする。"""
    machine.unit_file.write_bytes(b"\xff\xfe")


def _set_secret_port(machine: Machine) -> None:
    """待ち受けのポートに、整数でない値を設定する。"""
    text = machine.unit_file.read_text(encoding="utf-8")
    machine.unit_file.write_text(text.replace("18999", SECRET_VALUE), encoding="utf-8")


def _steps(output: str) -> dict[str, str]:
    """結果の行を、判定の名前と結果（括弧を除く）の組にする。"""
    rows = [line.partition(": ") for line in output.splitlines() if not line.startswith(" ")]
    return {step: result.partition("（")[0] for step, _separator, result in rows}


@pytest.mark.parametrize(
    ("arrange", "expected", "reason"),
    [
        pytest.param(
            _drop_user_row,
            {
                "ユニットの設定": "ok",
                "常駐サーバーの状態": "ok",
                "インストールしたプラグイン": "failed",
                "変更を含むプラグイン": "missing",
            },
            "フォルダが見つかりません",
            id="no_user_row",
        ),
        pytest.param(
            _drop_unit,
            {
                "ユニットの設定": "failed",
                "常駐サーバーの状態": "ok",
                "インストールしたプラグイン": "ok",
                "変更を含むプラグイン": "ok",
            },
            "mindstella.service がありません",
            id="no_unit",
        ),
        pytest.param(
            _corrupt_unit,
            {
                "ユニットの設定": "failed",
                "常駐サーバーの状態": "missing",
                "インストールしたプラグイン": "ok",
                "変更を含むプラグイン": "ok",
            },
            "未実行: ユニットの設定を読み込めないため",
            id="unreadable_unit",
        ),
        pytest.param(
            _reply_foreign,
            {
                "ユニットの設定": "ok",
                "常駐サーバーの状態": "failed",
                "インストールしたプラグイン": "ok",
                "変更を含むプラグイン": "ok",
            },
            "mindstella でないプロセス",
            id="foreign",
        ),
        pytest.param(
            _set_secret_port,
            {
                "ユニットの設定": "ok",
                "常駐サーバーの状態": "failed",
                "インストールしたプラグイン": "ok",
                "変更を含むプラグイン": "ok",
            },
            "MINDSTELLA_PORT が整数ではありません",
            id="invalid_port",
        ),
    ],
)
def test_probe_when_unavailable(
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
    arrange: Callable[[Machine], None],
    expected: dict[str, str],
    reason: str,
) -> None:
    """前提が欠けていても、依存しない判定を続けてから失敗にする（異常系）。"""
    # 準備
    arrange(machine)
    # 実行
    code = reflection_restart.probe(_work(machine))
    # 検証
    captured = capsys.readouterr()
    assert code == 1
    assert _steps(captured.out) == expected
    assert reason in captured.out
    assert SECRET_VALUE not in captured.out + captured.err


def test_probe_when_unexpected_error(
    machine: Machine, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """想定外の例外も判定の失敗にし、種類と内容を出力して続ける（異常系）。"""
    # 準備
    monkeypatch.setattr(reflection_restart, "find_installed_root", _raise)
    # 実行
    code = reflection_restart.probe(_work(machine))
    # 検証
    output = capsys.readouterr().out
    assert code == 1
    assert "インストールしたプラグイン: failed（ValueError: 設定を読み込めません）" in output
    assert "変更を含むプラグイン: missing（未実行: " in output


# --- restart ---


def test_restart(machine: Machine) -> None:
    """更新してから、更新後のフォルダのコマンドで再起動する（正常系）。"""
    # 実行
    code = reflection_restart.restart(_work(machine, snapshot=lambda one: {"name": one.name}), [])
    # 検証
    record = cast("dict[str, object]", json.loads(machine.record_file.read_text(encoding="utf-8")))
    assert code == 0
    assert machine.calls == [
        ["claude", "plugin", "marketplace", "update", "mindstella"],
        ["claude", "plugin", "update", "mindstella@mindstella", "--scope", "user", "--yes"],
        [str(machine.changed / "bin" / "mindstella"), "server", "restart"],
    ]
    assert record["plugin_root"] == str(machine.before)
    assert record["workspaces"] == {
        str(machine.workspaces[0]): {"name": "ws-1"},
        str(machine.workspaces[1]): {"name": "ws-2"},
    }
    assert SECRET_VALUE not in machine.record_file.read_text(encoding="utf-8")
    assert machine.restart_environ is not None
    assert machine.restart_environ["MINDSTELLA_TOKEN"] == SECRET_VALUE
    assert machine.restart_environ["MINDSTELLA_PORT"] == "18999"


@pytest.mark.parametrize(
    ("same", "called", "shown"),
    [pytest.param(False, ["server restart"], 1, id="old_code"), pytest.param(True, [], 2, id="same_code")],
)
def test_restart_when_current(
    machine: Machine, capsys: pytest.CaptureFixture[str], *, same: bool, called: list[str], shown: int
) -> None:
    """更新済みなら更新せず、同じコードなら再起動もしない（正常系）。"""
    # 準備
    machine.installed = machine.changed
    machine.running = {True: machine.changed, False: machine.before}[same]
    machine.write_unit(machine.running)
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    assert code == 0
    assert machine.called() == called
    assert capsys.readouterr().out.count(": skipped") == shown


@pytest.mark.parametrize(
    ("installed", "running", "shown", "snapshots"),
    [
        pytest.param(
            "before",
            "before",
            [
                "プラグインの更新: changed",
                "claude plugin update mindstella@mindstella --scope user --yes",
                "{更新後のフォルダ}/bin/mindstella server restart",
                "常駐サーバーの再起動: changed",
                "2 件",
                "秒",
            ],
            2,
            id="outdated",
        ),
        pytest.param(
            "changed",
            "before",
            ["プラグインの更新: skipped", "/bin/mindstella server restart", "常駐サーバーの再起動: changed", "2 件", "秒"],
            2,
            id="old_code",
        ),
        pytest.param(
            "changed",
            "changed",
            ["プラグインの更新: skipped", "常駐サーバーの再起動: skipped"],
            0,
            id="same_code",
        ),
    ],
)
def test_restart_when_dry_run(
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
    installed: str,
    running: str,
    shown: list[str],
    snapshots: int,
) -> None:
    """計画のみを出力する（正常系）。"""
    # 準備
    folders = {"before": machine.before, "changed": machine.changed}
    machine.installed, machine.running = folders[installed], folders[running]
    machine.write_unit(folders[running])
    taken: list[Path] = []
    # 実行
    code = reflection_restart.restart(_work(machine, snapshot=taken.append), ["--dry-run"])
    # 検証
    output = capsys.readouterr().out
    assert code == 0
    assert machine.called() == []
    assert not machine.record_file.exists()
    assert [one for one in ["restart_environ の引数: ok", *shown] if one not in output] == []
    assert taken == machine.workspaces[:snapshots]


def _fail_marketplace(machine: Machine) -> None:
    """マーケットプレイスの更新が失敗する。"""
    machine.marketplace = _completed(1, stderr="取得元へつながりません")


def _fail_update(machine: Machine) -> None:
    """プラグインの更新が失敗する。"""
    machine.update = _completed(1, stderr="更新できません")


def _time_out_update(machine: Machine) -> None:
    """プラグインの更新が時間切れになる。"""
    machine.update = _completed(124, stderr="200 秒までに終わりません")


def _keep_folder(machine: Machine) -> None:
    """更新しても、変更を含まないフォルダのまま。"""
    machine.updated = machine.before


def _update_to_unknown(machine: Machine) -> None:
    """更新後のフォルダの commit が、取得元にも無い。"""
    _git(machine.repo, "remote", "add", "origin", str(machine.repo))
    machine.updated = machine.add_plugin(UNKNOWN_COMMIT)


@pytest.mark.parametrize(
    ("arrange", "reason"),
    [
        pytest.param(_fail_marketplace, "取得元へつながりません", id="marketplace"),
        pytest.param(_fail_update, "更新できません", id="update"),
        pytest.param(_time_out_update, "200 秒までに終わりません", id="timeout"),
        pytest.param(_keep_folder, "変更を含みません", id="not_updated"),
        pytest.param(_update_to_unknown, UNKNOWN_COMMIT, id="unknown_commit"),
    ],
)
def test_restart_when_not_updated(
    machine: Machine,
    capsys: pytest.CaptureFixture[str],
    arrange: Callable[[Machine], None],
    reason: str,
) -> None:
    """更新できなければ再起動の前に止まる（異常系）。"""
    # 準備
    arrange(machine)
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    assert code == 1
    assert "server restart" not in machine.called()
    assert not machine.record_file.exists()
    assert reason in capsys.readouterr().err


def test_restart_when_resumed(machine: Machine) -> None:
    """前の実行が途中で止まった後は、前の記録を維持して起動する（正常系）。"""
    # 準備
    record = _write_record(machine, machine.before, machine.changed)
    machine.running = None
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    assert code == 0
    assert machine.record_file.read_text(encoding="utf-8") == record
    assert machine.called() == ["server restart"]


def test_restart_when_resumed_without_record(machine: Machine, capsys: pytest.CaptureFixture[str]) -> None:
    """待ち受けておらず、前の実行の記録も無ければ失敗にする（異常系）。"""
    # 準備
    machine.installed, machine.running = machine.changed, None
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    assert code == 1
    assert machine.called() == []
    assert capsys.readouterr().err.strip() != ""


@pytest.mark.parametrize(
    ("token", "expected", "called"),
    [
        pytest.param(SECRET_VALUE, 0, ["server restart"], id="same_env"),
        pytest.param("another-value", 1, [], id="changed_env"),
    ],
)
def test_restart_when_unit_overwritten(
    machine: Machine, capsys: pytest.CaptureFixture[str], token: str, expected: int, called: list[str]
) -> None:
    """ユニットのみが別のフォルダを指す場合は、環境変数が前の記録と同じときだけ、記録を維持して再起動する（正常系）。"""
    # 準備
    record = _write_record(machine, machine.before, machine.changed)
    machine.write_unit(machine.before, token)
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    assert code == expected
    assert machine.called() == called
    assert machine.record_file.read_text(encoding="utf-8") == record
    assert "another-value" not in capsys.readouterr().err


@pytest.mark.parametrize("code", [pytest.param(1, id="failed"), pytest.param(124, id="timeout")])
def test_restart_when_failed(machine: Machine, capsys: pytest.CaptureFixture[str], code: int) -> None:
    """再起動の失敗と時間切れ（異常系）。"""
    # 準備
    machine.restarted = _completed(code, stderr="起動できません")
    # 実行
    result = reflection_restart.restart(_work(machine), [])
    # 検証
    assert result == 1
    assert machine.record_file.is_file()
    assert "起動できません" in capsys.readouterr().err


def test_restart_when_total_timeout(
    machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """待ちの合計の上限で打ち切る（異常系）。"""
    # 準備（marketplace update だけ 5 秒眠る claude を、PATH の先頭に配置する）
    listing = tmp_path / "listing.json"
    listing.write_text(machine.listing(), encoding="utf-8")
    folder = tmp_path / "slow-bin"
    folder.mkdir()
    script = folder / "claude"
    script.write_text(f'#!/bin/sh\nif [ "$2" = "list" ]; then exec cat {listing}; fi\nexec sleep 5\n', encoding="utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(reflection_restart, "run_command", REAL_RUN_COMMAND)
    monkeypatch.setattr(reflection_restart, "TOTAL_TIMEOUT_SEC", 0.5)
    started = time.monotonic()
    # 実行
    code = reflection_restart.restart(_work(machine), [])
    # 検証
    captured = capsys.readouterr()
    assert code == 1
    assert time.monotonic() - started < 2.0
    assert "プラグインの更新: failed" in captured.out
    assert "全体の上限の 0.5 秒" in captured.err
    assert not machine.record_file.exists()


def _no_arguments() -> dict[str, str]:
    """引数を受け取らない、`restart_environ` の代わり。"""
    return {}


@pytest.mark.parametrize("argv", [pytest.param([], id="run"), pytest.param(["--dry-run"], id="dry_run")])
@pytest.mark.parametrize(
    ("restart_environ", "snapshot"),
    [
        pytest.param(_no_arguments, None, id="arguments"),
        pytest.param(ensure_server.restart_environ, _raise, id="snapshot"),
    ],
)
def test_restart_when_plan_failed(
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    restart_environ: Callable[..., dict[str, str]],
    snapshot: Callable[[Path], object] | None,
    argv: list[str],
) -> None:
    """計画の確認に失敗すれば、何も変えずに止まる（異常系）。"""
    # 準備
    machine.installed = machine.changed
    monkeypatch.setattr(ensure_server, "restart_environ", restart_environ)
    # 実行
    code = reflection_restart.restart(_work(machine, snapshot=snapshot), argv)
    # 検証
    assert code == 1
    assert machine.called() == []
    assert not machine.record_file.exists()
    assert capsys.readouterr().err.strip() != ""


# --- confirm ---


def test_confirm(machine: Machine, clock: Clock) -> None:
    """全て満たせば成功にする（正常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    machine.workspaces[1].rmdir()
    answers = iter(["移し替えが終わっていません", None])
    verified: list[Path] = []

    def verify(workspace: Path) -> str | None:
        """1 回目は理由、2 回目は None を返却する。"""
        verified.append(workspace)
        return next(answers)

    # 実行
    code = reflection_restart.confirm(_work(machine, verify=verify))
    # 検証
    assert code == 0
    assert verified == [machine.workspaces[0], machine.workspaces[0]]
    assert clock.slept == [reflection_restart.POLL_SEC]


def _satisfied(_workspace: Path) -> str | None:
    """条件を満たす。"""
    return None


def _unsatisfied(_workspace: Path) -> str | None:
    """条件を満たさない。"""
    return "移し替えが終わっていません"


def _raise_in_verify(_workspace: Path) -> str | None:
    """確認の処理の失敗。"""
    msg = "設定を読み込めません"
    raise ValueError(msg)


def _stop_reply(machine: Machine) -> None:
    """応答しない。"""
    machine.running = None


def _run_before(machine: Machine) -> None:
    """変更を含まないフォルダで待ち受けている。"""
    machine.running = machine.before
    machine.write_unit(machine.before)


def _point_unit_elsewhere(machine: Machine) -> None:
    """ユニットが別のフォルダを指している。"""
    machine.write_unit(machine.before)


def _change_env(machine: Machine) -> None:
    """環境変数の値が、記録と異なる。"""
    machine.write_unit(machine.changed, "another-value")


def _keep(_machine: Machine) -> None:
    """何も変えない。"""


# 全て満たす場合の、確認の結果
CONFIRMED = {
    "ユニットの環境変数": "ok",
    "待ち受け": "ok",
    "ユニットが起動するプラグイン": "ok",
    "動いているコード": "ok",
    "ワークスペースの読み取り": "ok",
    "ワークスペースの確認": "ok",
}


@pytest.mark.parametrize(
    ("arrange", "verify", "changes", "reason"),
    [
        pytest.param(
            _stop_reply,
            _satisfied,
            {
                "待ち受け": "failed",
                "ユニットが起動するプラグイン": "missing",
                "動いているコード": "missing",
                "ワークスペースの確認": "missing",
            },
            "応答しません",
            id="no_reply",
        ),
        pytest.param(
            _run_before,
            _satisfied,
            {"動いているコード": "failed", "ワークスペースの確認": "missing"},
            "変更を含みません",
            id="before",
        ),
        pytest.param(
            _point_unit_elsewhere,
            _satisfied,
            {"ユニットが起動するプラグイン": "failed"},
            "ユニットは",
            id="unit",
        ),
        pytest.param(
            _change_env, _satisfied, {"ユニットの環境変数": "failed"}, "MINDSTELLA_TOKEN", id="env"
        ),
        pytest.param(
            _keep,
            _unsatisfied,
            {"ワークスペースの確認": "failed"},
            "移し替えが終わっていません",
            id="verify",
        ),
        pytest.param(
            _keep,
            _raise_in_verify,
            {"ワークスペースの確認": "failed"},
            "ValueError: 設定を読み込めません",
            id="verify_raises",
        ),
    ],
)
def test_confirm_when_mismatched(
    machine: Machine,
    clock: Clock,
    capsys: pytest.CaptureFixture[str],
    arrange: Callable[[Machine], None],
    verify: Callable[[Path], str | None],
    changes: dict[str, str],
    reason: str,
) -> None:
    """1 つでも異なれば、依存しない判定を続けてから失敗にする（異常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    capsys.readouterr()
    arrange(machine)
    # 実行
    code = reflection_restart.confirm(_work(machine, verify=verify, read_check=_satisfied))
    # 検証
    captured = capsys.readouterr()
    assert code == 1
    assert _steps(captured.out) == {**CONFIRMED, **changes}
    assert reason in captured.out
    assert "another-value" not in captured.out + captured.err
    assert SECRET_VALUE not in captured.out + captured.err
    assert clock.now <= reflection_restart.TOTAL_TIMEOUT_SEC + reflection_restart.POLL_SEC


def test_confirm_when_not_reflected(
    machine: Machine, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    """反映の前では、待たずに全ての判定の行を出力する（異常系）。"""
    # 準備
    checked: list[Path] = []

    def read_check(workspace: Path) -> str | None:
        """確認したワークスペースを控える。"""
        checked.append(workspace)
        return None

    # 実行
    code = reflection_restart.confirm(_work(machine, verify=_unsatisfied, read_check=read_check))
    # 検証
    assert code == 1
    assert _steps(capsys.readouterr().out) == {
        "ユニットの環境変数": "skipped",
        "待ち受け": "ok",
        "ユニットが起動するプラグイン": "ok",
        "動いているコード": "failed",
        "ワークスペースの読み取り": "ok",
        "ワークスペースの確認": "missing",
    }
    assert checked == machine.workspaces
    assert clock.slept == []


def test_confirm_when_read_check_failed(
    machine: Machine, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    """読み取りの失敗は待たずに失敗にし、ワークスペースの確認を続ける（異常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    capsys.readouterr()
    # 実行
    code = reflection_restart.confirm(
        _work(machine, verify=_satisfied, read_check=_raise_in_verify)
    )
    # 検証
    output = capsys.readouterr().out
    assert code == 1
    assert _steps(output) == {**CONFIRMED, "ワークスペースの読み取り": "failed"}
    assert "ValueError: 設定を読み込めません" in output
    assert clock.slept == []


@pytest.mark.parametrize(
    ("arrange", "expected"),
    [
        pytest.param(
            _drop_unit,
            {
                "ユニットの設定": "failed",
                "ユニットの環境変数": "missing",
                "待ち受け": "failed",
                "ユニットが起動するプラグイン": "missing",
                "動いているコード": "missing",
            },
            id="no_unit",
        ),
        pytest.param(
            _corrupt_unit,
            {
                "ユニットの設定": "failed",
                "ユニットの環境変数": "missing",
                "待ち受け": "missing",
                "ユニットが起動するプラグイン": "missing",
                "動いているコード": "missing",
            },
            id="unreadable_unit",
        ),
    ],
)
def test_confirm_when_unit_unavailable(
    machine: Machine,
    clock: Clock,
    capsys: pytest.CaptureFixture[str],
    arrange: Callable[[Machine], None],
    expected: dict[str, str],
) -> None:
    """ユニットの設定が無ければ、応答を待たずに、残りの判定の行を出力する（異常系）。"""
    # 準備
    machine.running = None
    arrange(machine)
    # 実行
    code = reflection_restart.confirm(_work(machine))
    # 検証
    assert code == 1
    assert _steps(capsys.readouterr().out) == expected
    assert clock.slept == []


def test_confirm_when_record_corrupt(
    machine: Machine, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    """記録を読み込めなくても、待ち受けているワークスペースで確認を続ける（異常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    capsys.readouterr()
    machine.record_file.write_text("[]", encoding="utf-8")
    # 実行
    code = reflection_restart.confirm(_work(machine, verify=_satisfied, read_check=_satisfied))
    # 検証
    assert code == 1
    assert _steps(capsys.readouterr().out) == {
        **CONFIRMED,
        "前の状態の記録": "failed",
        "ユニットの環境変数": "missing",
    }
    assert clock.slept == []


@pytest.mark.parametrize(
    ("verify", "expected", "reason"),
    [pytest.param(_satisfied, 0, "", id="satisfied"), pytest.param(_unsatisfied, 1, "ws-1", id="unsatisfied")],
)
def test_confirm_when_no_record(
    machine: Machine,
    clock: Clock,
    capsys: pytest.CaptureFixture[str],
    verify: Callable[[Path], str | None],
    expected: int,
    reason: str,
) -> None:
    """再起動が不要だった作業は、環境変数の比較を飛ばして確認する（正常系）。"""
    # 準備
    machine.installed = machine.running = machine.changed
    machine.write_unit(machine.changed)
    verified: set[Path] = set()

    def record_and_verify(workspace: Path) -> str | None:
        """呼ばれたワークスペースを控えて確認する。"""
        verified.add(workspace)
        return verify(workspace)

    # 実行
    code = reflection_restart.confirm(_work(machine, verify=record_and_verify))
    # 検証
    captured = capsys.readouterr()
    assert code == expected
    assert "ユニットの環境変数: skipped" in captured.out
    assert reason in captured.out
    assert verified == set(machine.workspaces)


# --- rollback ---


@pytest.mark.parametrize(
    ("rolled_back", "called"),
    [pytest.param(False, 1, id="updated"), pytest.param(True, 0, id="previous")],
)
def test_rollback(machine: Machine, clock: Clock, *, rolled_back: bool, called: int) -> None:
    """前のフォルダで再起動してから書き戻す（正常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    machine.running = {True: machine.before, False: machine.changed}[rolled_back]
    restored: list[tuple[Path, object]] = []

    def restore(workspace: Path, kept: object) -> list[str]:
        """書き戻す値を控える。"""
        restored.append((workspace, kept))
        return ["config.yaml"]

    # 実行
    code = reflection_restart.rollback(_work(machine, restore=restore))
    # 検証
    command = [str(machine.changed / "bin" / "mindstella"), "server", "restart", "--plugin-dir", str(machine.before)]
    assert code == 0
    assert machine.calls == [command] * called
    assert restored == [(machine.workspaces[0], "ws-1"), (machine.workspaces[1], "ws-2")]


def test_rollback_when_no_record(machine: Machine, capsys: pytest.CaptureFixture[str]) -> None:
    """記録が無ければ失敗にする（異常系）。"""
    # 実行
    code = reflection_restart.rollback(_work(machine))
    # 検証
    assert code == 1
    assert machine.called() == []
    assert str(machine.record_file) in capsys.readouterr().err


def _raise_in_restore(_workspace: Path, _kept: object) -> list[str]:
    """書き戻しの処理の失敗。"""
    msg = "設定を書き込めません"
    raise ValueError(msg)


def test_rollback_when_restore_failed(
    machine: Machine, clock: Clock, capsys: pytest.CaptureFixture[str]
) -> None:
    """書き戻しの例外を失敗にする（異常系）。"""
    # 準備
    _write_record(machine, machine.before, machine.changed)
    # 実行
    code = reflection_restart.rollback(_work(machine, restore=_raise_in_restore))
    # 検証
    errors = capsys.readouterr().err
    assert code == 1
    assert "ws-1" in errors
    assert "設定を書き込めません" in errors


# --- find_installed_root ---


@pytest.mark.parametrize(
    ("scopes", "folder", "code", "expected"),
    [
        pytest.param(["project", "user"], "plugin", 0, "user", id="project_first"),
        pytest.param(["user"], "plugin", 0, "user", id="user_only"),
        pytest.param(["project"], "plugin", 0, None, id="project_only"),
        pytest.param(["user"], "missing", 0, None, id="no_folder"),
        pytest.param(["user"], "plugin", 1, None, id="command_failed"),
        pytest.param(["user"], "plugin", 124, None, id="timeout"),
    ],
)
def test_find_installed_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    scopes: list[str],
    folder: str,
    code: int,
    expected: str | None,
) -> None:
    """範囲で選ぶ（正常系）。"""
    # 準備
    paths = {"user": tmp_path / "user" / folder, "project": tmp_path / "project" / folder}
    (tmp_path / "user" / "plugin").mkdir(parents=True)
    (tmp_path / "project" / "plugin").mkdir(parents=True)
    rows = [{"id": "mindstella@mindstella", "scope": one, "installPath": str(paths[one])} for one in scopes]

    def run_command(_args: Sequence[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
        """決めた終了コードと一覧を返却する。"""
        assert timeout == pytest.approx(30.0, abs=5.0)
        return _completed(code, json.dumps(rows))

    monkeypatch.setattr(reflection_restart, "run_command", run_command)
    # 実行
    result = reflection_restart.find_installed_root(deadline=_deadline())
    # 検証
    assert result == {"user": paths["user"], None: None}[expected]


# --- needs_update ---


@pytest.mark.parametrize(
    ("position", "expected"),
    [
        pytest.param("HEAD~1", False, id="change"),
        pytest.param("HEAD", False, id="later"),
        pytest.param("HEAD~2", True, id="before"),
    ],
)
def test_needs_update(machine: Machine, position: str, *, expected: bool) -> None:
    """含むかを commit で判定する（正常系）。"""
    # 準備
    root = machine.root / "cache" / _git(machine.repo, "rev-parse", "--short=12", position)
    # 実行・検証
    assert reflection_restart.needs_update(_work(machine), root, deadline=_deadline()) is expected


def test_needs_update_when_not_committed(machine: Machine) -> None:
    """`index.yaml` を commit していなければ、更新が必要とみなす（正常系）。"""
    # 準備
    folder = machine.repo / "docs" / "pr" / "2" / "反映作業" / "再起動"
    folder.mkdir(parents=True)
    work = ReflectionWork(pr_number=2, name="再起動", folder=folder, snapshot=None, restore=None, verify=None)
    # 実行・検証
    assert reflection_restart.needs_update(work, machine.changed, deadline=_deadline()) is True


@pytest.fixture
def fetches(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """実行した `git fetch` を控える。"""
    made: list[list[str]] = []

    def run_command(args: Sequence[str], *, timeout: float, attempts: int = 1) -> subprocess.CompletedProcess[str]:
        """控えてから本物を実行する。"""
        made.append(list(args))
        return REAL_RUN_COMMAND(args, timeout=timeout, attempts=attempts)

    monkeypatch.setattr(reflection_restart, "run_command", run_command)
    return made


@pytest.fixture
def unfetched_root(machine: Machine) -> Path:
    """取得元だけにある commit の、プラグインのフォルダを返却する。"""
    origin = machine.root / "origin"
    _git(machine.root, "clone", "-q", str(machine.repo), str(origin))
    _git(origin, "config", "user.name", "test")
    _git(origin, "config", "user.email", "test@example.com")
    commit = _commit(origin, "newer.txt")
    _git(machine.repo, "remote", "add", "origin", str(origin))
    return machine.root / "cache" / commit


def test_needs_update_when_unknown_commit(
    machine: Machine, fetches: list[list[str]], unfetched_root: Path
) -> None:
    """ローカルに無い commit は、取得してから判定する（正常系）。"""
    # 実行
    result = reflection_restart.needs_update(_work(machine), unfetched_root, fetch=True, deadline=_deadline())
    # 検証
    assert result is False
    assert len(fetches) == 1


def test_needs_update_when_unknown_commit_not_fetched(
    machine: Machine, fetches: list[list[str]], unfetched_root: Path
) -> None:
    """ローカルに無い commit は、取得しない場合は更新が必要とみなす（正常系）。"""
    # 実行
    result = reflection_restart.needs_update(_work(machine), unfetched_root, deadline=_deadline())
    # 検証
    assert result is True
    assert fetches == []


def test_needs_update_when_commit_nowhere(
    machine: Machine, fetches: list[list[str]], unfetched_root: Path
) -> None:
    """取得元にも無い commit は判定できない（異常系）。"""
    # 準備
    root = unfetched_root.with_name(UNKNOWN_COMMIT)
    # 実行・検証
    with pytest.raises(ensure_server.CommitCheckError):
        reflection_restart.needs_update(_work(machine), root, fetch=True, deadline=_deadline())
    assert len(fetches) == 1


# --- update_plugin ---


def test_update_plugin(machine: Machine) -> None:
    """順に更新して、更新後のフォルダを返却する（正常系）。"""
    # 実行
    result = reflection_restart.update_plugin(_work(machine), deadline=_deadline())
    # 検証
    assert result == machine.changed
    assert machine.called() == ["plugin marketplace update", "plugin update"]
    assert machine.calls[1][-3:] == ["--scope", "user", "--yes"]


def test_update_plugin_when_not_changed(machine: Machine) -> None:
    """更新しても変更を含まなければ例外にする（異常系）。"""
    # 準備
    machine.updated = machine.before
    # 実行・検証
    with pytest.raises(PluginUpdateError, match=machine.before.name):
        reflection_restart.update_plugin(_work(machine), deadline=_deadline())


# --- run_command ---


def _lowest(low: float, _high: float) -> float:
    """範囲の最小の値を返却する、乱数の代わり。"""
    return low


@pytest.mark.parametrize(
    ("args", "code", "reason"),
    [
        pytest.param([sys.executable, "-c", "print('ok')"], 0, "", id="success"),
        pytest.param([sys.executable, "-c", "import sys; sys.exit('失敗')"], 1, "失敗", id="failed"),
        pytest.param([sys.executable, "-c", "import time; time.sleep(30)"], 124, "終わりません", id="timeout"),
        pytest.param(["mindstella-no-such-command"], 127, "mindstella-no-such-command", id="no_command"),
    ],
)
def test_run_command(args: list[str], code: int, reason: str) -> None:
    """終了コードと出力を返却する（正常系）。"""
    # 実行
    result = reflection_restart.run_command(args, timeout=2.0)
    # 検証
    assert result.returncode == code
    assert reason in result.stderr


@pytest.mark.parametrize(
    ("codes", "timeout", "expected", "runs", "slept"),
    [
        pytest.param([1, 0], 60.0, 0, 2, [2.0], id="second"),
        pytest.param([1, 1, 1], 60.0, 1, 3, [2.0, 4.0], id="never"),
        pytest.param([1], 1.0, 1, 1, [], id="no_time_left"),
    ],
)
def test_run_command_when_retried(
    monkeypatch: pytest.MonkeyPatch,
    clock: Clock,
    codes: list[int],
    timeout: float,
    expected: int,
    runs: int,
    slept: list[float],
) -> None:
    """失敗したら間隔を空けて再試行する（正常系）。"""
    # 準備
    remaining = iter(codes)
    executed: list[object] = []

    def run(args: object, **_options: object) -> subprocess.CompletedProcess[str]:
        """決めた終了コードを順に返却する。"""
        executed.append(args)
        return _completed(next(remaining))

    monkeypatch.setattr(reflection_restart.subprocess, "run", run)
    monkeypatch.setattr(reflection_restart.random, "uniform", _lowest)
    # 実行
    result = reflection_restart.run_command(["fetch"], timeout=timeout, attempts=3)
    # 検証
    assert result.returncode == expected
    assert len(executed) == runs
    assert clock.slept == slept
