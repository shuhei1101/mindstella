"""スキーマで検証する YAML の読み込み。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import yaml
from jsonschema import Draft202012Validator

from mindstella.shared.errors import (
    SchemaMismatchError,
)
from mindstella.shared.store import (
    SCHEMA_DIR,
    WHOLE_PATH,
    as_dict,
    format_path,
    load_yaml_text,
    schema_errors,
)

if TYPE_CHECKING:
    from pathlib import Path


def read_validated(path: Path, schema_name: str) -> object | None:
    """YAML を読み込んでスキーマと突き合わせる（ファイルが無ければ None）。"""
    # ファイルが無い: 0 件として扱う
    if not path.is_file():
        return None
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として例外を送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{path.name}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error
    schema = as_dict(
        cast("object", json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8")))
    )
    errors = sorted(
        schema_errors(Draft202012Validator(schema), value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って例外を送出する
    if errors:
        raise SchemaMismatchError(
            [
                f"{path.name}: {format_path(error.absolute_path)}: {error.message}"
                for error in errors
            ]
        )
    return value
