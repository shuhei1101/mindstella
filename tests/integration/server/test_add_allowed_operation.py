"""add_allowed_operation（許可の一覧への追加）の結合テスト。"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict, as_str

from .allowlist_tool_helpers import NO_WATCH_ENV, AllowlistWorld, allowed_item

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import LockDirs, StartServer

TOOL = "add_allowed_operation"

# 2 つのクライアントが、それぞれ追加する件数
CALLS = 10


def _today() -> str:
    """端末のタイムゾーンの今日の日付を返却する。"""
    return datetime.now().astimezone().date().isoformat()


@pytest.mark.parametrize("has_session", [pytest.param(True, id="session"), pytest.param(False, id="no-session")])
def test_normal(
    tmp_path: Path, start_server: StartServer, allowlist: AllowlistWorld, has_session: bool  # noqa: FBT001
) -> None:
    """項目を追加し、変更を記録する（正常系）。"""
    # 準備
    server = start_server(extra_env=NO_WATCH_ENV)
    given = {"cwd": str(tmp_path), "claude_session_id": "c-1"} if has_session else None
    session = {} if given is None else {"session": given}
    place = tmp_path / "repo"
    before = _today()
    # 実行
    result = server.call(
        TOOL, operation="origin への git push", places=[{"path": f"{place}/"}], reason="毎回確認で止まるため", **session
    )
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    item = as_dict(result.data["item"])
    assert (result.data["changed"], result.data["path"]) == (True, str(allowlist.path))
    assert re.fullmatch(r"AO-[0-9a-f]{8}", as_str(item["id"]))
    assert item["added_on"] in (before, _today())
    assert (item["operation"], item["reason"]) == ("origin への git push", "毎回確認で止まるため")
    assert item["places"] == [{"path": str(place)}]
    assert allowlist.items() == [item]
    [notice] = allowlist.notices()
    change = as_dict(notice["operation_changed"])
    assert (change["action"], change["item"]) == ("added", item)
    tool = {"cwd": None, "claude_session_id": None} if given is None else given
    assert change["route"] == {"type": "tool", "tool": tool}


def test_normal_when_already_registered(start_server: StartServer, allowlist: AllowlistWorld) -> None:
    """同じ内容の項目があれば、書き込まずに既にある項目を返却する（正常系）。"""
    # 準備
    registered = allowed_item(1, "origin への git push", "/work/a", "/work/b", reason="前の理由")
    allowlist.write(registered)
    allowlist.write_record([registered])
    before = allowlist.path.read_bytes()
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(
        TOOL,
        operation="origin への git push",
        places=[{"path": "/work/b"}, {"path": "/work/a"}],
        reason="別の理由",
    )
    # 検証
    assert result.is_error is False, result.text
    assert result.data == {"item": registered, "changed": False, "path": str(allowlist.path)}
    assert allowlist.path.read_bytes() == before


def test_normal_when_called_concurrently(start_server: StartServer, allowlist: AllowlistWorld) -> None:
    """2 つのクライアントが同時に追加しても、どの追加も失われない（正常系）。"""
    # 準備
    server = start_server(extra_env=NO_WATCH_ENV)
    other = server.connect()

    def calls(name: str) -> list[tuple[str, dict[str, object]]]:
        """異なる項目の追加を並べる。"""
        places = [{"path": "/work/repo"}]
        return [
            (TOOL, {"operation": f"操作 {name}-{index}", "places": places, "reason": "検証"})
            for index in range(CALLS)
        ]

    # 実行
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(server.client.call_together, *calls("a"))
        second = pool.submit(other.call_together, *calls("b"))
        results = [*first.result(), *second.result()]
    # 検証
    assert [result.text for result in results if result.is_error] == []
    items = allowlist.items()
    assert len({as_str(item["id"]) for item in items}) == CALLS * 2
    assert {item["operation"] for item in items} == {
        f"操作 {name}-{index}" for name in ("a", "b") for index in range(CALLS)
    }
    assert sorted(allowlist.changes(), key=str) == sorted((("added", item["id"], "tool") for item in items), key=str)


def test_normal_when_file_edited_before(
    tmp_path: Path, start_server: StartServer, allowlist: AllowlistWorld
) -> None:
    """直接の変更を、ツールの変更と分けて記録する（正常系）。"""
    # 準備（一覧のファイルは、別のフォルダのファイルを指すリンクにする）
    edited = allowed_item(1, "origin への git push", "/work/repo")
    allowlist.write(edited)
    target = tmp_path / "dotfiles" / "allowed.yaml"
    target.parent.mkdir()
    allowlist.path.rename(target)
    allowlist.path.symlink_to(target)
    server = start_server(extra_env=NO_WATCH_ENV)
    # 実行
    result = server.call(TOOL, operation="プロセスの停止", places=[{"path": "/work/b"}], reason="検証のため")
    # 検証
    assert result.is_error is False, result.text
    assert result.data is not None
    added = as_dict(result.data["item"])
    assert allowlist.changes() == [("added", "AO-00000001", "file_edit"), ("added", added["id"], "tool")]
    assert allowlist.path.readlink() == target
    assert not target.is_symlink()
    assert allowlist.items() == [edited, added]


@pytest.mark.parametrize(
    ("name", "value", "argument"),
    [
        pytest.param("operation", "", "operation", id="operation-empty"),
        pytest.param("operation", "あ" * 401, "operation", id="operation-too-long"),
        pytest.param("operation", "push\n停止", "operation", id="operation-newline"),
        pytest.param("reason", "", "reason", id="reason-empty"),
        pytest.param("places", [], "places", id="places-empty"),
        pytest.param("places", "repo", "places[0].path", id="relative"),
        pytest.param("places", "~/repo", "places[0].path", id="tilde"),
        pytest.param("places", "/", "places[0].path", id="root"),
        pytest.param("places", "{home}", "places[0].path", id="home"),
        pytest.param("places", "{home}/..", "places[0].path", id="above-home"),
        pytest.param("places", "/mnt/c", "places[0].path", id="drive"),
        pytest.param("places", "/mnt", "places[0].path", id="mount-root"),
        pytest.param("places", "{link}", "places[0].path", id="link-to-home"),
    ],
)
def test_error_when_argument_invalid(
    tmp_path: Path,
    start_server: StartServer,
    allowlist: AllowlistWorld,
    name: str,
    value: str | list[object],
    argument: str,
) -> None:
    """制限に反する引数を断り、何も書き込まない（異常系）。"""
    # 準備
    registered = allowed_item(1, "origin への git push", "/work/repo")
    allowlist.write(registered)
    allowlist.write_record([registered])
    before = allowlist.path.read_bytes()
    home = tmp_path / "account-home"
    home.mkdir()
    link = tmp_path / "home-link"
    link.symlink_to(home)
    server = start_server(extra_env={**NO_WATCH_ENV, "HOME": str(home)})
    given: dict[str, object] = {"operation": "停止", "places": [{"path": "/work/b"}], "reason": "検証のため"}
    is_path = name == "places" and isinstance(value, str)
    given[name] = [{"path": str(value).format(home=home, link=link)}] if is_path else value
    # 実行
    result = server.call(TOOL, **given)
    # 検証（引数の名前の後ろに、値と理由が続く）
    assert result.is_error is True
    assert re.search(rf"{re.escape(argument)}: .*（.+）", result.text, re.DOTALL), result.text
    assert allowlist.path.read_bytes() == before
    assert allowlist.notices() == []


ONE = """operations:
- id: AO-00000001
  operation: origin への git push
  places:
  - path: /work/repo
  reason: 毎回確認で止まるため
  added_on: '2026-12-31'
"""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("operations: [\n", "行目", id="yaml"),
        pytest.param("operations: push\n", "operations", id="not-list"),
        pytest.param(ONE.replace("  reason: 毎回確認で止まるため\n", ""), "reason", id="missing-key"),
        pytest.param(f"{ONE}  until: 2027-01-31\n", "until", id="unknown-key"),
        pytest.param(ONE + ONE.removeprefix("operations:\n"), "AO-00000001", id="duplicated-id"),
        pytest.param(ONE.replace("/work/repo", "/"), "places[0].path", id="root"),
    ],
)
def test_error_when_allowlist_invalid(
    start_server: StartServer, allowlist: AllowlistWorld, text: str, expected: str
) -> None:
    """書式の誤りがある一覧を書き換えない（異常系）。"""
    # 準備
    allowlist.write_text(text)
    server = start_server(extra_env=NO_WATCH_ENV)
    given = {"operation": "停止", "places": [{"path": "/work/b"}], "reason": "検証のため"}
    # 実行
    results = [server.call(TOOL, **given), server.call(TOOL, **given)]
    # 検証
    assert [result.is_error for result in results] == [True, True]
    assert all(str(allowlist.path) in result.text and expected in result.text for result in results)
    assert allowlist.path.read_text(encoding="utf-8") == text
    assert [notice["type"] for notice in allowlist.notices()] == ["file_invalid"]


def test_error_when_write_failed(
    start_server: StartServer, allowlist: AllowlistWorld, lock_dirs: LockDirs
) -> None:
    """一覧に書き込めなければ、前の中身のままにする（異常系）。"""
    # 準備
    registered = allowed_item(1, "origin への git push", "/work/repo")
    allowlist.write(registered)
    allowlist.write_record([registered])
    before = allowlist.path.read_bytes()
    server = start_server(extra_env=NO_WATCH_ENV)
    lock_dirs(allowlist.path.parent)
    # 実行
    result = server.call(TOOL, operation="停止", places=[{"path": "/work/b"}], reason="検証のため")
    # 検証
    assert result.is_error is True
    assert str(allowlist.path) in result.text
    assert allowlist.path.read_bytes() == before
    assert allowlist.changes() == []
