"""押せる要素のカーソルを確認する結合テストが、プレビューと部品のストーリーで共有する、計算後の `cursor` の集め方。"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple, cast

from json_values import as_dicts, as_str

if TYPE_CHECKING:
    from playwright.sync_api import Locator

__all__ = ["PressableCursors", "pressable_cursors"]

# 描いている押せる要素の、押せるか（`enabled`・`disabled`）と計算後の `cursor` を返却する。
# `label` はラジオボタン・チェックボックスを持つもののみを対象にする。画面から隠した入力（1px 以下）と mdmark が描くボタンは除く
PRESSABLE_CURSORS_JS = """(root) => {
  const pressable = [
    "button", "a[href]", "summary", "select", "label",
    "input[type=radio]", "input[type=checkbox]", "input[type=range]",
    "[role=button]", "[role=option]", "[role=menuitem]", "[role=tab]", "[role=switch]",
  ].join(",");
  return [...root.querySelectorAll(pressable)].flatMap((element) => {
    const box = element.getBoundingClientRect();
    if (box.width <= 1 || box.height <= 1) return [];
    if (element.matches('[class^="mdmark-"]')) return [];
    const control = element.matches("label") ? element.control : element;
    if (element.matches("label") && !control?.matches("[type=radio], [type=checkbox]")) return [];
    const disabled = control.matches(":disabled") || element.closest("[aria-disabled=true]") !== null;
    return [{ state: disabled ? "disabled" : "enabled", cursor: getComputedStyle(element).cursor }];
  });
}"""


class PressableCursors(NamedTuple):
    """押せる間の要素と、押せない間の要素の、計算後の `cursor` の種類。"""

    enabled: set[str]
    disabled: set[str]


def pressable_cursors(root: Locator) -> PressableCursors:
    """引数の範囲の中で描いている押せる要素の、計算後の `cursor` の種類を、押せるかで分けて返却する。"""
    rows = as_dicts(cast("object", root.evaluate(PRESSABLE_CURSORS_JS)))
    return PressableCursors(
        enabled={as_str(row["cursor"]) for row in rows if row["state"] == "enabled"},
        disabled={as_str(row["cursor"]) for row in rows if row["state"] == "disabled"},
    )
