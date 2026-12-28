"""部品設計『差分のミニマップ.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from itertools import pairwise
from typing import TYPE_CHECKING, TypedDict, cast

import pytest

from integration.layout_settle_helpers import wait_layout_settled
from json_values import as_dict, as_float, as_str

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from playwright.sync_api import Page, ViewportSize

    from .storybook_react_fixture_types import OpenStory

# 部品が描き終わったとみなす要素（描画のライブラリを読み込んでから描く部品は、読み込み終わるまで待つ）
READY = "#storybook-root .panel-body"


def _open_ready(open_story: OpenStory, story_id: str) -> Page:
    """ストーリーを開き、部品が描き終わるまで待つ。"""
    page = open_story(story_id)
    page.wait_for_selector(READY, state="attached", timeout=STORY_TIMEOUT_MS)
    return page


# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# バーの太さ（px）と、マーカーの最小の長さ（px）
MAP_WIDTH_PX = 20
MARK_MIN_PX = 12

# 位置の比べで許可する差（px）
TOLERANCE_PX = 1

# マーカーごとに、種類のクラス・読み上げの名前・形状（枠の太さ・縞か）・位置と大きさを返却する
_MARKS_JS = """() => [...document.querySelectorAll('.df-map .df-map-m')].map((mark) => {
    const shape = getComputedStyle(mark.querySelector('i'));
    const rect = mark.getBoundingClientRect();
    return {
        kind: [...mark.classList].find((name) => /^df-(add|del|chg)$/.test(name)) ?? null,
        label: mark.getAttribute('aria-label'),
        border: shape.borderTopWidth,
        stripes: shape.backgroundImage.startsWith('repeating-linear-gradient'),
        top: rect.top,
        bottom: rect.bottom,
        width: rect.width,
        height: rect.height,
    };
})"""

# バーの位置と大きさを返却する
_MAP_JS = """() => {
    const rect = document.querySelector('.df-map').getBoundingClientRect();
    return { top: rect.top, bottom: rect.bottom, width: rect.width };
}"""

# 見えている範囲の面の背景色を、ドラッグの見た目を付けたときと解除したときで返却する
_VIEW_FILL_JS = """() => {
    const map = document.querySelector('.df-map');
    const view = document.querySelector('.df-map-view');
    const dragging = getComputedStyle(view).backgroundColor;
    map.classList.remove('is-dragging');
    const idle = getComputedStyle(view).backgroundColor;
    map.classList.add('is-dragging');
    return { dragging, idle };
}"""


def _open(open_story: OpenStory, state: str) -> Page:
    """ストーリーを開き、バーのマーカーを配置し終わるまで待つ。"""
    page = _open_ready(open_story, f"shared-diffminimap--{state}")
    wait_layout_settled(page)
    return page


class _Mark(TypedDict):
    """バーのマーカー 1 つの種類・読み上げの名前・形状・位置と大きさ。"""

    kind: str | None
    label: str | None
    border: str
    stripes: bool
    top: float
    bottom: float
    width: float
    height: float


def _marks(page: Page) -> list[_Mark]:
    """バーのマーカーを上から、種類・読み上げの名前・形状・位置と大きさで返却する。"""
    return cast("list[_Mark]", cast("object", page.evaluate(_MARKS_JS)))


def _alpha(color: str) -> float:
    """`color(srgb r g b / a)` の形式の色から、不透明度を返却する（無ければ 1）。"""
    matched = re.search(r"/\s*([\d.]+)\)", color)
    return float(matched.group(1)) if matched else 1.0


def _body_width(page: Page) -> float:
    """本文のスクロール領域の幅を返却する。"""
    return as_float(cast("object", page.eval_on_selector(".panel-body", "e => e.getBoundingClientRect().width")))


def test_kinds(open_story: OpenStory) -> None:
    """追加した・削除した・変わったのマーカー。追加したは塗りつぶし、削除したは枠だけの中抜き、変わったは斜めの縞。前に無かったキーは追加した、値が変わったキーは変わった。削除した塊のすぐ後ろの追加した塊は変わった 1 つにまとめる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "kinds")
    marks = _marks(page)
    # 検証（文書の順に、キー 2 つ・追加した塊・削除した塊・削除してすぐ追加した塊）
    assert [mark["kind"] for mark in marks] == ["df-add", "df-chg", "df-add", "df-del", "df-chg"]
    assert [mark["label"] for mark in marks] == [
        "追加した箇所（1 / 5）",
        "変わった箇所（2 / 5）",
        "追加した箇所（3 / 5）",
        "削除した箇所（4 / 5）",
        "変わった箇所（5 / 5）",
    ]
    # 色だけでなく形状で分ける
    by_kind = {mark["kind"]: mark for mark in marks}
    assert by_kind["df-add"]["border"] == "0px"
    assert by_kind["df-add"]["stripes"] is False
    assert by_kind["df-del"]["border"] == "2px"
    assert by_kind["df-del"]["stripes"] is False
    assert by_kind["df-chg"]["stripes"] is True
    # マーカーは上から下へ並ぶ
    tops = [mark["top"] for mark in marks]
    assert tops == sorted(tops)
    # バーは 1 つのタブの止まりにまとめ、見えている範囲の面は読み上げに出さない
    assert page.locator(".df-map .df-map-m[tabindex='0']").count() == 1
    assert page.get_attribute(".df-map-view", "aria-hidden") == "true"
    assert page.get_attribute(".df-map", "role") == "toolbar"


def test_single_mark(open_story: OpenStory) -> None:
    """マーカーが 1 つ。バーを出し、マーカーの長さは最小の 12px（正常系）。"""
    # 準備・実行
    page = _open(open_story, "single-mark")
    marks = _marks(page)
    # 検証
    assert [mark["label"] for mark in marks] == ["追加した箇所（1 / 1）"]
    assert abs(marks[0]["height"] - MARK_MIN_PX) <= TOLERANCE_PX
    assert page.locator(".df-map").is_visible()


def test_not_scrollable(open_story: OpenStory) -> None:
    """本文がスクロール領域に収まる。バーとマーカーは出し、見えている範囲の面は出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "not-scrollable")
    # 検証
    assert page.locator(".df-map").is_visible()
    assert len(_marks(page)) == 1
    assert page.locator(".df-map-view").is_visible() is False


def test_many_marks(open_story: OpenStory) -> None:
    """マーカーが 30 か所。バーに収まるようマーカーの最小の長さを詰め（下限 4px）、重なるマーカーは後ろへずらして全て並べる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "many-marks")
    marks = _marks(page)
    band = as_dict(cast("object", page.evaluate(_MAP_JS)))
    # 検証（30 個ともバーの中に収まり、隣のマーカーと重ならず、押せる長さ 4px 以上を持つ）
    assert len(marks) == 30
    assert all(mark["top"] >= as_float(band["top"]) - TOLERANCE_PX for mark in marks)
    assert all(mark["bottom"] <= as_float(band["bottom"]) + TOLERANCE_PX for mark in marks)
    assert all(mark["height"] >= 4 - TOLERANCE_PX for mark in marks)
    assert all(
        later["top"] >= earlier["bottom"] - TOLERANCE_PX for earlier, later in pairwise(marks)
    )


def test_dragging(open_story: OpenStory) -> None:
    """見えている範囲の面をマウスでつかんで下へ動かしている間。面を 1 段濃くし、本文の文を選ばない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "dragging")
    fills = as_dict(cast("object", page.evaluate(_VIEW_FILL_JS)))
    # 検証（面を 1 段濃くする）
    assert page.locator(".df-map.is-dragging").count() == 1
    assert _alpha(as_str(fills["dragging"])) > _alpha(as_str(fills["idle"]))
    # 本文の文を選ばない
    assert cast("object", page.evaluate("document.body.classList.contains('df-map-dragging')")) is True
    assert cast("object", page.evaluate("getComputedStyle(document.body).userSelect")) == "none"


def test_no_marks(open_story: OpenStory) -> None:
    """差分の表示だが、本文に変わった箇所のマーカーが無い。バーを出さず、本文の幅はバーの無いときと同じ（正常系）。"""
    # 準備・実行
    page = _open(open_story, "no-marks")
    width_without_marks = _body_width(page)
    # 検証（バーは隠れている）
    assert page.locator(".df-map").is_visible() is False
    assert page.locator(".df-map .df-map-m").count() == 0
    assert page.locator(".panel-scroll.has-map").count() == 0
    # バーを配置しない状態の本文の幅と同じ
    page = _open(open_story, "hidden")
    assert width_without_marks == _body_width(page)


def test_hidden(open_story: OpenStory) -> None:
    """差分の表示でないか、表示の設定で差分のミニマップを除外した。本文の差分のマーカーがあってもバーを出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "hidden")
    # 検証
    assert page.locator(".df-map").count() == 0
    assert page.locator(".panel-scroll .panel-body").count() == 1
    assert page.locator(".panel-scroll.has-map").count() == 0
    # 本文の差分のマーカーはある
    assert page.locator('.md .mdmark-diff-block[data-kind="add"]').count() > 0


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。バーの太さとマーカーの押せる的は変えず、本文の幅をバーの分だけ詰める（正常系）。"""
    # 準備（広い幅の本文の幅を記録する）
    page = _open(open_story, "kinds")
    wide_body = _body_width(page)
    # 実行
    page = _open(open_story, "narrow")
    page.set_viewport_size(NARROW_SIZE)
    wait_layout_settled(page)
    band = as_dict(cast("object", page.evaluate(_MAP_JS)))
    marks = _marks(page)
    # 検証（バーの太さとマーカーの幅は変えず、マーカーは押せる長さを保つ）
    assert band["width"] == MAP_WIDTH_PX
    assert all(abs(mark["width"] - MAP_WIDTH_PX) <= TOLERANCE_PX for mark in marks)
    assert all(mark["height"] >= MARK_MIN_PX - TOLERANCE_PX for mark in marks)
    # 本文の幅は広い幅より詰まり、バーの分を除いた幅に収まる
    assert _body_width(page) < wide_body
    assert cast("object", page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    ))


# 部品設計の状態
STATES = (
    "shared-diffminimap--kinds",
    "shared-diffminimap--single-mark",
    "shared-diffminimap--not-scrollable",
    "shared-diffminimap--many-marks",
    "shared-diffminimap--dragging",
    "shared-diffminimap--no-marks",
    "shared-diffminimap--hidden",
    "shared-diffminimap--narrow",
)


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = _open_ready(open_story, state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []
