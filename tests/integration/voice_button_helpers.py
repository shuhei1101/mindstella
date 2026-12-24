"""コメント・返信・レビュー中の書き込みの修正の入力の、音声入力のボタンの並びと高さを確認する、プレビューと部品の結合テストが共有する関数。"""

from __future__ import annotations

import itertools
from typing import TypedDict, cast

import pytest
from playwright.sync_api import Locator, expect

from json_values import as_float

__all__ = [
    "ButtonLook",
    "assert_buttons_blocked",
    "assert_buttons_inside",
    "assert_field_height",
    "assert_voice_buttons",
    "read_buttons",
    "voice_buttons",
]

# 位置と高さを比べるときに許可する誤差（ピクセル。小数の丸め）
TOLERANCE_PX = 1

# ボタンの読み上げの名前（アイコンだけのボタンは aria-label、文字のボタンは文字）・ツールチップ・状態・塗りの色・位置と大きさを、左から順に読み込む
READ_BUTTONS_JS = """(buttons) => buttons.map((button) => {
  const box = button.getBoundingClientRect();
  return {
    name: button.getAttribute('aria-label') ?? button.textContent.trim(), tooltip: button.getAttribute('data-tooltip'),
    disabled: button.disabled, busy: button.getAttribute('aria-busy') === 'true', background: getComputedStyle(button).backgroundColor,
    left: box.left, right: box.right, height: box.height,
  };
})"""

# 出ている入力欄か、録音中・一時停止中に入れ替わる波形の高さを読み込む
FIELD_HEIGHT_JS = """(form) => (form.querySelector('[data-part="voice-wave"]') ?? form.querySelector('textarea')).getBoundingClientRect().height"""

# form の右端の内側の位置を読み込む
FORM_RIGHT_JS = "(form) => form.getBoundingClientRect().right"

# form の中身が横にはみ出した幅を読み込む
FORM_OVERFLOW_JS = "(form) => form.scrollWidth - form.clientWidth"


class ButtonLook(TypedDict):
    """ボタン 1 つの名前・ツールチップ・状態・位置と大きさ。"""

    name: str
    tooltip: str | None
    disabled: bool
    busy: bool
    background: str
    left: float
    right: float
    height: float


def voice_buttons(form: Locator) -> Locator:
    """録音中・一時停止中・文字起こし中・残っている録音の、並んでいるボタンの全てを返却する。"""
    return form.locator(":has(> button[data-focus^='voice-']) > button")


def read_buttons(buttons: Locator) -> list[ButtonLook]:
    """ボタンの名前・ツールチップ・状態・位置と大きさを、左から順に返却する。"""
    return cast("list[ButtonLook]", cast("object", buttons.evaluate_all(READ_BUTTONS_JS)))


def assert_buttons_inside(form: Locator, buttons: Locator) -> None:
    """ボタンが重ならずに並び、form の中に収まって、form の中身が横にはみ出さない。"""
    looks = read_buttons(buttons)
    assert looks
    assert all(left["right"] <= right["left"] + TOLERANCE_PX for left, right in itertools.pairwise(looks))
    assert looks[-1]["right"] <= as_float(cast("object", form.evaluate(FORM_RIGHT_JS))) + TOLERANCE_PX
    assert as_float(cast("object", form.evaluate(FORM_OVERFLOW_JS))) <= TOLERANCE_PX


def assert_field_height(form: Locator, buttons: Locator) -> None:
    """ボタンが全て、1 行の入力欄（録音中は波形）と同じ高さで、重ならずに form の中に収まっている。"""
    looks = read_buttons(buttons)
    assert [look["height"] for look in looks] == pytest.approx([cast("object", form.evaluate(FIELD_HEIGHT_JS))] * len(looks), abs=TOLERANCE_PX)
    assert_buttons_inside(form, buttons)


def assert_voice_buttons(form: Locator, expected: list[tuple[str, str]]) -> None:
    """左から (名前, ツールチップ) の順に、押せるボタンを入力欄と同じ高さで並べ、右端のボタンだけを塗る。マイクと、録音していない場合の右端のボタンは出さない。"""
    # 直前に押した位置のマウスを外し、ホバーの色を比べないようにする
    form.page.mouse.move(0, 0)
    looks = read_buttons(voice_buttons(form))
    assert [(look["name"], look["tooltip"]) for look in looks] == expected
    assert [look["disabled"] for look in looks] == [False] * len(expected)
    assert len({look["background"] for look in looks[:-1]}) == 1
    assert looks[-1]["background"] != looks[0]["background"]
    assert_field_height(form, voice_buttons(form))
    expect(form.get_by_role("button", name="音声で入力")).to_have_count(0)
    # 録音していない場合の右端のボタンは、録音を終えるボタンと名前が同じ場合があるため、送信のボタンかで見分ける
    expect(form.locator("button[type=submit]")).to_have_count(0)


def assert_buttons_blocked(form: Locator, expected: list[tuple[str, str]], pressed: int) -> None:
    """文字起こし中は、並べたボタンを全て押せなくし、押したボタン（pressed の位置）だけに回るマーカーを出す。入力欄は読み取りだけにする。"""
    looks = read_buttons(voice_buttons(form))
    assert [(look["name"], look["tooltip"]) for look in looks] == expected
    assert [look["disabled"] for look in looks] == [True] * len(expected)
    assert [index for index, look in enumerate(looks) if look["busy"]] == [pressed]
    assert form.locator("textarea").get_attribute("readonly") is not None
    expect(form.locator("[role=status]")).to_have_text("文字起こししています。")
