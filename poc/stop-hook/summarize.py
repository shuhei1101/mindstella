"""フックの記録（hooks.jsonl）を、経過秒・出来事・応答の ID・裏の作業・予約の 1 行ずつに要約する。"""

import json,sys
t0=None
for l in open(sys.argv[1]):
    r=json.loads(l); t0=t0 or r["_at"]; e=r["hook_event_name"]
    if e=="SCENE": print("==",r["name"]); continue
    x=f"{r['_at']-t0:7.1f} {e:16} {(r.get('prompt_id') or '')[:8]}"
    if "background_tasks" in r: x+=f" active={r['stop_hook_active']} bg={[(b['id'],b['type'],b['status']) for b in r['background_tasks']]} cron={[(c['id'],c['schedule'],c['recurring']) for c in r['session_crons']]} msg={r.get('last_assistant_message','')[:20]!r}"
    if "prompt" in r: x+=" prompt="+r["prompt"][:60].replace("\n"," ")
    for k in("source","reason","agent_type","error"):
        if k in r: x+=f" {k}={r[k]}"
    print(x)
