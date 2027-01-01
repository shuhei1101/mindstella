"""workflow の E2E テストを、systemd のユーザーのサービスとして開始する。完了は待たない。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1164/反映作業/workflow の E2E テストの実行/実行.py" [--dry-run]
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

# develop の依存のキャッシュを待つ上限（秒）。マージで起動するジョブ cache の実測（143〜208 秒）に余裕を加え、コマンドの待ちの上限（600 秒）に収めた値
CACHE_TIMEOUT_SEC = 360
# 仮想環境の作成とサービスの開始の、1 回の上限（秒）。コマンドの待ちの上限の残り（240 秒）を、3 回の操作と前提確認に分けた値
STEP_TIMEOUT_SEC = 60


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    if not Path(common.TESTS).is_dir():
        return common.fail("前提確認", f"{common.TESTS} がありません")
    try:
        deps_key = common.develop_deps_key()
        missing = common.missing_caches(deps_key)
        # 計画では待たない
        deadline = time.monotonic() + CACHE_TIMEOUT_SEC
        while missing and not argv:
            if time.monotonic() > deadline:
                return common.fail("develop の依存のキャッシュ", f"{CACHE_TIMEOUT_SEC} 秒待っても保存されません: {missing}")
            time.sleep(common.CACHE_POLL_SEC)
            missing = common.missing_caches(deps_key)
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    print(f"develop の依存のキャッシュ: {f'missing（{missing}）' if missing else 'ok'}", flush=True)
    print("前提確認: ok", flush=True)

    step = "E2E テストの開始"
    state = common.unit_state()
    if state in {"active", "activating"}:
        print(f"{step}: skipped（実行中）")
        return 0
    if common.succeeded():
        print(f"{step}: skipped（成功済み。{common.LOG}）")
        return 0
    python = common.VENV / "bin" / "python"
    installs = [["uv", "venv", "--quiet", "--clear", "--python", "3.12", str(common.VENV)], ["uv", "pip", "sync", "--quiet", "--python", str(python), "requirements-dev.txt"]]
    environment = {name: value for name, value in os.environ.items() if name not in {"GH_TOKEN", "GH_CONFIG_DIR"}}
    # E2E テストの gh にも、ユーザー自身の認証を使用させる（サービスは GH_TOKEN・GH_CONFIG_DIR を引き継がない）
    start = [
        "systemd-run", "--user", "--collect", "--same-dir", f"--unit={common.UNIT}", "-E", f"PATH={common.VENV}/bin:{environment['PATH']}",
        "-p", "MemoryMax=2G", "-p", "MemorySwapMax=0", "-p", f"RuntimeMaxSec={common.RUN_TIMEOUT_SEC}",
        "-p", f"StandardOutput=truncate:{common.LOG}", "-p", f"StandardError=append:{common.LOG}",
        str(python), "-m", "pytest", common.TESTS, "-n", "4", "-v", "--timeout", "1800",
    ]
    for command in (*installs, start):
        print(" ".join(command).replace(environment["PATH"], "$PATH"))
    if argv:
        print(f"{step}: changed")
        return 0
    common.LOG.parent.mkdir(parents=True, exist_ok=True)
    for command in (*installs, start):
        try:
            subprocess.run(command, env=environment, check=True, capture_output=True, text=True, timeout=STEP_TIMEOUT_SEC)
        except subprocess.CalledProcessError as error:
            return common.fail(step, f"{' '.join(command)}\n{error.stderr}")
        except subprocess.TimeoutExpired as error:
            return common.fail(step, str(error))
    print(f"{step}: changed（{common.LOG}）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
