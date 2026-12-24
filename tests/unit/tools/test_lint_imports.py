"""lint_imports.py（import-linter で scripts の依存の向きを検査する）の単体テスト。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

import lint_imports
from lint_imports import MISMATCH_EXIT_CODE, SCRIPTS_DIR, RootPackagesError

if TYPE_CHECKING:
    from collections.abc import Callable

# root_packages を a・b にした pyproject.toml
PYPROJECT_AB = '[tool.importlinter]\nroot_packages = ["a", "b"]\n'

# 食い違いが無い側の名前の並び
NO_NAMES: list[str] = []


def _make_repo(root: Path, pyproject: str | None, modules: list[str]) -> Path:
    """pyproject.toml と scripts/{モジュール}.py を持つリポジトリを作り、scripts のパスを返却する。"""
    if pyproject is not None:
        (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    scripts = root / SCRIPTS_DIR
    scripts.mkdir(parents=True)
    for module in modules:
        (scripts / f"{module}.py").write_text("", encoding="utf-8")
    return scripts


def test_read_root_packages(tmp_path: Path) -> None:
    """root_packages の並びを返却する（正常系）。"""
    # 準備
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[tool.importlinter]\nroot_packages = ["server", "store"]\n', encoding="utf-8")
    # 実行
    roots = lint_imports.read_root_packages(pyproject)
    # 検証
    assert roots == ["server", "store"]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="missing-file"),
        pytest.param("[tool.importlinter\n", id="broken-toml"),
        pytest.param('[tool.ruff]\nline-length = 120\n', id="no-importlinter"),
        pytest.param('[tool.importlinter]\nroot_packages = "server"\n', id="root-packages-string"),
    ],
)
def test_read_root_packages_error(text: str | None, tmp_path: Path) -> None:
    """参照できない指定は RootPackagesError（異常系）。"""
    # 準備
    pyproject = tmp_path / "pyproject.toml"
    if text is not None:
        pyproject.write_text(text, encoding="utf-8")
    # 実行・検証
    with pytest.raises(RootPackagesError, match=re.escape(str(pyproject))):
        lint_imports.read_root_packages(pyproject)


@pytest.mark.parametrize(
    ("modules", "roots", "expected"),
    [
        pytest.param(["a", "b"], ["b", "a"], (NO_NAMES, NO_NAMES), id="same"),
        pytest.param(["a", "new"], ["a"], (["new"], NO_NAMES), id="module-only"),
        pytest.param(["a"], ["a", "old"], (NO_NAMES, ["old"]), id="root-only"),
        pytest.param(["a", "new"], ["a", "old"], (["new"], ["old"]), id="both"),
    ],
)
def test_compare_modules(
    modules: list[str], roots: list[str], expected: tuple[list[str], list[str]]
) -> None:
    """食い違いを両方向で返却する（正常系）。"""
    # 実行
    result = lint_imports.compare_modules(modules, roots)
    # 検証
    assert result == expected


@pytest.mark.parametrize("returncode", [pytest.param(0, id="pass"), pytest.param(1, id="violation")])
def test_run_lint_imports(returncode: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """シンボリックリンクのパッケージを PYTHONPATH に入れて実行し、終了コードをそのまま返却する（正常系）。"""
    # 準備
    scripts = _make_repo(tmp_path, PYPROJECT_AB, ["a", "b"])
    calls: list[dict[str, object]] = []

    def fake_run(
        command: list[str], *, cwd: Path, env: dict[str, str], check: bool
    ) -> subprocess.CompletedProcess[str]:
        """呼ばれたときの引数と PYTHONPATH のフォルダの中を記録する。"""
        package_root = Path(env["PYTHONPATH"])
        calls.append(
            {
                "command": command,
                "cwd": Path(cwd),
                "package_root": package_root,
                "a_target": (package_root / "a" / "__init__.py").resolve(),
                "b_target": (package_root / "b" / "__init__.py").resolve(),
            }
        )
        return subprocess.CompletedProcess(command, returncode)

    monkeypatch.setattr(lint_imports.subprocess, "run", fake_run)
    # 実行
    result = lint_imports.run_lint_imports(scripts, ["a", "b"], root=tmp_path, args=["--no-cache"])
    # 検証
    assert result == returncode
    assert len(calls) == 1
    call = calls[0]
    assert call["command"] == ["lint-imports", "--no-cache"]
    assert call["cwd"] == tmp_path
    assert call["a_target"] == (scripts / "a.py").resolve()
    assert call["b_target"] == (scripts / "b.py").resolve()
    assert not Path(str(call["package_root"])).exists()


@pytest.mark.parametrize("returncode", [pytest.param(0, id="pass"), pytest.param(1, id="violation")])
def test_main(returncode: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """照合が合えば lint-imports の終了コードを返却する（正常系）。"""
    # 準備
    scripts = _make_repo(tmp_path, PYPROJECT_AB, ["a", "b"])
    calls: list[tuple[Path, list[str], Path, list[str]]] = []

    def fake_run_lint_imports(scripts_dir: Path, modules: list[str], *, root: Path, args: list[str]) -> int:
        """呼ばれた引数を記録して、決めた終了コードを返却する。"""
        calls.append((scripts_dir, sorted(modules), root, args))
        return returncode

    monkeypatch.setattr(lint_imports, "run_lint_imports", fake_run_lint_imports)
    # 実行
    result = lint_imports.main(["--root", str(tmp_path), "--verbose"])
    # 検証
    assert result == returncode
    assert calls == [(scripts, ["a", "b"], tmp_path, ["--verbose"])]


@pytest.mark.parametrize(
    ("pyproject", "modules", "message"),
    [
        pytest.param(PYPROJECT_AB, ["a", "b", "new"], "無い=['new']", id="module-only"),
        pytest.param('[tool.importlinter]\nroot_packages = ["a", "old"]\n', ["a"], "余分=['old']", id="root-only"),
    ],
)
def test_main_when_mismatch(
    pyproject: str,
    modules: list[str],
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """食い違えば lint-imports を呼ばずに 2 を返却する（異常系）。"""
    # 準備
    _make_repo(tmp_path, pyproject, modules)
    calls: list[list[str]] = []
    def fake_run_lint_imports(scripts_dir: Path, modules: list[str], *, root: Path, args: list[str]) -> int:
        """呼ばれた引数を記録する。"""
        calls.append(args)
        return 0

    monkeypatch.setattr(lint_imports, "run_lint_imports", fake_run_lint_imports)
    # 実行
    result = lint_imports.main(["--root", str(tmp_path)])
    # 検証
    assert result == MISMATCH_EXIT_CODE == 2
    assert message in capsys.readouterr().err
    assert calls == []


def _exit_zero(*_args: object, **_kwargs: object) -> int:
    """違反の無い lint-imports の終了コードを返却する。"""
    return 0


def _missing_lint_imports(*_args: object, **_kwargs: object) -> int:
    """lint-imports が PATH に無い。"""
    msg = "lint-imports"
    raise FileNotFoundError(msg)


@pytest.mark.parametrize(
    ("pyproject", "run", "message"),
    [
        pytest.param(None, _exit_zero, "pyproject.toml", id="no-pyproject"),
        pytest.param(PYPROJECT_AB, _missing_lint_imports, "lint-imports がありません", id="no-lint-imports"),
    ],
)
def test_main_error(
    pyproject: str | None,
    run: Callable[..., int],
    message: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """root_packages を参照できない・lint-imports が無いときは 2 を返却する（異常系）。"""
    # 準備
    _make_repo(tmp_path, pyproject, ["a", "b"])
    monkeypatch.setattr(lint_imports, "run_lint_imports", run)
    # 実行
    result = lint_imports.main(["--root", str(tmp_path)])
    # 検証
    assert result == MISMATCH_EXIT_CODE
    assert message in capsys.readouterr().err
