"""HTML の本文の枠を描く部品のストーリーの結合テストが共有する、枠の中を読み込む関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, cast

from json_values import as_dict, as_float

if TYPE_CHECKING:
    from playwright.sync_api import Frame, Page

__all__ = [
    "EXTERNAL_PAGE_TITLE",
    "FRAME_SELECTOR",
    "FRAME_SETTLE_MS",
    "FrameFit",
    "frame_fit",
    "frame_of",
    "serve_external_pages",
    "wait_frame_rendered",
]

# 部品が描く枠
FRAME_SELECTOR = "iframe.html-frame"

# 枠の描き終わり・高さ合わせが済むまで待つミリ秒
FRAME_SETTLE_MS = 400

# 枠を描き終えるまで待つ上限ミリ秒
FRAME_RENDER_TIMEOUT_MS = 15_000

# 枠の高さが伸び続けないかを確認するために、配置する間隔のミリ秒
FRAME_LATER_MS = 1_500

# 外部のページへのリンクの先として返却するページのタイトル
EXTERNAL_PAGE_TITLE = "外のページ"

# 外部のページへの要求を、テストが返却するページで受ける条件
EXTERNAL_PAGE_PATTERN = "https://example.com/**"

# 枠の高さと、枠の中の最後の要素の下端（px）を返却する
FRAME_METRICS_SCRIPT = """(selector) => {
    const frame = document.querySelector(selector);
    const bottoms = [...frame.contentDocument.body.querySelectorAll('*')].map(
        (element) => element.getBoundingClientRect().bottom
    );
    return { height: frame.clientHeight, bottom: Math.max(...bottoms) };
}"""


class FrameFit(TypedDict):
    """枠の高さと中身の下端（px）、時間を配置した後の枠の高さ。"""

    height: float
    bottom: float
    later_height: float


def serve_external_pages(page: Page) -> None:
    """`https://example.com/` への要求を、外へ通信せず、タイトルだけを持つページで回答するようにする（新規のタブにも有効になる）。"""
    page.context.route(
        EXTERNAL_PAGE_PATTERN,
        lambda route: route.fulfill(
            status=200,
            content_type="text/html; charset=utf-8",
            body=f"<!doctype html><title>{EXTERNAL_PAGE_TITLE}</title>",
        ),
    )


def wait_frame_rendered(page: Page, selector: str = FRAME_SELECTOR) -> None:
    """枠が描き終わり（`data-rendered`）、高さ合わせが済むまで待つ。"""
    page.wait_for_selector(f"{selector}[data-rendered]", state="attached", timeout=FRAME_RENDER_TIMEOUT_MS)
    page.wait_for_timeout(FRAME_SETTLE_MS)


def frame_of(page: Page, selector: str = FRAME_SELECTOR) -> Frame:
    """枠（iframe）の中の文書の Frame を返却する。"""
    handle = page.locator(selector).first.element_handle()
    frame = handle.content_frame()
    assert frame is not None, f"{selector} の中の文書がありません"
    return frame


def frame_fit(page: Page, selector: str = FRAME_SELECTOR) -> FrameFit:
    """枠の高さと枠の中の最後の要素の下端を測り、時間を配置して枠の高さを測り直して返却する。"""
    metrics = as_dict(cast("object", page.evaluate(FRAME_METRICS_SCRIPT, selector)))
    page.wait_for_timeout(FRAME_LATER_MS)
    later = as_dict(cast("object", page.evaluate(FRAME_METRICS_SCRIPT, selector)))
    return {
        "height": as_float(metrics["height"]),
        "bottom": as_float(metrics["bottom"]),
        "later_height": as_float(later["height"]),
    }
