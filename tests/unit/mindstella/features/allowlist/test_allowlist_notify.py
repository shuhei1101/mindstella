"""allowlist_notify.py（許可の一覧の変更の通知）の単体テスト。"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest

from allowlist_helpers import CALLER, NOW, ONE, files_of, item, notice
from mindstella.features.allowlist import allowlist_notify, allowlist_records
from mindstella.features.allowlist.allowlist_notify import AllowlistNotifier
from mindstella.features.allowlist.allowlist_records import (
    AllowlistRecord,
    ChangeRoute,
    FileInvalid,
    PendingNotice,
    ToolCaller,
)
from mindstella.integrations import notify
from mindstella.integrations.notify import WebhookResult
from mindstella.shared.store import as_dict

if TYPE_CHECKING:
    import urllib.request

    from mindstella.features.allowlist.allowlist import AllowlistFiles

WEBHOOK_URL = "https://example.invalid/api/webhooks/1/secret-token"
LIST_PATH = Path("/config/allowed-operations.yaml")
SENT = WebhookResult(is_sent=True)
FAILED = WebhookResult(is_sent=False)


@dataclass
class _Discord:
    """送信の結果と時刻を決め、本文を記録する。"""

    files: AllowlistFiles
    environ: dict[str, str]
    results: list[WebhookResult] = field(default_factory=list)
    contents: list[str] = field(default_factory=list)
    now: float = 1000.0
    gate: threading.Event | None = None

    def __post_init__(self) -> None:
        """見回りの間隔が 30 秒の通知を作る。"""
        self.notifier = AllowlistNotifier(
            self.files,
            interval=30.0,
            environ=self.environ,
            clock=lambda: self.now,
            now=lambda: NOW,
            send=self.send,
        )

    def send(self, url: str, content: str, *, disable_mentions: bool) -> WebhookResult:
        """本文を記録し、決めた結果を返却する。決めた結果が無ければ成功にする。"""
        assert (url, disable_mentions) == (WEBHOOK_URL, True)
        if self.gate is not None:
            self.gate.wait(timeout=10)
        self.contents.append(content)
        return self.results.pop(0) if self.results else SENT

    def check(self, now: float | None = None) -> int:
        """1 回見回り、送信が終わるのを待って、これまでに送信した件数を返却する。"""
        self.now = self.now if now is None else now
        self.notifier.check()
        self.join()
        return len(self.contents)

    def join(self) -> None:
        """送信のスレッドが終わるのを待つ。"""
        for thread in threading.enumerate():
            if thread.name == "mindstella-allowlist":
                thread.join(timeout=10)

    def pending(self) -> tuple[PendingNotice, ...]:
        """通知待ちの要素を返却する。"""
        return allowlist_records.read_record(self.files.state_root).notices


@pytest.fixture
def discord(tmp_path: Path) -> _Discord:
    """項目 1 件を直接の編集で追加した一覧と、Webhook の設定。"""
    webhook = tmp_path / "webhook.ini"
    webhook.write_text(WEBHOOK_URL, encoding="utf-8")
    return _Discord(files_of(tmp_path, ONE), {"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook)})


def test_check(discord: _Discord) -> None:
    """直接の変更を 1 回のみ通知し、記録から除く（正常系）。"""
    # 実行
    counts = [discord.check(), discord.check(1030.0)]
    # 検証
    assert counts == [1, 1]
    assert "AO-00000001" in discord.contents[0]
    assert "ファイルの直接の変更" in discord.contents[0]
    assert discord.pending() == ()
    assert allowlist_records.read_record(discord.files.state_root).operations == (item(),)


def test_check_when_nothing(tmp_path: Path) -> None:
    """一覧も変更も無ければ、記録を作成しない（正常系）。"""
    # 準備
    discord = _Discord(files_of(tmp_path), {})
    # 実行
    count = discord.check()
    # 検証
    assert count == 0
    assert not (discord.files.state_root / "allowed-operations.json").exists()


def test_check_when_failed(discord: _Discord) -> None:
    """失敗のたびに間隔を 2 倍にして再送信し、成功したら戻す（正常系）。"""
    # 準備
    discord.results = [FAILED, FAILED, SENT]
    # 実行
    counts = [discord.check(now) for now in (1000.0, 1059.0, 1060.0, 1179.0, 1180.0)]
    discord.files.path.unlink()
    last = discord.check(1210.0)
    # 検証
    assert counts == [1, 1, 2, 2, 3]
    assert last == 4
    assert discord.pending() == ()


def test_check_when_retry_after(discord: _Discord) -> None:
    """指定された秒数の方が長ければ、その秒数を待つ（正常系）。"""
    # 準備
    discord.results = [WebhookResult(is_sent=False, retry_after=200.0)]
    # 実行
    counts = [discord.check(now) for now in (1000.0, 1199.0, 1200.0)]
    # 検証
    assert counts == [1, 1, 2]


def test_check_when_added_while_failed(discord: _Discord) -> None:
    """残った要素と後から加わった要素を 1 件にまとめる（正常系）。"""
    # 準備
    discord.results = [FAILED]
    discord.check()
    added = ONE.replace("AO-00000001", "AO-00000002").removeprefix("operations:\n")
    discord.files.path.write_text(ONE + added, encoding="utf-8")
    # 実行
    discord.check(1060.0)
    # 検証
    assert [content.count("追加") for content in discord.contents] == [1, 2]


def test_check_when_split(discord: _Discord) -> None:
    """続けて送信し、失敗した分のみを残す（正常系）。"""
    # 準備
    discord.files.path.unlink()
    notices = tuple(notice(changed=item(number, "あ" * 400)) for number in range(1, 6))
    allowlist_records.write_record(
        discord.files.state_root, AllowlistRecord(status="valid", operations=(), notices=notices)
    )
    discord.results = [SENT, FAILED]
    # 実行
    count = discord.check()
    # 検証
    assert count == 2
    left = discord.pending()
    assert left == notices[-len(left) :]
    assert all(pending not in discord.contents[0] for pending in [item(5).id])


def test_check_when_sending(discord: _Discord) -> None:
    """送信中は重ねて送信せず、見回りを待たせない（正常系）。"""
    # 準備
    discord.gate = threading.Event()
    # 実行
    discord.notifier.check()
    discord.notifier.check()
    during = len(discord.contents)
    discord.gate.set()
    discord.join()
    # 検証
    assert during == 0
    assert len(discord.contents) == 1


def test_check_when_not_configured(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Webhook の設定が無ければ、内容をログに記録して除く（正常系）。"""
    # 準備
    discord = _Discord(files_of(tmp_path, ONE), {})
    caplog.set_level(logging.WARNING)
    # 実行
    count = discord.check()
    # 検証
    assert count == 0
    assert discord.pending() == ()
    [line] = [record.getMessage() for record in caplog.records if "AO-00000001" in record.getMessage()]
    assert line.endswith("追加: origin への git push（AO-00000001） 場所: /work/repo 経路: ファイルの直接の変更")


def test_check_when_error(
    discord: _Discord, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """記録に失敗しても例外を送出せず、次の見回りで続ける（正常系）。"""
    # 準備
    write = allowlist_records.write_record

    def fail(*_args: object) -> None:
        """書き込めない。"""
        raise OSError

    monkeypatch.setattr(allowlist_records, "write_record", fail)
    # 実行
    first = discord.check()
    monkeypatch.setattr(allowlist_records, "write_record", write)
    second = discord.check(1030.0)
    # 検証
    assert (first, second) == (0, 1)
    assert "mindstella.allowlist.check_failed" in [record.message for record in caplog.records]


def test_check_when_sent_by_webhook(discord: _Discord) -> None:
    """送信の層のみを差し替えて、要求の中身を確認する（正常系）。"""
    # 準備
    bodies: list[bytes] = []

    class _Response:
        """200 の応答。"""

        status = 200

        def __enter__(self) -> _Response:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

    def opener(request: urllib.request.Request, *, timeout: float) -> _Response:
        """本文を記録する。"""
        del timeout
        assert isinstance(request.data, bytes)
        bodies.append(request.data)
        return _Response()

    notifier = AllowlistNotifier(
        discord.files,
        interval=30.0,
        environ=discord.environ,
        now=lambda: NOW,
        send=partial(notify.post_webhook, opener=opener),
    )
    # 実行
    notifier.check()
    discord.join()
    # 検証
    body = as_dict(cast("object", json.loads(bodies[0])))
    assert body["allowed_mentions"] == {"parse": []}
    assert str(body["content"]).startswith("許可の一覧が変更されました\n")
    assert discord.pending() == ()


INVALID = PendingNotice(type="file_invalid", occurred_at="t", file_invalid=FileInvalid(detail="3 行目の\n誤り"))


@pytest.mark.parametrize(
    ("pending", "expected"),
    [
        pytest.param(
            notice(),
            "- 追加: origin への git push（AO-00000001） 場所: /work/repo 経路: ファイルの直接の変更",
            id="added",
        ),
        pytest.param(
            notice("updated", item(1, "a\nb", "/1", "/2", "/3", "/4", "/5")),
            "- 変更: a b（AO-00000001） 場所: /1、/2、/3 ほか 2 件 経路: ファイルの直接の変更",
            id="updated",
        ),
        pytest.param(
            notice("removed", route=ChangeRoute(type="tool", tool=CALLER)),
            "- 削除: origin への git push（AO-00000001） 場所: /work/repo 経路: MCP のツール（/work/repo、セッション 540c）",
            id="tool",
        ),
        pytest.param(
            notice(route=ChangeRoute(type="tool", tool=ToolCaller(cwd=None, claude_session_id="540c"))),
            "- 追加: origin への git push（AO-00000001） 場所: /work/repo 経路: MCP のツール（セッション 540c）",
            id="session-only",
        ),
        pytest.param(
            notice(route=ChangeRoute(type="tool", tool=ToolCaller(cwd="/w", claude_session_id=None))),
            "- 追加: origin への git push（AO-00000001） 場所: /work/repo 経路: MCP のツール（/w）",
            id="cwd-only",
        ),
        pytest.param(
            notice(route=ChangeRoute(type="tool", tool=ToolCaller(cwd=None, claude_session_id=None))),
            "- 追加: origin への git push（AO-00000001） 場所: /work/repo 経路: MCP のツール（呼び出したセッションを特定できません）",
            id="unknown-caller",
        ),
    ],
)
def test_compose_batches(pending: PendingNotice, expected: str) -> None:
    """変更の種類と経路ごとの 1 行にする（正常系）。"""
    # 実行
    batches = allowlist_notify.compose_batches([pending], LIST_PATH)
    # 検証
    assert [batch.content for batch in batches] == [
        f"許可の一覧が変更されました\n{expected}\nファイル: {LIST_PATH}"
    ]
    assert batches[0].notices == (pending,)


@pytest.mark.parametrize(
    ("notices", "heading"),
    [
        pytest.param([INVALID], "許可の一覧を使用できません", id="invalid"),
        pytest.param([INVALID, notice()], "許可の一覧が変更されました", id="mixed"),
    ],
)
def test_compose_batches_when_invalid(notices: list[PendingNotice], heading: str) -> None:
    """書式の誤りのみの場合は、見出しを変える（正常系）。"""
    # 実行
    lines = allowlist_notify.compose_batches(notices, LIST_PATH)[0].content.split("\n")
    # 検証
    assert lines[0] == heading
    assert lines[1] == "- 書式の誤り: 3 行目の 誤り。修正するまで、一覧による許可をしません"


def test_compose_batches_when_over_limit() -> None:
    """全ての要素を 1 回ずつ、上限に収めて分ける（正常系）。"""
    # 準備
    long = [f"/{'a' * 300}{index}" for index in range(5)]
    tool = ChangeRoute(type="tool", tool=ToolCaller(cwd=f"/{'b' * 500}", claude_session_id="c" * 36))
    notices = [notice(changed=item(number, "あ" * 400, *long), route=tool) for number in range(1, 21)]
    path = Path(f"/{'d' * 500}")
    # 実行
    batches = allowlist_notify.compose_batches(notices, path)
    # 検証
    assert max(len(batch.content) for batch in batches) <= 2000
    assert [pending for batch in batches for pending in batch.notices] == notices
    assert all("ほか 2 件" in batch.content and "…" in batch.content for batch in batches)


def test_compose_batches_when_empty() -> None:
    """要素が無ければ、通知を作らない（正常系）。"""
    # 実行・検証
    assert allowlist_notify.compose_batches([], LIST_PATH) == []


@pytest.mark.parametrize(
    ("failures", "retry_after", "expected"),
    [
        pytest.param(1, None, 60.0, id="first"),
        pytest.param(2, None, 120.0, id="second"),
        pytest.param(5, None, 600.0, id="limit"),
        pytest.param(5000, None, 600.0, id="many"),
        pytest.param(1, 30.0, 60.0, id="shorter"),
        pytest.param(5, 900.0, 900.0, id="longer"),
    ],
)
def test_retry_delay(failures: int, retry_after: float | None, expected: float) -> None:
    """失敗の回数と指定された秒数から求める（正常系）。"""
    # 実行・検証
    assert allowlist_notify.retry_delay(failures, interval=30.0, retry_after=retry_after) == expected
