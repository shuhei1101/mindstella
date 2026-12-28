"""部品設計『表示の設定.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

from playwright.sync_api import Page, ViewportSize, expect

from integration.layout_settle_helpers import wait_layout_settled
from json_values import as_dict, as_dicts

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 表示の設定の中身（ストーリーはパネルの見出しの下に配置する）
PANEL = "#storybook-root [data-part=wrap]"

# 区画「表示する種類と並び順」（先頭の区画）
KINDS_SECTION = "fieldset[data-part=kinds]"

# 種類の行（チェックのボックスを持つ行）の名前・チェック・件数を読み込む
_KINDS_SCRIPT = """() => [...document.querySelectorAll('fieldset[data-part=kinds] li[data-part=kind]:not([data-tab-row=external], [data-tab-row=claude-md])')].map((row) => ({
    name: row.querySelector('[data-part=label]').textContent,
    checked: row.querySelector('input').checked,
    count: row.querySelector('[data-part=count]').textContent,
}))"""


def _open(open_story: OpenStory, state: str) -> Page:
    """ストーリーを開く。"""
    return open_story(f"settings-settingspanel--{state}")


def _buttons(page: Page) -> list[str]:
    """パネルの本文のボタンの文字を返却する（並べ替えのつまみは除く）。"""
    return page.locator(f"{PANEL} button:not([data-tab-row] button)").all_inner_texts()


def _tab_rows(page: Page) -> list[str]:
    """並び順の一覧の行のタブを、上から順に返却する。"""
    rows = cast("list[str]", page.eval_on_selector_all("[data-tab-row]", "rows => rows.map(row => row.dataset.tabRow)"))
    return rows


def test_default(open_story: OpenStory) -> None:
    """開いた直後（ワークスペースの既定のまま）。「既定に戻す」と「ワークスペースの既定にする」を出さず、そのことを文言で示す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "default")
    # 検証
    assert page.locator(f"{PANEL} input[type=radio]:not([name=focus-after-add])").count() == 0
    assert _buttons(page) == []
    text = page.inner_text(PANEL)
    assert "ワークスペースの既定のまま表示しています。" in text
    assert "表示する種類は、ワークスペースの既定と同じです。" in text
    # 概要は、チェックのボックスを持たない常に表示の行
    assert page.locator("li[data-part=always]").count() == 1
    assert page.locator("li[data-part=always] input").count() == 0
    assert cast("object", page.locator("li[data-part=all] input").evaluate("box => box.checked")) is True
    assert page.inner_text("li[data-part=all] [data-part=count]") == "7/7"


def test_overridden(open_story: OpenStory) -> None:
    """この端末で変えている。上書きを持つ 4 項目を並べて「既定に戻す」を出し、線で区切った下に「ワークスペースの既定にする」を配置する（正常系）。"""
    # 準備・実行
    page = _open(open_story, "overridden")
    # 検証
    over = page.inner_text(f"{PANEL} [data-part=over]")
    assert "この端末で変えている項目" in over
    assert (
        "表示する種類・ライト / ダーク・表の列（調査）・絞り込み（タスク）" in over
    )
    assert _buttons(page) == ["既定に戻す", "ワークスペースの既定にする"]
    assert page.get_attribute(f"{PANEL} [data-part=save] button", "aria-haspopup") == "dialog"
    # 保存のボタンは、線で区切った下に配置する
    assert (
        cast("object", page.eval_on_selector(f"{PANEL} [data-part=save]", "e => getComputedStyle(e).borderTopWidth"))
        != "0px"
    )


def test_some_kinds_hidden(open_story: OpenStory) -> None:
    """用語集と会話ログを除外した。「すべて」を途中のマーカーにし、`5/7` を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "some-kinds-hidden")
    # 検証
    kinds = as_dicts(cast("object", page.evaluate(_KINDS_SCRIPT)))
    assert [kind["checked"] for kind in kinds] == [True, True, True, True, False, True, False]
    assert cast("object", page.locator("li[data-part=all] input").evaluate("box => box.indeterminate")) is True
    assert page.inner_text("li[data-part=all] [data-part=count]") == "5/7"
    assert [as_dict(kind)["count"] for kind in kinds] == ["12", "5", "8", "3", "9", "4", "20"]


def test_saved(open_story: OpenStory) -> None:
    """既定にした直後。今の選びが既定と同じになり、ボタンの代わりにそのことと保存した通知を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "saved")
    # 検証
    assert "表示する種類は、ワークスペースの既定と同じです。" in page.inner_text(f"{PANEL} [data-part=save]")
    assert _buttons(page) == ["既定に戻す"]
    message = page.locator(f"{PANEL} [data-part=message]")
    assert message.get_attribute("role") == "status"
    assert message.inner_text() == "ワークスペースの既定にしました（10/05 14:20）。"
    assert message.locator("svg").count() == 1


def test_defaults_arrived(open_story: OpenStory) -> None:
    """他の人が保存した既定が届いた。上書きを持たない項目に新規の既定が該当し、パネルに通知を残す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "defaults-arrived")
    # 検証
    message = page.locator(f"{PANEL} [data-part=message]")
    assert message.inner_text() == "ワークスペースの既定が変わりました（10/05 14:22）。"
    assert message.get_attribute("data-kind") == "info"
    assert _buttons(page) == []


def test_no_storage(open_story: OpenStory) -> None:
    """端末の保存領域に書き込めない。選んだ表示は適用するが、開いている間だけであることを先頭に出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "no-storage")
    # 検証
    note = page.locator(f"{PANEL} [data-part=note]")
    assert note.get_attribute("role") == "alert"
    assert note.inner_text() == (
        "この端末に保存できません。選んだ表示は、このページを開いている間だけ当たります。"
    )
    # 先頭に出す
    assert (
        cast("object", page.eval_on_selector(PANEL, "e => e.firstElementChild.dataset.part"))
        == "note"
    )


def test_export(open_story: OpenStory) -> None:
    """配る書き出し。表示する種類は変えられ、「ワークスペースの既定にする」は出さない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "export")
    # 検証
    assert _buttons(page) == ["既定に戻す"]
    assert page.locator(f"{PANEL} [data-part=save]").count() == 0
    assert page.locator(f"{PANEL} {KINDS_SECTION} input").count() == 8


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。画面の幅いっぱいに出し、行の高さと押せる的は変えない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "narrow")
    page.set_viewport_size(NARROW_SIZE)
    wait_layout_settled(page)
    # 検証
    box = page.locator(PANEL).bounding_box()
    assert box is not None
    assert box["width"] <= NARROW_SIZE["width"]
    row = page.locator(f"{KINDS_SECTION} label").first.bounding_box()
    assert row is not None
    assert row["height"] >= 40
    assert cast("object", page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    ))


def test_minimap_hidden(open_story: OpenStory) -> None:
    """差分のミニマップだけを表示しないにした。「詳細に表示するもの」のチェックを解除し、変えている項目に「差分のミニマップ」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "minimap-hidden")
    # 検証（区画「詳細に表示するもの」の中の「差分のミニマップ」のチェックが解除されている）
    section = page.locator(f"{PANEL} fieldset", has_text="詳細に表示するもの")
    assert section.locator("legend").inner_text() == "詳細に表示するもの"
    checkbox = section.get_by_role("checkbox", name="差分のミニマップ")
    assert checkbox.is_checked() is False
    # 検証（変えている項目と「既定に戻す」）
    assert page.inner_text(f"{PANEL} [data-part=over-heading]") == "この端末で変えている項目"
    assert page.inner_text(f"{PANEL} [data-part=over] > span:last-child") == "差分のミニマップ"
    assert _buttons(page) == ["既定に戻す"]
    # 検証（保存のボタンの代わりに、既定と同じ旨を出す）
    assert page.locator(f"{PANEL} [data-part=save] button").count() == 0
    assert "表示する種類は、ワークスペースの既定と同じです。" in page.inner_text(f"{PANEL} [data-part=save]")
    # 検証（表示する種類は既定のまま）
    assert page.inner_text("li[data-part=all] [data-part=count]") == "7/7"


def test_body_view_overridden(open_story: OpenStory) -> None:
    """セクションの折りたたみをオフにした。「詳細に表示するもの」のチェックを切り替え、変えている項目に「セクションの折りたたみ」と「既定に戻す」を出す。表示する種類は既定のままなので、「ワークスペースの既定にする」の代わりに「表示する種類は、ワークスペースの既定と同じです。」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "body-view-overridden")
    section = page.locator(f"{PANEL} fieldset", has_text="詳細に表示するもの")
    names = ["差分のミニマップ", "セクションの折りたたみ"]
    checked = [section.get_by_role("checkbox", name=name).is_checked() for name in names]
    # 検証（区画の中に 2 つのチェックが並び、折りたたみだけがオフ。表の列の固定・見出しの固定・しま模様のチェックは無い）
    assert section.locator("legend").inner_text() == "詳細に表示するもの"
    assert section.locator("input[type=checkbox]").count() == 2
    assert checked == [True, False]
    for removed in ("表の列の固定", "表の見出しの固定", "表のしま模様"):
        assert section.get_by_role("checkbox", name=removed).count() == 0
    # 検証（変えている項目と「既定に戻す」）
    assert page.inner_text(f"{PANEL} [data-part=over] > span:last-child") == "セクションの折りたたみ"
    assert _buttons(page) == ["既定に戻す"]
    # 検証（保存のボタンの代わりに、既定と同じ旨を出す）
    assert page.locator(f"{PANEL} [data-part=save] button").count() == 0
    assert "表示する種類は、ワークスペースの既定と同じです。" in page.inner_text(f"{PANEL} [data-part=save]")
    # 検証（表示する種類は既定のまま）
    assert page.inner_text("li[data-part=all] [data-part=count]") == "7/7"


def test_focus_after_add_coarse(open_story: OpenStory) -> None:
    """タッチの端末で、「レビューに追加」の後のフォーカスが既定の自動。「自動」の下に「この端末では戻しません」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "focus-after-add-coarse")
    section = page.get_by_role("group", name="コメントの入力")
    group = page.get_by_role("group", name="レビューに追加した後のフォーカス")
    # 検証（区画「詳細に表示するもの」の下に区画「コメントの入力」があり、3 つのラジオのうち「自動」が選ばれている）
    assert section.count() == 1
    assert group.get_by_role("radio").count() == 3
    assert group.get_by_role("radio", name=re.compile(r"^自動\s*この端末では戻しません$")).is_checked()
    assert group.get_by_role("radio", name="入力欄へ戻す").is_checked() is False
    assert group.get_by_role("radio", name="戻さない").is_checked() is False
    # 検証（グループの説明が区画の下の説明を指す）
    hint = group.get_attribute("aria-describedby")
    assert hint is not None
    assert page.inner_text(f"#{hint}") == "自動は、マウスで操作する端末では入力欄へ戻し、タッチで操作する端末では戻しません。"
    assert _buttons(page) == []


def test_focus_after_add_overridden(open_story: OpenStory) -> None:
    """「レビューに追加」の後のフォーカスを「戻さない」にした。変えている項目に「レビューに追加した後のフォーカス」と「既定に戻す」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "focus-after-add-overridden")
    group = page.get_by_role("group", name="レビューに追加した後のフォーカス")
    # 検証
    assert group.get_by_role("radio", name="戻さない").is_checked()
    assert "この端末では入力欄へ戻します" in group.inner_text()
    assert _buttons(page) == ["既定に戻す"]
    assert "レビューに追加した後のフォーカス" in page.inner_text(f"{PANEL} [data-part=over] > span:last-child")
    assert "表示する種類は、ワークスペースの既定と同じです。" in page.inner_text(PANEL)


def test_single_key_shortcuts_off(open_story: OpenStory) -> None:
    """1 文字のショートカットをオフにした。区画「キーボード」のチェックが外れ、変えている項目に「1 文字のショートカット」と「既定に戻す」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "single-key-shortcuts-off")
    section = page.get_by_role("group", name="キーボード")
    checkbox = section.get_by_role("checkbox", name="1 文字のショートカットを使用する")
    # 検証
    assert checkbox.is_checked() is False
    assert cast("object", checkbox.evaluate("(box) => document.getElementById(box.getAttribute('aria-describedby')).textContent")) == "オフにすると、詳細の j・k で一覧の前後の項目へ移る操作を受け付けません。"
    text = page.inner_text(PANEL)
    assert "1 文字のショートカット" in text
    assert "既定に戻す" in _buttons(page)
    assert "表示する種類は、ワークスペースの既定と同じです。" in text


def test_favorites_overridden(open_story: OpenStory) -> None:
    """区画「お気に入り」の 2 つを既定と逆にした。チェックが切り替わり、変えている項目に 2 つの名前と「既定に戻す」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "favorites-overridden")
    section = page.get_by_role("group", name="お気に入り")
    first = section.get_by_role("checkbox", name="お気に入りを一番上にする")
    only = section.get_by_role("checkbox", name="お気に入りだけを表示する")
    # 検証
    assert first.is_checked() is False
    assert only.is_checked() is True
    assert cast("object", first.evaluate("(box) => document.getElementById(box.getAttribute('aria-describedby')).textContent")) == "一番上に並べるのはカードの一覧だけで、ボードと表の並びは変えません。"
    over = page.inner_text(f"{PANEL} [data-part=over] > span:last-child")
    assert "お気に入りを一番上にする" in over
    assert "お気に入りだけを表示する" in over
    assert "既定に戻す" in _buttons(page)


def test_tab_order_overridden(open_story: OpenStory) -> None:
    """タブの並び順を変えた。資料と外部を先頭に並べ、変えている項目に「タブの並び順」と「既定に戻す」を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "tab-order-overridden")
    # 検証
    assert _tab_rows(page) == ["docs", "external", "claude-md", "decisions", "tasks", "research", "terms", "notes", "logs"]
    assert page.inner_text(f"{PANEL} [data-part=over] > span:last-child") == "タブの並び順"
    assert _buttons(page) == ["既定に戻す"]


def test_docs_hidden(open_story: OpenStory) -> None:
    """資料を表示しない。「外部」の行のチェックのマーカーも出さず、並びは変えない（正常系）。"""
    # 準備・実行
    page = _open(open_story, "docs-hidden")
    # 検証
    external = page.locator("[data-tab-row=external]")
    assert _tab_rows(page) == ["decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes", "logs"]
    assert page.locator("[data-tab-row=docs] input").is_checked() is False
    assert external.locator("input").count() == 0
    assert "資料と一緒に表示" in external.inner_text()
    # 行のアイコンとつまみの 2 つのみで、チェックのマーカーが無い
    assert external.locator("svg").count() == 2


def test_dragging(open_story: OpenStory) -> None:
    """会話ログのつまみを先頭へドラッグしている途中。ドラッグしている行を移る先の位置に出し、枠線で示す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "dragging")
    page.wait_for_selector("[data-tab-row=logs][data-dragging]")
    # 検証
    row = page.locator("[data-tab-row=logs]")
    assert _tab_rows(page) == ["logs", "decisions", "docs", "external", "claude-md", "tasks", "research", "terms", "notes"]
    assert page.locator("[data-tab-row][data-dragging]").count() == 1
    assert cast("object", row.evaluate("e => getComputedStyle(e).outlineStyle")) == "solid"
    # 枠線を行の外側へ離し、チェックボックスとつまみに重ねない
    assert cast("object", row.evaluate("e => getComputedStyle(e).outlineOffset")) == "4px"


def test_moved_by_key(open_story: OpenStory) -> None:
    """資料のつまみで ↑ を押した。検討事項の前へ移したことを読み上げ、フォーカスはつまみに残る（正常系）。"""
    # 準備・実行
    page = _open(open_story, "moved-by-key")
    # 検証（並びは引数で受けるため、ストーリーの一覧の順は変わらない）
    page.wait_for_function("() => [...document.querySelectorAll('[role=status]')].some((e) => e.textContent === '資料を 9 件中 1 番目に移動しました')")
    assert cast("object", page.evaluate("document.activeElement.getAttribute('aria-label')")) == "資料の並び順を変更"


# 並べ替えのつまみの操作の方法と、出しているボタンのツールチップ
HANDLE_TIP = "ドラッグか ↑・↓ キーで並べ替え"
TIP = "[data-tooltip-layer]:popover-open"

# ホバーで出すまでの 500 ミリ秒を超える時間（ミリ秒）
TIP_WAIT_MS = 700


def test_handle_tooltip(open_story: OpenStory) -> None:
    """並べ替えのつまみは、キーボードのフォーカスで操作の方法のツールチップを上に出し、↑ キーで並べ替えた後も残す（正常系）。"""
    # 準備
    page = _open(open_story, "default")
    handle = page.get_by_role("button", name="資料の並び順を変更")
    handle.focus()
    page.keyboard.press("Tab")
    # 実行
    page.keyboard.press("Shift+Tab")
    # 検証
    expect(handle).to_be_focused()
    expect(page.locator(TIP)).to_have_text(HANDLE_TIP)
    tip, box = page.locator(TIP).bounding_box(), handle.bounding_box()
    assert tip is not None
    assert box is not None
    assert tip["y"] + tip["height"] <= box["y"] + 1
    # 実行
    page.keyboard.press("ArrowUp")
    # 検証
    expect(handle).to_be_focused()
    expect(page.locator(TIP)).to_have_text(HANDLE_TIP)


def test_handle_tooltip_when_dragging(open_story: OpenStory) -> None:
    """マウスでつまみをドラッグしている間は、操作の方法のツールチップを出さない（正常系）。"""
    # 準備
    page = _open(open_story, "default")
    handle = page.get_by_role("button", name="会話ログの並び順を変更")
    handle.hover()
    expect(page.locator(TIP)).to_have_text(HANDLE_TIP)
    start, goal = handle.bounding_box(), page.get_by_role("button", name="検討事項の並び順を変更").bounding_box()
    assert start is not None
    assert goal is not None
    # 実行
    page.mouse.down()
    page.mouse.move(goal["x"] + goal["width"] / 2, goal["y"] + goal["height"] / 2, steps=10)
    expect(page.locator("[data-tab-row=logs][data-dragging]")).to_have_count(1)
    page.wait_for_timeout(TIP_WAIT_MS)
    # 検証
    expect(page.locator(TIP)).to_have_count(0)
    page.mouse.up()
