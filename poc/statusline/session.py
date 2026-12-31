"""Claude Code を一時の tmux サーバーで起動し、中継の有無で表示・値・画面の判定を比べる（PoC）。

使用方法: session.py {名前} {plain|direct|relay|refresh|quiet|none|none-quiet|change} {結果のフォルダ} {アカウント} [--keep]
"""

import json
import shlex
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "plugins/mindstella/src"))
from mindstella.features.claude_input import claude_screen  # noqa: E402

name, mode, out, account = sys.argv[1], sys.argv[2], Path(sys.argv[3]).resolve(), sys.argv[4]
out.mkdir(parents=True, exist_ok=True)
SOCKET = f"poc-{name}"
record = out / f"{name}.record.json"
probe = f"{HERE}/probe.sh {out}/{name}.input"


def tmux(*args):
    return subprocess.run(["tmux", "-L", SOCKET, *args], capture_output=True, text=True, check=False).stdout


def screen(label=None):
    raw = tmux("display-message", "-p", "-t", "s", claude_screen.PANE_STATE_FORMAT, ";", "capture-pane", "-p", "-e", "-t", "s")
    if label:
        (out / f"{name}.{label}.ansi").write_text(raw)
    return claude_screen.parse_screen(raw)


def judge(shown):
    return {"input_box": claude_screen.input_box(shown), "is_responding": claude_screen.is_responding(shown)}


def wait(check, limit, what):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        shown = screen()
        if check(shown):
            return shown
        time.sleep(0.2)
    shown = screen("timeout")
    raise SystemExit(f"{name}: 時間切れ {what}\n" + "\n".join(shown.rows))


def recorded():
    return json.loads(record.read_text()) if record.exists() else None


def idle(shown):
    return claude_screen.input_box(shown) is not None and claude_screen.is_responding(shown) is False


relay = f"{sys.executable} {HERE}/relay.py {record}"
commands = {
    "direct": probe,
    "relay": f"{relay} {shlex.quote(probe)}",
    "refresh": f"{relay} {shlex.quote(probe)}",
    "quiet": f"{relay} true",
    "none-quiet": f"{relay} true",
    "change": f"{relay} {shlex.quote(probe)}",
}
claude = ["claude", "--model", "haiku"]
# plain は、利用者の設定のまま（--settings なし）で起動する
# none は、利用者の設定を読み込まずに、statusLine が無い状態で起動する
if mode.startswith("none"):
    claude += ["--setting-sources", "project,local"]
if mode not in ("plain", "none"):
    status = {"type": "command", "padding": 1, "command": commands[mode]}
    if mode == "refresh":
        status["refreshInterval"] = 5
    claude += ["--settings", json.dumps({"statusLine": status})]
command = ["claude-balancer", "exec", "--client", "mindstella", "--account", account, "--", *claude]
result = {"mode": mode}
tmux("-f", "/dev/null", "new-session", "-d", "-x", "80", "-y", "24", "-s", "s", "-c", str(HERE / "run"), shlex.join(command))
try:
    wait(idle, 60, "起動")
    time.sleep(2)
    screen("start")
    result["before_response"] = recorded()
    tmux("send-keys", "-t", "s", "-l", "1 から 60 までの数字を、1 行に 1 つずつ書いてください。ツールは使用しないでください。")
    time.sleep(0.5)
    tmux("send-keys", "-t", "s", "Enter")
    result["responding"] = judge(wait(lambda one: claude_screen.is_responding(one) is True, 30, "応答の開始"))
    screen("responding")
    wait(idle, 90, "応答の終了")
    time.sleep(2)
    result["idle"] = judge(screen("idle"))
    result["after_response"] = recorded()
    if mode == "refresh":
        time.sleep(60)
        result["after_60s"] = recorded()
    if mode == "change":
        # 既定として保存しないよう、選択画面の s（このセッションのみ）で変更する
        for word, move in (("/effort", "Right"), ("/model", "Up")):
            tmux("send-keys", "-t", "s", "-l", word)
            time.sleep(1)
            tmux("send-keys", "-t", "s", "Enter")
            time.sleep(2)
            tmux("send-keys", "-t", "s", move)
            time.sleep(1)
            screen(f"{word[1:]}-menu")
            pressed = time.time()
            tmux("send-keys", "-t", "s", "s")
            time.sleep(1)
            # 会話のキャッシュを読み直す確認が出た: 切り替えを選ぶ
            if any("Switch model?" in row for row in screen().rows):
                pressed = time.time()
                tmux("send-keys", "-t", "s", "Enter")
            time.sleep(3)
            screen(f"{word[1:]}-after")
            result[word] = {"pressed": pressed, **(recorded() or {})}
    print(json.dumps({"name": name, **result}, ensure_ascii=False))
finally:
    if "--keep" not in sys.argv:
        tmux("kill-session", "-t", "s")
