"""workflow の E2E テストの実行で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

REPO = "shuhei1101/mindstella"
BRANCH = "develop"
# develop の依存のキャッシュのキーの始まり（test.yml のジョブ cache が、2 つとも保存する）
CACHE_PREFIXES = ("test-deps-", "setup-uv-")
TESTS = "tests/e2e/workflow"
# 検証用のブランチの名前の始まり（tests/e2e/workflow/conftest.py の BRANCH_PREFIX と同じ値）
BRANCH_PREFIX = "test-workflow/"
# テストを実行する systemd のユーザーのサービスと、出力の記録
UNIT = "mindstella-pr1164-workflow-e2e"
LOG = Path("/home/shuhei2441/.local/state/mindstella/reflection/pr1164-workflow-e2e.log")
# 1 回の実行の上限（秒）。テスト実行方法の TL-5 の limits.run_timeout_sec と同じ値
RUN_TIMEOUT_SEC = 3600
# テストの依存（requirements-dev.txt）を持つ仮想環境の作成先
VENV = Path("/home/shuhei2441/.local/state/mindstella/reflection/pr1164-venv")
# gh の 1 回の操作の上限（秒）と、試行の回数
TIMEOUT_SEC = 60
ATTEMPTS = 3
# サービスの状態を確認する間隔（秒）
POLL_SEC = 10


def gh(*args: str, retry: bool = True) -> str:
    """ユーザー自身の認証で gh を実行し、標準出力を返却する。失敗した場合は間隔を空けて再試行し、最後まで失敗すれば `RuntimeError`。

    `retry` が偽の場合は、1 回のみ実行する（workflow の起動は、応答が無くても受け付けられている場合がある）。
    """
    env = {name: value for name, value in os.environ.items() if name not in {"GH_TOKEN", "GH_CONFIG_DIR"}}
    last = ""
    attempts = ATTEMPTS if retry else 1
    for attempt in range(attempts):
        try:
            result = subprocess.run(["gh", *args], env=env, capture_output=True, text=True, encoding="utf-8", timeout=TIMEOUT_SEC, check=False)
        except subprocess.TimeoutExpired as error:
            last = str(error)
        else:
            if result.returncode == 0:
                return result.stdout.strip()
            last = f"gh {' '.join(args)}: {result.stderr.strip()}"
        if attempt < attempts - 1:
            time.sleep(random.uniform(0, 1 << attempt))
    raise RuntimeError(last)


def missing_caches() -> list[str]:
    """develop に無い依存のキャッシュの、キーの始まりを返却する。"""
    return [prefix for prefix in CACHE_PREFIXES if not gh("api", f"repos/{REPO}/actions/caches?ref=refs/heads/{BRANCH}&key={prefix}", "--jq", ".actions_caches[].key")]


def leftovers() -> tuple[str, str]:
    """GitHub に残っている検証用のブランチと、その ref のキャッシュのキーを返却する。"""
    branches = gh("api", f"repos/{REPO}/git/matching-refs/heads/{BRANCH_PREFIX}", "--jq", ".[].ref")
    caches = gh("api", "--paginate", f"repos/{REPO}/actions/caches", "--jq", f'.actions_caches[] | select(.ref | startswith("refs/heads/{BRANCH_PREFIX}")) | .key')
    return branches, caches


def unit_state() -> str:
    """サービスの状態（active・inactive・failed など）を返却する。"""
    return subprocess.run(["systemctl", "--user", "is-active", UNIT], capture_output=True, text=True, timeout=TIMEOUT_SEC, check=False).stdout.strip()


def last_line() -> str:
    """記録の最後の空でない行（pytest の集計）を返却する。記録が無ければ空文字。"""
    lines = LOG.read_text(encoding="utf-8").strip().splitlines() if LOG.is_file() else []
    return lines[-1] if lines else ""


def succeeded() -> bool:
    """記録の集計が、全件の成功（fail・error・skip が無い）か。"""
    last = last_line()
    return " passed" in last and not any(word in last for word in ("failed", "error", "skipped"))


def fail(step: str, detail: str) -> int:
    """失敗の行と詳細を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1
