"""プレビューの組み立てが、ほかの機能へ求める関数の型。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.shared.store import Workspace


@dataclass(frozen=True, slots=True, kw_only=True)
class PreviewSources:
    """プレビューの記録に入れる値のうち、ほかの機能が持つものを取得する関数。"""

    # お気に入りの項目の ID を、登録した順に返却する
    load_favorites: Callable[[Path], list[str]]
    # プリセットの名前ごとの、該当する項目の件数を返却する
    count_presets: Callable[[Workspace], dict[str, int]]
