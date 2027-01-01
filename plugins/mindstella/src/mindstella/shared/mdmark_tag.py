"""設定の mdmark のバージョンのタグの判定。"""

from __future__ import annotations

import re

# 設定の mdmark.version のタグ（v{X}.{Y}.{Z}）から npm のバージョンを取り出す正規表現
MDMARK_TAG = re.compile(r"v([0-9]+\.[0-9]+\.[0-9]+)")

# 設定の mdmark.version のタグのうち、このバージョンより後のもののみを受け付ける（ボードを要素の高さに収める <mdmark-view> の fill を持たない最後のタグ）
SUPPORTED_TAG_AFTER = (0, 16, 0)

# 設定の `mdmark.version` のうち、dist-tags.develop が指す完全なバージョンに解決する値
MDMARK_LATEST = "latest"


def is_supported_tag(tag: str) -> bool:
    """設定の `mdmark.version` のタグが `SUPPORTED_TAG_AFTER` より後かを返却する。"""
    matched = MDMARK_TAG.fullmatch(tag)
    if matched is None:
        return False
    major, minor, patch = (int(part) for part in matched.group(1).split("."))
    return (major, minor, patch) > SUPPORTED_TAG_AFTER
