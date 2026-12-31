"""使用しなくなった .mindstella/rules.yaml に決まりが残っていれば、記載先の案内を報告する（v0.14.0 の移し替え）。ファイルは変えない。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

if TYPE_CHECKING:
    from pathlib import Path

# ワークスペースの直下からの相対パス
OLD_RULES_FILE = ".mindstella/rules.yaml"

# 報告の行に入れる理由
REASON = (
    "前のバージョンの決まりが残っています。使用されないため、.mindstella/ の session-prompts.md"
    "（起動・再開・圧縮の際の入力）か turn-prompts.md（コメント・案の選択が届くたびの入力）に記載してください"
)

# そのまま残したファイルの報告の行の頭
KEPT_FILE_PREFIX = "kept_file: "


def migrate(root: Path) -> tuple[list[str], list[str]]:
    """決まりが残っていれば、パスと案内の報告の行を返却する。変えたファイルは常に空。"""
    path = root / OLD_RULES_FILE
    if not path.exists():
        return [], []
    try:
        data = cast("object", yaml.safe_load(path.read_bytes().decode("utf-8")))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        # 参照できない: 利用者の記載が残っているものとして知らせ、移し替えは続ける
        return [], [_REPORT]
    # 空のファイルと、決まり 0 件のファイルは知らせない
    if data is None or data == {"rules": []}:
        return [], []
    return [], [_REPORT]


_REPORT = f"{KEPT_FILE_PREFIX}{OLD_RULES_FILE}: {REASON}"
