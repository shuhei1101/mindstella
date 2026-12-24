"""編集・保存待ちの画面の結合テストが共有する値と、操作・読み取りの関数。"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast
from uuid import uuid4

import yaml

from json_values import as_dict, as_dicts, as_str
from workspace_fixtures import RECORD_DIR, MakeEdit, MakeItem

if TYPE_CHECKING:
    from pathlib import Path

    from playwright.sync_api import Page

__all__ = [
    "ADDED_ITEM",
    "ADD_BUTTON",
    "ADD_PANEL",
    "ADD_TITLE_INPUT",
    "AI_UPDATED",
    "DETAIL_PANEL",
    "PENDING_BUTTON",
    "PENDING_PANEL",
    "SAVE_BUTTON",
    "SAVE_PATTERN",
    "SETTLE_MS",
    "STALE_BASE",
    "TAB_PRESS_LIMIT",
    "added_edit",
    "assert_topbar_pending",
    "block_by_saving",
    "edit_edits",
    "edit_items",
    "item_marks",
    "open_pending",
    "reached_by_tab",
    "read_edits_file",
    "read_items_file",
    "start_add",
    "wait_edits_match",
    "wait_no_saved_edits",
    "wait_saved_edit",
]

# トップバーの保存待ちのボタン
PENDING_BUTTON = "header.topbar button.pending-btn"

# 保存待ちのパネル
PENDING_PANEL = "aside.pending-panel"

# 保存待ちのパネルの「まとめて保存する」
SAVE_BUTTON = f"{PENDING_PANEL} button.pe-save"

# 種類ごとの画面の「項目を追加」
ADD_BUTTON = "button.pe-add"

# 項目を追加する入力のパネル
ADD_PANEL = "aside.pe-add-panel"

# 詳細パネル
DETAIL_PANEL = "aside.panel"

# 保存の要求のパターン
SAVE_PATTERN = "**/api/edits/save"

# Tab キーで届くかを確認するときに押す回数の上限
TAB_PRESS_LIMIT = 120


def open_pending(page: Page) -> None:
    """トップバーの保存待ちのボタンを押して、パネルが開くのを待つ。"""
    page.click(PENDING_BUTTON)
    page.wait_for_selector(PENDING_PANEL)


# 保存待ちの編集（開いた画面のワークスペースの経路の api/edits）の items が条件に合ったかを読み込む判定を組み立てる。{match} には (items, arg) => 真偽 の関数を入れる。
# wait_for_function は返った Promise を真として扱うため、読み込みに行った結果を window に配置し、次に呼ばれたときに返却する。
# 前の待ちの読み取りが後から届いても今の待ちの結果と取り違えないよう、結果に待ちごとの token を添えて比べる
EDITS_MATCH_JS = """({{token, arg}}) => {{
  const match = {match};
  fetch(location.pathname.split('/').slice(0, 3).join('/') + '/api/edits').then(r => r.json()).then(d => {{ window.editsMatch = {{token, found: match(d.items, arg)}}; }});
  return window.editsMatch?.token === token && window.editsMatch.found;
}}"""

# 指したキーの編集が値つきで溜まったか。値はキーの並びによらず比べる。
# wait_for_function は値が None の引数のキーを引き渡さないため、無いキーと値が null のキーは同じとして比べる
SAVED_EDIT_MATCH_JS = """(items, {op, key, value}) => {
  const canon = (v) => JSON.stringify(v, (_, x) =>
    x && typeof x === 'object' && !Array.isArray(x)
      ? Object.fromEntries(Object.keys(x).filter(k => x[k] != null).sort().map(k => [k, x[k]])) : x);
  return items.some(e => e.key === key && (op === undefined || e.op === op) && canon(e.value) === canon(value ?? null));
}"""

# 保存待ちの編集が空になったか
NO_SAVED_EDITS_MATCH_JS = "(items) => items.length === 0"


def wait_edits_match(page: Page, match_js: str, arg: object = None) -> None:
    """保存待ちの編集（/api/edits）の items が、(items, arg) => 真偽 の判定 match_js に合うのを待つ。"""
    page.wait_for_function(
        EDITS_MATCH_JS.format(match=match_js), arg={"token": uuid4().hex, "arg": arg}, timeout=SETTLE_MS
    )


def wait_saved_edit(page: Page, key: str, value: object, op: str | None = None) -> None:
    """保存待ちの編集（/api/edits）に、キーの編集が値つきで溜まるのを待つ。"""
    wait_edits_match(page, SAVED_EDIT_MATCH_JS, {"op": op, "key": key, "value": value})


def wait_no_saved_edits(page: Page) -> None:
    """保存待ちの編集（/api/edits）が空になるのを待つ。"""
    wait_edits_match(page, NO_SAVED_EDITS_MATCH_JS)


def read_edits_file(root: Path) -> dict[str, object]:
    """ワークスペースの edits.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "edits.yaml").read_text(encoding="utf-8"))))


def read_items_file(root: Path, file_name: str) -> list[dict[str, object]]:
    """種類ごとの YAML の項目の並びを読み込む。"""
    return as_dicts(as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / file_name).read_text(encoding="utf-8"))))["items"])


def read_history_file(root: Path) -> dict[str, dict[str, object]]:
    """`history.yaml` の項目の行（ID → 作成日時・更新日時・編集した人・変更履歴）を読み込む。"""
    return cast("dict[str, dict[str, object]]", as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "history.yaml").read_text(encoding="utf-8"))))["items"])


def added_edit(
    make_edit: MakeEdit, edit_id: str, temp: str, kind: str, **value: object
) -> dict[str, object]:
    """項目を追加する保存待ちの編集（`item-add`）を作る。`value` は追加する項目のキーと値。"""
    return make_edit(
        edit_id, target=temp, op="item-add", key=kind, value=value, before=None, base=None
    )


def reached_by_tab(page: Page, *selectors: str) -> list[str]:
    """ページの先頭から Tab キーを押していき、フォーカスが該当した要素のうち引き渡したセレクターに合うものを、該当した順に返却する。"""
    page.evaluate("document.activeElement instanceof HTMLElement && document.activeElement.blur()")
    reached: list[str] = []
    for _ in range(TAB_PRESS_LIMIT):
        page.keyboard.press("Tab")
        for selector in selectors:
            if selector not in reached and cast("object", page.evaluate(
                "selector => document.activeElement?.matches(selector) === true", selector
            )):
                reached.append(selector)
        if len(reached) == len(selectors):
            break
    return reached


# 一覧の「項目を追加」で追加する項目の入力（追加の入力のパネルの最初の入力欄）
ADD_TITLE_INPUT = f"{ADD_PANEL} [data-first]"

# 追加する項目（ID を持たない）の要素のマーカー
ADDED_ITEM = "[data-new-id]"

# 一覧の保存待ちのマーカーを保存待ちの編集から作るための、AI が溜めた後に書き換えた日時と溜めたときの更新日時
AI_UPDATED = "2026-10-05T01:00:00+00:00"
STALE_BASE = "2026-09-01T00:00:00+00:00"

# 保存を待つ上限ミリ秒
SETTLE_MS = 10_000


def item_marks(page: Page, scope: str) -> dict[str, dict[str, object]]:
    """`scope` の項目の要素にある保存待ちのマーカーを、項目の ID → マーカーの種類・文字・マーカーだけか・title にして返却する。

    `scope` は項目の要素（`data-id` か `data-node` を持つ）を引くセレクター。マーカーを持たない要素は含めない。
    """
    return cast("dict[str, dict[str, object]]", cast("object", page.evaluate(
        """scope => Object.fromEntries(
            [...document.querySelectorAll(scope)]
                .map(node => [node.dataset.id ?? node.dataset.node, node.querySelector('.pm')])
                .filter(([, mark]) => mark !== null)
                .map(([id, mark]) => [id, {
                    kind: [...mark.classList].find(name => /^pm-(pending|remove|blocked)$/.test(name)).slice(3),
                    text: mark.textContent.trim(),
                    compact: mark.classList.contains('pm-compact'),
                    title: mark.title,
                }])
        )""",
        scope,
    )))


def block_by_saving(page: Page) -> None:
    """保存待ちのパネルから保存して、書き込めない編集がある旨を出させ、パネルを閉じる（異常系の準備）。"""
    open_pending(page)
    page.click(SAVE_BUTTON)
    page.wait_for_selector(f"{PENDING_PANEL} .pe-alert", timeout=SETTLE_MS)
    page.get_by_role("button", name="保存待ちの編集を閉じる").click()
    page.wait_for_selector(PENDING_PANEL, state="detached")


def start_add(page: Page, title: str) -> None:
    """「項目を追加」を押し、追加の入力にタイトルを書き込んで離れ、保存待ちに溜まるのを待つ。"""
    page.click(ADD_BUTTON)
    page.wait_for_selector(ADD_PANEL)
    page.locator(ADD_TITLE_INPUT).fill(title)
    page.locator(ADD_TITLE_INPUT).blur()
    page.wait_for_selector(f"{PENDING_BUTTON} .count", timeout=SETTLE_MS)


def edit_items(make_item: MakeItem, prefix: str) -> tuple[dict[str, object], ...]:
    """書き換える `{prefix}-1`・削除する `{prefix}-2`・溜めた後に AI が書き換えて書き込めなくなる `{prefix}-3` を返却する。"""
    return (
        make_item(f"{prefix}-1", title="書き換える項目"),
        make_item(f"{prefix}-2", title="消す項目"),
        make_item(f"{prefix}-3", title="書き込めない項目", updated=AI_UPDATED),
    )


def edit_edits(make_edit: MakeEdit, prefix: str) -> tuple[dict[str, object], ...]:
    """`edit_items` の `{prefix}-1` のタイトルの書き換え・`{prefix}-2` の削除・`{prefix}-3` のタイトルの書き換え（溜めた後に書き換わった）を返却する。"""
    return (
        make_edit("E-1", target=f"{prefix}-1", key="title", value="書き換えた題", before="書き換える項目"),
        make_edit("E-2", target=f"{prefix}-2", op="item-remove", key=None, value=None, before=None),
        make_edit(
            "E-3",
            target=f"{prefix}-3",
            key="title",
            value="別の題",
            before="書き込めない項目",
            base=STALE_BASE,
        ),
    )


def assert_topbar_pending(page: Page) -> None:
    """トップバーの保存待ちのボタンが、件数・開閉・書き込めない編集の有無を出すことを確認する（3 件を溜めた画面で呼ぶ）。"""
    button = page.locator(PENDING_BUTTON)
    # 溜めた 3 件
    assert button.get_attribute("aria-label") == "保存待ち（3 件）"
    assert button.locator(".count").inner_text() == "3"
    assert button.get_attribute("aria-expanded") == "false"
    assert "blocked" not in as_str(button.get_attribute("class"))
    # 押すとパネルが開き、もう一度押すと閉じる
    page.click(PENDING_BUTTON)
    page.wait_for_selector(PENDING_PANEL)
    assert button.get_attribute("aria-expanded") == "true"
    page.click(PENDING_BUTTON)
    page.wait_for_selector(PENDING_PANEL, state="detached")
    assert button.get_attribute("aria-expanded") == "false"
    # 直前の保存で書き込めなかった編集が残ると、件数の横のマーカーを警告にする
    block_by_saving(page)
    assert button.get_attribute("aria-label") == "保存待ち（3 件・書き込めない編集あり）"
    assert "blocked" in as_str(button.get_attribute("class"))
