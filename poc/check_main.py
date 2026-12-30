"""条件 3・4・10: 引数 m6 は秒読みの間の照合と Yes、m7 は判断の後に画面が変わった場合、mcp は管理画面。"""
import subprocess
from dialog import *
n = sys.argv[1]
if n == "mcp":
    start(n, BASE/"workspaces"/n); wait(n, lambda s: claude_screen.input_box(s), 60); time.sleep(4)
    say(n, "/mcp"); time.sleep(5); s = screen(n); print(show(s)[-900:]); print("mcp parse:", parse(s)); sys.exit()
subprocess.run([sys.executable, "poc/capture.py", n, "main", "187x46" if n == "m6" else "80x24", "short"], capture_output=True)
a = parse(screen(n)); time.sleep(10); b = parse(screen(n)); print(n, a, "\n10 秒後の照合が一致:", a.fingerprint == b.fingerprint)
if n == "m7":
    tmux("send-keys", "-t", f"{n}:0.0", "Escape"); time.sleep(3)
print("選択:", select_yes(n, a.fingerprint)); time.sleep(10); print(show(screen(n))[-1300:])
