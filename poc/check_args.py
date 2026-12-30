"""条件 8: 起動の引数ごとの、読み込まれるツール・プラグイン・フック・MCP。"""
import json, subprocess, sys, tempfile
from target import ENV
from concurrent.futures import ThreadPoolExecutor
V = {"対照（制限なし）": [], "--safe-mode": ["--safe-mode"], "--safe-mode と --setting-sources 空": ["--safe-mode", "--setting-sources", ""]}
def f(kv):
    k, extra = kv
    with tempfile.TemporaryDirectory(prefix="mspoc-") as d:
        r = subprocess.run(["claude-balancer","exec","--client","mindstella","--","claude","-p","--strict-mcp-config","--tools","Read,Glob,Grep","--allowedTools","Read","Glob","Grep","--permission-mode","dontAsk","--no-session-persistence","--model","sonnet","--system-prompt","test","--output-format","stream-json","--verbose","--include-hook-events",*extra], input="はい、とだけ答えてください", cwd=d, env=ENV, capture_output=True, text=True, timeout=100)
    ev = [json.loads(x) for x in r.stdout.splitlines() if x.startswith("{")]
    i = next((e for e in ev if e.get("subtype") == "init"), {}); res = next((e for e in ev if e.get("type") == "result"), {})
    p = i.get("plugins", [])
    return f"{k}: ツール {i.get('tools')} / プラグイン 端末 {sum(x['path']!='builtin' for x in p)}・組み込み {sum(x['path']=='builtin' for x in p)} / MCP {len(i.get('mcp_servers',[]))} / スキル {len(i.get('skills',[]))} / フックの実行 {sorted({e.get('hook_event') for e in ev if 'hook' in str(e.get('subtype'))}, key=str)} / 結果 {str(res.get('result'))[:30]} {r.stderr[-200:]}"
with ThreadPoolExecutor(3) as ex: print("\n".join(ex.map(f, V.items())))
