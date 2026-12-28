"""外部の資料の見回り（配信元のブランチの先頭の commit の変化を画面へ通知する）の結合テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from external_source_fixtures import EXT_BODY, ExternalWorld, MakeExternalWorld, external_item
from json_values import as_dict

from .http_helpers import EventStream, http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from workspace_fixtures import McpServer

    from .fixture_types import MakeWorkspace

# 見回りの間隔の秒数を決める環境変数と、テストで使用する間隔
WATCH_ENV = {"MINDSTELLA_EXTERNAL_WATCH_INTERVAL": "1"}

# 通知を待つ上限秒数
CHANGED_TIMEOUT_SEC = 10

# project-index を止めておく秒数
PI_DOWN_SEC = 2

# 常駐サーバーの標準エラーに出る、届かなくなった行と届くようになった行のイベント名
UNREACHABLE_EVENT = "mindstella.external.unreachable"
REACHABLE_EVENT = "mindstella.external.reachable"

# 標準エラーの行を待つ上限秒数と、確認する間隔
LOG_TIMEOUT_SEC = 10
LOG_POLL_SEC = 0.2

# 書き換えた後の本文
CHANGED_BODY = "# 台本 1\n\n書き換えた台詞\n"


def _watching(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> tuple[ExternalWorld, str, EventStream]:
    """見回りの間隔を 1 秒にしたワールドで、外部の資料 A-1 を持つワークスペースを配信して通知につなぐ。"""
    world = make_external_world(extra_env=WATCH_ENV)
    root: Path = make_workspace(external_item("A-1"))
    url = world.preview_url(root)
    return world, url, open_events(url)


def _wait_log(server: McpServer, event: str) -> None:
    """常駐サーバーの標準エラーにイベント名の行が出るまで待つ。"""
    deadline = time.monotonic() + LOG_TIMEOUT_SEC
    while event not in server.stderr_text():
        assert time.monotonic() < deadline, f"{event} の行が出ません"
        time.sleep(LOG_POLL_SEC)


def _names(events: EventStream, timeout: float) -> list[str]:
    """timeout 秒の間に届いた通知の名前の並びを返却する（時間切れの後も読み続けられるよう collect で読み込む）。"""
    return [name for name, _data in events.collect(timeout)]


def test_normal(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> None:
    """配信元のブランチの先頭が変わると、画面へ changed を送り、次の記録の取得が新しい本文を返却する（正常系）。"""
    # 準備
    world, url, events = _watching(make_external_world, make_workspace, open_events)
    first_seen = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    before = as_dict(as_dict(http_request(url, "/api/records").json()["external_docs"])["A-1"])["body"]
    # 実行
    world.source.commit_body(CHANGED_BODY)
    changed = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    records = http_request(url, "/api/records").json()
    # 検証
    assert first_seen is True
    assert before == EXT_BODY
    assert changed is True
    assert as_dict(as_dict(records["external_docs"])["A-1"])["body"] == CHANGED_BODY


def test_normal_when_unchanged(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> None:
    """先頭が変わらなければ changed を送らない（正常系）。"""
    # 準備
    _world, _url, events = _watching(make_external_world, make_workspace, open_events)
    first_seen = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    # 実行
    later = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    # 検証
    assert first_seen is True
    assert later is False


def test_normal_when_project_index_unavailable(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> None:
    """届かない間は見回りを飛ばし、届くようになったら見回りを続ける（正常系）。"""
    # 準備
    world, _url, events = _watching(make_external_world, make_workspace, open_events)
    first_seen = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    # 実行
    world.stop_project_index()
    while_down = _names(events, PI_DOWN_SEC)
    world.start_project_index()
    _wait_log(world.server, REACHABLE_EVENT)
    world.source.commit_body(CHANGED_BODY)
    after_restart = _names(events, CHANGED_TIMEOUT_SEC)
    # 検証
    assert first_seen is True
    assert "changed" not in while_down
    stderr = world.server.stderr_text()
    assert stderr.count(UNREACHABLE_EVENT) == 1
    assert stderr.count(REACHABLE_EVENT) == 1
    assert "changed" in after_restart
