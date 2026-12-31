"""mdmark の CLI の用意（Node.js の確認・npm からの取得・使用していないバージョンの削除）と、`check` の実行。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mindstella.integrations.mdmark.mdmark_ref import MDMARK_NPM_PACKAGE
from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

_logger = logging.getLogger("mdmark_cli")

# 状態のフォルダの直下の、CLI をバージョンごとに配置するフォルダの名前
CLI_DIR = "mdmark-cli"

# mdmark の CLI が求める Node.js のメジャーバージョンの下限
NODE_MIN_MAJOR = 24

# 最後の使用からこの秒数を過ぎたバージョンを削除する（実行中の commit が使用しているバージョンを削除しない長さ）
UNUSED_VERSION_SEC = 86400

# 取得したフォルダの中の、CLI の本体のパス
_CLI_SCRIPT = Path("node_modules", MDMARK_NPM_PACKAGE, "dist", "cli.js")

# 取得したフォルダの中の、mdmark の package.json のパスと、CLI を宣言する bin のキー
_PACKAGE_JSON = Path("node_modules", MDMARK_NPM_PACKAGE, "package.json")
_BIN_NAME = "mdmark"

# `node --version` の出力
_NODE_VERSION = re.compile(r"v(\d+)\.\d+\.\d+")

# `check` が警告ごとに出す行（`{パス}:{行}: {種類}: {内容}`）
_ISSUE_LINE = re.compile(r"(?P<file>.+?):(?P<line>[0-9]+): (?P<kind>[a-z_]+): (?P<message>.*)")

# `check` が警告を 1 件以上報告したときの終了コード
_ISSUES_FOUND = 1


@dataclass(frozen=True, slots=True, kw_only=True)
class MdmarkCli:
    """実行できる mdmark の CLI。"""

    # `node` のパス
    node: str
    # 取得した `dist/cli.js` のパス
    script: Path


@dataclass(frozen=True, slots=True, kw_only=True)
class CliIssue:
    """`check` が報告した 1 行。"""

    # 設定ファイルのフォルダからのパス（`--text` は `-`）
    file: str
    # 1 始まりの行
    line: int
    # 警告の種類（`syntax_warning` など）
    kind: str
    # 内容と修正方法
    message: str


class CliUnavailableError(Exception):
    """`node`・`npm` のどちらかが無いか、Node.js が古いか、取得したバージョンが CLI を宣言しない。メッセージに理由を持つ。"""


class CliFailedError(Exception):
    """CLI の取得か `check` が、失敗・時間切れ・読み込めない出力で終わった。メッセージに理由を持つ。"""


def prepare_cli(
    state_root: Path,
    version: str,
    *,
    which: Callable[[str], str | None] = shutil.which,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    now: Callable[[], float] = time.time,
) -> MdmarkCli:
    """Node.js を確認し、指定したバージョンの CLI が無ければ取得して返却する。"""
    node = _require_command("node", which)
    npm = _require_command("npm", which)
    _check_node_version(node, run)
    target = state_root / CLI_DIR / version
    current = now()
    # 取得済み: フォルダの更新日時を最後の使用にする
    if (target / _PACKAGE_JSON).is_file():
        os.utime(target, (current, current))
    else:
        _install(target, npm, run=run)
        _remove_unused(target.parent, keep=version, now=current)
    # CLI を宣言しない: 取得したフォルダを残し、次の呼び出しで取得し直さない
    if not _declares_cli(target):
        msg = (
            f"mdmark v{version} は CLI を宣言していないため点検できません"
            "（設定の mdmark.version に latest を指定すると点検できます）"
        )
        raise CliUnavailableError(msg)
    return MdmarkCli(node=node, script=target / _CLI_SCRIPT)


def _declares_cli(folder: Path) -> bool:
    """取得したフォルダの mdmark の package.json が、CLI を宣言するかを返却する。"""
    try:
        package = cast("object", json.loads((folder / _PACKAGE_JSON).read_text(encoding="utf-8")))
    except (OSError, ValueError) as error:
        raise _package_unreadable(str(error)) from error
    if not isinstance(package, dict):
        reason = "最上位がオブジェクトではありません"
        raise _package_unreadable(reason)
    declared = cast("dict[str, object]", package).get("bin")
    return isinstance(declared, dict) and _BIN_NAME in declared


def _package_unreadable(reason: str) -> CliFailedError:
    """package.json を参照できない失敗を作る。"""
    return _install_failed(f"package.json を参照できません（{reason}）")


def _require_command(name: str, which: Callable[[str], str | None]) -> str:
    """コマンドのパスを返却する。無ければ CliUnavailableError を送出する。"""
    path = which(name)
    if path is None:
        msg = f"{name} が見つかりません"
        raise CliUnavailableError(msg)
    return path


def _check_node_version(node: str, run: Callable[..., subprocess.CompletedProcess[str]]) -> None:
    """Node.js のメジャーバージョンが下限以上かを確認する。"""
    try:
        result = run(
            [node, "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=wait_limits.sec("mdmark.node"),
        )
    except subprocess.TimeoutExpired as error:
        msg = f"Node.js のバージョンを確認できません: 時間切れ: {wait_limits.describe('mdmark.node')}"
        raise CliFailedError(msg) from error
    except OSError as error:
        msg = f"Node.js のバージョンを確認できません: {error}"
        raise CliFailedError(msg) from error
    text = result.stdout.strip()
    matched = _NODE_VERSION.fullmatch(text) if result.returncode == 0 else None
    # 失敗したか、バージョンの形式でない
    if matched is None:
        msg = f"Node.js のバージョンを確認できません: {text or _last_line(result.stderr)}"
        raise CliFailedError(msg)
    if int(matched[1]) < NODE_MIN_MAJOR:
        msg = f"Node.js {text} は {NODE_MIN_MAJOR} より古いため使用できません"
        raise CliUnavailableError(msg)


def _install(target: Path, npm: str, *, run: Callable[..., subprocess.CompletedProcess[str]]) -> None:
    """一時のフォルダに npm で取得し、バージョンのフォルダへ改名する。"""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        # 重なった呼び出しが同じフォルダへ書き込まないよう、呼び出しごとに分ける
        temp = Path(tempfile.mkdtemp(prefix=f"{target.name}.", dir=target.parent))
    except OSError as error:
        raise _install_failed(str(error)) from error
    try:
        _run_install(temp, npm, target.name, run)
        temp.rename(target)
    except OSError as error:
        # 改名先に配置済み: 取得の間にほかの呼び出しが配置したものを使用する
        if not (target / _PACKAGE_JSON).is_file():
            raise _install_failed(str(error)) from error
    finally:
        # 改名できていれば、一時のフォルダは無い
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)


def _run_install(
    temp: Path, npm: str, version: str, run: Callable[..., subprocess.CompletedProcess[str]]
) -> None:
    """一時のフォルダに、mdmark と依存を取得する。"""
    try:
        result = run(
            [
                npm,
                "install",
                "--prefix",
                str(temp),
                "--ignore-scripts",
                "--no-audit",
                "--no-fund",
                "--",
                f"{MDMARK_NPM_PACKAGE}@{version}",
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=wait_limits.sec("mdmark.install"),
        )
    except subprocess.TimeoutExpired as error:
        reason = f"時間切れ: {wait_limits.describe('mdmark.install')}"
        raise _install_failed(reason) from error
    if result.returncode != 0:
        raise _install_failed(_last_line(result.stderr) or f"終了コード {result.returncode}")
    # 配布物の構成が変わった（CLI を宣言しないバージョンは、本体が無くても取得できたものとして扱う）
    if not (temp / _PACKAGE_JSON).is_file():
        reason = f"{_PACKAGE_JSON.as_posix()} がありません"
        raise _install_failed(reason)
    if _declares_cli(temp) and not (temp / _CLI_SCRIPT).is_file():
        reason = f"{_CLI_SCRIPT.as_posix()} がありません"
        raise _install_failed(reason)


def _install_failed(reason: str) -> CliFailedError:
    """取得に失敗したことを表す例外を作る。"""
    return CliFailedError(f"mdmark の CLI を取得できません: {reason}")


def _remove_unused(parent: Path, *, keep: str, now: float) -> None:
    """最後の使用から UNUSED_VERSION_SEC を過ぎたフォルダ（異常終了で残った一時のフォルダを含む）を削除する。"""
    for folder in sorted(parent.iterdir()):
        try:
            if folder.name == keep or now - folder.stat().st_mtime <= UNUSED_VERSION_SEC:
                continue
            shutil.rmtree(folder)
        except OSError as error:
            # 削除できない: 点検は続け、次に取得したときに再び削除する
            _logger.warning(
                "mindstella.mdmark_cli.remove_failed folder=%s reason=%s",
                folder.name,
                error,
                extra={"folder": folder.name, "reason": str(error)},
            )


def run_cli_check(
    cli: MdmarkCli,
    args: Sequence[str],
    *,
    cwd: Path,
    timeout_sec: float,
    stdin: str = "",
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> list[CliIssue]:
    """CLI の `check` を呼び、報告された行を返却する。"""
    try:
        result = run(
            # 配布物の package.json が type を持たないことの警告を出させない
            [cli.node, "--no-warnings", str(cli.script), "check", *args],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            cwd=cwd,
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired as error:
        reason = f"{timeout_sec:.1f} 秒で終わりませんでした"
        raise _check_failed(reason) from error
    except OSError as error:
        raise _check_failed(str(error)) from error
    # 警告が無い
    if result.returncode == 0:
        return []
    if result.returncode != _ISSUES_FOUND:
        raise _check_failed(_last_line(result.stderr) or f"終了コード {result.returncode}")
    issues = [
        CliIssue(
            file=matched["file"],
            line=int(matched["line"]),
            kind=matched["kind"],
            message=matched["message"],
        )
        for matched in map(_ISSUE_LINE.fullmatch, result.stdout.splitlines())
        if matched is not None
    ]
    # 設定ファイルの誤りなど、行を持たない報告（最後の行は件数のため、最初の行を理由にする）
    if not issues:
        raise _check_failed(result.stdout.strip().partition("\n")[0] or _last_line(result.stderr))
    return issues


def _check_failed(reason: str) -> CliFailedError:
    """`check` を終えられなかったことを表す例外を作る。"""
    return CliFailedError(f"mdmark の点検に失敗しました: {reason}")


def _last_line(text: str) -> str:
    """空行を除いた最後の行を返却する（無ければ空文字）。"""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""
