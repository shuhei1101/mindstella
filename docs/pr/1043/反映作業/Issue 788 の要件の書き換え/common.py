"""Issue 788 の要件の書き換えの共通処理: Issue の本文の読み書きと、変更する文の置き換えを行う。

変更するのは要件 No 2 の 1 文のみで、切り戻しは同じ文の逆の置き換えで行う。
ほかの編集を巻き戻さないため、本文全体のバックアップは使用しない。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True

ISSUE_NUMBER = 788
ISSUE_PATH = f"repos/shuhei1101/mindstella/issues/{ISSUE_NUMBER}"
OLD_TEXT = "「送信」は挿入した全文を送信し、"
NEW_TEXT = (
    "右端のボタン「レビューに追加」は挿入した全文をレビュー中に追加し"
    "（[#1041](https://github.com/shuhei1101/mindstella/issues/1041) で「送信」から変更した）、"
)

# gh の 1 回の呼び出しの上限（通常は 2 秒以内に終わる呼び出しの 10 倍）
CALL_TIMEOUT_SEC = 20
# 一時的な通信エラーの試行回数と、最初の再試行までの間隔（以降は 2 倍にする）
MAX_ATTEMPTS = 3
FIRST_DELAY_SEC = 2
# スクリプト全体の上限（起動する側の待ちの上限 300 秒から余裕 20% を引いた値）
DEADLINE_SEC = 240

_OK = 200
_SERVER_ERROR = 500
_RATE_LIMITED = (403, 429)
_STARTED = time.monotonic()
_JST = timezone(timedelta(hours=9))


class WorkFailedError(Exception):
    """手順を続けられない失敗。"""


def _remaining() -> float:
    """スクリプト全体の上限までの残り時間を返却する。"""
    return DEADLINE_SEC - (time.monotonic() - _STARTED)


def _split_response(text: str) -> tuple[int, dict[str, str], str]:
    """`gh api -i` の出力を、状態コード・ヘッダー・本文に分ける。応答が無ければ状態コードは 0。"""
    head, _, body = text.replace("\r\n", "\n").partition("\n\n")
    matched = re.match(r"HTTP/\S+ (\d+)", head)
    if matched is None:
        return 0, {}, text
    headers = dict(line.lower().split(": ", 1) for line in head.split("\n")[1:] if ": " in line)
    return int(matched[1]), headers, body


def _rate_limit_wait(status: int, headers: dict[str, str]) -> float | None:
    """レートリミットの応答なら、回復までの秒数を返却する。それ以外は None。"""
    if status not in _RATE_LIMITED:
        return None
    if "retry-after" in headers:
        return float(headers["retry-after"])
    if headers.get("x-ratelimit-remaining") == "0" and "x-ratelimit-reset" in headers:
        return max(0.0, float(headers["x-ratelimit-reset"]) - time.time())
    return None


def _call_once(args: list[str], stdin: str | None) -> tuple[int, dict[str, str], str, str]:
    """`gh api -i` を 1 回実行し、状態コード・ヘッダー・本文・標準エラーを返却する。"""
    command = ["gh", "api", "-i", *args]
    try:
        done = subprocess.run(command, input=stdin, capture_output=True, text=True, timeout=CALL_TIMEOUT_SEC, check=False)
    except subprocess.TimeoutExpired:
        return 0, {}, "", f"{CALL_TIMEOUT_SEC} 秒で打ち切りました"
    return *_split_response(done.stdout), done.stderr.strip()


def _pause(seconds: float, reason: str) -> None:
    """残り時間に収まれば待つ。収まらなければ、回復の時刻を添えて失敗にする。"""
    if seconds + CALL_TIMEOUT_SEC > _remaining():
        until = datetime.now(_JST) + timedelta(seconds=seconds)
        raise WorkFailedError(f"{reason}（再試行できる時刻: {until:%Y-%m-%d %H:%M:%S} JST）")
    time.sleep(seconds)


def read_body() -> str:
    """Issue の本文を返却する。"""
    return _request([ISSUE_PATH], None, None)


def write_body(body: str) -> None:
    """Issue の本文を書き換える。再試行の前に、書き換え済みかを再判定する。"""
    _request(["--method", "PATCH", ISSUE_PATH, "--input", "-"], json.dumps({"body": body}), body)


def _request(args: list[str], stdin: str | None, wanted: str | None) -> str:
    """一時的な失敗とレートリミットを再試行し、応答の Issue の本文を返却する。"""
    error = ""
    for attempt in range(MAX_ATTEMPTS):
        # 書き込みの再試行: 前の試行が届いていれば書き込まない
        if attempt > 0 and wanted is not None and read_body() == wanted:
            return wanted
        status, headers, body, stderr = _call_once(args, stdin)
        if status == _OK:
            return str(json.loads(body)["body"]).replace("\r\n", "\n")
        error = f"gh api {' '.join(args)}: HTTP {status}\n{stderr or body[:500]}"
        limited = _rate_limit_wait(status, headers)
        # 回復しない失敗（認証・権限・対象が無い など）は再試行しない
        if limited is None and 0 < status < _SERVER_ERROR:
            break
        if attempt + 1 < MAX_ATTEMPTS:
            _pause(FIRST_DELAY_SEC * 2**attempt if limited is None else limited, error)
    raise WorkFailedError(error)


def state_of(body: str) -> str:
    """本文の状態を返却する。`before`（変更前）・`after`（変更後）・`unknown`（どちらでもない）。"""
    counts = (body.count(OLD_TEXT), body.count(NEW_TEXT))
    return {(1, 0): "before", (0, 1): "after"}.get(counts, "unknown")
