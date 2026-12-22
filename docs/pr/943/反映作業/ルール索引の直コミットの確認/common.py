"""ルール索引の直コミットの確認で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import http.client
import json
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import TypeGuard, cast

sys.dont_write_bytecode = True

# project-index の MCP
MCP_HOST = "127.0.0.1"
MCP_PORT = 8786
MCP_PATH = "/mcp"
MCP_PROTOCOL_VERSION = "2025-06-18"
# 直コミットを確認する配信元・種類と、直コミットするブランチのワークツリー
SOURCE = "mindstella"
KIND = "rule_index"
WORKTREE = Path("/home/shuhei2441/repo/mindstella/.claude/worktrees/develop")
CONFIG = WORKTREE / "project-index.yaml"
# 確認に使用するエントリ（先頭のエントリの rule）と、どのファイルにも該当しない確認用の glob
RULE = "schemas/component.schema.yaml"
PROBE_GLOB = "**/frontend/src/**/*.pr943-check"
# リモートの直コミットを参照するリポジトリ・ブランチ・索引と、直コミットのメッセージ
REPO = "shuhei1101/mindstella"
BRANCH = "develop"
INDEX = "rules.yaml"
ADD_MESSAGE = "docs: ルール索引の直コミットの確認で、確認用の glob を追加する (#943)"
RESTORE_MESSAGE = "docs: ルール索引の直コミットの確認で追加した glob を削除する (#943)"
# 実行の全体の期限。要求 1 回の上限は、この期限までの残り時間にする（ハングの検知だけに使用する）
# 外側のコマンドの待ちの上限 300 秒から余裕 50% を除いた 300 ÷ 1.5 = 200 秒（規約『資源値の決め方』の入れ子の待ち）
DEADLINE_SEC = 200
STARTED = time.monotonic()
# 試行の回数と、指数バックオフの 1 回目の間隔の上限（1 秒・2 秒。0 からのジッター）
ATTEMPTS = 3
BACKOFF_BASE_SEC = 1
# 成功・レートリミットの状態コードと、一時的なエラー（5xx）の状態コードの下限
HTTP_OK = 200
HTTP_RATE_LIMITS = (403, 429)
HTTP_SERVER_ERROR = 500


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


def _wait(attempt: int) -> None:
    """次の試行の前に、指数バックオフ + ジッターで待つ（最後の試行の後は待たない）。"""
    if attempt < ATTEMPTS - 1:
        # ジッターは暗号の用途ではない
        backoff = random.uniform(0, BACKOFF_BASE_SEC * (1 << attempt))
        time.sleep(min(backoff, _remaining()))


def _call_once(tool: str, arguments: dict[str, object]) -> dict[str, object]:
    """MCP のツールを 1 回呼び、構造化した結果を返却する。失敗は `ConnectionError`。"""
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments},
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
    }
    connection = http.client.HTTPConnection(MCP_HOST, MCP_PORT, timeout=_remaining())
    try:
        connection.request("POST", MCP_PATH, body=json.dumps(body).encode(), headers=headers)
        response = connection.getresponse()
        text = response.read().decode(errors="replace")
        if response.status != HTTP_OK:
            message = f"{tool}: {response.status} {text}"
            raise ConnectionError(message)
        payload = cast("object", json.loads(text))
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        message = f"{tool}: {error!r}"
        raise ConnectionError(message) from error
    finally:
        connection.close()
    result = payload.get("result") if is_object(payload) else None
    structured = result.get("structuredContent") if is_object(result) else None
    # ツールのエラー（読み込み中・版の不一致・検査の違反）は isError で返る
    if not is_object(result) or result.get("isError") or not is_object(structured):
        message = f"{tool}: {json.dumps(payload, ensure_ascii=False)}"
        raise ConnectionError(message)
    return structured


def fetch_entry() -> tuple[str, str, bool]:
    """確認に使用するエントリの ID・version・確認用の glob の有無を返却する。"""
    arguments: dict[str, object] = {
        "source": SOURCE,
        "cwd": str(WORKTREE),
        "worktree": str(WORKTREE),
        "format": "json",
        "view": "summary",
        "fields": ["paths"],
        "filter": {
            "and": [
                {"field": "kind", "op": "eq", "values": [KIND]},
                {"field": "rule", "op": "eq", "values": [RULE]},
            ]
        },
    }
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            found = _call_once("search_docs", arguments)
        except ConnectionError as error:
            last = str(error)
            _wait(attempt)
            continue
        items = found.get("items")
        if not is_array(items) or len(items) != 1 or not is_object(item := items[0]):
            message = f"{KIND} の対象のエントリが 1 件ではありません: {found}"
            raise RuntimeError(message)
        values = item.get("values")
        if not is_object(values):
            message = f"エントリの値がありません: {item}"
            raise RuntimeError(message)
        return str(item["id"]), str(values["version"]), PROBE_GLOB in str(values.get("paths"))
    raise RuntimeError(last)


def write_probe(*, present: bool, dry_run: bool = False) -> bool:
    """確認用の glob の有無を `present` にする直コミットをし、書き込んだかを返却する。

    試行のたびにエントリを取り直し、既に `present` なら書き込まない。応答が無いまま反映済みになった
    書き込みを重ねず、処理中の書き込みと重なったときは `expected_version` の不一致で断られる。
    """
    key = "add_to" if present else "remove_from"
    message = ADD_MESSAGE if present else RESTORE_MESSAGE
    sent = False
    last = ""
    for attempt in range(ATTEMPTS):
        entry_id, version, current = fetch_entry()
        if current == present:
            return sent
        operation = {
            "op": "update",
            "id": entry_id,
            "expected_version": version,
            key: {"paths": [PROBE_GLOB]},
        }
        arguments: dict[str, object] = {
            "source": SOURCE,
            "cwd": str(WORKTREE),
            "operations": [operation],
            "commit": {"message": message},
            "dry_run": dry_run,
        }
        try:
            result = _call_once("write_docs", arguments)
        except ConnectionError as error:
            last = str(error)
            sent = True
            _wait(attempt)
            continue
        print(json.dumps(result, ensure_ascii=False))
        return True
    # 最後の試行の応答だけが失われた場合があるため、適用済みかをもう一度判定する
    if fetch_entry()[2] == present:
        return True
    raise RuntimeError(last)


def _gh_once(path: str, accept: str) -> tuple[int, dict[str, str], str]:
    """GitHub の API を gh で 1 回読み取り、状態コード・ヘッダー・本文を返却する。"""
    done = subprocess.run(
        ["gh", "api", "-i", "-H", f"Accept: {accept}", path],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=_remaining(),
    )
    head, _, body = done.stdout.partition("\n\n")
    first, *lines = head.splitlines() or [""]
    parts = first.split()
    # 接続の失敗: gh は応答の行を出さずに終わる
    if len(parts) < 2 or not parts[1].isdigit():  # noqa: PLR2004
        message = f"gh api {path}: {done.returncode} {done.stderr}"
        raise ConnectionError(message)
    pairs = (line.partition(":") for line in lines)
    headers = {name.strip().lower(): value.strip() for name, _, value in pairs}
    return int(parts[1]), headers, body


def _rate_limit_wait(status: int, headers: dict[str, str]) -> float | None:
    """レートリミットの応答なら回復までの秒数を、そうでなければ `None` を返却する。"""
    if status not in HTTP_RATE_LIMITS:
        return None
    if (after := headers.get("retry-after", "")).isdigit():
        return float(after)
    reset = headers.get("x-ratelimit-reset", "")
    if headers.get("x-ratelimit-remaining") == "0" and reset.isdigit():
        return max(0.0, float(reset) - time.time())
    return None


def _gh(path: str, accept: str) -> str:
    """GitHub の API を gh で読み取る。取得できなければ `RuntimeError`。"""
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            status, headers, body = _gh_once(path, accept)
        except (OSError, subprocess.TimeoutExpired) as error:
            last = f"gh api {path}: {error}"
            _wait(attempt)
            continue
        if status == HTTP_OK:
            return body
        last = f"gh api {path}: {status} {body}"
        limited = _rate_limit_wait(status, headers)
        # レートリミット: 回復が期限までに間に合えば待ち、間に合わなければ回復の時刻を出して止まる
        if limited is not None:
            if limited >= _remaining():
                recovery = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() + limited))
                message = f"{last}\nレートリミットの回復の時刻: {recovery}"
                raise RuntimeError(message)
            time.sleep(limited)
            continue
        # 5xx のほかの失敗は、再試行しても変わらない
        if status < HTTP_SERVER_ERROR:
            raise RuntimeError(last)
        _wait(attempt)
    raise RuntimeError(last)


def direct_commits() -> dict[str, tuple[str, str]]:
    """リモートの索引を変えた確認用の直コミットを、メッセージ → (SHA, 親の SHA) で返却する。"""
    path = f"repos/{REPO}/commits?sha={BRANCH}&path={INDEX}&per_page=100"
    found: dict[str, tuple[str, str]] = {}
    commits = cast("object", json.loads(_gh(path, "application/vnd.github+json")))
    for row in commits if is_array(commits) else []:
        commit = row.get("commit") if is_object(row) else None
        parents = row.get("parents") if is_object(row) else None
        if not is_object(row) or not is_object(commit) or not is_array(parents):
            continue
        title = str(commit.get("message")).splitlines()[0]
        parent = parents[0] if parents else None
        # 新しい順に並ぶため、同じメッセージは最新の 1 件を使用する
        if title in {ADD_MESSAGE, RESTORE_MESSAGE} and is_object(parent):
            found.setdefault(title, (str(row["sha"]), str(parent["sha"])))
    return found


def index_at(sha: str) -> str:
    """リモートのコミットの時点の索引の内容を返却する。"""
    return _gh(f"repos/{REPO}/contents/{INDEX}?ref={sha}", "application/vnd.github.raw+json")


def allowed_kinds() -> list[str]:
    """配信元の設定の `direct_commit.kinds` の種類の ID を返却する。"""
    import yaml

    config = cast("object", yaml.safe_load(CONFIG.read_text(encoding="utf-8")))
    direct = config.get("direct_commit") if is_object(config) else None
    kinds = direct.get("kinds") if is_object(direct) else None
    items = kinds if is_array(kinds) else []
    return [str(item["id"]) if is_object(item) else str(item) for item in items]


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
