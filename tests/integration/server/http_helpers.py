"""配信への HTTP と Server-Sent Events のクライアント（結合テストの共通の関数）。"""

from __future__ import annotations

import contextlib
import http.client
import json
import queue
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlsplit

from json_values import as_dict

# 1 回の HTTP を待つ上限秒数
HTTP_TIMEOUT_SEC = 10

# 書き換えの通知を待つ間に、ソケットを再読み込みする間隔の下限秒数
MIN_READ_TIMEOUT_SEC = 0.05


@dataclass(frozen=True)
class HttpResult:
    """HTTP の応答。ヘッダー名は小文字で引く。"""

    status: int
    headers: dict[str, str]
    text: str

    def json(self) -> dict[str, object]:
        """本文を JSON のオブジェクトとして読み込む。"""
        return as_dict(cast("object", json.loads(self.text)))


# ワークスペースの画面とその経路の頭（`/w/{workspace}`）
WORKSPACE_PREFIX = "/w/"


def workspace_path(base_url: str, path: str) -> str:
    """配信の URL がワークスペースの画面（`/w/{workspace}/...`）なら、`/` で始まる path をそのワークスペースの経路の下へ解決する。

    path が既に `/w/` で始まるときと、配信の URL がワークスペースの画面でないときは path のまま返却する。
    """
    base_path = urlsplit(base_url).path
    if (
        not base_path.startswith(WORKSPACE_PREFIX)
        or path.startswith(WORKSPACE_PREFIX)
        or not path.startswith("/")
    ):
        return path
    workspace = base_path[len(WORKSPACE_PREFIX) :].split("/", 1)[0]
    return f"{WORKSPACE_PREFIX}{workspace}{path}"


def http_request(
    base_url: str,
    path: str = "/",
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: str | bytes | None = None,
) -> HttpResult:
    """配信の URL のワークスペースの経路の下のパスへ 1 回つなぐ。Host を headers で引き渡すと、その値を付けてつなぐ。body の bytes はそのまま送信する。"""
    parts = urlsplit(base_url)
    assert parts.hostname is not None
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=HTTP_TIMEOUT_SEC)
    try:
        connection.request(
            method,
            workspace_path(base_url, path),
            body=body.encode("utf-8") if isinstance(body, str) else body,
            headers=headers or {},
        )
        response = connection.getresponse()
        text = response.read().decode("utf-8")
        return HttpResult(
            status=response.status,
            headers={name.lower(): value for name, value in response.getheaders()},
            text=text,
        )
    finally:
        connection.close()


def request_together(base_url: str, path: str, count: int) -> list[HttpResult]:
    """同じパスへの GET を count 件同時に送信し、全ての応答を返却する。"""
    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(http_request, base_url, path) for _ in range(count)]
        return [future.result() for future in futures]


def post_json(
    base_url: str,
    path: str,
    payload: dict[str, object],
    *,
    headers: dict[str, str] | None = None,
) -> HttpResult:
    """JSON のオブジェクトを `application/json` で POST する。"""
    return http_request(
        base_url,
        path,
        method="POST",
        headers={"Content-Type": "application/json", **(headers or {})},
        body=json.dumps(payload, ensure_ascii=False),
    )


def send_json(
    base_url: str,
    method: str,
    path: str,
    payload: dict[str, object],
    *,
    headers: dict[str, str] | None = None,
) -> HttpResult:
    """JSON のオブジェクトを `application/json` で、引き渡したメソッド（PUT・PATCH など）で送信する。"""
    return http_request(
        base_url,
        path,
        method=method,
        headers={"Content-Type": "application/json", **(headers or {})},
        body=json.dumps(payload, ensure_ascii=False),
    )


class EventStream:
    """書き換えの通知（`/api/events`）につなぎ、`event: changed` が届くのを待つ。"""

    def __init__(self, base_url: str) -> None:
        """つないでリクエストを送信し、ステータスとヘッダーを読み込んで記録する（本文は読み進めない）。"""
        parts = urlsplit(base_url)
        assert parts.hostname is not None
        assert parts.port is not None
        self._socket = socket.create_connection(
            (parts.hostname, parts.port), timeout=HTTP_TIMEOUT_SEC
        )
        self._reader = self._socket.makefile("rb")
        request = f"GET {workspace_path(base_url, '/api/events')} HTTP/1.1\r\nHost: {parts.hostname}:{parts.port}\r\n\r\n"
        self._socket.sendall(request.encode("ascii"))
        status_line = self._reader.readline().decode("ascii")
        self.status = int(status_line.split()[1])
        self.headers: dict[str, str] = {}
        while True:
            line = self._reader.readline().decode("ascii").strip()
            if not line:
                break
            name, _, value = line.partition(":")
            self.headers[name.lower()] = value.strip()
        # collect が読み込み始めてから溜める行（読み込み始める前は None）
        self._lines: queue.Queue[str] | None = None

    def wait_for_changed(self, timeout: float) -> bool:
        """`event: changed` が timeout 秒以内に届けば真、届かなければ偽を返却する。"""
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._socket.settimeout(max(remaining, MIN_READ_TIMEOUT_SEC))
            try:
                line = self._reader.readline()
            except TimeoutError:
                return False
            if not line:
                return False
            if line.startswith(b"event: changed"):
                return True

    def collect(self, timeout: float) -> list[tuple[str, str]]:
        """timeout 秒の間に届いた通知を、（`event` の名前・`data` の文字列）の並びで返却する。

        行は別のスレッドで読み込み続けて溜め（読み取りを時間切れで止めると、その後に読み込めなくなるため）、
        前回の呼び出しより後に届いた分を返却する。
        """
        if self._lines is None:
            self._lines = queue.Queue()
            self._socket.settimeout(None)
            threading.Thread(target=self._read_lines, daemon=True).start()
        events: list[tuple[str, str]] = []
        name = ""
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                break
            # 名前の行: 次の data の行と組にする
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            # data の行: 直前の名前と組にして残す
            elif line.startswith("data: ") and name:
                events.append((name, line.removeprefix("data: ")))
                name = ""
        return events

    def _read_lines(self) -> None:
        """つなぎが閉じるまで行を読み込み、溜める。"""
        assert self._lines is not None
        try:
            for raw in self._reader:
                self._lines.put(raw.decode("utf-8").rstrip("\r\n"))
        except (OSError, ValueError):
            return

    def close(self) -> None:
        """つなぎを閉じる。"""
        # 別のスレッドが読み込みの途中だと `_reader.close` が戻らないため、先に読み込みを終わらせる
        with contextlib.suppress(OSError):
            self._socket.shutdown(socket.SHUT_RDWR)
        self._reader.close()
        self._socket.close()
