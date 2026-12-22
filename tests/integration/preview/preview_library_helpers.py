"""描画のライブラリの読み込みが遅れる間の画面を確認する結合テストが共有する値と関数。"""

from __future__ import annotations

import time

from playwright.sync_api import Page, Route

__all__ = ["DIFF_URL", "FONT_URL", "LIBRARY_DRAWN_MS", "MDMARK_URL", "MERMAID_URL", "HeldLibrary", "hold_library", "wait_mdmark_drawn", "wait_tip_kept"]

# 読み込みを止めるライブラリとフォントの URL
DIFF_URL = "https://cdn.jsdelivr.net/npm/diff@*/**"
MERMAID_URL = "https://cdn.jsdelivr.net/npm/mermaid@*/**"
MDMARK_URL = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@*/**"
FONT_URL = "https://fonts.gstatic.com/**"

# ライブラリの読み込みを再開してから描き終えるまで待つ上限ミリ秒
LIBRARY_DRAWN_MS = 20_000

# ライブラリの要求が届くまで待つ上限秒と、確認する間隔ミリ秒
REQUEST_TIMEOUT_S = 15
REQUEST_POLL_MS = 50

# ツールチップが閉じ始めてから消えるまで（画面の `TIP_HIDE_DELAY_MS` の 150 ミリ秒）を超える待ち時間ミリ秒
TIP_HIDDEN_MS = 400


class HeldLibrary:
    """読み込みを止めたライブラリ。`release` で再開する。"""

    def __init__(self, page: Page, url: str) -> None:
        """`url` に該当する要求を留め始める。"""
        self._page = page
        self._url = url
        self._routes: list[Route] = []
        self._released = False
        page.route(url, self._handle)

    def _handle(self, route: Route) -> None:
        """再開するまで要求を留める。再開した後は、先に登録した差し替え（mdmark の配布物など）へ渡す。"""
        if self._released:
            route.fallback()
            return
        self._routes.append(route)

    def wait_requested(self) -> None:
        """画面がライブラリを要求するまで待つ。"""
        deadline = time.monotonic() + REQUEST_TIMEOUT_S
        while not self._routes:
            assert time.monotonic() < deadline, f"{self._url} の要求が届かない"
            self._page.wait_for_timeout(REQUEST_POLL_MS)

    def release(self) -> None:
        """留めた要求を通し、後から届く要求も留めない。"""
        self._released = True
        for route in self._routes:
            route.fallback()
        self._routes.clear()


def hold_library(page: Page, url: str) -> HeldLibrary:
    """`url` に該当するライブラリの読み込みを止める。画面を開く前に呼ぶ。"""
    return HeldLibrary(page, url)


def wait_mdmark_drawn(page: Page) -> None:
    """画面が mdmark を読み込み終え、その結果で描き終えるまで待つ。"""
    # 画面と同じ URL の import() は、画面が始めた読み込みが終わった後に成立する。続く 2 フレームで描画の完了を待つ
    page.wait_for_selector("link[href*='/mdmark@']", state="attached")
    page.evaluate(
        """async () => {
          const css = document.querySelector("link[href*='/mdmark@']").href;
          await import(css.replace(/index\\.css$/, 'index.js'));
          await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        }"""
    )


def wait_tip_kept(page: Page) -> None:
    """閉じ始めたツールチップが消える時間を過ぎるまで待つ。開いたままであることを確認する前に呼ぶ。"""
    page.wait_for_timeout(TIP_HIDDEN_MS)
