"""部品設計『アイコン.tsx』の状態（React の Storybook のストーリー）の結合テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from json_values import as_dict, as_dicts, as_float, as_list

if TYPE_CHECKING:
    from .storybook_react_fixture_types import OpenStory

# 一覧のアイコンの名前・大きさ・読み上げの扱い・線の太さと端の形状を読み込む
READ_ICONS_SCRIPT = """() => [...document.querySelectorAll('#storybook-root li')].map((row) => ({
  name: row.querySelector('code').textContent,
  widths: [...row.querySelectorAll('svg')].map((svg) => svg.getBoundingClientRect().width),
  hidden: [...row.querySelectorAll('svg')].every((svg) => svg.getAttribute('aria-hidden') === 'true'),
  strokes: [...row.querySelectorAll('svg')].map((svg) => [svg.getAttribute('stroke-width'), svg.getAttribute('stroke-linecap')].join(' ')),
  shapes: row.querySelector('svg').childElementCount,
}))"""

# 部品設計の引数 `name` の全ての値
ICON_NAMES = ["spin", "board", "back", "hash", "star", "code", "graph", "cards", "table", "plus", "minus", "changed", "bubble", "main", "mainOff", "trash", "check", "edit", "expand", "shrink", "copy", "download", "cols", "updown", "pin", "pin-off", "keep", "lock", "unlock", "save", "undo", "arrow", "chain", "link", "search", "sun", "moon", "x", "locate", "chev", "filter", "layers", "rule", "imported", "history", "refresh", "comment", "mic", "sliders", "offline", "alert", "pause", "waiting", "keyboard", "power-off", "unknown", "up", "down", "grip", "home", "decision", "task", "research", "doc", "term", "note", "log"]


def test_all(open_story: OpenStory, page_errors: list[str]) -> None:
    """全てのアイコンを 16px と 32px で名前とともに並べ、読み上げから除外し、線の太さと端の形状を統一する（正常系）。"""
    # 準備・実行
    page = open_story("shared-icon--all")
    # 検証
    icons = as_dicts(cast("object", page.evaluate(READ_ICONS_SCRIPT)))
    assert [icon["name"] for icon in icons] == ICON_NAMES
    assert {tuple(as_list(as_dict(icon)["widths"])) for icon in icons} == {(16, 32)}
    assert all(as_dict(icon)["hidden"] for icon in icons)
    assert {stroke for icon in icons for stroke in as_list(as_dict(icon)["strokes"])} == {"1.75 round"}
    assert all(as_float(as_dict(icon)["shapes"]) > 0 for icon in icons)
    assert page_errors == []
