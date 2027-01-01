"""点検が、ほかの機能へ求める値と関数の型。"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class CommentTarget:
    """レビュー中のコメントか下書き 1 件の、ファイルの中の位置と、指している項目の ID。"""

    # 問題の行に出す位置（コメントの ID か `items[{番号}]`）
    place: str
    # 項目を指さないものは None
    target: str | None


# ワークスペースのコメントのファイル 1 つを読み込む（スキーマに合わなければ SchemaMismatchError を送出する）
type LoadCommentTargets = Callable[[Path], Sequence[CommentTarget]]

# コメントのファイルの名前 → 読み込む関数。問題と参照元は、この並び順に返却する
type CommentFiles = Mapping[str, LoadCommentTargets]
