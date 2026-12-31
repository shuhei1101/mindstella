"""結合テストの共通 fixture。"""

from __future__ import annotations

import os
import stat
import sys
from typing import TYPE_CHECKING, cast

import pytest

from json_values import as_list

from .server.applied_claude_md_helpers import HomeServer
from .web_font_helpers import BLOCK_WEB_FONTS, drop_web_fonts

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from playwright.sync_api import Browser, BrowserContext, BrowserType

    from workspace_fixtures import StartServer

    from .server.register_helpers import LockFiles

# 端末の音声のサーバーへ接続させない Chromium の引数。端末の負荷が高い間は音声のサーバーが応答せず、AudioContext を作る処理が画面を止める
DISABLE_AUDIO_OUTPUT = "--disable-audio-output"

# 書き込みの権限を解除したファイルの権限
READ_ONLY_FILE_MODE = 0o400


@pytest.fixture(scope="session")
def browser_type_launch_args(browser_type_launch_args: dict[str, object], browser_type: BrowserType) -> dict[str, object]:
    """pytest-playwright がブラウザを起動する引数に、Chromium では音声の出力と Google Fonts への通信をしない引数を加えて返却する。"""
    # Chromium か（WebKit と Firefox は、これらの引数を受け付けない）
    if browser_type.name != "chromium":
        return browser_type_launch_args
    args = as_list(browser_type_launch_args.get("args", []))
    return {**browser_type_launch_args, "args": [*args, DISABLE_AUDIO_OUTPUT, BLOCK_WEB_FONTS]}


@pytest.fixture(autouse=True)
def replace_web_fonts(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """ブラウザを開くテストで、画面が読み込む書体の CSS を空にする。

    テストの間はブラウザの `new_context` を包み、`page` の context とテストが作る context の全てに適用する。
    """
    # ブラウザを開かないテスト: 何もしない
    if not {"page", "context", "browser"} & set(request.fixturenames):
        return
    browser = cast("Browser", request.getfixturevalue("browser"))
    new_context = browser.new_context

    def _new_context(**kwargs: object) -> BrowserContext:
        """context を作り、書体の CSS を空にして返却する。"""
        context = new_context(**kwargs)  # pyright: ignore[reportArgumentType] new_context のキーワード引数をそのまま引き渡す
        drop_web_fonts(context)
        return context

    monkeypatch.setattr(browser, "new_context", _new_context)


@pytest.fixture
def home_server(start_server: StartServer, tmp_path: Path) -> HomeServer:
    """ホームをテストごとの一時フォルダにして起動する常駐サーバー。利用者の CLAUDE.md を検索の対象にしない。"""
    return HomeServer(start_server, tmp_path)


@pytest.fixture
def lock_files() -> Iterator[LockFiles]:
    """ファイルを読み取りだけにする関数を返却し、テストの後で元に戻す。"""
    # 権限を解除しても書き込めてしまう環境（root・Windows）では、書き込めない場合を作れない
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("書き込みの権限を外せない環境（root か Windows）")
    locked: list[Path] = []

    def _lock(*paths: Path) -> None:
        """引き渡したファイルを読み取りだけにして、後で戻せるよう記録する。"""
        for path in paths:
            path.chmod(READ_ONLY_FILE_MODE)
            locked.append(path)

    yield _lock
    # 一時フォルダを片付けられるよう、権限を戻す
    for path in locked:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
