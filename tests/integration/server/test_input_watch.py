"""動いていないセッションの見回り（取り込んでいない送信の通知の入力のやり直しと、動かせないことの通知）の結合テスト。"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

import pytest

from json_values import as_dict
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import PORT_ENV, RECORD_DIR, write_yaml

from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .test_work_done_notify import NO_SEND_WAIT_SEC, WEBHOOK_FILE_ENV, FakeWebhook

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from workspace_fixtures import (
        MakeComment,
        MakeItem,
        MakePost,
        MakeThread,
        McpServer,
        WriteComments,
        WriteThreads,
    )

# 見回る間隔・動いていないと判定するまでの時間・応答の始まりを待つ上限（秒。テストで短くする）
INTERVAL_SEC = 0.2
STALL_SEC = 1.5
START_TIMEOUT_SEC = 1.0

# 判定するまでの時間を過ぎても入力しないことを確認するときに待つ秒数
QUIET_SEC = STALL_SEC + 1.5

# 通知を受けた後に、取り込みを終えるまで応答を続ける秒数
ANSWER_SEC = 3.0

# 応答の始まりを待つ上限を確認するテストの、上限の秒数
LONG_START_TIMEOUT_SEC = 5.0

# 到達を確認できないテストの、動いていないと判定するまでの秒数（到達を確認する上限の 10 秒より長くする）
LONG_STALL_SEC = 11.0

# 取り込まれない通知を入力する回数
NOT_TAKEN_LIMIT = 3

# 案を送信した日時と、取り込んだ日時
CHOSEN_AT = "2026-12-27T04:23:00+00:00"
TAKEN_AT = "2026-12-27T05:00:00+00:00"

# 通知の件数の行
ONE_COMMENT = "[mindstella] ユーザーからのコメントが 1 件届きました。再読み込みしてください。"
TWO_COMMENTS = "[mindstella] ユーザーからのコメントが 2 件届きました。再読み込みしてください。"
ONE_CHOICE = "[mindstella] ユーザーからの案の選択が 1 件届きました。再読み込みしてください。"

# 動かせないことの通知の本文の 1 行目
BLOCKED_LINE = "家計簿: 送信したコメントを処理できません（{reason}）"

# 通知を受けると応答する、空の入力欄
ANSWERING = PaneView(answer="respond", answer_sec=ANSWER_SEC)

# 合図のファイルがある間、`load-buffer` を記録して失敗させる tmux
FAILING_TMUX = """#!/bin/sh
unset TMUX TMUX_PANE
case " $* " in
  *" load-buffer "*) if [ -e {flag} ]; then echo tried >> {log}; exit 1; fi ;;
esac
exec {tmux} -u "$@"
"""


@pytest.fixture
def webhook() -> Iterator[FakeWebhook]:
    """200 を返却する Webhook の Mock を起動し、テストの後で閉じる。"""
    fake = FakeWebhook()
    fake.start()
    yield fake
    fake.close()


@dataclass
class _Watched:
    """見回る対象の MindStella のセッションと、常駐サーバー。"""

    world: SessionWorld
    claude: PaneClaude
    server: McpServer
    env: dict[str, str]

    @property
    def folder(self) -> Path:
        """ワークスペースのフォルダ。"""
        return self.world.folder()

    @property
    def record_file(self) -> Path:
        """入力の状況のファイル。"""
        return self.world.session_file(self.claude.workspace_id).with_name("input-watch.json")

    def record(self) -> dict[str, object]:
        """入力の状況を読み込む（置き換えの途中の中身は参照しない）。"""
        return as_dict(cast("object", json.loads(self.record_file.read_text(encoding="utf-8"))))

    def update_session(self, **values: object) -> None:
        """session.json の値を書き換える（見回りが書き込みかけの中身を参照しないよう置き換える）。"""
        session = self.world.read_session(self.claude.workspace_id)
        assert session is not None
        _replace_json(self.world.session_file(self.claude.workspace_id), {**session, **values})

    def write_record(
        self,
        *sends: str,
        prompt_id: str | None = None,
        interrupted: str | None = None,
        count: int = 0,
        notified: tuple[str, ...] = (),
        claude_session_id: str | None = None,
    ) -> None:
        """通知が届いた後の入力の状況を書き込む。claude_session_id を省くと、今の会話の ID にする。"""
        session = self.world.read_session(self.claude.workspace_id)
        assert session is not None
        record: dict[str, object] = {
            "session": self.claude.session_id,
            "last_input": {
                "claude_session_id": claude_session_id or session["claude_session_id"],
                "sends": [{"type": "comment", "comment": {"id": post_id}} for post_id in sends],
                "newlines": 0,
                "delivered": True,
                "prompt_id": prompt_id,
            },
            "last_interrupt": None if interrupted is None else {"prompt_id": interrupted},
            "not_taken": {"count": count},
            "notifications": [{"reason": reason} for reason in notified],
        }
        _replace_json(self.record_file, record)

    def notices(self) -> list[str]:
        """確定した入力の文字列。"""
        return [text for text, _at in self.claude.entered()]

    def wait_notices(self, count: int) -> list[str]:
        """確定した入力が count 件になるまで待って返却する。"""
        wait_until(lambda: len(self.notices()) >= count)
        return self.notices()


def _replace_json(path: Path, value: dict[str, object]) -> None:
    """一時ファイルに書き込んでから、JSON のファイルを置き換える。"""
    waiting = path.with_name(f"{path.name}.writing")
    waiting.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(waiting, path)


def _start(
    world: SessionWorld,
    webhook: FakeWebhook | None,
    view: PaneView,
    *,
    broken: str | None = None,
    **extra_env: float,
) -> _Watched:
    """見回りの値を短くした常駐サーバーで MindStella のセッションを起動し、最初の入力に応答し終えた後に view の画面を出す。

    broken があれば、その名前の、`threads.yaml` が壊れた起動中のワークスペースを先に作る。
    """
    install_screen_claude(world, FIRST_ANSWER_VIEW)
    env = {
        "CLAUDE_CONFIG_DIR": str(world.root / "account"),
        "MINDSTELLA_INPUT_WATCH_INTERVAL": str(INTERVAL_SEC),
        "MINDSTELLA_INPUT_STALL_TIMEOUT": str(STALL_SEC),
        "MINDSTELLA_RESPONSE_START_TIMEOUT": str(START_TIMEOUT_SEC),
        **{name: str(value) for name, value in extra_env.items()},
    }
    # Webhook の設定を使用するテスト
    if webhook is not None:
        path = world.root / "webhook.ini"
        path.write_text(f"{webhook.url}\n", encoding="utf-8")
        env[WEBHOOK_FILE_ENV] = str(path)
    server = world.start(env)
    if broken is not None:
        workspace_id = str(world.create_workspace(broken)["id"])
        (world.folder(broken) / RECORD_DIR / "threads.yaml").write_text("items: [", encoding="utf-8")
        world.write_session(workspace_id)
    claude = start_answering_claude(world, "家計簿", view)
    return _Watched(world=world, claude=claude, server=server, env=env)


def _first_lines(webhook: FakeWebhook) -> list[str]:
    """Webhook が受けた本文の 1 行目。"""
    return [str(as_dict(request["body"])["content"]).split("\n")[0] for request in webhook.requests]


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
    watched = _start(session_world, webhook, view)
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
    watched = _start(session_world, webhook, ANSWERING)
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


def _begin_response(watched: _Watched) -> None:
    """別の作業の応答を始める（応答中の表示は出ている）。"""
    watched.claude.send_hook("prompt-submit")


def _end_response(watched: _Watched) -> None:
    """応答を終え、応答中の表示を消す。"""
    watched.claude.send_hook("stop")
    watched.claude.show(ANSWERING)


def _nothing(_watched: _Watched) -> None:
    """何も起こさない。"""


@pytest.mark.parametrize(
    ("view", "begin", "end", "before"),
    [
        pytest.param(PaneView(working=True), _begin_response, _end_response, 0, id="responding"),
        pytest.param(PaneView(answer="record"), _nothing, _nothing, 1, id="start-not-received"),
    ],
)
def test_normal_when_responding(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    view: PaneView,
    begin: Callable[[_Watched], None],
    end: Callable[[_Watched], None],
    before: int,
) -> None:
    """応答の途中と、応答の始まりを待つ間は入力しない（正常系）。"""
    # 準備
    watched = _start(
        session_world, webhook, view, MINDSTELLA_RESPONSE_START_TIMEOUT=LONG_START_TIMEOUT_SEC
    )
    begin(watched)
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: len(watched.notices()) >= before)
    time.sleep(QUIET_SEC)
    during = watched.notices()
    end(watched)
    after = watched.wait_notices(before + 1)
    # 検証
    assert during == [ONE_COMMENT] * before
    assert after == [ONE_COMMENT] * (before + 1)


def test_normal_when_end_hook_lost(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """応答中の表示が無い画面が続けば、応答が終わったとして入力する（正常系）。"""
    # 準備（UserPromptSubmit の後に、Stop のフックが届かない）
    watched = _start(session_world, webhook, ANSWERING)
    watched.claude.send_hook("prompt-submit")
    # 実行
    started = time.monotonic()
    write_threads(watched.folder, make_thread("TH-1"))
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証（応答が終わったと判定するまでと、動いていないと判定するまでの、2 つの時間が過ぎている）
    [(text, at)] = watched.claude.entered()
    assert text == ONE_COMMENT
    assert at - started >= STALL_SEC * 2
    assert "mindstella.session.end_hook_missed" in watched.server.stderr_text()


@pytest.mark.parametrize(
    "claude_session_id", [pytest.param(None, id="same"), pytest.param("c-old", id="changed")]
)
def test_normal_when_interrupted(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    claude_session_id: str | None,
) -> None:
    """届いた通知の応答を利用者が止めた後は、会話の ID が変わっても、新規の送信まで入力しない（正常系）。"""
    # 準備（書き込み終えるまで、見回りの対象から外す）
    watched = _start(session_world, webhook, ANSWERING)
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record(
        "TH-1-1", prompt_id="p1", interrupted="p1", claude_session_id=claude_session_id
    )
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
    watched = _start(session_world, webhook, ANSWERING)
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
    watched = _start(session_world, webhook, PaneView(typed="あとで書く"))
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
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="入力欄に書きかけの文がある")]
    assert watched.claude.events() == [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert watched.record()["notifications"] == []


@pytest.mark.parametrize(
    "begin", [pytest.param(_nothing, id="idle"), pytest.param(_begin_response, id="responding")]
)
def test_error_when_dialog_open(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
    begin: Callable[[_Watched], None],
) -> None:
    """応答の途中かによらず、選択を待つ画面へは入力せず、再起動をまたいで 1 件だけ通知する（異常系）。"""
    # 準備
    watched = _start(session_world, webhook, PaneView(selection=True))
    begin(watched)
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    watched.server.stop()
    session_world.start({**watched.env, PORT_ENV: str(session_world.port)})
    time.sleep(QUIET_SEC)
    # 検証
    assert watched.claude.events() == []
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="入力できない画面が開いている")]


def test_error_when_not_taken(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """上限の回数で停止して 1 件だけ通知し、新規の送信で再開する（異常系）。"""
    # 準備（通知に応答しても、スレッドを取り込まない）
    watched = _start(session_world, webhook, PaneView(answer="respond"))
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = watched.notices()
    watched.claude.show(ANSWERING)
    write_threads(watched.folder, make_thread("TH-1"), make_thread("TH-2"))
    after = watched.wait_notices(NOT_TAKEN_LIMIT + 1)
    # 検証
    assert during == [ONE_COMMENT] * NOT_TAKEN_LIMIT
    assert after == [*during, TWO_COMMENTS]
    assert watched.record()["not_taken"] == {"count": 0}
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="入力してもコメントを取り込まない")]


def test_error_when_input_failed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """失敗が続く間は上限なしでやり直し、1 件だけ通知する（異常系）。"""
    # 準備
    world = session_world
    watched = _start(world, webhook, ANSWERING)
    flag = world.record_dir / "fail-load-buffer"
    log = world.record_dir / "load-buffer.log"
    flag.touch()
    (world.tools_dir / "tmux").write_text(
        FAILING_TMUX.format(flag=flag, log=log, tmux=world.real_tmux), encoding="utf-8"
    )
    # 実行
    write_threads(watched.folder, make_thread("TH-1"))
    wait_until(lambda: webhook.requests)
    wait_until(lambda: len(log.read_text(encoding="utf-8").splitlines()) > NOT_TAKEN_LIMIT)
    during = watched.claude.events()
    flag.unlink()
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert during == []
    assert watched.claude.events() == [("paste", ONE_COMMENT), ("enter", ONE_COMMENT)]
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="端末へ入力できない")]


def test_error_when_webhook_not_configured(
    session_world: SessionWorld, make_thread: MakeThread, write_threads: WriteThreads
) -> None:
    """通知を送信せず、理由をログに 1 回だけ記録する（異常系）。"""
    # 準備
    watched = _start(session_world, None, PaneView(selection=True))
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
    watched = _start(session_world, webhook, ANSWERING, broken="壊れた記録")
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
    """通知の応答が始まる前に利用者が前の応答を止めた場合は、割り込みで止めたとみなさず、取り込まれなければやり直す（正常系）。"""
    # 準備（別の作業の応答 p0 の途中に送信した通知が、待ち行列に入る）
    watched = _start(session_world, webhook, PaneView(working=True, answer="queue"))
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
    during = watched.notices()
    claude.send_hook("stop")
    claude.show(ANSWERING)
    after = watched.wait_notices(2)
    # 検証
    assert entered is True
    assert during == [ONE_COMMENT]
    assert after == [ONE_COMMENT, ONE_COMMENT]
    assert watched.record()["not_taken"] == {"count": 1}


def test_error_when_delivery_unconfirmed(
    session_world: SessionWorld,
    webhook: FakeWebhook,
    make_thread: MakeThread,
    write_threads: WriteThreads,
) -> None:
    """Enter は送信できたが会話の記録に入らない場合は、間隔を空けてやり直し、続けば 1 件だけ通知する（異常系）。"""
    # 準備
    watched = _start(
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
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="端末へ入力できない")]


@pytest.mark.parametrize(
    ("interrupted", "count", "notified"),
    [
        pytest.param("p1", 0, (), id="interrupted"),
        pytest.param(None, NOT_TAKEN_LIMIT, ("not_taken",), id="not-taken"),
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
    count: int,
    notified: tuple[str, ...],
) -> None:
    """割り込みで止めた後、書きかけの文がある間に届いた送信も、文が消えた後に入力する（正常系）。"""
    # 準備
    watched = _start(session_world, webhook, PaneView(typed="あとで書く"))
    watched.update_session(close_pending=True)
    write_threads(watched.folder, make_thread("TH-1"))
    watched.write_record(
        "TH-1-1", prompt_id="p1", interrupted=interrupted, count=count, notified=notified
    )
    watched.update_session(close_pending=False)
    # 実行
    entered = _send_comment(watched, make_comment, write_comments)
    record = watched.record()
    wait_until(lambda: webhook.requests)
    time.sleep(QUIET_SEC)
    during = watched.claude.events()
    watched.claude.show(ANSWERING)
    watched.wait_notices(1)
    time.sleep(ANSWER_SEC / 2)
    # 検証
    assert entered is False
    assert (record["last_interrupt"], record["not_taken"]) == (None, {"count": 0})
    assert during == []
    assert _first_lines(webhook) == [BLOCKED_LINE.format(reason="入力欄に書きかけの文がある")]
    assert watched.claude.events() == [("paste", TWO_COMMENTS), ("enter", TWO_COMMENTS)]


def _send_comment(
    watched: _Watched, make_comment: MakeComment, write_comments: WriteComments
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
