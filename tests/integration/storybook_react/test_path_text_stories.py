"""部品設計『絶対パスの表示.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from playwright.sync_api import ViewportSize

    from .storybook_react_fixture_types import OpenStory

# 絶対パスの全体と、ファイル名の部分
PATH = "#storybook-root > span"
NAME = f"{PATH} > span"

# ストーリーの既定のパス
STORY_PATH = "/home/u/.local/share/aituber/workspaces/video_creation/CLAUDE.md"

# スマホの幅
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 要素の太さ
WEIGHT_JS = "(element) => getComputedStyle(element).fontWeight"


@pytest.mark.parametrize(
    ("state", "emphasized"), [pytest.param("default", False, id="default"), pytest.param("emphasized-name", True, id="emphasized")]
)
def test_name_emphasized(open_story: OpenStory, state: str, *, emphasized: bool) -> None:
    """パスの全文を出し、ファイル名は、強調を指定した場合のみ太字にする（正常系）。"""
    # 準備・実行
    page = open_story(f"shared-pathtext--{state}")
    # 検証
    assert page.locator(PATH).text_content() == STORY_PATH
    assert page.locator(NAME).text_content() == "CLAUDE.md"
    weights = [cast("object", page.locator(selector).evaluate(WEIGHT_JS)) for selector in (PATH, NAME)]
    assert (weights[0] != weights[1]) is emphasized


def test_long_text(open_story: OpenStory) -> None:
    """切れ目の無い長いフォルダの名前を、枠の中で折り返して全文を出し、横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("shared-pathtext--long-text")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    text = page.locator(PATH).text_content()
    assert text is not None
    assert text.startswith("/home/u/very-long-folder-name")
    assert text.endswith("/CLAUDE.md")
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True


def test_not_focusable(open_story: OpenStory) -> None:
    """`span` のみで構成し、フォーカスを受ける要素を持たず、折り返せる位置を `wbr` で示す（正常系）。"""
    # 準備・実行
    page = open_story("shared-pathtext--default")
    # 検証
    tags = cast("object", page.locator(PATH).evaluate("(root) => [...new Set([...root.querySelectorAll('*')].map((e) => e.localName))].sort()"))
    assert tags == ["span", "wbr"]
    assert page.locator(f"{PATH}[tabindex], {PATH} [tabindex]").count() == 0
    # 区切りの `/` ごとに 1 つ
    assert page.locator(f"{PATH} wbr").count() == STORY_PATH.count("/")
