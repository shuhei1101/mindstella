"""起動の直後のステータスラインの移り変わりを、--settings の指定の違いで比べる（PoC）。

使用方法: startup.py {名前} {plain|same|other} {アカウント}
"""

import json
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

name, mode, account = sys.argv[1:]
RUN = Path(__file__).resolve().parent / "run"


def tmux(*args):
    return subprocess.run(["tmux", "-L", f"poc-{name}", *args], capture_output=True, text=True, check=False).stdout


# same は利用者と同じ statusLine、other は statusLine と関係の無い設定
extra = {
    "plain": [],
    "same": ["--settings", json.dumps({"statusLine": {"type": "command", "command": "python3 ~/.claude/statusline.py", "padding": 1}})],
    "other": ["--settings", json.dumps({"cleanupPeriodDays": 99999})],
}[mode]
command = ["claude-balancer", "exec", "--client", "mindstella", "--account", account, "--", "claude", "--model", "haiku", *extra]
begin = time.monotonic()
tmux("-f", "/dev/null", "new-session", "-d", "-x", "80", "-y", "24", "-s", "s", "-c", str(RUN), shlex.join(command))
seen, lines = None, []
try:
    while time.monotonic() - begin < 25:
        rows = [row.strip() for row in tmux("capture-pane", "-p", "-t", "s").splitlines() if re.search("📁|👤", row)]
        if rows != seen:
            seen = rows
            lines.append(f"  {time.monotonic() - begin:5.1f} 秒: {rows}")
        time.sleep(0.1)
finally:
    tmux("kill-session", "-t", "s")
print("\n".join([f"{name} ({mode})", *lines]))
