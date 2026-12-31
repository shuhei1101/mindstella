"""MindStella のセッションの SessionStart のフックが呼ぶ再開の状況と、その注入文を組み立てる（何も書き込まない）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, cast

import jinja2
import yaml

from mindstella.features.history.history import (
    Changes,
    load_changes,
    load_item_history,
    removed_items,
)
from mindstella.features.history.read_point import load_migration_report, load_read_seq
from mindstella.features.threads.threads import awaiting_posts, load_threads
from mindstella.shared.kinds import KINDS, id_number, status_with
from mindstella.shared.plugin_paths import PROMPTS_DIR
from mindstella.shared.prompt_files import SESSION_PROMPTS_FILE, load_prompts, read_text_file
from mindstella.shared.store import (
    Workspace,
    as_dict,
    as_dicts,
    as_str,
    as_str_or_none,
    load_workspace,
)

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.shared.prompt_files import TextFile
    from mindstella.shared.record_types import Item

# `changed`・`removed`・`needs_review`・`in_progress` のそれぞれの上限
SUMMARY_LIMIT = 20

# SessionStart の注入文のプロンプトファイル
PROMPT_FILE = PROMPTS_DIR / "session-start.yaml"

# セッションプロンプトと、圧縮の後に注入する文書を追加した後の注入文の文字数（len）の上限
# （フックの additionalContext の上限 10,000 文字から安全率 20% を引いた値）
CONTEXT_CHAR_LIMIT = 8000

# ファイルの扱い: 本文を入れた・パスと Read で参照する指示にした・読み込めなかった
_TextStatus = Literal["inlined", "referenced", "unreadable"]


@dataclass(frozen=True, slots=True, kw_only=True)
class FittedContext:
    """上限に収めた注入文と、ファイルごとの扱い。"""

    context: str
    # セッションプロンプトごとの `{path, status, reason}`
    session_prompts: list[dict[str, str | None]]
    # 圧縮の後に注入する文書ごとの `{path, status, reason}`
    compact_docs: list[dict[str, str | None]]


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
    # セッションプロンプト（共通の後にワークスペース。呼ばれるたびに読み直す）は、どの契機でも入れる
    session_prompts = load_prompts(SESSION_PROMPTS_FILE, root)
    # 圧縮の後だけ、設定の文書を読み込む
    docs = (
        load_compact_docs(root, list(workspace.settings.get("compact_docs") or []))
        if status["trigger"] == "compact"
        else []
    )
    fitted = fit_context(status, session_prompts=session_prompts, compact_docs=docs)
    status["session_prompts"] = fitted.session_prompts
    status["compact_docs"] = fitted.compact_docs
    status["context"] = fitted.context
    return status


def unavailable_context(
    source: str,
    *,
    session_prompts: list[TextFile],
    compact_docs: list[TextFile],
    flow: dict[str, str] | None,
) -> str:
    """再開の状況を取得できない場合の、セッションプロンプト・圧縮の後の文書・進め方の文書の場所のみを持つ注入文を描く。"""
    trigger = _trigger_of(source)
    # 取得できなかった状況は、件数 0 と空の並びにして描かない（awaiting_threads の None が、取得できなかったことを表す）
    status: dict[str, object] = {
        "trigger": trigger,
        "awaiting_threads": None,
        "user_choices": 0,
        "flow": flow,
        "migration": None,
        "until_seq": 0,
    }
    for key in ("changed", "removed", "needs_review", "in_progress"):
        status[key] = []
        status[f"{key}_more"] = 0
    # 文書は圧縮の後だけ入れる
    docs = compact_docs if trigger == "compact" else []
    return fit_context(status, session_prompts=session_prompts, compact_docs=docs).context


def _trigger_of(source: str) -> Literal["startup", "resume", "compact"]:
    """SessionStart の source を契機にする（startup・compact のほか resume・clear は再開）。"""
    if source == "startup":
        return "startup"
    if source == "compact":
        return "compact"
    return "resume"


def load_compact_docs(root: Path, paths: list[str]) -> list[TextFile]:
    """設定の compact_docs の文書を並びの順に UTF-8 で読み込み、読み込めない文書は理由を持たせて続ける。"""
    # 相対パスはワークスペースの直下から、絶対パスはそのまま解決する（絶対パスは root を無視する）
    return [read_text_file(root / path, path=path) for path in paths]


def fit_context(
    status: dict[str, object],
    *,
    session_prompts: list[TextFile],
    compact_docs: list[TextFile],
    prompt_file: Path = PROMPT_FILE,
) -> FittedContext:
    """全てのファイルを参照の行にした注入文から始め、セッションプロンプト → 文書の順に本文へ置き換えて上限に収める。"""
    files = [*session_prompts, *compact_docs]
    # 読み込めたファイルは参照の行、読み込めないファイルは読み込めなかった扱いから始める
    statuses: list[_TextStatus] = ["referenced" if file.body is not None else "unreadable" for file in files]

    def _render() -> str:
        """今の扱いで注入文を描く。"""
        rows = [
            {**row, "body": file.body if row["status"] == "inlined" else None}
            for file, row in zip(files, _handled(files, statuses), strict=True)
        ]
        texts = {"session_prompts": rows[: len(session_prompts)], "compact_docs": rows[len(session_prompts) :]}
        return render_context({**status, **texts}, prompt_file=prompt_file)

    context = _render()
    for index, file in enumerate(files):
        # 読み込めない: 本文にできない
        if file.body is None:
            continue
        statuses[index] = "inlined"
        candidate = _render()
        # 上限に収まる: 本文のまま残す
        if len(candidate) <= CONTEXT_CHAR_LIMIT:
            context = candidate
            continue
        # 収まらない: 参照の行に戻して次へ続ける
        statuses[index] = "referenced"
    handled = _handled(files, statuses)
    return FittedContext(
        context=context,
        session_prompts=handled[: len(session_prompts)],
        compact_docs=handled[len(session_prompts) :],
    )


def _handled(files: list[TextFile], statuses: list[_TextStatus]) -> list[dict[str, str | None]]:
    """ファイルごとの扱いを `{path, status, reason}` にする。"""
    return [
        {"path": file.path, "status": status, "reason": file.reason}
        for file, status in zip(files, statuses, strict=True)
    ]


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
