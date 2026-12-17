"""scripts の単体テストが引き渡す、常駐サーバーの文脈（`server_context.ResidentContext`）の偽。"""

from __future__ import annotations

import importlib.util
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, cast

from home_settings import HomeSettings
from server_context import PreviewControl, ProcessStartReader, RequestLocks, TmuxCommandRunner
from workspaces import WorkspaceLocks

if TYPE_CHECKING:
    from migration_gate import MigrationGate


def _new_migration_gate() -> MigrationGate:
    """移し替え待ちを作る。migration_gate.py がまだ無い（実装の前）なら None を返却する。"""
    # 実装の前は、移し替え待ちを使用しない既存のテストの収集を止めないよう、作らない
    if importlib.util.find_spec("migration_gate") is None:
        return cast("MigrationGate", None)
    from migration_gate import MigrationGate

    return MigrationGate()


class UnusedPreviews:
    """テストが使用しない配信の台帳。呼ばれたら AssertionError を送出する。"""

    def start(self, root: Path) -> tuple[str, bool]:
        """呼ばれない。"""
        raise AssertionError(f"配信を起動しないテストです: {root}")

    def url_of(self, root: Path) -> str | None:
        """呼ばれない。"""
        raise AssertionError(f"配信の URL を参照しないテストです: {root}")

    def stop_workspace(self, workspace_id: str) -> None:
        """呼ばれない。"""
        raise AssertionError(f"配信を止めないテストです: {workspace_id}")


class UnusedTmux:
    """テストが使用しない tmux。呼ばれたら AssertionError を送出する。"""

    def run(self, args: list[str], stdin: bytes | None = None) -> tuple[int, str]:
        """呼ばれない。"""
        raise AssertionError(f"tmux を呼ばないテストです: {args} {stdin}")


class UnusedProc:
    """テストが使用しないプロセスの確認。呼ばれたら AssertionError を送出する。"""

    def started_at(self, pid: int) -> str | None:
        """呼ばれない。"""
        raise AssertionError(f"プロセスを確認しないテストです: {pid}")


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
    home: HomeSettings = field(default_factory=lambda: HomeSettings(None, True))
    # 移し替え待ち（既定は何も待たない移し替え待ち）
    migration_gate: MigrationGate = field(default_factory=_new_migration_gate)
