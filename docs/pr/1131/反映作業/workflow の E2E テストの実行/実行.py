"""workflow の E2E テストを、systemd のユーザーのサービスとして開始する。完了は待たない。

Usage:
# リポジトリの直下で実行する
python3 "docs/pr/1131/反映作業/workflow の E2E テストの実行/実行.py" [--dry-run]
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402

# 仮想環境の作成の上限（秒）。コマンドの待ちの上限（600 秒）に、前提確認の時間を残した値
INSTALL_TIMEOUT_SEC = 240


def main(argv: list[str]) -> int:
    """前提確認 → 計画 → 適用の順に進める。"""
    if argv not in ([], ["--dry-run"]):
        return common.fail("前提確認", f"受け付けない引数です: {argv}")
    try:
        ready = {"develop の workflow": common.workflow_exists(), "develop の依存のキャッシュ": common.cached()}
    except RuntimeError as error:
        return common.fail("前提確認", str(error))
    ready[common.TESTS] = Path(common.TESTS).is_dir()
    missing = [name for name, exists in ready.items() if not exists]
    if missing and not argv:
        return common.fail("前提確認", f"まだありません: {missing}")
    for name in missing:
        print(f"{name}: missing")
    print("前提確認: ok")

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
            subprocess.run(command, env=environment, check=True, capture_output=True, text=True, timeout=INSTALL_TIMEOUT_SEC)
        except subprocess.CalledProcessError as error:
            return common.fail(step, f"{' '.join(command)}\n{error.stderr}")
        except subprocess.TimeoutExpired as error:
            return common.fail(step, str(error))
    print(f"{step}: changed（{common.LOG}）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
