"""Esc で重なりの一番上の 1 つのみを閉じることを確認する結合テストが共有する、本文と部品の開き方。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from playwright.sync_api import Locator, Page, expect
from preview_embedded_files_helpers import CLIP_MP4
from preview_spa_helpers import open_spa

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from preview_fixture_types import WriteReviewPreview

    from workspace_fixtures import MakeItem

# 部品を開く資料の ID とタイトル（詳細の全画面のモーダルの読み上げの名前になる）
ESCAPE_DOC_ID = "A-1"
ESCAPE_DOC_TITLE = "保存先の調べ"

# 用語「保存先」のマーカー・脚注・選ぶ段落・表のセルの音声を持つ本文
ESCAPE_BODY = (
    "## 保存先\n\n"
    "保存先を決める段落。[^1]\n\n"
    "[^1]: 脚注の文。\n\n"
    "| 場面 | 音声 |\n| --- | --- |\n| 今 | ![今](../files/se-now.m4a) |\n"
)

# 選んで文字の選択を作る段落の文
SELECTED_TEXT = "保存先を決める段落。"

# 文字の選択の範囲を段落の文字に合わせる
_SELECT_TEXT_JS = """(paragraph) => {
  const range = document.createRange();
  range.selectNodeContents(paragraph.firstChild);
  const selection = getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}"""


@dataclass(frozen=True)
class EscapePart:
    """本文の中で開き、Esc で自分のみを閉じる部品。"""

    # 本文を描いた入れ物（詳細パネルか詳細の全画面）の中で部品を開く
    open: Callable[[Page, Locator], None]
    # 開いている間のみ 1 件になる要素
    opened: Callable[[Page], Locator]


def open_escape_body(page: Page, write_edit_preview: WriteReviewPreview, make_item: MakeItem, search: str) -> Path:
    """部品を持つ本文の資料と用語「保存先」のワークスペースを作り、表のセルの音声を配置して `search` の画面を開く。"""
    url, root = write_edit_preview(
        make_item(ESCAPE_DOC_ID, title=ESCAPE_DOC_TITLE),
        make_item("G-1", title="保存先", meaning="記録を置く場所"),
        bodies={f"{ESCAPE_DOC_ID}.mark.md": ESCAPE_BODY},
    )
    files = root / "files"
    files.mkdir(parents=True, exist_ok=True)
    (files / "se-now.m4a").write_bytes(CLIP_MP4)
    open_spa(page, url, search)
    return root


def blur_focus(page: Page) -> None:
    """フォーカスを外し、どの要素にも無い（`body` にある）状態にする。"""
    page.evaluate("document.activeElement.blur()")
    expect(page.locator("body")).to_be_focused()


def _open_term_tip(page: Page, body: Locator) -> None:
    """本文の用語のマーカーに乗せ、ツールチップを出す。"""
    body.locator("a.term").first.hover()


def _open_footnote(page: Page, body: Locator) -> None:
    """脚注の番号に乗せ、脚注のツールチップを出す。"""
    body.locator(".mdmark-fn-link").first.hover()


def select_body_text(page: Page, body: Locator) -> None:
    """段落の文字を選び、選んだ箇所のコメントの入口を出す。"""
    body.get_by_text(SELECTED_TEXT).first.evaluate(_SELECT_TEXT_JS)
    # 入口は選択を確定したキーを離した時に出る
    page.keyboard.press("Shift")


def _open_export_menu(page: Page, body: Locator) -> None:
    """見出しのエクスポートを押し、メニューのポップオーバーを開く。"""
    body.get_by_role("button", name="エクスポート", exact=True).click()


def _open_media_dialog(page: Page, body: Locator) -> None:
    """表のセルの再生のボタンを押し、再生のダイアログを開く。"""
    body.locator("td button.mdmark-media-open").click()


# 本文の中で開く部品（詳細パネルと詳細の全画面で共通）
ESCAPE_PARTS = {
    "term_tip": EscapePart(open=_open_term_tip, opened=lambda page: page.locator("#term-tip:popover-open")),
    "footnote": EscapePart(open=_open_footnote, opened=lambda page: page.locator(".mdmark-fn-ref.is-open")),
    "selection": EscapePart(
        open=select_body_text,
        opened=lambda page: page.locator(".mdmark-comment-add:not([hidden]), .mdmark-selection-actions:not([hidden])").first,
    ),
    "export_menu": EscapePart(open=_open_export_menu, opened=lambda page: page.get_by_role("dialog", name="エクスポート")),
    "media_dialog": EscapePart(open=_open_media_dialog, opened=lambda page: page.locator("dialog.mdmark-media-modal[open]")),
}
