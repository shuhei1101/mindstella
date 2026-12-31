"""依存をたどって、影響と着手できる検討事項を出す（読み込むだけで、ファイルを書き込まない）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, cast

from mindstella.shared.kinds import KINDS, Kind, id_number, kind_of_id, status_with, statuses_with
from mindstella.shared.record_types import Item
from mindstella.shared.store import (
    Workspace,
    find_item,
    is_dict,
    is_list,
    related_ids,
    unchecked_items,
)

# 種類 → 参照先から参照元へ逆向きにたどる関連の種類
IMPACT_KEYS: dict[Kind, tuple[str, ...]] = {
    kind: tuple(spec.relations) for kind, spec in KINDS.items() if spec.relations
}

# ID → 項目の種類と中身
type _ItemIndex = dict[str, tuple[Kind, Item]]

# 影響をたどるキー
type _ImpactKey = Literal["depends_on", "parent", "for"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Affected:
    """影響の洗い出しの出力の `affected[]` の 1 行。"""

    id: str
    title: str
    status: str
    # 起点とこの項目の間にある項目の ID
    via: list[str]
    # 直前の項目とつなぐキー
    key: _ImpactKey


def build_reverse_edges(workspace: Workspace) -> dict[str, list[tuple[str, str]]]:
    """参照先の ID → それを参照する項目とキーの並びを作る。"""
    edges: dict[str, list[tuple[str, str]]] = {}
    for kind, keys in IMPACT_KEYS.items():
        for item in unchecked_items(workspace.items[kind]):
            item_id = item.get("id")
            related = item.get("related")
            # 参照元の並びはファイルの並び、同じ項目の中は related の並び
            for entry in related if is_list(related) else []:
                if not is_dict(entry):
                    continue
                to = entry.get("to")
                related_type = entry.get("type")
                if (
                    isinstance(to, str)
                    and isinstance(item_id, str)
                    and isinstance(related_type, str)
                    and related_type in keys
                ):
                    edges.setdefault(to, []).append((item_id, related_type))
    return edges


def trace_impact(workspace: Workspace, start_id: str) -> list[Affected]:
    """起点から逆向きの参照を幅優先でたどり、影響を受ける項目を近い順に返却する。"""
    # 起点があるか確認する
    find_item(workspace, start_id)
    edges = build_reverse_edges(workspace)
    index = _index_items(workspace)
    # 起点から各項目までの途中の項目の ID（最初に届いた経路）
    via_of: dict[str, list[str]] = {start_id: []}
    visited = {start_id}
    frontier = [start_id]
    affected: list[Affected] = []
    while frontier:
        # 同じ距離で初めて届いた項目と、その直前の項目・キー
        found: dict[str, tuple[str, str]] = {}
        for current in frontier:
            for ref_id, key in edges.get(current, []):
                # 一度出た項目・ワークスペースに無い項目はたどらない
                if ref_id in visited or ref_id in found or ref_id not in index:
                    continue
                found[ref_id] = (current, key)
        # 同じ距離の中は ID の順に並べる
        frontier = sorted(found, key=_order_key)
        for node in frontier:
            parent, key = found[node]
            via_of[node] = [] if parent == start_id else [*via_of[parent], parent]
            item = index[node][1]
            affected.append(
                Affected(
                    id=node,
                    title=str(item.get("title", "")),
                    status=str(item.get("status", "")),
                    via=via_of[node],
                    key=cast("_ImpactKey", key),
                )
            )
        visited.update(found)
    return affected


def is_settled(kind: Kind, item: Item | None) -> bool:
    """項目の状態がその種類の決着に該当するか。無い項目（None）は未完了として偽を返却する。"""
    if item is None:
        return False
    return item.get("status") in statuses_with(kind, "settled")


def list_ready(workspace: Workspace) -> list[str]:
    """前提が全て決着した未決定の検討事項の ID を、連番の小さい順に返却する。"""
    index = _index_items(workspace)
    ready = [
        item["id"]
        for item in workspace.items["decisions"]
        # 未決定で、前提（depends_on）が全て決着しているもの（無い ID は未完了）
        if item.get("status") == status_with("decisions", "undecided")
        and all(_is_id_settled(index, dep) for dep in related_ids(item, "depends_on"))
    ]
    return sorted(ready, key=id_number)


def _index_items(workspace: Workspace) -> _ItemIndex:
    """ID → 項目の種類と中身の引き当て表を作る。"""
    index: _ItemIndex = {}
    for kind in KINDS:
        items = workspace.items[kind]
        # 読み込んだ項目の ID は検証の前の値なので、文字列でない ID の項目を入れない
        for record, item in zip(unchecked_items(items), items, strict=True):
            item_id = record.get("id")
            if isinstance(item_id, str):
                index[item_id] = (kind, item)
    return index


def _is_id_settled(index: _ItemIndex, item_id: str) -> bool:
    """ID の項目が決着しているか。ワークスペースに無い ID は未完了として扱う。"""
    entry = index.get(item_id)
    return entry is not None and is_settled(entry[0], entry[1])


def _order_key(item_id: str) -> tuple[int, int]:
    """種類の順（D・T・R・A・G・N・L）→ 連番の順に並べるためのキーを返却する。"""
    kind = kind_of_id(item_id)
    kind_rank = list(KINDS).index(kind) if kind is not None else len(KINDS)
    return (kind_rank, id_number(item_id))
