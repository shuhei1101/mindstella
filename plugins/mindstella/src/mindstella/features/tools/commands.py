"""ツールごとの処理（引数 → 各機能 → 結果の辞書）。"""

from __future__ import annotations

import logging
import os
from dataclasses import asdict, replace
from typing import TYPE_CHECKING, Literal

import yaml

from mindstella.features.change_detection.change_detection import accept_written, detect_now
from mindstella.features.checks.body_check import inspect_bodies, settle_inspection, warning_lines
from mindstella.features.checks.checker import check_workspace
from mindstella.features.claude_md.claude_md import target_file_of, with_git_tracked
from mindstella.features.external_docs import ExternalRef, check_external, external_target
from mindstella.features.history.history import (
    SUMMARY_MAX_LENGTH,
    Changes,
    ItemHistory,
    changes_since,
    commit_pending,
    drop_body_waiting,
    flush_pending,
    load_changes,
    load_item_history,
    pending_view,
    removed_items,
    waiting_bodies,
)
from mindstella.features.history.read_point import save_read_seq
from mindstella.features.migration.migrator import count_steps
from mindstella.features.preview.builder import export_preview, validate_export_out
from mindstella.features.records.doc_completion import (
    add_open_decisions,
    complete_settled_docs,
    log_completion_skipped,
    save_open_decisions,
)
from mindstella.features.records.ids import reserve_ids
from mindstella.features.records.presets import PRESETS_KEY, preset_counts
from mindstella.features.records.settings_update import update_settings
from mindstella.features.records.staging import (
    DECIDED_STATUS,
    USER_CHOICE_KEY,
    Staged,
    apply_option_edit,
    stack_changes,
    stage_update,
    switch_adopted,
)
from mindstella.features.threads.threads import (
    HEAD_CHARS,
    PostFeedback,
    StatusChange,
    Thread,
    ThreadReply,
    create_thread,
    drop_pending_feedback,
    edit_threads,
    has_pending_feedback,
    list_threads,
    load_threads,
    publish_threads,
    record_feedback,
    reply_thread,
    set_thread_status,
    thread_number,
    titles_in,
    undecided_threads,
    update_thread,
    view_thread,
)
from mindstella.features.threads.threads import (
    mark_read as mark_thread_read,
)
from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.errors import (
    ArgumentError,
    BodyWarningsError,
    ConcurrentWriteError,
    FeedbackTaskNotFoundError,
    HandBackRejectedError,
    ItemNotFoundError,
    MindmapError,
    OptionNotFoundError,
    SchemaMismatchError,
    ThreadNotFoundError,
    WriteFailedError,
)
from mindstella.shared.kinds import (
    EDITOR,
    KINDS,
    RECORD_DIR,
    SETTINGS_FILE,
    id_number,
    records_root,
    statuses_with,
)
from mindstella.shared.readme import README_FILE, write_readme
from mindstella.shared.store import (
    CHANGES_FILE,
    SETTINGS_SCHEMA,
    WHOLE_PATH,
    BatchChange,
    Change,
    NowFn,
    Workspace,
    as_item,
    as_settings,
    build_mismatch_error,
    create_workspace,
    dump_yaml,
    find_item,
    format_path,
    is_dict,
    is_legacy_problem,
    is_list,
    load_validators,
    load_workspace,
    load_yaml_text,
    now_utc,
    read_kind_items,
    remove_files,
    require_workspace,
    save_batch,
    save_change,
    schema_errors,
    validate_workspace,
    write_failed,
    write_temp,
)
from mindstella.shared.versions import read_plugin_version
from mindstella.shared.workspace_rule import is_claude_md_target

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence, Sized
    from contextlib import AbstractContextManager
    from pathlib import Path

    from mindstella.features.checks.body_check import BodyCheckOutcome, BodyInspection
    from mindstella.features.claude_md.claude_md import ClaudeMdFile, FindClaudeMd
    from mindstella.features.history.history import SetBodyCheck
    from mindstella.features.tools.tool_inputs import (
        AdoptItem,
        FeedbackItem,
        ReplyItem,
        StatusItem,
        UpdateItem,
    )
    from mindstella.shared.record_types import DecisionOption
    from mindstella.shared.server_context import PreviewStarter, PreviewUrlSource

logger = logging.getLogger("commands")


# 前のバージョンの形式の問題の詳細に続ける案内
_MIGRATE_HINT = "（起動スクリプトでワークスペースを開き直すと今の形式に移せます）"

# 手番を返却する commit で残っていると拒むタスクの状態
_OPEN_TASK_STATUSES = statuses_with("tasks", "open")

# `next_id` の `count` の上限
NEXT_ID_MAX_COUNT = 50

# 複数件を受けるツールが 1 回に受ける件数の上限（非機能要件の「記録の更新とスレッドの操作の時間」）
MAX_ITEMS = 100

# 指摘の登録漏れの確認の設定のキー
_FEEDBACK_CHECK_KEY = "feedback_check"

# 検討事項の ID の頭（`edit_option` が受ける ID）
_DECISION_PREFIX = "D-"


def run_init(root: Path, settings: Mapping[str, object]) -> dict[str, object]:
    """`settings` でワークスペースを作る。"""
    version = read_plugin_version()
    files = create_workspace(
        root, as_settings(settings), version=str(version), applied=count_steps(version)
    )
    return {"workspace": str(root.resolve()), "files": files}


def run_update_settings(root: Path, settings: dict[str, object]) -> dict[str, object]:
    """設定のキーを置き換えて書き込む。"""
    return update_settings(root, settings)


def run_adopt(root: Path, items: Sequence[AdoptItem], now: NowFn = now_utc) -> dict[str, object]:
    """検討事項ごとに採用する案を切り替えて 1 回で書き込む。ほかが間に書き込んだら 1 回だけ再読み込みして全ての件を当て直す。"""
    _check_count("items", items)
    try:
        results = _adopt_once(root, items, now)
    except ConcurrentWriteError:
        results = _adopt_once(root, items, now)
    return {"items": _result_rows([item.id for item in items], results, dict)}


def _adopt_once(
    root: Path, items: Sequence[AdoptItem], now: NowFn
) -> list[dict[str, object] | MindmapError]:
    """読み込んで並びの順に採用を切り替え、切り替えた件があれば 1 回で書き込み、件ごとの結果か例外を返却する。"""
    workspace = load_workspace(root)
    timestamp = now()
    loaded = load_changes(root)
    # 外部の変更が入っていれば、先に外部の変更のまとまりにする
    record = flush_pending(loaded, "ai", timestamp)
    rows = load_item_history(root)
    decisions = list(workspace.items["decisions"])
    results: list[dict[str, object] | MindmapError] = []
    for item in items:
        try:
            index = _decision_index(workspace, item.id)
            before = decisions[index]
            decision = as_item(before, "decisions")
            switched, previous = switch_adopted(decision, item.key)
        except (ItemNotFoundError, OptionNotFoundError) as error:
            # 検討事項か案が無い: この件だけをエラーにし、並び・履歴・まとまりを変えない
            results.append(error)
            continue
        row: ItemHistory = {**rows.get(item.id, {}), "updated": timestamp, "updated_by": EDITOR}
        # 本文は変えないので、前後の本文は同じ（読み込まない）
        row, record = stack_changes(
            workspace,
            record,
            row=row,
            before_item=before,
            after_item=switched,
            before_body=None,
            after_body=None,
            at=timestamp,
        )
        decisions[index] = switched
        rows = {**rows, item.id: row}
        results.append(
            {
                "adopted": item.key,
                "previous": previous,
                "status": DECIDED_STATUS,
                "previous_status": decision["status"],
                "user_choice": decision.get("user_choice"),
            }
        )
    # 切り替えた件がある: 検討事項・履歴・まとまりを 1 回で書き込む
    if any(not isinstance(result, MindmapError) for result in results):
        written = save_change(
            workspace,
            Change(
                kind="decisions",
                items=decisions,
                history=rows,
                changes=dict(record) if record != loaded else None,
            ),
        )
        accept_written(workspace.root, written)
    return results


def _decision_index(workspace: Workspace, item_id: str) -> int:
    """検討事項の並びの中の位置を返却する。項目が無いか検討事項でなければ ItemNotFoundError。"""
    ref = find_item(workspace, item_id)
    # 検討事項以外の項目は案を持たない
    if ref.kind != "decisions":
        msg = f"検討事項がありません: {item_id}"
        raise ItemNotFoundError(msg)
    return ref.index


def _check_count(name: str, values: Sized) -> None:
    """件数が 1 件以上 `MAX_ITEMS` 件以下かを確認する。"""
    # 空か、1 回で処理する上限を超えた: 1 件も処理せずに断る
    if not 1 <= len(values) <= MAX_ITEMS:
        raise ArgumentError(name, f"1〜{MAX_ITEMS} 件を指定してください")


def _result_rows[T](
    ids: Sequence[str],
    results: Sequence[T | MindmapError],
    render: Callable[[T], dict[str, object]],
) -> list[dict[str, object]]:
    """件ごとの結果か例外を、ツールの結果の行にする。例外の件は ID と理由だけを持つ。"""
    return [
        {"id": item_id, "error": "\n".join([str(result), *result.lines])}
        if isinstance(result, MindmapError)
        else {"id": item_id, "error": None, **render(result)}
        for item_id, result in zip(ids, results, strict=True)
    ]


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
        msg = "id"
        raise ArgumentError(msg, "検討事項の ID（D-）を渡してください")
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
    decision = as_item(ref.item, "decisions")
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
    # decisions.yaml がスキーマか案と状態の決まりに合わなければ返却しない
    problems = [
        problem for problem in validate_workspace(workspace) if problem.file == KINDS["decisions"].file
    ]
    if problems:
        raise build_mismatch_error(problems, workspace)
    chosen: list[tuple[str, int, dict[str, object]]] = []
    for index, entry in enumerate(workspace.items["decisions"]):
        item = as_item(entry, "decisions")
        user_choice = item.get("user_choice")
        if not isinstance(user_choice, dict):
            continue
        option = next(
            (
                entry
                for entry in item.get("options") or []
                if entry.get("key") == user_choice["key"]
            ),
            None,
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
                    "content": None if option is None else option.get("content"),
                    "at": user_choice["at"],
                },
            )
        )
    return {"items": [entry for _at, _index, entry in sorted(chosen, key=lambda row: row[:2])]}


def run_next_id(root: Path, kind: str, *, count: int = 1) -> dict[str, list[str]]:
    """種類ごとの次の ID を、予約と合わせて `count` 個振る（ファイルは書き込まない）。"""
    # 決めた種類でない
    if kind not in KINDS:
        msg = "kind"
        raise ArgumentError(msg, f"{'・'.join(KINDS)} のどれかを渡してください")
    # 振る数が範囲の外
    if not 1 <= count <= NEXT_ID_MAX_COUNT:
        msg = "count"
        raise ArgumentError(msg, f"1〜{NEXT_ID_MAX_COUNT} の整数で渡してください")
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


def check_hand_back(
    root: Path, *, warning_lines: Sequence[str] = (), feedback_check: bool = False
) -> None:
    """未着手・進行中のタスクか、扱いを決めていないスレッドか、指摘の登録の指定が無いスレッドが残っていれば、本文の記載の警告の行も並べて HandBackRejectedError を送出する。"""
    task_lines = open_task_lines(root)
    thread_lines = [f"{thread.id}: {_thread_heading(thread)}" for thread in undecided_threads(root)]
    # 確認が有効: 状態と公開の有無を問わず、未指定の書き込みを持つスレッドを並べる
    pending = [thread for thread in load_threads(root) if has_pending_feedback(thread)] if feedback_check else []
    feedback_lines = [
        f"{thread.id}: {_thread_heading(thread)}" for thread in sorted(pending, key=thread_number)
    ]
    # どれかが残っている: 全てをまとめて示して断る
    if task_lines or thread_lines or feedback_lines:
        raise HandBackRejectedError(task_lines, thread_lines, warning_lines, feedback_lines=feedback_lines)


def _read_feedback_check(root: Path) -> bool:
    """設定の `feedback_check.enabled` を返却する。キーが無ければ偽。構造が合わないか設定を参照できなければ SchemaMismatchError を送出する。"""
    try:
        value = load_yaml_text((records_root(root) / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        reason = " ".join(str(error).split())
        raise SchemaMismatchError([f"{SETTINGS_FILE}: {WHOLE_PATH}: 参照できません: {reason}"]) from error
    if not is_dict(value):
        raise SchemaMismatchError([f"{SETTINGS_FILE}: {WHOLE_PATH}: マッピングではありません"])
    # ほかのキーの問題では止めない
    lines = [
        f"{SETTINGS_FILE}: {format_path(error.absolute_path)}: {error.message}"
        for error in schema_errors(load_validators()[SETTINGS_SCHEMA], value)
        if list(error.absolute_path)[:1] == [_FEEDBACK_CHECK_KEY]
    ]
    if lines:
        raise SchemaMismatchError(lines)
    setting = value.get(_FEEDBACK_CHECK_KEY)
    return is_dict(setting) and setting.get("enabled") is True


def _feedback_check_or_none(root: Path) -> bool | None:
    """指摘の登録漏れの確認が有効かを返却する。設定の構造が合わなければ、確認を省くために記録して None を返却する。"""
    try:
        return _read_feedback_check(root)
    except SchemaMismatchError as error:
        reason = "、".join(error.lines)
        logger.warning(
            "mindstella.commit.feedback_check_invalid workspace=%s reason=%s",
            root,
            reason,
            extra={"workspace": str(root), "reason": reason},
        )
        return None


def _feedback_recorder(
    root: Path, feedbacks: Sequence[FeedbackItem | None], *, at: str
) -> Callable[[Thread, FeedbackItem | None, Sequence[str]], Thread]:
    """設定とタスクの ID を 1 回のみ参照し、件ごとの指摘の登録の指定を確認してスレッドに記録する関数を作る。"""
    try:
        enabled = _read_feedback_check(root)
    except SchemaMismatchError:
        # 確認が有効か分からない: 指定が無い書き込みを未指定として残さない
        enabled = False
    # 登録先の指定がある場合のみ、タスクを読み込む
    needs_tasks = any(feedback is not None and feedback.tasks for feedback in feedbacks)
    task_ids = {str(task["id"]) for task in _load_tasks(root)} if needs_tasks else set[str]()

    def _record(thread: Thread, feedback: FeedbackItem | None, taken: Sequence[str]) -> Thread:
        """1 件の指定を確認して記録する。"""
        if feedback is None:
            return record_feedback(thread, None, taken=taken, enabled=enabled)
        _check_feedback(feedback)
        missing = [task_id for task_id in feedback.tasks or [] if task_id not in task_ids]
        if missing:
            raise FeedbackTaskNotFoundError(missing)
        recorded = PostFeedback(status=feedback.status, tasks=feedback.tasks, at=at)
        return record_feedback(thread, recorded, taken=taken, enabled=enabled)

    return _record


def _check_feedback(feedback: FeedbackItem) -> None:
    """registered では 1 件以上の重ならない tasks があり、none では tasks が無いことを確認する。"""
    name = "feedback"
    if feedback.status == "none":
        if feedback.tasks is not None:
            raise ArgumentError(name, "status が none のときは tasks を指定できません")
        return
    if not feedback.tasks:
        raise ArgumentError(name, "status が registered のときは、登録したタスクの ID を tasks に 1 件以上指定してください")
    if len(set(feedback.tasks)) != len(feedback.tasks):
        raise ArgumentError(name, "tasks に同じ ID が重なっています")


def _thread_heading(thread: Thread) -> str:
    """スレッドの要約（無ければ最初の書き込みの先頭を 1 行にしたもの）を返却する。"""
    return thread.summary or " ".join(thread.posts[0].body.splitlines())[:HEAD_CHARS]


def open_task_lines(root: Path) -> list[str]:
    """`tasks.yaml` の未着手・進行中のタスクを、ID の番号の順の `{ID}: {状態}: {タイトル}` の行にする。"""
    open_tasks = sorted(
        (item for item in _load_tasks(root) if item.get("status") in _OPEN_TASK_STATUSES),
        key=lambda item: id_number(str(item["id"])),
    )
    return [f"{item['id']}: {item['status']}: {item['title']}" for item in open_tasks]


def _load_tasks(root: Path) -> list[dict[str, object]]:
    """`tasks.yaml` を読み込み、スキーマと突き合わせて項目の並びを返却する。ファイルが無ければ空。"""
    spec = KINDS["tasks"]
    path = records_root(root) / spec.file
    # tasks.yaml が無い: タスク 0 件
    if not path.is_file():
        return []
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
    # スキーマの検証を通った後なので items は配列か無い
    raw_items = value.get("items") if is_dict(value) else None
    return [item for item in raw_items if is_dict(item)] if is_list(raw_items) else []


def prepare_commit(root: Path, summary: str, *, state_root: Path) -> BodyInspection:
    """引数を検証し、書き込み済みの変更を記録してから、点検待ちの本文を点検する（鍵を取らずに呼ぶ）。"""
    _summary_text(summary)
    require_workspace(root)
    # 変更の検知の間隔を待たずに呼ばれた commit でも、直前の書き込みを点検待ちに入れる
    detect_now(root)
    return inspect_bodies(root, waiting_bodies(load_changes(root)), state_root=state_root)


def _summary_text(summary: str) -> str:
    """前後の空白を除いた説明を返却する。"""
    text = summary.strip()
    # 説明が空白だけか、長すぎる
    if not text or len(text) > SUMMARY_MAX_LENGTH:
        msg = "summary"
        raise ArgumentError(
            msg, f"前後の空白を除いて 1〜{SUMMARY_MAX_LENGTH} 文字で渡してください"
        )
    return text


def run_commit(
    root: Path,
    summary: str,
    now: NowFn = now_utc,
    *,
    hand_back: bool = False,
    complete_docs: bool = False,
    inspection: BodyInspection | None = None,
    force: bool = False,
) -> dict[str, object]:
    """まだまとめていない変更を説明つきの 1 つのまとまりにして書き込み、公開していない AI のスレッドの書き込みを公開する。

    `hand_back` か `complete_docs` が真なら、まとめる前に、検討事項が全て決まった確認中の資料を完成にする。
    `inspection` に記載の警告があれば、`force` が真でない限りまとめずに拒む。
    """
    text = _summary_text(summary)
    require_workspace(root)
    # 点検の結果が無い（常駐サーバーが自動でまとめる）: 拒まず、点検待ちも変えない
    outcome = (
        None
        if inspection is None
        else settle_inspection(root, inspection, waiting_bodies(load_changes(root)), force=force)
    )
    rejected = [] if outcome is None or force else warning_lines(outcome.warnings)
    # 手番を返却する commit: まとめる前にタスクの状態・スレッドの扱い・指摘の登録の指定を検証する（外部の変更もまとめない）
    feedback_check = _feedback_check_or_none(root) if hand_back else None
    if hand_back:
        check_hand_back(root, warning_lines=rejected, feedback_check=feedback_check is True)
    if rejected:
        raise BodyWarningsError(rejected)
    judges = hand_back or complete_docs
    # まとまりを読み込む前に完成にし、完成にした資料を同じまとまりに入れる
    completion = complete_settled_docs(root, now, on_written=accept_written) if judges else None
    result = _commit_changes(root, text, now(), outcome, force=force)
    # 確認が無効: 後で有効にした際に古い書き込みで拒まないよう、残っている未指定の記録を削除する
    if hand_back and feedback_check is False:
        drop_pending_feedback(root)
    # 判定した: 判定した時点の決まっていない検討事項で置き換える（書き込めなくても、公開を済ませた commit は失敗にしない）
    if completion is not None:
        try:
            save_open_decisions(root, completion.open_decisions)
        except WriteFailedError as error:
            log_completion_skipped(root, error)
    # 判定しない呼び出し: 加えるだけにする（判定できなかったときは、次の判定まで残すため書き換えない）
    elif not judges:
        add_open_decisions(root)
    result["completed_docs"] = [] if completion is None else list(completion.completed)
    if outcome is not None:
        result["body_check"] = {
            "status": outcome.status,
            "reason": outcome.reason,
            "warnings": list(outcome.warnings),
        }
    return result


def _commit_changes(
    root: Path, text: str, at: str, outcome: BodyCheckOutcome | None, *, force: bool
) -> dict[str, object]:
    """まだまとめていない変更を 1 つのまとまりにし、点検を終えた本文を点検待ちから削除して書き込み、公開していない書き込みを公開した結果を返却する。"""
    loaded = load_changes(root)
    # 外部の変更が入っていれば、先に外部の変更のまとまりにする
    flushed = flush_pending(loaded, "ai", at)
    recorded: SetBodyCheck | None = None
    if outcome is not None:
        flushed = drop_body_waiting(flushed, outcome.finished)
        # 強制で警告を残した
        if force and outcome.warnings:
            recorded = {"forced": True, "warnings": list(outcome.warnings)}
    committed, change_set = commit_pending(flushed, text, at, by="ai", body_check=recorded)
    # まとめる自分の書き換えが無い: 外部の変更のまとまりと、点検待ちの変更だけを書き込む（あれば）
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


def run_check(root: Path, *, port: int | None = None) -> dict[str, object]:
    """点検して（外部の資料を含む）、問題の有無・問題の並び・警告の並びを返却する。前のバージョンの形式の問題には開き直しを案内する。"""
    workspace = load_workspace(root)
    problems = check_workspace(workspace)
    external_warnings: list[dict[str, str]] = []
    docs = [as_item(item, "docs") for item in workspace.items["docs"]]
    # 外部の資料がある: 配信元の文書を確認した問題と警告を追加する
    if any(ExternalRef.of(item) is not None for item in docs):
        external_port = config_defaults.defaults().project_index_port if port is None else port
        external_problems, external_warnings = check_external(docs, port=external_port, cwd=root)
        problems = [*problems, *external_problems]
    rows: list[dict[str, object]] = []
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
        msg = "diff"
        raise ArgumentError(msg, f"記録に無いまとまりです: {diff}")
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
    root: Path, status: str | None, tag: str | None, *, ai_unread: bool, awaiting: bool
) -> dict[str, object]:
    """スレッドを絞ったキーだけの一覧を出力の構造にする。"""
    # 決定した値でない状態
    if status not in (None, "open", "closed", "all"):
        msg = "status"
        raise ArgumentError(msg, "open・closed・all のどれかを渡してください")
    rows = list_threads(
        load_workspace(root),
        status=status,
        tag=tag,
        ai_unread=ai_unread,
        awaiting=awaiting,
    )
    return {"items": rows}


def run_thread(
    root: Path,
    thread_ids: Sequence[str],
    *,
    unread_only: bool,
    lock: Callable[[], AbstractContextManager[None]],
    port: int | None = None,
    find_claude_md: FindClaudeMd | None = None,
) -> dict[str, object]:
    """スレッドごとに返却し（向けた資料が外部の資料なら `target_external`、向け先が CLAUDE.md なら `target_file` を付ける）、返却した未読の書き込みを 1 回で既読にする。未読が無ければ鍵を取らない。"""
    _check_count("ids", thread_ids)
    require_workspace(root)
    by_id = {thread.id: thread for thread in load_threads(root)}
    titles = titles_in(
        root,
        {
            by_id[thread_id].target or ""
            for thread_id in thread_ids
            if thread_id in by_id and by_id[thread_id].target is not None
        },
    )
    unread: dict[str, list[str]] = {}
    results: list[dict[str, object] | MindmapError] = []
    for thread_id in thread_ids:
        thread = by_id.get(thread_id)
        # 無いスレッド: この件だけをエラーにする
        if thread is None:
            results.append(ThreadNotFoundError(f"スレッドがありません: {thread_id}"))
            continue
        view, unread_ids = view_thread(thread, titles, unread_only=unread_only)
        results.append(view)
        # 未読を返却する: 既読にする対象へ加える
        if unread_ids:
            unread[thread_id] = unread_ids
            # 同じ ID が続くときは、今返却した書き込みを既読として扱う
            by_id[thread_id] = replace(
                thread, posts=[replace(post, read=True) for post in thread.posts]
            )
    # 未読を返却した: 鍵の中で 1 回で既読にする
    if unread:
        with lock():
            mark_thread_read(root, unread)
    external_port = config_defaults.defaults().project_index_port if port is None else port
    _attach_external_targets(root, results, port=external_port)
    _attach_target_files(results, find_claude_md)
    return {"items": _result_rows(thread_ids, results, dict)}


def _attach_target_files(
    results: list[dict[str, object] | MindmapError], find_claude_md: FindClaudeMd | None
) -> None:
    """向け先が CLAUDE.md の件に、修正するファイルのパスと状態の `target_file` を追加する。検索は、該当する件がある場合のみ 1 回行う。"""
    rows = [(row, target if isinstance(target := row.get("target"), str) else None) for row in results if isinstance(row, dict)]
    files: Sequence[ClaudeMdFile] = ()
    if find_claude_md is not None and any(is_claude_md_target(target) for _, target in rows):
        files = with_git_tracked(find_claude_md(), timeout=wait_limits.sec("claude_md.git"))
    for row, target in rows:
        row["target_file"] = target_file_of(files, target) if target is not None and is_claude_md_target(target) else None


def _attach_external_targets(
    root: Path, results: Sequence[dict[str, object] | MindmapError], *, port: int
) -> None:
    """向けた資料が外部の資料の件に、直コミットに使用する今の値を付ける。資料の一覧と、同じ資料の取得は 1 回にする。"""
    views = [result for result in results if not isinstance(result, MindmapError)]
    targets = {view["target"] for view in views if view["target"] is not None}
    fetched: dict[object, dict[str, object]] = {}
    for row in read_kind_items(root, "docs") if targets else []:
        ref = ExternalRef.of(as_item(row, "docs")) if row.get("id") in targets else None
        # 外部の資料: 今の値を取得する
        if ref is not None:
            fetched[row.get("id")] = external_target(ref, port=port, cwd=root)
    for view in views:
        view["target_external"] = fetched.get(view["target"])


def run_new_thread(
    root: Path,
    body: str,
    summary: str,
    tags: list[str] | None,
    target: str | None,
    now: NowFn = now_utc,
    *,
    find_claude_md: FindClaudeMd | None = None,
) -> dict[str, object]:
    """AI の書き込みを最初の 1 件にしたスレッドを作成し、出力の構造にする。"""
    thread_id, post_id, created = create_thread(
        load_workspace(root),
        body=body,
        summary=summary,
        tags=tags,
        target=target,
        now=now,
        find_claude_md=find_claude_md,
    )
    return {"id": thread_id, "post": post_id, "created": created, "published": False}


def run_reply(root: Path, items: Sequence[ReplyItem], now: NowFn = now_utc) -> dict[str, object]:
    """スレッドごとに返信を追加し、1 回で書き込んで、出力の構造にする。"""
    _check_count("items", items)
    require_workspace(root)
    at = now()
    record = _feedback_recorder(root, [item.feedback for item in items], at=at)

    def _edit(item: ReplyItem) -> Callable[[Thread], tuple[Thread, tuple[ThreadReply, bool]]]:
        """1 件の返信を追加し、指摘の登録の指定を記録する書き換えを作る。"""

        def _apply(thread: Thread) -> tuple[Thread, tuple[ThreadReply, bool]]:
            """返信を追加し、未指定の書き込みが残るかを添える。"""
            replied, reply = reply_thread(
                thread, body=item.body, summary=item.summary, take=item.take, at=at
            )
            updated = record(replied, item.feedback, reply.taken)
            return updated, (reply, has_pending_feedback(updated))

        return _apply

    results = edit_threads(root, [(item.id, _edit(item)) for item in items])
    rows = _result_rows(
        [item.id for item in items],
        results,
        lambda result: {
            "post": result[0].post,
            "created": result[0].created,
            "taken": result[0].taken,
            "feedback_pending": result[1],
            "published": False,
        },
    )
    return {"items": rows}


def run_set_thread_status(
    root: Path, items: Sequence[StatusItem], now: NowFn = now_utc
) -> dict[str, object]:
    """書き手を AI にして、スレッドごとに状態か残す指定を変え、1 回で書き込んで、出力の構造にする。"""
    _check_count("items", items)
    require_workspace(root)
    at = now()
    record = _feedback_recorder(root, [item.feedback for item in items], at=at)

    def _edit(item: StatusItem) -> Callable[[Thread], tuple[Thread, tuple[Thread, StatusChange]]]:
        """1 件の状態を変え、指摘の登録の指定を記録して、呼んだ後のスレッドを添える書き換えを作る。"""

        def _apply(thread: Thread) -> tuple[Thread, tuple[Thread, StatusChange]]:
            """状態か残す指定を変える。"""
            moved, change = set_thread_status(
                thread, status=item.status, reason=item.reason, author="ai", take=item.take, at=at
            )
            updated = record(moved, item.feedback, change.taken)
            return updated, (updated, change)

        return _apply

    results = edit_threads(root, [(item.id, _edit(item)) for item in items])
    rows = _result_rows(
        [item.id for item in items],
        results,
        lambda result: {
            "status": result[0].status,
            "changed": result[1].changed,
            "kept": result[1].kept,
            "taken": result[1].taken,
            "feedback_pending": has_pending_feedback(result[0]),
            "published": not result[1].changed,
        },
    )
    return {"items": rows}


def run_update_thread(
    root: Path, items: Sequence[UpdateItem], now: NowFn = now_utc
) -> dict[str, object]:
    """スレッドごとに要約とタグを書き換え、1 回で書き込んで、出力の構造にする。"""
    _check_count("items", items)
    require_workspace(root)
    at = now()
    record = _feedback_recorder(root, [item.feedback for item in items], at=at)

    def _edit(item: UpdateItem) -> Callable[[Thread], tuple[Thread, tuple[list[str], bool]]]:
        """1 件の要約・タグ・取り込みを書き換え、指摘の登録の指定を記録する処理を作る。"""
        feedback_only = (
            item.feedback is not None and item.summary is None and item.tags is None and not item.take
        )

        def _apply(thread: Thread) -> tuple[Thread, tuple[list[str], bool]]:
            """指定のみの件は、要約とタグを変えずに記録する。"""
            taken: list[str] = []
            changed = thread
            if not feedback_only:
                changed, taken = update_thread(
                    thread, summary=item.summary, tags=item.tags, take=item.take, at=at
                )
            updated = record(changed, item.feedback, taken)
            return updated, (taken, has_pending_feedback(updated))

        return _apply

    results = edit_threads(root, [(item.id, _edit(item)) for item in items])
    rows = _result_rows(
        [item.id for item in items],
        results,
        lambda result: {"taken": result[0], "feedback_pending": result[1]},
    )
    return {"items": rows}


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
