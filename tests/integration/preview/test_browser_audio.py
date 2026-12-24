"""結合テストの Chromium が、応答しない音声のサーバーを待たないことを確認する結合テスト。"""

from __future__ import annotations

import os
import socket
from typing import TYPE_CHECKING

import pytest

from json_values import as_strs

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from playwright.sync_api import BrowserType

# AudioContext の作成の上限（ミリ秒）。音声のサーバーへ接続する場合は、応答を待って約 5 秒かかる
AUDIO_CONTEXT_LIMIT_MS = 3_000

# AudioContext を作る処理が画面を止めたミリ秒を返却する
CREATE_AUDIO_CONTEXT_JS = """() => {
  const started = performance.now();
  const audio = new AudioContext();
  audio.createMediaStreamDestination();
  return performance.now() - started;
}"""


@pytest.fixture
def silent_pulse_server(tmp_path: Path) -> Iterator[str]:
    """接続を受け付けて応答しない PulseAudio のサーバーの代わりを起動し、`PULSE_SERVER` に指定する値を返却する。"""
    path = tmp_path / "pulse"
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        # accept を呼ばなくても、待ち行列に入った接続は成立し、応答は返らない
        server.listen()
        yield f"unix:{path}"


def test_audio_context_when_pulse_silent(browser_type: BrowserType, browser_type_launch_args: dict[str, object], silent_pulse_server: str) -> None:
    """端末の音声のサーバーが応答しない間も、AudioContext の作成が画面を止めない（正常系）。"""
    # 準備
    env: dict[str, str | float | bool] = {**os.environ, "PULSE_SERVER": silent_pulse_server}
    args = [value for value in as_strs(browser_type_launch_args["args"])]
    with browser_type.launch(args=args, env=env) as browser:
        page = browser.new_page()
        # 実行・検証
        assert page.evaluate(CREATE_AUDIO_CONTEXT_JS) < AUDIO_CONTEXT_LIMIT_MS
