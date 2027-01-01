"""ほかの project-index の配信元のブランチの文書を指す外部の資料の、登録・登録の解除・取得・取得の結果の保持・見回り。"""

from __future__ import annotations

import logging
import os
import queue
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Literal, cast

from mindstella.features.checks.checker import find_referrers
from mindstella.features.favorites import set_favorite
from mindstella.features.records.ids import reserve_ids
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import DocMissingError, ProjectIndexError
from mindstella.shared import config_defaults
from mindstella.shared.errors import (
    ArgumentError,
    ExternalDocNotFoundError,
    ExternalDocWithoutBodyError,
    ItemReferencedError,
    NotExternalDocError,
    ProjectIndexUnavailableError,
    WriteFailedError,
)
from mindstella.shared.html_body import mark_lines
from mindstella.shared.kinds import KINDS, RECORD_DIR, records_root, status_with
from mindstella.shared.single_flight import SingleFlight
from mindstella.shared.store import (
    Change,
    Problem,
    as_item,
    find_item,
    load_workspace,
    read_kind_items,
    require_workspace,
    save_change,
)
from mindstella.shared.store import body_format as path_body_format
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from mindstella.shared.record_types import DocItem

logger = logging.getLogger("mindstella.external_docs")

# 外部の資料のブランチの先頭の commit を見回る間隔の秒数を上書きする環境変数の名前
EXTERNAL_WATCH_INTERVAL_ENV = "MINDSTELLA_EXTERNAL_WATCH_INTERVAL"

# content を持たない変換の文書の、直コミットできない理由
CONVERTED_UNCOMMITTABLE = "変換で表示する文書のうち、1 ファイル 1 文書の YAML でない文書は直コミットできません"

# 見回りのスレッドが、依頼を待ちながら停止のマーカーを確認する間隔の秒数
_STOP_POLL_SEC = 0.5

# 登録する資料の種類と、登録した時点の状態
_REGISTERED_KIND = "文書"
_REGISTERED_STATUS = status_with("docs", "initial")

# 取得の結果の状態
type _ExternalStatus = Literal["ok", "missing", "no_body", "unreachable"]

# 本文の形式（Markdown・HTML の本文か、配信元の変換の結果の Markdown か）
type _BodyFormat = Literal["markdown", "html", "converted"]

# 見つからないもの（配信元・ブランチ・文書）
type _MissingKind = Literal["source", "ref", "doc"]

# 外部の資料を取得する関数（`fetch_external` か `fetch_external_body` と同じ呼び方）
type _FetchFn = Callable[..., ExternalResult]

# 項目の ID を指している記録の行を返却する
type FindReferrers = Callable[[Workspace, str], list[str]]

# 項目をお気に入りから除外し、登録があったかを返却する
type RemoveFavorite = Callable[[Path, str], bool]


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalRef:
    """資料の `external` の配信元・ブランチ・パスの組。"""

    source: str
    ref: str
    path: str

    @classmethod
    def of(cls, item: DocItem) -> ExternalRef | None:
        """資料の行の `external` から作る。`external` を持たない行は None。"""
        external = item.get("external")
        if not isinstance(external, dict):
            return None
        return cls(source=str(external["source"]), ref=str(external["ref"]), path=str(external["path"]))


@dataclass(frozen=True, slots=True, kw_only=True)
class ExternalResult:
    """1 つの外部の文書を取得した結果。"""

    status: _ExternalStatus
    # `missing` のとき見つからないもの
    missing: _MissingKind | None = None
    # 取得した本文の原文（`body_format` が `converted` のときは配信元の変換の結果の Markdown）
    body: str | None = None
    # `body_format` が `html` のとき、行のマーカーを追加した HTML
    marked_body: str | None = None
    # 直コミットできない理由（project-index の write_docs のエラーの本文）。できれば None
    uncommittable: str | None = None
    # 文書の一覧の `id`・`version`・`name`
    doc_id: str | None = None
    version: str | None = None
    name: str | None = None
    # 取得できなかった理由
    error: str | None = None
    # 本文の形式。`ok` のときだけ値を持つ
    body_format: _BodyFormat | None = None
    # `no_body` のとき、配信元の変換が失敗した理由
    conversion_error: str | None = None

    def to_record(self) -> dict[str, object]:
        """記録の取得の `external_docs.{ID}` の値にする。"""
        return {
            "status": self.status,
            "missing": self.missing,
            "body": self.body,
            "body_format": self.body_format,
            "marked_body": self.marked_body,
            "conversion_error": self.conversion_error,
        }


class ExternalResultCache:
    """ワークスペースのフォルダと外部の文書の指定の組ごとに、取得の結果と直コミットの可否の確認の結果をメモリに持つ。"""

    def __init__(self) -> None:
        """空の保持と、触る間だけ取る鍵を作る。"""
        self._results: dict[tuple[Path, ExternalRef], ExternalResult] = {}
        # 直コミットの可否の確認の結果（`ok` のみ）
        self._checks: dict[tuple[Path, ExternalRef], ExternalResult] = {}
        # 配信元・ブランチごとの結果を捨てた回数と、全て捨てた回数。取得・確認の間に捨てられた結果を保持しないために比べる
        self._generations: dict[tuple[str, str], int] = {}
        self._cleared = 0
        self._flight = SingleFlight[tuple[Path, ExternalRef, tuple[int, int]], ExternalResult]()
        self._guard = threading.Lock()

    def get(self, root: Path, ref: ExternalRef) -> ExternalResult | None:
        """保持した取得の結果を返却する。無ければ None。"""
        with self._guard:
            return self._results.get((root, ref))

    def generation(self, ref: ExternalRef) -> tuple[int, int]:
        """全て捨てた回数と、その配信元・ブランチの結果を捨てた回数の組を返却する。"""
        with self._guard:
            return self._generation_of(ref)

    def put(self, root: Path, ref: ExternalRef, result: ExternalResult, *, generation: tuple[int, int]) -> None:
        """結果を保持する。配信元につながらなかった結果と、取得を始めた後（`generation` の後）に捨てられた結果は保持しない。"""
        if result.status == "unreachable":
            return
        with self._guard:
            if self._generation_of(ref) == generation:
                self._results[(root, ref)] = result

    def check(self, root: Path, ref: ExternalRef, run: Callable[[], ExternalResult]) -> ExternalResult:
        """保持した可否の確認の結果があれば返却し、無ければ重なった呼び出しの間で `run` を 1 回だけ実行して返却する。"""
        key = (root, ref)
        with self._guard:
            held = self._checks.get(key)
            generation = self._generation_of(ref)
        if held is not None:
            return held

        def _check() -> ExternalResult:
            """直前の実行が保持した結果があれば使い回し、無ければ確認して `ok` だけを保持する。"""
            with self._guard:
                current = self._checks.get(key)
            if current is not None:
                return current
            result = run()
            with self._guard:
                if result.status == "ok" and self._generation_of(ref) == generation:
                    self._checks[key] = result
            return result

        return self._flight.run((root, ref, generation), _check)

    def discard(self, root: Path, ref: ExternalRef) -> None:
        """そのワークスペースのその外部の文書の取得と確認の結果を捨てる。"""
        with self._guard:
            self._advance(ref.source, ref.ref)
            self._results.pop((root, ref), None)
            self._checks.pop((root, ref), None)

    def discard_branch(self, source: str, ref: str) -> None:
        """全てのワークスペースの、配信元・ブランチが同じ取得と確認の結果を捨てる。"""
        with self._guard:
            self._advance(source, ref)
            for held in (self._results, self._checks):
                for key in [key for key in held if (key[1].source, key[1].ref) == (source, ref)]:
                    del held[key]

    def clear(self) -> None:
        """全ての取得と確認の結果を捨てる。"""
        with self._guard:
            self._cleared += 1
            self._results.clear()
            self._checks.clear()

    def _generation_of(self, ref: ExternalRef) -> tuple[int, int]:
        """捨てた回数の組を返却する（鍵は呼ぶ側が取る）。"""
        return self._cleared, self._generations.get((ref.source, ref.ref), 0)

    def _advance(self, source: str, ref: str) -> None:
        """配信元・ブランチの捨てた回数を 1 進める（鍵は呼ぶ側が取る）。"""
        self._generations[(source, ref)] = self._generations.get((source, ref), 0) + 1


class ExternalWatcher:
    """外部の資料の配信元・ブランチの先頭の commit を見回り、変わったブランチを通知する 1 本のスレッド。"""

    def __init__(
        self,
        *,
        targets: Callable[[], dict[tuple[str, str], list[Path]]],
        on_changed: Callable[[str, str], None],
        heads: Callable[[str], dict[str, str]],
        interval: float,
    ) -> None:
        """見回る対象・変わったときの処理・先頭の commit の取得・間隔を受け取る。"""
        self._targets = targets
        self._on_changed = on_changed
        self._heads = heads
        self._interval = interval
        # 配信元・ブランチ → 最後に確認した先頭の commit（ブランチが無ければ None）
        self._last: dict[tuple[str, str], str | None] = {}
        # 前の回で届かなかった配信元
        self._unreachable: set[str] = set()
        # 依頼された 1 回分の見回る対象と、終わったら立てるマーカー
        self._requests: queue.Queue[tuple[set[tuple[str, str]], threading.Event]] = queue.Queue()

    def start(self, stop: threading.Event) -> threading.Thread:
        """`daemon` のスレッドを始め、`stop` が立つまで、依頼を待ちながら間隔ごとに全ての対象を見回る。"""
        thread = threading.Thread(target=self._run, args=(stop,), name="mindstella-external-watch", daemon=True)
        thread.start()
        return thread

    def run_now(self, root: Path) -> None:
        """ワークスペースの外部の資料の配信元・ブランチを、間隔を待たずに見回るよう依頼し、終わるまで待つ。"""
        branches = {
            (ref.source, ref.ref)
            for item in read_kind_items(root, "docs")
            if (ref := ExternalRef.of(as_item(item, "docs"))) is not None
        }
        # 外部の資料が無い: 依頼しない
        if not branches:
            return
        done = threading.Event()
        self._requests.put((branches, done))
        done.wait()

    def watch_once(self, branches: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        """配信元ごとに先頭の commit を 1 回取得し、最初に確認したブランチと、最後に確認した値と違うブランチごとに通知する。"""
        by_source: dict[str, list[str]] = {}
        for source, ref in branches:
            by_source.setdefault(source, []).append(ref)
        changed: list[tuple[str, str]] = []
        for source, refs in by_source.items():
            try:
                heads = self._heads(source)
            except ProjectIndexError as error:
                # 届かない: その配信元を飛ばし、届かなくなったときだけ記録する
                if source not in self._unreachable:
                    self._unreachable.add(source)
                    logger.warning(
                        "mindstella.external.unreachable", extra={"source": source, "reason": str(error)}
                    )
                continue
            # 前の回で届かなかった配信元に届いた
            if source in self._unreachable:
                self._unreachable.discard(source)
                logger.info("mindstella.external.reachable", extra={"source": source})
            for ref in refs:
                key = (source, ref)
                current = heads.get(ref)
                # 最初に確認したか、先頭の commit が変わった（ブランチが無くなったときを含む）: 通知する
                # 最初に確認したブランチも通知するのは、保持してから最初の見回りまでに進んだ分を取り直すため
                if key not in self._last or self._last[key] != current:
                    self._last[key] = current
                    changed.append(key)
                    self._on_changed(source, ref)
        return changed

    def _run(self, stop: threading.Event) -> None:
        """依頼か間隔の経過を待って見回ることを、`stop` が立つまで繰り返す。"""
        next_at = time.monotonic()
        while not stop.is_set():
            wait = min(max(next_at - time.monotonic(), 0.0), _STOP_POLL_SEC)
            try:
                branches, done = self._requests.get(timeout=wait)
            except queue.Empty:
                # 間隔が過ぎた: 全ての対象を見回る
                if time.monotonic() >= next_at:
                    self._watch_safely(self._targets().keys())
                    next_at = time.monotonic() + self._interval
                continue
            # 依頼が届いた: 依頼の対象だけを見回り、依頼のマーカーを立てる
            try:
                self._watch_safely(branches)
            finally:
                done.set()

    def _watch_safely(self, branches: Iterable[tuple[str, str]]) -> None:
        """1 回見回り、想定外の例外は記録して次の回へ進む。"""
        try:
            self.watch_once(branches)
        except Exception:
            logger.exception("mindstella.external.watch_failed")


def watch_interval() -> float:
    """見回る間隔の秒数を返却する（環境変数があればその値）。"""
    value = os.environ.get(EXTERNAL_WATCH_INTERVAL_ENV)
    return float(value) if value else config_defaults.defaults().watch_intervals[EXTERNAL_WATCH_INTERVAL_ENV]


def fetch_external_body(ref: ExternalRef, *, port: int) -> ExternalResult:
    """文書の取得だけを呼び、本文と本文の形式の結果を返却する。文書の一覧と直コミットの可否は確認せず、取得できなくても送出しない。"""
    result, _ = _read_doc(ref, port)
    return result


def _read_doc(ref: ExternalRef, port: int) -> tuple[ExternalResult, dict[str, object]]:
    """文書を取得し、本文・本文の形式・行のマーカーを持つ結果と、取得の応答（取得できなければ空の辞書）を返却する。"""
    try:
        doc = project_index.get_doc(port, ref.source, ref.path, ref=ref.ref)
    except DocMissingError as error:
        return ExternalResult(status="missing", missing=error.missing, error=str(error)), {}
    except ProjectIndexError as error:
        return ExternalResult(status="unreachable", error=error.detail), {}
    # 本文と本文の形式（本文が無ければ配信元の変換の結果）
    raw_body = doc.get("body")
    converted = doc.get("markdown")
    if isinstance(raw_body, str):
        body = raw_body
        body_format: _BodyFormat = "html" if path_body_format(ref.path) == "html" else "markdown"
    elif isinstance(converted, str):
        body = converted
        body_format = "converted"
    else:
        # 本文も変換の結果も持たない
        conversion_error = _conversion_reason(doc.get("conversionError"))
        result = ExternalResult(
            status="no_body",
            conversion_error=conversion_error,
            error=str(ExternalDocWithoutBodyError(ref.path, conversion_error)),
        )
        return result, doc
    marked_body = mark_lines(body) if body_format == "html" else None
    return ExternalResult(status="ok", body=body, body_format=body_format, marked_body=marked_body), doc


def fetch_external(ref: ExternalRef, *, port: int, cwd: Path) -> ExternalResult:
    """本文と、文書の一覧の ID・バージョン・名前を取得し、直コミットの可否を確認した結果を返却する。取得できなくても送出しない。"""
    read, doc = _read_doc(ref, port)
    # 本文を取得できない: 一覧と可否を確認しない
    if read.body is None:
        return read
    # 文書の一覧の行（直コミットに使用するバージョンは一覧だけが持つ）
    try:
        rows = project_index.list_docs(port, ref.source, ref=ref.ref)
    except DocMissingError as error:
        return ExternalResult(status="missing", missing=error.missing, error=str(error))
    except ProjectIndexError as error:
        return ExternalResult(status="unreachable", error=error.detail)
    # 管理用の YAML で配信する文書は path が YAML を指すため、本文のパス（bodyPath）で照らす
    row = next((row for row in rows if (row.get("bodyPath") or row.get("path")) == ref.path), None)
    # 本文は取得できたのに一覧に無い: 文書が無いものとして扱う
    if row is None:
        return ExternalResult(status="missing", missing="doc", error=f"文書の一覧にありません: {ref.path}")
    doc_id = _str_or_none(row.get("id"))
    version = _str_or_none(row.get("version"))
    # 直コミットの可否（変換の文書はファイルの中身の置き換えで確認する）
    content = doc.get("content")
    try:
        if read.body_format != "converted":
            uncommittable = project_index.check_direct_commit(
                port, ref.source, cwd, ref=ref.ref, doc_id=doc_id or "", version=version or "", body=read.body
            )
        elif isinstance(content, str):
            uncommittable = project_index.check_direct_commit(
                port, ref.source, cwd, ref=ref.ref, doc_id=doc_id or "", version=version or "", content=content
            )
        else:
            # 1 ファイル 1 文書の YAML でない: 置き換えられない
            uncommittable = CONVERTED_UNCOMMITTABLE
    except ProjectIndexError as error:
        return ExternalResult(status="unreachable", error=error.detail)
    return replace(
        read, uncommittable=uncommittable, doc_id=doc_id, version=version, name=_str_or_none(row.get("name"))
    )


def resolve_external_docs(
    items: Sequence[DocItem],
    *,
    port: int,
    cwd: Path,
    cache: ExternalResultCache,
    fetch: _FetchFn = fetch_external_body,
) -> tuple[dict[str, dict[str, object]], bool]:
    """外部の資料ごとの記録の取得の値と、応答を保持してよいか（unreachable を含まないか）を返却する。"""
    records: dict[str, dict[str, object]] = {}
    unreachable: dict[str, ExternalResult] = {}
    for item in items:
        ref = ExternalRef.of(item)
        if ref is None:
            continue
        held = cache.get(cwd, ref)
        if held is not None:
            # 保持した結果: 使い回す
            result = held
        elif ref.source in unreachable:
            # この呼び出しで届かなかった配信元: 呼ばずに届かないものとする
            result = unreachable[ref.source]
        else:
            generation = cache.generation(ref)
            result = fetch(ref, port=port)
            cache.put(cwd, ref, result, generation=generation)
            if result.status == "unreachable":
                unreachable[ref.source] = result
        records[str(item["id"])] = result.to_record()
    cacheable = all(record["status"] != "unreachable" for record in records.values())
    return records, cacheable


def external_body(ref: ExternalRef, *, port: int, cwd: Path, cache: ExternalResultCache) -> str | None:
    """コメントの箇所の確認に使用する本文を、保持した結果か取得した結果から返却する。取得できなければ None。"""
    result = cache.get(cwd, ref)
    # 保持していない: 取得して保持する
    if result is None:
        generation = cache.generation(ref)
        result = fetch_external_body(ref, port=port)
        cache.put(cwd, ref, result, generation=generation)
    return result.body if result.status == "ok" else None


def check_external_commit(ref: ExternalRef, *, port: int, cwd: Path, cache: ExternalResultCache) -> ExternalResult:
    """直コミットの可否を、保持した確認の結果か、確認し直した結果で返却する。"""
    return cache.check(cwd, ref, lambda: fetch_external(ref, port=port, cwd=cwd))


def external_target(ref: ExternalRef, *, port: int, cwd: Path) -> dict[str, object]:
    """スレッドの取得の `target_external` を、保持した結果を使用せずに今の値で返却する。"""
    result = fetch_external(ref, port=port, cwd=cwd)
    return {
        "source": ref.source,
        "ref": ref.ref,
        "path": ref.path,
        "doc_id": result.doc_id,
        "version": result.version,
        "body": result.body,
        "body_format": result.body_format,
        "uncommittable": result.uncommittable,
        "error": result.error,
    }


def check_external(
    items: Sequence[DocItem], *, port: int, cwd: Path, fetch: _FetchFn = fetch_external
) -> tuple[list[Problem], list[dict[str, str]]]:
    """外部の資料ごとに取得し、見つからないものを問題、直コミットできない・確認できないものを警告にする。"""
    problems: list[Problem] = []
    warnings: list[dict[str, str]] = []
    unreachable: set[str] = set()
    docs_file = f"{RECORD_DIR}/{KINDS['docs'].file}"
    for index, item in enumerate(items):
        ref = ExternalRef.of(item)
        if ref is None:
            continue
        key = f"items[{index}].external"
        item_id = str(item.get("id"))
        # この呼び出しで届かなかった配信元: 呼ばずに届かないものとする
        if ref.source in unreachable:
            result = ExternalResult(status="unreachable", error=f"配信元 {ref.source} に届きません")
        else:
            result = fetch(ref, port=port, cwd=cwd)
        if result.status == "missing":
            # 文書・ブランチ・配信元が無い: 問題
            problems.append(
                Problem(kind="missing_external", file=docs_file, id=item_id, key=key, detail=result.error or "")
            )
        elif result.status == "no_body":
            # 本文も変換の結果も持たない: 表示できない警告
            reason = result.conversion_error or "本文も変換の結果も持ちません"
            warnings.append(
                {
                    "kind": "external_without_body",
                    "file": docs_file,
                    "key": key,
                    "detail": f"{item_id}: 本文を表示できません: {reason}",
                }
            )
        elif result.status == "unreachable":
            # 配信元に届かない: 確認できなかった警告
            unreachable.add(ref.source)
            warnings.append(
                {
                    "kind": "external_unchecked",
                    "file": docs_file,
                    "key": key,
                    "detail": f"{item_id}: 配信元に届かないため確認できません: {result.error}",
                }
            )
        elif result.uncommittable is not None:
            # 直コミットできない: AI が修正できない警告
            warnings.append(
                {
                    "kind": "uncommittable_external",
                    "file": docs_file,
                    "key": key,
                    "detail": f"{item_id}: AI はこの資料を直コミットで修正できません: {result.uncommittable}",
                }
            )
    return problems, warnings


def register_external_doc(
    root: Path,
    *,
    source: str,
    ref: str,
    path: str,
    port: int,
    lock: Callable[[], AbstractContextManager[None]],
    fetch: _FetchFn = fetch_external,
) -> dict[str, object]:
    """外部の文書を確認してから、鍵の中で資料の行を末尾に追加し、ID と直コミットの可否を返却する。"""
    # 1. ワークスペースと引数を確認する
    require_workspace(root)
    _check_external_path(path)
    if source == workspace_id_of(root):
        msg = "source"
        raise ArgumentError(msg, "ワークスペース自身の配信元は登録できません")
    # 2. project-index への問い合わせは鍵の外で済ませる
    external = ExternalRef(source=source, ref=ref, path=path)
    result = fetch(external, port=port, cwd=root)
    if result.status == "missing":
        missing = result.missing or "doc"
        raise ExternalDocNotFoundError(missing, {"source": source, "ref": ref, "doc": path}[missing])
    if result.status == "unreachable":
        raise ProjectIndexUnavailableError(result.error or "")
    if result.status == "no_body":
        raise ExternalDocWithoutBodyError(path, result.conversion_error)
    # 3. 鍵の中で、同じ外部の文書が無ければ行を追加する
    with lock():
        workspace = load_workspace(root)
        items = workspace.items["docs"]
        registered = next(
            (item for item in items if ExternalRef.of(as_item(item, "docs")) == external), None
        )
        if registered is not None:
            # 登録済み: 書き込まない
            item_id = str(registered["id"])
            created = False
        else:
            item_id = reserve_ids(root, "docs", items, [])[0]
            row = {
                "id": item_id,
                "title": result.name or PurePosixPath(path).name,
                "doc_type": _REGISTERED_KIND,
                "status": _REGISTERED_STATUS,
                "external": {"source": source, "ref": ref, "path": path},
            }
            save_change(workspace, Change(kind="docs", items=[*items, as_item(row)]))
            created = True
    return {
        "id": item_id,
        "registered": created,
        "doc_id": result.doc_id,
        "committable": result.uncommittable is None,
        "uncommittable": result.uncommittable,
    }


def unregister_external_doc(
    root: Path, *, item_id: str, find_referrers: FindReferrers, remove_favorite: RemoveFavorite
) -> dict[str, object]:
    """外部の資料の行と、そのお気に入りの行を削除する。お気に入りを書き込めなければ資料の行も前の中身に戻す。"""
    workspace = load_workspace(root)
    ref = find_item(workspace, item_id)
    # 本文の資料: 登録の解除では削除しない
    if "external" not in ref.item:
        raise NotExternalDocError(item_id)
    referrers = find_referrers(workspace, item_id)
    # ほかの項目が指している: 削除しない
    if referrers:
        msg = f"{item_id} を指している記録があります"
        raise ItemReferencedError(msg, referrers)
    docs_path = records_root(root) / KINDS["docs"].file
    previous = docs_path.read_bytes()
    items = [item for item in workspace.items["docs"] if item.get("id") != item_id]
    save_change(workspace, Change(kind="docs", items=items))
    try:
        favorite = set_favorite(root, item_id=item_id, favorite=False)
    except WriteFailedError:
        # お気に入りを書き込めなかった: 資料の行を前の中身に戻してから送出する
        docs_path.write_bytes(previous)
        raise
    return {"id": item_id, "unfavorited": bool(favorite["changed"])}


def _check_external_path(path: str) -> None:
    """外部の文書のパスが、配信元の直下からの相対パスかを確認する。"""
    parts = path.split("/")
    # 空・絶対パス・`..` の区切りを持つ
    if not path or path.startswith("/") or ".." in parts:
        msg = "path"
        raise ArgumentError(msg, "配信元の直下からの文書のパスを渡してください")


def _conversion_reason(value: object) -> str | None:
    """文書の取得の conversionError から、位置と detail をつないだ変換の失敗の理由を組み立てる。"""
    # オブジェクトでないか detail が文字列でない: 理由は無い
    if not isinstance(value, dict):
        return None
    error = cast("dict[str, object]", value)
    detail = error.get("detail")
    if not isinstance(detail, str):
        return None
    # 位置（ファイル・行・列）を持つ分だけ前に付ける
    position = ""
    file = error.get("file")
    if isinstance(file, str):
        position = file
        line = error.get("line")
        if isinstance(line, int) and not isinstance(line, bool):
            position += f":{line}"
            column = error.get("column")
            if isinstance(column, int) and not isinstance(column, bool):
                position += f":{column}"
    return f"{position}: {detail}" if position else detail


def _str_or_none(value: object) -> str | None:
    """文字列ならそのまま、それ以外は None を返却する。"""
    return value if isinstance(value, str) else None
