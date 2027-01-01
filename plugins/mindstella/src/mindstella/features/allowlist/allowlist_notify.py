"""許可の一覧の直接の変更を見つけて記録し、通知待ちの変更を Discord の Webhook へ送信する。"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mindstella.features.allowlist.allowlist import local_now
from mindstella.integrations import notify

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from datetime import datetime
    from pathlib import Path

    from mindstella.features.allowlist.allowlist import AllowlistFiles
    from mindstella.features.allowlist.allowlist_records import PendingNotice

# 再送信の間隔の上限の秒数
RETRY_LIMIT_SEC = 600.0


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
        raise NotImplementedError

    def check(self) -> None:
        """直接の変更を記録し、送信する時点に達していれば、別のスレッドで送信を始める。例外を送出しない。"""
        raise NotImplementedError


def compose_batches(notices: Sequence[PendingNotice], path: Path) -> list[NoticeBatch]:
    """通知待ちの要素を起きた順に、1 件の本文の上限に収まる単位でまとめる。"""
    raise NotImplementedError


def retry_delay(failures: int, *, interval: float, retry_after: float | None) -> float:
    """続けて失敗した回数から、次に送信するまでの秒数を求める。`retry_after` の方が長ければ、その秒数にする。"""
    raise NotImplementedError
