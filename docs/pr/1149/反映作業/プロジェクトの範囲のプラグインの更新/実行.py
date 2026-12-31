"""プロジェクトの範囲のプラグインの更新の実行: 一覧のバックアップを取得し、claude のコマンドで更新する。

Usage:
# リポジトリの直下で実行する（--dry-run は計画まで）
python3 docs/pr/1149/反映作業/プロジェクトの範囲のプラグインの更新/実行.py [--dry-run]
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime

sys.dont_write_bytecode = True

import common

COMMAND = ["claude", "plugin", "update", common.PLUGIN_ID, "--scope", "project", "--yes"]

# 更新を待つ上限の秒数（ユーザーの範囲の更新の実測は 0.56 秒。通信が遅い場合を含めて、起動する側の上限 600 秒に収める）
TIMEOUT_SEC = 120


def main() -> int:
    """前提確認 → 計画 → 適用の順に実行する。"""
    # 前提確認
    if sys.argv[1:] not in ([], ["--dry-run"]):
        common.show("前提確認", "failed", f"受け付けない引数: {sys.argv[1:]}")
        return 1
    row, enabled = common.find_project_row(), common.read_enabled()
    if row is None or enabled is not True:
        common.show("前提確認", "failed", f"プロジェクトの範囲の行: {row}、有効の設定: {enabled}")
        return 1
    others = [one for one in common.read_rows() if not common.is_project_row(one)]
    common.show("前提確認", "ok", row["version"])

    # 計画
    if common.has_entry(row):
        common.show("プラグインの更新", "skipped", "移動後の構成になっている")
        return 0
    print(f"  {common.PROJECT} で実行するコマンド: {' '.join(COMMAND)}")
    print(f"  変わる対象: {common.INSTALLED} のプロジェクトの範囲の行（更新前の installPath: {row['installPath']}）")
    if sys.argv[1:]:
        common.show("プラグインの更新", "changed")
        return 0

    # 適用
    common.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = common.BACKUP_DIR / f"{common.INSTALLED.name}.bak-{datetime.now():%Y%m%d-%H%M%S}-pr1149"
    shutil.copy2(common.INSTALLED, backup)
    if common.find_project_row(backup) != row:
        common.show("バックアップ", "failed", backup)
        return 1
    common.show("バックアップ", "changed", backup)
    try:
        done = subprocess.run(COMMAND, cwd=common.PROJECT, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False, timeout=TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        common.show("プラグインの更新", "failed", f"{TIMEOUT_SEC} 秒で終わらない")
        return 1
    if done.returncode != 0:
        common.show("プラグインの更新", "failed", f"終了コード {done.returncode}")
        print(" ".join(COMMAND), done.stdout, done.stderr, sep="\n")
        return 1
    updated = common.find_project_row()
    if updated is None or not common.has_entry(updated):
        common.show("プラグインの更新", "failed", f"更新した後の行: {updated}")
        return 1
    common.show("プラグインの更新", "changed", f"{row['version']} → {updated['version']}")
    kept = others == [one for one in common.read_rows() if not common.is_project_row(one)] and common.read_enabled() is True
    common.show("ほかの範囲の行と有効の設定", "ok" if kept else "failed")
    return 0 if kept else 1


if __name__ == "__main__":
    sys.exit(main())
