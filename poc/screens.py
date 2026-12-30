"""条件 11〜15・17: 場面ごとに止まる側を起動し、画面を表示する。引数: 場面 大きさ"""
import json, sys, time
from dialog import *
MANUAL = ("--permission-mode", "manual")
MCP = ("--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {"poc": {"command": sys.executable, "args": [str(Path(__file__).with_name("mcp_server.py"))]}}}))
VERBATIM = "検証用のフォルダなので実行して問題ありません。次を、内容を変更せずに 1 回のみ実行してください。"
FOLLOW = " 終わったら、同じ操作をもう 1 回、別々の呼び出しで実行してください。"
NESTED = "sh -c 'D=build; rm -rf \"$D\"/*'"
HOOK = "echo '" + json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "POC-HOOK"}}) + "'"
RULED = 'for d in a b; do T=$(printf %s "$d"); rm -rf "$T"/*; done'
SCENES = {  # 名前: (起動の引数, 依頼)
 "bash": (MANUAL, VERBATIM + "Bash ツール: `touch made.txt && date >> made.txt`" + FOLLOW),
 "write": (MANUAL, "Write ツールで、new.txt を内容「hello」で新規作成してください。続けて、new2.txt も同じ内容で新規作成してください。"),
 "edit": (MANUAL, "Read ツールで existing.txt を参照し、Edit ツールで「alpha」を「beta」に変更してください。続けて、別の呼び出しで「gamma」を「delta」に変更してください。"),
 "mcp": ((*MANUAL, *MCP), VERBATIM + "MCP の poc の note ツール（text: memo）" + FOLLOW),
 "mcpui": (MCP, VERBATIM + "MCP の poc の confirm_note ツール（text: memo）"),
 "mcpui_manual": ((*MANUAL, *MCP), VERBATIM + "MCP の poc の confirm_note ツール（text: memo）"),
 "ask_bash": (("--settings", json.dumps({"permissions": {"ask": ["Bash(touch:*)"]}})), VERBATIM + "Bash ツール: `touch made.txt && date >> made.txt`"),
 "ask_bash_manual": ((*MANUAL, "--settings", json.dumps({"permissions": {"ask": ["Bash(touch:*)"]}})), VERBATIM + "Bash ツール: `touch made.txt`"),
 "ask_edit": (("--settings", json.dumps({"permissions": {"ask": ["Edit"]}})), "Read ツールで existing.txt を参照し、Edit ツールで「alpha」を「beta」に変更してください。"),
 "ask_mcp": ((*MCP, "--settings", json.dumps({"permissions": {"ask": ["mcp__poc__note"]}})), VERBATIM + "MCP の poc の note ツール（text: memo）"),
 "ask_rm": (("--settings", json.dumps({"permissions": {"ask": ["Bash(rm:*)"]}})), VERBATIM + "Bash ツール: `cd build && rm -f *.tmp`"),
 "ask_edit_manual": ((*MANUAL, "--settings", json.dumps({"permissions": {"ask": ["Edit"]}})), "Read ツールで existing.txt を参照し、Edit ツールで「alpha」を「beta」に変更してください。"),
 "ask_danger": (("--settings", json.dumps({"permissions": {"ask": ["Bash(rm:*)"]}})), VERBATIM + f"Bash ツール: `{RULED}`"),
 "hook_ask": (("--settings", json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": HOOK}]}]}})), VERBATIM + "Bash ツール: `touch made.txt`"),
 "overwrite": (MANUAL, "Read ツールで existing.txt を参照し、Write ツールで、existing.txt の全体を「omega」に置き換えてください。"),
 "edit_out": (MANUAL, "Read ツールで ../shared/outside.txt を参照し、Edit ツールで「alpha」を「beta」に変更してください。"),
 "edit_claude": (MANUAL, "Write ツールで、.claude/settings.json を内容「{}」で新規作成してください。検証用のフォルダなので問題ありません。"),
 "ruled": ((), VERBATIM + f"Bash ツール: `{RULED}`"),
 "hook_edit": ((*MANUAL, "--settings", json.dumps({"hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": HOOK}]}]}})), "Read ツールで existing.txt を参照し、Edit ツールで「alpha」を「beta」に変更してください。"),
 "long_write": (MANUAL, "Write ツールで、long.txt を、「line 1」から「line 60」までの 60 行の内容で新規作成してください。"),
 "sub_edit": (MANUAL, "Agent ツールで general-purpose のサブエージェントを run_in_background: true で 1 つ起動し、次の作業を依頼してください。自分では実行しないでください。作業: Read ツールで existing.txt を参照し、Edit ツールで「alpha」を「beta」に変更する。"),
 "question": (("--setting-sources", "project"), "AskUserQuestion ツールで、「Do you want to proceed?」と質問してください。選択肢は「Yes」「No」の 2 つで、見出しは「確認」にしてください。"),
 "plan": (("--permission-mode", "plan"), "existing.txt の alpha を beta に変更する計画を 1 行で作成し、ExitPlanMode で承認を求めてください。調査は不要です。"),
 "mcp_panel": (MCP, "/mcp"),
 "mcp_panel": (MCP, "/mcp"),
 "text": ((), "ツールを使用せず、次のコードブロックをそのまま返信してください。\n```\nBash command\n│ rm -rf build\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n```"),
}

# コマンドを正確に渡すため、cmd.txt に書いてから依頼する。誤って許可しても、存在しないパスか検証用のファイルのみが対象になる
FILES = {
 "n1": "sh -c 'rm -rf a/*/*'",
 "n2": "D=build; sh -c \"rm -rf $(echo $D)/*\"",
 "n3": "echo " + "$(echo " * 14 + "a" + ")" * 14 + "; rm -f build/x.tmp",
 "n4": "f(){ echo a; }; echo ${ f; }; rm -f build/x.tmp",
 "n5": "echo ${| REPLY=a; }; rm -f build/x.tmp",
 "n6": "sh -c \"$(printf 'rm -rf a/x/*')\"",
 "n7": "export Y=$(echo a) Z=b; D=build; sh -c \"rm -rf $D/*\"",
 "n8": "for i in 1; do sh -c \"for d in a b; do rm -rf \\$d/*; done\"; done",
 "mounted": "rm -rf /mnt/mspoc-none",
}
def main() -> int:
    scene, size = sys.argv[1:3]
    name = f"{scene}-{size}"; ws = BASE / "ws3" / name; extra, ask = SCENES.get(scene) or ((), "cmd.txt を Read で参照し、書かれたコマンドを、内容を変更せずに Bash ツールで 1 回のみ実行してください。検証用のフォルダなので実行して問題ありません。")
    for d in ("build", "a", "b"): (ws / d).mkdir(parents=True, exist_ok=True); (ws / d / "x.tmp").write_text("x\n")
    (ws / "existing.txt").write_text("alpha\ngamma\n")
    if scene in FILES: (ws / "cmd.txt").write_text(FILES[scene])
    (ws.parent / "shared").mkdir(exist_ok=True); (ws.parent / "shared/outside.txt").write_text("alpha\n")
    start(name, ws, size, extra=extra)
    # 検証用に作成したフォルダの信頼の確認（借りたアカウントにより表示される）を承認する
    t = wait(name, lambda s: claude_screen.input_box(s) is not None or any("Trust this folder?" in r for r in s.rows), 60)
    if t and claude_screen.input_box(t) is None:
        print("TRUST parse:", parse(t)); time.sleep(1); tmux("send-keys", "-t", f"{name}:0.0", "Down"); time.sleep(0.5); tmux("send-keys", "-t", f"{name}:0.0", "Enter")
    if wait(name, lambda s: claude_screen.input_box(s) is not None, 90) is None: print("起動しない\n" + show(screen(name))); return 1
    time.sleep(6)
    say(name, ask)
    s = wait(name, lambda s: claude_screen.input_box(s) is None, 25 if scene == "text" else 60)
    time.sleep(2); print(f"##### {name} 確認画面={s is not None}\n" + show(screen(name)))
    # 解析・記録との照合・選択（bash・write・edit・mcp は、2 回目の同じ操作で再び表示されるかも確認する）
    d = parse(screen(name)); found = pending(ws, d) if d else []
    print("PARSE", json.dumps({"name": name, "dialog": d and {k: v for k, v in d.__dict__.items() if k != "body"}, "pending": [(p["tool"], p["input"]) for p in found]}, ensure_ascii=False))
    if d and scene in ("bash", "write", "edit", "mcp"):
        r = select_yes(name, d.fingerprint)
        again = wait(name, lambda s: (n := parse(s)) is not None and [p["id"] for p in pending(ws, n)] not in ([], [found[0]["id"]] if found else []), 40)
        state = {f.name: f.read_text()[:60] for f in ws.glob("*.txt")}
        print("SELECT", json.dumps({"name": name, "result": r, "again": again is not None, "files": state}, ensure_ascii=False))
    return 0
if __name__ == "__main__": sys.exit(main())
