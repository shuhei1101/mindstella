"""部品設計『ボタンのツールチップ.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import FloatRect, Locator, Page, ViewportSize, expect

from .color_helpers import contrast, resolve_color
from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-tooltiplayer--hidden",
    "shared-tooltiplayer--hovered",
    "shared-tooltiplayer--focused",
    "shared-tooltiplayer--unavailable-reason",
    "shared-tooltiplayer--disabled-hovered",
    "shared-tooltiplayer--text-changed",
    "shared-tooltiplayer--above",
    "shared-tooltiplayer--at-screen-edge",
    "shared-tooltiplayer--in-scroller",
    "shared-tooltiplayer--long-text",
    "shared-tooltiplayer--dark",
    "shared-tooltiplayer--in-modal",
    "shared-tooltiplayer--focus-returned-by-escape",
)

# ツールチップの要素と、出している間のみ一致する要素
LAYER = "[data-tooltip-layer]"
SHOWN = f"{LAYER}:popover-open"

# 画面の端から内側に収める幅（px）と、位置を比べる際に許可するずれ（px。小数の丸め）
SCREEN_EDGE_PX = 8
POSITION_TOLERANCE_PX = 1

# ツールチップの幅の上限（px）
MAX_WIDTH_PX = 256

# ホバーで出すまでの 500 ミリ秒より短い時間と、超える時間（ミリ秒）
BEFORE_SHOWN_MS = 100
AFTER_SHOWN_MS = 900

# ポインターをボタンからツールチップへ動かす際の刻み（間の透明な領域を通る）
POINTER_STEPS = 10

# ボタンとツールチップのどちらからも離れた位置（ピクセル）
AWAY_POINT = (600, 400)

# 文字と面のコントラスト比の下限
MIN_TEXT_CONTRAST = 4.5

# 長い文言のストーリーの文言
LONG_TEXT = f"タグ「{'requirement-discussion-' * 5}」の絞り込みを外す"

NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}


def _box(locator: Locator) -> FloatRect:
    """要素の矩形を返却する。"""
    box = locator.bounding_box()
    assert box is not None
    return box


def _center(box: FloatRect) -> float:
    """矩形の横の中央を返却する。"""
    return box["x"] + box["width"] / 2


def _assert_below_center(page: Page, button: Locator) -> None:
    """ツールチップがボタンの下の中央にあることを確認する。"""
    tip, anchor = _box(page.locator(LAYER)), _box(button)
    assert abs(tip["y"] - (anchor["y"] + anchor["height"])) <= POSITION_TOLERANCE_PX
    assert abs(_center(tip) - _center(anchor)) <= POSITION_TOLERANCE_PX


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_hidden(open_story: OpenStory) -> None:
    """操作していない間は出さない。要素は `body` の直下に 1 つのみ配置し、読み上げから除外する（正常系）。"""
    # 準備・実行
    page = open_story("shared-tooltiplayer--hidden")
    # 検証
    expect(page.locator(f"body > {LAYER}")).to_have_count(1)
    expect(page.locator(LAYER)).to_have_attribute("aria-hidden", "true")
    expect(page.locator(LAYER)).to_be_hidden()


def test_hovered(open_story: OpenStory) -> None:
    """マウスを乗せると、待ち時間の後にボタンの下の中央へ出す。ツールチップへ移しても残り、両方から離れると消える（正常系）。"""
    # 準備
    page = open_story("shared-tooltiplayer--hidden")
    button = page.get_by_role("button", name="前の項目へ戻る")
    # 実行
    button.hover()
    # 検証
    expect(page.locator(SHOWN)).to_have_text("前の項目はありません")
    _assert_below_center(page, button)
    # 実行（ツールチップの上へ移す）
    tip = _box(page.locator(LAYER))
    page.mouse.move(_center(tip), tip["y"] + tip["height"] / 2, steps=POINTER_STEPS)
    page.wait_for_timeout(AFTER_SHOWN_MS)
    # 検証
    expect(page.locator(SHOWN)).to_have_count(1)
    # 実行（両方から離れる）
    page.mouse.move(_center(tip), tip["y"] + tip["height"] * 3, steps=POINTER_STEPS)
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)


@pytest.mark.parametrize("wait_ms", [pytest.param(BEFORE_SHOWN_MS, id="waiting"), pytest.param(AFTER_SHOWN_MS, id="shown")])
def test_hovered_when_left_screen(open_story: OpenStory, wait_ms: int) -> None:
    """ポインターがブラウザーの画面の外へ出ると、出した後でも待ち時間の途中でも、ツールチップを残さない（正常系）。"""
    # 準備
    page = open_story("shared-tooltiplayer--hidden")
    button = page.get_by_role("button", name="列の表示")
    button.hover()
    page.wait_for_timeout(wait_ms)
    # 実行
    page.mouse.move(_center(_box(button)), -20)
    page.wait_for_timeout(AFTER_SHOWN_MS)
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)


def test_focused(open_story: OpenStory) -> None:
    """キーボードのフォーカスで名前を出す。Esc で消し、フォーカスはボタンに残す（正常系）。"""
    # 準備
    page = open_story("shared-tooltiplayer--hidden")
    button = page.get_by_role("button", name="列の表示")
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(button).to_be_focused()
    expect(page.locator(SHOWN)).to_have_text("列の表示")
    tip, anchor = _box(page.locator(LAYER)), _box(button)
    assert abs(tip["y"] - (anchor["y"] + anchor["height"])) <= POSITION_TOLERANCE_PX
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)
    expect(button).to_be_focused()


def test_focused_when_moved(open_story: OpenStory) -> None:
    """別のボタンへフォーカスを移すと、前のツールチップを消し、移った先の文言のみを出す（正常系）。"""
    # 準備
    page = open_story("shared-tooltiplayer--focused")
    expect(page.locator(SHOWN)).to_have_text("列の表示")
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.locator(SHOWN)).to_have_text("前の項目はありません")
    expect(page.locator(SHOWN)).to_have_count(1)


def test_focused_when_left_iframe(open_story: OpenStory) -> None:
    """枠（`iframe`）の中から Tab で移ってきたボタンにも、名前を出す（正常系）。"""
    # 準備（ボタンの前に、ボタンを 1 つ持つ枠を配置する）
    page = open_story("shared-tooltiplayer--hidden")
    page.evaluate(
        """() => {
          const frame = document.createElement('iframe');
          frame.srcdoc = '<button>枠の中</button>';
          document.querySelector('#storybook-root').prepend(frame);
        }"""
    )
    page.frame_locator("#storybook-root iframe").get_by_role("button", name="枠の中").click()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.get_by_role("button", name="列の表示")).to_be_focused()
    expect(page.locator(SHOWN)).to_have_text("列の表示")


def test_focused_when_pressed(open_story: OpenStory) -> None:
    """マウスで押すと、出しているツールチップを消す（正常系）。"""
    # 準備
    page = open_story("shared-tooltiplayer--focused")
    expect(page.locator(SHOWN)).to_have_count(1)
    # 実行
    page.get_by_role("button", name="詳細を閉じる").click()
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)


def test_unavailable_reason(open_story: OpenStory) -> None:
    """押せないボタンにフォーカスすると、名前の代わりに押せない理由を、ボタンの下の中央に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-tooltiplayer--unavailable-reason")
    button = page.get_by_role("button", name="前の項目へ戻る")
    # 検証
    expect(button).to_have_attribute("aria-disabled", "true")
    expect(button).to_be_focused()
    expect(page.locator(SHOWN)).to_have_text("前の項目はありません")
    _assert_below_center(page, button)


def test_disabled_hovered(open_story: OpenStory) -> None:
    """フォーカスを受けない `disabled` のボタンでも、マウスを乗せると出す（正常系）。"""
    # 準備（ストーリーの操作もポインターを動かすため、終わるまで待つ。操作で出たツールチップは、ポインターをボタンから離して非表示にする）
    page = open_story("shared-tooltiplayer--disabled-hovered")
    assert_play_succeeded(page)
    page.mouse.move(*AWAY_POINT)
    expect(page.locator(SHOWN)).to_have_count(0)
    button = page.get_by_role("button", name="1 行目を上へ移動")
    expect(button).to_be_disabled()
    # 実行
    button.hover()
    # 検証
    expect(page.locator(SHOWN)).to_have_text("1 行目を上へ移動")


def test_text_changed(open_story: OpenStory) -> None:
    """出したまま押して文言が変わると、消さずに、変わった後の文言へ替える（正常系）。"""
    # 準備（ストーリーが 1 回押した状態）
    page = open_story("shared-tooltiplayer--text-changed")
    expect(page.locator(SHOWN)).to_have_text("お気に入りを解除")
    # 実行
    page.keyboard.press("Enter")
    # 検証
    expect(page.locator(SHOWN)).to_have_text("お気に入りに登録")
    expect(page.get_by_role("button", name="お気に入り")).to_have_attribute("aria-pressed", "false")


def test_above(open_story: OpenStory) -> None:
    """`data-tooltip-side` に `top` を指定したボタンでは、ボタンの上の中央に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-tooltiplayer--above")
    expect(page.locator(SHOWN)).to_have_text("選んだ箇所にコメント")
    # 検証
    tip, anchor = _box(page.locator(LAYER)), _box(page.get_by_role("button", name="選んだ箇所にコメント"))
    assert abs((tip["y"] + tip["height"]) - anchor["y"]) <= POSITION_TOLERANCE_PX
    assert abs(_center(tip) - _center(anchor)) <= POSITION_TOLERANCE_PX


@pytest.mark.parametrize("size", [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param(NARROW_SIZE, id="narrow")])
def test_at_screen_edge(page: Page, open_story: OpenStory, size: ViewportSize) -> None:
    """画面の右下の端のボタンでは、ボタンの上に出し、画面の右端から 8px の内側に収める（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    open_story("shared-tooltiplayer--at-screen-edge")
    expect(page.locator(SHOWN)).to_have_text("閉じる（Esc）")
    # 検証
    tip, anchor = _box(page.locator(LAYER)), _box(page.get_by_role("button", name="詳細を閉じる").last)
    assert abs((tip["y"] + tip["height"]) - anchor["y"]) <= POSITION_TOLERANCE_PX
    assert tip["x"] + tip["width"] <= size["width"] - SCREEN_EDGE_PX + POSITION_TOLERANCE_PX
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_in_scroller(open_story: OpenStory) -> None:
    """スクロールする区画の端で切れず、スクロールするとボタンを追い、ボタンが区画の外へ出ると消える（正常系）。"""
    # 準備（区画を低くし、ボタンが中に入る位置と外へ出る位置を作る）
    page = open_story("shared-tooltiplayer--in-scroller")
    expect(page.locator(SHOWN)).to_have_text("項目追加")
    button = page.get_by_role("button", name="項目追加")
    scroller = button.locator("xpath=../..")
    # 実行
    scroller.evaluate("(node) => { node.style.height = '60px'; node.scrollTop = 90; }")
    # 検証（ボタンの下にあり、区画の下端を越えて出る）
    page.wait_for_function(
        """([layer, name]) => {
          const tip = document.querySelector(layer).getBoundingClientRect();
          const button = document.querySelector(`button[aria-label="${name}"]`).getBoundingClientRect();
          return Math.abs(tip.top - button.bottom) <= 1;
        }""",
        arg=[LAYER, "項目追加"],
    )
    expect(page.locator(SHOWN)).to_have_count(1)
    tip, area = _box(page.locator(LAYER)), _box(scroller)
    assert tip["y"] + tip["height"] > area["y"] + area["height"]
    # 実行（ボタンを区画の外へ出す）
    scroller.evaluate("(node) => { node.scrollTop = 0; }")
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)


@pytest.mark.parametrize(
    ("size", "width"),
    [
        pytest.param({"width": 1280, "height": 800}, MAX_WIDTH_PX, id="wide"),
        pytest.param({"width": 240, "height": 800}, 240 - SCREEN_EDGE_PX * 2, id="narrower_than_max"),
    ],
)
def test_long_text(page: Page, open_story: OpenStory, size: ViewportSize, width: int) -> None:
    """切れ目の無い長い文言は、幅 256px（画面が狭い場合は画面の幅から 16px を引いた幅）で折り返し、省略しない（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    open_story("shared-tooltiplayer--long-text")
    # 検証
    expect(page.locator(SHOWN)).to_have_text(LONG_TEXT)
    assert abs(_box(page.locator(LAYER))["width"] - width) <= POSITION_TOLERANCE_PX
    assert page.locator(f"{LAYER} > span").evaluate("(e) => e.scrollWidth <= e.clientWidth && getComputedStyle(e).textOverflow !== 'ellipsis'")


@pytest.mark.parametrize("state", ["focused", "dark"])
def test_color(open_story: OpenStory, state: str) -> None:
    """面を文字の色、文字を背景の色にして配色ごとに入れ替え、文字と面のコントラストを 4.5:1 以上にする（正常系）。"""
    # 準備・実行
    page = open_story(f"shared-tooltiplayer--{state}")
    text = page.locator(f"{SHOWN} > span")
    # 検証
    face, letters = resolve_color(page, "--mantine-color-text"), resolve_color(page, "--mantine-color-body")
    expect(text).to_have_css("background-color", face)
    expect(text).to_have_css("color", letters)
    assert contrast(face, letters) >= MIN_TEXT_CONTRAST


def test_in_modal(open_story: OpenStory) -> None:
    """モーダルの中のボタンでは、モーダルの手前に出し、ポインターをツールチップへ移しても残る（正常系）。"""
    # 準備（ストーリーの操作もポインターを動かすため、終わるまで待つ）
    page = open_story("shared-tooltiplayer--in-modal")
    assert_play_succeeded(page)
    button = page.get_by_role("dialog", name="変更履歴").get_by_role("button", name="原文をコピー")
    # 実行
    button.hover()
    expect(page.locator(SHOWN)).to_have_text("原文をコピー")
    tip = _box(page.locator(LAYER))
    center = {"x": _center(tip), "y": tip["y"] + tip["height"] / 2}
    page.mouse.move(center["x"], center["y"], steps=POINTER_STEPS)
    page.wait_for_timeout(AFTER_SHOWN_MS)
    # 検証（最前面にあり、モーダルの背面の `inert` の対象にならない）
    expect(page.locator(SHOWN)).to_have_count(1)
    assert page.evaluate("({ x, y }) => document.elementFromPoint(x, y).closest('[data-tooltip-layer]') !== null", center)
    assert page.locator(LAYER).evaluate("(e) => e.closest('[inert]') === null")


def test_in_modal_when_escape_guided(open_story: OpenStory) -> None:
    """Esc を案内する閉じるボタンにツールチップを出している間は、1 回の Esc でツールチップを消し、モーダルも閉じる（正常系）。"""
    # 準備（ストーリーの操作が終わるまで待つ。次のボタンへ移ってから戻り、キーボードで移したフォーカスにする）
    page = open_story("shared-tooltiplayer--in-modal")
    assert_play_succeeded(page)
    dialog = page.get_by_role("dialog", name="変更履歴")
    close = dialog.get_by_role("button", name="変更履歴を閉じる")
    close.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    expect(close).to_be_focused()
    expect(page.locator(SHOWN)).to_have_text("閉じる（Esc）")
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)
    expect(dialog).to_have_count(0)


def test_focus_returned_by_escape(open_story: OpenStory) -> None:
    """Esc でモーダルを閉じてフォーカスが戻ったボタンには出さず、Tab で別のボタンへ移ると出す（正常系）。"""
    # 準備・実行（ストーリーが、モーダルを開いて Esc で閉じる）
    page = open_story("shared-tooltiplayer--focus-returned-by-escape")
    opener = page.get_by_role("button", name="開く")
    expect(opener).to_be_focused()
    expect(page.get_by_role("dialog")).to_have_count(0)
    page.wait_for_timeout(AFTER_SHOWN_MS)
    # 検証
    expect(page.locator(SHOWN)).to_have_count(0)
    # 実行
    page.keyboard.press("Tab")
    # 検証
    expect(page.locator(SHOWN)).to_have_text("列の表示")
