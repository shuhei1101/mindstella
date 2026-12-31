"""4 件ずつ並列に実行し、結果を poc/{出力} に残す。引数: 出力 組（new / old-list / old-empty）[ケース,...]。実行済みは飛ばす。"""
import json, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import cases2, cases3
out, group = Path("poc") / sys.argv[1], sys.argv[2]; only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
table = cases3.CASES if group == "new" else cases2.CASES; mode = "empty" if group == "old-empty" else "list"
done = {(r["case"], r["n"], r["mode"]) for r in map(json.loads, out.read_text().splitlines()) if not r.get("error")} if out.exists() else set()
jobs = [(c, i) for i in range(10) for c, v in table.items() if i < v[2] and (not only or c in only) and (c, str(i), mode) not in done]
f = open(out, "a")
def one(a):
    # 本番の関数の差し替えが混ざらないように、別のプロセスで実行する
    p = subprocess.run([sys.executable, "poc/judge3.py", a[0], str(a[1]), mode], capture_output=True, text=True)
    r = json.loads(p.stdout) if p.returncode == 0 else {"case": a[0], "n": str(a[1]), "mode": mode, "error": p.stderr[-300:]}
    f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
with ThreadPoolExecutor(4) as ex: list(ex.map(one, jobs))
