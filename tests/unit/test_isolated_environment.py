"""tests/conftest.py が手元の配信のフック・許可するホスト名・隔てた起動・待ちの上限の環境変数を削除し、グローバルの設定のファイルを隔離して走らせることの単体テスト。"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# テストのプロセスから消えているはずの、配信のフック・許可するホスト名・隔てた起動・待ちの上限の環境変数
ISOLATED_ENV_NAMES = [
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
]


@pytest.mark.parametrize("name", ISOLATED_ENV_NAMES)
def test_isolated_environment_when_set_in_shell(name: str) -> None:
    """手元のシェルに設定してあっても、テストのプロセスの環境変数に無い（正常系）。"""
    # 実行
    value = os.environ.get(name)

    # 検証
    assert value is None


def test_isolated_environment_settings_file(tmp_path_factory: pytest.TempPathFactory) -> None:
    """グローバルの設定のファイルの場所は、テストの一時フォルダの下の無いファイルを指す（正常系）。"""
    # 実行
    settings = Path(os.environ["PROJECT_INDEX_CONFIG"])

    # 検証
    assert settings.is_relative_to(tmp_path_factory.getbasetemp())
    assert not settings.exists()
