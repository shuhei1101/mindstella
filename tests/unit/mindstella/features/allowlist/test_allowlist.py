"""allowlist.py（許可の一覧の読み込みと検査）の単体テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest

from allowlist_helpers import ONE, files_of, item
from mindstella.features.allowlist import allowlist

if TYPE_CHECKING:
    from pathlib import Path


def test_read_allowlist(tmp_path: Path) -> None:
    """引用符の無い日付を文字列にして、全ての項目を読み込む（正常系）。"""
    # 準備
    files = files_of(tmp_path, ONE)
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert result.operations == (item(),)
    assert result.error is None
    assert result.content == ONE.encode()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("# メモ\n", id="comment"),
        pytest.param("operations:\n", id="no-value"),
        pytest.param("operations: []\n", id="empty-list"),
    ],
)
def test_read_allowlist_when_no_operations(tmp_path: Path, text: str | None) -> None:
    """項目が無い一覧は、0 件として扱う（正常系）。"""
    # 準備
    files = files_of(tmp_path, text)
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert (result.operations, result.error) == ((), None)
    assert (result.content is None) is (text is None)


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        pytest.param("operations:\n", "operations: [\n", "行", id="yaml"),
        pytest.param("operations:\n", "items:\n", "operations", id="top-key"),
        pytest.param("operations:\n", "version: 1\noperations:\n", "version", id="extra-top-key"),
        pytest.param("    reason: 毎回確認で止まるため\n", "", "reason", id="missing-key"),
        pytest.param("    added_on", "    until: 2027-02-01\n    added_on", "until", id="unknown-key"),
        pytest.param("path: /work/repo", "path: /work/repo\n        depth: 1", "depth", id="unknown-place-key"),
        pytest.param("AO-00000001", "AO-1", "AO-1", id="id-format"),
        pytest.param("origin への git push", "1", "operation", id="type"),
        pytest.param("origin への git push", '"a\\nb"', "operation", id="newline"),
        pytest.param("毎回確認で止まるため", "あ" * 401, "reason", id="too-long"),
        pytest.param("2026-12-31", "2026-13-01", "added_on", id="date"),
        pytest.param("    places:\n      - path: /work/repo\n", "    places: []\n", "places", id="no-place"),
        pytest.param("path: /work/repo", "path: work/repo", "places[0].path", id="relative"),
        pytest.param("path: /work/repo", "path: /", "places[0].path", id="root"),
    ],
)
def test_read_allowlist_when_invalid(tmp_path: Path, before: str, after: str, expected: str) -> None:
    """書式の誤りがあれば、正しい項目も使用しない（正常系）。"""
    # 準備
    good = ONE.replace("AO-00000001", "AO-00000002").removeprefix("operations:\n")
    files = files_of(tmp_path, ONE.replace(before, after) + good)
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert result.operations == ()
    assert result.error is not None
    assert expected in result.error


@pytest.mark.parametrize(
    ("before", "expected"),
    [
        pytest.param("AO-00000001", "id", id="id"),
        pytest.param("origin への git push", "operation", id="operation"),
        pytest.param("毎回確認で止まるため", "reason", id="reason"),
        pytest.param("/work/repo", "places[0].path", id="path"),
    ],
)
def test_read_allowlist_when_surrogate(tmp_path: Path, before: str, expected: str) -> None:
    """UTF-8 にできない文字は書式の誤りにし、誤りの内容は UTF-8 にできる文字で返却する（正常系）。"""
    # 準備
    files = files_of(tmp_path, ONE.replace(before, '"/work/\\ud800"'))
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert result.operations == ()
    assert result.error is not None
    assert expected in result.error
    assert "\ud800" not in result.error


def test_read_allowlist_when_id_duplicated(tmp_path: Path) -> None:
    """ID が重複していれば使用しない（正常系）。"""
    # 準備
    files = files_of(tmp_path, ONE + ONE.removeprefix("operations:\n"))
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert result.operations == ()
    assert "AO-00000001" in (result.error or "")


@pytest.mark.parametrize("kind", ["folder", "not-utf8"])
def test_read_allowlist_when_unreadable(tmp_path: Path, kind: str) -> None:
    """参照できないファイルは、書式の誤りと同じ扱いにする（正常系）。"""
    # 準備
    files = files_of(tmp_path)
    {"folder": files.path.mkdir, "not-utf8": lambda: files.path.write_bytes(b"\xff")}[kind]()
    # 実行
    result = allowlist.read_allowlist(files.path, home=files.home)
    # 検証
    assert result.operations == ()
    assert result.error


def test_local_now() -> None:
    """タイムゾーンを持つ日時を返却する（正常系）。"""
    # 実行・検証
    assert allowlist.local_now().utcoffset() is not None


def test_new_operation_id() -> None:
    """接頭辞と 16 進数 8 桁の、異なる値を生成する（正常系）。"""
    # 実行
    first, second = allowlist.new_operation_id(), allowlist.new_operation_id()
    # 検証
    assert re.fullmatch(r"AO-[0-9a-f]{8}", first)
    assert first != second


@pytest.mark.parametrize(
    ("text", "is_valid"),
    [
        pytest.param("a", True, id="one"),
        pytest.param("あ" * 400, True, id="limit"),
        pytest.param("あ" * 401, False, id="over"),
        pytest.param("", False, id="empty"),
        pytest.param(" \u3000", False, id="blank"),
        pytest.param("a\nb", False, id="newline"),
        pytest.param("a\x1bb", False, id="control"),
        pytest.param("a\u2028b", False, id="separator"),
        pytest.param("a\ud800b", False, id="surrogate"),
    ],
)
def test_text_problem(text: str, is_valid: bool) -> None:  # noqa: FBT001
    """文字数と 1 行の決まりを検査する（正常系）。"""
    # 実行・検証
    assert (allowlist.text_problem(text) is None) is is_valid


@pytest.mark.parametrize(
    ("path", "is_valid"),
    [
        pytest.param("{home}/repo", True, id="in-home"),
        pytest.param("{home}/none/a", True, id="missing"),
        pytest.param("/mnt/c/work", True, id="drive-child"),
        pytest.param("/work/repo", True, id="outside-home"),
        pytest.param("work/repo", False, id="relative"),
        pytest.param("~/repo", False, id="tilde"),
        pytest.param("", False, id="empty"),
        pytest.param("/", False, id="root"),
        pytest.param("//", False, id="double-root"),
        pytest.param("{home}", False, id="home"),
        pytest.param("{home}/repo/..", False, id="home-by-parent"),
        pytest.param("{home}/..", False, id="above-home"),
        pytest.param("{home}/link", False, id="link-to-home"),
        pytest.param("/mnt", False, id="mount-root"),
        pytest.param("/mnt/c", False, id="drive"),
        pytest.param("/mnt/data", False, id="named-drive"),
        pytest.param("/work/a\x00b", False, id="null"),
        pytest.param("/work/a\udfffb", False, id="surrogate"),
    ],
)
def test_place_problem(tmp_path: Path, path: str, is_valid: bool) -> None:  # noqa: FBT001
    """指定できない場所を、リンクを解決したパスでも判定する（正常系）。"""
    # 準備
    home = tmp_path.resolve() / "home"
    home.mkdir()
    (home / "link").symlink_to(home)
    # 実行
    result = allowlist.place_problem(path.format(home=home), home=home)
    # 検証
    assert (result is None) is is_valid


def test_dump_operations() -> None:
    """設計書のキーの順のマッピングにする（正常系）。"""
    # 実行
    result = allowlist.dump_operations([item()])
    # 検証
    assert result == {
        "operations": [
            {
                "id": "AO-00000001",
                "operation": "origin への git push",
                "places": [{"path": "/work/repo"}],
                "reason": "毎回確認で止まるため",
                "added_on": "2026-12-31",
            }
        ]
    }


def test_operation_of() -> None:
    """辞書を項目に戻す（正常系）。"""
    # 準備
    data: dict[str, object] = {
        "id": "AO-00000001",
        "operation": "origin への git push",
        "places": [{"path": "/work/repo"}],
        "reason": "毎回確認で止まるため",
        "added_on": "2026-12-31",
    }
    # 実行・検証
    assert allowlist.operation_of(data) == item()
