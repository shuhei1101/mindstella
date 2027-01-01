"""部品設計『書き込みの修正の入力.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from playwright.sync_api import FloatRect, Locator, Page, ViewportSize, expect

from integration.voice_button_helpers import assert_voice_buttons
from integration.voice_wave_helpers import WAVE_SELECTOR, assert_wave_bars
from json_values import as_dict, as_float

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 最も狭い幅（Storybook の画面幅を 320px にしたときの幅と高さ）
NARROWEST_SIZE: ViewportSize = {"width": 320, "height": 700}

# 位置を比べるときに許可する誤差（ピクセル。小数の丸め）
POSITION_TOLERANCE_PX = 1

# 本文の最大の文字数
MAX_BODY_LENGTH = 10000

# 録音中に左から並べるボタンの読み上げの名前とツールチップ
RECORDING_BUTTONS = [("一時停止", "録音を一時停止"), ("挿入", "文字起こしして挿入"), ("修正", "文字起こしして修正")]

# ボタンの読み上げの名前（アイコンだけのボタンは aria-label、文字のボタンは文字）を並びの順に返却する
BUTTON_NAMES_JS = "(buttons) => buttons.map((button) => button.getAttribute('aria-label') ?? button.textContent.trim())"

# 入力欄の、見えている高さと中身の高さを返却する
FIELD_SIZES_JS = "(field) => ({ client: field.clientHeight, scroll: field.scrollHeight })"


def _form(page: Page) -> Locator:
    """修正の入力の form を返却する。"""
    return page.locator("form[data-part=edit]")


def _field(page: Page) -> Locator:
    """本文の入力欄を返却する。"""
    return page.get_by_role("textbox", name="D-2 へのコメントの本文")


def _submit(page: Page) -> Locator:
    """録音していない間の「修正」のボタンを返却する。"""
    return _form(page).locator("button[type=submit]")


def _box(locator: Locator) -> FloatRect:
    """要素の矩形を返却する。"""
    box = locator.bounding_box()
    assert box is not None
    return box


def _assert_recording(page: Page) -> None:
    """入力欄の場所に読み上げない波形を出し、「一時停止」・「挿入」・塗りの「修正」を並べ、経過の時間を状態として伝える。"""
    form = _form(page)
    assert_voice_buttons(form, RECORDING_BUTTONS)
    expect(form.locator("textarea")).to_be_hidden()
    expect(form.locator(WAVE_SELECTOR)).to_have_attribute("aria-hidden", "true")
    expect(form.get_by_role("status")).to_contain_text("0:12")


def test_editing(open_story: OpenStory) -> None:
    """書き換えている。本文の入力欄と、マイク・「キャンセル」・「修正」を並べ、Ctrl+Enter で確定できることを伝える（正常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--editing")
    # 検証
    expect(_field(page)).to_have_value("了解。T-14 は今週中に書いてほしい")
    expect(_field(page)).to_have_attribute("aria-keyshortcuts", "Control+Enter")
    assert cast("object", _form(page).locator("button").evaluate_all(BUTTON_NAMES_JS)) == ["音声で入力", "キャンセル", "修正"]
    expect(_submit(page)).to_have_attribute("title", "修正（Ctrl+Enter）")


def test_max_length(open_story: OpenStory) -> None:
    """最大長（10000 文字）の本文。入力欄の中でスクロールし、入力欄の下の「修正」の右端と間隔を変えない（正常系）。"""
    # 準備
    page = open_story("shared-revieweditform--editing")
    short_field, short_submit = _box(_field(page)), _box(_submit(page))
    # 実行
    page = open_story("shared-revieweditform--max-length")
    # 検証
    assert len(_field(page).input_value()) == MAX_BODY_LENGTH
    sizes = as_dict(cast("object", _field(page).evaluate(FIELD_SIZES_JS)))
    assert as_float(sizes["scroll"]) > as_float(sizes["client"])
    field, submit = _box(_field(page)), _box(_submit(page))
    assert abs(submit["x"] - short_submit["x"]) <= POSITION_TOLERANCE_PX
    assert abs((submit["y"] - field["y"] - field["height"]) - (short_submit["y"] - short_field["y"] - short_field["height"])) <= POSITION_TOLERANCE_PX


def test_empty_error(open_story: OpenStory) -> None:
    """空白のみで「修正」を押した。「コメントを入れてから修正してください。」を警告として出す（異常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--empty-error")
    assert_play_succeeded(page)
    # 検証
    expect(_form(page).get_by_role("alert")).to_have_text("コメントを入れてから修正してください。")


def test_saving(open_story: OpenStory) -> None:
    """応答を待っている。入力欄を読み取りのみにして 2 つのボタンを押せなくし、1 秒を超えたら「修正」の上に回るマーカーを出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--saving")
    # 検証
    expect(_field(page)).not_to_be_editable()
    expect(_form(page).get_by_role("button", name="キャンセル")).to_be_disabled()
    expect(_submit(page)).to_be_disabled()
    expect(_submit(page).locator(".mantine-Button-loader")).to_be_visible()


def test_failed(open_story: OpenStory) -> None:
    """修正できなかった。入力を残し、マーカーのアイコンと理由を警告として出す（異常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--failed")
    alert = _form(page).get_by_role("alert")
    # 検証
    expect(_field(page)).to_have_value("案 A にする")
    expect(alert).to_have_text("サーバーが止まっています。再起動してから修正してください。")
    expect(alert.locator("svg")).to_have_count(1)


def test_voice_disabled(open_story: OpenStory) -> None:
    """マイクのボタンを押せない見た目にして理由を出す。キーボードの入力と「修正」はできる（正常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--voice-disabled")
    mic = _form(page).get_by_role("button", name="音声で入力")
    # 検証
    expect(mic).to_have_attribute("aria-disabled", "true")
    expect(mic).to_have_attribute("data-tooltip", "ほかの入力欄で音声入力中のため、音声で入力できません。")
    expect(_field(page)).to_be_editable()
    expect(_submit(page)).to_be_enabled()


def test_recording(open_story: OpenStory) -> None:
    """録音中。入力欄の場所に波形を出し、「一時停止」・「挿入」・「修正」を並べ、経過の時間を出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--recording")
    # 検証
    _assert_recording(page)
    assert_wave_bars(_form(page).locator(WAVE_SELECTOR), count=10, overflows=False)


def test_recording_narrow(open_story: OpenStory) -> None:
    """最も狭い幅（320px）の録音中。波形とボタンが、行の幅に収まる（正常系）。"""
    # 準備
    page = open_story("shared-revieweditform--recording-narrow")
    # 実行
    page.set_viewport_size(NARROWEST_SIZE)
    page.wait_for_function("innerWidth === 320")
    # 検証
    _assert_recording(page)
    form, wave = _box(_form(page)), _box(_form(page).locator(WAVE_SELECTOR))
    assert wave["x"] >= form["x"] - POSITION_TOLERANCE_PX
    assert wave["x"] + wave["width"] <= form["x"] + form["width"] + POSITION_TOLERANCE_PX
    assert cast("object", page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_inserted(open_story: OpenStory) -> None:
    """文字起こしの結果を挿入した。入力欄に戻し、挿入した旨を状態として出す（正常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--inserted")
    # 検証
    expect(_field(page)).to_have_value("確認: 案 A にする")
    expect(_form(page).get_by_role("status")).to_have_text("文字起こしの結果を挿入しました。")


def test_voice_failed(open_story: OpenStory) -> None:
    """文字起こしに失敗した。入力欄の中身を残し、理由を出す（異常系）。"""
    # 準備・実行
    page = open_story("shared-revieweditform--voice-failed")
    # 検証
    expect(_field(page)).to_have_value("案 A にする")
    expect(_form(page).get_by_role("status")).to_have_text("文字起こしできませんでした。もう一度お試しください。")
