"""check_env.py（依存の確認）の結合テスト。"""

from __future__ import annotations

import json
import shlex
import socket
import subprocess
import sys
from typing import TYPE_CHECKING, cast

import pytest

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import REPO_ROOT

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import FindOldPython, MakeVenv

# 依存の確認のスクリプト（起動スクリプトがシステムの python3 で起動する）
CHECK_ENV_SCRIPT = (
    REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts" / "check_env.py"
)

# 子プロセス 1 回を待つ上限秒数
COMMAND_TIMEOUT_SEC = 600

# 通信できるかを確認する先と待つ秒数
PYPI_HOST = "pypi.org"
PYPI_PORT = 443
NETWORK_TIMEOUT_SEC = 60

# 仮想環境を作ってライブラリを入れる（通信する）コマンド 1 本を待つ上限秒数
INSTALL_TIMEOUT_SEC = 600


def _skip_without_network() -> None:
    """PyPI へ通信できなければ、その場でテストを skip する。"""
    try:
        socket.create_connection((PYPI_HOST, PYPI_PORT), timeout=NETWORK_TIMEOUT_SEC).close()
    except OSError:
        pytest.skip("PyPI へ通信できない")


def _run_install_command(command: str) -> None:
    """`&&` でつないだそろえるコマンドを、シェルを通さずに 1 本ずつ実行する。"""
    for step in command.split(" && "):
        subprocess.run(shlex.split(step), check=True, timeout=INSTALL_TIMEOUT_SEC)


def _run_check_env(*args: str, python: str = sys.executable) -> subprocess.CompletedProcess[str]:
    """依存の確認を子プロセスで起動し、終了コードが 0 以外でも例外にせず返却する。"""
    return subprocess.run(
        [python, str(CHECK_ENV_SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=COMMAND_TIMEOUT_SEC,
        check=False,
    )


def _packages_by_name(payload: dict[str, object]) -> dict[str, dict[str, object]]:
    """出力のライブラリの一覧を、名前から引ける辞書にする。"""
    return {as_str(package["name"]): package for package in as_dicts(payload["packages"])}


def test_normal(make_venv: MakeVenv) -> None:
    """仮想環境に依存がそろっていて、起動する Python を返却する（正常系）。"""
    # 準備
    venv_dir = make_venv("venv")
    # 実行
    result = _run_check_env("--venv", str(venv_dir))
    # 検証
    assert result.returncode == 0
    payload = as_dict(cast("object", json.loads(result.stdout)))
    packages = _packages_by_name(payload)
    assert payload["venv"] == str(venv_dir.resolve())
    assert payload["venv_ok"] is True
    assert payload["python_ok"] is True
    assert packages["PyYAML"]["ok"] is True
    assert packages["jsonschema"]["ok"] is True
    assert packages["mcp"]["ok"] is True
    assert packages["sse-starlette"]["ok"] is True
    assert packages["Jinja2"]["ok"] is True
    assert payload["install"] is None
    # 返却された python_path で、全てのライブラリを読み込める
    imported = subprocess.run(
        [as_str(payload["python_path"]), "-c", "import yaml, jsonschema, mcp, sse_starlette, jinja2"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert imported.returncode == 0, imported.stderr


def test_error_when_venv_missing(tmp_path: Path) -> None:
    """仮想環境が無ければ、作って入れる 1 行のコマンドを返却する（異常系）。"""
    # 準備
    venv_dir = tmp_path / "new-venv"
    # 実行
    result = _run_check_env("--venv", str(venv_dir))
    # 検証
    assert result.returncode == 1
    payload = as_dict(cast("object", json.loads(result.stdout)))
    packages = _packages_by_name(payload)
    assert payload["venv_ok"] is False
    assert payload["python"] is None
    assert packages["PyYAML"]["installed"] is None
    assert packages["jsonschema"]["installed"] is None
    assert packages["mcp"]["installed"] is None
    assert packages["sse-starlette"]["installed"] is None
    assert packages["Jinja2"]["installed"] is None
    assert "-m venv" in as_str(payload["install"])
    assert str(venv_dir) in as_str(payload["install"])
    assert "PyYAML>=5.1" in as_str(payload["install"])
    assert "jsonschema>=4.18.0" in as_str(payload["install"])
    assert "mcp>=2.3.0" in as_str(payload["install"])
    assert "sse-starlette>=3.2.0" in as_str(payload["install"])
    assert "Jinja2>=3.1" in as_str(payload["install"])
    # そろえるコマンドをそのまま実行すると仮想環境ができ、もう一度確かめると全てそろっている
    _skip_without_network()
    _run_install_command(as_str(payload["install"]))
    again = _run_check_env("--venv", str(venv_dir))
    assert again.returncode == 0


def test_error_when_python_too_old(make_venv: MakeVenv, find_old_python: FindOldPython) -> None:
    """仮想環境の Python が下限より古ければ、構文エラーで落ちずに python_ok: false を返却する（異常系）。"""
    # 準備
    old_python = find_old_python()
    venv_dir = make_venv("old-venv", python=old_python, with_libraries=False)
    # 実行
    result = _run_check_env("--venv", str(venv_dir))
    # 検証
    assert result.returncode == 1
    assert "SyntaxError" not in result.stderr
    payload = as_dict(cast("object", json.loads(result.stdout)))
    assert payload["python_ok"] is False
    assert as_str(payload["python"]).startswith("3.")
    assert "--clear" in as_str(payload["install"])


def test_error_when_dependency_missing(make_venv: MakeVenv) -> None:
    """ライブラリを入れていない仮想環境で、足りないものと入れるコマンドを返却する（異常系）。"""
    # 準備
    venv_dir = make_venv("bare-venv", with_libraries=False)
    # 実行
    result = _run_check_env("--venv", str(venv_dir))
    # 検証
    assert result.returncode == 1
    payload = as_dict(cast("object", json.loads(result.stdout)))
    packages = _packages_by_name(payload)
    assert packages["PyYAML"]["installed"] is None
    assert packages["PyYAML"]["ok"] is False
    assert packages["jsonschema"]["installed"] is None
    assert packages["jsonschema"]["ok"] is False
    assert packages["mcp"]["installed"] is None
    assert packages["mcp"]["ok"] is False
    assert packages["sse-starlette"]["installed"] is None
    assert packages["sse-starlette"]["ok"] is False
    assert packages["Jinja2"]["installed"] is None
    assert packages["Jinja2"]["ok"] is False
    assert f'"{payload["python_path"]}" -m pip install' in as_str(payload["install"])
    assert "PyYAML>=5.1" in as_str(payload["install"])
    assert "jsonschema>=4.18.0" in as_str(payload["install"])
    assert "mcp>=2.3.0" in as_str(payload["install"])
    assert "sse-starlette>=3.2.0" in as_str(payload["install"])
    assert "Jinja2>=3.1" in as_str(payload["install"])
    assert "-m venv" not in as_str(payload["install"])


def test_error_when_base_python_too_old(tmp_path: Path, find_old_python: FindOldPython) -> None:
    """仮想環境が無く、check-env を動かす Python も下限より古ければ、実行しても修正されないコマンドを返却しない（異常系）。"""
    # 準備
    old_python = find_old_python()
    venv_dir = tmp_path / "new-venv"
    old_version = subprocess.run(
        [old_python, "-c", "import platform; print(platform.python_version())"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    # 実行
    result = _run_check_env("--venv", str(venv_dir), python=old_python)
    # 検証
    assert result.returncode == 1
    payload = as_dict(cast("object", json.loads(result.stdout)))
    assert payload["venv_ok"] is False
    assert payload["base_python_ok"] is False
    assert payload["base_python_version"] == old_version
    assert payload["install"] is None
