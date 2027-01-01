"""API のエラーで途切れた応答の再開（待ち時間の後の再開の文の入力と、再開できないことの通知）の結合テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import PORT_ENV

from .input_watch_helpers import (
    MIN_RETRIES,
    QUIET_SEC,
    RESUME_MESSAGE,
    STALL_SEC,
    Watched,
    fail_tmux,
    first_lines,
    start_watched,
)
from .pane_claude_helpers import PaneView
from .response_helpers import TASK
from .test_work_done_notify import FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from workspace_fixtures import MakeThread, WriteThreads

# 最初の待ち時間（秒。テストで短くする）と、再開の上限
RESUME_WAIT_SEC = 2.0
MAX_ATTEMPTS = 3

# 待ち時間（ジッターを含めて最大 2.4 秒）を過ぎ、見回りが 4 回以上実行されるまでの秒数
RESUME_QUIET_SEC = 4.5

# シェルの完了の通知
TASK_NOTICE = "<task-notification>\n<task-id>T1</task-id>\n<status>completed</status>\n</task-notification>"

# 件数の通知
ONE_COMMENT = "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"

# 入力を受けると応答を始め、テストの間は終えない、空の入力欄
ENDLESS = PaneView(answer="respond", answer_sec=600.0)

# 再開の文を貼って確定した入力
RESUMED = [("paste", RESUME_MESSAGE), ("enter", RESUME_MESSAGE)]

# 再開できないことの通知の本文の 1 行目（取り込んでいない送信が無い場合と、届いたものがある場合）
WORK_LINE = "家計簿: 作業が止まっています（{reason}）"
SENDS_LINE = "家計簿: 送信したコメントを処理できません（{reason}）"


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def _start(world: SessionWorld, webhook: FakeWebhook, view: PaneView = ENDLESS) -> Watched:
    """再開の待ち時間を短くした常駐サーバーで MindStella のセッションを起動し、見回りの対象から外す。"""
    watched = start_watched(
        world,
        webhook,
        view,
        MINDSTELLA_API_ERROR_RESUME_INITIAL_WAIT=RESUME_WAIT_SEC,
        MINDSTELLA_API_ERROR_RESUME_MAX_ATTEMPTS=MAX_ATTEMPTS,
    )
    watched.update_session(close_pending=True)
    return watched


def _fail(
    watched: Watched, *, error: str = "server_error", count: int = 0, tasks: tuple[dict[str, object], ...] = ()
) -> float:
    """応答を error で失敗させ、再開の回数を count にして、失敗の直前の時刻を返却する。"""
    failed_at = time.monotonic()
    watched.claude.send_hook("stop-failure", error=error)
    watched.write_response({"type": "stop_failure", "stop_failure": {"error": error}}, tasks=tasks)
    watched.write_failure(count)
    return failed_at


def _deliver(watched: Watched, make_thread: MakeThread, write_threads: WriteThreads, *thread_ids: str) -> None:
    """通知が届いた後の、取り込み待ちのスレッドを書き込む（指定が無ければ、送信が無いまま）。"""
    write_threads(watched.folder, *[make_thread(thread_id) for thread_id in thread_ids])
    watched.write_record(*[f"{thread_id}-1" for thread_id in thread_ids], prompt_id="p1")


def _resume_count(watched: Watched) -> object:
    """再開の回数を返却する。"""
    return as_dict(watched.failure()["resume"])["count"]


def _keep(_watched: Watched) -> None:
    """状況を変えない。"""


def _interrupt_first_message(watched: Watched) -> None:
    """起動メッセージの応答を、利用者が割り込みで止めた記録にする。"""
    watched.write_first_message("interrupted")


def _interrupt_notice(watched: Watched) -> None:
    """届いた通知の応答を、利用者が割り込みで止めた記録にする。"""
    watched.write_record("TH-1-1", prompt_id="p1", interrupted="p1")


@pytest.mark.parametrize(
    ("thread_ids", "tasks", "prepare"),
    [
        pytest.param([], (), _keep, id="no-sends"),
        pytest.param(["TH-1"], (), _keep, id="delivered"),
        pytest.param([], (TASK,), _keep, id="background"),
        pytest.param([], (), _interrupt_first_message, id="first-message-interrupted"),
        pytest.param(["TH-1"], (), _interrupt_notice, id="notice-interrupted"),
    ],
)
def test_normal(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_ids: list[str],
    tasks: tuple[dict[str, object], ...],
    prepare: Callable[[Watched], None],
) -> None:
    """待ち時間の後に、再開の文を 1 回のみ入力する（正常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    _deliver(watched, make_thread, write_threads, *thread_ids)
    prepare(watched)
    failed_at = _fail(watched, tasks=tasks)
    # 実行
    watched.update_session(close_pending=False)
    before = watched.claude.events()
    watched.wait_notices(1)
    wait_until(lambda: _resume_count(watched) == 1)
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert before == []
    assert watched.claude.entered()[0][1] - failed_at >= RESUME_WAIT_SEC
    assert watched.claude.events() == RESUMED
    assert webhook.requests == []


@pytest.mark.parametrize(
    ("count", "wait_sec"),
    [pytest.param(0, 2.0, id="first"), pytest.param(1, 4.0, id="second"), pytest.param(2, 8.0, id="third")],
)
def test_normal_when_wait_extended(
    session_world: SessionWorld, webhook: FakeWebhook, count: int, wait_sec: float
) -> None:
    """再開の回数が増えるたびに、待ち時間を 2 倍にする（正常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    failed_at = _fail(watched, count=count)
    # 実行
    watched.update_session(close_pending=False)
    watched.wait_notices(1)
    # 検証
    assert watched.claude.entered()[0][1] - failed_at >= wait_sec
    assert watched.claude.events() == RESUMED


def _delete_failure(watched: Watched) -> None:
    """再開の状況の記録を削除する。"""
    watched.session_path.with_name("response-failure.json").unlink()


def _write_other_session(watched: Watched) -> None:
    """前の MindStella のセッションの、上限に達した記録にする。"""
    watched.write_failure(MAX_ATTEMPTS, session_id="S-ffffffffffff")


@pytest.mark.parametrize(
    "lose",
    [pytest.param(_delete_failure, id="no-file"), pytest.param(_write_other_session, id="other-session")],
)
def test_normal_when_record_missing(
    session_world: SessionWorld, webhook: FakeWebhook, lose: Callable[[Watched], None]
) -> None:
    """今のセッションの記録が無ければ、回数 0 の記録を作って再開する（正常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    _fail(watched)
    lose(watched)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: watched.failure().get("session") == watched.claude.session_id)
    created = (_resume_count(watched), watched.claude.events())
    watched.wait_notices(1)
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert created == (0, [])
    assert watched.claude.events() == RESUMED


def _change_conversation(watched: Watched) -> None:
    """失敗の後に会話を切り替えた記録にして、見回りの対象に戻す。"""
    watched.write_failure(0, claude_session_id="c-old")
    watched.update_session(close_pending=False)


def _start_by_task(watched: Watched) -> None:
    """見回りの対象に戻し、待つ間に、バックグラウンドタスクの完了で応答を始める。"""
    watched.update_session(close_pending=False)
    watched.claude.send_hook("prompt-submit", prompt=TASK_NOTICE, prompt_id="p2")
    watched.claude.show(PaneView(working=True))


def _watch(watched: Watched) -> None:
    """見回りの対象に戻す。"""
    watched.update_session(close_pending=False)


@pytest.mark.parametrize(
    ("thread_ids", "act", "events"),
    [
        pytest.param([], _change_conversation, [], id="conversation-changed"),
        pytest.param(["TH-1"], _watch, [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)], id="undelivered"),
        pytest.param([], _start_by_task, [], id="response-started"),
        pytest.param([], _keep, [], id="close-pending"),
    ],
)
def test_normal_when_not_resumed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_ids: list[str],
    act: Callable[[Watched], None],
    events: list[tuple[str, str]],
) -> None:
    """会話の切り替えの後・届いていない送信がある場合・次の応答が始まった場合・クローズ待ちでは、再開の文を入力しない（正常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    write_threads(watched.folder, *[make_thread(thread_id) for thread_id in thread_ids])
    _fail(watched, tasks=(TASK,))
    # 実行
    act(watched)
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert watched.claude.events() == events
    assert webhook.requests == []


@pytest.mark.parametrize(
    ("thread_ids", "line"),
    [pytest.param([], WORK_LINE, id="no-sends"), pytest.param(["TH-1"], SENDS_LINE, id="delivered")],
)
def test_error_when_attempts_exhausted(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_ids: list[str],
    line: str,
) -> None:
    """再開の上限に達したら入力せず、再起動をまたいで 1 件のみ通知する（異常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    _deliver(watched, make_thread, write_threads, *thread_ids)
    _fail(watched, count=MAX_ATTEMPTS)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    before = first_lines(webhook)
    watched.server.stop()
    session_world.start({**watched.env, PORT_ENV: str(session_world.port)})
    time.sleep(QUIET_SEC)
    # 検証
    assert before == [line.format(reason="API のサーバーのエラーが続いている")]
    assert first_lines(webhook) == before
    assert watched.claude.events() == []


@pytest.mark.parametrize(
    ("thread_ids", "line"),
    [pytest.param([], WORK_LINE, id="no-sends"), pytest.param(["TH-1"], SENDS_LINE, id="delivered")],
)
@pytest.mark.parametrize(
    ("error", "reason"),
    [
        pytest.param("authentication_failed", "認証に失敗した", id="authentication"),
        pytest.param("unknown", "API のエラーで応答が停止した: unknown", id="unknown"),
        pytest.param("new_error", "API のエラーで応答が停止した: new_error", id="not-listed"),
    ],
)
def test_error_when_user_action_required(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    error: str,
    reason: str,
    thread_ids: list[str],
    line: str,
) -> None:
    """再開の対象でない種類は入力せず、エラーの種類に応じた理由を 1 件のみ通知する（異常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    _deliver(watched, make_thread, write_threads, *thread_ids)
    failed_at = _fail(watched, error=error)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    elapsed = time.monotonic() - failed_at
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert elapsed >= STALL_SEC
    assert watched.claude.events() == []
    assert first_lines(webhook) == [line.format(reason=reason)]


@pytest.mark.parametrize(
    ("view", "recorded", "reason"),
    [
        pytest.param(PaneView(typed="あとで書く"), "draft", "入力欄に書きかけの文がある", id="draft"),
        pytest.param(PaneView(panel_depth=1), "dialog", "入力できない画面が開いている", id="panel"),
    ],
)
def test_error_when_input_blocked(
    session_world: SessionWorld, webhook: FakeWebhook, view: PaneView, recorded: str, reason: str
) -> None:
    """入力できない間は理由を 1 件のみ通知し、解消した後に再開する（異常系）。"""
    # 準備
    watched = _start(session_world, webhook, view)
    _fail(watched)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), watched.failure()["notifications"], first_lines(webhook))
    watched.claude.show(ENDLESS)
    watched.wait_notices(1)
    wait_until(lambda: _resume_count(watched) == 1)
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert during == ([], [{"reason": recorded}], [WORK_LINE.format(reason=reason)])
    assert watched.claude.events() == RESUMED
    assert watched.failure()["notifications"] == []
    assert _resume_count(watched) == 1
    assert first_lines(webhook) == [WORK_LINE.format(reason=reason)]


def test_error_when_input_failed(session_world: SessionWorld, webhook: FakeWebhook) -> None:
    """Enter の失敗が続く間は貼り直さずにやり直し、正常に戻った後に確定する（異常系）。"""
    # 準備
    watched = _start(session_world, webhook)
    _fail(watched)
    flag, log = fail_tmux(watched, "send-keys")
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    wait_until(lambda: len(log.read_text(encoding="utf-8").splitlines()) >= MIN_RETRIES)
    during = (watched.claude.events(), _resume_count(watched))
    flag.unlink()
    watched.wait_notices(1)
    wait_until(lambda: _resume_count(watched) == 1)
    time.sleep(RESUME_QUIET_SEC)
    # 検証
    assert during == ([("paste", RESUME_MESSAGE)], 0)
    assert watched.claude.events() == RESUMED
    assert _resume_count(watched) == 1
    assert first_lines(webhook) == [WORK_LINE.format(reason="端末へ入力できない")]
