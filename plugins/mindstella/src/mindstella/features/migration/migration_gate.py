"""常駐サーバーの起動時の移し替えが済むまで、そのワークスペースを指す呼び出しを待たせる移し替え待ち。"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from mindstella.shared import wait_limits
from mindstella.shared.errors import ApiError

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

# 待つ上限を超えたときのエラーの文言の書式（{folder} はフォルダ。フォルダを知らない間は ID）
MIGRATION_PENDING_DETAIL = "記録を移し替えています。しばらくしてから呼び直してください: {folder}"

# 移し替えに失敗したワークスペースを指す呼び出しのエラーの文言の書式（{message} は移し替えの例外のメッセージ）
MIGRATION_FAILED_DETAIL = "記録の移し替えに失敗しています: {message}"


class MigrationGate:
    """ID の一覧のワークスペースの ID ごとに移し替え待ち・移し替えの失敗を持ち、呼び出しを移し替えが終わるまで待たせる。"""

    def __init__(self, limit_sec: float | None = None) -> None:
        """待つ上限の秒数（省くと `migration.wait` の上限）を受け取り、何も待たない状態で作る。"""
        # 状態を読み書きする鍵と、待っている呼び出しを起こす合図
        self._condition = threading.Condition()
        # 移し替え待ちのワークスペースの ID
        self._pending: set[str] = set()
        # 移し替えに失敗したワークスペースの ID → 例外のメッセージ（常駐サーバーが終わるまで残す）
        self._failed: dict[str, str] = {}
        # ID → フォルダ（エラーの文言に記載する）
        self._folders: dict[str, Path] = {}
        self._limit_sec = limit_sec

    def arm(self, workspace_ids: Iterable[str]) -> None:
        """渡した ID を全て移し替え待ちにする。"""
        with self._condition:
            self._pending = set(workspace_ids)

    def set_folder(self, workspace_id: str, folder: Path) -> None:
        """ID のフォルダを記録する（エラーの文言に記載する）。"""
        with self._condition:
            self._folders[workspace_id] = folder

    def finish(self, workspace_id: str) -> None:
        """ID を移し替え待ちから除き、待っている呼び出しを起こす。"""
        with self._condition:
            self._pending.discard(workspace_id)
            self._condition.notify_all()

    def fail(self, workspace_id: str, message: str) -> None:
        """ID を移し替え待ちから除いて失敗を記録し、待っている呼び出しを起こす。"""
        with self._condition:
            self._pending.discard(workspace_id)
            self._failed[workspace_id] = message
            self._condition.notify_all()

    def release_all(self) -> None:
        """全ての移し替え待ちを解き、待っている呼び出しを起こす（失敗の記録は残す）。"""
        with self._condition:
            self._pending.clear()
            self._condition.notify_all()

    def is_ready(self, workspace_id: str) -> bool:
        """待たずに、ID が移し替え待ちでも移し替えの失敗でもないかを返却する。"""
        with self._condition:
            return workspace_id not in self._pending and workspace_id not in self._failed

    def wait(self, workspace_id: str, folder: Path | None = None) -> None:
        """ID が移し替え待ちなら終わるまで待ち、失敗していればエラーを送出する。"""
        limit = wait_limits.sec("migration.wait") if self._limit_sec is None else self._limit_sec
        with self._condition:
            # 1. 移し替え待ちから外れるまで、上限を超えない範囲で待つ
            finished = self._condition.wait_for(
                lambda: workspace_id not in self._pending, timeout=limit
            )
            # 上限を超えても移し替え待ち: 記録を変えずに呼び直しを案内する
            if not finished:
                shown = folder or self._folders.get(workspace_id) or workspace_id
                pending = MIGRATION_PENDING_DETAIL.format(folder=shown)
                raise ApiError(
                    503, "migration_pending", f"{pending}（時間切れ: {wait_limits.describe('migration.wait')}）"
                )
            # 2. 移し替えに失敗したワークスペース: 常駐サーバーが終わるまで同じエラーにする
            message = self._failed.get(workspace_id)
            if message is not None:
                raise ApiError(409, "migration", MIGRATION_FAILED_DETAIL.format(message=message))
