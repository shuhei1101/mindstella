"""画面設計『既定の保存の確認し.tsx』の結合テスト。"""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from playwright.sync_api import Locator, Page, Route, expect
from preview_fixture_types import WriteReviewPreview
from preview_pending_helpers import assert_waiting, hold_requests, press_twice
from preview_spa_helpers import open_spa
from workspace_fixtures import RECORD_DIR, MakeItem

# 確認のモーダルの見出し
DIALOG_TITLE = "ワークスペースの既定を書き換えますか"


def _open(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> Path:
    """タスクを表示しないにして確認を開き、ワークスペースのフォルダを返却する。"""
    url, root = write_review_preview(make_item("D-1"), make_item("T-1"))
    open_spa(page, url, "?tab=decisions&panel=display")
    panel = page.get_by_role("dialog", name="表示の設定")
    panel.get_by_role("checkbox", name="タスク").click()
    panel.get_by_role("button", name="ワークスペースの既定にする").click()
    return root


def _dialog(page: Page) -> Locator:
    """確認のモーダルを返却する。"""
    return page.get_by_role("dialog", name=DIALOG_TITLE)


def _config(root: Path) -> dict[str, object]:
    """ワークスペースの config.yaml を返却する。"""
    return yaml.safe_load((root / RECORD_DIR / "config.yaml").read_text(encoding="utf-8"))


def test_save(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """「保存する」で既定を書き込んでモーダルを閉じ、表示の設定に保存した旨を残す（正常系）。"""
    # 準備
    root = _open(page, write_review_preview, make_item)
    expect(_dialog(page)).to_contain_text("タスクを表示しない")
    expect(_dialog(page).get_by_role("button", name="取り消す")).to_be_focused()
    # 実行
    _dialog(page).get_by_role("button", name="保存する").click()
    # 検証
    expect(_dialog(page)).to_have_count(0)
    expect(page.get_by_role("dialog", name="表示の設定").locator("[data-part=message]")).to_contain_text("ワークスペースの既定にしました（")
    display = _config(root)["display"]
    assert isinstance(display, dict)
    assert "tasks" not in display["visible_kinds"]


def test_cancel(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """「取り消す」と Esc は何も書き込まずに閉じて表示の設定に戻る（正常系）。"""
    # 準備
    root = _open(page, write_review_preview, make_item)
    before = _config(root)
    # 実行
    page.keyboard.press("Escape")
    # 検証
    expect(_dialog(page)).to_have_count(0)
    expect(page.get_by_role("dialog", name="表示の設定")).to_be_visible()
    # 実行
    page.get_by_role("dialog", name="表示の設定").get_by_role("button", name="ワークスペースの既定にする").click()
    _dialog(page).get_by_role("button", name="取り消す").click()
    # 検証
    expect(_dialog(page)).to_have_count(0)
    assert _config(root) == before


def test_failed(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """保存できなかったとき、モーダルを開いたまま理由を出し、config.yaml を書き換えない（異常系）。"""
    # 準備
    root = _open(page, write_review_preview, make_item)
    before = _config(root)
    body = {"type": "about:blank", "title": "Forbidden", "status": 403, "detail": "ワークスペースのフォルダに書き込めません（読み取り専用）。"}

    def _refuse(route: Route) -> None:
        """既定の書き換えを 403 で断る。"""
        route.fulfill(status=403, content_type="application/problem+json", body=json.dumps(body))

    page.route("**/api/config/display", _refuse)
    # 実行
    _dialog(page).get_by_role("button", name="保存する").click()
    # 検証
    expect(_dialog(page).get_by_role("alert")).to_have_text("保存できませんでした。ワークスペースのフォルダに書き込めません（読み取り専用）。")
    expect(_dialog(page)).to_be_visible()
    assert _config(root) == before


def test_busy(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """保存している間は Esc でも閉じない（正常系）。"""
    # 準備
    _open(page, write_review_preview, make_item)
    held: list[Route] = []
    page.route("**/api/config/display", lambda route: held.append(route))
    # 実行
    _dialog(page).get_by_role("button", name="保存する").click()
    expect(_dialog(page).get_by_role("button", name="保存する")).to_be_disabled()
    page.keyboard.press("Escape")
    # 検証
    expect(_dialog(page)).to_be_visible()
    held[0].abort()


def test_normal_when_pressed_again_while_saving(page: Page, write_review_preview: WriteReviewPreview, make_item: MakeItem) -> None:
    """保存を待つ間にもう一度押しても要求は 1 回で、文言を替えずに押せなくし、1 秒を超えると回るマーカーを出す（正常系）。"""
    # 準備
    root = _open(page, write_review_preview, make_item)
    held = hold_requests(page, "**/api/config/display", "PUT")
    button = _dialog(page).get_by_role("button", name="保存する")
    box = button.bounding_box()
    assert box is not None
    # 実行（再描画の前に 2 回押す）
    press_twice(button)
    # 検証
    assert_waiting(page, button, held, box["width"])
    expect(button).to_have_text("保存する")
    held.release()
    expect(_dialog(page)).to_have_count(0)
    display = _config(root)["display"]
    assert isinstance(display, dict)
    assert "tasks" not in display["visible_kinds"]
