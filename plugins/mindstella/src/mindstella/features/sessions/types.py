"""セッションの管理が、ほかの機能へ求める契約と、受け取る常駐サーバーの文脈。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from mindstella.shared.server_context import ResidentContext

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.sessions.claude_input.input_records import InputRecord
    from mindstella.features.sessions.claude_input.response_state import (
        InputOutcome,
        ResponseTracker,
    )


class CommitRecords(Protocol):
    """まとめていない記録の変更を 1 つのまとまりにし、スレッドの書き込みを公開する関数。"""

    def __call__(self, folder: Path, summary: str, *, complete_docs: bool) -> None:
        """書き換えの鍵を取った状態で呼ぶ。`complete_docs` が真なら、資料の自動の完成も判定する。"""
        ...


class RunWrite(Protocol):
    """書き換えの鍵を取り、ワークスペースの記録への書き込みの処理を呼ぶ関数。"""

    def __call__(self, root: Path, write: Callable[[], None]) -> None:
        """Git の操作の途中なら、鍵を解除して終わるのを待ち、`write` を初めから呼び直す。"""
        ...


class PaneLocks(Protocol):
    """MCP の再接続・セッションの管理・見回りが使用する、ペインごとの鍵と、入力のやり直し（InputTargets が満たす）。"""

    @property
    def responses(self) -> ResponseTracker:
        """応答の途中の判定。"""
        ...

    def pane_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの入力を重ねないための鍵を返却する。"""
        ...

    def reconnect_lock(self, socket: str, pane: str) -> threading.Lock:
        """同じペインへの MCP の再接続を同時に 1 件にするための鍵を返却する。"""
        ...

    def retry(self, root: Path, expected: InputRecord) -> InputOutcome:
        """取り込んでいない送信の通知を入力し直す。"""
        ...

    def enter_resume_message(
        self,
        root: Path,
        text: str,
        *,
        can_enter: Callable[[], bool],
        is_delivered: Callable[[], bool],
        confirms_only: bool = False,
    ) -> InputOutcome:
        """空の入力欄に再開の文を入力するか、残っている再開の文を確定する。"""
        ...

    def confirm_first_message(self, root: Path) -> InputOutcome:
        """入力欄に残っている起動メッセージを、貼らずに確定する。"""
        ...

    def resolve_prompt_id(self, root: Path) -> None:
        """通知を処理した応答の ID を入力の状況に記録する。"""
        ...


class SessionContext(ResidentContext, Protocol):
    """セッションの管理が受ける常駐サーバーの文脈。ペインへの入力と、記録の変更をまとめる関数を加える。"""

    @property
    def input_targets(self) -> PaneLocks:
        """ペインへの入力の鍵と、入力のやり直し。"""
        ...

    @property
    def commit_records(self) -> CommitRecords:
        """記録の変更をまとめる関数。"""
        ...
