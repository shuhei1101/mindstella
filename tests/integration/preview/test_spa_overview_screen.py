"""画面設計『概要.tsx』（React のプレビューの概要。タイルの項目 ID で要素を引く）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast
from urllib.parse import parse_qsl, urlsplit

import pytest
from playwright.sync_api import Page, expect
from preview_a11y_checks import axe_rule_results
from preview_body_scroll_helpers import (
    MAIN_AREA,
    SCROLLABLE_REGION_RULE,
    assert_focus_outline_inside,
    assert_scrollable_at_top,
    assert_scrolls_to_end,
    block_web_fonts,
    open_settings_screen,
    scroll_area_to,
    tab_to,
    wait_area_scrolled,
)
from preview_edit_helpers import edit_edits, edit_items
from preview_record_id_helpers import LINKED_TITLE, TARGET_TITLE, assert_described, assert_tip
from preview_spa_helpers import open_spa, wcag_violations

from json_values import as_strs
from workspace_fixtures import ADOPTED_OPTIONS, MakeEdit, MakeItem, MakePost, MakeThread

if TYPE_CHECKING:
    from collections.abc import Callable

    from preview_fixture_types import WritePreview, WriteReviewPreview, WriteSamplePreview

# 概要のタイルの項目 ID
TILE_IDS = ("tile-unread", "tile-open", "tile-review", "tile-docs")

# React の画面へ移るのを待つ上限ミリ秒
NAVIGATE_TIMEOUT_MS = 15_000

# タイルの見出しの右の「すべて表示」（項目の行は data-id を持つ）
SHOW_ALL = "> div > button"

# トップバーのタブのバー
TABBAR = 'nav[aria-label="項目の種類"]'

# 検討事項・タスク・資料を表示しない種類の既定
KINDS_WITHOUT_DECISIONS_TASKS_DOCS = ["research", "terms", "notes", "logs"]

# 端末の保存領域（`mindmap-preview:{workspace}`）の表示する種類の上書きを書き込む
SAVE_KINDS_SCRIPT = """(kinds) => {
    const key = `mindmap-preview:${decodeURIComponent(location.pathname.split("/")[2])}`;
    const saved = JSON.parse(localStorage.getItem(key) ?? "{}");
    localStorage.setItem(key, JSON.stringify({ ...saved, kinds }));
}"""

# 窓・本文の区画のスクロールの大きさと、本文を一番下までスクロールした後のトップバーとタブのバーの位置を読み込む
REGION_JS = """() => {
    const main = document.querySelector('main#main');
    main.scrollTop = main.scrollHeight;
    const header = document.querySelector('header').getBoundingClientRect();
    const tabs = document.querySelector('nav[aria-label="項目の種類"]').getBoundingClientRect();
    return {
        pageFits: document.documentElement.scrollHeight <= innerHeight && document.documentElement.scrollWidth <= innerWidth,
        mainScrolls: main.scrollHeight > main.clientHeight,
        headerTop: header.top,
        tabsBottomInView: tabs.bottom <= innerHeight,
    };
}"""


def _spa_search(page: Page) -> dict[str, str]:
    """React の画面へ移るのを待ち、URL の search の引数を返却する。"""
    page.wait_for_url("**/w/*/?*tab=*", timeout=NAVIGATE_TIMEOUT_MS)
    return dict(parse_qsl(urlsplit(page.url).query))


def _tile_ids(page: Page, tile_id: str) -> list[str]:
    """タイルに並んでいる行の ID を上から返却する。"""
    return as_strs(cast("object", page.eval_on_selector_all(f"#{tile_id} button[data-id]", "b => b.map(x => x.dataset.id)")))


@pytest.fixture
def served_unread_threads(
    write_review_preview: WriteReviewPreview,
    make_item: MakeItem,
    make_post: MakePost,
    make_thread: MakeThread,
) -> str:
    """AI の書き込みが未読のオープンの TH-1（古い）・TH-2（新規の）・既読の TH-3・未読のクローズの TH-4 を持つワークスペースの配信の URL を返却する。"""
    url, _ = write_review_preview(
        make_item("D-1"),
        threads=(
            make_thread(
                "TH-1",
                make_post("TH-1-1", read=True, created="2026-10-12T01:00:00+00:00"),
                make_post("TH-1-2", author="ai", seen=False, created="2026-10-12T02:00:00+00:00"),
                summary="古い未読",
            ),
            make_thread(
                "TH-2",
                make_post("TH-2-1", author="ai", seen=False, created="2026-10-12T05:00:00+00:00"),
                summary="新しい未読",
            ),
            make_thread(
                "TH-3",
                make_post("TH-3-1", author="ai", created="2026-10-12T06:00:00+00:00"),
                summary="既読",
            ),
            make_thread(
                "TH-4",
                make_post("TH-4-1", author="ai", seen=False, created="2026-10-12T07:00:00+00:00"),
                status="closed",
                summary="未読のクローズ",
            ),
        ),
    )
    return url


def _texts(page: Page, selector: str) -> list[str]:
    """セレクタに該当する要素の文字を上から返却する。"""
    return as_strs(cast("object", page.eval_on_selector_all(selector, "els => els.map(e => e.textContent)")))


def test_tiles_are_laid_out(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """4 つのタイルが項目 ID で引け、概要の題名が h1 になる（正常系）。"""
    # 準備
    url = write_sample_preview()
    # 実行
    open_spa(page, url)
    # 検証
    for tile_id in TILE_IDS:
        assert page.locator(f"#{tile_id}").count() == 1
    assert page.inner_text("main h1") == "要件出しのスキル mindmap を設計する"


def test_topbar(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """トップバーに題名・概要と表示する種類のタブと件数を出し、概要を選んだ見た目にする（正常系）。"""
    # 準備
    url = write_sample_preview()
    # 実行
    open_spa(page, url)
    # 検証
    assert page.get_attribute("header span[title]", "title") == "要件出しのスキル mindmap を設計する"
    tabs = cast("object", page.eval_on_selector_all(f"{TABBAR} a", "links => links.map(a => a.dataset.tab)"))
    assert tabs == ["overview", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    # CLAUDE.md の件数は、一覧の応答の後に出る
    page.locator(f'{TABBAR} a[data-tab="claude-md"] > span').wait_for()
    counts = cast("object", page.eval_on_selector_all(
        f"{TABBAR} a[data-tab] > span", "spans => spans.map(s => s.closest('a').dataset.tab + ':' + s.textContent)"
    ))
    assert counts == ["decisions:5", "docs:2", "external:0", "claude-md:0", "tasks:3", "research:1", "terms:1", "notes:1", "logs:1"]
    assert page.get_attribute(f'{TABBAR} a[data-tab="overview"]', "aria-current") == "page"


def test_topbar_tab_opens_screen(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """タブを押すと、その種類の画面を開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    page.click(f'{TABBAR} a[data-tab="tasks"]')
    # 検証
    assert _spa_search(page) == {"tab": "tasks"}


def test_topbar_search_opens_dialog(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """トップバーの検索の起点を押すと、SPA の中で全体の検索を開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    page.get_by_role("button", name="すべての項目を検索").click()
    # 検証
    expect(page.get_by_role("dialog", name="すべての項目を検索")).to_be_visible()
    assert cast("object", page.evaluate("location.pathname + location.search")) == f"{urlsplit(url).path.rsplit('/', 1)[0]}/?search=1"


def test_topbar_theme(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """ライト / ダークを SPA の中で切り替え、今の画面と同じ端末の保存領域に残す（正常系）。"""
    # 準備
    url = write_sample_preview()
    page.emulate_media(color_scheme="light")
    open_spa(page, url)
    # 実行
    page.click('header button[aria-label="ダークに切り替え"]')
    page.reload()
    page.wait_for_selector("#tile-open")
    # 検証
    assert cast("object", page.evaluate("document.documentElement.dataset.theme")) == "dark"
    assert cast("object", page.evaluate("JSON.parse(localStorage.getItem('mindmap-preview' + (location.pathname.split('/')[1] === 'w' ? ':' + decodeURIComponent(location.pathname.split('/')[2]) : ''))).theme")) == "dark"
    assert page.locator('header button[aria-label="ライトに切り替え"]').count() == 1


def test_unread_tile(served_unread_threads: str, page: Page) -> None:
    """未読の AI の書き込みを持つオープンのスレッドを新しい順に並べ、押すとコメントの一覧でそのスレッドを開く（正常系）。"""
    # 準備
    open_spa(page, served_unread_threads)
    page.wait_for_selector("#tile-unread button[data-id]")
    # 実行
    count = page.inner_text("#tile-unread > p:first-of-type")
    ids = _tile_ids(page, "tile-unread")
    first = page.inner_text('#tile-unread button[data-id="TH-2"]')
    page.click('#tile-unread button[data-id="TH-1"]')
    # 検証
    assert count == "2"
    assert ids == ["TH-2", "TH-1"]
    assert first == "TH-2 新しい未読"
    page.wait_for_url("**thread=TH-1**", timeout=NAVIGATE_TIMEOUT_MS)
    assert dict(parse_qsl(urlsplit(page.url).query)) == {"panel": "comments", "thread": "TH-1"}


def test_unread_tile_show_all(served_unread_threads: str, page: Page) -> None:
    """未読の AI の書き込みのすべて表示で、コメントの一覧を開く（正常系）。"""
    # 準備
    open_spa(page, served_unread_threads)
    page.wait_for_selector(f"#tile-unread {SHOW_ALL}")
    # 実行
    label = page.inner_text(f"#tile-unread {SHOW_ALL}")
    page.click(f"#tile-unread {SHOW_ALL}")
    # 検証
    assert label == "すべて表示（2 件）"
    page.wait_for_url("**panel=comments**", timeout=NAVIGATE_TIMEOUT_MS)
    assert "thread" not in dict(parse_qsl(urlsplit(page.url).query))
    expect(page.get_by_role("dialog", name="コメント")).to_be_visible()


def test_open_tile(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """未決定の検討事項の件数と名前を ID の順に並べ、押すと詳細パネルを開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    count = page.inner_text("#tile-open > p:first-of-type")
    ids = _tile_ids(page, "tile-open")
    page.click('#tile-open button[data-id="D-5"]')
    # 検証
    assert count == "2"
    assert ids == ["D-2", "D-5"]
    assert _spa_search(page) == {"tab": "decisions", "id": "D-5"}
    assert page.get_by_role("complementary", name="詳細").get_by_role("heading", level=2).inner_text() == "D-5の題"


@pytest.mark.parametrize(
    ("tile_id", "expected"),
    [
        pytest.param("tile-open", {"tab": "decisions", "view": "table", "f.status": "未決定"}, id="open"),
        pytest.param("tile-review", {"tab": "decisions", "view": "table", "f.status": "要見直し"}, id="review"),
    ],
)
def test_decision_tiles_show_all(
    write_sample_preview: WriteSamplePreview, page: Page, tile_id: str, expected: dict[str, str]
) -> None:
    """すべて表示で、検討事項の表をタイルの状態で絞って開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    page.click(f"#{tile_id} {SHOW_ALL}")
    # 検証
    assert _spa_search(page) == expected


def test_review_tile(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """要見直しの検討事項の件数と名前を出し、押すと詳細パネルを開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    count = page.inner_text("#tile-review > p:first-of-type")
    ids = _tile_ids(page, "tile-review")
    page.click('#tile-review button[data-id="D-3"]')
    # 検証
    assert count == "1"
    assert ids == ["D-3"]
    assert _spa_search(page) == {"tab": "decisions", "id": "D-3"}


def test_docs_tile(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """確認中の資料の件数と名前を出し、「すべて表示」で資料を 状態 = 確認中 で絞ってカードで開く（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", status="確認中"),
        make_item("A-2", status="下書き"),
        make_item("A-3", status="確認中"),
        bodies={"A-1.mark.md": "本文\n", "A-2.mark.md": "本文\n", "A-3.mark.md": "本文\n"},
    )
    open_spa(page, url)
    # 実行
    count = page.inner_text("#tile-docs > p:first-of-type")
    ids = _tile_ids(page, "tile-docs")
    page.click(f"#tile-docs {SHOW_ALL}")
    # 検証
    assert count == "2"
    assert ids == ["A-1", "A-3"]
    assert _spa_search(page) == {"tab": "docs", "view": "cards", "f.status": "確認中"}


def test_docs_tile_open(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """確認中の資料の行を押すと、資料の詳細パネルを開く（正常系）。"""
    # 準備
    url = write_preview(make_item("A-1", status="確認中"), bodies={"A-1.mark.md": "本文\n"})
    open_spa(page, url)
    # 実行
    page.click('#tile-docs button[data-id="A-1"]')
    # 検証
    assert _spa_search(page) == {"tab": "docs", "id": "A-1"}


def test_description(
    write_preview: WritePreview,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    page: Page,
) -> None:
    """設定の話し合いの概要を題名の上に出す（正常系）。"""
    # 準備
    description = "スキル mindmap の記録の形とプレビューの画面を、作り始められるところまで決める話し合い。"
    url = write_preview(make_item("D-1"), settings={**valid_settings, "description": description})
    # 実行
    open_spa(page, url)
    # 検証
    assert page.inner_text("#overview-description") == description
    assert _texts(page, "main#main header > *") == [description, "要件出しのスキル mindmap を設計する"]


def test_description_when_missing(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """話し合いの概要が無い設定では、行を出さず題名がそのまま上に来る（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1"))
    # 実行
    open_spa(page, url)
    # 検証
    assert page.locator("#overview-description").count() == 0
    assert _texts(page, "main#main header > *") == ["要件出しのスキル mindmap を設計する"]


def test_small_tiles_when_empty(write_preview: WritePreview, make_item: MakeItem, page: Page) -> None:
    """該当する項目が無いタイルは 0 件と「〇〇はありません。」を出し、「すべて表示」を配置しない（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", status="決定済み", options=ADOPTED_OPTIONS))
    # 実行
    open_spa(page, url)
    page.wait_for_selector("#tile-unread")
    # 検証
    empty_texts = {
        "tile-unread": "未読の AI の書き込みはありません。",
        "tile-open": "未決定の検討事項はありません。",
        "tile-review": "要見直しの検討事項はありません。",
        "tile-docs": "確認中の資料はありません。",
    }
    for tile_id, text in empty_texts.items():
        assert page.inner_text(f"#{tile_id} > p:first-of-type") == "0"
        assert text in page.inner_text(f"#{tile_id}")
        assert page.locator(f"#{tile_id} {SHOW_ALL}").count() == 0


def test_hidden_kinds_keep_tiles(
    write_preview: WritePreview,
    sample_items: list[dict[str, object]],
    sample_settings: dict[str, object],
    sample_bodies: dict[str, str],
    page: Page,
) -> None:
    """表示しない種類のタイルは残し、その種類の画面へ移る「すべて表示」だけを除外する（正常系）。"""
    # 準備
    settings = {**sample_settings, "display": {"visible_kinds": KINDS_WITHOUT_DECISIONS_TASKS_DOCS}}
    url = write_preview(*sample_items, settings=settings, bodies=sample_bodies)
    # 実行
    open_spa(page, url)
    # 検証
    assert page.inner_text("#tile-review > p:first-of-type") == "1"
    assert page.locator('#tile-review button[data-id="D-3"]').count() == 1
    assert page.locator('#tile-open button[data-id="D-2"]').count() == 1
    for tile_id in ("tile-open", "tile-review"):
        assert page.locator(f"#{tile_id} {SHOW_ALL}").count() == 0
    assert page.locator(f'{TABBAR} a[data-tab="decisions"]').count() == 0


@pytest.mark.parametrize(
    ("visible_kinds", "kinds", "tabs", "open_show_all"),
    [
        pytest.param(
            None,
            ["tasks", "research", "docs", "terms", "notes", "logs"],
            ["overview", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"],
            0,
            id="override_hides",
        ),
        pytest.param(
            KINDS_WITHOUT_DECISIONS_TASKS_DOCS,
            ["decisions", "research", "terms", "notes", "logs"],
            ["overview", "decisions", "claude-md", "research", "terms", "notes", "logs"],
            1,
            id="override_wins_over_default",
        ),
    ],
)
def test_kinds_override(
    write_preview: WritePreview,
    sample_items: list[dict[str, object]],
    sample_settings: dict[str, object],
    page: Page,
    visible_kinds: list[str] | None,
    kinds: list[str],
    tabs: list[str],
    open_show_all: int,
) -> None:
    """端末に保存した表示する種類の上書きを読み込み、タブとタイルの「すべて表示」をワークスペースの既定より優先して上書きの種類に従わせる（正常系）。"""
    # 準備
    settings = sample_settings if visible_kinds is None else {**sample_settings, "display": {"visible_kinds": visible_kinds}}
    url = write_preview(*sample_items, settings=settings)
    page.goto(url)
    page.evaluate(SAVE_KINDS_SCRIPT, kinds)
    # 実行
    open_spa(page, url)
    # 検証
    assert cast("object", page.eval_on_selector_all(f"{TABBAR} a", "links => links.map(a => a.dataset.tab)")) == tabs
    assert page.locator(f"#tile-open {SHOW_ALL}").count() == open_show_all

def test_region(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """ページ全体はスクロールせず、タイルは領域の中で縦にスクロールし、バーは見えたまま（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    page.set_viewport_size({"width": 1280, "height": 520})
    page.wait_for_function("innerHeight === 520")
    # 実行
    metrics = cast("object", page.evaluate(REGION_JS))
    # 検証
    assert metrics == {"pageFits": True, "mainScrolls": True, "headerTop": 0, "tabsBottomInView": True}


def test_region_keyboard_when_empty(write_preview: WritePreview, page: Page) -> None:
    """全てのタイルが 0 件でも、タブの帯の次に Tab で領域へ移り、キーボードで末尾までスクロールでき、axe の `scrollable-region-focusable` に該当しない（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 300})
    open_spa(page, write_preview())
    region = page.get_by_role("main", name="概要")
    expect(page.locator("#tile-docs")).to_be_attached()
    # 実行
    tab_to(page, region)
    # 検証
    assert_focus_outline_inside(region)
    assert_scrolls_to_end(page, region)
    assert axe_rule_results(page, MAIN_AREA, SCROLLABLE_REGION_RULE)["violations"] == []
    # 実行（1 つ前の要素へ戻る）
    page.keyboard.press("Shift+Tab")
    # 検証
    expect(page.locator(f"{TABBAR} :focus")).to_have_count(1)


def test_fit_smallest(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """幅 320px でページが横にスクロールせず、「すべて表示」が表示幅の中にある（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    page.set_viewport_size({"width": 320, "height": 568})
    page.wait_for_function("innerWidth === 320")
    # 検証
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True
    link = page.locator(f"#tile-open {SHOW_ALL}").bounding_box()
    assert link is not None
    assert link["x"] >= 0
    assert link["x"] + link["width"] <= 320


def test_topbar_pending(
    write_edit_preview: WriteReviewPreview, make_item: MakeItem, make_edit: MakeEdit, page: Page
) -> None:
    """トップバーに保存待ちのボタンを出し、溜めた件数を見せる。押すと概要を開く（正常系）。"""
    # 準備
    url, _ = write_edit_preview(*edit_items(make_item, "D"), edits=edit_edits(make_edit, "D"))
    open_spa(page, url)
    # 実行
    label = page.get_attribute('header button[aria-label^="保存待ち"]', "aria-label")
    page.click('header button[aria-label^="保存待ち"]')
    # 検証
    assert label == "保存待ち（3 件）"
    page.wait_for_url("**panel=pending*", timeout=NAVIGATE_TIMEOUT_MS)
    assert page.get_by_role("complementary", name="保存待ちの編集").is_visible()


def test_topbar_pending_hidden_when_nothing(write_edit_preview: WriteReviewPreview, make_item: MakeItem, page: Page) -> None:
    """保存待ちの編集が 0 件のときは、保存待ちのボタンを出さない（正常系）。"""
    # 準備
    url, _ = write_edit_preview(make_item("D-1"))
    # 実行
    open_spa(page, url)
    # 検証
    assert page.locator('header button[aria-label^="保存待ち"]').count() == 0


def test_topbar_comments(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """コメントのボタンを出し、押すと SPA の中でコメントの一覧を開く（正常系）。"""
    # 準備
    url = write_sample_preview()
    open_spa(page, url)
    # 実行
    label = page.get_attribute('header button[aria-label^="コメント"]', "aria-label")
    page.click('header button[aria-label^="コメント"]')
    # 検証
    assert label == "コメント（レビュー中 0 件）"
    page.wait_for_url("**panel=comments**")
    expect(page.get_by_role("dialog", name="コメント")).to_be_visible()


def test_diff_marks_not_shown(write_sample_preview: WriteSamplePreview, page: Page) -> None:
    """差分の表示を React へ移すまで、トップバーに変更履歴の札とタイルの項目の差分のマーカーを出さない（正常系）。"""
    # 準備
    url = write_sample_preview()
    # 実行
    open_spa(page, url)
    # 検証
    assert page.locator('header button[aria-label="差分の表示をやめる"]').count() == 0
    assert page.locator(TABBAR).get_by_text("新規・変更・削除した項目があります", exact=True).count() == 0


@pytest.mark.parametrize("color_scheme", [pytest.param("light", id="light"), pytest.param("dark", id="dark")])
def test_wcag(write_sample_preview: WriteSamplePreview, page: Page, color_scheme: Literal["light", "dark"]) -> None:
    """ライトとダークのどちらでも、概要の画面全体に WCAG 2.1 の A・AA の違反が無い（正常系）。"""
    # 準備
    url = write_sample_preview()
    page.emulate_media(color_scheme=color_scheme)
    open_spa(page, url)
    page.wait_for_selector("#tile-docs")
    # 実行
    violations = wcag_violations(page)
    # 検証
    assert violations == []


def test_tile_row_id_markers(page: Page, write_preview: WritePreview, make_item: MakeItem) -> None:
    """タイルの行のタイトルの中の記録にある D-1 をマーカーにし、乗せるとツールチップを出し、行のボタンの aria-describedby で読み上げる（正常系）。"""
    # 準備
    url = write_preview(make_item("D-1", title=TARGET_TITLE, status="未決定"), make_item("D-2", title=LINKED_TITLE, status="未決定"))
    open_spa(page, url)
    row = page.locator("#tile-open button[data-id='D-2']")
    marker = row.locator("[data-record-id='D-1']")
    # 実行
    marker.hover()
    # 検証
    expect(row.locator("[data-record-id='D-99'], a")).to_have_count(0)
    assert_tip(page)
    assert_described(page, row)


def test_topbar_history_unread(write_history_preview: WriteReviewPreview, page: Page) -> None:
    """トップバーの変更履歴のボタンに、端末の保存領域の既読に無いまとまりの件数を出す（正常系）。"""
    # 準備
    url, _ = write_history_preview()
    # 実行
    open_spa(page, url)
    # 検証
    history = page.locator("header button[aria-label^=変更履歴]")
    expect(history).to_have_attribute("aria-label", "変更履歴（未読 2 件）")
    expect(history).to_have_text("2")


def _open_settings_and_back(page: Page) -> None:
    """設定の画面を開き、ブラウザの戻るで概要へ戻る。"""
    open_settings_screen(page)
    page.go_back()


def _open_settings_and_close(page: Page) -> None:
    """設定の画面を開き、「閉じる」で概要へ戻る。"""
    open_settings_screen(page)
    page.get_by_role("button", name="閉じる", exact=True).click()


def _reload(page: Page) -> None:
    """画面を再読み込みする。"""
    page.reload()


@pytest.mark.parametrize(
    "leave_and_return",
    [
        pytest.param(_open_settings_and_back, id="back"),
        pytest.param(_open_settings_and_close, id="close"),
        pytest.param(_reload, id="reload"),
    ],
)
def test_region_retained_state(page: Page, spa_preview: str, leave_and_return: Callable[[Page], None]) -> None:
    """画面の領域のスクロール位置を、戻る・設定の画面の「閉じる」・再読み込みの後に戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 420})
    block_web_fonts(page)
    open_spa(page, spa_preview)
    scroll_area_to(page, MAIN_AREA, 60)
    # 実行
    leave_and_return(page)
    # 検証
    expect(page.locator("#tile-open")).to_be_visible()
    wait_area_scrolled(page, MAIN_AREA, 60)


def _press_overview_tab(page: Page) -> None:
    """タブのバーから概要を開く。"""
    page.locator(TABBAR).locator("[data-tab=overview]").click()


def _press_close(page: Page) -> None:
    """設定の画面の「閉じる」を押す。"""
    page.get_by_role("button", name="閉じる", exact=True).click()


@pytest.mark.parametrize("move", [pytest.param(_press_overview_tab, id="tab"), pytest.param(_press_close, id="close-opened-by-url")])
def test_region_reset(page: Page, spa_preview: str, move: Callable[[Page], None]) -> None:
    """設定の画面の URL を直接開いてスクロールした後に、タブのバーか「閉じる」で概要を開くと、先頭から表示する（正常系）。"""
    # 準備（「閉じる」が画面に入ったままの位置にし、クリックの前に画面を動かさせない）
    page.set_viewport_size({"width": 1280, "height": 420})
    open_spa(page, spa_preview, "?tab=settings")
    scroll_area_to(page, MAIN_AREA, 20)
    # 実行
    move(page)
    # 検証
    expect(page.locator("#tile-open")).to_be_visible()
    assert_scrollable_at_top(page, MAIN_AREA, 20)
