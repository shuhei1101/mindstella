"""ゲートウェイのフックへの確認の追加の確認: 確認用のフックの終了コードと、起動スクリプトの登録を参照するだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/937/反映作業/ゲートウェイのフックへの確認の追加/確認.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True

# ゲートウェイのフックのスクリプト
HOOK_FILE = Path.home() / ".local" / "bin" / "mindstella-gw-hook"

# 起動スクリプトの登録
REGISTRATION_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "mindstella" / "registration.json"

# 確認用のフックの環境変数
CHECK_ENV = "MINDSTELLA_PREVIEW_CHECK_HOOK"

# どのワークスペースも持たない画面のパス
UNKNOWN_PATH = "/w/mindstella-reflection-pr937-unknown/"

# ゲートウェイの登録を並べるコマンド
GW_COMMAND = [str(Path.home() / ".local" / "bin" / "gw"), "ls"]

# 1 回のコマンドを打ち切る秒数
COMMAND_TIMEOUT_SEC = 60


def _registered_paths() -> list[str]:
    """ゲートウェイの登録の一覧にある、MindStella の画面のパスを返却する。"""
    listed = subprocess.run(GW_COMMAND, capture_output=True, text=True, check=True, timeout=COMMAND_TIMEOUT_SEC)
    return [word for word in listed.stdout.split() if word.startswith("/w/")]


def _check(path: str) -> int:
    """確認用のフックを常駐サーバーと同じ引数で呼び、終了コードを返却する。"""
    command = [str(HOOK_FILE), "check", "8784", "reflection-pr937", path]
    return subprocess.run(command, capture_output=True, check=False, timeout=COMMAND_TIMEOUT_SEC).returncode


def _show(name: str, observed: object, expected: object) -> bool:
    """観測した値を 1 行で出し、期待した値と同じかを返却する。"""
    matched = observed == expected
    print(f"{name}: {'ok' if matched else 'failed'}（{observed}）")
    return matched


def main() -> int:
    """3 つの値を確かめ、1 つでも違えば 1 を返却する。"""
    paths = _registered_paths()
    results = [_show("載っていない画面のパス", _check(UNKNOWN_PATH), 3)]
    # 登録が 1 件も無い: 登録がある側は確かめられない
    if paths:
        results.append(_show("載っている画面のパス", _check(paths[0]), 0))
    else:
        print("載っている画面のパス: skipped（ゲートウェイに MindStella の登録が無い）")
    env = json.loads(REGISTRATION_FILE.read_text(encoding="utf-8"))["env"]
    results.append(_show("起動スクリプトの登録", env.get(CHECK_ENV), f"{HOOK_FILE} check"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
