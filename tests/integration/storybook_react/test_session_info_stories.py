"""部品設計『セッションの情報.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 情報の中身のみを描く状態と、トップバーのアイコンから開く状態
CONTENT_STATES = (
    "working",
    "background",
    "idle",
    "stopped",
    "usage-loading",
    "usage-unavailable",
    "five-hour-unavailable",
    "just-started",
    "limit-unavailable",
    "work-start-unavailable",
    "empty",
    "long-text",
)
OPENED_STATES = ("opened", "opened-dark", "opened-unknown", "opened-long-text", "copy-failed", "opened-narrow")

# 情報の面とアイコンのボタンの名前
DIALOG_NAME = "セッションの情報"
BUTTON_SELECTOR = "button[data-activity]"
COPY_NAME = "tmux のコマンドをコピー"

# 表示中のツールチップ
TIP = "[data-tooltip-layer]:popover-open"

# 値を取得できない場合の文と、情報の値の数
UNAVAILABLE = "取得できません"
VALUE_COUNT = 8

# スマートフォンの画面と、低い画面
PHONE_SIZE: ViewportSize = {"width": 390, "height": 844}
LOW_SIZE: ViewportSize = {"width": 390, "height": 360}

# 画面の左右の端からの余白（ピクセル）の下限
EDGE_PX = 5


def _story(state: str) -> str:
    """状態のストーリーの ID を返却する。"""
    return f"shared-sessioninfo--{state}"


def _value(scope: Page | Locator, label: str) -> Locator:
    """見出しが label の値を返却する。"""
    return scope.locator("dt", has_text=label).locator("xpath=following-sibling::dd[1]")


def _open(open_story: OpenStory, state: str) -> Page:
    """ストーリーを開き、操作が成功するまで待つ。"""
    page = open_story(_story(state))
    assert_play_succeeded(page)
    return page


@pytest.mark.parametrize("state", [*CONTENT_STATES, "closed"])
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """操作の無い状態のストーリーを、エラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(_story(state))
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


@pytest.mark.parametrize("state", OPENED_STATES)
def test_opened_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """アイコンから開く状態のストーリーの操作が成功し、情報を出す（正常系）。"""
    # 準備・実行
    page = _open(open_story, state)
    # 検証
    expect(page.get_by_role("dialog", name=DIALOG_NAME)).to_be_visible()
    assert page_errors == []


@pytest.mark.parametrize(
    ("state", "heading", "work"),
    [
        pytest.param("working", "作業中", "12/31 14:22 開始・10 分", id="working"),
        pytest.param("background", "バックグラウンド待ち", "12/31 14:22 開始・10 分", id="background"),
        pytest.param("idle", "待機", "作業していません", id="idle"),
        pytest.param("stopped", "停止", "作業していません", id="stopped"),
        pytest.param("work-start-unavailable", "作業中", UNAVAILABLE, id="work-start-unavailable"),
    ],
)
def test_activity(open_story: OpenStory, state: str, heading: str, work: str) -> None:
    """状態の名前と、今の作業を出す（正常系）。"""
    # 準備・実行
    page = open_story(_story(state))
    # 検証
    expect(page.locator("#storybook-root p")).to_have_text(heading)
    expect(_value(page, "今の作業")).to_have_text(work)


def test_working(open_story: OpenStory) -> None:
    """7 種類の情報と、割合のバーの名前と値を出す（正常系）。"""
    # 準備・実行
    page = open_story(_story("working"))
    # 検証
    expect(_value(page, "モデル")).to_have_text("claude-haiku-5-5")
    expect(_value(page, "エフォート")).to_have_text("high")
    expect(_value(page, "アカウント")).to_have_text("account-a")
    expect(_value(page, "tmux")).to_contain_text("mindstella-tech-notes-8ad443")
    expect(_value(page, "コンテキスト")).to_have_text("上限の 42%")
    expect(page.get_by_text("使用量 420,000・上限 1,000,000")).to_be_visible()
    expect(_value(page, "5 時間の利用枠")).to_have_text("24%")
    expect(page.get_by_text("12/31 18:00 にリセット")).to_be_visible()
    expect(_value(page, "週間の利用枠")).to_have_text("27%")
    expect(page.get_by_role("progressbar", name="コンテキストの使用率")).to_have_attribute("aria-valuenow", "42")


@pytest.mark.parametrize(
    ("state", "values"),
    [
        pytest.param("stopped", {"コンテキスト": UNAVAILABLE, "モデル": UNAVAILABLE, "アカウント": "account-a", "tmux": "動作中のセッションはありません"}, id="stopped"),
        pytest.param("usage-loading", {"5 時間の利用枠": "取得中", "週間の利用枠": "取得中"}, id="usage-loading"),
        pytest.param("usage-unavailable", {"5 時間の利用枠": UNAVAILABLE, "週間の利用枠": UNAVAILABLE}, id="usage-unavailable"),
        pytest.param("five-hour-unavailable", {"5 時間の利用枠": UNAVAILABLE, "週間の利用枠": "27%"}, id="five-hour-unavailable"),
        pytest.param("just-started", {"コンテキスト": UNAVAILABLE, "モデル": UNAVAILABLE, "エフォート": UNAVAILABLE}, id="just-started"),
        pytest.param("limit-unavailable", {"コンテキスト": UNAVAILABLE}, id="limit-unavailable"),
        pytest.param("empty", {"アカウント": UNAVAILABLE, "tmux": "動作中のセッションはありません"}, id="empty"),
    ],
)
def test_absent_values(open_story: OpenStory, state: str, values: dict[str, str]) -> None:
    """値が無い理由を区別して出す（正常系）。"""
    # 準備・実行
    page = open_story(_story(state))
    # 検証
    for label, text in values.items():
        expect(_value(page, label)).to_have_text(text)


def test_limit_unavailable(open_story: OpenStory) -> None:
    """上限を取得できない間は、使用量のみを出す（正常系）。"""
    # 準備・実行
    page = open_story(_story("limit-unavailable"))
    # 検証
    expect(page.get_by_text("使用量 104,886", exact=True)).to_be_visible()


def test_usage_loading_height(open_story: OpenStory) -> None:
    """利用枠を取得する前と後で、情報の高さが変わらない（正常系）。"""
    # 準備・実行
    heights = [
        cast("object", open_story(_story(state)).locator("#storybook-root dl").last.evaluate("(e) => e.getBoundingClientRect().height"))
        for state in ("usage-loading", "working")
    ]
    # 検証
    assert heights[0] == heights[1]


def test_long_text(open_story: OpenStory) -> None:
    """長い値を折り返して全文を出し、コピーのボタンを押し出さない（正常系）。"""
    # 準備・実行
    page = open_story(_story("long-text"))
    # 検証
    inside = cast(
        "object",
        page.locator("#storybook-root dl").first.evaluate(
            "(list) => { const box = list.getBoundingClientRect();"
            " return [...list.querySelectorAll('dd, button')].every((e) => e.getBoundingClientRect().right <= box.right + 1 && e.scrollWidth <= e.clientWidth + 1); }"
        ),
    )
    assert inside is True


def test_closed(open_story: OpenStory) -> None:
    """アイコンのボタンが、状態の名前と、開閉の状態を持つ（正常系）。"""
    # 準備・実行
    page = open_story(_story("closed"))
    # 検証
    button = page.locator(BUTTON_SELECTOR)
    expect(button).to_have_attribute("aria-label", "セッションの状態: 作業中")
    expect(button).to_have_attribute("data-tooltip", "セッションの状態: 作業中")
    expect(button).to_have_attribute("aria-haspopup", "dialog")
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(page.get_by_role("dialog")).to_have_count(0)


def test_closed_when_reduced_motion(open_story: OpenStory, page: Page) -> None:
    """作業中のアイコンが回り、動きを減らす設定では回らない（正常系）。"""
    # 準備
    animation = "(e) => getComputedStyle(e).animationName"
    icon = open_story(_story("closed")).locator(f"{BUTTON_SELECTOR} svg")
    moving = cast("object", icon.evaluate(animation))
    # 実行
    page.emulate_media(reduced_motion="reduce")
    # 検証
    assert moving != "none"
    assert cast("object", icon.evaluate(animation)) == "none"


@pytest.mark.parametrize("key", ["Enter", "Space"])
def test_opened_when_keyboard(open_story: OpenStory, key: str) -> None:
    """キーボードで開くと中へフォーカスを移し、Tab でコピーへ移り、Esc でアイコンへ戻す（正常系）。"""
    # 準備
    page = open_story(_story("closed"))
    button = page.locator(BUTTON_SELECTOR)
    dialog = page.get_by_role("dialog", name=DIALOG_NAME)
    # 実行・検証
    button.press(key)
    expect(dialog).to_be_focused()
    expect(button).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Tab")
    expect(dialog.get_by_role("button", name=COPY_NAME)).to_be_focused()
    # 1 回目の Esc は、ボタンの名前のツールチップのみを閉じる
    expect(page.locator(TIP)).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator(TIP)).to_have_count(0)
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(button).to_be_focused()


def test_opened_unknown(open_story: OpenStory) -> None:
    """状態を取得できない間は、指定された値によらず、全て「取得できません」にする（異常系）。"""
    # 準備・実行
    page = _open(open_story, "opened-unknown")
    # 検証
    dialog = page.get_by_role("dialog", name=DIALOG_NAME)
    expect(dialog.get_by_text(UNAVAILABLE, exact=True)).to_have_count(VALUE_COUNT)
    expect(dialog.get_by_role("button")).to_have_count(0)


@pytest.mark.parametrize("state", ["opened-narrow", "opened-long-text"])
def test_opened_when_phone(open_story: OpenStory, state: str) -> None:
    """幅 390px でも、情報が画面の幅に収まる（正常系）。"""
    # 準備
    page = _open(open_story, state)
    # 実行
    page.set_viewport_size(PHONE_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 検証
    dialog = page.get_by_role("dialog", name=DIALOG_NAME)
    page.wait_for_function(
        "(edge) => { const r = document.querySelector('[role=dialog]').parentElement.getBoundingClientRect(); return r.left >= edge && r.right <= innerWidth - edge; }",
        arg=EDGE_PX,
    )
    expect(dialog).to_be_visible()
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth")) is True


def test_opened_when_low(open_story: OpenStory) -> None:
    """低い画面では、情報の中でスクロールして最後の値まで参照できる（正常系）。"""
    # 準備
    page = open_story(_story("closed"))
    page.set_viewport_size(LOW_SIZE)
    page.wait_for_function("innerHeight === 360")
    # 実行
    page.locator(BUTTON_SELECTOR).click()
    last = page.get_by_text("01/04 09:00 にリセット")
    last.scroll_into_view_if_needed()
    # 検証
    expect(last).to_be_in_viewport()


def test_copy_failed(open_story: OpenStory) -> None:
    """コピーできない場合は、選択した状態のコマンドを、情報の幅の中に出す（異常系）。"""
    # 準備・実行
    page = _open(open_story, "copy-failed")
    # 検証
    dialog = page.get_by_role("dialog", name=DIALOG_NAME)
    expect(dialog.get_by_role("alert")).to_have_text(
        "コマンドをコピーできませんでした。下のコマンドを選んでコピーしてください。"
    )
    field = dialog.get_by_role("textbox", name=COPY_NAME)
    expect(field).to_have_value("tmux attach-session -t '=mindstella-tech-notes-8ad443'")
    outer, inner = dialog.bounding_box(), field.bounding_box()
    assert outer is not None
    assert inner is not None
    assert outer["x"] <= inner["x"]
    assert inner["x"] + inner["width"] <= outer["x"] + outer["width"]
