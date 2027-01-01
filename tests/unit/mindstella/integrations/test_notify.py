"""notify.py（作業の完了の通知と停止の通知）の単体テスト。"""

from __future__ import annotations

import io
import json
import logging
import threading
import urllib.error
import urllib.request
from email.message import Message
from functools import partial
from typing import TYPE_CHECKING, cast

import pytest

from mindstella.integrations import notify
from mindstella.shared import wait_limits
from mindstella.shared.store import as_dict, as_str

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.integrations.notify import DialogNoticeKind, HookFailure, HookKind

# テストの Webhook の URL（送信しないドメイン）
WEBHOOK_URL = "https://example.invalid/api/webhooks/1/secret-token"

# テストのワークスペースの ID
WORKSPACE_ID = "ws"

# テストの画面の URL
PAGE_URL = "http://127.0.0.1:47800/w/mindstella-x-1/"


@pytest.fixture
def webhook_file(tmp_path: Path) -> Path:
    """1 行目に Webhook の URL を記載した設定のファイル。"""
    path = tmp_path / "webhook.ini"
    path.write_text(f"{WEBHOOK_URL}\n", encoding="utf-8")
    return path


class FakeResponse:
    """urlopen が返却する応答の代わり。"""

    def __init__(self, status: int) -> None:
        self.status = status

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def _opener_returning(
    status: int, calls: list[tuple[urllib.request.Request, float]]
) -> Callable[..., FakeResponse]:
    """呼び出しを記録し、決めたステータスの応答を返却する opener を作る。"""

    def opener(request: urllib.request.Request, *, timeout: float) -> FakeResponse:
        calls.append((request, timeout))
        return FakeResponse(status)

    return opener


def _opener_raising(error: BaseException, calls: list[object]) -> Callable[..., FakeResponse]:
    """呼び出しを記録し、決めた例外を送出する opener を作る。"""

    def opener(request: urllib.request.Request, *, timeout: float) -> FakeResponse:
        calls.append((request, timeout))
        raise error

    return opener


def _recording_send(sent: list[tuple[str, str]]) -> Callable[[str, str], bool]:
    """送信の代わりに URL と本文を記録し、成功を返却する関数を作る。"""

    def send(url: str, content: str) -> bool:
        sent.append((url, content))
        return True

    return send


def _recording_describe(
    described: list[bool], result: tuple[str, str | None]
) -> Callable[[], tuple[str, str | None]]:
    """呼ばれたことを記録し、決めた名前と URL を返却する関数を作る。"""

    def describe() -> tuple[str, str | None]:
        described.append(True)
        return result

    return describe


def test_read_webhook_url(tmp_path: Path) -> None:
    """1 行目の URL を返却する（正常系）。"""
    # 準備
    path = tmp_path / "webhook.ini"
    path.write_text("  https://example.invalid/hook  \n2 行目\n", encoding="utf-8")
    # 実行
    result = notify.read_webhook_url({"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(path)})
    # 検証
    assert result == "https://example.invalid/hook"


@pytest.mark.parametrize(
    "environ",
    [
        pytest.param({}, id="missing"),
        pytest.param({"MINDSTELLA_DISCORD_WEBHOOK_FILE": ""}, id="empty"),
    ],
)
def test_read_webhook_url_when_unset(environ: dict[str, str]) -> None:
    """環境変数が無い・空なら None（正常系）。"""
    # 実行
    result = notify.read_webhook_url(environ)
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("read_name", "content"),
    [
        pytest.param("missing.ini", "https://example.invalid/hook\n", id="missing-file"),
        pytest.param("webhook.ini", "discord\n", id="not-url"),
    ],
)
def test_read_webhook_url_when_unreadable(
    read_name: str, content: str, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """ファイルが無い・URL でないなら None（正常系）。"""
    # 準備
    (tmp_path / "webhook.ini").write_text(content, encoding="utf-8")
    path = tmp_path / read_name
    caplog.set_level(logging.DEBUG)
    # 実行
    result = notify.read_webhook_url({"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(path)})
    # 検証
    assert result is None
    assert str(tmp_path) not in caplog.text
    assert "discord" not in caplog.text
    assert "example.invalid" not in caplog.text


def test_build_content() -> None:
    """名前と完了と URL の 2 行（正常系）。"""
    # 実行
    result = notify.build_content("家計簿", PAGE_URL)
    # 検証
    assert result == "家計簿: 作業が完了しました\nhttp://127.0.0.1:47800/w/mindstella-x-1/"


def test_build_content_when_no_url() -> None:
    """URL が無いときは 1 行（正常系）。"""
    # 実行
    result = notify.build_content("家計簿", None)
    # 検証
    assert result == "家計簿: 作業が完了しました"


def test_build_content_when_too_long() -> None:
    """上限を超える名前を切り詰める（正常系）。"""
    # 準備
    name = "あ" * 3000
    # 実行
    result = notify.build_content(name, PAGE_URL)
    # 検証
    assert len(result) <= 2000
    assert result.endswith("…: 作業が完了しました\nhttp://127.0.0.1:47800/w/mindstella-x-1/")
    assert result.startswith("あ")


def test_send_webhook() -> None:
    """wait=true で JSON を送信し、200 で真（正常系）。"""
    # 準備
    calls: list[tuple[urllib.request.Request, float]] = []
    # 実行
    result = notify.send_webhook(WEBHOOK_URL, "本文", opener=_opener_returning(200, calls))
    # 検証
    assert result is True
    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.full_url == f"{WEBHOOK_URL}?wait=true"
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/json"
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {"content": "本文"}
    assert timeout == wait_limits.sec("discord.send")
    assert (
        request.get_header("User-agent")
        == "DiscordBot (https://github.com/shuhei1101/mindstella, 1.0)"
    )


def test_send_webhook_when_http_error(caplog: pytest.LogCaptureFixture) -> None:
    """500 は偽で、記録に URL を含めない（正常系）。"""
    # 準備
    calls: list[object] = []
    error = urllib.error.HTTPError(WEBHOOK_URL, 500, "Internal Server Error", Message(), None)
    caplog.set_level(logging.DEBUG)
    # 実行
    result = notify.send_webhook(WEBHOOK_URL, "本文", opener=_opener_raising(error, calls))
    # 検証
    assert result is False
    assert len(calls) == 1
    assert "500" in caplog.text
    assert "example.invalid" not in caplog.text
    assert "secret-token" not in caplog.text


@pytest.mark.parametrize(
    "error",
    [
        pytest.param(urllib.error.URLError(f"unreachable {WEBHOOK_URL}"), id="unreachable"),
        pytest.param(TimeoutError(f"timed out {WEBHOOK_URL}"), id="timeout"),
    ],
)
def test_send_webhook_when_unreachable(
    error: BaseException, caplog: pytest.LogCaptureFixture
) -> None:
    """接続できない・上限を過ぎたときは偽で、例外を送出しない（正常系）。"""
    # 準備
    calls: list[object] = []
    caplog.set_level(logging.DEBUG)
    # 実行
    result = notify.send_webhook(WEBHOOK_URL, "本文", opener=_opener_raising(error, calls))
    # 検証
    assert result is False
    assert "example.invalid" not in caplog.text
    assert "secret-token" not in caplog.text


def test_post_webhook() -> None:
    """200 を成功とし、メンションを無効にする（正常系）。"""
    # 準備
    calls: list[tuple[urllib.request.Request, float]] = []
    # 実行
    result = notify.post_webhook(
        WEBHOOK_URL, "本文", timeout=3.0, disable_mentions=True, opener=_opener_returning(200, calls)
    )
    # 検証
    assert result == notify.WebhookResult(is_sent=True)
    request, timeout = calls[0]
    assert (request.full_url, timeout) == (f"{WEBHOOK_URL}?wait=true", 3.0)
    assert isinstance(request.data, bytes)
    assert json.loads(request.data) == {"content": "本文", "allowed_mentions": {"parse": []}}


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        pytest.param(429, b'{"retry_after": 1.5}', 1.5, id="limited"),
        pytest.param(429, b'{"retry_after": 64}', 64.0, id="integer"),
        pytest.param(429, b'{"retry_after": true}', None, id="bool"),
        pytest.param(429, b'{"retry_after": -1}', None, id="negative"),
        pytest.param(429, b'{"retry_after": NaN}', None, id="nan"),
        pytest.param(429, b"[]", None, id="not-object"),
        pytest.param(429, b"<html>", None, id="not-json"),
        pytest.param(500, b'{"retry_after": 1.5}', None, id="other-status"),
    ],
)
def test_post_webhook_when_http_error(
    caplog: pytest.LogCaptureFixture, status: int, body: bytes, expected: float | None
) -> None:
    """429 の応答から、待つ秒数を取り出す（正常系）。"""
    # 準備
    error = urllib.error.HTTPError(WEBHOOK_URL, status, "error", Message(), io.BytesIO(body))
    caplog.set_level(logging.DEBUG)
    # 実行
    result = notify.post_webhook(WEBHOOK_URL, "本文", opener=_opener_raising(error, []))
    # 検証
    assert result == notify.WebhookResult(is_sent=False, retry_after=expected)
    assert str(status) in caplog.text
    assert "secret-token" not in caplog.text


def test_post_webhook_when_unreachable(caplog: pytest.LogCaptureFixture) -> None:
    """接続できなければ失敗にし、URL を記録しない（正常系）。"""
    # 準備
    error = urllib.error.URLError(f"unreachable {WEBHOOK_URL}")
    caplog.set_level(logging.DEBUG)
    # 実行
    result = notify.post_webhook(WEBHOOK_URL, "本文", opener=_opener_raising(error, []))
    # 検証
    assert result == notify.WebhookResult(is_sent=False)
    assert "secret-token" not in caplog.text


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        pytest.param("a\r\nb", 10, "a b", id="control"),
        pytest.param("abcde", 5, "abcde", id="limit"),
        pytest.param("abcdef", 5, "abcd…", id="over"),
    ],
)
def test_fit_line(text: str, limit: int, expected: str) -> None:
    """1 行にして、指定した上限に収める（正常系）。"""
    # 実行・検証
    assert notify.fit_line(text, limit) == expected


def test_build_dialog_content_when_extra_lines() -> None:
    """理由と URL の間に行を加える（正常系）。"""
    # 実行
    content = notify.build_dialog_content(
        "家計簿", "allowed", "a", "r", PAGE_URL, extra_lines=("許可の一覧: AO-1（b）", "2 行目")
    )
    # 検証
    assert content.split("\n")[1:] == ["操作: a", "理由: r", "許可の一覧: AO-1（b）", "2 行目", PAGE_URL]


def test_build_dialog_content_when_all_lines_long() -> None:
    """全ての行が上限の長さでも、本文の上限に収めて行を残す（正常系）。"""
    # 準備
    lines = tuple(f"許可の一覧: AO-0000000{index}（{'い' * 100}）" for index in range(3))
    # 実行
    content = notify.build_dialog_content("あ" * 2000, "confirmation_countdown", "z" * 500, "y" * 500, PAGE_URL, extra_lines=lines)
    # 検証
    assert len(content) <= 2000
    assert content.endswith("\n".join([*lines, PAGE_URL]))


def test_notify_dialog_when_extra_lines(webhook_file: Path) -> None:
    """加える行を本文に含める（正常系）。"""
    # 準備
    contents: list[str] = []

    def send(_url: str, content: str, *, disable_mentions: bool) -> bool:
        """本文を記録する。"""
        contents.append(content)
        return disable_mentions

    # 実行
    notify.notify_dialog(
        WORKSPACE_ID,
        "allowed",
        "操作",
        "理由",
        lambda: ("家計簿", None),
        extra_lines=("加える行",),
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=send,
    )
    # 検証
    assert contents[0].endswith("\n加える行")


def test_notify_work_done(webhook_file: Path) -> None:
    """1 回送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    described: list[bool] = []
    # 実行
    thread = notify.notify_work_done(
        WORKSPACE_ID,
        _recording_describe(described, ("家計簿", "http://127.0.0.1:1/w/mindstella-x-1/")),
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert sent == [(WEBHOOK_URL, "家計簿: 作業が完了しました\nhttp://127.0.0.1:1/w/mindstella-x-1/")]


def test_notify_work_done_when_not_configured() -> None:
    """Webhook の設定が無ければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    described: list[bool] = []
    # 実行
    thread = notify.notify_work_done(
        WORKSPACE_ID,
        _recording_describe(described, ("家計簿", None)),
        environ={},
        send=_recording_send(sent),
    )
    # 検証
    assert thread is None
    assert sent == []
    assert described == []


def test_notify_work_done_when_workspace_missing(webhook_file: Path) -> None:
    """ワークスペースが見つからなければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []

    def describe() -> None:
        """ワークスペースが見つからない。"""
        return

    # 実行
    thread = notify.notify_work_done(
        WORKSPACE_ID,
        describe,
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert sent == []


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        pytest.param("stop_requested", "停止の依頼", id="stop-requested"),
        pytest.param("force_stopped", "強制停止", id="force-stopped"),
        pytest.param("crashed", "異常終了", id="crashed"),
        pytest.param("stop_failed", "停止処理の失敗", id="stop-failed"),
        pytest.param("session_ended", "Claude Code の終了", id="session-ended"),
        pytest.param("rate_limited", "利用上限", id="rate-limited"),
        pytest.param("usage_threshold", "利用枠の残りが少ないため切り替え", id="usage-threshold"),
        pytest.param("restart_failed", "起動し直しの失敗", id="restart-failed"),
    ],
)
def test_build_stopped_content(reason: notify.StopReason, text: str) -> None:
    """止まった理由ごとの文言と URL の 2 行（正常系）。"""
    # 実行
    result = notify.build_stopped_content("家計簿", reason, PAGE_URL)
    # 検証
    assert result == f"家計簿: 停止しました（{text}）\nhttp://127.0.0.1:47800/w/mindstella-x-1/"


def test_build_stopped_content_when_no_url() -> None:
    """URL が無いときは 1 行（正常系）。"""
    # 実行
    result = notify.build_stopped_content("家計簿", "crashed", None)
    # 検証
    assert result == "家計簿: 停止しました（異常終了）"


def test_build_stopped_content_when_too_long() -> None:
    """上限を超える名前を切り詰める（正常系）。"""
    # 準備
    name = "あ" * 3000
    # 実行
    result = notify.build_stopped_content(name, "stop_requested", PAGE_URL)
    # 検証
    assert len(result) <= 2000
    assert result.endswith("…: 停止しました（停止の依頼）\nhttp://127.0.0.1:47800/w/mindstella-x-1/")
    assert result.startswith("あ")


def test_notify_stopped(webhook_file: Path) -> None:
    """1 回送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    described: list[bool] = []
    # 実行
    thread = notify.notify_stopped(
        WORKSPACE_ID,
        "stop_requested",
        _recording_describe(described, ("家計簿", "http://127.0.0.1:1/w/mindstella-x-1/")),
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert sent == [
        (WEBHOOK_URL, "家計簿: 停止しました（停止の依頼）\nhttp://127.0.0.1:1/w/mindstella-x-1/")
    ]


def test_notify_stopped_when_not_configured() -> None:
    """Webhook の設定が無ければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    described: list[bool] = []
    # 実行
    thread = notify.notify_stopped(
        WORKSPACE_ID,
        "crashed",
        _recording_describe(described, ("家計簿", None)),
        environ={},
        send=_recording_send(sent),
    )
    # 検証
    assert thread is None
    assert sent == []
    assert described == []


def test_notify_stopped_when_workspace_missing(webhook_file: Path) -> None:
    """ワークスペースが見つからなければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []

    def describe() -> None:
        """ワークスペースが見つからない。"""
        return

    # 実行
    thread = notify.notify_stopped(
        WORKSPACE_ID,
        "crashed",
        describe,
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert sent == []


@pytest.mark.parametrize(
    ("kind", "reason", "detail", "first_line"),
    [
        pytest.param(
            "start",
            "exit_code",
            "2",
            "家計簿: 起動時のフックが失敗しました（終了コード 2）",
            id="exit_code",
        ),
        pytest.param(
            "stop",
            "not_started",
            "",
            "家計簿: 終了時のフックが失敗しました（起動できない）",
            id="not_started",
        ),
        pytest.param(
            "start",
            "timeout",
            "30",
            "家計簿: 起動時のフックが失敗しました（30 秒で終了しない）",
            id="timeout",
        ),
    ],
)
def test_build_hook_failed_content(kind: HookKind, reason: HookFailure, detail: str, first_line: str) -> None:
    """種類と理由ごとの文言と URL の 2 行（正常系）。"""
    # 実行
    content = notify.build_hook_failed_content(
        "家計簿", kind, reason, detail, "http://127.0.0.1:8784/w/mindstella-x-1/"
    )
    # 検証
    assert content == f"{first_line}\nhttp://127.0.0.1:8784/w/mindstella-x-1/"


def test_build_hook_failed_content_when_too_long() -> None:
    """上限を超える名前を切り詰める（正常系）。"""
    # 実行
    content = notify.build_hook_failed_content(
        "家" * 3000, "start", "exit_code", "2", "http://127.0.0.1:8784/w/mindstella-x-1/"
    )
    # 検証
    assert len(content) <= 2000
    assert content.endswith(
        "起動時のフックが失敗しました（終了コード 2）\nhttp://127.0.0.1:8784/w/mindstella-x-1/"
    )


def test_notify_hook_failed(webhook_file: Path) -> None:
    """1 回送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    # 実行
    thread = notify.notify_hook_failed(
        "家計簿",
        "start",
        "exit_code",
        "2",
        "http://127.0.0.1:8784/w/mindstella-x-1/",
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert sent == [
        (
            WEBHOOK_URL,
            "家計簿: 起動時のフックが失敗しました（終了コード 2）\nhttp://127.0.0.1:8784/w/mindstella-x-1/",
        )
    ]


def test_notify_hook_failed_when_not_configured() -> None:
    """Webhook の設定が無ければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    # 実行
    thread = notify.notify_hook_failed(
        "家計簿",
        "start",
        "exit_code",
        "2",
        "http://127.0.0.1:8784/w/mindstella-x-1/",
        environ={},
        send=_recording_send(sent),
    )
    # 検証
    assert thread is None
    assert sent == []


def test_build_migration_failed_content() -> None:
    """名前と文言と例外のメッセージの 2 行（正常系）。"""
    # 実行
    content = notify.build_migration_failed_content("家計簿", "v0.14.0 の手順 9 に失敗しました")
    # 検証
    assert content == (
        "家計簿: 記録の移し替えに失敗したため、プレビューを配り始めませんでした\n"
        "v0.14.0 の手順 9 に失敗しました"
    )
    assert "http" not in content


def test_build_migration_failed_content_when_too_long() -> None:
    """上限を超える例外のメッセージの末尾を切り詰める（正常系）。"""
    # 実行
    content = notify.build_migration_failed_content("家計簿", "失" * 3000)
    # 検証
    assert len(content) <= 2000
    assert content.startswith("家計簿: 記録の移し替えに失敗したため、プレビューを配り始めませんでした\n")
    assert content.endswith("…")


def test_notify_migration_failed(webhook_file: Path) -> None:
    """名前と例外のメッセージの本文で 1 回送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    # 実行
    thread = notify.notify_migration_failed(
        "家計簿",
        "手順 9 に失敗しました",
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    assert thread is not None
    thread.join(timeout=10)
    # 検証
    assert thread.daemon is True
    assert sent == [
        (
            WEBHOOK_URL,
            "家計簿: 記録の移し替えに失敗したため、プレビューを配り始めませんでした\n手順 9 に失敗しました",
        )
    ]


def test_notify_migration_failed_when_not_configured() -> None:
    """Webhook の設定が無ければ送信しない（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    # 実行
    thread = notify.notify_migration_failed(
        "家計簿", "手順 9 に失敗しました", environ={}, send=_recording_send(sent)
    )
    # 検証
    assert thread is None
    assert sent == []


@pytest.mark.parametrize(
    ("reason", "text"),
    [
        pytest.param("draft", "入力欄に書きかけの文がある", id="draft"),
        pytest.param("dialog", "入力できない画面が開いている", id="dialog"),
        pytest.param("input_failed", "端末へ入力できない", id="input_failed"),
        pytest.param("reply_missing", "コメントを取り込まずに応答を終えた", id="reply_missing"),
    ],
)
def test_build_blocked_content(reason: notify.BlockedReason, text: str) -> None:
    """理由ごとの文言と URL の 2 行（正常系）。"""
    # 実行
    content = notify.build_blocked_content("家計簿", reason, PAGE_URL)
    # 検証
    assert content == f"家計簿: 送信したコメントを処理できません（{text}）\n{PAGE_URL}"


@pytest.mark.parametrize(
    ("error", "text"),
    [
        pytest.param("rate_limit", "利用上限に達した", id="rate_limit"),
        pytest.param("authentication_failed", "認証に失敗した", id="authentication_failed"),
        pytest.param("cloud_credential_error", "認証に失敗した", id="cloud_credential_error"),
        pytest.param("oauth_org_not_allowed", "アカウントを使用できない", id="oauth_org_not_allowed"),
        pytest.param("account_on_hold", "アカウントを使用できない", id="account_on_hold"),
        pytest.param("billing_error", "支払い情報に問題がある", id="billing_error"),
        pytest.param("invalid_request", "API が要求を拒否した", id="invalid_request"),
        pytest.param("model_not_found", "モデルを使用できない", id="model_not_found"),
        pytest.param("server_error", "API のサーバーのエラーが続いている", id="server_error"),
        pytest.param("max_output_tokens", "出力の上限に達した", id="max_output_tokens"),
        pytest.param("new_error", "API のエラーで応答が停止した: new_error", id="new_error"),
        pytest.param("unknown", "API のエラーで応答が停止した: unknown", id="unknown"),
    ],
)
def test_build_blocked_content_when_response_failed(error: str, text: str) -> None:
    """エラーの種類ごとの文言にする（正常系）。"""
    # 実行
    content = notify.build_blocked_content("家計簿", "response_failed", PAGE_URL, error=error)
    # 検証
    assert content == f"家計簿: 送信したコメントを処理できません（{text}）\n{PAGE_URL}"


@pytest.mark.parametrize(
    ("subject", "text"),
    [
        pytest.param("sends", "送信したコメントを処理できません", id="sends"),
        pytest.param("start", "起動後の作業を始められません", id="start"),
        pytest.param("work", "作業が止まっています", id="work"),
    ],
)
def test_build_blocked_content_when_subject(subject: notify.BlockedSubject, text: str) -> None:
    """対象ごとの文言にする（正常系）。"""
    # 実行
    content = notify.build_blocked_content("家計簿", "input_failed", PAGE_URL, subject=subject)
    # 検証
    assert content == f"家計簿: {text}（端末へ入力できない）\n{PAGE_URL}"


def test_notify_blocked_when_subject(webhook_file: Path) -> None:
    """対象とエラーの種類の文言で送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    # 実行
    thread = notify.notify_blocked(
        WORKSPACE_ID,
        "response_failed",
        lambda: ("家計簿", PAGE_URL),
        error="server_error",
        subject="work",
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=_recording_send(sent),
    )
    _join(thread)
    # 検証
    assert sent == [
        (WEBHOOK_URL, f"家計簿: 作業が止まっています（API のサーバーのエラーが続いている）\n{PAGE_URL}")
    ]


@pytest.mark.parametrize(
    ("configured", "expected", "logs"),
    [
        pytest.param(
            True,
            [(WEBHOOK_URL, f"家計簿: 送信したコメントを処理できません（端末へ入力できない）\n{PAGE_URL}")],
            0,
            id="configured",
        ),
        pytest.param(False, [], 1, id="not_configured"),
    ],
)
def test_notify_blocked(
    webhook_file: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    configured: bool,
    expected: list[tuple[str, str]],
    logs: int,
) -> None:
    """設定があれば 1 回送信する（正常系）。"""
    # 準備
    sent: list[tuple[str, str]] = []
    environ = {True: {"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)}, False: {}}[configured]
    caplog.set_level(logging.WARNING, logger="mindstella.notify")
    # 実行
    thread = notify.notify_blocked(
        WORKSPACE_ID, "input_failed", lambda: ("家計簿", PAGE_URL), environ=environ, send=_recording_send(sent)
    )
    _join(thread)
    # 検証
    assert (thread is not None) is configured
    assert sent == expected
    assert len([record for record in caplog.records if "input_failed" in record.getMessage()]) == logs


@pytest.mark.parametrize(
    ("is_disabled", "expected"),
    [
        pytest.param({"disable_mentions": True}, {"content": "本文", "allowed_mentions": {"parse": []}}, id="disabled"),
        pytest.param({}, {"content": "本文"}, id="default"),
    ],
)
def test_send_webhook_when_mentions_disabled(
    is_disabled: dict[str, bool], expected: dict[str, object]
) -> None:
    """メンションを無効にする（正常系）。"""
    # 準備
    calls: list[tuple[urllib.request.Request, float]] = []
    # 実行
    notify.send_webhook(WEBHOOK_URL, "本文", opener=_opener_returning(200, calls), **is_disabled)
    # 検証
    data = calls[0][0].data
    assert isinstance(data, bytes)
    assert json.loads(data) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param("a\r\nb\x1b[0m\u2028c", "a b [0m c", id="control"),
        pytest.param("あ" * 400, "あ" * 400, id="limit"),
        pytest.param("あ" * 401, "あ" * 399 + "…", id="over"),
    ],
)
def test_fit_dialog_text(text: str, expected: str) -> None:
    """1 行にして上限に収める（正常系）。"""
    # 実行・検証
    assert notify.fit_dialog_text(text) == expected


@pytest.mark.parametrize(
    ("kind", "url", "expected"),
    [
        pytest.param("allowed", PAGE_URL, f"家計簿: 確認画面の操作を自動で許可しました\n操作: a b\n理由: r\n{PAGE_URL}", id="allowed"),
        pytest.param("confirmation", PAGE_URL, f"家計簿: 確認画面で止まっています。端末で確認してください\n操作: a b\n理由: r\n{PAGE_URL}", id="confirmation"),
        pytest.param("confirmation_countdown", None, "家計簿: 確認画面が表示されています。回答が無ければ自動で拒否されます\n操作: a b\n理由: r", id="no-url"),
    ],
)
def test_build_dialog_content(kind: DialogNoticeKind, url: str | None, expected: str) -> None:
    """種類ごとの文言を使用する（正常系）。"""
    # 実行・検証
    assert notify.build_dialog_content("家計簿", kind, "a\nb", "r", url) == expected


def test_build_dialog_content_when_too_long() -> None:
    """名前を切り詰め、操作と理由を残す（正常系）。"""
    # 実行
    content = notify.build_dialog_content("あ" * 2000, "allowed", "z" * 500, "y" * 500, PAGE_URL)
    # 検証
    assert len(content) <= 2000
    assert content.count("z") == 399
    assert content.count("y") == 399


@pytest.mark.parametrize(
    ("is_configured", "described", "sent", "expected", "count", "logs"),
    [
        pytest.param(True, ("家計簿", PAGE_URL), True, True, 1, 0, id="sent"),
        pytest.param(True, ("家計簿", PAGE_URL), False, False, 1, 0, id="failed"),
        pytest.param(False, ("家計簿", PAGE_URL), True, False, 0, 1, id="not-configured"),
        pytest.param(True, None, True, False, 0, 0, id="no-workspace"),
        pytest.param(True, OSError("x"), True, False, 0, 0, id="describe-error"),
    ],
)
def test_notify_dialog(
    webhook_file: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    is_configured: bool,
    described: tuple[str, str] | OSError | None,
    sent: bool,
    expected: bool,
    count: int,
    logs: int,
) -> None:
    """設定の有無と結果を分ける（正常系）。"""
    # 準備
    threads: list[threading.Thread] = []
    environ = {True: {"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)}, False: {}}[is_configured]

    def describe() -> tuple[str, str] | None:
        """決めた名前を返却するか、例外を送出する。"""
        if isinstance(described, OSError):
            raise described
        return described

    def send(_url: str, _content: str, *, disable_mentions: bool) -> bool:
        """呼び出したスレッドを記録する。"""
        assert disable_mentions is True
        threads.append(threading.current_thread())
        return sent

    caplog.set_level(logging.WARNING, logger="mindstella.notify")
    # 実行
    result = notify.notify_dialog(
        WORKSPACE_ID, "confirmation", "操作", "断る理由", describe, environ=environ, send=send
    )
    # 検証
    assert result is expected
    assert threads == [threading.current_thread()] * count
    messages = [record.getMessage() for record in caplog.records]
    assert len([text for text in messages if "confirmation" in text and "断る理由" in text]) == logs


def test_notify_dialog_when_sent_by_webhook(webhook_file: Path) -> None:
    """送信の層のみを差し替えて、要求の中身を確認する（正常系）。"""
    # 準備
    calls: list[tuple[urllib.request.Request, float]] = []
    # 実行
    result = notify.notify_dialog(
        WORKSPACE_ID,
        "allowed",
        "コマンドの実行",
        "@everyone",
        lambda: ("家計簿", PAGE_URL),
        environ={"MINDSTELLA_DISCORD_WEBHOOK_FILE": str(webhook_file)},
        send=partial(notify.send_webhook, opener=_opener_returning(200, calls)),
    )
    # 検証
    data = calls[0][0].data
    assert isinstance(data, bytes)
    body = as_dict(cast("object", json.loads(data)))
    assert result is True
    assert len(calls) == 1
    assert len(as_str(body["content"]).split("\n")) == 4
    assert body["allowed_mentions"] == {"parse": []}


def _join(thread: threading.Thread | None) -> None:
    """送信するスレッドの終了を待つ（スレッドが無ければ待たない）。"""
    if thread is not None:
        thread.join(timeout=10)
