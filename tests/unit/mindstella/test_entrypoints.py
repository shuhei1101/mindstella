"""entrypoints/（フック・起動スクリプト・ユニットがファイルのパスで起動するスクリプト）の単体テスト。"""

from __future__ import annotations

import ast
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

# 起動専用のスクリプトを、起動せずに読み込む Python のコード（引数はスクリプトのパス）
LOAD_CODE = "import runpy, sys; runpy.run_path(sys.argv[1], run_name='loaded')"

# 依存が全て入る前のシステムの Python で起動するスクリプト
SYSTEM_PYTHON_ENTRIES = ["ensure_server", "session_hook", "inject_session", "check_env", "register"]

# スキル専用の仮想環境の Python で起動するスクリプト
VENV_ENTRIES = ["server", "resume_fallback", "reset_unread", "launch"]

# システムの Python で起動するスクリプトが読み込む、パッケージのファイル
SYSTEM_PYTHON_MODULES = [
    "__init__",
    "launch/__init__",
    "launch/check_env",
    "launch/ensure_server",
    "launch/register",
    "launch/session_hook",
    "shared/__init__",
    "shared/config_defaults",
    "shared/inject_session",
    "shared/plugin_paths",
    "shared/ports",
    "shared/wait_limits",
]


def _load(plugin_dir: Path, name: str, cwd: Path, *options: str) -> subprocess.CompletedProcess[str]:
    """パッケージを import の起点に持たない別のプロセスで、起動専用のスクリプトを読み込む。"""
    return subprocess.run(
        [sys.executable, *options, "-c", LOAD_CODE, str(plugin_dir / "entrypoints" / f"{name}.py")],
        cwd=cwd,
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize("name", SYSTEM_PYTHON_ENTRIES)
def test_load_entry_without_site(plugin_dir: Path, tmp_path: Path, name: str) -> None:
    """システムの Python で起動するスクリプトは、外部ライブラリの無い Python でも読み込める（正常系）。"""
    # 実行
    completed = _load(plugin_dir, name, tmp_path, "-S")
    # 検証
    assert (completed.returncode, completed.stderr) == (0, "")


@pytest.mark.parametrize("name", VENV_ENTRIES)
def test_load_entry(plugin_dir: Path, tmp_path: Path, name: str) -> None:
    """仮想環境の Python で起動するスクリプトは、別のフォルダから起動しても読み込める（正常系）。"""
    # 実行
    completed = _load(plugin_dir, name, tmp_path)
    # 検証
    assert (completed.returncode, completed.stderr) == (0, "")


def test_entry_files(plugin_dir: Path) -> None:
    """起動専用のスクリプトの一覧が、フォルダのファイルと一致する（正常系）。"""
    # 実行
    names = sorted(path.stem for path in (plugin_dir / "entrypoints").glob("*.py"))
    # 検証
    assert names == sorted([*SYSTEM_PYTHON_ENTRIES, *VENV_ENTRIES])


@pytest.mark.parametrize(
    "relative",
    [
        *(f"entrypoints/{name}.py" for name in SYSTEM_PYTHON_ENTRIES),
        *(f"src/mindstella/{name}.py" for name in SYSTEM_PYTHON_MODULES),
    ],
)
def test_parse_when_old_syntax(plugin_dir: Path, relative: str) -> None:
    """システムの Python で読み込むファイルは、Python 3.8 の構文で記載してある（正常系）。"""
    # 準備
    source = (plugin_dir / relative).read_text(encoding="utf-8")
    # 実行
    tree = ast.parse(source, feature_version=(3, 8))
    # 検証
    assert ast.get_docstring(tree)
