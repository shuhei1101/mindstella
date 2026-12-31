"""kinds.py（種類の定義）の単体テスト。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TypeAliasType, TypedDict, cast, get_args, get_type_hints

import pytest
import yaml

from json_values import as_dict, as_list
from mindstella.shared import kinds, record_types

# このファイルを基準にしたリポジトリの直下（tests/unit/mindstella/shared の 4 つ上）
REPO_ROOT = Path(__file__).resolve().parents[4]

# スキーマのフォルダ
SCHEMA_DIR = REPO_ROOT / "plugins" / "mindstella" / "schemas"

# 画面の API の定義
OPENAPI_FILE = REPO_ROOT / "frontend" / "openapi.yaml"



def _literal_values(alias: object) -> list[object]:
    """Literal か、Literal の型の別名が持つ値を並びのまま返却する。"""
    literal = cast("object", alias.__value__) if isinstance(alias, TypeAliasType) else alias
    return list(cast("tuple[object, ...]", get_args(literal)))


@pytest.mark.parametrize(
    ("item_id", "expected"),
    [
        pytest.param("D-12", "decisions", id="decisions"),
        pytest.param("L-1", "logs", id="logs"),
    ],
)
def test_kind_of_id_when_known_prefix(item_id: str, expected: str) -> None:
    """頭の文字から種類を引く（正常系）。"""
    # 実行
    kind = kinds.kind_of_id(item_id)
    # 検証
    assert kind == expected


@pytest.mark.parametrize(
    "item_id",
    [
        pytest.param("X-1", id="unknown_prefix"),
        pytest.param("D-", id="no_number"),
        pytest.param("D-0x", id="not_digits"),
        pytest.param("d-1", id="lowercase"),
    ],
)
def test_kind_of_id_when_unknown(item_id: str) -> None:
    """構造が合わない・頭の文字が無い ID は None を返却する（正常系）。"""
    # 実行
    kind = kinds.kind_of_id(item_id)
    # 検証
    assert kind is None


def test_records_root(tmp_path: Path) -> None:
    """直下の .mindstella を返却する（正常系）。"""
    # 実行
    records = kinds.records_root(tmp_path)
    # 検証
    assert records == tmp_path / ".mindstella"
    # フォルダは作らない
    assert not records.exists()


def test_body_root(tmp_path: Path) -> None:
    """直下の docs を返却する（正常系）。"""
    # 実行
    body_dir = kinds.body_root(tmp_path)
    # 検証
    assert body_dir == tmp_path / "docs"
    # フォルダは作らない
    assert not body_dir.exists()


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        pytest.param("decisions.yaml", ".mindstella/decisions.yaml", id="record_file"),
        pytest.param("../docs/D-1.mark.md", "docs/D-1.mark.md", id="body"),
    ],
)
def test_workspace_path(name: str, expected: str) -> None:
    """記録のファイルと本文を直下からのパスにする（正常系）。"""
    # 実行
    path = kinds.workspace_path(name)
    # 検証
    assert path == expected


class _StatusRow(TypedDict):
    """種類の定義の JSON の状態 1 つ（テストが書き換えるキーだけ）。"""

    roles: list[str]


class _KindRow(TypedDict):
    """種類の定義の JSON の種類 1 つ（テストが書き換えるキーだけ）。"""

    kind: str
    statuses: list[_StatusRow]


class _KindsFile(TypedDict):
    """種類の定義の JSON（テストが書き換えるキーだけ）。"""

    kinds: list[_KindRow]


def _write_kinds_file(tmp_path: Path, data: _KindsFile) -> Path:
    """種類の定義の JSON を一時ファイルに記載して、そのパスを返却する。"""
    path = tmp_path / "kinds.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _read_kinds_file() -> _KindsFile:
    """同梱の種類の定義の JSON を参照する。"""
    return cast("_KindsFile", json.loads(kinds.KINDS_FILE.read_text(encoding="utf-8")))


def test_load_kinds_when_kinds_file() -> None:
    """同梱の JSON を種類の並びどおりに読み込む（正常系）。"""
    # 実行
    loaded = kinds.load_kinds(kinds.KINDS_FILE)
    # 検証
    assert list(loaded) == _literal_values(kinds.Kind)
    assert loaded["decisions"].prefix == "D"
    assert dict(loaded["decisions"].relations) == {
        "depends_on": ("decisions",),
        "parent": ("decisions",),
    }


def test_load_kinds_when_unknown_kind(tmp_path: Path) -> None:
    """Kind に無い種類があれば ValueError（異常系）。"""
    # 準備
    data = _read_kinds_file()
    data["kinds"][0]["kind"] = "decision"
    path = _write_kinds_file(tmp_path, data)
    # 実行・検証
    with pytest.raises(ValueError, match="種類の定義が型と一致しません"):
        kinds.load_kinds(path)


def test_load_kinds_when_unknown_role(tmp_path: Path) -> None:
    """StatusRole に無い役割があれば ValueError（異常系）。"""
    # 準備
    data = _read_kinds_file()
    data["kinds"][0]["statuses"][0]["roles"].append("closed")
    path = _write_kinds_file(tmp_path, data)
    # 実行・検証
    with pytest.raises(ValueError, match="種類の定義が型と一致しません"):
        kinds.load_kinds(path)


@pytest.mark.parametrize("kind", _literal_values(kinds.Kind))
def test_kinds_file_matches_schemas(kind: kinds.Kind) -> None:
    """状態の並びと取り下げの有無がスキーマと同じ（正常系）。"""
    # 準備
    spec = kinds.KINDS[kind]
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / spec.schema).read_text(encoding="utf-8"))))
    properties = as_dict(as_dict(as_dict(schema["$defs"])["item"])["properties"])
    # 検証
    if spec.statuses:
        assert [status.name for status in spec.statuses] == as_dict(properties["status"])["enum"]
    else:
        assert "status" not in properties
    assert ("withdrawn" in properties) == spec.withdrawable


def test_kinds_file_matches_kind_enums() -> None:
    """種類を列挙するスキーマと API の定義が種類の一覧と同じ（正常系）。"""
    # 準備
    settings = as_dict(cast("object", json.loads((SCHEMA_DIR / "settings.schema.json").read_text(encoding="utf-8"))))
    changes = as_dict(cast("object", json.loads((SCHEMA_DIR / "changes.schema.json").read_text(encoding="utf-8"))))
    openapi = as_dict(cast("object", yaml.safe_load(OPENAPI_FILE.read_text(encoding="utf-8"))))
    expected = list(kinds.KINDS)
    required = as_list(as_dict(as_dict(as_dict(openapi["components"])["schemas"])["Records"])["required"])
    # 検証
    assert (
        as_dict(as_dict(as_dict(as_dict(as_dict(settings["properties"])["display"])["properties"])["visible_kinds"])["items"])["enum"]
        == expected
    )
    assert as_dict(as_dict(as_dict(as_dict(as_dict(changes["$defs"])["removed"])["items"])["properties"])["kind"])["enum"] == expected
    assert as_dict(as_dict(as_dict(openapi["components"])["schemas"])["Kind"])["enum"] == expected
    assert [name for name in required if name in kinds.KINDS] == expected


@pytest.mark.parametrize(
    ("kind", "role", "expected"),
    [
        pytest.param(
            "decisions", "settled", {"決定済み", "対象外", "取り下げ"}, id="decisions_settled"
        ),
        pytest.param("tasks", "open", {"未着手", "進行中"}, id="tasks_open"),
        pytest.param("research", "settled", set[str](), id="research_settled"),
    ],
)
def test_statuses_with(kind: kinds.Kind, role: kinds.StatusRole, expected: set[str]) -> None:
    """役割を持つ状態の名前を返却する（正常系）。"""
    # 実行
    statuses = kinds.statuses_with(kind, role)
    # 検証
    assert statuses == expected


@pytest.mark.parametrize(
    ("kind", "role", "expected"),
    [
        pytest.param("decisions", "adopted", "決定済み", id="decisions_adopted"),
        pytest.param("decisions", "undecided", "未決定", id="decisions_undecided"),
        pytest.param("tasks", "initial", "未着手", id="tasks_initial"),
        pytest.param("docs", "initial", "下書き", id="docs_initial"),
    ],
)
def test_status_with(kind: kinds.Kind, role: kinds.StatusRole, expected: str) -> None:
    """役割を持つ 1 つの状態を返却する（正常系）。"""
    # 実行
    status = kinds.status_with(kind, role)
    # 検証
    assert status == expected


@pytest.mark.parametrize(
    ("kind", "role"),
    [
        pytest.param("decisions", "settled", id="many"),
        pytest.param("research", "initial", id="none"),
    ],
)
def test_status_with_when_not_unique(kind: kinds.Kind, role: kinds.StatusRole) -> None:
    """役割を持つ状態が 1 つでなければ ValueError（異常系）。"""
    # 実行・検証
    with pytest.raises(ValueError, match="を持つ状態が 1 つではありません"):
        kinds.status_with(kind, role)


@pytest.mark.parametrize(
    ("kind", "item_type"),
    [
        pytest.param("decisions", record_types.DecisionItem, id="decisions"),
        pytest.param("tasks", record_types.TaskItem, id="tasks"),
        pytest.param("docs", record_types.DocItem, id="docs"),
    ],
)
def test_kinds_file_matches_record_types(kind: kinds.Kind, item_type: type) -> None:
    """項目の型の状態の並びが種類の定義と同じ（正常系）。"""
    # 準備
    names = _literal_values(cast("object", get_type_hints(item_type)["status"]))
    # 検証
    assert names == [spec.name for spec in kinds.KINDS[kind].statuses]
