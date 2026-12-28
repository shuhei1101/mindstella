"""部品設計『既定の保存の確認』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import Page, ViewportSize, expect

from integration.layout_settle_helpers import wait_layout_settled

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 320px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 320, "height": 720}

# 確認の中身（モーダルの外枠は確認のダイアログが持つ）
DIALOG = "#storybook-root"



def _open(open_story: OpenStory, state: str) -> Page:
    """ストーリーを開く。"""
    return open_story(f"settings-settingsconfirm--{state}")


def _rows(page: Page) -> list[str]:
    """項目の行の文字を上から返却する。"""
    return page.locator(f"{DIALOG} [data-part=row]").all_inner_texts()


def test_kinds_changed(open_story: OpenStory) -> None:
    """表示する種類を変える。今の既定と保存する値を矢印で並べる。最初のフォーカスの指定は「取り消す」が持つ（正常系）。"""
    # 準備・実行
    page = _open(open_story, "kinds-changed")
    # 検証
    rows = _rows(page)
    assert len(rows) == 1
    assert "メモを表示しない" in rows[0]
    assert "すべて表示" in rows[0]
    assert "変えない" not in page.inner_text(DIALOG)
    assert page.locator(f"{DIALOG} [data-part=row] svg").count() == 1
    # 変える項目は、今の既定と保存する値を読み上げにだけ残す
    assert page.locator(f"{DIALOG} [data-part=row] .mantine-VisuallyHidden-root").all_text_contents() == [
        "今の既定 ",
        "保存する値 ",
    ]
    # 最初のフォーカスは、使用する側のモーダルが `data-autofocus` の要素へ移す
    expect(page.locator(f"{DIALOG} [data-autofocus]")).to_have_text("取り消す")


def test_busy(open_story: OpenStory) -> None:
    """保存している途中。ボタンを押せなくし、文言を替えずに 1 秒を超えたら保存するボタンに回るマーカーを重ねる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "busy")
    # 検証
    buttons = page.locator(f"{DIALOG} [data-part=actions] button")
    assert buttons.evaluate_all("items => items.map(b => b.disabled)") == [True, True]
    page.wait_for_selector(f"{DIALOG} button .mantine-Button-loader", timeout=STORY_TIMEOUT_MS)
    assert page.locator(f"{DIALOG} button .mantine-Button-loader").count() == 1
    assert "保存する" in page.inner_text(f"{DIALOG} [data-part=actions]")
    assert "保存しています" not in page.inner_text(f"{DIALOG} [data-part=actions]")


def test_error_read_only(open_story: OpenStory) -> None:
    """ワークスペースのフォルダに書き込めず保存できなかった。理由と修正方法を出し、もう一度保存できる（正常系）。"""
    # 準備・実行
    page = _open(open_story, "error-read-only")
    # 検証
    alert = page.locator(f"{DIALOG} [data-part=error]")
    assert alert.get_attribute("role") == "alert"
    assert alert.inner_text() == (
        "保存できませんでした。ワークスペースのフォルダに書き込めません（読み取り専用）。"
        "フォルダに書き込めるようにしてから、もう一度保存してください。"
    )
    assert page.get_by_role("button", name="保存する").is_enabled()


def test_error_offline(open_story: OpenStory) -> None:
    """サーバーが止まっていて保存できなかった。コメントを送信できなかったときと同じ直し方を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "error-offline")
    # 検証
    assert page.inner_text(f"{DIALOG} [data-part=error]") == (
        "保存できませんでした。サーバーが止まっています。起動スクリプトで再起動し、"
        "画面を再読み込みしてから保存してください。"
    )


def test_narrow(open_story: OpenStory) -> None:
    """幅 320px で除外した種類が多い。値を折り返す（正常系）。"""
    # 準備・実行
    page = _open(open_story, "narrow")
    page.set_viewport_size(NARROW_SIZE)
    wait_layout_settled(page)
    # 検証
    box = page.locator(DIALOG).bounding_box()
    assert box is not None
    assert box["x"] >= 0
    assert box["x"] + box["width"] <= NARROW_SIZE["width"]
    assert "メモ" in page.inner_text(f"{DIALOG} [data-part=row] >> nth=0")
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth"
    )
