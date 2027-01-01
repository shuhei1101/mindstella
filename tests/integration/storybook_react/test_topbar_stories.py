"""部品設計『トップバー.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import itertools
import re
from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Page, ViewportSize, expect

from integration.preview.preview_a11y_checks import axe_rule_results
from json_values import as_bool, as_dict, as_float, as_list, as_strs

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 題名が収まりきらなくなる幅（題名を隠す幅 900px より広い）
MEDIUM_SIZE: ViewportSize = {"width": 920, "height": 600}

# サーバーにつながらないとき、接続の状態の全文が出る幅（幅 1440px 以下は短い文言になる）
WIDE_SIZE: ViewportSize = {"width": 1441, "height": 600}

# 塗りが無いときの背景色
TRANSPARENT = "rgba(0, 0, 0, 0)"

# 要素の背景色を読み込む
BACKGROUND_SCRIPT = "e => getComputedStyle(e).backgroundColor"

# 要素の色のプロパティの計算値が、テーマの変数の色と同じかを返却する（引数は [プロパティ, 変数]）
SAME_COLOR_AS_VAR_SCRIPT = """(element, [property, name]) => {
  const probe = document.createElement('span');
  probe.style.color = `var(${name})`;
  element.parentElement.append(probe);
  const expected = getComputedStyle(probe).color;
  probe.remove();
  return getComputedStyle(element)[property] === expected;
}"""

# 検索の起点が中央に寄っているとみなす左右の余白の差（ピクセル）
CENTER_TOLERANCE_PX = 2

# コメントのボタン・テーマの切り替え・検索の起点・題名・右のボタンの群（表示の設定・絞り込み・コメントのうち一番左のもの）の左右の位置を同じ瞬間に読み込む
TOPBAR_BOXES_SCRIPT = """() => {
  const box = (selector) => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return { left: r.left, right: r.right };
  };
  const group = [...document.querySelectorAll('header button[aria-label=表示の設定], header button[aria-label^=絞り込み], header button[aria-label^=コメント]')]
    .map((e) => e.getBoundingClientRect().left);
  return {
    comments: box('header button[aria-label^=コメント]'),
    theme: box('header button[data-theme]'),
    search: box('header button[aria-label=すべての項目を検索]'),
    brand: box('header > span[title]:not([role])'),
    group: { left: Math.min(...group) },
  };
}"""

# 開いている画面のタブ・起点の key を読み込む
CURRENT_SCRIPT = """() => [...document.querySelectorAll('nav[aria-label=項目の種類] a[aria-current="page"]')].map(a => a.dataset.tab)"""


def test_overview(open_story: OpenStory) -> None:
    """概要を開いている。開いている画面のタブだけが aria-current="page" を持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--overview")
    # 検証
    assert cast("object", page.evaluate(CURRENT_SCRIPT)) == ["overview"]
    assert page.locator("nav[aria-label=項目の種類]").get_attribute("aria-label") == "項目の種類"
    # トップバーのツール名が mindstella
    assert page.inner_text("header > span:first-child > span") == "mindstella"
    assert page.inner_text("header > span[title]:not([role])") == "要件出しのスキル mindmap を設計する"


def test_long_title(open_story: OpenStory) -> None:
    """題名が長いと 1 行で末尾を省略し、検索の起点とテーマの切り替えを押し出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--long-title")
    page.set_viewport_size(MEDIUM_SIZE)
    page.wait_for_function("innerWidth === 920")
    # 検証
    title = cast("object", page.evaluate(
        "(() => { const t = document.querySelector('header > span[title]:not([role])'); return [t.scrollWidth > t.clientWidth, getComputedStyle(t).textOverflow, t.title.length > 40]; })()"
    ))
    assert title == [True, "ellipsis", True]
    viewport_width = as_float(cast("object", page.evaluate("innerWidth")))
    for selector in ("header button[aria-label=すべての項目を検索]", "header button[data-theme]"):
        box = page.locator(selector).bounding_box()
        assert box is not None
        assert box["x"] + box["width"] <= viewport_width


def test_dark(open_story: OpenStory) -> None:
    """ダークのとき、ライトへ切り替えるボタンを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--dark")
    # 検証
    assert cast("object", page.evaluate("document.documentElement.dataset.theme")) == "dark"
    assert page.get_attribute("header button[data-theme]", "aria-label") == "ライトに切り替え"
    assert page.get_attribute("header button[data-theme]", "data-theme") == "light"


def test_external(open_story: OpenStory) -> None:
    """「外部」タブを開いている。資料の右に「外部」タブを出し、外部の資料の件数を持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--external")
    nav = page.get_by_role("navigation", name="項目の種類")
    keys = as_list(cast("object", nav.locator("a").evaluate_all("(links) => links.map((link) => link.dataset.tab)")))
    # 検証
    assert keys[keys.index("docs") + 1] == "external"
    expect(nav.locator("[data-tab='external']")).to_have_attribute("aria-current", "page")
    expect(nav.locator("[data-tab='external']")).to_contain_text(re.compile(r"\d"))


def test_tabs_scrolled_to_current(open_story: OpenStory, page: Page) -> None:
    """幅 390px でバーの右側の「会話ログ」を開くと、ページではなくバーの中のみを横にスクロールし、タブをバーの見える位置に出す（正常系）。"""
    # 準備（ストーリーを幅 390px で描く）
    page.set_viewport_size(NARROW_SIZE)
    # 実行
    open_story("shared-topbar--tabs-scrolled-to-current")
    nav = page.get_by_role("navigation", name="項目の種類")
    tab = nav.get_by_role("link", name=re.compile("会話ログ"))
    # 検証
    expect(tab).to_have_attribute("aria-current", "page")
    page.wait_for_function(
        "(() => { const bar = document.querySelector('nav[aria-label=項目の種類]'); const tab = bar.querySelector('[aria-current=page]');"
        " const b = bar.getBoundingClientRect(); const t = tab.getBoundingClientRect(); return t.left >= b.left - 1 && t.right <= b.right + 1 && bar.scrollLeft > 0; })()"
    )
    assert cast("object", page.evaluate("window.scrollX === 0 && document.documentElement.scrollWidth <= innerWidth"))


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px では、検索の起点を虫眼鏡だけにして題名を隠し、タブはバーの中で横にスクロールする（正常系）。"""
    # 準備
    page = open_story("shared-topbar--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    search_box = page.locator("header button[aria-label=すべての項目を検索]").bounding_box()
    assert search_box is not None
    assert search_box["width"] <= 40
    assert not page.is_visible("header > span[title]:not([role])")
    assert page.get_attribute("header button[aria-label=すべての項目を検索]", "aria-label") == "すべての項目を検索"
    overflow = cast("object", page.evaluate(
        "(() => { const t = document.querySelector('nav[aria-label=項目の種類]'); return [t.scrollWidth > t.clientWidth, document.documentElement.scrollWidth <= innerWidth]; })()"
    ))
    assert overflow == [True, True]


def test_offline(open_story: OpenStory) -> None:
    """サーバーにつながらない。検索の起点の左に、読み込んだ日時つきの接続の状態を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--offline")
    page.set_viewport_size(WIDE_SIZE)
    page.wait_for_function("innerWidth === 1441")
    # 検証
    status = page.locator("header [role=status]")
    assert status.get_attribute("role") == "status"
    assert status.inner_text() == "サーバーにつながりません（10/04 11:21 に読んだ記録）"
    assert status.locator("svg").count() == 1
    assert cast("object", page.evaluate("document.querySelector('header [role=status]').tagName")) != "BUTTON"
    status_box = status.bounding_box()
    assert status_box is not None
    search_box = page.locator("header button[aria-label=すべての項目を検索]").bounding_box()
    assert search_box is not None
    assert status_box is not None
    assert search_box is not None
    assert status_box["x"] + status_box["width"] <= search_box["x"]


def test_offline_narrow(open_story: OpenStory) -> None:
    """幅 390px でサーバーにつながらない。`Offline` と同じくマーカーだけを出し、状態と読み込んだ日時をツールチップと読み上げに持つ（正常系）。"""
    # 準備
    page = open_story("shared-topbar--offline-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行
    status = cast("object", page.evaluate(STATUS_SCRIPT))
    # 検証
    assert page.locator("header [role=status] svg").is_visible()
    assert status == {"srOnly": "サーバーにつながりません（10/04 11:21 に読んだ記録）", "shown": True, "title": None}
    assert _tip(page, "header [role=status]") == "サーバーにつながりません（10/04 11:21 に読んだ記録）"


def test_comments(open_story: OpenStory) -> None:
    """コメントのボタンをライト / ダークの切り替えの左隣に配置し、全体の検索の起点を中央へ配置する。マーカーと塗りの件数だけを出し、名前はツールチップと読み上げに持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments")
    # 検証
    button = page.get_by_role("button", name="コメント（レビュー中 3 件）")
    assert button.count() == 1
    assert button.get_attribute("aria-expanded") == "false"
    assert button.inner_text().strip() == "3"
    assert _tip(page, "header button[aria-label^=コメント]") == "コメント"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント] .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT)) != TRANSPARENT
    # テーマの切り替えが右端、その左にコメントのボタン（位置は同じ瞬間にまとめて読み込む）
    boxes = as_dict(cast("object", page.evaluate(TOPBAR_BOXES_SCRIPT)))
    assert as_float(as_dict(boxes["comments"])["right"]) <= as_float(as_dict(boxes["theme"])["left"])
    # 検索の起点は、題名の右端と右のボタンの群の左端の中央に寄る
    gap_before = as_float(as_dict(boxes["search"])["left"]) - as_float(as_dict(boxes["brand"])["right"])
    gap_after = as_float(as_dict(boxes["group"])["left"]) - as_float(as_dict(boxes["search"])["right"])
    assert abs(gap_before - gap_after) <= CENTER_TOLERANCE_PX


def test_comments_zero(open_story: OpenStory) -> None:
    """レビュー中のコメントが 0 件。押せるまま、件数の塗りを削除して目立たせない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-zero")
    # 検証
    button = page.get_by_role("button", name="コメント（レビュー中 0 件）")
    assert button.is_enabled()
    assert button.locator("> span:last-child").inner_text() == "0"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント] .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT)) == TRANSPARENT


def test_comments_many(open_story: OpenStory) -> None:
    """100 件以上。件数を 99+ にし、読み上げの名前には実際の件数を持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-many")
    # 検証
    assert page.inner_text("header button[aria-label^=コメント] .mantine-Button-label > span:last-child") == "99+"
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-label") == "コメント（レビュー中 120 件）"


def test_comments_open(open_story: OpenStory) -> None:
    """コメントの一覧を開いている。ボタンを枠と面で選んだ見た目にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-open")
    # 検証
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-expanded") == "true"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント]", BACKGROUND_SCRIPT)) != TRANSPARENT


def test_comments_narrow(open_story: OpenStory) -> None:
    """幅 390px。コメントのボタンは、ほかの幅と同じくマーカーと件数だけ（正常系）。"""
    # 準備
    page = open_story("shared-topbar--comments-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    assert page.is_visible("header button[aria-label^=コメント] svg")
    assert page.inner_text("header button[aria-label^=コメント]").strip() == "3"
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-label") == "コメント（レビュー中 3 件）"
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# 未読の点が吹き出しのマーカーのどこにあるかを読み込む（吹き出しのマーカーのボックスと点のボックス）
DOT_BOXES_SCRIPT = """() => {
  const icon = document.querySelector('header button[aria-label^=コメント] .mantine-Button-label > span:first-child > svg').getBoundingClientRect();
  const dot = document.querySelector('header button[aria-label^=コメント] span[aria-hidden]').getBoundingClientRect();
  const button = document.querySelector('header button[aria-label^=コメント]').getBoundingClientRect();
  return {
    iconRight: icon.right, iconTop: icon.top, iconLeft: icon.left,
    iconCenterX: (icon.left + icon.right) / 2, iconCenterY: (icon.top + icon.bottom) / 2,
    dotLeft: dot.left, dotRight: dot.right, dotTop: dot.top, dotBottom: dot.bottom,
    dotCenterX: (dot.left + dot.right) / 2, dotCenterY: (dot.top + dot.bottom) / 2,
    buttonWidth: button.width,
  };
}"""

# 点を付けたままのボタンの幅と、同じ文書で点を削除したボタンの幅を読み込む（別の文書と比べると、文字の読み込みの有無で幅が揺れる）
DOT_WIDTH_SCRIPT = """async () => {
  await document.fonts.ready;
  const button = document.querySelector('header button[aria-label^=コメント]');
  const withDot = button.getBoundingClientRect().width;
  button.querySelector('span[aria-hidden]').remove();
  return { withDot, withoutDot: button.getBoundingClientRect().width };
}"""


def test_comments_unread(open_story: OpenStory) -> None:
    """オープンのスレッドに未読がある。吹き出しのマーカーの右上に点を重ね、レビュー中の件数はそのまま出す。ボタンの幅は変えない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-unread")
    boxes = as_dict(cast("object", page.evaluate(DOT_BOXES_SCRIPT)))
    # 検証
    button = page.get_by_role("button", name="コメント（未読あり・レビュー中 3 件）")
    assert button.count() == 1
    assert button.locator("> span:last-child").inner_text() == "3"
    # 点は吹き出しのマーカーの右上の角に重なり、読み上げから除外する
    dot = page.locator("header button[aria-label^=コメント] span[aria-hidden]")
    assert dot.count() == 1
    assert dot.get_attribute("aria-hidden") == "true"
    assert as_float(boxes["dotCenterX"]) >= as_float(boxes["iconRight"]) - 4
    assert as_float(boxes["dotCenterY"]) <= as_float(boxes["iconTop"]) + 4
    # 点は暗い背景で読み込める色（--teal-400）で、数字は出さない
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント] span[aria-hidden]", BACKGROUND_SCRIPT)) == "rgb(45, 212, 191)"
    assert dot.inner_text() == ""
    # 点を追加してもボタンの幅は変わらない
    widths = as_dict(cast("object", page.evaluate(DOT_WIDTH_SCRIPT)))
    assert widths["withDot"] == widths["withoutDot"]
    # 未読の無い状態には点が無い
    plain = open_story("shared-topbar--comments")
    assert plain.locator("header button[aria-label^=コメント] span[aria-hidden]").count() == 0
    assert plain.get_attribute("header button[aria-label^=コメント]", "aria-label") == "コメント（レビュー中 3 件）"


def test_comments_unread_zero(open_story: OpenStory) -> None:
    """未読があり、レビュー中は 0 件。点を出し、件数は塗りを削除した 0 のまま（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-unread-zero")
    # 検証
    button = page.get_by_role("button", name="コメント（未読あり・レビュー中 0 件）")
    assert button.is_enabled()
    assert page.locator("header button[aria-label^=コメント] span[aria-hidden]").count() == 1
    assert button.locator("> span:last-child").inner_text() == "0"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント] .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT)) == TRANSPARENT


def test_comments_unread_open(open_story: OpenStory) -> None:
    """未読があり、コメントの一覧を開いている。選んだ見た目の枠線と面に点を重ねる（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--comments-unread-open")
    # 検証
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-expanded") == "true"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント]", BACKGROUND_SCRIPT)) != TRANSPARENT
    assert page.locator("header button[aria-label^=コメント][aria-expanded=true] span[aria-hidden]").count() == 1


def test_comments_unread_narrow(open_story: OpenStory) -> None:
    """幅 390px で未読がある。マーカーと件数だけで、点を重ねてもボタンと × を押し出さず 390px の中に収める（正常系）。"""
    # 準備
    page = open_story("shared-topbar--comments-unread-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    assert page.is_visible("header button[aria-label^=コメント] span[aria-hidden]")
    assert page.inner_text("header button[aria-label^=コメント]").strip() == "3"
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-label") == "コメント（未読あり・レビュー中 3 件）"
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    # 点まで含めて、ボタンが画面の中に収まる
    box = page.locator("header button[aria-label^=コメント]").bounding_box()
    assert box is not None
    dot = page.locator("header button[aria-label^=コメント] span[aria-hidden]").bounding_box()
    assert dot is not None
    assert box is not None
    assert dot is not None
    assert box["x"] >= 0
    assert dot["x"] + dot["width"] <= 390


@pytest.mark.parametrize(
    "story_id",
    [
        pytest.param("shared-topbar--filter-on", id="filter_on"),
        pytest.param("shared-topbar--filter-open", id="filter_open"),
        pytest.param("shared-topbar--settings-open", id="settings_open"),
        pytest.param("shared-topbar--comments-narrow", id="comments_narrow"),
        pytest.param("shared-topbar--comments-unread-narrow", id="comments_unread_narrow"),
        pytest.param("shared-topbar--diff-on-narrow", id="diff_on_narrow"),
    ],
)
def test_no_overflow_when_narrow(open_story: OpenStory, story_id: str) -> None:
    """幅 390px で、ボタンが並ぶ状態でも横に溢れない（正常系）。"""
    # 準備
    page = open_story(story_id)
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def _tip(page: Page, selector: str) -> str | None:
    """要素のツールチップの文言を返却する。"""
    return page.get_attribute(selector, "data-tooltip")


# 接続の状態の読み上げの文言（マーカーだけで出し、文字は読み上げにだけ残す）
STATUS_SCRIPT = """() => {
  const status = document.querySelector('header [role=status]');
  const text = status.querySelector('.mantine-VisuallyHidden-root');
  return { srOnly: text.textContent, shown: getComputedStyle(text).position === 'absolute', title: status.getAttribute('title') };
}"""

# 絞り込みのボタン
FILTER_BUTTON = "header button[aria-label^=絞り込み]"


def test_filter(open_story: OpenStory) -> None:
    """絞り込みのボタンをコメントのボタンの左に配置し、絞っていないのでバッジを出さない。名前はツールチップと読み上げに持つ。ライト / ダークの切り替えは右端に配置する（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--filter")
    # 検証
    assert page.inner_text(FILTER_BUTTON).strip() == ""
    assert _tip(page, FILTER_BUTTON) == "絞り込み"
    assert page.get_attribute(FILTER_BUTTON, "aria-label") == "絞り込み"
    assert page.get_attribute(FILTER_BUTTON, "aria-expanded") == "false"
    assert page.locator(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]").count() == 0
    # 絞り込みのボタンはコメントのボタンの左隣で、重ならない
    filter_box = page.locator(FILTER_BUTTON).bounding_box()
    assert filter_box is not None
    comments_box = page.locator("header button[aria-label^=コメント]").bounding_box()
    assert comments_box is not None
    assert filter_box["x"] + filter_box["width"] <= comments_box["x"]
    # ライト / ダークの切り替えは右端で、コメントのボタンの右にある
    theme_box = page.locator("header button[data-theme]").bounding_box()
    assert theme_box is not None
    assert comments_box["x"] + comments_box["width"] <= theme_box["x"]


def test_filter_on(open_story: OpenStory) -> None:
    """2 つの条件で絞り込み中。絞り込みのマーカーの右にマーカーの色のバッジ「2」を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--filter-on")
    # 検証
    assert page.inner_text(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]") == "2"
    # 読み上げの名前は絞り込み中の条件の数を含み、バッジは読み上げから除外する
    assert page.get_attribute(FILTER_BUTTON, "aria-label") == "絞り込み（2 つの条件で絞り込み中）"
    assert page.get_attribute(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]", "aria-hidden") == "true"
    assert cast("object", page.eval_on_selector(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]", BACKGROUND_SCRIPT)) != TRANSPARENT
    icon_box = page.locator(f"{FILTER_BUTTON} .mantine-Button-label > svg").bounding_box()
    assert icon_box is not None
    badge_box = page.locator(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]").bounding_box()
    assert badge_box is not None
    assert icon_box["x"] + icon_box["width"] <= badge_box["x"]


def test_filter_open(open_story: OpenStory) -> None:
    """絞り込みのドロワーを開いている。ボタンを枠と面で選んだ見た目にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--filter-open")
    # 検証
    assert page.get_attribute(FILTER_BUTTON, "aria-expanded") == "true"
    assert cast("object", page.eval_on_selector(FILTER_BUTTON, BACKGROUND_SCRIPT)) != TRANSPARENT


def test_filter_narrow(open_story: OpenStory) -> None:
    """幅 390px。絞り込みのボタンの文字を隠し、アイコンとバッジだけにする（正常系）。"""
    # 準備
    page = open_story("shared-topbar--filter-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    assert not page.is_visible(f"{FILTER_BUTTON} .mantine-Button-label > span:not([aria-hidden])")
    assert page.is_visible(f"{FILTER_BUTTON} svg")
    assert page.inner_text(f"{FILTER_BUTTON} .mantine-Button-label > span[aria-hidden]") == "1"
    # 文字を隠しても読み上げの名前を残す
    assert page.get_attribute(FILTER_BUTTON, "aria-label") == "絞り込み（1 つの条件で絞り込み中）"
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# バーの子の左右の位置（ツール名・検索の起点・変更履歴・コメント・テーマの切り替え）を同じ瞬間に読み込む
DIFF_BOXES_SCRIPT = """() => {
  const box = (selector) => {
    const element = document.querySelector(selector);
    if (!element) return null;
    const r = element.getBoundingClientRect();
    return { left: r.left, right: r.right };
  };
  return {
    brand: box('header > span:first-child'),
    search: box('header button[aria-label=すべての項目を検索]'),
    history: box('header button[aria-label^=変更履歴]'),
    theme: box('header button[data-theme]'),
    comments: box('header button[aria-label^=コメント]'),
    page: { width: document.documentElement.clientWidth, scroll: document.documentElement.scrollWidth },
  };
}"""

# 差分を表示している間の「変更履歴」の読み上げ名
HISTORY_DIFF_LABEL = "変更履歴（過去の差分を表示中）"

# 「変更履歴」の左上の差分の表示の点の要素（右上の未読の件数の札を除く）
HISTORY_DOT = "header button[aria-label^=変更履歴] > span[aria-hidden=true]:empty"


def test_diff_on(open_story: OpenStory) -> None:
    """変更履歴でまとまりを選んだ間。「変更履歴」の左上に点、右上に未読の件数を出し、差分の表示をやめる × は出さない。検討事項・資料のタブに点を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--diff-on")
    # 検証
    history = page.get_by_role("button", name=f"{HISTORY_DIFF_LABEL}（未読 1 件）")
    assert history.get_attribute("aria-haspopup") == "dialog"
    assert history.inner_text().strip() == "1"
    assert _tip(page, "header button[aria-label^=変更履歴]") == HISTORY_DIFF_LABEL
    assert page.locator(HISTORY_DOT).count() == 1
    assert page.get_by_role("button", name="差分の表示をやめる").count() == 0
    # マーカーの付いた種類のタブにだけ点が付き、件数は残る
    dotted = cast("object", page.eval_on_selector_all(
        "nav[aria-label=項目の種類] a:has(.mantine-VisuallyHidden-root)", "tabs => tabs.map(t => t.dataset.tab)"
    ))
    assert dotted == ["decisions", "docs"]
    assert page.inner_text("nav[aria-label=項目の種類] a[data-tab=decisions] > span:first-of-type") == "12"
    assert page.inner_text("nav[aria-label=項目の種類] .mantine-VisuallyHidden-root") == "新規・変更・削除した項目があります"


def test_diff_on_narrow(open_story: OpenStory) -> None:
    """幅 390px のサーバーの配信で、差分の表示の間。ボタンをアイコンだけにし、未読の件数と点の付いた「変更履歴」とコメントのボタンを押し出さずに 390px の中に収める（正常系）。"""
    # 準備
    page = open_story("shared-topbar--diff-on-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行
    boxes = as_dict(cast("object", page.evaluate(DIFF_BOXES_SCRIPT)))
    # 検証
    assert page.inner_text("header button[aria-label^=変更履歴]").strip() == "12"
    assert page.is_visible(HISTORY_DOT)
    assert page.inner_text("header button[aria-label^=コメント]").strip() == "3"
    assert page.get_attribute("header button[aria-label^=変更履歴]", "aria-label") == f"{HISTORY_DIFF_LABEL}（未読 12 件）"
    # バーの子が左から順に並び、重ならず、画面の中に収まる
    order = ["brand", "search", "history", "comments", "theme"]
    for left, right in itertools.pairwise(order):
        assert as_float(as_dict(boxes[left])["right"]) <= as_float(as_dict(boxes[right])["left"]), (left, right)
    assert as_float(as_dict(boxes["theme"])["right"]) <= as_float(as_dict(boxes["page"])["width"])
    assert as_float(as_dict(boxes["page"])["scroll"]) <= as_float(as_dict(boxes["page"])["width"])


def test_history_unread(open_story: OpenStory) -> None:
    """差分を出していない間に未読のまとまりが 3 件ある。「変更履歴」のボタンの右上に件数 3 を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--history-unread")
    # 検証
    history = page.get_by_role("button", name="変更履歴（未読 3 件）")
    assert history.inner_text().strip() == "3"
    assert page.locator(HISTORY_DOT).count() == 0


def test_history_unread_many(open_story: OpenStory) -> None:
    """未読のまとまりが 100 件以上。件数を `99+` にし、ボタンの幅を変えない（正常系）。"""
    # 準備・実行（件数 3 の幅を測ってから、100 件以上を開いて測る）
    few_width = cast("object", open_story("shared-topbar--history-unread").locator("header button[aria-label^=変更履歴]").evaluate("e => e.getBoundingClientRect().width"))
    page = open_story("shared-topbar--history-unread-many")
    many_width = cast("object", page.locator("header button[aria-label^=変更履歴]").evaluate("e => e.getBoundingClientRect().width"))
    # 検証
    assert page.get_by_role("button", name="変更履歴（未読 120 件）").inner_text().strip() == "99+"
    assert many_width == few_width


def test_settings_open(open_story: OpenStory) -> None:
    """表示の設定のパネルを開いている。表示の設定のボタンを枠と面で選んだ見た目にし、コメントのボタンは選んでいない見た目のまま（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--settings-open")
    # 検証
    button = page.get_by_role("button", name="表示の設定", exact=True)
    assert button.count() == 1
    assert button.get_attribute("aria-expanded") == "true"
    assert cast("object", page.eval_on_selector("header button[aria-label=表示の設定]", BACKGROUND_SCRIPT)) != TRANSPARENT
    comments = page.get_by_role("button", name="コメント（レビュー中 3 件）")
    assert comments.get_attribute("aria-expanded") == "false"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント]", BACKGROUND_SCRIPT)) == TRANSPARENT
    # 表示の設定のボタンは、コメントのボタンの左に配置する
    boxes = as_dict(cast("object", page.evaluate(
        "() => ({s: document.querySelector('header button[aria-label=表示の設定]').getBoundingClientRect().right,"
        " c: document.querySelector('header button[aria-label^=コメント]').getBoundingClientRect().left})"
    )))
    assert as_float(boxes["s"]) <= as_float(boxes["c"])
    # ライト / ダークの切り替えは右端で、コメントのボタンの右にある
    theme = page.locator("header button[data-theme]").bounding_box()
    assert theme is not None
    comments_box = page.locator("header button[aria-label^=コメント]").bounding_box()
    assert comments_box is not None
    assert comments_box["x"] + comments_box["width"] <= theme["x"]
    # 文書に無い要素を指す `aria-controls` を付けない
    assert button.get_attribute("aria-controls") is None


def test_kinds_hidden(open_story: OpenStory) -> None:
    """表示の設定でタスクと資料を除外した。タブのバーからその 2 つを除外し、概要は残す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--kinds-hidden")
    # 検証
    tabs = cast("object", page.eval_on_selector_all("nav[aria-label=項目の種類] a", "links => links.map(a => a.dataset.tab)"))
    assert tabs == ["overview", "decisions", "research", "terms", "notes", "logs"]


def test_export(open_story: OpenStory) -> None:
    """配る書き出し。表示の設定のボタンを出し、コメントのボタンは出さない。ライト / ダークの切り替えは表示の設定の右の右端に配置する（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--export")
    # 検証
    assert page.get_by_role("button", name="表示の設定", exact=True).count() == 1
    assert page.locator("header button[aria-label^=コメント]").count() == 0
    assert page.get_attribute("header button[aria-label=表示の設定]", "aria-expanded") == "false"
    # ライト / ダークの切り替えは表示の設定の右で、右端にある
    settings_box = page.locator("header button[aria-label=表示の設定]").bounding_box()
    assert settings_box is not None
    theme_box = page.locator("header button[data-theme]").bounding_box()
    assert theme_box is not None
    assert settings_box["x"] + settings_box["width"] <= theme_box["x"]
    # 最後の要素がライト / ダークの切り替えである
    last = cast("object", page.eval_on_selector_all(
        "header > *", "items => items[items.length - 1].matches('button[data-theme]')"
    ))
    assert last is True


# 押せる的の縦横の下限（px。トークン `--target-min`）
TARGET_MIN_PX = 24

# `LongTitle` の題名（差分の表示の間のバーに長い題名を配置する）
LONG_TITLE = "プレビューの画面（概要・検討事項・タスク・資料・詳細パネル）を見本に沿って作るための話し合いの記録"

# Storybook の body が持つ左右の余白を削除する（トップバーを画面の幅いっぱいに配置する本物の画面と同じ幅で測る）
NO_BODY_PADDING = "body { padding: 0 !important; }"

# ページとトップバーが横にはみ出さないことと、変更履歴のボタンが表示幅の中で押せる的の大きさを持つかを同じ瞬間に読み込む
FIT_SCRIPT = f"""() => {{
  const bar = document.querySelector('header');
  const history = document.querySelector('header button[aria-label^=変更履歴]').getBoundingClientRect();
  return {{
    pageFits: document.documentElement.scrollWidth <= innerWidth,
    barFits: bar.scrollWidth <= bar.clientWidth,
    historyFits: history.left >= 0 && history.right <= innerWidth && history.width >= {TARGET_MIN_PX} && history.height >= {TARGET_MIN_PX},
  }};
}}"""

# 狭い幅の作りの区切り（1100px・1440px）の前後と、報告された幅（901px・963px）
FIT_WIDTHS = [
    pytest.param(901, id="w901"),
    pytest.param(963, id="w963"),
    pytest.param(1100, id="w1100"),
    pytest.param(1101, id="w1101"),
    pytest.param(1440, id="w1440"),
    pytest.param(1441, id="w1441"),
]


def _open_story_at(open_story: OpenStory, story_id: str, width: int) -> Page:
    """ストーリーを指定の幅で開き、Storybook の body の余白を削除して返却する。"""
    page = open_story(story_id)
    page.set_viewport_size({"width": width, "height": 600})
    page.wait_for_function(f"innerWidth === {width}")
    page.add_style_tag(content=NO_BODY_PADDING)
    page.evaluate("document.fonts.ready")
    return page


@pytest.mark.parametrize("width", FIT_WIDTHS)
def test_filter_diff_medium_when_width(open_story: OpenStory, width: int) -> None:
    """絞り込み・表示の設定・コメントのボタンを出して差分を表示しても、幅 901〜1441px でページもトップバーも横にはみ出さず、変更履歴のボタンは表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備・実行
    page = _open_story_at(open_story, "shared-topbar--filter-diff-medium", width)
    measured = as_dict(cast("object", page.evaluate(FIT_SCRIPT)))
    # 検証
    assert measured["pageFits"]
    assert measured["barFits"]
    assert measured["historyFits"]


@pytest.mark.parametrize("width", FIT_WIDTHS)
def test_filter_diff_offline_when_width(open_story: OpenStory, width: int) -> None:
    """サーバーにつながらず差分を表示しても、幅 901〜1441px でページもトップバーも横にはみ出さず、変更履歴のボタンは表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備・実行
    page = _open_story_at(open_story, "shared-topbar--filter-diff-offline", width)
    measured = as_dict(cast("object", page.evaluate(FIT_SCRIPT)))
    # 検証
    assert measured["pageFits"]
    assert measured["barFits"]
    assert measured["historyFits"]


def test_filter_diff_medium_when_long_title(open_story: OpenStory) -> None:
    """題名が長くても、幅 1101px でページもトップバーも横にはみ出さず、変更履歴のボタンは表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備
    page = _open_story_at(open_story, "shared-topbar--filter-diff-medium", 1101)
    page.evaluate(
        "title => { const e = document.querySelector('header > span[title]:not([role])'); e.textContent = title; e.title = title; }",
        LONG_TITLE,
    )
    # 実行
    measured = as_dict(cast("object", page.evaluate(FIT_SCRIPT)))
    # 検証
    assert measured["pageFits"]
    assert measured["barFits"]
    assert measured["historyFits"]


# 幅 390〜900px で全てのボタンを出す 4 つの状態と、部品設計『トップバー』が見せ方に挙げた幅
CONNECTED_DIFF = "shared-topbar--filter-diff-narrow"
CONNECTED_HISTORY = "shared-topbar--filter-history-narrow"
OFFLINE_DIFF = "shared-topbar--filter-diff-offline-narrow"
OFFLINE_HISTORY = "shared-topbar--filter-offline-narrow"

NARROW_STORY_WIDTHS = {
    OFFLINE_DIFF: [390, 405, 480, 481, 519, 900],
    OFFLINE_HISTORY: [390, 480, 481, 616, 900],
    CONNECTED_HISTORY: [390, 480, 481, 492, 900],
    CONNECTED_DIFF: [390, 480, 481, 900],
}

NARROW_STORY_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, widths in NARROW_STORY_WIDTHS.items()
    for width in widths
]

DIFF_STORY_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id in (OFFLINE_DIFF, CONNECTED_DIFF)
    for width in NARROW_STORY_WIDTHS[story_id]
]

OFFLINE_STORY_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id in (OFFLINE_DIFF, OFFLINE_HISTORY)
    for width in NARROW_STORY_WIDTHS[story_id]
]

# 要素の間隔: 差分を出している間はどの幅でも 8px、差分を出していない間は 480px 以下で 3px・481〜900px で 8px
GAP_CASES = [
    pytest.param(
        story_id,
        width,
        "8px" if story_id in (OFFLINE_DIFF, CONNECTED_DIFF) or width > 480 else "3px",
        id=f"{story_id.removeprefix('shared-topbar--')}-w{width}",
    )
    for story_id, widths in NARROW_STORY_WIDTHS.items()
    for width in widths
]

# ページがはみ出さないことと、トップバーの表示中のボタンが表示幅の中にあることを同じ瞬間に読み込む
BUTTONS_FIT_SCRIPT = """() => {
  const outside = [...document.querySelectorAll('header button')]
    .filter(b => b.getClientRects().length > 0)
    .filter(b => { const r = b.getBoundingClientRect(); return r.left < 0 || r.right > innerWidth; })
    .map(b => b.getAttribute('aria-label') || b.className);
  return {
    pageFits: document.documentElement.scrollWidth <= innerWidth,
    barFits: document.querySelector('header').scrollWidth <= document.querySelector('header').clientWidth,
    outside,
  };
}"""

# ツール名のマーカーが見えているか・トップバーの要素の間隔を読み込む
BRAND_VISIBLE_SCRIPT = "() => document.querySelector('header > span:first-child').getClientRects().length > 0"
BAR_GAP_SCRIPT = "() => getComputedStyle(document.querySelector('header')).columnGap"


def _open_narrow_story_at(open_story: OpenStory, story_id: str, width: int) -> Page:
    """狭い幅のストーリーを指定の幅で開く（ストーリーが持つ余白のままで、画面と同じ幅で測る）。"""
    page = open_story(story_id)
    page.set_viewport_size({"width": width, "height": 844})
    page.wait_for_function(f"innerWidth === {width}")
    page.evaluate("document.fonts.ready")
    return page


@pytest.mark.parametrize(("story_id", "width"), NARROW_STORY_CASES)
def test_filter_narrow_states_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """幅 390〜900px で全てのボタンを出しても、ページもトップバーも横にはみ出さず、全てのボタンが表示幅の中にある（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = cast("object", page.evaluate(BUTTONS_FIT_SCRIPT))
    # 検証
    assert measured == {"pageFits": True, "barFits": True, "outside": []}


@pytest.mark.parametrize(("story_id", "width"), DIFF_STORY_CASES)
def test_filter_narrow_history_button_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """差分を出している間は、幅 390〜900px で変更履歴のボタンが表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = as_dict(cast("object", page.evaluate(FIT_SCRIPT)))
    # 検証
    assert measured["historyFits"]


@pytest.mark.parametrize(("story_id", "width"), OFFLINE_STORY_CASES)
def test_filter_narrow_offline_icon_only_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """サーバーにつながらない間は、幅 390〜900px で接続の状態がマーカーだけになり、状態と読み込んだ日時は読み上げとツールチップに残る（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    status = cast("object", page.evaluate(STATUS_SCRIPT))
    # 検証
    assert page.locator("header [role=status] svg").is_visible()
    assert status == {"srOnly": "サーバーにつながりません（10/04 11:21 に読んだ記録）", "shown": True, "title": None}


@pytest.mark.parametrize(
    ("width", "visible"),
    [
        pytest.param(390, False, id="w390"),
        pytest.param(405, False, id="w405"),
        pytest.param(480, False, id="w480"),
        pytest.param(481, True, id="w481"),
        pytest.param(519, True, id="w519"),
        pytest.param(900, True, id="w900"),
    ],
)
def test_filter_diff_offline_narrow_brand_when_width(open_story: OpenStory, width: int, *, visible: bool) -> None:
    """つながらない＋差分では、幅 480px 以下でツール名のマーカーを隠し、481px 以上で出す（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, OFFLINE_DIFF, width)
    # 実行
    shown = cast("object", page.evaluate(BRAND_VISIBLE_SCRIPT))
    # 検証
    assert shown is visible


@pytest.mark.parametrize(("story_id", "width", "gap"), GAP_CASES)
def test_filter_narrow_gap_when_width(open_story: OpenStory, story_id: str, width: int, gap: str) -> None:
    """トップバーの要素の間隔は、差分を出している間はどの幅でも 8px、出していない間は 480px 以下で 3px・481〜900px で 8px にする（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = cast("object", page.evaluate(BAR_GAP_SCRIPT))
    # 検証
    assert measured == gap


def test_search_key_hint(open_story: OpenStory) -> None:
    """検索の起点は `aria-keyshortcuts="Control+K Meta+K"` を持ち、右端の kbd にキーの案内（macOS は ⌘K）を出す。読み上げ名は「すべての項目を検索」（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--overview")
    # 検証
    trigger = page.locator('header button[aria-label=すべての項目を検索]')
    assert trigger.get_attribute("aria-keyshortcuts") == "Control+K Meta+K"
    assert trigger.get_attribute("aria-label") == "すべての項目を検索"
    assert trigger.locator("kbd").inner_text() in ("Ctrl+K", "⌘K")


# 幅 320〜389px で全てのボタンを出す 4 つの状態
FIT_NARROWEST = "shared-topbar--fit-narrowest"
FIT_NARROWEST_DIFF = "shared-topbar--fit-narrowest-diff"
FIT_NARROWEST_OFFLINE = "shared-topbar--fit-narrowest-offline"
FIT_NARROWEST_OFFLINE_DIFF = "shared-topbar--fit-narrowest-offline-diff"

# 幅 320〜389px で、絞り込みに件数の札を持たない状態
FIT_NARROWEST_NO_COUNT = "shared-topbar--fit-narrowest-no-count"

# 部品設計『トップバー』が見せ方に挙げた、幅 389px 以下の幅
NARROWEST_WIDTHS = [320, 361, 389]

# 幅 389px 以下の状態と幅の組
NARROWEST_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id in (FIT_NARROWEST, FIT_NARROWEST_DIFF, FIT_NARROWEST_OFFLINE, FIT_NARROWEST_OFFLINE_DIFF)
    for width in NARROWEST_WIDTHS
]

# 差分を出している状態と幅の組
NARROWEST_DIFF_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id in (FIT_NARROWEST_DIFF, FIT_NARROWEST_OFFLINE_DIFF)
    for width in NARROWEST_WIDTHS
]

# 状態と幅と、ツール名のマーカーを隠すか（差分を出している状態だけ隠す）の組
NARROWEST_PACKING_CASES = [
    pytest.param(story_id, width, brand_hidden, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, brand_hidden in (
        (FIT_NARROWEST, False),
        (FIT_NARROWEST_DIFF, True),
        (FIT_NARROWEST_OFFLINE, False),
        (FIT_NARROWEST_OFFLINE_DIFF, True),
    )
    for width in NARROWEST_WIDTHS
]

# トップバーの要素の間隔・左右の余白、表示の設定・絞り込み・コメントのボタンの左右の余白とマーカーと件数の間隔、ツール名の文字とマーカーが隠れているかを同じ瞬間に読み込む
BAR_SHAPE_SCRIPT = """() => {
  const bar = getComputedStyle(document.querySelector('header'));
  const buttons = ['header button[aria-label=表示の設定]', 'header button[aria-label^=絞り込み]', 'header button[aria-label^=コメント]'].map((selector) => {
    const style = getComputedStyle(document.querySelector(selector));
    const label = getComputedStyle(document.querySelector(`${selector} .mantine-Button-label`));
    return [style.paddingLeft, style.paddingRight, label.columnGap];
  });
  const hidden = (selector) => document.querySelector(selector).getClientRects().length === 0;
  return {
    gap: bar.columnGap,
    padding: [bar.paddingLeft, bar.paddingRight],
    buttons,
    nameHidden: hidden('header > span:first-child > span'),
    brandHidden: hidden('header > span:first-child'),
  };
}"""

# マーカーだけのボタン（検索・変更履歴・ライト / ダーク）の幅と高さを読み込む
ICON_BUTTON_SIZES_SCRIPT = """() => ['header button[aria-label=すべての項目を検索]', 'header button[aria-label^=変更履歴]', 'header button[data-theme]'].map((selector) => {
  const r = document.querySelector(selector).getBoundingClientRect();
  return [r.width, r.height];
})"""

# 幅 390〜480px で詰め方が有効になるとき（`test_fit_wide_icon_buttons_when_width`）のマーカーだけのボタンの幅と高さ
FIT_WIDE_ICON_BUTTON_SIZE = [28, 32]

# 幅 389px 以下のマーカーだけのボタンの幅と高さ。つながらず差分を出している間だけ幅 26px にする
NARROWEST_ICON_BUTTON_CASES = [
    pytest.param(story_id, width, size, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, size in (
        (FIT_NARROWEST, [28, 32]),
        (FIT_NARROWEST_DIFF, [28, 32]),
        (FIT_NARROWEST_OFFLINE, [28, 32]),
        (FIT_NARROWEST_OFFLINE_DIFF, [26, 32]),
    )
    for width in NARROWEST_WIDTHS
]


@pytest.mark.parametrize(("story_id", "width"), NARROWEST_CASES)
def test_fit_narrowest_states_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """幅 320・361・389px で全てのボタンを出しても、ページもトップバーも横にはみ出さず、全てのボタンが表示幅の中にある（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = cast("object", page.evaluate(BUTTONS_FIT_SCRIPT))
    # 検証
    assert measured == {"pageFits": True, "barFits": True, "outside": []}


@pytest.mark.parametrize(("story_id", "width"), NARROWEST_DIFF_CASES)
def test_fit_narrowest_history_button_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """差分を出している間は、幅 320・361・389px で変更履歴のボタンが表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = as_dict(cast("object", page.evaluate(FIT_SCRIPT)))
    # 検証
    assert measured["historyFits"]


@pytest.mark.parametrize(("story_id", "width", "brand_hidden"), NARROWEST_PACKING_CASES)
def test_fit_narrowest_packing_when_width(open_story: OpenStory, story_id: str, width: int, *, brand_hidden: bool) -> None:
    """幅 389px 以下では、要素の間隔 1px・左右の余白 8px、表示の設定・絞り込み・コメントのボタンの左右の余白とマーカーと件数の間隔 2px（差分ありでも）に詰め、ツール名の文字を隠し、差分を出している間だけマーカーも隠す（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = cast("object", page.evaluate(BAR_SHAPE_SCRIPT))
    # 検証
    assert measured == {
        "gap": "1px",
        "padding": ["8px", "8px"],
        "buttons": [["2px", "2px", "2px"], ["2px", "2px", "2px"], ["2px", "2px", "2px"]],
        "nameHidden": True,
        "brandHidden": brand_hidden,
    }


@pytest.mark.parametrize(("story_id", "width", "size"), NARROWEST_ICON_BUTTON_CASES)
def test_fit_narrowest_icon_buttons_when_width(open_story: OpenStory, story_id: str, width: int, size: list[int]) -> None:
    """幅 389px 以下では、マーカーだけのボタン（検索・変更履歴・ライト / ダーク）を高さ 32px・幅 28px に統一して縮ませない。つながらず差分を出している間だけ幅 26px にする（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    sizes = cast("object", page.evaluate(ICON_BUTTON_SIZES_SCRIPT))
    # 検証
    assert sizes == [size] * 3


def test_fit_narrowest_offline_diff_max_content(open_story: OpenStory) -> None:
    """つながらず差分を出す状態は、収める最大の中身（絞り込みのバッジ 2 桁・コメントの件数 99+）を出す（正常系）。"""
    # 準備・実行
    page = open_story(FIT_NARROWEST_OFFLINE_DIFF)
    # 検証
    assert page.locator("header button[aria-label^=絞り込み] .mantine-Button-label > span[aria-hidden]").inner_text() == "12"
    assert page.locator("header button[aria-label^=コメント] .mantine-Button-label > span:last-child").inner_text() == "99+"


# 幅 390px の見た目（幅 389px 以下の詰め方が有効にならない既存の狭い幅の作り）の期待値
DEFAULT_BUTTON_PADDING = [["6px", "6px", "4px"]] * 3
DIFF_BUTTON_PADDING = [["4px", "4px", "4px"], ["6px", "6px", "4px"], ["6px", "6px", "4px"]]
WIDTH_390_SHAPES = [
    pytest.param(
        FIT_NARROWEST,
        {"gap": "3px", "buttons": DEFAULT_BUTTON_PADDING, "nameHidden": False, "brandHidden": False},
        id="fit-narrowest",
    ),
    pytest.param(
        FIT_NARROWEST_DIFF,
        {"gap": "8px", "buttons": DIFF_BUTTON_PADDING, "nameHidden": True, "brandHidden": False},
        id="fit-narrowest-diff",
    ),
    pytest.param(
        FIT_NARROWEST_OFFLINE,
        {"gap": "3px", "buttons": DEFAULT_BUTTON_PADDING, "nameHidden": False, "brandHidden": False},
        id="fit-narrowest-offline",
    ),
    pytest.param(
        OFFLINE_DIFF,
        {"gap": "8px", "buttons": DIFF_BUTTON_PADDING, "nameHidden": True, "brandHidden": True},
        id="filter-diff-offline-narrow",
    ),
]


@pytest.mark.parametrize(("story_id", "expected"), WIDTH_390_SHAPES)
def test_fit_narrowest_unchanged_when_width_390(open_story: OpenStory, story_id: str, expected: dict[str, object]) -> None:
    """幅 390px は既存の狭い幅の見た目のままで、幅 389px 以下の詰め方（間隔 1px・余白 2px）は有効にならない（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, 390)
    # 実行
    measured = cast("object", page.evaluate(BAR_SHAPE_SCRIPT))
    # 検証
    assert measured == {"padding": ["10px", "10px"], **expected}


# 1px ずつ通す幅（既定の中身は 320〜1440px、最大の中身は 320〜389px。最大の中身の 390px 以上は FitWide 系の確認が持つ）と、そのときの画面の高さ
DEFAULT_CONTENT_EVERY_WIDTH = range(320, 1441)
MAX_CONTENT_EVERY_WIDTH = range(320, 390)
NARROWEST_HEIGHT = 844

# ストーリーの引数の上書き: 既定の中身（絞り込みのバッジ 2・コメントの件数 3。FitNarrowestOfflineDiff は既定が最大の中身のため明示する）と、収める最大の中身（絞り込みのバッジ 12・コメントの件数 99+）
STORY_DEFAULT_CONTENT = "&args=filterCount:2;commentCount:3"
STORY_MAX_CONTENT = "&args=filterCount:12;commentCount:120"

# 4 つの状態を、既定の中身と最大の中身で開く組（引数の上書きと、1px ずつ通す幅）
NARROWEST_CONTENT_CASES = [
    pytest.param(story_id, args, widths, id=f"{story_id.removeprefix('shared-topbar--')}-{content}")
    for story_id in (FIT_NARROWEST, FIT_NARROWEST_DIFF, FIT_NARROWEST_OFFLINE, FIT_NARROWEST_OFFLINE_DIFF)
    for content, args, widths in (
        ("default", STORY_DEFAULT_CONTENT, DEFAULT_CONTENT_EVERY_WIDTH),
        ("max", STORY_MAX_CONTENT, MAX_CONTENT_EVERY_WIDTH),
    )
]

# 全てのボタンが収まっているときの BUTTONS_FIT_SCRIPT の結果
BUTTONS_ALL_FIT: dict[str, object] = {"pageFits": True, "barFits": True, "outside": []}


def _overflowing_widths(page: Page, widths: range) -> list[int]:
    """表示幅を 1px ずつ変えながらトップバーを測り、横にはみ出した幅（ボタンが幅の外に出た幅を含む）を返却する。"""
    overflowing: list[int] = []
    for width in widths:
        # 幅を変え、画面がその幅になってから測る
        page.set_viewport_size({"width": width, "height": NARROWEST_HEIGHT})
        page.wait_for_function(f"innerWidth === {width}")
        if cast("object", page.evaluate(BUTTONS_FIT_SCRIPT)) != BUTTONS_ALL_FIT:
            overflowing.append(width)
    return overflowing


@pytest.mark.parametrize(("story_id", "args", "widths"), NARROWEST_CONTENT_CASES)
def test_fit_narrowest_every_width(open_story: OpenStory, story_id: str, args: str, widths: range) -> None:
    """幅を 1px ずつ変えても（既定の中身は 320〜1440px、最大の中身は 320〜389px）、ページもトップバーも横にはみ出さず、全てのボタンが表示幅の中にある（正常系）。"""
    # 準備（ストーリーは 1 回だけ開き、表示幅を変えながら測る）
    page = open_story(f"{story_id}{args}")
    page.evaluate("document.fonts.ready")
    # 実行
    overflowing = _overflowing_widths(page, widths)
    # 検証（はみ出した幅をまとめて出す）
    assert overflowing == []


# 幅 390〜480px で全てのボタンを出す 4 つの状態（既定の引数が最大の中身: 絞り込みのバッジ 2 桁・コメントの件数 99+）
FIT_WIDE = "shared-topbar--fit-wide"
FIT_WIDE_DIFF = "shared-topbar--fit-wide-diff"
FIT_WIDE_OFFLINE = "shared-topbar--fit-wide-offline"
FIT_WIDE_OFFLINE_DIFF = "shared-topbar--fit-wide-offline-diff"

# 幅 390〜480px で、つながらず差分を出し、絞り込みに件数の札を持たない状態
FIT_WIDE_OFFLINE_DIFF_NO_FILTER = "shared-topbar--fit-wide-offline-diff-no-filter"

# 1px ずつ通す幅（最大の中身の 390px 以上）
FIT_WIDE_EVERY_WIDTH = range(390, 1441)

# 幅 389px 以下と同じ詰め方が有効になる幅（幅 480px 以下の両端）
FIT_WIDE_PACKED_WIDTHS = [390, 480]

# 差分か接続の状態を出している状態と、ツール名のマーカーを隠すか（差分を出している状態だけ隠す）の組
FIT_WIDE_PACKED_CASES = [
    pytest.param(story_id, width, brand_hidden, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, brand_hidden in (
        (FIT_WIDE_DIFF, True),
        (FIT_WIDE_OFFLINE, False),
        (FIT_WIDE_OFFLINE_DIFF, True),
    )
    for width in FIT_WIDE_PACKED_WIDTHS
]

# 詰め方が有効になる状態と幅の組
FIT_WIDE_PACKED_ICON_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id in (FIT_WIDE_DIFF, FIT_WIDE_OFFLINE, FIT_WIDE_OFFLINE_DIFF)
    for width in FIT_WIDE_PACKED_WIDTHS
]

# 詰め方が有効にならないとき、同じ状態の既定の中身（絞り込みのバッジ 2・コメントの件数 3）と見た目が一致する組（最大の中身の状態、既定の中身の状態、幅）
FIT_WIDE_UNPACKED_CASES = [
    pytest.param(wide_story, default_story, width, id=f"{wide_story.removeprefix('shared-topbar--')}-w{width}")
    for wide_story, default_story, widths in (
        (FIT_WIDE, CONNECTED_HISTORY, [390, 435, 480, 481, 900]),
        (FIT_WIDE_DIFF, CONNECTED_DIFF, [481, 900]),
        (FIT_WIDE_OFFLINE, OFFLINE_HISTORY, [481, 900]),
        (FIT_WIDE_OFFLINE_DIFF, OFFLINE_DIFF, [481, 900]),
    )
    for width in widths
]


def _short_history_button_widths(page: Page, widths: range) -> list[int]:
    """表示幅を 1px ずつ変えながら変更履歴のボタンを測り、表示幅の中で 24px の的を持たなかった幅を返却する。"""
    short: list[int] = []
    for width in widths:
        # 幅を変え、画面がその幅になってから測る
        page.set_viewport_size({"width": width, "height": NARROWEST_HEIGHT})
        page.wait_for_function(f"innerWidth === {width}")
        if not as_dict(cast("object", page.evaluate(FIT_SCRIPT)))["historyFits"]:
            short.append(width)
    return short


@pytest.mark.parametrize("story_id", [FIT_WIDE, FIT_WIDE_DIFF, FIT_WIDE_OFFLINE, FIT_WIDE_OFFLINE_DIFF])
def test_fit_wide_every_width(open_story: OpenStory, story_id: str) -> None:
    """最大の中身（絞り込みのバッジ 2 桁・コメントの件数 99+）を、幅を 1px ずつ変えて 390〜1440px で開いても、ページもトップバーも横にはみ出さず、全てのボタンが表示幅の中にある（正常系）。"""
    # 準備（ストーリーは 1 回だけ開き、表示幅を変えながら測る）
    page = open_story(story_id)
    page.evaluate("document.fonts.ready")
    # 実行
    overflowing = _overflowing_widths(page, FIT_WIDE_EVERY_WIDTH)
    # 検証（はみ出した幅をまとめて出す）
    assert overflowing == []


@pytest.mark.parametrize("story_id", [FIT_WIDE_DIFF, FIT_WIDE_OFFLINE_DIFF])
def test_fit_wide_history_button_every_width(open_story: OpenStory, story_id: str) -> None:
    """差分を出している間は、幅を 1px ずつ変えて 390〜1440px で開いても、変更履歴のボタンが表示幅の中で 24px 以上の的を持つ（正常系）。"""
    # 準備（ストーリーは 1 回だけ開き、表示幅を変えながら測る）
    page = open_story(story_id)
    page.evaluate("document.fonts.ready")
    # 実行
    short = _short_history_button_widths(page, FIT_WIDE_EVERY_WIDTH)
    # 検証（届かなかった幅をまとめて出す）
    assert short == []


@pytest.mark.parametrize(("story_id", "width", "brand_hidden"), FIT_WIDE_PACKED_CASES)
def test_fit_wide_packing_when_width(open_story: OpenStory, story_id: str, width: int, *, brand_hidden: bool) -> None:
    """件数の札が最大の中身で、差分か接続の状態を出している間は、幅 390・480px でも幅 389px 以下と同じ詰め方（間隔 1px・左右の余白 8px・3 つのボタンの余白とマーカーと件数の間隔 2px）にし、ツール名の文字を隠す。差分を出している状態だけマーカーも隠す（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    measured = cast("object", page.evaluate(BAR_SHAPE_SCRIPT))
    # 検証
    assert measured == {
        "gap": "1px",
        "padding": ["8px", "8px"],
        "buttons": [["2px", "2px", "2px"], ["2px", "2px", "2px"], ["2px", "2px", "2px"]],
        "nameHidden": True,
        "brandHidden": brand_hidden,
    }


@pytest.mark.parametrize(("story_id", "width"), FIT_WIDE_PACKED_ICON_CASES)
def test_fit_wide_icon_buttons_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """件数の札が最大の中身で、差分か接続の状態を出している間は、幅 390・480px でもマーカーだけのボタン（検索・変更履歴・ライト / ダーク）を高さ 32px・幅 28px に統一して縮ませない（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    sizes = cast("object", page.evaluate(ICON_BUTTON_SIZES_SCRIPT))
    # 検証
    assert sizes == [FIT_WIDE_ICON_BUTTON_SIZE] * 3


@pytest.mark.parametrize(("wide_story", "default_story", "width"), FIT_WIDE_UNPACKED_CASES)
def test_fit_wide_unpacked_when_width(open_story: OpenStory, wide_story: str, default_story: str, width: int) -> None:
    """詰め方が有効にならない組み合わせ（差分も接続の状態も出していない間の幅 390〜480px、全ての状態の幅 481px 以上）は、件数の札に `data-wide` が付いても、間隔・余白・ボタンの余白が既定の中身の同じ状態と一致する（正常系）。"""
    # 準備・実行
    wide = cast("object", _open_narrow_story_at(open_story, wide_story, width).evaluate(BAR_SHAPE_SCRIPT))
    default = cast("object", _open_narrow_story_at(open_story, default_story, width).evaluate(BAR_SHAPE_SCRIPT))
    # 検証
    assert wide == default


@pytest.mark.parametrize(
    ("filter_count", "comment_count", "filter_mark", "comments_mark"),
    [
        pytest.param(9, 99, None, None, id="filter9-comments99"),
        pytest.param(10, 99, "", None, id="filter10-comments99"),
        pytest.param(9, 100, None, "", id="filter9-comments100"),
        pytest.param(10, 100, "", "", id="filter10-comments100"),
    ],
)
def test_fit_wide_mark_when_count(
    open_story: OpenStory, filter_count: int, comment_count: int, filter_mark: str | None, comments_mark: str | None
) -> None:
    """絞り込みのバッジは 10 以上、コメントの件数は 99 を超えたときだけ、値を持たない `data-wide` を付ける（正常系）。"""
    # 準備・実行
    page = open_story(f"{FIT_WIDE}&args=filterCount:{filter_count};commentCount:{comment_count}")
    # 検証
    assert page.locator("header button[aria-label^=絞り込み] .mantine-Button-label > span[aria-hidden]").get_attribute("data-wide") == filter_mark
    assert page.locator("header button[aria-label^=コメント] .mantine-Button-label > span:last-child").get_attribute("data-wide") == comments_mark


# 押せる的を測る範囲（トップバー）と axe の規則
TOPBAR_SELECTOR = "header"
TARGET_SIZE_RULE = "target-size"

# 見えているボタンのうち、枠が縦横 24px 未満のものの名前と寸法を読み込む
SMALL_BUTTONS_SCRIPT = """(min) => [...document.querySelectorAll('header button')]
  .filter((e) => e.getClientRects().length > 0)
  .map((e) => {
    const r = e.getBoundingClientRect();
    return { button: e.getAttribute('aria-label') || e.className, width: r.width, height: r.height };
  })
  .filter((box) => box.width < min || box.height < min)"""

# 表示の設定・絞り込みのボタンの幅を読み込む
COUNTLESS_BUTTON_WIDTHS_SCRIPT = """() => ['header button[aria-label=表示の設定]', 'header button[aria-label^=絞り込み]'].map((selector) => document.querySelector(selector).getBoundingClientRect().width)"""

# 全てのボタンの押せる的が 24px 以上の状態と幅の組（幅 320・361・389px の 5 状態と、幅 390・480px の 4 状態）
TARGET_SIZE_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, widths in (
        (FIT_NARROWEST, NARROWEST_WIDTHS),
        (FIT_NARROWEST_DIFF, NARROWEST_WIDTHS),
        (FIT_NARROWEST_OFFLINE, NARROWEST_WIDTHS),
        (FIT_NARROWEST_OFFLINE_DIFF, NARROWEST_WIDTHS),
        (FIT_NARROWEST_NO_COUNT, NARROWEST_WIDTHS),
        (FIT_WIDE_DIFF, FIT_WIDE_PACKED_WIDTHS),
        (FIT_WIDE_OFFLINE, FIT_WIDE_PACKED_WIDTHS),
        (FIT_WIDE_OFFLINE_DIFF, FIT_WIDE_PACKED_WIDTHS),
        (FIT_WIDE_OFFLINE_DIFF_NO_FILTER, FIT_WIDE_PACKED_WIDTHS),
    )
    for width in widths
]

# 絞り込みに件数の札を持たない状態と幅の組
COUNTLESS_CASES = [
    pytest.param(story_id, width, id=f"{story_id.removeprefix('shared-topbar--')}-w{width}")
    for story_id, widths in (
        (FIT_NARROWEST_NO_COUNT, NARROWEST_WIDTHS),
        (FIT_WIDE_OFFLINE_DIFF_NO_FILTER, FIT_WIDE_PACKED_WIDTHS),
    )
    for width in widths
]


@pytest.mark.parametrize(("story_id", "width"), TARGET_SIZE_CASES)
def test_fit_target_size_buttons_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """幅 320〜480px で全てのボタンを出しても、トップバーの全てのボタンの矩形が縦横 24px 以上ある（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    small = cast("object", page.evaluate(SMALL_BUTTONS_SCRIPT, TARGET_MIN_PX))
    # 検証（24px に届かなかったボタンをまとめて出す）
    assert small == []


@pytest.mark.parametrize(("story_id", "width"), TARGET_SIZE_CASES)
def test_fit_target_size_axe_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """幅 320〜480px で全てのボタンを出しても、トップバーに axe の `target-size` を適用して違反が無く、規則が実際に要素へ該当している（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    result = axe_rule_results(page, TOPBAR_SELECTOR, TARGET_SIZE_RULE)
    # 検証
    assert result["violations"] == []
    assert result["passes"] != []


@pytest.mark.parametrize(("story_id", "width"), COUNTLESS_CASES)
def test_fit_target_size_countless_buttons_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """絞り込みに件数の札を持たない状態は、表示の設定・絞り込みのボタンがどちらも幅 24px で、22px まで縮まない（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, story_id, width)
    # 実行
    widths = cast("object", page.evaluate(COUNTLESS_BUTTON_WIDTHS_SCRIPT))
    # 検証
    assert widths == [24, 24]


# 保存待ちのボタン
PENDING_BUTTON = "header button[aria-label^=保存待ち]"

# 保存待ちのボタンの左右の余白とマーカーと件数の間隔を読み込む
PENDING_PADDING_SCRIPT = """() => {
  const style = getComputedStyle(document.querySelector('header button[aria-label^=保存待ち]'));
  const label = getComputedStyle(document.querySelector('header button[aria-label^=保存待ち] .mantine-Button-label'));
  return [style.paddingLeft, style.paddingRight, label.columnGap];
}"""

# 保存待ちの状態を幅 320・361・389px で開くための幅の組
PENDING_FIT_CASES = [
    pytest.param(width, id=f"w{width}") for width in NARROWEST_WIDTHS
]


def test_pending(open_story: OpenStory) -> None:
    """絞り込みとコメントのボタンの間に、重ねた紙のアイコンとマーカーの色の塗りの件数を出し、「保存待ち」はツールチップと読み上げに持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--pending")
    # 検証
    button = page.get_by_role("button", name="保存待ち（5 件）")
    assert button.count() == 1
    assert button.get_attribute("aria-expanded") == "false"
    assert button.inner_text().strip() == "5"
    assert _tip(page, PENDING_BUTTON) == "保存待ち"
    assert button.locator("svg").count() == 1
    assert cast("object", page.eval_on_selector(f"{PENDING_BUTTON} .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT)) != TRANSPARENT
    # 並びは 絞り込み → 保存待ち → コメント
    order = cast("list[float]", page.evaluate(
        "() => [...document.querySelectorAll('header button[aria-label^=絞り込み], header button[aria-label^=保存待ち], header button[aria-label^=コメント]')]"
        ".map(b => b.getBoundingClientRect().left)"
    ))
    assert order == sorted(order)


def test_pending_open(open_story: OpenStory) -> None:
    """保存待ちのパネルを開いている。保存待ちのボタンを選んだ見た目にし、コメントのボタンは選んでいない見た目のまま（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--pending-open")
    # 検証
    assert page.get_attribute(PENDING_BUTTON, "aria-expanded") == "true"
    assert cast("object", page.eval_on_selector(PENDING_BUTTON, BACKGROUND_SCRIPT)) != TRANSPARENT
    assert page.get_attribute("header button[aria-label^=コメント]", "aria-expanded") == "false"
    assert cast("object", page.eval_on_selector("header button[aria-label^=コメント]", BACKGROUND_SCRIPT)) == TRANSPARENT


def test_pending_blocked(open_story: OpenStory) -> None:
    """書き込めない編集がある。マーカーを警告に替え、件数の塗りを失敗の赤にして、読み上げの名前にも書き込む（正常系）。"""
    # 準備
    normal = open_story("shared-topbar--pending")
    normal_fill = cast("object", normal.eval_on_selector(f"{PENDING_BUTTON} .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT))
    normal_icon = cast("object", normal.eval_on_selector(f"{PENDING_BUTTON} svg", "e => e.innerHTML"))
    # 実行
    page = open_story("shared-topbar--pending-blocked")
    # 検証
    assert page.get_attribute(PENDING_BUTTON, "aria-label") == "保存待ち（3 件・書き込めない編集あり）"
    assert cast("object", page.eval_on_selector(f"{PENDING_BUTTON} .mantine-Button-label > span:last-child", BACKGROUND_SCRIPT)) != normal_fill
    assert cast("object", page.eval_on_selector(f"{PENDING_BUTTON} svg", "e => e.innerHTML")) != normal_icon


def test_pending_many(open_story: OpenStory) -> None:
    """100 件以上。件数を 99+ にし、読み上げの名前には実際の件数を持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--pending-many")
    # 検証
    assert page.inner_text(f"{PENDING_BUTTON} .mantine-Button-label > span:last-child") == "99+"
    assert page.get_attribute(PENDING_BUTTON, "aria-label") == "保存待ち（120 件）"


def test_pending_narrow(open_story: OpenStory) -> None:
    """幅 390px。保存待ちのボタンはマーカーと件数だけのまま、ツール名の文字を隠す。ほかのボタンを隠さず横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("shared-topbar--pending-narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行
    measured = cast("object", page.evaluate(BUTTONS_FIT_SCRIPT))
    # 検証
    assert page.is_visible(f"{PENDING_BUTTON} svg")
    assert page.inner_text(PENDING_BUTTON).strip() == "7"
    assert not page.is_visible("header > span:first-child > span")
    assert page.is_visible("header > span:first-child")
    for selector in ("header button[aria-label^=絞り込み]", "header button[aria-label=表示の設定]", "header button[aria-label^=コメント]", "header button[aria-label^=変更履歴]"):
        assert page.is_visible(selector), selector
    assert measured == {"pageFits": True, "barFits": True, "outside": []}


@pytest.mark.parametrize("width", PENDING_FIT_CASES)
def test_pending_fit_narrowest_when_width(open_story: OpenStory, width: int) -> None:
    """幅 320・361・389px で、保存待ち・絞り込み・表示の設定・コメント・変更履歴を全て出しても横にはみ出さず、保存待ちのボタンも左右の余白 2px・マーカーと件数の間隔 2px・幅 24px 以上に詰める（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, "shared-topbar--pending-fit-narrowest", width)
    # 実行
    measured = cast("object", page.evaluate(BUTTONS_FIT_SCRIPT))
    padding = cast("object", page.evaluate(PENDING_PADDING_SCRIPT))
    button_width = page.locator(PENDING_BUTTON).bounding_box()
    assert button_width is not None
    # 検証
    assert measured == {"pageFits": True, "barFits": True, "outside": []}
    assert padding == ["2px", "2px", "2px"]
    assert button_width is not None
    assert button_width["width"] >= 24
    assert page.inner_text(f"{PENDING_BUTTON} .mantine-Button-label > span:last-child") == "99+"


# 幅 1100px 以下で、音声入力中の表示の文字を隠す幅
VOICE_MEDIUM_SIZE: ViewportSize = {"width": 1100, "height": 600}

# 音声入力中の表示とコメントのボタンの左右の位置を読み込む
VOICE_BOXES_SCRIPT = """() => {
  const box = (selector) => {
    const r = document.querySelector(selector).getBoundingClientRect();
    return { left: r.left, right: r.right, width: r.width };
  };
  return { voice: box('header button[aria-label$="入力欄へ移動"]'), comments: box('header button[aria-label^="コメント（"]') };
}"""


def test_voice_recording(open_story: OpenStory) -> None:
    """録音中。コメントのボタンの左隣に、マイクのアイコンと経過の時間のボタンを出し、「音声入力中」はツールチップと読み上げに持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-recording")
    # 検証
    button = page.get_by_role("button", name="音声入力中（D-022 へのコメント）。録音中の入力欄へ移動")
    assert button.count() == 1
    assert button.inner_text().split() == ["0:12"]
    assert button.get_attribute("title") is None
    assert _tip(page, "header button[aria-label^=音声入力中]") == "音声入力中: D-022 へのコメント。押すと録音中の入力欄へ移動します"
    boxes = as_dict(cast("object", page.evaluate(VOICE_BOXES_SCRIPT)))
    assert as_float(as_dict(boxes["voice"])["right"]) <= as_float(as_dict(boxes["comments"])["left"])


def test_voice_recording_when_medium(open_story: OpenStory) -> None:
    """幅 1100px 以下の録音中。文字を隠し、アイコンと経過の時間だけにする（正常系）。"""
    # 準備
    page = open_story("shared-topbar--voice-recording")
    # 実行
    page.set_viewport_size(VOICE_MEDIUM_SIZE)
    page.wait_for_function("innerWidth === 1100")
    # 検証
    button = page.get_by_role("button", name="音声入力中（D-022 へのコメント）。録音中の入力欄へ移動")
    assert button.inner_text().split() == ["0:12"]


def test_voice_transcribing(open_story: OpenStory) -> None:
    """文字起こし中。アイコンを回るマーカーに替え、ツールチップと読み上げを「文字起こし中」にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-transcribing")
    # 検証
    button = page.get_by_role("button", name="文字起こし中（D-022 へのコメント）。入力欄へ移動")
    assert button.count() == 1
    assert button.inner_text().strip() == ""
    assert _tip(page, "header button[aria-label^=文字起こし中]") == "文字起こし中: D-022 へのコメント。押すと入力欄へ移動します"


def test_voice_paused(open_story: OpenStory) -> None:
    """一時停止中。枠をトップバーの線の色に戻し、一時停止のアイコンと止まった経過の時間を出し、「一時停止中」はツールチップと読み上げに持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-paused")
    # 検証
    button = page.get_by_role("button", name="一時停止中（D-022 へのコメント）。録音中の入力欄へ移動")
    assert button.count() == 1
    assert button.inner_text().split() == ["0:12"]
    assert cast("object", button.evaluate(SAME_COLOR_AS_VAR_SCRIPT, ["borderTopColor", "--mantine-color-topbar-line"]))
    assert _tip(page, "header button[aria-label^=一時停止中]") == "一時停止中: D-022 へのコメント。押すと録音中の入力欄へ移動します"


def test_voice_recording_narrow(open_story: OpenStory) -> None:
    """幅 390px の録音中。マイクのアイコンだけのボタンにし、名前は読み上げとツールチップに持つ。ページは横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("shared-topbar--voice-recording-narrow")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    button = page.get_by_role("button", name="音声入力中（D-022 へのコメント）。録音中の入力欄へ移動")
    assert button.inner_text().strip() == ""
    assert button.get_attribute("title") is None
    assert _tip(page, "header button[aria-label^=音声入力中]") == "音声入力中: D-022 へのコメント。押すと録音中の入力欄へ移動します"
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_discarded(open_story: OpenStory) -> None:
    """録音中に行き先の項目が削除され、録音を破棄した。トップバーの下のバーに理由と閉じる × を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-discarded")
    # 検証
    assert page.get_by_role("status").filter(has_text="録音を破棄しました").inner_text().strip() == "D-022 が削除されたため、録音を破棄しました。"
    assert page.get_by_role("button", name="入力欄を開く").count() == 0
    assert page.get_by_role("button", name="閉じる").count() == 1


def test_voice_failed(open_story: OpenStory) -> None:
    """入力欄が画面に無い間に、「レビューに追加」で終えた全文をレビュー中に溜められなかった。バーに理由と「入力欄を開く」・閉じる × を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-failed")
    # 検証
    status = page.get_by_role("status").filter(has_text="レビューに追加できませんでした")
    assert status.inner_text().strip() == "D-022 へのコメントをレビューに追加できませんでした。文字起こしの結果は入力欄に残しています。"
    assert page.get_by_role("button", name="入力欄を開く").count() == 1
    assert page.get_by_role("button", name="閉じる").count() == 1


def test_duplicate_ids(open_story: OpenStory) -> None:
    """重なった ID の通知を、タブのバーの下に出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--duplicate-ids")
    # 検証
    notice = page.get_by_role("alert")
    assert "同じ ID の項目が 2 件あります" in notice.inner_text()
    tabs_box = page.get_by_role("navigation", name="項目の種類").bounding_box()
    assert tabs_box is not None
    notice_box = notice.bounding_box()
    assert notice_box is not None
    assert tabs_box is not None
    assert notice_box is not None
    assert tabs_box["y"] + tabs_box["height"] <= notice_box["y"]


# 更新のボタン
REFRESH_BUTTON = "header button[aria-label$=最新の記録を読み込む]"


def test_refresh(open_story: OpenStory) -> None:
    """つながっている間。接続の状態の位置に回る矢印の更新のボタンだけを出し、名前「最新の記録を読み込む」はツールチップと読み上げに持つ（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--refresh")
    # 検証
    button = page.get_by_role("button", name="最新の記録を読み込む", exact=True)
    assert button.count() == 1
    assert button.inner_text().strip() == ""
    assert button.locator("svg").count() == 1
    assert button.get_attribute("title") is None
    assert _tip(page, REFRESH_BUTTON) == "最新の記録を読み込む"
    assert page.locator("header [role=status]").count() == 0


def test_refresh_stale(open_story: OpenStory) -> None:
    """反映を保留している間。更新のボタンの右上に点を重ね、ツールチップと読み上げの名前を「更新があります。最新の記録を読み込む」にする（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--refresh-stale")
    # 検証
    button = page.get_by_role("button", name="更新があります。最新の記録を読み込む")
    assert button.count() == 1
    assert page.locator(f"{REFRESH_BUTTON} > span[aria-hidden]").count() == 1
    assert _tip(page, REFRESH_BUTTON) == "更新があります。最新の記録を読み込む"


def test_refreshing(open_story: OpenStory) -> None:
    """再接続して読み込み直している間。更新のボタンを回るマーカーにして押せなくする（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--refreshing")
    # 検証
    button = page.get_by_role("button", name="最新の記録を読み込む", exact=True)
    assert button.get_attribute("aria-busy") == "true"
    assert button.is_disabled()
    assert cast("object", button.locator("svg").evaluate("e => getComputedStyle(e).animationName")) != "none"


def test_refresh_offline(open_story: OpenStory) -> None:
    """サーバーにつながらない間。接続の状態のマーカーのすぐ右に更新のボタンを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--refresh-offline")
    # 検証
    status = page.locator("header [role=status]").bounding_box()
    assert status is not None
    button = page.locator(REFRESH_BUTTON).bounding_box()
    assert button is not None
    search = page.get_by_role("button", name="すべての項目を検索").bounding_box()
    assert search is not None
    assert status is not None
    assert button is not None
    assert search is not None
    assert status["x"] + status["width"] <= button["x"]
    assert button["x"] + button["width"] <= search["x"]


@pytest.mark.parametrize(
    ("story_id", "width"),
    [
        pytest.param("shared-topbar--refresh-offline-voice-narrow", 390, id="offline-voice-w390"),
        pytest.param("shared-topbar--refresh-stale-voice-narrow", 390, id="stale-voice-w390"),
        pytest.param("shared-topbar--refresh-narrowest", 320, id="narrowest-w320"),
        pytest.param("shared-topbar--refresh-offline-voice-narrow", 481, id="offline-voice-w481"),
        pytest.param("shared-topbar--refresh-stale-voice-narrow", 481, id="stale-voice-w481"),
        pytest.param("shared-topbar--refresh-narrowest", 481, id="narrowest-w481"),
        pytest.param("shared-topbar--refresh-offline-voice-narrow", 720, id="offline-voice-w720"),
        pytest.param("shared-topbar--refresh-stale-voice-narrow", 720, id="stale-voice-w720"),
        pytest.param("shared-topbar--refresh-narrowest", 720, id="narrowest-w720"),
    ],
)
def test_refresh_narrow_when_width(open_story: OpenStory, story_id: str, width: int) -> None:
    """更新のボタンと、接続の状態・音声入力中の表示・差分の表示・件数が並んでも、詰める間の幅と間隔 1px で収め、トップバーもページも横にはみ出さない（正常系）。"""
    # 準備
    page = open_story(story_id)
    page.set_viewport_size({"width": width, "height": NARROWEST_HEIGHT})
    page.wait_for_function(f"innerWidth === {width}")
    # 実行
    measured = cast("object", page.evaluate(BUTTONS_FIT_SCRIPT))
    spacing = cast("object", page.evaluate("() => { const s = getComputedStyle(document.querySelector('header')); return [s.columnGap, s.paddingLeft]; }"))
    # 検証
    assert page.locator(REFRESH_BUTTON).is_visible()
    assert page.locator("header button[aria-label^=音声入力中]").is_visible()
    assert measured == {"pageFits": True, "barFits": True, "outside": []}
    assert spacing == ["1px", "4px" if width < 390 else "6px"]


def test_session_failed(open_story: OpenStory) -> None:
    """MindStella のセッションの再起動に失敗している。タブのバーの下に状態のバー（理由と「再起動」）を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--session-failed")
    alert = page.get_by_role("alert")
    tabs = page.locator("nav[aria-label=項目の種類]").bounding_box()
    assert tabs is not None
    bar = alert.bounding_box()
    assert bar is not None
    # 検証
    assert alert.inner_text().startswith("MindStella のセッションを再起動できませんでした")
    assert "空いたアカウントがありません。" in alert.inner_text()
    assert alert.get_by_role("button", name="再起動").is_enabled()
    assert tabs is not None
    assert bar is not None
    assert bar["y"] >= tabs["y"] + tabs["height"]


# 残っている録音の帯（トップバーの下の音声入力の帯）の行
VOICE_BAND = "header + div:has([role=status])"


def test_session_closed(open_story: OpenStory) -> None:
    """ワークスペースがクローズしている。タブのバーの下に状態のバー（「クローズしています」と「開き直す」）を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--session-closed")
    status = page.get_by_role("status").filter(has_text="クローズしています")
    tabs = page.locator("nav[aria-label=項目の種類]").bounding_box()
    assert tabs is not None
    bar = status.bounding_box()
    assert bar is not None
    # 検証
    assert status.get_by_role("button", name="開き直す").is_enabled()
    assert tabs is not None
    assert bar is not None
    assert bar["y"] >= tabs["y"] + tabs["height"]


def test_session_waiting(open_story: OpenStory) -> None:
    """バックグラウンド待ち。タブのバーの下に状態のバー（件数と開閉のボタン）を出し、本文を下げる（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--session-waiting")
    status = page.get_by_role("status").filter(has_text="バックグラウンド待ち 1 件")
    tabs = page.locator("nav[aria-label=項目の種類]").bounding_box()
    bar = status.bounding_box()
    # 検証
    assert page.get_by_role("button", name="待っている作業を表示").is_enabled()
    assert tabs is not None
    assert bar is not None
    assert bar["y"] >= tabs["y"] + tabs["height"]


def _band_buttons(page: Page) -> list[str]:
    """帯のボタンの読み上げの名前（文字のボタンは文字）を左から順に返却する。"""
    return as_strs(cast("object", page.locator(VOICE_BAND).locator("button").evaluate_all(
        "(buttons) => buttons.map((b) => b.getAttribute('aria-label') ?? b.textContent.trim())"
    )))


def test_voice_restorable(open_story: OpenStory) -> None:
    """読み込み直した後に残っている録音がある。帯に行き先と長さ・「入力欄を開く」を出し、× を出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-restorable")
    # 検証
    status = page.get_by_role("status").filter(has_text="残っています")
    assert status.inner_text().strip() == "D-022 へのコメントの録音（0:42）が残っています。入力欄を開いて文字起こしするか破棄してください。"
    assert _band_buttons(page) == ["入力欄を開く"]


def test_voice_orphan(open_story: OpenStory) -> None:
    """行き先が無くなった、残っている録音がある。帯に「破棄」「文字起こし」を出し、× を出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-orphan")
    # 検証
    assert page.get_by_role("status").filter(has_text="入れる入力欄がありません").count() == 1
    assert _band_buttons(page) == ["破棄", "文字起こし"]
    assert page.get_by_role("button", name="文字起こし").is_enabled()


def test_voice_orphan_transcribing(open_story: OpenStory) -> None:
    """行き先が無い録音の文字起こし中。「破棄」「文字起こし中」を押せなくし、「文字起こし中」に aria-busy を付ける（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-orphan-transcribing")
    # 検証
    assert _band_buttons(page) == ["破棄", "文字起こし中"]
    assert page.get_by_role("button", name="破棄").is_disabled()
    busy = page.get_by_role("button", name="文字起こし中")
    assert busy.is_disabled()
    assert busy.get_attribute("aria-busy") == "true"


def test_voice_orphan_failed(open_story: OpenStory) -> None:
    """行き先が無い録音の文字起こしの失敗。理由を出し、録音を残したまま「破棄」「文字起こし」を再び押せる（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-orphan-failed")
    # 検証
    assert page.get_by_role("status").filter(has_text="文字起こしできませんでした").count() == 1
    assert _band_buttons(page) == ["破棄", "文字起こし"]
    assert page.get_by_role("button", name="破棄").is_enabled()
    assert page.get_by_role("button", name="文字起こし").is_enabled()


def test_voice_orphan_narrow(open_story: OpenStory) -> None:
    """幅 390px の行き先が無い録音。「破棄」「文字起こし」を文の下の行に右揃えで折り返し、ページを横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("shared-topbar--voice-orphan-narrow")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    text = page.get_by_role("status").filter(has_text="入れる入力欄がありません").bounding_box()
    assert text is not None
    discard = page.get_by_role("button", name="破棄").bounding_box()
    assert discard is not None
    transcribe = page.get_by_role("button", name="文字起こし").bounding_box()
    assert transcribe is not None
    assert text is not None
    assert discard is not None
    assert transcribe is not None
    assert discard["y"] >= text["y"] + text["height"] - 1
    assert transcribe["x"] + transcribe["width"] <= NARROW_SIZE["width"]
    assert NARROW_SIZE["width"] - (transcribe["x"] + transcribe["width"]) < discard["x"]
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_orphan_result(open_story: OpenStory) -> None:
    """行き先が無い録音の文字起こしの結果。次の行に結果を出し、コピーのボタンと × を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-orphan-result")
    # 検証
    assert page.locator(VOICE_BAND).get_by_text("案 A にする。", exact=False).count() == 1
    copy = page.get_by_role("button", name="文字起こしの結果をコピー")
    assert copy.get_attribute("data-tooltip") == "文字起こしの結果をコピー"
    assert _band_buttons(page) == ["文字起こしの結果をコピー", "閉じる"]


def test_voice_orphan_result_narrow(open_story: OpenStory) -> None:
    """幅 390px の文字起こしの結果。結果を折り返し、ページを横にはみ出さない（正常系）。"""
    # 準備
    page = open_story("shared-topbar--voice-orphan-result-narrow")
    # 実行
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    copy = page.get_by_role("button", name="文字起こしの結果をコピー").bounding_box()
    assert copy is not None
    assert copy["x"] + copy["width"] <= NARROW_SIZE["width"]


def test_voice_orphan_discard_confirm(open_story: OpenStory) -> None:
    """行き先が無い録音の破棄の確認。「破棄」で確認のモーダルを出して「キャンセル」へフォーカスを移し、Esc で閉じて「破棄」へ戻る（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-orphan-discard-confirm")
    dialog = page.get_by_role("dialog", name="残っている録音を破棄しますか")
    expect(dialog).to_be_visible()
    # 検証
    expect(dialog).to_have_accessible_description("話した内容は文字起こしせずに破棄します。")
    expect(dialog.get_by_role("button", name="キャンセル")).to_be_focused()
    assert cast("object", dialog.locator("button").evaluate_all("(buttons) => buttons.map((b) => b.textContent.trim())")) == ["キャンセル", "録音を破棄"]
    # 実行（Esc）
    page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("button", name="破棄")).to_be_focused()


def test_voice_not_saved(open_story: OpenStory) -> None:
    """録音を端末に残せない。録音中の表示はそのまま、帯に理由と × を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-not-saved")
    # 検証
    assert page.get_by_role("button", name="音声入力中（D-022 へのコメント）。録音中の入力欄へ移動").count() == 1
    status = page.get_by_role("status").filter(has_text="この端末に録音を残せない")
    assert status.inner_text().strip() == "この端末に録音を残せないため、ページが読み込み直されると録音が失われます。"
    assert _band_buttons(page) == ["閉じる"]


# 録音中に再生を押したときの通知の文
PLAYBACK_BLOCKED_TEXT = "録音中のため、動画・音声を再生できません。録音を終えてから再生してください。"

# 録音が途切れたときの通知の文
STALLED_TEXT = "D-022 へのコメントの録音が途切れました。途切れるまでの録音（0:42）は残っています。入力欄を開いて文字起こしするか破棄してください。"

# 帯の本文の要素
BAND_TEXT = f"{VOICE_BAND} [data-part=band-text]"


def _open_narrow(open_story: OpenStory, story_id: str) -> Page:
    """ストーリーを幅 390px で開き、本文が収まらないことを測って開閉のボタンが出るまで待つ。"""
    page = open_story(story_id)
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    expect(page.locator(VOICE_BAND).get_by_role("button", name="通知の全文を表示")).to_be_visible()
    return page


def _band_folded(page: Page) -> bool:
    """帯の本文が 1 行に折りたたまれ、中身が見えている高さを超えているかを返却する。"""
    return as_bool(cast("object", page.locator(BAND_TEXT).evaluate("e => getComputedStyle(e).webkitLineClamp === '1' && e.scrollHeight > e.clientHeight")))


def _right_of_text(page: Page, name: str) -> bool:
    """名前のボタンが帯の本文と同じ行の右にあるかを返却する。"""
    text = page.locator(BAND_TEXT).bounding_box()
    assert text is not None
    button = page.locator(VOICE_BAND).get_by_role("button", name=name, exact=True).bounding_box()
    assert button is not None
    assert text is not None
    assert button is not None
    return button["x"] >= text["x"] + text["width"] - 1 and button["y"] < text["y"] + text["height"] and button["x"] + button["width"] <= NARROW_SIZE["width"]


def test_voice_playback_blocked(open_story: OpenStory) -> None:
    """録音中に資料の動画・音声の再生を押した。録音中の表示はそのまま、帯にマイクのマーカー・文・× を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-playback-blocked")
    # 検証
    assert page.get_by_role("button", name="音声入力中（D-022 へのコメント）。録音中の入力欄へ移動").count() == 1
    assert page.locator(BAND_TEXT).inner_text().strip() == PLAYBACK_BLOCKED_TEXT
    assert cast("object", page.locator(VOICE_BAND).locator("svg").first.evaluate(SAME_COLOR_AS_VAR_SCRIPT, ["color", "--mantine-color-text"]))
    assert _band_buttons(page) == ["閉じる"]


def test_voice_playback_blocked_narrow(open_story: OpenStory) -> None:
    """幅 390px の録音中の再生の通知。文を 1 行に折りたたみ、開閉のボタンと × を右に残す（正常系）。"""
    # 準備・実行
    page = _open_narrow(open_story, "shared-topbar--voice-playback-blocked-narrow")
    # 検証
    assert _band_folded(page)
    assert _band_buttons(page) == ["通知の全文を表示", "閉じる"]
    assert _right_of_text(page, "通知の全文を表示")
    assert _right_of_text(page, "閉じる")
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_stalled(open_story: OpenStory) -> None:
    """録音が途切れた。音声入力中の表示を出さず、帯に警告のマーカー・文・「入力欄を開く」を出し、× を出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--voice-stalled")
    # 検証
    assert page.locator('header button[aria-label^="音声入力中"]').count() == 0
    assert page.locator(BAND_TEXT).inner_text().strip() == STALLED_TEXT
    assert cast("object", page.locator(VOICE_BAND).locator("svg").first.evaluate(SAME_COLOR_AS_VAR_SCRIPT, ["color", "--mantine-color-st-review"]))
    assert _band_buttons(page) == ["入力欄を開く"]


def test_voice_stalled_narrow(open_story: OpenStory) -> None:
    """幅 390px の録音の途切れの通知。文を 1 行に折りたたみ、開閉のボタンと「入力欄を開く」を右に残す（正常系）。"""
    # 準備・実行
    page = _open_narrow(open_story, "shared-topbar--voice-stalled-narrow")
    # 検証
    assert _band_folded(page)
    assert _band_buttons(page) == ["通知の全文を表示", "入力欄を開く"]
    assert _right_of_text(page, "通知の全文を表示")
    assert _right_of_text(page, "入力欄を開く")
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_stalled_long_label_narrow(open_story: OpenStory) -> None:
    """幅 390px で行き先の名前が長い録音の途切れの通知。文を 1 行に折りたたみ、開閉のボタンと「入力欄を開く」を押し出さない（正常系）。"""
    # 準備・実行
    page = _open_narrow(open_story, "shared-topbar--voice-stalled-long-label-narrow")
    # 検証
    assert _band_folded(page)
    assert _right_of_text(page, "通知の全文を表示")
    assert _right_of_text(page, "入力欄を開く")
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_stalled_long_label_narrow_expanded(open_story: OpenStory, page: Page) -> None:
    """幅 390px で通知の全文を開いた。文を帯の中で折り返し、開閉のボタンで 1 行に戻す（正常系）。"""
    # 準備（ストーリーの操作が開閉のボタンを押せるように、開く前に幅を 390px にする）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-topbar--voice-stalled-long-label-narrow-expanded")
    collapse = page.locator(VOICE_BAND).get_by_role("button", name="通知を折りたたむ")
    expect(collapse).to_have_attribute("aria-expanded", "true")
    # 検証
    assert cast("object", page.locator(BAND_TEXT).evaluate("e => e.scrollHeight <= e.clientHeight && e.getBoundingClientRect().height > parseFloat(getComputedStyle(e).lineHeight) * 1.5"))
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
    # 実行
    collapse.click()
    # 検証
    expect(page.locator(VOICE_BAND).get_by_role("button", name="通知の全文を表示")).to_have_attribute("aria-expanded", "false")
    assert _band_folded(page)


# 「CLAUDE.md」タブと、件数の後ろの保存待ちのマーカー
CLAUDE_MD_TAB = "nav[aria-label=項目の種類] a[data-tab=claude-md]"


def test_claude_md_pending(open_story: OpenStory) -> None:
    """「CLAUDE.md」タブを開き、件数の後ろに保存待ちのマーカーを出す。検討事項のタブの差分の点とは、位置と形状で見分けられる（正常系）。"""
    # 準備・実行
    page = open_story("shared-topbar--claude-md-pending")
    tab = page.locator(CLAUDE_MD_TAB)
    # 検証
    expect(tab).to_have_attribute("aria-current", "page")
    mark = tab.locator("[data-kind=pending]")
    expect(mark).to_be_visible()
    count_box, mark_box = tab.get_by_text("6", exact=True).bounding_box(), mark.bounding_box()
    assert count_box is not None
    assert mark_box is not None
    assert mark_box["x"] >= count_box["x"] + count_box["width"]
    expect(tab.get_by_text("新規・変更・削除した項目があります")).to_have_count(0)
    decisions = page.locator("nav[aria-label=項目の種類] a[data-tab=decisions]")
    expect(decisions.get_by_text("新規・変更・削除した項目があります")).to_have_count(1)
    expect(decisions.locator("[data-kind]")).to_have_count(0)


def test_claude_md_blocked(open_story: OpenStory) -> None:
    """「CLAUDE.md」タブに書き込めない編集がある。マーカーを、保存待ちと異なる警告の見た目にする（正常系）。"""
    # 準備
    color = "(element) => getComputedStyle(element).color"
    page = open_story("shared-topbar--claude-md-pending")
    pending = cast("object", page.locator(f"{CLAUDE_MD_TAB} [data-kind=pending]").evaluate(color))
    # 実行
    page = open_story("shared-topbar--claude-md-blocked")
    mark = page.locator(f"{CLAUDE_MD_TAB} [data-kind=blocked]")
    # 検証
    expect(mark).to_be_visible()
    assert cast("object", mark.evaluate(color)) != pending


def test_claude_md_pending_narrow(open_story: OpenStory, page: Page) -> None:
    """幅 390px で「CLAUDE.md」タブを開くと、タブのバーの中のみを横にスクロールして見える位置に出し、横にはみ出さない（正常系）。"""
    # 準備（ストーリーを幅 390px で描く）
    page.set_viewport_size(NARROW_SIZE)
    # 実行
    open_story("shared-topbar--claude-md-pending-narrow")
    # 検証
    # スクロールの位置は整数で指定するため、タブの幅が小数の場合に 1px 未満だけ外へ出る
    expect(page.locator(CLAUDE_MD_TAB)).to_be_in_viewport(ratio=0.99)
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True
    assert cast("object", page.get_by_role("banner").evaluate("(element) => element.scrollWidth <= element.clientWidth")) is True


@pytest.mark.parametrize(
    ("state", "activity", "name"),
    [
        pytest.param("session-working", "working", "作業中", id="working"),
        pytest.param("session-background", "background", "バックグラウンド待ち", id="background"),
        pytest.param("session-idle", "idle", "待機", id="idle"),
        pytest.param("session-stopped", "stopped", "停止", id="stopped"),
        pytest.param("session-unknown", "unknown", "状態を取得できません", id="unknown"),
    ],
)
def test_session_activity(open_story: OpenStory, state: str, activity: str, name: str) -> None:
    """題名の右に、セッションの状態のアイコンを出す（正常系）。"""
    # 準備・実行
    page = open_story(f"shared-topbar--{state}")
    # 検証
    button = page.locator("header button[data-activity]")
    assert button.get_attribute("data-activity") == activity
    assert button.get_attribute("aria-label") == f"セッションの状態: {name}"
    title, icon = page.locator("header > span[title]:not([role])").bounding_box(), button.bounding_box()
    search = page.locator("header button[aria-label=すべての項目を検索]").bounding_box()
    assert title is not None
    assert icon is not None
    assert search is not None
    assert title["x"] + title["width"] <= icon["x"]
    assert icon["x"] + icon["width"] <= search["x"]


@pytest.mark.parametrize(
    ("state", "size"),
    [
        pytest.param("session-narrow", NARROW_SIZE, id="narrow"),
        pytest.param("session-narrowest", {"width": 320, "height": 600}, id="narrowest"),
    ],
)
def test_session_activity_when_narrow(open_story: OpenStory, state: str, size: ViewportSize) -> None:
    """題名を隠す幅では、アイコンを左端に出し、横にはみ出さない（正常系）。"""
    # 準備
    page = open_story(f"shared-topbar--{state}")
    # 実行
    page.set_viewport_size(size)
    page.wait_for_function("(width) => innerWidth === width", arg=size["width"])
    # 検証
    lefts = "(() => [...document.querySelectorAll('header button')].filter((e) => e.offsetParent !== null).map((e) => [e.getBoundingClientRect().left, e.hasAttribute('data-activity')]).sort((a, b) => a[0] - b[0])[0][1])()"
    assert cast("object", page.evaluate(lefts)) is True
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True
    assert cast("object", page.evaluate("[...document.querySelectorAll('header button')].every((e) => e.getBoundingClientRect().right <= innerWidth)")) is True


# 詰める間の件数の札と未読の点を確認する幅（幅 389px 以下の詰め方・既存の狭い幅・詰める間の上限）
CROWDED_WIDTHS = [320, 390, 720]

# 件数の札（絞り込み・保存待ち・コメント）と未読の点を、同じ瞬間に読み込む。
# texts は札の文字、under は札の右端を押したときに受けるボタンの名前、hidden は隠れている辺、overlaps は未読の点と重なる札。
# 隠れている辺は、一時的に押せる状態にして、上下左右の端の 1px 内側に描かれているものが自身かで判定する（切り取りと、ほかの要素の下になることの両方を検出する）
CROWDED_BADGES_SCRIPT = """() => {
  const selectors = {
    filter: 'header button[aria-label^=絞り込み] .mantine-Button-label > span[aria-hidden]',
    pending: 'header button[aria-label^=保存待ち] .mantine-Button-label > span:last-child',
    comments: 'header button[aria-label^=コメント] .mantine-Button-label > span:last-child',
  };
  const badges = Object.entries(selectors).map(([name, selector]) => [name, document.querySelector(selector)]).filter(([, badge]) => badge !== null);
  const dot = document.querySelector('header button[aria-label^=コメント] span[aria-hidden]');
  const box = (element) => element.getBoundingClientRect();
  const under = badges.map(([name, badge]) => {
    const r = box(badge);
    return [name, document.elementFromPoint(r.right - 2, (r.top + r.bottom) / 2)?.closest('button')?.getAttribute('aria-label')?.split('（')[0] ?? null];
  });
  const marks = [...badges, ['dot', dot]];
  for (const [, mark] of marks) mark.style.pointerEvents = 'auto';
  const hidden = marks.flatMap(([name, mark]) => {
    const r = box(mark);
    const [x, y] = [(r.left + r.right) / 2, (r.top + r.bottom) / 2];
    return [['left', r.left + 1, y], ['right', r.right - 1, y], ['top', x, r.top + 1], ['bottom', x, r.bottom - 1]]
      .filter(([, px, py]) => !mark.contains(document.elementFromPoint(px, py)))
      .map(([side]) => `${name}-${side}`);
  });
  for (const [, mark] of marks) mark.style.pointerEvents = '';
  const d = box(dot);
  const overlaps = badges
    .filter(([, badge]) => { const r = box(badge); return r.left < d.right && d.left < r.right && r.top < d.bottom && d.top < r.bottom; })
    .map(([name]) => name);
  return { texts: Object.fromEntries(badges.map(([name, badge]) => [name, badge.textContent])), under: Object.fromEntries(under), hidden, overlaps };
}"""

# 札の右端を押したときに受けるボタン（それぞれの右隣のボタン）
CROWDED_UNDER = {"filter": "保存待ち", "pending": "コメント", "comments": "ダークに切り替え"}


@pytest.mark.parametrize("width", CROWDED_WIDTHS)
def test_crowded_badges_when_width(open_story: OpenStory, width: int) -> None:
    """詰める間の 1 桁の札と未読の点を切り取らず、互いに重ねずに表示し、札の右端は下にある右隣のボタンで受ける（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, "shared-topbar--crowded-badges", width)
    # 実行
    boxes = as_dict(cast("object", page.evaluate(DOT_BOXES_SCRIPT)))
    measured = cast("object", page.evaluate(CROWDED_BADGES_SCRIPT))
    # 検証（未読の点の中心は、吹き出しのアイコンの右下にある）
    assert measured == {"texts": {"filter": "3", "pending": "4", "comments": "3"}, "under": CROWDED_UNDER, "hidden": [], "overlaps": []}
    assert as_float(boxes["dotCenterX"]) > as_float(boxes["iconCenterX"])
    assert as_float(boxes["dotCenterY"]) > as_float(boxes["iconCenterY"])
    assert cast("object", page.evaluate(BUTTONS_FIT_SCRIPT)) == BUTTONS_ALL_FIT


@pytest.mark.parametrize("width", CROWDED_WIDTHS)
def test_crowded_badges_wide_when_width(open_story: OpenStory, width: int) -> None:
    """詰める間の 2 桁の札の全体を、右隣のボタンより手前に表示する（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, "shared-topbar--crowded-badges-wide", width)
    # 実行
    measured = cast("object", page.evaluate(CROWDED_BADGES_SCRIPT))
    # 検証
    assert measured == {"texts": {"filter": "12", "pending": "12", "comments": "12"}, "under": CROWDED_UNDER, "hidden": [], "overlaps": []}
    assert cast("object", page.evaluate(BUTTONS_FIT_SCRIPT)) == BUTTONS_ALL_FIT


@pytest.mark.parametrize("width", CROWDED_WIDTHS)
def test_crowded_badges_many_when_width(open_story: OpenStory, width: int) -> None:
    """詰める間の `99+` の札の全体を、右隣のボタンより手前に表示する（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, "shared-topbar--crowded-badges-many", width)
    # 実行
    measured = cast("object", page.evaluate(CROWDED_BADGES_SCRIPT))
    # 検証
    assert measured == {"texts": {"filter": "12", "pending": "99+", "comments": "99+"}, "under": CROWDED_UNDER, "hidden": [], "overlaps": []}
    assert cast("object", page.evaluate(BUTTONS_FIT_SCRIPT)) == BUTTONS_ALL_FIT


@pytest.mark.parametrize("width", CROWDED_WIDTHS)
def test_crowded_badges_zero_when_width(open_story: OpenStory, width: int) -> None:
    """詰める間の 0 件の札は、背景をトップバーの背景色にしてボタンの枠線を隠し、未読の点と重ねずに全体を表示する（正常系）。"""
    # 準備
    page = _open_narrow_story_at(open_story, "shared-topbar--crowded-badges-zero", width)
    # 実行
    measured = as_dict(cast("object", page.evaluate(CROWDED_BADGES_SCRIPT)))
    # 検証
    assert (measured["texts"], measured["hidden"], measured["overlaps"]) == ({"pending": "4", "comments": "0"}, [], [])
    badge = page.locator("header button[aria-label^=コメント] .mantine-Button-label > span:last-child")
    assert cast("object", badge.evaluate(SAME_COLOR_AS_VAR_SCRIPT, ["backgroundColor", "--mantine-color-topbar-bg"]))
    assert cast("object", page.evaluate(BUTTONS_FIT_SCRIPT)) == BUTTONS_ALL_FIT
