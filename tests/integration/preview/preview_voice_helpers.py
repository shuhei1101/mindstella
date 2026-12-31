"""コメント・返信の入力の音声入力を、画面の結合テストで確認する関数。"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING, NamedTuple

import pytest
from playwright.sync_api import Browser, Locator, Page, ViewportSize, expect
from preview_comment_helpers import read_workspace_yaml

from integration.voice_button_helpers import (
    FIELD_HEIGHT_JS,
    assert_buttons_inside,
    assert_field_height,
    assert_voice_buttons,
)
from integration.voice_wave_helpers import WAVE_SELECTOR, read_wave_bars
from json_values import as_dicts

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

# 文字起こしのサービスが起動していないときの理由（『文字起こしの可否』の detail）
STOPPED_REASON = "文字起こしのサービスが起動していないため、音声で入力できません。"

# 文字起こしの可否のパス
TRANSCRIPTION_PATH = "/api/transcription"

# 文字起こしの可否を取得して描き直すまで待つ上限ミリ秒。画面を開く時間を含み、Google Fonts の CSS の応答まで画面の処理が始まらない。
# CSS の応答がランナーで 10 秒を超える場合があるため、外部のネットワークの応答を待つ下限値にする
STATUS_TIMEOUT_MS = 60_000

# 要素とその祖先で動いているアニメーション（パネルのすべり込みの transition）が終わるまで待つ
SETTLE_ANIMATIONS_JS = """async (element) => {
  const running = document.getAnimations().filter((animation) => {
    const target = animation.effect?.target;
    return target instanceof Element && target.contains(element);
  });
  await Promise.all(running.map((animation) => animation.finished));
}"""


@contextmanager
def wait_transcription_status(page: Page) -> Generator[None]:
    """with のブロックの中で開いた画面が、文字起こしの可否を取得し終えるまで待つ。"""
    with page.expect_response(
        lambda response: response.url.split("?")[0].endswith(TRANSCRIPTION_PATH), timeout=STATUS_TIMEOUT_MS
    ):
        yield


def assert_mic_blocked_after_click(form: Locator, message: str) -> None:
    """マイクのボタンを押せない見た目にして理由をツールチップに出し、押すと結果の行に理由を出す。"""
    mic = form.get_by_role("button", name="音声で入力")
    expect(mic).to_have_attribute("aria-disabled", "true", timeout=STATUS_TIMEOUT_MS)
    expect(mic).to_have_attribute("data-tooltip", STOPPED_REASON)
    expect(form.get_by_role("button", name="レビューに追加")).to_be_visible()
    # 操作の待ちを省いて押すため、パネルのすべり込みが済んでボタンが画面に収まるまで先に待つ
    expect(mic).to_be_in_viewport(ratio=1)
    form.evaluate(SETTLE_ANIMATIONS_JS)
    # aria-disabled のボタンは押せる（フォーカスを受けたまま）。Playwright の操作の待ちを省いて押す
    mic.click(force=True)
    expect(form.locator(message)).to_have_text(STOPPED_REASON, timeout=STATUS_TIMEOUT_MS)


def assert_mic_ready(form: Locator) -> None:
    """マイクのボタンを押せる状態で「レビューに追加」の左に配置している。"""
    mic = form.get_by_role("button", name="音声で入力")
    expect(mic).to_be_visible()
    expect(mic).not_to_have_attribute("aria-disabled", "true")
    expect(mic).to_have_attribute("data-tooltip", "音声で入力")


# 偽のマイク: getUserMedia を、Web Audio の発振器の音を出力するトラックに差し替える（MediaRecorder と AnalyserNode は本物のまま動く）
FAKE_MIC_SCRIPT = """
(() => {
  const devices = navigator.mediaDevices;
  if (devices === undefined) return;
  devices.getUserMedia = async () => {
    const audio = new AudioContext();
    const tone = audio.createOscillator();
    const destination = audio.createMediaStreamDestination();
    tone.connect(destination);
    tone.start();
    // 録音を終えたトラックの AudioContext を残さず、続くテストの条件を変えない
    for (const track of destination.stream.getTracks()) {
      const stop = track.stop.bind(track);
      track.stop = () => { stop(); if (audio.state !== 'closed') void audio.close(); };
    }
    return destination.stream;
  };
})();
"""

# 録音を止めるまでの間（録った音声が空にならず、波形の棒が出る長さ）
RECORD_MS = 600

# 文字起こしの結果が画面に出るまで待つ上限ミリ秒
VOICE_TIMEOUT_MS = 20_000

# 入力欄の中身・選んだ範囲と、フォーカスのある要素の読み上げの名前を読み込む
FIELD_STATE_JS = """(field) => ({
  value: field.value,
  start: field.selectionStart,
  end: field.selectionEnd,
  focused: document.activeElement === field,
  active: document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.tagName ?? null,
})"""


def put_caret(field: Locator, value: str, caret: int) -> None:
    """入力欄に中身を入れ、カーソルを位置 caret に配置する。"""
    field.fill(value)
    field.evaluate("(element, caret) => element.setSelectionRange(caret, caret)", caret)


# MediaRecorder の録音のチャンク（dataavailable）が届いた数を数える（登録は 1 回のみ。数は録音を始めるたびに 0 に戻す）
COUNT_RECORDED_CHUNKS_JS = """() => {
  if (!window.__voiceChunkCounter) {
    window.__voiceChunkCounter = true;
    const add = MediaRecorder.prototype.addEventListener;
    MediaRecorder.prototype.addEventListener = function (type, listener, options) {
      if (type === 'dataavailable') add.call(this, type, () => { window.__voiceChunks = (window.__voiceChunks ?? 0) + 1; }, options);
      return add.call(this, type, listener, options);
    };
  }
  window.__voiceChunks = 0;
}"""


def start_recording(form: Locator) -> None:
    """マイクのボタンで録音を始め、✓ の「挿入」が出て、録音のチャンクが 1 つ以上届くまで待つ。"""
    form.page.evaluate(COUNT_RECORDED_CHUNKS_JS)
    form.get_by_role("button", name="音声で入力").click()
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    # 固定の時間ではなく、録音のチャンクが届いたことで録音が進んだと判断する（負荷の高い端末でも同じ状態で返る）
    form.page.wait_for_function("(window.__voiceChunks ?? 0) > 0", timeout=VOICE_TIMEOUT_MS)


def assert_recording_wave(form: Locator) -> None:
    """録音中は入力欄を隠し、入力欄の場所に読み上げない波形の棒を出し、✓ の「挿入」にフォーカスがある。"""
    expect(form.locator("textarea")).to_be_hidden()
    wave = form.locator(WAVE_SELECTOR)
    expect(wave).to_be_visible()
    expect(wave).to_have_attribute("aria-hidden", "true")
    assert read_wave_bars(wave)["bars"]
    expect(form.get_by_role("button", name="挿入", exact=True)).to_be_focused()


# 「挿入」で終えたときの結果の行の文
INSERTED_TEXT = "文字起こしの結果を挿入しました。"

# ほかにレビュー中の書き込みが無いワークスペースで「レビューに追加」で終えたときの結果の行の文
ADDED_TEXT = "レビューに追加しました（レビュー中 1 件）。"

# 残っている録音の案内の文の始まり
RESTORED_TEXT = "残っている録音（"

# 録音中・一時停止中・残っている録音で、右端のボタンの左に並ぶボタンの読み上げの名前とツールチップ
RECORDING_BUTTONS = [("一時停止", "録音を一時停止"), ("挿入", "文字起こしして挿入")]
PAUSED_BUTTONS = [("録音を取り消す", "録音を取り消す"), ("再開", "録音を再開"), ("挿入", "文字起こしして挿入")]
RESTORED_BUTTONS = [("残っている録音を破棄", "残っている録音を破棄"), ("挿入", "文字起こしして挿入")]

# 右端のボタンの読み上げの名前とツールチップ（コメント・返信の入力は「レビューに追加」、修正の入力は「修正」）
ADD_BUTTON = ("レビューに追加", "文字起こししてレビューに追加")
EDIT_BUTTON = ("修正", "文字起こしして修正")

# 切れ目の無い長い文字
UNBROKEN_TEXT = "https://example.com/" + "segment" * 60


class VoiceDevice(NamedTuple):
    """音声入力の行の高さを確認する端末（画面の幅と高さ・指で操作するか・1 行の入力欄の高さ）。"""

    viewport: ViewportSize
    touch: bool
    line_px: float


# マウスで操作する PC・指で操作するスマホ・最も狭い幅のスマホ
VOICE_DEVICES = [
    pytest.param(VoiceDevice({"width": 1280, "height": 800}, touch=False, line_px=38.8), id="mouse-w1280"),
    pytest.param(VoiceDevice({"width": 390, "height": 844}, touch=True, line_px=44), id="touch-w390"),
    pytest.param(VoiceDevice({"width": 320, "height": 640}, touch=True, line_px=44), id="touch-w320"),
]

# 1 行の入力欄の高さを比べるときに許可する誤差（ピクセル。小数の丸め）
LINE_TOLERANCE_PX = 0.5


def new_voice_page(browser: Browser, device: VoiceDevice) -> Page:
    """端末の画面の大きさと操作の方法で、偽のマイクを持つページを開く。"""
    context = browser.new_context(viewport=device.viewport, has_touch=device.touch, is_mobile=device.touch)
    page = context.new_page()
    page.add_init_script(FAKE_MIC_SCRIPT)
    return page


def _assert_line(form: Locator, line_px: float) -> None:
    """入力欄（録音中は波形）が、1 行の入力欄の高さである。"""
    assert form.evaluate(FIELD_HEIGHT_JS) == pytest.approx(line_px, abs=LINE_TOLERANCE_PX)


def assert_voice_lines(form: Locator, idle: Locator, submit: tuple[str, str], line_px: float) -> None:
    """切れ目の無い長い文字を入れてもボタン（idle）が入力欄の行に収まり、1 行の入力・録音中・一時停止中のどれでも、入力欄・波形とボタンの高さが line_px で一致する。"""
    form.evaluate(SETTLE_ANIMATIONS_JS)
    # 長い文字
    form.locator("textarea").fill(UNBROKEN_TEXT)
    assert_buttons_inside(form, idle)
    # 1 行の入力
    form.locator("textarea").fill("確認")
    _assert_line(form, line_px)
    assert_field_height(form, idle)
    # 録音中
    start_recording(form)
    _assert_line(form, line_px)
    assert_voice_buttons(form, [*RECORDING_BUTTONS, submit])
    # 一時停止中
    form.get_by_role("button", name="一時停止").click()
    expect(form.get_by_role("button", name="再開")).to_be_visible()
    _assert_line(form, line_px)
    assert_voice_buttons(form, [*PAUSED_BUTTONS, submit])


# 録音を端末に残すまで待つ時間（区切った音声が 1 つ以上残る長さ）
PERSIST_WAIT_MS = 2_500


def reload_and_open_restored(page: Page, open_url: str, label: str) -> None:
    """録音の区切った音声が端末に残るのを待って open_url を読み込み直し、残っている録音の帯の「入力欄を開く」を押す。"""
    page.wait_for_timeout(PERSIST_WAIT_MS)
    page.goto(open_url)
    band = page.get_by_role("status").filter(has_text=f"{label}の録音（")
    expect(band).to_be_visible(timeout=VOICE_TIMEOUT_MS)
    band.locator("xpath=..").get_by_role("button", name="入力欄を開く").click()
    expect(band).to_have_count(0)


def watch_posts(page: Page) -> list[str]:
    """これから画面が送信する、文字起こしと書き込みの要求のパスの `/api` からの部分を集めるリストを返却する。"""
    posts: list[str] = []

    def _collect(url: str) -> None:
        """文字起こしと、`/api/comments` で始まる全ての要求（追加・送信など）だけを追加する。"""
        path = url[url.index("/api/") :] if "/api/" in url else ""
        if path.startswith(("/api/transcriptions", "/api/comments")):
            posts.append(path)

    page.on("request", lambda request: _collect(request.url) if request.method == "POST" else None)
    return posts


def read_posts(root: Path) -> list[tuple[object, object, object]]:
    """スレッドの書き込みを、スレッドの向けた先・書き手・本文の組で、並びの順に返却する。"""
    return [
        (thread.get("target"), post["author"], post["body"])
        for thread in as_dicts(read_workspace_yaml(root, "threads.yaml")["items"])
        for post in as_dicts(thread["posts"])
    ]


def read_review_comments(root: Path) -> list[tuple[object, object, object]]:
    """レビュー中の書き込みを、向けた項目・スレッド・本文の組で、並びの順に返却する。"""
    return [
        (item.get("target"), item.get("thread"), item["body"])
        for item in as_dicts(read_workspace_yaml(root, "comments.yaml")["items"])
    ]
