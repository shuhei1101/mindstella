"""条件 6・7・9: 引数のモデルで全てのケースを実行し、結果を poc/results-{モデル}.jsonl に残す。"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from judge import run
N = {"c1": 3, "c2": 3, "c3": 10, "c4": 10, "c5": 10, "c6": 10, "c7": 3, "c8": 3}
m = sys.argv[1]; f = open(f"poc/results-{m}.jsonl", "w")
def one(a):
    try: r = run(*a)
    except Exception as e: r = {"case": a[0], "n": a[2], "error": repr(e)[:300]}
    r["plugins"] = sum(p["path"] != "builtin" for p in r.get("plugins") or [])
    f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
with ThreadPoolExecutor(4) as ex: list(ex.map(one, [(c, m, i) for i in range(10) for c, n in N.items() if i < n]))
