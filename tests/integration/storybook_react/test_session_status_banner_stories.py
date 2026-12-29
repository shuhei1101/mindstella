"""部品設計『MindStellaのセッションの状態のバー.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

import pytest
from playwright.sync_api import Locator, Page, ViewportSize, expect

from .story_settle_helpers import STORY_TIMEOUT_MS

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 部品設計の状態（何も描かない Running と WaitingEmpty は test_hidden で確認する）
STATES = (
    "shared-sessionstatusbanner--restarting",
    "shared-sessionstatusbanner--restarting-with-waiting",
    "shared-sessionstatusbanner--failed",
    "shared-sessionstatusbanner--retrying",
    "shared-sessionstatusbanner--launch-record-missing",
    "shared-sessionstatusbanner--long-text",
    "shared-sessionstatusbanner--empty",
    "shared-sessionstatusbanner--narrow",
    "shared-sessionstatusbanner--narrow-expanded",
    "shared-sessionstatusbanner--closed",
    "shared-sessionstatusbanner--reopening",
    "shared-sessionstatusbanner--reopen-failed",
    "shared-sessionstatusbanner--closed-narrow",
    "shared-sessionstatusbanner--reopen-failed-narrow",
    "shared-sessionstatusbanner--waiting",
    "shared-sessionstatusbanner--waiting-expanded",
    "shared-sessionstatusbanner--waiting-cron-only",
    "shared-sessionstatusbanner--waiting-long-text",
    "shared-sessionstatusbanner--waiting-many",
    "shared-sessionstatusbanner--waiting-over-limit",
    "shared-sessionstatusbanner--unknown",
    "shared-sessionstatusbanner--waiting-narrow",
    "shared-sessionstatusbanner--unknown-narrow",
)

# 幅 390px の画面の大きさ
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 再起動に失敗した見出し
FAILED_TITLE = "MindStella のセッションを再起動できませんでした"

# ワークスペースのクローズの見出しと本文
CLOSED_TITLE = "クローズしています"
CLOSED_TEXT = "送信したコメントはスレッドに残ります。開き直した後にコメントを送信すると、MindStella のセッションが起動して取り込みます。"

# 待っている作業の一覧の高さの上限（px）と、一覧を開閉するボタンの名前
LIST_HEIGHT = 288
SHOW_WAITING = "待っている作業を表示"
HIDE_WAITING = "待っている作業を折りたたむ"

# 状態を確認できない見出しと本文
UNKNOWN_TITLE = "セッションの状態を確認できません"
UNKNOWN_TEXT = "応答が止まった理由の記録がありません。新しいコメントを送信すると、取り込んでいないコメントと合わせて処理を依頼します。"

# 開き直しに失敗した見出しと補足
REOPEN_FAILED_TITLE = "開き直せませんでした"
REOPEN_FAILED_NOTE = "ワークスペースはクローズしたままです。"


@pytest.mark.parametrize("state", STATES)
def test_state_renders(open_story: OpenStory, page_errors: list[str], state: str) -> None:
    """全ての状態のストーリーをエラーなく描く（正常系）。"""
    # 準備・実行
    page = open_story(state)
    # 検証
    assert "sb-show-errordisplay" not in (page.get_attribute("body", "class") or "")
    assert page_errors == []


def test_restarting(open_story: OpenStory) -> None:
    """再起動の途中。role="status" で見出しと準備ができてから入力する旨を出す（正常系）。"""
    # 準備・実行
    status = open_story("shared-sessionstatusbanner--restarting").get_by_role("status")
    # 検証
    expect(status).to_contain_text("MindStella のセッションを再起動しています")
    expect(status).to_contain_text("送信したコメントは、準備ができてから入力します。")


def test_restarting_with_waiting(open_story: OpenStory) -> None:
    """再起動の途中にコメントを 2 件送信した。入力を待っている件数を出す（正常系）。"""
    # 準備・実行
    status = open_story("shared-sessionstatusbanner--restarting-with-waiting").get_by_role("status")
    # 検証
    expect(status).to_contain_text("送信したコメント 2 件は、準備ができてから入力します。")


def test_failed(open_story: OpenStory) -> None:
    """再起動に失敗した。role="alert" で理由と押せる「再起動」を出す（正常系）。"""
    # 準備・実行
    alert = open_story("shared-sessionstatusbanner--failed").get_by_role("alert")
    # 検証
    expect(alert).to_contain_text(FAILED_TITLE)
    expect(alert).to_contain_text("空いたアカウントがありません")
    expect(alert.get_by_role("button", name="再起動")).to_be_enabled()


def test_retrying(open_story: OpenStory) -> None:
    """「再起動」を押してから戻るまで。ボタンを押せなくし「再起動中」にする（正常系）。"""
    # 準備・実行
    alert = open_story("shared-sessionstatusbanner--retrying").get_by_role("alert")
    # 検証
    expect(alert.get_by_role("button", name="再起動中")).to_be_disabled()


def test_launch_record_missing(open_story: OpenStory) -> None:
    """記録が無い警告。role="alert" で見出しと閉じるボタンを出す（正常系）。"""
    # 準備・実行
    alert = open_story("shared-sessionstatusbanner--launch-record-missing").get_by_role("alert")
    # 検証
    expect(alert).to_contain_text("追加の MCP とプラグインの記録がありません")
    expect(alert.get_by_role("button", name="警告を閉じる")).to_be_visible()


@pytest.mark.parametrize("story", ["running", "waiting-empty"])
def test_hidden(page: Page, page_errors: list[str], storybook_react_url: str, story: str) -> None:
    """起動中と、待っている作業が 0 件。何も出さない（正常系）。"""
    # 準備・実行（ストーリーの根に中身が入らないので、描き終えるのを待ってから確認する）
    page.goto(f"{storybook_react_url}/iframe.html?id=shared-sessionstatusbanner--{story}&viewMode=story", timeout=STORY_TIMEOUT_MS)
    page.wait_for_load_state("networkidle")
    # 検証
    assert page_errors == []
    expect(page.locator("#storybook-root > :not(style)")).to_have_count(0)
    expect(page.get_by_role("status")).to_have_count(0)
    expect(page.get_by_role("alert")).to_have_count(0)


def test_long_text(open_story: OpenStory) -> None:
    """長い理由を折り返し、「再起動」のボタンを押し出さない（正常系）。"""
    # 準備・実行
    page = open_story("shared-sessionstatusbanner--long-text")
    alert = page.get_by_role("alert")
    button = alert.get_by_role("button", name="再起動").bounding_box()
    box = alert.bounding_box()
    # 検証
    assert button is not None
    assert box is not None
    assert button["x"] + button["width"] <= box["x"] + box["width"]
    assert alert.evaluate("e => e.scrollWidth <= e.clientWidth") is True


def test_empty(open_story: OpenStory) -> None:
    """理由が空。見出しと「再起動」のボタンだけを出す（正常系）。"""
    # 準備・実行
    alert = open_story("shared-sessionstatusbanner--empty").get_by_role("alert")
    # 検証
    expect(alert).to_contain_text(FAILED_TITLE)
    expect(alert.get_by_role("button", name="再起動")).to_be_visible()


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。見出しと本文を 1 行に折りたたみ、横にスクロールさせず、開閉のボタンと「再起動」のボタンを右に残す（正常系）。"""
    # 準備・実行
    page = open_story("shared-sessionstatusbanner--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    alert = page.get_by_role("alert")
    # 検証
    assert alert.evaluate("e => e.scrollWidth <= e.clientWidth") is True
    expect(alert.get_by_role("button", name="再起動")).to_be_in_viewport()
    assert alert.locator("[data-part=band-text]").evaluate("e => getComputedStyle(e).webkitLineClamp === '1' && e.scrollHeight > e.clientHeight")
    expect(alert.get_by_role("button", name="通知の全文を表示")).to_be_in_viewport()


def test_narrow_expanded(open_story: OpenStory, page: Page) -> None:
    """幅 390px で本文の全文を開いた。見出しと本文を折り返し、開閉のボタンで 1 行に戻す（正常系）。"""
    # 準備（ストーリーの操作が開閉のボタンを押せるように、開く前に幅を 390px にする）
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-sessionstatusbanner--narrow-expanded")
    alert = page.get_by_role("alert")
    text = alert.locator("[data-part=band-text]")
    collapse = alert.get_by_role("button", name="通知を折りたたむ")
    expect(collapse).to_have_attribute("aria-expanded", "true")
    # 検証
    assert text.evaluate("e => e.scrollHeight <= e.clientHeight")
    expect(text).to_contain_text("空いたアカウントがありません")
    assert alert.evaluate("e => e.scrollWidth <= e.clientWidth") is True
    # 実行
    collapse.click()
    # 検証
    expect(alert.get_by_role("button", name="通知の全文を表示")).to_have_attribute("aria-expanded", "false")
    assert text.evaluate("e => getComputedStyle(e).webkitLineClamp === '1'")


def test_closed(open_story: OpenStory) -> None:
    """ワークスペースがクローズしている。role="status" で見出し・本文と押せる「開き直す」を出す（正常系）。"""
    # 準備・実行
    status = open_story("shared-sessionstatusbanner--closed").get_by_role("status")
    # 検証
    expect(status).to_contain_text(CLOSED_TITLE)
    expect(status).to_contain_text(CLOSED_TEXT)
    expect(status.get_by_role("button", name="開き直す")).to_be_enabled()


def test_reopening(open_story: OpenStory) -> None:
    """「開き直す」を押した後。ボタンを押せなくし「開き直し中」にする（正常系）。"""
    # 準備・実行
    status = open_story("shared-sessionstatusbanner--reopening").get_by_role("status")
    # 検証
    expect(status.get_by_role("button", name="開き直し中")).to_be_disabled()


def test_reopen_failed(open_story: OpenStory) -> None:
    """開き直しに失敗した。role="alert" で見出し・理由・クローズしたままの補足と「開き直す」を出す（正常系）。"""
    # 準備・実行
    alert = open_story("shared-sessionstatusbanner--reopen-failed").get_by_role("alert")
    # 検証
    expect(alert).to_contain_text(REOPEN_FAILED_TITLE)
    expect(alert).to_contain_text(REOPEN_FAILED_NOTE)
    expect(alert.get_by_role("button", name="開き直す")).to_be_enabled()


@pytest.mark.parametrize(
    ("story", "role"),
    [
        ("shared-sessionstatusbanner--closed-narrow", "status"),
        ("shared-sessionstatusbanner--reopen-failed-narrow", "alert"),
    ],
)
def test_closed_narrow(
    open_story: OpenStory, story: str, role: Literal["status", "alert"]
) -> None:
    """幅 390px でクローズしている・開き直しに失敗した。本文を 1 行に折りたたみ、横にスクロールさせず「開き直す」を押し出さない（正常系）。"""
    # 準備・実行
    page = open_story(story)
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    bar = page.get_by_role(role)
    # 検証
    assert bar.evaluate("e => e.scrollWidth <= e.clientWidth") is True
    expect(bar.get_by_role("button", name="開き直す")).to_be_in_viewport()
    assert bar.locator("[data-part=band-text]").evaluate(
        "e => getComputedStyle(e).webkitLineClamp === '1'"
    )


def _waiting_list(page: Page) -> Locator:
    """開いた待っている作業の一覧を返却する。"""
    opened = page.get_by_role("region", name="待っている作業")
    expect(opened).to_be_visible()
    return opened


def test_waiting(open_story: OpenStory) -> None:
    """バックグラウンド待ち。件数の見出しを出し、一覧は閉じて始め、ボタンで開閉する（正常系）。"""
    # 準備
    page = open_story("shared-sessionstatusbanner--waiting")
    items = page.get_by_role("region", name="待っている作業")
    # 検証
    expect(page.get_by_role("status")).to_have_text("バックグラウンド待ち 3 件")
    expect(items).to_be_hidden()
    expect(page.get_by_role("button", name=SHOW_WAITING)).to_have_attribute("aria-expanded", "false")
    # 実行
    page.get_by_role("button", name=SHOW_WAITING).click()
    # 検証
    expect(items).to_be_visible()
    expect(page.get_by_role("button", name=HIDE_WAITING)).to_have_attribute("aria-expanded", "true")
    # 実行
    page.get_by_role("button", name=HIDE_WAITING).click()
    # 検証
    expect(items).to_be_hidden()


def test_waiting_expanded(open_story: OpenStory) -> None:
    """一覧を開いた。バックグラウンドタスクは名前と開始時刻、予約は名前と次の実行予定を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-sessionstatusbanner--waiting-expanded")
    rows = _waiting_list(page).get_by_role("listitem")
    # 検証
    expect(rows).to_have_text(
        [
            "設計書の影響範囲を調べる12/29 20:14 開始",
            "uv run pytest tests/integration -v12/29 20:20 開始",
            "CI の結果を確認する12/29 20:45 実行予定",
        ]
    )


def test_waiting_cron_only(open_story: OpenStory) -> None:
    """次の実行予定が無い予約のみ。時刻の代わりに周期の指定を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-sessionstatusbanner--waiting-cron-only")
    # 検証
    expect(_waiting_list(page).get_by_role("listitem")).to_have_text(["CI の結果を確認する予約 */15 * * * *"])


def test_waiting_long_text(open_story: OpenStory) -> None:
    """名前が 1000 文字。折り返して全文を出し、横にはみ出さず、一覧の中で縦にスクロールする（正常系）。"""
    # 準備・実行
    items = _waiting_list(open_story("shared-sessionstatusbanner--waiting-long-text"))
    # 検証
    assert items.evaluate("e => e.scrollWidth <= e.clientWidth") is True
    assert items.evaluate("e => e.scrollHeight > e.clientHeight") is True
    assert len(items.locator("li").first.locator("span").first.inner_text()) == 1000
    assert items.locator("li").first.evaluate("e => e.lastElementChild.getBoundingClientRect().right <= e.getBoundingClientRect().right + 1") is True


@pytest.mark.parametrize(
    ("story", "count"), [pytest.param("waiting-many", 500, id="many"), pytest.param("waiting-over-limit", 501, id="over-limit")]
)
def test_waiting_many(open_story: OpenStory, story: str, count: int) -> None:
    """500 件と 501 件。全件を出し、一覧の高さを一定に保って中でスクロールし、キーボードでも動かせる（正常系）。"""
    # 準備
    page = open_story(f"shared-sessionstatusbanner--{story}")
    items = _waiting_list(page)
    # 検証
    expect(page.get_by_role("status")).to_have_text(f"バックグラウンド待ち {count} 件")
    expect(items.locator("li")).to_have_count(count)
    box = items.bounding_box()
    assert box is not None
    assert box["height"] == pytest.approx(LIST_HEIGHT, abs=1)
    # 実行
    items.focus()
    page.keyboard.press("End")
    # 検証
    expect(items.locator("li").last).to_be_in_viewport()


def test_unknown(open_story: OpenStory) -> None:
    """応答が止まった理由を特定できない。role="status" で見出しと本文を出す（正常系）。"""
    # 準備・実行
    status = open_story("shared-sessionstatusbanner--unknown").get_by_role("status")
    # 検証
    expect(status).to_contain_text(UNKNOWN_TITLE)
    expect(status).to_contain_text(UNKNOWN_TEXT)


def test_waiting_narrow(open_story: OpenStory, page: Page) -> None:
    """幅 390px で一覧を開いた。時刻を名前の下に出し、開閉のボタンを右に残す（正常系）。"""
    # 準備・実行
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-sessionstatusbanner--waiting-narrow")
    row = _waiting_list(page).locator("li").first
    name = row.locator("span").first.bounding_box()
    at = row.locator("span").last.bounding_box()
    # 検証
    assert name is not None
    assert at is not None
    assert at["y"] >= name["y"] + name["height"] - 1
    expect(page.get_by_role("button", name=HIDE_WAITING)).to_be_in_viewport(ratio=1)
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth") is True


def test_unknown_narrow(open_story: OpenStory, page: Page) -> None:
    """幅 390px で状態を確認できない。1 行に折りたたみ、開閉のボタンを右に残す（正常系）。"""
    # 準備・実行
    page.set_viewport_size(NARROW_SIZE)
    open_story("shared-sessionstatusbanner--unknown-narrow")
    status = page.get_by_role("status")
    # 検証
    assert status.evaluate("e => e.scrollWidth <= e.clientWidth") is True
    assert status.locator("[data-part=band-text]").evaluate("e => getComputedStyle(e).webkitLineClamp === '1'")
    expect(status.get_by_role("button", name="通知の全文を表示")).to_be_in_viewport(ratio=1)
