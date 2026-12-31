"""プロジェクトの範囲のプラグインの更新の疎通確認: 一覧・有効の設定・claude のコマンドを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1149/反映作業/プロジェクトの範囲のプラグインの更新/疎通確認.py
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

sys.dont_write_bytecode = True

import common


def judge_row() -> str:
    """プロジェクトの範囲の行がある。"""
    row = common.find_project_row()
    if row is None:
        raise LookupError(f"{common.INSTALLED} に {common.PROJECT} の範囲の行が無い")
    return str(row["version"])


def judge_enabled() -> str:
    """プラグインが有効になっている。"""
    enabled = common.read_enabled()
    if enabled is not True:
        raise ValueError(f"enabledPlugins の値が {enabled}")
    return "true"


def judge_command() -> str:
    """claude のコマンドを実行できる。"""
    return subprocess.run(["claude", "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=60).stdout.strip()


def judge_sessions() -> str:
    """プロジェクトのフォルダで動作中の会話の数（更新は、会話の再起動の後に反映される）。"""
    count = 0
    for process in Path("/proc").glob("[0-9]*"):
        try:
            count += (process / "comm").read_text().strip() == "claude" and (process / "cwd").readlink() == common.PROJECT
        except OSError:
            # 終了したプロセスか、ほかの利用者のプロセス
            continue
    return f"{count} 件"


def main() -> int:
    """全ての判定を続けて実行する。"""
    checks: dict[str, Callable[[], str]] = {
        "プロジェクトの範囲の行": judge_row,
        "有効の設定": judge_enabled,
        "claude のコマンド": judge_command,
        "動作中の会話": judge_sessions,
    }
    failed = False
    for step, judge in checks.items():
        try:
            common.show(step, "ok", judge())
        except Exception as error:
            failed = True
            common.show(step, "failed", f"{type(error).__name__}: {error}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
