"""PoC: 2 枚の画像の画素の差を数え、差のある領域の外接矩形と差の画像を出す（#3）。"""

import sys

from PIL import Image, ImageChops


def main() -> None:
    """引数: 基準の画像 比べる画像 差の画像の出力先。"""
    base, other, out = sys.argv[1:4]
    a = Image.open(base).convert("RGB")
    b = Image.open(other).convert("RGB")
    print(f"size base={a.size} other={b.size}")
    if a.size != b.size:
        width, height = max(a.size[0], b.size[0]), max(a.size[1], b.size[1])
        pad_a = Image.new("RGB", (width, height), (255, 0, 255))
        pad_a.paste(a)
        pad_b = Image.new("RGB", (width, height), (255, 0, 255))
        pad_b.paste(b)
        a, b = pad_a, pad_b
    diff = ImageChops.difference(a, b)
    mask = diff.convert("L").point(lambda value: 255 if value > 0 else 0)
    count = sum(1 for value in mask.getdata() if value)
    print(f"diff_pixels={count} bbox={mask.getbbox()}")
    mask.save(out)


if __name__ == "__main__":
    main()
