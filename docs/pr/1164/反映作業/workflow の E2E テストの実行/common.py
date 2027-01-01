"""workflow の E2E テストの実行で、各スクリプトが共有する値と処理。"""

from __future__ import annotations

import hashlib
import os
import random
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

REPO = "shuhei1101/mindstella"
BRANCH = "develop"
# キャッシュ test-deps- のキーと、キーのハッシュを求めるファイル（test.yml の hashFiles の引数の順）
DEPS_KEY_PREFIX = "test-deps-Linux-"
KEY_FILES = (".github/workflows/test.yml", "requirements-dev.txt", "package-lock.json")
# uv のキャッシュのキーの始まり。全体は astral-sh/setup-uv が作成するため、始まりのみで確認する
UV_KEY_PREFIX = "setup-uv-"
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
# develop のキャッシュを確認する間隔（秒）。GitHub の API の利用上限を全リポジトリで共有するため、30 秒より短くしない
CACHE_POLL_SEC = 30


def _gh_bytes(*args: str) -> bytes:
    """ユーザー自身の認証で gh を実行し、標準出力をそのまま返却する。失敗した場合は間隔を空けて再試行し、最後まで失敗すれば `RuntimeError`。"""
    env = {name: value for name, value in os.environ.items() if name not in {"GH_TOKEN", "GH_CONFIG_DIR"}}
    last = ""
    for attempt in range(ATTEMPTS):
        try:
            result = subprocess.run(["gh", *args], env=env, capture_output=True, timeout=TIMEOUT_SEC, check=False)
        except subprocess.TimeoutExpired as error:
            last = str(error)
        else:
            if result.returncode == 0:
                return result.stdout
            last = f"gh {' '.join(args)}: {result.stderr.decode('utf-8', 'replace').strip()}"
        if attempt < ATTEMPTS - 1:
            time.sleep(random.uniform(0, 1 << attempt))
    raise RuntimeError(last)


def gh(*args: str) -> str:
    """gh の標準出力を、前後の空白を除いた文字列で返却する。"""
    return _gh_bytes(*args).decode("utf-8").strip()


def develop_deps_key() -> str:
    """develop の今のファイルから、test.yml が使用するキャッシュ test-deps- のキーを求める。"""
    digest = hashlib.sha256()
    for path in KEY_FILES:
        content = _gh_bytes("api", "-H", "Accept: application/vnd.github.raw", f"repos/{REPO}/contents/{path}?ref={BRANCH}")
        digest.update(hashlib.sha256(content).digest())
    return DEPS_KEY_PREFIX + digest.hexdigest()


def missing_caches(deps_key: str) -> list[str]:
    """develop に無い依存のキャッシュの、キーかキーの始まりを返却する。"""
    keys = gh("api", "--paginate", f"repos/{REPO}/actions/caches?ref=refs/heads/{BRANCH}&per_page=100", "--jq", ".actions_caches[].key").split()
    missing = [] if deps_key in keys else [deps_key]
    if not any(key.startswith(UV_KEY_PREFIX) for key in keys):
        missing.append(UV_KEY_PREFIX)
    return missing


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
