"""workspace_id.py（ワークスペースの ID の作成と記録の設定の ID の参照）の単体テスト。"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from mindstella.shared import workspace_id

if TYPE_CHECKING:
    from pathlib import Path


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
    assert re.fullmatch(r"mindstella-app-[0-9a-f]{6}", first_id)
    assert link_id == first_id
    assert second_id != first_id


def test_workspace_id_for_unsafe_name(tmp_path: Path) -> None:
    """英小文字・数字以外の文字を `-` にまとめ、配信元の ID の検査に該当する。`.`・`:` が続かない小文字の名前は今までと同じ（正常系）。"""
    # 準備
    cases = {
        "video_creation-20261212": r"mindstella-video-creation-20261212-[0-9a-f]{6}",
        "何でも会話": r"mindstella-[0-9a-f]{6}",
        "My..App:1": r"mindstella-my-app-1-[0-9a-f]{6}",
        "my.app:1": r"mindstella-my-app-1-[0-9a-f]{6}",
    }
    for name in cases:
        (tmp_path / name).mkdir()
    # 実行
    ids = {name: workspace_id.workspace_id_for(tmp_path / name) for name in cases}
    # 検証
    for name, pattern in cases.items():
        assert re.fullmatch(pattern, ids[name])
        assert re.fullmatch(r"[a-z0-9-]+", ids[name])
