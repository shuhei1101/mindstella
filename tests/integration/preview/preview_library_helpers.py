"""描画のライブラリの読み込みが遅れる間の画面を確認する結合テストが共有する値と関数。"""

from __future__ import annotations

import time

from playwright.sync_api import Page, Route

__all__ = [
    "DIFF_URL",
    "FONT_URL",
    "LIBRARY_DRAWN_MS",
    "LIBRARY_TIMEOUT_MS",
    "LOADING_TEXT",
    "MDMARK_URL",
    "MERMAID_URL",
    "SLOW_TEXT",
    "BodyLoadingWatch",
    "HeldLibrary",
    "hold_library",
    "wait_mdmark_drawn",
    "wait_script_drawn",
    "wait_tip_kept",
    "watch_body_loading",
]

# 読み込みを止めるライブラリとフォントの URL
DIFF_URL = "https://cdn.jsdelivr.net/npm/diff@*/**"
MERMAID_URL = "https://cdn.jsdelivr.net/npm/mermaid@*/**"
MDMARK_URL = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@*/**"
FONT_URL = "https://fonts.gstatic.com/**"

# ライブラリの読み込みを再開してから描き終えるまで待つ上限ミリ秒
LIBRARY_DRAWN_MS = 20_000

# 画面がライブラリの読み込みを待つ上限ミリ秒（非機能要件『描画のライブラリの読み込みを待つ上限』）
LIBRARY_TIMEOUT_MS = 20_000

# 本文の読み込み中の表示の文言と、文言を出す・替えるまでのミリ秒
LOADING_TEXT = "本文を読み込んでいます"
SLOW_TEXT = "本文の読み込みに時間がかかっています"
LOADING_DELAY_MS = 1000
SLOW_DELAY_MS = 10_000

# 画面が読み込みを始めた時刻と、CSS の要素を追加した時刻のずれとして許可するミリ秒
STAGE_TOLERANCE_MS = 100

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


# 本文の読み込み中の表示の要素か文言が変わるたびに、文言と、mdmark の読み込みを始めてからのミリ秒を記録する
_WATCH_LOADING_JS = """(() => {
  const log = [];
  let startedAt = null;
  let shown = null;
  let text = null;
  const read = () => {
    if (startedAt === null && document.querySelector("link[href*='/mdmark@']") !== null) startedAt = performance.now();
    const found = document.querySelector('[data-body-loading]');
    if (found !== null && (found !== shown || found.textContent !== text)) {
      text = found.textContent;
      log.push({ text, elapsed: startedAt === null ? 0 : performance.now() - startedAt });
    }
    shown = found;
  };
  new MutationObserver(read).observe(document, { childList: true, subtree: true, characterData: true });
  window.__bodyLoading = { log, clear: () => { log.length = 0; } };
})();"""


def _is_expected_stage(text: str, elapsed: float) -> bool:
    """読み込みを始めてからのミリ秒に対して、出してよい文言かを返却する。"""
    # 1 秒未満: 文言を出さない
    if text == "":
        return elapsed < LOADING_DELAY_MS + STAGE_TOLERANCE_MS
    # 1 秒以上、10 秒未満: 読み込み中の文言
    if text == LOADING_TEXT:
        return LOADING_DELAY_MS - STAGE_TOLERANCE_MS <= elapsed < SLOW_DELAY_MS + STAGE_TOLERANCE_MS
    # 10 秒以上: 時間がかかっている文言
    return text == SLOW_TEXT and elapsed >= SLOW_DELAY_MS - STAGE_TOLERANCE_MS


class BodyLoadingWatch:
    """本文の読み込み中の表示の、文言の移り変わりの記録。"""

    def __init__(self, page: Page) -> None:
        """画面を開く前に、記録するスクリプトを登録する。"""
        self._page = page
        page.add_init_script(_WATCH_LOADING_JS)

    def clear(self) -> None:
        """ここまでの記録を削除する。"""
        self._page.evaluate("window.__bodyLoading.clear()")

    def texts(self) -> list[str]:
        """出した文言を、出した順に返却する（文言の無い表示は空文字）。"""
        texts: list[str] = self._page.evaluate("window.__bodyLoading.log.map((entry) => entry.text)")
        return texts

    def unexpected(self) -> list[str]:
        """経過時間に合わない文言を `{ミリ秒}: {文言}` で返却する。"""
        entries: list[tuple[str, float]] = self._page.evaluate("window.__bodyLoading.log.map((entry) => [entry.text, entry.elapsed])")
        return [f"{elapsed:.0f}: {text}" for text, elapsed in entries if not _is_expected_stage(text, elapsed)]


def watch_body_loading(page: Page) -> BodyLoadingWatch:
    """本文の読み込み中の表示の文言の記録を始める。画面を開く前に呼ぶ。"""
    return BodyLoadingWatch(page)


def wait_script_drawn(page: Page, global_name: str) -> None:
    """script 要素で読み込むライブラリが `window` の `global_name` に配置され、続く 2 フレームを描くまで待つ。"""
    page.wait_for_function("(name) => window[name] !== undefined", arg=global_name, timeout=LIBRARY_DRAWN_MS)
    page.evaluate("() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))")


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
