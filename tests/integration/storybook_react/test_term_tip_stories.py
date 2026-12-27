"""部品設計『本文のマーカーのツールチップ.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, TypedDict, cast

import pytest

from .story_settle_helpers import STORY_TIMEOUT_MS, wait_story_settled

if TYPE_CHECKING:
    from playwright.sync_api import Page, ViewportSize

    from .storybook_react_fixture_types import OpenStory

# 部品が描き終わったとみなす要素（描画のライブラリを読み込んでから描く部品は、読み込み終わるまで待つ）
READY = "#storybook-root [popover]:popover-open"


def _open_ready(open_story: OpenStory, story_id: str) -> Page:
    """ストーリーを開き、部品が描き終わるまで待つ。"""
    page = open_story(story_id)
    page.wait_for_selector(READY, state="attached", timeout=STORY_TIMEOUT_MS)
    return page


# 位置の比べで許可する差（ピクセル）。ツールチップを配置した後に文字の読み込みで本文が 1px ほど動くことがある
POSITION_TOLERANCE_PX = 2

# ツールチップの最大の高さ（ピクセル）と、マーカーとの間の空き・画面の端から空ける幅（ピクセル）
TIP_MAX_HEIGHT_PX = 360
TIP_GAP_PX = 6
SCREEN_EDGE_PX = 8

# 上下どちらにも収まらないストーリーの画面の大きさと、狭い幅のストーリーの画面の大きさ
SHORT_SIZE: ViewportSize = {"width": 1000, "height": 420}
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# ツールチップ（開いている）
TIP_OPEN = "#term-tip:popover-open"

# ツールチップの構造（役割・種類ごとの見出し・項目のリンク・項目の説明・区切り線）を読み込む
READ_SHAPE_SCRIPT = """() => {
  const tip = document.getElementById('term-tip');
  const line = (element) => element === undefined ? null : getComputedStyle(element).borderTopWidth;
  return {
    role: tip.getAttribute('role'),
    kinds: [...tip.querySelectorAll('.tt-kind')].map((e) => e.textContent),
    links: [...tip.querySelectorAll('a.tt-link')].map((a) => a.dataset.id),
    bodies: [...tip.querySelectorAll('.tt-item')].map((li) => [
      li.querySelector('a.tt-link').dataset.id,
      li.querySelector('.tt-body')?.textContent ?? null,
    ]),
    groupLine: line(tip.querySelectorAll('.tt-group')[1]),
    itemLine: line(tip.querySelectorAll('.tt-item')[1]),
  };
}"""



class _Shape(TypedDict):
    """READ_SHAPE_SCRIPT が返却するツールチップの構造。"""

    role: str | None
    kinds: list[str]
    links: list[str]
    bodies: list[tuple[str, str | None]]
    groupLine: str | None
    itemLine: str | None


class _Box(TypedDict):
    """READ_BOX_SCRIPT が返却するツールチップとマーカーの矩形。"""

    top: float
    bottom: float
    left: float
    right: float
    height: float
    markTop: float
    markBottom: float
    scrollable: bool


class _Item(TypedDict):
    """READ_ITEM_SCRIPT が返却する項目の ID のツールチップ。"""

    role: str | None
    head: str
    meta: str
    marks: int
    links: int
    gaps: list[int]


# ツールチップとマーカーの矩形（小数のまま）・ツールチップの中のスクロールを読み込む
READ_BOX_SCRIPT = """() => {
  const tip = document.getElementById('term-tip');
  const box = tip.getBoundingClientRect();
  const mark = document.querySelector('a.term').getBoundingClientRect();
  return {
    top: box.top, bottom: box.bottom, left: box.left, right: box.right, height: box.height,
    markTop: mark.top, markBottom: mark.bottom,
    scrollable: tip.scrollHeight > tip.clientHeight,
  };
}"""


def _open_tip(open_story: OpenStory, story_id: str) -> Page:
    """ストーリーを開き、ツールチップが開いて配置先が決定するのを待つ。"""
    page = open_story(story_id)
    page.wait_for_selector(TIP_OPEN)
    wait_story_settled(page)
    return page


def test_term_only(open_story: OpenStory) -> None:
    """用語だけに一致したマーカー。今と同じく用語・ID・意味を出し、役割は tooltip で、見出し・区切り線・リンクを持たない（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--term-only")
    # 検証
    shape = cast("_Shape", page.evaluate(READ_SHAPE_SCRIPT))
    assert shape["role"] == "tooltip"
    assert shape["kinds"] == []
    assert shape["links"] == []
    assert page.text_content("#term-tip .tt-head") == "特殊効果G-1"
    assert page.text_content("#term-tip .tt-body") == "画面に重ねる演出"


def test_few(open_story: OpenStory) -> None:
    """用語・資料・調査に 1 件ずつ一致したマーカー。種類ごとの見出しと区切り線で分け、全てのタイトルがリンクになる（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--few")
    # 検証
    shape = cast("_Shape", page.evaluate(READ_SHAPE_SCRIPT))
    assert shape["role"] is None
    assert shape["kinds"] == ["用語 1", "資料 1", "調査 1"]
    assert shape["links"] == ["G-1", "A-2", "R-1"]
    assert shape["groupLine"] == "1px"


def test_several_terms(open_story: OpenStory) -> None:
    """用語 2 件だけに一致したマーカー。「用語 2」の見出しの下に 2 件を区切り線で分けて並べ、それぞれ用語・ID・意味を出してタイトルをリンクにし、役割は付けない（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--several-terms")
    # 検証
    shape = cast("_Shape", page.evaluate(READ_SHAPE_SCRIPT))
    bodies = dict(shape["bodies"])
    assert shape["role"] is None
    assert shape["kinds"] == ["用語 2"]
    assert shape["links"] == ["G-1", "G-2"]
    assert bodies == {"G-1": "画面に重ねる演出", "G-2": "特殊効果の別の言い方として使う用語"}
    assert shape["itemLine"] == "1px"


def test_doc_only(open_story: OpenStory) -> None:
    """資料 1 件だけに一致したマーカー。「資料 1」の見出しの下に 1 件（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--doc-only")
    # 検証
    shape = cast("_Shape", page.evaluate(READ_SHAPE_SCRIPT))
    assert shape["kinds"] == ["資料 1"]
    assert shape["links"] == ["A-2"]


def test_no_description(open_story: OpenStory) -> None:
    """説明を持たない資料。タイトルと ID だけを出し、説明の行を持たない（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--no-description")
    # 検証
    shape = cast("_Shape", page.evaluate(READ_SHAPE_SCRIPT))
    bodies = dict(shape["bodies"])
    assert shape["links"] == ["G-1", "A-9", "A-3"]
    assert bodies["A-9"] is None
    assert bodies["A-3"] == "炎を揺らしながら画面の下から重ねるノード"
    assert shape["itemLine"] == "0px"


def test_many(open_story: OpenStory) -> None:
    """用語 1・資料 6・調査 1 に一致したマーカー。最大の高さ（360px）で止まり、マーカーの上に出し、中をスクロールして末尾の調査まで読み込める（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--many")
    page.wait_for_function("document.getElementById('term-tip').scrollTop > 0")
    # 検証
    box = cast("_Box", page.evaluate(READ_BOX_SCRIPT))
    assert box["height"] == pytest.approx(TIP_MAX_HEIGHT_PX, abs=POSITION_TOLERANCE_PX)
    assert box["bottom"] == pytest.approx(box["markTop"] - TIP_GAP_PX, abs=POSITION_TOLERANCE_PX)
    assert box["scrollable"] is True
    last = cast("object", page.evaluate(
        "() => { const t = document.getElementById('term-tip'); const l = [...t.querySelectorAll('a.tt-link')].at(-1); const b = l.getBoundingClientRect(); const r = t.getBoundingClientRect(); return [l.dataset.id, b.bottom <= r.bottom + 1 && b.top >= r.top]; }"
    ))
    assert last == ["R-1", True]


def test_below(open_story: OpenStory) -> None:
    """マーカーの上に収まらない。マーカーの下に出す（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--below")
    # 検証
    box = cast("_Box", page.evaluate(READ_BOX_SCRIPT))
    assert box["top"] == pytest.approx(box["markBottom"] + TIP_GAP_PX, abs=POSITION_TOLERANCE_PX)
    assert box["height"] == pytest.approx(TIP_MAX_HEIGHT_PX, abs=POSITION_TOLERANCE_PX)


def test_shrunk(page: Page, open_story: OpenStory) -> None:
    """上下どちらにも収まらない。広い側（上）に出して、マーカーとの 6px と画面の端の 8px を除いた高さに縮め、下端をマーカーに留め、中をスクロールする（正常系）。"""
    # 準備（マーカーの位置は描くときの画面の高さで決定するので、高さを変えてから開く）
    page.set_viewport_size(SHORT_SIZE)
    # 実行
    _open_tip(open_story, "shared-termtip--shrunk")
    # 検証
    box = cast("_Box", page.evaluate(READ_BOX_SCRIPT))
    assert box["bottom"] == pytest.approx(box["markTop"] - TIP_GAP_PX, abs=POSITION_TOLERANCE_PX)
    assert box["height"] == pytest.approx(
        box["markTop"] - TIP_GAP_PX - SCREEN_EDGE_PX, abs=POSITION_TOLERANCE_PX
    )
    assert box["top"] == pytest.approx(SCREEN_EDGE_PX, abs=POSITION_TOLERANCE_PX)
    assert box["scrollable"] is True


def test_link_focus(open_story: OpenStory) -> None:
    """マーカーから Tab で中の最初のリンクへ移った。マーカーの色の輪でフォーカスを示す（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--link-focus")
    # 検証
    page.wait_for_function("document.activeElement?.matches('#term-tip a.tt-link')")
    ring = cast("object", page.evaluate(
        "() => { const s = getComputedStyle(document.activeElement); return [document.activeElement.dataset.id, s.outlineStyle, s.outlineWidth]; }"
    ))
    assert ring == ["G-1", "solid", "2px"]


def test_long_term(open_story: OpenStory) -> None:
    """用語 1 件のみに一致し、意味が最大の高さ（360px）に収まらないマーカー。ツールチップへフォーカスが移り、マーカーの色の輪で示し、キーボードで末尾までスクロールする（正常系）。"""
    # 準備
    page = _open_tip(open_story, "shared-termtip--long-term")
    page.wait_for_function("document.activeElement?.id === 'term-tip'")
    box = cast("_Box", page.evaluate(READ_BOX_SCRIPT))
    shape = cast("object", page.evaluate(
        "() => { const t = document.activeElement; const s = getComputedStyle(t); return [t.getAttribute('role'), t.getAttribute('aria-label'), s.outlineStyle, s.outlineWidth, s.outlineOffset]; }"
    ))
    # 実行
    page.keyboard.press("End")
    # 検証
    page.wait_for_function("() => { const t = document.getElementById('term-tip'); return t.scrollTop > 0 && t.scrollTop + t.clientHeight >= t.scrollHeight - 1; }")
    assert box["height"] == pytest.approx(TIP_MAX_HEIGHT_PX, abs=POSITION_TOLERANCE_PX)
    assert box["scrollable"] is True
    assert shape == ["region", "特殊効果", "solid", "2px", "-2px"]


def test_long_narrow(page: Page, open_story: OpenStory) -> None:
    """長いタイトル・説明を幅 390px で出す。折り返し、画面の端から 8px の内側に収まり、横にあふれない（正常系）。"""
    # 準備（ツールチップの幅は描くときの画面の幅で決定するので、幅を変えてから開く）
    page.set_viewport_size(NARROW_SIZE)
    # 実行
    _open_tip(open_story, "shared-termtip--long-narrow")
    # 検証
    box = cast("_Box", page.evaluate(READ_BOX_SCRIPT))
    assert box["left"] >= SCREEN_EDGE_PX - 0.5
    assert box["right"] <= NARROW_SIZE["width"] - SCREEN_EDGE_PX + 0.5
    long_link = cast("object", page.evaluate(
        "() => { const l = document.querySelector('#term-tip a.tt-link[data-id=\"A-10\"]'); return l.getBoundingClientRect().height > parseFloat(getComputedStyle(l).lineHeight) * 1.5; }"
    ))
    assert long_link is True
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# 項目の ID のツールチップの 2 行目（種類と状態）の文字と、間隔
READ_ITEM_SCRIPT = """() => {
  const tip = document.getElementById('term-tip');
  const meta = tip.querySelector('.tt-meta');
  const parts = [...meta.children].map((e) => e.getBoundingClientRect());
  const gaps = parts.slice(1).map((r, i) => Math.round(r.left - parts[i].right));
  return {
    role: tip.getAttribute('role'),
    head: tip.querySelector('.tt-head').textContent,
    meta: meta.textContent,
    marks: meta.querySelectorAll('svg').length,
    links: tip.querySelectorAll('a').length,
    gaps,
  };
}"""


def test_item_id(open_story: OpenStory) -> None:
    """本文の項目の ID。1 行目にタイトルと ID、2 行目に種類・状態のマーカー・状態名を出し、役割は tooltip でリンクを持たない（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--item-id")
    # 検証
    item = cast("_Item", page.evaluate(READ_ITEM_SCRIPT))
    assert item["role"] == "tooltip"
    assert item["head"] == "保存先の決め方D-3"
    assert item["meta"] == "検討事項・未決定"
    assert item["marks"] == 1
    assert item["links"] == 0


def test_thread_id(open_story: OpenStory) -> None:
    """本文のスレッドの ID。1 行目にスレッドのタイトルと ID、2 行目に「スレッド」・状態のマーカー・「オープン」を出し、役割は tooltip でリンクを持たない（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--thread-id")
    # 検証
    item = cast("_Item", page.evaluate(READ_ITEM_SCRIPT))
    assert item["role"] == "tooltip"
    assert item["head"] == "トップバーの見直しTH-2"
    assert item["meta"] == "スレッド・オープン"
    assert item["marks"] == 1
    assert item["links"] == 0


def test_item_id_without_status(open_story: OpenStory) -> None:
    """状態を持たない資料の ID。2 行目は種類だけ（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--item-id-without-status")
    # 検証
    item = cast("_Item", page.evaluate(READ_ITEM_SCRIPT))
    assert item["meta"] == "資料"
    assert item["marks"] == 0


def test_item_id_withdrawn(open_story: OpenStory) -> None:
    """取り下げた調査の ID。2 行目の状態の後ろに「取り下げ」を、ほかと同じ間隔で並べる（正常系）。"""
    # 準備・実行
    page = _open_tip(open_story, "shared-termtip--item-id-withdrawn")
    # 検証
    item = cast("_Item", page.evaluate(READ_ITEM_SCRIPT))
    assert item["meta"] == "調査・完了・取り下げ"
    assert len(set(item["gaps"])) == 1


# 部品設計の状態
STATES = (
    "shared-termtip--term-only",
    "shared-termtip--few",
    "shared-termtip--doc-only",
    "shared-termtip--no-description",
    "shared-termtip--many",
    "shared-termtip--below",
    "shared-termtip--shrunk",
    "shared-termtip--link-focus",
    "shared-termtip--long-term",
    "shared-termtip--long-narrow",
    "shared-termtip--several-terms",
    "shared-termtip--item-id",
    "shared-termtip--item-id-without-status",
    "shared-termtip--item-id-withdrawn",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []
