"""`commit` の前の、点検待ちの本文にある記載の警告の点検と、鍵を取った後の結果の確定。

ワークスペースには書き込まない。点検（`inspect_bodies`）は書き換えの鍵を取らずに呼び、確定（`settle_inspection`）は鍵を取ってから呼ぶ。
"""

from __future__ import annotations

import logging
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from checker import include_markers, is_sole_marker_line, resolve_include
from kinds import id_number, workspace_path
from mdmark_cli import (
    CliFailedError,
    CliIssue,
    CliUnavailableError,
    MdmarkCli,
    prepare_cli,
    run_cli_check,
)
from mdmark_ref import NPM_VERSION, resolve_ref
from store import body_format, dump_yaml, load_workspace, read_body
from text_serve import TEXT_DIRS, TEXT_MAX_BYTES
from workspace_id import workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping, Sequence

    from history import BodyWarning
    from store import Workspace

_logger = logging.getLogger(__name__)

# `check --text` の 1 回を待つ秒数（1,000 回の実測の p99.9 0.76 秒 + 余裕 50% を切り上げ）
BODY_CHECK_TIMEOUT_SEC = 2

# `check --config` の 1 回を待つ秒数（245 件の本文の実測 約 2 秒を元に決めた値）
INCLUDE_CHECK_TIMEOUT_SEC = 4

# mdmark の点検を始めてから全て終わるまでを待つ秒数（216 件の本文の実測 19.72 秒 + 余裕 50% を切り上げ）
BODY_CHECK_TOTAL_TIMEOUT_SEC = 30

# `check --text` を同時に実行する件数
BODY_CHECK_WORKERS = 4

# プレビューの詳細が本文を描くときの、mdmark の機能のオン・オフ（プレビューでオフの機能の警告を出さない）
PREVIEW_FEATURES: dict[str, bool] = {
    "glossary": False,
    "backlinks": False,
    "comments": False,
    "print": True,
    "anchors": False,
    "sections": False,
    "table": True,
    "toc": False,
    "views": False,
    "mermaid": False,
    "side-toc": False,
    "back-to-top": False,
    "diagram-resize": False,
    "lightbox": False,
}

# 描いた結果に、条件なしに警告が出る種類
SHOWN_KINDS = frozenset(
    {
        "syntax_warning",
        "diagram_invalid",
        "retired_diagram",
        "annotation_undefined",
        "annotation_unused",
        "annotation_duplicate",
        "map_invalid",
        "map_invalid_value",
        "map_retired_key",
        "map_unknown_ref",
        "map_ambiguous_ref",
        "map_unknown_class",
        "map_unknown_line",
        "map_unknown_icon",
    }
)

# 描いた結果に警告が出ない種類
HIDDEN_KINDS = frozenset({"unknown_mark", "unknown_mark_arg", "mark_option_unapplied"})

# エラーに並べる警告の行数（超えた分は件数のみを出す）
MAX_WARNING_LINES = 50

# `check --config` に渡す設定ファイルの名前
_CONFIG_FILE = "mdmark.config.yaml"

# 取り込みの誤りの種類の頭（`include_target_missing`・`include_circular`）
_INCLUDE_KIND_PREFIX = "include_"

# map の範囲の開始のマーカー（補足の `map-data` は該当しない）
_MAP_START = re.compile(r"<!--\s*map\s*(?::|-->)")

# `features` のマーカー
_FEATURES_MARKER = re.compile(r"<!--\s*features\s*:")

# 取り込み先をたどる Markdown の拡張子
_MARKDOWN_SUFFIXES = (".md", ".markdown")

# 点検の間に本文が変わったか、点検待ちが追加された場合の理由
_CHANGED_REASON = "点検の間に、本文・取り込み先・点検待ちのどれかが変わりました"


@dataclass(frozen=True, slots=True, kw_only=True)
class InspectedBody:
    """本文 1 件の点検の結果。"""

    # 項目の ID
    id: str
    # 本文のワークスペースの直下からのパス
    path: str
    # 点検で読み込んだファイル（本文と、たどった取り込み先）のパス → 中身。取得できなかった取り込み先は None
    files: Mapping[str, str | None]
    # 単独の取り込みのマーカーがある (ファイル, 行)
    markers: frozenset[tuple[str, int]]
    # 拒否の対象になる警告
    warnings: tuple[BodyWarning, ...]
    # mdmark の点検を終えたか
    finished: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class BodyInspection:
    """鍵を取る前の、点検待ちの全体の点検の結果。"""

    # 点検を始めた時点の点検待ちの ID
    waiting: tuple[str, ...]
    # 点検した本文（Markdown の本文を持たない項目は入らない）
    bodies: tuple[InspectedBody, ...] = ()
    # CLI を使用できない端末の理由
    unavailable: str | None = None
    # mdmark の点検を終えられなかった理由（最初の 1 件）
    failed: str | None = None
    # mdmark のバージョン（点検する本文が無ければ None）
    version: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class BodyCheckOutcome:
    """鍵を取った後に確定した点検の結果。"""

    # `commit` の結果の `body_check.status`
    status: Literal["checked", "none", "unavailable", "failed"]
    # `unavailable`・`failed` の理由
    reason: str | None
    # 拒否の対象になる警告（項目の ID の番号・ファイル・行の順）
    warnings: tuple[BodyWarning, ...]
    # 成功した場合に点検待ちから削除する ID
    finished: frozenset[str]


def inspect_bodies(
    root: Path,
    waiting: Sequence[str],
    *,
    state_root: Path,
    resolve: Callable[[str | None], str] = resolve_ref,
    prepare: Callable[[Path, str], MdmarkCli] = prepare_cli,
    check: Callable[..., list[CliIssue]] = run_cli_check,
    monotonic: Callable[[], float] = time.monotonic,
) -> BodyInspection:
    """点検待ちの本文を読み込み、取り込み先と mdmark の記法を点検する（鍵を取らずに呼ぶ）。"""
    empty = BodyInspection(waiting=tuple(waiting))
    # 点検待ちが無い: バージョンの解決と CLI の用意をしない
    if not waiting:
        return empty
    workspace = load_workspace(root)
    markdowns = _markdown_bodies(workspace, waiting)
    # Markdown の本文が 1 件も無い
    if not markdowns:
        return empty
    bodies = tuple(
        _inspect_includes(root, item_id, path, text) for item_id, (path, text) in markdowns.items()
    )
    mdmark = workspace.settings.get("mdmark", {})
    version = resolve(mdmark.get("version"))
    included = replace(empty, bodies=bodies, version=version)
    # develop のバージョンを問い合わせられていない: 取得するバージョンが決まらない
    if NPM_VERSION.fullmatch(version) is None:
        return replace(included, failed="mdmark のバージョンを解決できません")
    try:
        cli = prepare(state_root, version)
        with tempfile.TemporaryDirectory(prefix="mindstella-body-check-") as name:
            folder = Path(name)
            _write_config(folder, root, bodies, mdmark.get("map"))
            texts, include_issues = _run_checks(cli, folder, bodies, check, monotonic)
    except CliUnavailableError as error:
        return replace(included, unavailable=str(error))
    except (CliFailedError, OSError) as error:
        # 取得できないか、一時のフォルダを作れない: 取り込み先の点検の結果のみを使用する
        return replace(included, failed=str(error))
    errors = [result for result in (*texts, include_issues) if isinstance(result, CliFailedError)]
    return replace(
        included,
        bodies=tuple(
            _merge_issues(body, issues, include_issues, version)
            for body, issues in zip(bodies, texts, strict=True)
        ),
        failed=str(errors[0]) if errors else None,
    )


def settle_inspection(
    root: Path, inspection: BodyInspection, waiting: Sequence[str], *, force: bool
) -> BodyCheckOutcome:
    """鍵を取った後の本文と点検待ちを、点検した時点と比べて、使用する警告と点検を終えた本文を決める。"""
    markdowns = _markdown_bodies(load_workspace(root), waiting) if waiting else {}
    inspected = {body.id: body for body in inspection.bodies}
    warnings: list[BodyWarning] = []
    finished: set[str] = set()
    unfinished: set[str] = set()
    for item_id in waiting:
        body = inspected.get(item_id)
        # 点検の間に追加された点検待ち
        if item_id not in inspection.waiting:
            unfinished.add(item_id)
        elif body is None:
            # Markdown の本文を持たなかった項目: 今も持たなければ終え、持つなら次の commit で点検する
            (unfinished if item_id in markdowns else finished).add(item_id)
        elif _is_changed(root, body, markdowns.get(item_id)):
            # 点検の間に変わった本文: 変わる前の警告を使用しない
            unfinished.add(item_id)
        else:
            warnings.extend(body.warnings)
            # 使用できない端末と強制では、点検を終えられなくても残さない
            done = body.finished or inspection.unavailable is not None or force
            (finished if done else unfinished).add(item_id)
    status, reason = _status_of(inspection, waiting, unfinished)
    if reason is not None:
        _logger.warning(
            "mindstella.commit.body_check_incomplete",
            extra={
                "workspace_id": workspace_id_of(root),
                "status": status,
                "reason": reason,
                "mdmark_version": inspection.version,
                "unfinished": len(unfinished),
            },
        )
    return BodyCheckOutcome(
        status=status, reason=reason, warnings=_ordered(warnings), finished=frozenset(finished)
    )


def warning_lines(warnings: Sequence[BodyWarning]) -> list[str]:
    """警告を、ツールのエラーの本文の行にする（MAX_WARNING_LINES を超えた分は件数の 1 行にする）。"""
    lines = [
        f"{warning['id']}: {warning['file']}:{warning['line']}: {warning['message']}"
        for warning in warnings[:MAX_WARNING_LINES]
    ]
    rest = len(warnings) - MAX_WARNING_LINES
    return [*lines, f"ほか {rest} 件"] if rest > 0 else lines


def _markdown_bodies(workspace: Workspace, item_ids: Collection[str]) -> dict[str, tuple[str, str]]:
    """項目のうち Markdown の本文を持つものの、ID → 本文のワークスペースの直下からのパスと中身を、item_ids の順に返却する。"""
    names = {
        item["id"]: name
        for items in workspace.items.values()
        for item in items
        if isinstance(name := item.get("body"), str) and body_format(name) == "markdown"
    }
    found: dict[str, tuple[str, str]] = {}
    for item_id in item_ids:
        name = names.get(item_id)
        text = read_body(workspace, name) if name is not None else None
        if name is not None and text is not None:
            found[item_id] = (workspace_path(name), text)
    return found


def _inspect_includes(root: Path, item_id: str, path: str, markdown: str) -> InspectedBody:
    """本文から単独の取り込みのマーカーをたどり、取得できない取り込み先と循環を警告にする。"""
    files: dict[str, str | None] = {path: markdown}
    markers: set[tuple[str, int]] = set()
    warnings: list[BodyWarning] = []

    def visit(source: str, text: str, trail: tuple[str, ...]) -> None:
        """1 つのファイルのマーカーを点検し、取り込み先の Markdown をたどる。"""
        for marker in include_markers(text):
            # 描いた結果に取り込まれず、警告も出ないマーカー
            if not marker.sole:
                continue
            markers.add((source, marker.line))
            target = resolve_include(root, source, marker.path)
            message = _include_problem(target.kind, marker.path)
            # たどっている途中のファイルを指す
            if target.path in trail:
                message = f"取り込みが循環しています: {marker.path}（循環の原因になる取り込みのマーカーを削除してください）"
            if message is not None:
                warnings.append({"id": item_id, "file": source, "line": marker.line, "message": message})
            # 同じファイルの 2 回目の取り込みはたどらない
            if target.path in files:
                continue
            files[target.path] = target.text if target.kind == "ok" else None
            if target.kind == "ok" and target.path.endswith(_MARKDOWN_SUFFIXES):
                visit(target.path, target.text, (*trail, target.path))

    visit(path, markdown, (path,))
    return InspectedBody(
        id=item_id,
        path=path,
        files=files,
        markers=frozenset(markers),
        warnings=tuple(warnings),
        finished=False,
    )


def _include_problem(kind: Literal["ok", "missing", "too_large", "not_text"], path: str) -> str | None:
    """取り込み先を取得できない理由と修正方法を返却する（取得できれば None）。"""
    match kind:
        case "ok":
            return None
        case "missing":
            folders = "・".join(f"{folder}/" for folder in TEXT_DIRS)
            return f"取り込み先を取得できません: {path}（{folders} にあるファイルを、マーカーを記載したファイルからの相対パスで指定してください）"
        case "too_large":
            return f"取り込み先が大きすぎます: {path}（{TEXT_MAX_BYTES} バイト以下にしてください）"
        case "not_text":
            return f"取り込み先がテキストのファイルではありません: {path}（UTF-8 のテキストのファイルを指定してください）"


def _write_config(
    folder: Path, root: Path, bodies: Sequence[InspectedBody], map_settings: Mapping[str, object] | None
) -> None:
    """一時のフォルダに、CLI の設定ファイルと、本文と取り込み先のフォルダへのシンボリックリンクを配置する。"""
    for name in TEXT_DIRS:
        if (root / name).is_dir():
            (folder / name).symlink_to((root / name).resolve(), target_is_directory=True)
    config: dict[str, object] = {
        "features": dict(PREVIEW_FEATURES),
        # out は点検では書き出さないが、拡張子が .html のパスを必須とする
        "build": {"include": [body.path for body in bodies], "out": "out.html"},
    }
    # ワークスペースの設定にある場合のみ入れる
    if map_settings is not None:
        config["map"] = dict(map_settings)
    (folder / _CONFIG_FILE).write_text(dump_yaml(config), encoding="utf-8")


def _run_checks(
    cli: MdmarkCli,
    folder: Path,
    bodies: Sequence[InspectedBody],
    check: Callable[..., list[CliIssue]],
    monotonic: Callable[[], float],
) -> tuple[list[list[CliIssue] | CliFailedError], list[CliIssue] | CliFailedError]:
    """本文ごとの `check --text` と、1 回の `check --config` を同時に実行し、報告された行か失敗を返却する。"""
    deadline = monotonic() + BODY_CHECK_TOTAL_TIMEOUT_SEC

    def run(args: Sequence[str], limit: float, stdin: str = "") -> list[CliIssue] | CliFailedError:
        """1 回の上限と全体の残りの短い方で `check` を実行する。"""
        remaining = deadline - monotonic()
        # 全体の上限を過ぎた: 始めない
        if remaining <= 0:
            return CliFailedError(f"全体の点検が {BODY_CHECK_TOTAL_TIMEOUT_SEC} 秒で終わりませんでした")
        try:
            return check(
                cli,
                [*args, "--config", _CONFIG_FILE],
                cwd=folder,
                timeout_sec=min(limit, remaining),
                stdin=stdin,
            )
        except CliFailedError as error:
            return error

    with ThreadPoolExecutor(1) as include_pool, ThreadPoolExecutor(BODY_CHECK_WORKERS) as text_pool:
        include_future = include_pool.submit(run, [], INCLUDE_CHECK_TIMEOUT_SEC)
        text_futures = [
            text_pool.submit(run, ["--text", "-"], BODY_CHECK_TIMEOUT_SEC, body.files[body.path] or "")
            for body in bodies
        ]
        return [future.result() for future in text_futures], include_future.result()


def _merge_issues(
    body: InspectedBody,
    issues: list[CliIssue] | CliFailedError,
    include_issues: list[CliIssue] | CliFailedError,
    version: str,
) -> InspectedBody:
    """取り込み先の点検の結果に、CLI が報告した行のうちプレビューに出る警告を加える。"""
    warnings = list(body.warnings)
    if not isinstance(issues, CliFailedError):
        lines = (body.files[body.path] or "").split("\n")
        warnings.extend(
            {"id": body.id, "file": body.path, "line": issue.line, "message": issue.message}
            for issue in issues
            if _is_shown(issue, lines, version=version)
        )
    if not isinstance(include_issues, CliFailedError):
        # 取り込み先の点検で警告にした行は、同じ内容の CLI の報告を加えない
        known = {(warning["file"], warning["line"]) for warning in body.warnings}
        warnings.extend(
            {"id": body.id, "file": issue.file, "line": issue.line, "message": issue.message}
            for issue in include_issues
            if issue.kind.startswith(_INCLUDE_KIND_PREFIX)
            and (issue.file, issue.line) in body.markers
            and (issue.file, issue.line) not in known
        )
    return replace(
        body,
        warnings=tuple(warnings),
        finished=not isinstance(issues, CliFailedError) and not isinstance(include_issues, CliFailedError),
    )


def _is_shown(issue: CliIssue, lines: Sequence[str], *, version: str) -> bool:
    """`check --text` の 1 行が、プレビューに出る警告かを返却する。"""
    if issue.kind in SHOWN_KINDS:
        return True
    if issue.kind in HIDDEN_KINDS:
        return False
    line = lines[issue.line - 1] if 0 < issue.line <= len(lines) else ""
    # 開始のマーカーの引数のキーは警告が出ず、補足のキーは出る
    if issue.kind == "map_unknown_key":
        return _MAP_START.search(line) is None
    # マーカーのみの行と features のマーカーは警告が出て、文の途中と HTML の要素の中は出ない
    if issue.kind == "legacy_mark":
        return is_sole_marker_line(line) or _FEATURES_MARKER.search(line) is not None
    # 表に無い種類: 描いた結果に出るか分からないため、拒否せずに記録する
    _logger.warning(
        "mindstella.commit.body_check_unknown_kind",
        extra={"kind": issue.kind, "mdmark_version": version},
    )
    return False


def _is_changed(root: Path, body: InspectedBody, current: tuple[str, str] | None) -> bool:
    """点検した本文か、たどった取り込み先の中身が、点検した時点から変わったかを返却する。"""
    if current != (body.path, body.files[body.path]):
        return True
    for path, text in body.files.items():
        if path == body.path:
            continue
        target = resolve_include(root, "", path)
        if (target.text if target.kind == "ok" else None) != text:
            return True
    return False


def _status_of(
    inspection: BodyInspection, waiting: Sequence[str], unfinished: Collection[str]
) -> tuple[Literal["checked", "none", "unavailable", "failed"], str | None]:
    """点検の結果の状態と、終えられなかった理由を返却する。"""
    # 終えられなかった本文があるか、点検に失敗した
    if unfinished or inspection.failed is not None:
        return "failed", inspection.failed or _CHANGED_REASON
    # CLI を使用できない端末
    if inspection.unavailable is not None:
        return "unavailable", inspection.unavailable
    # 点検待ちが無い
    if not inspection.waiting and not waiting:
        return "none", None
    return "checked", None


def _ordered(warnings: Sequence[BodyWarning]) -> tuple[BodyWarning, ...]:
    """同じ箇所の同じ内容を 1 件にし（番号の小さい ID を残す）、項目の ID の番号・ファイル・行の順に並べる。"""
    unique: dict[tuple[str, int, str], BodyWarning] = {}
    for warning in sorted(warnings, key=lambda entry: (id_number(entry["id"]), entry["file"], entry["line"])):
        unique.setdefault((warning["file"], warning["line"], warning["message"]), warning)
    return tuple(unique.values())
