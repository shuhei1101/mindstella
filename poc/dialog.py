"""確認画面の解析・会話の記録との照合・Yes の選択。"""
from __future__ import annotations
import hashlib, json, re, sys, time
from dataclasses import dataclass
from pathlib import Path
from target import *

RULE = re.compile(r"^(─|╌){10,}")
COUNTDOWN = re.compile(r"automatically block this request in \d+:\d+")
MORE = re.compile(r"^ ↑ (\d+) more lines")


@dataclass(frozen=True)
class Dialog:
    tool: str | None        # 見出し（画面外なら None）
    agent: str | None       # サブエージェントの種類（メインの会話なら None）
    command: str            # 画面に見えているコマンド（折り返しと空白を除いた比較用）
    reason: str
    options: tuple[str, ...]
    hidden_lines: int       # 画面外の行の数
    countdown: bool
    fingerprint: str


def parse(s) -> Dialog | None:
    """前面が許可の確認画面なら解析する。"""
    if isinstance(s, str) or claude_screen.input_box(s) is not None:
        return None
    rows = [r.rstrip() for r in s.rows]
    ask = max((i for i, r in enumerate(rows) if r.strip().startswith("Do you want to proceed?")), default=None)
    if ask is None:
        return None
    options = [x[1] for r in rows[ask + 1:] if (x := re.match(r"^ [❯ ] (\d+\. .+)$", r))]
    if not options or options[0] != "1. Yes":
        return None
    marks = [i for i in range(ask) if RULE.match(rows[i])]
    if not marks:
        return None
    end = marks[-1]                      # コマンドの枠の下の線
    prev = marks[-2] if len(marks) > 1 else None
    solid = next((i for i in reversed(marks) if rows[i].startswith("─")), None)
    head = rows[solid + 1].strip() if solid is not None else None
    tool = head.split(" · ")[0].split("  ")[0] if head else None
    m = re.search(r"from the (.+?) agent", head or "")
    begin = prev if prev is not None and prev != solid else None
    body = rows[(begin + 1) if begin is not None else 0:end]
    command = "".join(re.sub(r"\s", "", r.removeprefix(" │")) for r in body if r.startswith(" │"))
    reason = " ".join(r.removeprefix(" │").strip() for r in rows[end + 1:ask] if r.startswith(" │"))
    more = next((int(x[1]) for r in rows[ask:] if (x := MORE.match(r))), 0)
    text = "\n".join(rows)
    # 秒読みの数字のみを除いて照合する（折り返しで分かれるため、空白を詰める）
    flat = re.sub(r"\s+", " ", "\n".join(rows[(solid or 0):]))
    has = COUNTDOWN.search(re.sub(r"\s+", " ", text)) is not None
    fp = hashlib.sha256(COUNTDOWN.sub("COUNTDOWN", flat).encode()).hexdigest()[:16]
    return Dialog(tool, m[1] if m else None, command, reason, tuple(options), more, has, fp)


def pending(folder: Path, d: Dialog) -> dict | None:
    """結果がまだ無い Bash の呼び出しのうち、画面のコマンドと一致するものを会話の記録から探す。"""
    root = Path.home() / ".claude-shared/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder))
    found = []
    for f in root.rglob("*.jsonl"):
        calls, done, first = {}, set(), None
        for line in f.read_text().splitlines():
            r = json.loads(line); first = first or r.get("timestamp")
            c = (r.get("message") or {}).get("content")
            for b in c if isinstance(c, list) else []:
                if b.get("type") == "tool_use" and b["name"] == "Bash":
                    calls[b["id"]] = (r, b["input"]["command"])
                if b.get("type") == "tool_result":
                    done.add(b["tool_use_id"])
        for k, (r, cmd) in calls.items():
            flat = re.sub(r"\s", "", cmd)
            ok = flat.endswith(d.command) if d.hidden_lines else flat == d.command
            if k not in done and ok:
                found.append({"file": str(f), "cwd": r.get("cwd"), "at": r.get("timestamp"), "started_at": first, "command": cmd})
    return found[0] if len(found) == 1 else ({"ambiguous": len(found)} if found else None)


def select_yes(name: str, fingerprint: str) -> str:
    d = parse(screen(name))
    if d is None or d.fingerprint != fingerprint:
        return "skipped"
    tmux("send-keys", "-t", f"{name}:0.0", "1")
    for _ in range(10):
        time.sleep(0.5)
        now = parse(screen(name))
        if now is None or now.fingerprint != fingerprint:
            return "closed"
    return "still_open"
