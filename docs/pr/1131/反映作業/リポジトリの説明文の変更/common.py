"""リポジトリの説明文の変更で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import os
import random
import subprocess
import sys
import time

sys.dont_write_bytecode = True

REPO = "shuhei1101/mindstella"
OLD = "話し合いを記録しながら、要件・調査・資料づくりの決め事を形にしていく Claude Code のプラグイン"
NEW = "話し合いを記録しながら、要件・調査・資料作りで決めたことを形にしていく Claude Code のプラグイン"
README = "README.md"
# gh の 1 回の操作の上限（秒）と、試行の回数。全て時間切れになっても、コマンドの待ちの上限（600 秒）に収まる
TIMEOUT_SEC = 60
ATTEMPTS = 3


def gh(*args: str) -> str:
    """ユーザー自身の認証で gh を実行し、標準出力を返却する。失敗した場合は間隔を空けて再試行し、最後まで失敗すれば `RuntimeError`。

    説明文の変更は同じ値の設定のため、適用済みでも再実行できる。
    """
    env = {name: value for name, value in os.environ.items() if name not in {"GH_TOKEN", "GH_CONFIG_DIR"}}
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            result = subprocess.run(["gh", *args], env=env, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SEC, check=False)
        except subprocess.TimeoutExpired as error:
            last = str(error)
        else:
            if result.returncode == 0:
                return result.stdout.strip()
            last = f"gh {' '.join(args)}: {result.stderr.strip()}"
        if attempt < ATTEMPTS - 1:
            time.sleep(random.uniform(0, 1 << attempt))
    raise RuntimeError(last)


def description() -> str:
    """今の説明文を返却する。"""
    return gh("api", f"repos/{REPO}", "--jq", ".description")


def set_description(value: str) -> None:
    """説明文を変更する。"""
    gh("api", "--method", "PATCH", f"repos/{REPO}", "-f", f"description={value}", "--silent")


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
