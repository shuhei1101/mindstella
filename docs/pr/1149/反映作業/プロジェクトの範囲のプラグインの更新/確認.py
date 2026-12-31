"""プロジェクトの範囲のプラグインの更新の確認: 全ての範囲のプラグインが移動後の構成で、有効の設定が残っていることを、読み取るだけで確認する。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/1149/反映作業/プロジェクトの範囲のプラグインの更新/確認.py
"""

from __future__ import annotations

import json
import subprocess
import sys

sys.dont_write_bytecode = True

import common


def check_rows() -> bool:
    """claude の一覧にある全ての範囲のフォルダが、常駐サーバーの起点を持つ。"""
    step = "全ての範囲のプラグインの構成"
    try:
        listed = subprocess.run(["claude", "plugin", "list", "--json"], cwd=common.PROJECT, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=60).stdout
        rows = [row for row in json.loads(listed) if row["id"] == common.PLUGIN_ID]
        found = {row["scope"]: common.has_entry(row) for row in rows}
        note = "、".join(f"{row['scope']}: {row['installPath']}" for row in rows)
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return False
    passed = found.keys() >= {"user", "project"} and all(found.values())
    common.show(step, "ok" if passed else "failed", f"{common.ENTRY} の有無 {found}。{note}")
    return passed


def check_enabled() -> bool:
    """有効の設定が残っている。"""
    step = "有効の設定"
    try:
        enabled = common.read_enabled()
    except Exception as error:
        common.show(step, "failed", f"{type(error).__name__}: {error}")
        return False
    common.show(step, "ok" if enabled is True else "failed", enabled)
    return enabled is True


if __name__ == "__main__":
    sys.exit(0 if all([check_rows(), check_enabled()]) else 1)
