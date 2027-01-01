"""許可の一覧の直接の変更を見つけて記録し、通知待ちの変更を Discord の Webhook へ送信する。"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mindstella.features.allowlist import allowlist_records
from mindstella.features.allowlist.allowlist import TEXT_LIMIT, local_now, read_allowlist
from mindstella.features.allowlist.allowlist_records import CHANGE_LABELS
from mindstella.integrations import notify
from mindstella.shared import state

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import AllowlistFiles
    from mindstella.features.allowlist.allowlist_records import ChangeRoute, PendingNotice

logger = logging.getLogger("mindstella.allowlist")

# 再送信の間隔の上限の秒数
RETRY_LIMIT_SEC = 600.0

# 間隔の計算で、2 倍にする回数の上限（間隔の上限に届いた後に、値を大きくしない）
_MAX_DOUBLINGS = 20

# 1 要素に記載する場所の件数と、パス・セッションの ID・誤りの内容の上限の文字数
_SHOWN_PLACES = 3
_PATH_CHARS = 200
_DETAIL_CHARS = 400

# 見出し（項目の変更を含む / 書式の誤りのみ）
_CHANGED_HEADING = "許可の一覧が変更されました"
_INVALID_HEADING = "許可の一覧を使用できません"


@dataclass(frozen=True, slots=True, kw_only=True)
class NoticeBatch:
    """1 件の通知にまとめた本文と、含めた要素。"""

    content: str
    notices: tuple[PendingNotice, ...]


class AllowlistNotifier:
    """再送信の間隔と送信中のスレッドを持ち、見回り 1 回分の記録と送信をする。見回りのスレッドのみが使用する。"""

    def __init__(
        self,
        files: AllowlistFiles,
        *,
        interval: float,
        environ: Mapping[str, str] = os.environ,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = local_now,
        send: Callable[..., notify.WebhookResult] = notify.post_webhook,
    ) -> None:
        """一覧の場所・見回る間隔の秒数・Webhook の設定を参照する環境変数・再送信の間隔を測る時計・記録する日時を返却する関数・送信の関数を受ける。"""
        self._files = files
        self._interval = interval
        self._environ = environ
        self._clock = clock
        self._now = now
        self._send = send
        # 送信中のスレッドと、続けて失敗した回数・次に送信する時刻（送信中は、送信のスレッドのみが書き換える）
        self._thread: threading.Thread | None = None
        self._failures = 0
        self._next_at: float | None = None

    def check(self) -> None:
        """直接の変更を記録し、送信する時点に達していれば、別のスレッドで送信を始める。例外を送出しない。"""
        try:
            notices = self._record_edits()
            if notices and not self._is_waiting():
                self._start(notices)
        except Exception:
            # 一覧か記録を読み書きできない: 次の見回りで続ける
            logger.exception("mindstella.allowlist.check_failed")

    def _record_edits(self) -> tuple[PendingNotice, ...]:
        """直接の変更と書式の誤りを記録し、通知待ちの要素を返却する。"""
        files = self._files
        with state.allowlist_lock(files.state_root):
            record = allowlist_records.read_record(files.state_root)
            current = read_allowlist(files.path, home=files.home)
            latest = allowlist_records.with_file_edits(record, current, now=self._now())
            if latest == record:
                return record.notices
            allowlist_records.write_record(files.state_root, latest)
            # 件数の上限を超えた要素は、書き込みの時点で除かれる
            return latest.notices[-allowlist_records.PENDING_LIMIT :]

    def _is_waiting(self) -> bool:
        """送信中か、再送信の間隔が過ぎていないかを返却する。"""
        if self._thread is not None and self._thread.is_alive():
            return True
        return self._next_at is not None and self._clock() < self._next_at

    def _start(self, notices: tuple[PendingNotice, ...]) -> None:
        """Webhook の設定があれば送信のスレッドを始め、無ければ内容をログに記録して除く。"""
        url = notify.read_webhook_url(self._environ)
        if url is None:
            for notice in notices:
                logger.warning(
                    "Webhook の設定が無いため、許可の一覧の変更を通知しない: %s", _row(notice).removeprefix("- ")
                )
            self._finish(notices)
            return
        self._thread = threading.Thread(
            target=self._send_all, args=(url, notices), name="mindstella-allowlist", daemon=True
        )
        self._thread.start()

    def _send_all(self, url: str, notices: tuple[PendingNotice, ...]) -> None:
        """通知を順に送信し、成功した分を記録から除く。失敗したら、次に送信する時刻を決めて終える。"""
        retry_after = None
        try:
            for batch in compose_batches(notices, self._files.path):
                result = self._send(url, batch.content, disable_mentions=True)
                if not result.is_sent:
                    retry_after = result.retry_after
                    break
                self._finish(batch.notices)
                self._failures, self._next_at = 0, None
            else:
                return
        except Exception as error:  # noqa: BLE001
            # 想定していない例外: 文字列に URL を含む場合があるため、種類のみを記録する
            logger.error("許可の一覧の通知の予期しないエラー: %s", type(error).__name__)  # noqa: TRY400
        self._failures += 1
        self._next_at = self._clock() + retry_delay(
            self._failures, interval=self._interval, retry_after=retry_after
        )

    def _finish(self, notices: tuple[PendingNotice, ...]) -> None:
        """通知を終えた要素を、今の記録から除く。"""
        root = self._files.state_root
        with state.allowlist_lock(root):
            record = allowlist_records.read_record(root)
            allowlist_records.write_record(root, allowlist_records.without_notices(record, notices))


def compose_batches(notices: Sequence[PendingNotice], path: Path) -> list[NoticeBatch]:
    """通知待ちの要素を起きた順に、1 件の本文の上限に収まる単位でまとめる。"""
    batches: list[NoticeBatch] = []
    pending: list[PendingNotice] = []
    for notice in notices:
        content = _content([*pending, notice], path)
        # 上限を超える: 前の要素までを 1 件にし、この要素から次の通知を始める
        if pending and len(content) > notify.CONTENT_LIMIT:
            batches.append(NoticeBatch(content=_content(pending, path), notices=tuple(pending)))
            pending = []
        pending.append(notice)
    if pending:
        batches.append(NoticeBatch(content=_content(pending, path), notices=tuple(pending)))
    return batches


def retry_delay(failures: int, *, interval: float, retry_after: float | None) -> float:
    """続けて失敗した回数から、次に送信するまでの秒数を求める。`retry_after` の方が長ければ、その秒数にする。"""
    delay = min(interval * 2.0 ** min(failures, _MAX_DOUBLINGS), RETRY_LIMIT_SEC)
    return delay if retry_after is None else max(delay, retry_after)


def _content(notices: Sequence[PendingNotice], path: Path) -> str:
    """見出し・要素ごとの 1 行・一覧のファイルの場所を本文にする。"""
    has_change = any(notice.operation_changed is not None for notice in notices)
    heading = _CHANGED_HEADING if has_change else _INVALID_HEADING
    rows = [_row(notice) for notice in notices]
    return "\n".join([heading, *rows, f"ファイル: {notify.fit_line(str(path), _PATH_CHARS)}"])


def _row(notice: PendingNotice) -> str:
    """要素 1 件を、1 件の本文の上限に収まる 1 行にする。"""
    change = notice.operation_changed
    if change is None:
        detail = "" if notice.file_invalid is None else notice.file_invalid.detail
        fitted = notify.fit_line(detail, _DETAIL_CHARS)
        return f"- 書式の誤り: {fitted}。修正するまで、一覧による許可をしません"
    item = change.item
    places = "、".join(notify.fit_line(place.path, _PATH_CHARS) for place in item.places[:_SHOWN_PLACES])
    rest = len(item.places) - _SHOWN_PLACES
    places += f" ほか {rest} 件" if rest > 0 else ""
    operation = notify.fit_line(item.operation, TEXT_LIMIT)
    return (
        f"- {CHANGE_LABELS[change.action]}: {operation}（{item.id}）"
        f" 場所: {places} 経路: {_route_text(change.route)}"
    )


def _route_text(route: ChangeRoute) -> str:
    """変更した経路の文言を返却する。"""
    if route.tool is None:
        return "ファイルの直接の変更"
    parts = [] if route.tool.cwd is None else [notify.fit_line(route.tool.cwd, _PATH_CHARS)]
    if route.tool.claude_session_id is not None:
        parts.append(f"セッション {notify.fit_line(route.tool.claude_session_id, _PATH_CHARS)}")
    return f"MCP のツール（{'、'.join(parts) or '呼び出したセッションを特定できません'}）"
