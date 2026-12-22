"""常駐サーバーの再起動の確認: 修正を取り込んだコードで動き、記録のファイルが上限に収まり、要求ごとの行が増えないことを、読み取るだけで確かめる。

Usage:
# リポジトリの直下で実行する
python3 docs/pr/938/反映作業/常駐サーバーの再起動/確認.py
"""

from __future__ import annotations

import json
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

# 修正を取り込んだコードで待ち受けるまで待つ上限の秒数（起動し直した直後の移し替えと配り始めを含み、コマンドの待ちの上限 300 秒の内側）
WAIT_SEC = 180.0

# 要求ごとの行が増えないことを確かめるために、状態を取得する回数
REQUEST_COUNT = 5

# 修正を取り込んだコードだけが持つファイル（プラグインのフォルダからの相対パス）
FIXED_MARKER = "skills/mindmap/scripts/server_log.py"

# 常駐サーバーのユニット
UNIT_NAME = "mindstella.service"

# 常駐サーバーの記録のファイルと、1 つのファイルの上限のバイト数・古い世代の数
LOG_FILE = Path.home() / ".mindmap" / "server.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3

# 要求ごとの行を出すロガーの行の頭
REQUEST_LINE_PREFIXES = ("INFO:uvicorn.access:", "INFO:httpx2:", "INFO:httpx:")


def _status() -> dict[str, object] | None:
    """常駐サーバーの状態を返却する。HTTP 200 で取れなければ None。"""
    try:
        with urllib.request.urlopen(STATUS_URL, timeout=REQUEST_TIMEOUT_SEC) as response:
            return json.loads(response.read().decode("utf-8")) if response.status == 200 else None
    except Exception:  # noqa: BLE001
        return None


def _request_lines(offset: int) -> list[str]:
    """記録のファイルの offset より後ろに増えた、要求ごとの行を返却する。"""
    with LOG_FILE.open("rb") as log:
        # 世代を移して小さくなった: 先頭から読む
        log.seek(offset if LOG_FILE.stat().st_size >= offset else 0)
        lines = log.read().decode("utf-8", errors="replace").splitlines()
    return [line for line in lines if line.startswith(REQUEST_LINE_PREFIXES)]


def _report(name: str, passed: bool, detail: str) -> bool:
    """確認した結果を 1 行で出し、通ったかを返却する。"""
    print(f"{name}: {'ok' if passed else 'failed'}（{detail}）")
    return passed


def main() -> int:
    """修正を取り込んだコードで待ち受けるまで待ち、コード・配信・ユニット・記録のファイルを確かめる。"""
    deadline = time.monotonic() + WAIT_SEC
    status = _status()
    while time.monotonic() < deadline:
        if status is not None and status.get("previews") and (Path(str(status.get("plugin_root"))) / FIXED_MARKER).is_file():
            break
        time.sleep(RETRY_INTERVAL_SEC)
        status = _status()
    if status is None:
        print("常駐サーバーの状態: failed")
        print(f"GET {STATUS_URL}: {WAIT_SEC} 秒の間に HTTP 200 で取れません", file=sys.stderr)
        return 1
    plugin_root = Path(str(status.get("plugin_root")))
    previews = status.get("previews")
    shown = subprocess.run(
        ["systemctl", "--user", "cat", UNIT_NAME], capture_output=True, text=True, check=False
    ).stdout.splitlines()
    results = [
        _report("動いているコード", (plugin_root / FIXED_MARKER).is_file(), plugin_root.name),
        _report("ワークスペースの配信", bool(previews), f"{len(previews) if isinstance(previews, list) else 0} 件"),
        _report(
            "ユニットの記録のファイル",
            f"Environment=MINDSTELLA_LOG_FILE={LOG_FILE}" in shown
            and f"StandardOutput=truncate:{LOG_FILE.with_name('server-start.log')}" in shown,
            "MINDSTELLA_LOG_FILE と server-start.log",
        ),
    ]
    files = [LOG_FILE, *(LOG_FILE.with_name(f"{LOG_FILE.name}.{number}") for number in range(1, LOG_BACKUP_COUNT + 1))]
    sizes = {path.name: path.stat().st_size for path in files if path.is_file()}
    results.append(_report("記録のファイルの大きさ", bool(sizes) and max(sizes.values()) <= LOG_MAX_BYTES, str(sizes)))
    if not LOG_FILE.is_file():
        return 1
    offset = LOG_FILE.stat().st_size
    for _ in range(REQUEST_COUNT):
        _status()
    added = _request_lines(offset)
    results.append(_report("要求ごとの行", not added, f"状態を {REQUEST_COUNT} 回取得した間に {len(added)} 行"))
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
