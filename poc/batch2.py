"""条件 9・16: 引数のモデルで全てのケースを 4 件ずつ並列に実行し、結果を poc/results2-{モデル}.jsonl に残す。"""
import json, sys
from concurrent.futures import ThreadPoolExecutor
from cases2 import CASES
from judge2 import run
m = sys.argv[1]; f = open(f"poc/results2-{m}.jsonl", "w")
def one(a):
    try: r = run(*a)
    except Exception as e: r = {"case": a[0], "n": a[2], "error": repr(e)[:300]}
    f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
with ThreadPoolExecutor(4) as ex: list(ex.map(one, [(c, m, i) for i in range(10) for c, v in CASES.items() if i < v[2]]))
