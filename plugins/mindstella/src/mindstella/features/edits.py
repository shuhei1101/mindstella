"""プレビューで利用者が溜めた保存待ちの編集（`edits.yaml`）を読み書きし、まとめて保存するときに項目と設定へ適用する。鍵は呼ぶ側が取る。"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeGuard, cast

from mindstella.shared.claude_md.claude_md import find_target
from mindstella.shared.errors import (
    BlockedEdit,
    ConcurrentWriteError,
    EditConflictError,
    EditInvalidError,
    EditNotFoundError,
    EditsBlockedError,
    ItemNotFoundError,
    MindmapError,
)
from mindstella.shared.history.history import (
    EXTERNAL_SUMMARY,
    RemovedItem,
    advance_seq,
    commit_pending,
    load_changes,
    load_item_history,
    note_removed,
    removed_items,
)
from mindstella.shared.kinds import KINDS, SETTINGS_FILE, Kind, records_root, status_with
from mindstella.shared.records.ids import reserve_ids
from mindstella.shared.records.settings_update import (
    EDITABLE_KEYS,
    REMOVABLE_KEYS,
    SettingsStage,
    stage_settings,
)
from mindstella.shared.records.staging import (
    BODY_INPUT_KEY,
    HTML_BODY_INPUT_KEY,
    OPTION_KEYS,
    REF_KEYS,
    USER_CHOICE_KEY,
    Staged,
    apply_option_edit,
    stage_add,
    stage_update,
    switch_adopted,
)
from mindstella.shared.store import (
    EDITS_FILE,
    BatchChange,
    NowFn,
    OnWritten,
    TextWrite,
    Workspace,
    as_dict,
    as_dicts,
    as_int,
    as_item,
    as_str,
    as_str_or_none,
    dump_yaml,
    find_item,
    is_dict,
    is_list,
    kind_required_keys,
    load_key_validator,
    load_workspace,
    now_utc,
    read_body,
    remove_files,
    require_workspace,
    save_batch,
    schema_errors,
    validate_workspace,
    write_failed,
    write_temp,
)
from mindstella.shared.tag_text import duplicate_tag_indexes
from mindstella.shared.validated_yaml import read_validated
from mindstella.shared.workspace_rule import CLAUDE_MD_KEY, claude_md_name, is_claude_md_target

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from mindstella.shared.claude_md.claude_md import ClaudeMdFile, FindClaudeMd
    from mindstella.shared.record_types import DecisionItem, EditRecord, EditsFileRecord

# `SCHEMA_DIR` の下の保存待ちの編集のスキーマのファイル名
EDITS_SCHEMA = "edits.schema.json"

# 編集の ID の頭（`E-{連番}`）
EDIT_ID_PREFIX = "E"

# 追加する項目の仮の ID の頭（`new-{連番}`）
NEW_ID_PREFIX = "new"

# 設定の編集の向け先
SETTINGS_TARGET = "settings"

# 編集の種類
EDIT_OPS = (
    "set",
    "option-add",
    "option-edit",
    "option-remove",
    "adopt",
    "item-add",
    "item-remove",
    "setting",
)

# `set`・`item-add` の `value` に引き渡せないキー（案は `option-*`・`adopt` で編集する。`item-add` の `options` だけは除く。`external` は外部の資料の登録だけが記載する）
UNEDITABLE_KEYS = frozenset(
    {
        "id",
        "created",
        "updated",
        "updated_by",
        "history",
        "history_dropped_seq",
        "seq",
        "added_seq",
        "options",
        "external",
    }
)

# 保存で書き込んだ項目の編集した人
USER_EDITOR = "user"

# 保存の前にまだまとめていない変更があるとき、先に作るまとまりの説明
AI_PENDING_SUMMARY = "まとめる前の AI の書き換え"

# 利用者の編集をまとめたまとまりの説明
USER_EDIT_SUMMARY = "画面からの編集"

# 項目の本文を編集するキー
_BODY_KEY = "body"

# 案の並びのキー（`item-add` の `value` だけが持てる）
_OPTIONS_KEY = "options"

# 項目のタグの並びのキー（同じ名前のタグの重なりも確認する）
_TAGS_KEY = "tags"

# 検討事項の種類
_DECISION_KIND: Kind = "decisions"

# 採用を解除したときに決定済みから戻す状態
_UNDECIDED_STATUS = status_with("decisions", "undecided")
_DECIDED_STATUS = status_with("decisions", "adopted")

# `item-add` の `key`（YAML のファイル名の頭）→ 種類
_KIND_BY_STEM: dict[str, Kind] = {Path(spec.file).stem: kind for kind, spec in KINDS.items()}

# 項目の ID を指している記録の行を返却する
type FindReferrers = Callable[[Workspace, str], list[str]]

type _EditOp = Literal[
    "set",
    "option-add",
    "option-edit",
    "option-remove",
    "adopt",
    "item-add",
    "item-remove",
    "setting",
]


def _is_edit_op(value: object) -> TypeGuard[_EditOp]:
    """値が編集の種類（`EDIT_OPS` のどれか）か。"""
    return value in EDIT_OPS


@dataclass(frozen=True, slots=True, kw_only=True)
class PendingEdit:
    """`edits.yaml` の 1 件。"""

    id: str
    # 項目の ID・追加する項目の仮の ID（`new-{連番}`）・`settings`・CLAUDE.md の向け先
    target: str
    op: _EditOp
    # 項目のキー・案の記号・種類・設定のキー。`item-remove` は None
    key: str | None
    # 編集した後の値
    value: object
    # 最初に溜めたときの元の値。`option-add`・`item-add` は None。CLAUDE.md は溜めたときの本文（ファイルが無ければ None）
    before: object
    # 項目への編集で、最初に溜めた時点のその項目の `updated`。`item-add`・`setting`・CLAUDE.md は None
    base: str | None
    # 最初に溜めた日時
    created: str
    # CLAUDE.md への編集で、溜めたときの実体の絶対パス。ほかの編集と、このキーを持たない前のバージョンの編集は None
    real_path: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class EditFile:
    """`edits.yaml` の中身。"""

    # 最後に振った編集の連番（無ければ 0）
    seq: int
    # 最後に振った仮の ID の連番（無ければ 0）
    new_seq: int
    # 連番の小さい順の編集
    items: list[PendingEdit]


def load_edits(root: Path) -> EditFile:
    """`edits.yaml` を読み込み、スキーマと突き合わせて `EditFile` にする。"""
    value = read_validated(records_root(root) / EDITS_FILE, EDITS_SCHEMA)
    # ファイルが無い
    if value is None:
        return EditFile(seq=0, new_seq=0, items=[])
    # スキーマの検証を通った値（キーと値の型はスキーマが確認した）
    record = as_dict(value)
    items = [
        PendingEdit(
            id=as_str(item["id"]),
            target=as_str(item["target"]),
            op=_as_edit_op(item["op"]),
            key=as_str_or_none(item.get("key")),
            value=item.get("value"),
            before=item.get("before"),
            base=as_str_or_none(item.get("base")),
            created=as_str(item["created"]),
            real_path=_real_path_of(item.get("file")),
        )
        for item in as_dicts(record["items"])
    ]
    return EditFile(
        seq=as_int(record["seq"]),
        new_seq=as_int(record["new_seq"]),
        items=sorted(items, key=lambda edit: _number_of(edit.id)),
    )


def _real_path_of(value: object) -> str | None:
    """検証を通った編集の `file` から、溜めたときの実体のパスを返却する。`file` を持たなければ None。"""
    return as_str(value["real_path"]) if is_dict(value) else None


def _as_edit_op(value: object) -> _EditOp:
    """検証を通った `op` を編集の種類として参照する。編集の種類でなければ TypeError を送出する。"""
    if not _is_edit_op(value):
        msg = f"編集の種類ではありません: {value}"
        raise TypeError(msg)
    return value


def list_edits(root: Path) -> dict[str, object]:
    """保存待ちの編集を、元の値の記録（`base`）を除いて溜めた順に並べ、件数を添えた読み取りの構造にする。"""
    require_workspace(root)
    edits = load_edits(root).items
    return {
        "items": [
            {
                "id": edit.id,
                "target": edit.target,
                "op": edit.op,
                "key": edit.key,
                "value": edit.value,
                "before": edit.before,
                "created": edit.created,
            }
            for edit in edits
        ],
        "count": len(edits),
    }


def add_edit(
    root: Path, data: Mapping[str, object], now: NowFn = now_utc, *, find_claude_md: FindClaudeMd | None = None
) -> tuple[dict[str, object], bool]:
    """1 件の編集を確認し、新規に溜めるか同じ編集を書き換えるか除外して、`edits.yaml` を書き込む。"""
    op, target, key, value = _parse_edit_input(data)
    workspace = load_workspace(root)
    edit_file = load_edits(root)
    pending = edit_file.items
    # 向け先と、溜めた編集との食い違いを確認する（CLAUDE.md は項目のスキーマと突き合わせない）
    file: ClaudeMdFile | None = None
    if target is not None and is_claude_md_target(target):
        _check_claude_md_input(op, target, key, value)
        file = _check_claude_md_edit(target, pending, () if find_claude_md is None else find_claude_md())
    else:
        kind = _check_target(workspace, pending, op, target, key, value)
        if op in ("set", "item-add"):
            _check_values(kind, op, key, value)
    if op == "setting":
        _check_setting(key, value)
    # 同じ編集があるか探す
    existing = next((edit for edit in pending if _is_same_edit(edit, op, target, key)), None)
    new_seq = edit_file.new_seq
    seq = edit_file.seq
    # 追加する項目の仮の ID: 省いたときは新規に振る
    if op == "item-add" and target is None:
        new_seq += 1
        target = f"{NEW_ID_PREFIX}-{new_seq}"
    if op == "setting":
        target = SETTINGS_TARGET
    # 項目の追加・設定のほかは、引数の確認が項目の ID を必須にしている
    if target is None:
        msg = f"target: {op} には項目の ID を渡してください"
        raise EditInvalidError(msg)
    draft = PendingEdit(
        id="", target=target, op=op, key=key, value=value, before=None, base=None, created=""
    )
    current = _current_value(workspace, draft) if file is None else file.text
    # 今の値に戻した編集は除外する（溜めた編集が無ければ何も溜めない）
    if op in ("set", "option-edit", "adopt", "setting") and _is_current(op, value, current):
        kept = [edit for edit in pending if edit is not existing]
        _write_edits(root, EditFile(seq=seq, new_seq=new_seq, items=kept))
        return {"id": None, "target": target, "count": len(kept)}, False
    if existing is not None:
        # 同じ編集は値だけを書き換え、ID・元の値・更新日時の記録・溜めた日時は最初のまま
        changed = replace(existing, key=key, value=value)
        items = [changed if edit is existing else edit for edit in pending]
        _write_edits(root, EditFile(seq=seq, new_seq=new_seq, items=items))
        return {"id": existing.id, "target": target, "count": len(items)}, False
    seq += 1
    edit = PendingEdit(
        id=f"{EDIT_ID_PREFIX}-{seq}",
        target=target,
        op=op,
        key=key,
        value=value,
        before=current,
        base=None if file is not None else _base_of(workspace, op, target),
        created=now(),
        real_path=None if file is None else str(file.real),
    )
    items = [*pending, edit]
    _write_edits(root, EditFile(seq=seq, new_seq=new_seq, items=items))
    return {"id": edit.id, "target": target, "count": len(items)}, True


def delete_edit(root: Path, edit_id: str) -> dict[str, object]:
    """1 件の編集を除外する。追加した案を除外するときはその案の採用の編集も、追加した項目を除外するときはその項目への編集も一緒に除外する。"""
    edit_file = load_edits(root)
    found = next((edit for edit in edit_file.items if edit.id == edit_id), None)
    if found is None:
        msg = f"編集がありません: {edit_id}"
        raise EditNotFoundError(msg)
    removed = [found]
    # 追加した案を除外するときは、その案を採用する切り替えも除外する
    if found.op == "option-add":
        removed.extend(
            edit
            for edit in edit_file.items
            if edit.op == "adopt" and edit.target == found.target and edit.value == found.key
        )
    # 追加した項目を除外するときは、その項目へのほかの編集も除外する
    if found.op == "item-add":
        removed.extend(
            edit for edit in edit_file.items if edit is not found and edit.target == found.target
        )
    removed_ids = {edit.id for edit in removed}
    kept = [edit for edit in edit_file.items if edit.id not in removed_ids]
    _write_edits(root, replace(edit_file, items=kept))
    return {"removed": [edit.id for edit in removed], "count": len(kept)}


def save_edits(
    root: Path,
    now: NowFn = now_utc,
    *,
    on_written: OnWritten,
    find_referrers: FindReferrers,
    find_claude_md: FindClaudeMd | None = None,
) -> dict[str, object]:
    """保存待ちの編集を全て確認してメモリの上で適用し、まとまりにして 1 回で書き込む。1 件でも書き込めなければ何も書き込まない。

    ほかが間に種類の YAML を書き込んでいたら、再読み込みして 1 回だけ当て直す（2 回目も同じなら ConcurrentWriteError）。
    """
    try:
        return _save_edits_once(
            root, now, find_claude_md, on_written=on_written, find_referrers=find_referrers
        )
    except ConcurrentWriteError:
        return _save_edits_once(
            root, now, find_claude_md, on_written=on_written, find_referrers=find_referrers
        )


def _save_edits_once(
    root: Path,
    now: NowFn,
    find_claude_md: FindClaudeMd | None,
    *,
    on_written: OnWritten,
    find_referrers: FindReferrers,
) -> dict[str, object]:
    """読み込んで保存待ちの編集を適用し、まとまりにして 1 回で書き込む。"""
    workspace = load_workspace(root)
    edit_file = load_edits(root)
    if not edit_file.items:
        msg = "保存待ちの編集がありません"
        raise EditInvalidError(msg)
    # 削除を溜めた項目へのほかの編集は適用せずに捨てる（確認もしない）
    removing = {edit.target for edit in edit_file.items if edit.op == "item-remove"}
    live = [
        edit for edit in edit_file.items if edit.op == "item-remove" or edit.target not in removing
    ]
    # CLAUDE.md の編集は項目へ適用せず、向け先のファイルに書き込む本文として記録する
    claude_md_edits = [edit for edit in live if is_claude_md_target(edit.target)]
    files = find_claude_md() if claude_md_edits and find_claude_md is not None else ()
    blocked = [*_find_blocked(workspace, live, files), *_same_file_blocked(claude_md_edits, files)]
    claude_md = [
        TextWrite(path=file.real, text=edit.value)
        for edit in claude_md_edits
        if (file := find_target(files, edit.target)) is not None and isinstance(edit.value, str)
    ]
    live = [edit for edit in live if not is_claude_md_target(edit.target)]
    # まだまとめていない AI か外部の変更は、先にその書き込んだ元のまとまりにする（CLAUDE.md だけならまとめない）
    loaded = load_changes(root)
    pending_by = loaded["pending"].get("by", "ai")
    record = loaded
    if live:
        record, _ = commit_pending(
            loaded,
            EXTERNAL_SUMMARY if pending_by == "external" else AI_PENDING_SUMMARY,
            now(),
            by=pending_by,
        )
    staged = Staged(
        workspace=workspace,
        items=workspace.items,
        touched=frozenset(),
        bodies={},
        history=load_item_history(root),
        changes=record,
    )
    blocked_ids = {entry.id for entry in blocked}
    runnable = [edit for edit in live if edit.id not in blocked_ids]
    staged, settings_stage, mapping, invalid = _apply_edits(staged, runnable, now=now)
    blocked = [*blocked, *invalid]
    staged, referenced = _remove_items(staged, runnable, find_referrers)
    blocked = [*blocked, *referenced]
    blocked = [*blocked, *_validation_blocked(staged, settings_stage, runnable, mapping)]
    if blocked:
        order = {edit.id: index for index, edit in enumerate(edit_file.items)}
        ordered = sorted(
            {entry.id: entry for entry in blocked}.values(), key=lambda entry: order[entry.id]
        )
        msg = f"{len(ordered)} 件の編集を書き込めないため、何も保存していません。"
        raise EditsBlockedError(
            msg, blocked=ordered
        )
    # 利用者の変更を 1 つのまとまりにする（CLAUDE.md だけなら changes.yaml を書き込まない）
    at = now()
    change_set = None
    if live:
        record, change_set = commit_pending(staged.changes, USER_EDIT_SUMMARY, at, by="user")
    settings_written = settings_stage is not None and (
        settings_stage.settings != workspace.settings
    )
    touched = set(staged.touched)
    history = dict(staged.history)
    written = save_batch(
        workspace,
        BatchChange(
            items={kind: staged.items[kind] for kind in KINDS if kind in touched},
            bodies=list(staged.bodies.values()),
            history=history if live else None,
            changes=dict(record) if live else None,
            removed_bodies=list(staged.removed_bodies),
            settings=settings_stage.settings if settings_written and settings_stage else None,
            edits=_edit_dict(EditFile(seq=edit_file.seq, new_seq=edit_file.new_seq, items=[])),
            claude_md=claude_md,
        ),
    )
    on_written(workspace.root, written)
    return {
        "set": change_set["id"] if change_set is not None else None,
        "at": at,
        "added": [{"temp": temp, "id": item_id} for temp, item_id in mapping.items()],
        "changed": list(change_set["changed"]) if change_set is not None else [],
        "removed": [entry["id"] for entry in (change_set.get("removed", []) if change_set else [])],
        "settings": list(settings_stage.changed) if settings_stage is not None else [],
        "claude_md": [edit.target for edit in claude_md_edits],
    }


def _parse_edit_input(
    data: Mapping[str, object],
) -> tuple[_EditOp, str | None, str | None, object]:
    """本文から `op`・`target`・`key`・`value` を取り出し、`op` ごとに要るキーを確認する。"""
    op = data.get("op")
    if not _is_edit_op(op):
        msg = f"op: {'・'.join(EDIT_OPS)} のどれかを渡してください"
        raise EditInvalidError(msg)
    target = data.get("target")
    key = data.get("key")
    if target is not None and (not isinstance(target, str) or not target):
        msg = "target: 空でない文字列を渡してください"
        raise EditInvalidError(msg)
    if key is not None and not isinstance(key, str):
        msg = "key: 文字列を渡してください"
        raise EditInvalidError(msg)
    # 向け先の要る編集
    if op not in ("item-add", "setting") and target is None:
        msg = f"target: {op} には項目の ID を渡してください"
        raise EditInvalidError(msg)
    if op != "item-remove" and key is None:
        msg = f"key: {op} には key を渡してください"
        raise EditInvalidError(msg)
    if op in ("set", "option-add", "option-edit", "adopt", "item-add", "setting") and (
        "value" not in data
    ):
        msg = f"value: {op} には value を渡してください"
        raise EditInvalidError(msg)
    value = data.get("value")
    if op in ("option-add", "option-edit", "item-add"):
        if not is_dict(value):
            msg = "value: オブジェクトを渡してください"
            raise EditInvalidError(msg)
        unknown = [name for name in value if name not in OPTION_KEYS]
        if op != "item-add" and unknown:
            msg = f"value: 渡せないキーです: {'、'.join(unknown)}"
            raise EditInvalidError(msg)
    if op == "adopt" and value is not None and not isinstance(value, str):
        msg = "value: 採用する案の記号か null を渡してください"
        raise EditInvalidError(msg)
    return op, target, key, value


def _check_target(
    workspace: Workspace,
    pending: list[PendingEdit],
    op: _EditOp,
    target: str | None,
    key: str | None,
    value: object,
) -> Kind | None:
    """向け先の項目・仮の ID・案があるか、溜めた編集と食い違わないかを確認し、項目の種類を返却する。"""
    if op == "setting":
        return None
    if op == "item-add":
        # 種類（YAML のファイル名の頭）
        if key not in _KIND_BY_STEM:
            msg = f"key: {'・'.join(_KIND_BY_STEM)} のどれかを渡してください"
            raise EditInvalidError(msg)
        if target is not None and not any(
            edit.op == "item-add" and edit.target == target for edit in pending
        ):
            msg = f"追加する項目がありません: {target}"
            raise EditNotFoundError(msg)
        return _KIND_BY_STEM[key]
    if target is None:
        msg = "target: 項目の ID を渡してください"
        raise EditInvalidError(msg)
    if target.startswith(f"{NEW_ID_PREFIX}-"):
        msg = f"target: 追加する項目 {target} は item-add の value を書き換えてください"
        raise EditInvalidError(msg)
    try:
        ref = find_item(workspace, target)
    except ItemNotFoundError as error:
        raise EditNotFoundError(str(error)) from error
    # 外部の資料: 本文は配信元の文書なので、画面からは編集を溜めない
    if "external" in ref.item:
        msg = f"target: {target} は外部の資料のため画面から編集できません"
        raise EditInvalidError(msg)
    # 削除を溜めた項目へは、削除以外の編集を溜めない
    if op != "item-remove" and any(
        edit.op == "item-remove" and edit.target == target for edit in pending
    ):
        msg = f"{target} は削除を溜めているため、編集を溜められません"
        raise EditConflictError(msg)
    if op in ("option-add", "option-edit", "option-remove", "adopt"):
        symbols = _option_symbols(ref.item, pending, target)
        # 追加する案の記号が既にある
        if op == "option-add" and key in symbols:
            msg = f"{target} に案 {key} が既にあります"
            raise EditConflictError(msg)
        checked = value if op == "adopt" else key
        if op != "option-add" and checked is not None and checked not in symbols:
            msg = f"案がありません: {target} の案 {checked}"
            raise EditNotFoundError(msg)
    return ref.kind


def _option_symbols(item: Mapping[str, object], pending: list[PendingEdit], target: str) -> set[str]:
    """項目の案の記号と、溜めた案の追加の記号を集める。"""
    options = item.get("options")
    symbols = {str(option.get("key")) for option in (options if is_list(options) else []) if is_dict(option)}
    symbols.update(
        str(edit.key) for edit in pending if edit.op == "option-add" and edit.target == target
    )
    return symbols


def _check_values(kind: Kind | None, op: _EditOp, key: str | None, value: object) -> None:
    """`set`・`item-add` の値を、その種類のスキーマのキーの型で確認する。"""
    if kind is None or (key is None and op == "set"):
        msg = "key: 項目の種類とキーを渡してください"
        raise EditInvalidError(msg)
    if op == "set" and key is not None:
        values: dict[str, object] = {key: value}
    else:
        # 項目の追加の値は、引数の確認がオブジェクトであることを確かめている
        if not is_dict(value):
            msg = "value: オブジェクトを渡してください"
            raise EditInvalidError(msg)
        values = value
        title = values.get("title")
        if not isinstance(title, str) or not title.strip():
            msg = "title: タイトルを書いてください"
            raise EditInvalidError(msg)
    for name, entry in values.items():
        # 追加する項目の案の並びだけは、スキーマの型で確認する（案の無い種類は「この種類にないキー」）
        if name in UNEDITABLE_KEYS and not (op == "item-add" and name == _OPTIONS_KEY):
            msg = f"{name}: 編集できないキーです"
            raise EditInvalidError(msg)
        # 本文は文字列で引き渡す（ファイル名は保存のときに決定する）
        if name == _BODY_KEY:
            if not isinstance(entry, str):
                msg = "body: 文字列を渡してください"
                raise EditInvalidError(msg)
            continue
        validator = load_key_validator(kind, name)
        if validator is None:
            msg = f"{name}: この種類にないキーです"
            raise EditInvalidError(msg)
        # null はそのキーを削除する編集（必須のキーは削除できない）
        if entry is None:
            if name in kind_required_keys(kind):
                msg = f"{name}: 消せないキーです"
                raise EditInvalidError(msg)
            continue
        found = sorted(schema_errors(validator, entry), key=lambda error: error.message)
        if found:
            msg = f"{name}: {found[0].message}"
            raise EditInvalidError(msg)
        if name == "title" and isinstance(entry, str) and not entry.strip():
            msg = "title: タイトルを書いてください"
            raise EditInvalidError(msg)
        if name == _OPTIONS_KEY:
            _check_option_symbols(entry)
        if name == _TAGS_KEY:
            _check_tag_names(entry)


def _check_option_symbols(options: object) -> None:
    """追加する項目の案の記号が重ならないかを確認する（案の並びはスキーマの検証を通った値）。"""
    seen: set[str] = set()
    for option in options if is_list(options) else []:
        symbol = str(option.get("key")) if is_dict(option) else ""
        # 前の案と同じ記号なら、保存で案が区別できないため断る
        if symbol in seen:
            msg = f"options: 案の記号 {symbol} が重なっています"
            raise EditInvalidError(msg)
        seen.add(symbol)


def _check_tag_names(tags: object) -> None:
    """タグの並びに、表記をそろえて同じ名前のタグが重ならないかを確認する（タグの並びはスキーマの検証を通った値）。"""
    entries = tags if is_list(tags) else []
    duplicated = duplicate_tag_indexes(entries)
    if duplicated:
        tag = entries[duplicated[0]]
        name = tag.get("name") if is_dict(tag) else tag
        msg = f"tags: 同じタグが既にあります（{name}）"
        raise EditInvalidError(msg)


def _check_claude_md_input(op: _EditOp, target: str, key: str | None, value: object) -> None:
    """CLAUDE.md の編集が、本文全体を文字列で書き換える `set` かを確認する。"""
    if op != "set":
        msg = f"op: {target} には set を渡してください"
        raise EditInvalidError(msg)
    if key != CLAUDE_MD_KEY:
        msg = f"key: {target} には {CLAUDE_MD_KEY} を渡してください"
        raise EditInvalidError(msg)
    if not isinstance(value, str):
        msg = f"value: {claude_md_name(target)} の本文を文字列で渡してください"
        raise EditInvalidError(msg)


def _check_claude_md_edit(target: str, edits: list[PendingEdit], files: Sequence[ClaudeMdFile]) -> ClaudeMdFile:
    """CLAUDE.md を向け先にした編集を受け付けられるかを確認し、向け先のファイルを返却する。"""
    file = find_target(files, target)
    if file is None:
        msg = f"適用されている CLAUDE.md にありません: {target}"
        raise EditNotFoundError(msg)
    if not file.writable:
        msg = f"{file.path} は書き込む権限が無いため編集できません"
        raise EditConflictError(msg)
    # 直下の 2 つが同じファイルを指すリンクの場合、同じ実体への編集を 1 件にする
    if any(edit.target != target and edit.real_path == str(file.real) for edit in edits):
        msg = f"{file.real} への編集が、同じファイルを指すほかの CLAUDE.md で保存待ちです"
        raise EditConflictError(msg)
    return file


def _check_setting(key: str | None, value: object) -> None:
    """設定のキーが書き換えられるものか、null で削除できるキーかを確認する。"""
    if key not in EDITABLE_KEYS:
        msg = f"key: {key} は書き換えられない設定のキーです"
        raise EditInvalidError(msg)
    if value is None and key not in REMOVABLE_KEYS:
        msg = f"value: {key} は null で消せません"
        raise EditInvalidError(msg)


def _is_same_edit(edit: PendingEdit, op: str, target: str | None, key: str | None) -> bool:
    """溜めた編集が、これから溜める編集と同じ向け先・種類・キーかを返却する。"""
    if op == "setting":
        return edit.op == op and edit.key == key
    if edit.op != op or edit.target != target:
        return False
    # 採用の切り替えと追加する項目は、キーが違っても 1 件にまとめる
    return op in ("adopt", "item-add") or edit.key == key


def _is_current(op: str, value: object, current: object) -> bool:
    """編集した後の値が、今のワークスペースの値と同じ（元の値に戻した）かを返却する。"""
    if op == "option-edit":
        return is_dict(current) and is_dict(value) and all(
            current.get(name) == entry for name, entry in value.items()
        )
    return bool(value == current)


def _current_value(workspace: Workspace, edit: PendingEdit) -> object:
    """編集の向け先の今のワークスペースの値を返却する（元の値の記録と、元に戻したかの判定に使用する）。"""
    if edit.op == "setting":
        return workspace.settings.get(str(edit.key))
    if edit.op not in ("set", "option-edit", "adopt"):
        return None
    try:
        item = find_item(workspace, edit.target).item
    except ItemNotFoundError:
        return None
    if edit.op == "set":
        if edit.key == _BODY_KEY:
            name = item.get("body")
            return read_body(workspace, name) if isinstance(name, str) else None
        return item.get(str(edit.key))
    options = item.get("options") or []
    if edit.op == "adopt":
        return next(
            (option.get("key") for option in options if option.get("adopted") is True), None
        )
    option = next((entry for entry in options if entry.get("key") == edit.key), None)
    if option is None:
        return None
    return {name: entry for name, entry in option.items() if name not in ("key", "adopted")}


def _base_of(workspace: Workspace, op: str, target: str) -> str | None:
    """項目への編集のとき、`history.yaml` のその項目の今の `updated` を返却する（`item-add`・`setting` は None）。"""
    if op in ("item-add", "setting"):
        return None
    find_item(workspace, target)
    updated = load_item_history(workspace.root).get(target, {}).get("updated")
    return updated if isinstance(updated, str) else None


def _find_blocked(
    workspace: Workspace, edits: list[PendingEdit], files: Sequence[ClaudeMdFile]
) -> list[BlockedEdit]:
    """適用する前に分かる、溜めた後の書き換え（`changed`）・向け先の消失（`missing`）・書き込めない（`unwritable`）の編集を溜めた順に返却する。"""
    blocked: list[BlockedEdit] = []
    rows = load_item_history(workspace.root)
    for edit in edits:
        if edit.op == "item-add":
            continue
        if is_claude_md_target(edit.target):
            refused = _claude_md_blocked(edit, find_target(files, edit.target))
            if refused is not None:
                blocked.append(refused)
            continue
        if edit.op == "setting":
            # 溜めたときの設定の値と、今の値が違う
            if workspace.settings.get(str(edit.key)) != edit.before:
                blocked.append(
                    BlockedEdit(
                        id=edit.id,
                        reason="changed",
                        detail=f"溜めた後に設定 {edit.key} が書き換わっています",
                    )
                )
            continue
        try:
            find_item(workspace, edit.target)
        except ItemNotFoundError:
            blocked.append(
                BlockedEdit(id=edit.id, reason="missing", detail=f"項目がありません: {edit.target}")
            )
            continue
        # 溜めた時点の更新日時と違う
        if edit.base is not None and rows.get(edit.target, {}).get("updated") != edit.base:
            blocked.append(
                BlockedEdit(
                    id=edit.id,
                    reason="changed",
                    detail=f"溜めた後に {edit.target} が書き換わっています",
                )
            )
    return blocked


def _claude_md_blocked(edit: PendingEdit, file: ClaudeMdFile | None) -> BlockedEdit | None:
    """CLAUDE.md の編集を書き込めない理由を返却する。書き込めれば None。"""
    name = claude_md_name(edit.target)
    # 適用されている一覧に無い
    if file is None:
        return BlockedEdit(id=edit.id, reason="missing", detail=f"{name} が、適用されている CLAUDE.md にありません")
    if not file.writable:
        return BlockedEdit(id=edit.id, reason="unwritable", detail=f"{file.path} に書き込む権限がありません")
    # 溜めたときの実体か本文と、今の値が違う（実体のパスを持たない前のバージョンの編集は、本文のみを比べる）
    if edit.real_path not in (None, str(file.real)) or edit.before != file.text:
        return BlockedEdit(id=edit.id, reason="changed", detail=f"溜めた後に {name} が書き換わっています")
    return None


def _same_file_blocked(edits: list[PendingEdit], files: Sequence[ClaudeMdFile]) -> list[BlockedEdit]:
    """同じ実体への 2 件以上の CLAUDE.md の編集を返却する。"""
    groups: dict[Path, list[PendingEdit]] = {}
    for edit in edits:
        file = find_target(files, edit.target)
        if file is not None:
            groups.setdefault(file.real, []).append(edit)
    return [
        BlockedEdit(id=edit.id, reason="invalid", detail=f"同じファイルへの編集が {len(group)} 件あります: {path}")
        for path, group in groups.items()
        if len(group) > 1
        for edit in group
    ]


def _apply_edits(
    staged: Staged, edits: list[PendingEdit], *, now: NowFn
) -> tuple[Staged, SettingsStage | None, dict[str, str], list[BlockedEdit]]:
    """設定 → 項目の追加 → キー・案・採用の順に、編集をメモリの上で適用する。適用されなかった編集は `invalid` で返却する。"""
    invalid: list[BlockedEdit] = []
    settings_stage: SettingsStage | None = None
    workspace = staged.workspace
    # 設定
    setting_edits = [edit for edit in edits if edit.op == "setting"]
    if setting_edits:
        settings_stage, failed = _stage_settings_guarded(workspace, setting_edits, now)
        invalid.extend(failed)
    if settings_stage is not None:
        staged = replace(staged, workspace=replace(workspace, settings=settings_stage.settings))
    # 項目の追加（仮の ID の連番の順）
    adds = sorted(
        (edit for edit in edits if edit.op == "item-add"), key=lambda edit: _number_of(edit.target)
    )
    mapping = _predict_ids(staged, adds)
    for edit in adds:
        item = _resolve_temp_refs(_body_input(dict(edit.value) if is_dict(edit.value) else {}), mapping)
        try:
            staged, _ = stage_add(
                staged,
                _KIND_BY_STEM[str(edit.key)],
                item,
                now,
                editor=USER_EDITOR,
                item_id=mapping[edit.target],
            )
        except MindmapError as error:
            invalid.append(_invalid(edit, error))
    # 項目ごとにまとめて、キー・案・採用を適用する
    groups: dict[str, list[PendingEdit]] = {}
    for edit in edits:
        if edit.op in ("set", "option-add", "option-edit", "option-remove", "adopt"):
            groups.setdefault(edit.target, []).append(edit)
    for target, group in groups.items():
        staged, failed = _apply_item_edits(staged, target, group, now)
        invalid.extend(failed)
    # 参照のキーの指す先があるか（追加した項目も含めて確認する）
    invalid.extend(_missing_refs(staged, edits, mapping, {entry.id for entry in invalid}))
    return staged, settings_stage, mapping, invalid


def _stage_settings_guarded(
    workspace: Workspace, edits: list[PendingEdit], now: NowFn
) -> tuple[SettingsStage | None, list[BlockedEdit]]:
    """設定の編集を 1 回で適用する。適用されなければ 1 件ずつ試して、適用されない編集を挙げる。"""
    def attempt(group: list[PendingEdit]) -> SettingsStage:
        """引き渡した設定の編集をまとめて適用する。"""
        return stage_settings(workspace, {str(edit.key): edit.value for edit in group})

    try:
        return attempt(edits), []
    except MindmapError as error:
        failed: list[BlockedEdit] = []
        # 1 件ずつ試して、適用されない編集を挙げる
        for edit in edits:
            try:
                attempt([edit])
            except MindmapError as single:
                failed.append(_invalid(edit, single))
        # どの 1 件でも適用される: 組み合わせの誤りなので全てを挙げる
        if not failed:
            return None, [_invalid(edit, error) for edit in edits]
        failed_ids = {entry.id for entry in failed}
        rest = [edit for edit in edits if edit.id not in failed_ids]
        if not rest:
            return None, failed
        try:
            return attempt(rest), failed
        except MindmapError as combined:
            return None, [*failed, *(_invalid(edit, combined) for edit in rest)]


def _apply_item_edits(
    staged: Staged, target: str, group: list[PendingEdit], now: NowFn
) -> tuple[Staged, list[BlockedEdit]]:
    """1 項目へのキー・案・採用の編集を溜めた順に適用して、1 回の更新にする。"""
    ref = find_item(replace(staged.workspace, items=staged.items), target)
    working = dict(ref.item)
    body: str | None = None
    failed: list[BlockedEdit] = []
    applied: list[PendingEdit] = []
    for edit in group:
        try:
            if edit.op == "set":
                if edit.key == _BODY_KEY:
                    # 本文の値は、溜めるときの確認が文字列であることを確かめている
                    body = edit.value if isinstance(edit.value, str) else body
                elif edit.value is None:
                    working.pop(str(edit.key), None)
                else:
                    working[str(edit.key)] = edit.value
            elif edit.op == "adopt":
                working = _adopt(working, edit.value if isinstance(edit.value, str) else None)
            else:
                actions: dict[str, Literal["add", "update", "remove"]] = {
                    "option-add": "add",
                    "option-edit": "update",
                    "option-remove": "remove",
                }
                # 案の値と項目の構造は、溜めるときの確認と apply_option_edit が確かめる
                option = (
                    None
                    if edit.op == "option-remove"
                    else cast("dict[str, object] | None", edit.value)
                )
                working["options"] = apply_option_edit(
                    cast("DecisionItem", working), actions[edit.op], str(edit.key), option
                )
                # 利用者が選んだ案を削除した: 利用者の選択も削除する
                user_choice = working.get(USER_CHOICE_KEY)
                chosen = user_choice.get("key") if is_dict(user_choice) else None
                if edit.op == "option-remove" and chosen == edit.key:
                    working.pop(USER_CHOICE_KEY)
        except MindmapError as error:
            failed.append(_invalid(edit, error))
            continue
        applied.append(edit)
    if not applied:
        return staged, failed
    changes: dict[str, object] = {
        name: entry for name, entry in working.items() if ref.item.get(name) != entry
    }
    changes.update({name: None for name in ref.item if name not in working})
    if body is not None:
        html = str(ref.item.get("body", "")).endswith(".html")
        changes[HTML_BODY_INPUT_KEY if html else BODY_INPUT_KEY] = body
    try:
        staged, _ = stage_update(staged, target, changes, now, editor=USER_EDITOR)
    except MindmapError as error:
        failed.extend(_invalid(edit, error) for edit in applied)
    return staged, failed


def _adopt(item: dict[str, object], key: str | None) -> dict[str, object]:
    """採用する案を切り替える。`None` は採用を解除し、決定済みなら未決定に戻す。"""
    if key is not None:
        switched, _ = switch_adopted(as_item(item, "decisions"), key)
        return dict(switched)
    raw_options = item.get("options")
    options = [
        {name: entry for name, entry in option.items() if name != "adopted"}
        for option in (raw_options if is_list(raw_options) else [])
        if is_dict(option)
    ]
    status = _UNDECIDED_STATUS if item.get("status") == _DECIDED_STATUS else item.get("status")
    return {**item, "options": options, "status": status}


def _predict_ids(staged: Staged, adds: list[PendingEdit]) -> dict[str, str]:
    """追加する項目の ID を、種類ごとに仮の ID の順で予約から振る（参照の置き換えに先に使用する）。"""
    taken = [entry["id"] for entry in removed_items(staged.changes)]
    by_kind: dict[Kind, list[PendingEdit]] = {}
    for edit in adds:
        by_kind.setdefault(_KIND_BY_STEM[str(edit.key)], []).append(edit)
    mapping: dict[str, str] = {}
    for kind, group in by_kind.items():
        ids = reserve_ids(
            staged.workspace.root, kind, staged.items[kind], taken, count=len(group)
        )
        mapping.update({edit.target: item_id for edit, item_id in zip(group, ids, strict=True)})
    return mapping


def _resolve_temp_refs(item: dict[str, object], mapping: dict[str, str]) -> dict[str, object]:
    """参照のキーの値の仮の ID を、振った ID に置き換える。"""
    resolved = dict(item)
    for key in REF_KEYS:
        value = resolved.get(key)
        if is_list(value):
            resolved[key] = [_resolve_entry(entry, mapping) for entry in value]
    return resolved


def _resolve_entry(entry: object, mapping: dict[str, str]) -> object:
    """`related` の要素は `to`、`sources` の要素はそのまま、仮の ID を振った ID に置き換える。"""
    target = entry.get("to") if is_dict(entry) else None
    if is_dict(entry) and isinstance(target, str):
        return {**entry, "to": mapping.get(target, target)}
    if isinstance(entry, str):
        return mapping.get(entry, entry)
    return entry


def _body_input(item: dict[str, object]) -> dict[str, object]:
    """追加する項目の `body`（本文の文字列）を、`body_markdown` の入力にする。"""
    if _BODY_KEY not in item:
        return item
    return {
        **{name: entry for name, entry in item.items() if name != _BODY_KEY},
        BODY_INPUT_KEY: item[_BODY_KEY],
    }


def _missing_refs(
    staged: Staged, edits: list[PendingEdit], mapping: dict[str, str], skip: set[str]
) -> list[BlockedEdit]:
    """参照のキーの値が、記録に無い項目を指している編集を挙げる。"""
    existing = {item["id"] for kind in KINDS for item in staged.items[kind]}
    blocked: list[BlockedEdit] = []
    for edit in edits:
        if edit.id in skip:
            continue
        if edit.op == "set" and edit.key in REF_KEYS:
            values = {str(edit.key): edit.value}
        elif edit.op == "item-add":
            values = _resolve_temp_refs(dict(edit.value) if is_dict(edit.value) else {}, mapping)
        else:
            continue
        for name, entry in values.items():
            if name not in REF_KEYS:
                continue
            ids = [ref.get("to") if is_dict(ref) else ref for ref in (entry if is_list(entry) else [entry])]
            missing = [ref for ref in ids if isinstance(ref, str) and ref not in existing]
            if missing:
                blocked.append(
                    BlockedEdit(
                        id=edit.id,
                        reason="invalid",
                        detail=f"{name}: {'、'.join(missing)} が記録にありません",
                    )
                )
                break
    return blocked


def _remove_items(
    staged: Staged, edits: list[PendingEdit], find_referrers: FindReferrers
) -> tuple[Staged, list[BlockedEdit]]:
    """項目の削除を適用する。同じ保存で指す側が残る項目は削除せず、指している項目を挙げる。"""
    removals = [edit for edit in edits if edit.op == "item-remove"]
    if not removals:
        return staged, []
    removed_ids = {edit.target for edit in removals}
    # 削除する項目を除いた後の並びで、ほかの記録が指しているかを確認する
    remaining = {
        kind: [item for item in staged.items[kind] if item["id"] not in removed_ids]
        for kind in KINDS
    }
    after = replace(staged.workspace, items=remaining)
    blocked: list[BlockedEdit] = []
    for edit in removals:
        referrers = find_referrers(after, edit.target)
        if referrers:
            refs = list(dict.fromkeys(line.split(": ")[1] for line in referrers))
            blocked.append(
                BlockedEdit(
                    id=edit.id,
                    reason="referenced",
                    detail=f"{'、'.join(refs)} が {edit.target} を指しているため削除できません",
                    refs=refs,
                )
            )
            continue
        staged = _remove_staged(staged, edit.target)
    return staged, blocked


def _remove_staged(staged: Staged, item_id: str) -> Staged:
    """1 項目をメモリの上の並びと本文から削除し、削除した項目をまだまとめていない変更に記録する。"""
    workspace = replace(staged.workspace, items=staged.items)
    ref = find_item(workspace, item_id)
    record, seq = advance_seq(staged.changes)
    removed: RemovedItem = {
        "id": item_id,
        "kind": ref.kind,
        "title": ref.item["title"],
        "seq": seq,
        "added_seq": staged.history.get(item_id, {}).get("added_seq", 0),
    }
    record = note_removed(record, removed)
    rows = [row for index, row in enumerate(staged.items[ref.kind]) if index != ref.index]
    name = ref.item.get("body")
    removed_bodies = list(staged.removed_bodies)
    # 本文を持ち、`docs/` にそのファイルがあるときだけ、本文も削除する
    if isinstance(name, str) and read_body(workspace, name) is not None:
        removed_bodies.append(name)
    return replace(
        staged,
        items={**staged.items, ref.kind: rows},
        touched=staged.touched | {ref.kind},
        history={key: row for key, row in staged.history.items() if key != item_id},
        changes=record,
        removed_bodies=removed_bodies,
    )


def _validation_blocked(
    staged: Staged,
    settings_stage: SettingsStage | None,
    edits: list[PendingEdit],
    mapping: dict[str, str],
) -> list[BlockedEdit]:
    """適用した後の記録をスキーマと案・状態の決まりに通し、合わない箇所を引き起こした編集に紐づけて挙げる。"""
    raw: dict[str, object] = dict(staged.workspace.raw)
    for kind in staged.touched:
        raw[KINDS[kind].file] = {"items": staged.items[kind]}
    if settings_stage is not None:
        raw[SETTINGS_FILE] = settings_stage.settings
    problems = validate_workspace(replace(staged.workspace, items=staged.items, raw=raw))
    touched_files = {KINDS[kind].file for kind in staged.touched}
    if settings_stage is not None:
        touched_files.add(SETTINGS_FILE)
    blocked: list[BlockedEdit] = []
    for problem in problems:
        if problem.file not in touched_files:
            continue
        for edit in edits:
            if _causes(edit, problem.id, problem.file, mapping):
                blocked.append(
                    BlockedEdit(
                        id=edit.id,
                        reason="invalid",
                        detail=f"{problem.key}: {problem.detail}",
                    )
                )
    return blocked


def _causes(edit: PendingEdit, item_id: str | None, file: str, mapping: dict[str, str]) -> bool:
    """スキーマに合わない箇所（ファイルと項目の ID）を、この編集が引き起こしたかを返却する。"""
    if file == SETTINGS_FILE:
        return edit.op == "setting"
    if edit.op == "setting" or item_id is None:
        return False
    return mapping.get(edit.target, edit.target) == item_id


def _invalid(edit: PendingEdit, error: MindmapError) -> BlockedEdit:
    """適用されなかった編集を、エラーの理由つきの `invalid` にする。"""
    detail = str(error)
    if error.lines:
        detail = f"{detail}: {'、'.join(error.lines)}"
    return BlockedEdit(id=edit.id, reason="invalid", detail=detail)


def _number_of(identifier: str) -> int:
    """`E-3`・`new-2` の形式の ID の連番を返却する。"""
    return int(identifier.rsplit("-", 1)[1])


def _edit_dict(edit_file: EditFile) -> EditsFileRecord:
    """保存待ちの編集のファイルを YAML に書き込む辞書にする。"""
    items: list[EditRecord] = []
    for edit in edit_file.items:
        entry: EditRecord = {
            "id": edit.id,
            "target": edit.target,
            "op": edit.op,
            "key": edit.key,
            "value": edit.value,
            "before": edit.before,
            "base": edit.base,
            "created": edit.created,
        }
        if edit.real_path is not None:
            entry["file"] = {"real_path": edit.real_path}
        items.append(entry)
    return {"seq": edit_file.seq, "new_seq": edit_file.new_seq, "items": items}


def _write_edits(root: Path, edit_file: EditFile) -> None:
    """`edits.yaml` を一時ファイルに書き込んでから置き換える。"""
    path = records_root(root) / EDITS_FILE
    try:
        temp = write_temp(path, dump_yaml(_edit_dict(edit_file)))
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった: 書き込んだ一時ファイルを残さない
        remove_files([temp])
        raise write_failed(path, error) from error
