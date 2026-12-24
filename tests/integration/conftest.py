"""結合テストの共通 fixture。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from json_values import as_list

if TYPE_CHECKING:
    from playwright.sync_api import BrowserType

# 端末の音声のサーバーへ接続させない Chromium の引数。端末の負荷が高い間は音声のサーバーが応答せず、AudioContext を作る処理が画面を止める
DISABLE_AUDIO_OUTPUT = "--disable-audio-output"


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict[str, object], browser_type: BrowserType) -> dict[str, object]:
    """pytest-playwright がブラウザを起動する引数に、Chromium では音声を出力しない引数を加えて返却する。"""
    # Chromium か（WebKit と Firefox は、この引数を受け付けない）
    if browser_type.name != "chromium":
        return browser_type_launch_args
    args = as_list(browser_type_launch_args.get("args", []))
    return {**browser_type_launch_args, "args": [*args, DISABLE_AUDIO_OUTPUT]}
