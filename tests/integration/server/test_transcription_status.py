"""文字起こしの可否（GET /api/transcription）の結合テスト。"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from session_fixtures import wait_until

from .http_helpers import HttpResult, http_request, post_json
from .transcriber_helpers import (
    CONNECT_LIMIT_KEY,
    CONNECT_LIMIT_SEC,
    QUICK_RESPONSE_SEC,
    wait_overrides,
)

if TYPE_CHECKING:
    from .fixture_types import MakeItem, MakeWorkspace, StartFakeTranscriber, StartVoiceServer

# 文字起こしの可否のパス
TRANSCRIPTION_PATH = "/api/transcription"

# 重ねる確認の件数（要求を処理するスレッドの上限の既定値）
OVERLAPPING_CHECKS = 40

# 重ねる確認の接続の上限（秒）。負荷が高い間も、最初の接続を打ち切る前に全ての確認が接続を始める値にする
OVERLAP_CONNECT_SEC = 5

# /proc/net/tcp の、接続を始めて応答を待っている状態と、列の位置（相手のアドレス・状態）
TCP_SYN_SENT = "02"
TCP_REMOTE_INDEX = 2
TCP_STATE_INDEX = 3


def _connecting_count(port: int) -> int:
    """127.0.0.1 の port への、受理を待っている接続の件数を返却する。"""
    rows = [line.split() for line in Path("/proc/net/tcp").read_text(encoding="ascii").splitlines()[1:]]
    return sum(row[TCP_REMOTE_INDEX].endswith(f":{port:04X}") and row[TCP_STATE_INDEX] == TCP_SYN_SENT for row in rows)


def _get_status(start_voice_server: StartVoiceServer, transcriber_url: str, root: Path) -> HttpResult:
    """文字起こしのサービスの URL を引き渡して常駐サーバーを起動し、配信の GET /api/transcription を 1 回送る。"""
    server = start_voice_server(transcriber_url)
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None, served.text
    return http_request(str(served.data["url"]), TRANSCRIPTION_PATH)


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_server: StartVoiceServer,
) -> None:
    """文字起こしのサービスに届き、使用できることと用語集のプリセットの候補を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        settings={**valid_settings, "transcription": {"preset": "開発"}},
    )
    fake = start_fake_transcriber("done")
    # 実行
    result = _get_status(start_voice_server, fake.url, root)
    # 検証
    assert result.status == 200
    body = result.json()
    assert (body["available"], body["reason"]) == (True, None)
    assert body["presets"] == ["一般", "開発"]
    assert body["preset"] == "開発"


def test_normal_when_not_configured(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_server: StartVoiceServer,
) -> None:
    """config.yaml が transcription を持たないときは、プリセットを null で返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = start_fake_transcriber("done")
    # 実行
    result = _get_status(start_voice_server, fake.url, root)
    # 検証
    assert result.status == 200
    assert result.json()["preset"] is None


def test_normal_when_service_stopped(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_voice_server: StartVoiceServer,
    unreachable_transcriber_url: str,
) -> None:
    """サービスに届かないときは、使用できない理由を 200 で返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    # 実行
    result = _get_status(start_voice_server, unreachable_transcriber_url, root)
    # 検証
    assert result.status == 200
    body = result.json()
    assert (body["available"], body["reason"], body["presets"]) == (False, "stopped", [])
    assert body["detail"] == "文字起こしのサービスが起動していないため、音声で入力できません。"
    assert "voice-paste" not in result.text


def test_normal_when_service_unsupported(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_fake_transcriber: StartFakeTranscriber,
    start_voice_server: StartVoiceServer,
) -> None:
    """サービスには届くが音声を受け付けるエンドポイントが無いときは、理由を 200 で返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    fake = start_fake_transcriber("unsupported")
    # 実行
    result = _get_status(start_voice_server, fake.url, root)
    # 検証
    assert result.status == 200
    body = result.json()
    assert (body["available"], body["reason"], body["presets"]) == (False, "unsupported", [])
    assert body["detail"] == "文字起こしのサービスが音声の受け付けに対応していないため、音声で入力できません。"


def test_normal_when_service_unreachable(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_voice_server: StartVoiceServer,
    unaccepted_transcriber_url: str,
) -> None:
    """サービスへの接続が拒否も受理もされないときは、接続の上限で打ち切り、使用できない理由を 200 で返却する（正常系）。"""
    # 準備
    server = start_voice_server(unaccepted_transcriber_url, wait_overrides(local_service__connect=CONNECT_LIMIT_SEC))
    served = server.call("preview_url", workspace=str(make_workspace(make_item("D-1"))))
    assert served.data is not None, served.text
    # 実行
    started = time.monotonic()
    result = http_request(str(served.data["url"]), TRANSCRIPTION_PATH)
    elapsed = time.monotonic() - started
    # 検証
    assert result.status == 200
    body = result.json()
    assert (body["available"], body["reason"], body["presets"]) == (False, "stopped", [])
    assert CONNECT_LIMIT_SEC <= elapsed < QUICK_RESPONSE_SEC
    assert f"{CONNECT_LIMIT_SEC} 秒" in server.stderr_text()
    assert CONNECT_LIMIT_KEY in server.stderr_text()


def test_normal_when_checks_overlap(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_voice_server: StartVoiceServer,
    unaccepted_transcriber_url: str,
) -> None:
    """スレッドの上限と同じ数の確認が接続を待つ間も、常駐サーバーのほかの処理が応答する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = start_voice_server(unaccepted_transcriber_url, wait_overrides(local_service__connect=OVERLAP_CONNECT_SEC))
    served = server.call("preview_url", workspace=str(root))
    assert served.data is not None, served.text
    url = str(served.data["url"])
    port = urlsplit(unaccepted_transcriber_url).port
    assert port is not None
    waiting = _connecting_count(port)
    with ThreadPoolExecutor(max_workers=OVERLAPPING_CHECKS) as pool:
        checks = [pool.submit(http_request, url, TRANSCRIPTION_PATH) for _ in range(OVERLAPPING_CHECKS)]
        wait_until(lambda: _connecting_count(port) - waiting >= OVERLAPPING_CHECKS)
        # 実行
        times = [time.monotonic()]
        pending = server.call("pending", workspace=str(root))
        times.append(time.monotonic())
        added = post_json(url, "/api/comments", {"target": "D-1", "loc": None, "body": "確認する"})
        times.append(time.monotonic())
        stopped = server.call("server_stop")
        times.append(time.monotonic())
        exit_code = server.wait_exit()
        # 停止で切れた確認の結果は問わない
        for check in checks:
            check.exception()
    # 検証
    assert pending.is_error is False, pending.text
    assert added.status == 201, added.text
    assert stopped.is_error is False, stopped.text
    assert all(after - before < QUICK_RESPONSE_SEC for before, after in pairwise(times)), times
    assert exit_code == 0
