"""画面設計『CLAUDE.md の一覧』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect
from preview_body_scroll_helpers import open_settings_screen, scroll_area_to, wait_area_scrolled
from preview_library_helpers import loading_text
from preview_pending_helpers import assert_waiting, hold_requests, settled_width
from preview_spa_helpers import open_spa

from integration.server.applied_claude_md_helpers import (
    file_at,
    link_file,
    list_files,
    target_of,
    write_file,
    write_imports,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from playwright.sync_api import Route
    from preview_fixture_types import WriteReviewPreview

    from integration.server.applied_claude_md_helpers import HomeServer
    from workspace_fixtures import MakeEdit, MakeItem, MakeWorkspace, WriteEdits

# 一覧を開く search と、一覧の行
LIST_SEARCH = "?tab=claude-md"
ROWS = "button[data-claude-md]"

# 一覧のスクロール領域
LIST_AREA = "div:has(> section[aria-labelledby^='claude-md-'])"

# 一覧の取得のみに一致する URL（本文の取得は `/{id}` が続く）
LIST_URL = "**/api/claude-md"

# 一覧を取得できない場合に出す文と、「再試行」のボタン
LIST_FAILED_TEXT = "CLAUDE.md の一覧を読み込めませんでした。"
RETRY_BUTTON = "button[data-focus='claude-md-retry']"

# 取得の失敗と、書き換えの通知を待つ上限（ミリ秒）
WAIT_MS = 10_000

# 画面の大きさ
WIDE_SIZE: ViewportSize = {"width": 1280, "height": 800}
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 押せる高さの下限（px）
ROW_MIN_HEIGHT_PX = 44


def _row(page: Page, file_id: object) -> Locator:
    """`id` のファイルの行を返却する。"""
    return page.locator(f"button[data-claude-md='{file_id}']")


def _pane(page: Page) -> Locator:
    """CLAUDE.md のペインを返却する。"""
    return page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True)


def _release(page: Page, held: list[Route]) -> None:
    """止めていた一覧の取得を、サーバーへ引き渡す。"""
    page.unroute(LIST_URL, held.append)
    for route in held:
        route.continue_()


def test_heading_label(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """画面の見出し（h1）を「CLAUDE.md」にし、タブを開いている見た目にする（正常系）。"""
    # 準備
    url, _root = write_review_preview(make_item("D-1"))
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    expect(page.get_by_role("heading", level=1)).to_have_text("CLAUDE.md")
    expect(page.locator("nav[aria-label=項目の種類] a[aria-current=page]")).to_have_attribute("data-tab", "claude-md")


def test_scope_headings(page: Page, make_workspace: MakeWorkspace, home_server: HomeServer) -> None:
    """適用範囲の見出しを、作業フォルダに近い順に、ファイルがある範囲のみ出す（正常系）。"""
    # 準備
    root = make_workspace(name="home/upper/ws")
    write_file(root.parent / "CLAUDE.md")
    write_file(home_server.home / ".claude" / "CLAUDE.md")
    url = home_server.serve(root)
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    expect(page.locator("main#main").get_by_role("heading", level=2)).to_have_text(["ワークスペース", "上のフォルダ", "ユーザー"])
    expect(page.locator("section[aria-labelledby=claude-md-workspace]").locator(ROWS)).to_have_count(2)
    expect(page.locator("section[aria-labelledby=claude-md-ancestor]").locator(ROWS)).to_have_count(1)
    expect(page.locator("section[aria-labelledby=claude-md-user]").locator(ROWS)).to_have_count(1)


def test_row_opens_pane(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """行を押すとペインにそのファイルを開いて行を選んだ状態にし、別の行を押すと中身を替え、再読み込みの後も保つ（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.md", "- 共通の決まり\n")
    write_file(root / "CLAUDE.local.md", "- 手元の決まり\n")
    open_spa(page, url, LIST_SEARCH)
    # 実行
    _row(page, "workspace").click()
    # 検証
    expect(_pane(page).locator(".md")).to_contain_text("共通の決まり")
    expect(_row(page, "workspace")).to_have_attribute("aria-current", "true")
    # 実行（別の行を押す）
    _row(page, "local").click()
    # 検証
    expect(_pane(page).locator(".md")).to_contain_text("手元の決まり")
    expect(page.locator(f"{ROWS}[aria-current]")).to_have_attribute("data-claude-md", "local")
    # 実行（再読み込みする）
    page.reload()
    # 検証
    expect(_pane(page).locator(".md")).to_contain_text("手元の決まり")
    expect(_row(page, "local")).to_have_attribute("aria-current", "true")
    # 実行（ペインを閉じる）
    _pane(page).get_by_role("button", name="CLAUDE.local.md を閉じる").click()
    # 検証
    expect(page.locator(f"{ROWS}[aria-current]")).to_have_count(0)


def test_imported_rows(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """取り込むファイルは取り込み元のすぐ下に、深さに応じて字下げし、「取り込み」の札を付ける（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md", "@first.md\n\n@third.md\n")
    write_file(root / "first.md", "@second.md\n")
    write_file(root / "second.md")
    write_file(root / "third.md")
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    rows = page.locator(ROWS)
    expect(rows).to_have_count(5)
    names = [re.compile(rf"{re.escape(name)}") for name in ("CLAUDE.local.md", "first.md", "second.md", "third.md", "CLAUDE.md")]
    expect(rows).to_have_text(names)
    depths = cast("object", rows.evaluate_all("(rows) => rows.map((row) => row.dataset.depth)"))
    assert depths == ["0", "1", "2", "1", "0"]
    padding = cast("list[float]", rows.evaluate_all("(rows) => rows.map((row) => parseFloat(getComputedStyle(row).paddingLeft))"))
    assert padding[0] < padding[1] < padding[2]
    assert padding[1] == padding[3]
    expect(rows.filter(has_text="取り込み")).to_have_count(3)
    expect(rows.first.get_by_text("取り込み", exact=True)).to_have_count(0)


def test_paths_visible(page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """絶対パスの全文をファイル名を強調して出し、リンクの場合のみ「リンク先」に実体のパスを出す（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")
    real = write_file(tmp_path / "originals" / "rules.md")
    link_file(root / "CLAUDE.md", real)
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    local, workspace = _row(page, "local"), _row(page, "workspace")
    expect(local.get_by_text(f"{root}/CLAUDE.local.md", exact=True)).to_be_visible()
    expect(local.locator("[data-emphasized]")).to_have_text("CLAUDE.local.md")
    expect(local.get_by_text("リンク先", exact=True)).to_have_count(0)
    expect(workspace.get_by_text(f"{root}/CLAUDE.md", exact=True)).to_be_visible()
    expect(workspace.get_by_text("リンク先", exact=True)).to_be_visible()
    expect(workspace.get_by_text(str(real), exact=True)).to_be_visible()


def test_missing_label(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """直下の 2 つのファイルは、無い場合も「未作成」の札を付けた行で出し、押すと設定の方法を案内する（正常系）。"""
    # 準備
    page.set_viewport_size(WIDE_SIZE)
    url, _root = write_review_preview(make_item("D-1"))
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    expect(page.locator(ROWS)).to_have_count(2)
    expect(page.locator(ROWS).filter(has_text="未作成")).to_have_count(2)
    # 実行（直下の CLAUDE.md の行を押す）
    _row(page, "workspace").click()
    # 検証
    expect(_pane(page)).to_contain_text("まだ配置されていません。")


def test_pending_mark(
    page: Page, tmp_path: Path, write_review_preview: WriteReviewPreview, write_edits: WriteEdits, make_item: MakeItem, make_edit: MakeEdit
) -> None:
    """保存待ちの編集があるファイルの行のみにマーカーを出し、書き込めない編集は警告のマーカーにする（正常系）。"""
    # 準備（溜めた後に、上のフォルダの CLAUDE.md が書き換わっている）
    page.set_viewport_size(WIDE_SIZE)
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")
    path = write_file(tmp_path / "CLAUDE.md", "- 書き換えた決まり\n")
    write_edits(
        root,
        make_edit(
            "E-1", target=target_of(path), key="body", value="- 新しい決まり\n", before="- 決まり\n", base=None, file={"real_path": str(path)}
        ),
    )
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    row = _row(page, file_at(list_files(url), path)["id"])
    expect(row.locator("[data-kind=pending]")).to_be_visible()
    expect(page.locator(f"{ROWS} [data-kind]")).to_have_count(1)
    # 実行（まとめて保存し、パネルを閉じる）
    page.get_by_role("button", name=re.compile("^保存待ち")).click()
    panel = page.get_by_role("complementary", name="保存待ちの編集")
    panel.get_by_role("button", name="まとめて保存する").click()
    expect(panel.get_by_role("alert")).to_be_visible()
    # 検証
    expect(row.locator("[data-kind=blocked]")).to_have_count(1)


def _broken_link(path: Path) -> None:
    """リンク先の無いリンクにする。"""
    link_file(path, path.parent / "missing.md")


def _no_read(path: Path) -> None:
    """参照する権限の無いファイルにする。"""
    write_file(path).chmod(0o200)


def _not_utf8(path: Path) -> None:
    """UTF-8 でないバイト列のファイルにする。"""
    path.write_bytes(b"\xff\xfe\x00broken")


def _folder(path: Path) -> None:
    """フォルダにする。"""
    path.mkdir()


@pytest.mark.parametrize(
    ("place", "reason"),
    [
        pytest.param(_broken_link, "リンク先のファイルがありません。", id="broken-link"),
        pytest.param(_no_read, "ファイルを参照する権限がありません。", id="permission"),
        pytest.param(_not_utf8, "文字コードが UTF-8 ではないため、読み込めません。", id="not-utf8"),
        pytest.param(_folder, "通常のファイルではないため、読み込めません。", id="folder"),
    ],
)
@pytest.mark.usefixtures("lock_files")
def test_unreadable_reason(
    page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, place: Callable[[Path], None], reason: str
) -> None:
    """参照できないファイルの行に理由を出し、ほかの行には出さない（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")
    place(root / "CLAUDE.md")
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    expect(_row(page, "workspace")).to_contain_text(reason)
    expect(_row(page, "local")).to_have_text(f"{root}/CLAUDE.local.md")


def test_scroll_restored(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """縦のスクロール位置を、タブを移って戻った場合・戻る・進むで戻った場合・再読み込みした場合に戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1280, "height": 420})
    url, root = write_review_preview(make_item("D-1"))
    write_imports(root, 30)
    # 「進む」で一覧に戻れるよう、概要を開いてから一覧を開く
    open_spa(page, url)
    open_spa(page, url, LIST_SEARCH)
    scroll_area_to(page, LIST_AREA, 300)
    tabs = page.get_by_role("navigation", name="項目の種類")
    # 実行（検討事項へ移って戻る）
    tabs.locator("[data-tab=decisions]").click()
    expect(page.locator("main#main")).to_contain_text("D-1の題")
    tabs.locator("[data-tab=claude-md]").click()
    # 検証
    wait_area_scrolled(page, LIST_AREA, 300)
    # 実行（設定の画面を開いて、ブラウザの戻るで戻る）
    open_settings_screen(page)
    page.go_back()
    # 検証
    wait_area_scrolled(page, LIST_AREA, 300)
    # 実行（概要まで戻り、ブラウザの進むで戻る）
    page.go_back()
    expect(page.locator("#tile-open")).to_be_visible()
    page.go_forward()
    # 検証
    wait_area_scrolled(page, LIST_AREA, 300)
    # 実行（再読み込みする）
    page.reload()
    # 検証
    wait_area_scrolled(page, LIST_AREA, 300)


@pytest.mark.parametrize("size", [pytest.param(WIDE_SIZE, id="w1280"), pytest.param(NARROW_SIZE, id="w390")])
def test_layout(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem, size: ViewportSize) -> None:
    """行の高さを 44px 以上にし、長いパスは折り返して全文を出し、幅によらず横にスクロールさせない（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    url, root = write_review_preview(make_item("D-1"))
    path = write_file(root / ("long-folder-name-" * 12) / "rules.md")
    write_file(root / "CLAUDE.local.md", f"@{path.relative_to(root)}\n")
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    expect(page.locator(ROWS).get_by_text(str(path), exact=True)).to_be_visible()
    heights = cast("list[float]", page.locator(ROWS).evaluate_all("(rows) => rows.map((row) => row.getBoundingClientRect().height)"))
    assert min(heights) >= ROW_MIN_HEIGHT_PX
    assert cast("object", page.eval_on_selector(LIST_AREA, "(area) => area.scrollWidth <= area.clientWidth")) is True
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True


def test_loading_visible(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """一覧の応答を待つ間は、1 秒を超えたら一覧の代わりに読み込み中の表示を出し、応答の後に一覧へ替える（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")
    held: list[Route] = []
    page.route(LIST_URL, held.append)
    # 実行
    open_spa(page, url, LIST_SEARCH)
    # 検証
    loading = page.locator("main#main").get_by_role("status").filter(has_text=loading_text("CLAUDE.md の一覧"))
    expect(loading).to_be_visible()
    expect(page.locator(ROWS)).to_have_count(0)
    # 実行（止めていた要求を、サーバーへ引き渡す）
    _release(page, held)
    # 検証
    expect(_row(page, "local")).to_be_visible()
    expect(loading).to_have_count(0)


def test_retry(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """一覧を取得できなければ知らせと「再試行」を出し、応答を待つ間は知らせを残したまま押せなくし、1 秒を超えたら回るマーカーを出す（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")

    def _fail(route: Route) -> None:
        """一覧の取得に 500 を返却する。"""
        route.fulfill(status=500, json={"detail": "一覧を取得できません"})

    page.route(LIST_URL, _fail)
    open_spa(page, url, LIST_SEARCH)
    notice = page.locator("main#main").get_by_role("alert")
    expect(notice).to_contain_text(LIST_FAILED_TEXT, timeout=WAIT_MS)
    # 実行（応答を止めて再試行する）
    retry = page.locator(RETRY_BUTTON)
    width = settled_width(retry)
    page.unroute(LIST_URL, _fail)
    held = hold_requests(page, LIST_URL, "GET")
    retry.click()
    # 検証
    assert_waiting(page, retry, held, width)
    expect(notice).to_contain_text(LIST_FAILED_TEXT)
    # 実行（要求をサーバーへ引き渡す）
    held.release()
    # 検証
    expect(_row(page, "local")).to_be_visible()
    expect(notice).to_have_count(0)


def test_list_kept_when_refetch_fails(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """取得した後の再取得に失敗した場合は、取得済みの一覧を出し続ける（異常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1"))
    write_file(root / "CLAUDE.local.md")
    open_spa(page, url, LIST_SEARCH)
    expect(_row(page, "local")).to_be_visible()
    failed: list[str] = []

    def _fail(route: Route) -> None:
        """一覧の取得に 500 を返却し、要求を記録する。"""
        failed.append(route.request.url)
        route.fulfill(status=500, json={"detail": "一覧を取得できません"})

    page.route(LIST_URL, _fail)
    # 実行（ファイルを書き換え、一覧を再取得させる）
    with page.expect_response(LIST_URL, timeout=WAIT_MS):
        write_file(root / "CLAUDE.local.md", "- 書き換えた決まり\n")
    # 検証
    assert failed != []
    expect(_row(page, "local")).to_be_visible()
    expect(page.get_by_text(LIST_FAILED_TEXT)).to_have_count(0)
