"""ゲートウェイのフックへの確認の追加の疎通確認: フックのスクリプト・起動スクリプトの登録・ゲートウェイの登録の一覧を読み取るだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/937/反映作業/ゲートウェイのフックへの確認の追加/疎通確認.py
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

# ゲートウェイの登録を並べるコマンド
GW_COMMAND = [str(Path.home() / ".local" / "bin" / "gw"), "ls"]

# 1 回のコマンドを打ち切る秒数
COMMAND_TIMEOUT_SEC = 60


def _result(name: str, error: str | None) -> bool:
    """対象ごとの結果を 1 行で出し、読み取れたかを返却する。"""
    if error is None:
        print(f"{name}: ok")
        return True
    print(f"{name}: failed")
    print(error, file=sys.stderr)
    return False


def _read_hook() -> str | None:
    """フックのスクリプトを読み取れなければ理由を返却する。"""
    try:
        HOOK_FILE.read_text(encoding="utf-8")
    except OSError as error:
        return str(error)
    return None


def _read_registration() -> str | None:
    """起動スクリプトの登録を読み取れなければ理由を返却する。"""
    try:
        json.loads(REGISTRATION_FILE.read_text(encoding="utf-8"))["env"]
    except (OSError, ValueError, KeyError) as error:
        return f"{REGISTRATION_FILE}: {error!r}"
    return None


def _list_gateway() -> str | None:
    """ゲートウェイの登録の一覧を読み取れなければ理由を返却する。"""
    try:
        listed = subprocess.run(GW_COMMAND, capture_output=True, text=True, check=False, timeout=COMMAND_TIMEOUT_SEC)
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    return None if listed.returncode == 0 else f"{' '.join(GW_COMMAND)}: {listed.returncode}\n{listed.stderr}"


def main() -> int:
    """対象ごとに読み取れるかを確かめ、1 つでも失敗したら 1 を返却する。"""
    results = [
        _result("フックのスクリプト", _read_hook()),
        _result("起動スクリプトの登録", _read_registration()),
        _result("ゲートウェイの登録の一覧", _list_gateway()),
    ]
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
