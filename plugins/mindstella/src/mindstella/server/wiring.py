"""機能が定義した関数の型と契約に、ほかの機能の実装を割り当てる。

機能の間の値の変換は、全てここで行う。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mindstella.features import favorites
from mindstella.features.comments.comments import COMMENTS_FILE, DRAFTS_FILE
from mindstella.features.preview.types import PreviewSources
from mindstella.features.records.presets import preset_counts

if TYPE_CHECKING:
    from pathlib import Path

    from mindstella.features.change_detection.types import EnterNotice
    from mindstella.features.checks.types import CommentFiles, CommentTarget
    from mindstella.features.claude_input.claude_input import InputTargets
    from mindstella.features.sessions.types import SessionContext
    from mindstella.features.workspaces import MigrationOutcome
    from mindstella.shared.state import LaunchOptions, SessionState
    from mindstella.shared.store import Workspace
    from mindstella.shared.versions import Version


def load_comment_targets(root: Path) -> list[CommentTarget]:
    """レビュー中のコメントを、点検の値に変換して返却する。"""
    raise NotImplementedError


def load_draft_targets(root: Path) -> list[CommentTarget]:
    """下書きを、点検の値に変換して返却する。"""
    raise NotImplementedError


# 点検が読み込むコメントのファイル
COMMENT_FILES: CommentFiles = {COMMENTS_FILE: load_comment_targets, DRAFTS_FILE: load_draft_targets}

# プレビューの組み立てが使用する関数
PREVIEW_SOURCES = PreviewSources(load_favorites=favorites.load_favorites, count_presets=preset_counts)


def find_referrers(workspace: Workspace, item_id: str) -> list[str]:
    """コメントのファイルを含めて、項目の ID を指している記録の行を返却する。"""
    raise NotImplementedError


def remove_favorite(root: Path, item_id: str) -> bool:
    """項目をお気に入りから除外し、登録があったかを返却する。"""
    raise NotImplementedError


def has_background_work(state_root: Path, workspace_id: str, current: SessionState) -> bool:
    """応答の記録から、バックグラウンドタスクが動作中かを返却する。"""
    raise NotImplementedError


def notice_entry(targets: InputTargets) -> EnterNotice:
    """変更の検知が、セッションのペインへ文を入力する関数を作る。失敗の理由は `{ペインの ID}（{結果}）` にする。"""
    raise NotImplementedError


class MigrationGateway:
    """ワークスペースの管理に、記録の移し替えと、変更の検知の前回の中身の作り直しを提供する。"""

    def __init__(self, state_root: Path) -> None:
        """状態のフォルダを受け取る。"""
        raise NotImplementedError

    def migrate(self, folder: Path) -> MigrationOutcome:
        """記録の鍵を取って移し替え、手順を適用した場合は、同じ鍵の中で前回の中身を作り直す。"""
        raise NotImplementedError

    def count_steps(self, version: Version) -> int:
        """バージョンの手順の数を返却する。"""
        raise NotImplementedError


class SessionGateway:
    """ワークスペースの管理に、セッションの確認を提供する。"""

    def __init__(self, ctx: SessionContext) -> None:
        """セッションの管理の文脈を受け取る。"""
        raise NotImplementedError

    def validate_options(
        self, mcp_config: object, plugin_dirs: object, system_prompt_files: object
    ) -> LaunchOptions:
        """起動の指定を確認して返却する。"""
        raise NotImplementedError

    def is_alive(self, workspace_id: str) -> bool:
        """セッションが起動中かを返却する。落ちていれば、止まったことを通知する。"""
        raise NotImplementedError

    def list_sessions(self, workspace_id: str) -> dict[str, object]:
        """ワークスペースの最後のセッションの状態を返却する。"""
        raise NotImplementedError
