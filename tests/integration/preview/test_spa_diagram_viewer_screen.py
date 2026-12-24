"""画面設計『図の拡大.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_spa_helpers import open_spa

from json_values import as_dict, as_dicts, as_float

if TYPE_CHECKING:
    from preview_fixture_types import WritePreview, WriteReviewPreview

    from workspace_fixtures import MakeItem

# 図の拡大の窓の内側の余白と枠線（px。`<mdmark-map>` の下端から窓の下端まで）
WINDOW_PADDING_PX = 17

# 要素の位置を比べるときに許可するずれ（px。小数の丸め）
BOX_TOLERANCE_PX = 2

# mdmark の map の倍率のボタン（文字が倍率）
ZOOM_SELECTOR = "mdmark-map .mdmark-diagram-zoom"

# mdmark の map の図を動かす領域
VIEWPORT_SELECTOR = "mdmark-map .mdmark-diagram-viewport"

# ドラッグで動かす前に拡大するホイールの量（px。負の値で拡大）
ZOOM_IN_WHEEL_PX = -600

# 背景をドラッグする量（px）
DRAG_PX = 40

# fixture `viewer` の図（`;` で区切る 1 行の書き方）と、そのノードの数
ONE_LINE_DIAGRAM = "```mermaid\nflowchart LR; A-->B\n```\n"
ONE_LINE_NODES = 2

# 図のノード
NODE_SELECTOR = "mdmark-map .mdmark-diagram-node"

# 縦に長い図（20 個のノードを上から下へつなぐ）
TALL_DIAGRAM = "```mermaid\nflowchart TB\n" + "\n".join(f"  N{index}[手順 {index}] --> N{index + 1}[手順 {index + 1}]" for index in range(1, 20)) + "\n```\n"


# グループ「受付」とノードを持つフローチャート
GROUP_DIAGRAM = "```mermaid\nflowchart LR\n  subgraph G1[受付]\n    A[開始] --> B[確認]\n  end\n  B --> C[終了]\n```\n"

# 再生の帯を持つシーケンス図
SEQUENCE_DIAGRAM = "```mermaid\nsequenceDiagram\n  A->>B: 依頼\n  B->>A: 返答\n```\n"


@pytest.fixture
def viewer(page: Page, write_preview: WritePreview, make_item: MakeItem) -> Locator:
    """本文の図を拡大して開き、図の拡大のモーダルを返却する。"""
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": ONE_LINE_DIAGRAM})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for()
    page.get_by_role("button", name="図を拡大表示").click()
    return page.get_by_role("dialog", name="図の拡大")


def test_fits_on_open(viewer: Locator) -> None:
    """開いた直後に `<mdmark-map>` を窓の高さいっぱいに広げ、本文の図のノードを全て描いて倍率を出す（正常系）。"""
    # 準備・実行・検証
    expect(viewer.locator(NODE_SELECTOR)).to_have_count(ONE_LINE_NODES)
    expect(viewer.locator(ZOOM_SELECTOR)).to_have_text(re.compile(r"^\d+%$"))
    frame = viewer.bounding_box()
    box = viewer.locator("mdmark-map").bounding_box()
    assert frame is not None
    assert box is not None
    assert (frame["y"] + frame["height"]) - (box["y"] + box["height"]) <= WINDOW_PADDING_PX + BOX_TOLERANCE_PX


def test_fits_on_open_when_tall(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """縦に長い図は、縦に送らずに全てのノードが窓の中に収まる倍率で描く（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": TALL_DIAGRAM})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 実行
    page.get_by_role("button", name="図を拡大表示").click()
    dialog = page.get_by_role("dialog", name="図の拡大")
    nodes = dialog.locator(NODE_SELECTOR)
    expect(nodes).to_have_count(20)
    # 検証
    area = dialog.locator(VIEWPORT_SELECTOR).bounding_box()
    assert area is not None
    for box in as_dicts(cast("object", nodes.evaluate_all("nodes => nodes.map((node) => { const r = node.getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; })"))):
        assert as_float(box["top"]) >= area["y"] - BOX_TOLERANCE_PX
        assert as_float(box["bottom"]) <= area["y"] + area["height"] + BOX_TOLERANCE_PX


def test_raw_shows_source(viewer: Locator) -> None:
    """Raw で図の代わりに記法を出す（正常系）。"""
    raw = viewer.get_by_role("button", name="Raw")
    raw.click()
    expect(raw).to_have_attribute("aria-pressed", "true")
    expect(viewer.get_by_role("region", name="図の記法")).to_contain_text("A-->B")


def test_outside_closes(page: Page, viewer: Locator) -> None:
    """外側の幕を押すと閉じ、図の拡大を開いたボタンへフォーカスを戻す（正常系）。"""
    # 実行（窓の端から 24px の余白の中＝外側の幕を押す）
    page.mouse.click(OUTSIDE_POINT_PX, OUTSIDE_POINT_PX)
    # 検証
    expect(page.get_by_role("dialog", name="図の拡大")).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    expect(page.get_by_role("button", name="図を拡大表示")).to_be_focused()


# ─── 画面設計の要素の確認項目 ───

# 図を描き終わるまで待つ上限ミリ秒
DIAGRAM_TIMEOUT_MS = 20_000

# 図の拡大の窓と、ブラウザの窓の端との余白（px。画面設計『図の拡大』の「図の拡大の窓」）
WINDOW_MARGIN_PX = 24

# 外側の幕を押す位置（窓の左上から、余白の中に入る px）
OUTSIDE_POINT_PX = 8

# 狭い幅の画面の大きさ
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}


def _margins(page: Page, dialog: Locator) -> dict[str, float]:
    """図の拡大の窓と、ブラウザの窓の端との上下左右の余白を返却する。"""
    box = dialog.bounding_box()
    size = page.viewport_size
    assert box is not None
    assert size is not None
    return {
        "top": box["y"],
        "left": box["x"],
        "right": size["width"] - (box["x"] + box["width"]),
        "bottom": size["height"] - (box["y"] + box["height"]),
    }


def test_no_back_button(viewer: Locator) -> None:
    """「本文へ戻る」のボタンを配置しない（正常系）。"""
    # 検証
    expect(viewer.get_by_role("button", name="本文へ戻る")).to_have_count(0)


def test_window_margin(page: Page, viewer: Locator) -> None:
    """1280x800 の窓で、図の拡大の窓は上下左右に 24px の余白を空けて重なる（正常系）。"""
    # 準備・実行
    page.set_viewport_size({"width": 1280, "height": 800})
    page.wait_for_function("innerWidth === 1280")
    # 検証
    assert _margins(page, viewer) == dict.fromkeys(("top", "left", "right", "bottom"), WINDOW_MARGIN_PX)


def test_window_margin_when_narrow(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """幅 390px でも余白は 24px で、外側の幕を押すと閉じる（正常系）。"""
    # 準備
    page.set_viewport_size(NARROW_SIZE)
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": "```mermaid\nflowchart LR; A-->B\n```\n"})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    page.get_by_role("button", name="図を拡大表示").click()
    dialog = page.get_by_role("dialog", name="図の拡大")
    # 実行
    margins = _margins(page, dialog)
    page.mouse.click(OUTSIDE_POINT_PX, OUTSIDE_POINT_PX)
    # 検証
    assert margins == dict.fromkeys(("top", "left", "right", "bottom"), WINDOW_MARGIN_PX)
    expect(dialog).to_have_count(0)


def test_diff_visible(page: Page, write_history_preview: WriteReviewPreview) -> None:
    """差分の表示の間で図の記法が変わったときは、mdmark が図に差分の色を付けて凡例を並べ、詳細パネルの凡例は重ねない（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    open_spa(page, url, "?tab=decisions&id=D-1&diff=V-2")
    page.locator("figure.diagram.df-colored").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    # 実行
    page.get_by_role("button", name="図を拡大表示").click()
    dialog = page.get_by_role("dialog", name="図の拡大")
    # 検証
    expect(dialog.locator("mdmark-map .mdmark-diagram-node.map-change-added")).to_have_count(1)
    expect(dialog.locator("mdmark-map .mdmark-diagram-legend-change")).not_to_have_count(0)
    expect(dialog.locator(".df-legend")).to_have_count(0)


def test_diff_hidden(viewer: Locator) -> None:
    """差分の表示でないときは、図の差分の色と差分の凡例を出さない（正常系）。"""
    # 準備・実行・検証
    expect(viewer.locator(NODE_SELECTOR)).to_have_count(ONE_LINE_NODES)
    expect(viewer.locator(".map-change-added, .map-change-removed")).to_have_count(0)
    expect(viewer.locator(".mdmark-diagram-legend-change, .df-legend")).to_have_count(0)


def test_raw_label(viewer: Locator) -> None:
    """Raw のボタンの文言は「Raw」で、押した状態を `aria-pressed` で伝える（正常系）。"""
    # 準備・実行
    raw = viewer.get_by_role("button", name="Raw")
    # 検証
    expect(raw).to_have_text("Raw")
    expect(raw).to_have_attribute("aria-pressed", "false")


def test_raw_visible(viewer: Locator) -> None:
    """Raw のボタンは常に上のバーに配置する（正常系）。"""
    # 準備・実行・検証
    expect(viewer.get_by_role("button", name="Raw")).to_be_visible()


def test_source_visible(viewer: Locator) -> None:
    """記法は Raw を押している間だけ出し、もう一度押すと図へ戻る（正常系）。"""
    # 準備
    raw = viewer.get_by_role("button", name="Raw")
    region = viewer.get_by_role("region", name="図の記法")
    expect(region).to_have_count(0)
    # 実行
    raw.click()
    expect(region).to_be_visible()
    raw.click()
    # 検証
    expect(region).to_have_count(0)
    expect(viewer.locator(NODE_SELECTOR)).to_have_count(ONE_LINE_NODES)


# 倍率のボタンの文字を数で返却する
_PERCENT_JS = """(dialog) => parseInt(dialog.querySelector('mdmark-map .mdmark-diagram-zoom').textContent, 10)"""

# 図を載せる要素の左上（px）を返却する
_STAGE_JS = """(dialog) => {
    const box = dialog.querySelector('mdmark-map .mdmark-diagram-stage').getBoundingClientRect();
    return { x: box.left, y: box.top };
}"""


def test_wheel_zooms(page: Page, viewer: Locator) -> None:
    """図の上でホイールを回すと拡大し、逆に回すと縮小する（正常系）。"""
    # 準備
    expect(viewer.locator(ZOOM_SELECTOR)).to_have_text(re.compile(r"\d+%"))
    before = as_float(cast("object", viewer.evaluate(_PERCENT_JS)))
    box = viewer.locator(VIEWPORT_SELECTOR).bounding_box()
    assert box is not None
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    # 実行
    page.mouse.wheel(0, -300)
    page.wait_for_function(f"parseInt(document.querySelector('{ZOOM_SELECTOR}').textContent, 10) > {before}")
    zoomed_in = as_float(cast("object", viewer.evaluate(_PERCENT_JS)))
    page.mouse.wheel(0, 600)
    page.wait_for_function(f"parseInt(document.querySelector('{ZOOM_SELECTOR}').textContent, 10) < {zoomed_in}")
    # 検証
    assert zoomed_in > before
    assert as_float(cast("object", viewer.evaluate(_PERCENT_JS))) < zoomed_in


def test_background_drag_moves(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """拡大して窓からはみ出した図は、背景をドラッグすると動く（正常系）。"""
    # 準備（全体が窓に収まる間は動かさないため、縦に長い図をホイールで拡大してから動かす）
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": TALL_DIAGRAM})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for(timeout=DIAGRAM_TIMEOUT_MS)
    page.get_by_role("button", name="図を拡大表示").click()
    viewer = page.get_by_role("dialog", name="図の拡大")
    expect(viewer.locator("mdmark-map .mdmark-diagram-node")).to_have_count(20)
    area = viewer.locator(VIEWPORT_SELECTOR).bounding_box()
    assert area is not None
    page.mouse.move(area["x"] + area["width"] / 2, area["y"] + area["height"] / 2)
    page.mouse.wheel(0, ZOOM_IN_WHEEL_PX)
    expect(viewer.locator(ZOOM_SELECTOR)).not_to_have_text("100%")
    before = as_dict(cast("object", viewer.evaluate(_STAGE_JS)))
    # 実行（図の外部の背景の左下を押して上へ動かす）
    start_x = area["x"] + 16
    start_y = area["y"] + area["height"] - 32
    page.mouse.move(start_x, start_y)
    page.mouse.down()
    page.mouse.move(start_x, start_y - DRAG_PX, steps=5)
    page.mouse.up()
    after = as_dict(cast("object", viewer.evaluate(_STAGE_JS)))
    # 検証
    assert abs(as_float(after["y"]) - as_float(before["y"]) + DRAG_PX) <= BOX_TOLERANCE_PX


def test_escape_closes(page: Page, viewer: Locator) -> None:
    """Esc で図の拡大を閉じ、詳細パネルは開いたまま（正常系）。"""
    # 準備・実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.get_by_role("dialog", name="図の拡大")).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()


@pytest.fixture
def sequence_viewer(page: Page, write_preview: WritePreview, make_item: MakeItem) -> Locator:
    """本文のシーケンス図を拡大して開き、mdmark の図を描いた図の拡大のモーダルを返却する。"""
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": SEQUENCE_DIAGRAM})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for()
    page.get_by_role("button", name="図を拡大表示").click()
    viewer = page.get_by_role("dialog", name="図の拡大")
    viewer.locator("mdmark-map .map-band").wait_for()
    return viewer


def test_escape_when_export_menu_open(page: Page, sequence_viewer: Locator) -> None:
    """図の書き出しのメニューを開いている間の Esc はメニューのみを閉じ、次の Esc で図の拡大を閉じる（正常系）。"""
    # 準備
    sequence_viewer.get_by_role("button", name="表示の操作を開く").click()
    sequence_viewer.get_by_role("button", name="図を書き出す").click()
    menu = sequence_viewer.locator(".mdmark-diagram-export:not([hidden])")
    expect(menu).to_have_count(1)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(menu).to_have_count(0)
    expect(sequence_viewer).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(sequence_viewer).to_have_count(0)


def test_escape_when_steps_playing(page: Page, sequence_viewer: Locator) -> None:
    """再生の帯にフォーカスがあり手順を表示している間の Esc は手順の表示のみを終え、次の Esc で図の拡大を閉じる（正常系）。"""
    # 準備
    sequence_viewer.get_by_role("button", name="次のメッセージ").click()
    playing = sequence_viewer.locator(".map-band:not(.is-idle)")
    expect(playing).to_have_count(1)
    sequence_viewer.locator(".map-band-steps").focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(playing).to_have_count(0)
    expect(sequence_viewer).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(sequence_viewer).to_have_count(0)


@pytest.fixture
def group_viewer(page: Page, write_preview: WritePreview, make_item: MakeItem) -> Locator:
    """本文のグループを持つフローチャートを拡大して開き、mdmark の図を描いた図の拡大のモーダルを返却する。"""
    url = write_preview(make_item("D-1", title="図", status="未決定", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": GROUP_DIAGRAM})
    open_spa(page, url, "?tab=decisions&id=D-1")
    page.locator(".mermaid svg").wait_for()
    page.get_by_role("button", name="図を拡大表示").click()
    viewer = page.get_by_role("dialog", name="図の拡大")
    viewer.locator("mdmark-map .mdmark-diagram-node-hit").first.wait_for()
    return viewer


def test_escape_when_node_selected(page: Page, group_viewer: Locator) -> None:
    """図の項目を選択していてフォーカスが図の中にある間の Esc は選択の解除のみをし、次の Esc で図の拡大を閉じる（正常系）。"""
    # 準備
    group_viewer.locator(".mdmark-diagram-node-hit").first.focus()
    page.keyboard.press("Enter")
    selected = group_viewer.locator(".mdmark-diagram [data-selected], .mdmark-diagram .is-selected")
    expect(selected).to_have_count(1)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(selected).to_have_count(0)
    expect(group_viewer).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(group_viewer).to_have_count(0)


def test_escape_when_group_entered(page: Page, group_viewer: Locator) -> None:
    """図のグループの中を表示していてフォーカスが図の中にある間の Esc はグループの外へ戻るのみで、次の Esc で図の拡大を閉じる（正常系）。"""
    # 準備
    group_viewer.get_by_role("button", name="受付の中へ入る").click()
    back = group_viewer.locator("[data-tool=back]:not(:disabled)")
    expect(back).to_have_count(1)
    group_viewer.locator(".mdmark-diagram-viewport").focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(back).to_have_count(0)
    expect(group_viewer).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(group_viewer).to_have_count(0)
