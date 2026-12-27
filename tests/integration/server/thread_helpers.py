"""スレッドの結合テストの共通の関数（threads.yaml の読み書き）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts, as_list
from workspace_fixtures import RECORD_DIR, ToolResult

if TYPE_CHECKING:
    from pathlib import Path

# 1 回の呼び出しで指定できる件数の上限を 1 件超えた件数
OVER_LIMIT_COUNT = 101


def result_items(result: ToolResult) -> list[dict[str, object]]:
    """複数件を受けるツールの結果から、件ごとの結果の並びを返却する。"""
    assert result.is_error is False, result.text
    assert result.data is not None
    return as_dicts(result.data["items"])


def only_item(result: ToolResult) -> dict[str, object]:
    """1 件だけを指定したツールの結果から、その件の結果を返却する。"""
    (item,) = result_items(result)
    return item


def only_error(result: ToolResult) -> str:
    """1 件だけを指定したツールの結果から、その件を処理できなかった理由を返却する。"""
    error = only_item(result)["error"]
    assert isinstance(error, str)
    return error


def threads_path(root: Path) -> Path:
    """ワークスペースの threads.yaml のパスを返却する。"""
    return root / RECORD_DIR / "threads.yaml"


def read_threads(root: Path) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml のスレッドの並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load(threads_path(root).read_text(encoding="utf-8"))))["items"])


def find_thread(root: Path, thread_id: str) -> dict[str, object]:
    """ワークスペースの threads.yaml から、ID のスレッドを返却する。"""
    return next(thread for thread in read_threads(root) if thread["id"] == thread_id)


def posts_of(root: Path, thread_id: str) -> list[dict[str, object]]:
    """ワークスペースの threads.yaml から、スレッドの書き込みの並びを返却する。"""
    return as_dicts(find_thread(root, thread_id)["posts"])


def write_tasks(root: Path, *task_ids: str) -> None:
    """着手できない条件を持つ保留のタスクを、ワークスペースの tasks.yaml に書き込む。"""
    items = [
        {
            "id": task_id,
            "title": f"{task_id} の指摘を反映する",
            "task_type": "作業",
            "status": "保留",
            "reason": "利用者の確認を待っている",
            "created": "2026-10-12T00:00:00+00:00",
            "updated": "2026-10-12T00:00:00+00:00",
        }
        for task_id in task_ids
    ]
    (root / RECORD_DIR / "tasks.yaml").write_text(
        yaml.safe_dump({"items": items}, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def drop_thread_key(root: Path, key: str) -> None:
    """threads.yaml の 1 件目のスレッドからキーを削除して、スキーマに合わない構造にする。"""
    data = as_dict(cast("object", yaml.safe_load(threads_path(root).read_text(encoding="utf-8"))))
    del as_dict(as_list(data["items"])[0])[key]
    threads_path(root).write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )


def drop_post_key(root: Path, key: str) -> None:
    """threads.yaml の 1 件目のスレッドの 1 件目の書き込みからキーを削除して、スキーマに合わない構造にする。"""
    data = as_dict(cast("object", yaml.safe_load(threads_path(root).read_text(encoding="utf-8"))))
    del as_dict(as_list(as_dict(as_list(data["items"])[0])["posts"])[0])[key]
    threads_path(root).write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
