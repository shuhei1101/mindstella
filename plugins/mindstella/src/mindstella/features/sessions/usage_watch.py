"""起動中の MindStella のセッションが使用中のアカウントの利用枠を claude-balancer に問い合わせ、しきい値以上なら再起動する。"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, cast

from mindstella.features.claude_input import response_records
from mindstella.features.sessions import sessions
from mindstella.shared import config_defaults, state, wait_limits
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Callable
    from http.client import HTTPResponse

    from mindstella.shared.server_context import ResidentContext

logger = logging.getLogger("mindstella.usage_watch")

# 見回る間隔を上書きする環境変数
_USAGE_WATCH_INTERVAL_ENV = "MINDSTELLA_USAGE_WATCH_INTERVAL"

# 貸せない理由のうち、利用枠がしきい値以上を表す値
OVER_THRESHOLD_REASONS = ("five_hour_over_threshold", "seven_day_over_threshold")

# 切り替え先の判定に指定する貸与の種類（exec が借りる種類と同じ）
_LEASE_KIND = "long"

# 再起動の契機
_RESTART_REASON = "usage_threshold"


class BalancerUnavailableError(Exception):
    """claude-balancer につながらないか、応答が読み込めない。"""


def fetch_accounts(base_url: str) -> list[dict[str, object]]:
    """claude-balancer の `GET /accounts` の `accounts` を、このクライアントへの貸与の可否とともに返却する。"""
    query = urllib.parse.urlencode({"client": sessions.BALANCER_CLIENT, "kind": _LEASE_KIND})
    url = f"{base_url.rstrip('/')}/accounts?{query}"
    try:
        with cast("HTTPResponse", urllib.request.urlopen(url, timeout=wait_limits.sec("claude_balancer.query"))) as response:
            body = cast("object", json.loads(response.read()))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        msg = f"{url}: {wait_limits.failure_reason(error, wait_limits.describe('claude_balancer.query'))}"
        raise BalancerUnavailableError(msg) from error
    accounts = body.get("accounts") if is_dict(body) else None
    if not is_list(accounts):
        msg = f"{url}: accounts が配列ではありません"
        raise BalancerUnavailableError(msg)
    return [row for row in accounts if is_dict(row)]


def _is_available(row: dict[str, object]) -> bool:
    """アカウントの行が、このクライアントへ貸せることを示すか。`lease` を持たない行は貸せないものとして扱う。"""
    lease = row.get("lease")
    return is_dict(lease) and lease.get("available") is True


def choose_restarts(
    sessions_by_workspace: dict[str, dict[str, object]],
    accounts: list[dict[str, object]],
    *,
    release_on_limit: bool,
) -> list[str]:
    """使用中のアカウントがしきい値以上で、切り替え先がある MindStella のセッションのワークスペースの ID を選ぶ。"""
    reasons = {row.get("account"): row.get("unavailableReason") for row in accounts}
    available = {row.get("account") for row in accounts if _is_available(row)}
    chosen: list[str] = []
    for workspace_id, session in sessions_by_workspace.items():
        account = session.get("balancer_account")
        # 使用中のアカウントがしきい値以上でない（一覧に無いものを含む）: 続ける
        if reasons.get(account) not in OVER_THRESHOLD_REASONS:
            continue
        # ほかに借りられるアカウントが無い: 切り替え先が無いので今のアカウントで続ける
        if not available - {account}:
            continue
        # 指定したアカウントを解除しない設定: 指定したアカウントのまま続ける
        if session.get("specified_account") and not release_on_limit:
            continue
        chosen.append(workspace_id)
    return chosen


def watch_usage_once(
    ctx: ResidentContext,
    *,
    fetch: Callable[[str], list[dict[str, object]]] = fetch_accounts,
    restart: Callable[[str], bool] | None = None,
) -> int | None:
    """見回る対象を 1 回照らして再起動し、再起動した数を返却する。問い合わせに失敗したら None。"""
    targets: dict[str, dict[str, object]] = {}
    for workspace_id in state.read_ids(ctx.state_root):
        current = state.read_session(ctx.state_root, workspace_id)
        # 起動中で、止める予定も書き込みの待ちも、待っている作業も無く、貸したアカウントが分かるものだけを見回る
        if (
            current is not None
            and current.status == "running"
            and not current.close_pending
            and not current.pending_write
            and current.balancer_account
            and not response_records.is_waiting(
                response_records.read_response_record(ctx.state_root, workspace_id, current)
            )
        ):
            targets[workspace_id] = {
                "balancer_account": current.balancer_account,
                "specified_account": current.specified_account,
            }
    # 見回る対象が無い: 問い合わせない
    if not targets:
        return 0
    try:
        accounts = fetch(ctx.home.query_url())
    except BalancerUnavailableError:
        return None
    request: Callable[[str], bool] = restart or (
        lambda workspace_id: sessions.request_restart(workspace_id, _RESTART_REASON, ctx)
    )
    reasons = {row.get("account"): row.get("unavailableReason") for row in accounts}
    count = 0
    for workspace_id in choose_restarts(targets, accounts, release_on_limit=ctx.home.release_on_limit):
        account = targets[workspace_id]["balancer_account"]
        logger.info(
            "mindstella.usage.over_threshold",
            extra={
                "workspace_id": workspace_id,
                "account": account,
                "unavailable_reason": reasons.get(account),
            },
        )
        if request(workspace_id):
            count += 1
    return count


def start_usage_watch(ctx: ResidentContext, stop: threading.Event) -> threading.Thread | None:
    """間隔ごとに watch_usage_once を呼ぶ daemon のスレッドを始める。claude-balancer が無ければ始めない。"""
    if shutil.which("claude-balancer") is None:
        return None
    interval = float(
        os.environ.get(_USAGE_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[_USAGE_WATCH_INTERVAL_ENV]
    )

    def loop() -> None:
        """stop が立つまで見回り、問い合わせの失敗は失敗し始めた回だけ記録する。"""
        failing = False
        while not stop.wait(interval):
            try:
                result = watch_usage_once(ctx)
            except Exception:
                logger.exception("mindstella.usage.watch_failed")
                continue
            # 成功から失敗に変わった: 1 回だけ記録する
            if result is None and not failing:
                logger.warning("mindstella.usage.query_failed", extra={"url": ctx.home.query_url()})
            failing = result is None

    thread = threading.Thread(target=loop, name="mindstella-usage-watch", daemon=True)
    thread.start()
    return thread
