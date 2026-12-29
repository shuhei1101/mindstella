"""対話の Claude Code を専用の tmux で起動し、裏の作業の待機と完了で呼ばれるフックの入力を場面ごとに記録する。

使用方法: python3 poc/stop-hook/run.py {記録のフォルダ} [場面 ...]
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = Path(sys.argv[1]).resolve()
# 並行して実行できるよう、記録のフォルダごとにソケットを分ける
SOCKET = f"stop-hook-poc-{OUT.name}"
TOOLS = "Bash,Agent,CronCreate,CronDelete,CronList,ToolSearch"
# 起動元のセッションの値を引き継がない
DROPPED = ("MINDSTELLA_", "CLAUDE", "TMUX", "OTEL_", "RULE_INJECT", "GH_")
# 応答の途中で裏の作業（10 秒）が完了する場面の、前面の sleep の秒数
FRONT_SECONDS = os.environ.get("POC_FRONT_SECONDS", "20 10 8 7 6 5").split()
# 応答の終了の後に、遅れて届く通知の応答を待つ秒数
SETTLE_SECONDS = float(os.environ.get("POC_SETTLE_SECONDS", "12"))


def tmux(*args: str) -> str:
    """専用のソケットの tmux を呼ぶ。"""
    done = subprocess.run(["tmux", "-L", SOCKET, *args], capture_output=True, text=True, timeout=20, check=False)
    return done.stdout


def events() -> list[dict]:
    """フックの記録を返却する。"""
    path = OUT / "hooks.jsonl"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def wait(label: str, found, limit: float):
    """条件に該当する記録が現れるまで待つ。過ぎたら画面を出力して終える。"""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        hit = found(events())
        if hit:
            return hit
        time.sleep(0.5)
    print(f"TIMEOUT {label}\n{tmux('capture-pane', '-p', '-t', 'poc')}", flush=True)
    raise SystemExit(1)


def say(text: str) -> int:
    """指示を貼って確定し、確定の前の記録の件数を返却する。"""
    before = len(events())
    tmux("set-buffer", "-b", "poc", text)
    tmux("paste-buffer", "-p", "-d", "-b", "poc", "-t", "poc")
    time.sleep(0.7)
    tmux("send-keys", "-t", "poc", "Enter")
    return before


def stops(rows: list[dict], start: int) -> list[dict]:
    """start より後の応答の終了を返却する。"""
    return [row for row in rows[start:] if row["hook_event_name"] == "Stop"]


def mark(name: str) -> None:
    """場面の区切りを記録する。"""
    with (OUT / "hooks.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps({"hook_event_name": "SCENE", "name": name, "_at": time.time()}) + "\n")
    print(f"scene {name}", flush=True)


def wait_kind(first: str, kind: str) -> None:
    """裏の作業の動作中に 2 回応答を終了させ、完了後の応答の終了まで待つ。"""
    start = say(first)
    wait(f"{kind} 1", lambda rows: stops(rows, start), 90)
    again = say("「確認」とだけ答えてください。ツールは使用しないでください。")
    wait(f"{kind} 2", lambda rows: stops(rows, again), 60)
    wait(f"{kind} done", lambda rows: [s for s in stops(rows, again) if not s.get("background_tasks")], 150)


def shell() -> None:
    """裏のシェルを待つ。"""
    wait_kind("Bash を run_in_background: true で 1 回だけ呼び、`sleep 45; echo shell-done` を実行してください。完了を待たずに「開始」とだけ答えて応答を終えてください。完了の通知が届いたら「完了」とだけ答えてください。", "shell")


def subagent() -> None:
    """裏のサブエージェントを待つ。"""
    wait_kind("Agent を run_in_background: true・subagent_type: general-purpose で 1 回だけ呼び、「Bash を前面で使用して `sleep 45` を実行し、done とだけ報告する」作業を任せてください。完了を待たずに「開始」とだけ答えて応答を終えてください。完了の報告が届いたら「完了」とだけ答えてください。", "subagent")


def midway() -> None:
    """応答の途中で裏の作業が完了する。応答の終了の直前の完了も含める。"""
    for front in FRONT_SECONDS:
        mark(f"midway back=10 front={front}")
        start = say(f"次の 2 つを順に実行してください。(1) Bash を run_in_background: true で `sleep 10; echo back-done` (2) 続けて Bash を前面で `sleep {front}; echo front-done`。終わったら「終了」とだけ答えて応答を終えてください。通知が届いたら「完了」とだけ答えてください。")
        wait("midway", lambda rows, s=start: [x for x in stops(rows, s) if not x.get("background_tasks")], 120)
        # 後から届く通知の応答を待つ
        time.sleep(SETTLE_SECONDS)


def block() -> None:
    """応答の終了を 1 回止め、次の入力で stop_hook_active が戻るかを記録する。"""
    (OUT / "block").touch()
    start = say("「作業しました」とだけ答えて応答を終えてください。ツールは使用しないでください。")
    wait("block", lambda rows: len(stops(rows, start)) >= 2, 90)
    again = say("「次」とだけ答えてください。ツールは使用しないでください。")
    wait("after block", lambda rows: stops(rows, again), 60)


def cron() -> None:
    """予約による再開を待つ。"""
    start = say("CronCreate を 1 回だけ呼び、recurring: false で、今から 2 分後の時刻に「予約」とだけ答えるプロンプトを予約してください（現在時刻は Bash の date で確認）。予約したら「予約済み」とだけ答えて応答を終えてください。")
    wait("cron", lambda rows: [s for s in stops(rows, start) if s.get("session_crons")], 90)
    wait("cron fired", lambda rows: len(stops(rows, start)) >= 2, 300)


def interrupt() -> None:
    """裏の作業の動作中に、別の応答を割り込みで止める。"""
    start = say("Bash を run_in_background: true で 1 回だけ呼び、`sleep 60; echo kept > kept.txt` を実行してください。完了を待たずに「開始」とだけ答えて応答を終えてください。完了の通知が届いたら「完了」とだけ答えてください。")
    wait("interrupt start", lambda rows: stops(rows, start), 60)
    again = say("Bash を前面で使用して `sleep 40; echo long` を実行してください。")
    time.sleep(12)
    tmux("send-keys", "-t", "poc", "Escape")
    wait("Interrupt", lambda rows: [r for r in rows[again:] if r["hook_event_name"] == "Interrupt"], 30)
    wait("interrupt done", lambda rows: [s for s in stops(rows, again) if not s.get("background_tasks")], 120)


SCENES = {f.__name__: f for f in (shell, subagent, midway, block, cron, interrupt)}


def main() -> None:
    """Claude Code を起動し、指定した場面を順に実行する。"""
    work = OUT / "work"
    work.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith(DROPPED)}
    env["STOP_HOOK_POC_DIR"] = str(OUT)
    # アカウントは claude-balancer から借り、認証情報をコピーしない
    command = [
        *("claude-balancer", "exec", "--client", "user", "--kind", "short", "--"),
        *("claude", "--model", "sonnet", "--setting-sources", "project", "--strict-mcp-config"),
        *("--plugin-dir", str(HERE / "plugin"), "--allowedTools", TOOLS),
    ]
    launch = ["tmux", "-L", SOCKET, "-f", "/dev/null", "new-session", "-d", "-s", "poc", "-x", "180", "-y", "50"]
    subprocess.run([*launch, "-c", str(work), *command], env=env, check=True)
    try:
        wait("start", lambda rows: [r for r in rows if r["hook_event_name"] == "SessionStart"], 60)
        # 入力欄が描画されるまで待つ
        time.sleep(4)
        for name in sys.argv[2:] or list(SCENES):
            mark(name)
            SCENES[name]()
        (OUT / "screen.txt").write_text(tmux("capture-pane", "-p", "-S", "-2000", "-t", "poc"))
    finally:
        # 借りたアカウントが返却されるよう、Claude Code を終了させてからセッションを閉じる
        tmux("send-keys", "-t", "poc", "C-c")
        tmux("send-keys", "-t", "poc", "C-c")
        time.sleep(3)
        tmux("kill-session", "-t", "poc")


main()
