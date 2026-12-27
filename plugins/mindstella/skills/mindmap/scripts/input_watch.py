"""取り込んでいない送信があるのに動いていない MindStella のセッションを見回り、通知を入力し直す。

入力し直しても動かせなければ、理由ごとに 1 回だけ利用者へ通知する。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, assert_never

import claude_input
import claude_screen
import input_records
import notify
import project_index
import sessions
import state
from store import is_dict

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from claude_screen import PaneScreen
    from input_records import InputRecord, Send
    from notify import BlockedReason
    from server_context import ResidentContext
    from state import SessionState

logger = logging.getLogger("mindstella.input_watch")

# 見回る間隔の秒数
INPUT_WATCH_INTERVAL_SEC = 30.0

# 見回る間隔を上書きする環境変数
_INPUT_WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"

# 届いても取り込まれない通知を入力する回数（最初の入力を含む）
NOT_TAKEN_MAX_COUNT = 3

# 画面が原因で入力できない理由
_SCREEN_REASONS: tuple[BlockedReason, ...] = ("dialog", "draft")


class InputWatcher:
    """見回りの間で引き継ぐ時刻を持ち、1 回分の見回りをする。見回りのスレッドだけが使用する。"""

    def __init__(self, ctx: ResidentContext, *, clock: Callable[[], float] = time.monotonic) -> None:
        """常駐サーバーの文脈と時計を受ける。"""
        self._ctx = ctx
        self._clock = clock
        # MindStella のセッションの ID → 動いていない時間の測定を始めた時刻
        self._stalled_since: dict[str, float] = {}
        # MindStella のセッションの ID と理由 → 動かせない状態を最初に見つけた時刻
        self._blocked_since: dict[tuple[str, BlockedReason], float] = {}

    def watch_once(self) -> None:
        """ID の一覧のワークスペースを順に見回る。1 つの失敗は記録して次へ進む。"""
        workspace_ids = state.read_ids(self._ctx.state_root)
        # ワークスペースが無い: 配信元の行を参照しない
        if not workspace_ids:
            return
        folders = {
            str(row.get("id")): project_index.workspace_folder(row)
            for row in project_index.read_source_rows(self._ctx.settings_file)
            if is_dict(row)
        }
        for workspace_id in workspace_ids:
            folder = folders.get(workspace_id)
            if folder is None:
                continue
            try:
                self._watch(workspace_id, folder)
            except Exception:
                logger.exception(
                    "mindstella.input_watch.failed", extra={"workspace_id": workspace_id}
                )

    def _watch(self, workspace_id: str, folder: Path) -> None:
        """1 つのワークスペースの MindStella のセッションを判定し、動いていなければ入力か通知をする。"""
        ctx = self._ctx
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None:
            return
        if not self._is_target(workspace_id, folder, current):
            self._forget(current.session)
            return
        sends = input_records.pending_sends(folder)
        # 全て取り込まれた: 入力の状況を持たない
        if not sends:
            input_records.update_input_record(ctx.state_root, workspace_id, current, lambda _record: None)
            self._forget(current.session)
            return
        check = sessions.check_response(ctx, workspace_id, current)
        # 終わっている: 落ちたことの見回りに任せる
        if not check.alive:
            return
        ctx.input_targets.resolve_prompt_id(folder)
        if check.phase != "idle":
            self._watch_responding(workspace_id, current, check.screen)
            return
        record = self._current_record(workspace_id, current, sends)
        self._watch_idle(workspace_id, folder, current, record, check.screen)

    def _watch_idle(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        record: InputRecord,
        screen: PaneScreen | None,
    ) -> None:
        """応答していない間の見回り。入力できる状態で動いていない時間が続いていれば、通知を入力し直す。"""
        # 利用者が通知の応答を割り込みで止めた: 新規の送信が届くまで何もしない
        if input_records.is_interrupted(record):
            return
        if record.not_taken_count >= NOT_TAKEN_MAX_COUNT:
            self._report(workspace_id, current, "not_taken")
            return
        now = self._clock()
        since = self._stalled_since.setdefault(current.session, now)
        if screen is None:
            self._report(workspace_id, current, "input_failed")
            return
        if self._is_blocked(workspace_id, current, claude_input.classify_input(screen, record)):
            return
        if now - since < self._ctx.input_targets.responses.stall_timeout:
            return
        self._enter_again(workspace_id, folder, current, record)

    def _is_target(self, workspace_id: str, folder: Path, current: SessionState) -> bool:
        """起動中で、止める予定が無く、記録を参照できる MindStella のセッションかを返却する。"""
        return (
            current.status == "running"
            and not current.close_pending
            and self._ctx.migration_gate.is_ready(workspace_id)
            and folder.is_dir()
        )

    def _watch_responding(
        self, workspace_id: str, current: SessionState, screen: PaneScreen | None
    ) -> None:
        """応答の途中の見回り。入力せず、選択を待つ画面が続いていれば通知する。"""
        self._stalled_since.pop(current.session, None)
        # 画面を参照できない: 状態が続いているかを判定できない
        if screen is None:
            return
        shown = claude_screen.input_box(screen) is not None
        self._is_blocked(workspace_id, current, "empty" if shown else "dialog")

    def _current_record(
        self, workspace_id: str, current: SessionState, sends: tuple[Send, ...]
    ) -> InputRecord:
        """今の入力の状況を返却する。新規の送信が届いていれば、初期化して書き込む。"""
        record = input_records.read_input_record(self._ctx.state_root, workspace_id, current)
        if record is not None and not input_records.has_new_send(record, sends):
            return record

        def change(latest: InputRecord | None) -> InputRecord:
            """参照した後に、利用者の送信が初期化していなければ初期化する。"""
            if latest is not None and not input_records.has_new_send(latest, sends):
                return latest
            return input_records.reset_for_sends(latest, current, sends)

        updated = input_records.update_input_record(self._ctx.state_root, workspace_id, current, change)
        # change は必ず値を返却する
        return updated or input_records.reset_for_sends(record, current, sends)

    def _is_blocked(
        self, workspace_id: str, current: SessionState, box: claude_screen.BoxState
    ) -> bool:
        """画面が原因で入力できないかを返却する。続いていれば通知し、解消した理由は記録から取り除く。"""
        for reason in _SCREEN_REASONS:
            if reason != box:
                self._clear(workspace_id, current, reason)
        if box in ("dialog", "draft"):
            self._report(workspace_id, current, box)
            return True
        return False

    def _enter_again(
        self, workspace_id: str, folder: Path, current: SessionState, record: InputRecord
    ) -> None:
        """通知を入力し直し、結果に合わせて時刻と通知を更新する。"""
        # 前の通知は届いたのに、取り込まれなかった: 1 回の入力を 1 回だけ数える
        if record.last_input.delivered:
            judged = record
            record = replace(
                judged,
                not_taken_count=judged.not_taken_count + 1,
                last_input=replace(judged.last_input, delivered=False),
            )
            counted = record
            # 判定した後に別の入力が行われていれば書き換えない（retry が見送る）
            input_records.update_input_record(
                self._ctx.state_root,
                workspace_id,
                current,
                lambda latest: counted if latest == judged else latest,
            )
            if record.not_taken_count >= NOT_TAKEN_MAX_COUNT:
                self._report(workspace_id, current, "not_taken")
                return
        outcome = self._ctx.input_targets.retry(folder, record)
        logger.info(
            "mindstella.input_watch.retried", extra={"workspace_id": workspace_id, "outcome": outcome}
        )
        match outcome:
            # 届いた: 応答が始まるのを、もう一度待つ
            case "delivered":
                self._stalled_since[current.session] = self._clock()
                self._clear(workspace_id, current, "input_failed")
            # Enter は送信できたが、届いたことを確認できない
            case "unconfirmed":
                self._stalled_since[current.session] = self._clock()
                self._report(workspace_id, current, "input_failed")
            # Enter を送信できない: 待たずに、次の見回りでやり直す
            case "failed":
                self._report(workspace_id, current, "input_failed")
            # 待つ間に状況が変わった: 次の見回りで判定し直す
            case "skipped":
                self._stalled_since.pop(current.session, None)
            # 入力する直前に画面が変わったか、終わった: 次の見回りの確認に任せる
            case "draft" | "dialog" | "ended":
                pass
            case _:
                assert_never(outcome)

    def _report(self, workspace_id: str, current: SessionState, reason: BlockedReason) -> None:
        """動かせない状態が続いていて、まだ通知していなければ、記録してから利用者へ通知する。"""
        now = self._clock()
        since = self._blocked_since.setdefault((current.session, reason), now)
        # 回数で判定する not_taken は待たない
        if reason != "not_taken" and now - since < self._ctx.input_targets.responses.stall_timeout:
            return
        root = self._ctx.state_root
        record = input_records.read_input_record(root, workspace_id, current)
        if record is not None and reason in record.notified:
            return

        def change(latest: InputRecord | None) -> InputRecord:
            """通知した理由を加える。応答の途中は入力の状況がまだ無いことがあるため、無ければ作る。"""
            base = latest or input_records.reset_for_sends(None, current, ())
            return replace(base, notified=base.notified | {reason})

        input_records.update_input_record(root, workspace_id, current, change)
        logger.warning(
            "mindstella.input_watch.blocked", extra={"workspace_id": workspace_id, "reason": reason}
        )
        notify.notify_blocked(
            workspace_id, reason, lambda: sessions.describe_workspace(self._ctx, workspace_id)
        )

    def _clear(self, workspace_id: str, current: SessionState, reason: BlockedReason) -> None:
        """動かせない状態が解消したことを記録し、再び続いたら通知できるようにする。"""
        self._blocked_since.pop((current.session, reason), None)
        root = self._ctx.state_root
        record = input_records.read_input_record(root, workspace_id, current)
        # 通知していない: 書き込むものが無い
        if record is None or reason not in record.notified:
            return
        input_records.update_input_record(
            root,
            workspace_id,
            current,
            lambda latest: (
                None if latest is None else replace(latest, notified=latest.notified - {reason})
            ),
        )

    def _forget(self, session_id: str) -> None:
        """MindStella のセッションの時刻の記録を削除する。"""
        self._stalled_since.pop(session_id, None)
        for key in [key for key in self._blocked_since if key[0] == session_id]:
            del self._blocked_since[key]


def start_input_watch(ctx: ResidentContext, stop: threading.Event) -> threading.Thread:
    """間隔ごとに見回る daemon のスレッドを始める。`stop` が立つまで繰り返す。"""
    interval = float(os.environ.get(_INPUT_WATCH_INTERVAL_ENV) or INPUT_WATCH_INTERVAL_SEC)
    watcher = InputWatcher(ctx)

    def loop() -> None:
        """stop が立つまで見回る。"""
        while not stop.wait(interval):
            try:
                watcher.watch_once()
            except Exception:
                # 配信元の行か ID の一覧を参照できない: 次の間隔でもう一度見回る
                logger.exception("mindstella.input_watch.failed")

    thread = threading.Thread(target=loop, name="mindstella-input-watch", daemon=True)
    thread.start()
    return thread
