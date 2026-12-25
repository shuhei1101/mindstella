"""mdmark の取得元（npm registry と jsDelivr の npm）の代わりに、mdmark の固定した commit の配布物を配る偽のサーバー（結合テストの共通の fixture）。

常駐サーバーは `sitecustomize` で mdmark_ref.py の 2 つの基点をこのサーバーへ向け、ブラウザは
`https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@*/` への要求を Playwright の `route` でこのサーバーの中身から返却する。
配布物の中身は、GitHub の raw の `MDMARK_DIST_COMMIT` のファイルを初めて要求された時に取得して保持する。
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, cast, override

import pytest

from integration.server.transcriber_helpers import override_sitecustomize
from mdmark_cli_fixtures import path_with, write_fake_npm

if TYPE_CHECKING:
    from collections.abc import Iterator
    from http.client import HTTPResponse

    from playwright.sync_api import Browser, BrowserContext, Route

# 偽のサーバーの待ち受けのホスト
FAKE_HOST = "127.0.0.1"

# 配る配布物を取得する mdmark の commit（画面が使用する mount のオプションに対応する commit。画面が mdmark の新しい機能を使用したら進める）
MDMARK_DIST_COMMIT = "cfa77450a9be5c1d31da133f76f24d2b561948e5"

# 偽の npm registry が mdmark の dist-tags.develop に返却する完全なバージョン（MDMARK_DIST_COMMIT の develop のビルド）
FAKE_DEVELOP_VERSION = "0.17.2-develop." + MDMARK_DIST_COMMIT[:7]

# 配布物を取得する URL の形式（{path} はパッケージの中のパス。GitHub の raw は大きさの上限を持たない）
UPSTREAM_URL = (
    "https://raw.githubusercontent.com/shuhei1101/mdmark/" + MDMARK_DIST_COMMIT + "/{path}"
)

# 配布物を取得する 1 回の要求を待つ秒数
UPSTREAM_TIMEOUT_SEC = 60

# 常駐サーバーが、`commit` の本文の点検の 1 回を待つ秒数の差し替え
BODY_CHECK_WAIT_SEC = 20

# 画面が読み込む mdmark の URL の形式（Playwright の route のパターン）
BROWSER_MDMARK_PATTERN = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@*/**"

# 画面が読み込む mdmark の URL の頭（この後ろが `{バージョン}/{パス}`）
BROWSER_MDMARK_PREFIX = "https://cdn.jsdelivr.net/npm/@shuhei_nishikawa/mdmark@"

# 常駐サーバーからの要求の、mdmark のパッケージのファイルの頭（この後ろが `{バージョン}/{パス}`）
PACKAGE_PREFIX = "/npm/@shuhei_nishikawa/mdmark@"

# npm registry の mdmark のパッケージの情報のパス
REGISTRY_PATH = "/@shuhei_nishikawa/mdmark"

# 拡張子ごとの Content-Type
CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class FakeMdmarkCdn:
    """mdmark の npm registry と jsDelivr の npm の代わりに、固定した commit の配布物を配る偽のサーバー。"""

    def __init__(self) -> None:
        """127.0.0.1 の空きポートで待ち受けを始める。"""
        # パッケージの中のパス → 中身（無いファイルは None）
        self._contents: dict[str, bytes | None] = {}
        self._lock = threading.Lock()
        cdn = self

        class _Handler(BaseHTTPRequestHandler):
            """npm registry の mdmark の情報と、mdmark のパッケージのファイルを返却する。"""

            def do_GET(self) -> None:
                # npm registry の mdmark の情報: dist-tags.develop に FAKE_DEVELOP_VERSION を返却する
                if self.path == REGISTRY_PATH:
                    body = json.dumps(
                        {"name": "mdmark", "dist-tags": {"develop": FAKE_DEVELOP_VERSION}}
                    ).encode()
                    self._send(HTTPStatus.OK, "application/json", body)
                    return
                # mdmark のパッケージのファイル: バージョンを問わず固定した commit の中身を返却する（無いファイルは 404）
                content = (
                    cdn.content_of(self.path) if self.path.startswith(PACKAGE_PREFIX) else None
                )
                if content is None:
                    self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"")
                    return
                self._send(HTTPStatus.OK, content_type_of(self.path), content)

            def _send(self, status: int, content_type: str, body: bytes) -> None:
                """ステータスと本文を返却する。"""
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """テストの出力に要求の記録を出さない。"""

        self._server = ThreadingHTTPServer((FAKE_HOST, 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        self.base_url = f"http://{FAKE_HOST}:{self._server.server_port}"

    def content_of(self, path: str) -> bytes | None:
        """`/npm/@shuhei_nishikawa/mdmark@{バージョン}/{パス}` の中身を返却する（バージョンは問わない）。無いファイルは None。"""
        package_path = path.removeprefix(PACKAGE_PREFIX).partition("/")[2].split("?", 1)[0]
        with self._lock:
            # 初めて要求されたファイル: 固定した commit から取得して保持する
            if package_path not in self._contents:
                self._contents[package_path] = _fetch_upstream(package_path)
            return self._contents[package_path]

    def fulfill(self, route: Route) -> None:
        """画面の mdmark の要求を、同じ中身で返却する（無いファイルは 404）。"""
        url = route.request.url
        content = self.content_of(PACKAGE_PREFIX + url.removeprefix(BROWSER_MDMARK_PREFIX))
        if content is None:
            route.fulfill(status=HTTPStatus.NOT_FOUND, body=b"")
            return
        route.fulfill(
            status=HTTPStatus.OK,
            headers={"Content-Type": content_type_of(url), "Access-Control-Allow-Origin": "*"},
            body=content,
        )

    def override_env(self, hook_dir: Path) -> dict[str, str]:
        """mdmark_ref.py の 2 つの基点をこのサーバーへ向け、本文の点検を待つ上限を延ばす sitecustomize と、CLI の取得に使用する偽の npm を hook_dir に配置し、常駐サーバーへ指定する環境変数を返却する。"""
        hook_dir.mkdir(parents=True, exist_ok=True)
        overrides: dict[str, dict[str, object]] = {
            "mdmark_ref": {
                "NPM_REGISTRY_BASE_URL": self.base_url,
                "JSDELIVR_BASE_URL": self.base_url,
            },
            # 並列実行で端末の負荷が高い間も、本文の点検を時間切れにしない
            "body_check": {
                "BODY_CHECK_TIMEOUT_SEC": BODY_CHECK_WAIT_SEC,
                "INCLUDE_CHECK_TIMEOUT_SEC": BODY_CHECK_WAIT_SEC,
            },
        }
        (hook_dir / "sitecustomize.py").write_text(
            override_sitecustomize(overrides), encoding="utf-8"
        )
        return {
            "PATH": path_with(write_fake_npm(hook_dir / "bin")),
            "PYTHONPATH": os.pathsep.join(
                path for path in (str(hook_dir), os.environ.get("PYTHONPATH", "")) if path
            ),
            # 偽のサーバーへ、環境のプロキシを通さずに届かせる
            "no_proxy": FAKE_HOST,
            "NO_PROXY": FAKE_HOST,
        }

    def stop(self) -> None:
        """待ち受けを止める。"""
        self._server.shutdown()
        self._server.server_close()
        self._thread.join()


def content_type_of(path: str) -> str:
    """パスの拡張子から Content-Type を返却する。"""
    suffix = Path(path.split("?", 1)[0]).suffix
    return CONTENT_TYPES.get(suffix, "application/octet-stream")


def _fetch_upstream(package_path: str) -> bytes | None:
    """GitHub の raw の MDMARK_DIST_COMMIT のファイルを取得する。404 は None。"""
    url = UPSTREAM_URL.format(path=package_path)
    try:
        with cast("HTTPResponse", urllib.request.urlopen(url, timeout=UPSTREAM_TIMEOUT_SEC)) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        # 無いファイル: 404 として返却させる
        if error.code == HTTPStatus.NOT_FOUND:
            return None
        raise


@pytest.fixture(scope="session")
def fake_mdmark_cdn() -> Iterator[FakeMdmarkCdn]:
    """mdmark の取得元の偽のサーバーを 1 つ起動して返却し、テストの全体の後で止める。"""
    cdn = FakeMdmarkCdn()
    yield cdn
    cdn.stop()


@pytest.fixture(autouse=True)
def route_mdmark_to_fake(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """ブラウザを開くテストで、画面が読み込む mdmark の要求を偽のサーバーの中身で返却する。

    テストの間はブラウザの `new_context` を包み、`page` の context とテストが作る context（タッチの端末など）の全てに `route` を付ける。
    """
    # ブラウザを開かないテスト: 何もしない
    if not {"page", "context", "browser"} & set(request.fixturenames):
        return
    cdn = cast("FakeMdmarkCdn", request.getfixturevalue("fake_mdmark_cdn"))
    browser = cast("Browser", request.getfixturevalue("browser"))
    new_context = browser.new_context

    def _new_context(**kwargs: object) -> BrowserContext:
        """context を作り、mdmark の要求を偽のサーバーへ回す route を付けて返却する。"""
        context = new_context(**kwargs)  # pyright: ignore[reportArgumentType] new_context のキーワード引数をそのまま引き渡す
        context.route(BROWSER_MDMARK_PATTERN, cdn.fulfill)
        return context

    monkeypatch.setattr(browser, "new_context", _new_context)
