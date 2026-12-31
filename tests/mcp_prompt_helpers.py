"""MCP のツールの入力のスキーマから、引数と入れ子の項目の説明を取り出す共通の関数。"""

from __future__ import annotations

from json_values import as_dict, as_dicts


def schema_descriptions(schema: dict[str, object], path: str) -> dict[str, object]:
    """入力のスキーマの項目のパス → 説明を、入れ子の型の項目を含めて返却する。"""
    return _descriptions(schema, as_dict(schema.get("$defs", {})), path)


def _descriptions(schema: dict[str, object], defs: dict[str, object], path: str) -> dict[str, object]:
    """`defs` の型をたどり、項目のパス → 説明を返却する。"""
    result: dict[str, object] = {}
    for name, value in as_dict(schema.get("properties", {})).items():
        item = as_dict(value)
        result[f"{path}.{name}"] = item.get("description")
        # 配列の要素と、複数の型のどれかが指す型の項目
        for part in (item, as_dict(item.get("items", {})), *as_dicts(item.get("anyOf", []))):
            reference = str(part.get("$ref", "")).removeprefix("#/$defs/")
            result |= _descriptions(as_dict(defs.get(reference, {})), defs, f"{path}.{name}")
    return result
