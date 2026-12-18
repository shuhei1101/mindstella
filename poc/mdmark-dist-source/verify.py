"""検証: A・B の URL 構造で配る手元のサーバーから、latest の解決・画面の描画・配る書き出しの取得を確認する。

使い方: python verify.py {prepare.sh の作業フォルダ} {mindstella の worktree}
"""

from __future__ import annotations

import http.server
import json
import sys
import threading
import urllib.request
from functools import partial
from pathlib import Path

from playwright.sync_api import sync_playwright

WORK = Path(sys.argv[1])
REPO = Path(sys.argv[2])
sys.path.insert(0, str(REPO / "plugins/mindstella/skills/mindmap/scripts"))

# 画面と同じく、図の描画に使用する mermaid は script 要素で読み込む
MERMAID_URL = "https://cdn.jsdelivr.net/npm/mermaid@12.1.0/dist/mermaid.min.js"

# 表と図の部品を動的に読み込ませる本文
MARKDOWN = """# 見出し

<!-- table: {"kind": "data"} -->

| 列 A | 列 B |
| --- | --- |
| 1 | 2 |
| 3 | 4 |

<!-- /table -->

<!-- map: {"title": "図"} -->

```mermaid
flowchart LR
  a["始まり"] --> b["終わり"]
```

<!-- /map -->
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    """静的なファイルと、偽の npm registry・GitHub API を返却し、4xx を記録する。"""

    missing: list[str] = []

    def do_GET(self) -> None:
        """偽の API の経路なら JSON を、それ以外は静的なファイルを返却する。"""
        routes = {
            "/registry/mdmark": WORK / "api/registry-mdmark.json",
            "/api/repos/shuhei1101/mdmark/branches/dist": WORK / "api/github-branch-dist.json",
        }
        # 偽の npm registry・GitHub API
        if self.path in routes:
            body = routes[self.path].read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """返却したエラーを記録する。"""
        Handler.missing.append(f"{code} {self.path}")
        super().send_error(code, message, explain)

    def end_headers(self) -> None:
        """jsDelivr と同じく CORS を許可する。"""
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        """アクセスのログを出さない。"""
        return


Handler.extensions_map = {**Handler.extensions_map, ".js": "text/javascript", ".css": "text/css"}


def resolve(base: str, kind: str) -> str:
    """latest を、別名を使用せずに完全な URL の dist の基底へ解決する（mdmark_ref.py の問い合わせに当たる処理）。"""
    # A: npm registry の dist-tags.develop から完全なバージョンを求める
    if kind == "A":
        with urllib.request.urlopen(f"{base}/registry/mdmark", timeout=2) as response:
            version = json.load(response)["dist-tags"]["develop"]
        return f"{base}/npm/mdmark@{version}/dist"
    # B: 配布物ブランチの先頭 commit の SHA を GitHub API で求める
    with urllib.request.urlopen(f"{base}/api/repos/shuhei1101/mdmark/branches/dist", timeout=2) as response:
        sha = json.load(response)["commit"]["sha"]
    return f"{base}/gh/shuhei1101/mdmark@{sha}/dist"


def check_page(base: str, dist: str, kind: str) -> dict[str, object]:
    """最小の画面で mdmark を読み込み、本文・表・図を描けるかを確認する。"""
    page_html = f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="{dist}/index.css">
<script src="{MERMAID_URL}"></script></head>
<body><div id="root"></div>
<script type="module">
const library = await import("{dist}/index.js");
library.mount({{ el: document.getElementById("root"), markdown: {json.dumps(MARKDOWN)}, config: {{}} }});
window.__mounted = true;
</script></body></html>"""
    (WORK / f"page-{kind}.html").write_text(page_html, encoding="utf-8")
    errors: list[str] = []
    failed: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on(
            "response",
            lambda response: failed.append(f"{response.status} {response.url}") if response.status >= 400 else None,
        )
        page.goto(f"{base}/page-{kind}.html", wait_until="load")
        page.wait_for_function("window.__mounted === true", timeout=15000)
        # 部品の動的な読み込みと図の描画を待つ
        page.wait_for_timeout(4000)
        result = page.evaluate(
            """() => {
              const inShadow = (selector) => Array.from(document.querySelectorAll('#root *'))
                .map((el) => (el.shadowRoot ? el.shadowRoot.querySelectorAll(selector).length : 0))
                .reduce((a, b) => a + b, 0);
              return {
                heading: document.querySelector('#root h1')?.textContent ?? null,
                customElements: Array.from(new Set(Array.from(document.querySelectorAll('#root *')).map((el) => el.tagName.toLowerCase()).filter((name) => name.startsWith('mdmark-')))),
                tableCells: document.querySelectorAll('#root td').length + inShadow('td'),
                svg: document.querySelectorAll('#root svg').length + inShadow('svg'),
                version: getComputedStyle(document.documentElement).getPropertyValue('--mdmark-version').trim(),
              };
            }"""
        )
        page.screenshot(path=str(WORK / f"page-{kind}.png"), full_page=True)
        browser.close()
    return {**result, "pageErrors": errors, "failedResponses": failed}


def check_export(dist: str) -> dict[str, object]:
    """builder.py の fetch_url と assemble_export_html が、A・B の URL から配る書き出しを作れるかを確認する。"""
    import builder

    root = dist.removesuffix("/dist")
    original_repo_url = builder._CDN_REPO_URL
    original_dist_url = builder.mdmark_dist_url
    # mdmark の取得元のみを A・B の URL へ差し替える（ほかの描画のライブラリは jsDelivr の npm から取得する）
    builder._CDN_REPO_URL = root + "/{path}"
    builder.mdmark_dist_url = lambda ref, path: f"{root}/dist/{path}"  # noqa: ARG005
    try:
        fetched = {
            name: len(builder.fetch_url(f"{dist}/{name}"))
            for name in ("index.js", "index.css", *builder.MDMARK_PART_FILES)
        }
        html = builder.assemble_export_html({"items": []}, mdmark_ref="poc")
    finally:
        builder._CDN_REPO_URL = original_repo_url
        builder.mdmark_dist_url = original_dist_url
    return {"fetched": fetched, "exportBytes": len(html.encode("utf-8")), "hasMdmark": 'id="mindmap-mdmark"' in html}


def main() -> None:
    """A・B を順に解決・描画・書き出しで確認し、結果を JSON で出す。"""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(WORK)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    report: dict[str, object] = {}
    for kind in ("A", "B"):
        Handler.missing.clear()
        dist = resolve(base, kind)
        with urllib.request.urlopen(f"{dist}/index.js", timeout=2) as response:
            status = response.status
        report[kind] = {
            "resolvedDist": dist.removeprefix(base),
            "indexJsStatus": status,
            "page": check_page(base, dist, kind),
            "export": check_export(dist),
            "server4xx": list(Handler.missing),
        }
    server.shutdown()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
