"""部品設計『返信の入力.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import cast

from playwright.sync_api import Page, ViewportSize, expect

from integration.voice_button_helpers import assert_buttons_blocked, assert_field_height, assert_voice_buttons, voice_buttons
from integration.voice_wave_helpers import WAVE_SELECTOR, assert_wave_bars
from json_values import as_dict, as_float

from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE: ViewportSize = {"width": 390, "height": 844}

# 入力欄の始めの高さの行数
MIN_ROWS = 1

# 入力欄の最大の高さの行数（これを超えたら入力欄の中をスクロールする）
MAX_ROWS = 8

# 入力欄の上下の余白と枠の合計（ピクセル）
TEXTAREA_PADDING_PX = 18

# 入力欄の高さと、行の高さ・中身の高さを読み込む
TEXTAREA_SIZES_SCRIPT = """e => ({
  height: e.clientHeight,
  lineHeight: parseFloat(getComputedStyle(e).lineHeight),
  scrollHeight: e.scrollHeight,
})"""

SEND = "button[data-focus='reply-send']"
MESSAGE = "form [role=status]"

# 回るマーカーを重ねるまで（1 秒）を待つ上限のミリ秒
SAVING_NOTICE_TIMEOUT_MS = 3_000


# 入力欄と「レビューに追加」の位置（同じ行で、ボタンは入力欄の右・下端を合わせる）を読み込む
LINE_GEOMETRY_SCRIPT = """() => {
  const field = document.querySelector('textarea').getBoundingClientRect();
  const button = document.querySelector('button[aria-label="レビューに追加"]').getBoundingClientRect();
  return { fieldRight: field.right, fieldBottom: field.bottom, buttonLeft: button.left, buttonBottom: button.bottom };
}"""

# 位置を比べるときに許可する誤差（ピクセル。小数の丸め）
POSITION_TOLERANCE_PX = 1


def assert_submit_beside_field(page: Page) -> None:
    """「レビューに追加」が文字を持たず、入力欄の右の同じ行で下端を合わせて配置されている。"""
    button = page.get_by_role("button", name="レビューに追加")
    assert button.inner_text().strip() == ""
    assert button.get_attribute("data-tooltip") == "レビューに追加（Ctrl+Enter）"
    geometry = as_dict(cast(object, page.evaluate(LINE_GEOMETRY_SCRIPT)))
    assert as_float(geometry["buttonLeft"]) >= as_float(geometry["fieldRight"]) - POSITION_TOLERANCE_PX
    assert abs(as_float(geometry["buttonBottom"]) - as_float(geometry["fieldBottom"])) <= POSITION_TOLERANCE_PX

def test_empty(open_story: OpenStory) -> None:
    """入力欄が空。ラベル「返信」を常に見せ、「レビューに追加」を押せなくする（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--empty")
    # 検証
    assert page.inner_text("form > label") == "返信"
    assert page.get_attribute("form > label", "for") == page.get_attribute("textarea", "id")
    assert page.input_value("textarea") == ""
    assert page.get_attribute("textarea", "rows") == "1"
    # 空の入力欄は 1 行分の高さ
    sizes = as_dict(cast(object, page.eval_on_selector("textarea", TEXTAREA_SIZES_SCRIPT)))
    assert as_float(sizes["lineHeight"]) * MIN_ROWS <= as_float(sizes["height"])
    assert as_float(sizes["height"]) <= as_float(sizes["lineHeight"]) * MIN_ROWS + TEXTAREA_PADDING_PX
    assert page.get_attribute("textarea", "aria-keyshortcuts") == "Control+Enter"
    assert page.get_attribute("textarea", "aria-describedby") == page.get_attribute(MESSAGE, "id")
    assert page.get_attribute(MESSAGE, "role") == "status"
    assert page.inner_text(MESSAGE) == ""
    assert page.get_attribute(SEND, "data-tooltip") == "レビューに追加（Ctrl+Enter）"
    assert page.get_attribute(SEND, "aria-label") == "レビューに追加"
    assert page.inner_text(SEND).strip() == ""
    # 押せないがフォーカスは受ける（溜めた後に「レビューに追加」へフォーカスを移せる）
    assert page.get_attribute(SEND, "aria-disabled") == "true"
    assert page.get_attribute(SEND, "disabled") is None
    assert_submit_beside_field(page)
    # マイクと「レビューに追加」は 1 行の入力欄と同じ高さ
    form = page.locator("form")
    assert_field_height(form, form.locator("button[aria-label='音声で入力'], button[aria-label='レビューに追加']"))


def test_typing(open_story: OpenStory) -> None:
    """入力中。入力欄にマーカーの色の輪を出し、「レビューに追加」を押せる（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--typing")
    # 検証
    assert page.input_value("textarea") == "起票してよい。題は「バージョンの範囲から当てる手順を返すコマンド」に縮めてほしい"
    assert page.is_enabled(SEND)
    page.focus("textarea")
    assert cast(object, page.eval_on_selector("textarea", "e => getComputedStyle(e).outlineStyle")) == "solid"


def test_saving(open_story: OpenStory) -> None:
    """溜めている。入力欄を読み取りだけにし、「レビューに追加」を押せなくする。1 秒を超えたらボタンに回るマーカーを重ね、結果の行に「レビューに追加しています」だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--saving")
    # 検証
    assert page.get_attribute("textarea", "readonly") is not None
    assert page.is_disabled(SEND)
    assert page.inner_text(MESSAGE) == "レビューに追加しています"
    page.wait_for_selector(f"{SEND} .mantine-Button-loader", timeout=SAVING_NOTICE_TIMEOUT_MS)
    assert page.locator(f"{MESSAGE} .mantine-Loader-root").count() == 0


def test_saved(open_story: OpenStory) -> None:
    """溜めた。入力欄を空にし、「レビューに追加しました（レビュー中 3 件）。」を出す。入力を始めたら削除する（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--saved")
    # 検証
    assert page.input_value("textarea") == ""
    assert page.inner_text(MESSAGE) == "レビューに追加しました（レビュー中 3 件）。"
    assert page.locator(f"{MESSAGE} svg").count() == 1


def test_failed_unreachable(open_story: OpenStory) -> None:
    """サーバーに届かなかった。本文を残し、マーカーのアイコンと再起動の案内を出す（異常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--failed-unreachable")
    # 検証
    assert page.input_value("textarea") == "起票してよい"
    assert (
        page.inner_text(MESSAGE)
        == "レビューに追加できませんでした。サーバーが止まっています。再起動してから追加してください。"
    )
    assert page.locator(f"{MESSAGE} svg").count() == 1


def test_failed_detail(open_story: OpenStory) -> None:
    """サーバーが溜めなかった理由を返却した。本文を残し、理由を続けて出す（異常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--failed-detail")
    # 検証
    assert page.input_value("textarea") == "version は文字列で持つ？"
    assert page.inner_text(MESSAGE) == "レビューに追加できませんでした。スレッド TH-5 はクローズです"


def test_long(open_story: OpenStory) -> None:
    """長文。入力欄は 8 行まで広がり、それより長いと中でスクロールする。「レビューに追加」は入力欄の下端に合わせる（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--long")
    # 検証
    sizes = as_dict(cast(object, page.eval_on_selector("textarea", TEXTAREA_SIZES_SCRIPT)))
    assert as_float(sizes["lineHeight"]) * MAX_ROWS <= as_float(sizes["height"])
    assert as_float(sizes["height"]) <= as_float(sizes["lineHeight"]) * MAX_ROWS + TEXTAREA_PADDING_PX
    assert as_float(sizes["scrollHeight"]) > as_float(sizes["height"])
    assert_submit_beside_field(page)


def test_narrow(open_story: OpenStory) -> None:
    """幅 390px。部品の幅によらず入力欄と「レビューに追加」を 1 行に並べ、結果は入力欄の下に幅いっぱいで出す（正常系）。"""
    # 準備
    page = open_story("comments-replyform--narrow")
    page.set_viewport_size(NARROW_SIZE)
    page.wait_for_function("innerWidth === 390")
    # 実行・検証
    form = page.locator("form[data-part=reply]").bounding_box()
    button = page.locator(SEND).bounding_box()
    message = page.locator(MESSAGE).bounding_box()
    assert form is not None
    assert button is not None
    assert message is not None
    assert form["width"] <= 390
    assert_submit_beside_field(page)
    assert button["x"] + button["width"] >= form["x"] + form["width"] - 16 - 1
    assert message["y"] >= button["y"] + button["height"] - 1
    assert message["width"] >= form["width"] - 2 * 16 - 2
    assert cast(object, page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


# 音声入力の結果の行（録音中・文字起こし中・送信・挿入・失敗）を読み込む場所
VOICE_MESSAGE = "form [role=status]"

# 最も狭い幅（Storybook の画面幅を 320px にしたときの幅と高さ）
NARROWEST_WIDTH = 320
NARROWEST_HEIGHT = 640

# 録音中に左から並べるボタンの読み上げの名前とツールチップ
RECORDING_BUTTONS = [("一時停止", "録音を一時停止"), ("挿入", "文字起こしして挿入"), ("送信", "文字起こしして送信")]

# 一時停止中に左から並べるボタンの読み上げの名前とツールチップ
PAUSED_BUTTONS = [
    ("録音を取り消す", "録音を取り消す"),
    ("再開", "録音を再開"),
    ("挿入", "文字起こしして挿入"),
    ("送信", "文字起こしして送信"),
]

# 残っている録音があるときに左から並べるボタンの読み上げの名前とツールチップ
RESTORED_BUTTONS = [("残っている録音を破棄", "残っている録音を破棄"), ("挿入", "文字起こしして挿入"), ("送信", "文字起こしして送信")]


def assert_recording_buttons(page: Page) -> None:
    """マイクと「レビューに追加」の位置に、左から「一時停止」・「挿入」・塗りの「送信」を波形と同じ高さで並べ、入力欄を隠して読み上げない波形を出す。"""
    form = page.locator("form")
    assert_voice_buttons(form, RECORDING_BUTTONS)
    expect(page.locator("textarea")).to_be_hidden()
    wave = page.locator(WAVE_SELECTOR)
    expect(wave).to_have_attribute("aria-hidden", "true")
    wave_box, first_box = wave.bounding_box(), voice_buttons(form).first.bounding_box()
    assert wave_box is not None
    assert first_box is not None
    assert first_box["x"] >= wave_box["x"] + wave_box["width"] - POSITION_TOLERANCE_PX
    assert abs(first_box["y"] - wave_box["y"]) <= POSITION_TOLERANCE_PX


def assert_mic_blocked(page: Page, reason: str) -> None:
    """マイクのボタンを押せない見た目にし、フォーカスは受けたまま理由をツールチップと読み上げの説明に出す。"""
    mic = page.get_by_role("button", name="音声で入力")
    assert mic.get_attribute("aria-disabled") == "true"
    assert mic.get_attribute("disabled") is None
    assert mic.get_attribute("data-tooltip") == reason
    assert page.text_content(f"#{mic.get_attribute('aria-describedby')}") == reason
    mic.focus()
    assert cast(object, page.evaluate("document.activeElement.getAttribute('aria-label')")) == "音声で入力"
    assert page.get_by_role("button", name="レビューに追加").is_visible()


def assert_mic_ready(page: Page) -> None:
    """元のボタン（マイクと「レビューに追加」）に戻っている（「レビューに追加」は入力欄が空なら押せない）。"""
    mic = page.get_by_role("button", name="音声で入力")
    assert mic.get_attribute("aria-disabled") is None
    assert mic.get_attribute("data-tooltip") == "音声で入力"
    assert page.get_by_role("button", name="レビューに追加").is_visible()


def test_recording(open_story: OpenStory) -> None:
    """録音中。マイクと「レビューに追加」の位置に左から「一時停止」・「挿入」・塗りの「送信」を並べ、結果の行に失敗の色の丸と経過の時間だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--recording")
    # 検証
    assert_recording_buttons(page)
    assert_wave_bars(page.locator(WAVE_SELECTOR), count=10, overflows=False)
    assert "0:12" in page.inner_text(VOICE_MESSAGE)
    assert "録音中" in (page.text_content(VOICE_MESSAGE) or "")
    assert page.input_value("textarea") == ""


def test_transcribing(open_story: OpenStory) -> None:
    """「送信」を押した後の文字起こし中。3 つのボタンを押せなくし、「送信」の位置と結果の行に回るマーカーだけを出す。入力欄は読み取りだけ（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--transcribing")
    # 検証
    assert_buttons_blocked(
        page.locator("form"),
        [("一時停止", "録音を一時停止"), ("挿入", "文字起こしして挿入"), ("文字起こし中", "文字起こし中")],
        pressed=2,
    )
    assert page.input_value("textarea") == "確認: "


def test_sent(open_story: OpenStory) -> None:
    """送信した。入力欄を空にし、元のボタンに戻して「送信し、Claude Code へ入力しました。」（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--sent")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "送信し、Claude Code へ入力しました。"
    assert page.input_value("textarea") == ""
    assert_mic_ready(page)


def test_sent_not_entered(open_story: OpenStory) -> None:
    """送信したが Claude Code へ入力しなかった。「送信しました。Claude Code へは入力していません。」（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--sent-not-entered")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "送信しました。Claude Code へは入力していません。"



def test_inserted(open_story: OpenStory) -> None:
    """「挿入」で終え、入力欄へ挿入した。「文字起こしの結果を挿入しました。」で、入力欄に戻している（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--inserted")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "文字起こしの結果を挿入しました。"
    assert page.input_value("textarea") == "案 A にする"
    assert page.get_by_role("textbox").is_visible()
    assert_mic_ready(page)


def test_voice_disabled(open_story: OpenStory) -> None:
    """文字起こしのサービスが起動していない。マイクのボタンを押せない見た目にし、理由のツールチップを出す。「レビューに追加」は押せるまま（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--voice-disabled")
    # 検証
    assert_mic_blocked(page, "文字起こしのサービスが起動していないため、音声で入力できません。")


def test_voice_failed(open_story: OpenStory) -> None:
    """文字起こしに失敗した。入力欄の中身を残し、元のボタンに戻して理由を結果の行に出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--voice-failed")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "文字起こしできませんでした。もう一度お試しください。"
    assert page.input_value("textarea") == "案 B も見たい"
    assert_mic_ready(page)


def test_recording_narrow(open_story: OpenStory) -> None:
    """最も狭い幅（320px）の録音中。「一時停止」・「挿入」・「送信」は同じ高さで、入力欄の右に並んだまま収まり、枠を超える 80 本の棒は同じ幅と間隔のまま並ぶ（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--recording-narrow")
    page.set_viewport_size({"width": NARROWEST_WIDTH, "height": NARROWEST_HEIGHT})
    page.wait_for_function(f"innerWidth === {NARROWEST_WIDTH}")
    # 検証
    assert_recording_buttons(page)
    # 80 本の棒は波形のブロックを超え、古い棒を左で切っても、棒を縮めない
    assert_wave_bars(page.locator(WAVE_SELECTOR), count=None, overflows=True)
    form = page.locator("form").bounding_box()
    assert form is not None
    assert form["width"] <= NARROWEST_WIDTH
    assert cast(object, page.evaluate("document.documentElement.scrollWidth <= innerWidth"))


def test_voice_busy(open_story: OpenStory) -> None:
    """ほかの入力欄で音声入力中。マイクのボタンを押せない見た目にして理由を出し、入力欄は書き換えられるまま（正常系）。"""
    # 準備
    page = open_story("comments-replyform--voice-busy")
    # 実行・検証
    assert_mic_blocked(page, "ほかの入力欄で音声入力中のため、音声で入力できません。")
    assert page.input_value("textarea") == "D-2 も確認"
    assert page.locator("textarea").is_editable()


def test_paused(open_story: OpenStory) -> None:
    """一時停止中。コメントの入力と同じく「録音を取り消す」・「再開」・「挿入」・「送信」を並べ、止まった経過の時間と読み上げの「一時停止中」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--paused")
    # 検証
    assert_voice_buttons(page.locator("form"), PAUSED_BUTTONS)
    assert page.locator("textarea").is_hidden()
    assert page.locator(WAVE_SELECTOR).get_attribute("data-paused") == "true"
    assert "0:12" in page.inner_text(VOICE_MESSAGE)
    assert "一時停止中" in (page.text_content(VOICE_MESSAGE) or "")


def test_restored(open_story: OpenStory) -> None:
    """読み込み直した後に、返信の入力の残っている録音がある。左から「残っている録音を破棄」・「挿入」・「送信」を並べ、結果の行に録音の長さの案内を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--restored")
    # 検証
    assert_voice_buttons(page.locator("form"), RESTORED_BUTTONS)
    expect(page.locator(VOICE_MESSAGE)).to_have_text("残っている録音（0:42）があります。文字起こしするか破棄してください。")


def test_restored_failed(open_story: OpenStory) -> None:
    """残っている録音の文字起こしに失敗した。録音とボタンを残し、結果の行に録音の長さの案内の代わりに理由を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--restored-failed")
    # 検証
    assert_voice_buttons(page.locator("form"), RESTORED_BUTTONS)
    expect(page.locator(VOICE_MESSAGE)).to_have_text("文字起こしできませんでした。もう一度お試しください。")
