"""使用中のアカウントの 5 時間と週間の利用枠を claude-balancer から取得し、画面へ返却する値にする。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mindstella.features.sessions.usage_watch import fetch_accounts

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from mindstella.shared.server_context import ResidentContext


def screen_account_usage(
    workspace_id: str,
    ctx: ResidentContext,
    *,
    fetch: Callable[[str], list[dict[str, object]]] = fetch_accounts,
) -> dict[str, object]:
    """使用中のアカウントの `five_hour`・`seven_day` を返却する。対象のアカウントが無ければ問い合わせない。取得できなければ 502 の ApiError。"""
    raise NotImplementedError


def window_values(row: Mapping[str, object], key: str) -> dict[str, object] | None:
    """claude-balancer の行の利用枠 1 つを、`used_percentage` と `resets_at` にする。値が無ければ None。"""
    raise NotImplementedError
