"""共有の Git フックの再生成の実行: バックアップを取得し、develop の worktree で lefthook install を実行する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 "docs/pr/1161/反映作業/共有の Git フックの再生成/実行.py" [--dry-run]
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime

sys.dont_write_bytecode = True

import common

# フックの再生成のコマンドと、完了を待つ上限の秒数（実測は 1 秒未満。下限の 10 秒にする）
COMMAND = [str(common.LEFTHOOK), "install", "--force"]
TIMEOUT_SEC = 10


def main() -> int:
    """前提確認 → 計画 → 適用の順に実行する。"""
    # 前提確認
    args = sys.argv[1:]
    if args not in ([], ["--dry-run"]):
        common.show("前提確認", "failed", f"受け付けない引数: {args}")
        return 1
    if not common.is_executable(common.LEFTHOOK) or not common.HOOK.is_file():
        common.show("前提確認", "failed", f"{common.LEFTHOOK} か {common.HOOK} が無い")
        return 1
    if common.has_setting():
        common.show("前提確認", "ok")
    elif args:
        common.show("前提確認", "missing", "develop の lefthook.yml に指定が無い。作業 PR のマージで満たされる")
    else:
        common.show("前提確認", "failed", "develop の lefthook.yml に指定が無い")
        return 1

    # 計画
    if common.is_applied(common.HOOK.read_text(encoding="utf-8")):
        common.show("フックの再生成", "skipped", "指定したコマンドが、探索より前にある")
        return 0
    print(f"  {common.WORKTREE} で実行するコマンド: {' '.join(COMMAND)}")
    print(f"  変わる対象: {common.HOOK}")
    if args:
        common.show("フックの再生成", "changed")
        return 0

    # 適用
    common.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = common.BACKUP_DIR / f"{common.HOOK.name}.bak-{datetime.now():%Y%m%d-%H%M%S}-pr1161"
    shutil.copy2(common.HOOK, backup)
    common.show("バックアップ", "changed", backup)
    done = subprocess.run(COMMAND, cwd=common.WORKTREE, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=TIMEOUT_SEC)
    if done.returncode != 0 or not common.is_applied(common.HOOK.read_text(encoding="utf-8")):
        common.show("フックの再生成", "failed", f"終了コード {done.returncode}")
        print(" ".join(COMMAND), done.stdout, done.stderr, sep="\n")
        return 1
    common.show("フックの再生成", "changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
