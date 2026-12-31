"""項目の追加・更新と検討事項の案の書き換えを、書き込む前にメモリの上の並びへ適用し、変更履歴と通し番号とまとまりを更新する（ファイルへは書き込まない）。"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.history.history import (
    Changes,
    ItemHistory,
    Writer,
    advance_seq,
    history_limit,
    make_entry,
    note_pending,
    removed_items,
    stack_history,
)
from mindstella.features.records.ids import reserve_ids
from mindstella.shared.errors import (
    AdoptedOptionError,
    ArgumentError,
    LastOptionError,
    OptionExistsError,
    OptionNotFoundError,
    SchemaMismatchError,
)
from mindstella.shared.kinds import (
    BODY_REF_PREFIX,
    EDITOR,
    KINDS,
    RECORD_DIR,
    Kind,
    status_with,
    workspace_path,
)
from mindstella.shared.store import (
    OPTIONS_OPTIONAL_STATUSES,
    BodyWrite,
    NowFn,
    Workspace,
    as_item,
    as_option,
    find_item,
    is_dict,
    now_utc,
    read_body,
)
from mindstella.shared.tag_text import compact_tags

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mindstella.shared.record_types import DecisionItem, DecisionOption, DecisionStatus, Item

# `item` で引き渡させないキー（`body` 以外は `history.yaml` に持つキー）
RESERVED_KEYS = (
    "id",
    "created",
    "updated",
    "updated_by",
    "body",
    "history",
    "history_dropped_seq",
    "seq",
    "added_seq",
)

# `item` で本文の Markdown を引き渡すキー（YAML には残さない）
BODY_INPUT_KEY = "body_markdown"

# `item` で資料の HTML の本文を引き渡すキー（YAML には残さない）
HTML_BODY_INPUT_KEY = "body_html"

# HTML の本文を持てる種類
_HTML_BODY_KIND: Kind = "docs"

# `item` で引き渡す本文のキー（どちらも YAML には残さない）
_BODY_INPUT_KEYS = (BODY_INPUT_KEY, HTML_BODY_INPUT_KEY)

# 項目の中身のエラーの行に付けるファイル名の代わり
_ITEM_NAME = "item"

# `edit_option` の `option` に引き渡せるキー
OPTION_KEYS = ("content", "pros", "cons", "note", "reason", "recommended")

# 検討事項の案を採用したときに入る状態
DECIDED_STATUS = cast("DecisionStatus", status_with("decisions", "adopted"))

# 保存待ちの編集の仮の ID（`new-{連番}`）を、振った ID に置き換える参照の場所（`related` は各要素の `to`）
REF_KEYS = ("related", "sources")

# 検討事項の利用者の選択のキー（採用と、利用者が選んだ案の削除で片付ける）
USER_CHOICE_KEY = "user_choice"

# 案の書き換えの `option` を引き渡す引数の名前（引数の誤りに添える）
_OPTION_NAME = "option"


@dataclass(frozen=True, slots=True, kw_only=True)
class Staged:
    """書き込む前にメモリの上で適用した、種類ごとの項目・本文・まとまり。"""

    # 読み込んだワークスペース（書き込みの前の中身。`save_batch` に引き渡す）
    workspace: Workspace
    # 適用した後の種類ごとの項目の並び（書き換えた種類だけでなく全て）
    items: dict[Kind, list[Item]]
    # 書き換えた種類
    touched: frozenset[Kind]
    # 書き込む本文（本文のパス → 本文。同じ項目を二度直すと後の本文で置き換える）
    bodies: dict[str, BodyWrite]
    # 適用した後の `history.yaml` の行（項目の ID → 行）
    history: dict[str, ItemHistory]
    # 適用した後のまとまりの記録
    changes: Changes
    # 書き込んだ後に削除する本文のパス（形式を替えた資料の前の形式の本文）
    removed_bodies: list[str] = field(default_factory=list)
    # 読み込んだときのまとまりの記録（書き込む前と比べて、変わったときだけ書き込む）
    original: Changes | None = None


def validate_input_keys(kind: Kind, data: Mapping[str, object], *, index: int) -> None:
    """ツールが付けるキーと、資料以外の `body_html`・両方の本文を弾く（`body_markdown` はどの種類も引き渡せる）。"""
    lines = [f"{_ITEM_NAME}: {key}: ツールが付けるキーです" for key in RESERVED_KEYS if key in data]
    if lines:
        raise SchemaMismatchError(lines)
    if HTML_BODY_INPUT_KEY not in data:
        return
    where = f"{KINDS[kind].file}: items[{index}].{HTML_BODY_INPUT_KEY}"
    # 資料以外は HTML の本文を持てない
    if kind != _HTML_BODY_KIND:
        raise SchemaMismatchError([f"{where}: 資料だけが HTML の本文を持てる"])
    # 本文は Markdown か HTML のどちらか 1 つ
    if BODY_INPUT_KEY in data:
        raise SchemaMismatchError(
            [f"{where}: {BODY_INPUT_KEY} と {HTML_BODY_INPUT_KEY} は一緒に渡せない"]
        )


def merge_changes(
    item: Item, changes: Mapping[str, object]
) -> tuple[Item, list[str]]:
    """引き渡したキーを値ごと置き換え、`None` のキーを削除した新規の項目と、変わったキーを返却する。"""
    merged = dict(item)
    changed: list[str] = []
    for key, value in changes.items():
        # 値が None: キーがあれば削除する
        if value is None:
            if key in merged:
                del merged[key]
                changed.append(key)
        # 元の値と違う（新規のキーを含む）: 置き換える（新規のキーは末尾に追加される）
        elif key not in merged or merged[key] != value:
            merged[key] = value
            changed.append(key)
    return as_item(merged), changed


def switch_adopted(item: DecisionItem, key: str) -> tuple[DecisionItem, str | None]:
    """指定した記号の案だけを採用にし、状態を決定済みにして利用者の選択を削除した新規の項目と、それまで採用していた案の記号を返却する。"""
    # 読み込んだ案は検証の前の値なので、辞書でない要素を飛ばす
    entries: list[object] = [*(item.get("options") or ())]
    options = [as_option(entry) for entry in entries if is_dict(entry)]
    keys = [str(option.get("key")) for option in options]
    # 検討事項がその記号の案を持たない
    if key not in keys:
        msg = f"案がありません: {key}（持っている案: {', '.join(keys)}）"
        raise OptionNotFoundError(msg)
    # それまで採用していた最初の案の記号を記録する
    previous = next(
        (str(option["key"]) for option in options if option.get("adopted") is True), None
    )
    switched: list[DecisionOption] = [
        {**option, "adopted": str(option.get("key")) == key} for option in options
    ]
    # 選んだ案と採用した案が違っても、利用者の選択は採用で片付ける
    result = item.copy()
    result.pop("user_choice", None)
    result["options"] = switched
    result["status"] = DECIDED_STATUS
    return result, previous


def apply_option_edit(
    item: DecisionItem,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, object] | None,
) -> list[DecisionOption]:
    """検討事項の案の並びに、記号で指した 1 つの追加する・修正する・削除するを適用した新規の並びを返却する。"""
    # option の渡し方が合わない: 追加する・修正するは必須、削除するは引き渡さない、引き渡せるキーは決定している
    if action in ("add", "update") and option is None:
        raise ArgumentError(_OPTION_NAME, f"{action} では option を渡してください")
    if action == "remove" and option is not None:
        raise ArgumentError(_OPTION_NAME, "remove では option を渡せません")
    unknown = [name for name in (option or {}) if name not in OPTION_KEYS]
    if unknown:
        raise ArgumentError(
            _OPTION_NAME, f"渡せないキーです: {', '.join(unknown)}（渡せるのは {', '.join(OPTION_KEYS)}）"
        )
    options = [dict(entry) for entry in item.get("options") or []]
    position = next((index for index, entry in enumerate(options) if entry.get("key") == key), None)
    prefix = f"{item['id']} の案 {key}"
    if action == "add":
        # 同じ記号の案が既にある
        if position is not None:
            msg = f"{prefix}: 同じ記号の案が既にあります"
            raise OptionExistsError(msg)
        added = [*options, {"key": key, **(option or {})}]
        return [as_option(entry) for entry in _apply_recommended(added, key, option or {})]
    # 修正する・削除するは、その記号の案が要る
    if position is None:
        msg = f"{prefix}: その記号の案がありません"
        raise OptionNotFoundError(msg)
    if action == "update":
        edited = options[position]
        for name, value in (option or {}).items():
            # null のキーは削除し、それ以外は置き換える
            if value is None:
                edited.pop(name, None)
            else:
                edited[name] = value
        return [as_option(entry) for entry in _apply_recommended(options, key, option or {})]
    # 採用している案は削除できない
    if options[position].get("adopted") is True:
        msg = f"{prefix}: 採用している案は削除できません。先に adopt で採用をほかの案へ移してください"
        raise AdoptedOptionError(msg)
    # 案を必須にする状態の検討事項は、最後の案を削除できない
    status = item.get("status")
    if len(options) == 1 and status not in OPTIONS_OPTIONAL_STATUSES:
        msg = f"{prefix}: 状態 {status} の検討事項は案を 1 つ以上持ちます。先に add で別の案を追加してください"
        raise LastOptionError(msg)
    del options[position]
    return [as_option(entry) for entry in options]


def _apply_recommended(
    options: list[dict[str, object]], key: str, option: dict[str, object]
) -> list[dict[str, object]]:
    """`option` が推奨のマーカーを持つとき、マーカーを付ける（ほかの案のマーカーは削除する）か、マーカーを取り消した案のキーを削除する。"""
    # 推奨のマーカーを引き渡していない
    if "recommended" not in option:
        return options
    marked = option["recommended"] is True
    for entry in options:
        # マーカーを付けるときは指した案以外の、取り消すときは指した案の、マーカーのキーを削除する
        if marked != (entry.get("key") == key):
            entry.pop("recommended", None)
    return options


def stage_add(
    staged: Staged,
    kind: Kind,
    item: Mapping[str, object],
    now: NowFn = now_utc,
    *,
    editor: Literal["ai", "user", "external"] = EDITOR,
    item_id: str | None = None,
) -> tuple[Staged, dict[str, object]]:
    """ID・日時・通し番号・本文を付けた 1 項目を、メモリの上の並びに追加する。editor は追加した項目の編集した人、item_id は先に予約から振った ID。"""
    validate_input_keys(kind, item, index=len(staged.items[kind]))
    # 主題でないタグは main を持たない
    if "tags" in item:
        item = {**item, "tags": compact_tags(item["tags"])}
    # 先に振った ID が無ければ予約から振り、削除した項目の ID は振り直さない
    if item_id is None:
        item_id = reserve_ids(
            staged.workspace.root,
            kind,
            staged.items[kind],
            [removed["id"] for removed in removed_items(staged.changes)],
        )[0]
    timestamp = now()
    record, seq = advance_seq(staged.changes)
    # id を先頭に配置する（作成日時・通し番号は history.yaml の行に持つ）
    added: dict[str, object] = {"id": item_id}
    added.update({key: value for key, value in item.items() if key not in _BODY_INPUT_KEYS})
    body = _body_write(item_id, item)
    bodies = dict(staged.bodies)
    # 本文を引き渡したときだけ、項目の body を `docs/{ID}.mark.md`（資料の HTML は `docs/{ID}.html`）にして本文の書き込みを追加する
    if body is not None:
        added["body"] = body.name
        bodies[body.name] = body
    row: ItemHistory = {
        "created": timestamp,
        "updated": timestamp,
        "updated_by": editor,
        "seq": seq,
        "added_seq": seq,
    }
    # 追加した項目は変更履歴を持たず、まだまとめていない変更の追加した項目に入る
    record = note_pending(record, item_id, "added")
    new_staged = replace(
        staged,
        items={**staged.items, kind: [*staged.items[kind], as_item(added)]},
        touched=staged.touched | {kind},
        bodies=bodies,
        history={**staged.history, item_id: row},
        changes=record,
    )
    result: dict[str, object] = {
        "id": item_id,
        "file": workspace_path(KINDS[kind].file),
        "body": workspace_path(body.name) if body is not None else None,
    }
    return new_staged, result


def stage_update(
    staged: Staged,
    item_id: str,
    item: dict[str, object],
    now: NowFn = now_utc,
    *,
    editor: Literal["ai", "user", "external"] = EDITOR,
) -> tuple[Staged, dict[str, object]]:
    """1 項目のキーを置き換え、変更履歴と通し番号を付けて、メモリの上の並びを差し替える。editor は項目と変更履歴の回の編集した人。"""
    workspace = replace(staged.workspace, items=staged.items)
    ref = find_item(workspace, item_id)
    validate_input_keys(ref.kind, item, index=ref.index)
    # 主題でないタグは main を持たない
    if "tags" in item:
        item = {**item, "tags": compact_tags(item["tags"])}
    changes = {key: value for key, value in item.items() if key not in _BODY_INPUT_KEYS}
    merged, changed = merge_changes(ref.item, changes)
    timestamp = now()
    row: ItemHistory = {
        **staged.history.get(item_id, {}),
        "updated": timestamp,
        "updated_by": editor,
    }
    body = _body_write(item_id, item)
    previous_name = ref.item.get("body")
    bodies = dict(staged.bodies)
    removed_bodies = list(staged.removed_bodies)
    # 本文を引き渡したときは body を `docs/{ID}.mark.md` か `docs/{ID}.html` にする（changed に入れるのは値が変わったときだけ）
    if body is not None and merged.get("body") != body.name:
        merged["body"] = body.name
        changed.append("body")
        # 前の body があり名前が違う（形式を替えた）: 前の形式の本文を削除する書き込みにする
        if isinstance(previous_name, str):
            bodies.pop(previous_name, None)
            removed_bodies.append(previous_name)
    # 新規の名前の本文を書き込むので、削除する本文には入れない
    if body is not None:
        removed_bodies = [name for name in removed_bodies if name != body.name]
    # 書き換える前の本文（同じ呼び出しで先に書き込んだ本文があればそれ）
    previous_body = (
        staged.bodies[previous_name].text
        if isinstance(previous_name, str) and previous_name in staged.bodies
        else _read_item_body(workspace, ref.item)
    )
    # 本文の中身が変わったときは、引き渡した本文のキー（`body_markdown` か `body_html`）も changed に入れる
    if body is not None and body.text != previous_body:
        changed.append(HTML_BODY_INPUT_KEY if body.name.endswith(".html") else BODY_INPUT_KEY)
    row, record = stack_changes(
        workspace,
        staged.changes,
        row=row,
        before_item=ref.item,
        after_item=merged,
        before_body=previous_body,
        after_body=body.text if body is not None else previous_body,
        at=timestamp,
        editor=editor,
    )
    rows = list(staged.items[ref.kind])
    rows[ref.index] = merged
    new_staged = replace(
        staged,
        items={**staged.items, ref.kind: rows},
        touched=staged.touched | {ref.kind},
        bodies={**bodies, **({body.name: body} if body is not None else {})},
        history={**staged.history, item_id: row},
        changes=record,
        removed_bodies=removed_bodies,
    )
    return new_staged, {
        "id": item_id,
        "file": f"{RECORD_DIR}/{KINDS[ref.kind].file}",
        "changed": changed,
    }


def _read_item_body(workspace: Workspace, item: Item) -> str | None:
    """項目の `body` が指す本文を読み込む（`body` を持たないか、ファイルが無ければ None）。"""
    name = item.get("body")
    return read_body(workspace, name) if isinstance(name, str) else None


def stack_changes(
    workspace: Workspace,
    record: Changes,
    *,
    row: ItemHistory,
    before_item: Item,
    after_item: Item,
    before_body: str | None,
    after_body: str | None,
    at: str,
    editor: Writer = EDITOR,
) -> tuple[ItemHistory, Changes]:
    """変更履歴の 1 回分を作って履歴の行に追加し、通し番号を振った行と、新規の記録を返却する。"""
    limit = history_limit(workspace.settings)
    entry = make_entry(
        before_item,
        after_item,
        before_body=before_body,
        after_body=after_body,
        seq=record["last_seq"] + 1,
        at=at,
        by=editor,
    )
    read_seq = record.get("read_seq")
    # 変わったものが無い: 通し番号は進めない
    if entry is None:
        return stack_history(row.copy(), None, limit, read_seq=read_seq), record
    # 変わった: 通し番号を振り、行の seq にして変更履歴を追加する
    record, seq = advance_seq(record)
    stacked = stack_history({**row, "seq": seq}, entry, limit, read_seq=read_seq)
    # 追加した（保持する回数が 0 でない）: まだまとめていない変更に追加する
    if limit > 0:
        record = note_pending(record, after_item["id"], "changed")
    return stacked, record


def _body_write(item_id: str, item: Mapping[str, object]) -> BodyWrite | None:
    """`item` の `body_markdown` を `../docs/{ID}.mark.md`、`body_html` を `../docs/{ID}.html` に書き込む本文にする。"""
    markdown = item.get(BODY_INPUT_KEY)
    html = item.get(HTML_BODY_INPUT_KEY)
    if markdown is not None:
        return BodyWrite(name=f"{BODY_REF_PREFIX}{item_id}.mark.md", text=str(markdown))
    if html is not None:
        return BodyWrite(name=f"{BODY_REF_PREFIX}{item_id}.html", text=str(html))
    # 本文を引き渡していない
    return None
