"""allowed_operations（許可の一覧の参照）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from .allowlist_tool_helpers import NO_WATCH_ENV, AllowlistWorld, allowed_item

if TYPE_CHECKING:
    from .fixture_types import StartServer

TOOL = "allowed_operations"


@pytest.mark.parametrize("added_on", [pytest.param("'2026-12-31'", id="quoted"), pytest.param("2026-12-31", id="plain")])
def test_normal(start_server: StartServer, allowlist: AllowlistWorld, added_on: str) -> None:
    """全ての項目を、ファイルの順で返却する（正常系）。"""
    # 準備（起動の後に、直接の編集で作成する）
    server = start_server(extra_env=NO_WATCH_ENV)
    items = [allowed_item(2, "origin への git push", "/work/a", "/work/b"), allowed_item(1, "停止", "/work/c")]
    allowlist.write(*items)
    allowlist.write_text(allowlist.path.read_text(encoding="utf-8").replace("'2026-12-31'", added_on))
    before = allowlist.path.read_bytes()
    # 実行
    result = server.call(TOOL)
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"operations": items, "path": str(allowlist.path)}
    assert allowlist.path.read_bytes() == before
    assert not allowlist.record_path.exists()


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param("operations:\n", id="no-value"),
        pytest.param("operations: []\n", id="empty-list"),
    ],
)
def test_normal_when_empty(start_server: StartServer, allowlist: AllowlistWorld, text: str | None) -> None:
    """項目が無ければ空の並びを返却し、ファイルを作成しない（正常系）。"""
    # 準備
    if text is not None:
        allowlist.write_text(text)
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(TOOL)
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"operations": [], "path": str(allowlist.path)}
    assert allowlist.path.exists() is (text is not None)


def test_error_when_allowlist_invalid(start_server: StartServer, allowlist: AllowlistWorld) -> None:
    """書式の誤りがあれば、誤っている箇所を返却する（異常系）。"""
    # 準備
    allowlist.write(allowed_item(1, "origin への git push", "/work/repo"), allowed_item(2, "停止", "/"))
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(TOOL)
    # 検証
    assert result.is_error is True
    assert str(allowlist.path) in result.text
    assert "AO-00000002 の places[0].path の / は" in result.text
