"""実際のセッションでの記録の確認: 借りたアカウント名・利用枠・コンテキストの割合を、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1161/反映作業/実際のセッションでの記録の確認/確認.py
"""

from __future__ import annotations

import sys
import time

sys.dont_write_bytecode = True

import common

# 最初の応答の終わりを待つ上限と、確認の間隔の秒数（起動する側の上限の 600 秒に、ほかの要求を含めて収める）
REPLY_TIMEOUT_SEC = 300
POLL_SEC = 5

# 利用枠の取得の時点の違いで値が異なる場合に、比べ直す回数
USAGE_ATTEMPTS = 3


def find_account() -> tuple[str, dict[str, object]] | None:
    """セッションの記録のアカウント名が、claude-balancer のアカウント名であることを確認し、名前と作成の記録を返却する。"""
    step = "借りたアカウント名"
    try:
        rows = common.request("GET", f"{common.BALANCER_URL}/accounts")["accounts"]
        names = [str(row["account"]) for row in rows]
        common.show("アカウントの一覧の読み取り", "ok", f"{len(names)} 件")
        record = common.read_record()
        if record is None:
            common.show(step, "failed", "確認用のワークスペースが無い")
            return None
        session = common.read_session(str(record["id"]))
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return None
    account = session.get("balancer_account")
    passed = session.get("status") == "running" and account in names
    common.show(step, "ok" if passed else "failed", f"status {session.get('status')}、balancer_account {account}")
    return (str(account), record) if passed else None


def check_usage(account: str, record: dict[str, object]) -> bool:
    """利用枠の API の値が、claude-balancer のアカウントの行と一致する。"""
    step = "利用枠"
    try:
        for _attempt in range(USAGE_ATTEMPTS):
            usage = common.request("GET", f"{common.SERVER_URL}{common.preview_path(record)}/api/session/usage")
            rows = common.request("GET", f"{common.BALANCER_URL}/accounts")["accounts"]
            row = next(row for row in rows if row["account"] == account)
            shown = [(usage[key] or {}).get("used_percentage") for key in ("five_hour", "seven_day")]
            actual = [(row[key] or {}).get("utilization") for key in ("fiveHour", "sevenDay")]
            if shown == actual:
                common.show(step, "ok", f"5 時間 {shown[0]}、週間 {shown[1]}")
                return True
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return False
    common.show(step, "failed", f"画面の API {shown}、claude-balancer {actual}")
    return False


def check_screen(account: str, record: dict[str, object]) -> bool:
    """画面の状態の API が、同じアカウント名と、応答の後のコンテキストの割合を返却する。"""
    step = "画面の状態の API"
    deadline = time.monotonic() + REPLY_TIMEOUT_SEC
    values: dict[str, object] = {}
    try:
        while time.monotonic() < deadline:
            values = common.request("GET", f"{common.SERVER_URL}{common.preview_path(record)}/api/session")
            context = values.get("context") or {}
            if values.get("balancer_account") != account or values.get("activity") == "stopped":
                break
            if context.get("used_percentage") is not None:
                common.show(step, "ok", f"balancer_account {account}、コンテキスト {context['used_percentage']}%（上限 {context['max_tokens']}）")
                return True
            time.sleep(POLL_SEC)
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return False
    seen = {key: values.get(key) for key in ("activity", "balancer_account", "context")}
    common.show(step, "failed", f"{REPLY_TIMEOUT_SEC} 秒までに割合を取得できないか、アカウント名が異なる: {seen}")
    return False


def main() -> int:
    """待ちを含む判定を最後に実行する。"""
    found = find_account()
    if found is None:
        common.show("利用枠", "missing", "未実行: 借りたアカウント名を確認できないため")
        common.show("画面の状態の API", "missing", "未実行: 借りたアカウント名を確認できないため")
        return 1
    usage = check_usage(*found)
    return 0 if check_screen(*found) and usage else 1


if __name__ == "__main__":
    sys.exit(main())
