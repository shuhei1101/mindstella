"""ワークスペースの項目の種類の定義と状態の分類。"""

from __future__ import annotations

import json
import posixpath
import re
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, TypedDict, cast, get_args

from mindstella.shared.plugin_paths import PLUGIN_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

type Kind = Literal["decisions", "tasks", "research", "docs", "terms", "notes", "logs"]

type StatusRole = Literal[
    "initial",
    "settled",
    "adopted",
    "undecided",
    "needs_review",
    "choosable",
    "options_optional",
    "default_filter",
    "open",
    "in_progress",
    "in_review",
    "completed",
]

# 種類の性質の原本の JSON（画面も同じファイルを import する）
KINDS_FILE = PLUGIN_ROOT / "content" / "kinds.json"

# ワークスペースの直下に配置する、設定・YAML・バージョン・ロックなど、本文と埋め込むファイルのほかの記録をまとめるフォルダ名
RECORD_DIR = ".mindstella"

# 項目ごとの作成日時・更新日時・編集した人・通し番号・変更履歴を持つファイルの名前（`records_root` の下）
HISTORY_FILE = "history.yaml"

# MCP のツールが項目の `updated_by` と変更履歴の `by` に書き込む値（ツールを呼ぶのは AI）
EDITOR = "ai"

# ワークスペースの設定のファイル名（`records_root` の下）
SETTINGS_FILE = "config.yaml"

# v0.6.0 より前のバージョンの設定のファイル名（直下にあってもワークスペースとしては扱わず、移し替えが見分ける）
LEGACY_SETTINGS_FILE = "mindmap.yaml"

# 本文の Markdown と HTML を配置するフォルダ名（ワークスペースの直下。`body_root`）
BODY_DIR = "docs"

# 項目の `body` の値の頭（記録のフォルダから直下の本文のフォルダを指す）
BODY_REF_PREFIX = f"../{BODY_DIR}/"

# `{英大文字}-{正の整数}` の形式の ID
ID_PATTERN = re.compile(r"^([A-Z])-([1-9][0-9]*)$")


@dataclass(frozen=True, slots=True, kw_only=True)
class StatusSpec:
    """種類が持つ状態 1 つの名前と役割。"""

    # 状態の名前（ワークスペースの YAML の `status` の値）
    name: str
    # その状態が受け持つ役割。役割を持たない状態は空
    roles: frozenset[StatusRole]


@dataclass(frozen=True, slots=True, kw_only=True)
class KindSpec:
    """1 種類のファイル・ID の頭の文字・スキーマ・名前・状態の一覧などの性質（本文はどの種類も持てる）。"""

    kind: Kind
    # ワークスペースの中の YAML のファイル名
    file: str
    # ID の頭の文字
    prefix: str
    # `schemas/` のスキーマのファイル名
    schema: str
    # 画面と配信の設定の `documents[].title` に出す種類の名前
    label: str
    # 配信の設定の `documents[]` の行が `lead` を持つか
    has_lead: bool
    # 項目が `withdrawn`（取り下げ）と取り下げた理由の `reason` を持つか
    withdrawable: bool
    # `related` の種類（`see_also` を除く）→ 指してよい種類。並びは画面の関係の入力に並べる順
    relations: Mapping[str, tuple[Kind, ...]]
    # 状態の並び（画面で状態を並べる順）。状態を持たない種類は空
    statuses: tuple[StatusSpec, ...]


class _StatusRow(TypedDict):
    """種類の定義の JSON の状態 1 つ。"""

    name: str
    roles: list[StatusRole]


class _KindRow(TypedDict):
    """種類の定義の JSON の種類 1 つ（サーバーが使用するキーのみ）。"""

    kind: Kind
    file: str
    prefix: str
    schema: str
    label: str
    has_lead: bool
    withdrawable: bool
    relations: dict[str, list[Kind]]
    statuses: list[_StatusRow]


def load_kinds(path: Path) -> dict[Kind, KindSpec]:
    """種類の定義の JSON から `KINDS` を作る。型と一致しなければ ValueError を送出する。"""
    rows = cast("dict[str, list[_KindRow]]", json.loads(path.read_text(encoding="utf-8")))["kinds"]
    kinds = cast("tuple[Kind, ...]", get_args(cast("object", Kind.__value__)))
    roles = frozenset(cast("tuple[StatusRole, ...]", get_args(cast("object", StatusRole.__value__))))
    # 種類の並びが型と同じか
    order = tuple(row["kind"] for row in rows)
    if order != kinds:
        msg = f"種類の定義が型と一致しません: {path}: {list(order)}"
        raise ValueError(msg)
    specs: dict[Kind, KindSpec] = {}
    for row in rows:
        # 状態の役割と関連の指す種類が型にあるか
        unknown_roles = {role for status in row["statuses"] for role in status["roles"]} - roles
        unknown_kinds = {kind for targets in row["relations"].values() for kind in targets} - set(
            kinds
        )
        if unknown_roles or unknown_kinds:
            msg = f"種類の定義が型と一致しません: {path}: {sorted(unknown_roles | unknown_kinds)}"
            raise ValueError(msg)
        specs[row["kind"]] = KindSpec(
            kind=row["kind"],
            file=row["file"],
            prefix=row["prefix"],
            schema=row["schema"],
            label=row["label"],
            has_lead=row["has_lead"],
            withdrawable=row["withdrawable"],
            relations=MappingProxyType(
                {key: tuple(value) for key, value in row["relations"].items()}
            ),
            statuses=tuple(
                StatusSpec(name=status["name"], roles=frozenset(status["roles"]))
                for status in row["statuses"]
            ),
        )
    return specs


# 種類 → 種類の定義。並びは `KINDS_FILE` の並び（D・T・R・A・G・N・L）で、一覧を出す並びにも使用する
KINDS: dict[Kind, KindSpec] = load_kinds(KINDS_FILE)


def statuses_with(kind: Kind, role: StatusRole) -> frozenset[str]:
    """種類の状態のうち、役割を持つ状態の名前を返却する。"""
    return frozenset(status.name for status in KINDS[kind].statuses if role in status.roles)


def status_with(kind: Kind, role: StatusRole) -> str:
    """種類の状態のうち、役割を持つただ 1 つの状態の名前を返却する。1 つでなければ ValueError を送出する。"""
    statuses = statuses_with(kind, role)
    if len(statuses) != 1:
        msg = f"{kind} で {role} を持つ状態が 1 つではありません"
        raise ValueError(msg)
    return next(iter(statuses))


def kind_of_id(item_id: str) -> Kind | None:
    """ID の頭の文字から種類を引く。構造が合わない・頭の文字が無ければ None を返却する。"""
    # `{英大文字}-{数字}` の形式かを確認する
    matched = ID_PATTERN.match(item_id)
    # 構造が合わない: どの種類にも該当しない
    if matched is None:
        return None
    # 頭の文字が一致する種類を引く（無ければ None）
    for spec in KINDS.values():
        if spec.prefix == matched.group(1):
            return spec.kind
    return None


def id_number(item_id: str) -> int:
    """ID の連番を返却する。構造が合わない ID は 0 を返却する（並べ替えで先頭に配置する）。"""
    matched = ID_PATTERN.match(item_id)
    # 構造が合わない ID は連番を持たない
    if matched is None:
        return 0
    return int(matched.group(2))


def records_root(root: Path) -> Path:
    """ワークスペースのフォルダから記録のフォルダ（`root / RECORD_DIR`）を返却する。フォルダは作らない。"""
    return root / RECORD_DIR


def body_root(root: Path) -> Path:
    """ワークスペースのフォルダから本文のフォルダ（`root / BODY_DIR`）を返却する。フォルダは作らない。"""
    return root / BODY_DIR


def workspace_path(name: str) -> str:
    """記録のフォルダからの相対パスを、ワークスペースの直下からの相対パスにする。"""
    return posixpath.normpath(f"{RECORD_DIR}/{name}")
