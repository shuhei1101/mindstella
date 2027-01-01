"""許可の一覧（`allowed-operations.yaml`）の型を定め、読み込んで書式を検査する。

一覧は書き換えない。
"""

from __future__ import annotations

import os
import re
import secrets
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, cast

import yaml

from mindstella.shared.path_scope import is_drive, is_inside, normalized_path
from mindstella.shared.store import as_dicts, as_str, is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# 許可する操作と理由の上限の文字数
TEXT_LIMIT = 400

_ID_PATTERN = re.compile(r"AO-[0-9a-f]{8}")
_DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")

# 1 行の文とパスに含められない、改行・制御文字と、UTF-8 にできない文字（サロゲート）
_UNUSABLE_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]")

# 一覧のファイルの最上位・項目・場所のキー（どれも必須で、ほかのキーは誤りにする）
_TOP_KEYS = ("operations",)
_ITEM_KEYS = ("id", "operation", "places", "reason", "added_on")
_PLACE_KEYS = ("path",)


class _ListLoader(yaml.SafeLoader):
    """日付を、記載のとおりの文字列で読み込む。"""


def _text_of(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> str:
    """記載のとおりの文字列を返却する。"""
    return str(loader.construct_scalar(node))


_ListLoader.add_constructor("tag:yaml.org,2002:timestamp", _text_of)


class _FormatError(Exception):
    """一覧の書式の誤り。メッセージは、誤っている箇所と理由。"""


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
    try:
        content = path.read_bytes()
    except FileNotFoundError:
        return Allowlist(operations=(), error=None, content=None)
    except OSError as error:
        # 権限が無いなど: 中身を確認できないため、書式の誤りと同じ扱いにする
        detail = f"ファイルを参照できない（{error.strerror or type(error).__name__}）"
        return Allowlist(operations=(), error=detail, content=None)
    try:
        operations = _operations_of(_parsed(content), home)
    except _FormatError as error:
        # 誤っている値を含むため、記録と通知に使用できない文字を置き換える
        detail = _UNUSABLE_CHARS.sub("\N{REPLACEMENT CHARACTER}", str(error))
        return Allowlist(operations=(), error=detail, content=content)
    return Allowlist(operations=operations, error=None, content=content)


def local_now() -> datetime:
    """端末のタイムゾーン付きの今の日時を返却する。"""
    return datetime.now().astimezone()


def new_operation_id() -> str:
    """項目の ID（`AO-` と 16 進数 8 桁の乱数）を生成する。"""
    return f"AO-{secrets.token_hex(4)}"


def text_problem(text: str) -> str | None:
    """許可する操作か理由が、文字数と 1 行の決まりに反していれば、その理由を返却する。"""
    if not text.strip():
        return "空にできません"
    if len(text.strip()) > TEXT_LIMIT:
        return f"{TEXT_LIMIT} 文字以内にしてください"
    if _UNUSABLE_CHARS.search(text):
        return "改行・制御文字・UTF-8 にできない文字を含めずに、1 行で記載してください"
    return None


def place_problem(path: str, *, home: Path) -> str | None:
    """指定できない場所であれば、その理由を返却する。シンボリックリンクを解決したパスでも判定する。"""
    if _UNUSABLE_CHARS.search(path):
        return "改行・制御文字・UTF-8 にできない文字は使用できません"
    if not os.path.isabs(path):
        return "絶対パスを指定してください（~ は使用できません）"
    homes = [normalized_path(str(home)), os.path.realpath(home)]
    for shape in (normalized_path(path), os.path.realpath(path)):
        # `/`・ホーム自体・マウントされたドライブ自体と、それらの親のフォルダ
        if is_drive(shape) or any(is_inside(folder, shape) for folder in homes):
            return (
                "/・ホーム自体・マウントされたドライブ自体と、それらの親は指定できません。"
                "操作を許可する個々のフォルダを指定してください"
            )
    return None


def dump_operation(operation: AllowedOperation) -> dict[str, object]:
    """項目 1 件を、保存と応答に使用する辞書にする。"""
    return {
        "id": operation.id,
        "operation": operation.operation,
        "places": [{"path": place.path} for place in operation.places],
        "reason": operation.reason,
        "added_on": operation.added_on,
    }


def dump_operations(operations: Sequence[AllowedOperation]) -> dict[str, object]:
    """項目の並びを、一覧のファイルの最上位のマッピングにする。"""
    return {"operations": [dump_operation(operation) for operation in operations]}


def operation_of(data: dict[str, object]) -> AllowedOperation:
    """検査済みの辞書を項目にする。"""
    return AllowedOperation(
        id=as_str(data["id"]),
        operation=as_str(data["operation"]),
        places=tuple(AllowedPlace(path=as_str(place["path"])) for place in as_dicts(data["places"])),
        reason=as_str(data["reason"]),
        added_on=as_str(data["added_on"]),
    )


def _parsed(content: bytes) -> object:
    """YAML として読み込む。読み込めなければ、行を示す _FormatError。"""
    try:
        # _ListLoader は SafeLoader の子（コードを動かすタグを読み込まない）
        return cast("object", yaml.load(content.decode("utf-8"), Loader=_ListLoader))  # noqa: S506
    except yaml.MarkedYAMLError as error:
        place = "" if error.problem_mark is None else f"{error.problem_mark.line + 1} 行目を"
        msg = f"{place} YAML として読み込めない（{error.problem}）".strip()
        raise _FormatError(msg) from error
    except (yaml.YAMLError, ValueError, RecursionError) as error:
        msg = f"YAML として読み込めない（{type(error).__name__}）"
        raise _FormatError(msg) from error


def _operations_of(data: object, home: Path) -> tuple[AllowedOperation, ...]:
    """最上位の値を検査し、項目の並びにする。"""
    # 空のファイル
    if data is None:
        return ()
    top = _checked_keys(data, _TOP_KEYS, "最上位")
    rows = top["operations"]
    if rows is None:
        return ()
    if not is_list(rows):
        msg = "operations は項目の並びにする"
        raise _FormatError(msg)
    operations = tuple(_checked_operation(row, index, home) for index, row in enumerate(rows))
    seen: set[str] = set()
    for operation in operations:
        if operation.id in seen:
            msg = f"{operation.id} の id が重複している"
            raise _FormatError(msg)
        seen.add(operation.id)
    return operations


def _checked_operation(row: object, index: int, home: Path) -> AllowedOperation:
    """項目 1 件を検査する。"""
    place = f"operations[{index}]"
    given_id = row.get("id") if is_dict(row) else None
    # 利用者が項目を見つけられるように、ID があれば ID で示す
    label = given_id if isinstance(given_id, str) and given_id else place
    data = _checked_keys(row, _ITEM_KEYS, label)
    for key in ("id", "operation", "reason", "added_on"):
        if not isinstance(data[key], str):
            msg = f"{label} の {key} は文字列にする: {data[key]}"
            raise _FormatError(msg)
    if not _ID_PATTERN.fullmatch(as_str(data["id"])):
        msg = f"{place} の id は AO- と 16 進数 8 桁にする: {data['id']}"
        raise _FormatError(msg)
    for key in ("operation", "reason"):
        problem = text_problem(as_str(data[key]))
        if problem is not None:
            msg = f"{label} の {key} は、{problem}"
            raise _FormatError(msg)
    if not _is_date(as_str(data["added_on"])):
        msg = f"{label} の added_on は YYYY-MM-DD の日付にする: {data['added_on']}"
        raise _FormatError(msg)
    _check_places(data["places"], label, home)
    return operation_of(data)


def _check_places(rows: object, label: str, home: Path) -> None:
    """項目の場所の並びを検査する。"""
    if not is_list(rows) or not rows:
        msg = f"{label} の places は 1 件以上の並びにする"
        raise _FormatError(msg)
    for index, row in enumerate(rows):
        place = f"{label} の places[{index}]"
        path = _checked_keys(row, _PLACE_KEYS, place)["path"]
        problem = place_problem(path, home=home) if isinstance(path, str) else "文字列にしてください"
        if problem is not None:
            msg = f"{place}.path の {path} は使用できない（{problem}）"
            raise _FormatError(msg)


def _checked_keys(data: object, keys: tuple[str, ...], label: str) -> dict[str, object]:
    """マッピングのキーに、不足と余りが無いかを検査する。"""
    if not is_dict(data):
        msg = f"{label} は {'・'.join(keys)} を持つマッピングにする"
        raise _FormatError(msg)
    unknown = [str(key) for key in data if key not in keys]
    missing = [key for key in keys if key not in data]
    for names, problem in ((missing, "が無い"), (unknown, "は使用できないキーである")):
        if names:
            msg = f"{label} の {'・'.join(names)} {problem}"
            raise _FormatError(msg)
    return data


def _is_date(text: str) -> bool:
    """`YYYY-MM-DD` の実在する日付かを返却する。"""
    if not _DATE_PATTERN.fullmatch(text):
        return False
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True
