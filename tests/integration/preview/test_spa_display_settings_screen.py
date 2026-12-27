"""画面設計『表示の設定.tsx』の結合テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_escape_helpers import blur_focus
from preview_favorites_helpers import seed_favorites, seed_prefs, workspace_favorites
from preview_spa_helpers import assert_below_topbar, open_spa

from external_source_fixtures import external_item
from integration.server.applied_claude_md_helpers import write_file
from json_values import as_dict, as_list

if TYPE_CHECKING:
    from preview_fixture_types import WriteReviewPreview

    from workspace_fixtures import MakeItem

# パネルを画面いっぱいに出す幅（これ以下）と、画面の高さ
NARROW_SIZE: ViewportSize = {"width": 800, "height": 700}

# 既定が変わった通知を出しておくミリ秒の前後
NOTICE_SHOWN_MS = 5_000
NOTICE_GONE_MS = 2_000

# 端末の保存領域のキー
PREFS_KEY = "mindmap-preview"


def _panel(page: Page) -> Locator:
    """表示の設定のパネルを返却する。"""
    return page.get_by_role("dialog", name="表示の設定")


def _open(page: Page, url: str, search: str = "") -> Page:
    """表示の設定を開いた画面を返却する。"""
    return open_spa(page, url, f"?tab=decisions&panel=display{search}")


def _prefs(page: Page) -> dict[str, object]:
    """端末の保存領域の値を返却する。"""
    return as_dict(cast("object", json.loads(cast("str", page.evaluate(f"localStorage.getItem('{PREFS_KEY}' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : '')) ?? '{{}}'")))))


def _tabs(page: Page) -> list[str]:
    """トップバーのタブを左から順に返却する。"""
    tabs = cast("list[str]", page.eval_on_selector_all('nav[aria-label="項目の種類"] a[data-tab]', "links => links.map(a => a.dataset.tab)"))
    return tabs


def test_heading(page: Page, spa_preview: str) -> None:
    """パネルの見出しは「表示の設定」（正常系）。"""
    # 準備・実行
    _open(page, spa_preview)
    # 検証
    expect(_panel(page).get_by_role("heading", level=2, name="表示の設定")).to_be_visible()


def test_close(page: Page, spa_preview: str) -> None:
    """閉じるボタン・Esc・グレーアウトのどれでもパネルを閉じ、search params から `panel` を除外する（正常系）。"""
    # 準備
    _open(page, spa_preview)
    # 実行
    _panel(page).get_by_role("button", name="表示の設定を閉じる").click()
    # 検証
    expect(_panel(page)).to_have_count(0)
    assert "panel=" not in page.url
    # 実行（Esc）
    _open(page, spa_preview)
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
    # 実行（グレーアウト）
    _open(page, spa_preview)
    page.mouse.click(1200, 400)
    # 検証
    expect(_panel(page)).to_have_count(0)


def test_kinds(page: Page, spa_preview: str) -> None:
    """表示する種類を除外すると端末の保存領域に残してタブから除外し、開いている画面の種類を除外したときは概要へ移す（正常系）。"""
    # 準備
    _open(page, spa_preview)
    # 実行
    _panel(page).get_by_role("checkbox", name="検討事項").click()
    # 検証
    expect(page.get_by_role("navigation", name="項目の種類").get_by_role("link", name="検討事項")).to_have_count(0)
    assert "decisions" not in as_list(_prefs(page).get("kinds") or [])
    assert "tab=decisions" not in page.url


def test_tab_order(page: Page, spa_preview: str) -> None:
    """タブを並べ替えると上書きとして残してタブのバーを描き直し、既定の並びに戻すと上書きを削除する。履歴には追加しない（正常系）。"""
    # 準備
    _open(page, spa_preview)
    before = cast("object", page.evaluate("history.length"))
    handle = _panel(page).get_by_role("button", name="資料の並び順を変更")
    # 実行
    handle.press("ArrowUp")
    # 検証
    expect(_panel(page)).to_contain_text("タブの並び順")
    assert _tabs(page) == ["overview", "docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    assert _prefs(page).get("tabOrder") == ["docs", "decisions", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    # 実行（元の位置に戻す）
    handle.press("ArrowDown")
    # 検証
    expect(_panel(page)).to_contain_text("ワークスペースの既定のまま表示しています。")
    assert _tabs(page) == ["overview", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    assert _prefs(page).get("tabOrder") is None
    assert cast("object", page.evaluate("history.length")) == before


def test_tab_order_when_dragged(page: Page, spa_preview: str) -> None:
    """つまみをドラッグして離すと、その位置へ並べ替える。Esc で取り消すと並びを変えず、パネルも閉じない（正常系）。"""
    # 準備
    _open(page, spa_preview)
    source = _panel(page).get_by_role("button", name="会話ログの並び順を変更").bounding_box()
    target = _panel(page).get_by_role("button", name="検討事項の並び順を変更").bounding_box()
    assert source is not None
    assert target is not None
    x = source["x"] + source["width"] / 2
    # 実行（取り消す）
    page.mouse.move(x, source["y"] + source["height"] / 2)
    page.mouse.down()
    page.mouse.move(x, target["y"] + target["height"] / 2, steps=5)
    expect(page.locator("[data-tab-row=logs][data-dragging]")).to_have_count(1)
    page.keyboard.press("Escape")
    page.mouse.up()
    # 検証
    expect(page.locator("[data-tab-row][data-dragging]")).to_have_count(0)
    expect(_panel(page)).to_be_visible()
    assert _prefs(page).get("tabOrder") is None
    # 実行（離す）
    page.mouse.move(x, source["y"] + source["height"] / 2)
    page.mouse.down()
    page.mouse.move(x, target["y"] + target["height"] / 2, steps=5)
    page.mouse.up()
    # 検証
    expect(_panel(page)).to_contain_text("タブの並び順")
    assert _tabs(page) == ["overview", "logs", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes"]


def test_tab_order_when_reopened(page: Page, spa_preview: str) -> None:
    """並べ替えたタブの並び順は、再読み込みと別のタブで開き直した場合に戻る（正常系）。"""
    # 準備
    expected = ["overview", "logs", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes"]
    _open(page, spa_preview)
    # 実行
    _panel(page).get_by_role("button", name="会話ログの並び順を変更").press("Home")
    expect(_panel(page)).to_contain_text("タブの並び順")
    page.reload()
    # 検証
    expect(_panel(page)).to_contain_text("タブの並び順")
    assert _tabs(page) == expected
    # 実行（別のタブで開き直す）
    other = page.context.new_page()
    open_spa(other, spa_preview)
    # 検証
    assert _tabs(other) == expected


def test_kind_counts(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """資料の件数は外部の資料を除き、外部の行に外部の資料、CLAUDE.md の行に適用されているファイルの件数を出す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("A-1"), make_item("A-2"), external_item("A-3"))
    write_file(root / "CLAUDE.local.md")
    # 実行
    _open(page, url)
    # 検証
    expect(page.locator("[data-tab-row=docs]")).to_contain_text("2")
    expect(page.locator("[data-tab-row=external]")).to_contain_text("1")
    expect(page.locator("[data-tab-row=claude-md] [data-part=count]")).to_have_text("1")


def test_minimap(page: Page, spa_preview: str) -> None:
    """差分のミニマップを表示しないにすると上書きとして残し、表示するに戻すと上書きを削除する（正常系）。"""
    # 準備
    _open(page, spa_preview)
    box = _panel(page).get_by_role("checkbox", name="差分のミニマップ")
    # 実行
    box.click()
    # 検証
    assert _prefs(page).get("minimap") is False
    expect(_panel(page)).to_contain_text("この端末で変えている項目")
    # 実行
    box.click()
    # 検証
    assert _prefs(page).get("minimap") is None


def test_reset(page: Page, spa_preview: str) -> None:
    """「既定に戻す」で個人の上書きを全て削除する（正常系）。"""
    # 準備
    _open(page, spa_preview)
    _panel(page).get_by_role("checkbox", name="タスク").click()
    _panel(page).get_by_role("checkbox", name="セクションの折りたたみ").click()
    # 実行
    _panel(page).get_by_role("button", name="既定に戻す").click()
    # 検証
    prefs = _prefs(page)
    assert prefs.get("kinds") is None
    assert prefs.get("sectionFold") is None
    expect(_panel(page)).to_contain_text("ワークスペースの既定のまま表示しています。")


def test_save_default_opens_confirm(page: Page, spa_preview: str) -> None:
    """「ワークスペースの既定にする」で既定の保存の確認を開く（正常系）。"""
    # 準備
    _open(page, spa_preview)
    _panel(page).get_by_role("checkbox", name="タスク").click()
    # 実行
    _panel(page).get_by_role("button", name="ワークスペースの既定にする").click()
    # 検証
    expect(page.get_by_role("dialog", name="ワークスペースの既定を書き換えますか")).to_be_visible()


def test_defaults_changed_notice(page: Page, spa_preview: str) -> None:
    """他の人が既定を保存すると、画面の下に通知を 6 秒出し、パネルに時刻つきで残す（正常系）。"""
    # 準備
    _open(page, spa_preview)
    workspace_base = cast("object", page.evaluate("location.origin + location.pathname.match(/^\\/w\\/[^/]+\\//)[0]"))
    # 実行（他の人の保存として、既定の書き換えを直に送信する）
    response = page.request.put(f"{workspace_base}api/config/display", data={"visible_kinds": ["decisions", "tasks"]})
    # 検証
    assert response.status == 200
    notice = page.get_by_role("status").filter(has_text="ワークスペースの既定が変わりました。")
    expect(notice).to_be_visible(timeout=10_000)
    expect(_panel(page).locator("[data-part=message]")).to_contain_text("ワークスペースの既定が変わりました（")
    page.wait_for_timeout(NOTICE_SHOWN_MS + NOTICE_GONE_MS)
    expect(notice).to_have_count(0)


def test_defaults_changed_notice_when_own_save(page: Page, spa_preview: str) -> None:
    """自分が既定にした直後の書き換えでは、既定が変わった通知を出さない（正常系）。"""
    # 準備
    _open(page, spa_preview)
    _panel(page).get_by_role("checkbox", name="タスク").click()
    _panel(page).get_by_role("button", name="ワークスペースの既定にする").click()
    # 実行
    page.get_by_role("dialog", name="ワークスペースの既定を書き換えますか").get_by_role("button", name="保存する").click()
    # 検証
    expect(_panel(page).locator("[data-part=message]")).to_contain_text("ワークスペースの既定にしました（")
    page.wait_for_timeout(NOTICE_GONE_MS)
    expect(page.get_by_role("status").filter(has_text="ワークスペースの既定が変わりました。")).to_have_count(0)


def test_workspace_settings(page: Page, spa_preview: str) -> None:
    """「設定を編集する」でパネルを閉じて設定の画面を開く（正常系）。"""
    # 準備
    _open(page, spa_preview)
    # 実行
    _panel(page).get_by_role("button", name="設定を編集する").click()
    # 検証
    page.wait_for_url("**tab=settings**")
    expect(_panel(page)).to_have_count(0)
    expect(page.get_by_role("heading", name="設定", level=1)).to_be_visible()


def test_scrim(page: Page, spa_preview: str) -> None:
    """幅 901px 以上はパネル以外をグレーアウトし、幅 900px 以下はグレーアウトせずパネルを画面の幅いっぱいに出す（正常系）。"""
    # 準備・実行
    _open(page, spa_preview)
    # 検証
    expect(page.locator("[data-scrim]")).to_be_visible()
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    # 検証
    expect(page.locator("[data-scrim]")).to_be_hidden()
    box = _panel(page).bounding_box()
    assert box is not None
    assert box["width"] == NARROW_SIZE["width"]

# ─── パネルの上端（トップバーの下） ───


@pytest.mark.parametrize(
    "size",
    [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_panel_below_topbar(page: Page, spa_preview: str, size: ViewportSize) -> None:
    """パネルはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    _open(page, spa_preview)
    # 検証
    assert_below_topbar(page, _panel(page))


def test_scrim_below_topbar(page: Page, spa_preview: str) -> None:
    """幅 901px 以上のグレーアウトはトップバーとタブを覆わず、その下端から画面の下端まで出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 800})
    # 実行
    _open(page, spa_preview)
    # 検証
    assert_below_topbar(page, page.locator("[data-scrim]"))


def test_single_key_shortcuts(page: Page, spa_preview: str) -> None:
    """区画「キーボード」の「1 文字のショートカットを使用する」は既定で付き、オフにすると保存領域に上書きを残し、変えている項目に「1 文字のショートカット」を出す（正常系）。"""
    # 準備
    _open(page, spa_preview)
    checkbox = _panel(page).get_by_role("group", name="キーボード").get_by_role("checkbox", name="1 文字のショートカットを使用する")
    expect(checkbox).to_be_checked()
    # 実行
    checkbox.uncheck()
    # 検証
    expect(checkbox).not_to_be_checked()
    assert _prefs(page).get("singleKeyShortcuts") is False
    expect(_panel(page)).to_contain_text("1 文字のショートカット")
    # 実行（既定に戻す）
    _panel(page).get_by_role("button", name="既定に戻す").click()
    # 検証
    expect(checkbox).to_be_checked()


def test_favorites_section(page: Page, spa_preview: str) -> None:
    """区画「お気に入り」の 2 つのチェックを切り替えると保存領域が上書きを持ち、変えている項目に名前を出す（正常系）。"""
    # 準備
    _open(page, spa_preview)
    section = _panel(page).get_by_role("group", name="お気に入り")
    first = section.get_by_role("checkbox", name="お気に入りを一番上にする")
    only = section.get_by_role("checkbox", name="お気に入りだけを表示する")
    expect(first).to_be_checked()
    expect(only).not_to_be_checked()
    # 実行
    first.click()
    only.click()
    # 検証
    assert _prefs(page).get("favoritesFirst") is False
    assert _prefs(page).get("favoritesOnly") is True
    expect(_panel(page)).to_contain_text("お気に入りだけを表示する")
    expect(_panel(page).get_by_role("button", name="既定に戻す")).to_be_visible()


def test_favorites_reset_keeps_registration(page: Page, spa_preview: str) -> None:
    """「既定に戻す」はお気に入りの 2 つの上書きを削除し、お気に入りの登録は残す（正常系）。"""
    # 準備
    seed_favorites(spa_preview, ["D-1"])
    seed_prefs(page, {"favoritesFirst": False, "favoritesOnly": True})
    _open(page, spa_preview)
    # 実行
    _panel(page).get_by_role("button", name="既定に戻す").click()
    # 検証
    prefs = _prefs(page)
    assert prefs.get("favoritesFirst") is None
    assert prefs.get("favoritesOnly") is None
    assert workspace_favorites(page) == ["D-1"]


def test_body_padding_when_narrow(page: Page, spa_preview: str) -> None:
    """幅 900px 以下では、本文の領域の左右の余白を 24px にする（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 390, "height": 844})
    # 実行
    _open(page, spa_preview)
    padding = cast("object", _panel(page).locator("div:has(> [data-part=wrap])").evaluate("(e) => [getComputedStyle(e).paddingLeft, getComputedStyle(e).paddingRight]"))
    # 検証
    assert padding == ["24px", "24px"]


def test_close_tooltip(page: Page, spa_preview: str) -> None:
    """閉じるボタンのツールチップは「閉じる（Esc）」（正常系）。"""
    # 準備・実行
    _open(page, spa_preview)
    # 検証
    expect(_panel(page).get_by_role("button", name="表示の設定を閉じる")).to_have_attribute("data-tooltip", "閉じる（Esc）")


def test_escape_when_focus_outside(page: Page, spa_preview: str) -> None:
    """フォーカスがパネルの外にあっても、表示の設定のみを開いている間の Esc でパネルを閉じる（正常系）。"""
    # 準備
    _open(page, spa_preview)
    blur_focus(page)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_panel(page)).to_have_count(0)
