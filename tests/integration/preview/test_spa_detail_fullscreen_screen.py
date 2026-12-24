"""画面設計『詳細の全画面.tsx』の結合テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import Page, ViewportSize, expect
from preview_escape_helpers import (
    ESCAPE_DOC_ID,
    ESCAPE_DOC_TITLE,
    ESCAPE_PARTS,
    EscapePart,
    open_escape_body,
)
from preview_spa_helpers import assert_bottom_aligned, open_spa
from preview_voice_helpers import (
    ADD_BUTTON,
    ADDED_TEXT,
    FAKE_MIC_SCRIPT,
    RECORDING_BUTTONS,
    VOICE_TIMEOUT_MS,
    assert_mic_blocked_after_click,
    read_review_comments,
    start_recording,
    wait_transcription_status,
)

from external_source_fixtures import EXT_DOC_NAME, EXT_DOC_PATH, FEATURE, external_item
from integration.voice_button_helpers import assert_voice_buttons

if TYPE_CHECKING:
    from preview_fixture_types import (
        StartFakeTranscriber,
        WriteExternalPreview,
        WritePreview,
        WriteReviewPreview,
    )
    from preview_fixture_types import StartVoicePreview as _StartVoicePreview

    from workspace_fixtures import MakeComment, WriteComments
    from workspace_fixtures import MakeItem as _MakeItem


def test_opens_and_returns(page: Page, spa_preview: str) -> None:
    """全画面で開き、元の大きさへ戻す（正常系）。"""
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog.get_by_role("heading", name="決め方")).to_be_visible()
    expect(page.get_by_role("complementary", name="詳細")).to_have_count(0)
    dialog.get_by_role("button", name="元の大きさに戻す").click()
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()
    expect(page).not_to_have_url(re.compile("full=1"))


def test_comment_input_visible(page: Page, spa_preview: str) -> None:
    """サーバーの配信で開いたときは、全画面の下端にも詳細パネルと同じコメントの入力を出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    # 検証
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog.get_by_role("textbox", name="D-1 へのコメント")).to_be_visible()
    expect(dialog.get_by_role("button", name="レビューに追加")).to_be_visible()


def test_voice_input_when_service_stopped(
    page: Page,
    make_item: _MakeItem,
    start_voice_preview: _StartVoicePreview,
    unreachable_transcriber_url: str,
) -> None:
    """文字起こしのサービスが起動していないときは、マイクのボタンを押せなくし、押すと理由を結果の行に出す（正常系）。"""
    # 準備
    url, _ = start_voice_preview(unreachable_transcriber_url, make_item("D-1"))
    # 実行
    open_spa(page, url, "?tab=decisions&id=D-1&full=1")
    # 検証
    assert_mic_blocked_after_click(page.locator("[role=dialog] form[data-id='D-1']"), "[role=status]")


def test_voice_input_added(
    page: Page,
    make_item: _MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_preview: _StartVoicePreview,
) -> None:
    """全画面のコメントの入力でも、録音中は一時停止・「挿入」・「レビューに追加」を並べ、「レビューに追加」で文字起こしの結果をその項目へのコメントとしてレビュー中に溜めて入力欄を空にする（正常系）。"""
    # 準備
    fake = start_fake_transcriber("done")
    url, root = start_voice_preview(fake.url, make_item("D-1"))
    page.add_init_script(FAKE_MIC_SCRIPT)
    with wait_transcription_status(page):
        open_spa(page, url, "?tab=decisions&id=D-1&full=1")
    form = page.locator("[role=dialog] form[data-id='D-1']")
    start_recording(form)
    assert_voice_buttons(form, [*RECORDING_BUTTONS, ADD_BUTTON])
    # 実行
    form.get_by_role("button", name="レビューに追加", exact=True).click()
    # 検証
    expect(form.locator("[role=status]")).to_have_text(ADDED_TEXT, timeout=VOICE_TIMEOUT_MS)
    expect(form.locator("textarea")).to_have_value("")
    assert read_review_comments(root) == [("D-1", None, "案 A にする")]


@pytest.mark.parametrize(
    "size",
    [pytest.param({"width": 1280, "height": 800}, id="wide"), pytest.param({"width": 390, "height": 844}, id="phone")],
)
def test_comment_input_at_bottom(page: Page, spa_preview: str, size: ViewportSize) -> None:
    """全画面のコメントの入力は、モーダルの下端に間を空けずに出す（正常系）。"""
    # 準備
    page.set_viewport_size(size)
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    # 検証
    dialog = page.get_by_role("dialog", name="記録の形")
    form = dialog.locator("form[data-id='D-1']")
    expect(form).to_be_visible()
    assert_bottom_aligned(form, dialog)


def test_supplement_tabs_and_side_toc(page: Page, spa_preview: str) -> None:
    """全画面にも見出しの本文・関連・コメントのボタンと右側の目次を出す。広い全画面では目次を右端の線で出し、線に乗せて開いた目次の項目を押すとその見出しへ移る（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog.get_by_role("group", name="詳細の表示").get_by_role("button")).to_have_count(3)
    expect(dialog.get_by_role("group", name="詳細の表示").get_by_role("button", name="本文", exact=True)).to_have_attribute("aria-pressed", "true")
    expect(dialog.get_by_role("tablist")).to_have_count(0)
    expect(dialog.get_by_role("button", name="本文の目次")).to_have_count(0)
    dialog.get_by_role("heading", name="決め方").wait_for()
    rail = dialog.locator("aside.mdmark-side-toc[data-mode=hover] .mdmark-side-toc-rail")
    expect(rail).to_be_visible()
    box = rail.bounding_box()
    assert box is not None
    # 実行
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    nav = dialog.get_by_role("navigation", name="右側の目次")
    expect(nav).to_be_visible()
    nav.get_by_role("link", name="決め方").click()
    # 検証
    expect(dialog.get_by_role("heading", name="決め方")).to_be_in_viewport()


def test_tab_kept_between_panel_and_fullscreen(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """詳細パネルで選んだタブを全画面でも選んだまま出し、元の大きさへ戻しても保つ（正常系）。"""
    # 準備
    url = write_preview(
        make_item("A-1", title="関連を持つ資料", status="確認中", related=[{"to": "D-1", "type": "see_also"}]),
        make_item("D-1", title="関係する検討事項", status="未決定"),
    )
    open_spa(page, url, "?tab=docs&id=A-1")
    panel = page.get_by_role("complementary", name="詳細")
    panel.get_by_role("group", name="詳細の表示").get_by_role("button", name="関連").click()
    # 実行（全画面にする）
    panel.get_by_role("button", name="全画面表示").click()
    # 検証
    dialog = page.get_by_role("dialog", name="関連を持つ資料")
    expect(dialog.get_by_role("group", name="詳細の表示").get_by_role("button", name="関連")).to_have_attribute("aria-pressed", "true")
    expect(dialog.get_by_role("heading", name="関連する項目")).to_be_visible()
    # 実行（元の大きさへ戻す）
    dialog.get_by_role("button", name="元の大きさに戻す").click()
    # 検証
    expect(panel.get_by_role("group", name="詳細の表示").get_by_role("button", name="関連")).to_have_attribute("aria-pressed", "true")
    expect(panel.get_by_role("heading", name="関連する項目")).to_be_visible()


def test_sibling_nav_in_fullscreen(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """一覧から開いた項目を全画面にしても、見出しに一覧の並びの前後を出し、前後へ移れる（正常系）。"""
    # 準備
    url = write_preview(*(make_item(f"T-{number}") for number in (1, 2, 3)))
    open_spa(page, url, "?tab=tasks")
    page.locator("li.mdmark-view-card[data-key='T-1']").click()
    page.get_by_role("button", name="全画面表示").click()
    nav = page.get_by_role("group", name="一覧の並び")
    # 検証
    expect(nav).to_have_text("1 / 3")
    # 実行
    nav.get_by_role("button", name="一覧の次の項目").click()
    # 検証
    expect(page).to_have_url(re.compile(r"id=T-2"))
    expect(page).to_have_url(re.compile(r"full=1"))


def test_fullscreen_size(page: Page, spa_preview: str) -> None:
    """全画面のモーダルを窓の幅と高さの 90% の大きさで、上下左右に同じ間を空けて中央に出す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 1920, "height": 1000})
    # 実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    box = page.get_by_role("dialog", name="記録の形").bounding_box()
    # 検証
    assert box is not None
    assert abs(box["width"] - 1920 * 0.9) <= 2
    assert abs(box["height"] - 1000 * 0.9) <= 2
    assert abs(box["x"] - 1920 * 0.05) <= 2
    assert abs(box["y"] - 1000 * 0.05) <= 2


def test_favorite_star_in_fullscreen(page: Page, write_preview: WritePreview, make_item: _MakeItem) -> None:
    """詳細の全画面の見出しの星で開いている項目を登録し、全画面のまま星を塗る（正常系）。"""
    # 準備
    url = write_preview(make_item("T-1", title="星の項目"))
    open_spa(page, url, "?tab=tasks&id=T-1&full=1")
    star = page.get_by_role("button", name="星の項目をお気に入りに登録")
    expect(star).to_have_attribute("aria-pressed", "false")
    # 実行
    with page.expect_response("**/api/favorites"):
        star.click()
    # 検証
    expect(star).to_have_attribute("aria-pressed", "true")
    expect(page).to_have_url(re.compile(r"full=1"))


def test_copy_path_visible(page: Page, spa_preview: str) -> None:
    """全画面の見出しにも、詳細パネルと同じパスのコピーのボタンを出す（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    # 検証
    expect(dialog.get_by_role("button", name="パスをコピー")).to_be_visible()
    expect(dialog.get_by_role("button", name="パスをコピー")).to_have_attribute("data-tooltip", "パスをコピー")


def test_external_doc_visible(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """外部の資料は、全画面にも詳細パネルと同じ札・パス・AI が修正できない理由と、配信元から取得した本文を出し、「編集する」を出さない（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1", ref=FEATURE))
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&full=1")
    dialog = page.get_by_role("dialog", name=EXT_DOC_NAME)
    # 検証
    external = dialog.locator("[data-key=external]")
    expect(external).to_contain_text("外部")
    expect(external).to_contain_text(f"ext / {FEATURE}")
    expect(external.get_by_text(EXT_DOC_PATH, exact=True)).to_be_visible()
    expect(dialog.get_by_role("note")).to_contain_text("AI はこの資料を修正できません。")
    expect(dialog).to_contain_text("最初の台詞")
    expect(dialog.get_by_role("button", name="編集する")).to_have_count(0)


def test_external_unavailable_visible(page: Page, write_external_preview: WriteExternalPreview) -> None:
    """配信元につながらない外部の資料は、全画面にも文言と「再試行」を出す（正常系）。"""
    # 準備
    url, _world = write_external_preview(external_item("A-1"), start_pi=False)
    # 実行
    open_spa(page, url, "?tab=docs&id=A-1&full=1")
    dialog = page.get_by_role("dialog", name=EXT_DOC_NAME)
    # 検証
    expect(dialog.get_by_role("alert")).to_contain_text("配信元につながらないため、本文を表示できません。")
    expect(dialog.get_by_role("button", name="再試行")).to_be_visible()


def test_focus_returned(page: Page, spa_preview: str) -> None:
    """詳細パネルから開いた全画面を「元の大きさに戻す」・Esc・外側の押下で閉じると、「全画面表示」へフォーカスを戻す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1")
    opener = page.get_by_role("complementary", name="詳細").get_by_role("button", name="全画面表示")
    dialog = page.get_by_role("dialog", name="記録の形")
    # 実行（「元の大きさに戻す」）
    opener.click()
    dialog.get_by_role("button", name="元の大きさに戻す").click()
    # 検証
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()
    # 実行（Esc）
    opener.click()
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    # 検証
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()
    # 実行（外側の幕を押す）
    opener.click()
    expect(dialog).to_be_visible()
    page.mouse.click(5, 5)
    # 検証
    expect(dialog).to_have_count(0)
    expect(opener).to_be_focused()


def test_focus_returned_when_opened_by_url(page: Page, spa_preview: str) -> None:
    """URL で直接開いた全画面を閉じても、詳細パネルの「全画面表示」へフォーカスを移す（正常系）。"""
    # 準備
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    expect(page.get_by_role("dialog", name="記録の形")).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.get_by_role("complementary", name="詳細").get_by_role("button", name="全画面表示")).to_be_focused()


def test_focus_returned_when_narrow(page: Page, spa_preview: str) -> None:
    """「全画面表示」を出さない幅で全画面を閉じると、詳細パネルの本文のスクロール領域へフォーカスを移す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": 600, "height": 844})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    expect(page.get_by_role("dialog", name="記録の形")).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(page.get_by_role("complementary", name="詳細").get_by_role("region", name="詳細の本文")).to_be_focused()


@pytest.mark.parametrize("width", [pytest.param(320, id="narrowest"), pytest.param(390, id="phone"), pytest.param(900, id="boundary")])
def test_restore_when_narrow(page: Page, spa_preview: str, width: int) -> None:
    """幅 900px 以下でも、「元の大きさに戻す」の全体をスクロールせずに出し、押すと詳細パネルに戻す（正常系）。"""
    # 準備
    page.set_viewport_size({"width": width, "height": 844})
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    restore = dialog.get_by_role("button", name="元の大きさに戻す")
    expect(restore).to_be_in_viewport(ratio=1)
    # 実行
    restore.click()
    # 検証
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()


def test_restore_tooltip(page: Page, spa_preview: str) -> None:
    """元の大きさに戻すボタンのツールチップは「元の大きさに戻す（Esc）」（正常系）。"""
    # 準備・実行
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    # 検証
    dialog = page.get_by_role("dialog", name="記録の形")
    expect(dialog.get_by_role("button", name="元の大きさに戻す")).to_have_attribute("data-tooltip", "元の大きさに戻す（Esc）")


@pytest.mark.parametrize("part", [pytest.param(part, id=name) for name, part in ESCAPE_PARTS.items()])
def test_escape_when_part_open(page: Page, write_edit_preview: WriteReviewPreview, make_item: _MakeItem, part: EscapePart) -> None:
    """全画面の本文の部品を開いている間の Esc は部品のみを閉じ、次の Esc で元の大きさに戻す（正常系）。"""
    # 準備
    open_escape_body(page, write_edit_preview, make_item, f"?tab=docs&id={ESCAPE_DOC_ID}&full=1")
    dialog = page.get_by_role("dialog", name=ESCAPE_DOC_TITLE)
    dialog.locator("a.term").first.wait_for()
    part.open(page, dialog)
    expect(part.opened(page)).to_have_count(1)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(part.opened(page)).to_have_count(0)
    expect(dialog).to_be_visible()
    # 実行（2 回目）
    page.keyboard.press("Escape")
    # 検証（2 回目）
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("complementary", name="詳細")).to_be_visible()


def test_escape_when_copy_failed(page: Page, spa_preview: str) -> None:
    """パスのコピーに失敗して出したポップオーバーの中での Esc はポップオーバーのみを閉じ、全画面を閉じない（正常系）。"""
    # 準備
    page.add_init_script("navigator.clipboard.writeText = () => Promise.reject(new Error('denied'));")
    open_spa(page, spa_preview, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    dialog.get_by_role("button", name="パスをコピー").click()
    popover = page.get_by_role("dialog", name="パスをコピーできませんでした。下のパスを選んでコピーしてください。")
    expect(popover).to_be_visible()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(popover).to_have_count(0)
    expect(dialog).to_be_visible()


def test_escape_when_review_editing(
    page: Page, write_review_preview: WriteReviewPreview, make_item: _MakeItem, make_comment: MakeComment, write_comments: WriteComments
) -> None:
    """全画面でレビュー中のコメントを書き換えている間の Esc は書き換えのみを終え、全画面を閉じない（正常系）。"""
    # 準備
    url, root = write_review_preview(make_item("D-1", title="記録の形"))
    write_comments(root, make_comment("C-1", body="確認: でよい"))
    open_spa(page, url, "?tab=decisions&id=D-1&full=1")
    dialog = page.get_by_role("dialog", name="記録の形")
    dialog.get_by_role("group", name="詳細の表示").get_by_role("button", name=re.compile("^コメント")).click()
    row = dialog.locator("li[data-comment='C-1']")
    row.get_by_role("button", name="D-1 へのコメントを修正").click()
    form = row.locator("form[data-part=edit]")
    form.locator("textarea").focus()
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(form).to_have_count(0)
    expect(dialog).to_be_visible()
