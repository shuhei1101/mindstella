"""画面設計『設定の画面.tsx』のストーリーの操作（`play`）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory


@pytest.mark.parametrize("state", ["long-text", "many", "over-limit"])
def test_link_cells_label(open_story: OpenStory, state: str) -> None:
    """関連する場所の表は、入力欄を「1 行目の表示名」「1 行目のURL」の名前で検索でき、ストーリーの操作が最後まで成功する（正常系）。"""
    # 準備・実行
    page = open_story(f"features-settings-workspacesettingsscreen--{state}")
    # 検証
    assert_play_succeeded(page)
