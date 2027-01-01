"""ツールの呼び出しが運んだセッションの値をワークスペースごとの宛先として持ち、まとめて送信した後にそのペインへ件数の 1 行（ターンプロンプトがあれば、その本文を続けた文字列）を貼る。

貼る前に宛先の Claude Code が生きているかを確認し、貼った後に Claude Code の会話の記録に入ったかを確認する。
tmux と ps を子プロセスで呼び、会話の記録（jsonl）を読み込む。
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from mindstella.features.claude_input import (
    claude_screen,
    first_message_records,
    input_records,
    response_failure_records,
)
from mindstella.features.claude_input.response_state import ResponseTracker
from mindstella.shared import state, wait_limits
from mindstella.shared.errors import MindmapError
from mindstella.shared.inject_session import PROC_DIR, process_started_at
from mindstella.shared.prompt_files import TURN_PROMPTS_FILE, join_prompts, load_prompts
from mindstella.shared.store import is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping

    from mindstella.features.claude_input.claude_screen import BoxState, PaneScreen
    from mindstella.features.claude_input.input_records import InputRecord, Send
    from mindstella.features.claude_input.response_state import InputOutcome
    from mindstella.shared.state import SessionState

logger = logging.getLogger("claude_input")

# `{count}` に件数を入れて貼る 1 行。`[mindstella]` は `session` が利用者の発言と見分けるマーカー
INPUT_TEMPLATE = "[mindstella] ユーザーからのコメントが {count} 件届きました。再読み込みしてください。"

# コメントと案の選択を一緒に送信したときと、案の選択だけを送信したときに貼る 1 行
MIXED_INPUT_TEMPLATE = (
    "[mindstella] ユーザーからのコメントが {count} 件と案の選択が {choices} 件届きました。"
    "再読み込みしてください。"
)
# 入力の件数の 1 行の後ろに空行を挟んで続ける、ターンプロンプトの見出しの行
TURN_PROMPT_HEADING = "## ターンプロンプト"

CHOICE_INPUT_TEMPLATE = (
    "[mindstella] ユーザーからの案の選択が {choices} 件届きました。再読み込みしてください。"
)

# 3 種類の件数の行に共通する先頭の文字列（件数と送信の種類によらずに通知を見分ける）
_NOTICE_PREFIX = "[mindstella] ユーザーからの"


def _notice_pattern() -> re.Pattern[str]:
    """空白を除いた件数の行（3 種類の文面のどれか）の全体に一致する正規表現を作る。"""
    templates = (INPUT_TEMPLATE, MIXED_INPUT_TEMPLATE, CHOICE_INPUT_TEMPLATE)
    # 件数を入れる場所を、数字の並びに置き換える
    lines = (
        re.sub(r"\\\{\w+\\\}", r"\\d+", re.escape(re.sub(r"\s", "", template)))
        for template in templates
    )
    return re.compile("|".join(lines))


# 空白を除いた件数の行（件数は問わない）に全体が一致する正規表現
NOTICE_LINE = _notice_pattern()

# 打ち切りで返却する理由（呼び出し側がプロセスの終了と区別する）
TIMEOUT_REASON = "時間切れ"

# `Enter` の後、追記された行を再読み込みする間隔（秒）
DELIVERY_POLL_SEC = 0.05

# 貼り付けに使用する tmux のバッファの名前の頭（利用者のバッファを書き換えない）
_BUFFER_PREFIX = "mindstella-"

# Claude Code のプロセスからペインのプロセスまで `ps -o ppid=` でたどる段階の上限
PARENT_DEPTH_MAX = 32

# これ以下の PID に着いたら、親をたどるのをやめる（init）
_INIT_PID = 1

# `session.claude_config_dir` が無いか空のときの Claude Code の設定のフォルダ
DEFAULT_CONFIG_DIR = Path.home() / ".claude"

# 状態のフォルダに記録はあるが、ペインへ貼らない MindStella のセッションの宛先（クローズ待ち・止まっている）
BLOCKED = "blocked"

# ペインへ貼る MindStella のセッションの状態
_DELIVERABLE_STATUS = "running"

# Claude Code が会話の記録のフォルダ名をそのまま使用する上限の文字数（超えると先頭この文字数に `-{パスのハッシュ}` を追加する）
TRANSCRIPT_NAME_MAX = 200

# UTF-16 で 1 単位に収まる最大のコードポイント（これを超える文字は 2 単位になる）
_UTF16_SINGLE_UNIT_MAX = 0xFFFF


@dataclass(frozen=True, slots=True, kw_only=True)
class Session:
    """ツールの引数 `session` を読み込んだ、ツールを呼んだセッションの値。"""

    # セッションの作業フォルダ（絶対パス）
    cwd: Path
    # セッションの `CLAUDE_CONFIG_DIR`
    claude_config_dir: Path
    # セッションの `TMUX`（tmux の外なら None）
    tmux: str | None = None
    # セッションの `TMUX_PANE`（tmux の外なら None）
    tmux_pane: str | None = None
    # Claude Code のプロセスの PID
    claude_pid: int | None = None
    # そのプロセスの起動時刻（`inject_session.process_started_at` の値）
    claude_started_at: str | None = None
    # Claude Code のセッションの ID（フックの入力の `session_id`）
    claude_session_id: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InputTarget:
    """ペインへ入力するのに要る値がそろったセッションの宛先と会話の記録の場所。"""

    # tmux のサーバーのソケット（`session.tmux` の最初の `,` より前）
    socket: str
    # Claude Code が動くペイン
    pane: str
    # 会話の記録を引く設定のフォルダ
    config_dir: Path
    # セッションの作業フォルダ（会話の記録のフォルダ名と、行の `cwd` に使用する）
    cwd: Path
    # Claude Code のプロセスの PID（終わったか・再利用されたかの確認に使用する）
    claude_pid: int
    # そのプロセスの起動時刻
    claude_started_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class InputPlan:
    """ペインの入力の鍵を取った後に決める、今回の入力の内容。"""

    # 入力する文字列
    text: str
    # 書き換える前の入力の状況（残っている通知を見分ける。記録しない入力では None）
    record: InputRecord | None
    # 残っている起動メッセージの確定のみをし、残っていなければ入力しないか
    confirms_first_message_only: bool = False
    # 残っている再開の文の確定のみをし、残っていなければ入力しないか
    confirms_resume_message_only: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class _PlannedInput:
    """入力の状況に記録する、入力の時点の値。"""

    current: SessionState
    sends: tuple[Send, ...]
    # 入力する文字列の改行の数
    newlines: int


class InputTargets:
    """ワークスペースの絶対パスごとに、最後にツールを呼んだセッションの宛先を 1 つ持つ台帳。"""

    def __init__(
        self,
        *,
        state_root: Path | None = None,
        workspace_id: Callable[[Path], str] | None = None,
        restarter: Callable[[Path], bool] | None = None,
        waiter: Callable[[Path], bool] | None = None,
    ) -> None:
        """空の台帳と、台帳の鍵・ペインごとの入力の鍵・貼り付けの鍵を作る。

        `state_root` と `workspace_id`（フォルダからワークスペースの ID を引く関数）を引き渡すと、
        状態のフォルダの MindStella のセッションを、最後にツールを呼んだセッションより先に宛先にする。
        """
        self._state_root = state_root
        self._workspace_id = workspace_id
        # MindStella のセッションを契機 comment で再起動し、準備ができたかを返却する関数
        self._restarter = restarter
        # 再起動の途中の MindStella のセッションが running になるまで待ち、running になったかを返却する関数
        self._waiter = waiter
        # ワークスペース → 宛先（最後のセッションが tmux の外なら None）
        self._targets: dict[Path, InputTarget | None] = {}
        self._guard = threading.Lock()
        # (ソケット, ペイン) → ペインごとの入力の鍵（同じペインへ同時に送信された 2 回の入力と確認を重ねない）
        self._pane_locks: dict[tuple[str, str], threading.Lock] = {}
        # (ソケット, ペイン) → MCP の再接続の鍵（同じペインへの再接続を同時に 1 件だけにする）
        self._reconnect_locks: dict[tuple[str, str], threading.Lock] = {}
        # 応答の途中の判定（停止・再起動・見回り・出来事の受け取りが同じものを参照する）
        self.responses: ResponseTracker = ResponseTracker()
        # MindStella のセッションの ID → 最後に確定した通知の時点の送信と、入力の前の会話の記録の大きさ
        self._positions: dict[str, tuple[tuple[Send, ...], dict[Path, int]]] = {}

    def pane_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの入力を重ねないための鍵を返却する。"""
        with self._guard:
            return self._pane_locks.setdefault((socket, pane), threading.Lock())

    def reconnect_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの MCP の再接続を同時に 1 件にするための鍵を返却する。"""
        with self._guard:
            return self._reconnect_locks.setdefault((socket, pane), threading.Lock())

    def remember(self, root: Path, session: Session) -> None:
        """そのワークスペースの宛先を、引き渡したセッションの宛先にする（tmux の外なら宛先を削除する）。"""
        target = input_target(session)
        with self._guard:
            self._targets[root.resolve()] = target

    def target_of(self, root: Path) -> InputTarget | str | None:
        """そのワークスペースの宛先を返却する。MindStella のセッションが貼れない状態なら `BLOCKED`。"""
        resolved = root.resolve()
        # 状態のフォルダに MindStella のセッションの記録があれば、そちらで決める
        if self._state_root is not None and self._workspace_id is not None:
            found = mindstella_session_target(
                self._state_root, self._workspace_id(resolved), cwd=resolved
            )
            if found is not None:
                return found
        with self._guard:
            return self._targets.get(resolved)

    def enter(self, root: Path, count: int, *, choices: int = 0) -> bool:
        """そのワークスペースの宛先へ、届いた件数の 1 行と、あればターンプロンプトを入力し、会話の記録に入ったかを返却する。"""
        target = self.target_of(root)
        # MindStella のセッションがクローズ待ちか止まっている: 貼らない
        if target == BLOCKED:
            logger.info(
                "MindStella のセッションがクローズ待ちか止まっているため、Claude Code へ入力しません"
            )
            return False
        # 宛先が無い
        if not isinstance(target, InputTarget):
            return self._enter(None, lambda: None) == "delivered"
        # MindStella のセッション: 入力の状況を記録する
        if self._managed(root) is not None:
            return self._enter_recorded(root, target, count=count, choices=choices) == "delivered"
        text = input_text(count, choices=choices, turn_prompt=_turn_prompt(root))
        return self._enter(target, lambda: InputPlan(text=text, record=None)) == "delivered"

    def retry(self, root: Path, expected: InputRecord) -> InputOutcome:
        """今の取り込んでいない送信の件数の通知を入力する。待つ間に、`expected` から状況が変わっていれば入力しない。"""
        target = self.target_of(root)
        if not isinstance(target, InputTarget) or self._managed(root) is None:
            return "ended"
        return self._enter_recorded(root, target, retry_from=expected)

    def confirm_first_message(self, root: Path) -> InputOutcome:
        """入力欄に残っている起動メッセージを、貼らずに確定する。鍵を待つ間に、届いたか、入力欄から無くなっていれば入力しない。"""
        target = self.target_of(root)
        managed = self._managed(root)
        if not isinstance(target, InputTarget) or managed is None:
            return "ended"
        state_root, workspace_id, first = managed
        session_id = first.session

        def plan() -> InputPlan | None:
            """確定してよい状況のままなら、起動メッセージの確定のみをする内容を返却する。"""
            # 止める予定か、別の MindStella のセッションに変わった
            if not self._is_deliverable(state_root, workspace_id, session_id):
                return None
            record = first_message_records.read_first_message_record(state_root, workspace_id, first)
            # 届いたか、利用者が止めた
            if record is None or record.status != "pending":
                return None
            # 応答が始まったか、応答の始まりを待っている
            if self._is_responding(state_root, workspace_id, session_id):
                return None
            return InputPlan(text="", record=None, confirms_first_message_only=True)

        return self._enter(
            target,
            plan,
            is_first_message_delivered=lambda: _is_first_message_delivered(
                state_root, workspace_id, first
            ),
            on_entering=lambda _sizes: self.responses.input_confirmed(session_id, "other"),
            on_enter_failed=lambda: self.responses.input_cancelled(session_id),
        )

    def enter_text(self, root: Path, text: str) -> InputOutcome:
        """通知でない文を、空の入力欄にだけ入力する。入力の状況には記録しない。"""
        target = self.target_of(root)
        if not isinstance(target, InputTarget):
            return "ended"

        def plan() -> InputPlan:
            """引き渡された文をそのまま入力する。"""
            return InputPlan(text=text, record=None)

        managed = self._managed(root)
        # MindStella のセッションでない: 応答の途中の判定に使用しない
        if managed is None:
            return self._enter(target, plan, accepts_notice=False)
        session_id = managed[2].session
        return self._enter(
            target,
            plan,
            accepts_notice=False,
            on_entering=lambda _sizes: self.responses.input_confirmed(session_id, "other"),
            on_enter_failed=lambda: self.responses.input_cancelled(session_id),
        )

    def enter_resume_message(
        self,
        root: Path,
        text: str,
        *,
        can_enter: Callable[[], bool],
        is_delivered: Callable[[], bool],
        confirms_only: bool = False,
    ) -> InputOutcome:
        """空の入力欄に再開の文を入力するか、残っている再開の文を貼らずに確定する。

        `can_enter` は、鍵を取った後に入力してよいかを、`is_delivered` は、応答の始まりを受信したかを確認する関数。
        `confirms_only` が真なら、残っている再開の文の確定のみをする。
        """
        target = self.target_of(root)
        managed = self._managed(root)
        if not isinstance(target, InputTarget) or managed is None:
            return "ended"
        state_root, workspace_id, first = managed
        session_id = first.session

        def plan() -> InputPlan | None:
            """再開してよい状況のままなら、再開の文を返却する。"""
            # 止める予定か別の MindStella のセッションに変わったか、応答が始まったか、ほかの状況が変わった
            if (
                not self._is_deliverable(state_root, workspace_id, session_id)
                or self._is_responding(state_root, workspace_id, session_id)
                or not can_enter()
            ):
                return None
            return InputPlan(text=text, record=None, confirms_resume_message_only=confirms_only)

        return self._enter(
            target,
            plan,
            accepts_notice=False,
            is_resume_message_delivered=is_delivered,
            on_entering=lambda _sizes: self.responses.input_confirmed(session_id, "other"),
            on_enter_failed=lambda: self.responses.input_cancelled(session_id),
        )

    def resolve_prompt_id(self, root: Path) -> None:
        """通知を処理した応答の ID を会話の記録から求めて、入力の状況に書き込む。求めてあれば何もしない。"""
        managed = self._managed(root)
        if managed is None:
            return
        state_root, workspace_id, current = managed
        record = input_records.read_input_record(state_root, workspace_id, current)
        with self._guard:
            position = self._positions.get(current.session)
        # 入力していないか、求めてあるか、入力の前の位置が分からない（常駐サーバーが起動し直した）
        if record is None or record.last_input.prompt_id is not None or position is None:
            return
        sends, sizes = position
        # 前の通知の位置: 前の応答の ID を、確定していない新規の送信に使用しない
        if sends != record.last_input.sends:
            return
        target = self.target_of(root)
        if not isinstance(target, InputTarget):
            return
        prompt_id = find_notice_prompt_id(read_appended(transcript_dirs(target), sizes))
        # 応答がまだ始まっていない
        if prompt_id is None:
            return

        def change(latest: InputRecord | None) -> InputRecord | None:
            """求めた ID を入れる。参照している間に最後の入力が変わっていれば変えない。"""
            if latest is None or latest.last_input != record.last_input:
                return latest
            return replace(latest, last_input=replace(latest.last_input, prompt_id=prompt_id))

        input_records.update_input_record(state_root, workspace_id, current, change)

    def _managed(self, root: Path) -> tuple[Path, str, SessionState] | None:
        """状態のフォルダ・ワークスペースの ID・MindStella のセッションを返却する。MindStella のセッションが無ければ None。"""
        if self._state_root is None or self._workspace_id is None:
            return None
        workspace_id = self._workspace_id(root.resolve())
        current = state.read_session(self._state_root, workspace_id)
        return None if current is None else (self._state_root, workspace_id, current)

    def _enter(
        self,
        target: InputTarget | None,
        plan: Callable[[], InputPlan | None],
        *,
        accepts_notice: bool = True,
        is_first_message_delivered: Callable[[], bool] | None = None,
        is_resume_message_delivered: Callable[[], bool] | None = None,
        on_judged: Callable[[BoxState, PaneScreen], None] | None = None,
        on_entering: Callable[[dict[Path, int]], None] | None = None,
        on_enter_failed: Callable[[], None] | None = None,
    ) -> InputOutcome:
        """宛先のペインの鍵を指定して、入力する。"""
        return enter_to_claude(
            target,
            plan,
            pane_lock=None if target is None else self.pane_lock(target.socket, target.pane),
            accepts_notice=accepts_notice,
            is_first_message_delivered=is_first_message_delivered,
            is_resume_message_delivered=is_resume_message_delivered,
            on_judged=on_judged,
            on_entering=on_entering,
            on_enter_failed=on_enter_failed,
        )

    def _enter_recorded(
        self,
        root: Path,
        target: InputTarget,
        *,
        count: int = 0,
        choices: int = 0,
        retry_from: InputRecord | None = None,
    ) -> InputOutcome:
        """MindStella のセッションへ通知を入力し、入力の状況を記録する。`retry_from` は、見回りが判定に使用した状況。"""
        managed = self._managed(root)
        if managed is None:
            return "ended"
        state_root, workspace_id, first = managed
        session_id = first.session
        turn_prompt = _turn_prompt(root)
        # 鍵の中で決めた、記録する値（入力しないか、記録を参照できなければ空のまま）
        planned: list[_PlannedInput] = []
        # 分類した画面の状態（入力の前に終えれば空のまま）
        judged: list[BoxState] = []

        def plan() -> InputPlan | None:
            """入力の時点の記録から、入力する文字列を決める。見回りで状況が変わっていれば None。"""
            current = state.read_session(state_root, workspace_id)
            if current is None or current.session != session_id:
                return None
            # 見回り: 件数を数え直す
            if retry_from is not None:
                sends = input_records.pending_sends(root)
                record = input_records.read_input_record(state_root, workspace_id, current)
                if self._is_changed(
                    current,
                    sends,
                    record,
                    retry_from,
                    recorded=lambda: state.is_responding(state_root, workspace_id, session_id),
                ):
                    return None
                text = _notice_text(sends, turn_prompt)
                planned.append(_PlannedInput(current=current, sends=sends, newlines=text.count("\n")))
                return InputPlan(text=text, record=record)
            text = input_text(count, choices=choices, turn_prompt=turn_prompt)
            try:
                sends = input_records.pending_sends(root)
                self.resolve_prompt_id(root)
                record = input_records.read_input_record(state_root, workspace_id, current)
            except (MindmapError, OSError, ValueError, TypeError, KeyError):
                # 記録を参照できない: 利用者の送信を止めないため、記録せずに入力を続ける
                logger.exception("mindstella.input_record.read_failed", extra={"workspace_id": workspace_id})
                return InputPlan(text=text, record=None)
            planned.append(_PlannedInput(current=current, sends=sends, newlines=text.count("\n")))
            return InputPlan(text=text, record=record)

        def write(change: Callable[[InputRecord | None, _PlannedInput], InputRecord | None]) -> None:
            """入力の状況を書き換える。失敗は記録して、入力を続ける。"""
            for item in planned:
                try:
                    input_records.update_input_record(
                        state_root, workspace_id, item.current, lambda record, item=item: change(record, item)
                    )
                except (OSError, ValueError, TypeError, KeyError):
                    logger.exception(
                        "mindstella.input_record.write_failed", extra={"workspace_id": workspace_id}
                    )

        def on_judged(box: BoxState, screen: PaneScreen) -> None:
            """画面の状態に合わせて、今回の入力を記録する。前の通知の位置は、書き換える前に削除する。"""
            with self._guard:
                self._positions.pop(session_id, None)
            judged.append(box)
            # 利用者の送信: 割り込みで止めた起動メッセージを、再開してよい状況にする
            if retry_from is None:
                self._accept_first_message(state_root, workspace_id, first, box, screen)
            write(lambda record, item: _judged_record(record, item, box, is_retry=retry_from is not None))

        def on_entering(sizes: dict[Path, int]) -> None:
            """`Enter` を送信する直前に、会話の記録の位置と、応答の始まりを待つことを記録する。"""
            # 起動メッセージの確定: 応答の始まりで、送信が届いた扱いにしない
            if judged == ["first_message"]:
                self.responses.input_confirmed(session_id, "other")
                return
            with self._guard:
                for item in planned:
                    self._positions[session_id] = (item.sends, sizes)
            self.responses.input_confirmed(session_id, "notice")

        outcome = self._enter(
            target,
            plan,
            # 見回りのやり直し: 起動メッセージは、見回りが状況を確認してから確定する
            is_first_message_delivered=(
                None
                if retry_from is not None
                else lambda: _is_first_message_delivered(state_root, workspace_id, first)
            ),
            on_judged=on_judged,
            on_entering=on_entering,
            on_enter_failed=lambda: self.responses.input_cancelled(session_id),
        )
        # 起動メッセージの確定では、送信の通知は届いていない
        if outcome == "delivered" and judged != ["first_message"]:
            write(lambda record, item: _mark_delivered(record, item.sends))
        return outcome

    def _accept_first_message(
        self,
        state_root: Path,
        workspace_id: str,
        current: SessionState,
        box: BoxState,
        screen: PaneScreen,
    ) -> None:
        """利用者の送信が届いたことを、起動メッセージの状況に適用する。失敗は記録して、入力を続ける。"""
        # 入力欄が無い: 起動メッセージが残っているかを判定できない
        remains = None if box == "dialog" else box == "first_message"
        is_responding = self._is_responding(state_root, workspace_id, current.session)
        # 入力欄に戻っていて応答中の表示が無い: 割り込みの通知が届かず、応答の途中の記録だけが残っている
        if remains and claude_screen.is_responding(screen) is False:
            is_responding = False
        try:
            first_message_records.update_first_message_record(
                state_root,
                workspace_id,
                current,
                lambda record: first_message_records.next_for_new_send(
                    record, current.session, remains=remains, is_responding=is_responding
                ),
            )
        except (OSError, ValueError, TypeError, KeyError):
            logger.exception(
                "mindstella.first_message.write_failed", extra={"workspace_id": workspace_id}
            )

    @staticmethod
    def _is_deliverable(state_root: Path, workspace_id: str, session_id: str) -> bool:
        """同じ MindStella のセッションが起動中で、止める予定が無いかを返却する。"""
        current = state.read_session(state_root, workspace_id)
        return (
            current is not None
            and current.session == session_id
            and current.status == _DELIVERABLE_STATUS
            and not current.close_pending
        )

    def _is_responding(self, state_root: Path, workspace_id: str, session_id: str) -> bool:
        """記録と、応答の始まりの待ちから、応答の途中かを返却する（画面は、別に確認する）。"""
        phase = self.responses.observe(
            session_id,
            recorded=lambda: state.is_responding(state_root, workspace_id, session_id),
            showing=None,
        )
        return phase != "idle"

    def _is_changed(
        self,
        current: SessionState,
        sends: tuple[Send, ...],
        record: InputRecord | None,
        expected: InputRecord,
        *,
        recorded: Callable[[], bool],
    ) -> bool:
        """鍵を待つ間に、見回りが入力しなくてよい状況に変わったかを返却する。"""
        # 止める予定か、送信が取り込まれた
        if current.status != _DELIVERABLE_STATUS or current.close_pending or not sends:
            return True
        # 応答が始まったか、応答の始まりを待っている（画面は、入力の前に別に確認する）
        phase = self.responses.observe(current.session, recorded=recorded, showing=None)
        # 別の入力が行われた
        return phase != "idle" or record != expected

    def enter_or_restart(self, root: Path, count: int, *, choices: int = 0) -> tuple[bool, bool]:
        """宛先へ入力し、MindStella のセッションが落ちていれば再起動してから入力する。

        `(entered, restarted)` を返却する。
        """
        current = None
        if self._state_root is not None and self._workspace_id is not None:
            current = state.read_session(self._state_root, self._workspace_id(root.resolve()))
        # MindStella のセッションが無い: 再起動せずに入力する
        if current is None:
            return self.enter(root, count, choices=choices), False
        # 再起動の途中: 準備ができるのを待ってから入力する（待てなければスレッドに残す）
        if current.status == "restarting":
            if self._waiter is None or not self._waiter(root):
                return False, False
            return self.enter(root, count, choices=choices), False
        # クローズ待ち・再起動できない: 入力せずスレッドに残す
        if current.close_pending or self._restarter is None:
            return False, False
        # 貼れる状態: 入力できればそのまま（落ちていて貼れなければ再起動する）
        if current.status == _DELIVERABLE_STATUS:
            entered = self.enter(root, count, choices=choices)
            if entered:
                return True, False
        if not self._restarter(root):
            return False, False
        return self.enter(root, count, choices=choices), True


def _turn_prompt(root: Path) -> str:
    """共通とワークスペースのターンプロンプトを返却する（入力するたびに読み直す）。"""
    return join_prompts(load_prompts(TURN_PROMPTS_FILE, root))


def _notice_text(sends: tuple[Send, ...], turn_prompt: str) -> str:
    """取り込んでいない送信の件数の通知の文字列を返却する。"""
    comments = sum(1 for send in sends if isinstance(send, input_records.CommentSend))
    return input_text(comments, choices=len(sends) - comments, turn_prompt=turn_prompt)


def _is_first_message_delivered(state_root: Path, workspace_id: str, current: SessionState) -> bool:
    """起動メッセージが届いたことが記録されたかを返却する。"""
    record = first_message_records.read_first_message_record(state_root, workspace_id, current)
    return record is not None and record.status == "delivered"


def _judged_record(
    record: InputRecord | None, planned: _PlannedInput, box: BoxState, *, is_retry: bool
) -> InputRecord:
    """画面を分類した時点の入力の状況を作る。利用者の送信なら初期化し、入力するなら最後の入力を今回の値にする。"""
    reset = input_records.reset_for_sends(record, planned.current, planned.sends)
    base = record if is_retry and record is not None else reset
    # 入力しない
    if box not in ("empty", "notice"):
        return base
    # 残っている通知は貼り直さないため、改行の数を変えない
    newlines = planned.newlines if box == "empty" else reset.last_input.newlines
    return replace(base, last_input=replace(reset.last_input, newlines=newlines))


def _mark_delivered(record: InputRecord | None, sends: tuple[Send, ...]) -> InputRecord | None:
    """通知が届いたことを記録する。その後に別の入力が行われていれば変えない。"""
    if record is None or record.last_input.sends != sends:
        return record
    return replace(record, last_input=replace(record.last_input, delivered=True))


def mindstella_session_target(
    state_root: Path, workspace_id: str, *, cwd: Path, proc_dir: Path = PROC_DIR
) -> InputTarget | str | None:
    """状態のフォルダの MindStella のセッションから宛先を返却する。

    記録が running でクローズ待ちでなければ宛先、記録があって条件に合わなければ `BLOCKED`、記録が無ければ None。
    """
    current = state.read_session(state_root, workspace_id)
    if current is None:
        return None
    # 貼れる状態でない・宛先の値がそろわない: 貼らない
    if (
        current.status != _DELIVERABLE_STATUS
        or current.close_pending
        or current.pane is None
        or current.pid is None
        or current.pid_started_at is None
    ):
        return BLOCKED
    return InputTarget(
        socket=current.socket or default_socket(),
        pane=current.pane,
        config_dir=_process_config_dir(current.pid, proc_dir),
        cwd=cwd,
        claude_pid=current.pid,
        claude_started_at=current.pid_started_at,
    )


def default_socket() -> str:
    """利用者の既定の tmux のソケットのパスを返却する。"""
    return str(Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / "default")


def _process_config_dir(pid: int, proc_dir: Path) -> Path:
    """プロセスの環境変数の CLAUDE_CONFIG_DIR を返却する。読み込めなければ既定の設定のフォルダ。"""
    try:
        raw = (proc_dir / str(pid) / "environ").read_bytes()
    except OSError:
        return DEFAULT_CONFIG_DIR
    for entry in raw.split(b"\0"):
        name, _, value = entry.partition(b"=")
        if name == b"CLAUDE_CONFIG_DIR" and value:
            return Path(value.decode("utf-8", errors="replace"))
    return DEFAULT_CONFIG_DIR


def parse_session(raw: Mapping[str, object] | None) -> Session | None:
    """ツールの引数 `session` を `Session` にする。作業フォルダが読み込めなければ None。"""
    if raw is None:
        return None
    cwd = raw.get("cwd")
    # 作業フォルダが空でない絶対パスの文字列でない: 相対パスを解けない
    if not isinstance(cwd, str) or not cwd or not Path(cwd).is_absolute():
        return None
    config_dir = _text_or_none(raw.get("claude_config_dir"))
    started_at = _text_or_none(raw.get("claude_started_at"))
    pid = raw.get("claude_pid")
    return Session(
        cwd=Path(cwd),
        claude_config_dir=Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR,
        tmux=_text_or_none(raw.get("tmux")),
        tmux_pane=_text_or_none(raw.get("tmux_pane")),
        # bool は int の仲間なので除く
        claude_pid=pid if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 else None,
        claude_started_at=" ".join(started_at.split()) if started_at else None,
        claude_session_id=_text_or_none(raw.get("claude_session_id")),
    )


def _text_or_none(value: object) -> str | None:
    """空でない文字列ならそのまま、それ以外は None を返却する。"""
    return value if isinstance(value, str) and value else None


def input_target(session: Session) -> InputTarget | None:
    """セッションから送信先を作る。ペインへ入力するのに要る値が欠けていれば None。"""
    if (
        session.tmux is None
        or session.tmux_pane is None
        or session.claude_pid is None
        or session.claude_started_at is None
    ):
        return None
    return InputTarget(
        socket=session.tmux.split(",", 1)[0],
        pane=session.tmux_pane,
        config_dir=session.claude_config_dir,
        cwd=session.cwd,
        claude_pid=session.claude_pid,
        claude_started_at=session.claude_started_at,
    )


def is_session_alive(
    target: InputTarget,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
    proc_dir: Path = PROC_DIR,
) -> str | None:
    """宛先の Claude Code が起動時刻ごと残り、宛先のペインのプロセスかその子孫かを確認し、違えば理由を返却する。"""

    def call(command: list[str]) -> subprocess.CompletedProcess[str] | str:
        """残り時間を上限にコマンドを呼ぶ。時間切れか起動できなければ理由を返却する。"""
        remaining = deadline - clock()
        if remaining <= 0:
            return TIMEOUT_REASON
        try:
            return run(command, capture_output=True, text=True, timeout=remaining, check=False)
        except subprocess.TimeoutExpired:
            return TIMEOUT_REASON
        except OSError as error:
            return f"{' '.join(command[:2])}: {error}"

    def bounded_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """残り時間を上限に、run へそのまま引き渡す（起動時刻を ps で求めるときに使用する）。"""
        return run(command, **{**kwargs, "timeout": deadline - clock()})

    pid = target.claude_pid
    if deadline - clock() <= 0:
        return TIMEOUT_REASON
    try:
        started = process_started_at(pid, run=bounded_run, proc_dir=proc_dir)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"ps -o: {error}"
    # プロセスが無い: Claude Code が終わった
    if started is None:
        return f"Claude Code のプロセス {pid} が無い"
    # 起動時刻が違う: 同じ PID を別のプロセスが使用している
    if started != target.claude_started_at:
        return f"PID {pid} が別のプロセスに使い回された"

    pane = target.pane
    shown = call(["tmux", "-S", target.socket, "display-message", "-p", "-t", pane, "#{pane_pid}"])
    if isinstance(shown, str):
        return shown
    pane_pid = shown.stdout.strip()
    if shown.returncode != 0 or not pane_pid.isdigit():
        return f"ペイン {pane} が無い"

    # Claude Code のプロセスから親へたどり、ペインのプロセスに着けばペインの中で動いている
    current = pid
    for _ in range(PARENT_DEPTH_MAX):
        if current == int(pane_pid):
            return None
        parent = call(["ps", "-o", "ppid=", "-p", str(current)])
        if isinstance(parent, str):
            return parent
        text = parent.stdout.strip()
        # 親を引けないか init に着いた: ペインの外で動いている
        if parent.returncode != 0 or not text.isdigit() or int(text) <= _INIT_PID:
            break
        current = int(text)
    return f"Claude Code がペイン {pane} の中に無い"


def main_transcript(config_dir: Path, cwd: Path, claude_session_id: str) -> Path | None:
    """設定のフォルダと作業フォルダから、Claude Code の session_id の会話の記録を返却する。サブエージェントの記録は含めない。無ければ None。"""
    paths = (folder / f"{claude_session_id}.jsonl" for folder in _transcript_folders(config_dir, cwd))
    return next((path for path in paths if path.is_file()), None)


def transcript_dirs(target: InputTarget) -> list[Path]:
    """作業フォルダに該当する会話の記録のフォルダを、Claude Code と同じ名前の作り方で引く。"""
    return _transcript_folders(target.config_dir, target.cwd)


def _transcript_folders(config_dir: Path, cwd: Path) -> list[Path]:
    """設定のフォルダの中で、作業フォルダに該当する会話の記録のフォルダを返却する。"""
    # Claude Code は UTF-16 の単位ごとに英数字以外を `-` にする。2 単位になる文字は `--` にそろえてから置き換える
    two_units = "".join(
        "--" if ord(char) > _UTF16_SINGLE_UNIT_MAX else char for char in str(cwd)
    )
    name = re.sub(r"[^A-Za-z0-9]", "-", two_units)
    projects = config_dir / "projects"
    # 名前が上限以内: その名前のフォルダだけ（無くてもよい）
    if len(name) <= TRANSCRIPT_NAME_MAX:
        return [projects / name]
    # 上限を超える: Claude Code が末尾に追加するパスのハッシュは作らず、先頭が同じフォルダを全て引く
    if not projects.is_dir():
        return []
    prefix = f"{name[:TRANSCRIPT_NAME_MAX]}-"
    return [path for path in projects.iterdir() if path.name.startswith(prefix)]


def input_text(count: int, *, choices: int = 0, turn_prompt: str = "") -> str:
    """件数を入れた入力の 1 行を返却する。ターンプロンプトがあれば、見出しと本文を空行を挟んで続ける。"""
    # 案の選択が無い
    if choices == 0:
        line = INPUT_TEMPLATE.format(count=count)
    # 案の選択だけ
    elif count == 0:
        line = CHOICE_INPUT_TEMPLATE.format(choices=choices)
    else:
        line = MIXED_INPUT_TEMPLATE.format(count=count, choices=choices)
    # ターンプロンプトが無い: 件数の 1 行だけ（改行を含まない）
    if not turn_prompt:
        return line
    return f"{line}\n\n{TURN_PROMPT_HEADING}\n\n{turn_prompt}"


def snapshot_sizes(folders: list[Path]) -> dict[Path, int]:
    """フォルダごとに直下の各 jsonl の大きさを記録する（無いフォルダは飛ばす）。"""
    sizes: dict[Path, int] = {}
    for folder in folders:
        # フォルダが無い: 新規の会話が最初の行を書き込むまで jsonl を作らない
        if not folder.is_dir():
            continue
        for path in folder.glob("*.jsonl"):
            sizes[path] = path.stat().st_size
    return sizes


def find_delivery(folders: list[Path], sizes: dict[Path, int], *, cwd: Path, text: str) -> bool:
    """記録した位置より後ろへ追記された行に、入力が会話か待ち行列に入ったマーカーがあるかを返却する。"""
    return any(_is_delivery(record, cwd=cwd, text=text) for record in read_appended(folders, sizes))


def read_appended(folders: list[Path], sizes: dict[Path, int]) -> Iterator[dict[str, object]]:
    """記録した位置より後ろへ追記された会話の記録の行を、順に返却する。"""
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.glob("*.jsonl"):
            # 記録した位置の後ろから読み込む（記録に無いファイルは先頭から）。書き込みかけの行（最後の改行より後ろ）は読み込まない
            with path.open("rb") as stream:
                stream.seek(sizes.get(path, 0))
                appended = stream.read()
            complete = appended[: appended.rfind(b"\n") + 1]
            for line in complete.splitlines():
                try:
                    record = cast("object", json.loads(line))
                except ValueError:
                    # 読み込めない行は飛ばす
                    continue
                if is_dict(record):
                    yield record


def _is_delivery(record: dict[str, object], *, cwd: Path, text: str) -> bool:
    """会話の記録の 1 行が、入力が入った user の行か、待ち行列へ入った行かを返却する。"""
    # 処理中で入力が待ち行列に入った（この行は本文も `cwd` も持たない）
    if record.get("type") == "queue-operation":
        return record.get("operation") == "enqueue"
    # 入力を待っていた Claude Code の会話に、入力した文字列が入った
    return (
        record.get("type") == "user"
        and record.get("cwd") == str(cwd)
        and text in message_text(record)
    )


def message_text(record: dict[str, object]) -> str:
    """user の行の本文（`message.content` の文字列か、`text` の要素の文字列）を 1 つの文字列にして返却する。"""
    message = record.get("message")
    return _content_text(message.get("content") if is_dict(message) else None)


def _content_text(content: object) -> str:
    """文字列か、要素の並びの本文を 1 つの文字列にして返却する。"""
    # 本文が文字列
    if isinstance(content, str):
        return content
    # 本文が要素の並び: `text` の要素の文字列をつなぐ
    if is_list(content):
        return "".join(str(block.get("text", "")) for block in content if is_dict(block))
    return ""


def find_notice_prompt_id(rows: Iterable[dict[str, object]]) -> str | None:
    """追記された会話の記録の行から、通知を処理した応答の ID を求める。応答が始まっていなければ None。"""
    latest: str | None = None
    for row in rows:
        if row.get("type") == "user":
            latest = _text_or_none(row.get("promptId")) or latest
            # 通知で始まった応答
            if _has_notice(message_text(row)):
                return latest
        attachment = row.get("attachment")
        # 実行中の応答が、待ち行列の通知を途中で取り込んだ
        if (
            is_dict(attachment)
            and attachment.get("type") == "queued_command"
            and _has_notice(_content_text(attachment.get("prompt")))
        ):
            return latest
    return None


def _has_notice(text: str) -> bool:
    """件数の行を含むかを返却する。"""
    return any(line.startswith(_NOTICE_PREFIX) for line in text.splitlines())


def read_screen(
    socket: str,
    pane: str,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> PaneScreen | str:
    """ペインの状態と装飾つきの描画を、1 回の tmux の呼び出しで参照する（カーソルと描画の時点をそろえる）。参照できなければ理由を返却する。"""
    remaining = deadline - clock()
    if remaining <= 0:
        return TIMEOUT_REASON
    command = [
        *("tmux", "-S", socket, "display-message", "-p", "-t", pane, claude_screen.PANE_STATE_FORMAT),
        ";",
        *("capture-pane", "-p", "-e", "-t", pane),
    ]
    try:
        completed = run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=remaining, check=False)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"tmux capture-pane: {error}"
    if completed.returncode != 0:
        return f"tmux capture-pane: 終了コード {completed.returncode}"
    try:
        return claude_screen.parse_screen(completed.stdout)
    except ValueError as error:
        return str(error)


def is_resume_message_remaining(screen: PaneScreen, resume_message: str) -> bool:
    """入力欄に、確定されなかった再開の文のみが残っているかを返却する。"""
    box = claude_screen.input_box(screen)
    return box is not None and response_failure_records.is_resume_message(
        claude_screen.typed_text(screen, box), resume_message
    )


def classify_input(screen: PaneScreen, record: InputRecord | None) -> BoxState:
    """画面の入力欄を、空・前の通知が残っている・起動メッセージが残っている・利用者の書きかけの文がある・入力欄が無いに分ける。"""
    box = claude_screen.input_box(screen)
    if box is None:
        return "dialog"
    text = claude_screen.typed_text(screen, box)
    if not text:
        return "empty"
    # 確定されずに残った件数の行（幅で折り返した行をつなぐため、空白を除いて比べる）
    if NOTICE_LINE.fullmatch(re.sub(r"\s", "", text)):
        return "notice"
    if first_message_records.is_first_message(text):
        return "first_message"
    # 省略された通知: 届いていないか、割り込みで入力欄に戻った、改行の数が同じ貼り付け
    if (
        record is not None
        and claude_screen.pasted_newlines(text) == record.last_input.newlines
        and (not record.last_input.delivered or input_records.is_interrupted(record))
    ):
        return "notice"
    return "draft"


def new_buffer_name() -> str:
    """貼り付けごとに重複しない、tmux のバッファの名前を返却する。

    バッファは tmux サーバーの全てのセッションで共有されるため、固定の名前にすると、同時の貼り付けで別のワークスペースの文字列が入る。
    """
    return f"{_BUFFER_PREFIX}{uuid.uuid4()}"


def paste_to_pane(
    target: InputTarget,
    text: str,
    *,
    deadline: float,
    on_entering: Callable[[], None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    clock: Callable[[], float] = time.monotonic,
) -> str | None:
    """文字列をブラケットペーストでペインへ貼り、`Enter` で確定する。失敗の理由を返却する（成功なら None）。

    貼った後は、`deadline` を過ぎていても `Enter` を送信する（確定されない文字列を入力欄に残さない）。
    """
    # どのコマンドもソケットを `-S` で指し、環境変数 `TMUX` に頼らない
    tmux = ["tmux", "-S", target.socket]
    name = new_buffer_name()
    load = [*tmux, "load-buffer", "-b", name, "-"]
    paste = [*tmux, "paste-buffer", "-p", "-d", "-b", name, "-t", target.pane]
    # 呼ぶ前に打ち切りの時刻を過ぎている: バッファを作らない
    if deadline <= clock():
        return TIMEOUT_REASON
    timed_out = False
    reason = _call_before(load, deadline=deadline, stdin=text.encode("utf-8"), run=run, clock=clock)
    if reason is None:
        try:
            reason = _call_before(paste, deadline=deadline, stdin=None, run=run, clock=clock, raises_timeout=True)
        except subprocess.TimeoutExpired:
            # 貼られた可能性がある: 確定へ進む
            logger.info("paste-buffer が時間内に終わらないため、貼られたものとして確定します")
            timed_out = True
    # 貼れなかった: 確定せずに、残ったバッファを削除する
    if reason is not None:
        _delete_buffer(target, name, timeout=wait_limits.sec("claude_input.enter"), run=run)
        return reason
    if on_entering is not None:
        on_entering()
    started = clock()
    reason = press_enter(target, run=run)
    # 貼り付けが終わったかが分からない: 確定と合わせた上限までに、残ったバッファを削除する
    if timed_out:
        _delete_buffer(target, name, timeout=wait_limits.sec("claude_input.enter") - (clock() - started), run=run)
    return reason


def _delete_buffer(
    target: InputTarget, name: str, *, timeout: float, run: Callable[..., subprocess.CompletedProcess[bytes]]
) -> None:
    """貼り付けのバッファを削除する。削除できなければ記録し、送出も返却もしない。"""
    reason = "残りの時間がありません"
    if timeout > 0:
        try:
            completed = run(
                ["tmux", "-S", target.socket, "delete-buffer", "-b", name],
                timeout=timeout,
                check=False,
                capture_output=True,
            )
        except (subprocess.TimeoutExpired, OSError) as error:
            reason = str(error)
        else:
            if completed.returncode == 0:
                return
            reason = f"終了コード {completed.returncode}"
    logger.warning("tmux のバッファを削除できません（%s: %s）", name, reason)


def _call_before(
    command: list[str],
    *,
    deadline: float,
    stdin: bytes | None,
    run: Callable[..., subprocess.CompletedProcess[bytes]],
    clock: Callable[[], float],
    raises_timeout: bool = False,
) -> str | None:
    """打ち切りの時刻までに tmux のコマンドを呼び、失敗の理由を返却する（成功なら None）。"""
    remaining = deadline - clock()
    # 打ち切りの時刻を過ぎた: 呼ばない
    if remaining <= 0:
        return TIMEOUT_REASON
    name = f"tmux {command[3]}"
    try:
        completed = run(command, input=stdin, timeout=remaining, check=False, capture_output=True)
    except subprocess.TimeoutExpired:
        if raises_timeout:
            raise
        return f"{name}: 時間切れ: {wait_limits.describe('claude_input.paste')}"
    except OSError as error:
        return f"{name}: {error}"
    return None if completed.returncode == 0 else f"{name}: 終了コード {completed.returncode}"


def press_enter(
    target: InputTarget,
    *,
    run: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
) -> str | None:
    """ペインへ `Enter` を送信する。失敗の理由を返却する（成功なら None）。時間切れは、送信された可能性がある。"""
    command = ["tmux", "-S", target.socket, "send-keys", "-t", target.pane, "Enter"]
    try:
        completed = run(command, timeout=wait_limits.sec("claude_input.enter"), check=False, capture_output=True)
    except subprocess.TimeoutExpired:
        return TIMEOUT_REASON
    except OSError as error:
        return f"tmux send-keys: {error}"
    return None if completed.returncode == 0 else f"tmux send-keys: 終了コード {completed.returncode}"


def enter_to_claude(
    target: InputTarget | None,
    plan: Callable[[], InputPlan | None],
    *,
    pane_lock: threading.Lock | None,
    accepts_notice: bool = True,
    is_first_message_delivered: Callable[[], bool] | None = None,
    is_resume_message_delivered: Callable[[], bool] | None = None,
    on_judged: Callable[[BoxState, PaneScreen], None] | None = None,
    on_entering: Callable[[dict[Path, int]], None] | None = None,
    on_enter_failed: Callable[[], None] | None = None,
    run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run,  # pyright: ignore[reportExplicitAny] subprocess.run を差し替える引数で、文字列で受ける確認とバイト列で受ける貼り付けの両方へ同じ run を引き渡す
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    proc_dir: Path = PROC_DIR,
) -> InputOutcome:
    """宛先が生きていて入力できる画面なら、文字列を貼るか、残っている通知を確定し、会話の記録に入ったかまでの結果を返却する。

    `plan` は、ペインの入力の鍵を取った後に入力の内容を決める関数で、None を返却したら入力しない。
    `is_first_message_delivered` は、残っている起動メッセージの確定の後に、届いたかを確認する関数で、None なら書きかけの文として扱う。
    `is_resume_message_delivered` は、入力する文が再開の文の場合に、届いたかを確認する関数。残っている再開の文は、貼らずに確定する。
    `on_judged` は画面を分類した後（分類に使用した画面も引き渡す）、`on_entering` は `Enter` を送信する直前、`on_enter_failed` は `Enter` を送信できなかったことが確かな場合に呼ぶ。
    """
    # 宛先が無い（セッションを受けていないか tmux の外）: ps・tmux を呼ばない
    if target is None or pane_lock is None:
        logger.info("宛先のセッションが無いか tmux の外のため、Claude Code へ入力しません")
        return "ended"
    # 同じペインへ同時に送信された入力と確認を重ねない
    with pane_lock:
        planned = plan()
        # 鍵を待つ間に、入力しなくてよい状況に変わった
        if planned is None:
            return "skipped"
        deadline = clock() + wait_limits.sec("claude_input.paste")
        ended = is_session_alive(target, deadline=deadline, run=run, clock=clock, proc_dir=proc_dir)
        # 宛先のセッションが終わったか、確認できない: 別のプロセスへ貼らない
        if ended is not None:
            logger.warning(
                "宛先のセッションが終わったか確認できないため、Claude Code へ入力しません（%s）",
                _with_limit(ended, "claude_input.paste"),
            )
            return "failed" if ended == TIMEOUT_REASON else "ended"
        screen = _input_screen(target, deadline=deadline, run=run, clock=clock)
        if isinstance(screen, str):
            logger.warning("Claude Code へ入力できません（%s）", _with_limit(screen, "claude_input.paste"))
            return "failed"
        box = classify_input(screen, planned.record)
        # 通知でない文を、残っている通知と一緒に確定しない
        if box == "notice" and not accepts_notice:
            box = "draft"
        # 起動メッセージの確定のみをする: 残っていなければ入力しない
        if planned.confirms_first_message_only and box != "first_message":
            return "skipped"
        # 残っている再開の文は、書きかけの文と区別する
        if is_resume_message_delivered is not None and box == "draft" and is_resume_message_remaining(screen, planned.text):
            box = "resume_message"
        # 再開の文の確定のみをする: 残っていなければ入力しない
        if planned.confirms_resume_message_only and box != "resume_message":
            return "skipped"
        # 届いたことを確認できない入力では、残っている起動メッセージを確定しない
        if box == "first_message" and is_first_message_delivered is None:
            box = "draft"
        if on_judged is not None:
            on_judged(box, screen)
        if box in ("draft", "dialog"):
            logger.info("入力できる画面でないため、Claude Code へ入力しません（%s）", box)
            return box
        sizes = snapshot_sizes(transcript_dirs(target))
        entered: list[bool] = []

        def entering() -> None:
            """`Enter` を送信する直前であることを伝える。"""
            entered.append(True)
            if on_entering is not None:
                on_entering(sizes)

        # 残っている通知・起動メッセージ・再開の文は、貼らずに確定だけをする
        if box in ("notice", "first_message", "resume_message"):
            entering()
            reason = press_enter(target, run=run)
        else:
            reason = paste_to_pane(
                target,
                planned.text,
                deadline=deadline,
                on_entering=entering,
                run=run,
                clock=clock,
            )
        # 貼れなかったか、確定できなかった: 会話の記録は再読み込みしない
        if reason is not None:
            # 時間切れの Enter は、送信された可能性がある
            if entered and reason != TIMEOUT_REASON and on_enter_failed is not None:
                on_enter_failed()
            logger.warning("Claude Code へ入力できません（%s）", _with_limit(reason, "claude_input.enter" if entered else "claude_input.paste"))
            return "failed"
        # 起動メッセージ: 会話の記録に残らない場合があるため、応答の始まりの受信で判定する
        if box == "first_message" and is_first_message_delivered is not None:
            return _wait_delivery(
                is_first_message_delivered,
                missing="起動メッセージが Claude Code に届いたことを確認できません",
                clock=clock,
                sleep=sleep,
            )
        # 再開の文: 会話の記録を参照せず、応答の始まりの受信で判定する
        if is_resume_message_delivered is not None:
            return _wait_delivery(
                is_resume_message_delivered,
                missing="再開の文が Claude Code に届いたことを確認できません",
                clock=clock,
                sleep=sleep,
            )
        # 届いたかは、利用者の記載によらない件数の行で判定する。残っていた通知の件数は、今回の件数と違うことがある
        expected = _NOTICE_PREFIX if box == "notice" else planned.text.partition("\n")[0]
        return _wait_delivery(
            # 新規の会話のフォルダが貼った後に作られても検出するため、毎回引き直す
            lambda: find_delivery(transcript_dirs(target), sizes, cwd=target.cwd, text=expected),
            missing="Claude Code の会話の記録に入力が入りません",
            clock=clock,
            sleep=sleep,
        )


def _with_limit(reason: str, name: str) -> str:
    """時間切れの理由に、上限の秒数と設定のキーを添える。"""
    return f"{reason}: {wait_limits.describe(name)}" if reason == TIMEOUT_REASON else reason


def _input_screen(
    target: InputTarget,
    *,
    deadline: float,
    run: Callable[..., subprocess.CompletedProcess[Any]],  # pyright: ignore[reportExplicitAny] enter_to_claude の run をそのまま受ける
    clock: Callable[[], float],
) -> PaneScreen | str:
    """入力の前の画面を参照する。tmux のモードの途中なら解除する。参照できなければ理由を返却する。"""
    screen = read_screen(target.socket, target.pane, deadline=deadline, run=run, clock=clock)
    if isinstance(screen, str) or not screen.in_mode:
        return screen
    # モードの途中: 貼った文字列だけが届き、Enter が届かないため解除する
    command = ["tmux", "-S", target.socket, "copy-mode", "-q", "-t", target.pane]
    reason = _call_before(command, deadline=deadline, stdin=None, run=run, clock=clock)
    if reason is not None:
        return reason
    return read_screen(target.socket, target.pane, deadline=deadline, run=run, clock=clock)


def _wait_delivery(
    is_delivered: Callable[[], bool],
    *,
    missing: str,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> InputOutcome:
    """上限まで、入力が届いたかを確認する。届かなければ missing を記録する。"""
    # 待った秒の合計も上限を越えないよう、待った秒を誤差なく合計して残りを出す
    limit = wait_limits.sec("claude_input.confirm")
    confirm_deadline = clock() + limit
    waited: list[float] = []
    while True:
        if is_delivered():
            return "delivered"
        remaining = min(confirm_deadline - clock(), limit - math.fsum(waited))
        if remaining <= 0:
            break
        wait = min(DELIVERY_POLL_SEC, remaining)
        sleep(wait)
        waited.append(wait)
    logger.warning("%s（%s）", missing, wait_limits.describe("claude_input.confirm"))
    return "unconfirmed"
