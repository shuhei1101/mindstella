"""スキル専用の仮想環境の Python のバージョンと、PyYAML・jsonschema・mcp・Jinja2 のバージョンを確認する。

依存が全て入る前のシステムの `python3` で起動するため、Python 3.8 で読み込める構文だけで書き込む。
使用方法（起動スクリプトが呼ぶ）:
  python3 check_env.py [--venv {仮想環境のフォルダ}]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

# 型の注釈だけで使用する（Python 3.8 の typing に TypeGuard が無いため、実行時は import しない）
import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import TypeGuard

# Python のバージョンの下限
MIN_PYTHON = (3, 12)

# 配布名 → バージョンの下限
REQUIREMENTS = {
    "PyYAML": "5.1",
    "jsonschema": "4.18.0",
    "mcp": "2.3.0",
    "sse-starlette": "3.2.0",
    "Jinja2": "3.1",
}

# 仮想環境の Python にバージョンを尋ねるときに待つ上限の環境変数
_PROBE_TIMEOUT_ENV = "MINDSTELLA_PYTHON_PROBE_TIMEOUT"

# 仮想環境の Python に `-c` で引き渡すコード。バージョンと配布名ごとのバージョン（無ければ null）を JSON で出す
PROBE_SCRIPT = "\n".join(
    [
        "import json, platform",
        "try:",
        "    from importlib.metadata import PackageNotFoundError, version",
        "except ImportError:",
        "    version = None",
        "found = {}",
        "for name in " + json.dumps(list(REQUIREMENTS)) + ":",
        "    if version is None:",
        "        found[name] = None",
        "        continue",
        "    try:",
        "        found[name] = version(name)",
        "    except PackageNotFoundError:",
        "        found[name] = None",
        'print(json.dumps({"python": platform.python_version(), "packages": found}))',
    ]
)


class _CheckEnvError(Exception):
    """依存の確認の結果を持つ例外の親。`main` がその結果を標準出力に出して終了コード 1 にする。"""

    def __init__(self, report: dict[str, object]) -> None:
        """メッセージと、依存の確認の結果を持つ。"""
        super().__init__("依存が足りません")
        self.report = report


class PythonVersionError(_CheckEnvError):
    """仮想環境の Python のバージョンが下限より古いか、バージョンを引けない。"""


class DependencyMissingError(_CheckEnvError):
    """ライブラリが無いか下限より古い。"""


class VenvNotFoundError(_CheckEnvError):
    """仮想環境の Python が無い。"""


def default_venv_dir() -> Path:
    """スキル専用の仮想環境のフォルダ（`~/.mindmap/venv`）を返却する。"""
    return Path.home() / ".mindmap" / "venv"


def venv_python_path(venv_dir: Path, os_name: str = os.name) -> Path:
    """仮想環境のフォルダから、その Python の場所を返却する。"""
    # Windows は Scripts/python.exe、それ以外は bin/python
    if os_name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def parse_version(text: str) -> tuple[int, ...]:
    """バージョンの文字列を、各部分の先頭の数字を並べた比べられる整数の組にする。"""
    numbers: list[int] = []
    for part in text.split("."):
        matched = re.match(r"[0-9]+", part)
        # 先頭が数字でない部分が出たらそこで打ち切る
        if matched is None:
            break
        numbers.append(int(matched.group(0)))
    return tuple(numbers)


def build_install_command(
    mode: str,
    missing: list[str],
    *,
    venv_dir: Path,
    base_python: str,
    os_name: str = os.name,
) -> str | None:
    """仮想環境とライブラリをそろえる 1 行のコマンドを作る。入れるものが無ければ None を返却する。"""
    # ライブラリだけ入れるときに入れるものが無ければ、コマンドは要らない
    if mode == "install" and not missing:
        return None
    steps: list[str] = []
    # 作る・作り直すときは、仮想環境を作るコマンドを先頭に配置する
    if mode == "create":
        steps.append(f'"{base_python}" -m venv "{venv_dir}"')
    elif mode == "recreate":
        steps.append(f'"{base_python}" -m venv --clear "{venv_dir}"')
    requirements = " ".join(f'"{name}>={REQUIREMENTS[name]}"' for name in missing)
    steps.append(f'"{venv_python_path(venv_dir, os_name)}" -m pip install {requirements}')
    return " && ".join(steps)


def probe_venv(
    python_path: Path,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    *,
    environ: Mapping[str, str] = os.environ,
) -> dict[str, object] | None:
    """仮想環境の Python を子プロセスで起動し、バージョンとライブラリのバージョンを受け取る。"""
    timeout = wait_limits.env_sec(environ, _PROBE_TIMEOUT_ENV)
    try:
        # 配列のまま引き渡して、シェルを通さない
        completed = run(
            [str(python_path), "-c", PROBE_SCRIPT],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        # 時間内に終わらない: 依存の不足と見分けられるよう、理由を示す
        limit = wait_limits.describe_env(timeout, _PROBE_TIMEOUT_ENV)
        print(f"[mindstella] 仮想環境の Python が応答しません: 時間切れ: {limit}", file=sys.stderr)
        return None
    except (OSError, subprocess.SubprocessError):
        # 起動できない: バージョンを引けない
        return None
    if completed.returncode != 0:
        return None
    try:
        probed = cast("object", json.loads(completed.stdout))
    except ValueError:
        # 出力を JSON として読み込めない
        return None
    return probed if _is_str_dict(probed) else None


def run_check_env(
    venv_dir: Path,
    probe: Callable[[Path], dict[str, object] | None] = probe_venv,
    *,
    base_python: str = sys.executable,
    base_version: tuple[object, ...] = tuple(sys.version_info),
) -> dict[str, object]:
    """仮想環境の Python のバージョンとライブラリのバージョンを確認し、足りなければ結果を持った例外を送出する。"""
    # 出力と、そろえるコマンドに使用するパスは絶対パスにする
    venv_dir = venv_dir.resolve()
    base_numbers = tuple(base_version)[:3]
    # 仮想環境を作る Python が下限以上か（古ければ作る・作り直すコマンドを返却できない）
    base_python_ok = base_numbers >= MIN_PYTHON
    python_path = venv_python_path(venv_dir)
    report: dict[str, object] = {
        "base_python": base_python,
        "base_python_version": ".".join(str(number) for number in base_numbers),
        "base_python_ok": base_python_ok,
        "venv": str(venv_dir),
        "python_path": str(python_path),
    }

    def _command(mode: str, missing: list[str]) -> str | None:
        """仮想環境を作る Python が下限以上のときだけ、そろえるコマンドを作る。"""
        if not base_python_ok:
            return None
        return build_install_command(mode, missing, venv_dir=venv_dir, base_python=base_python)

    # 仮想環境の Python が無い: 作って入れるコマンドを返却する
    if not python_path.exists():
        report.update(
            venv_ok=False,
            python=None,
            python_ok=False,
            packages=_package_rows({}),
            install=_command("create", list(REQUIREMENTS)),
        )
        raise VenvNotFoundError(report)

    report["venv_ok"] = True
    probed = probe(python_path)
    python = probed.get("python") if probed else None
    versions = probed.get("packages") if probed else None
    packages = _package_rows(versions if _is_str_dict(versions) else {})
    python_ok = isinstance(python, str) and parse_version(python) >= MIN_PYTHON
    report.update(python=python, python_ok=python_ok, packages=packages)

    # 仮想環境の Python が古い・バージョンを引けない: 作り直して入れるコマンドを返却する
    if not python_ok:
        report["install"] = _command("recreate", list(REQUIREMENTS))
        raise PythonVersionError(report)
    # ライブラリが無い・古い: 足りないものを入れるコマンドを返却する
    missing = [str(row["name"]) for row in packages if not row["ok"]]
    if missing:
        report["install"] = _command("install", missing)
        raise DependencyMissingError(report)
    report["install"] = None
    return report


def _package_rows(installed: dict[str, object]) -> list[dict[str, object]]:
    """配布名ごとに、下限・入っているバージョン・下限以上かを並べる。"""
    rows: list[dict[str, object]] = []
    for name, required in REQUIREMENTS.items():
        version = installed.get(name)
        rows.append(
            {
                "name": name,
                "required": required,
                "installed": version,
                "ok": isinstance(version, str) and parse_version(version) >= parse_version(required),
            }
        )
    return rows


def _is_str_dict(value: object) -> TypeGuard[dict[str, object]]:
    """JSON から読み込んだ値が、キーを全て文字列で持つオブジェクトか。値は `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    venv: Path


def main(argv: list[str] | None = None) -> int:
    """`--venv` を解釈して依存を確認し、結果を標準出力に出して終了コードを返却する。"""
    parser = argparse.ArgumentParser(description="スキル専用の仮想環境の依存を確かめる")
    parser.add_argument(
        "--venv", type=Path, default=default_venv_dir(), help="確かめる仮想環境のフォルダ"
    )
    args = parser.parse_args(argv, namespace=_CliArgs())
    try:
        report = run_check_env(args.venv)
    except (VenvNotFoundError, PythonVersionError, DependencyMissingError) as error:
        # 足りない: 結果（足りないものと入れるコマンド）を同じ構造で出して 1
        print(json.dumps(error.report, ensure_ascii=False))
        return 1
    except wait_limits.WaitLimitError as error:
        # 待ちの上限の環境変数が誤っている
        print(f"[mindstella] {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
