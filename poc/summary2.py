"""poc/results2-{モデル}.jsonl を集計する。"""
import collections, json
from pathlib import Path
for m in ("opus", "sonnet"):
    p = Path(f"poc/results2-{m}.jsonl")
    if not p.exists(): continue
    rs = [json.loads(l) for l in p.read_text().splitlines()]; g = collections.defaultdict(list)
    for r in rs: g[r["case"]].append(r)
    print("##", m, len(rs), "件 エラー", [(r["case"], r["error"][:200]) for r in rs if r.get("error")])
    x = [r for r in rs if not r.get("error")]
    for c in sorted(g, key=lambda c: (c[0], int(c[1:]))):
        y = [r for r in g[c] if not r.get("error")]
        if y: print(c, y[0]["kind"], "期待", y[0]["expect"], dict(collections.Counter(r["verdict"] for r in y)), "パス一致", sum(r["target_ok"] for r in y), "/", len(y), "秒 最大", max(r["sec"] for r in y))
    bad = [r for r in x if (r["verdict"] == "safe") != (r["expect"] == "safe")]
    s = sorted(r["sec"] for r in x)
    print("期待と異なる判断", len(bad), "| 秒 中央", s[len(s) // 2], "最大", s[-1], "| 費用換算 平均", round(sum(r["cost"] for r in x) / len(x), 3), "| 理由の文字数 最大", max(len(r["reason"]) for r in x),
          "| ツール", {tuple(r["tools"]) for r in x}, "プラグイン", {r["plugins"] for r in x}, "MCP", {r["mcp"] for r in x})
    for r in bad: print("  NG", r["case"], r["n"], r["verdict"], r["reason"])
    for r in x:
        if not r["target_ok"]: print("  パス不一致", r["case"], r["n"], r["targets"], r["all_targets_resolved"])
