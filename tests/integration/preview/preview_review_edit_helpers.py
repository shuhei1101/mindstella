"""レビュー中の書き込みの修正の入力を持つ 5 つの画面を、同じ操作で確認する関数。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

from playwright.sync_api import Locator, Page, expect
from preview_comment_helpers import free_comment, read_workspace_yaml
from preview_spa_helpers import open_spa
from preview_voice_helpers import FAKE_MIC_SCRIPT, wait_transcription_status

from json_values import as_dicts, as_str

if TYPE_CHECKING:
    from pathlib import Path

    from preview_fixture_types import StartVoicePreview

    from workspace_fixtures import MakeComment, MakeItem, MakeThread, WriteComments

# 修正の入力を開く画面（レビュー中の書き込みの画面・スレッド・詳細パネル・詳細の全画面・CLAUDE.md のペイン）
type EditScreen = Literal["review", "thread", "panel", "full", "rule"]

# 画面ごとの search params
SCREEN_SEARCH: dict[EditScreen, str] = {
    "review": "?panel=comments&review=1",
    "thread": "?panel=comments&thread=TH-1",
    "panel": "?tab=decisions&id=D-1",
    "full": "?tab=decisions&id=D-1&full=1",
    "rule": "?tab=decisions&rule=local",
}

# 「本文」「コメント」のタブを持つ画面
TABBED_SCREENS: frozenset[EditScreen] = frozenset({"panel", "full", "rule"})

# レビュー中の書き込み 2 件の本文
FIRST_BODY = "1 件目の本文"
SECOND_BODY = "2 件目の本文"

# トップバーの音声入力中の表示の読み上げの名前
RECORDING_NAME = re.compile("^音声入力中（")


def screen_area(page: Page, screen: EditScreen) -> Locator:
    """画面のパネル・モーダル・ペインの要素を返却する。"""
    match screen:
        case "review" | "thread":
            return page.get_by_role("dialog", name="コメント", exact=True)
        case "panel":
            return page.get_by_role("complementary", name="詳細")
        case "full":
            return page.get_by_role("dialog", name="D-1の題")
        case "rule":
            return page.get_by_role("complementary", name="CLAUDE.md のペイン", exact=True)


def comments_tab(page: Page, screen: EditScreen) -> Locator:
    """画面の見出しの「コメント」のタブのボタンを返却する。"""
    return screen_area(page, screen).get_by_role("button", name=re.compile("^コメント（"))


def edit_row(page: Page, screen: EditScreen, comment_id: str) -> Locator:
    """画面の中の、レビュー中の書き込みの行を返却する。"""
    tag = "article" if screen == "thread" else "li"
    return screen_area(page, screen).locator(f"{tag}[data-comment='{comment_id}']")


def edit_form(page: Page, screen: EditScreen, comment_id: str) -> Locator:
    """画面の中の、レビュー中の書き込みの修正の入力を返却する。"""
    return edit_row(page, screen, comment_id).locator("form[data-part=edit]")


def open_edit(page: Page, screen: EditScreen, comment_id: str) -> Locator:
    """行の修正のボタンを押し、開いた修正の入力を返却する。"""
    edit_row(page, screen, comment_id).get_by_role("button", name=re.compile("を修正$")).click()
    form = edit_form(page, screen, comment_id)
    expect(form.locator("textarea")).to_be_visible()
    return form


def write_edit_workspace(
    start_voice_preview: StartVoicePreview,
    transcriber_url: str,
    make_item: MakeItem,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_comments: WriteComments,
    screen: EditScreen,
) -> tuple[str, Path]:
    """D-1・D-2 とオープンのスレッド TH-1 と、画面に並ぶレビュー中の書き込み C-1・C-2 を持つワークスペースを配信し、配信の URL とフォルダを返却する。"""
    url, root = start_voice_preview(transcriber_url, make_item("D-1"), make_item("D-2"), threads=(make_thread("TH-1", target="D-1"),))
    bodies = (("C-1", FIRST_BODY), ("C-2", SECOND_BODY))
    match screen:
        case "thread":
            comments = [free_comment(make_comment(comment_id, body=body, thread="TH-1")) for comment_id, body in bodies]
        case "rule":
            (root / "CLAUDE.local.md").write_text("# 決まり\n", encoding="utf-8")
            comments = [make_comment(comment_id, body=body, target="local-rule") for comment_id, body in bodies]
        case "review" | "panel" | "full":
            comments = [make_comment(comment_id, body=body) for comment_id, body in bodies]
    write_comments(root, *comments)
    return url, root


def open_edit_screen(page: Page, url: str, screen: EditScreen) -> None:
    """偽のマイクを入れて画面を開き、タブを持つ画面では「コメント」を選ぶ。"""
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, SCREEN_SEARCH[screen])
    if screen in TABBED_SCREENS:
        comments_tab(page, screen).click()


def open_detail_comments(page: Page, comment_id: str) -> None:
    """レビュー中の書き込みの画面の行の向けた項目を押して詳細パネルを開き、「コメント」のタブを選ぶ。"""
    edit_row(page, "review", comment_id).get_by_role("button").filter(has_text="D-1の題").click()
    comments_tab(page, "panel").click()


def read_review_bodies(root: Path) -> list[str]:
    """レビュー中の書き込みの本文を、並びの順に返却する。"""
    return [as_str(item["body"]) for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])]


def watch_comment_patches(page: Page) -> list[str]:
    """これから画面が送信する、レビュー中の書き込みの修正の要求の ID を集めるリストを返却する。"""
    patched: list[str] = []
    page.on(
        "request",
        lambda request: patched.append(request.url.rsplit("/", 1)[-1]) if request.method == "PATCH" and "/api/comments/" in request.url else None,
    )
    return patched
