"""配信しているワークスペースの記録のファイルの書き換えを前回の中身と比べて履歴に記録し、外部の変更をまとめ、重なった ID を通知する。

記録のファイル（種類ごとの YAML と本文）は書き込まず、`history.yaml` と `changes.yaml` だけを書き込む。
"""

from __future__ import annotations

import contextlib
import dataclasses
import logging
import os
import subprocess
import threading
import time
from collections import Counter
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Literal, cast

import yaml

from mindstella.features.change_detection import git_changes
from mindstella.features.change_detection.build_gate import BuildGate
from mindstella.integrations.project_index.glossary_tables import (
    TermRecord,
    collect_glossary_tables,
    plan_glossary,
)
from mindstella.integrations.project_index.project_index import (
    ProjectIndexError,
    list_terms,
    write_docs,
)
from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.errors import WriteFailedError
from mindstella.shared.history.history import (
    EXTERNAL_SUMMARY,
    HISTORY_FILE,
    Changes,
    ItemHistory,
    Pending,
    RemovedItem,
    advance_seq,
    commit_pending,
    drop_body_waiting,
    flush_pending,
    history_limit,
    load_changes,
    load_item_history,
    make_entry,
    note_body_waiting,
    note_pending,
    note_removed,
    removed_items,
    stack_history,
)
from mindstella.shared.inject_session import process_started_at
from mindstella.shared.kinds import (
    BODY_DIR,
    BODY_REF_PREFIX,
    KINDS,
    SETTINGS_FILE,
    Kind,
    body_root,
    kind_of_id,
    records_root,
    workspace_path,
)
from mindstella.shared.records.doc_completion import ensure_open_decisions
from mindstella.shared.records.ids import reserve_ids
from mindstella.shared.state import read_session, workspace_dir
from mindstella.shared.store import (
    CHANGES_FILE,
    as_item,
    as_settings,
    body_format,
    dump_yaml,
    is_dict,
    is_list,
    load_yaml_text,
    now_utc,
    remove_files,
    workspace_lock,
    write_failed,
    write_temp,
)
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from contextlib import AbstractContextManager
    from pathlib import Path

    from mindstella.features.change_detection.types import EnterNotice, HasBackgroundWork
    from mindstella.shared.record_types import Item, Settings
    from mindstella.shared.store import Workspace

logger = logging.getLogger("change_detection")

# 用語集の書き込みを断られた・project-index に届かなかった後、次に照合するまでの秒数
GLOSSARY_RETRY_SEC = 5.0

# 用語集の照合を待つ秒数を変える環境変数（結合テストで縮める）
_GLOSSARY_RETRY_ENV = "MINDSTELLA_GLOSSARY_RETRY_SEC"

# 前回の中身のうち、用語集の照合に使用する種類の YAML（このほかに直下の docs/ の *.md）
GLOSSARY_FILES = frozenset({"docs.yaml", "terms.yaml"})

# 書き換えのマーカーを作り直す間隔（秒。書き換えの通知と同じ）
POLL_INTERVAL_SEC = 0.25

# 外部の変更を最後に記録してから、まとめるまで待つ秒数
EXTERNAL_COMMIT_DELAY_SEC = 60

# 外部の変更をまとめるまでの秒数を置き換える環境変数（結合テストで縮める）
_EXTERNAL_COMMIT_DELAY_ENV = "MINDSTELLA_EXTERNAL_COMMIT_DELAY_SEC"

# 状態のフォルダの `workspaces/{ID}/` の下の、前回の中身のフォルダ名
SNAPSHOT_DIR = "snapshot"

# ペインへ貼り付ける、重なった ID の文の構造（`{entries}` に `{ID}（{ファイル名}）` を `、` でつないで入れる）
DUPLICATE_MESSAGE = (
    "[mindstella] 同じ ID の項目が 2 件あります: {entries}。片方の ID を next_id で再採番してください"
)

# 重なった ID の文で、ID を並べる区切り
_DUPLICATE_SEPARATOR = "、"

# ログの行の頭
_LOG_PREFIX = "[change-detection]"

# 確認する本文の拡張子
_BODY_PATTERNS = ("*.md", "*.html")

# 確認する種類の YAML（記録のフォルダからのパス）
_WATCHED_FILES = tuple(spec.file for spec in KINDS.values())


class Writer(StrEnum):
    """見つけた書き換えの書き込んだ元。"""

    # MindStella のセッションの応答の途中の変更として記録する
    AI = "ai"
    # 外部の変更として記録し、自動でまとめる
    EXTERNAL = "external"


@dataclass(frozen=True, slots=True, kw_only=True)
class Snapshot:
    """確認するファイルの前回の中身と、そのときの HEAD のコミット。"""

    # 記録のフォルダからのパス（`decisions.yaml`・`docs/D-1.mark.md` など）→ 中身
    files: dict[str, str]
    # Git の作業ツリーでないか、コミットが無ければ None
    git_head: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemDiff:
    """前回と今の中身を比べた、項目ごとの追加・変更・削除。"""

    # 追加した項目（種類の順・項目の並びの順）
    added: list[tuple[Kind, Item]]
    # 変えた項目（種類・前の項目・今の項目・前の本文・今の本文）
    changed: list[tuple[Kind, Item, Item, str | None, str | None]]
    # 削除した項目（種類・前の項目）
    removed: list[tuple[Kind, Item]]

    def is_empty(self) -> bool:
        """追加・変更・削除がどれも無いか。"""
        return not self.added and not self.changed and not self.removed


# ワークスペースの絶対パス → 動いている変更の検知
_DETECTORS: dict[Path, ChangeDetector] = {}
_DETECTORS_GUARD = threading.Lock()


class ChangeDetector:
    """1 つのワークスペースの変更の検知。配信を起動するときに作って始め、止めるときに止める。"""

    def __init__(
        self,
        root: Path,
        state_dir: Path,
        write_lock: threading.Lock,
        *,
        enter_notice: EnterNotice,
        has_background_work: HasBackgroundWork,
        on_changed: Callable[[], None] | None = None,
        project_index_port: int | None = None,
        gate: BuildGate | None = None,
    ) -> None:
        """ワークスペース・状態のフォルダ・ツールと共有する書き換えの鍵・ペインへ文を入力する関数・バックグラウンドタスクを判定する関数と、書き換えを見つけたときに呼ぶ関数・記録の応答の組み立てとの排他を受け取る。"""
        self._root = root.resolve()
        self._state_dir = state_dir
        self._write_lock = write_lock
        self._enter_notice = enter_notice
        self._has_background_work = has_background_work
        self._on_changed = on_changed
        self._gate = gate or BuildGate()
        self._snapshot = Snapshot(files={}, git_head=None)
        self._signature = ""
        # 前回通知した重なった ID（まだ求めていなければ None）
        self._duplicates: tuple[str, ...] | None = None
        self._external_since: float | None = None
        self._unreadable: set[str] = set()
        # 待っているインデックスのロック（更新日時のナノ秒と、見つけた時刻。無ければ None）
        self._index_lock: tuple[int, float] | None = None
        # 待つ上限を過ぎたことをログに残したか（ロックが無くなるか、別のロックになるまで）
        self._index_lock_logged = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._delay = float(os.environ.get(_EXTERNAL_COMMIT_DELAY_ENV, EXTERNAL_COMMIT_DELAY_SEC))
        self._project_index_port = (
            config_defaults.defaults().project_index_port if project_index_port is None else project_index_port
        )
        # 起動したときは止まっていた間の書き換えに合わせて 1 回照合する
        self._glossary_pending = True
        # 照合が要る書き換えを見つけるたびに進める番号（照合の途中に書き換わったら、照合を済ませても照合し直す）
        self._glossary_generation = 0
        # 照合のスレッド（project-index の待ちで変更の検知を止めないよう、検知のスレッドと分ける）
        self._glossary_thread: threading.Thread | None = None
        self._glossary_retry_at: float | None = None
        self._glossary_retry_sec = float(os.environ.get(_GLOSSARY_RETRY_ENV, GLOSSARY_RETRY_SEC))
        self._glossary_unreachable_logged = False
        self._glossary_rejected_logged: str | None = None
        # 最後にログに残した、照合を止めた例外の種類と本文（照合に成功したら None に戻す）
        self._glossary_failed_logged: tuple[str, str] | None = None

    def start(self) -> None:
        """前回の中身と今の中身を比べて止まっていた間の変更を記録し、一定の間隔で確認するスレッドを始める。"""
        previous = _load_snapshot(self._snapshot_dir())
        with self._gate.comparing(wait_build=False), workspace_lock(self._root, self._write_lock):
            # 前回の中身が無い: 今の中身で作り、比べない
            if previous is None:
                self._snapshot, _ = take_snapshot(self._root)
                self._signature = _signature_of(self._root)
                _save_snapshot(self._snapshot_dir(), self._snapshot)
                self._notice_duplicates(self._snapshot)
            else:
                # 止まっていた間の変更は、どのセッションの応答の途中か分からないため外部の変更にする
                self._snapshot = previous
                self._check(writer=Writer.EXTERNAL)
            try:
                ensure_open_decisions(self._root, state_root=self._state_dir)
            except WriteFailedError as error:
                # 書き込めない: 検知は続け、次に始めるときに作る
                logger.error("%s %s write_failed: %s", _LOG_PREFIX, self._workspace_id(), error)  # noqa: TRY400
        with _DETECTORS_GUARD:
            _DETECTORS[self._root] = self
        self._thread = threading.Thread(target=self._run, name="change-detection", daemon=True)
        self._thread.start()

    def poll(self) -> None:
        """書き換えのマーカーが変わったときだけ中身を読み込んで違いを記録し、外部の変更をまとめる時刻も確認する。"""
        self.detect(wait_build=True)
        # 外部の変更を最後に記録してから時間が過ぎた: まとめる
        if self._external_since is not None and time.monotonic() - self._external_since >= self._delay:
            with workspace_lock(self._root, self._write_lock):
                self._commit_external()
                self._external_since = None
        # 用語集を照合していない書き換えがあり、待ちが過ぎていて、照合のスレッドも動いていない
        if (
            self._glossary_pending
            and (self._glossary_retry_at is None or time.monotonic() >= self._glossary_retry_at)
            and (self._glossary_thread is None or not self._glossary_thread.is_alive())
        ):
            # Git の操作の途中: 確認のたびに git を起動しないよう、再試行の間隔を空ける
            if git_changes.find_index_lock(self._root) or git_changes.has_stopped_operation(self._root):
                self._glossary_retry_at = time.monotonic() + self._glossary_retry_sec
                return
            self._glossary_thread = threading.Thread(target=self._run_glossary, name="glossary-sync", daemon=True)
            self._glossary_thread.start()

    def detect(self, *, wait_build: bool = False) -> None:
        """書き換えのマーカーが変わったときだけ、中身を読み込んで違いを記録する。`wait_build` が真なら、画面がつながっている間は記録の応答の組み立てを先に始めさせる。"""
        if _signature_of(self._root) == self._signature:
            return
        # 組み立ての終了を待つ間は、書き換えの鍵を取らない（ツールと画面の保存を止めない）
        with self._gate.comparing(wait_build=wait_build), workspace_lock(self._root, self._write_lock):
            # 鍵を待つ間に、ほかのスレッドの検知が記録した（検知のスレッドと commit のスレッドが同時に呼ぶ）
            if _signature_of(self._root) == self._signature:
                return
            self._check(writer=None)
        # 書き換えを見つけた: 配信の保持した記録の応答を捨てさせる
        if self._on_changed is not None:
            self._on_changed()

    def _run_glossary(self) -> None:
        """照合のスレッドで 1 回照合する（失敗しても次の回で照合し直す）。"""
        try:
            self.sync_glossary()
        except Exception as error:
            self._glossary_retry_at = time.monotonic() + self._glossary_retry_sec
            failure = (type(error).__name__, str(error))
            # 同じ失敗: 照合に成功するまで 1 回だけログに残す
            if failure != self._glossary_failed_logged:
                logger.exception("%s %s glossary_failed", _LOG_PREFIX, self._workspace_id())
                self._glossary_failed_logged = failure

    def sync_glossary(self) -> None:
        """資料の本文の用語集の表と用語集を照合し、変わる用語を project-index の write_docs で 1 回にまとめて書き込む。"""
        generation = self._glossary_generation
        files = self._snapshot.files
        loaded = cast("object", yaml.safe_load(files.get("docs.yaml") or ""))
        rows = loaded.get("items") if is_dict(loaded) else None
        docs = [as_item(doc, "docs") for doc in rows if is_dict(doc)] if is_list(rows) else []
        bodies = {
            body: files[workspace_path(body)]
            for body in (doc.get("body") for doc in docs)
            if isinstance(body, str) and workspace_path(body) in files
        }
        sources = collect_glossary_tables(docs, bodies)
        # 用語集の表も表から登録した用語も無い: 照合で変わるものが無いので project-index を呼ばない
        if not sources.tables and not sources.blocked and not _has_bound_terms(files.get("terms.yaml")):
            self._finish_glossary(generation)
            return
        try:
            # 用語のバージョンは前回の中身でなく project-index から参照し、参照した後の書き込みを検知させる
            terms = list_terms(self._project_index_port, self._workspace_id(), self._root)
            operations = plan_glossary(sources, terms, lambda count: self._new_term_ids(terms, count))
            outcome = write_docs(self._project_index_port, self._workspace_id(), self._root, operations) if operations else "written"
        except ProjectIndexError as error:
            self._glossary_retry_at = time.monotonic() + self._glossary_retry_sec
            # 届かない: 届くまで 1 回だけログに残す
            if error.status is None:
                if not self._glossary_unreachable_logged:
                    logger.warning("%s %s glossary_unreachable: terms.yaml", _LOG_PREFIX, self._workspace_id())
                    self._glossary_unreachable_logged = True
            # 重なりでない理由で断られた: 同じ本文は書き込めるまで 1 回だけログに残す
            elif error.detail != self._glossary_rejected_logged:
                logger.exception("%s %s glossary_rejected: %s", _LOG_PREFIX, self._workspace_id(), error.detail)
                self._glossary_rejected_logged = error.detail
            return
        # ほかの書き込みと重なった: 次の回に照合し直す
        if outcome == "conflict":
            self._glossary_retry_at = time.monotonic() + self._glossary_retry_sec
            logger.warning("%s %s glossary_conflict: terms.yaml", _LOG_PREFIX, self._workspace_id())
            return
        self._finish_glossary(generation)
        self._glossary_unreachable_logged = False
        self._glossary_rejected_logged = None

    def _finish_glossary(self, generation: int) -> None:
        """照合を済ませる。照合の途中に照合が要る書き換えがあれば、済ませずに次の回で照合し直す。"""
        self._glossary_retry_at = None
        self._glossary_failed_logged = None
        if self._glossary_generation == generation:
            self._glossary_pending = False

    def _new_term_ids(self, terms: list[TermRecord], count: int) -> list[str]:
        """next_id と同じ採番で、用語集の ID を count 個振る。"""
        changes = load_changes(self._root)
        taken = [removed["id"] for removed in removed_items(changes)]
        return reserve_ids(self._root, "terms", [record.item for record in terms], taken, count=count)

    def accept_own_write(self, written: dict[str, str | None]) -> None:
        """常駐サーバーが書き込んだファイルの分だけ、前回の中身を書き込んだ中身で置き換える（None は削除したファイル）。"""
        files = dict(self._snapshot.files)
        for name, text in written.items():
            if text is None:
                files.pop(name, None)
            else:
                files[name] = text
        self._snapshot = dataclasses.replace(self._snapshot, files=files)
        _save_snapshot(self._snapshot_dir(), self._snapshot)

    def record_prior_writes(self) -> Mapping[str, str]:
        """まだ記録していない書き込みを記録し、比べた時点の本文（直下からのパス → 中身）を返却する（鍵は呼ぶ側が取る）。

        インデックスのロックがあれば GitLockedError、読み込みの間に書き換わったら ConcurrentWriteError、記録できなければ WriteFailedError を送出する。
        """
        raise NotImplementedError

    def ignoring_index_lock(self) -> AbstractContextManager[None]:
        """抜けるまで、先の書き込みの記録で、インデックスのロックを無いものとして扱う（鍵を取った中で使用する）。"""
        raise NotImplementedError

    def rebase(self, snapshot: Snapshot) -> None:
        """前回の中身と書き換えのマーカーを引き渡した中身で置き換え、比べずに状態のフォルダにも書き込む。"""
        self._snapshot = snapshot
        self._signature = _signature_of(self._root)
        _save_snapshot(self._snapshot_dir(), snapshot)

    def duplicate_ids(self) -> tuple[str, ...] | None:
        """最後に求めた重なった ID を返却する（まだ求めていなければ None）。"""
        return self._duplicates

    def stop(self) -> None:
        """確認するスレッドを止め、終了を待つ。"""
        self._stop.set()
        with _DETECTORS_GUARD:
            if _DETECTORS.get(self._root) is self:
                del _DETECTORS[self._root]
        if self._thread is not None:
            self._thread.join(POLL_INTERVAL_SEC * 2)
        # 照合のスレッドは project-index の待ちの途中でも待たない（デーモンのスレッドで、書き込みは 1 回の呼び出しで終わる）

    def _run(self) -> None:
        """止める合図が立つまで、一定の間隔で確認する。"""
        while not self._stop.wait(POLL_INTERVAL_SEC):
            try:
                self.poll()
            except Exception:
                # 1 回の失敗で確認するのをやめない（次の回で再読み込みする）
                logger.exception("%s %s poll_failed", _LOG_PREFIX, self._workspace_id())

    def _check(self, *, writer: Writer | None) -> None:
        """今の中身を読み込み、書き込んだ元を見分けて違いを記録する（鍵は呼ぶ側が取る）。writer を引き渡すと見分けない。"""
        self._signature = _signature_of(self._root)
        # Git の操作の途中: 読み込まずに、次の回で再び確認する
        if writer is None and self._waits_index_lock():
            self._signature = ""
            return
        current, unreadable = take_snapshot(self._root, previous=self._snapshot)
        # 読み込みの間に書き換わった: 中身と HEAD の時点が違うかもしれないため、次の回で読み込み直す
        if writer is None and _signature_of(self._root) != self._signature:
            self._signature = ""
            return
        self._log_unreadable(unreadable)
        # 用語集の照合に使用するファイルが変わった: 書いた元によらず照合する
        if touches_glossary(self._snapshot, current):
            # 番号を先に進める（照合のスレッドが番号を比べた直後に真へ戻すため、取りこぼさない）
            self._glossary_generation += 1
            self._glossary_pending = True
        # 止まっていた間の変更は、Git の操作によるものも外部の変更にする
        git_paths = (
            git_changes.files_changed_by_git(
                self._root,
                changed_paths(self._snapshot, current),
                before_head=self._snapshot.git_head,
                after_head=current.git_head,
            )
            if writer is None
            else frozenset[str]()
        )
        diff = diff_snapshots(accept_git_changes(self._snapshot, current, git_paths), current)
        found = writer or classify_writer(
            self._root,
            self._state_dir,
            has_background_work=self._has_background_work,
        )
        # Git の操作によるもののほかに違いが無い: 前回の中身を置き換えるだけ
        if diff.is_empty():
            self._replace_snapshot(current)
        else:
            try:
                record_diff(self._root, diff, "ai" if found == Writer.AI else "external")
            except WriteFailedError as error:
                # 次の回で再記録するため、前回の中身も書き換えのマーカーも置き換えない
                self._signature = ""
                logger.exception("%s %s write_failed: %s", _LOG_PREFIX, self._workspace_id(), error)
                return
            self._replace_snapshot(current)
            if found == Writer.EXTERNAL:
                self._external_since = time.monotonic()
        self._notice_duplicates(current)

    def _waits_index_lock(self) -> bool:
        """インデックスのロックが待つ上限を過ぎずに残っているかを返却する（過ぎたら 1 回だけログに残す）。"""
        lock = git_changes.find_index_lock(self._root)
        try:
            modified = None if lock is None else lock.stat().st_mtime_ns
        except FileNotFoundError:
            # 確認の間に無くなった
            modified = None
        if modified is None:
            self._index_lock = None
            return False
        # 初めて見つけたか、別のロックになった: 待ち始める
        if self._index_lock is None or self._index_lock[0] != modified:
            self._index_lock = (modified, time.monotonic())
            self._index_lock_logged = False
        if time.monotonic() - self._index_lock[1] < wait_limits.sec("workspace.git"):
            return True
        if not self._index_lock_logged:
            limit = wait_limits.describe("workspace.git")
            logger.warning("%s %s git_lock_timeout: %s %s", _LOG_PREFIX, self._workspace_id(), lock, limit)
            self._index_lock_logged = True
        return False

    def _commit_external(self) -> None:
        """まだまとめていない外部の変更を、外部の変更のまとまりにして書き込む（鍵は呼ぶ側が取る）。"""
        changes = load_changes(self._root)
        # 外部の変更が入っていない（commit や AI の変更で先にまとまった）
        if changes["pending"].get("by") != "external":
            return
        committed, _ = commit_pending(changes, EXTERNAL_SUMMARY, now_utc(), by="external")
        try:
            _replace_texts({records_root(self._root) / CHANGES_FILE: dump_yaml(committed)})
        except WriteFailedError as error:
            logger.exception("%s %s write_failed: %s", _LOG_PREFIX, self._workspace_id(), error)

    def _replace_snapshot(self, snapshot: Snapshot) -> None:
        """前回の中身を置き換え、状態のフォルダにも書き込む。"""
        self._snapshot = snapshot
        _save_snapshot(self._snapshot_dir(), snapshot)

    def _notice_duplicates(self, snapshot: Snapshot) -> None:
        """重なった ID の集まりが前に通知したものと違えば置き換え、ペインへ貼り付ける。"""
        duplicates = find_duplicate_ids(snapshot)
        if duplicates == self._duplicates:
            return
        self._duplicates = duplicates
        # 重なりがある: ペインへ貼り付ける
        if duplicates:
            paste_duplicates(self._root, duplicates, self._enter_notice)

    def _log_unreadable(self, unreadable: list[str]) -> None:
        """読み込めないファイルを、読み込めるようになるまで 1 回だけログに残す。"""
        for name in unreadable:
            if name not in self._unreadable:
                logger.warning("%s %s unreadable: %s", _LOG_PREFIX, self._workspace_id(), name)
        self._unreadable = set(unreadable)

    def _snapshot_dir(self) -> Path:
        """状態のフォルダの前回の中身のフォルダを返却する。"""
        return workspace_dir(self._state_dir, self._workspace_id()) / SNAPSHOT_DIR

    def _workspace_id(self) -> str:
        """ワークスペースの ID を返却する。"""
        return workspace_id_of(self._root)


def touches_glossary(before: Snapshot, after: Snapshot) -> bool:
    """前回と今の中身で、用語集の照合に使用するファイルの中身が違う（追加・削除を含む）かを返却する。"""
    names = {
        name
        for name in (*before.files, *after.files)
        if name in GLOSSARY_FILES or (name.startswith(f"{BODY_DIR}/") and name.endswith(".md"))
    }
    return any(before.files.get(name) != after.files.get(name) for name in names)


def _has_bound_terms(text: str | None) -> bool:
    """用語集の YAML に、資料の用語集の表から登録した用語（source_doc を持つ）があるかを返却する。"""
    loaded = cast("object", yaml.safe_load(text or ""))
    items = loaded.get("items") if is_dict(loaded) else None
    return is_list(items) and any(is_dict(item) and item.get("source_doc") for item in items)


def accept_written(root: Path, written: dict[str, str | None]) -> None:
    """そのワークスペースの変更の検知が動いていれば、常駐サーバーが書き込んだファイルを前回の中身に入れる。"""
    with _DETECTORS_GUARD:
        detector = _DETECTORS.get(root.resolve())
    if detector is not None:
        detector.accept_own_write(written)


def record_prior(workspace: Workspace) -> Workspace:
    """変更の検知が動いていれば、まだ記録していない先の書き込みを記録し、比べた時点の本文を加えたワークスペースを返却する。"""
    raise NotImplementedError


def run_write[T](
    root: Path, lock: Callable[[], AbstractContextManager[None]], write: Callable[[], T]
) -> T:
    """鍵を取って書き込みの処理を呼ぶ。Git の操作の途中なら、鍵を解除して終わるのを上限まで待ち、初めから呼び直す。"""
    raise NotImplementedError


def detector_of(root: Path) -> ChangeDetector | None:
    """そのワークスペースで動いている変更の検知を返却する（無ければ None）。"""
    with _DETECTORS_GUARD:
        return _DETECTORS.get(root.resolve())


def detect_now(root: Path) -> None:
    """そのワークスペースの変更の検知が動いていれば、間隔を待たずに 1 回実行する（鍵を取らずに呼ぶ）。"""
    detector = detector_of(root)
    if detector is None:
        return
    try:
        detector.detect()
    except Exception:
        # 読み込めないファイルがある: 呼び出し元の commit を止めず、検知のスレッドの失敗と同じくログに残す
        logger.exception("%s %s detect_failed", _LOG_PREFIX, workspace_id_of(root))


def rebase_snapshot(root: Path, state_root: Path) -> None:
    """記録の形式を移し替えた後に、前回の中身を今の中身で作り直す（移し替えの書き換えを変更として記録しない）。"""
    snapshot, _ = take_snapshot(root)
    detector = detector_of(root)
    # 変更の検知が動いている: その前回の中身と書き換えのマーカーも置き換える
    if detector is not None:
        detector.rebase(snapshot)
        return
    # 動いていない: 次に検知を始めたときに比べる前回の中身を書き込む
    _save_snapshot(workspace_dir(state_root, workspace_id_of(root)) / SNAPSHOT_DIR, snapshot)


def _signature_of(root: Path) -> str:
    """確認するファイルの名前・更新日時（ナノ秒）・大きさをつないだ、書き換えのマーカーを返却する。"""
    records = records_root(root)
    parts: list[str] = []
    for name in _watched_names(root):
        try:
            stat = (records / name).stat()
        except OSError:
            # 無いファイルは名前だけを入れる
            parts.append(f"{name}:-")
            continue
        parts.append(f"{name}:{stat.st_mtime_ns}:{stat.st_size}")
    return "|".join(parts)


def take_snapshot(
    root: Path,
    *,
    previous: Snapshot | None = None,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> tuple[Snapshot, list[str]]:
    """確認するファイルの今の中身と HEAD のコミットを読み込み、読み込めなかったファイルは前回の中身で埋める。"""
    records = records_root(root)
    files: dict[str, str] = {}
    unreadable: list[str] = []
    for name in _WATCHED_FILES:
        path = records / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        # YAML として読み込めて items が配列のときだけ今の中身にする
        if _items_of(text, path=path) is None:
            unreadable.append(name)
            if previous is not None and name in previous.files:
                files[name] = previous.files[name]
            continue
        files[name] = text
    # 本文は直下の docs/ から読み込み、直下からのパス（`docs/{ファイル名}`）の名前で入れる
    body_dir = body_root(root)
    if body_dir.is_dir():
        for pattern in _BODY_PATTERNS:
            for path in sorted(body_dir.glob(pattern)):
                files[f"{BODY_DIR}/{path.name}"] = path.read_text(encoding="utf-8")
    return (
        Snapshot(
            files=files,
            git_head=git_changes.head_commit(root, run=run),
        ),
        unreadable,
    )


def diff_snapshots(before: Snapshot, after: Snapshot) -> ItemDiff:
    """前回と今の中身の種類ごとの items を id で突き合わせ、追加・変更・削除を返却する。"""
    added: list[tuple[Kind, Item]] = []
    changed: list[tuple[Kind, Item, Item, str | None, str | None]] = []
    removed: list[tuple[Kind, Item]] = []
    for kind, spec in KINDS.items():
        before_items = _first_by_id(before.files.get(spec.file))
        after_items = _first_by_id(after.files.get(spec.file))
        for item_id, item in after_items.items():
            previous = before_items.get(item_id)
            # 今にだけある ID
            if previous is None:
                added.append((kind, item))
                continue
            before_body = _body_text(before, previous)
            after_body = _body_text(after, item)
            # キーか本文の中身が違う
            if previous != item or before_body != after_body:
                changed.append((kind, previous, item, before_body, after_body))
        removed.extend(
            (kind, item) for item_id, item in before_items.items() if item_id not in after_items
        )
    return ItemDiff(added=added, changed=changed, removed=removed)


def changed_paths(before: Snapshot, after: Snapshot) -> frozenset[str]:
    """前回と今で中身が違うファイル（追加・削除を含む）の、ワークスペースの直下からのパスを返却する。"""
    names = {name for name in (*before.files, *after.files) if before.files.get(name) != after.files.get(name)}
    return frozenset(_path_of(name) for name in names)


def accept_git_changes(before: Snapshot, after: Snapshot, git_paths: frozenset[str]) -> Snapshot:
    """Git の操作で変わったファイルのみを今の中身に置き換えた、比べる元の前回の中身を返却する。"""
    kept = {name: text for name, text in before.files.items() if _path_of(name) not in git_paths}
    accepted = {name: text for name, text in after.files.items() if _path_of(name) in git_paths}
    return dataclasses.replace(before, files={**kept, **accepted})


def _path_of(name: str) -> str:
    """前回の中身の名前（種類の YAML は記録のフォルダから、本文は直下から）を、ワークスペースの直下からのパスにする。"""
    return name if name.startswith(f"{BODY_DIR}/") else workspace_path(name)


def classify_writer(
    root: Path,
    state_dir: Path,
    *,
    has_background_work: HasBackgroundWork,
    alive: Callable[[dict[str, object]], bool] | None = None,
) -> Writer:
    """MindStella のセッションの状態から、書き換えの書き込んだ元を決める。"""
    workspace_id = workspace_id_of(root)
    session = read_session(state_dir, workspace_id)
    if session is None:
        return Writer.EXTERNAL
    # 予約のみを待っている間は、書き込む作業が動作していない
    is_working = session.responding or has_background_work(state_dir, workspace_id, session)
    check = alive or session_alive
    # MindStella のセッションの応答か、バックグラウンドタスクの途中で、ペインとプロセスがある
    if is_working and check(dataclasses.asdict(session)):
        return Writer.AI
    return Writer.EXTERNAL


def session_alive(
    session: Mapping[str, object],
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> bool:
    """`session.json` のペインが tmux で引け、プロセスの起動時刻が記録と同じかを返却する。"""
    pane = session.get("pane")
    socket = session.get("socket")
    pid = session.get("pid")
    # ペイン・ソケット・PID を持たない
    if not pane or not socket or not isinstance(pid, int):
        return False
    try:
        found = run(
            ["tmux", "-S", socket, "display-message", "-p", "-t", pane, "#{pane_pid}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=wait_limits.sec("tmux.command"),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    # ペインが無い（ほかのセッションがあると、無いペインでも終了コード 0 で空の出力を返却する）
    if found.returncode != 0 or not found.stdout.strip().isdigit():
        return False
    return process_started_at(pid) == session.get("pid_started_at")


def record_diff(
    root: Path,
    diff: ItemDiff,
    writer: Literal["ai", "external"],
    now: Callable[[], str] = now_utc,
) -> None:
    """項目の違いを、書き込んだ元つきで `history.yaml` と `changes.yaml` に記録する（鍵は呼ぶ側が取る）。"""
    rows: dict[str, ItemHistory] = dict(load_item_history(root))
    at = now()
    # 書き込んだ元が違う変更が入っていれば、先にまとめる
    changes = flush_pending(load_changes(root), writer, at)
    limit = history_limit(_read_settings(root))
    read_seq = changes.get("read_seq")
    for _kind, item in diff.added:
        changes, seq = advance_seq(changes)
        rows[item["id"]] = {
            "created": at,
            "updated": at,
            "updated_by": writer,
            "seq": seq,
            "added_seq": seq,
        }
        changes = note_pending(changes, item["id"], "added", by=writer)
        if writer == "ai" and _has_markdown_body(item):
            changes = note_body_waiting(changes, item["id"])
    for _kind, before_item, after_item, before_body, after_body in diff.changed:
        entry = make_entry(
            before_item,
            after_item,
            before_body=before_body,
            after_body=after_body,
            seq=changes["last_seq"] + 1,
            at=at,
            by=writer,
        )
        # 変わったものが無い（追加しない・pending にも追加しない）
        if entry is None:
            continue
        changes, seq = advance_seq(changes)
        row: ItemHistory = {
            **rows.get(after_item["id"], {}),
            "updated": at,
            "updated_by": writer,
            "seq": seq,
        }
        rows[after_item["id"]] = stack_history(row, entry, limit, read_seq=read_seq)
        if limit > 0:
            changes = note_pending(changes, after_item["id"], "changed", by=writer)
        # 本文の中身か形式が変わった（タイトルや状態のみの変更では点検しない）
        body_changed = before_body != after_body or not _has_markdown_body(before_item)
        if writer == "ai" and _has_markdown_body(after_item) and body_changed:
            changes = note_body_waiting(changes, after_item["id"])
    for kind, item in diff.removed:
        changes, seq = advance_seq(changes)
        removed: RemovedItem = {
            "id": item["id"],
            "kind": kind,
            "title": str(item.get("title", "")),
            "seq": seq,
            "added_seq": rows.get(item["id"], {}).get("added_seq", 0),
        }
        changes = _with_writer(note_removed(changes, removed), writer)
        changes = drop_body_waiting(changes, [item["id"]])
        rows.pop(item["id"], None)
    records = records_root(root)
    _replace_texts(
        {
            records / HISTORY_FILE: dump_yaml({"items": rows}),
            records / CHANGES_FILE: dump_yaml(changes),
        }
    )


def _has_markdown_body(item: Item) -> bool:
    """項目が Markdown の本文を持つかを返却する。"""
    return body_format(item.get("body")) == "markdown"


def find_duplicate_ids(snapshot: Snapshot) -> tuple[str, ...]:
    """全ての種類の YAML で同じ id を持つ項目が 2 件以上ある ID を、ID の順に返却する。"""
    counts: Counter[str] = Counter()
    for name in _WATCHED_FILES:
        items = _items_of(snapshot.files.get(name))
        for item in items or []:
            item_id = item.get("id") if is_dict(item) else None
            if isinstance(item_id, str):
                counts[item_id] += 1
    return tuple(sorted((item_id for item_id, count in counts.items() if count > 1), key=_id_order))


def paste_duplicates(root: Path, duplicates: tuple[str, ...], enter_notice: EnterNotice) -> None:
    """そのワークスペースの MindStella のセッションのペインへ、重なった ID の文を貼り付ける。"""
    # 重なった ID が無い
    if not duplicates:
        return
    entries = _DUPLICATE_SEPARATOR.join(f"{item_id}（{_file_of(item_id)}）" for item_id in duplicates)
    failure = enter_notice(root, DUPLICATE_MESSAGE.format(entries=entries))
    # 貼れなかったか、入力できる画面でない
    if failure is not None:
        logger.warning("%s %s paste_failed: %s", _LOG_PREFIX, workspace_id_of(root), failure)


def _load_snapshot(folder: Path) -> Snapshot | None:
    """状態のフォルダの前回の中身を読み込む（無ければ None。HEAD のコミットは持たない）。"""
    if not folder.is_dir():
        return None
    files = {
        path.relative_to(folder).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }
    return Snapshot(files=files, git_head=None)


def _save_snapshot(folder: Path, snapshot: Snapshot) -> None:
    """前回の中身を、確認するファイルと同じ名前で状態のフォルダに書き込み、無くなったファイルを削除する。"""
    (folder / BODY_DIR).mkdir(parents=True, exist_ok=True)
    for path in folder.rglob("*"):
        if path.is_file() and path.relative_to(folder).as_posix() not in snapshot.files:
            path.unlink()
    for name, text in snapshot.files.items():
        target = folder / name
        # 同じ中身なら書き込まない
        if target.is_file() and target.read_text(encoding="utf-8") == text:
            continue
        target.write_text(text, encoding="utf-8")


def _watched_names(root: Path) -> list[str]:
    """確認するファイルの記録のフォルダからの名前（種類の YAML と、直下の `docs/` の直下の本文）を返却する。"""
    names = list(_WATCHED_FILES)
    body_dir = body_root(root)
    if body_dir.is_dir():
        names.extend(
            f"{BODY_REF_PREFIX}{path.name}"
            for pattern in _BODY_PATTERNS
            for path in sorted(body_dir.glob(pattern))
        )
    return names


def _items_of(text: str | None, *, path: Path | None = None) -> list[object] | None:
    """種類の YAML の中身の items を返却する。YAML として読み込めないか items が配列でなければ None。`path` は中身を読み込んだファイル。"""
    if text is None:
        return []
    try:
        value = load_yaml_text(text, path=path)
    except yaml.YAMLError:
        return None
    items = value.get("items") if is_dict(value) else None
    return items if is_list(items) else None


def _first_by_id(text: str | None) -> dict[str, Item]:
    """種類の YAML の項目を、同じ ID は最初の 1 件だけで ID → 項目にする。"""
    found: dict[str, Item] = {}
    for item in _items_of(text) or []:
        if not is_dict(item):
            continue
        item_id = item.get("id")
        if isinstance(item_id, str):
            found.setdefault(item_id, as_item(item))
    return found


def _body_text(snapshot: Snapshot, item: Item) -> str | None:
    """項目の body が指す本文の中身を返却する（body を持たないか本文が無ければ None）。"""
    name = item.get("body")
    # 前回の中身は本文を直下からのパスの名前で持つ
    return snapshot.files.get(workspace_path(name)) if isinstance(name, str) else None


def _read_settings(root: Path) -> Settings:
    """`config.yaml` を読み込む（読み込めなければ空）。"""
    path = records_root(root) / SETTINGS_FILE
    try:
        value = load_yaml_text(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return as_settings(value)


def _with_writer(changes: Changes, writer: Literal["ai", "external"]) -> Changes:
    """まだまとめていない変更の書き込んだ元を writer にした新規の記録を返却する。"""
    pending: Pending = {**changes["pending"], "by": writer}
    return {**changes, "pending": pending}


def _replace_texts(texts: dict[Path, str]) -> None:
    """ファイルごとに一時ファイルへ書き込んでから置き換える。書き込めなければ一時ファイルを削除して WriteFailedError。"""
    temps: dict[Path, Path] = {}
    for path, text in texts.items():
        try:
            temps[path] = write_temp(path, text)
        except OSError as error:
            remove_files(list(temps.values()))
            raise write_failed(path, error) from error
    for path, temp in temps.items():
        try:
            os.replace(temp, path)
        except OSError as error:
            remove_files(list(temps.values()))
            raise write_failed(path, error) from error


def _file_of(item_id: str) -> str:
    """ID の種類の YAML のファイル名を返却する。"""
    kind = kind_of_id(item_id)
    return KINDS[kind].file if kind is not None else ""


def _id_order(item_id: str) -> tuple[str, int]:
    """ID を頭の文字と連番の順に並べる鍵を返却する。"""
    prefix, _, number = item_id.partition("-")
    with contextlib.suppress(ValueError):
        return prefix, int(number)
    return prefix, 0
