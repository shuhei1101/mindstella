"""許可の一覧の単体テストが使用する、項目の見本と一覧の配置。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from typing import TYPE_CHECKING

from mindstella.features.allowlist.allowlist import (
    AllowedOperation,
    AllowedPlace,
    Allowlist,
    AllowlistFiles,
)
from mindstella.features.allowlist.allowlist_records import (
    ChangeRoute,
    OperationChange,
    PendingNotice,
    ToolCaller,
)

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.allowlist.allowlist_records import ChangeAction

# 端末のタイムゾーンの日付が、UTC の日付と異なる時刻
NOW = datetime(2027, 1, 1, 0, 30, tzinfo=timezone(timedelta(hours=9)))
NOW_TEXT = "2027-01-01T00:30:00+09:00"
NOW_UTC = NOW.astimezone(UTC)

CALLER = ToolCaller(cwd="/work/repo", claude_session_id="540c")

# 項目 1 件の一覧
ONE = """\
operations:
  - id: AO-00000001
    operation: origin への git push
    places:
      - path: /work/repo
    reason: 毎回確認で止まるため
    added_on: 2026-12-31
"""


def item(number: int = 1, operation: str = "origin への git push", *paths: str) -> AllowedOperation:
    """項目を作る。場所を省くと /work/repo にする。"""
    return AllowedOperation(
        id=f"AO-{number:08x}",
        operation=operation,
        places=tuple(AllowedPlace(path=path) for path in paths or ("/work/repo",)),
        reason="毎回確認で止まるため",
        added_on="2026-12-31",
    )


def valid(*operations: AllowedOperation) -> Allowlist:
    """使用できる一覧を作る。"""
    return Allowlist(operations=operations, error=None, content=b"x")


def invalid(error: str = "AO-00000001 の places[0].path に / は指定できない") -> Allowlist:
    """書式が誤っている一覧を作る。"""
    return Allowlist(operations=(), error=error, content=b"x")


def notice(
    action: ChangeAction = "added",
    changed: AllowedOperation | None = None,
    route: ChangeRoute | None = None,
) -> PendingNotice:
    """項目の変更の、通知待ちの要素を作る。経路を省くと、ファイルの直接の変更にする。"""
    return PendingNotice(
        type="operation_changed",
        occurred_at=NOW_TEXT,
        operation_changed=OperationChange(
            action=action, item=changed or item(), route=route or ChangeRoute(type="file_edit")
        ),
    )


def files_of(root: Path, text: str | None = None) -> AllowlistFiles:
    """一覧・変更の記録・ホームの場所を一時フォルダに作る。text を省くと、一覧のファイルを作らない。"""
    files = AllowlistFiles(
        path=root / "config" / "allowed-operations.yaml", state_root=root / "state", home=root / "home"
    )
    for folder in (files.path.parent, files.state_root, files.home):
        folder.mkdir(parents=True, exist_ok=True)
    if text is not None:
        files.path.write_text(text, encoding="utf-8")
    return files
