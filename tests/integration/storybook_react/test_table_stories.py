"""部品設計『表.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, expect

from json_values import as_dict, as_dicts, as_float, as_list, as_strs

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態
STATES = (
    "shared-table--default",
    "shared-table--sorted-asc",
    "shared-table--sorted-desc",
    "shared-table--filtered",
    "shared-table--pinned",
    "shared-table--long-title",
    "shared-table--no-match",
    "shared-table--columns-popover",
    "shared-table--marked",
    "shared-table--text-filtered",
    "shared-table--commented",
    "shared-table--withdrawn",
    "shared-table--tag-match-any",
    "shared-table--selectable-tags",
    "shared-table--tag-expr",
    "shared-table--datetime-columns",
    "shared-table--sorted-by-updated-desc",
    "shared-table--title-id-markers",
    "shared-table--favorite-column",
    "shared-table--favorite-column-sorted-asc",
    "shared-table--favorite-column-sorted-desc",
    "shared-table--chosen",
    "shared-table--selected",
    "shared-table--selected-pinned",
    "shared-table--scrolled-rows",
    "shared-table--scrolled-columns",
    "shared-table--pinned-resized",
    "shared-table--marked-out-of-view",
)

# 位置の比べで許可する差（px）
TOLERANCE_PX = 2

# 行の ID を上から返却する
_ROW_IDS_JS = (
    """() => [...document.querySelectorAll('tbody tr[data-id]')].map((row) => row.dataset.id)"""
)


# 行の中のボタン（タグ・星・タイトル）を中心の位置で分け、隠れる位置にある数と、そのうち手前に出ている数、隠れない位置で手前に無い数を返却する
_OVERLAP_JS = """() => {
  const head = document.querySelector('#storybook-root thead').getBoundingClientRect();
  const area = document.querySelector('#storybook-root table').parentElement.getBoundingClientRect();
  const counts = { hidden: 0, over: 0, blocked: 0 };
  for (const button of document.querySelectorAll('#storybook-root tbody td button')) {
    const box = button.getBoundingClientRect();
    const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
    if (y < area.top || y > Math.min(area.bottom, innerHeight) || x < area.left || x > area.right) continue;
    const pinned = button.closest('td').hasAttribute('data-pinned') ? [] : [...button.closest('tr').querySelectorAll('td[data-pinned]')];
    const covered = y < head.bottom || pinned.some((cell) => {
      const { left, right } = cell.getBoundingClientRect();
      return x > left && x < right;
    });
    const front = button.contains(document.elementFromPoint(x, y));
    if (covered) counts.hidden += 1;
    if (covered && front) counts.over += 1;
    if (!covered && !front) counts.blocked += 1;
  }
  return counts;
}"""


def _title_marks(page: Page, row_id: str) -> list[str]:
    """行のタイトルの右に並ぶマーカーの読み上げ（札の文字・`title`）を左から返却する。"""
    return as_strs(cast("object", page.locator(
        f"tr[data-id='{row_id}'] td button[data-id='{row_id}'] ~ span"
    ).evaluate_all("marks => marks.map((m) => m.getAttribute('title') ?? m.textContent.trim())")))


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_default(open_story: OpenStory) -> None:
    """並べ替えのマーカーは見出しにホバーかフォーカスしたときだけ出し、チップの行の右端に「列の表示」を配置して表との間を 12px 空ける（正常系）。"""
    # 準備
    page = open_story("shared-table--default")
    header = page.get_by_role("columnheader", name="タイトル")
    arrow = header.locator("button[data-sort] svg")
    # 実行
    hidden = cast("object", arrow.evaluate("e => getComputedStyle(e).opacity"))
    header.hover()
    shown = cast("object", arrow.evaluate("e => getComputedStyle(e).opacity"))
    columns = page.get_by_role("button", name="列の表示").bounding_box()
    table = page.locator("#storybook-root table").bounding_box()
    # 検証（並べ替えはどの列にも掛けていない）
    assert page.locator("th[aria-sort=none]").count() == 4
    assert (hidden, shown) == ("0", "1")
    # 検証（列の表示のボタンと表の間）
    assert columns is not None
    assert table is not None
    assert abs(table["y"] - (columns["y"] + columns["height"]) - 12) <= TOLERANCE_PX + 1
    # 検証（行のタイトルはボタンで、記録の順に並ぶ）
    assert cast("object", page.evaluate(_ROW_IDS_JS)) == ["D-1", "D-2", "D-3", "D-4"]
    expect(page.get_by_role("button", name="プレビューの画面の分け方")).to_be_visible()


def test_sorted_asc(open_story: OpenStory) -> None:
    """タイトルで昇順。向きの矢印を出して `aria-sort="ascending"`、行をタイトルの昇順に並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--sorted-asc")
    header = page.get_by_role("columnheader", name="タイトル")
    # 検証
    expect(header).to_have_attribute("aria-sort", "ascending")
    assert (
        cast("object", header.locator("button[data-sort] svg").evaluate("e => getComputedStyle(e).opacity")) == "1"
    )
    assert cast("object", page.evaluate(_ROW_IDS_JS)) == ["D-4", "D-2", "D-1", "D-3"]


def test_sorted_desc(open_story: OpenStory) -> None:
    """タイトルで降順。`aria-sort="descending"` で、行をタイトルの降順に並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--sorted-desc")
    # 検証
    expect(page.get_by_role("columnheader", name="タイトル")).to_have_attribute(
        "aria-sort", "descending"
    )
    assert cast("object", page.evaluate(_ROW_IDS_JS)) == ["D-3", "D-1", "D-2", "D-4"]


def test_filtered(open_story: OpenStory) -> None:
    """確信度 = 高で絞り込み中。チップと「すべて解除」を並べ、列の見出しには並べ替えとピン留めだけを配置する（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--filtered")
    # 検証
    expect(page.get_by_text("確度: 高")).to_be_visible()
    expect(page.get_by_role("button", name="確度: 高 の条件を解除")).to_be_visible()
    expect(page.get_by_role("button", name="すべて解除")).to_be_visible()
    assert cast("object", page.evaluate(_ROW_IDS_JS)) == ["D-1", "D-3"]
    assert cast("object", page.get_by_role("columnheader", name="確度").locator("button").evaluate_all(
        "buttons => buttons.map((b) => b.dataset.sort ? 'sort' : 'pin')"
    )) == ["sort", "pin"]


def test_pinned(open_story: OpenStory) -> None:
    """ID の列までピン留め。押した列のボタンだけが押された見た目で、固定した列の境に影（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--pinned")
    cell = page.locator("tr[data-id='D-1'] td").first
    # 検証
    expect(page.get_by_role("button", name="IDまで固定")).to_have_attribute("aria-pressed", "true")
    assert page.locator("button[data-pin][aria-pressed=true]").count() == 1
    assert cast("object", cell.evaluate("e => getComputedStyle(e).position")) == "sticky"
    assert cast("object", cell.evaluate("e => getComputedStyle(e).boxShadow")) != "none"
    assert (
        cast("object", page.locator("tr[data-id='D-1'] td").nth(1).evaluate("e => getComputedStyle(e).position"))
        != "sticky"
    )


def test_long_title(open_story: OpenStory) -> None:
    """長いタイトル。タイトルの列は折り返し、ほかの列は 1 行のまま崩れない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--long-title")
    page.set_viewport_size({"width": 720, "height": 800})
    cells = page.locator("tr[data-id='D-5'] td")
    title = cells.nth(1).locator("button").bounding_box()
    line_height = (
        as_float(cast("object", cells.nth(1).locator("button").evaluate("e => parseFloat(getComputedStyle(e).lineHeight)")))
    )
    # 検証（タイトルは 2 行以上に折り返し、ほかの列は 1 行のまま）
    assert title is not None
    assert title["height"] > line_height * 1.5
    assert cast("object", cells.nth(2).evaluate("e => getComputedStyle(e).whiteSpace")) == "nowrap"
    assert cast("object", cells.nth(0).evaluate("e => getComputedStyle(e).whiteSpace")) == "nowrap"


def test_no_match(open_story: OpenStory) -> None:
    """該当なし（ピン留め中）。表の場所に該当なしと次の操作を書き込み、横にスクロールしても文言は表のブロックの左に留める（正常系）。"""
    # 準備
    page = open_story("shared-table--no-match")
    message = page.locator("[data-no-match]")
    page.set_viewport_size({"width": 320, "height": 600})
    before = message.bounding_box()
    # 実行
    page.locator("#storybook-root table").evaluate(
        "t => { t.parentElement.scrollLeft = t.parentElement.scrollWidth; }"
    )
    after = message.bounding_box()
    # 検証
    expect(message).to_have_text("該当する検討事項はありません。別の条件を試してください。")
    assert page.locator("tbody tr[data-id]").count() == 0
    assert before is not None
    assert after is not None
    assert abs(after["x"] - before["x"]) <= TOLERANCE_PX


def test_columns_popover(open_story: OpenStory) -> None:
    """列の表示のポップオーバーを開いている。タイトルは「列の表示」で、タイトルの列は除外できない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--columns-popover")
    popover = page.get_by_role("dialog")
    # 検証
    expect(popover).to_contain_text("列の表示")
    expect(popover.get_by_role("checkbox", name="タイトル")).to_be_disabled()
    expect(popover.get_by_role("checkbox", name="ID")).to_be_enabled()
    expect(popover.get_by_role("checkbox", name="ID")).to_be_checked()


def test_marked(open_story: OpenStory) -> None:
    """差分の表示の間。変えた行のタイトルの右に変更、追加した行に新規のマーカーを配置し、マーカーの無い行は変わらない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--marked")
    # 検証
    assert _title_marks(page, "D-5") == ["変更"]
    assert _title_marks(page, "D-37") == ["新規"]
    assert _title_marks(page, "D-1") == []


def test_text_filtered(open_story: OpenStory) -> None:
    """用語に「移し」を含む行に絞る。「用語に「移し」を含む」と「ID に「G-」を含む」のチップと「すべて解除」を並べる（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--text-filtered")
    # 検証
    expect(page.get_by_text("用語に「移し」を含む")).to_be_visible()
    expect(page.get_by_text("ID に「G-」を含む")).to_be_visible()
    expect(page.get_by_role("button", name="用語に「移し」を含む の条件を解除")).to_be_visible()
    expect(page.get_by_role("button", name="すべて解除")).to_be_visible()
    assert cast("object", page.evaluate(_ROW_IDS_JS)) == ["G-1"]


def test_commented(open_story: OpenStory) -> None:
    """コメントを書き込んだ行。タイトルの右に差分のマーカー、その後ろにコメントのマーカーを配置し、マーカーの無い行は変わらない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--commented")
    # 検証
    assert _title_marks(page, "D-5") == ["変更", "コメント 1 件"]
    assert _title_marks(page, "D-37") == ["コメント 12 件"]
    assert _title_marks(page, "D-1") == []


def test_chosen(open_story: OpenStory) -> None:
    """案を選んだ行。タイトルの右に案の選択のマーカー、その後ろにコメントのマーカーを配置し、マーカーの無い行は変わらない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--chosen")
    # 検証
    assert _title_marks(page, "D-5") == ["案を選択済み"]
    assert _title_marks(page, "D-37") == ["案を選択済み", "コメント 2 件"]
    assert _title_marks(page, "D-1") == []


def test_withdrawn(open_story: OpenStory) -> None:
    """取り下げた行。タイトルの右に取り下げの札、その後ろに差分のマーカーを配置し、行の文字を薄くする（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--withdrawn")
    withdrawn = page.locator("tr[data-id='R-1']")
    other = page.locator("tr[data-id='D-1']")
    # 検証
    assert _title_marks(page, "R-1") == ["取り下げ", "変更"]
    assert _title_marks(page, "D-1") == []
    assert cast("object", withdrawn.evaluate("e => getComputedStyle(e).color")) != cast("object", other.evaluate(
        "e => getComputedStyle(e).color"
    ))


def test_tag_match_any(open_story: OpenStory) -> None:
    """「どれかを含む」はどちらかのタグを持つ行を出し、チップを「タグ（どれかを含む）: {名前}」にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--tag-match-any")
    ids = cast("object", page.locator("tbody tr[data-id]").evaluate_all("(rows) => rows.map((row) => row.dataset.id)"))
    # 検証
    assert ids == ["D-1", "D-2", "D-3"]
    expect(page.get_by_text("タグ（どれかを含む）: 画面", exact=True)).to_be_visible()


def test_selectable_tags(open_story: OpenStory) -> None:
    """タグの列のタグを押せるボタンにし、行のタイトルのボタンと入れ子にしない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--selectable-tags")
    row = page.locator("tbody tr[data-id='D-3']")
    # 検証
    expect(row.locator("button[data-tag]")).to_have_count(2)
    expect(row.get_by_role("button", name="タグ「保存」で絞り込む")).to_be_visible()
    expect(row.locator("button[data-id='D-3']")).to_have_text("資料の状態の値")
    assert page.locator("button button").count() == 0


def test_tag_expr(open_story: OpenStory) -> None:
    """簡易で表せないタグの条件で絞った行を受けると、チップの先頭に式を文にしたチップを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--tag-expr")
    # 検証
    expect(page.get_by_role("button", name="タグ: 「画面」を含む かつ 「廃止」を含まない の条件を解除")).to_be_visible()


def test_datetime_columns(open_story: OpenStory) -> None:
    """作成日時・更新日時の列。セルは JST の日時を `time` で折り返さずに出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--datetime-columns")
    headers = page.get_by_role("columnheader").all_inner_texts()
    cell = page.locator("#storybook-root tbody tr").first.locator("time").last
    # 検証
    assert any("作成日時" in header for header in headers)
    assert any("更新日時" in header for header in headers)
    assert cell.get_attribute("datetime") is not None
    assert cast("object", cell.evaluate("(e) => getComputedStyle(e).whiteSpace")) == "nowrap"


def test_sorted_by_updated_desc(open_story: OpenStory) -> None:
    """更新日時の新しい順。更新日時の見出しが `aria-sort="descending"` で、行が更新日時の新しい順（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--sorted-by-updated-desc")
    header = page.get_by_role("columnheader", name=re.compile("更新日時"))
    times = as_strs(cast("object", page.locator("#storybook-root tbody tr").evaluate_all("rows => rows.map((row) => [...row.querySelectorAll('time')].at(-1)?.getAttribute('datetime'))")))
    # 検証
    assert header.get_attribute("aria-sort") == "descending"
    assert times == sorted(times, reverse=True)


def test_title_id_markers(open_story: OpenStory) -> None:
    """行のタイトルの中の記録にある D-1 をマーカーにし、D-99 は文字のまま、表の中にリンクを増やさない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--title-id-markers")
    row = page.locator("tbody tr[data-id='D-5']")
    # 検証
    expect(row.locator("[data-record-id='D-1']")).to_have_text("D-1")
    expect(row.locator("[data-record-id='D-99']")).to_have_count(0)
    expect(page.locator("tbody a")).to_have_count(0)
    title = row.locator("button:has([data-record-id])")
    described = title.get_attribute("aria-describedby")
    assert described is not None
    expect(page.locator(f"#{described}")).to_contain_text("保存先の決め方（D-1）")


def test_title_id_marker_hover(open_story: OpenStory) -> None:
    """行のタイトルの D-1 のマーカーに乗せると、D-1 のツールチップを出す（正常系）。"""
    # 準備
    page = open_story("shared-table--title-id-markers")
    # 実行
    page.locator("tbody [data-record-id='D-1']").hover()
    # 検証
    expect(page.locator(".term-tip")).to_contain_text("保存先の決め方")


def test_title_id_marker_not_raised(open_story: OpenStory) -> None:
    """表のマーカーは重なりの指定を持たず、固定した列の上に描かれない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--title-id-markers")
    marker = page.locator("tbody [data-record-id='D-1']")
    # 検証
    assert cast("object", marker.evaluate("e => getComputedStyle(e).zIndex")) == "auto"


def test_favorite_column(open_story: OpenStory) -> None:
    """一番左に「お気に入り」の列を出し、登録した D-2 の行の星を塗る（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--favorite-column")
    # 検証
    first_cell = page.locator("tbody tr[data-id]").first.locator("td").first
    expect(first_cell.locator("[data-favorite]")).to_have_count(1)
    expect(page.get_by_role("columnheader", name="お気に入り")).to_be_visible()
    expect(page.locator("tr[data-id='D-2'] [data-favorite]")).to_have_attribute("aria-pressed", "true")
    other = page.locator("tbody tr[data-id]:not([data-id='D-2']) [data-favorite]").first
    expect(other).to_have_attribute("aria-pressed", "false")


@pytest.mark.parametrize(
    ("state", "sort", "position"),
    [
        pytest.param("shared-table--favorite-column-sorted-asc", "ascending", 0, id="asc"),
        pytest.param("shared-table--favorite-column-sorted-desc", "descending", -1, id="desc"),
    ],
)
def test_favorite_column_sorted(open_story: OpenStory, state: str, sort: str, position: int) -> None:
    """星の列の昇順でお気に入りが先頭、降順で末尾になり、見出しに aria-sort を付ける（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    expect(page.get_by_role("columnheader", name="お気に入り")).to_have_attribute("aria-sort", sort)
    ids = as_list(cast("object", page.evaluate(_ROW_IDS_JS)))
    assert ids[position] == "D-2"


@pytest.mark.parametrize("state", ["shared-table--selected", "shared-table--selected-pinned"])
def test_selected(open_story: OpenStory, state: str) -> None:
    """開いている項目の行だけを選択中の面にし、留めた列のセルも同じ面にして、タイトルのボタンに aria-current を付ける（正常系）。"""
    # 準備・実行
    page = open_story(state)
    selected = page.locator("tr[data-id='D-2']")
    other = page.locator("tr[data-id='D-1']")
    # 検証
    expect(selected).to_have_attribute("data-selected", "true")
    expect(other).not_to_have_attribute("data-selected", "true")
    expect(selected.locator("button[data-id='D-2']")).to_have_attribute("aria-current", "true")
    expect(other.locator("button[data-id='D-1']")).not_to_have_attribute("aria-current", "true")
    background = "(element) => getComputedStyle(element).backgroundColor"
    row_color = cast("object", selected.evaluate(background))
    cell_color = cast("object", selected.locator("td").first.evaluate(background))
    assert cell_color in (row_color, "rgba(0, 0, 0, 0)")
    assert row_color != cast("object", other.evaluate(background))


def test_scrolled_rows(open_story: OpenStory) -> None:
    """縦にスクロールした表。後ろへ隠れた行のタグと星は見出し行の上に出ず、見出し行の下のタグと星は押せる（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--scrolled-rows")
    page.wait_for_function("document.querySelector('#storybook-root table').parentElement.scrollTop > 0")
    head = page.locator("#storybook-root thead").bounding_box()
    area = page.locator("#storybook-root div:has(> table)").bounding_box()
    counts = as_dict(cast("object", page.evaluate(_OVERLAP_JS)))
    # 検証（見出し行が上端に留まる）
    assert head is not None
    assert area is not None
    assert abs(head["y"] - area["y"]) <= TOLERANCE_PX
    # 検証（見出し行の後ろに、隠れるボタンがある）
    assert as_float(counts["hidden"]) > 0
    assert (counts["over"], counts["blocked"]) == (0, 0)


def test_scrolled_columns(open_story: OpenStory) -> None:
    """タイトルの列まで固定して横にスクロールした表。後ろへ隠れたタグは固定した列の上に出ず、固定した列の星は押せる（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--scrolled-columns")
    page.wait_for_function("document.querySelector('#storybook-root table').parentElement.scrollLeft > 0")
    counts = as_dict(cast("object", page.evaluate(_OVERLAP_JS)))
    # 検証（固定した列の後ろに、隠れるタグがある）
    assert as_float(counts["hidden"]) > 0
    assert (counts["over"], counts["blocked"]) == (0, 0)


# 固定した列の左端の位置の差として許可する上限（px）
PIN_TOLERANCE_PX = 1

# 固定した列の見出しのセルごとに、左端の位置の指定と、左にある列の幅の合計との差、左隣のセルの右端との隙間を返却する
_PIN_GAPS_JS = """() => {
  const cells = [...document.querySelectorAll('#storybook-root thead th[data-pinned]')];
  const boxes = cells.map((cell) => cell.getBoundingClientRect());
  return cells.map((cell, position) => ({
    left: Math.abs(parseFloat(cell.style.left) - boxes.slice(0, position).reduce((sum, box) => sum + box.width, 0)),
    gap: position === 0 ? 0 : Math.abs(boxes[position].left - boxes[position - 1].right),
  }));
}"""


def test_pinned_resized(open_story: OpenStory) -> None:
    """固定した後に表の幅が狭まった。固定した列の左端が左にある列の幅の合計と一致し、横にスクロールしても重ならず、隙間もできない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--pinned-resized")
    page.wait_for_function("document.querySelector('#storybook-root table').parentElement.scrollLeft > 0")
    gaps = as_dicts(cast("object", page.evaluate(_PIN_GAPS_JS)))
    # 検証（ID とタイトルの列が固定されている）
    assert len(gaps) >= 2
    assert all(as_float(row["left"]) < PIN_TOLERANCE_PX for row in gaps), gaps
    assert all(as_float(as_dict(row)["gap"]) < PIN_TOLERANCE_PX for row in gaps), gaps
    # 検証（後ろへ隠れたタグが固定した列の上に出ない）
    assert as_dict(cast("object", page.evaluate(_OVERLAP_JS)))["over"] == 0


def test_marked_out_of_view(open_story: OpenStory) -> None:
    """表の高さに収まらない行にマーカーがある表。表の中のみが縦にスクロールし、ページ全体の高さは画面の高さを超えない（正常系）。"""
    # 準備・実行
    page = open_story("shared-table--marked-out-of-view")
    area = page.locator("#storybook-root div:has(> table)")
    last = page.locator("tr[data-id='D-80']")
    # 検証（マーカーのある行は、開いた直後の表に入らない）
    assert _title_marks(page, "D-78") == ["変更"]
    assert _title_marks(page, "D-79") == ["コメント 2 件"]
    assert _title_marks(page, "D-80") == ["案を選択済み"]
    expect(last).not_to_be_in_viewport()
    # 検証（ページ全体の高さ）
    assert cast("object", page.evaluate("document.scrollingElement.scrollHeight <= innerHeight"))
    # 実行（表を最後までスクロールする）
    area.evaluate("(node) => { node.scrollTop = node.scrollHeight; }")
    # 検証
    expect(last).to_be_in_viewport()
    assert cast("object", page.evaluate("document.scrollingElement.scrollHeight <= innerHeight"))


@pytest.mark.parametrize(
    ("story", "name"),
    [
        pytest.param("shared-table--default", "タイトルまで固定", id="pin"),
        pytest.param("shared-table--filtered", "確度: 高 の条件を解除", id="value_chip"),
        pytest.param("shared-table--text-filtered", "用語に「移し」を含む の条件を解除", id="text_chip"),
    ],
)
def test_button_tooltip(open_story: OpenStory, story: str, name: str) -> None:
    """ピン留めのボタンと条件のチップの × のツールチップは、読み上げの名前と同じ文言（正常系）。"""
    # 準備・実行
    page = open_story(story)
    # 検証
    expect(page.get_by_role("button", name=name)).to_have_attribute("data-tooltip", name)
