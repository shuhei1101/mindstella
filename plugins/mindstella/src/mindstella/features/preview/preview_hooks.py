"""配信のフックを呼び出し、外の入口の登録を確認して、登録が無ければ起動時のフックを呼び直す。"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from mindstella.integrations import notify
from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.errors import ApiError

if TYPE_CHECKING:
    from collections.abc import Callable

logger = logging.getLogger("mindstella.preview_hooks")

# 外の入口の登録の状態（登録があった・起動時のフックを呼んで登録した・確認していない）
type Registration = Literal["present", "registered", "unchecked"]

# 確認用のフックが、外の入口に登録が無いときに返却する終了コード
REGISTRATION_MISSING_EXIT_CODE = 3

# 見回る間隔を上書きする環境変数
_REGISTRATION_WATCH_INTERVAL_ENV = "MINDSTELLA_REGISTRATION_WATCH_INTERVAL"


@dataclass(frozen=True, slots=True, kw_only=True)
class HookTarget:
    """1 回のフックの呼び出しの対象と、失敗したときの通知に使用する値。"""

    # フックの種類
    kind: notify.HookKind
    # ワークスペースのフォルダの名前（フックの引数とログ）
    name: str
    # 画面のパス
    path: str
    # 通知の本文のワークスペースの名前（設定の summary。空ならフォルダの名前）
    title: str
    # 画面の URL
    url: str | None


@dataclass(slots=True)
class HookState:
    """1 つのワークスペースの、確認とフックの鍵と、動き続けている起動時のフックと、続いている失敗。

    lock 以外の値は、lock を取っている間だけ読み書きする。
    """

    # 確認とフックを 1 つずつ実行する鍵（取ったスレッドと別のスレッドが放すことがある）
    lock: threading.Lock = field(default_factory=threading.Lock)
    # 上限まで終わらなかった起動時のフックの子プロセス
    running: subprocess.Popen[bytes] | None = None
    # running を起動した時刻（time.monotonic）
    running_since: float = 0.0
    # 最後に呼んだ起動時のフックの失敗の理由と詳細。成功したか、登録があると確認できたら None
    failure: tuple[notify.HookFailure, str] | None = None
    # 直前の確認で登録が無かったか
    is_lost: bool = False
    # 直前の確認で登録の有無を確認できなかったか
    is_check_failing: bool = False


class PreviewHooks:
    """起動時のフックと確認用のフックを、ワークスペースごとに 1 つずつ実行し、続いている失敗と動き続けているフックを覚える。"""

    def __init__(
        self, *, port: int, start_command: tuple[str, ...], check_command: tuple[str, ...]
    ) -> None:
        """フックの引数にするポートと、起動時・確認用のフックのコマンド（空なら呼ばない）を受け取る。"""
        self._port = port
        self._start_command = start_command
        self._check_command = check_command
        # ワークスペースの ID → 状態（配信をやめても残す）
        self._states: dict[str, HookState] = {}
        # _states を触る間だけ取る鍵
        self._guard = threading.Lock()

    @property
    def has_start_hook(self) -> bool:
        """起動時のフックを呼ぶかを返却する。"""
        return bool(self._start_command)

    @property
    def can_check(self) -> bool:
        """外の入口の登録を確認して呼び直せるかを返却する。"""
        return bool(self._start_command and self._check_command)

    def acquire(self, workspace_id: str, *, wait_sec: float | None = None) -> None:
        """ワークスペースの確認とフックの鍵を取る。wait_sec 秒（None なら `registration_wait_sec` の値）までに取れなければ 503。

        鍵を持つ処理が配信の台帳の鍵を取るため、台帳の鍵を持ったまま呼ばない。
        """
        limit = wait_limits.registration_wait_sec() if wait_sec is None else wait_sec
        lock = self._state_of(workspace_id).lock
        # 0 秒の指定: 待たずに試す
        taken = lock.acquire(timeout=limit) if limit > 0 else lock.acquire(blocking=False)
        if not taken:
            raise _hook_running_error()

    def release(self, workspace_id: str) -> None:
        """acquire で取った鍵を放す（取ったスレッドと別のスレッドから呼べる）。"""
        self._state_of(workspace_id).lock.release()

    def run_start(self, workspace_id: str, target: HookTarget) -> threading.Thread:
        """鍵を取った状態で呼び、配り始めたときの起動時のフックを起動して、終わりを待つ daemon のスレッドに鍵を渡す。"""
        state = self._state_of(workspace_id)
        # 前の配信の失敗と動き続けているフックは引き継がない
        state.running = None
        state.failure = None
        state.is_lost = False
        state.is_check_failing = False
        started_at = time.monotonic()
        process = run_hook(self._start_command, self._port, target.name, target.path)

        def finish() -> None:
            """終わりを待って結果を状態に入れ、鍵を放す。"""
            try:
                _finish_start(state, target, process, started_at)
            finally:
                state.lock.release()

        thread = threading.Thread(target=finish, name="mindstella-hook", daemon=True)
        thread.start()
        return thread

    def wait_start(self, workspace_id: str) -> Registration:
        """配り始めたときの起動時のフックの終わりを待ち、成功していれば registered を返却する。失敗していれば 502。"""
        # 起動時のフックが無い（隔てた起動を含む）: 登録しない
        if not self.has_start_hook:
            return "unchecked"
        self.acquire(workspace_id)
        try:
            failure = self._state_of(workspace_id).failure
        finally:
            self.release(workspace_id)
        if failure is not None:
            raise _hook_error(failure)
        return "registered"

    def ensure_registered(
        self,
        workspace_id: str,
        target_of: Callable[[], HookTarget | None],
        *,
        wait_sec: float | None = None,
    ) -> Registration:
        """配っているワークスペースの登録を確認し、登録が無いときだけ起動時のフックを呼び直す。

        target_of は、配っていれば起動時のフックの対象を、配っていなければ None を返却する。
        """
        if not self.can_check:
            return "unchecked"
        self.acquire(workspace_id, wait_sec=wait_sec)
        try:
            return self._ensure_locked(self._state_of(workspace_id), target_of)
        finally:
            self.release(workspace_id)

    def _ensure_locked(
        self, state: HookState, target_of: Callable[[], HookTarget | None]
    ) -> Registration:
        """ensure_registered の本体（鍵を取って呼ぶ）。"""
        # 上限まで終わらなかった起動時のフックが動いている: 後から登録を終えることがあるので、確認しない
        if _is_start_running(state):
            raise _hook_running_error()
        target = _require_target(target_of)
        process = run_hook(self._check_command, self._port, target.name, target.path)
        limit = wait_limits.sec("preview.hook")
        failure = _hook_failure(process, limit, limit)
        # 登録がある
        if failure is None:
            _record_check(state, target, None)
            state.failure = None
            state.is_lost = False
            return "present"
        # 登録の有無を確認できない: 重ねて登録しないよう、呼び直さない
        if failure != ("exit_code", str(REGISTRATION_MISSING_EXIT_CODE)):
            _record_check(state, target, failure)
            return "unchecked"
        # 登録が無い: 確認している間に配るのをやめていなければ、起動時のフックを呼び直す
        _record_check(state, target, None)
        target = _require_target(target_of)
        if not state.is_lost:
            logger.warning(
                "mindstella.preview.registration_lost name=%s path=%s", target.name, target.path
            )
        state.is_lost = True
        started_at = time.monotonic()
        started = run_hook(self._start_command, self._port, target.name, target.path)
        failure = _finish_start(state, target, started, started_at)
        if failure is not None:
            raise _hook_error(failure)
        return "registered"

    def _state_of(self, workspace_id: str) -> HookState:
        """ワークスペースの ID の状態を返却する。無ければ作る。"""
        with self._guard:
            return self._states.setdefault(workspace_id, HookState())


def _require_target(target_of: Callable[[], HookTarget | None]) -> HookTarget:
    """配っているワークスペースのフックの対象を返却する。配るのをやめていれば 404。"""
    target = target_of()
    if target is None:
        raise ApiError(404, "workspace", "ワークスペースを配っていません")
    return target


def _is_start_running(state: HookState) -> bool:
    """上限まで終わらなかった起動時のフックが、まだ動いていて保持の上限を過ぎていなければ真を返却する。"""
    if state.running is None:
        return False
    hold_sec = wait_limits.sec("preview.hook") * wait_limits.START_HOOK_HOLD_RATIO
    held = time.monotonic() - state.running_since < hold_sec
    if held and state.running.poll() is None:
        return True
    # 終わったか保持の上限を過ぎた: プロセスを止めずに保持をやめる
    state.running = None
    return False


def _finish_start(
    state: HookState,
    target: HookTarget,
    process: subprocess.Popen[bytes] | None,
    started_at: float,
) -> tuple[notify.HookFailure, str] | None:
    """起動時のフックの終わりを上限まで待ち、結果を状態に入れ、失敗し始めた 1 回だけ報告する。失敗の理由と詳細を返却する。"""
    limit = wait_limits.sec("preview.hook")
    failure = _hook_failure(process, limit, limit)
    # 上限まで終わらない: 動いている間は確認しないよう、プロセスを保持する
    if failure is not None and failure[0] == "timeout":
        state.running = process
        state.running_since = started_at
    # 成功していた状態から失敗に変わった: 1 回だけ報告する
    if failure is not None and state.failure is None:
        report_hook_failure(target, *failure)
    state.failure = failure
    return failure


def _record_check(
    state: HookState, target: HookTarget, failure: tuple[notify.HookFailure, str] | None
) -> None:
    """登録の有無を確認できなくなったときと、確認できる状態に戻ったときだけ記録する。"""
    # 確認できなくなった
    if failure is not None and not state.is_check_failing:
        reason, detail = failure
        # 終了コードは、理由が終了コードのときだけ記録する
        logger.warning(
            "mindstella.preview.registration_check_failed name=%s path=%s reason=%s%s",
            target.name,
            target.path,
            reason,
            f" code={detail}" if reason == "exit_code" else "",
        )
    # 確認できる状態に戻った
    if failure is None and state.is_check_failing:
        logger.info(
            "mindstella.preview.registration_check_recovered name=%s path=%s",
            target.name,
            target.path,
        )
    state.is_check_failing = failure is not None


def _hook_running_error() -> ApiError:
    """同じワークスペースの前のフックが終わっていないエラーを作る。"""
    return ApiError(
        503,
        "registration",
        "同じワークスペースの前のフックが終わっていません。しばらくしてから呼び直してください",
    )


def _hook_error(failure: tuple[notify.HookFailure, str]) -> ApiError:
    """起動時のフックの失敗のエラーを作る。"""
    reason, detail = failure
    text = notify.HOOK_FAILURE_TEXTS[reason].format(detail=detail)
    return ApiError(502, "hook", f"起動時のフックが失敗しました（{text}）")


def start_registration_watch(
    served_ids: Callable[[], list[str]], ensure: Callable[[str], object], stop: threading.Event
) -> threading.Thread:
    """間隔ごとに、配っているワークスペースの登録を 1 つずつ確認する daemon のスレッドを始めて返却する。

    ensure は、鍵を待たずに登録を確認して呼び直す。
    """
    interval = float(
        os.environ.get(_REGISTRATION_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[_REGISTRATION_WATCH_INTERVAL_ENV]
    )

    def loop() -> None:
        """stop が立つまで見回る。"""
        while not stop.wait(interval):
            for workspace_id in served_ids():
                # 見回っている間に常駐サーバーが止まり始めた: 残りを確認しない
                if stop.is_set():
                    return
                try:
                    ensure(workspace_id)
                except ApiError:
                    # 鍵を取れない・フックが動いている・配るのをやめた・呼び直しが失敗した（報告は済んでいる）: 次の回に任せる
                    continue
                except Exception:
                    logger.exception(
                        "mindstella.preview.registration_watch_failed workspace_id=%s", workspace_id
                    )

    thread = threading.Thread(target=loop, name="mindstella-registration-watch", daemon=True)
    thread.start()
    return thread


def run_hook(
    command: tuple[str, ...], port: int, name: str, path: str
) -> subprocess.Popen[bytes] | None:
    """フックのコマンドの末尾に常駐サーバーのポート・ワークスペースの名前・画面のパスを追加し、新規のセッションで起動して終了を待たずに子プロセスを返却する。"""
    try:
        return subprocess.Popen(
            [*command, str(port), name, path],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError as error:
        logger.warning("フックを起動できない: %s（%s）", command, error)
        return None


def watch_hook(
    process: subprocess.Popen[bytes] | None,
    target: HookTarget,
    *,
    timeout: float | None = None,
) -> threading.Thread:
    """daemon のスレッドで 1 つのフックの終了を上限まで待ち、失敗したら報告する。"""
    limit = wait_limits.sec("preview.hook") if timeout is None else timeout

    def run() -> None:
        """終了を待って失敗の理由を判定し、失敗なら報告する。"""
        failure = _hook_failure(process, limit, limit)
        # 失敗した: ログと通知で報告する
        if failure is not None:
            report_hook_failure(target, *failure)

    thread = threading.Thread(target=run, name="mindstella-hook", daemon=True)
    thread.start()
    return thread


def wait_hooks(
    hooks: list[tuple[subprocess.Popen[bytes] | None, HookTarget]],
    *,
    timeout: float | None = None,
    send_timeout: float | None = None,
    stop_deadline: float | None = None,
) -> None:
    """全てのフックの終了を 1 つの期限まで待ち、失敗ごとの通知を同時に始めて、全ての送信を 1 つの期限まで待つ。

    `stop_deadline`（`time.monotonic` の値）を過ぎたら、フックも送信も待たない。
    """
    # フックの終了を待つ期限は全てで 1 つ
    hook_limit = _until(stop_deadline, wait_limits.sec("preview.hook") if timeout is None else timeout)
    deadline = time.monotonic() + hook_limit
    senders: list[threading.Thread] = []
    for process, target in hooks:
        failure = _hook_failure(process, max(deadline - time.monotonic(), 0.0), hook_limit)
        if failure is None:
            continue
        # 失敗した: 報告し、送信のスレッドがあれば後でまとめて待つ
        sender = report_hook_failure(target, *failure)
        if sender is not None:
            senders.append(sender)
    # 送信を待つ期限も全てで 1 つ
    send_deadline = time.monotonic() + _until(
        stop_deadline, wait_limits.sec("discord.send") if send_timeout is None else send_timeout
    )
    for sender in senders:
        sender.join(timeout=max(send_deadline - time.monotonic(), 0.0))


def _until(stop_deadline: float | None, limit: float) -> float:
    """待つ秒数を、停止の期限までの残り時間に収める。期限が無ければそのまま返却する。"""
    return limit if stop_deadline is None else min(limit, max(stop_deadline - time.monotonic(), 0.0))


def _hook_failure(
    process: subprocess.Popen[bytes] | None, wait_sec: float, timeout: float
) -> tuple[notify.HookFailure, str] | None:
    """フックの子プロセスの終了を wait_sec 秒まで待ち、失敗の理由と詳細を返却する。成功なら None。"""
    # 起動できなかった
    if process is None:
        return "not_started", ""
    try:
        code = process.wait(timeout=wait_sec)
    except subprocess.TimeoutExpired:
        # 上限まで終了しない: プロセスは止めずに、上限の秒数を詳細にする
        return "timeout", str(round(timeout))
    # 0 以外の終了コードで終了した
    if code != 0:
        return "exit_code", str(code)
    return None


def report_hook_failure(
    target: HookTarget, reason: notify.HookFailure, detail: str
) -> threading.Thread | None:
    """フックの失敗をログに 1 行記録し、Webhook の設定があれば通知する。"""
    exit_code = detail if reason == "exit_code" else None
    logger.warning(
        "mindstella.preview.hook_failed kind=%s name=%s path=%s reason=%s exit_code=%s",
        target.kind,
        target.name,
        target.path,
        reason,
        exit_code,
        extra={
            "kind": target.kind,
            "folder": target.name,
            "path": target.path,
            "reason": reason,
            "exit_code": exit_code,
        },
    )
    return notify.notify_hook_failed(target.title, target.kind, reason, detail, target.url)
