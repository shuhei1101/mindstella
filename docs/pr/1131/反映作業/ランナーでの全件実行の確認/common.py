"""ランナーでの全件実行の確認で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

sys.dont_write_bytecode = True

REPO = "shuhei1101/mindstella"
WORKFLOW = "test.yml"
BRANCH = "develop"
# 層と、マージの前のランナーでの全件実行の skip の件数（docs/pr/1131/サーバー.mark.md の「テスト結果」）
LAYERS = {"unit_back": 0, "unit_front": 0, "integration_back": 2, "integration_front": 0, "nfr": 0}
# 起動した実行の ID の記録。確認が、同じ実行を参照する
RECORD = Path("/home/shuhei2441/.local/state/mindstella/reflection/pr1131-runner.json")
# gh の 1 回の操作の上限（秒）と、試行の回数
TIMEOUT_SEC = 60
ATTEMPTS = 3
# 実行の状態を確認する間隔（秒）。GitHub の API の上限を全リポジトリで共有するため、30 秒以上にする
POLL_SEC = 60


def gh(*args: str, retry: bool = True) -> str:
    """gh を実行し、標準出力を返却する。失敗した場合は間隔を空けて再試行し、最後まで失敗すれば `RuntimeError`。

    `retry` が偽の場合は、1 回のみ実行する（workflow の起動は、応答が無くても受け付けられている場合がある）。
    """
    last = ""
    attempts = ATTEMPTS if retry else 1
    for attempt in range(attempts):
        try:
            result = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SEC, check=False)
        except subprocess.TimeoutExpired as error:
            last = str(error)
        else:
            if result.returncode == 0:
                return result.stdout.strip()
            last = f"gh {' '.join(args)}: {result.stderr.strip()}"
        if attempt < attempts - 1:
            time.sleep(random.uniform(0, 1 << attempt))
    raise RuntimeError(last)


def workflow_exists() -> bool:
    """develop に workflow のファイルがあるか。ほかのブランチへの push でも登録されるため、workflow の一覧では判定しない。"""
    names = gh("api", f"repos/{REPO}/git/trees/{BRANCH}?recursive=1", "--jq", '.tree[].path | select(startswith(".github/workflows/"))')
    return f".github/workflows/{WORKFLOW}" in names.split()


def can_dispatch() -> bool:
    """workflow を起動する権限があるか。無いブランチを指定した起動は、権限があれば 422、無ければ 403 で断られ、実行は作成されない。"""
    try:
        gh("api", "--method", "POST", f"repos/{REPO}/actions/workflows/{WORKFLOW}/dispatches", "-f", "ref=no-such-branch/pr1131", retry=False)
    except RuntimeError as error:
        return "HTTP 422" in str(error)
    return False


def runs() -> dict[str, str]:
    """記録した、層ごとの実行の ID を返却する。"""
    return cast("dict[str, str]", json.loads(RECORD.read_text(encoding="utf-8"))) if RECORD.is_file() else {}


def save(value: dict[str, str]) -> None:
    """層ごとの実行の ID を記録する。"""
    RECORD.parent.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
