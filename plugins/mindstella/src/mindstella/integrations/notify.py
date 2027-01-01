"""Discord の Webhook へ MindStella のセッションの作業の完了と停止・許可の確認画面への対応と、配信のフックの失敗を送信する。"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from http.client import HTTPResponse

logger = logging.getLogger("mindstella.notify")

# 停止の通知に引き渡す止まった理由
StopReason = Literal[
    "stop_requested",
    "force_stopped",
    "crashed",
    "stop_failed",
    "session_ended",
    "rate_limited",
    "usage_threshold",
    "restart_failed",
]

# 止まった理由ごとの本文の括弧の中の文言（利用者が確認した文言）
STOP_REASON_TEXTS: dict[StopReason, str] = {
    "stop_requested": "停止の依頼",
    "force_stopped": "強制停止",
    "crashed": "異常終了",
    "stop_failed": "停止処理の失敗",
    "session_ended": "Claude Code の終了",
    "rate_limited": "利用上限",
    "usage_threshold": "利用枠の残りが少ないため切り替え",
    "restart_failed": "起動し直しの失敗",
}

# 停止の本文の 1 行目の名前の後ろの文言
STOPPED_TEXT = "停止しました"

# MindStella のセッションを動かせない理由
BlockedReason = Literal["draft", "dialog", "input_failed", "reply_missing", "response_failed"]

# 動かせないことの本文の 1 行目の名前の後ろの文言
BLOCKED_TEXT = "送信したコメントを処理できません"

# 取り込んでいない送信が無く、起動メッセージを確定できない場合の、本文の 1 行目の名前の後ろの文言
START_BLOCKED_TEXT = "起動後の作業を始められません"

# 取り込んでいない送信が無く、途切れた応答を再開できない場合の、本文の 1 行目の名前の後ろの文言
WORK_BLOCKED_TEXT = "作業が止まっています"

# 動かせないことの通知の対象（送信したコメント・起動後の作業・途切れた作業）
BlockedSubject = Literal["sends", "start", "work"]

# 対象ごとの、本文の 1 行目の名前の後ろの文言
BLOCKED_SUBJECT_TEXTS: dict[BlockedSubject, str] = {
    "sends": BLOCKED_TEXT,
    "start": START_BLOCKED_TEXT,
    "work": WORK_BLOCKED_TEXT,
}

# 動かせない理由ごとの本文の括弧の中の文言（response_failed は、下の表に無い種類のエラーに使用する）
BLOCKED_REASON_TEXTS: dict[BlockedReason, str] = {
    "draft": "入力欄に書きかけの文がある",
    "dialog": "入力できない画面が開いている",
    "input_failed": "端末へ入力できない",
    "reply_missing": "コメントを取り込まずに応答を終えた",
    "response_failed": "API のエラーで応答が停止した: {error}",
}

# StopFailure のフックの error ごとの、本文の括弧の中の文言
RESPONSE_ERROR_TEXTS = {
    "rate_limit": "利用上限に達した",
    "authentication_failed": "認証に失敗した",
    "cloud_credential_error": "認証に失敗した",
    "oauth_org_not_allowed": "アカウントを使用できない",
    "account_on_hold": "アカウントを使用できない",
    "billing_error": "支払い情報に問題がある",
    "invalid_request": "API が要求を拒否した",
    "model_not_found": "モデルを使用できない",
    "server_error": "API のサーバーのエラーが続いている",
    "max_output_tokens": "出力の上限に達した",
}

# 許可の確認画面の通知の種類（自動で許可した・確認を求める・自動の拒否の秒読みがある画面で確認を求める）
DialogNoticeKind = Literal["allowed", "confirmation", "confirmation_countdown"]

# 種類ごとの、本文の 1 行目の名前の後ろの文言
DIALOG_TEXTS: dict[DialogNoticeKind, str] = {
    "allowed": "確認画面の操作を自動で許可しました",
    "confirmation": "確認画面で止まっています。端末で確認してください",
    "confirmation_countdown": "確認画面が表示されています。回答が無ければ自動で拒否されます",
}

# 確認画面の通知の操作の内容と理由の、それぞれの上限の文字数
DIALOG_TEXT_LIMIT = 400

# 失敗した配信のフックの種類
HookKind = Literal["start", "stop"]

# 配信のフックの失敗の理由
HookFailure = Literal["not_started", "exit_code", "timeout"]

# フックの失敗の本文の 1 行目の、フックの種類の後ろの文言
HOOK_FAILED_TEXT = "のフックが失敗しました"

# 移し替えの失敗の本文の 1 行目の名前の後ろの文言
MIGRATION_FAILED_TEXT = "記録の移し替えに失敗したため、プレビューを配り始めませんでした"

# フックの種類ごとの本文の文言
HOOK_KIND_TEXTS: dict[HookKind, str] = {
    "start": "起動時",
    "stop": "終了時",
}

# 失敗の理由ごとの本文の括弧の中の文言の書式（{detail} は終了コードか上限の秒数）
HOOK_FAILURE_TEXTS: dict[HookFailure, str] = {
    "not_started": "起動できない",
    "exit_code": "終了コード {detail}",
    "timeout": "{detail} 秒で終了しない",
}

# Webhook の設定のファイルの場所を受ける環境変数
WEBHOOK_FILE_ENV = "MINDSTELLA_DISCORD_WEBHOOK_FILE"

# Webhook へ送信するときの User-Agent（標準ライブラリの既定の値では Discord が 403 を返却する）
USER_AGENT = "DiscordBot (https://github.com/shuhei1101/mindstella, 1.0)"

# Discord の content の上限の文字数
CONTENT_LIMIT = 2000

# 送信の回数の制限を受けた応答のステータスコードと、読み込む本文の上限のバイト数
_TOO_MANY_REQUESTS = 429
_RETRY_BODY_BYTES = 65536

# 本文の 1 行目の名前の後ろの文言
DONE_TEXT = "作業が完了しました"

# 名前を切り詰めたときに末尾へ付ける文字
_ELLIPSIS = "…"

# 1 行にするために空白へ置き換える、改行と制御文字
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def read_webhook_url(environ: Mapping[str, str]) -> str | None:
    """WEBHOOK_FILE_ENV が指すファイルの 1 行目を Webhook の URL として返却する。使用できないときは None。"""
    path = environ.get(WEBHOOK_FILE_ENV, "")
    # 指定が無い・空: 通知を使用しない
    if not path:
        return None
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        # 参照できない: パスと中身は秘匿のため記録しない
        logger.warning("Webhook の設定を参照できない: %s", type(error).__name__)
        return None
    lines = text.splitlines()
    first = lines[0].strip() if lines else ""
    # 1 行目が http:// か https:// で始まるか
    if first.startswith(("http://", "https://")):
        return first
    return None


def build_content(name: str, url: str | None) -> str:
    """`{名前}: 作業が完了しました` と画面の URL の 2 行を、CONTENT_LIMIT 文字以内で組み立てる。"""
    return _fit_content(name, f": {DONE_TEXT}", url)


def build_stopped_content(name: str, reason: StopReason, url: str | None) -> str:
    """`{名前}: 停止しました（{止まった理由の文言}）` と画面の URL の 2 行を、CONTENT_LIMIT 文字以内で組み立てる。"""
    return _fit_content(name, f": {STOPPED_TEXT}（{STOP_REASON_TEXTS[reason]}）", url)


def build_blocked_content(
    name: str,
    reason: BlockedReason,
    url: str | None,
    *,
    error: str | None = None,
    subject: BlockedSubject = "sends",
) -> str:
    """`{名前}: {対象の文言}（{理由の文言}）` と画面の URL の 2 行を、CONTENT_LIMIT 文字以内で組み立てる。"""
    text = BLOCKED_REASON_TEXTS[reason]
    # 応答の失敗: エラーの種類ごとの文言にし、知らない種類は値を入れる
    if reason == "response_failed":
        text = RESPONSE_ERROR_TEXTS.get(error or "", text.format(error=error))
    return _fit_content(name, f": {BLOCKED_SUBJECT_TEXTS[subject]}（{text}）", url)


def fit_line(text: str, limit: int) -> str:
    """改行と制御文字を空白に置き換え、上限の文字数を超えた分を省略する。"""
    line = _CONTROL_CHARS.sub(" ", text)
    if len(line) <= limit:
        return line
    return f"{line[: limit - len(_ELLIPSIS)]}{_ELLIPSIS}"


def fit_dialog_text(text: str) -> str:
    """操作の内容か理由を 1 行にし、上限を超えた分を省略する。"""
    return fit_line(text, DIALOG_TEXT_LIMIT)


def build_dialog_content(
    name: str,
    kind: DialogNoticeKind,
    operation: str,
    reason: str,
    url: str | None,
    *,
    extra_lines: Sequence[str] = (),
) -> str:
    """確認画面の通知の本文（種類・操作・理由・加える行・画面の URL の行）を組み立てる。"""
    lines = (
        DIALOG_TEXTS[kind],
        f"操作: {fit_dialog_text(operation)}",
        f"理由: {fit_dialog_text(reason)}",
        *extra_lines,
    )
    return _fit_content(name, ": " + "\n".join(lines), url)


def build_hook_failed_content(
    name: str, kind: HookKind, reason: HookFailure, detail: str, url: str | None
) -> str:
    """`{名前}: {起動時 / 終了時}のフックが失敗しました（{理由の文言}）` と画面の URL の 2 行を、CONTENT_LIMIT 文字以内で組み立てる。"""
    reason_text = HOOK_FAILURE_TEXTS[reason].format(detail=detail)
    return _fit_content(name, f": {HOOK_KIND_TEXTS[kind]}{HOOK_FAILED_TEXT}（{reason_text}）", url)


def build_migration_failed_content(name: str, message: str) -> str:
    """`{名前}: {MIGRATION_FAILED_TEXT}` と例外のメッセージの 2 行を、CONTENT_LIMIT 文字以内で組み立てる。"""
    head = f": {MIGRATION_FAILED_TEXT}"
    content = f"{name}{head}\n{message}"
    if len(content) <= CONTENT_LIMIT:
        return content
    # 上限を超える: 例外のメッセージの末尾を切り詰めて _ELLIPSIS を付ける
    keep = CONTENT_LIMIT - len(name) - len(head) - len("\n") - len(_ELLIPSIS)
    if keep > 0:
        return f"{name}{head}\n{message[:keep]}{_ELLIPSIS}"
    # 1 行目だけで上限に届く: 名前の末尾も切り詰める
    return _fit_content(name, head, _ELLIPSIS)


def _fit_content(name: str, head_tail: str, url: str | None) -> str:
    """名前・1 行目の名前の後ろ・画面の URL を本文にし、上限を超えるときは名前の末尾を切り詰める。"""
    tail = head_tail
    # 画面の配信があれば 2 行目に URL を配置する
    if url:
        tail = f"{tail}\n{url}"
    if len(name) + len(tail) <= CONTENT_LIMIT:
        return f"{name}{tail}"
    # 上限を超える: 名前の末尾を切り詰めて _ELLIPSIS を付ける
    keep = max(CONTENT_LIMIT - len(tail) - len(_ELLIPSIS), 0)
    return f"{name[:keep]}{_ELLIPSIS}{tail}"


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookResult:
    """Webhook への送信の結果。"""

    is_sent: bool
    # 429 の応答で、次の送信まで待つように指定された秒数（無いか参照できなければ None）
    retry_after: float | None = None


def post_webhook(
    url: str,
    content: str,
    *,
    timeout: float | None = None,
    disable_mentions: bool = False,
    opener: Callable[..., Any] = urllib.request.urlopen,  # pyright: ignore[reportExplicitAny] urllib.request.urlopen を差し替える引数で、urlopen の戻り値の型が標準ライブラリの型定義で固定されていない
) -> WebhookResult:
    """本文を 1 回送信し、再送信の判断に使用する結果を返却する。URL を含めずに記録し、例外を送出しない。"""
    separator = "&" if "?" in url else "?"
    body: dict[str, object] = {"content": content}
    # 本文に入る `@everyone` などを、メンションとして扱わせない
    if disable_mentions:
        body["allowed_mentions"] = {"parse": []}
    request = urllib.request.Request(
        f"{url}{separator}wait=true",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    limit = wait_limits.sec("discord.send") if timeout is None else timeout
    started = time.monotonic()
    try:
        with cast("HTTPResponse", opener(request, timeout=limit)) as response:
            status = response.status
    except urllib.error.HTTPError as error:
        # 4xx・5xx の応答: ステータスコードだけを記録する
        logger.warning("Webhook への送信が失敗した: %s", error.code)
        retry_after = _read_retry_after(error) if error.code == _TOO_MANY_REQUESTS else None
        return WebhookResult(is_sent=False, retry_after=retry_after)
    except OSError as error:
        # 上限を過ぎた: 秒数と設定のキーを記録する
        if isinstance(getattr(error, "reason", None) or error, TimeoutError):
            logger.warning("Webhook への送信が失敗した: 時間切れ: %g 秒（設定のキー: discord.send.timeout_sec）", limit)
            return WebhookResult(is_sent=False)
        # 接続できない: 例外の文字列は URL を含むため種類だけを記録する
        logger.warning("Webhook への送信が失敗した: %s", type(error).__name__)
        return WebhookResult(is_sent=False)
    # 200 だけを成功とする（wait=true は投稿したメッセージを 200 で返却する）
    if status != 200:  # noqa: PLR2004
        logger.warning("Webhook への送信が失敗した: %s", status)
        return WebhookResult(is_sent=False)
    logger.info("Webhook への送信が成功した: %s（%.2f 秒）", status, time.monotonic() - started)
    return WebhookResult(is_sent=True)


def send_webhook(
    url: str,
    content: str,
    *,
    timeout: float | None = None,
    disable_mentions: bool = False,
    opener: Callable[..., Any] = urllib.request.urlopen,  # pyright: ignore[reportExplicitAny] urllib.request.urlopen を差し替える引数で、urlopen の戻り値の型が標準ライブラリの型定義で固定されていない
) -> bool:
    """`POST {url}?wait=true` に `{"content": 本文}` を送信し、結果を URL を含めずに記録する。例外を送出しない。"""
    result = post_webhook(
        url, content, timeout=timeout, disable_mentions=disable_mentions, opener=opener
    )
    return result.is_sent


def _read_retry_after(error: urllib.error.HTTPError) -> float | None:
    """429 の応答の本文から、次の送信まで待つ秒数を取り出す。参照できなければ None。"""
    try:
        data = cast("object", json.loads(error.read(_RETRY_BODY_BYTES)))
    except (OSError, ValueError):
        return None
    value = cast("dict[str, object]", data).get("retry_after") if isinstance(data, dict) else None
    # bool は int の仲間なので除く。無限大と NaN は、待つ時間にできない
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value < math.inf:
        return None
    return float(value)


def notify_work_done(
    workspace_id: str,
    describe: Callable[[], tuple[str, str | None] | None],
    *,
    environ: Mapping[str, str] = os.environ,
    send: Callable[[str, str], bool] = send_webhook,
) -> threading.Thread | None:
    """Webhook の設定があれば、daemon のスレッドで作業の完了の本文を組み立てて送信する。"""
    url = read_webhook_url(environ)
    # Webhook の設定が無い
    if url is None:
        return None
    logger.info("作業の完了を通知する: %s", workspace_id)
    return _start_send(url, describe, build_content, send)


def notify_stopped(
    workspace_id: str,
    reason: StopReason,
    describe: Callable[[], tuple[str, str | None] | None],
    *,
    environ: Mapping[str, str] = os.environ,
    send: Callable[[str, str], bool] = send_webhook,
) -> threading.Thread | None:
    """Webhook の設定があれば、daemon のスレッドで停止の本文を組み立てて送信する。"""
    url = read_webhook_url(environ)
    # Webhook の設定が無い
    if url is None:
        return None
    logger.info("停止を通知する: %s（%s）", workspace_id, reason)
    return _start_send(
        url, describe, lambda name, page_url: build_stopped_content(name, reason, page_url), send
    )


def notify_blocked(
    workspace_id: str,
    reason: BlockedReason,
    describe: Callable[[], tuple[str, str | None] | None],
    *,
    error: str | None = None,
    subject: BlockedSubject = "sends",
    environ: Mapping[str, str] = os.environ,
    send: Callable[[str, str], bool] = send_webhook,
) -> threading.Thread | None:
    """Webhook の設定があれば、daemon のスレッドで動かせないことの本文を組み立てて送信する。無ければ理由だけを記録する。"""
    url = read_webhook_url(environ)
    # Webhook の設定が無い: 利用者が記録から気づけるようにする
    if url is None:
        logger.warning("Webhook の設定が無いため、動かせないことを通知しない: %s（%s）", workspace_id, reason)
        return None
    logger.info("動かせないことを通知する: %s（%s）", workspace_id, reason)
    return _start_send(
        url,
        describe,
        lambda name, page_url: build_blocked_content(
            name, reason, page_url, error=error, subject=subject
        ),
        send,
    )


def notify_dialog(
    workspace_id: str,
    kind: DialogNoticeKind,
    operation: str,
    reason: str,
    describe: Callable[[], tuple[str, str | None] | None],
    *,
    extra_lines: Sequence[str] = (),
    environ: Mapping[str, str] = os.environ,
    send: Callable[..., bool] = send_webhook,
) -> bool:
    """Webhook の設定があれば、確認画面の通知を送信し、終わるまで待つ。無ければ種類と理由だけを記録する。例外を送出しない。"""
    url = read_webhook_url(environ)
    # Webhook の設定が無い: 利用者が記録から気づけるようにする
    if url is None:
        logger.warning(
            "Webhook の設定が無いため、確認画面への対応を通知しない: %s（%s: %s）",
            workspace_id,
            kind,
            fit_dialog_text(reason),
        )
        return False
    logger.info("確認画面への対応を通知する: %s（%s）", workspace_id, kind)
    try:
        described = describe()
        # ワークスペースが見つからない: 送信しない
        if described is None:
            return False
        name, page_url = described
        content = build_dialog_content(name, kind, operation, reason, page_url, extra_lines=extra_lines)
        return send(url, content, disable_mentions=True)
    except Exception as error:  # noqa: BLE001
        # 想定していない例外: 選択と記録の処理に影響させず、種類だけを記録する
        logger.error("通知の予期しないエラー: %s", type(error).__name__)  # noqa: TRY400
        return False


def notify_hook_failed(
    name: str,
    kind: HookKind,
    reason: HookFailure,
    detail: str,
    url: str | None,
    *,
    environ: Mapping[str, str] = os.environ,
    send: Callable[[str, str], bool] = send_webhook,
) -> threading.Thread | None:
    """Webhook の設定があれば、daemon のスレッドでフックの失敗の本文を送信する。"""
    webhook_url = read_webhook_url(environ)
    # Webhook の設定が無い
    if webhook_url is None:
        return None
    logger.info("フックの失敗を通知する: %s（%s）", kind, reason)
    return _start_send(
        webhook_url,
        lambda: (name, url),
        lambda described_name, page_url: build_hook_failed_content(
            described_name, kind, reason, detail, page_url
        ),
        send,
    )


def notify_migration_failed(
    name: str,
    message: str,
    *,
    environ: Mapping[str, str] = os.environ,
    send: Callable[[str, str], bool] = send_webhook,
) -> threading.Thread | None:
    """Webhook の設定があれば、daemon のスレッドで移し替えの失敗の本文を送信する。"""
    webhook_url = read_webhook_url(environ)
    # Webhook の設定が無い
    if webhook_url is None:
        return None
    logger.info("移し替えの失敗を通知する: %s", name)
    return _start_send(
        webhook_url,
        lambda: (name, None),
        lambda described_name, _page_url: build_migration_failed_content(described_name, message),
        send,
    )


def _start_send(
    url: str,
    describe: Callable[[], tuple[str, str | None] | None],
    compose: Callable[[str, str | None], str],
    send: Callable[[str, str], bool],
) -> threading.Thread:
    """名前と画面の URL を参照して本文を組み立て、送信する daemon のスレッドを起動する。"""

    def run() -> None:
        """名前と画面の URL を参照して送信する。"""
        try:
            described = describe()
            # ワークスペースが見つからない: 送信しない
            if described is None:
                return
            name, page_url = described
            send(url, compose(name, page_url))
        except Exception as error:  # noqa: BLE001
            # 想定していない例外: 呼び出し元の処理に影響させず、種類だけを記録する
            logger.error("通知の予期しないエラー: %s", type(error).__name__)  # noqa: TRY400

    thread = threading.Thread(target=run, name="mindstella-notify", daemon=True)
    thread.start()
    return thread
