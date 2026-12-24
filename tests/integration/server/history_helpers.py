"""変更履歴・書き換えのまとまりを持つワークスペースを、実際のツールを呼んで作る関数（結合テストの共通の関数）。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts
from record_write_helpers import write_tool
from workspace_fixtures import RECORD_DIR

if TYPE_CHECKING:
    from pathlib import Path

    from .fixture_types import CallTool

# 案を必須にする状態の検討事項に付ける案
OPTIONS: list[dict[str, object]] = [{"key": "A", "content": "案 A"}]

# 検討事項として追加する質問
DECISION_ITEM: dict[str, object] = {
    "title": "キーを種類ごとに分けるか",
    "status": "未決定",
    "lead": "キーを種類ごとに分けるか",
    "options": [{"key": "A", "content": "種類ごとに分ける"}, {"key": "B", "content": "1 つにまとめる"}],
}


def add_item(call_tool: CallTool, root: Path, kind: str, item: dict[str, object]) -> str:
    """項目を追加して変更の検知に記録させ、付いた ID を返却する。エラーならテストを止める。"""
    result = write_tool(call_tool, "add", workspace=str(root), kind=kind, item=item)
    assert result.is_error is False, result.text
    assert result.data is not None
    return str(result.data["id"])


def commit(call_tool: CallTool, root: Path, summary: str) -> dict[str, object]:
    """`commit` でまとめた結果を返却する。エラーならテストを止める。"""
    result = call_tool("commit", workspace=str(root), summary=summary)
    assert result.is_error is False, result.text
    assert result.data is not None
    return result.data


def update_item(call_tool: CallTool, root: Path, item_id: str, item: dict[str, object]) -> None:
    """項目を修正して変更の検知に記録させる。エラーならテストを止める。"""
    result = write_tool(call_tool, "update", workspace=str(root), id=item_id, item=item)
    assert result.is_error is False, result.text


def remove_item(call_tool: CallTool, root: Path, item_id: str) -> dict[str, object]:
    """項目を削除して変更の検知に記録させ、結果を返却する。エラーならテストを止める。"""
    result = write_tool(call_tool, "remove", workspace=str(root), id=item_id)
    assert result.is_error is False, result.text
    assert result.data is not None
    return result.data


def read_changes(root: Path) -> dict[str, object]:
    """`changes.yaml` を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "changes.yaml").read_text(encoding="utf-8"))))


def read_items(root: Path, file_name: str) -> list[dict[str, object]]:
    """種類ごとの YAML の項目の並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))["items"])


def read_history(root: Path) -> dict[str, dict[str, object]]:
    """`history.yaml` の項目の行（ID → 作成日時・更新日時・編集した人・通し番号・変更履歴）を読み込む（無ければ空）。"""
    path = root / RECORD_DIR / "history.yaml"
    if not path.is_file():
        return {}
    return cast("dict[str, dict[str, object]]", as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))["items"])


def write_settings(root: Path, **overrides: object) -> None:
    """`config.yaml` に引き渡したキーを追記する（保持する回数を変えるなど）。"""
    path = root / RECORD_DIR / "config.yaml"
    settings = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    settings.update(overrides)
    path.write_text(yaml.safe_dump(settings, allow_unicode=True, sort_keys=False), encoding="utf-8")
