"""ツールごとの処理（引数 → 各機能 → 結果の辞書）。"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml

from builder import export_preview, validate_export_out
from checker import check_workspace
from change_detection import accept_written
from errors import (
    AdoptedOptionError,
    ArgumentError,
    ConcurrentWriteError,
    ItemNotFoundError,
    LastOptionError,
    OptionExistsError,
    OpenTasksRemainError,
    OptionNotFoundError,
    SchemaMismatchError,
    WriteFailedError,
)
from external_docs import ExternalRef, check_external, external_target
from history import (
    SUMMARY_MAX_LENGTH,
    Changes,
    ItemHistory,
    advance_seq,
    changes_since,
    commit_pending,
    flush_pending,
    history_limit,
    load_changes,
    load_item_history,
    make_entry,
    note_pending,
    pending_view,
    removed_items,
    Writer,
    stack_history,
)
from ids import reserve_ids
from kinds import (
    BODY_REF_PREFIX,
    EDITOR,
    KINDS,
    RECORD_DIR,
    SETTINGS_FILE,
    Kind,
    id_number,
    records_root,
    workspace_path,
)
from migrator import count_steps
from presets import PRESETS_KEY, preset_counts
from project_index import DEFAULT_PORT
from read_point import save_read_seq
from readme import README_FILE, write_readme
from settings_update import update_settings
from store import (
    CHANGES_FILE,
    OPTIONS_OPTIONAL_STATUSES,
    WHOLE_PATH,
    BatchChange,
    BodyWrite,
    Change,
    NowFn,
    Workspace,
    as_item,
    as_option,
    as_settings,
    build_mismatch_error,
    create_workspace,
    dump_yaml,
    find_item,
    is_dict,
    format_path,
    is_legacy_problem,
    load_validators,
    load_workspace,
    load_yaml_text,
    now_utc,
    read_body,
    read_kind_items,
    remove_files,
    schema_errors,
    require_workspace,
    save_batch,
    save_change,
    validate_workspace,
    write_failed,
    write_temp,
)
from tag_text import compact_tags
from threads import (
    create_thread,
    list_threads,
    mark_read as mark_thread_read,
    publish_threads,
    reply_thread,
    set_thread_status,
    update_thread,
    view_thread,
)
from versions import read_plugin_version
from record_types import DecisionItem, DecisionOption, Item, UserChoice

logger = logging.getLogger(__name__)


class PreviewStarter(Protocol):
    """ワークスペースを配り始める配信の台帳（serve の PreviewRegistry が満たす）。"""

    def start(self, root: Path) -> tuple[str, bool]:
        """そのワークスペースを配り始め、画面の URL と今配り始めたかを返却する。"""
        ...


class PreviewUrlSource(Protocol):
    """配っているワークスペースの URL を参照する配信の台帳（serve の PreviewRegistry が満たす）。"""

    def url_of(self, root: Path) -> str | None:
        """そのワークスペースを配っていれば画面の URL を、配っていなければ None を返却する。"""
        ...

# 前のバージョンの形式の問題の詳細に続ける案内
_MIGRATE_HINT = "（起動スクリプトでワークスペースを開き直すと今の形式に移せます）"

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
_HTML_BODY_KIND: Kind = "doc"

# `item` で引き渡す本文のキー（どちらも YAML には残さない）
_BODY_INPUT_KEYS = (BODY_INPUT_KEY, HTML_BODY_INPUT_KEY)

# 項目の中身のエラーの行に付けるファイル名の代わり
_ITEM_NAME = "item"

# `values` の 1 要素が持つ、文字列で引き渡させるキー
_VALUE_KEYS = ("file", "key", "value")

# `edit_option` の `option` に引き渡せるキー
OPTION_KEYS = ("content", "pros", "cons", "note", "reason", "recommended")

# 検討事項の案を採用したときに入る状態
DECIDED_STATUS = "決定済み"

# 手番を返却する commit で残っていると拒むタスクの状態
_OPEN_TASK_STATUSES = ("未着手", "進行中")

# 保存待ちの編集の仮の ID（`new-{連番}`）を、振った ID に置き換える参照の場所（`related` は各要素の `to`）
REF_KEYS = ("related", "sources")

# `next_id` の `count` の上限
NEXT_ID_MAX_COUNT = 50

# 検討事項の ID の頭（`edit_option` が受ける ID）
_DECISION_PREFIX = "D-"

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
    """指定した記号の案だけを採用にし、状態を決定済みにして利用者の選択を除外した新規の項目と、それまで採用していた案の記号を返却する。"""
    # 読み込んだ案は検証の前の値なので、辞書でない要素を飛ばす
    entries: list[object] = [*(item.get("options") or ())]
    options = [as_option(entry) for entry in entries if is_dict(entry)]
    keys = [str(option.get("key")) for option in options]
    # 検討事項がその記号の案を持たない
    if key not in keys:
        raise OptionNotFoundError(f"案がありません: {key}（持っている案: {', '.join(keys)}）")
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


def run_init(root: Path, settings: Mapping[str, object]) -> dict[str, object]:
    """`settings` でワークスペースを作る。"""
    version = read_plugin_version()
    files = create_workspace(
        root, as_settings(settings), version=str(version), applied=count_steps(version)
    )
    return {"workspace": str(root.resolve()), "files": files}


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
            raise OptionExistsError(f"{prefix}: 同じ記号の案が既にあります")
        added = [*options, {"key": key, **(option or {})}]
        return [as_option(entry) for entry in _apply_recommended(added, key, option or {})]
    # 修正する・削除するは、その記号の案が要る
    if position is None:
        raise OptionNotFoundError(f"{prefix}: その記号の案がありません")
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
        raise AdoptedOptionError(
            f"{prefix}: 採用している案は削除できません。先に adopt で採用をほかの案へ移してください"
        )
    # 案を必須にする状態の検討事項は、最後の案を削除できない
    status = item.get("status")
    if len(options) == 1 and status not in OPTIONS_OPTIONAL_STATUSES:
        raise LastOptionError(
            f"{prefix}: 状態 {status} の検討事項は案を 1 つ以上持ちます。先に add で別の案を追加してください"
        )
    del options[position]
    return [as_option(entry) for entry in options]


def _apply_recommended(
    options: list[dict[str, Any]], key: str, option: dict[str, Any]
) -> list[dict[str, Any]]:
    """`option` が推奨のマーカーを持つとき、マーカーを起動する（ほかの案のマーカーは除外する）か、除外した案のキーを削除する。"""
    # 推奨のマーカーを引き渡していない
    if "recommended" not in option:
        return options
    marked = option["recommended"] is True
    for entry in options:
        # マーカーを起動するときは指した案以外の、除外するときは指した案の、マーカーのキーを削除する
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
    added: dict[str, Any] = {"id": item_id}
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
    row, record = _stack_changes(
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


def run_update_settings(root: Path, settings: dict[str, object]) -> dict[str, object]:
    """設定のキーを置き換えて書き込む。"""
    return update_settings(root, settings)


def run_adopt(root: Path, item_id: str, key: str, now: NowFn = now_utc) -> dict[str, object]:
    """検討事項の採用する案を切り替えて書き込む。ほかが間に書き込んだら 1 回だけ再読み込みして当て直す。"""
    try:
        previous, previous_status, user_choice = _adopt_once(root, item_id, key, now)
    except ConcurrentWriteError:
        previous, previous_status, user_choice = _adopt_once(root, item_id, key, now)
    return {
        "id": item_id,
        "adopted": key,
        "previous": previous,
        "status": DECIDED_STATUS,
        "previous_status": previous_status,
        "user_choice": user_choice,
    }


def _adopt_once(
    root: Path, item_id: str, key: str, now: NowFn
) -> tuple[str | None, str, UserChoice | None]:
    """読み込んで採用を切り替えて書き込み、それまで採用していた案の記号と前の状態と片付けた利用者の選択を返却する。"""
    workspace = load_workspace(root)
    timestamp = now()
    loaded = load_changes(root)
    # 外部の変更が入っていれば、先に外部の変更のまとまりにする
    record = flush_pending(loaded, "ai", timestamp)
    rows = load_item_history(root)
    ref = find_item(workspace, item_id)
    # 検討事項以外の項目は案を持たない
    if ref.kind != "decision":
        raise ItemNotFoundError(f"検討事項がありません: {item_id}")
    decision = as_item(ref.item, "decision")
    user_choice = decision.get("user_choice")
    switched, previous = switch_adopted(decision, key)
    previous_status = decision["status"]
    row: ItemHistory = {**rows.get(item_id, {}), "updated": timestamp, "updated_by": EDITOR}
    # 本文は変えないので、前後の本文は同じ（読み込まない）
    row, noted = _stack_changes(
        workspace,
        record,
        row=row,
        before_item=ref.item,
        after_item=switched,
        before_body=None,
        after_body=None,
        at=timestamp,
    )
    items = list(workspace.items["decision"])
    items[ref.index] = switched
    written = save_change(
        workspace,
        Change(
            kind="decision",
            items=items,
            history={**rows, item_id: row},
            changes=dict(noted) if noted != loaded else None,
        ),
    )
    accept_written(workspace.root, written)
    return previous, previous_status, user_choice


def run_edit_option(
    root: Path,
    item_id: str,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, object] | None,
    now: NowFn = now_utc,
) -> dict[str, object]:
    """検討事項の案を 1 つ追加する・修正する・削除する。"""
    # 検討事項の ID でない
    if not item_id.startswith(_DECISION_PREFIX):
        raise ArgumentError("id", "検討事項の ID（D-）を渡してください")
    try:
        options, result = _edit_option_once(root, item_id, action, key, option, now)
    except ConcurrentWriteError:
        options, result = _edit_option_once(root, item_id, action, key, option, now)
    changed = result["changed"]
    return {
        "id": item_id,
        "file": result["file"],
        "options": options,
        "changed": isinstance(changed, list) and "options" in changed,
    }


def _edit_option_once(
    root: Path,
    item_id: str,
    action: Literal["add", "update", "remove"],
    key: str,
    option: dict[str, object] | None,
    now: NowFn,
) -> tuple[list[DecisionOption], dict[str, object]]:
    """読み込んで案の書き換えを適用して書き込み、新規の案の並びと更新の結果を返却する。"""
    staged = _start_staged(root, now)
    ref = find_item(replace(staged.workspace, items=staged.items), item_id)
    decision = as_item(ref.item, "decision")
    options = apply_option_edit(decision, action, key, option)
    # 並びを丸ごと引き渡して更新を適用する（options は引き渡せないキーに入っていない）
    update: dict[str, object] = {"options": options}
    # 利用者が選んだ案を削除した: 利用者の選択も削除する
    user_choice = decision.get("user_choice")
    if action == "remove" and user_choice is not None and user_choice.get("key") == key:
        update[USER_CHOICE_KEY] = None
    new_staged, result = stage_update(staged, item_id, update, now)
    written = save_batch(staged.workspace, _batch_of(new_staged, staged.original))
    accept_written(staged.workspace.root, written)
    return options, result


def run_user_choices(root: Path) -> dict[str, object]:
    """利用者がプレビューで案を選んで送信した検討事項を、送信した日時の古い順に返却する（何も書き込まない）。"""
    workspace = load_workspace(root)
    # decisions.yaml がスキーマか案と状態の決定しに合わなければ返却しない
    problems = [
        problem for problem in validate_workspace(workspace) if problem.file == KINDS["decision"].file
    ]
    if problems:
        raise build_mismatch_error(problems, workspace)
    chosen = []
    for index, entry in enumerate(workspace.items["decision"]):
        item = as_item(entry, "decision")
        user_choice = item.get("user_choice")
        if not isinstance(user_choice, dict):
            continue
        option = next(
            (
                entry
                for entry in item.get("options") or []
                if entry.get("key") == user_choice["key"]
            ),
            {},
        )
        chosen.append(
            (
                user_choice["at"],
                index,
                {
                    "id": item["id"],
                    "title": item["title"],
                    "status": item["status"],
                    "key": user_choice["key"],
                    "content": option.get("content"),
                    "at": user_choice["at"],
                },
            )
        )
    return {"items": [entry for _at, _index, entry in sorted(chosen, key=lambda row: row[:2])]}


def run_next_id(root: Path, kind: str, *, count: int = 1) -> dict[str, list[str]]:
    """種類ごとの次の ID を、予約と合わせて `count` 個振る（ファイルは書き込まない）。"""
    # 決めた種類でない
    if kind not in KINDS:
        raise ArgumentError("kind", f"{'・'.join(KINDS)} のどれかを渡してください")
    # 振る数が範囲の外
    if not 1 <= count <= NEXT_ID_MAX_COUNT:
        raise ArgumentError("count", f"1〜{NEXT_ID_MAX_COUNT} の整数で渡してください")
    require_workspace(root)
    items = read_kind_items(root, kind)
    taken = [removed["id"] for removed in removed_items(load_changes(root))]
    return {"ids": reserve_ids(root.resolve(), kind, items, taken, count=count)}


def run_changes_since_read(root: Path) -> dict[str, object]:
    """読み込んだ時点からの変更を並べ、前回参照した時点を進めて書き込む。"""
    workspace = load_workspace(root)
    record = load_changes(root)
    result = changes_since(workspace, record)
    # 前回参照した時点だけを書き込む（項目の YAML と changes.yaml は書き込まず、今ある違反では止めない）
    save_read_seq(root, record["last_seq"])
    return result


def check_hand_back(root: Path) -> None:
    """`tasks.yaml` に状態が未着手・進行中のタスクがあれば OpenTasksRemainError を送出する。"""
    spec = KINDS["task"]
    path = records_root(root) / spec.file
    # tasks.yaml が無い: タスク 0 件
    if not path.is_file():
        return
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        # YAML として読み込めない: 全体の問題として送出する
        reason = " ".join(str(error).split())
        raise SchemaMismatchError(
            [f"{spec.file}: {WHOLE_PATH}: YAML として読めません: {reason}"]
        ) from error
    errors = sorted(
        schema_errors(load_validators()[spec.schema], value),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    # スキーマに合わない: 合わない箇所ごとの行を持って送出する
    if errors:
        raise SchemaMismatchError(
            [f"{spec.file}: {format_path(error.absolute_path)}: {error.message}" for error in errors]
        )
    items = value.get("items") or [] if isinstance(value, dict) else []
    open_tasks = sorted(
        (item for item in items if item.get("status") in _OPEN_TASK_STATUSES),
        key=lambda item: id_number(item["id"]),
    )
    # 未着手・進行中のタスクが残っている: ID の番号の順に並べて拒む
    if open_tasks:
        raise OpenTasksRemainError(
            [f"{item['id']}: {item['status']}: {item['title']}" for item in open_tasks]
        )


def run_commit(
    root: Path, summary: str, now: NowFn = now_utc, *, hand_back: bool = False
) -> dict[str, object]:
    """まだまとめていない変更を説明つきの 1 つのまとまりにして書き込み、公開していない AI のスレッドの書き込みを公開する。"""
    text = summary.strip()
    # 説明が空白だけか、長すぎる
    if not text or len(text) > SUMMARY_MAX_LENGTH:
        raise ArgumentError(
            "summary", f"前後の空白を除いて 1〜{SUMMARY_MAX_LENGTH} 文字で渡してください"
        )
    require_workspace(root)
    # 手番を返却する commit: まとめる前にタスクの状態を検証する（外部の変更もまとめない）
    if hand_back:
        check_hand_back(root)
    at = now()
    loaded = load_changes(root)
    # 外部の変更が入っていれば、先に外部の変更のまとまりにする
    flushed = flush_pending(loaded, "ai", at)
    committed, change_set = commit_pending(flushed, text, at, by="ai")
    # まとめる自分の書き換えが無い: 外部の変更のまとまりだけを書き込む（あれば）
    if change_set is None:
        if flushed != loaded:
            _write_changes(root, flushed)
        return {
            "id": None,
            "at": None,
            "summary": None,
            "added": [],
            "changed": [],
            "removed": [],
            "published": publish_threads(root, set_id=None),
        }
    _write_changes(root, committed)
    # まとまりを書き込んだ後に公開する（失敗したら、公開していないものは次の呼び出しで公開する）
    published = publish_threads(root, set_id=change_set["id"])
    return {
        "id": change_set["id"],
        "at": change_set["at"],
        "summary": change_set["summary"],
        "added": change_set["added"],
        "changed": change_set["changed"],
        "removed": [
            {"id": removed["id"], "kind": removed["kind"], "title": removed["title"]}
            for removed in change_set.get("removed", [])
        ],
        "published": published,
    }


def run_pending(root: Path) -> dict[str, object]:
    """まだまとめていない変更を、出力の構造にする。"""
    workspace = load_workspace(root)
    return pending_view(workspace, load_changes(root))


def run_check(root: Path, *, port: int = DEFAULT_PORT) -> dict[str, object]:
    """点検して（外部の資料を含む）、問題の有無・問題の並び・警告の並びを返却する。前のバージョンの形式の問題には開き直しを案内する。"""
    workspace = load_workspace(root)
    problems = check_workspace(workspace)
    external_warnings: list[dict[str, str]] = []
    docs = [as_item(item, "doc") for item in workspace.items["doc"]]
    # 外部の資料がある: 配信元の文書を確認した問題と警告を追加する
    if any(ExternalRef.of(item) is not None for item in docs):
        external_problems, external_warnings = check_external(docs, port=port, cwd=root)
        problems = [*problems, *external_problems]
    rows = []
    for problem in problems:
        row = asdict(problem)
        # 前のバージョンの形式から来た問題: 詳細に開き直しでの移し方を続ける
        # （問題の file は `.mindstella/` から始まるので、記録のフォルダからのパスに戻して見分ける）
        relative = replace(problem, file=problem.file.removeprefix(f"{RECORD_DIR}/"))
        if is_legacy_problem(relative, workspace):
            row["detail"] += _MIGRATE_HINT
        rows.append(row)
    return {
        "ok": not problems,
        "problems": rows,
        "warnings": [*_empty_preset_warnings(workspace), *external_warnings],
    }


def _empty_preset_warnings(workspace: Workspace) -> list[dict[str, str]]:
    """どの項目にも該当しないプリセットごとの `empty_preset` の警告を、`presets` の順に返却する。"""
    counts = preset_counts(workspace)
    presets = workspace.settings.get(PRESETS_KEY)
    warnings: list[dict[str, str]] = []
    # 読み込んだ設定は検証の前の値なので、辞書でないプリセットを数えない
    entries: list[object] = list(presets) if isinstance(presets, list) else []
    for index, entry in enumerate(entries):
        name = entry.get("name") if is_dict(entry) else None
        # 件数が 0 のプリセットだけ（構造の崩れたプリセットは数えず、スキーマの問題として返却する）
        if isinstance(name, str) and counts.get(name) == 0:
            warnings.append(
                {
                    "kind": "empty_preset",
                    "file": f"{RECORD_DIR}/{SETTINGS_FILE}",
                    "key": f"{PRESETS_KEY}[{index}]",
                    "detail": f"{name}: どの項目にも該当しません",
                }
            )
    return warnings


def run_export(root: Path, out: Path, now: NowFn = now_utc) -> dict[str, object]:
    """書き出す先を確認して配る書き出しを書き込み、そのパスを返却する。"""
    # ワークスペースを読み込む前に確認する（誤った out では何も読み込まず、書き込まない）
    resolved = validate_export_out(out)
    path = export_preview(load_workspace(root), out=resolved, built_at=now())
    return {"path": str(path)}


def run_preview_url(root: Path, previews: PreviewStarter, *, diff: str | None = None) -> dict[str, object]:
    """ワークスペースを確認して配信を起動し（立っていればそのまま）、URL を返却する。起動したときは直下の README にも URL を書き込む。`diff` を引き渡したときは、そのまとまりの差分を開く URL にする。"""
    require_workspace(root)
    # まとまりを指すときは、配信を起動する前に記録にあるかを確認する
    if diff is not None and all(change_set["id"] != diff for change_set in load_changes(root)["sets"]):
        raise ArgumentError("diff", f"記録に無いまとまりです: {diff}")
    url, started = previews.start(root)
    # この呼び出しで起動したときだけ、README のプレビューのセクションを URL にする
    if started:
        try:
            write_readme(root, preview_url=url)
        except WriteFailedError as error:
            # README を書き込めなくても配信は止めず、URL を返却する
            logger.warning("README を書けなかった: %s", error)
    # README には時点を持たない URL を書き込み、返却する URL にだけ search の diff を付ける
    return {"url": url if diff is None else f"{url}?diff={diff}", "workspace": str(root), "started": started}


def run_readme(root: Path, previews: PreviewUrlSource) -> dict[str, object]:
    """ワークスペースを確認し、直下の README を今の値と配っている URL で書き直す。"""
    require_workspace(root)
    url = previews.url_of(root)
    written = write_readme(root, preview_url=url)
    return {"path": str(root / README_FILE), "written": written, "preview_url": url}


def run_threads(
    root: Path, status: str | None, tag: str | None, unread: bool, awaiting: bool
) -> dict[str, object]:
    """スレッドを絞ったキーだけの一覧を出力の構造にする。"""
    # 決定した値でない状態
    if status not in (None, "open", "closed", "all"):
        raise ArgumentError("status", "open・closed・all のどれかを渡してください")
    rows = list_threads(
        load_workspace(root),
        status=status,
        tag=tag,
        unread=unread,
        awaiting=awaiting,
    )
    return {"items": rows}


def run_thread(
    root: Path,
    thread_id: str,
    unread_only: bool,
    *,
    lock: Callable[[], AbstractContextManager[None]],
    port: int = DEFAULT_PORT,
) -> dict[str, object]:
    """スレッド 1 件を返却し（向けた資料が外部の資料なら `target_external` を付ける）、返却した未読の書き込みを既読にする。未読が無ければ鍵を取らない。"""
    require_workspace(root)
    view, unread_ids = view_thread(root, thread_id, unread_only=unread_only)
    # 未読を返却した: 鍵の中で既読にする
    if unread_ids:
        with lock():
            mark_thread_read(root, thread_id, unread_ids)
    # 向けた資料が外部の資料: 直コミットに使用する今の値を鍵の外で取得する
    target = view.get("target")
    item = next((row for row in read_kind_items(root, "doc") if row.get("id") == target), None)
    ref = None if item is None else ExternalRef.of(as_item(item, "doc"))
    view["target_external"] = None if ref is None else external_target(ref, port=port, cwd=root)
    return view


def run_new_thread(
    root: Path,
    body: str,
    summary: str,
    tags: list[str] | None,
    target: str | None,
    now: NowFn = now_utc,
) -> dict[str, object]:
    """AI の書き込みを最初の 1 件にしたスレッドを起動し、出力の構造にする。"""
    thread_id, post_id, created = create_thread(
        load_workspace(root), body=body, summary=summary, tags=tags, target=target, now=now
    )
    return {"id": thread_id, "post": post_id, "created": created, "published": False}


def run_reply(
    root: Path,
    thread_id: str,
    body: str,
    summary: str,
    take: bool,
    now: NowFn = now_utc,
) -> dict[str, object]:
    """スレッドへ返信し、出力の構造にする。"""
    require_workspace(root)
    post_id, created, taken = reply_thread(
        root, thread_id, body=body, summary=summary, take=take, now=now
    )
    return {
        "id": thread_id,
        "post": post_id,
        "created": created,
        "taken": taken,
        "published": False,
    }


def run_set_thread_status(
    root: Path, thread_id: str, status: str, reason: str | None, now: NowFn = now_utc
) -> dict[str, object]:
    """作成者を AI にしてスレッドの状態を変え、出力の構造にする。"""
    require_workspace(root)
    changed = set_thread_status(root, thread_id, status=status, reason=reason, author="ai", now=now)
    return {"id": thread_id, "status": status, "changed": changed, "published": not changed}


def run_update_thread(
    root: Path,
    thread_id: str,
    summary: str | None,
    tags: list[str] | None,
    take: bool,
    now: NowFn = now_utc,
) -> dict[str, object]:
    """スレッドの要約とタグを書き換え、出力の構造にする。"""
    require_workspace(root)
    taken = update_thread(root, thread_id, summary=summary, tags=tags, take=take, now=now)
    return {"id": thread_id, "taken": taken}


def _read_item_body(workspace: Workspace, item: Item) -> str | None:
    """項目の `body` が指す本文を読み込む（`body` を持たないか、ファイルが無ければ None）。"""
    name = item.get("body")
    return read_body(workspace, name) if isinstance(name, str) else None


def _stack_changes(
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


def _start_staged(root: Path, now: NowFn = now_utc) -> Staged:
    """ワークスペース・履歴・まとまりを読み込み、まだ何も適用していない `Staged` を作る（外部の変更は先にまとめる）。"""
    workspace = load_workspace(root)
    loaded = load_changes(root)
    return Staged(
        workspace=workspace,
        items=workspace.items,
        touched=frozenset(),
        bodies={},
        history=load_item_history(root),
        changes=flush_pending(loaded, "ai", now()),
        original=loaded,
    )


def _batch_of(staged: Staged, original: Changes | None) -> BatchChange:
    """適用した書き換えを、書き込む変更にする（履歴・まとまりは変わったときだけ書き込む）。"""
    rows = load_item_history(staged.workspace.root)
    return BatchChange(
        items={kind: staged.items[kind] for kind in KINDS if kind in staged.touched},
        bodies=list(staged.bodies.values()),
        history=dict(staged.history) if staged.history != rows else None,
        changes=dict(staged.changes) if staged.changes != original else None,
        removed_bodies=list(staged.removed_bodies),
    )


def _write_changes(root: Path, record: Changes) -> None:
    """`changes.yaml` を、一時ファイルを書き込んでから置き換えて書き込む。"""
    path = records_root(root) / CHANGES_FILE
    try:
        temp = write_temp(path, dump_yaml(record))
    except OSError as error:
        raise write_failed(path, error) from error
    try:
        os.replace(temp, path)
    except OSError as error:
        # 置き換えられなかった: 書き込んだ一時ファイルを残さない
        remove_files([temp])
        raise write_failed(path, error) from error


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

