"""remove_allowed_operation（許可の一覧からの削除）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from json_values import as_dict

from .allowlist_tool_helpers import MISSING_ID, NO_WATCH_ENV, AllowlistWorld, allowed_item

if TYPE_CHECKING:
    from .fixture_types import LockDirs, StartServer

TOOL = "remove_allowed_operation"

PUSH = allowed_item(1, "origin への git push", "/work/a", "/work/b")
KILL = allowed_item(2, "検証用サーバーの停止", "/work/a")


@pytest.mark.parametrize(
    ("removed", "left"),
    [pytest.param([PUSH], [KILL], id="one"), pytest.param([PUSH, KILL], [], id="all")],
)
def test_normal(
    start_server: StartServer,
    allowlist: AllowlistWorld,
    removed: list[dict[str, object]],
    left: list[dict[str, object]],
) -> None:
    """項目を削除し、変更を記録する（正常系）。"""
    # 準備
    allowlist.write(PUSH, KILL)
    allowlist.write_record([PUSH, KILL])
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    results = [server.call(TOOL, id=item["id"]) for item in removed]
    # 検証
    assert [result.text for result in results if result.is_error] == []
    assert [result.data for result in results] == [{"item": item, "path": str(allowlist.path)} for item in removed]
    assert allowlist.items() == left
    changes = [as_dict(notice["operation_changed"]) for notice in allowlist.notices()]
    assert [(change["action"], change["item"]) for change in changes] == [("removed", item) for item in removed]


def test_error_when_item_not_found(start_server: StartServer, allowlist: AllowlistWorld) -> None:
    """一覧に無い ID を断る（異常系）。"""
    # 準備
    allowlist.write(PUSH)
    allowlist.write_record([PUSH])
    before = allowlist.path.read_bytes()
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(TOOL, id=MISSING_ID)
    # 検証
    assert result.is_error is True
    assert MISSING_ID in result.text
    assert allowlist.path.read_bytes() == before


@pytest.mark.parametrize(
    "item_id", [pytest.param("AO-00000001", id="valid-item"), pytest.param("AO-00000003", id="invalid-item")]
)
def test_error_when_allowlist_invalid(start_server: StartServer, allowlist: AllowlistWorld, item_id: str) -> None:
    """書式の誤りがある一覧を書き換えない（異常系）。"""
    # 準備
    allowlist.write(PUSH, allowed_item(3, "停止", "/"))
    before = allowlist.path.read_bytes()
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(TOOL, id=item_id)
    # 検証
    assert result.is_error is True
    assert str(allowlist.path) in result.text
    assert "AO-00000003 の places[0].path の / は" in result.text
    assert allowlist.path.read_bytes() == before


def test_error_when_write_failed(
    start_server: StartServer, allowlist: AllowlistWorld, lock_dirs: LockDirs
) -> None:
    """一覧に書き込めなければ、前の中身のままにする（異常系）。"""
    # 準備
    allowlist.write(PUSH)
    allowlist.write_record([PUSH])
    before = allowlist.path.read_bytes()
    server = start_server(extra_env=NO_WATCH_ENV)
    lock_dirs(allowlist.path.parent)
    # 実行
    result = server.call(TOOL, id="AO-00000001")
    # 検証
    assert result.is_error is True
    assert str(allowlist.path) in result.text
    assert allowlist.path.read_bytes() == before
