"""使用中のアカウントの 5 時間と週間の利用枠を claude-balancer から取得し、画面へ返却する値にする。"""

from __future__ import annotations

from http import HTTPStatus
from typing import TYPE_CHECKING

from mindstella.features.sessions.usage_watch import BalancerUnavailableError, fetch_accounts
from mindstella.shared import state
from mindstella.shared.errors import ApiError
from mindstella.shared.store import is_dict

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from mindstella.shared.server_context import ResidentContext


# アカウントを使用中の status
_ACTIVE_STATUSES = ("running", "stopping", "restarting")


def screen_account_usage(
    workspace_id: str,
    ctx: ResidentContext,
    *,
    fetch: Callable[[str], list[dict[str, object]]] = fetch_accounts,
) -> dict[str, object]:
    """使用中のアカウントの `five_hour`・`seven_day` を返却する。対象のアカウントが無ければ問い合わせない。取得できなければ 502 の ApiError。"""
    current = state.read_session(ctx.state_root, workspace_id)
    row: Mapping[str, object] = {}
    if current is not None and current.status in _ACTIVE_STATUSES and current.balancer_account:
        try:
            accounts = fetch(ctx.home.query_url())
        except BalancerUnavailableError as error:
            raise ApiError(HTTPStatus.BAD_GATEWAY, "balancer", str(error)) from error
        row = next((row for row in accounts if row.get("account") == current.balancer_account), row)
    return {"five_hour": window_values(row, "fiveHour"), "seven_day": window_values(row, "sevenDay")}


def window_values(row: Mapping[str, object], key: str) -> dict[str, object] | None:
    """claude-balancer の行の利用枠 1 つを、`used_percentage` と `resets_at` にする。値が無ければ None。"""
    window = row.get(key)
    percentage = window.get("utilization") if is_dict(window) else None
    if not is_dict(window) or not isinstance(percentage, int | float):
        return None
    resets_at = window.get("resetsAt")
    return {
        "used_percentage": float(percentage),
        "resets_at": resets_at if isinstance(resets_at, str) else None,
    }
