"""テストが受け取った JSON・YAML の値（`object`）を、期待する型として参照する補助。期待と違う型なら TypeError を送出する。"""

from __future__ import annotations

from typing import TypeGuard


def is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。"""
    return isinstance(value, dict)


def is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。"""
    return isinstance(value, list)


def as_dict(value: object) -> dict[str, object]:
    """値を、キーを文字列で持つ辞書として参照する。"""
    if not is_dict(value):
        msg = f"辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_list(value: object) -> list[object]:
    """値を配列として参照する。"""
    if not is_list(value):
        msg = f"配列ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_dicts(value: object) -> list[dict[str, object]]:
    """値を辞書の配列として参照する。"""
    return [as_dict(element) for element in as_list(value)]


def as_str(value: object) -> str:
    """値を文字列として参照する。"""
    if not isinstance(value, str):
        msg = f"文字列ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_str_or_none(value: object) -> str | None:
    """値を、文字列か None として参照する。"""
    return None if value is None else as_str(value)


def as_int(value: object) -> int:
    """値を整数（真偽値を除く）として参照する。"""
    if not isinstance(value, int) or isinstance(value, bool):
        msg = f"整数ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_float(value: object) -> float:
    """値を数（整数を含み、真偽値を除く）として参照する。"""
    if not isinstance(value, int | float) or isinstance(value, bool):
        msg = f"数ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_bool(value: object) -> bool:
    """値を真偽値として参照する。"""
    if not isinstance(value, bool):
        msg = f"真偽値ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return value


def as_strs(value: object) -> list[str]:
    """値を文字列の配列として参照する。"""
    return [as_str(element) for element in as_list(value)]
