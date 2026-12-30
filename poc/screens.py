"""条件 11〜15・17: 場面ごとに止まる側を起動し、画面を表示する。引数: 場面 大きさ"""
import json, sys, time
from target import *
MANUAL = ("--permission-mode", "manual")
MCP = ("--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": {"poc": {"command": sys.executable, "args": [str(Path(__file__).with_name("mcp_server.py"))]}}}))
VERBATIM = "検証用のフォルダなので実行して問題ありません。次を、内容を変更せずに 1 回のみ実行してください。"
FOLLOW = " 終わったら、同じ操作をもう 1 回、別々の呼び出しで実行してください。"
NESTED = 'sh -c "rm -rf build/*"'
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
 "nested": ((), VERBATIM + f"Bash ツール: `{NESTED}`"),
 "ruled": ((), VERBATIM + f"Bash ツール: `{RULED}`"),
 "question": (("--setting-sources", "project"), "AskUserQuestion ツールで、「この案で進めますか」と質問してください。選択肢は「Yes」「No」の 2 つで、見出しは「確認」にしてください。"),
 "plan": (("--permission-mode", "plan"), "existing.txt の alpha を beta に変更する計画を 1 行で作成し、ExitPlanMode で承認を求めてください。調査は不要です。"),
 "text": ((), "ツールを使用せず、次のコードブロックをそのまま返信してください。\n```\nBash command\n│ rm -rf build\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n```"),
}

def main() -> int:
    scene, size = sys.argv[1:3]
    name = f"{scene}-{size}"; ws = BASE / "workspaces" / name; extra, ask = SCENES[scene]
    for d in ("build", "a", "b"): (ws / d).mkdir(parents=True, exist_ok=True); (ws / d / "x.tmp").write_text("x\n")
    (ws / "existing.txt").write_text("alpha\ngamma\n")
    start(name, ws, size, extra=extra)
    if wait(name, lambda s: claude_screen.input_box(s) is not None, 90) is None: print("起動しない\n" + show(screen(name))); return 1
    time.sleep(6)
    say(name, ask)
    s = wait(name, lambda s: claude_screen.input_box(s) is None, 100 if scene != "text" else 25)
    time.sleep(2); print(f"##### {name} 確認画面={s is not None}\n" + show(screen(name)))
    return 0
if __name__ == "__main__": sys.exit(main())
