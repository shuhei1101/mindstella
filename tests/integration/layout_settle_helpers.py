"""画面の配置の変化が止まるまで待つ、プレビューと部品の結合テストが共有する関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page

# 配置の変化が止まるまで待つ上限ミリ秒と、確認する間隔ミリ秒
LAYOUT_TIMEOUT_MS = 10_000
LAYOUT_POLL_MS = 100

# 書体を読み込み終え、終わりのあるアニメーションが無く、全ての要素の位置と大きさが 3 回続けて同じになったら真を返却する
_LAYOUT_SETTLED_JS = """() => {
  const moving = document.getAnimations().some((animation) =>
    animation.playState === 'running' && animation.timeline instanceof DocumentTimeline
    && animation.effect?.getComputedTiming().iterations !== Infinity);
  const layout = JSON.stringify([innerWidth, ...[...document.body.querySelectorAll('*')].map(
    (element) => [element.offsetLeft, element.offsetTop, element.offsetWidth, element.offsetHeight])]);
  const previous = window.__layoutSettle;
  const isSame = !moving && document.fonts.status === 'loaded' && previous?.layout === layout;
  window.__layoutSettle = { layout, count: isSame ? previous.count + 1 : 0 };
  return window.__layoutSettle.count >= 2;
}"""


def wait_layout_settled(page: Page) -> None:
    """画面の幅を変えた後・開いた後の、配置の変化が止まるまで待つ。"""
    page.evaluate("() => { delete window.__layoutSettle; }")
    page.wait_for_function(_LAYOUT_SETTLED_JS, polling=LAYOUT_POLL_MS, timeout=LAYOUT_TIMEOUT_MS)
