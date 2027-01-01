"""許可の一覧（`allowed-operations.yaml`）の型を定め、読み込んで書式を検査する。

一覧は書き換えない。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime
    from pathlib import Path

# 許可する操作と理由の上限の文字数
TEXT_LIMIT = 400


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowedPlace:
    """操作を許可する場所。"""

    # 絶対パス（シンボリックリンクは解決しない）
    path: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowedOperation:
    """許可の一覧の項目 1 件。"""

    # `AO-` と 16 進数 8 桁
    id: str
    operation: str
    places: tuple[AllowedPlace, ...]
    reason: str
    # 端末のタイムゾーンの `YYYY-MM-DD`
    added_on: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Allowlist:
    """読み込んだ許可の一覧。"""

    # 項目。書式が誤っている場合は空
    operations: tuple[AllowedOperation, ...]
    # 誤っている箇所と理由。使用できる場合は None
    error: str | None
    # 読み込んだファイルの中身。ファイルが無い場合は None（書き換える直前の比較に使用する）
    content: bytes | None


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowlistFiles:
    """一覧と変更の記録の場所と、場所の検査の基準。"""

    # 一覧のファイル
    path: Path
    # 変更の記録を持つ、常駐サーバーの状態のフォルダ
    state_root: Path
    home: Path


def read_allowlist(path: Path, *, home: Path) -> Allowlist:
    """一覧を読み込んで検査する。ファイルが無い・空の場合は 0 件、誤りがある場合と参照できない場合は `error` を持つ値を返却する。"""
    raise NotImplementedError


def local_now() -> datetime:
    """端末のタイムゾーン付きの今の日時を返却する。"""
    raise NotImplementedError


def new_operation_id() -> str:
    """項目の ID（`AO-` と 16 進数 8 桁の乱数）を生成する。"""
    raise NotImplementedError


def text_problem(text: str) -> str | None:
    """許可する操作か理由が、文字数と 1 行の決まりに反していれば、その理由を返却する。"""
    raise NotImplementedError


def place_problem(path: str, *, home: Path) -> str | None:
    """指定できない場所であれば、その理由を返却する。シンボリックリンクを解決したパスでも判定する。"""
    raise NotImplementedError


def dump_operations(operations: Sequence[AllowedOperation]) -> dict[str, object]:
    """項目の並びを、一覧のファイルの最上位のマッピングにする。"""
    raise NotImplementedError


def operation_of(data: dict[str, object]) -> AllowedOperation:
    """検査済みの辞書を項目にする。"""
    raise NotImplementedError
