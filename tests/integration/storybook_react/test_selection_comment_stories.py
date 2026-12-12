"""部品設計『選んだ箇所のコメントの起点.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from playwright.sync_api import Page, ViewportSize

from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# ストーリーが選んだ範囲として引き渡す矩形（画面の中ほどの 1 行）の左端と、始まりの上端
MIDDLE_ANCHOR_LEFT_PX = 120
MIDDLE_ANCHOR_TOP_PX = 160

# 上に収まらないストーリー（Below）が選んだ範囲の終了の行として引き渡す矩形の左端と、下端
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

# 起点の名前（読み上げとツールチップ）
PILL_NAME = "選んだ箇所にコメント"

PILL = "button[data-part=pill]"

# 選んだ箇所の操作のボタンを並べるグループ（出す側と吹き出しの寄せ方を持つ）
ACTIONS = '[role=group][aria-label="選んだ箇所の操作"]'
TIP = "button[data-part=pill] [data-part=tip]"

# 起点のブロックを読み込む
PILL_BOX_SCRIPT = """() => {
  const r = document.querySelector('button[data-part=pill]').getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

# ツールチップのブロックを読み込む
TIP_BOX_SCRIPT = """() => {
  const r = document.querySelector('button[data-part=pill] [data-part=tip]').getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

# 起点の確認した目（面の色・輪・角の丸め）を読み込む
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
    """選んだ範囲の始まりの上に出す。幅と高さ 32px の丸にマーカーだけで、左端を始まりの左端に統一し、面は不透明（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--above")
    # 検証
    pill = page.get_by_role("button", name=PILL_NAME)
    assert pill.count() == 1
    assert pill.locator("svg").count() == 1
    assert pill.inner_text() == ""
    box = page.evaluate(PILL_BOX_SCRIPT)
    assert box["bottom"] == MIDDLE_ANCHOR_TOP_PX - PILL_GAP_PX
    assert box["left"] == MIDDLE_ANCHOR_LEFT_PX
    assert box["width"] == PILL_SIZE_PX
    assert box["height"] == PILL_SIZE_PX
    assert page.evaluate(PILL_STYLE_SCRIPT)["radius"] >= PILL_SIZE_PX / 2
    assert page.evaluate(PILL_OPAQUE_SCRIPT)
    assert page.locator(ACTIONS).get_attribute("data-side") == "above"


def test_hover(open_story: OpenStory) -> None:
    """ホバー。面の色を変え、名前のツールチップを起点の上に出し、ツールチップへポインターを動かしても削除しない（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--hover")
    before = page.evaluate(PILL_STYLE_SCRIPT)
    assert page.locator(TIP).is_hidden()
    # 実行
    page.hover(PILL)
    # 検証（面の色だけを変え、フォーカスの輪は出さない。ツールチップは起点の上に名前を出す）
    after = page.evaluate(PILL_STYLE_SCRIPT)
    assert after["background"] != before["background"]
    assert after["outline"] == "none"
    assert page.locator(TIP).is_visible()
    assert page.locator(TIP).inner_text() == PILL_NAME
    pill_box = page.evaluate(PILL_BOX_SCRIPT)
    tip_box = page.evaluate(TIP_BOX_SCRIPT)
    assert tip_box["bottom"] <= pill_box["top"]
    # 実行（ポインターを起点の中央から真上の、ツールチップの縦の中央へ動かす）
    page.mouse.move(
        (pill_box["left"] + pill_box["right"]) / 2,
        (tip_box["top"] + tip_box["bottom"]) / 2,
        steps=POINTER_STEPS,
    )
    # 検証（ツールチップの上でも消えない）
    assert page.locator(TIP).is_visible()


def test_focus(open_story: OpenStory) -> None:
    """キーボードのフォーカス。マーカーの色の輪で、ホバーと見分け、ホバーと同じ名前のツールチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--focus")
    page.wait_for_function("document.activeElement?.dataset.part === 'pill'")
    # 検証
    assert page.evaluate(PILL_STYLE_SCRIPT)["outline"] == "solid"
    assert page.locator(TIP).is_visible()
    assert page.locator(TIP).inner_text() == PILL_NAME


def test_below(open_story: OpenStory) -> None:
    """上に収まらない。選んだ範囲の終了の下に、終了の行の左端に統一して出し、ツールチップは起点の下に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--below")
    page.hover(PILL)
    # 検証
    box = page.evaluate(PILL_BOX_SCRIPT)
    assert box["top"] == BELOW_ANCHOR_LAST_BOTTOM_PX + PILL_GAP_PX
    assert box["left"] == BELOW_ANCHOR_LAST_LEFT_PX
    assert box["width"] == PILL_SIZE_PX
    assert box["height"] == PILL_SIZE_PX
    assert page.locator(ACTIONS).get_attribute("data-side") == "below"
    assert page.locator(TIP).is_visible()
    assert page.evaluate(TIP_BOX_SCRIPT)["top"] >= box["bottom"]


def test_narrow(page: Page, open_story: OpenStory) -> None:
    """幅 390px で選んだ範囲が画面の端に寄る。起点を画面の端から 8px の内側に収め、ツールチップを起点の右端に統一して画面の外へはみ出さない（正常系）。"""
    # 準備（起点の位置は描くときの画面の幅で決定するので、幅を変えてから開く）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-selectioncomment--narrow")
    # 実行
    page.hover(PILL)
    # 検証
    box = page.evaluate(PILL_BOX_SCRIPT)
    tip = page.evaluate(TIP_BOX_SCRIPT)
    assert box["right"] == NARROW_SIZE["width"] - SCREEN_EDGE_PX
    assert box["width"] == PILL_SIZE_PX
    assert page.locator(ACTIONS).get_attribute("data-tip") == "end"
    assert tip["right"] <= box["right"]
    assert tip["left"] >= 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# 検索のボタンの名前（読み上げとツールチップ）
SEARCH_NAME = "選んだ文字列で検索"

# コメントのボタンと検索のボタンの間の空き（ピクセル）
PILL_SPACING_PX = 4

# 丸を 2 つ並べた幅（ピクセル）
TWO_PILLS_WIDTH_PX = PILL_SIZE_PX * 2 + PILL_SPACING_PX

# 名前で指した丸のブロックを読み込む
NAMED_PILL_BOX_SCRIPT = """name => {
  const r = document.querySelector(`button[aria-label="${name}"]`).getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
}"""

# 名前で指した丸のツールチップのブロックを読み込む
NAMED_TIP_BOX_SCRIPT = """name => {
  const r = document.querySelector(`button[aria-label="${name}"] [data-part=tip]`).getBoundingClientRect();
  return { left: r.left, top: r.top, right: r.right, bottom: r.bottom };
}"""

SEARCH_PILL = f'button[aria-label="{SEARCH_NAME}"]'
SEARCH_TIP = f"{SEARCH_PILL} [data-part=tip]"


def test_with_search(open_story: OpenStory) -> None:
    """検索のボタンを並べる。コメントのボタンの右に 4px 空けて同じ丸を置き、左端を選んだ範囲の始まりの左端に揃える（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search")
    # 検証
    comment = page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)
    search = page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)
    assert comment["left"] == MIDDLE_ANCHOR_LEFT_PX
    assert search["left"] == comment["right"] + PILL_SPACING_PX
    assert search["top"] == comment["top"]
    assert search["width"] == PILL_SIZE_PX
    assert search["height"] == PILL_SIZE_PX
    assert page.get_by_role("button", name=SEARCH_NAME).inner_text() == ""


def test_with_search_hover(open_story: OpenStory) -> None:
    """検索のボタンのホバー。名前のツールチップを起点の上に出す（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--with-search-hover")
    # 実行
    page.hover(SEARCH_PILL)
    # 検証
    assert page.locator(SEARCH_TIP).is_visible()
    assert page.locator(SEARCH_TIP).inner_text() == SEARCH_NAME
    assert (
        page.evaluate(NAMED_TIP_BOX_SCRIPT, SEARCH_NAME)["bottom"]
        <= page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)["top"]
    )


def test_with_search_focus(open_story: OpenStory) -> None:
    """検索のボタンのキーボードのフォーカス。マーカーの色の輪とツールチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search-focus")
    page.wait_for_function(
        f"document.activeElement?.getAttribute('aria-label') === '{SEARCH_NAME}'"
    )
    # 検証
    assert page.locator(SEARCH_PILL).evaluate("e => getComputedStyle(e).outlineStyle") == "solid"
    assert page.locator(SEARCH_TIP).is_visible()


def test_with_search_tab(open_story: OpenStory) -> None:
    """Tab でコメントのボタンから検索のボタンへフォーカスを移す（正常系）。"""
    # 準備
    page = open_story("shared-selectioncomment--with-search")
    page.get_by_role("button", name=PILL_NAME).focus()
    # 実行
    page.keyboard.press("Tab")
    # 検証
    assert page.evaluate("document.activeElement?.getAttribute('aria-label')") == SEARCH_NAME


def test_with_search_below(open_story: OpenStory) -> None:
    """検索のボタンを並べて上に収まらない。2 つの丸を選んだ範囲の終わりの下に出し、ツールチップは丸の下に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-selectioncomment--with-search-below")
    page.hover(SEARCH_PILL)
    # 検証
    comment = page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)
    search = page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)
    assert comment["top"] == BELOW_ANCHOR_LAST_BOTTOM_PX + PILL_GAP_PX
    assert search["top"] == comment["top"]
    assert page.evaluate(NAMED_TIP_BOX_SCRIPT, SEARCH_NAME)["top"] >= search["bottom"]


def test_with_search_narrow(page: Page, open_story: OpenStory) -> None:
    """幅 390px で選んだ範囲が右端に寄る。2 つの丸を画面の端から 8px の内側に収め、ツールチップを画面の外へはみ出させない（正常系）。"""
    # 準備（起点の位置は描くときの画面の幅で決定するので、幅を変えてから開く）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-selectioncomment--with-search-narrow")
    # 実行
    page.hover(SEARCH_PILL)
    # 検証
    comment = page.evaluate(NAMED_PILL_BOX_SCRIPT, PILL_NAME)
    search = page.evaluate(NAMED_PILL_BOX_SCRIPT, SEARCH_NAME)
    tip = page.evaluate(NAMED_TIP_BOX_SCRIPT, SEARCH_NAME)
    assert search["right"] == NARROW_SIZE["width"] - SCREEN_EDGE_PX
    assert search["right"] - comment["left"] == TWO_PILLS_WIDTH_PX
    assert tip["right"] <= search["right"]
    assert tip["left"] >= 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
