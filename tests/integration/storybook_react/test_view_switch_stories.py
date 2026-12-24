"""部品設計『表示形式の切り替え.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import expect

from json_values import as_dict, as_dicts, as_list, as_str

from .color_helpers import resolve_color

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-viewswitch--decisions",
    "shared-viewswitch--tasks",
    "shared-viewswitch--docs",
)


# box-shadow の層ごとに、内側（inset）か、色の無い空の層かを返却する
SHADOW_LAYERS_JS = """(e) => getComputedStyle(e).boxShadow.split(/,(?![^(]*\\))/).map((layer) => ({ inset: layer.includes("inset"), empty: layer.includes("rgba(0, 0, 0, 0)") }))"""


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


# ボタンの幅と、組の左端からの位置を返却する
_BOXES_JS = """(group) => [...group.querySelectorAll('button')].map((b) => ({
    width: b.getBoundingClientRect().width,
    left: b.getBoundingClientRect().left - group.getBoundingClientRect().left,
}))"""


def test_decisions(open_story: OpenStory) -> None:
    """検討事項（ボード・表）でボードを選んでいる。組を「表示形式」と読み上げ、選んでいる形式を `aria-pressed` で伝える（正常系）。"""
    # 準備・実行
    page = open_story("shared-viewswitch--decisions")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["ボード", "表"])
    expect(group.get_by_role("button", name="ボード")).to_have_attribute("aria-pressed", "true")
    assert group.locator("button[aria-pressed=true]").count() == 1


def test_tasks(open_story: OpenStory) -> None:
    """タスク（ボード・表）で表を選んでいる。形式の数が違っても 1 つの幅と左端の位置が検討事項と同じ（正常系）。"""
    # 準備
    decisions = (
        as_list(cast("object", open_story("shared-viewswitch--decisions")
        .get_by_role("group", name="表示形式")
        .evaluate(_BOXES_JS)))
    )
    # 実行
    page = open_story("shared-viewswitch--tasks")
    group = page.get_by_role("group", name="表示形式")
    boxes = as_list(cast("object", group.evaluate(_BOXES_JS)))
    # 検証
    expect(group.get_by_role("button")).to_have_text(["ボード", "表"])
    expect(group.get_by_role("button", name="表")).to_have_attribute("aria-pressed", "true")
    assert boxes[0] == decisions[0]
    assert as_dict(boxes[1])["width"] == as_dict(decisions[1])["width"]


def test_docs(open_story: OpenStory) -> None:
    """資料（カード・ボード・表）でカードを選んでいる（正常系）。"""
    # 準備・実行
    page = open_story("shared-viewswitch--docs")
    group = page.get_by_role("group", name="表示形式")
    # 検証
    expect(group.get_by_role("button")).to_have_text(["カード", "ボード", "表"])
    expect(group.get_by_role("button", name="カード")).to_have_attribute("aria-pressed", "true")


def test_decisions_selected_fill(open_story: OpenStory) -> None:
    """選んでいる形式は `--mantine-color-tab-selected` の面と太字で、選んでいない形式の面と色が違う。選んでいない形式のホバーは `--mantine-color-default` の面にし、選んでいる形式はホバーで変えない（正常系）。"""
    # 準備
    page = open_story("shared-viewswitch--decisions")
    group = page.get_by_role("group", name="表示形式")
    board = group.get_by_role("button", name="ボード")
    table = group.get_by_role("button", name="表")
    background = "e => getComputedStyle(e).backgroundColor"
    selected = cast("object", board.evaluate(background))
    unselected = cast("object", table.evaluate(background))
    # 実行
    table.hover()
    hovered = cast("object", table.evaluate(background))
    board.hover()
    selected_hovered = cast("object", board.evaluate(background))
    # 検証
    assert selected == resolve_color(page, "--mantine-color-tab-selected")
    assert selected != unselected
    assert int(as_str(cast("object", board.evaluate("e => getComputedStyle(e).fontWeight")))) > int(as_str(cast("object", table.evaluate("e => getComputedStyle(e).fontWeight"))))
    assert hovered == resolve_color(page, "--mantine-color-default")
    assert selected_hovered == selected


def test_selected_ring_inside(open_story: OpenStory) -> None:
    """選んでいる形式は影を付けず、選択の色の輪をボタンの内側に収める（正常系）。"""
    # 準備・実行
    page = open_story("shared-viewswitch--docs")
    layers = as_dicts(cast("object", page.get_by_role("group", name="表示形式").get_by_role("button", name="カード").evaluate(SHADOW_LAYERS_JS)))
    # 検証
    assert any(layer["inset"] for layer in layers)
    assert all(as_dict(layer)["inset"] or as_dict(layer)["empty"] for layer in layers)
