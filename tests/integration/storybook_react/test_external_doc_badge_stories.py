"""部品設計『外部の資料の札.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, expect

from json_values import as_dict, as_float, as_str

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-externaldocbadge--default",
    "shared-externaldocbadge--large",
    "shared-externaldocbadge--long-text",
    "shared-externaldocbadge--wrapped",
    "shared-externaldocbadge--beside-other-badges",
)

# 長い配信元 / ブランチと、長いパスの値
LONG_SOURCE = "aituber-characters-and-scripts / feature/script-writing-rules-for-long-stream"
LONG_PATH = "content/scripts/2026/12/opening-greeting-and-comment-pickup.mark.md"

# 要素の幅・高さ・はみ出し・文字の大きさ・枠の太さを返却する
_BOX_JS = """(element) => {
  const rect = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  return {
    width: rect.width,
    height: rect.height,
    overflowing: element.scrollWidth > element.clientWidth,
    fontSize: parseFloat(style.fontSize),
    border: style.borderTopWidth,
    lineHeight: parseFloat(style.lineHeight),
  };
}"""


def _parts(page: Page) -> tuple[Locator, Locator, Locator]:
    """札の全体・「外部」の札・配信元 / ブランチの文字の要素を返却する。"""
    root = page.locator("#storybook-root span[title^='外部の資料']").first
    return root, root.locator("> span").nth(0), root.locator("> span").nth(1)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_default(open_story: OpenStory) -> None:
    """一覧のカード・表の行の大きさ。枠付きの「外部」と、`ext / develop` の等幅の文字（正常系）。"""
    # 準備・実行
    page = open_story("shared-externaldocbadge--default")
    root, label, source = _parts(page)
    # 検証
    expect(label).to_have_text("外部")
    assert as_dict(cast("object", label.evaluate(_BOX_JS)))["border"] == "1px"
    assert label.locator("svg").get_attribute("aria-hidden") == "true"
    expect(source).to_have_text("ext / develop")
    assert "mono" in as_str(cast("object", source.evaluate("(element) => getComputedStyle(element).fontFamily"))).lower()
    assert root.get_attribute("title") == "外部の資料: ext / develop / content/scripts/s1.mark.md"


def test_large(open_story: OpenStory) -> None:
    """詳細パネルの大きさ（正常系）。"""
    # 準備
    default = as_dict(cast("object", _parts(open_story("shared-externaldocbadge--default"))[0].evaluate(_BOX_JS)))
    # 実行
    large = as_dict(cast("object", _parts(open_story("shared-externaldocbadge--large"))[0].evaluate(_BOX_JS)))
    # 検証
    assert as_float(large["fontSize"]) > as_float(default["fontSize"])


def test_long_text(open_story: OpenStory) -> None:
    """幅 240px に、長い配信元・ブランチ・パス。配信元 / ブランチを省略記号で切り、全文を `title` に持たせる。「外部」の札は縮めない（正常系）。"""
    # 準備
    default_label = as_dict(cast("object", _parts(open_story("shared-externaldocbadge--default"))[1].evaluate(_BOX_JS)))
    # 実行
    root, label, source = _parts(open_story("shared-externaldocbadge--long-text"))
    # 検証
    assert as_dict(cast("object", source.evaluate(_BOX_JS)))["overflowing"] is True
    assert cast("object", source.evaluate("(element) => getComputedStyle(element).textOverflow")) == "ellipsis"
    assert root.get_attribute("title") == f"外部の資料: {LONG_SOURCE} / {LONG_PATH}"
    assert as_dict(cast("object", label.evaluate(_BOX_JS)))["width"] == default_label["width"]


def test_wrapped(open_story: OpenStory) -> None:
    """幅 240px に、LongText と同じ長い値を詳細の大きさで折り返す。配信元 / ブランチの全文が切れずに出る（正常系）。"""
    # 準備・実行
    _root, _label, source = _parts(open_story("shared-externaldocbadge--wrapped"))
    box = as_dict(cast("object", source.evaluate(_BOX_JS)))
    # 検証
    expect(source).to_have_text(LONG_SOURCE)
    assert box["overflowing"] is False
    assert as_float(box["height"]) > as_float(box["lineHeight"])


def test_beside_other_badges(open_story: OpenStory) -> None:
    """取り下げの札と並べ、「外部」の文字とリンクのアイコンで見分けられることを見せる（正常系）。"""
    # 準備・実行
    page = open_story("shared-externaldocbadge--beside-other-badges")
    _root, label, _source = _parts(page)
    # 検証
    expect(label).to_have_text("外部")
    assert label.locator("svg").count() == 1
    expect(page.locator("#storybook-root span", has_text="取り下げ").first).to_have_text("取り下げ")
