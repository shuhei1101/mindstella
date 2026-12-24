"""部品設計『選んだ箇所のコメントの起点.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from playwright.sync_api import Page, ViewportSize, expect

from json_values import as_dict, as_float

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# ストーリーが選んだ範囲として引き渡す矩形（画面の中ほどの 1 行）の左端と、始まりの上端
MIDDLE_ANCHOR_LEFT_PX = 120
MIDDLE_ANCHOR_TOP_PX = 160

# 上に収まらないストーリー（Below）が選んだ範囲の末尾の行として引き渡す矩形の左端と、下端
BELOW_ANCHOR_LAST_LEFT_PX = 120
BELOW_ANCHOR_LAST_BOTTOM_PX = 72

# 起点と選んだ範囲との間の空き（ピクセル）
PILL_GAP_PX = 6

# 起点の大きさ（ピクセル）。押せる的は高さ 32px 以上
PILL_SIZE_PX = 32

# 起点を画面の端から内側に収める幅（ピクセル）
SCREEN_EDGE_PX = 8

# ポインターを起点からツールチップへ動かすときの刻み（間の透明な領域を通る）
POINTER_STEPS = 10

# ツールチップの上で残ることを確認するまで待つミリ秒
TIP_KEPT_MS = 700

# 位置を比べる際に許可するずれ（px。小数の丸め）
POSITION_TOLERANCE_PX = 1

# 起点の名前（読み上げとツールチップ）
PILL_NAME = "選んだ箇所にコメント"

PILL = "button[data-part=pill]"

# 選んだ箇所の操作のボタンを並べるグループ（出す側を持つ）
ACTIONS = '[role=group][aria-label="選んだ箇所の操作"]'

# 出しているボタンのツールチップ（画面全体で 1 つ）
TIP = "[data-tooltip-layer]:popover-open"

# 起点の矩形を読み込む
PILL_BOX_SCRIPT = """() => {
  const r = document.querySelector('button[data-part=pill]').getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

# ツールチップの矩形を読み込む
TIP_BOX_SCRIPT = """() => {
  const r = document.querySelector('[data-tooltip-layer]').getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

# 起点の見た目（面の色・輪・角の丸め）を読み込む
PILL_STYLE_SCRIPT = """() => {
  const s = getComputedStyle(document.querySelector('button[data-part=pill]'));
  return { background: s.backgroundColor, outline: s.outlineStyle, radius: parseFloat(s.borderTopLeftRadius) };
}"""

# 起点の面が透けていないか（面の色の不透明度が 1 か）を読み込む
PILL_OPAQUE_SCRIPT = """() => {
  const probe = document.createElement('canvas').getContext('2d');
  probe.fillStyle = getComputedStyle(document.querySelector('button[data-part=pill]')).backgroundColor;
  return probe.fillStyle.startsWith('#');
}"""


def test_above(open_story: OpenStory) -> None:
    """選んだ範囲の始まりの上に出す。幅と高さ 32px の丸にマーカーだけで、左端を始まりの左端に合わせ、面は不透明（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--above")
    # 検証
    pill = page.get_by_role("button", name=PILL_NAME)
    assert pill.count() == 1
    assert pill.locator("svg").count() == 1
    assert pill.inner_text() == ""
    box = as_dict(cast("object", page.evaluate(PILL_BOX_SCRIPT)))
    assert box["bottom"] == MIDDLE_ANCHOR_TOP_PX - PILL_GAP_PX
    assert box["left"] == MIDDLE_ANCHOR_LEFT_PX
    assert box["width"] == PILL_SIZE_PX
    assert box["height"] == PILL_SIZE_PX
    assert as_float(as_dict(cast("object", page.evaluate(PILL_STYLE_SCRIPT)))["radius"]) >= PILL_SIZE_PX / 2
    assert cast("object", page.evaluate(PILL_OPAQUE_SCRIPT))
    assert page.locator(ACTIONS).get_attribute("data-side") == "above"


def test_hover(open_story: OpenStory) -> None:
    """ホバー。面の色を変え、名前のツールチップを起点の上に出し、ツールチップへポインターを動かしても削除しない（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--above")
    before = as_dict(cast("object", page.evaluate(PILL_STYLE_SCRIPT)))
    expect(page.locator(TIP)).to_have_count(0)
    # 実行
    page.hover(PILL)
    expect(page.locator(TIP)).to_have_text(PILL_NAME)
    # 検証（面の色だけを変え、フォーカスの輪は出さない。ツールチップは起点の上に名前を出す）
    after = as_dict(cast("object", page.evaluate(PILL_STYLE_SCRIPT)))
    assert after["background"] != before["background"]
    assert after["outline"] == "none"
    pill_box = as_dict(cast("object", page.evaluate(PILL_BOX_SCRIPT)))
    tip_box = as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))
    assert as_float(tip_box["bottom"]) <= as_float(pill_box["top"])
    # 実行（ポインターを起点の中央から真上の、ツールチップの縦の中央へ動かす）
    page.mouse.move(
        (as_float(pill_box["left"]) + as_float(pill_box["right"])) / 2,
        (as_float(tip_box["top"]) + as_float(tip_box["bottom"])) / 2,
        steps=POINTER_STEPS,
    )
    page.wait_for_timeout(TIP_KEPT_MS)
    # 検証（ツールチップの上でも消えない）
    expect(page.locator(TIP)).to_have_count(1)


def test_focus(open_story: OpenStory) -> None:
    """キーボードのフォーカス。マーカーの色の輪で、ホバーと見分け、ホバーと同じ名前のツールチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--focus")
    page.wait_for_function("document.activeElement?.dataset.part === 'pill'")
    # 検証
    assert as_dict(cast("object", page.evaluate(PILL_STYLE_SCRIPT)))["outline"] == "solid"
    expect(page.locator(TIP)).to_have_text(PILL_NAME)


def test_below(open_story: OpenStory) -> None:
    """上に収まらない。選んだ範囲の末尾の下に、末尾の行の左端に合わせて出し、ツールチップは起点の下に出す（正常系）。"""
    # 準備（ストーリーの操作もポインターを動かすため、終わるまで待つ）
    page = open_story("shared-selectioncomment--below")
    assert_play_succeeded(page)
    # 実行
    page.hover(PILL)
    # 検証
    box = as_dict(cast("object", page.evaluate(PILL_BOX_SCRIPT)))
    assert box["top"] == BELOW_ANCHOR_LAST_BOTTOM_PX + PILL_GAP_PX
    assert box["left"] == BELOW_ANCHOR_LAST_LEFT_PX
    assert box["width"] == PILL_SIZE_PX
    assert box["height"] == PILL_SIZE_PX
    assert page.locator(ACTIONS).get_attribute("data-side") == "below"
    expect(page.locator(TIP)).to_have_text(PILL_NAME)
    assert as_float(as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))["top"]) >= as_float(box["bottom"])


def test_narrow(page: Page, open_story: OpenStory) -> None:
    """幅 390px で選んだ範囲が画面の端に寄る。起点を画面の端から 8px の内側に収め、ツールチップも画面の端から 8px の内側に収める（正常系）。"""
    # 準備（起点の位置は描くときの画面の幅で決定するので、幅を変えてから開く。ストーリーの操作もポインターを動かすため、終わるまで待つ）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-selectioncomment--narrow")
    assert_play_succeeded(page)
    # 実行
    page.hover(PILL)
    expect(page.locator(TIP)).to_have_text(PILL_NAME)
    # 検証
    box = as_dict(cast("object", page.evaluate(PILL_BOX_SCRIPT)))
    tip = as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))
    assert box["right"] == NARROW_SIZE["width"] - SCREEN_EDGE_PX
    assert box["width"] == PILL_SIZE_PX
    assert as_float(tip["right"]) <= NARROW_SIZE["width"] - SCREEN_EDGE_PX + POSITION_TOLERANCE_PX
    assert as_float(tip["left"]) >= SCREEN_EDGE_PX
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# 検索のボタンの名前（読み上げとツールチップ）
SEARCH_NAME = "選んだ文字列で検索"

# コメントのボタンと検索のボタンの間の空き（ピクセル）
PILL_SPACING_PX = 4

# 丸を 2 つ並べた幅（ピクセル）
TWO_PILLS_WIDTH_PX = PILL_SIZE_PX * 2 + PILL_SPACING_PX

# 名前で指した丸の矩形を読み込む
NAMED_PILL_BOX_SCRIPT = """name => {
  const r = document.querySelector(`button[aria-label="${name}"]`).getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

SEARCH_PILL = f'button[aria-label="{SEARCH_NAME}"]'


def test_with_search(open_story: OpenStory) -> None:
    """検索のボタンを並べる。コメントのボタンの右に 4px 空けて同じ丸を置き、左端を選んだ範囲の始まりの左端に揃える（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search")
    # 検証
    comment = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)))
    search = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)))
    assert comment["left"] == MIDDLE_ANCHOR_LEFT_PX
    assert search["left"] == as_float(comment["right"]) + PILL_SPACING_PX
    assert search["top"] == comment["top"]
    assert search["width"] == PILL_SIZE_PX
    assert search["height"] == PILL_SIZE_PX
    assert page.get_by_role("button", name=SEARCH_NAME).inner_text() == ""


def test_with_search_hover(open_story: OpenStory) -> None:
    """検索のボタンのホバー。名前のツールチップを起点の上に出す（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--with-search")
    # 実行
    page.hover(SEARCH_PILL)
    # 検証
    expect(page.locator(TIP)).to_have_text(SEARCH_NAME)
    assert as_float(as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))["bottom"]) <= as_float(as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)))["top"])


def test_with_search_focus(open_story: OpenStory) -> None:
    """検索のボタンのキーボードのフォーカス。マーカーの色の輪とツールチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search-focus")
    page.wait_for_function(
        f"document.activeElement?.getAttribute('aria-label') === '{SEARCH_NAME}'"
    )
    # 検証
    assert cast("object", page.locator(SEARCH_PILL).evaluate("e => getComputedStyle(e).outlineStyle")) == "solid"
    expect(page.locator(TIP)).to_have_text(SEARCH_NAME)


def test_with_search_tab(open_story: OpenStory) -> None:
    """Tab でコメントのボタンから検索のボタンへフォーカスを移す（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--with-search")
    page.get_by_role("button", name=PILL_NAME).focus()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    assert cast("object", page.evaluate("document.activeElement?.getAttribute('aria-label')")) == SEARCH_NAME


def test_with_search_below(open_story: OpenStory) -> None:
    """検索のボタンを並べて上に収まらない。2 つの丸を選んだ範囲の終わりの下に出し、ツールチップは丸の下に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search-below")
    page.hover(SEARCH_PILL)
    expect(page.locator(TIP)).to_have_text(SEARCH_NAME)
    # 検証
    comment = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)))
    search = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)))
    assert comment["top"] == BELOW_ANCHOR_LAST_BOTTOM_PX + PILL_GAP_PX
    assert search["top"] == comment["top"]
    assert as_float(as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))["top"]) >= as_float(search["bottom"])


def test_with_search_narrow(page: Page, open_story: OpenStory) -> None:
    """幅 390px で選んだ範囲が右端に寄る。2 つの丸を画面の端から 8px の内側に収め、ツールチップも画面の端から 8px の内側に収める（正常系）。"""
    # 準備（起点の位置は描くときの画面の幅で決定するので、幅を変えてから開く。ストーリーの操作もポインターを動かすため、終わるまで待つ）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-selectioncomment--with-search-narrow")
    assert_play_succeeded(page)
    # 実行
    page.hover(SEARCH_PILL)
    expect(page.locator(TIP)).to_have_text(SEARCH_NAME)
    # 検証
    comment = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)))
    search = as_dict(cast("object", page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)))
    tip = as_dict(cast("object", page.evaluate(TIP_BOX_SCRIPT)))
    assert search["right"] == NARROW_SIZE["width"] - SCREEN_EDGE_PX
    assert as_float(search["right"]) - as_float(comment["left"]) == TWO_PILLS_WIDTH_PX
    assert as_float(tip["right"]) <= NARROW_SIZE["width"] - SCREEN_EDGE_PX + POSITION_TOLERANCE_PX
    assert as_float(tip["left"]) >= SCREEN_EDGE_PX
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
