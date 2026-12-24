"""画面設計『設定の画面.tsx』のストーリーの操作（`play`）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# ストーリーの操作が終わるまで待つ上限ミリ秒
PLAY_TIMEOUT_MS = 15_000

# ストーリーの描画と操作が終わったときの結果（`success`・`error`）を返却する
STORY_STATUS_JS = "() => window.__STORYBOOK_ADDONS_CHANNEL__?.last('storyFinished')?.[0].status"


@pytest.mark.parametrize("state", ["long-text", "many", "over-limit"])
def test_link_cells_label(open_story: OpenStory, state: str) -> None:
    """関連する場所の表は、入力欄を「1 行目の表示名」「1 行目のURL」の名前で検索でき、ストーリーの操作が最後まで成功する（正常系）。"""
    # 準備・実行
    page = open_story(f"features-settings-workspacesettingsscreen--{state}")
    status = page.wait_for_function(STORY_STATUS_JS, timeout=PLAY_TIMEOUT_MS)
    # 検証
    assert cast("object", status.json_value()) == "success"
