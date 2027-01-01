"""動いていないセッションの見回り（取り込んでいない送信の通知の入力のやり直しと、動かせないことの通知）の結合テスト。"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

from json_values import as_dict
from session_fixtures import FIRST_INPUT, SessionWorld, wait_until
from workspace_fixtures import PORT_ENV, RECORD_DIR, write_yaml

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
from .permission_dialog_helpers import JudgeMock, bash_dialog
from .response_helpers import CRON, INTERRUPT, STOP, TASK, read_first_message, read_response
from .test_work_done_notify import NO_SEND_WAIT_SEC, FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from workspace_fixtures import (
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        McpServer,
        WriteComments,
        WriteThreads,
    )

# 通知を受けた後に、取り込みを終えるまで応答を続ける秒数
ANSWER_SEC = 3.0

# 応答の始まりを待つ上限を確認するテストの、上限の秒数と、上限の前に入力をやり直さないことを確認するまでの秒数
# （どちらも、到達を確認する上限の 10 秒と、動いていないと判定するまでの時間の合計より長くする）
LONG_START_TIMEOUT_SEC = 20.0
START_QUIET_SEC = 14.0

# 到達を確認できないテストの、動いていないと判定するまでの秒数（到達を確認する上限の 10 秒より長くする）
LONG_STALL_SEC = 11.0

# 応答の始まりと終わりを、見回りの間隔より短い時間で起こすテストの、見回る間隔と、判定するまでの秒数
SLOW_INTERVAL_SEC = 3.0
SLOW_STALL_SEC = 4.0

# シェルの完了の通知
TASK_NOTICE = "<task-notification>\n<task-id>T1</task-id>\n<status>completed</status>\n</task-notification>"

# 案を送信した日時と、取り込んだ日時
CHOSEN_AT = "2026-12-27T04:23:00+00:00"
TAKEN_AT = "2026-12-27T05:00:00+00:00"

# 通知の件数の行
ONE_COMMENT = "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"
TWO_COMMENTS = "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。"
ONE_CHOICE = "[mindstella] ユーザーからの案の選択が 1 件届きました。再読み込みしてください。"

# 動かせないことの通知の本文の 1 行目
BLOCKED_LINE = "家計簿: 送信したコメントを処理できません（{reason}）"
START_BLOCKED_LINE = "家計簿: 起動後の作業を始められません（端末へ入力できない）"

# 通知を受けると応答する、空の入力欄
ANSWERING = PaneView(answer="respond", answer_sec=ANSWER_SEC)

# 起動メッセージが入力欄に残っていて、確定すると応答する画面
FIRST_REMAINS = PaneView(typed=FIRST_INPUT, answer="respond", answer_sec=ANSWER_SEC)

@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


def test_normal(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
) -> None:
    """確定されずに残った通知を、Enter のみで確定する（正常系）。"""
    # 準備
    view = PaneView(typed=ONE_COMMENT, answer="respond", answer_sec=ANSWER_SEC)
    watched = start_watched(session_world, webhook, view)
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    watched.wait_notices(1)
    recorded = watched.record_file.exists()
    write_threads(watched.folder, make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT)))
    wait_until(lambda: not watched.record_file.exists())
    # 検証
    assert recorded is True
    assert watched.claude.events() == [("enter", ONE_COMMENT)]
    assert webhook.requests == []


@pytest.mark.parametrize(
    ("thread_ids", "chosen", "notice"),
    [
        pytest.param(["TH-1"], [], ONE_COMMENT, id="comment"),
        pytest.param([], ["D-1"], ONE_CHOICE, id="choice"),
    ],
)
def test_normal_when_notice_not_entered(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    make_item: MakeItem,
    write_threads: WriteThreads,
    thread_ids: list[str],
    chosen: list[str],
    notice: str,
) -> None:
    """取り込み待ちのスレッドか、利用者が案を選んだ検討事項があれば、件数の通知を入力する（正常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING)
    options = [{"key": "A", "content": "案 A"}]
    decisions = [
        make_item(item_id, options=options, user_choice={"key": "A", "at": CHOSEN_AT}) for item_id in chosen
    ]
    # 実行
    write_yaml(watched.folder / RECORD_DIR / "decisions.yaml", {"items": decisions})
    write_threads(watched.folder, *[make_thread(thread_id) for thread_id in thread_ids])
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert watched.claude.events() == [("paste", notice), ("enter", notice)]


def _begin_response(watched: Watched) -> None:
    """別の作業の応答を始める（応答中の表示は出ている）。"""
    watched.claude.send_hook("prompt-submit")


def _end_response(watched: Watched) -> None:
    """応答を終え、応答中の表示を消す。"""
    watched.claude.send_hook("stop")
    watched.claude.show(ANSWERING)


def _nothing(_watched: Watched) -> None:
    """何も起こさない。"""


@pytest.mark.parametrize(
    ("view", "begin", "end", "before", "quiet_sec"),
    [
        pytest.param(PaneView(working=True), _begin_response, _end_response, 0, QUIET_SEC, id="responding"),
        pytest.param(PaneView(answer="swallow"), _nothing, _nothing, 1, START_QUIET_SEC, id="start-not-received"),
    ],
)
def test_normal_when_responding(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    view: PaneView,
    begin: Callable[[Watched], None],
    end: Callable[[Watched], None],
    before: int,
    quiet_sec: float,
) -> None:
    """応答の途中と、応答の始まりを待つ間は入力しない（正常系）。"""
    # 準備
    watched = start_watched(
        session_world, webhook, view, MINDSTELLA_RESPONSE_START_TIMEOUT=LONG_START_TIMEOUT_SEC
    )
    begin(watched)
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: len(watched.notices()) >= before)
    time.sleep(quiet_sec)
    during = watched.notices()
    end(watched)
    after = watched.wait_notices(before + 1)
    # 検証
    assert during == [ONE_COMMENT] * before
    assert after == [ONE_COMMENT] * (before + 1)


def _dialog_while_responding(watched: Watched) -> None:
    """応答の途中にする。"""
    watched.claude.send_hook("prompt-submit")


def _dialog_after_interrupt(watched: Watched) -> None:
    """届いた通知の応答を利用者が止めた後にする。"""
    watched.write_record("TH-1-1", prompt_id="p1", interrupted="p1")
    watched.write_response(INTERRUPT)


def _dialog_after_failure(watched: Watched) -> None:
    """応答がエラーで終わった後にする。"""
    watched.write_response({"type": "stop_failure", "stop_failure": {"error": "rate_limit"}})


@pytest.mark.parametrize(
    ("begin", "is_responding"),
    [
        pytest.param(_dialog_while_responding, True, id="responding"),
        pytest.param(_dialog_after_interrupt, False, id="interrupted"),
        pytest.param(_dialog_after_failure, False, id="failed"),
    ],
)
def test_normal_when_permission_dialog_open(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    judge: JudgeMock,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    begin: Callable[[Watched], None],
    is_responding: bool,  # noqa: FBT001
) -> None:
    """許可の確認画面が開いている間は入力せず、確認画面が閉じた後に入力する（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(
        session_world, webhook, ANSWERING, MINDSTELLA_PERMISSION_DIALOG_UNANSWERED_TIMEOUT=STALL_SEC
    )
    judge.answer("dangerous", held=True)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    begin(watched)
    # 実行
    watched.claude.show(PaneView(dialogs=(bash_dialog("rm -rf build", watched.folder),)))
    watched.update_session(close_pending=False)
    wait_until(judge.calls)
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests), len(judge.calls()))
    # 検証
    assert during == ([], [], 1)
    # 応答の途中の場合は、確認画面が閉じて応答が終わった後に入力する
    if is_responding:
        _end_response(watched)
        assert watched.wait_notices(1) == [ONE_COMMENT]
        time.sleep(ANSWER_SEC / 2)
        assert watched.notices() == [ONE_COMMENT]


def test_normal_when_end_hook_lost(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """応答中の表示が無い画面が続けば、応答が終わったとして今の作業を取り除き、入力する（正常系）。"""
    # 準備（UserPromptSubmit の後に、Stop のフックが届かない）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.claude.send_hook("prompt-submit")
    session_file = session_world.session_file(watched.claude.workspace_id)
    before = read_response(session_file)["current_work"]
    # 実行
    started = time.monotonic()
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: not as_dict(session_world.read_session(watched.claude.workspace_id))["responding"])
    after = read_response(session_file)["current_work"]
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証（応答が終わったと判定するまでと、動いていないと判定するまでの、2 つの時間が過ぎている）
    [(text, at)] = watched.claude.entered()
    assert text == ONE_COMMENT
    assert at - started >= STALL_SEC * 2
    assert before is not None
    assert after is None
    assert "mindstella.session.end_hook_missed" in watched.server.stderr_text()


@pytest.mark.parametrize(
    ("prompt_id", "interrupted", "claude_session_id", "last_end"),
    [
        pytest.param("p1", "p1", None, STOP, id="same"),
        pytest.param("p1", "p1", "c-old", STOP, id="changed"),
        pytest.param(None, None, None, INTERRUPT, id="last-end"),
    ],
)
def test_normal_when_interrupted(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    prompt_id: str | None,
    interrupted: str | None,
    claude_session_id: str | None,
    last_end: dict[str, object],
) -> None:
    """届いた通知の応答を利用者が止めた後は、会話の ID が変わっても、新規の送信まで入力しない（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record(
        "TH-1-1", prompt_id=prompt_id, interrupted=interrupted, claude_session_id=claude_session_id
    )
    watched.write_response(last_end)
    watched.update_session(close_pending=False)
    # 実行
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests))
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    after = watched.wait_notices(1)
    # 検証
    assert during == ([], [])
    assert after == [TWO_COMMENTS]


@pytest.mark.parametrize(
    ("tasks", "crons"),
    [pytest.param((TASK,), (), id="task"), pytest.param((), (CRON,), id="cron")],
)
def test_normal_when_background_waiting(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    tasks: tuple[dict[str, object], ...],
    crons: tuple[dict[str, object], ...],
) -> None:
    """待っている作業がある間は入力も通知もせず、新規の送信は入力する（正常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", prompt_id="p1")
    watched.write_response(STOP, tasks=tasks, crons=crons)
    watched.update_session(close_pending=False)
    # 実行
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests), watched.reasons())
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert during == ([], [], [])
    assert watched.notices() == [TWO_COMMENTS]


def test_normal_when_response_starts_after_stop(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
) -> None:
    """待っている作業が空の終了の後でも、判定するまでの時間の内に応答が始まれば通知しない（正常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING, MINDSTELLA_INPUT_STALL_TIMEOUT=SLOW_STALL_SEC)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", prompt_id="p1")
    watched.write_response(STOP)
    watched.update_session(close_pending=False)
    # 実行（完了の通知の応答を始め、判定するまでの時間を過ぎてから取り込む）
    watched.claude.send_hook("prompt-submit", prompt=TASK_NOTICE, prompt_id="p2")
    watched.claude.show(PaneView(working=True))
    time.sleep(SLOW_STALL_SEC + 1.5)
    write_threads(watched.folder, make_thread("TH-1", make_post("TH-1-1", read=True, taken=TAKEN_AT)))
    wait_until(lambda: not watched.record_file.exists())
    # 検証
    assert watched.claude.events() == []
    assert webhook.requests == []


def test_normal_when_short_response_ends_after_wait(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """見回りが応答の途中を観測しなくても、応答の終了から測定し直し、直後には通知しない（正常系）。"""
    # 準備（バックグラウンド待ちのまま、判定するまでの時間が過ぎている）
    watched = start_watched(
        session_world,
        webhook,
        ANSWERING,
        MINDSTELLA_INPUT_WATCH_INTERVAL=SLOW_INTERVAL_SEC,
        MINDSTELLA_INPUT_STALL_TIMEOUT=SLOW_STALL_SEC,
    )
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", prompt_id="p1")
    watched.write_response(STOP, tasks=(TASK,))
    watched.update_session(close_pending=False)
    time.sleep(SLOW_STALL_SEC + SLOW_INTERVAL_SEC * 2)
    before = list(webhook.requests)
    # 実行（完了の通知の応答を、すぐに終える）
    watched.claude.send_hook("prompt-submit", prompt=TASK_NOTICE, prompt_id="p2")
    ended = time.monotonic()
    watched.claude.send_hook("stop")
    wait_until(lambda: webhook.requests)
    elapsed = time.monotonic() - ended
    time.sleep(SLOW_INTERVAL_SEC * 2)
    # 検証
    assert before == []
    assert elapsed >= SLOW_STALL_SEC
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="コメントを取り込まずに応答を終えた")]
    assert watched.claude.events() == []


@pytest.mark.parametrize(
    ("thread_ids", "close_pending", "record_kept"),
    [
        pytest.param([], False, False, id="no-sends"),
        pytest.param(["TH-1"], True, True, id="close-pending"),
    ],
)
def test_normal_when_nothing_to_do(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    thread_ids: list[str],
    *,
    close_pending: bool,
    record_kept: bool,
) -> None:
    """取り込んでいない送信が無いか、クローズ待ちなら入力しない（正常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, *[make_thread(thread_id) for thread_id in thread_ids])
    watched.write_record("TH-1-1")
    # 実行
    watched.update_session(close_pending=close_pending)
    time.sleep(QUIET_SEC)
    # 検証
    assert watched.claude.events() == []
    assert watched.record_file.exists() is record_kept


def test_error_when_draft_in_input(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """入力せずに 1 件だけ通知し、消えたら入力する（異常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, PaneView(typed="あとで書く"))
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), watched.record()["notifications"])
    watched.claude.show(ANSWERING)
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert during == ([], [{"reason": "draft"}])
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="入力欄に書きかけの文がある")]
    assert watched.claude.events() == [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert watched.record()["notifications"] == []


def _wait_background(watched: Watched) -> None:
    """届いた通知の応答を終え、バックグラウンドタスク 1 件を待つ状態にする。"""
    watched.write_record("TH-1-1", prompt_id="p1")
    watched.write_response(STOP, tasks=(TASK,))


@pytest.mark.parametrize(
    "begin",
    [
        pytest.param(_nothing, id="idle"),
        pytest.param(_begin_response, id="responding"),
        pytest.param(_wait_background, id="background"),
    ],
)
def test_error_when_dialog_open(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    begin: Callable[[Watched], None],
) -> None:
    """応答の途中かによらず、選択を待つ画面へは入力せず、再起動をまたいで 1 件だけ通知する（異常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, PaneView(selection=True))
    watched.update_session(close_pending=True)
    begin(watched)
    write_threads(watched.folder, make_thread("TH-1"))
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    watched.server.stop()
    session_world.start({**watched.env, PORT_ENV: str(session_world.port)})
    time.sleep(QUIET_SEC)
    # 検証
    assert watched.claude.events() == []
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="入力できない画面が開いている")]


def test_error_when_reply_missing(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """届いた通知は再入力せずに 1 件のみ通知し、新規の送信で再開する（異常系）。"""
    # 準備（通知に応答しても、スレッドを取り込まない）
    watched = start_watched(session_world, webhook, PaneView(answer="respond"))
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = (watched.notices(), watched.reasons())
    watched.claude.show(ANSWERING)
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    after = watched.wait_notices(2)
    # 検証
    assert during == ([ONE_COMMENT], ["reply_missing"])
    assert after == [ONE_COMMENT, TWO_COMMENTS]
    assert watched.reasons() == []
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="コメントを取り込まずに応答を終えた")]


def _delete_response(watched: Watched) -> None:
    """応答の記録を削除する。"""
    watched.response_path.unlink()


def _write_no_end(watched: Watched) -> None:
    """応答の終わりの無い記録にする。"""
    watched.write_response(None)


def _write_other_session(watched: Watched) -> None:
    """前の MindStella のセッションの記録にする。"""
    watched.write_response(STOP, tasks=(TASK,), session_id="S-ffffffffffff")


@pytest.mark.parametrize(
    "lose",
    [
        pytest.param(_delete_response, id="no-file"),
        pytest.param(_write_no_end, id="no-end"),
        pytest.param(_write_other_session, id="other-session"),
    ],
)
def test_error_when_unidentified(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    lose: Callable[[Watched], None],
) -> None:
    """入力も Discord への通知もせず、記録とログのみを 1 回残す（異常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", prompt_id="p1")
    lose(watched)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: watched.reasons())
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests), watched.reasons())
    logs = watched.server.stderr_text().count("mindstella.input_watch.blocked")
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    after = watched.wait_notices(1)
    # 検証
    assert during == ([], [], ["unidentified"])
    assert logs == 1
    assert after == [TWO_COMMENTS]
    assert watched.reasons() == []


def test_error_when_input_failed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """失敗が続く間は上限なしでやり直し、1 件だけ通知する（異常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, ANSWERING)
    flag, log = fail_tmux(watched, "load-buffer")
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    wait_until(lambda: len(log.read_text(encoding="utf-8").splitlines()) >= MIN_RETRIES)
    during = watched.claude.events()
    flag.unlink()
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert during == []
    assert watched.claude.events() == [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="端末へ入力できない")]


def test_error_when_webhook_not_configured(
    session_world: SessionWorld, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """通知を送信せず、理由をログに 1 回だけ記録する（異常系）。"""
    # 準備
    watched = start_watched(session_world, None, PaneView(selection=True))
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: _blocked_logs(watched.server))
    time.sleep(QUIET_SEC)
    logs = _blocked_logs(watched.server)
    watched.claude.show(ANSWERING)
    after = watched.wait_notices(1)
    # 検証
    assert len(logs) == 1
    assert "dialog" in logs[0]
    # 見回りが続いている
    assert after == [ONE_COMMENT]


def _blocked_logs(server: McpServer) -> list[str]:
    """標準エラーの、動かせないことを通知しなかった行。"""
    return [line for line in server.stderr_text().splitlines() if "動かせないことを通知しない" in line]


def test_error_when_records_unreadable(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """1 つのワークスペースの記録を参照できなくても、次のワークスペースを見回る（異常系）。"""
    # 準備（ID の一覧の先頭が、記録の壊れたワークスペースになる）
    watched = start_watched(session_world, webhook, ANSWERING, broken="壊れた記録")
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert watched.claude.events() == [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert "mindstella.input_watch.failed" in watched.server.stderr_text()


def test_normal_when_interrupted_while_queued(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """通知の応答が始まる前に利用者が前の応答を止めた場合は、割り込みで止めたとみなさず、取り込まれなければ理由を通知する（正常系）。"""
    # 準備（別の作業の応答 p0 の途中に送信した通知が、待ち行列に入る）
    watched = start_watched(session_world, webhook, PaneView(working=True, answer="queue"))
    claude = watched.claude
    claude.send_hook("prompt-submit", prompt_id="p0")
    entered = _send_comment(watched, make_comment, write_comments)
    # 待ち行列に入った時点で、UserPromptSubmit が実行中の応答の ID で届く（通知が届いたことの記録に使用される）
    claude.send_hook("prompt-submit", prompt_id="p0")
    # 実行（応答 p0 を止めると、待ち行列の通知の応答 p1 が、始まりのフックが届かずに始まる）
    claude.send_hook("interrupt", source="user", reason="stop", prompt_id="p0")
    claude.append_transcript(
        {
            "type": "user",
            "cwd": str(watched.folder.resolve()),
            "promptId": "p1",
            "message": {"role": "user", "content": ONE_COMMENT},
        }
    )
    time.sleep(QUIET_SEC)
    during = (watched.notices(), list(webhook.requests))
    claude.send_hook("stop", background_tasks=[], session_crons=[], stop_hook_active=True)
    claude.show(ANSWERING)
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    # 検証
    assert entered is True
    assert during == ([ONE_COMMENT], [])
    assert watched.notices() == [ONE_COMMENT]
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="コメントを取り込まずに応答を終えた")]


def test_error_when_delivery_unconfirmed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """Enter は送信できたが会話の記録に入らない場合は、間隔を空けてやり直し、続けば 1 件だけ通知する（異常系）。"""
    # 準備
    watched = start_watched(
        session_world,
        webhook,
        PaneView(answer="swallow"),
        MINDSTELLA_INPUT_STALL_TIMEOUT=LONG_STALL_SEC,
    )
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests, timeout=120)
    time.sleep(NO_SEND_WAIT_SEC)
    # 検証
    entered = watched.claude.entered()
    assert [text for text, _at in entered[:2]] == [ONE_COMMENT, ONE_COMMENT]
    assert entered[1][1] - entered[0][1] >= LONG_STALL_SEC
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="端末へ入力できない")]


@pytest.mark.parametrize(
    ("interrupted", "notified"),
    [
        pytest.param("p1", (), id="interrupted"),
        pytest.param(None, ("reply_missing",), id="reply-missing"),
    ],
)
def test_normal_when_sent_with_draft_after_interrupt(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    make_comment: MakeComment,
    write_threads: WriteThreads,
    write_comments: WriteComments,
    interrupted: str | None,
    notified: tuple[str, ...],
) -> None:
    """割り込みで止めた後、書きかけの文がある間に届いた送信も、文が消えた後に入力する（正常系）。"""
    # 準備
    watched = start_watched(session_world, webhook, PaneView(typed="あとで書く"))
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", prompt_id="p1", interrupted=interrupted, notified=notified)
    watched.update_session(close_pending=False)
    # 実行
    entered = _send_comment(watched, make_comment, write_comments)
    record, reasons = watched.record(), watched.reasons()
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = watched.claude.events()
    watched.claude.show(ANSWERING)
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert entered is False
    assert record["last_interrupt"] is None
    assert "reply_missing" not in reasons
    assert during == []
    assert first_lines(webhook) == [BLOCKED_LINE.format(reason="入力欄に書きかけの文がある")]
    assert watched.claude.events() == [("paste", TWO_COMMENTS), ("enter", TWO_COMMENTS)]


def _send_comment(
    watched: Watched, make_comment: MakeComment, write_comments: WriteComments
) -> object:
    """向けた項目の無いコメント C-1 をレビュー中に溜め、まとめて送信して、応答の `entered` を返却する。"""
    comment = make_comment("C-1", body="全体に目を通した")
    del comment["target"]
    write_comments(watched.folder, comment)
    status, body = watched.world.api(
        "POST", f"/w/{watched.claude.workspace_id}/api/comments/send", {"ids": ["C-1"]}
    )
    assert status == 201, body
    return body["entered"]


@pytest.mark.parametrize(
    ("thread_ids", "events"),
    [
        pytest.param([], [("enter", FIRST_INPUT)], id="no-sends"),
        pytest.param(
            ["TH-1"], [("enter", FIRST_INPUT), ("paste", ONE_COMMENT), ("enter", ONE_COMMENT)], id="send"
        ),
    ],
)
def test_normal_when_first_message_remains(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    make_post: MakePost,
    write_threads: WriteThreads,
    thread_ids: list[str],
    events: list[tuple[str, str]],
) -> None:
    """残った起動メッセージを Enter のみで確定し、送信があれば続けて通知を入力する（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, *[make_thread(thread_id) for thread_id in thread_ids])
    watched.write_first_message("pending")
    watched.claude.show(FIRST_REMAINS)
    # 実行（通知を受けた後に、スレッドを取り込む）
    started = time.monotonic()
    watched.update_session(close_pending=False)
    wait_until(lambda: len(watched.claude.events()) >= len(events))
    taken = [
        make_thread(thread_id, make_post(f"{thread_id}-1", read=True, taken=TAKEN_AT)) for thread_id in thread_ids
    ]
    write_threads(watched.folder, *taken)
    time.sleep(ANSWER_SEC + QUIET_SEC)
    # 検証
    assert watched.claude.events() == events
    assert watched.claude.entered()[0][1] - started >= STALL_SEC
    assert watched.first_status() == "delivered"
    assert webhook.requests == []


def test_normal_when_resume_message_remains(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """残った再開の文を Enter のみで確定し、応答が終わった後に件数の通知を入力する（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(
        session_world, webhook, PaneView(typed=RESUME_MESSAGE, answer="respond", answer_sec=ANSWER_SEC)
    )
    watched.update_session(close_pending=True)
    watched.claude.send_hook("stop-failure", error="server_error")
    write_threads(watched.folder, make_thread("TH-1"))
    # 実行
    watched.update_session(close_pending=False)
    watched.wait_notices(2)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert watched.claude.events() == [("enter", RESUME_MESSAGE), ("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert watched.claude.stopped()[0] <= watched.claude.entered()[1][1]
    assert webhook.requests == []


def _hide_screen(watched: Watched) -> None:
    """見回りが画面を参照できないようにする。"""
    fail_tmux(watched, "capture-pane")


def _restore_screen(watched: Watched) -> None:
    """新規の送信を見回りが見つけた後に、画面を参照できるように戻す。"""
    wait_until(lambda: watched.first_status() == "pending")
    (watched.world.record_dir / "fail-tmux").unlink()


@pytest.mark.parametrize(
    ("status", "view", "hide", "restore", "stopped_status", "resumed"),
    [
        pytest.param(
            "delivered", FIRST_REMAINS, _nothing, _nothing, "interrupted", [("enter", FIRST_INPUT)], id="delivered"
        ),
        pytest.param(
            "interrupted", FIRST_REMAINS, _nothing, _nothing, "interrupted", [("enter", FIRST_INPUT)], id="interrupted"
        ),
        pytest.param(
            "interrupted",
            ANSWERING,
            _nothing,
            _nothing,
            "interrupted",
            [("paste", TWO_COMMENTS), ("enter", TWO_COMMENTS)],
            id="empty-input",
        ),
        pytest.param(None, FIRST_REMAINS, _nothing, _nothing, None, [("enter", FIRST_INPUT)], id="no-record"),
        pytest.param(
            "interrupted",
            FIRST_REMAINS,
            _hide_screen,
            _restore_screen,
            "interrupted",
            [("enter", FIRST_INPUT)],
            id="screen-unreadable",
        ),
    ],
)
def test_normal_when_first_message_interrupted(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    status: str | None,
    view: PaneView,
    hide: Callable[[Watched], None],
    restore: Callable[[Watched], None],
    stopped_status: str | None,
    resumed: list[tuple[str, str]],
) -> None:
    """割り込みの前の送信があっても入力せず、新規の送信が届いた後に再開する（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record("TH-1-1", delivered=False)
    watched.write_first_message(status)
    watched.claude.show(view)
    hide(watched)
    # 実行
    watched.update_session(close_pending=False)
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests), watched.first_status())
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    restore(watched)
    watched.wait_notices(1)
    # 検証
    assert during == ([], [], stopped_status)
    assert watched.claude.events() == resumed


@pytest.mark.parametrize(
    "typed",
    [pytest.param(f"{FIRST_INPUT}確認中", id="after-first-message"), pytest.param("確認中", id="only-user-text")],
)
def test_normal_when_user_text_without_send(
    session_world: SessionWorld, webhook: FakeWebhook, typed: str
) -> None:
    """送信が無く、入力欄に利用者の文があれば、入力も確定も通知もしない（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    watched.write_first_message("pending")
    watched.claude.show(PaneView(typed=typed, answer="respond"))
    # 実行
    watched.update_session(close_pending=False)
    time.sleep(QUIET_SEC)
    # 検証
    assert watched.claude.events() == []
    assert watched.first_status() == "pending"
    assert webhook.requests == []


def test_error_when_first_message_not_confirmed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """起動メッセージを確定できない間はやり直し、送信が届いた後も含めて 1 件だけ通知する（異常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    watched.write_first_message("pending")
    watched.claude.show(FIRST_REMAINS)
    flag, log = fail_tmux(watched, "send-keys")
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: webhook.requests)
    wait_until(lambda: len(log.read_text(encoding="utf-8").splitlines()) >= MIN_RETRIES)
    write_threads(watched.folder, make_thread("TH-1"))
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), first_lines(webhook))
    flag.unlink()
    watched.wait_notices(1)
    wait_until(lambda: watched.first_status() == "delivered")
    # 検証
    assert during == ([], [START_BLOCKED_LINE])
    assert watched.claude.events() == [("enter", FIRST_INPUT)]
    assert read_first_message(watched.session_path)["notifications"] == []
    assert first_lines(webhook) == [START_BLOCKED_LINE]


def test_normal_when_first_message_interrupt_lost(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """起動メッセージの直後の割り込みが届かなくても、止めた応答を新規の送信まで再開しない（正常系）。"""
    # 準備（起動メッセージが届いた後に利用者が止めて、入力欄に戻っている。割り込みのフックは届かない）
    watched = start_watched(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True, responding=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.record_file.unlink(missing_ok=True)
    watched.write_first_message("pending")
    watched.claude.send_hook("prompt-submit", prompt=FIRST_INPUT, prompt_id="p1")
    watched.claude.show(FIRST_REMAINS)
    # 実行
    watched.update_session(close_pending=False)
    wait_until(lambda: watched.first_status() == "interrupted")
    time.sleep(QUIET_SEC)
    during = (watched.claude.events(), list(webhook.requests), watched.first_status())
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    watched.wait_notices(1)
    # 検証
    assert during == ([], [], "interrupted")
    assert watched.claude.events() == [("enter", FIRST_INPUT)]
