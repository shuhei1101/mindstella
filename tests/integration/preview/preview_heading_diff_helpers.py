"""差分の表示の間の見出しの名前とリンクの結合テストが共有する、本文と位置の確認。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, cast

from playwright.sync_api import Locator, Page, expect

from record_write_helpers import write_tool

if TYPE_CHECKING:
    from workspace_fixtures import CallTool, MakeItem, MakeWorkspace

__all__ = [
    "RANGE",
    "RANGE_HEADINGS_AFTER",
    "RANGE_HEADINGS_BEFORE",
    "RANGE_TIMEOUT_MS",
    "REMOVED_HEADING_AFTER",
    "REMOVED_HEADING_BEFORE",
    "assert_heading_at_top",
    "assert_scrolled",
    "build_heading_diff_workspace",
    "heading_targets",
    "range_view",
]

# 範囲の差分を描き終えるまで待つ上限ミリ秒
RANGE_TIMEOUT_MS = 20_000

# 詳細パネルの本文のスクロール領域と、その中の範囲の差分
BODY_AREA = ".panel-body"
RANGE = f"{BODY_AREA} .html-diff-range"

# 本文の区画より長い段落の並び
_LONG = "\n\n".join(f"段落 {number}" for number in range(1, 41))


def _range_body(html: str) -> str:
    """見出し「目的」へのリンク 2 つ・埋め込んだ HTML の範囲・Markdown の見出し「目的」の順に並び、間に長い段落を挟む本文を返却する。"""
    return (
        "[範囲の見出しへ](#目的)\n\n[後ろの見出しへ](#目的-1)\n\n"
        f"{_LONG}\n\n<!-- html -->\n```html\n{html}\n```\n<!-- /html -->\n\n{_LONG}\n\n## 目的\n\n後ろの段落\n\n{_LONG}\n"
    )


# 範囲の 2 つ目の見出し「目的」を削除し、段落を書き換える本文
RANGE_HEADINGS_BEFORE = _range_body("<h3>目的</h3>\n<p>前の段落</p>\n<h3>目的</h3>\n<p>消す段落</p>")
RANGE_HEADINGS_AFTER = _range_body("<h3>目的</h3>\n<p>後の段落</p>")

# 「目的」の前の見出し「付録」と段落を削除する本文
_KEPT = f"## 目的\n\n目的の段落\n\n## 付録\n\n残す段落\n\n{_LONG}\n"
REMOVED_HEADING_BEFORE = f"[付録へ](#付録)\n\n{_LONG}\n\n## 付録\n\n消す段落\n\n{_KEPT}"
REMOVED_HEADING_AFTER = f"[付録へ](#付録)\n\n{_LONG}\n\n{_KEPT}"

# 描画している要素の上端が、本文の区画の上端（`top`。見出しの上の余白を含む）か、区画の中（`inside`）にある
_POSITION_JS = """([areaSelector, targetSelector, place]) => {
    const area = document.querySelector(areaSelector)?.getBoundingClientRect();
    const target = [...document.querySelectorAll(targetSelector)].find((element) => element.getClientRects().length > 0);
    // 詳細パネルか対象をまだ描いていない
    if (area === undefined || target === undefined) return false;
    const offset = target.getBoundingClientRect().top - area.top;
    return offset >= -1 && offset <= (place === 'top' ? 24 : area.height);
}"""

# 見出しのリンクの `h` の値の並び（描画していない見せ方の中の見出しを含む）
_HEADING_TARGETS_JS = "links => links.map((link) => new URLSearchParams(link.getAttribute('href').slice(1)).get('h'))"


def build_heading_diff_workspace(
    make_workspace: MakeWorkspace, make_item: MakeItem, call_tool: CallTool, *, before: str, after: str
) -> str:
    """資料 A-1 を `before` の本文で持ち、まとまり V-1 で `after` へ書き換えたワークスペースの配信の URL を返却する。"""
    root = make_workspace(make_item("A-1"), bodies={"A-1.mark.md": before})
    workspace = str(root)
    updated = write_tool(call_tool, "update", workspace=workspace, id="A-1", item={"body_markdown": after})
    assert updated.is_error is False, updated.text
    committed = call_tool("commit", workspace=workspace, summary="A-1 を直す")
    assert committed.is_error is False, committed.text
    served = call_tool("preview_url", workspace=workspace)
    assert served.is_error is False, served.text
    assert served.data is not None
    return str(served.data["url"])


def range_view(page: Page, name: str) -> Locator:
    """範囲の差分の見せ方のボタンを返却する。"""
    return page.locator(RANGE).get_by_role("group", name="埋め込んだ HTMLの差分の見せ方").get_by_role("button", name=name, exact=True)


def heading_targets(page: Page, links: str) -> list[str]:
    """本文の区画の中の、セレクター links に合う見出しの # のリンクが指す `h` を、文書の順に返却する。"""
    return cast("list[str]", page.locator(f"{BODY_AREA} {links}").evaluate_all(_HEADING_TARGETS_JS))


def _wait_position(page: Page, selector: str, place: Literal["top", "inside"]) -> None:
    """selector の描画している要素が、本文の区画の上端か中に来るまで待つ。"""
    page.wait_for_function(_POSITION_JS, arg=[BODY_AREA, selector, place], timeout=RANGE_TIMEOUT_MS)


def assert_heading_at_top(page: Page, selector: str) -> None:
    """selector の描画している要素が、本文の区画の上端に来ることを確認する（トップバーを覆う全画面でも使用できる）。"""
    _wait_position(page, selector, "top")


def assert_scrolled(page: Page, selector: str, place: Literal["top", "inside"]) -> None:
    """selector の描画している要素が本文の区画の上端か中に来て、トップバーが画面の上端から動かないことを確認する。"""
    _wait_position(page, selector, place)
    topbar = page.get_by_role("banner")
    expect(topbar).to_be_in_viewport(ratio=1)
    box = topbar.bounding_box()
    assert box is not None
    assert box["y"] == 0
