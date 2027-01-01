"""動いていないセッションの見回りの対象にする MindStella のセッションの準備と、記録の読み書き（見回りと、途切れた応答の再開の結合テストの補助）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

from json_values import as_dict, as_list
from session_fixtures import SessionWorld, wait_until
from workspace_fixtures import RECORD_DIR

from .pane_claude_helpers import (
    FIRST_ANSWER_VIEW,
    PaneClaude,
    PaneView,
    install_screen_claude,
    start_answering_claude,
)
from .response_helpers import (
    first_message_record,
    read_first_message,
    read_response_failure,
    replace_json,
    response_failure_record,
    response_file,
    response_record,
    write_first_message,
    write_response_failure,
)
from .test_work_done_notify import WEBHOOK_FILE_ENV, FakeWebhook

if TYPE_CHECKING:
    from pathlib import Path

    from workspace_fixtures import McpServer

# 見回る間隔・動いていないと判定するまでの時間・応答の始まりを待つ上限（秒。テストで短くする）
INTERVAL_SEC = 0.2
STALL_SEC = 1.5
START_TIMEOUT_SEC = 1.0

# 判定するまでの時間を過ぎても入力しないことを確認するときに待つ秒数
QUIET_SEC = STALL_SEC + 1.5

# 端末へ入力できない間に、貼り付けを試みる最小の回数
MIN_RETRIES = 4

# 再開の文
RESUME_MESSAGE = (
    "[mindstella] 前の応答が、API のエラーで途中で途切れました。"
    "実行済みの作業を確認し、同じ作業を重複して実行せずに、途切れた作業を続けてください。"
)

# 合図のファイルがある間、指定した操作を記録して失敗させる tmux
FAILING_TMUX = """#!/bin/sh
unset TMUX TMUX_PANE
case " $* " in
  *" {command} "*) if [ -e {flag} ]; then echo tried >> {log}; exit 1; fi ;;
esac
exec {tmux} -u "$@"
"""


@dataclass
class Watched:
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

    @property
    def response_path(self) -> Path:
        """応答の記録のファイル。"""
        return response_file(self.world.session_file(self.claude.workspace_id))

    def record(self) -> dict[str, object]:
        """入力の状況を読み込む（置き換えの途中の中身は参照しない）。"""
        return as_dict(cast("object", json.loads(self.record_file.read_text(encoding="utf-8"))))

    def update_session(self, **values: object) -> None:
        """session.json の値を書き換える（見回りが書き込みかけの中身を参照しないよう置き換える）。"""
        session = self.world.read_session(self.claude.workspace_id)
        assert session is not None
        replace_json(self.world.session_file(self.claude.workspace_id), {**session, **values})

    def write_record(
        self,
        *sends: str,
        prompt_id: str | None = None,
        interrupted: str | None = None,
        notified: tuple[str, ...] = (),
        claude_session_id: str | None = None,
        delivered: bool = True,
    ) -> None:
        """入力の状況を書き込む（delivered が真なら、通知が届いた後）。claude_session_id を省くと、今の会話の ID にする。"""
        session = self.world.read_session(self.claude.workspace_id)
        assert session is not None
        record: dict[str, object] = {
            "session": self.claude.session_id,
            "last_input": {
                "claude_session_id": claude_session_id or session["claude_session_id"],
                "sends": [{"type": "comment", "comment": {"id": post_id}} for post_id in sends],
                "newlines": 0,
                "delivered": delivered,
                "prompt_id": prompt_id,
            },
            "last_interrupt": None if interrupted is None else {"prompt_id": interrupted},
            "notifications": [{"reason": reason} for reason in notified],
        }
        replace_json(self.record_file, record)

    def write_response(
        self,
        last_end: dict[str, object] | None,
        *,
        tasks: tuple[dict[str, object], ...] = (),
        crons: tuple[dict[str, object], ...] = (),
        session_id: str | None = None,
    ) -> None:
        """応答の記録を書き込む。session_id を省くと、今の MindStella のセッションの記録にする。"""
        record = response_record(session_id or self.claude.session_id, last_end, tasks=tasks, crons=crons)
        replace_json(self.response_path, record)

    @property
    def session_path(self) -> Path:
        """session.json のファイル。"""
        return self.world.session_file(self.claude.workspace_id)

    def write_first_message(self, status: str | None) -> None:
        """起動メッセージの状況を書き込む。None なら、記録が無い状態にする。"""
        record = None if status is None else first_message_record(self.claude.session_id, status, "p1")
        write_first_message(self.session_path, record)

    def write_failure(
        self, count: int, *, claude_session_id: str | None = None, session_id: str | None = None
    ) -> None:
        """再開の状況を書き込む。ID を省くと、今の会話と今の MindStella のセッションの記録にする。"""
        session = as_dict(self.world.read_session(self.claude.workspace_id))
        record = response_failure_record(
            session_id or self.claude.session_id, claude_session_id or session["claude_session_id"], count
        )
        write_response_failure(self.session_path, record)

    def failure(self) -> dict[str, object]:
        """再開の状況を読み込む（記録が無ければ空）。"""
        return read_response_failure(self.session_path) or {}

    def first_status(self) -> object:
        """起動メッセージの状況の `status`（記録が無ければ None）。"""
        return read_first_message(self.session_path).get("status")

    def reasons(self) -> list[object]:
        """通知か表示をした理由。"""
        return [as_dict(entry)["reason"] for entry in as_list(self.record()["notifications"])]

    def notices(self) -> list[str]:
        """確定した入力の文字列。"""
        return [text for text, _at in self.claude.entered()]

    def wait_notices(self, count: int) -> list[str]:
        """確定した入力が count 件になるまで待って返却する。"""
        wait_until(lambda: len(self.notices()) >= count)
        return self.notices()


def start_watched(
    world: SessionWorld,
    webhook: FakeWebhook | None,
    view: PaneView,
    *,
    broken: str | None = None,
    **extra_env: float,
) -> Watched:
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
    return Watched(world=world, claude=claude, server=server, env=env)


def first_lines(webhook: FakeWebhook) -> list[str]:
    """Webhook が受けた本文の 1 行目。"""
    return [str(as_dict(request["body"])["content"]).split("\n")[0] for request in webhook.requests]


def fail_tmux(watched: Watched, command: str) -> tuple[Path, Path]:
    """tmux の command を失敗させ、削除すると正常に戻るファイルと、失敗するたびに 1 行が増えるログを返却する。"""
    world = watched.world
    flag, log = world.record_dir / "fail-tmux", world.record_dir / "fail-tmux.log"
    flag.touch()
    (world.tools_dir / "tmux").write_text(
        FAILING_TMUX.format(command=command, flag=flag, log=log, tmux=world.real_tmux), encoding="utf-8"
    )
    return flag, log
