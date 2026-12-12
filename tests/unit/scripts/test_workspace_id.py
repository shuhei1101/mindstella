"""workspace_id.py（ワークスペースの ID の作成と記録の設定の ID の参照）の単体テスト。"""

from __future__ import annotations

import re
from pathlib import Path

import workspace_id


def test_workspace_id_for(tmp_path: Path) -> None:
    """同じフォルダは同じ ID、別の場所の同じ名前は別の ID（正常系）。"""
    # 準備
    first = tmp_path / "a" / "家計簿.app"
    second = tmp_path / "b" / "家計簿.app"
    first.mkdir(parents=True)
    second.mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(first)
    # 実行
    first_id = workspace_id.workspace_id_for(first)
    link_id = workspace_id.workspace_id_for(link)
    second_id = workspace_id.workspace_id_for(second)
    # 検証
    assert re.fullmatch(r"mindstella-家計簿-app-[0-9a-f]{6}", first_id)
    assert link_id == first_id
    assert second_id != first_id
