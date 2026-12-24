"""ストーリーの操作（`play`）を持つ全てのストーリーの結合テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

import pytest

from json_values import as_dict, as_strs

from .conftest import STORYBOOK_REACT_STATIC_DIR
from .story_play_helpers import assert_play_succeeded

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from .storybook_react_fixture_types import OpenStory

# Storybook が、操作を持つストーリーに付けるタグ
PLAY_TAG = "play-fn"

# 開く画面の幅。狭い幅と広い幅で、出る要素が変わる
WIDTHS = (1280, 390)


def _story_ids_with_play() -> list[str]:
    """ビルドの出力の一覧から、操作を持つストーリーの id を返却する。出力が無い場合は空にし、ほかのテストの収集を止めない。"""
    index_file = STORYBOOK_REACT_STATIC_DIR / "index.json"
    if not index_file.is_file():
        return []
    index = as_dict(cast("object", json.loads(index_file.read_text(encoding="utf-8"))))
    return [story_id for story_id, entry in as_dict(index["entries"]).items() if PLAY_TAG in as_strs(as_dict(entry)["tags"])]


# 操作を持つ全てのストーリーの id
STORY_IDS = _story_ids_with_play()


def test_play_targets() -> None:
    """操作を持つストーリーが、ビルドの出力の一覧で 1 件以上見つかる（正常系）。"""
    # 検証（対象が 0 件の場合、操作のテストは失敗せずに skip になる）
    assert STORY_IDS, f"`{PLAY_TAG}` のタグを持つストーリーがありません。`npm run build-storybook-react` の出力の index.json を確認してください"


@pytest.mark.parametrize("width", WIDTHS)
@pytest.mark.parametrize("story_id", STORY_IDS)
def test_play(open_story: OpenStory, page: Page, story_id: str, width: int) -> None:
    """ストーリーの操作が、開いた幅によらず最後まで成功する（正常系）。"""
    # 準備（操作は描いた直後に始まるため、開く前に幅を変える）
    page.set_viewport_size({"width": width, "height": 844})
    # 実行
    open_story(story_id)
    # 検証
    assert_play_succeeded(page)
