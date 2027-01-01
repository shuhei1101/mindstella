"""scripts の単体テストが引き渡す、常駐サーバーの文脈（`contexts.AppContext`）の偽。"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.sessions import sessions
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.workspaces import WorkspaceLocks
from mindstella.server import commands, wiring
from mindstella.shared.home_settings import HomeSettings

if TYPE_CHECKING:
    from mindstella.features.sessions.types import CommitRecords, PaneLocks
    from mindstella.features.workspaces import RecordMigration, SessionControl
    from mindstella.shared.server_context import (
        PreviewControl,
        ProcessStartReader,
        RequestLocks,
        TmuxCommandRunner,
    )


class UnusedPreviews:
    """テストが使用しない配信の台帳。呼ばれたら AssertionError を送出する。"""

    def start(self, root: Path) -> tuple[str, bool]:
        """呼ばれない。"""
        msg = f"配信を起動しないテストです: {root}"
        raise AssertionError(msg)

    def url_of(self, root: Path) -> str | None:
        """呼ばれない。"""
        msg = f"配信の URL を参照しないテストです: {root}"
        raise AssertionError(msg)

    def stop_workspace(self, workspace_id: str) -> None:
        """呼ばれない。"""
        msg = f"配信を止めないテストです: {workspace_id}"
        raise AssertionError(msg)

    def url_of_id(self, workspace_id: str) -> str | None:
        """呼ばれない。"""
        msg = f"配信の URL を参照しないテストです: {workspace_id}"
        raise AssertionError(msg)

    def ensure_registered(self, workspace_id: str) -> Literal["present", "registered", "unchecked"]:
        """呼ばれない。"""
        msg = f"外の入口の登録を確認しないテストです: {workspace_id}"
        raise AssertionError(msg)

    def wait_start_hook(self, workspace_id: str) -> Literal["present", "registered", "unchecked"]:
        """呼ばれない。"""
        msg = f"起動時のフックを待たないテストです: {workspace_id}"
        raise AssertionError(msg)


class UnusedTmux:
    """テストが使用しない tmux。呼ばれたら AssertionError を送出する。"""

    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float = 0
    ) -> tuple[int, str]:
        """呼ばれない。"""
        msg = f"tmux を呼ばないテストです: {args} {stdin} {timeout}"
        raise AssertionError(msg)


class UnusedProc:
    """テストが使用しないプロセスの確認。呼ばれたら AssertionError を送出する。"""

    def started_at(self, pid: int) -> str | None:
        """呼ばれない。"""
        msg = f"プロセスを確認しないテストです: {pid}"
        raise AssertionError(msg)


@dataclass
class FakeContext:
    """テストが指定した値だけを持つ常駐サーバーの文脈。指定しない配信・tmux・プロセスは呼ばれると失敗する。"""

    state_root: Path
    port: int = 8784
    pi_port: int = 8786
    settings_file: Path = field(default_factory=lambda: Path("/nonexistent/settings.yaml"))
    locks: RequestLocks = field(default_factory=WorkspaceLocks)
    previews: PreviewControl = field(default_factory=UnusedPreviews)
    tmux: TmuxCommandRunner = field(default_factory=UnusedTmux)
    proc: ProcessStartReader = field(default_factory=UnusedProc)
    write_lock: threading.Lock = field(default_factory=threading.Lock)
    home: HomeSettings = field(default_factory=lambda: HomeSettings(None, release_on_limit=True))
    # 移し替え待ち（既定は何も待たない移し替え待ち）
    migration_gate: MigrationGate = field(default_factory=MigrationGate)
    # ペインへの入力の鍵
    input_targets: PaneLocks = field(default_factory=InputTargets)
    # 記録の変更をまとめる関数
    commit_records: CommitRecords = commands.commit_records

    @property
    def record_migration(self) -> RecordMigration:
        """常駐サーバーと同じ、記録の移し替え。"""
        return wiring.MigrationGateway(self.state_root)

    @property
    def session_control(self) -> SessionControl:
        """常駐サーバーと同じ、セッションの確認。"""
        return wiring.SessionGateway(self)

    def describe_workspace(self, workspace_id: str) -> tuple[str, str | None] | None:
        """常駐サーバーと同じ、通知に記載するワークスペースの名前と画面の URL。"""
        return sessions.describe_workspace(self, workspace_id)
