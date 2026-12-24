"""部品設計『ライブラリの読み込み中の表示.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, expect

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-libraryloading--waiting",
    "shared-libraryloading--loading",
    "shared-libraryloading--slow",
    "shared-libraryloading--target-named",
    "shared-libraryloading--dark",
)

# 1 行分の高さ（px。テーマの `--mantine-size-control`）
ROW_HEIGHT = 32

# 表示の要素が最初に描かれた時点の文言と高さを記録する
_FIRST_SHOWN_JS = """(() => {
  new MutationObserver(() => {
    const found = document.querySelector('[data-library-loading]');
    if (found === null || window.__firstShown !== undefined) return;
    window.__firstShown = { text: found.textContent, height: found.getBoundingClientRect().height, loaders: found.querySelectorAll('.mantine-Loader-root').length };
  }).observe(document, { childList: true, subtree: true });
})();"""


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_waiting(page: Page, open_story: OpenStory) -> None:
    """読み込みを始めてから 1 秒未満は、`role="status"` の要素を空のまま配置し、1 行分の高さのみを確保する（正常系）。"""
    # 準備
    page.add_init_script(_FIRST_SHOWN_JS)
    # 実行
    open_story("shared-libraryloading--waiting")
    # 検証（1 秒後に文言が入るため、最初に描かれた時点の記録で確認する）
    assert cast("object", page.evaluate("window.__firstShown")) == {"text": "", "height": ROW_HEIGHT, "loaders": 0}
    expect(page.locator("[data-library-loading]")).to_have_role("status")


@pytest.mark.parametrize(
    ("state", "label"),
    [
        pytest.param("loading", "本文を読み込んでいます", id="loading"),
        pytest.param("slow", "本文の読み込みに時間がかかっています", id="slow"),
        pytest.param("target-named", "関連する場所を読み込んでいます", id="target_named"),
    ],
)
def test_label(open_story: OpenStory, state: str, label: str) -> None:
    """読み上げから除外した回るアイコンと文言を、1 行分の高さで並べる（正常系）。"""
    # 準備・実行
    page = open_story(f"shared-libraryloading--{state}")
    status = page.get_by_role("status")
    # 検証
    expect(status).to_have_text(label)
    expect(status.locator(".mantine-Loader-root")).to_have_attribute("aria-hidden", "true")
    box = status.bounding_box()
    assert box is not None
    assert box["height"] == ROW_HEIGHT


def test_loading_when_reduced_motion(page: Page, open_story: OpenStory) -> None:
    """動きを減らす設定では、アイコンを回さない（正常系）。"""
    # 準備
    page.emulate_media(reduced_motion="reduce")
    # 実行
    open_story("shared-libraryloading--loading")
    # 検証
    animation = cast("str", page.locator(".mantine-Loader-root").evaluate("(e) => getComputedStyle(e, '::after').animationName"))
    assert animation == "none"


def test_dark(open_story: OpenStory) -> None:
    """ダークでは、文言をダークの補足の文字の色にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-libraryloading--dark")
    status = page.get_by_role("status")
    # 検証
    assert cast("object", page.evaluate("document.documentElement.dataset.theme")) == "dark"
    expect(status).to_have_text("本文を読み込んでいます")
    expect(status).to_have_css("color", resolve_color(page, "--mantine-color-dimmed"))
