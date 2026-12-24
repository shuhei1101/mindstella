"""register_external_doc（外部の資料の登録）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
import yaml

from external_source_fixtures import (
    DEVELOP,
    EXT_BODY,
    EXT_DATA_PATH,
    EXT_DOC_NAME,
    EXT_DOC_PATH,
    EXT_PROMPT_NAME,
    EXT_PROMPT_PATH,
    EXT_SOURCE,
    FEATURE,
    MakeExternalWorld,
    external_item,
)
from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import RECORD_DIR, workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeItem, MakeWorkspace


def _docs(root: Path) -> list[dict[str, object]]:
    """ワークスペースの docs.yaml の行の並びを読み込む。"""
    items: list[dict[str, object]] = as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "docs.yaml").read_text(encoding="utf-8"))))["items"])
    return items


def _docs_bytes(root: Path) -> bytes | None:
    """ワークスペースの docs.yaml の中身を返却する（無ければ None）。"""
    path = root / RECORD_DIR / "docs.yaml"
    return path.read_bytes() if path.is_file() else None


def test_normal(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """同じ文書を 2 つのワークスペースへ登録する（正常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    w2 = make_workspace(name="w2")
    head_before = world.source.head(DEVELOP)
    # 実行
    first = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=DEVELOP, path=EXT_DOC_PATH)
    second = world.server.call("register_external_doc", workspace=str(w2), source=EXT_SOURCE, ref=DEVELOP, path=EXT_DOC_PATH)
    # 検証
    assert first.is_error is False, first.text
    assert first.data == {
        "id": "A-2",
        "registered": True,
        "doc_id": EXT_DOC_PATH,
        "committable": True,
        "uncommittable": None,
    }
    row = next(item for item in _docs(w1) if item["id"] == "A-2")
    assert row == {
        "id": "A-2",
        "title": EXT_DOC_NAME,
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": EXT_SOURCE, "ref": DEVELOP, "path": EXT_DOC_PATH},
    }
    assert second.is_error is False, second.text
    assert second.data is not None
    assert second.data["id"] == "A-1"
    assert [item["external"] for item in _docs(w2)] == [{"source": EXT_SOURCE, "ref": DEVELOP, "path": EXT_DOC_PATH}]
    assert world.source.head(DEVELOP) == head_before
    assert world.source.body(DEVELOP) == EXT_BODY


def test_normal_when_direct_commit_unavailable(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """直コミットの前提が足りないブランチの文書も登録し、理由を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(name="w1")
    head_before = world.source.head(FEATURE)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=FEATURE, path=EXT_DOC_PATH)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["id"], result.data["registered"], result.data["committable"]) == ("A-1", True, False)
    assert FEATURE in as_str(result.data["uncommittable"])
    assert [as_dict(item["external"])["ref"] for item in _docs(w1)] == [FEATURE]
    assert world.source.head(FEATURE) == head_before


def test_normal_when_already_registered(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """同じ文書をもう一度登録しても行を増やさない（正常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(external_item("A-1"), name="w1")
    before = _docs_bytes(w1)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=DEVELOP, path=EXT_DOC_PATH)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["id"], result.data["registered"]) == ("A-1", False)
    assert _docs_bytes(w1) == before


@pytest.mark.parametrize(
    ("source", "ref", "path", "missing"),
    [
        pytest.param("no-such-source", DEVELOP, EXT_DOC_PATH, "no-such-source", id="source"),
        pytest.param(EXT_SOURCE, "no-such-branch", EXT_DOC_PATH, "no-such-branch", id="ref"),
        pytest.param(EXT_SOURCE, DEVELOP, "content/scripts/none.mark.md", "content/scripts/none.mark.md", id="doc"),
    ],
)
def test_error_when_not_found(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    source: str,
    ref: str,
    path: str,
    missing: str,
) -> None:
    """配信元・ブランチ・文書のどれかが無ければ、見つからないものを返却する（異常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    before = _docs_bytes(w1)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=source, ref=ref, path=path)
    # 検証
    assert result.is_error is True
    assert missing in result.text
    assert _docs_bytes(w1) == before


def test_error_when_project_index_unavailable(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """project-index に届かなければ、何も書き込まずに終わる（異常系）。"""
    # 準備
    world = make_external_world(start_pi=False)
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    before = _docs_bytes(w1)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=DEVELOP, path=EXT_DOC_PATH)
    # 検証
    assert result.is_error is True
    assert "project-index につながりません" in result.text
    assert f"/sources/{EXT_SOURCE}/docs" in result.text
    assert _docs_bytes(w1) == before


def _external_source(_root: Path) -> str:
    """外部の配信元の ID を返却する。"""
    return EXT_SOURCE


@pytest.mark.parametrize(
    ("source_of", "path", "argument"),
    [
        pytest.param(workspace_id_of, EXT_DOC_PATH, "source", id="own_source"),
        pytest.param(_external_source, "../secret.md", "path", id="parent_path"),
        pytest.param(_external_source, "/content/scripts/s1.mark.md", "path", id="absolute_path"),
    ],
)
def test_error_when_invalid_argument(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    source_of: Callable[[Path], str],
    path: str,
    argument: str,
) -> None:
    """ワークスペース自身の配信元と、`..` を持つパスと、`/` で始まるパスを断る（異常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    source = source_of(w1)
    before = _docs_bytes(w1)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=source, ref=DEVELOP, path=path)
    # 検証
    assert result.is_error is True
    assert f"引数の誤り: {argument}" in result.text
    assert _docs_bytes(w1) == before


def test_normal_when_converted_doc(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """本文を持たず変換の結果を持つ YAML の文書も登録し、直コミットの可否を `content` の置き換えで確認する（正常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    head_before = world.source.head(DEVELOP)
    file_before = world.file_bytes(EXT_PROMPT_PATH)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=DEVELOP, path=EXT_PROMPT_PATH)
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    assert (result.data["id"], result.data["registered"], result.data["committable"], result.data["uncommittable"]) == ("A-2", True, True, None)
    row = next(item for item in _docs(w1) if item["id"] == "A-2")
    assert row == {
        "id": "A-2",
        "title": EXT_PROMPT_NAME,
        "doc_type": "文書",
        "status": "下書き",
        "external": {"source": EXT_SOURCE, "ref": DEVELOP, "path": EXT_PROMPT_PATH},
    }
    assert world.source.head(DEVELOP) == head_before
    assert world.file_bytes(EXT_PROMPT_PATH) == file_before


def test_error_when_doc_without_body(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """本文も変換の結果も持たない文書は登録しない（異常系）。"""
    # 準備
    world = make_external_world()
    w1 = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "資料の本文\n"}, name="w1")
    before = _docs_bytes(w1)
    # 実行
    result = world.server.call("register_external_doc", workspace=str(w1), source=EXT_SOURCE, ref=DEVELOP, path=EXT_DATA_PATH)
    # 検証
    assert result.is_error is True
    assert EXT_DATA_PATH in result.text
    assert _docs_bytes(w1) == before
