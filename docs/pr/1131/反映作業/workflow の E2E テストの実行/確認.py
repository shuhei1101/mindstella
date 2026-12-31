"""E2E テストの完了を待ち、全件の成功と、検証用のブランチ・キャッシュが残っていないことを観測する。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1131/反映作業/workflow の E2E テストの実行/確認.py"
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402



def main() -> int:
    """観測した値を出し、どれかが合わなければ 1 を返却する。"""
    # サービスの上限で停止するため、停止の処理の時間を加えて待つ
    deadline = time.monotonic() + common.RUN_TIMEOUT_SEC + 120
    while common.unit_state() in {"active", "activating", "deactivating"}:
        if time.monotonic() > deadline:
            return common.fail("E2E テストの完了", f"{common.UNIT} が終わりません")
        time.sleep(common.POLL_SEC)
    if not common.LOG.is_file():
        return common.fail("E2E テストの結果", f"{common.LOG} がありません")
    last = common.last_line()
    passed = common.succeeded()
    print(f"E2E テストの結果: {'ok' if passed else 'failed'}（{last.strip('= ')}）")
    try:
        branches = common.gh("api", f"repos/{common.REPO}/git/matching-refs/heads/{common.BRANCH_PREFIX}", "--jq", ".[].ref")
        caches = common.gh("api", "--paginate", f"repos/{common.REPO}/actions/caches", "--jq", f'.actions_caches[] | select(.ref | startswith("refs/heads/{common.BRANCH_PREFIX}")) | .key')
    except RuntimeError as error:
        return common.fail("GitHub の API", str(error))
    print(f"検証用のブランチの残り: {'failed' if branches else 'ok'}（{branches or 'なし'}）")
    print(f"検証用のキャッシュの残り: {'failed' if caches else 'ok'}（{caches or 'なし'}）")
    return 0 if passed and not branches and not caches else 1


if __name__ == "__main__":
    sys.exit(main())
