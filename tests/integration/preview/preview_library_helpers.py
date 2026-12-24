"""描画のライブラリの読み込みが遅れる間の画面を確認する結合テストが共有する値と関数。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, cast

from playwright.sync_api import Locator, Page, Route, expect

if TYPE_CHECKING:
    from collections.abc import Callable

__all__ = [
    "DIFF_URL",
    "FONT_URL",
    "LIBRARY_DRAWN_MS",
    "LIBRARY_TIMEOUT_MS",
    "LOADING_TEXT",
    "MDMARK_URL",
    "MERMAID_URL",
    "SLOW_TEXT",
    "HeldLibrary",
    "LoadingWatch",
    "assert_board_loading",
    "assert_board_unavailable",
    "hold_library",
    "loading_text",
    "slow_text",
    "wait_mdmark_drawn",
    "wait_script_drawn",
    "wait_tip_kept",
    "watch_loading",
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


def loading_text(target: str) -> str:
    """`target` の読み込み中の表示の、1 秒以上の文言を返却する。"""
    return f"{target}を読み込んでいます"


def slow_text(target: str) -> str:
    """`target` の読み込み中の表示の、10 秒以上の文言を返却する。"""
    return f"{target}の読み込みに時間がかかっています"


# 本文の読み込み中の表示の文言と、文言を出す・替えるまでのミリ秒
BODY_TARGET = "本文"
LOADING_TEXT = loading_text(BODY_TARGET)
SLOW_TEXT = slow_text(BODY_TARGET)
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


# 読み込み中の表示の要素（複数ある場合は全て）か文言が変わるたびに、文言と、mdmark の読み込みを始めてからのミリ秒を記録する
_WATCH_LOADING_JS = """(() => {
  const log = [];
  let startedAt = null;
  let shown = new Map();
  // 画面が読み込みを始めた時刻は、CSS の要素を追加した時点で記録する（要素の変化の通知は、画面の処理が終わるまで遅れる）
  const appendChild = Node.prototype.appendChild;
  Node.prototype.appendChild = function (child) {
    if (startedAt === null && child instanceof HTMLLinkElement && child.href.includes('/mdmark@')) startedAt = performance.now();
    return appendChild.call(this, child);
  };
  const read = () => {
    const found = new Map([...document.querySelectorAll('[data-library-loading]')].map((element) => [element, element.textContent]));
    for (const [element, text] of found) {
      if (shown.get(element) !== text) log.push({ text, elapsed: startedAt === null ? 0 : performance.now() - startedAt });
    }
    shown = found;
  };
  new MutationObserver(read).observe(document, { childList: true, subtree: true, characterData: true });
  window.__libraryLoading = { log, clear: () => { log.length = 0; } };
})();"""


def _is_expected_stage(text: str, elapsed: float, targets: tuple[str, ...]) -> bool:
    """読み込みを始めてからのミリ秒に対して、出してよい文言かを返却する。"""
    # 1 秒未満: 文言を出さない
    if text == "":
        return elapsed < LOADING_DELAY_MS + STAGE_TOLERANCE_MS
    # 1 秒以上、10 秒未満: 読み込み中の文言
    if text in {loading_text(target) for target in targets}:
        return LOADING_DELAY_MS - STAGE_TOLERANCE_MS <= elapsed < SLOW_DELAY_MS + STAGE_TOLERANCE_MS
    # 10 秒以上: 時間がかかっている文言
    return text in {slow_text(target) for target in targets} and elapsed >= SLOW_DELAY_MS - STAGE_TOLERANCE_MS


class LoadingWatch:
    """読み込み中の表示の、文言の移り変わりの記録。"""

    def __init__(self, page: Page, targets: tuple[str, ...]) -> None:
        """画面を開く前に、記録するスクリプトを登録する。`targets` は文言に入る対象の名前。"""
        self._page = page
        self._targets = targets
        page.add_init_script(_WATCH_LOADING_JS)

    def clear(self) -> None:
        """ここまでの記録を削除する。"""
        self._page.evaluate("window.__libraryLoading.clear()")

    def texts(self) -> list[str]:
        """出した文言を、出した順に返却する（文言の無い表示は空文字）。"""
        texts = cast("list[str]", self._page.evaluate("window.__libraryLoading.log.map((entry) => entry.text)"))
        return texts

    def unexpected(self) -> list[str]:
        """経過時間に合わない文言を `{ミリ秒}: {文言}` で返却する。"""
        entries = cast("list[tuple[str, float]]", self._page.evaluate("window.__libraryLoading.log.map((entry) => [entry.text, entry.elapsed])"))
        return [f"{elapsed:.0f}: {text}" for text, elapsed in entries if not _is_expected_stage(text, elapsed, self._targets)]


def watch_loading(page: Page, *targets: str) -> LoadingWatch:
    """`targets`（省略時は本文）の読み込み中の表示の文言の記録を始める。画面を開く前に呼ぶ。"""
    return LoadingWatch(page, targets or (BODY_TARGET,))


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


# ボードの読み込み中の表示の対象の名前と、読み込めない旨の文言
BOARD_TARGET = "ボード"
BOARD_UNAVAILABLE_TEXT = "mdmark を読み込めないため、ボードを表示できません。ネットワークにつながっているか確認して、再読み込みしてください。"

# ボードを開いてから、読み込み中の文言が時間がかかっている文言に替わるまで進めるミリ秒
BOARD_SLOW_FORWARD_MS = 9000


def assert_board_loading(page: Page, open_board: Callable[[], object], card: Locator) -> None:
    """mdmark を読み込む間は、経過時間に応じた読み込み中の表示を出し、読み込みを終えるとボードに替えることを確認する。"""
    # 準備
    held = hold_library(page, MDMARK_URL)
    watch = watch_loading(page, BOARD_TARGET)
    page.clock.install()
    open_board()
    held.wait_requested()
    status = page.locator("main").get_by_role("status")
    # 検証（1 秒以上）
    expect(status.filter(has_text=loading_text(BOARD_TARGET))).to_be_visible()
    expect(page.get_by_text(BOARD_UNAVAILABLE_TEXT)).to_have_count(0)
    # 実行
    page.clock.fast_forward(BOARD_SLOW_FORWARD_MS)
    # 検証（10 秒以上。1 秒未満で文言が無いことは、記録した経過時間で確認する）
    expect(status.filter(has_text=slow_text(BOARD_TARGET))).to_be_visible()
    assert watch.texts()[-2:] == [loading_text(BOARD_TARGET), slow_text(BOARD_TARGET)]
    assert watch.unexpected() == []
    # 実行
    held.release()
    # 検証
    expect(card).to_be_visible(timeout=LIBRARY_DRAWN_MS)
    expect(page.locator("[data-library-loading]")).to_have_count(0)


def assert_board_unavailable(page: Page, open_board: Callable[[], object], card: Locator) -> None:
    """mdmark が待ちの上限を超えると、読み込み中の表示を読み込めない旨に替え、後から届いても変えないことを確認する。"""
    # 準備
    held = hold_library(page, MDMARK_URL)
    page.clock.install()
    open_board()
    held.wait_requested()
    expect(page.get_by_text(loading_text(BOARD_TARGET))).to_be_visible()
    # 実行
    page.clock.fast_forward(LIBRARY_TIMEOUT_MS)
    # 検証
    expect(page.get_by_text(BOARD_UNAVAILABLE_TEXT)).to_be_visible()
    expect(page.locator("[data-library-loading]")).to_have_count(0)
    # 実行（上限を超えた後に届く）
    held.release()
    wait_mdmark_drawn(page)
    # 検証
    expect(page.get_by_text(BOARD_UNAVAILABLE_TEXT)).to_be_visible()
    expect(card).to_have_count(0)
