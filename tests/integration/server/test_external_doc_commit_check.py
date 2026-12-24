"""外部の資料の直コミットの可否の読み取り（GET /api/external-docs/{id}/commit-check）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from external_source_fixtures import DEVELOP, FEATURE, MakeExternalWorld, external_item
from json_values import as_str
from project_index_fixtures import FAKE_DOC_PATH, StartSlowProjectIndex
from workspace_fixtures import PROJECT_INDEX_PORT_ENV

from .http_helpers import EventStream, http_request, request_together

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeItem, MakeWorkspace, StartServer

# 資料 A-1 の可否の確認のパス
CHECK_PATH = "/api/external-docs/A-1/commit-check"

# 見回りの間隔の秒数を決める環境変数と、テストで使用する間隔
WATCH_ENV = {"MINDSTELLA_EXTERNAL_WATCH_INTERVAL": "1"}

# 書き換えの通知を待つ上限秒数
CHANGED_TIMEOUT_SEC = 10


def test_normal(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """直コミットできる文書は `uncommittable` を `null` で返却し、2 回目は project-index へ問い合わせない（正常系）。"""
    # 準備
    world = make_external_world()
    url = world.preview_url(make_workspace(external_item("A-1")))
    head_before = world.source.head(DEVELOP)
    # 実行
    first = http_request(url, CHECK_PATH)
    world.stop_project_index()
    second = http_request(url, CHECK_PATH)
    # 検証
    assert (first.status, first.json()) == (200, {"uncommittable": None})
    assert (second.status, second.json()) == (200, {"uncommittable": None})
    assert world.source.head(DEVELOP) == head_before


def test_normal_when_not_committable(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """直コミットを許可しないブランチの文書は、理由を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", ref=FEATURE))
    url = world.preview_url(root)
    reason = world.dry_run_error(root, FEATURE)
    # 実行
    result = http_request(url, CHECK_PATH)
    # 検証
    assert (result.status, result.json()) == (200, {"uncommittable": reason})


def test_normal_when_branch_moved(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    open_events: Callable[[str], EventStream],
) -> None:
    """配信元・ブランチの先頭の commit が変わったら、保持した結果を使わずに確認し直す（正常系）。"""
    # 準備（最初の見回りの通知を待ってから 1 回目を呼び、1 回目の結果を保持させる）
    world = make_external_world(extra_env=WATCH_ENV)
    url = world.preview_url(make_workspace(external_item("A-1")))
    events = open_events(url)
    first_seen = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    # 実行
    first = http_request(url, CHECK_PATH)
    world.source.remove_doc()
    changed = events.wait_for_changed(CHANGED_TIMEOUT_SEC)
    second = http_request(url, CHECK_PATH)
    # 検証
    assert (first_seen, changed) == (True, True)
    assert (first.status, first.json()) == (200, {"uncommittable": None})
    assert second.status == 404


def test_normal_when_concurrent_requests(
    start_slow_project_index: StartSlowProjectIndex, start_server: StartServer, make_workspace: MakeWorkspace
) -> None:
    """同じ資料への要求が重なったら、1 回の確認の結果を分け合う（正常系）。"""
    # 準備
    fake = start_slow_project_index(write_delay_sec=1)
    server = start_server(extra_env={PROJECT_INDEX_PORT_ENV: str(fake.port)})
    served = server.call("preview_url", workspace=str(make_workspace(external_item("A-1", FAKE_DOC_PATH))))
    assert served.data is not None, served.text
    # 実行
    results = request_together(as_str(served.data["url"]), CHECK_PATH, 5)
    # 検証
    assert [(result.status, result.json()) for result in results] == [(200, {"uncommittable": None})] * 5
    assert fake.write_docs_requests == 1


@pytest.mark.parametrize("item_id", [pytest.param("A-1", id="not_external"), pytest.param("A-9", id="not_found")])
def test_error_when_not_external(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], item_id: str
) -> None:
    """無い ID と、外部の資料でない資料は 404 を返却する（異常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("A-1"), bodies={"A-1.mark.md": "本文\n"}))
    # 実行
    result = http_request(url, f"/api/external-docs/{item_id}/commit-check")
    # 検証
    assert result.status == 404
    assert item_id in as_str(result.json()["detail"])


def test_error_when_project_index_unreachable(
    make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace
) -> None:
    """届かなければ 502 を返却し、結果を保持しない（異常系）。"""
    # 準備
    world = make_external_world(start_pi=False)
    url = world.preview_url(make_workspace(external_item("A-1")))
    # 実行
    first = http_request(url, CHECK_PATH)
    world.start_project_index()
    second = http_request(url, CHECK_PATH)
    # 検証
    assert first.status == 502
    assert "project-index へつながりません" in as_str(first.json()["detail"])
    assert (second.status, second.json()) == (200, {"uncommittable": None})
