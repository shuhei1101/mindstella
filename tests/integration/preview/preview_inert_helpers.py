"""開いているパネルの後ろへフォーカスを移さないことを確認する結合テストが共有する、パネルの開き方と検証。"""

from __future__ import annotations

import re
from typing import Literal, cast

from playwright.sync_api import Locator, Page, expect
from preview_focus_helpers import topbar_button
from preview_spa_helpers import open_spa

# 開くもの（ピン止めしたコメントの一覧を含む左のパネルと、絞り込みのドロワー）
type FrontLayer = Literal["comments", "pinned", "display", "pending", "drawer"]

# 後ろの右のパネル
type BehindPanel = Literal["none", "detail", "rule", "add"]

# 開くトップバーのボタンの名前と、閉じるボタンの名前
FRONT_LAYERS: dict[FrontLayer, tuple[str, str]] = {
    "comments": ("コメント", "コメントの一覧を閉じる"),
    "pinned": ("コメント", "コメントの一覧を閉じる"),
    "display": ("表示の設定", "表示の設定を閉じる"),
    "pending": ("保存待ち", "保存待ちの編集を閉じる"),
    "drawer": ("絞り込み", "絞り込みを閉じる"),
}

# 左のパネルから開いた右のパネルへの、Esc の確認（しない・何も閉じない・続けて左のパネルの中からは前の画面へ戻る）
type EscapeCheck = Literal["unchecked", "kept", "kept_then_left_back"]

# 右のパネルを開いた直後のフォーカスの位置（右のパネルの見出し・左のパネルの中の押した要素）
type OpenedFocus = Literal["heading", "pressed"]

# Esc を押した後に、何も閉じないことを確認するまで待つミリ秒
ESCAPE_WAIT_MS = 300

# ピン止めの切り替えのボタンの名前
PIN_NAME = "ピン止めする（外側を押しても閉じない）"
UNPIN_NAME = "ピン止めを外す（外側を押したら閉じる）"

# 1 周するまでに Tab を押す回数の上限（1 つの画面でフォーカスを受ける部品の数より多くする）
_TAB_LIMIT = 300

# 前に確認した要素の記録を空にする
_RESET_JS = "() => { window.__tabbed = new WeakSet(); }"

# フォーカスがある区画の名前と、同じ要素に戻ったかを返却する
_FOCUSED_JS = """() => {
  let element = document.activeElement;
  if (element === null || element === document.body) return { region: null, repeated: false };
  const host = element;
  while (element.shadowRoot?.activeElement) element = element.shadowRoot.activeElement;
  const repeated = window.__tabbed.has(element);
  window.__tabbed.add(element);
  const tabs = document.querySelector('nav[aria-label="項目の種類"]');
  const region = host.closest('[data-side-panel]') ? 'left'
    : host.closest('[role="dialog"][aria-labelledby="drawer-title"]') ? 'drawer'
    : host.closest('aside') ? 'right'
    : host.closest('main') ? 'main'
    : tabs?.contains(host) ? 'tabs'
    : tabs?.parentElement?.contains(host) ? 'topbar'
    : host.outerHTML.slice(0, 120);
  return { region, repeated };
}"""


def side_panel(page: Page) -> Locator:
    """開いている左のパネルを返却する。"""
    return page.locator("[data-side-panel]")


def filter_drawer(page: Page) -> Locator:
    """絞り込みのドロワーを返却する。"""
    return page.get_by_role("dialog", name="絞り込み")


def tabbed_regions(page: Page) -> set[str]:
    """Tab をフォーカスが 1 周するまで押し、フォーカスが移った区画の名前（left・drawer・right・main・tabs・topbar）を返却する。"""
    page.evaluate(_RESET_JS)
    regions: set[str] = set()
    for _ in range(_TAB_LIMIT):
        page.keyboard.press("Tab")
        focused = cast("dict[str, str | bool | None]", page.evaluate(_FOCUSED_JS))
        # 既に確認した要素へ戻ったら 1 周した
        if focused["repeated"]:
            return regions
        # 文書の端では、フォーカスがどの要素にも無い
        region = focused["region"]
        if isinstance(region, str):
            regions.add(region)
    message = f"Tab を {_TAB_LIMIT} 回押しても 1 周しません: {sorted(regions)}"
    raise AssertionError(message)


def pin_comments(page: Page) -> None:
    """コメントの一覧を開いてピン止めする。"""
    topbar_button(page, "コメント").click()
    page.get_by_role("button", name=PIN_NAME).click()
    expect(page.get_by_role("button", name=UNPIN_NAME)).to_have_attribute("aria-pressed", "true")


def open_front_layer(page: Page, layer: FrontLayer) -> Locator:
    """トップバーのボタンで左のパネルかドロワーを開き、開いた要素を返却する。"""
    if layer == "pinned":
        pin_comments(page)
    else:
        topbar_button(page, FRONT_LAYERS[layer][0]).click()
    opened = filter_drawer(page) if layer == "drawer" else side_panel(page)
    expect(opened).to_be_visible()
    return opened


def open_behind_panel(page: Page, url: str, panel: BehindPanel) -> None:
    """検討事項の画面を開き、後ろになる右のパネルを開く。"""
    match panel:
        case "none":
            open_spa(page, url, "?tab=decisions")
        case "detail":
            open_spa(page, url, "?tab=decisions&id=D-1")
            expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
        case "rule":
            open_spa(page, url, "?tab=decisions&rule=local")
            expect(page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True)).to_be_visible()
        case "add":
            open_spa(page, url, "?tab=decisions")
            page.get_by_role("button", name="検討事項の項目を追加").click()
            expect(page.get_by_role("complementary", name="検討事項を追加")).to_be_visible()


def prepare_front_layer(page: Page, layer: FrontLayer) -> None:
    """ピン止めしたコメントの一覧を開く場合に、先にピン止めして閉じておく。"""
    if layer == "pinned":
        pin_comments(page)
        page.get_by_role("button", name=FRONT_LAYERS[layer][1]).click()
        expect(side_panel(page)).to_have_count(0)


def assert_opened_focus(opened: Locator, pressed: Locator, focus: OpenedFocus) -> None:
    """右のパネルを開いた直後のフォーカスの位置を確認する。"""
    expected = opened.get_by_role("heading", level=2).first if focus == "heading" else pressed
    expect(expected).to_be_focused()


def assert_escape_kept(page: Page, opened: Locator, check: EscapeCheck) -> None:
    """前面の CLAUDE.md のペインを開いている間は、Esc でペインも左のパネルも変わらないことを確認する。"""
    if check == "unchecked":
        return
    url = page.url
    page.keyboard.press("Escape")
    page.wait_for_timeout(ESCAPE_WAIT_MS)
    expect(opened).to_be_visible()
    expect(side_panel(page)).to_be_visible()
    expect(page).to_have_url(url)


def assert_escape_left_back(page: Page, opened: Locator, pressed: Locator, check: EscapeCheck) -> None:
    """CLAUDE.md のペインを再度開き、左のパネルの中を押してから Esc を押すと、左のパネルが前の画面へ戻ることを確認する。"""
    if check != "kept_then_left_back":
        return
    # Tab で 1 周した後のフォーカスが出したツールチップに重ならないように、キーボードで開く
    pressed.focus()
    page.keyboard.press("Enter")
    expect(opened).to_be_visible()
    side_panel(page).get_by_role("heading", level=2).first.click()
    page.keyboard.press("Escape")
    expect(page).not_to_have_url(re.compile(r"[?&](thread|review)="))
    expect(side_panel(page)).to_be_visible()
    expect(opened).to_be_visible()
