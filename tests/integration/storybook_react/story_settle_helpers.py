"""ストーリーの表示が落ち着くまで待つ共通の関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from playwright.sync_api import Page

# ストーリーのページの読み込みと描画を待つ上限ミリ秒。負荷が高い間（1 コアあたりの負荷 5.5）に実測した最も長い描画 12.1 秒の 10 倍を切り上げた値
STORY_TIMEOUT_MS = 130_000

# 書体を読み込み終えて、その後の描画まで終えるのを待つ（書体の読み込みの途中は、文字の幅と要素の位置が後から変わる）
WAIT_SETTLED_SCRIPT = """async () => {
  do {
    await document.fonts.ready;
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  } while (document.fonts.status !== 'loaded');
}"""


def wait_story_settled(page: Page) -> None:
    """書体の読み込みと、その後の描画を終えるのを待つ。"""
    page.evaluate(WAIT_SETTLED_SCRIPT)
