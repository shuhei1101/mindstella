"""claude-balancer のコマンドに指定する値と、アカウントの一覧の取得。"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from typing import TYPE_CHECKING, cast

from mindstella.shared import wait_limits
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from http.client import HTTPResponse

# claude-balancer の exec に引き渡すクライアントの名前
BALANCER_CLIENT = "mindstella"

# claude-balancer の exec が子プロセスを起動せずに終わるときの終了コード
NO_ACCOUNT_EXIT = 125

# 切り替え先の判定に指定する貸与の種類（exec が借りる種類と同じ）
_LEASE_KIND = "long"


class BalancerUnavailableError(Exception):
    """claude-balancer につながらないか、応答が読み込めない。"""


def fetch_accounts(base_url: str) -> list[dict[str, object]]:
    """claude-balancer の `GET /accounts` の `accounts` を、このクライアントへの貸与の可否とともに返却する。"""
    query = urllib.parse.urlencode({"client": BALANCER_CLIENT, "kind": _LEASE_KIND})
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
