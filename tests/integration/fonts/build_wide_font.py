"""結合テストの固定の書体 `wide.woff` を作り直すスクリプト。

全ての文字の幅を文字の大きさの 2 倍にし、代わりの書体から切り替わると必ず文字の幅が変わるようにする。
実行: `uvx --from fonttools python tests/integration/fonts/build_wide_font.py`
"""

# fontTools は開発用の依存に入れず、作り直すときのみ uvx で入れるため、型を参照できない
# pyright: reportMissingImports=false, reportUnknownVariableType=false, reportUnknownMemberType=false, reportUnknownArgumentType=false

from __future__ import annotations

from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

# 文字の大きさと、文字の幅（単位は書体の座標）
UNITS_PER_EM = 1000
ADVANCE_WIDTH = 2000

# 持つ文字の範囲（ASCII・かな・漢字・全角と半角の形）。文字は空白で描く
CHARACTER_RANGES = ((0x20, 0x7E), (0x3000, 0x30FF), (0x4E00, 0x9FFF), (0xFF00, 0xFFEF))

# 作るたびに同じ中身にするための作成日時（1904 年からの秒数）
CREATED = 3786912000

OUTPUT = Path(__file__).with_name("wide.woff")


def main() -> None:
    """書体を作って `wide.woff` に書き込む。"""
    names = {code: f"u{code:04X}" for first, last in CHARACTER_RANGES for code in range(first, last + 1)}
    order = [".notdef", *names.values()]
    pen = TTGlyphPen(None)
    pen.moveTo((100, 0))
    for point in ((100, 700), (1900, 700), (1900, 0)):
        pen.lineTo(point)
    pen.closePath()
    glyphs = {**dict.fromkeys(order, TTGlyphPen(None).glyph()), ".notdef": pen.glyph()}
    builder = FontBuilder(UNITS_PER_EM, isTTF=True)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap(names)
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics(dict.fromkeys(order, (ADVANCE_WIDTH, 0)))
    builder.setupHorizontalHeader(ascent=880, descent=-120)
    builder.setupNameTable({"familyName": "Wide Test", "styleName": "Regular"})
    builder.setupOS2(sTypoAscender=880, sTypoDescender=-120, usWinAscent=880, usWinDescent=120)
    builder.setupPost(keepGlyphNames=False)
    builder.font["head"].created = builder.font["head"].modified = CREATED
    builder.font.flavor = "woff"
    builder.font.save(OUTPUT)


if __name__ == "__main__":
    main()
