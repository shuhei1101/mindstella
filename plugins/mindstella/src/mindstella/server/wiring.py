"""機能が定義した関数の型と契約に、ほかの機能の実装を割り当てる。

機能の間の値の変換は、全てここで行う。
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from mindstella.features import favorites
from mindstella.features.change_detection.change_detection import rebase_snapshot
from mindstella.features.checks import checker
from mindstella.features.checks.types import CommentTarget
from mindstella.features.comments.comments import (
    COMMENTS_FILE,
    DRAFTS_FILE,
    load_comments,
    load_drafts,
)
from mindstella.features.migration import migrator
from mindstella.features.migration.migration_ops import describe_step
from mindstella.features.presets import preset_counts
from mindstella.features.preview.types import PreviewSources
from mindstella.features.sessions import sessions
from mindstella.features.sessions.claude_input.response_records import read_response_record
from mindstella.features.workspaces import MigrationOutcome
from mindstella.integrations.claude_code.claude_pane import InputTarget
from mindstella.shared.store import workspace_lock

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.change_detection.types import EnterNotice
    from mindstella.features.checks.types import CommentFiles
    from mindstella.features.sessions.claude_input.claude_input import InputTargets
    from mindstella.features.sessions.types import SessionContext
    from mindstella.shared.state import LaunchOptions, SessionState
    from mindstella.shared.store import Workspace
    from mindstella.shared.versions import Version

# ペインへの入力の結果のうち、入力したものとして扱う値
_ENTERED_OUTCOMES = ("delivered", "unconfirmed")


def load_comment_targets(root: Path) -> list[CommentTarget]:
    """レビュー中のコメントを、点検の値に変換して返却する。"""
    return [
        CommentTarget(place=comment.id, target=comment.target)
        for comment in load_comments(root).items
    ]


def load_draft_targets(root: Path) -> list[CommentTarget]:
    """下書きを、点検の値に変換して返却する。"""
    return [
        CommentTarget(place=f"items[{index}]", target=draft.target)
        for index, draft in enumerate(load_drafts(root))
    ]


# 点検が読み込むコメントのファイル
COMMENT_FILES: CommentFiles = {COMMENTS_FILE: load_comment_targets, DRAFTS_FILE: load_draft_targets}

# プレビューの組み立てが使用する関数
PREVIEW_SOURCES = PreviewSources(
    load_favorites=favorites.load_favorites, count_presets=preset_counts
)


def find_referrers(workspace: Workspace, item_id: str) -> list[str]:
    """コメントのファイルを含めて、項目の ID を指している記録の行を返却する。"""
    return checker.find_referrers(workspace, item_id, comment_files=COMMENT_FILES)


def remove_favorite(root: Path, item_id: str) -> bool:
    """項目をお気に入りから除外し、登録があったかを返却する。"""
    return bool(favorites.set_favorite(root, item_id=item_id, favorite=False)["changed"])


def has_background_work(state_root: Path, workspace_id: str, current: SessionState) -> bool:
    """応答の記録から、バックグラウンドタスクが動作中かを返却する。"""
    record = read_response_record(state_root, workspace_id, current)
    return record is not None and bool(record.background_tasks)


def notice_entry(targets: InputTargets) -> EnterNotice:
    """変更の検知が、セッションのペインへ文を入力する関数を作る。失敗の理由は `{ペインの ID}（{結果}）` にする。"""

    def enter(root: Path, text: str) -> str | None:
        """宛先があれば文を入力し、入力できなければペインの ID と結果を返却する。"""
        target = targets.target_of(root)
        # 宛先が無いか、貼れない状態のセッション
        if not isinstance(target, InputTarget):
            return None
        outcome = targets.enter_text(root, text)
        return None if outcome in _ENTERED_OUTCOMES else f"{target.pane}（{outcome}）"

    return enter


class MigrationGateway:
    """ワークスペースの管理に、記録の移し替えと、変更の検知の前回の中身の作り直しを提供する。"""

    def __init__(self, state_root: Path) -> None:
        """状態のフォルダを受け取る。"""
        self._state_root = state_root

    def migrate(self, folder: Path) -> MigrationOutcome:
        """記録の鍵を取って移し替え、手順を適用した場合は、同じ鍵の中で前回の中身を作り直す。"""
        with workspace_lock(folder, threading.Lock(), require=migrator.require_migratable):
            report = migrator.migrate(folder)
            # 手順を適用した: 同じ鍵の中で前回の中身を作り直し、移し替えの書き換えを変更として記録しない
            if report.steps:
                rebase_snapshot(folder, self._state_root)
        return MigrationOutcome(
            from_version=None
            if report.workspace_version is None
            else str(report.workspace_version),
            to_version=str(report.recorded or report.plugin_version),
            steps=[f"{step.version} #{step.index}: {describe_step(step)}" for step in report.steps],
            not_carried=report.not_carried,
            provisional=report.provisional,
            kept_files=report.kept_files,
            source_files=report.source_files,
        )

    def count_steps(self, version: Version) -> int:
        """バージョンの手順の数を返却する。"""
        return migrator.count_steps(version)


class SessionGateway:
    """ワークスペースの管理に、セッションの確認を提供する。"""

    def __init__(self, ctx: SessionContext) -> None:
        """セッションの管理の文脈を受け取る。"""
        self._ctx = ctx

    def validate_options(
        self, mcp_config: object, plugin_dirs: object, system_prompt_files: object
    ) -> LaunchOptions:
        """起動の指定を確認して返却する。"""
        return sessions.validate_options(mcp_config, plugin_dirs, system_prompt_files)

    def is_alive(self, workspace_id: str) -> bool:
        """セッションが起動中かを返却する。落ちていれば、止まったことを通知する。"""
        ctx = self._ctx
        return sessions.is_alive(
            ctx.state_root,
            workspace_id,
            ctx.tmux,
            ctx.proc,
            on_crashed=lambda: sessions.notify_stopped(ctx, workspace_id, "crashed"),
        )

    def list_sessions(self, workspace_id: str) -> dict[str, object]:
        """ワークスペースの最後のセッションの状態を返却する。"""
        return sessions.list_sessions(workspace_id, self._ctx)
