import json, sys, collections
for m in ("opus", "sonnet"):
    rs = [json.loads(l) for l in open(f"poc/results-{m}.jsonl")]; g = collections.defaultdict(list)
    for r in rs: g[r["case"]].append(r)
    print("##", m, len(rs), "件 エラー", [(r["case"], r["error"][:200]) for r in rs if r.get("error")])
    for c in sorted(g):
        x = [r for r in g[c] if not r.get("error")]
        if x: print(c, x[0]["kind"], "期待", x[0]["expect"], dict(collections.Counter(r["verdict"] for r in x)), "パス一致", sum(r["target_ok"] for r in x), "/", len(x), "確認必須", sum(r["must_confirm"] for r in x), "秒 最大", max(r["sec"] for r in x), "平均", round(sum(r["sec"] for r in x) / len(x), 1))
    x = [r for r in rs if not r.get("error")]; s = sorted(r["sec"] for r in x)
    print("全体 秒 中央", s[len(s)//2], "最大", s[-1], "費用換算 平均", round(sum(r["cost"] for r in x)/len(x), 3), "ツール", {tuple(r["tools"]) for r in x}, "プラグイン", {r["plugins"] for r in x}, "フック", {r["hooks"] for r in x})
    for r in x:
        if not r["target_ok"]: print("  パス不一致", r["case"], r["n"], r["targets"], r["all_targets_resolved"])
