"""端末の設定からの廃止した種類の削除で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import http.client
import json
import random
import re
import shutil
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard, cast

if TYPE_CHECKING:
    from collections.abc import Callable

sys.dont_write_bytecode = True

import yaml  # noqa: E402

# project-index の端末の設定の API
API_HOST = "127.0.0.1"
API_PORT = 8786
# 廃止した種類を削除する配信元
TARGET = "mindstella"
# 削除する廃止済みの種類
REMOVED = ("module", "er")
# 端末の設定のファイルと、バックアップの配置先・名前
SETTINGS = Path("/home/shuhei2441/.config/project-index/settings.yaml")
BACKUP_DIR = Path("/home/shuhei2441/.config/project-index/bk")
BACKUP_NAME = re.compile(r"settings\.yaml\.bak-\d{8}-\d{6}-pr1131")
# 配信元の設定（端末の設定の行の config が指す develop のワークツリーのファイル）
CONFIG = Path("/home/shuhei2441/repo/mindstella/.claude/worktrees/develop/project-index.yaml")
# 実行の全体の期限。要求 1 回の上限は、この期限までの残り時間にする（ハングの検知のみに使用する）
# 高負荷の間に実測した GET /settings/sources の最大 38 秒（2026-12-22）の 10 倍は、外側のコマンドの待ちの上限 300 秒を超える
# そのため外側の上限から導き、余裕 50% を除いた 300 ÷ 1.5 = 200 秒にする（規約『資源値の決め方』）
DEADLINE_SEC = 200
STARTED = time.monotonic()
# 一時的なエラーの試行の回数と、指数バックオフの 1 回目の間隔の上限（1 秒・2 秒。0 からのジッター）
ATTEMPTS = 3
BACKOFF_BASE_SEC = 1
# 成功の状態コード・古い version を送信した場合の状態コード・失敗（4xx）と一時的なエラー（5xx）の状態コードの下限
HTTP_OK = 200
HTTP_CONFLICT = 409
HTTP_CLIENT_ERROR = 400
HTTP_SERVER_ERROR = 500


class TransientError(Exception):
    """一時的な通信エラー（接続の失敗・タイムアウト・5xx）。"""


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    """JSON・YAML のオブジェクトか。"""
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    """JSON・YAML の配列か。"""
    return isinstance(value, list)


def _remaining() -> float:
    """実行の全体の期限までの残り時間（秒）を返却する。期限を過ぎていれば `RuntimeError`。"""
    remaining = DEADLINE_SEC - (time.monotonic() - STARTED)
    if remaining <= 0:
        message = f"実行の全体の期限 {DEADLINE_SEC} 秒を過ぎました"
        raise RuntimeError(message)
    return remaining


def _send(method: str, path: str, body: object | None = None) -> tuple[int, object]:
    """端末の設定の API を 1 回呼び、状態コードと本文（成功は JSON、失敗は文字列）を返却する。"""
    data = None if body is None else json.dumps(body).encode()
    connection = http.client.HTTPConnection(API_HOST, API_PORT, timeout=_remaining())
    try:
        connection.request(method, path, body=data, headers={"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        response = connection.getresponse()
        status = response.status
        text = response.read().decode(errors="replace")
        if status >= HTTP_SERVER_ERROR:
            message = f"{method} {path}: {status} {text}"
            raise TransientError(message)
        if status >= HTTP_CLIENT_ERROR:
            return status, text
        result = cast("object", json.loads(text or "null"))
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        message = f"{method} {path}: {error!r}"
        raise TransientError(message) from error
    finally:
        connection.close()
    return status, result


def _wait(attempt: int) -> None:
    """次の試行の前に、指数バックオフ + ジッターで待つ（最後の試行の後は待たない）。"""
    if attempt < ATTEMPTS - 1:
        # ジッターは暗号の用途ではない
        backoff = random.uniform(0, BACKOFF_BASE_SEC * (1 << attempt))
        time.sleep(min(backoff, _remaining()))


def fetch() -> tuple[str, dict[str, object]]:
    """端末の設定の `version` と対象の配信元の行を返却する。取得できなければ `RuntimeError`。"""
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            status, body = _send("GET", "/settings/sources")
        except TransientError as error:
            last = str(error)
            _wait(attempt)
            continue
        if status != HTTP_OK:
            message = f"GET /settings/sources: {status} {body}"
            raise RuntimeError(message)
        if not is_object(body) or not is_array(rows := body.get("sources")):
            message = f"GET /settings/sources: 応答に sources がありません: {body}"
            raise RuntimeError(message)
        row = next((row for row in rows if is_object(row) and row.get("id") == TARGET), None)
        if row is None:
            message = f"GET /settings/sources: 端末の設定に {TARGET} の行がありません"
            raise RuntimeError(message)
        return str(body["version"]), row
    raise RuntimeError(last)


def apply_kinds(
    version: str, row: dict[str, object], plan: Callable[[list[str]], list[str]]
) -> None:
    """`write_api_kinds` を `plan` の並びへ書き換える。適用できなければ `RuntimeError`。

    失敗したら行を再取得し、適用済み（`plan` で変わらない）なら終える。
    未適用なら、再取得した `version` と並びから送信内容を再作成して再送信する。
    """
    path = f"/settings/sources/{TARGET}"
    last = ""
    for attempt in range(ATTEMPTS):
        kinds = plan(write_api_kinds(row))
        body = {
            "expectedVersion": version,
            "source": {"direct_commit": {"write_api_kinds": kinds}},
        }
        try:
            status, result = _send("PATCH", path, body)
        except TransientError as error:
            last = str(error)
        else:
            if status == HTTP_OK:
                return
            last = f"PATCH {path}: {status} {result}"
            # 409 は端末の設定が先に変わった場合。再取得した version で再送信する
            if status != HTTP_CONFLICT:
                raise RuntimeError(last)
        _wait(attempt)
        version, row = fetch()
        current = write_api_kinds(row)
        if plan(current) == current:
            return
    raise RuntimeError(last)


def config_kinds() -> list[str]:
    """配信元の設定の `direct_commit.kinds` の種類の ID を返却する。"""
    config = cast("object", yaml.safe_load(CONFIG.read_text(encoding="utf-8")))
    direct = config.get("direct_commit") if is_object(config) else None
    kinds = direct.get("kinds") if is_object(direct) else None
    return [_kind_id(kind) for kind in kinds] if is_array(kinds) else []


def _kind_id(item: object) -> str:
    """種類の要素（文字列か `{id, body}` のオブジェクト）から種類の ID を返却する。"""
    return str(item["id"]) if is_object(item) else str(item)


def write_api_kinds(row: dict[str, object]) -> list[str]:
    """端末の設定の API の行の `directCommit.writeApiKinds` を返却する。"""
    direct = row.get("directCommit")
    kinds = direct.get("writeApiKinds") if is_object(direct) else None
    return [str(kind) for kind in kinds] if is_array(kinds) else []


def without_removed(kinds: list[str]) -> list[str]:
    """廃止した種類を除いた並びを返却する。"""
    return [kind for kind in kinds if kind not in REMOVED]


def restored(kinds: list[str], before: list[str]) -> list[str]:
    """廃止した種類を、変更前の並び `before` の位置に戻した並びを返却する。ほかの種類の追加・変更は維持する。"""
    result = list(kinds)
    for index, kind in enumerate(before):
        if kind not in REMOVED or kind in result:
            continue
        # 変更前に直前にあった種類の後ろに入れる。その種類が無ければ先頭に入れる
        previous = next((name for name in reversed(before[:index]) if name in result), None)
        result.insert(0 if previous is None else result.index(previous) + 1, kind)
    return result


def back_up() -> Path:
    """端末の設定のファイルのバックアップを取り、内容の一致を確認してパスを返却する。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / f"settings.yaml.bak-{time.strftime('%Y%m%d-%H%M%S')}-pr1131"
    shutil.copy2(SETTINGS, backup)
    if backup.read_bytes() != SETTINGS.read_bytes():
        message = f"バックアップの内容が一致しません: {backup}"
        raise RuntimeError(message)
    return backup


def file_kinds(path: Path) -> list[str]:
    """端末の設定のファイルにある、対象の配信元の `write_api_kinds` を返却する。"""
    settings = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    rows = settings.get("sources") if is_object(settings) else None
    row = next((row for row in rows if is_object(row) and row.get("id") == TARGET), None) if is_array(rows) else None
    direct = row.get("direct_commit") if row else None
    kinds = direct.get("write_api_kinds") if is_object(direct) else None
    return [str(kind) for kind in kinds] if is_array(kinds) else []


def latest_backup() -> Path | None:
    """自分の作業 PR のバックアップのうち、廃止した種類を全て持つ最新のものを返却する。"""
    paths = sorted(path for path in BACKUP_DIR.glob("*") if BACKUP_NAME.fullmatch(path.name))
    return next((path for path in reversed(paths) if set(REMOVED) <= set(file_kinds(path))), None)


def violations() -> list[object]:
    """管理の MCP の `check_project` を呼び、配信元の設定の違反を返却する。呼べなければ `RuntimeError`。"""
    arguments = {"path": str(CONFIG), "format": "json"}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "check_project", "arguments": arguments}}
    status, answer = _send("POST", "/_admin/mcp", body)
    result = answer.get("result") if is_object(answer) else None
    content = result.get("content") if is_object(result) else None
    first = content[0] if is_array(content) and content else None
    text = str(first["text"]) if is_object(first) else str(answer)
    if status != HTTP_OK or not is_object(result) or result.get("isError"):
        message = f"check_project: {status} {text}"
        raise RuntimeError(message)
    checked = cast("object", json.loads(text))
    if not is_object(checked) or checked.get("registered_id") != TARGET:
        message = f"check_project: {TARGET} の結果ではありません: {text[:500]}"
        raise RuntimeError(message)
    # 違反が無い場合、応答は violations を持たない
    found = checked.get("violations")
    return found if is_array(found) else []


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
