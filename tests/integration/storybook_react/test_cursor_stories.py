"""押せる要素のカーソル（モジュール構成『プレビュー / React』の補足「カーソル」）の、部品のストーリーでの結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from integration.cursor_helpers import pressable_cursors

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 押せる要素を持つストーリー
PRESSABLE_STORIES = (
    "app-previewshell-pendingeditspanel--many",
    "app-previewshell-threadpanel--open",
    "comments-threadpost--ai-post",
    "comments-threadpost--change-set-link",
    "comments-threadrow--list",
    "features-detail-detailpanelscreen--decided",
    "features-docs-docsscreen--board",
    "features-docs-docsscreen--many",
    "features-settings-workspacesettingsscreen--switch-opened",
    "shared-chipsinput--main-toggle",
    "shared-diffminimap--kinds",
    "shared-docexportmenu--choose",
    "shared-favoritetoggle--on",
    "shared-filterchips--tag-expr",
    "shared-filterdrawer--presets",
    "shared-filterdrawer--tag-detail",
    "shared-historydialog--many",
    "shared-htmlbodydiff--rendered",
    "shared-markdownbody--external-link",
    "shared-markdownbody--file-tree",
    "shared-markdownbody--media-blocked",
    "shared-markdownbody--sections",
    "shared-recordtext--heading-links",
    "shared-segmentedbuttons--filled",
    "shared-selectioncomment--above",
    "shared-table--columns-popover",
    "shared-table--selectable-tags",
    "shared-termtip--few",
    "shared-topbar--diff-on",
    "shared-topbar--refresh",
    "shared-topbar--voice-recording",
)

# 押せない要素を持つストーリーと、押せない間のカーソル
UNPRESSABLE_STORIES = [
    pytest.param("app-previewshell-pendingeditspanel--many", {"default"}, id="select"),
    pytest.param("shared-chipsinput--main-toggle-disabled", {"default"}, id="chips"),
    pytest.param("shared-docexportmenu--busy", {"default"}, id="export-menu"),
    pytest.param("shared-favoritetoggle--disabled", {"default"}, id="favorite"),
    pytest.param("shared-filterdrawer--tag-detail", {"not-allowed"}, id="filter-choice"),
    pytest.param("shared-presetsave--no-tag-condition", {"not-allowed"}, id="preset-save"),
    pytest.param("shared-table--columns-popover", {"default", "not-allowed"}, id="table-columns"),
    pytest.param("shared-topbar--refreshing", {"default"}, id="refresh"),
]


@pytest.mark.parametrize("story", PRESSABLE_STORIES)
def test_pressable(open_story: OpenStory, story: str) -> None:
    """押せる要素のカーソルは、テーマの `cursorType` の `pointer` にする（正常系）。"""
    # 準備・実行（本文の押せる要素は、描画ライブラリの読み込みの後に描かれるため、出るまで待つ）
    page = open_story(story)
    page.locator("button:visible, a[href]:visible, summary:visible, label:visible").first.wait_for()
    # 検証
    assert pressable_cursors(page.locator("body")).enabled == {"pointer"}


@pytest.mark.parametrize(("story", "cursors"), UNPRESSABLE_STORIES)
def test_unpressable(open_story: OpenStory, story: str, cursors: set[str]) -> None:
    """押せない間の要素のカーソルは、`default` か、指定済みの `not-allowed` にする（正常系）。"""
    # 準備・実行
    page = open_story(story)
    # 検証
    assert pressable_cursors(page.locator("body")).disabled == cursors


def test_pressable_when_sortable(open_story: OpenStory) -> None:
    """表示の設定は、並べ替えのつまみのみを `grab` にし、ほかの押せる要素を `pointer` にする（正常系）。"""
    # 準備・実行
    page = open_story("settings-settingspanel--default")
    # 検証
    assert pressable_cursors(page.locator("body")).enabled == {"pointer", "grab"}
    assert pressable_cursors(page.locator("label").first.locator("xpath=..")).enabled == {"pointer"}
