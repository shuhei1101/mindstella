"""項目の変更履歴の 1 回分・本文の差分・書き換えのまとまり（`changes.yaml`）。

書き込みは呼ぶ側が `save_change` などに任せる。鍵も呼ぶ側が取る。
"""

from __future__ import annotations

import difflib
import json
from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict, cast

import yaml
from jsonschema import Draft202012Validator

from mindstella.shared.errors import ItemNotFoundError, SchemaMismatchError
from mindstella.shared.kinds import HISTORY_FILE, KINDS, Kind, records_root
from mindstella.shared.store import (
    CHANGES_FILE,
    SCHEMA_DIR,
    WHOLE_PATH,
    Workspace,
    as_dict,
    find_item,
    format_path,
    is_dict,
    load_yaml_text,
    read_body,
    schema_errors,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from pathlib import Path

    from mindstella.shared.record_types import Item, Settings

__all__ = [
    "CHANGES_FILE",
    "CHANGES_SCHEMA",
    "DEFAULT_HISTORY_LIMIT",
    "EXTERNAL_SUMMARY",
    "HISTORY_FILE",
    "PENDING_AI_SUMMARY",
    "SET_ID_PREFIX",
    "SUMMARY_MAX_LENGTH",
    "BodyCheckState",
    "BodyDiffHunk",
    "BodyWarning",
    "ChangeSet",
    "Changes",
    "HistoryEntry",
    "ItemHistory",
    "Pending",
    "RemovedItem",
    "SetBodyCheck",
    "WaitingBody",
    "advance_seq",
    "apply_body_diff",
    "changes_since",
    "commit_pending",
    "diff_body",
    "drop_body_waiting",
    "flush_pending",
    "history_limit",
    "load_changes",
    "load_item_history",
    "make_entry",
    "merge_item_history",
    "note_body_waiting",
    "note_pending",
    "note_removed",
    "pending_view",
    "removed_items",
    "stack_history",
    "values_at_read",
    "waiting_bodies",
]

# `SCHEMA_DIR` の下の、`changes.yaml` を検証するスキーマのファイル名
CHANGES_SCHEMA = "changes.schema.json"

# `config.yaml` に `history_limit` が無いときの回数
DEFAULT_HISTORY_LIMIT = 5

# まとまりの ID の頭の文字
SET_ID_PREFIX = "V-"

# `commit` の `summary` の前後の空白を除いた文字数の上限
SUMMARY_MAX_LENGTH = 200

# 変更の検知が外部の変更をまとめるときの説明
EXTERNAL_SUMMARY = "ほかのセッションの書き込み"

# 書き込んだ元が違う変更の前に、AI のまだまとめていない変更をまとめるときの説明
PENDING_AI_SUMMARY = "まとめる前の AI の書き換え"

# 書き込んだ元
type Writer = Literal["ai", "user", "external"]

# 変更履歴の `before` に入れない、ツールが付けるキー（本文は `body_diff` で持つ）
_NON_HISTORY_KEYS = frozenset(
    {"updated", "updated_by", "history", "history_dropped_seq", "seq", "added_seq", "body"}
)

# 前に本文が無かった回の、`before` に入れる本文のキー
BODY_KEY = "body"

# `pending_view` が、本文を変えたことを表すキーの名前
_BODY_MARKDOWN_KEY = "body_markdown"


class BodyDiffHunk(TypedDict):
    """書き換えた後の本文のある行からの並びを、前の行の並びに置き換える 1 か所。"""

    # 書き換えた後の本文の 1 始まりの行。`now` が空のときはその行の前に差し込む
    line: int
    # その行からの今の行（改行を含まない）
    now: list[str]
    # 置き換える前の行
    before: list[str]


class HistoryEntry(TypedDict):
    """項目の `history` の 1 要素。"""

    seq: int
    at: str
    # その回を書き換えた人。このキーを入れる前に追加した回は持たない
    by: NotRequired[Writer]
    # 変わったキー → 書き換える前の値。前に無かったキーは `None`
    before: dict[str, object]
    # 今の本文を前の本文へ戻す行の置き換えの並び（本文が変わったときだけ）
    body_diff: NotRequired[list[BodyDiffHunk]]


class RemovedItem(TypedDict):
    """`changes.yaml` の `pending.removed`・`sets[].removed` の 1 要素。"""

    # 削除した項目の ID
    id: str
    # 削除した項目の種類
    kind: Kind
    # 削除したときのタイトル
    title: str
    # 削除したときに振った通し番号
    seq: int
    # 削除した項目が持っていた `added_seq`（持たなければ 0）
    added_seq: int


class BodyWarning(TypedDict):
    """本文の点検が見つけた記載の警告 1 件。"""

    # 項目の ID
    id: str
    # ワークスペースの直下からのパス
    file: str
    # 1 始まりの行
    line: int
    # 内容と修正方法
    message: str


class SetBodyCheck(TypedDict):
    """記載の警告を残して強制でまとめた記録（まとまりの `body_check`）。"""

    # 強制でまとめたこと
    forced: Literal[True]
    # 残した警告（1 件以上）
    warnings: list[BodyWarning]


class WaitingBody(TypedDict):
    """`body_check.waiting` の 1 要素。"""

    # 次の `commit` で本文を点検する項目の ID
    id: str


class BodyCheckState(TypedDict):
    """`changes.yaml` の最上位の `body_check`。"""

    # 点検待ちの項目（記録した順。同じ ID は 1 件のみ）
    waiting: list[WaitingBody]


class ChangeSet(TypedDict):
    """`changes.yaml` の `sets` の 1 要素。"""

    id: str
    at: str
    summary: str
    until_seq: int
    added: list[str]
    changed: list[str]
    # 削除した項目。削除した項目が無いまとまりはキーを持たない
    removed: NotRequired[list[RemovedItem]]
    # まとめた変更の書き込んだ元。このキーを入れる前のまとまりは持たない
    by: NotRequired[Writer]
    # 強制でまとめ、記載の警告を残した場合のみ持つ
    body_check: NotRequired[SetBodyCheck]


class Pending(TypedDict):
    """`changes.yaml` の `pending`。"""

    # 追加した項目の ID（書き換えた順）
    added: list[str]
    # 変えた項目の ID（書き換えた順。追加した項目は入れない）
    changed: list[str]
    # 削除した項目（削除した順）。無ければ削除した項目なし
    removed: NotRequired[list[RemovedItem]]
    # 入っている変更の書き込んだ元。無ければ `ai`
    by: NotRequired[Literal["ai", "external"]]


class ItemHistory(TypedDict, total=False):
    """`history.yaml` の `items` の 1 行（項目の ID → 行）。全てのキーが任意。"""

    created: str
    updated: str
    # 最後に項目を追加した・値を変えた書き込んだ元
    updated_by: Writer
    # 最後に振った通し番号
    seq: int
    # 追加したときの通し番号
    added_seq: int
    # 変更履歴（新しい順）
    history: list[HistoryEntry]
    # 削除した変更履歴の通し番号の最大
    history_dropped_seq: int


class Changes(TypedDict):
    """`changes.yaml` の中身。書き換える関数は受け取ったものを書き換えず、新規のものを返却する。"""

    last_seq: int
    sets: list[ChangeSet]
    pending: Pending
    # AI が最後に読み込んだ時点。`load_changes` が前回参照した時点（無ければ changes.yaml の前のバージョンの値）で入れ、どちらも無ければキーが無い
    read_seq: NotRequired[int]
    # 点検待ちの本文。点検待ちが無ければキーを持たない
    body_check: NotRequired[BodyCheckState]


def load_changes(root: Path) -> Changes:
    """`changes.yaml` を読み込んでスキーマと突き合わせ、`read_seq` を前回参照した時点にした記録を返却する。"""
    # 前回参照した時点が履歴を読み込むため、関数の中で読み込む
    from mindstella.features.history.read_point import load_read_seq

    path = records_root(root) / CHANGES_FILE
    # ファイルが無い: まとまり 0 件・まだまとめていない変更なしとして扱う
    record: Changes = (
        _read_changes_file(path)
        if path.is_file()
        else {"last_seq": 0, "sets": [], "pending": {"added": [], "changed": []}}
    )
    read_seq = load_read_seq(root)
    # read_point.json がある: その値を使用する（無ければ changes.yaml の前のバージョンの値のまま）
    if read_seq is not None:
        record["read_seq"] = read_seq
    return record


def _read_changes_file(path: Path) -> Changes:
    """`changes.yaml` を読み込んでスキーマと突き合わせる。"""
    try:
        value: object = load_yaml_text(path.read_text(encoding="utf-8"), path=path)
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として例外を送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{CHANGES_FILE}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error
    schema = as_dict(cast("object", json.loads((SCHEMA_DIR / CHANGES_SCHEMA).read_text(encoding="utf-8"))))
    errors = sorted(
        schema_errors(Draft202012Validator(schema), value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って例外を送出する
    if errors:
        raise SchemaMismatchError(
            [
                f"{CHANGES_FILE}: {format_path(error.absolute_path)}: {error.message}"
                for error in errors
            ]
        )
    return as_changes(value)


def load_item_history(root: Path) -> dict[str, ItemHistory]:
    """`history.yaml` を読み込んで項目の ID → 行の辞書を返却する。無ければ空の辞書。"""
    path = records_root(root) / HISTORY_FILE
    # ファイルが無い: どの項目も履歴を持たない
    if not path.is_file():
        return {}
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"), path=path)
    except yaml.YAMLError as error:
        raise SchemaMismatchError([f"{HISTORY_FILE}: items"]) from error
    rows = value.get("items") if is_dict(value) else None
    # 一番上が辞書でないか、items が辞書でない
    if not is_dict(rows):
        raise SchemaMismatchError([f"{HISTORY_FILE}: items"])
    return as_item_history(rows)


def as_changes(value: object) -> Changes:
    """`changes.yaml` のスキーマの検証に合格した値を変更の記録にする。"""
    if not is_dict(value):
        msg = f"変更の記録が辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return cast("Changes", value)


def as_item_history(value: object) -> dict[str, ItemHistory]:
    """`history.yaml` の `items` の辞書を項目の ID → 行の辞書にする。行の値は書き込む前に記録のスキーマの検証が確認する。"""
    if not is_dict(value):
        msg = f"項目の履歴が辞書ではありません: {type(value).__name__}"
        raise TypeError(msg)
    return cast("dict[str, ItemHistory]", value)


def last_updated(root: Path) -> str | None:
    """`history.yaml` の行のうち最も新しい `updated` を返却する。行が無ければ `None`。何も書き込まない。"""
    stamps = [row["updated"] for row in load_item_history(root).values() if "updated" in row]
    # 日時は UTC のタイムゾーン付き ISO 8601 で統一されているので、文字列の大小で新しい方を選ぶ
    return max(stamps, default=None)


def merge_item_history(item: Item, rows: dict[str, ItemHistory]) -> dict[str, object]:
    """項目に `history.yaml` のその ID の行のキーを追加した新規の項目を返却する。行が無ければ項目のまま。"""
    row = rows.get(item.get("id", ""))
    if row is None:
        return dict(item)
    return {**item, **row}


def flush_pending(changes: Changes, by: Literal["ai", "external"], at: str) -> Changes:
    """書き込んだ元が違う変更を記録する前に、入っている変更をその書き込んだ元のまとまりにした新規の記録を返却する。"""
    current = changes["pending"].get("by", "ai")
    # 入っている変更の書き込んだ元が同じ: まとめない
    if current == by:
        return changes
    # 外部の変更は外部の変更のまとまり、AI の変更はまとめる前の AI の書き換えにする
    if current == "external":
        committed, _ = commit_pending(changes, EXTERNAL_SUMMARY, at, by="external")
    else:
        committed, _ = commit_pending(changes, PENDING_AI_SUMMARY, at, by="ai")
    return committed


def history_limit(settings: Settings) -> int:
    """設定の `history_limit` を返却する。無ければ `DEFAULT_HISTORY_LIMIT`。"""
    return int(settings.get("history_limit", DEFAULT_HISTORY_LIMIT))


def diff_body(before: str, after: str) -> list[BodyDiffHunk]:
    """書き換えた後の本文を前の本文へ戻す、行の置き換えの並びを作る。"""
    before_lines = before.splitlines()
    after_lines = after.splitlines()
    # 突き合わせの目印に何度も現れる行（空行など）を使用しない既定のまま使用する: 大きな書き換えでも長くかからない
    matcher = difflib.SequenceMatcher(None, after_lines, before_lines)
    return [
        {"line": i1 + 1, "now": after_lines[i1:i2], "before": before_lines[j1:j2]}
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def apply_body_diff(text: str, hunks: list[BodyDiffHunk]) -> str | None:
    """本文に差分を後ろの箇所から適用して前の本文にする。`now` が適用する先の行と合わなければ `None`。"""
    lines = text.splitlines()
    for hunk in sorted(hunks, key=lambda entry: entry["line"], reverse=True):
        start = hunk["line"] - 1
        end = start + len(hunk["now"])
        # 適用する先の行が今の本文の範囲を出るか、`now` と違う
        if end > len(lines) or lines[start:end] != hunk["now"]:
            return None
        lines[start:end] = hunk["before"]
    return "\n".join(lines) + "\n" if lines else ""


def make_entry(
    before_item: Item,
    after_item: Item,
    *,
    before_body: str | None,
    after_body: str | None,
    seq: int,
    at: str,
    by: Writer,
) -> HistoryEntry | None:
    """書き換える前と後の項目と本文を比べ、変わったものがあれば 1 回分を作る。"""
    keys = [
        key for key in dict.fromkeys([*before_item, *after_item]) if key not in _NON_HISTORY_KEYS
    ]
    # 値が違う・消えた・追加したキーを、書き換える前の値（前に無ければ None）で持つ
    before: dict[str, object] = {
        key: before_item.get(key)
        for key in keys
        if (key in before_item) != (key in after_item)
        or before_item.get(key) != after_item.get(key)
    }
    body_diff: list[BodyDiffHunk] = []
    if before_body is None and after_body is not None:
        # 本文を初めて追加した回
        before[BODY_KEY] = None
    elif before_body is not None and after_body is not None and before_body != after_body:
        body_diff = diff_body(before_body, after_body)
    # 前後の body の名前が違う（資料の本文の形式を替えた）回は、前の名前を持つ
    before_name = before_item.get(BODY_KEY)
    if before_name is not None and after_item.get(BODY_KEY) not in (None, before_name):
        before[BODY_KEY] = before_name
    # 変わったキーも本文も無い
    if not before and not body_diff:
        return None
    entry: HistoryEntry = {"seq": seq, "at": at, "by": by, "before": before}
    if body_diff:
        entry["body_diff"] = body_diff
    return entry


def stack_history(
    item: ItemHistory, entry: HistoryEntry | None, limit: int, *, read_seq: int | None
) -> ItemHistory:
    """項目の `history` の先頭に 1 回分を追加し、保持する回数を超えた古いものを削除して、削除した回の最大の `seq` を `history_dropped_seq` に残した新規の項目を返却する。"""
    # 保持する回数が 0: 変更履歴を持たない
    if limit == 0:
        trimmed = item.copy()
        trimmed.pop("history", None)
        trimmed.pop("history_dropped_seq", None)
        return trimmed
    # 追加するものが無い
    if entry is None:
        return item
    stacked = [entry, *item.get("history", [])]
    # 先頭から保持する回数までと、AI がまだ読み込んでいない回（`read_seq` より後）は削除しない
    kept = [
        old
        for position, old in enumerate(stacked)
        if position < limit or (read_seq is not None and old["seq"] > read_seq)
    ]
    dropped = [old for old in stacked if old not in kept]
    result = item.copy()
    result["history"] = kept
    # 削除した回があれば、その最大の seq と今の history_dropped_seq の大きい方を残す
    if dropped:
        result["history_dropped_seq"] = max(
            item.get("history_dropped_seq", 0), *(old["seq"] for old in dropped)
        )
    return result


def note_pending(
    changes: Changes,
    item_id: str,
    kind: Literal["added", "changed"],
    *,
    by: Literal["ai", "external"] = "ai",
) -> Changes:
    """まだまとめていない変更に ID を追加した新規の記録を返却する（通し番号は進めない。進めるのは `advance_seq`）。"""
    # 削除した項目の記録はそのまま引き継ぐ
    pending: Pending = {
        **changes["pending"],
        "added": list(changes["pending"]["added"]),
        "changed": list(changes["pending"]["changed"]),
    }
    pending["by"] = by
    # 追加した項目は、変えても changed に入れない。同じ ID は二度足さない
    already = item_id in pending["added"] or (kind == "changed" and item_id in pending["changed"])
    if not already:
        pending[kind].append(item_id)
    return {**changes, "pending": pending}


def note_removed(changes: Changes, removed: RemovedItem) -> Changes:
    """`pending.added`・`pending.changed` から削除した ID を除き、`pending.removed` の末尾に削除した項目を追加した新規の記録を返却する（通し番号は進めない。進めるのは `advance_seq`）。"""
    pending = changes["pending"]
    noted: Pending = {
        "added": [item_id for item_id in pending["added"] if item_id != removed["id"]],
        "changed": [item_id for item_id in pending["changed"] if item_id != removed["id"]],
        # まとめる前に追加した項目も、削除した ID を振り直さないために記録する
        "removed": [*pending.get("removed", []), removed],
    }
    if "by" in pending:
        noted["by"] = pending["by"]
    return {**changes, "pending": noted}


def removed_items(changes: Changes) -> list[RemovedItem]:
    """`sets[].removed` と `pending.removed` の記録を、削除した順（`seq` の小さい順）に並べて返却する。"""
    collected = [
        removed
        for change_set in changes["sets"]
        for removed in change_set.get("removed", [])
    ]
    collected.extend(changes["pending"].get("removed", []))
    return sorted(collected, key=lambda removed: removed["seq"])


def advance_seq(changes: Changes) -> tuple[Changes, int]:
    """`last_seq` を 1 進めた新規の記録と、振った番号を返却する。"""
    seq = changes["last_seq"] + 1
    return {**changes, "last_seq": seq}, seq


def waiting_bodies(changes: Changes) -> list[str]:
    """点検待ちの項目の ID を、記録した順に返却する。"""
    state = changes.get("body_check")
    return [] if state is None else [entry["id"] for entry in state["waiting"]]


def note_body_waiting(changes: Changes, item_id: str) -> Changes:
    """点検待ちの末尾に ID を追加した新規の記録を返却する（既にあれば受け取った記録のまま）。"""
    waiting = waiting_bodies(changes)
    return changes if item_id in waiting else _with_body_waiting(changes, [*waiting, item_id])


def drop_body_waiting(changes: Changes, item_ids: Collection[str]) -> Changes:
    """点検待ちから ID を削除した新規の記録を返却する。"""
    return _with_body_waiting(
        changes, [item_id for item_id in waiting_bodies(changes) if item_id not in item_ids]
    )


def _with_body_waiting(changes: Changes, item_ids: list[str]) -> Changes:
    """点検待ちを置き換えた新規の記録を返却する（空なら `body_check` をキーごと除く）。"""
    replaced = changes.copy()
    replaced.pop("body_check", None)
    if item_ids:
        replaced["body_check"] = {"waiting": [{"id": item_id} for item_id in item_ids]}
    return replaced


def commit_pending(
    changes: Changes,
    summary: str,
    at: str,
    *,
    by: Writer = "ai",
    body_check: SetBodyCheck | None = None,
) -> tuple[Changes, ChangeSet | None]:
    """まだまとめていない変更を 1 つのまとまりにした新規の記録と、追加したまとまりを返却する。"""
    pending = changes["pending"]
    pending_removed = pending.get("removed", [])
    # まとめるものも、強制でまとめた記録も無い
    if not pending["added"] and not pending["changed"] and not pending_removed and body_check is None:
        return changes, None
    numbers = [int(entry["id"].removeprefix(SET_ID_PREFIX)) for entry in changes["sets"]]
    change_set: ChangeSet = {
        "id": f"{SET_ID_PREFIX}{max(numbers, default=0) + 1}",
        "at": at,
        "summary": summary,
        "until_seq": changes["last_seq"],
        "added": list(pending["added"]),
        "changed": list(pending["changed"]),
    }
    # 削除した項目があるときだけ、まとまりにコピーする
    if pending_removed:
        change_set["removed"] = list(pending_removed)
    change_set["by"] = by
    # 記載の警告を残した場合のみ、強制でまとめたことを記録する
    if body_check is not None:
        change_set["body_check"] = body_check
    committed: Changes = {
        **changes,
        "sets": [change_set, *changes["sets"]],
        "pending": {"added": [], "changed": []},
    }
    return committed, change_set


def pending_view(workspace: Workspace, changes: Changes) -> dict[str, object]:
    """まだまとめていない項目を、タイトルと変えたキーつきで返却し、削除した項目も並べる（`pending` のツールの結果の構造）。"""
    sets = changes["sets"]
    rows = load_item_history(workspace.root)
    # 最後のまとまりより後の変更履歴だけが、まだまとめていない分
    floor = sets[0]["until_seq"] if sets else 0
    added = [
        {"id": item_id, "title": item["title"]}
        for item_id, item in _existing_items(workspace, changes["pending"]["added"])
    ]
    changed: list[dict[str, object]] = []
    for item_id, item in _existing_items(workspace, changes["pending"]["changed"]):
        keys: list[str] = []
        for entry in rows.get(item_id, {}).get("history", []):
            if entry["seq"] <= floor:
                continue
            keys.extend(entry["before"])
            # 本文を変えた回は、本文のキーも並べる
            if "body_diff" in entry:
                keys.append(_BODY_MARKDOWN_KEY)
        changed.append({"id": item_id, "title": item["title"], "keys": list(dict.fromkeys(keys))})
    removed = [
        {"id": entry["id"], "kind": entry["kind"], "title": entry["title"]}
        for entry in changes["pending"].get("removed", [])
    ]
    return {"added": added, "changed": changed, "removed": removed}


def values_at_read(
    item: Mapping[str, object], history: list[HistoryEntry], body: str | None, read_seq: int
) -> tuple[dict[str, object], list[BodyDiffHunk] | None]:
    """読み込んだ時点より後に変わったキーの読み込んだ時点の値と、今の本文を読み込んだ時点の本文へ戻す差分を、項目の変更履歴（新しい順）から組み立てる。"""
    # 読み込んだ時点より後の回（新しい順）
    entries = [entry for entry in history if entry["seq"] > read_seq]
    before: dict[str, object] = {}
    # 新しい回から重ね、同じキーは古い回の値で上書きする（最も古い回の値が読み込んだ時点の値）
    for entry in entries:
        before.update(entry["before"])
    # 今の項目と同じ値に戻っているキーは、変わっていないので返却しない
    before = {key: value for key, value in before.items() if item.get(key) != value}
    body_diff: list[BodyDiffHunk] | None = None
    if body is not None:
        text: str | None = body
        # 本文を変えた回を新しい順に適用して、読み込んだ時点の本文を作る
        for entry in entries:
            if text is not None and "body_diff" in entry:
                text = apply_body_diff(text, entry["body_diff"])
        # 作れて、今の本文と違うときだけ差分にする
        if text is not None and text != body:
            body_diff = diff_body(text, body)
    return before, body_diff


def changes_since(workspace: Workspace, changes: Changes) -> dict[str, object]:
    """AI が最後に読み込んだ時点より後に追加した・変えた・削除した項目を、`changes_since_read` の結果の構造に並べる。"""
    read_seq = changes.get("read_seq")
    # 読み込んだ時点の記録が無い: 差分を返却しない
    if read_seq is None:
        return {
            "had_read_point": False,
            "read_seq": None,
            "until_seq": changes["last_seq"],
            "added": [],
            "changed": [],
            "removed": [],
        }
    limit = history_limit(workspace.settings)
    rows = load_item_history(workspace.root)
    added: list[dict[str, object]] = []
    changed: list[dict[str, object]] = []
    for kind in KINDS:
        for item in workspace.items[kind]:
            row = rows.get(item["id"], {})
            # 読み込んだ時点より後に追加した項目
            if row.get("added_seq", 0) > read_seq:
                added.append(
                    {
                        "id": item["id"],
                        "kind": kind,
                        "title": item["title"],
                        "updated_by": row.get("updated_by"),
                    }
                )
                continue
            # 読み込んだ時点より後に変えていない項目
            if row.get("seq", 0) <= read_seq:
                continue
            item_history = row.get("history", [])
            before: dict[str, object] | None = None
            body_diff: list[BodyDiffHunk] | None = None
            # 保持する回数が 0 のときは変更履歴が無いので、前の値を組み立てない
            if limit > 0:
                name = item.get("body")
                body = read_body(workspace, name) if isinstance(name, str) else None
                before, body_diff = values_at_read(item, item_history, body, read_seq)
                # 変わったキーも本文の差分も残らない項目は返却しない
                if not before and body_diff is None:
                    continue
            changed.append(
                {
                    "id": item["id"],
                    "kind": kind,
                    "title": item["title"],
                    "updated_by": row.get("updated_by"),
                    "by": _editors_since(item_history, read_seq) if limit > 0 else [],
                    "before": before,
                    "body_diff": body_diff,
                }
            )
    # 読み込んだ時点に有って、後で削除した項目（読み込んだ後に追加して削除した項目は、読み込んだ時点にも今にも無いので返却しない）
    removed = [
        {"id": entry["id"], "kind": entry["kind"], "title": entry["title"]}
        for entry in removed_items(changes)
        if entry["seq"] > read_seq and entry["added_seq"] <= read_seq
    ]
    return {
        "had_read_point": True,
        "read_seq": read_seq,
        "until_seq": changes["last_seq"],
        "added": added,
        "changed": changed,
        "removed": removed,
    }


def _editors_since(history: list[HistoryEntry], read_seq: int) -> list[str]:
    """読み込んだ時点より後の変更履歴の回を書き換えた人を、重なりなく `user`・`external`・`ai` の順で返却する（`by` を持たない回は数えない）。"""
    editors = {
        entry["by"]
        for entry in history
        if entry["seq"] > read_seq and "by" in entry
    }
    return [editor for editor in ("user", "external", "ai") if editor in editors]


def _existing_items(workspace: Workspace, ids: list[str]) -> list[tuple[str, Item]]:
    """ID の並びのうち、ワークスペースに項目があるものを、ID と項目の組にする。"""
    found: list[tuple[str, Item]] = []
    for item_id in ids:
        try:
            found.append((item_id, find_item(workspace, item_id).item))
        except ItemNotFoundError:
            # 消えた項目は並べない（点検が参照切れとして通知する）
            continue
    return found
