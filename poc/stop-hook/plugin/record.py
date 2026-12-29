"""フックの入力を記録のファイルへ 1 行ずつ追記し、合図のファイルがあれば応答の終了を 1 回止める。"""

import json
import os
import sys
import time
from pathlib import Path

root = Path(os.environ["STOP_HOOK_POC_DIR"])
data = json.load(sys.stdin)
data["_at"] = time.time()
flag = root / "block"
blocks = data["hook_event_name"] == "Stop" and flag.exists()
data["_blocked"] = blocks
with (root / "hooks.jsonl").open("a", encoding="utf-8") as file:
    file.write(json.dumps(data, ensure_ascii=False) + "\n")
if blocks:
    flag.unlink()
    print(json.dumps({"decision": "block", "reason": "未返信のコメントが 1 件あります。「返信しました」とだけ答えてから終えてください。"}))
