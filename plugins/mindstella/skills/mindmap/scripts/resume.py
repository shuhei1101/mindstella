"""MindStella のセッションの SessionStart のフックが呼ぶ再開の状況と、その注入文を組み立てる（何も書き込まない）。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast

import jinja2
import yaml

import rules
from history import Changes, load_changes, load_item_history, removed_items
from kinds import KINDS, id_number, status_with
from read_point import load_migration_report, load_read_seq
from store import Workspace, as_dict, as_dicts, as_str, as_str_or_none, load_workspace
from threads import awaiting_posts, load_threads

if TYPE_CHECKING:
    from record_types import Item

# `changed`・`removed`・`needs_review`・`in_progress` のそれぞれの上限
SUMMARY_LIMIT = 20

# SessionStart の注入文のプロンプトファイル
PROMPT_FILE = Path(__file__).resolve().parents[3] / "content" / "prompts" / "session-start.yaml"

# 圧縮の後に注入する文書を追加した後の注入文の文字数（len）の上限
# （フックの additionalContext の上限 10,000 文字から安全率 20% を引いた値）
CONTEXT_CHAR_LIMIT = 8000

# 文書の扱い: 本文を入れた・パスと Read で参照する指示にした・読み込めずパスと理由にした
_CompactDocStatus = Literal["inlined", "referenced", "unreadable"]


@dataclass(frozen=True, slots=True, kw_only=True)
class CompactDoc:
    """圧縮の後に注入する文書 1 件の、設定に記載したパスと、読み込んだ本文か読み込めない理由。"""

    path: str
    # UTF-8 で読み込んだ本文。読み込めないとき None
    body: str | None
    # 読み込めない理由（{例外の種類}: {メッセージ}）。読み込めたとき None
    reason: str | None


def summarize_resume(
    root: Path, source: str, *, state_root: Path | None = None
) -> dict[str, object]:
    """再開の状況の応答の辞書を組み立てる（前回参照した時点も移し替えの報告も書き換えない）。"""
    workspace = load_workspace(root)
    record = load_changes(root)
    read_seq = load_read_seq(root, state_root=state_root)
    changed, removed = _changes_after(workspace, record, read_seq)
    needs_review = _rows(workspace.items["decisions"], status_with("decisions", "needs_review"))
    in_progress = _rows(workspace.items["tasks"], status_with("tasks", "in_progress"))
    awaiting = sum(1 for thread in load_threads(root) if awaiting_posts(thread))
    # 利用者がプレビューで案を選んだ検討事項（件数だけ。中身は user_choices で取得する）
    chosen = sum(1 for item in workspace.items["decisions"] if "user_choice" in item)
    status: dict[str, object] = {
        "trigger": _trigger_of(source),
        "awaiting_threads": awaiting,
        "user_choices": chosen,
    }
    for key, rows in (
        ("changed", changed),
        ("removed", removed),
        ("needs_review", needs_review),
        ("in_progress", in_progress),
    ):
        status[key] = rows[:SUMMARY_LIMIT]
        status[f"{key}_more"] = max(len(rows) - SUMMARY_LIMIT, 0)
    status["flow"] = workspace.settings.get("flow")
    status["migration"] = load_migration_report(root, state_root=state_root)
    status["until_seq"] = record["last_seq"]
    # 毎回守らせる決まり（共通の決まりの後にワークスペースだけの決まり。呼ばれるたびに読み直す）
    status["rules"] = [rule.to_dict() for rule in rules.load_rules(root)]
    # 圧縮の後: 設定の文書を読み込み、上限に収めて注入文の後ろに入れる
    if status["trigger"] == "compact":
        docs = load_compact_docs(root, list(workspace.settings.get("compact_docs") or []))
        context, handled = fit_compact_docs(status, docs)
        status["compact_docs"] = handled
        status["context"] = context
        return status
    status["compact_docs"] = []
    status["context"] = render_context(status)
    return status


def unavailable_context(
    source: str, *, rows: list[rules.Rule], docs: list[CompactDoc], flow: dict[str, str] | None
) -> str:
    """再開の状況を取得できない場合の、決まり・圧縮の後の文書・進め方の文書の場所のみを持つ注入文を描く。"""
    trigger = _trigger_of(source)
    # 取得できなかった状況は、件数 0 と空の並びにして描かない（awaiting_threads の None が、取得できなかったことを表す）
    status: dict[str, object] = {
        "trigger": trigger,
        "awaiting_threads": None,
        "user_choices": 0,
        "flow": flow,
        "migration": None,
        "until_seq": 0,
        "rules": [rule.to_dict() for rule in rows],
        "compact_docs": [],
    }
    for key in ("changed", "removed", "needs_review", "in_progress"):
        status[key] = []
        status[f"{key}_more"] = 0
    # 圧縮の後: 文書を上限に収めて入れる
    if trigger == "compact":
        context, _handled = fit_compact_docs(status, docs)
        return context
    return render_context(status)


def _trigger_of(source: str) -> Literal["startup", "resume", "compact"]:
    """SessionStart の source を契機にする（startup・compact のほか resume・clear は再開）。"""
    if source == "startup":
        return "startup"
    if source == "compact":
        return "compact"
    return "resume"


def load_compact_docs(root: Path, paths: list[str]) -> list[CompactDoc]:
    """設定の compact_docs の文書を並びの順に UTF-8 で読み込み、読み込めない文書は理由を持たせて続ける。"""
    docs: list[CompactDoc] = []
    for path in paths:
        # 相対パスはワークスペースの直下から、絶対パスはそのまま解決する
        target = Path(path) if Path(path).is_absolute() else root / path
        try:
            body = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            # 無い・ファイルでない・権限が無い・UTF-8 でない: 理由を持たせて次の文書へ続ける
            docs.append(CompactDoc(path=path, body=None, reason=f"{type(error).__name__}: {error}"))
            continue
        docs.append(CompactDoc(path=path, body=body, reason=None))
    return docs


def fit_compact_docs(
    status: dict[str, object], docs: list[CompactDoc], *, prompt_file: Path = PROMPT_FILE
) -> tuple[str, list[dict[str, str | None]]]:
    """全ての文書を参照の行にした注入文から始め、並びの順に本文へ置き換えて上限に収め、注入文と文書ごとの扱いを返却する。"""
    # 読み込めた文書は参照の行、読み込めない文書はパスと理由の行から始める
    statuses: list[_CompactDocStatus] = [
        "referenced" if doc.body is not None else "unreadable" for doc in docs
    ]
    context = _render_compact(status, docs, statuses, prompt_file)
    for index, doc in enumerate(docs):
        # 読み込めない文書: 本文にできない
        if doc.body is None:
            continue
        statuses[index] = "inlined"
        candidate = _render_compact(status, docs, statuses, prompt_file)
        # 上限に収まる: 本文のまま残す
        if len(candidate) <= CONTEXT_CHAR_LIMIT:
            context = candidate
            continue
        # 収まらない: 参照の行に戻して次の文書へ続ける
        statuses[index] = "referenced"
    handled: list[dict[str, str | None]] = [
        {"path": doc.path, "status": state, "reason": doc.reason}
        for doc, state in zip(docs, statuses, strict=True)
    ]
    return context, handled


def _render_compact(
    status: dict[str, object],
    docs: list[CompactDoc],
    statuses: list[_CompactDocStatus],
    prompt_file: Path,
) -> str:
    """文書ごとの扱いで、圧縮の後の注入文を描く（本文は inlined の文書だけに入れる）。"""
    compact_docs = [
        {
            "path": doc.path,
            "status": state,
            "reason": doc.reason,
            "body": doc.body if state == "inlined" else None,
        }
        for doc, state in zip(docs, statuses, strict=True)
    ]
    return render_context({**status, "compact_docs": compact_docs}, prompt_file=prompt_file)


def render_context(status: dict[str, object], *, prompt_file: Path = PROMPT_FILE) -> str:
    """プロンプトファイルの `lang` の本文のうち `when` が真の部品を、並び順に描いて空行でつなぐ。"""
    prompt = as_dict(cast("object", yaml.safe_load(prompt_file.read_text(encoding="utf-8"))))
    env = jinja2.Environment(
        undefined=jinja2.StrictUndefined, autoescape=False, keep_trailing_newline=True
    )
    lang = prompt["lang"]
    rendered: list[str] = []
    for part in as_dicts(prompt["parts"]):
        when = as_str_or_none(part.get("when"))
        # 条件を持ち、偽: この部品を使用しない
        if when is not None and not env.compile_expression(_expression_of(when))(**status):
            continue
        text = next(as_str(entry["text"]) for entry in as_dicts(part["texts"]) if entry["lang"] == lang)
        rendered.append(env.from_string(text).render(**status).strip())
    return "\n\n".join(rendered)


def _expression_of(when: str) -> str:
    """`when` の `{{ 式 }}` から式を取り出す（括弧の無い式はそのまま）。"""
    stripped = when.strip()
    if stripped.startswith("{{") and stripped.endswith("}}"):
        return stripped[2:-2].strip()
    return stripped


def _changes_after(
    workspace: Workspace, record: Changes, read_seq: int | None
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """前回参照した時点より後に追加した・変えた項目と、後で削除した項目を返却する（時点が無ければどちらも空）。"""
    if read_seq is None:
        return [], []
    rows = load_item_history(workspace.root)
    listed = [
        (kind, item, rows.get(item["id"], {})) for kind in KINDS for item in workspace.items[kind]
    ]
    added = [entry for entry in listed if entry[2].get("added_seq", 0) > read_seq]
    updated = [
        entry
        for entry in listed
        if entry[2].get("added_seq", 0) <= read_seq and entry[2].get("seq", 0) > read_seq
    ]
    changed: list[dict[str, object]] = [
        {
            "id": item["id"],
            "kind": kind,
            "title": item["title"],
            "updated_by": row.get("updated_by"),
        }
        for kind, item, row in [*added, *updated]
    ]
    removed: list[dict[str, object]] = [
        {"id": entry["id"], "kind": entry["kind"], "title": entry["title"]}
        for entry in removed_items(record)
        if entry["seq"] > read_seq and entry["added_seq"] <= read_seq
    ]
    return changed, removed


def _rows(items: list[Item], status: str) -> list[dict[str, str]]:
    """その状態の項目を、連番の順に `{id, title}` で返却する。"""
    return [
        {"id": item["id"], "title": str(item.get("title", ""))}
        for item in sorted(items, key=lambda item: id_number(item["id"]))
        if item.get("status") == status
    ]
