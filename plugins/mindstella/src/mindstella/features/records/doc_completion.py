"""検討事項が全て決まった確認中の資料を選んで完成にし、決まっていない検討事項の記録（`open_decisions.json`）を読み書きする。"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from mindstella.features.history.history import (
    Changes,
    flush_pending,
    load_changes,
    load_item_history,
)
from mindstella.features.history.read_point import replace_json, workspace_state_dir
from mindstella.features.records.staging import stack_changes
from mindstella.shared.errors import ConcurrentWriteError, SchemaMismatchError, WriteFailedError
from mindstella.shared.kinds import EDITOR, KINDS, Kind, id_number, status_with, statuses_with
from mindstella.shared.store import (
    Change,
    NowFn,
    Workspace,
    as_item,
    is_dict,
    is_list,
    load_workspace,
    now_utc,
    save_change,
    validate_workspace,
)
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Sequence
    from pathlib import Path

    from mindstella.shared.record_types import Item

_logger = logging.getLogger("mindstella.doc_completion")

# `workspaces/{ID}/` の下の決まっていない検討事項の記録（`{"decisions": [ID]}`）
OPEN_DECISIONS_FILE = "open_decisions.json"

# 完成にする対象の資料の状態と、対象の資料に入れる状態
REVIEWING_STATUS = status_with("docs", "in_review")
COMPLETED_STATUS = status_with("docs", "completed")

# ほかの書き込みと重なったときに読み直す分を含む、判定する回数
_COMPLETE_ATTEMPTS = 2

# 判定できなかった理由に添える、スキーマに合わない箇所の数の上限
_MAX_REASON_LINES = 5


@dataclass(frozen=True, slots=True, kw_only=True)
class DocCompletion:
    """判定で完成にした資料と、判定に使用した時点の決まっていない検討事項（どちらも番号の順）。

    まとまりを書いた後に読み直すと、判定の後に決まった検討事項を失うため、判定の時点の値を持つ。
    """

    completed: tuple[str, ...]
    open_decisions: tuple[str, ...]


def load_open_decisions(root: Path, *, state_root: Path | None = None) -> list[str] | None:
    """ワークスペースの `open_decisions.json` の `decisions` を返却する。ファイルが無ければ `None`。"""
    path = workspace_state_dir(root, state_root) / OPEN_DECISIONS_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    try:
        data = cast("object", json.loads(text))
    except ValueError as error:
        raise SchemaMismatchError(
            [f"{OPEN_DECISIONS_FILE}: decisions: JSON として読めません"]
        ) from error
    values = data.get("decisions") if is_dict(data) else None
    decisions = [value for value in values if isinstance(value, str)] if is_list(values) else None
    # 配列でないか、文字列でない要素がある
    if decisions is None or not is_list(values) or len(decisions) != len(values):
        raise SchemaMismatchError([f"{OPEN_DECISIONS_FILE}: decisions: 文字列の配列ではありません"])
    return decisions


def save_open_decisions(root: Path, decisions: Sequence[str], *, state_root: Path | None = None) -> None:
    """`open_decisions.json` を一時ファイルから置き換えて書き込む。今の中身と同じなら書き込まない。"""
    path = workspace_state_dir(root, state_root) / OPEN_DECISIONS_FILE
    try:
        current = load_open_decisions(root, state_root=state_root)
    except SchemaMismatchError:
        # 壊れている: 新しい中身で置き換える
        current = None
    if current == list(decisions):
        return
    replace_json(path, {"decisions": list(decisions)})


def ensure_open_decisions(root: Path, *, state_root: Path | None = None) -> None:
    """`open_decisions.json` が無ければ、今の決まっていない検討事項の ID で作る。"""
    path = workspace_state_dir(root, state_root) / OPEN_DECISIONS_FILE
    if path.exists():
        return
    workspace = load_workspace(root)
    # 検討事項を読み込めない: 作らずに、次に検知を始めるときに作る
    if _problem_lines(workspace, "decisions"):
        return
    save_open_decisions(root, _open_ids(workspace.items["decisions"]), state_root=state_root)


def complete_settled_docs(
    root: Path,
    now: NowFn = now_utc,
    *,
    on_written: Callable[[Path, dict[str, str | None]], None],
    state_root: Path | None = None,
) -> DocCompletion | None:
    """前回の判定の後に決まった検討事項が指す確認中の資料のうち、指す検討事項が全て決まったものを完成にする。

    呼ぶ側がワークスペースの書き換えの鍵とロックを取る。判定できなければ理由を記録し、`None` を返却する。
    """
    failure: Exception | None = None
    for _ in range(_COMPLETE_ATTEMPTS):
        try:
            return _complete_once(root, now, on_written=on_written, state_root=state_root)
        except ConcurrentWriteError as error:
            # ほかの書き込みと重なった: 読み直して判定し直す
            failure = error
        except (SchemaMismatchError, WriteFailedError, OSError) as error:
            failure = error
            break
    if failure is not None:
        log_completion_skipped(root, failure)
    return None


def add_open_decisions(root: Path, *, state_root: Path | None = None) -> None:
    """今の決まっていない検討事項の ID のうち、まだ無いものを記録に加え、削除された検討事項の ID を除く。"""
    try:
        recorded = load_open_decisions(root, state_root=state_root) or []
        workspace = load_workspace(root)
        lines = _problem_lines(workspace, "decisions")
        # 検討事項を読み込めない: 記録を変えない
        if lines:
            raise SchemaMismatchError(lines)
        items = workspace.items["decisions"]
        existing = {str(item["id"]) for item in items}
        merged = {*recorded, *_open_ids(items)} & existing
        save_open_decisions(root, sorted(merged, key=id_number), state_root=state_root)
    except (SchemaMismatchError, WriteFailedError, OSError) as error:
        log_completion_skipped(root, error)


def log_completion_skipped(root: Path, error: Exception) -> None:
    """資料の自動の完成の判定か記録ができなかったことを、理由つきで記録する。"""
    workspace_id = workspace_id_of(root)
    # スキーマに合わない: どこが合わないかを、始めの数か所だけ添える
    details = error.lines[:_MAX_REASON_LINES] if isinstance(error, SchemaMismatchError) else []
    reason = " / ".join([str(error), *details])
    # 記録のファイルの書式は extra を出力しないため、値をメッセージにも入れる。理由は改行を除いて 1 行にする
    _logger.warning(
        "mindstella.docs.completion_skipped workspace_id=%s reason=%s",
        workspace_id,
        " ".join(reason.split()),
        extra={"workspace_id": workspace_id, "reason": reason},
    )


def _complete_once(
    root: Path,
    now: NowFn,
    *,
    on_written: Callable[[Path, dict[str, str | None]], None],
    state_root: Path | None,
) -> DocCompletion:
    """ワークスペースと記録を読み込み、対象の資料を 1 回で完成にして書き込む。"""
    workspace = load_workspace(root)
    lines = _problem_lines(workspace, "docs", "decisions")
    # 資料か検討事項を読み込めない: 判定できない
    if lines:
        raise SchemaMismatchError(lines)
    decisions = workspace.items["decisions"]
    docs = workspace.items["docs"]
    open_decisions = tuple(_open_ids(decisions))
    recorded = load_open_decisions(root, state_root=state_root) or []
    targets = _target_docs(decisions, docs, recorded)
    # 対象の資料が無い: 書き込まない
    if not targets:
        return DocCompletion(completed=(), open_decisions=open_decisions)

    at = now()
    # 外部の変更が入っていれば、先に外部の変更のまとまりにする
    record: Changes = flush_pending(load_changes(root), EDITOR, at)
    history = load_item_history(root)
    items: list[Item] = []
    for item in docs:
        item_id = str(item["id"])
        if item_id not in targets:
            items.append(item)
            continue
        completed = as_item({**item, "status": COMPLETED_STATUS}, "docs")
        row, record = stack_changes(
            workspace,
            record,
            row={**history.get(item_id, {}), "updated": at, "updated_by": EDITOR},
            before_item=item,
            after_item=completed,
            before_body=None,
            after_body=None,
            at=at,
        )
        history[item_id] = row
        items.append(completed)
    written = save_change(
        workspace, Change(kind="docs", items=items, history=history, changes={**record})
    )
    on_written(root, written)
    return DocCompletion(completed=tuple(targets), open_decisions=open_decisions)


def _target_docs(decisions: Sequence[Item], docs: Sequence[Item], recorded: Collection[str]) -> list[str]:
    """記録にある決まった検討事項が指し、指す検討事項が全て決まっている、確認中の資料の ID を番号の順に返却する。"""
    settled_statuses = statuses_with("decisions", "settled")
    # 資料の ID → 指す検討事項が全て決まっているか・記録にある決まった検討事項が指すか
    all_settled: dict[str, bool] = {}
    newly_settled: set[str] = set()
    for decision in decisions:
        settled = decision.get("status") in settled_statuses
        for relation in decision.get("related", []):
            target = relation["to"]
            all_settled[target] = all_settled.get(target, True) and settled
            # 前回の判定では決まっていなかった検討事項が決まった
            if settled and decision["id"] in recorded:
                newly_settled.add(target)
    targets = [
        str(doc["id"])
        for doc in docs
        if doc["id"] in newly_settled
        and all_settled[str(doc["id"])]
        and doc.get("status") == REVIEWING_STATUS
        and doc.get("withdrawn") is not True
    ]
    return sorted(targets, key=id_number)


def _open_ids(decisions: Sequence[Item]) -> list[str]:
    """決まっていない検討事項の ID を番号の順に返却する。"""
    settled = statuses_with("decisions", "settled")
    return sorted((str(item["id"]) for item in decisions if item.get("status") not in settled), key=id_number)


def _problem_lines(workspace: Workspace, *kinds: Kind) -> list[str]:
    """引き渡した種類の YAML の問題を、ファイル名とキーと理由の行にする。"""
    files = {KINDS[kind].file for kind in kinds}
    problems = validate_workspace(workspace, unchanged=workspace.raw)
    return [f"{problem.file}: {problem.key}: {problem.detail}" for problem in problems if problem.file in files]
