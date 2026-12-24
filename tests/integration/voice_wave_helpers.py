"""録音中の波形のキャンバスを画素で読み、棒の数・幅・すき間・位置を確認する結合テストが共有する関数。"""

from __future__ import annotations

import itertools
from typing import TYPE_CHECKING, TypedDict, cast

if TYPE_CHECKING:
    from playwright.sync_api import Locator

__all__ = [
    "BAR_GAP_PX",
    "BAR_SIZE_TOLERANCE_PX",
    "BAR_WIDTH_PX",
    "WAVE_SELECTOR",
    "WaveBars",
    "assert_wave_bars",
    "read_wave_bars",
]

# 録音中の波形のブロック
WAVE_SELECTOR = "[data-part='voice-wave']"

# 録音中の波形の棒の幅と、隣り合う棒の間隔（録音を始めてから終えるまで変えない）
BAR_WIDTH_PX = 3
BAR_GAP_PX = 2

# 棒の幅・間隔の許容の誤差（キャンバスの画素 1 つ分の CSS ピクセルより小さい）
BAR_SIZE_TOLERANCE_PX = 0.01

# 波形のブロックの中身の幅（枠線と余白を除く）と子の要素の数、キャンバスの CSS の幅と、
# キャンバスの上下の中央の行で色のある列の連なりを 1 本の棒とした棒ごとの左端・幅（画素を画面の画素密度で割った値）を読み込む。
# 波形のブロックの幅が端数の場合も、描いた棒の画素の数をそのまま比べる
READ_WAVE_BARS_JS = """(wave) => {
  const style = getComputedStyle(wave);
  const inner = wave.getBoundingClientRect().width
    - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight)
    - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
  const canvas = wave.querySelector(':scope > canvas');
  const width = canvas.getBoundingClientRect().width;
  const ratio = window.devicePixelRatio;
  const row = canvas.getContext('2d').getImageData(0, Math.floor(canvas.height / 2), canvas.width, 1).data;
  const bars = [];
  let start = null;
  for (let x = 0; x <= canvas.width; x += 1) {
    const painted = x < canvas.width && row[x * 4 + 3] > 0;
    if (painted && start === null) start = x;
    if (!painted && start !== null) {
      bars.push({ left: start / ratio, width: (x - start) / ratio });
      start = null;
    }
  }
  return { inner, children: wave.children.length, canvasWidth: width, pixelWidth: canvas.width / ratio, bars };
}"""


class WaveBar(TypedDict):
    """キャンバスに描いた棒 1 本の、キャンバスの左端からの位置と幅（画素を画面の画素密度で割った値）。"""

    left: float
    width: float


class WaveBars(TypedDict):
    """波形のブロックとキャンバスの大きさと、描いた棒の並び。"""

    inner: float
    children: int
    canvasWidth: float
    pixelWidth: float
    bars: list[WaveBar]


def read_wave_bars(wave: Locator) -> WaveBars:
    """波形のブロックの中のキャンバスの画素から、描いた棒の並びを読み込む。"""
    return cast("WaveBars", wave.evaluate(READ_WAVE_BARS_JS))


def assert_wave_bars(wave: Locator, *, count: int | None, overflows: bool) -> None:
    """波形のブロックの子はキャンバス 1 つだけで、棒は右端から同じ幅・同じ間隔で並び、ブロックを超える分は左で切る。

    count は描いた棒の本数（ブロックを超えて本数が幅で決定するときは None）。
    """
    sizes = read_wave_bars(wave)
    bars = sizes["bars"]
    assert sizes["children"] == 1
    assert bars, sizes
    # キャンバスはブロックの余白の内側いっぱいに広がる
    assert abs(sizes["canvasWidth"] - sizes["inner"]) <= 1, sizes
    # キャンバスの画素の数は CSS の幅に合い、引き伸ばして表示しない
    assert abs(sizes["pixelWidth"] - sizes["canvasWidth"]) <= 1, sizes
    # 最新の音量の棒が右端に接する
    assert abs(bars[-1]["left"] + bars[-1]["width"] - sizes["canvasWidth"]) <= 1, sizes
    # ブロックを超えるときは、左端の棒が左で切れて左端に接する
    assert (bars[0]["left"] <= BAR_SIZE_TOLERANCE_PX) is overflows, sizes
    # 左で切れた棒を除き、棒の幅と隣の棒との間隔は変わらない
    whole = bars[1:] if overflows else bars
    assert all(abs(bar["width"] - BAR_WIDTH_PX) <= BAR_SIZE_TOLERANCE_PX for bar in whole), bars
    gaps = [right["left"] - (left["left"] + left["width"]) for left, right in itertools.pairwise(bars)]
    assert all(abs(gap - BAR_GAP_PX) <= BAR_SIZE_TOLERANCE_PX for gap in gaps), gaps
    if count is not None:
        assert len(bars) == count, bars
