"""取り込んでいない送信があるのに動いていない MindStella のセッションを見回り、届いていない通知を入力し直す。

届いた通知は入力し直さず、応答の記録から止まった理由を特定する。動かせなければ、理由ごとに 1 回だけ利用者へ通知する。
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import replace
from typing import TYPE_CHECKING, Protocol, assert_never

import claude_input
import claude_screen
import config_defaults
import input_records
import notify
import project_index
import response_records
import sessions
import state
from store import is_dict

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from claude_screen import PaneScreen
    from input_records import InputRecord, NotificationReason, Send
    from notify import BlockedReason
    from response_records import LastEnd, ResponseRecord
    from server_context import ResidentContext
    from state import SessionState

logger = logging.getLogger("mindstella.input_watch")

# 見回る間隔を上書きする環境変数
_INPUT_WATCH_INTERVAL_ENV = "MINDSTELLA_INPUT_WATCH_INTERVAL"

# 画面が原因で入力できない理由
_SCREEN_REASONS: tuple[BlockedReason, ...] = ("dialog", "draft")


class DialogHandler(Protocol):
    """見回りが、許可の確認画面への対応に求める契約（dialog_rescue の DialogRescuer が満たす）。"""

    def handle(
        self, workspace_id: str, folder: Path, current: SessionState, screen: PaneScreen | None
    ) -> bool:
        """画面と残っている記録から対応を始め、許可の確認画面が開いているかを返却する。待たずに戻る。"""
        ...

    def close(self, workspace_id: str) -> None:
        """画面を参照せずに、対象でないワークスペースに残っている記録を処理する。"""
        ...


class InputWatcher:
    """見回りの間で引き継ぐ時刻を持ち、1 回分の見回りをする。見回りのスレッドだけが使用する。"""

    def __init__(
        self,
        ctx: ResidentContext,
        *,
        dialogs: DialogHandler,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """常駐サーバーの文脈・確認画面への対応・時計を受ける。"""
        self._ctx = ctx
        self._dialogs = dialogs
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
        if current is None or not self._is_target(workspace_id, folder, current):
            if current is not None:
                self._forget(current.session)
            # 移し替えの途中の画面は、開いている場合がある: 移し替えの後の見回りで扱う
            if ctx.migration_gate.is_ready(workspace_id):
                self._dialogs.close(workspace_id)
            return
        check = sessions.check_response(ctx, workspace_id, current)
        if not check.alive:
            self._dialogs.close(workspace_id)
        # 許可の確認画面が開いている: 回答されるまで、入力もほかの通知もしない
        elif self._dialogs.handle(workspace_id, folder, current, check.screen):
            self._clear_screens(workspace_id, current, "empty")
            self._stalled_since.pop(current.session, None)
            return
        sends = input_records.pending_sends(folder)
        # 全て取り込まれた: 入力の状況を持たない
        if not sends:
            input_records.update_input_record(ctx.state_root, workspace_id, current, lambda _record: None)
            self._forget(current.session)
            return
        # 終わっている: 落ちたことの見回りに任せる
        if not check.alive:
            return
        ctx.input_targets.resolve_prompt_id(folder)
        entered = input_records.read_input_record(ctx.state_root, workspace_id, current)
        # 通知が届き、画面も参照できる: 応答の段階と終わり方によらず、入力できない状態は解消している
        if entered is not None and entered.last_input.delivered and check.screen is not None:
            self._clear(workspace_id, current, "input_failed")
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
        delivered = record.last_input.delivered
        # 出来事の受信は、時刻・応答の記録の順に書き込まれる。逆の順に参照し、書き換えた後の記録を古い時刻で判定しない
        response = (
            response_records.read_response_record(self._ctx.state_root, workspace_id, current)
            if delivered
            else None
        )
        is_stalled = self._is_stalled(current)
        end = None if response is None else response.last_end
        if end is not None and end.type == "stop_failure":
            if is_stalled:
                self._report(workspace_id, current, "response_failed", error=end.error)
            return
        if screen is None:
            self._report(workspace_id, current, "input_failed")
            return
        box = claude_input.classify_input(screen, record)
        self._clear_screens(workspace_id, current, box)
        if box == "dialog":
            self._report(workspace_id, current, "dialog")
        # 届いた通知: 入力しないため、書きかけの文があっても通知しない
        elif delivered:
            if is_stalled:
                self._report_ended(workspace_id, current, response, end)
        elif box == "draft":
            self._report(workspace_id, current, "draft")
        elif is_stalled:
            self._enter_again(workspace_id, folder, current, record)

    def _is_stalled(self, current: SessionState) -> bool:
        """動いていない時間が、判定するまでの時間に達したかを返却する。見回りの間に始まって終わった応答からも測定し直す。"""
        responses = self._ctx.input_targets.responses
        now = self._clock()
        since = self._stalled_since.setdefault(current.session, now)
        event_at = responses.last_event_at(current.session)
        started = since if event_at is None else max(since, event_at)
        return now - started >= responses.stall_timeout

    def _report_ended(
        self, workspace_id: str, current: SessionState, response: ResponseRecord | None, end: LastEnd | None
    ) -> None:
        """届いた通知の応答が終わった理由を、応答の記録から特定して通知する。待っている作業があるか、利用者が止めていれば何もしない。"""
        if end is None:
            self._report(workspace_id, current, "unidentified")
        elif end.type == "stop" and not response_records.is_waiting(response):
            self._report(workspace_id, current, "reply_missing")

    def _is_target(self, workspace_id: str, folder: Path, current: SessionState) -> bool:
        """起動中で、止める予定が無く、記録を参照できる MindStella のセッションかを返却する。"""
        return (
            current.status == "running"
            and not current.close_pending
            and self._ctx.migration_gate.is_ready(workspace_id)
            and folder.is_dir()
        )

    def _watch_first_message(
        self,
        workspace_id: str,
        folder: Path,
        current: SessionState,
        sends: tuple[Send, ...],
        screen: PaneScreen | None,
    ) -> bool:
        """応答していない間に、起動メッセージの状況に合わせて確定か記録をし、件数の通知の見回りへ進まないかを返却する。"""
        raise NotImplementedError

    def _confirm_first_message(
        self, workspace_id: str, folder: Path, current: SessionState, *, has_sends: bool
    ) -> None:
        """残っている起動メッセージを確定し、結果に合わせて時刻と通知を更新する。"""
        raise NotImplementedError

    def _report_first_message(
        self, workspace_id: str, current: SessionState, *, has_sends: bool
    ) -> None:
        """端末へ入力できない状態が続いていて、どちらの記録にも通知が無ければ、記録してから利用者へ通知する。"""
        raise NotImplementedError

    def _watch_responding(
        self, workspace_id: str, current: SessionState, screen: PaneScreen | None
    ) -> None:
        """応答の途中の見回り。入力せず、選択を待つ画面が続いていれば通知する。"""
        self._stalled_since.pop(current.session, None)
        # 画面を参照できない: 状態が続いているかを判定できない
        if screen is None:
            return
        box: claude_screen.BoxState = "dialog" if claude_screen.input_box(screen) is None else "empty"
        self._clear_screens(workspace_id, current, box)
        if box == "dialog":
            self._report(workspace_id, current, "dialog")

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

    def _clear_screens(
        self, workspace_id: str, current: SessionState, box: claude_screen.BoxState
    ) -> None:
        """画面が原因で入力できない理由のうち、今の画面に該当しないものを、解消したことにする。"""
        for reason in _SCREEN_REASONS:
            if reason != box:
                self._clear(workspace_id, current, reason)

    def _enter_again(
        self, workspace_id: str, folder: Path, current: SessionState, record: InputRecord
    ) -> None:
        """通知を入力し直し、結果に合わせて時刻と通知を更新する。"""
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

    def _report(
        self,
        workspace_id: str,
        current: SessionState,
        reason: NotificationReason,
        *,
        error: str | None = None,
    ) -> None:
        """動かせない状態が続いていて、まだ通知していなければ、記録してから利用者へ通知する。

        応答の記録から特定した理由は、呼ぶ側が動いていない時間を判定しているため待たない。
        """
        if reason in ("dialog", "draft", "input_failed"):
            now = self._clock()
            since = self._blocked_since.setdefault((current.session, reason), now)
            if now - since < self._ctx.input_targets.responses.stall_timeout:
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
        # 止まった理由を特定できない: 誤った通知を避けるため、画面の表示と記録だけにする
        if reason == "unidentified":
            return
        notify.notify_blocked(
            workspace_id,
            reason,
            lambda: sessions.describe_workspace(self._ctx, workspace_id),
            error=error,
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


def start_input_watch(
    ctx: ResidentContext, stop: threading.Event, *, dialogs: DialogHandler
) -> threading.Thread:
    """間隔ごとに見回る daemon のスレッドを始める。`stop` が立つまで繰り返す。"""
    interval = float(
        os.environ.get(_INPUT_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[_INPUT_WATCH_INTERVAL_ENV]
    )
    watcher = InputWatcher(ctx, dialogs=dialogs)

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
