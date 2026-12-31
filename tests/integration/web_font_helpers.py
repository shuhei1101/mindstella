"""画面が読み込む Web フォントの要求を、配信元（Google Fonts）へ通信せずに返却する、結合テストの共通の関数。

全てのテストは空の CSS を返却し、端末の代わりの書体で描く。
書体の適用を確認するテストのみ、`WebFonts` で固定の CSS と書体のファイルを返却する。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page, Route

# 書体の CSS と、書体のファイルの配信元
FONT_CSS_PATTERN = "https://fonts.googleapis.com/**"
FONT_FILES_PATTERN = "https://fonts.gstatic.com/**"

# 差し替えから漏れた要求を配信元へ届かせない Chromium の引数
BLOCK_WEB_FONTS = "--host-resolver-rules=MAP fonts.googleapis.com ~NOTFOUND, MAP fonts.gstatic.com ~NOTFOUND"

# 画面が使用する書体の名前（本文と等幅）
TEXT_FONT = "IBM Plex Sans JP"
FONT_FAMILIES = (TEXT_FONT, "JetBrains Mono")

# 固定の書体のファイル（作り方は fonts/build_wide_font.py）
FONT_FILE = Path(__file__).with_name("fonts") / "wide.woff"

# 書体ごとに 1 つのファイルを指す固定の CSS
FONT_CSS = "\n".join(
    f"@font-face {{ font-family: '{family}'; font-weight: 100 900; font-display: swap;"
    f" src: url(https://fonts.gstatic.com/{number}.woff) format('woff'); }}"
    for number, family in enumerate(FONT_FAMILIES)
)

# 要求が届くまで待つ上限秒と、確認する間隔ミリ秒
REQUEST_TIMEOUT_S = 10
REQUEST_POLL_MS = 50

# 本文の書体が適用されているか。`document.fonts.check` は、書体の定義が無い間も真を返却するため、定義の状態も確認する
TEXT_FONT_APPLIED_JS = """(family) =>
  [...document.fonts].some((face) => face.family.replaceAll(/["']/g, '') === family && face.status === 'loaded')
  && document.fonts.check(`16px "${family}"`)"""

# 応答を保留する対象（書体の CSS か、書体のファイル）
type FontPart = Literal["css", "file"]


def drop_web_fonts(context: BrowserContext) -> None:
    """書体の CSS の要求に空の CSS を返却し、端末の代わりの書体で描かせる。"""
    context.route(FONT_CSS_PATTERN, lambda route: route.fulfill(content_type="text/css", body=""))


class WebFonts:
    """固定の CSS と書体のファイルを返却する、書体の配信元の代わり。"""

    def __init__(self, page: Page) -> None:
        """画面を開く前に呼び、書体の要求へ応答し始める。"""
        self._page = page
        self._held_part: FontPart | None = None
        self._held: list[Route] = []
        page.route(FONT_CSS_PATTERN, lambda route: self._handle("css", route))
        page.route(FONT_FILES_PATTERN, lambda route: self._handle("file", route))

    def _handle(self, part: FontPart, route: Route) -> None:
        """保留の対象の要求は留め、ほかの要求には応答する。"""
        if part == self._held_part:
            self._held.append(route)
            return
        _fulfill(part, route)

    def hold(self, part: FontPart) -> None:
        """`part` の応答を、`release` まで保留する。"""
        self._held_part = part

    def wait_requested(self) -> None:
        """保留の対象の要求が届くまで待つ。"""
        deadline = time.monotonic() + REQUEST_TIMEOUT_S
        while not self._held:
            assert time.monotonic() < deadline, f"書体の要求が {REQUEST_TIMEOUT_S} 秒以内に届かない（{self._held_part}）"
            self._page.wait_for_timeout(REQUEST_POLL_MS)

    def release(self) -> None:
        """保留した応答を返却し、本文の書体が適用されるまで待つ。"""
        part, self._held_part = self._held_part, None
        assert part is not None, "応答を保留していない"
        for route in self._held:
            _fulfill(part, route)
        self._held.clear()
        self._page.wait_for_function(TEXT_FONT_APPLIED_JS, arg=TEXT_FONT)


def _fulfill(part: FontPart, route: Route) -> None:
    """固定の CSS か書体のファイルで応答する。"""
    if part == "css":
        route.fulfill(content_type="text/css", body=FONT_CSS)
        return
    route.fulfill(content_type="font/woff", body=FONT_FILE.read_bytes(), headers={"Access-Control-Allow-Origin": "*"})
