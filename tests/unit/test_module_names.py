"""モジュール構成（docs/module/）の名前と container を、コードで定義した公開する名前と突き合わせる単体テスト。"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from enum import StrEnum
from pathlib import Path
from typing import NamedTuple, cast

import pytest
import yaml

from json_values import as_dict, as_dicts, as_str, as_strs, is_dict

# このファイルを基準にしたリポジトリの直下（tests/unit の 2 つ上）
REPO_ROOT = Path(__file__).resolve().parents[2]
MODULE_DOCS_DIR = REPO_ROOT / "docs" / "module"
SKILL_DIR = REPO_ROOT / "plugins" / "mindstella" / "skills" / "mindmap"
FRONTEND_SRC_DIR = REPO_ROOT / "frontend" / "src"
TS_NAMES_SCRIPT = Path(__file__).with_name("module_names_ts.mjs")
ALLOWLIST_PATH = Path(__file__).with_name("module_names_allowlist.yaml")

# 突き合わせるモジュール構成の要素の配列（styles は CSS のため対象にしない）
ELEMENT_KEYS = (
    "data_models",
    "enums",
    "classes",
    "constants",
    "functions",
    "function_types",
    "components",
    "stores",
)
# コードがまだ無い・既に無いことを表す要素の status
SKIPPED_STATUSES = frozenset({"planned", "removed"})
PYTHON_SUFFIX = ".py"
TS_SUFFIXES = frozenset({".ts", ".tsx", ".mjs"})
# frontend/src のうち突き合わせない TS（テスト・ストーリー・型宣言・生成したファイル）
TS_EXCLUDED_PATTERN = re.compile(r"(\.test\.tsx?|\.stories\.tsx?|\.d\.ts|\.gen\.ts)$")
TS_GENERATED_DIR = FRONTEND_SRC_DIR / "shared" / "api" / "generated"


class Kind(StrEnum):
    """設計書とコードのずれの種類。"""

    # コードで公開しているのに、その container の設計書に名前が無い
    MISSING_IN_DOC = "missing_in_doc"
    # 設計書にあるのに、どのコードも定義していない
    MISSING_IN_CODE = "missing_in_code"
    # 設計書にあるのに、container と違うファイルで定義している
    CONTAINER_MISMATCH = "container_mismatch"


class Mismatch(NamedTuple):
    """設計書とコードのずれ 1 件（許可リストの 1 行と同じ組）。"""

    file: str
    name: str
    kind: str


def _doc_name(name: str, container: str) -> str:
    """設計書の name を、コードのトップレベルの名前に合わせて返却する。

    `{モジュール}.{名前}` は `{名前}`、`{クラス}.{メソッド}` は `{クラス}` として扱う。
    """
    parts = name.split(".")
    # 先頭が container のモジュール名か（`store.EDITS_FILE` のような記載）
    if len(parts) > 1 and parts[0] == Path(container).name.split(".")[0]:
        # モジュール名: 除外して残りの先頭を名前にする
        parts = parts[1:]
    return parts[0]


def _doc_entries() -> set[tuple[str, str]]:
    """モジュール構成の要素の (container, 名前) を全て返却する。"""
    entries: set[tuple[str, str]] = set()
    for path in sorted(MODULE_DOCS_DIR.glob("*.yaml")):
        doc = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
        # index.yaml など要素の配列を持たないファイルは対象にしない
        if not is_dict(doc):
            continue
        for key in ELEMENT_KEYS:
            for element in as_dicts(doc.get(key) or []):
                # コードがまだ無い・既に無い要素は突き合わせない
                if element.get("status") in SKIPPED_STATUSES:
                    continue
                container = as_str(element["container"])
                entries.add((container, _doc_name(as_str(element["name"]), container)))
    return entries


class FileNames(NamedTuple):
    """1 つのファイルのトップレベルで定義した名前と、そのうち公開する名前。"""

    defined: set[str]
    public: set[str]


def _python_names(path: Path) -> FileNames:
    """Python のファイルのトップレベルで定義した名前と、そのうち `_` で始まらない名前を返却する（import した名前は数えない）。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for statement in tree.body:
        # 関数・クラス・型の別名
        if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(statement.name)
        elif isinstance(statement, ast.TypeAlias):
            names.add(statement.name.id)
        # 代入した定数（`A = ...`・`A: T = ...`）
        elif isinstance(statement, ast.Assign):
            names.update(t.id for t in statement.targets if isinstance(t, ast.Name))
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
            names.add(statement.target.id)
    return FileNames(names, {n for n in names if not n.startswith("_")})


def _ts_names(files: list[str]) -> dict[str, FileNames]:
    """TS のファイルごとに、トップレベルで定義した名前と、そのうち export した名前を Node のスクリプトで取得して返却する。"""
    completed = subprocess.run(
        ["node", str(TS_NAMES_SCRIPT), str(REPO_ROOT)],
        input=json.dumps(files),
        capture_output=True,
        text=True,
        check=True,
    )
    return {
        file: FileNames(set(as_strs(as_dict(names)["defined"])), set(as_strs(as_dict(names)["exported"])))
        for file, names in as_dict(cast("object", json.loads(completed.stdout))).items()
    }


def _relative(path: Path) -> str:
    """リポジトリの直下からのパスを返却する。"""
    return path.relative_to(REPO_ROOT).as_posix()


def _code_files(containers: set[str]) -> tuple[list[str], list[str]]:
    """突き合わせる Python と TS のファイルを、リポジトリの直下からのパスで返却する。"""
    python_files = {_relative(p) for p in (SKILL_DIR / "scripts").glob("*.py")}
    python_files |= {_relative(p) for p in SKILL_DIR.glob("migrations/v*/scripts/*.py")}
    ts_files = {
        _relative(p)
        for p in FRONTEND_SRC_DIR.rglob("*.ts*")
        if p.suffix in TS_SUFFIXES
        and not TS_EXCLUDED_PATTERN.search(p.name)
        and TS_GENERATED_DIR not in p.parents
    }
    # container が指すファイルは、上の範囲の外でも突き合わせる（ファイルが無いものは名前が無いものとして扱う）
    for container in containers:
        if not (REPO_ROOT / container).is_file():
            continue
        suffix = Path(container).suffix
        if suffix == PYTHON_SUFFIX:
            python_files.add(container)
        elif suffix in TS_SUFFIXES:
            ts_files.add(container)
    return sorted(python_files), sorted(ts_files)


def _collect_mismatches() -> set[Mismatch]:
    """設計書とコードのずれを全て返却する。"""
    entries = _doc_entries()
    containers = {container for container, _ in entries}
    python_files, ts_files = _code_files(containers)
    code: dict[str, FileNames] = {f: _python_names(REPO_ROOT / f) for f in python_files}
    code |= _ts_names(ts_files)

    mismatches: set[Mismatch] = set()
    # コードで公開している名前が、そのファイルを container にする設計書にあるか
    for file, names in code.items():
        for name in names.public:
            if (file, name) not in entries:
                mismatches.add(Mismatch(file, name, Kind.MISSING_IN_DOC))
    # 設計書の名前を、container のファイルが定義しているか（設計書は公開しない名前も記載するため、定義した名前全てと比べる）
    for container, name in entries:
        if container in code and name in code[container].defined:
            continue
        # 定義していない: 他のファイルで定義していれば container の違い、どこにも無ければコードに無い
        defined_elsewhere = any(name in names.defined for names in code.values())
        kind = Kind.CONTAINER_MISMATCH if defined_elsewhere else Kind.MISSING_IN_CODE
        mismatches.add(Mismatch(container, name, kind))
    return mismatches


@pytest.fixture(scope="module")
def mismatches() -> set[Mismatch]:
    """設計書とコードのずれ（Node を 1 回だけ起動するためモジュールで共有する）。"""
    return _collect_mismatches()


@pytest.fixture(scope="module")
def allowlist() -> set[Mismatch]:
    """許可リストに記録した既存のずれ。"""
    rows = as_dicts(as_dict(cast("object", yaml.safe_load(ALLOWLIST_PATH.read_text(encoding="utf-8"))))["mismatches"])
    return {Mismatch(as_str(row["file"]), as_str(row["name"]), as_str(row["kind"])) for row in rows}


def test_module_names_when_not_in_allowlist(
    mismatches: set[Mismatch], allowlist: set[Mismatch]
) -> None:
    """許可リストに無いずれが、設計書とコードの間に無い（異常系）。"""
    # 実行
    unexpected = sorted(mismatches - allowlist)
    # 検証
    assert unexpected == []


def test_module_names_when_in_allowlist(
    mismatches: set[Mismatch], allowlist: set[Mismatch]
) -> None:
    """許可リストの行が全て、まだ残っているずれである（異常系）。"""
    # 実行
    stale = sorted(allowlist - mismatches)
    # 検証
    assert stale == []
