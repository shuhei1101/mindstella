"""許可の一覧のツールと通知の結合テストの補助（一覧と変更の記録の配置と参照）。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import yaml

from json_values import as_dict, as_dicts

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# ツールのテストで、直接の変更の確認を始めさせない、見回る間隔の秒数
NO_WATCH_ENV = {"MINDSTELLA_INPUT_WATCH_INTERVAL": "3600"}

# 一覧に無い ID
MISSING_ID = "AO-ffffffff"


@dataclass(frozen=True)
class AllowlistWorld:
    """テストごとの一時フォルダにある、許可の一覧と変更の記録。"""

    config_home: Path
    state_home: Path

    @property
    def path(self) -> Path:
        """許可の一覧のファイル。"""
        return self.config_home / "mindstella" / "allowed-operations.yaml"

    @property
    def record_path(self) -> Path:
        """変更の記録のファイル。"""
        return self.state_home / "mindstella" / "allowed-operations.json"

    def write(self, *items: dict[str, object]) -> None:
        """項目を持つ一覧に置き換える。"""
        self.write_text(yaml.safe_dump({"operations": list(items)}, allow_unicode=True, sort_keys=False))

    def write_text(self, text: str) -> None:
        """一覧のファイルの中身を、書き込みの途中を参照されないように置き換える。"""
        _replace(self.path, text)

    def items(self) -> list[dict[str, object]]:
        """一覧のファイルの項目を返却する。"""
        data = as_dict(cast("object", yaml.safe_load(self.path.read_text(encoding="utf-8"))))
        return as_dicts(data["operations"])

    def write_record(
        self, items: Sequence[dict[str, object]], notices: Sequence[dict[str, object]] = ()
    ) -> None:
        """変更の記録に、前回の内容と通知待ちの要素を配置する。"""
        record = {"status": "valid", "operations": list(items), "notices": list(notices)}
        _replace(self.record_path, json.dumps(record, ensure_ascii=False))

    def notices(self) -> list[dict[str, object]]:
        """変更の記録の、通知待ちの要素を返却する。記録が無ければ空にする。"""
        if not self.record_path.exists():
            return []
        data = as_dict(cast("object", json.loads(self.record_path.read_text(encoding="utf-8"))))
        return as_dicts(data["notices"])

    def changes(self) -> list[tuple[object, object, object]]:
        """通知待ちの項目の変更の、種類・項目の ID・経路の種類を返却する。"""
        changed = [as_dict(row["operation_changed"]) for row in self.notices() if row["type"] == "operation_changed"]
        return [
            (row["action"], as_dict(row["item"])["id"], as_dict(row["route"])["type"]) for row in changed
        ]


def allowed_item(
    number: int, operation: str, *places: str | Path, reason: str = "毎回確認で止まるため"
) -> dict[str, object]:
    """番号から ID を作成した項目を返却する。"""
    return {
        "id": f"AO-{number:08x}",
        "operation": operation,
        "places": [{"path": str(place)} for place in places],
        "reason": reason,
        "added_on": "2026-12-31",
    }


def changed_notice(
    action: str, item: dict[str, object], *, cwd: str | None = None, claude_session_id: str | None = None
) -> dict[str, object]:
    """ツールによる変更の、通知待ちの要素を作る。"""
    tool = {"cwd": cwd, "claude_session_id": claude_session_id}
    return {
        "type": "operation_changed",
        "occurred_at": "2026-12-31T10:00:00+09:00",
        "operation_changed": {"action": action, "item": item, "route": {"type": "tool", "tool": tool}},
    }


def _replace(path: Path, text: str) -> None:
    """一時ファイルに書き込んでから、置き換える。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.test")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)
