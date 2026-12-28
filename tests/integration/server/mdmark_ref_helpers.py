"""mdmark の ref の解決が問い合わせる npm registry と jsDelivr の代わりの偽のサーバー（結合テストの共通の関数）。"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import override

# 偽のサーバーの待ち受けのホスト
FAKE_HOST = "127.0.0.1"

# 偽の npm registry が mdmark の dist-tags.develop に返却する完全なバージョン
FAKE_DEVELOP_VERSION = "0.15.0-develop.g1bfec6d"


@dataclass
class FakeMdmarkSource:
    """npm registry か jsDelivr の代わりに、どの GET にも決めたステータスと本文を返却し、受けたパスと Accept を記録する偽のサーバー。"""

    # 返却するステータス
    status: int
    # 返却する本文
    body: bytes = b""
    # 受けた GET のパス
    paths: list[str] = field(default_factory=list)
    # 受けた GET の Accept（無ければ空の文字列）
    accepts: list[str] = field(default_factory=list)
    # 要求を受けた後、released の合図まで応答しないか
    is_held: bool = False
    # 応答を始める合図
    released: threading.Event = field(default_factory=threading.Event)
    # 待ち受けの基点の URL（start の後に入る）
    base_url: str = ""
    _server: ThreadingHTTPServer | None = None
    _thread: threading.Thread | None = None

    def start(self) -> None:
        """127.0.0.1 の空きポートで待ち受ける。"""
        source = self

        class _Handler(BaseHTTPRequestHandler):
            """どの GET にも決めた応答を返却し、パスを記録する。"""

            def do_GET(self) -> None:
                source.paths.append(self.path)
                source.accepts.append(self.headers.get("Accept") or "")
                if source.is_held:
                    source.released.wait()
                self.send_response(source.status)
                self.send_header("Content-Length", str(len(source.body)))
                self.end_headers()
                self.wfile.write(source.body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """テストの出力に要求の記録を出さない。"""

        self._server = ThreadingHTTPServer((FAKE_HOST, 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.base_url = f"http://{FAKE_HOST}:{self._server.server_port}"

    def stop(self) -> None:
        """待ち受けを止める。"""
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join()


def fake_npm_registry() -> FakeMdmarkSource:
    """mdmark の dist-tags.develop として FAKE_DEVELOP_VERSION を返却する偽の npm registry を返却する（start の前）。"""
    body = {"name": "mdmark", "dist-tags": {"develop": FAKE_DEVELOP_VERSION, "latest": "0.15.0"}}
    return FakeMdmarkSource(status=HTTPStatus.OK, body=json.dumps(body).encode())


def fake_jsdelivr(status: int = HTTPStatus.PARTIAL_CONTENT) -> FakeMdmarkSource:
    """配布物の頭の 1 バイトに status を返却する偽の jsDelivr を返却する（start の前）。"""
    return FakeMdmarkSource(status=status, body=b"/")
