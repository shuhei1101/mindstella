"""許可の一覧の変更の通知（直接の変更の検知と、Discord への送信・再送信）の結合テスト。"""

from __future__ import annotations

import itertools
import time
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict, as_str
from port_helpers import free_port
from session_fixtures import wait_until

from .allowlist_tool_helpers import AllowlistWorld, allowed_item, changed_notice
from .test_work_done_notify import WEBHOOK_FILE_ENV, FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from .fixture_types import McpServer, StartServer

# 見回る間隔の秒数（テストで短くする）と、見回りが 2 回以上実行されるまで待つ秒数
INTERVAL_SEC = 0.2
QUIET_SEC = 1.0

# 429 の応答の、次に送信できるまでの秒数（計算した間隔の最大 1.6 秒より長くする）
RETRY_AFTER_SEC = 2.0

# 最初の成功の前に、失敗させる回数
FAILURES = 3

# 通知の 1 行目
CHANGED = "許可の一覧が変更されました"
INVALID = "許可の一覧を使用できません"

# 通知の本文の上限の文字数と、通知待ちの件数の上限
CONTENT_LIMIT = 2000
PENDING_LIMIT = 100

ADD_TOOL = "add_allowed_operation"

PUSH = allowed_item(1, "origin への git push", "/work/repo")
KILL = allowed_item(2, "検証用サーバーの停止", "/work/repo")
EDIT = allowed_item(3, "共有の設定の編集", "/work/shared")


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


@pytest.fixture
def start(tmp_path: Path, start_server: StartServer) -> Callable[[str | None], McpServer]:
    """見回る間隔を短くし、Webhook の URL を指定して（None なら指定せずに）常駐サーバーを起動する関数を返却する。"""

    def _start(url: str | None) -> McpServer:
        """常駐サーバーを起動する。"""
        env = {"MINDSTELLA_INPUT_WATCH_INTERVAL": str(INTERVAL_SEC), WEBHOOK_FILE_ENV: ""}
        if url is not None:
            path = tmp_path / "webhook.ini"
            path.write_text(f"{url}\n", encoding="utf-8")
            env[WEBHOOK_FILE_ENV] = str(path)
        return start_server(extra_env=env)

    return _start


def _contents(webhook: FakeWebhook) -> list[list[str]]:
    """Webhook が受けた本文を、行に分けて返却する。"""
    return [as_str(as_dict(request["body"])["content"]).split("\n") for request in webhook.requests]


def _add(server: McpServer, operation: str) -> str:
    """ツールで項目を 1 件追加し、ID を返却する。"""
    result = server.call(ADD_TOOL, operation=operation, places=[{"path": "/work/repo"}], reason="検証のため")
    assert result.is_error is False, result.text
    assert result.data is not None
    return as_str(as_dict(result.data["item"])["id"])


@pytest.mark.parametrize(
    ("cwd", "claude_session_id", "route"),
    [
        pytest.param("/work/repo", "c-1", "MCP のツール（/work/repo、セッション c-1）", id="session"),
        pytest.param(None, None, "MCP のツール（呼び出したセッションを特定できません）", id="no-session"),
    ],
)
def test_normal(
    start: Callable[[str | None], McpServer],
    webhook: FakeWebhook,
    allowlist: AllowlistWorld,
    cwd: str | None,
    claude_session_id: str | None,
    route: str,
) -> None:
    """残っている変更を 1 件の通知にまとめて送信し、記録から削除する（正常系）。"""
    # 準備
    allowlist.write(PUSH)
    notices = [
        changed_notice(action, KILL, cwd=cwd, claude_session_id=claude_session_id) for action in ("added", "removed")
    ]
    allowlist.write_record([PUSH], notices)
    # 実行
    start(webhook.url)
    wait_until(lambda: webhook.requests)
    wait_until(lambda: not allowlist.notices())
    time.sleep(QUIET_SEC)
    # 検証
    detail = f"検証用サーバーの停止（AO-00000002） 場所: /work/repo 経路: {route}"
    assert _contents(webhook) == [
        [CHANGED, f"- 追加: {detail}", f"- 削除: {detail}", f"ファイル: {allowlist.path}"]
    ]
    assert as_dict(webhook.requests[0]["body"])["allowed_mentions"] == {"parse": []}
    assert allowlist.notices() == []


@pytest.mark.parametrize("is_running", [pytest.param(True, id="running"), pytest.param(False, id="stopped")])
def test_normal_when_file_edited(
    start: Callable[[str | None], McpServer],
    webhook: FakeWebhook,
    allowlist: AllowlistWorld,
    is_running: bool,  # noqa: FBT001
) -> None:
    """起動中と停止中のどちらの直接の変更も、差分を見つけて通知する（正常系）。"""
    # 準備
    allowlist.write(PUSH, KILL, EDIT)
    allowlist.write_record([PUSH, KILL, EDIT])
    moved = allowed_item(1, "origin への git push", "/work/moved")
    added = allowed_item(4, "成果物の作成", "/work/build")
    if is_running:
        start(webhook.url)
        time.sleep(QUIET_SEC)
    before = list(webhook.requests)
    # 実行
    allowlist.write(moved, EDIT, added)
    if not is_running:
        start(webhook.url)
    wait_until(lambda: webhook.requests)
    allowlist.write(added, moved, EDIT)
    time.sleep(QUIET_SEC)
    # 検証（並び順のみの変更では、通知が増えない）
    assert before == []
    route = "経路: ファイルの直接の変更"
    assert _contents(webhook) == [
        [
            CHANGED,
            f"- 変更: origin への git push（AO-00000001） 場所: /work/moved {route}",
            f"- 削除: 検証用サーバーの停止（AO-00000002） 場所: /work/repo {route}",
            f"- 追加: 成果物の作成（AO-00000004） 場所: /work/build {route}",
            f"ファイル: {allowlist.path}",
        ]
    ]


def test_normal_when_invalid_file_fixed(
    start: Callable[[str | None], McpServer], webhook: FakeWebhook, allowlist: AllowlistWorld
) -> None:
    """書式の誤りを 1 回のみ通知し、修正の後に差分を通知する（正常系）。"""
    # 準備
    allowlist.write(PUSH)
    allowlist.write_record([PUSH])
    start(webhook.url)
    # 実行
    allowlist.write(allowed_item(1, "origin への git push", "/"))
    wait_until(lambda: webhook.requests)
    allowlist.write_text("operations: [\n")
    time.sleep(QUIET_SEC)
    during = _contents(webhook)
    allowlist.write(allowed_item(1, "origin への git push", "/work/moved"))
    wait_until(lambda: len(webhook.requests) >= 2)
    time.sleep(QUIET_SEC)
    # 検証
    [invalid] = during
    assert invalid[0] == INVALID
    assert "AO-00000001 の places[0].path の / は" in invalid[1]
    assert _contents(webhook)[1:] == [
        [
            CHANGED,
            "- 変更: origin への git push（AO-00000001） 場所: /work/moved 経路: ファイルの直接の変更",
            f"ファイル: {allowlist.path}",
        ]
    ]


def test_normal_when_content_exceeds_limit(
    start: Callable[[str | None], McpServer], webhook: FakeWebhook, allowlist: AllowlistWorld
) -> None:
    """本文の上限を超える変更を、複数の通知に分けて全て送信する（正常系）。"""
    # 準備
    places = [f"/work/place-{number}" for number in range(1, 6)]
    items = [allowed_item(number, f"{number:02d}{'あ' * 398}", *places) for number in range(1, 21)]
    start(webhook.url)
    # 実行
    allowlist.write(*items)
    wait_until(lambda: sum(len(lines) - 2 for lines in _contents(webhook)) >= len(items))
    time.sleep(QUIET_SEC)
    # 検証
    contents = _contents(webhook)
    assert max(len("\n".join(lines)) for lines in contents) <= CONTENT_LIMIT
    rows = [row for lines in contents for row in lines[1:-1]]
    assert len(rows) == len(items)
    assert all(f"（{item['id']}）" in row for item, row in zip(items, rows, strict=True))
    shown = "場所: /work/place-1、/work/place-2、/work/place-3 ほか 2 件 経路: "
    assert all(shown in row for row in rows)


@pytest.mark.parametrize("record", [pytest.param(None, id="missing"), pytest.param("{", id="broken")])
def test_normal_when_record_missing(
    start: Callable[[str | None], McpServer], webhook: FakeWebhook, allowlist: AllowlistWorld, record: str | None
) -> None:
    """変更の記録が無ければ、今の全ての項目を直接の変更として通知する（正常系）。"""
    # 準備
    allowlist.write(PUSH, KILL)
    if record is not None:
        allowlist.write_record([])
        allowlist.record_path.write_text(record, encoding="utf-8")
    # 実行
    start(webhook.url)
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    # 検証
    route = "経路: ファイルの直接の変更"
    assert _contents(webhook) == [
        [
            CHANGED,
            f"- 追加: origin への git push（AO-00000001） 場所: /work/repo {route}",
            f"- 追加: 検証用サーバーの停止（AO-00000002） 場所: /work/repo {route}",
            f"ファイル: {allowlist.path}",
        ]
    ]


# 送信に失敗した行（ステータスコードか、例外の種類が続く）
FAILED_LINE = "Webhook への送信が失敗した: "


@pytest.mark.parametrize(
    ("status", "min_gaps"),
    [
        # 失敗のたびに、見回る間隔の 2 倍・4 倍・8 倍になる
        pytest.param(500, (0.4, 0.8, 1.6), id="500"),
        pytest.param(429, (RETRY_AFTER_SEC, RETRY_AFTER_SEC, RETRY_AFTER_SEC), id="429"),
        # 要求を受けられないため、1 回目の失敗の行を見つけてから成功するまでの時間のみを確認する（3 つの間隔の和 2.8 秒から、見つける遅れを引いた値）
        pytest.param(None, (2.3,), id="refused"),
    ],
)
def test_error_when_send_failed(
    start: Callable[[str | None], McpServer],
    allowlist: AllowlistWorld,
    status: int | None,
    min_gaps: tuple[float, ...],
) -> None:
    """送信に失敗したら要素を残し、間隔を延長して再送信する（異常系）。"""
    # 準備（接続できない場合は、3 回の失敗の後に待ち受けを始める）
    webhook = FakeWebhook(port=free_port())
    if status is not None:
        webhook.replies = [(status, {"retry_after": RETRY_AFTER_SEC})] * FAILURES
        webhook.start()
    server = start(f"http://127.0.0.1:{webhook.port}/api/webhooks/1/secret-token")

    def wait_failure(count: int) -> float:
        """count 回目の失敗の行を待ち、見つけた時刻を返却する。"""
        wait_until(lambda: server.stderr_text().count(FAILED_LINE) >= count)
        return time.monotonic()

    # 実行
    first = _add(server, "1 件目の操作")
    failed_at = wait_failure(1)
    second = _add(server, "2 件目の操作")
    wait_failure(FAILURES)
    if status is None:
        webhook.start()
    wait_until(lambda: not allowlist.notices())
    time.sleep(QUIET_SEC)
    webhook.close()
    # 検証（失敗を返却した要求の後に、成功した要求が 1 件のみある）
    contents = _contents(webhook)
    assert len(contents) == (1 if status is None else FAILURES + 1)
    rows = contents[-1][1:-1]
    assert ["1 件目の操作" in rows[0], "2 件目の操作" in rows[1]] == [True, True]
    assert [first in rows[0], second in rows[1], len(rows)] == [True, True, 2]
    times = [failed_at, *webhook.received_at] if status is None else webhook.received_at
    gaps = [after - before for before, after in itertools.pairwise(times)]
    assert all(gap >= limit for gap, limit in zip(gaps, min_gaps, strict=True)), gaps
    assert "secret-token" not in server.stderr_text()


def test_error_when_pending_exceeds_limit(
    start: Callable[[str | None], McpServer], webhook: FakeWebhook, allowlist: AllowlistWorld
) -> None:
    """通知待ちが上限を超えたら、最初の要素をログに記録して削除する（異常系）。"""
    # 準備
    webhook.status = 404
    items = [allowed_item(number, f"操作 {number}", "/work/repo") for number in range(1, PENDING_LIMIT + 1)]
    allowlist.write()
    allowlist.write_record([], [changed_notice("added", item) for item in items])
    server = start(webhook.url)
    wait_until(lambda: webhook.requests)
    # 実行
    added = _add(server, "101 件目の操作")
    time.sleep(QUIET_SEC)
    # 検証
    ids = [item_id for _action, item_id, _route in allowlist.changes()]
    assert ids == [*(item["id"] for item in items[1:]), added]
    removed = [line for line in server.stderr_text().splitlines() if "AO-00000001" in line]
    assert len(removed) == 1
    assert "操作 1（AO-00000001）" in removed[0]


def test_error_when_webhook_not_configured(
    start: Callable[[str | None], McpServer], allowlist: AllowlistWorld
) -> None:
    """Webhook の設定が無ければ、通知せずに内容をログに記録する（異常系）。"""
    # 準備
    server = start(None)
    # 実行
    added = _add(server, "origin への git push")
    wait_until(lambda: not allowlist.notices())
    time.sleep(QUIET_SEC)
    # 検証
    [line] = [line for line in server.stderr_text().splitlines() if added in line]
    assert f"追加: origin への git push（{added}） 場所: /work/repo 経路: MCP のツール" in line
    assert allowlist.notices() == []
