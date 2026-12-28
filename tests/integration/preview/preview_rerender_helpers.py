"""開いている本文の再描画と、本文が指すファイルの再確認の結合テストが共有する、本文と、開く・記録する・確認する関数。"""

from __future__ import annotations

import base64
import time
from typing import TYPE_CHECKING, cast
from urllib.parse import unquote, urljoin, urlsplit

from playwright.sync_api import APIResponse, Locator, Page, Request, Route, expect
from preview_spa_helpers import SPA_RENDER_TIMEOUT_MS, open_spa

from record_write_helpers import server_of, write_items
from workspace_fixtures import KIND_FILES, write_yaml

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from workspace_fixtures import CallTool

__all__ = [
    "BODY_REGION",
    "FILE_BODY",
    "MEDIA_BODY",
    "MEDIA_HTML",
    "REFERENCE_TEXT",
    "SETTLE_MS",
    "VOICE_MP3",
    "HeadGate",
    "RequestLog",
    "assert_kept",
    "assert_tip",
    "file_version",
    "file_video",
    "keep_mark",
    "min_scroll_top",
    "open_drawn",
    "put_file",
    "rename_item",
    "respond_network_error",
    "respond_not_found",
    "respond_server_error",
    "rewritten_body",
    "seek_videos",
    "video_positions",
    "watch_scroll_top",
    "write_kind",
]

# 0.2 秒の MP3 の音声
VOICE_MP3 = base64.b64decode(
    "//sQxAAABHQTVVSQgDCmCa83GiACAAGtOUAAAVk6PVBQCAYJAfB8HwfKAgCAYRB8H9QIOxOH+INwBJP2wGA4HA4AAAAA"
    "ACiJKpkUZAjpAkgWo/eFAfATG/AilC+oGhL8JA0qCgAYMAD/+xLEAoPFWB0gHeAAKJsD40GvaEzMCQC8QASGAOB4Z+72"
    "pmMDlmHEESYMAH5gQgYGBSBMYF4DxZq0lYeYIIZk+cS0YX4opqvUomp+KKYYQMxz3pn0pmjxm45iQriU4Ju+qjDQ4w4d"
    "MdP/+xDEA4PFBB8YDfsiQK2EYoG/bEiDPoMwrxvjUM4cNOsbQwngbTXMAgZuqHV+awbJpaHP1/QkQYmImbHBu8aYlw7R"
    "wV9cG/wO4YmoT5wjIZ4jGZn5mTwYsLMHjFPgH/q+ijChEw8cMf/7EsQDA8UAHxgN+yJAqwQigb9sSKOzPYYwphyTTb5r"
    "NLgb8wlwcDSRAQRvJnb4a4TNZ4N/r+hH8xQOM5NTeoQxNRxzhW4hOCMckxOgmjhWUztHMwPjL30xUXXRL6gOfs+6MLED"
    "DB8xk//7EMQDg8UAHxgN+yJApwQiga9sSMM4iTCfHSNKTrQ0hRyDCMB1M1QDCnCgd3JsAs2nQ5+n6EkDLjTdMD+/zE6G"
    "wOH/YI4ShtDE/CVOGYjOkgy9BMsfjEhhdcozBP93qjDCzDljIMzV//sSxAQDxNAfGg17IkCPg+OBr2hN9jCAGfM+HSMz"
    "xBlTBxBmMJEMCNok56gNMzWeM/p+xm4OCGXHnAdGFmHSajDzZp8h1mFoCQcVeZc+Y40Y2CAQcOVyNTCijDGTHtDTezB5"
    "GmM67Voz//sQxAiDxKQfGg17ImCQA+OBr2hNlRnDBoBrAKgcKboxzTgqVm06a/U0AHBzMDDgtzC2DcNS1zQ1DA3jC5BF"
    "OIsMoeMadMVCAgR/6gYqMAHMCSMMrM3qMF4XUzC75TL0FtMFEFwKIjT/+xLEDQPEmB8cDXsiYJaEJIK6AAURrAnC0EPN"
    "7aM/qgNCeAgfMHBQMYDSPvPJPXVzMux/MVwbMBwpMJQdMIQjQnv3b0AVAAAqFYsFo1EgAAAAAAFmAOg1HKwqY4Bc3AHA"
    "QAIsRbCMQEr/+xDEEYAIjG1buSYAEAAANIOAAARjMjoBMCYgtfMyO4UHjktGRKmZlGcHgliWytW24OOVBoSqTEFNRTMu"
    "MTAwqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqg=="
)

# 動画と音声を埋め込んだ資料の本文と、HTML の資料の本文
MEDIA_BODY = "## 記録の動画\n\n![動画](../files/clip.mp4)\n\n![音声](../files/voice.mp3)\n"
MEDIA_HTML = "<h1>画面のモック</h1>\n<p>モックの段落</p>\n"

# 動画 1 つを埋め込んだ資料の本文
FILE_BODY = "![動画](../files/a.mp4)\n"

# 記録にある項目の ID と、後から追加する項目・スレッド・用語を含む文
REFERENCE_TEXT = "D-1 と D-2 と TH-2 を確認し、下書き箱に入れる。"

# 本文のスクロール領域
BODY_REGION = '[role=region][aria-label="詳細の本文"]'

# 通知と確認の応答を受けた後に、続く要求や再描画が無いことを確認する間のミリ秒
SETTLE_MS = 500

# ツールチップの値と、ファイルの要求を待つ上限秒と、確認する間隔ミリ秒（ツールチップが閉じるまでの時間を超える値）
WAIT_LIMIT_SEC = 10
POLL_MS = 400

# 画面が再確認の応答を打ち切るまでの秒数（非機能要件『描いた後のファイルの再確認を待つ上限』）
RECHECK_TIMEOUT_SEC = 60.0

# 描いた要素（HTML の本文の枠は、枠の中の文書を含む）が描き終わったか
_READY_JS = """selector => {
  const element = document.querySelector(selector);
  if (element === null) return false;
  if (!(element instanceof HTMLIFrameElement)) return element.childElementCount > 0;
  return element.contentDocument?.readyState === "complete" && element.contentDocument.body.childElementCount > 0;
}"""

# 描いた要素（HTML の本文の枠は、枠の中の文書を含む）にマーカーの属性を付ける
_MARK_JS = """element => {
  element.dataset.kept = "yes";
  if (element instanceof HTMLIFrameElement) element.contentDocument.documentElement.dataset.kept = "yes";
}"""

# マーカーの属性を持つ要素（HTML の本文の枠は、枠の中の文書を含む）が残っているか
_KEPT_JS = """selector => {
  const element = document.querySelector(selector);
  if (element?.dataset.kept !== "yes") return false;
  return !(element instanceof HTMLIFrameElement) || element.contentDocument.documentElement.dataset.kept === "yes";
}"""

# 要素の中の全ての動画を、バージョンの付いた URL で読み込み終えたか
_VIDEOS_READY_JS = """selector => [...document.querySelectorAll(`${selector} video`)]
  .every(video => video.getAttribute("src")?.includes("?v=") === true && video.readyState >= 1)"""

# 要素の中の全ての動画の再生位置を進め、移り終えるまで待つ
_SEEK_JS = """([selector, position]) => Promise.all([...document.querySelectorAll(`${selector} video`)].map(video => new Promise(resolve => {
  video.addEventListener("seeked", resolve, { once: true });
  video.currentTime = position;
})))"""

# 要素の中の全ての動画の再生位置を返却する
_POSITIONS_JS = "selector => [...document.querySelectorAll(`${selector} video`)].map(video => video.currentTime)"

# 本文のスクロール領域の位置の最小値を、画面を描くたびに記録する
_WATCH_SCROLL_JS = """selector => {
  window.__minScrollTop = document.querySelector(selector).scrollTop;
  const read = () => {
    window.__minScrollTop = Math.min(window.__minScrollTop, document.querySelector(selector)?.scrollTop ?? 0);
    requestAnimationFrame(read);
  };
  requestAnimationFrame(read);
}"""


def rewritten_body(first: str) -> str:
    """先頭の段落 first と、表（3 行）と、本文の区画の高さの 3 倍以上の段落を持つ資料の本文を返却する。"""
    table = "| 名前 | 件数 |\n| --- | --- |\n| い | 3 |\n| あ | 1 |\n| う | 2 |"
    paragraphs = "\n\n".join(f"{number} 番目の段落" for number in range(1, 121))
    return f"{first}\n\n{table}\n\n{paragraphs}\n"


def put_file(root: Path, name: str, content: bytes) -> None:
    """ワークスペースのファイルのフォルダに、中身が content のファイル name を配置する（あれば上書きする）。"""
    files = root / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / name).write_bytes(content)


def write_kind(call_tool: CallTool, root: Path, *items: dict[str, object]) -> None:
    """items の種類の YAML を、項目を引き渡した並びに書き換え、変更の検知が記録し終えるまで待つ（`next_id` を使用せずに ID を指定する）。"""
    name = KIND_FILES[str(items[0]["id"])[0]]

    def _change(records: Path) -> None:
        temporary = records / f".{name}.tmp"
        write_yaml(temporary, {"items": list(items)})
        temporary.replace(records / name)

    server_of(call_tool).write_as_ai(root, _change)


def rename_item(page: Page, call_tool: CallTool, root: Path, item_id: str, title: str) -> None:
    """項目のタイトルを書き換え、画面が記録を再読み込みするまで待つ。"""
    with page.expect_response("**/api/records"):
        write_items(call_tool, str(root), update={item_id: {"title": title}})


def open_drawn(page: Page, url: str, search: str, selector: str) -> Locator:
    """search の画面を開き、スレッドの読み込みと selector の要素の描画を待って、要素を返却する。

    入力欄にフォーカスがある間は再読み込みが保留されるため、フォーカスを外す。
    """
    with page.expect_response("**/api/threads"):
        open_spa(page, url, search)
    page.wait_for_function(_READY_JS, arg=selector, timeout=SPA_RENDER_TIMEOUT_MS)
    page.evaluate("document.activeElement?.blur()")
    return page.locator(selector).first


def keep_mark(element: Locator) -> None:
    """描いた要素に、再描画で無くなるマーカーの属性を付ける。"""
    element.evaluate(_MARK_JS)


def assert_kept(page: Page, selector: str) -> None:
    """selector の要素が、マーカーの属性を持ったまま残っていることを確認する。"""
    assert cast("object", page.evaluate(_KEPT_JS, selector)) is True


def seek_videos(page: Page, selector: str, position: float) -> None:
    """selector の要素の中の全ての動画を読み込み終えるのを待ち、再生位置を position 秒へ進める（動画が無ければ何もしない）。"""
    page.wait_for_function(_VIDEOS_READY_JS, arg=selector, timeout=SPA_RENDER_TIMEOUT_MS)
    page.evaluate(_SEEK_JS, [selector, position])
    # 進めた位置の分の読み込みを終わらせる
    page.wait_for_timeout(SETTLE_MS)


def video_positions(page: Page, selector: str) -> list[float]:
    """selector の要素の中の全ての動画の再生位置（秒）を返却する。"""
    positions = cast("list[float]", page.evaluate(_POSITIONS_JS, selector))
    return positions


def file_video(page: Page, name: str) -> Locator:
    """詳細パネルの本文の、ファイル name を指す動画を返却する。"""
    return page.get_by_role("complementary", name="詳細").locator(f'[data-body-view] video[src*="/files/{name}"]')


def file_version(page: Page, video: Locator) -> tuple[str, str | None]:
    """動画の `src` の `?v=` の値と、配信が返却する今の `ETag` を返却する。"""
    source = video.get_attribute("src")
    assert source is not None
    path, _, version = source.partition("?v=")
    parts = urlsplit(page.url)
    response = page.request.head(urljoin(f"{parts.scheme}://{parts.netloc}", path))
    return unquote(version), response.headers.get("etag")


def assert_tip(page: Page, link: Locator, text: str) -> None:
    """link に乗せたツールチップに text が出ることを確認する（書き換えが届く前の値が出る間は、乗せ直す）。"""
    tip = page.locator("#term-tip")
    deadline = time.monotonic() + WAIT_LIMIT_SEC
    while True:
        link.hover()
        expect(tip).to_be_visible()
        shown = tip.inner_text()
        if text in shown:
            return
        assert time.monotonic() < deadline, f"ツールチップに「{text}」が出ない: {shown}"
        page.mouse.move(0, 0)
        page.wait_for_timeout(POLL_MS)


def watch_scroll_top(page: Page) -> None:
    """本文のスクロール領域の位置の最小値を記録し始める。"""
    page.evaluate(_WATCH_SCROLL_JS, BODY_REGION)


def min_scroll_top(page: Page) -> float:
    """記録し始めてからの、本文のスクロール領域の位置の最小値を返却する。"""
    top = cast("float", page.evaluate("window.__minScrollTop"))
    return top


class RequestLog:
    """画面が `files/` のファイルへ送信した要求の記録。"""

    def __init__(self, page: Page) -> None:
        """要求を記録し始める。"""
        self._requests: list[tuple[str, str]] = []
        page.on("request", self._record)

    def _record(self, request: Request) -> None:
        """メソッドとパスを記録する。"""
        self._requests.append((request.method, urlsplit(request.url).path))

    def gets(self, *names: str) -> int:
        """names のファイルへの `GET` の数を返却する。"""
        return sum(method == "GET" and path.endswith(tuple(f"/files/{name}" for name in names)) for method, path in self._requests)


def respond_not_found(route: Route) -> None:
    """404 を返却する。"""
    route.fulfill(status=404)


def respond_server_error(route: Route) -> None:
    """500 を返却する。"""
    route.fulfill(status=500)


def respond_network_error(route: Route) -> None:
    """通信を失敗させる。"""
    route.abort()


class HeadGate:
    """`files/a.mp4` への `HEAD` の応答の差し替え。respond が無ければ、届いた時点の配信の応答を取得し、`release` まで保留する。"""

    def __init__(self, page: Page, respond: Callable[[Route], None] | None = None) -> None:
        """差し替えを始める。"""
        self.count = 0
        self._page = page
        self._respond = respond
        self._held: list[tuple[Route, APIResponse]] = []
        self._held_from = 0.0
        self._released = False
        page.route("**/files/a.mp4*", self._handle)

    def _handle(self, route: Route) -> None:
        """`HEAD` のみを数えて差し替え、ほかの要求は通す。"""
        if route.request.method != "HEAD":
            route.fallback()
            return
        # 応答の差し替えがある: 決めた応答を返却する
        if self._respond is not None:
            self._respond(route)
        # 解除した後: 配信の応答を返却する
        elif self._released:
            route.fallback()
        # 解除する前: 今の応答を取得して保留する（要求を保留すると、解除した後の `ETag` が返る）
        else:
            self._held_from = time.monotonic()
            self._held.append((route, route.fetch()))
        self.count += 1

    def wait_requested(self) -> None:
        """`HEAD` が届くまで待つ。"""
        deadline = time.monotonic() + WAIT_LIMIT_SEC
        while self.count == 0:
            assert time.monotonic() < deadline, "HEAD が届かない"
            self._page.wait_for_timeout(50)

    def release(self) -> None:
        """保留した応答を返却し、後から届く `HEAD` は保留しない。"""
        elapsed = time.monotonic() - self._held_from
        assert elapsed < RECHECK_TIMEOUT_SEC, f"画面が再確認を打ち切る時間を超えて保留した: {elapsed:.1f} 秒"
        self._released = True
        for route, response in self._held:
            route.fulfill(response=response)
        self._held.clear()
