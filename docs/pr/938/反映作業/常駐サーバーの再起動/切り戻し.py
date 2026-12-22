"""常駐サーバーの再起動の切り戻し: 実行が退避した、起動し直す前に動いていたプラグインで常駐サーバーを起動し直し、待ち受けを確認する。

稼働中のユニットの環境変数を引き継ぐ（前のコードが使用しない、記録のファイルの環境変数を除く）。記録とワークスペースは変えない。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/938/反映作業/常駐サーバーの再起動/切り戻し.py
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.dont_write_bytecode = True

# 常駐サーバーの状態の URL
STATUS_URL = "http://127.0.0.1:8784/_admin/status"

# 1 回の取得を打ち切る秒数
REQUEST_TIMEOUT_SEC = 5.0

# 取り直す間隔の秒数
RETRY_INTERVAL_SEC = 5.0

# 起動し直した後に待ち受けを待つ上限の秒数（実行の起動し直しの上限 120 秒とあわせて、コマンドの待ちの上限 300 秒の内側）
LISTEN_WAIT_SEC = 120.0

# 起動し直すコマンドを打ち切る秒数（実行と同じ）
RESTART_TIMEOUT_SEC = 120

# 実行が退避した、起動し直す前に動いていたプラグインのフォルダ
BACKUP_FILE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mindstella" / "reflection" / "pr938-常駐サーバーの再起動.json"

# 常駐サーバーのユニット
UNIT_NAME = "mindstella.service"

# ユニットから引き継ぐ、MINDSTELLA_ で始まらない環境変数（起動スクリプトがユニットに書き込むもの）
KEPT_NAMES = ("PATH", "TMUX_TMPDIR", "PROJECT_INDEX_PORT", "XDG_STATE_HOME")

# 修正を取り込んだコードがユニットに書き込む、記録のファイルの環境変数
LOG_FILE_ENV = "MINDSTELLA_LOG_FILE"


def _fail(step: str, detail: str) -> int:
    """失敗した手順と理由を出して 1 を返却する。"""
    print(f"{step}: failed")
    print(detail, file=sys.stderr)
    return 1


def _plugin_root() -> str | None:
    """動いている常駐サーバーの plugin_root を返却する。取れなければ None。"""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=REQUEST_TIMEOUT_SEC) as response:
            return str(json.loads(response.read().decode("utf-8")).get("plugin_root"))
    except Exception:  # noqa: BLE001
        return None


def _unit_env() -> dict[str, str]:
    """稼働中のユニットの環境変数を返却する。"""
    shown = subprocess.run(
        ["systemctl", "--user", "show", UNIT_NAME, "--property=Environment", "--value"],
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(word.split("=", 1) for word in shlex.split(shown.stdout))


def _restart_env() -> dict[str, str]:
    """起動し直すコマンドの環境変数を返却する。

    ユニットは実行したシェルの環境変数で書き直されるため、シェルの MINDSTELLA_ の値を除き、稼働中のユニットの値を指定する。
    """
    env = {name: value for name, value in os.environ.items() if not name.startswith("MINDSTELLA_")}
    env |= {
        name: value
        for name, value in _unit_env().items()
        if (name.startswith("MINDSTELLA_") and name != LOG_FILE_ENV) or name in KEPT_NAMES
    }
    return env


def main() -> int:
    """退避したプラグインで起動し直し、そのプラグインで待ち受けるまで確認する。"""
    if not BACKUP_FILE.is_file():
        return _fail("退避したファイル", f"{BACKUP_FILE} がありません")
    previous = Path(str(json.loads(BACKUP_FILE.read_text(encoding="utf-8")).get("plugin_root")))
    # bin/mindstella server restart は、呼んだフォルダによらずインストール済みの最新のプラグインで起動するため、前のフォルダの ensure_server.py を直接呼ぶ
    launcher = previous / "skills" / "mindmap" / "scripts" / "ensure_server.py"
    if not launcher.is_file():
        return _fail("退避したプラグイン", f"{launcher} がありません")
    print(f"退避したプラグイン: ok（{previous}）")
    if _plugin_root() == str(previous):
        print("常駐サーバーの切り戻し: skipped")
        return 0
    command = ["python3", str(launcher), "--restart"]
    restarted = subprocess.run(command, capture_output=True, text=True, check=False, timeout=RESTART_TIMEOUT_SEC, env=_restart_env())
    print(restarted.stdout, end="")
    if restarted.returncode != 0:
        return _fail("常駐サーバーの切り戻し", f"{' '.join(command)}: {restarted.returncode}\n{restarted.stderr}")
    deadline = time.monotonic() + LISTEN_WAIT_SEC
    last: str | None = None
    while time.monotonic() < deadline:
        last = _plugin_root()
        if last == str(previous):
            print("常駐サーバーの切り戻し: changed")
            print(f"待ち受け: ok（plugin_root {previous}）")
            return 0
        time.sleep(RETRY_INTERVAL_SEC)
    return _fail("待ち受け", f"GET {STATUS_URL}（{LISTEN_WAIT_SEC} 秒）: plugin_root {last}")


if __name__ == "__main__":
    sys.exit(main())
