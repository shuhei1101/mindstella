"""mdmark_cli.py（Node.js の確認・mdmark の CLI の取得と削除・check の実行）の単体テスト。"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from mindstella.integrations.mdmark import mdmark_cli
from mindstella.integrations.mdmark.mdmark_cli import (
    CliFailedError,
    CliIssue,
    CliUnavailableError,
    MdmarkCli,
)

from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable

# 今の時刻の代わりに返却する UNIX 時刻の秒
NOW = 1_800_000_000.0

HOUR_SEC = 3600
DAY_SEC = 86400

# 取得したフォルダの中の、CLI の本体のパス
CLI_SCRIPT = Path("node_modules/@shuhei_nishikawa/mdmark/dist/cli.js")

# 取得したフォルダの中の、mdmark の package.json のパス
PACKAGE_JSON = Path("node_modules/@shuhei_nishikawa/mdmark/package.json")

VERSION = "0.17.2"

# 実行しない CLI（run を差し替えるため、パスは存在しなくてよい）
CLI = MdmarkCli(node="/bin/node", script=Path("/cli.js"))


def _completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:
    """子プロセスの結果を作る。"""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def _place_package(folder: Path, package: object) -> None:
    """フォルダに mdmark の package.json を配置する（文字列はそのまま書き込む）。"""
    path = folder / PACKAGE_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(package if isinstance(package, str) else json.dumps(package), encoding="utf-8")


def _place_cli(folder: Path, text: str = "cli") -> None:
    """フォルダに CLI の本体と、CLI を宣言する package.json を配置する。"""
    script = folder / CLI_SCRIPT
    script.parent.mkdir(parents=True)
    script.write_text(text, encoding="utf-8")
    _place_package(folder, {"bin": {"mdmark": "dist/cli.js"}})


def _place_version(state_root: Path, version: str, *, age_sec: int) -> Path:
    """最後の使用が age_sec 秒前のバージョンのフォルダを配置する。"""
    folder = state_root / "mdmark-cli" / version
    _place_cli(folder)
    os.utime(folder, (NOW - age_sec, NOW - age_sec))
    return folder


def _names(parent: Path) -> list[str]:
    """フォルダの直下の名前を、名前の順に返却する。"""
    return sorted(path.name for path in parent.iterdir())


class _FakeRun:
    """呼ばれた引数を記録し、`node --version` にはバージョンを、npm には取得の結果を返却する。"""

    def __init__(self, install: Callable[[Path], subprocess.CompletedProcess[str]] | None = None) -> None:
        """npm の呼び出しで一時のフォルダを受け取る関数を持つ。"""
        self.calls: list[list[str]] = []
        self.timeouts: list[object] = []
        self._install = install

    def __call__(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """コマンドの種類で結果を分ける。"""
        self.calls.append(args)
        self.timeouts.append(kwargs.get("timeout"))
        if args[1:] == ["--version"]:
            return _completed(stdout="v24.14.0\n")
        assert self._install is not None
        return self._install(Path(args[args.index("--prefix") + 1]))


def _install_cli(folder: Path) -> subprocess.CompletedProcess[str]:
    """一時のフォルダに CLI の本体を配置して成功する。"""
    _place_cli(folder)
    return _completed()


def _install_package_only(folder: Path) -> subprocess.CompletedProcess[str]:
    """CLI を宣言する package.json のみを配置し、CLI の本体は配置しない。"""
    _place_package(folder, {"bin": {"mdmark": "dist/cli.js"}})
    return _completed()


def _which(name: str) -> str | None:
    """全てのコマンドがある端末のパスを返却する。"""
    return f"/bin/{name}"


def test_prepare_cli(tmp_path: Path) -> None:
    """取得済みなら取得せず、最後の使用を更新する（正常系）。"""
    # 準備
    folder = _place_version(tmp_path, VERSION, age_sec=2 * DAY_SEC)
    run = _FakeRun()
    # 実行
    cli = mdmark_cli.prepare_cli(tmp_path, VERSION, which=_which, run=run, now=lambda: NOW)
    # 検証
    assert cli == MdmarkCli(node="/bin/node", script=folder / CLI_SCRIPT)
    assert run.calls == [["/bin/node", "--version"]]
    assert folder.stat().st_mtime == NOW


def test_prepare_cli_when_not_installed(tmp_path: Path) -> None:
    """取得して、使用していない古いバージョンのみを削除する（正常系）。"""
    # 準備
    _place_version(tmp_path, "0.17.0", age_sec=2 * DAY_SEC)
    _place_version(tmp_path, "0.17.1", age_sec=HOUR_SEC)
    # 実行
    cli = mdmark_cli.prepare_cli(
        tmp_path, VERSION, which=_which, run=_FakeRun(_install_cli), now=lambda: NOW
    )
    # 検証
    assert cli.script.is_file()
    assert _names(tmp_path / "mdmark-cli") == ["0.17.1", "0.17.2"]


@pytest.mark.parametrize(
    ("missing", "version", "reason"),
    [
        pytest.param("node", "v24.14.0", "node が見つかりません", id="no-node"),
        pytest.param("npm", "v24.14.0", "npm が見つかりません", id="no-npm"),
        pytest.param(None, "v22.1.0", "24 より古い", id="old-node"),
    ],
)
def test_prepare_cli_when_unavailable(
    tmp_path: Path, missing: str | None, version: str, reason: str
) -> None:
    """Node.js か npm を使用できない（異常系）。"""

    # 準備
    def which(name: str) -> str | None:
        """missing のコマンドのみ見つからない。"""
        return None if name == missing else f"/bin/{name}"

    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """決めたバージョンを返却する。"""
        return _completed(stdout=f"{version}\n")

    # 実行・検証
    with pytest.raises(CliUnavailableError, match=reason):
        mdmark_cli.prepare_cli(tmp_path, VERSION, which=which, run=run, now=lambda: NOW)
    assert not (tmp_path / "mdmark-cli").exists()


def test_prepare_cli_when_not_declared(tmp_path: Path) -> None:
    """CLI を宣言しないバージョンは、取得し直さずに理由を返却する（異常系）。"""

    # 準備
    def install(folder: Path) -> subprocess.CompletedProcess[str]:
        """bin を持たない package.json を配置する。"""
        _place_package(folder, {"name": "@shuhei_nishikawa/mdmark"})
        return _completed()

    run = _FakeRun(install)
    # 実行
    with pytest.raises(CliUnavailableError) as first:
        mdmark_cli.prepare_cli(tmp_path, VERSION, which=_which, run=run, now=lambda: NOW)
    with pytest.raises(CliUnavailableError) as second:
        mdmark_cli.prepare_cli(tmp_path, VERSION, which=_which, run=run, now=lambda: NOW)
    # 検証
    messages = [str(first.value), str(second.value)]
    assert [("v0.17.2" in message, "latest" in message) for message in messages] == [(True, True)] * 2
    assert [args[0] for args in run.calls].count("/bin/npm") == 1
    assert _names(tmp_path / "mdmark-cli") == [VERSION]


def _raising(error: Exception) -> Callable[..., subprocess.CompletedProcess[str]]:
    """呼ばれたら例外を送出する関数を作る。"""

    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """決めた例外を送出する。"""
        raise error

    return run


def _returning(result: subprocess.CompletedProcess[str]) -> Callable[..., subprocess.CompletedProcess[str]]:
    """決めた結果を返却する関数を作る。"""

    def run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """引数によらず同じ結果を返却する。"""
        return result

    return run


@pytest.mark.parametrize(
    "run",
    [
        pytest.param(_returning(_completed(returncode=1)), id="exit-1"),
        pytest.param(_returning(_completed(stdout="abc\n")), id="unreadable"),
        pytest.param(_raising(subprocess.TimeoutExpired("node", 2)), id="timeout"),
    ],
)
def test_prepare_cli_when_version_unreadable(
    tmp_path: Path, run: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """Node.js のバージョンを確認できない（異常系）。"""
    # 実行・検証
    with pytest.raises(CliFailedError, match="Node"):
        mdmark_cli.prepare_cli(tmp_path, VERSION, which=_which, run=run, now=lambda: NOW)


def test_install(tmp_path: Path) -> None:
    """バージョンを固定し、スクリプトを実行せずに取得する（正常系）。"""
    # 準備
    target = tmp_path / "mdmark-cli" / "0.17.3"
    run = _FakeRun(_install_cli)
    # 実行
    mdmark_cli._install(target, "/bin/npm", run=run)
    # 検証
    args = run.calls[0]
    assert args[:2] == ["/bin/npm", "install"]
    assert "--ignore-scripts" in args
    assert args[args.index("--") + 1 :] == ["@shuhei_nishikawa/mdmark@0.17.3"]
    assert run.timeouts == [wait_limits.sec("mdmark.install")]
    assert _names(target.parent) == ["0.17.3"]
    assert (target / CLI_SCRIPT).is_file()


def test_install_when_target_exists(tmp_path: Path) -> None:
    """取得の間に配置されたフォルダを使用する（正常系）。"""
    # 準備
    target = tmp_path / "mdmark-cli" / VERSION

    def install(folder: Path) -> subprocess.CompletedProcess[str]:
        """自分の取得が終わる前に、ほかの呼び出しが配置したことにする。"""
        _place_cli(folder, "mine")
        _place_cli(target, "other")
        return _completed()

    # 実行
    mdmark_cli._install(target, "/bin/npm", run=_FakeRun(install))
    # 検証
    assert (target / CLI_SCRIPT).read_text(encoding="utf-8") == "other"
    assert _names(target.parent) == [VERSION]


@pytest.mark.parametrize(
    ("run", "reason"),
    [
        pytest.param(_returning(_completed(returncode=1, stderr="npm error a\nnpm error b\n")), "npm error b", id="exit-1"),
        pytest.param(_raising(subprocess.TimeoutExpired("npm", 60)), "mdmark.install.timeout_sec", id="timeout"),
        pytest.param(_returning(_completed()), "package.json", id="no-package"),
        pytest.param(_FakeRun(_install_package_only), "cli.js", id="no-script"),
    ],
)
def test_install_when_failed(
    tmp_path: Path, run: Callable[..., subprocess.CompletedProcess[str]], reason: str
) -> None:
    """失敗しても一時のフォルダを残さない（異常系）。"""
    # 準備
    target = tmp_path / "mdmark-cli" / VERSION
    # 実行・検証
    with pytest.raises(CliFailedError, match=reason):
        mdmark_cli._install(target, "/bin/npm", run=run)
    assert _names(target.parent) == []


def test_remove_unused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """削除に失敗しても続ける（正常系）。"""
    # 準備
    broken = _place_version(tmp_path, "0.17.0", age_sec=2 * DAY_SEC)
    _place_version(tmp_path, "0.17.1", age_sec=2 * DAY_SEC)
    rmtree = shutil.rmtree

    def _rmtree(path: Path) -> None:
        """0.17.0 のみ削除できない。"""
        if Path(path) == broken:
            raise PermissionError(13, "権限がありません")
        rmtree(path)

    monkeypatch.setattr(mdmark_cli.shutil, "rmtree", _rmtree)
    # 実行
    with caplog.at_level(logging.WARNING):
        mdmark_cli._remove_unused(tmp_path / "mdmark-cli", keep=VERSION, now=NOW)
    # 検証
    assert _names(tmp_path / "mdmark-cli") == ["0.17.0"]
    assert [record.getMessage() for record in caplog.records] == [
        "mindstella.mdmark_cli.remove_failed folder=0.17.0 reason=[Errno 13] 権限がありません"
    ]


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        pytest.param(_completed(stdout="ずれ 0 件\n"), [], id="no-issue"),
        pytest.param(
            _completed(returncode=1, stdout="-:3: syntax_warning: a: b\nずれ 1 件\n"),
            [CliIssue(file="-", line=3, kind="syntax_warning", message="a: b")],
            id="text",
        ),
        pytest.param(
            _completed(returncode=1, stdout="docs/A-1.mark.md:2: include_target_missing: x\nずれ 1 件\n"),
            [CliIssue(file="docs/A-1.mark.md", line=2, kind="include_target_missing", message="x")],
            id="config",
        ),
    ],
)
def test_run_cli_check(
    tmp_path: Path, result: subprocess.CompletedProcess[str], expected: list[CliIssue]
) -> None:
    """報告された行を読み込む（正常系）。"""
    # 準備
    calls: list[tuple[list[str], dict[str, object]]] = []

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """引数を記録し、決めた結果を返却する。"""
        calls.append((args, kwargs))
        return result

    # 実行
    issues = mdmark_cli.run_cli_check(
        CLI, ["--text", "-"], cwd=tmp_path, timeout_sec=2, stdin="# a\n", run=run
    )
    # 検証
    assert issues == expected
    args, kwargs = calls[0]
    assert args == ["/bin/node", "--no-warnings", "/cli.js", "check", "--text", "-"]
    assert (kwargs["input"], kwargs["cwd"], kwargs["timeout"]) == ("# a\n", tmp_path, 2)


@pytest.mark.parametrize(
    ("run", "reason"),
    [
        pytest.param(_raising(subprocess.TimeoutExpired("node", 2)), "2", id="timeout"),
        pytest.param(_raising(OSError("起動できません")), "起動できません", id="os-error"),
        pytest.param(_returning(_completed(returncode=2, stderr="壊れています\n")), "壊れています", id="exit-2"),
        pytest.param(
            _returning(_completed(returncode=1, stdout="mdmark.config.yaml:build: schema: 誤り\nずれ 1 件\n")),
            "schema: 誤り",
            id="no-line",
        ),
    ],
)
def test_run_cli_check_when_failed(
    tmp_path: Path, run: Callable[..., subprocess.CompletedProcess[str]], reason: str
) -> None:
    """点検を終えられない（異常系）。"""
    # 実行・検証
    with pytest.raises(CliFailedError, match=reason) as exc_info:
        mdmark_cli.run_cli_check(CLI, ["--text", "-"], cwd=tmp_path, timeout_sec=2, run=run)
    assert cast("str", exc_info.value.args[0]).startswith("mdmark の点検に失敗しました: ")


@pytest.mark.parametrize(
    ("package", "expected"),
    [
        pytest.param({"bin": {"mdmark": "dist/cli.js"}}, True, id="declared"),
        pytest.param({"bin": {"other": "a.js"}}, False, id="other"),
        pytest.param({"bin": "a.js"}, False, id="text"),
        pytest.param({}, False, id="missing"),
    ],
)
def test_declares_cli(tmp_path: Path, package: dict[str, object], *, expected: bool) -> None:
    """bin の mdmark の有無で決まる（正常系）。"""
    # 準備
    _place_package(tmp_path, package)
    # 実行
    result = mdmark_cli._declares_cli(tmp_path)
    # 検証
    assert result is expected


@pytest.mark.parametrize("package", [pytest.param("{", id="syntax"), pytest.param([], id="list")])
def test_declares_cli_when_unreadable(tmp_path: Path, package: object) -> None:
    """参照できない package.json は失敗にする（異常系）。"""
    # 準備
    _place_package(tmp_path, package)
    # 実行・検証
    with pytest.raises(CliFailedError, match=r"package\.json"):
        mdmark_cli._declares_cli(tmp_path)
