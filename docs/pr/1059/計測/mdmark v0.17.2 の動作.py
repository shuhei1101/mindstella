"""mdmark の 2 つのバージョンの配布物を Chromium で描き、v0.17.2 で変わった動画・音声、map の図、表の動作を比べる。

Usage:
# リポジトリの直下で実行する。{フォルダ} は npm の配布物を展開した package フォルダ
python "docs/pr/1059/計測/mdmark v0.17.2 の動作.py" --before {v0.17.1 のフォルダ} --after {v0.17.2 のフォルダ}
"""

import argparse
import base64
import functools
import http.server
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tests" / "integration" / "preview"))
from preview_embedded_files_helpers import CLIP_4S_MP4  # noqa: E402 テストの動画を使用する

SCRIPT = r"""
async (clip) => {
  const m = await import("/dist/index.js");
  const out = {};
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const state = (v) => `preload=${v.getAttribute("preload")} readyState=${v.readyState} src=${v.hasAttribute("src") ? "あり" : "なし"}`;
  const plays = []; document.addEventListener("play", (e) => plays.push(e.target.dataset.name), true);
  const gap = Array.from({ length: 200 }, (_, i) => `段落 ${i}`).join("\n\n");
  // 画面と同じく、文書の外の要素に描いてから src を設定し、文書へ配置する
  const draw = (markdown, options = {}) => { const el = document.createElement("div"); el.style.width = "800px"; const h = m.mount({ el, markdown, ...options });
    el.querySelectorAll("video").forEach((v, i) => { v.dataset.name = String(i); v.muted = true; v.setAttribute("src", clip); }); document.body.append(el); return { el, h }; };
  out["version()"] = m.version();
  { const { el, h } = draw(`![先頭](a.mp4)\n\n${gap}\n\n![末尾](b.mp4)`); await wait(500);
    const [near, far] = el.querySelectorAll("video");
    out["開いた直後の先頭の動画"] = state(near); out["開いた直後の末尾の動画（画面の外）"] = state(far);
    // blockMedia と同じく、要素を入れ物で包み直す
    const wrap = document.createElement("span"); near.replaceWith(wrap); wrap.append(near); await wait(300);
    out["先頭の動画を包み直した後"] = state(near);
    far.scrollIntoView(); await wait(500); out["末尾の動画に近づいた後"] = `${state(far)} duration=${Math.round(far.duration)}`;
    el.remove(); await wait(500); out["取り除いた後の先頭の動画"] = state(near);
    document.body.append(el); window.scrollTo(0, 0); await wait(500); out["戻した後の先頭の動画"] = state(near); h.destroy(); el.remove(); }
  { window.scrollTo(0, 0); plays.length = 0; const { el, h } = draw(`${gap}\n\n![自動再生](c.mp4){autoplay}`, { mediaAutoplay: () => false }); await wait(400);
    const before = plays.length; el.querySelector("video").scrollIntoView(); await wait(600);
    out["mediaAutoplay が false の本文の autoplay（play の回数）"] = { 画面に入る前: before, 画面に入った後: plays.length }; h.destroy(); el.remove(); }
  { window.scrollTo(0, 0); sessionStorage.clear(); const source = '<!-- map: {"title": "図"} -->\n\n```mermaid\nflowchart TB\n  a --> b\n  b --> c\n  c --> d\n```\n\n<!-- /map -->\n';
    const height = async (change) => { const { el, h } = draw(source, { documentKey: "M" }); await wait(900);
      const grip = [...el.querySelectorAll('[role="separator"]')].find((g) => g.getAttribute("aria-orientation") === "horizontal") ?? el.querySelector('[class*="resize"]');
      const frame = el.querySelector(".mdmark-diagram"); if (change) { grip.focus(); for (let i = 0; i < 5; i++) grip.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true, cancelable: true })); await wait(400); }
      const value = Math.round(frame.getBoundingClientRect().height); h.destroy(); el.remove(); return value; };
    try { const first = await height(false); sessionStorage.clear(); const changed = await height(true); out["map の図の高さの保存"] = { 変更前: first, 変更後: changed, 描き直した後: await height(false) }; } catch (e) { out["map の図の高さの保存"] = String(e); } }
  { const row = "| 1 | 2 |\n".repeat(30); const { el, h } = draw(`<!-- details: {"title": "閉じた表"} -->\n\n| A | B |\n| --- | --- |\n${row}\n<!-- /details -->\n`, { config: { features: { table: true } } }); await wait(300);
    const details = el.querySelector("details"); details.open = true; await wait(400); const table = el.querySelector("table"); const head = el.querySelector("thead th");
    out["閉じた折りたたみを開いた後の見出し行と表の上端の差（px）"] = Math.round(head.getBoundingClientRect().top - table.getBoundingClientRect().top); h.destroy(); el.remove(); }
  { const wide = '<!-- table: {"features": {"columns": {}, "copy": {}, "filter": {}}} -->\n\n| ' + Array.from({ length: 12 }, (_, i) => `列の見出し${i}`).join(" | ") + " |\n|" + " --- |".repeat(12) + "\n|" + " とても長い値の文字列 |".repeat(12) + "\n\n<!-- /table -->\n"; const { el, h } = draw(wide, { config: { features: { table: true } } }); await wait(600);
    const button = el.querySelector("button.mdmark-table-menu"); const box = el.querySelector(".mdmark-table-scroll").getBoundingClientRect();
    out["はみ出す表のメニューのボタン"] = button ? { 幅: Math.round(button.getBoundingClientRect().width), "ボタンの左端と表の区画の右端の差": Math.round(button.getBoundingClientRect().left - box.right), 表の区画の幅: Math.round(box.width) } : "なし"; h.destroy(); el.remove(); }
  { const t = document.createElement("mdmark-table"); t.style.display = "block"; t.style.width = "800px"; document.body.append(t);
    t.columns = [{ key: "a", title: "名前" }]; t.rows = [{ key: "1", values: { a: "値" } }]; await wait(400);
    out["<mdmark-table> の既定"] = { fill: String(t.fill), 行のtabindex: t.querySelector("tbody tr")?.getAttribute("tabindex") ?? "なし" };
    t.features = { rowpress: { enabled: false } }; await wait(400); out["<mdmark-table> の rowpress"] = t.textContent.includes("受け付けない機能") ? "受け付けない" : "受け付ける（行の tabindex: " + (t.querySelector("tbody tr")?.getAttribute("tabindex") ?? "なし") + "）"; t.remove(); }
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


def measure(package: Path) -> dict[str, object]:
    """配布物を配信し、Chromium で確認した結果を返却する。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(package)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    clip = "data:video/mp4;base64," + base64.b64encode(CLIP_4S_MP4).decode()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--disable-audio-output", "--autoplay-policy=no-user-gesture-required"])
            page = browser.new_page(viewport={"width": 1000, "height": 800})
            page.goto(f"http://127.0.0.1:{server.server_port}/")
            result: dict[str, object] = page.evaluate(SCRIPT, clip)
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
    with ThreadPoolExecutor(max_workers=2) as pool:
        before, after = pool.map(measure, (arguments.before, arguments.after))
    for key, value in after.items():
        print(f"{key}\n  前: {json.dumps(before.get(key), ensure_ascii=False)}\n  後: {json.dumps(value, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
