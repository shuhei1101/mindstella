"""AI Monitor の設定のルール索引の行の削除で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TypeGuard, cast

sys.dont_write_bytecode = True

# AI Monitor の設定と、稼働中のモニターのポートを記録したファイル
SETTINGS = Path("/home/shuhei2441/.config/ai-monitor/settings.yaml")
PORT_FILE = Path("/home/shuhei2441/repo/ai-monitor/data/monitor.port")
# 対象のプロジェクトと、残す索引・削除する索引
PROJECT = "mindstella"
KEPT = "/home/shuhei2441/repo/mindstella/.claude/worktrees/develop/rules.yaml"
REMOVED = "/home/shuhei2441/repo/mindstella/.claude/worktrees/develop/docs/rules.yaml"
KEPT_LINE = f"    - {KEPT}\n"
REMOVED_LINE = f"    - {REMOVED}\n"
# 要求 1 回の上限（秒）。外側のコマンドの待ちの上限 300 秒から余裕 50% を除いた 200 秒を、試行の回数 3 で割る
TIMEOUT_SEC = 60
ATTEMPTS = 3
RETRY_INTERVAL_SEC = 2
HTTP_SERVER_ERROR = 500


def is_object(value: object) -> TypeGuard[dict[str, object]]:
    """JSON・YAML のオブジェクトか。"""
    return isinstance(value, dict)


def is_array(value: object) -> TypeGuard[list[object]]:
    """JSON・YAML の配列か。"""
    return isinstance(value, list)


def rule_indexes(text: str) -> list[str]:
    """設定の本文から、対象のプロジェクトの `rule_indexes` を返却する。無ければ `RuntimeError`。"""
    import yaml

    data = cast("object", yaml.safe_load(text))
    projects = data.get("projects") if is_object(data) else None
    for project in projects if is_array(projects) else []:
        if is_object(project) and project.get("name") == PROJECT:
            indexes = project.get("rule_indexes")
            return [str(index) for index in indexes] if is_array(indexes) else []
    message = f"{SETTINGS} の projects に {PROJECT} がありません"
    raise RuntimeError(message)


def request(method: str, path: str) -> object:
    """稼働中のモニターの API を呼び、JSON を返却する。一時的なエラーは上限つきで再試行する。"""
    last = ""
    for attempt in range(ATTEMPTS):
        if attempt > 0:
            time.sleep(RETRY_INTERVAL_SEC)
        try:
            port = PORT_FILE.read_text(encoding="utf-8").strip()
            url = f"http://127.0.0.1:{port}{path}"
            with urllib.request.urlopen(
                urllib.request.Request(url, method=method), timeout=TIMEOUT_SEC
            ) as response:
                return cast("object", json.loads(response.read() or b"null"))
        except urllib.error.HTTPError as error:
            last = f"{method} {path}: {error.code} {error.read().decode(errors='replace')}"
            # 5xx のほかの失敗は、再試行しても変わらない
            if error.code < HTTP_SERVER_ERROR:
                break
        except (OSError, json.JSONDecodeError) as error:
            last = f"{method} {path}: {error!r}"
    raise RuntimeError(last)


def reload_monitor() -> None:
    """稼働中のモニターに設定を読み直させる。`rule_indexes` が反映されなければ `RuntimeError`。"""
    result = request("POST", "/reload")
    if "rule_indexes" in json.dumps(result, ensure_ascii=False):
        message = f"POST /reload: rule_indexes が反映されていません: {result}"
        raise RuntimeError(message)


def replace_settings(text: str) -> Path:
    """設定をバックアップしてから置き換え、バックアップの場所を返却する。"""
    backup = SETTINGS.with_name(f"{SETTINGS.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(SETTINGS, backup)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=SETTINGS.parent, delete=False
    ) as temporary:
        temporary.write(text)
    shutil.copymode(SETTINGS, temporary.name)
    Path(temporary.name).replace(SETTINGS)
    return backup


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
