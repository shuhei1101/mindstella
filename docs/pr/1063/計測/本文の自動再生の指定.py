"""mdmark の 2 つの配布物を Chromium で描き、本文の autoplay の動画・音声への mediaAutoplay の適用を比べる。

Usage:
# リポジトリの直下で実行する。{フォルダ} は dist/ を持つフォルダ
python "docs/pr/1063/計測/本文の自動再生の指定.py" --before {v0.17.2 のフォルダ} --after {対応後のフォルダ}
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
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  let plays = 0; document.addEventListener("play", () => { plays += 1; }, true);
  const gap = Array.from({ length: 150 }, (_, i) => `段落 ${i}`).join("\n\n");
  const markdown = `${gap}\n\n![動画](a.mp4){autoplay}\n\n${gap}\n\n![音声](b.m4a){autoplay}`;
  // 画面と同じく、文書の外の要素に描いてから src を設定し、文書へ配置する
  const fill = (el) => { for (const v of el.querySelectorAll("video, audio")) { v.muted = true; v.setAttribute("src", clip); } };
  const enter = async (el, selector) => { const before = plays; el.querySelector(selector).scrollIntoView(); await wait(400); return plays - before; };
  const run = async (options, after) => {
    window.scrollTo(0, 0); const el = document.createElement("div"); el.style.width = "800px";
    const h = m.mount({ el, markdown, ...options }); fill(el); document.body.append(el); await wait(200);
    const result = { 動画: await enter(el, "video"), 音声: await enter(el, "audio") };
    if (after !== undefined) Object.assign(result, await after(el, h));
    h.destroy(); el.remove(); return result;
  };
  const out = { "version()": m.version() };
  out["指定なし"] = await run({});
  out["true を返却する"] = await run({ mediaAutoplay: () => true });
  out["例外を投げる"] = await run({ mediaAutoplay: () => { throw new Error("確認用"); } });
  let allowed = false;
  out["false を返却し、後で true に変える"] = await run({ mediaAutoplay: () => allowed }, async (el, h) => {
    const video = el.querySelector("video"); const loaded = video.readyState >= 1; allowed = true;
    const again = await enter(el, "video"); const before = plays; await video.play(); const manual = plays - before; video.pause();
    window.scrollTo(0, 0); h.update({ markdown }); fill(el); await wait(200);
    return { 止めた動画の読み込み: loaded, 画面に入り直した動画: again, 操作で再生した動画: manual, 描き直した動画: await enter(el, "video") };
  });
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
    """配布物を配信し、play のイベントの回数を返却する。"""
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
    """2 つの配布物の結果を並べて出力する。"""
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
