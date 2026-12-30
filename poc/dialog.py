"""確認画面の解析・会話の記録との照合・「Yes」の選択（ツールの種類によらない）。"""
from __future__ import annotations
import hashlib, json, re, time
from dataclasses import dataclass
from pathlib import Path
from target import *

FRAME, SOLID = re.compile(r"^╌{10,}"), re.compile(r"^─{10,}")
OPTION = re.compile(r"^ [❯ ] (\d+)\. (.+)$")
COUNTDOWN = re.compile(r"automatically block this request in \d+:\d+")
MORE = re.compile(r"^ ↑ (\d+) more lines")
HEADINGS = {"Bash command": "Bash", "Create file": "Write", "Overwrite file": "Write", "Edit file": "Edit", "Tool use": "MCP", "Read file": "Read"}
QUESTIONS = (("Do you want to create ", "Write"), ("Do you want to overwrite ", "Write"), ("Do you want to make this edit to ", "Edit"))
EXPLICIT = re.compile(r"Rule .+ says to ask|Hook PreToolUse\S* requires confirmation")
flat = lambda t: re.sub(r"[\s│]", "", t)


@dataclass(frozen=True)
class Dialog:
    tool: str | None           # 見出しか質問の文から決めたツール（どちらでも決まらなければ None）
    subject: str               # 見出しの次の行（ファイルのパス・MCP のツールの表示名）
    body: tuple[str, ...]      # 枠の中の行
    reason: str
    question: str
    options: tuple[str, ...]
    hidden_lines: int
    countdown: bool
    explicit: bool             # 確認を求めることが明示的に設定された操作か
    fingerprint: str


def parse(s) -> Dialog | None:
    """前面が許可の確認画面なら解析する。"""
    if isinstance(s, str) or claude_screen.input_box(s) is not None: return None
    rows = [r.rstrip() for r in s.rows]
    first = max((i for i, r in enumerate(rows) if re.match(r"^ [❯ ] 1\. ", r)), default=None)
    if first is None: return None
    # 選択肢: 折り返した行は前の選択肢に続ける
    options, end = [], first
    for i in range(first, len(rows)):
        if m := OPTION.match(rows[i]): options.append(m[2])
        elif rows[i].startswith("      ") and options: options[-1] += " " + rows[i].strip()
        else: break
        end = i
    if options[0] != "Yes" or not any("esc to cancel" in r for r in rows[end + 1:]): return None
    # 質問の文: 選択肢の直前にある「Do you want to」の行から（低いペインでは、前後の空行が省かれる）
    q = next((i for i in range(first - 1, max(first - 6, -1), -1) if rows[i].startswith(" Do you want to ")), None)
    if q is None: return None
    question = " ".join(r.strip() for r in rows[q:first] if r.strip())
    q -= 1
    # 操作の内容を囲む枠が無い画面（質問の選択など）は対象外
    frames = [i for i in range(q + 1) if FRAME.match(rows[i])]
    if not frames: return None
    solid = max((i for i in range(frames[-1]) if SOLID.match(rows[i])), default=None)
    head = [r.strip() for r in rows[solid + 1:next(i for i in frames if i > solid)] if r.strip() and not r.startswith(" │")] if solid is not None else []
    title = re.split(r" · |  ", head[0])[0] if head else None
    tool = HEADINGS.get(title) or next((t for p, t in QUESTIONS if question.startswith(p)), None)
    begin = frames[-2] if len(frames) > 1 else -1
    body = tuple(rows[begin + 1:frames[-1]])
    reason = " ".join(r.strip(" │") for r in rows[frames[-1] + 1:q + 1] if r.strip())
    more = next((int(m[1]) for r in rows if (m := MORE.match(r))), 0)
    # 以後の確認を省略する選択肢が無いファイルの編集と MCP のツールは、設定による確認として扱う
    lasting = any(re.match(r"Yes, (and|allow)", o) for o in options)
    # ファイルの編集では、フックの理由が枠より上に表示されるため、確認画面の範囲の全体から探す
    explicit = bool(EXPLICIT.search(" ".join(r.strip(" │") for r in rows[(solid or 0):first] if r.strip()))) or (tool != "Bash" and not lasting)
    text = re.sub(r"\s+", " ", "\n".join(rows[(solid or 0):]))
    return Dialog(tool, head[-1] if len(head) > 1 else "", body, reason, question, tuple(options), more,
                  COUNTDOWN.search(text) is not None, explicit, hashlib.sha256(COUNTDOWN.sub("COUNTDOWN", text).encode()).hexdigest()[:16])


def matches(d: Dialog, name: str, args: dict, cwd: str) -> bool:
    """画面の内容が、呼び出しの入力と一致するか。"""
    shown = flat("".join(d.body))
    if name == "Bash" and d.tool in ("Bash", None):
        full = flat(args["command"]); return bool(shown) and (full.endswith(shown) if d.hidden_lines else full == shown)
    if name in ("Write", "Edit") and name == d.tool:
        asked = re.sub(r"^Do you want to (create|overwrite|make this edit to) |\?$", "", d.question)
        if Path(args["file_path"]).name != Path(flat(asked)).name: return False
        if d.subject and d.hidden_lines == 0 and Path(cwd, d.subject).resolve() != Path(args["file_path"]).resolve(): return False
        rows = [m.groups() for r in d.body if (m := re.match(r"^\s*\d+ ([ +-])?(.*)$", r))]
        if name == "Write": return all(flat(t) in flat(args["content"]) for g, t in rows if g != "-")
        return all(flat(t) in flat(args["new_string" if g == "+" else "old_string"]) for g, t in rows if g in ("+", "-"))
    if name == "Read" and d.tool == "Read": return shown == flat(f"Read({args['file_path']})")
    if name.startswith("mcp__") and d.tool in ("MCP", None):
        _, server, tool = name.split("__", 2)
        full = flat("".join(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in args.items()))
        return flat(f"{server} — {tool.replace('_', ' ').title()} Tool: (MCP)") == flat(d.subject) and (full.endswith(shown) if d.hidden_lines else full == shown)
    return False


def ask_tools(files: list[Path]) -> set[str]:
    """設定の `ask` のルールがあるツール。画面で区別できないファイルの編集に使用する（Edit のルールは Write にも適用される）。"""
    rules = [r for f in files if f.exists() for r in json.loads(f.read_text()).get("permissions", {}).get("ask", [])]
    names = {r.split("(")[0] for r in rules}
    return names | ({"Edit", "Write"} if names & {"Edit", "Write"} else set())


def pending(folder: Path, d: Dialog) -> list[dict]:
    """結果がまだ無い呼び出しのうち、画面の内容と一致するもの。"""
    root, found = Path.home() / ".claude-shared/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(folder)), []
    for f in root.rglob("*.jsonl"):
        calls, done = {}, set()
        for line in f.read_text().splitlines():
            r = json.loads(line); c = (r.get("message") or {}).get("content")
            for b in c if isinstance(c, list) else []:
                if b.get("type") == "tool_use": calls[b["id"]] = (r, b)
                if b.get("type") == "tool_result": done.add(b["tool_use_id"])
        found += [{"id": k, "file": str(f), "cwd": r.get("cwd"), "tool": b["name"], "input": b["input"]} for k, (r, b) in calls.items()
                  if k not in done and matches(d, b["name"], b["input"], r.get("cwd") or str(folder))]
    return found


def select_yes(name: str, fingerprint: str) -> str:
    d = parse(screen(name))
    if d is None or d.fingerprint != fingerprint: return "skipped"
    tmux("send-keys", "-t", f"{name}:0.0", "1")
    for _ in range(20):
        time.sleep(0.25)
        now = parse(screen(name))
        if now is None or now.fingerprint != fingerprint: return "closed"
    return "still_open"
