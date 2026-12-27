"""部品設計『一覧のページの切り替え.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態（何も描かない OnePage は、描くまで待つ fixture を使用できないため test_one_page で確認する）
STATES = (
    "shared-listpager--middle",
    "shared-listpager--first",
    "shared-listpager--last",
    "shared-listpager--changed",
    "shared-listpager--changed-omitted",
    "shared-listpager--many",
    "shared-listpager--over-limit",
    "shared-listpager--compact",
    "shared-listpager--compact-many",
    "shared-listpager--narrow-area",
    "shared-listpager--mobile",
)

# 狭い幅の画面
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 要素が横にはみ出していないか
FITS_JS = "(element) => element.scrollWidth <= element.clientWidth"

# 番号の行が 1 行に収まっているか（全ての番号とボタンの上端が同じ）
ONE_LINE_JS = "(buttons) => new Set(buttons.map((button) => Math.round(button.getBoundingClientRect().top))).size === 1"

# 番号の読み上げの名前を並びの順に読み込む
PAGE_NAMES_JS = "(buttons) => buttons.map((button) => button.getAttribute('aria-label')).filter((name) => name.includes(' ページ'))"


def _nav(page: Page, label: str = "資料の一覧") -> Locator:
    """ページの切り替えを返却する。"""
    return page.get_by_role("navigation", name=f"{label}のページ", exact=True)


def _page_names(nav: Locator) -> object:
    """番号の読み上げの名前を並びの順に返却する。"""
    return cast("object", nav.get_by_role("button").evaluate_all(PAGE_NAMES_JS))


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_middle(open_story: OpenStory) -> None:
    """240 件の 2 ページ目。左に件数と範囲、右に前後のボタンと 1〜5 の番号を並べ、今のページを塗る（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--middle")
    nav = _nav(page)
    status = nav.get_by_role("status")
    current = nav.get_by_role("button", name="2 ページ")
    # 検証
    expect(status).to_have_text("240 件中 51〜100 件")
    assert _page_names(nav) == ["1 ページ", "2 ページ", "3 ページ", "4 ページ", "5 ページ"]
    expect(current).to_have_attribute("aria-current", "page")
    expect(nav.locator("[aria-current]")).to_have_count(1)
    background = "(element) => getComputedStyle(element).backgroundColor"
    assert cast("object", current.evaluate(background)) != cast("object", nav.get_by_role("button", name="1 ページ").evaluate(background))
    status_box = status.bounding_box()
    previous_box = nav.get_by_role("button", name="前のページ").bounding_box()
    assert status_box is not None
    assert previous_box is not None
    assert status_box["x"] + status_box["width"] <= previous_box["x"]


def test_button_size(open_story: OpenStory) -> None:
    """番号とボタンの大きさは 32px で、前後のボタンにツールチップを付ける（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--middle")
    nav = _nav(page)
    box = nav.get_by_role("button", name="3 ページ").bounding_box()
    # 検証
    assert box is not None
    assert (round(box["width"]), round(box["height"])) == (32, 32)
    expect(nav.get_by_role("button", name="前のページ")).to_have_attribute("data-tooltip", "前のページ")
    expect(nav.get_by_role("button", name="次のページ")).to_have_attribute("data-tooltip", "次のページ")


@pytest.mark.parametrize(
    ("state", "disabled", "enabled"),
    [
        pytest.param("shared-listpager--first", "前のページ", "次のページ", id="first"),
        pytest.param("shared-listpager--last", "次のページ", "前のページ", id="last"),
    ],
)
def test_edge(open_story: OpenStory, state: str, disabled: str, enabled: str) -> None:
    """端のページでは、その向きのボタンを aria-disabled で押せない見た目にし、フォーカスは受ける（正常系）。"""
    # 準備・実行
    page = open_story(state)
    button = _nav(page).get_by_role("button", name=disabled)
    button.focus()
    # 検証
    expect(button).to_have_attribute("aria-disabled", "true")
    expect(button).to_be_focused()
    expect(_nav(page).get_by_role("button", name=enabled)).to_have_attribute("aria-disabled", "false")


def test_changed(open_story: OpenStory) -> None:
    """変更のある項目を含む 1・4 ページの番号の右上に点のマーカーを出し、読み上げの名前で伝える（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--changed")
    nav = _nav(page)
    # 検証
    assert _page_names(nav) == ["1 ページ（変更あり）", "2 ページ", "3 ページ", "4 ページ（変更あり）", "5 ページ"]
    changed = nav.get_by_role("button", name="4 ページ（変更あり）")
    dot = changed.locator("[aria-hidden=true]")
    expect(dot).to_be_visible()
    expect(nav.get_by_role("button", name="3 ページ").locator("[aria-hidden=true]")).to_have_count(0)
    button_box = changed.bounding_box()
    dot_box = dot.bounding_box()
    assert button_box is not None
    assert dot_box is not None
    assert dot_box["x"] > button_box["x"] + button_box["width"] / 2
    assert dot_box["y"] < button_box["y"] + button_box["height"] / 2


def test_changed_omitted(open_story: OpenStory) -> None:
    """変更のあるページの番号が省かれている場合は、省いた範囲の「…」にマーカーと読み上げの名前を付ける（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--changed-omitted")
    nav = _nav(page)
    # 検証
    assert _page_names(nav) == ["1 ページ", "2 ページ（変更あり）", "3 ページ", "4 ページ", "5 ページ", "20 ページ"]
    omitted = nav.get_by_role("img", name="6〜19 ページに変更あり")
    expect(omitted).to_be_visible()
    expect(omitted).to_have_attribute("data-tooltip", "6〜19 ページに変更あり")


def test_many(open_story: OpenStory) -> None:
    """1,000 件の途中では、今のページの隣と両端の番号を残し、離れた番号を「…」にまとめる（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--many")
    nav = _nav(page)
    # 検証
    expect(nav.get_by_role("status")).to_have_text("1,000 件中 451〜500 件")
    assert _page_names(nav) == ["1 ページ", "9 ページ", "10 ページ", "11 ページ", "20 ページ"]


def test_over_limit(open_story: OpenStory) -> None:
    """12,345 件の途中では、件数を桁区切りで出し、3 桁の番号でも領域からはみ出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--over-limit")
    nav = _nav(page)
    # 検証
    expect(nav.get_by_role("status")).to_have_text("12,345 件中 6,101〜6,150 件")
    expect(nav.get_by_role("button", name="123 ページ（変更あり）")).to_have_attribute("aria-current", "page")
    expect(nav.get_by_role("img", name=re.compile("ページに変更あり$"))).to_have_count(2)
    assert cast("object", nav.evaluate(FITS_JS)) is True


def test_one_page(page: Page, page_errors: list[str], storybook_react_url: str) -> None:
    """50 件で 1 ページに収まる場合は何も出さない（正常系）。"""
    # 準備・実行
    page.goto(f"{storybook_react_url}/iframe.html?id=shared-listpager--one-page&viewMode=story", timeout=STORY_TIMEOUT_MS)
    # 検証（ストーリーを描き終えても、テーマの style のほかに要素が無い）
    expect(page.locator("body.sb-show-main")).to_be_attached(timeout=STORY_TIMEOUT_MS)
    expect(page.locator("#storybook-root > style").first).to_be_attached(timeout=STORY_TIMEOUT_MS)
    expect(page.locator("#storybook-root > :not(style)")).to_have_count(0)
    assert page_errors == []


def test_compact(open_story: OpenStory) -> None:
    """ボードの列では件数を読み上げのみで持ち、28px の番号のみを並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-listpager--compact")
    nav = _nav(page, "完了の列")
    status_box = nav.get_by_role("status").bounding_box()
    button_box = nav.get_by_role("button", name="3 ページ").bounding_box()
    # 検証
    expect(nav.get_by_role("status")).to_have_text("240 件中 101〜150 件")
    assert status_box is not None
    assert button_box is not None
    assert max(status_box["width"], status_box["height"]) <= 1
    assert (round(button_box["width"]), round(button_box["height"])) == (28, 28)


@pytest.mark.parametrize(
    ("state", "label"),
    [
        pytest.param("shared-listpager--compact-many", "完了の列", id="compact-many"),
        pytest.param("shared-listpager--narrow-area", "スレッドの一覧", id="narrow-area"),
    ],
)
def test_narrow_place_when_many(open_story: OpenStory, state: str, label: str) -> None:
    """幅の狭い列と左のパネルでは、1,000 件でも隣の番号を省いて番号を 1 行に収め、はみ出さない（正常系）。"""
    # 準備・実行
    page = open_story(state)
    nav = _nav(page, label)
    # 検証
    assert _page_names(nav) == ["1 ページ", "10 ページ", "20 ページ"]
    assert cast("object", nav.get_by_role("button").evaluate_all(ONE_LINE_JS)) is True
    assert cast("object", nav.evaluate(FITS_JS)) is True


@pytest.mark.parametrize(
    ("state", "label", "size"),
    [
        pytest.param("shared-listpager--narrow-area", "スレッドの一覧", {"width": 1280, "height": 800}, id="narrow-area"),
        pytest.param("shared-listpager--mobile", "資料の一覧", NARROW_SIZE, id="mobile"),
    ],
)
def test_two_lines(open_story: OpenStory, state: str, label: str, size: ViewportSize) -> None:
    """左のパネルと幅 390px では、件数・番号の順に 2 行に分けて中央に並べる（正常系）。"""
    # 準備
    page = open_story(state)
    # 実行
    page.set_viewport_size(size)
    nav = _nav(page, label)
    expect(nav.get_by_role("button", name="9 ページ")).to_have_count(0)
    # 検証
    nav_box = nav.bounding_box()
    status_box = nav.get_by_role("status").bounding_box()
    previous_box = nav.get_by_role("button", name="前のページ").bounding_box()
    next_box = nav.get_by_role("button", name="次のページ").bounding_box()
    assert nav_box is not None
    assert status_box is not None
    assert previous_box is not None
    assert next_box is not None
    center = nav_box["x"] + nav_box["width"] / 2
    assert status_box["y"] + status_box["height"] <= previous_box["y"]
    assert status_box["x"] + status_box["width"] / 2 == pytest.approx(center, abs=2)
    assert (previous_box["x"] + next_box["x"] + next_box["width"]) / 2 == pytest.approx(center, abs=2)
