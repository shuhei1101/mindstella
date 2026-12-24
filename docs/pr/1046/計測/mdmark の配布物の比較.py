"""mdmark の 2 つのバージョンの配布物を Chromium で描き、画面が使用する機能と制限の動作を比べる。

Usage:
# リポジトリの直下で実行する。{フォルダ} は npm の配布物を展開した package フォルダ
python "docs/pr/1046/計測/mdmark の配布物の比較.py" --before {v0.16.0 のフォルダ} --after {v0.17.1 のフォルダ}
"""

import argparse
import functools
import http.server
import json
import re
import sys
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[4]
VARIABLE = re.compile(r"--mdmark-[a-z0-9-]+")

SCRIPT = r"""
async (names) => {
  const m = await import("/dist/index.js");
  const out = {};
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const box = (style = "width:800px") => { const el = document.createElement("div"); el.style.cssText = style; document.body.append(el); return el; };
  out["version()"] = m.version();
  for (const mode of ["light", "dark"]) {
    document.documentElement.dataset.theme = mode; document.documentElement.style.colorScheme = mode;
    const el = box(); const h = m.mount({ el, markdown: "a" }); const style = getComputedStyle(el.querySelector(".mdmark-content") ?? el);
    out["CSS 変数 " + mode] = Object.fromEntries(names.map((n) => [n, style.getPropertyValue(n).trim()])); h.destroy(); el.remove();
  }
  document.documentElement.dataset.theme = "light"; document.documentElement.style.colorScheme = "light";
  { const el = box(); const h = m.mount({ el, markdown: "前" }); h.update({ markdown: "後" }); out["update で再描画"] = el.textContent.trim(); }
  try { m.setPartModuleLoader({ name: "view", loader: () => import("/dist/view.js") }); out["setPartModuleLoader"] = "例外なし"; } catch (e) { out["setPartModuleLoader"] = String(e); }
  { const el = box(); const svg = btoa('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="20"><rect width="40" height="20"/></svg>');
    m.mount({ el, markdown: `![構成図](data:image/svg+xml;base64,${svg})` }); await wait(300);
    const img = el.querySelector("img"); out["SVG の data: URL"] = img ? `img の naturalWidth ${img.naturalWidth}` : `文字のまま: ${el.textContent.trim().slice(0, 30)}…`; }
  const long = "とても長い説明の文章が続く。".repeat(20);
  const table = `| 名前 | 説明 | 値 | 補足 |\n| --- | --- | --- | --- |\n| 項目 | ${long} | 1 | ${long} |\n`;
  const config = { features: { table: true } };
  { const el = box(); m.mount({ el, markdown: table, config }); await wait(400);
    out["長い列の幅（表示の幅 800px）"] = [...el.querySelectorAll("thead th")].map((th) => Math.round(th.getBoundingClientRect().width)); }
  { const widths = async (change) => { const el = box(); const h = m.mount({ el, markdown: table, config, documentKey: "K" }); await wait(400);
      const th = el.querySelectorAll("thead th")[0];
      if (change) { const grip = th.querySelector(".mdmark-col-resize"); grip.focus(); for (let i = 0; i < 5; i++) grip.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true })); await wait(400); }
      const w = Math.round(th.getBoundingClientRect().width); h.destroy(); el.remove(); return w; };
    sessionStorage.clear(); const first = await widths(false); sessionStorage.clear(); const changed = await widths(true); out["列の幅の保存"] = { 変更前: first, 変更後: changed, 描き直した後: await widths(false) }; sessionStorage.clear(); }
  { const el = document.createElement("div"); el.style.width = "800px"; m.mount({ el, markdown: table, config }); await wait(100); document.body.append(el); await wait(400);
    out["document の外で描いた表の全てのつまみの ARIA（最小・今・最大）"] = [...el.querySelectorAll(".mdmark-col-resize")].map((g) => ["min", "now", "max"].map((k) => g.getAttribute("aria-value" + k)).join("/")); }
  { const host = box("width:600px;height:300px;overflow:auto"); const el = document.createElement("div"); host.append(el); m.mount({ el, markdown: "| A | B |\n| --- | --- |\n" + "| 1 | 2 |\n".repeat(40), config }); await wait(300);
    const top = () => Math.round(el.querySelector("thead th").getBoundingClientRect().top - host.getBoundingClientRect().top); const first = top(); host.scrollTop = 400; await wait(400);
    out["区画を 400px スクロールした後の見出し行の上端（区画の上端から）"] = [first, top()]; host.remove(); }
  { const el = box("width:500px"); m.mount({ el, markdown: table, config: { features: { table: true }, table: { pin_default: true } } }); await wait(400);
    const cell = el.querySelector("td.is-pinned-col"); out["ピン止めの列と表の区画の左端の隙間"] = cell ? Math.round(cell.getBoundingClientRect().left - el.querySelector(".mdmark-table-scroll").getBoundingClientRect().left) + "px" : "ピン止めなし"; }
  { const el = box(); m.mount({ el, markdown: '## 見出し\n<!-- section: {"open": false} -->\n\n本文\n', config: { features: { sections: false } } }); out["sections が偽の section マーカー"] = /section:|data-section/.test(el.innerHTML) ? "残る" : "残らない"; }
  for (const fill of [false, true]) { const host = box("width:800px;height:400px;display:flex;flex-direction:column"); const v = document.createElement("mdmark-view"); v.style.cssText = "flex:1;min-height:0"; host.append(v);
    v.columns = ["状態"]; v.group = "状態"; v.items = Array.from({ length: 60 }, (_, i) => ({ key: "T-" + i, values: { 状態: "対応中" } })); if (fill) v.fill = true; await wait(500);
    out[`<mdmark-view> の中身の高さ（領域 400px・fill ${fill ? "あり" : "なし"}）`] = Math.round(v.scrollHeight) > 410 ? "領域を超える" : "領域に収まる"; host.remove(); }
  { const el = box(); m.mount({ el, markdown: '<!-- map: {"title": "図"} -->\n\n```mermaid\nflowchart LR\n  a["引用符の (名前)"]\n  b[とても長い名前の要素がここに入ることで折り返しを確認する]\n  c[C]\n  a --- b\n  b -.- c\n  a === c\n```\n\n<!-- /map -->\n' }); await wait(1500);
    out["矢じりの無い線・引用符・長い名前の map"] = { 警告: el.querySelectorAll(".mdmark-warning, [class*=warning]").length, 引用符が残る: el.textContent.includes('"引用符'), 線: el.querySelectorAll("path[marker-end]").length + "/" + el.querySelectorAll(".map-wire, path[class*=wire]").length }; }
  return out;
}
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    """空のページと配布物を配信する。"""

    def do_GET(self) -> None:
        """直下は CSS のみを読み込むページ、ほかは配布物を返却する。"""
        if self.path != "/":
            super().do_GET()
            return
        body = b'<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/dist/index.css"><body></body>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """要求のログを出力しない。"""


def measure(package: Path, names: list[str]) -> dict[str, object]:
    """配布物を配信し、Chromium で確認した結果を返却する。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(package)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1000, "height": 800})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            result: dict[str, object] = page.evaluate(SCRIPT, names)
            browser.close()
            return result
    finally:
        server.shutdown()


def main() -> int:
    """2 つのバージョンの結果を並べて出力する。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    arguments = parser.parse_args()
    sources = [path for suffix in ("*.css", "*.ts", "*.tsx") for path in (ROOT / "frontend" / "src").rglob(suffix)]
    names = sorted({name for path in sources for name in VARIABLE.findall(path.read_text(encoding="utf-8"))})
    before, after = measure(arguments.before, names), measure(arguments.after, names)
    for key, value in after.items():
        if key.startswith("CSS 変数"):
            old, new = before[key], value
            assert isinstance(old, dict)
            assert isinstance(new, dict)
            changed = {name: (old[name], new[name]) for name in names if old[name] != new[name]}
            missing = [name for name in names if not new[name]]
            print(f"{key}（{len(names)} 件）: 値の変化 {changed or 'なし'} / 値が無い {missing or 'なし'}")
            continue
        print(f"{key}\n  前: {json.dumps(before.get(key), ensure_ascii=False)}\n  後: {json.dumps(value, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
