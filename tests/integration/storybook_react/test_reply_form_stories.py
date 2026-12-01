"""部品設計『返信の入力.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from playwright.sync_api import Page
from .storybook_react_fixture_types import OpenStory

# 狭い幅（Storybook の画面幅を 390px にしたときの幅と高さ）
NARROW_SIZE = {"width": 390, "height": 844}

# 入力欄の始めの高さの行数
MIN_ROWS = 1

# 入力欄の最大の高さの行数（これを超えたら入力欄の中を送信する）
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
    assert button.get_attribute("title") == "レビューに追加（Ctrl+Enter）"
    geometry = page.evaluate(LINE_GEOMETRY_SCRIPT)
    assert geometry["buttonLeft"] >= geometry["fieldRight"] - POSITION_TOLERANCE_PX
    assert abs(geometry["buttonBottom"] - geometry["fieldBottom"]) <= POSITION_TOLERANCE_PX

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
    sizes = page.eval_on_selector("textarea", TEXTAREA_SIZES_SCRIPT)
    assert sizes["lineHeight"] * MIN_ROWS <= sizes["height"]
    assert sizes["height"] <= sizes["lineHeight"] * MIN_ROWS + TEXTAREA_PADDING_PX
    assert page.get_attribute("textarea", "aria-keyshortcuts") == "Control+Enter"
    assert page.get_attribute("textarea", "aria-describedby") == page.get_attribute(MESSAGE, "id")
    assert page.get_attribute(MESSAGE, "role") == "status"
    assert page.inner_text(MESSAGE) == ""
    assert page.get_attribute(SEND, "title") == "レビューに追加（Ctrl+Enter）"
    assert page.get_attribute(SEND, "aria-label") == "レビューに追加"
    assert page.inner_text(SEND).strip() == ""
    # 押せないがフォーカスは受ける（溜めた後に「レビューに追加」へフォーカスを移せる）
    assert page.get_attribute(SEND, "aria-disabled") == "true"
    assert page.get_attribute(SEND, "disabled") is None
    assert_submit_beside_field(page)


def test_typing(open_story: OpenStory) -> None:
    """入力中。入力欄にマーカーの色の輪を出し、「レビューに追加」を押せる（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--typing")
    # 検証
    assert page.input_value("textarea") == "起票してよい。題は「バージョンの範囲から当てる手順を返すコマンド」に縮めてほしい"
    assert page.is_enabled(SEND)
    page.focus("textarea")
    assert page.eval_on_selector("textarea", "e => getComputedStyle(e).outlineStyle") == "solid"


def test_saving(open_story: OpenStory) -> None:
    """溜めている。入力欄を読み取りだけにし、「レビューに追加」を押せなくする。1 秒を超えたらボタンに回るマーカーを重ね、結果の行に「レビューに追加しています」だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--saving")
    # 検証
    assert page.get_attribute("textarea", "readonly") is not None
    assert page.is_disabled(SEND)
    assert page.inner_text(MESSAGE) == "レビューに追加しています"
    page.wait_for_selector(f"{SEND} [data-part=pending-spinner]", timeout=SAVING_NOTICE_TIMEOUT_MS)
    assert page.locator(f"{MESSAGE} svg.animate-spin").count() == 0


def test_saved(open_story: OpenStory) -> None:
    """溜めた。入力欄を空にし、「レビューに追加しました（レビュー中 3 件）。」を出す。入力を始めたら削除する（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--saved")
    # 検証
    assert page.input_value("textarea") == ""
    assert page.inner_text(MESSAGE) == "レビューに追加しました（レビュー中 3 件）。"
    assert page.locator(f"{MESSAGE} svg").count() == 1


def test_failed_unreachable(open_story: OpenStory) -> None:
    """サーバーに届かなかった。本文を残し、マーカーのアイコンと立ち上げ修正の案内を出す（異常系）。"""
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
    sizes = page.eval_on_selector("textarea", TEXTAREA_SIZES_SCRIPT)
    assert sizes["lineHeight"] * MAX_ROWS <= sizes["height"]
    assert sizes["height"] <= sizes["lineHeight"] * MAX_ROWS + TEXTAREA_PADDING_PX
    assert sizes["scrollHeight"] > sizes["height"]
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
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# 音声入力の結果の行（録音中・文字起こし中・送信・挿入・失敗）を読み込む場所
VOICE_MESSAGE = "form [role=status]"

# 最も狭い幅（Storybook の画面幅を 320px にしたときの幅と高さ）
NARROWEST_WIDTH = 320
NARROWEST_HEIGHT = 640

# 録音中の波形の棒の幅と、隣り合う棒の間隔（録音を始めてから終えるまで変えない）
BAR_WIDTH_PX = 3
BAR_GAP_PX = 2
BAR_SIZE_TOLERANCE_PX = 0.01

# 録音中の波形の中身の幅（枠線と余白を除く）と、棒ごとの幅・隣の棒との間隔・棒の並びの幅を読み込む
RECORDING_BARS_SCRIPT = """() => {
  const wave = document.querySelector('.send-wave, [data-part="voice-wave"]');
  const style = getComputedStyle(wave);
  const inner = wave.getBoundingClientRect().width
    - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
    - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
  const bars = [...wave.querySelectorAll('i')].map((bar) => bar.getBoundingClientRect());
  return {
    inner,
    widths: bars.map((bar) => bar.width),
    gaps: bars.slice(1).map((bar, index) => bar.left - bars[index].right),
    extent: bars[bars.length - 1].right - bars[0].left,
  };
}"""

# 録音中の波形（入力欄の場所）と 2 つのボタンの位置と大きさ、入力欄を隠しているかを読み込む
RECORDING_GEOMETRY_SCRIPT = """() => {
  const textarea = document.querySelector('textarea');
  const wave = document.querySelector('.send-wave, [data-part="voice-wave"]');
  const field = (wave ?? textarea).getBoundingClientRect();
  const cancel = document.querySelector('button[aria-label="一時停止"]').getBoundingClientRect();
  const done = document.querySelector('button[aria-label="文字起こし"]').getBoundingClientRect();
  return {
    fieldRight: field.right, fieldBottom: field.bottom, fieldHeight: field.height,
    textareaHidden: textarea.hidden && textarea.getBoundingClientRect().height === 0,
    waveHidden: wave === null ? null : wave.getAttribute('aria-hidden'),
    bars: wave === null ? 0 : wave.querySelectorAll('i').length,
    cancelLeft: cancel.left, cancelRight: cancel.right, cancelBottom: cancel.bottom, cancelWidth: cancel.width, cancelHeight: cancel.height,
    doneLeft: done.left, doneRight: done.right, doneWidth: done.width, doneHeight: done.height,
  };
}"""


def assert_recording_buttons(page: Page, bars: int = 10) -> None:
    """マイクと「レビューに追加」の位置に、アイコンだけの ‖ の「一時停止」と ✓ の「文字起こし」を配置している。"""
    cancel = page.get_by_role("button", name="一時停止")
    done = page.get_by_role("button", name="文字起こし", exact=True)
    assert cancel.get_attribute("title") == "録音を一時停止"
    assert done.get_attribute("title") == "文字起こし"
    assert cancel.inner_text().strip() == ""
    assert done.inner_text().strip() == ""
    assert cancel.is_enabled()
    assert done.is_enabled()
    assert page.get_by_role("button", name="音声で入力").count() == 0
    assert page.get_by_role("button", name="レビューに追加").count() == 0
    geometry = page.evaluate(RECORDING_GEOMETRY_SCRIPT)
    assert geometry["cancelLeft"] >= geometry["fieldRight"] - POSITION_TOLERANCE_PX
    assert geometry["doneLeft"] >= geometry["cancelRight"] - POSITION_TOLERANCE_PX
    assert abs(geometry["cancelBottom"] - geometry["fieldBottom"]) <= POSITION_TOLERANCE_PX
    assert (geometry["cancelWidth"], geometry["cancelHeight"]) == (geometry["doneWidth"], geometry["doneHeight"])
    # 入力欄を隠し、同じ場所・同じ高さに読み上げない波形を出す
    assert (geometry["textareaHidden"], geometry["waveHidden"], geometry["bars"]) == (True, "true", bars)
    assert abs(geometry["fieldHeight"] - geometry["cancelHeight"]) <= POSITION_TOLERANCE_PX


def assert_bars_keep_size(page: Page, *, overflows: bool) -> None:
    """録音中の波形の棒が、枠を超えるかに依らず同じ幅・同じ間隔で並ぶ。"""
    sizes = page.evaluate(RECORDING_BARS_SCRIPT)
    assert all(abs(width - BAR_WIDTH_PX) <= BAR_SIZE_TOLERANCE_PX for width in sizes["widths"]), sizes["widths"]
    assert all(abs(gap - BAR_GAP_PX) <= BAR_SIZE_TOLERANCE_PX for gap in sizes["gaps"]), sizes["gaps"]
    assert (sizes["extent"] > sizes["inner"]) is overflows


def assert_mic_blocked(page: Page, reason: str) -> None:
    """マイクのボタンを押せない確認した目にし、フォーカスは受けたまま理由をツールチップと読み上げの説明に出す。"""
    mic = page.get_by_role("button", name="音声で入力")
    assert mic.get_attribute("aria-disabled") == "true"
    assert mic.get_attribute("disabled") is None
    assert mic.get_attribute("title") == reason
    assert page.text_content(f"#{mic.get_attribute('aria-describedby')}") == reason
    mic.focus()
    assert page.evaluate("document.activeElement.getAttribute('aria-label')") == "音声で入力"
    assert page.get_by_role("button", name="レビューに追加").is_visible()


def assert_mic_ready(page: Page) -> None:
    """元のボタン（マイクと「レビューに追加」）に戻っている（「レビューに追加」は入力欄が空なら押せない）。"""
    mic = page.get_by_role("button", name="音声で入力")
    assert mic.get_attribute("aria-disabled") is None
    assert mic.get_attribute("title") == "音声で入力"
    assert page.get_by_role("button", name="レビューに追加").is_visible()


def test_recording(open_story: OpenStory) -> None:
    """録音中。マイクと「レビューに追加」の位置に ‖ の「一時停止」と ✓ の「文字起こし」を配置し、結果の行に失敗の色の丸と経過の時間だけを出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--recording")
    # 検証
    assert_recording_buttons(page)
    assert_bars_keep_size(page, overflows=False)
    assert "0:12" in page.inner_text(VOICE_MESSAGE)
    assert "録音中" in (page.text_content(VOICE_MESSAGE) or "")
    assert page.input_value("textarea") == ""


def test_transcribing(open_story: OpenStory) -> None:
    """文字起こし中。一時停止と ✓ を押せなくし、✓ の位置と結果の行に回るマーカーだけを出す。入力欄は読み取りだけ（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--transcribing")
    # 検証
    assert page.get_by_role("button", name="一時停止").is_disabled()
    busy = page.get_by_role("button", name="文字起こし中")
    assert busy.is_disabled()
    assert page.get_attribute("textarea", "readonly") is not None
    assert page.input_value("textarea") == "確認: "
    assert "文字起こししています。" in (page.text_content(VOICE_MESSAGE) or "")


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
    """入力欄へ挿入した（既定）。「文字起こしの結果を挿入しました。」で、入力欄に戻している（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--inserted")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "文字起こしの結果を挿入しました。"
    assert page.input_value("textarea") == "案 A にする"
    assert page.get_by_role("textbox").is_visible()
    assert_mic_ready(page)


def test_voice_disabled(open_story: OpenStory) -> None:
    """文字起こしのサービスが起動していない。マイクのボタンを押せない確認した目にし、理由のツールチップを出す。「レビューに追加」は押せるまま（正常系）。"""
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
    """最も狭い幅（320px）の録音中。2 つのボタンは同じ大きさで、入力欄の右に並んだまま収まり、枠を超える 80 本の棒は同じ幅と間隔のまま並ぶ（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--recording-narrow")
    page.set_viewport_size({"width": NARROWEST_WIDTH, "height": NARROWEST_HEIGHT})
    page.wait_for_function(f"innerWidth === {NARROWEST_WIDTH}")
    # 検証
    assert_recording_buttons(page, bars=80)
    # 80 本の棒は波形のブロックを超え、旧棒を左で切っても、棒を縮めない
    assert_bars_keep_size(page, overflows=True)
    form = page.locator("form").bounding_box()
    assert form is not None
    assert form["width"] <= NARROWEST_WIDTH
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_voice_reviewed(open_story: OpenStory) -> None:
    """既定の挙動（review）で、文字起こしの結果を挿入した全文をレビュー中に追加した。入力欄を空にし、元のボタンに戻す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--voice-reviewed")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "文字起こしの結果をレビュー中に追加しました。"
    assert page.input_value("textarea") == ""
    assert_mic_ready(page)


def test_voice_review_failed(open_story: OpenStory) -> None:
    """文字起こしはできたが、レビュー中に追加できなかった。挿入した全文を入力欄に残す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--voice-review-failed")
    # 検証
    assert page.inner_text(VOICE_MESSAGE).strip() == "レビュー中に追加できませんでした。文字起こしの結果は入力欄に残しています。"
    assert page.input_value("textarea") == "確認: 案 A にする"
    assert_mic_ready(page)


def test_voice_busy(open_story: OpenStory) -> None:
    """ほかの入力欄で音声入力中。マイクのボタンを押せない確認した目にして理由を出し、入力欄は書き換えられるまま（正常系）。"""
    # 準備
    page = open_story("comments-replyform--voice-busy")
    # 実行・検証
    assert_mic_blocked(page, "ほかの入力欄で音声入力中のため、音声で入力できません。")
    assert page.input_value("textarea") == "D-2 も確認"
    assert page.locator("textarea").is_editable()


def test_paused(open_story: OpenStory) -> None:
    """一時停止中。コメントの入力と同じく「録音を取り消す」・「再開」・✓ を並べ、止まった経過の時間と読み上げの「一時停止中」を出す（正常系）。"""
    # 準備・実行
    page = open_story("comments-replyform--paused")
    # 検証
    names = page.locator("form button").evaluate_all("(buttons) => buttons.map((button) => button.getAttribute('aria-label'))")
    assert names[-3:] == ["録音を取り消す", "再開", "文字起こし"]
    assert page.locator("textarea").is_hidden()
    assert "0:12" in page.inner_text("form [role=status]")
    assert "一時停止中" in (page.text_content("form [role=status]") or "")
