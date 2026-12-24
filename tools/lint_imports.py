"""scripts のモジュールの依存の向きを、import-linter の契約（pyproject.toml の [tool.importlinter]）で検査する。

scripts の各モジュールを一時フォルダの {モジュール名}/__init__.py（元のファイルへのシンボリックリンク）として見せ、
lint-imports を実行する。検査の前に、契約の root_packages と scripts/*.py の食い違いを照合する。

Usage:
# リポジトリの直下で依存の向きを検査する
python tools/lint_imports.py
# lint-imports へ引数を指定する
python tools/lint_imports.py --verbose
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import cast

# --scripts の既定（リポジトリの直下からのパス）
SCRIPTS_DIR = "plugins/mindstella/skills/mindmap/scripts"

# root_packages を参照できない・scripts/*.py と食い違う・lint-imports が無いときの終了コード（lint-imports の違反の 1 と分ける）
MISMATCH_EXIT_CODE = 2

# --root の既定（このファイルの 2 つ上のフォルダ）
_REPO_ROOT = Path(__file__).resolve().parents[1]

# 検査するモジュールのファイルの拡張子
_MODULE_SUFFIX = ".py"


class RootPackagesError(Exception):
    """pyproject.toml を参照できないか、[tool.importlinter] の root_packages が文字列の並びでない。"""


def read_root_packages(pyproject: Path) -> list[str]:
    """pyproject.toml の [tool.importlinter] の root_packages を返却する。"""
    try:
        config = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        msg = f"{pyproject} を参照できません: {error}"
        raise RootPackagesError(msg) from error
    # tool → importlinter → root_packages の順にたどる（途中が表でなければ None）
    roots: object = config
    for key in ("tool", "importlinter", "root_packages"):
        roots = cast("dict[str, object]", roots).get(key) if isinstance(roots, dict) else None
    items = cast("list[object]", roots) if isinstance(roots, list) else None
    names = [item for item in items or [] if isinstance(item, str)]
    # 文字列の並びでない（キーが無い・文字列・ほかの型の要素を持つ）
    if items is None or len(names) != len(items):
        msg = f"{pyproject} の [tool.importlinter] の root_packages が文字列の並びではありません"
        raise RootPackagesError(msg)
    return names


def compare_modules(modules: list[str], roots: list[str]) -> tuple[list[str], list[str]]:
    """root_packages に無いモジュールと、ファイルが無い root_packages を、それぞれ名前の順で返却する。"""
    missing = sorted(set(modules) - set(roots))
    extra = sorted(set(roots) - set(modules))
    return missing, extra


def run_lint_imports(scripts: Path, modules: list[str], *, root: Path, args: list[str]) -> int:
    """一時フォルダのパッケージで lint-imports を実行し、その終了コードを返却する。"""
    with tempfile.TemporaryDirectory(prefix="lint-imports-") as temp:
        package_root = Path(temp)
        # モジュールごとに {モジュール名}/__init__.py を元のファイルへのシンボリックリンクで作る
        for name in modules:
            package = package_root / name
            package.mkdir()
            (package / "__init__.py").symlink_to((scripts / f"{name}{_MODULE_SUFFIX}").resolve())
        # root_packages を一時フォルダのパッケージだけから import させる
        env = {**os.environ, "PYTHONPATH": str(package_root)}
        completed = subprocess.run(["lint-imports", *args], cwd=root, env=env, check=False)
        return completed.returncode


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    root: Path
    scripts: Path | None


def main(argv: list[str] | None = None) -> int:
    """root_packages と scripts/*.py を照合し、合えば lint-imports の終了コードを返却する。"""
    parser = argparse.ArgumentParser(
        description="scripts のモジュールの依存の向きを import-linter で検査する（残りの引数は lint-imports へ指定する）"
    )
    parser.add_argument(
        "--root", type=Path, default=_REPO_ROOT, help="リポジトリの直下（pyproject.toml を持つフォルダ）"
    )
    parser.add_argument(
        "--scripts", type=Path, default=None, help=f"検査するフォルダ（既定は {{root}}/{SCRIPTS_DIR}）"
    )
    options, rest = parser.parse_known_args(argv, namespace=_CliArgs())
    root = options.root
    scripts = options.scripts if options.scripts is not None else root / SCRIPTS_DIR

    # 1. 契約の root_packages を参照する
    try:
        roots = read_root_packages(root / "pyproject.toml")
    except RootPackagesError as error:
        print(error, file=sys.stderr)
        return MISMATCH_EXIT_CODE

    # 2. scripts/*.py と照合する
    modules = sorted(path.stem for path in scripts.glob(f"*{_MODULE_SUFFIX}"))
    missing, extra = compare_modules(modules, roots)
    # 食い違う: root_packages に無いモジュールは検査から漏れるため、lint-imports を呼ばずに止める
    if missing or extra:
        print(f"root_packages と scripts/*.py が食い違います: 無い={missing} 余分={extra}", file=sys.stderr)
        return MISMATCH_EXIT_CODE

    # 3. lint-imports で検査する
    try:
        return run_lint_imports(scripts, modules, root=root, args=rest)
    except FileNotFoundError:
        print("lint-imports がありません（requirements-dev.txt を入れてください）", file=sys.stderr)
        return MISMATCH_EXIT_CODE


if __name__ == "__main__":
    sys.exit(main())
