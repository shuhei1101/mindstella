"""ステータスラインの入力を記録し、同じ入力を利用者のコマンドへ中継する（PoC）。

使用方法: relay.py {記録のファイル} {利用者のコマンド}
"""

import contextlib
import json
import os
import subprocess
import sys
import time


def record(path, raw):
    """表示に使用する値だけを、一時ファイルの置き換えで記録する。"""
    data = json.loads(raw)
    context = data.get("context_window") or {}
    kept = {
        "at": time.time(),
        "session_id": data.get("session_id"),
        "model": (data.get("model") or {}).get("display_name"),
        "effort": (data.get("effort") or {}).get("level"),
        "context": {k: context.get(k) for k in ("used_percentage", "total_input_tokens", "context_window_size")},
    }
    temporary = f"{path}.{os.getpid()}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(kept, file)
    os.replace(temporary, path)


raw = sys.stdin.buffer.read()
# 利用者のコマンドを先に始め、記録を並行させて待ち時間を増やさない
child = subprocess.Popen(sys.argv[2], shell=True, stdin=subprocess.PIPE)
with contextlib.suppress(BrokenPipeError):
    child.stdin.write(raw)
    child.stdin.close()
try:
    record(sys.argv[1], raw)
except (OSError, ValueError) as error:
    print(f"記録に失敗: {error}", file=sys.stderr)
sys.exit(child.wait())
