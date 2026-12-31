"""単体・結合テストの共通 fixture。"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

# 偽の Claude Code を動かす tmux のペインを起動する fixture
from claude_pane_fixtures import start_claude_pane

# 外部の資料の配信元 ext と、ext を登録した project-index・常駐サーバーを起動する fixture
from external_source_fixtures import make_external_world

# 起動スクリプトを隔離して動かす fixture
from launch_fixtures import ready_venv, resident_port, sandbox, serve_fake_status

# mdmark の取得元（npm registry と jsDelivr の npm）の偽のサーバーの fixture
from mdmark_cdn_fixtures import fake_mdmark_cdn, route_mdmark_to_fake
from port_helpers import LISTEN_HOST

# 要求を数えて待たせる project-index の代役の fixture
from project_index_fixtures import start_slow_project_index

# MindStella の API を project-index の Mock・偽の claude・専用の tmux で動かす fixture
from session_fixtures import balancer_api, fake_systemctl, session_world

# 単体・結合が共有する fixture（pytest は conftest の名前空間にある fixture を登録する）
from workspace_fixtures import (
    call_tool,
    make_comment,
    make_draft,
    make_edit,
    make_item,
    make_legacy_item,
    make_legacy_workspace,
    make_post,
    make_submission,
    make_thread,
    make_venv,
    make_workspace,
    mcp_server,
    snapshot_tree,
    start_server,
    unreachable_port,
    valid_settings,
    write_comments,
    write_drafts,
    write_edits,
    write_submissions,
    write_threads,
)

# ほかのファイルから読み込んだ fixture（読み込んだ名前を pytest が fixture として登録する）
__all__ = [
    "balancer_api",
    "call_tool",
    "fake_mdmark_cdn",
    "fake_systemctl",
    "make_comment",
    "make_draft",
    "make_edit",
    "make_external_world",
    "make_item",
    "make_legacy_item",
    "make_legacy_workspace",
    "make_post",
    "make_submission",
    "make_thread",
    "make_venv",
    "make_workspace",
    "mcp_server",
    "ready_venv",
    "resident_port",
    "route_mdmark_to_fake",
    "sandbox",
    "serve_fake_status",
    "session_world",
    "snapshot_tree",
    "start_claude_pane",
    "start_server",
    "start_slow_project_index",
    "valid_settings",
    "write_comments",
    "write_drafts",
    "write_edits",
    "write_submissions",
    "write_threads",
]

type RunClaude = Callable[..., subprocess.CompletedProcess[str]]

# claude の 1 コマンドを待つ上限秒数（マーケットプレイスの取り込みを含む）
CLAUDE_COMMAND_TIMEOUT_SEC = 600

# このファイルを基準にしたリポジトリの直下（tests/conftest.py の 1 つ上）
REPO_ROOT_PARENT_DEPTH = 1

# 手元のシェルの値をテストへ持ち込まないよう削除する、配信のフック・許可するホスト名・隔てた起動・通知の Webhook・待ちの上限の環境変数
ISOLATED_ENV_NAMES = (
    "MINDSTELLA_PREVIEW_START_HOOK",
    "MINDSTELLA_PREVIEW_STOP_HOOK",
    "MINDSTELLA_PREVIEW_CHECK_HOOK",
    "MINDSTELLA_ALLOWED_HOSTS",
    "MINDSTELLA_ISOLATED",
    "MINDSTELLA_DISCORD_WEBHOOK_FILE",
    "MINDSTELLA_SERVER_STATUS_TIMEOUT",
    "MINDSTELLA_SERVER_START_TIMEOUT",
    "MINDSTELLA_SERVER_STOP_TIMEOUT",
    "MINDSTELLA_GIT_TIMEOUT",
    "MINDSTELLA_PYTHON_PROBE_TIMEOUT",
    "MINDSTELLA_HOOK_POST_TIMEOUT",
    "MINDSTELLA_HOOK_RESUME_TIMEOUT",
    "MINDSTELLA_HOOK_PROMPT_TIMEOUT",
)

# 常駐サーバーが参照するグローバルの設定のファイル（project-index の端末の設定）の場所を指定する環境変数
SETTINGS_FILE_ENV = "PROJECT_INDEX_CONFIG"

# 常駐サーバーが呼ぶ文字起こしのサービスの URL を指定する環境変数
TRANSCRIBER_URL_ENV = "MINDSTELLA_TRANSCRIBER_URL"


@pytest.fixture(scope="session", autouse=True)
def isolate_preview_env(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """テスト全体の始まる前に手元のフック・許可するホスト名・隔てた起動・通知の Webhook・待ちの上限の環境変数を削除し、グローバルの設定のファイルを無い場所へ、文字起こしのサービスを接続が拒否されるポートへ向け、終わったら戻す。"""
    with pytest.MonkeyPatch.context() as patch, unreachable_port() as transcriber_port:
        for name in ISOLATED_ENV_NAMES:
            patch.delenv(name, raising=False)
        # 利用者のグローバルの設定のファイルを参照して、利用者のワークスペースを配り始めないようにする
        patch.setenv(SETTINGS_FILE_ENV, str(tmp_path_factory.mktemp("global-settings") / "settings.yaml"))
        # 既定の URL の待ち受けが無いと、WSL の mirrored モードでは接続が拒否されずに待たされ、常駐サーバーのスレッドを使い切る
        patch.setenv(TRANSCRIBER_URL_ENV, f"http://{LISTEN_HOST}:{transcriber_port}")
        yield


@pytest.fixture
def repo_root() -> Path:
    """マーケットプレイスとして登録するリポジトリの作業ツリーの直下を返却する。"""
    return Path(__file__).resolve().parents[REPO_ROOT_PARENT_DEPTH]


@pytest.fixture
def run_claude(tmp_path: Path) -> RunClaude:
    """テストごとの空の一時フォルダを設定のフォルダにして claude を実行する関数を返却する。"""
    # 利用者の環境を汚さないよう、設定のフォルダをテストごとの空のフォルダに差し替える
    config_dir = tmp_path / "claude-config"
    config_dir.mkdir()
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(config_dir)}

    def _run(
        *args: str, extra_env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """claude にサブコマンドを引き渡して実行し、終了コードが 0 以外なら例外にする。extra_env は環境変数に追加する。"""
        return subprocess.run(
            ["claude", *args],
            env={**env, **(extra_env or {})},
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=CLAUDE_COMMAND_TIMEOUT_SEC,
            check=True,
        )

    return _run
