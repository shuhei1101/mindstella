"""未着手・進行中のタスクの一覧。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import yaml

from mindstella.shared.errors import (
    SchemaMismatchError,
)
from mindstella.shared.kinds import (
    KINDS,
    id_number,
    records_root,
    statuses_with,
)
from mindstella.shared.store import (
    WHOLE_PATH,
    format_path,
    is_dict,
    is_list,
    load_validators,
    load_yaml_text,
    schema_errors,
)

if TYPE_CHECKING:
    from pathlib import Path


# 手番を返却する commit で残っていると拒むタスクの状態
_OPEN_TASK_STATUSES = statuses_with("tasks", "open")


def open_task_lines(root: Path) -> list[str]:
    """`tasks.yaml` の未着手・進行中のタスクを、ID の番号の順の `{ID}: {状態}: {タイトル}` の行にする。"""
    open_tasks = sorted(
        (item for item in load_tasks(root) if item.get("status") in _OPEN_TASK_STATUSES),
        key=lambda item: id_number(str(item["id"])),
    )
    return [f"{item['id']}: {item['status']}: {item['title']}" for item in open_tasks]


def load_tasks(root: Path) -> list[dict[str, object]]:
    """`tasks.yaml` を読み込み、スキーマと突き合わせて項目の並びを返却する。ファイルが無ければ空。"""
    spec = KINDS["tasks"]
    path = records_root(root) / spec.file
    # tasks.yaml が無い: タスク 0 件
    if not path.is_file():
        return []
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{spec.file}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error
    errors = sorted(
        schema_errors(load_validators()[spec.schema], value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って送出する
    if errors:
        raise SchemaMismatchError(
            [f"{spec.file}: {format_path(error.absolute_path)}: {error.message}" for error in errors]
        )
    # スキーマの検証を通った後なので items は配列か無い
    raw_items = value.get("items") if is_dict(value) else None
    return [item for item in raw_items if is_dict(item)] if is_list(raw_items) else []
