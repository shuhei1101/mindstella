"""移し替えの単体テストが共有する、手順・git・更新日時の補助。"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path
from typing import Literal, Protocol, cast

from mindstella.features.migration.migrator import MigrationStep
from mindstella.shared.versions import Version

# 手順の操作名（MigrationStep.op と同じ値）
type StepOp = Literal["rename_file", "move_dir", "delete", "rename_key", "set_default", "map_values", "call"]

# 手順に付けるバージョン（v0.3.0 の手順を試すので合わせる）
STEP_VERSION = Version(0, 3, 0)

# 手順の配置先（migrations/）のうち、1 つのバージョンのフォルダにある手順の名前
STEPS_FILE = "steps.yaml"


class MigrationScript(Protocol):
    """変えたパスを返却する変換のスクリプト。"""

    def migrate(self, root: Path, /) -> list[str]:
        """ワークスペースを変換し、変えたパスを返却する。"""
        ...


class ReportingMigrationScript(Protocol):
    """変えたパスと報告の行を返却する変換のスクリプト。"""

    def migrate(self, root: Path, /) -> tuple[list[str], list[str]]:
        """ワークスペースを変換し、変えたパスと報告の行を返却する。"""
        ...


def make_step(op: StepOp, args: dict[str, object], *, folder: Path | None = None) -> MigrationStep:
    """操作名と引数から、v0.3.0 の 1 番目の手順を作る。"""
    return MigrationStep(
        version=STEP_VERSION,
        index=1,
        op=op,
        args=args,
        folder=folder if folder is not None else Path("."),
    )


def snapshot_mtimes(root: Path) -> dict[str, int]:
    """フォルダの下の全てのファイルの更新日時（ナノ秒）を、相対パス → 更新日時で返却する。"""
    return {
        path.relative_to(root).as_posix(): path.stat().st_mtime_ns
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def run_git(cwd: Path, *args: str) -> str:
    """cwd で git を呼び、標準出力を返却する。失敗したら例外にする。"""
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return result.stdout


def init_git_repo(path: Path) -> None:
    """フォルダを作って git init し、コミットに要る作者を、そのリポジトリの設定に配置する。"""
    path.mkdir(parents=True, exist_ok=True)
    run_git(path, "init", "-q")
    run_git(path, "config", "user.name", "テスト")
    run_git(path, "config", "user.email", "test@example.com")
    run_git(path, "config", "commit.gpgsign", "false")


def load_migration_script(plugin_dir: Path, version: str, name: str) -> MigrationScript:
    """バージョンのフォルダにある変換のスクリプトを、`call` と同じように場所から読み込んで返却する。"""
    path = plugin_dir / "migrations" / version / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(
        f"migration_{version.replace('.', '_')}_{name}", path
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast("MigrationScript", module)
