"""mdmark_ref.py（mdmark のバージョンの ref への解決と npm registry・jsDelivr への問い合わせ）の単体テスト。"""

from __future__ import annotations

import http.server
import logging
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import override

import pytest
from mindstella.integrations.mdmark import mdmark_ref

# 問い合わせは conftest の offline_mdmark_ref が差し替えるため、差し替える前の関数を取っておく
from mindstella.integrations.mdmark.mdmark_ref import (
    MdmarkRefResolver,
    RefLookupError,
    check_dist_served,
    fetch_develop_version,
    source_ref,
    tag_to_version,
)

from fakes import fake_like
from wait_helpers import set_waits

# 問い合わせが返却する develop のビルドの完全なバージョン
VERSION_A = "0.15.0-develop.f303255"
VERSION_B = "0.15.0-develop.a1b2c3d"

# 偽の npm registry が返却する mdmark のメタデータ
DIST_TAGS_BODY = (
    b'{"name": "mdmark", "dist-tags": {"develop": "0.15.0-develop.f303255", "latest": "0.15.0"}}'
)


@dataclass
class FakeResponse:
    """偽のサーバー（npm registry・jsDelivr）が返却する応答。"""

    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class FakeServer:
    """起動した偽のサーバーの基点の URL と、受けた要求の記録。"""

    base_url: str
    paths: list[str] = field(default_factory=list)
    accepts: list[str | None] = field(default_factory=list)
    ranges: list[str | None] = field(default_factory=list)
    user_agents: list[str | None] = field(default_factory=list)


# 偽のサーバーを起動する関数（応答を受け、基点の URL と記録を返却する）
StartFakeServer = Callable[[FakeResponse], FakeServer]


@pytest.fixture
def start_fake_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[StartFakeServer]:
    """引き渡した応答を返却する偽のサーバーを 127.0.0.1 の空きポートで起動し、`NPM_REGISTRY_BASE_URL` と `JSDELIVR_BASE_URL` を向ける。"""
    # 環境のプロキシを通さずに、手元のサーバーへ届かせる
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    servers: list[tuple[http.server.ThreadingHTTPServer, threading.Thread]] = []

    def _start(response: FakeResponse) -> FakeServer:
        record = FakeServer(base_url="")

        class _Handler(http.server.BaseHTTPRequestHandler):
            """どの GET にも引き渡した応答を返却し、パスと Accept と Range と User-Agent を記録する。"""

            def do_GET(self) -> None:
                record.paths.append(self.path)
                record.accepts.append(self.headers.get("Accept"))
                record.ranges.append(self.headers.get("Range"))
                record.user_agents.append(self.headers.get("User-Agent"))
                self.send_response(response.status)
                for name, value in response.headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(response.body)))
                self.end_headers()
                self.wfile.write(response.body)

            @override
            def log_message(self, format: str, *args: object) -> None:
                """テストの出力に要求の記録を出さない。"""

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        record.base_url = f"http://127.0.0.1:{server.server_port}"
        monkeypatch.setattr(mdmark_ref, "NPM_REGISTRY_BASE_URL", record.base_url)
        monkeypatch.setattr(mdmark_ref, "JSDELIVR_BASE_URL", record.base_url)
        return record

    yield _start
    for server, thread in servers:
        server.shutdown()
        server.server_close()
        thread.join()


class Clock:
    """テストが進める時計（monotonic と wall の両方に使用する）。"""

    def __init__(self, start: float) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


class CountingFetch:
    """呼ばれた数を数え、並べた結果を順に返却する（例外は送出する）問い合わせ。"""

    def __init__(self, results: list[str | RefLookupError]) -> None:
        self.results = results
        self.calls = 0

    def __call__(self) -> str:
        result = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        if isinstance(result, RefLookupError):
            raise result
        return result


class CountingCheck:
    """呼ばれたバージョンを記録し、`not_served` のバージョンには jsDelivr が配らない例外を送出する確認。"""

    def __init__(self, not_served: frozenset[str] = frozenset()) -> None:
        self.not_served = not_served
        self.refs: list[str] = []

    def __call__(self, ref: str) -> None:
        self.refs.append(ref)
        if ref in self.not_served:
            msg = "jsDelivr が配らない: HTTP 403"
            raise RefLookupError(msg, retry_at=None)


def test_resolve_tag() -> None:
    """タグは問い合わせずに v を除いたバージョンを返却する（正常系）。"""
    # 準備
    fetch = CountingFetch([VERSION_A])
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck())
    # 実行
    ref = resolver.resolve("v0.17.0")
    # 検証
    assert ref == "0.17.0"
    assert fetch.calls == 0


@pytest.mark.parametrize("tag", [pytest.param("v0.16.0", id="last"), pytest.param("v0.13.0", id="older")])
def test_resolve_unsupported_tag(caplog: pytest.LogCaptureFixture, tag: str) -> None:
    """`v0.16.0` 以前のタグは latest と同じく完全なバージョンにし、警告を 1 行記録する（正常系）。"""
    # 準備
    fetch = CountingFetch(["0.15.0-develop.g1bfec6d"])
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck())
    caplog.set_level(logging.WARNING)
    # 実行
    ref = resolver.resolve(tag)
    # 検証
    assert ref == "0.15.0-develop.g1bfec6d"
    assert fetch.calls == 1
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert tag in warnings[0]


def test_resolve_latest_held() -> None:
    """latest と None は完全なバージョンにし、保持している間は問い合わせない（正常系）。"""
    # 準備
    fetch = CountingFetch([VERSION_A, VERSION_B])
    clock = Clock(1000.0)
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck(), monotonic=clock)
    # 実行
    first = resolver.resolve("latest")
    second = resolver.resolve(None)
    clock.now = 1149.0
    third = resolver.resolve("latest")
    calls_while_held = fetch.calls
    clock.now = 1150.0
    fourth = resolver.resolve("latest")
    # 検証
    assert (first, second, third) == (VERSION_A, VERSION_A, VERSION_A)
    assert calls_while_held == 1
    assert fourth == VERSION_B
    assert fetch.calls == 2


@pytest.mark.parametrize(
    ("results", "warmup_times", "fail_time", "expected"),
    [
        pytest.param(
            [RefLookupError("届かない", retry_at=None)],
            [],
            1000.0,
            "develop",
            id="no_previous_version",
        ),
        pytest.param(
            [VERSION_A, RefLookupError("届かない", retry_at=None)],
            [1000.0],
            1150.0,
            VERSION_A,
            id="previous_version_expired",
        ),
    ],
)
def test_resolve_lookup_failed(
    results: list[str | RefLookupError],
    warmup_times: list[float],
    fail_time: float,
    expected: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """問い合わせられないときは前のバージョンか develop を返却し、失敗も保持する（異常系）。"""
    # 準備
    fetch = CountingFetch(results)
    clock = Clock(1000.0)
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck(), monotonic=clock)
    for warmup_time in warmup_times:
        clock.now = warmup_time
        resolver.resolve("latest")
    clock.now = fail_time
    caplog.set_level(logging.WARNING)
    # 実行
    failed = resolver.resolve("latest")
    right_after = resolver.resolve("latest")
    # 検証
    assert (failed, right_after) == (expected, expected)
    assert fetch.calls == len(results)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


class BlockedFetch:
    """合図まで戻らない問い合わせ。"""

    def __init__(self) -> None:
        self.opened = threading.Event()
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        self.opened.wait(10)
        return VERSION_A


def test_resolve_when_slow(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    """問い合わせが終わらなければ待たずに返却し、終わった後は新しいバージョンを返却する（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"mdmark.version_wait": 0.5})
    fetch = BlockedFetch()
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck())
    caplog.set_level(logging.WARNING)
    # 実行
    first = resolver.resolve("latest")
    started = time.monotonic()
    second = resolver.resolve("latest")
    second_sec = time.monotonic() - started
    settled = [resolver.is_settled("latest", second)]
    fetch.opened.set()
    late = resolver.resolve("latest", wait_for_result=True)
    settled += [resolver.is_settled("latest", second), resolver.is_settled("latest", late)]
    # 検証
    assert [first, second] == ["develop", "develop"]
    assert second_sec < 0.25
    assert settled == [False, False, True]
    assert late == VERSION_A
    assert fetch.calls == 1
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "mdmark.version_wait.timeout_sec" in warnings[0]


def test_is_settled_when_tag() -> None:
    """受け付けるタグは、問い合わせずに確定とする（正常系）。"""
    # 準備
    fetch = CountingFetch([VERSION_A])
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck())
    # 実行
    result = resolver.is_settled("v0.17.0", "0.17.0")
    # 検証
    assert result is True
    assert fetch.calls == 0


def test_resolve_when_waiting_for_result(monkeypatch: pytest.MonkeyPatch) -> None:
    """終了まで待つ指定では、上限を過ぎても待つ（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"mdmark.version_wait": 0.05})

    def fetch() -> str:
        """0.2 秒掛けて返却する。"""
        time.sleep(0.2)
        return VERSION_A

    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck())
    # 実行
    result = resolver.resolve("latest", wait_for_result=True)
    # 検証
    assert result == VERSION_A


def test_resolve_retry_at() -> None:
    """上限を超えた応答が示した時刻が保持より遅ければ、その時刻まで問い合わせない（異常系）。"""
    # 準備
    monotonic = Clock(1000.0)
    wall = Clock(2_000_000_000.0)
    fetch = CountingFetch([RefLookupError("HTTP 429", retry_at=2_000_000_600.0), VERSION_A])
    resolver = MdmarkRefResolver(fetch=fetch, check=CountingCheck(), monotonic=monotonic, wall=wall)
    resolver.resolve("latest")
    # 実行
    monotonic.now, wall.now = 1300.0, 2_000_000_300.0
    at_300 = resolver.resolve("latest")
    calls_at_300 = fetch.calls
    monotonic.now, wall.now = 1600.0, 2_000_000_600.0
    at_600 = resolver.resolve("latest")
    # 検証
    assert at_300 == "develop"
    assert calls_at_300 == 1
    assert at_600 == VERSION_A
    assert fetch.calls == 2


@pytest.mark.parametrize(
    ("results", "warmup_times", "fail_time", "expected"),
    [
        pytest.param([VERSION_B], [], 1000.0, "develop", id="no_previous_version"),
        pytest.param(
            [VERSION_A, VERSION_B], [1000.0], 1150.0, VERSION_A, id="previous_version_expired"
        ),
    ],
)
def test_resolve_dist_not_served(
    results: list[str | RefLookupError],
    warmup_times: list[float],
    fail_time: float,
    expected: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """問い合わせた別のバージョンを jsDelivr が配らなければ、前のバージョンか develop を返却し、失敗も保持する（異常系）。"""
    # 準備
    fetch = CountingFetch(results)
    clock = Clock(1000.0)
    resolver = MdmarkRefResolver(
        fetch=fetch, check=CountingCheck(frozenset({VERSION_B})), monotonic=clock
    )
    for warmup_time in warmup_times:
        clock.now = warmup_time
        resolver.resolve("latest")
    clock.now = fail_time
    caplog.set_level(logging.WARNING)
    # 実行
    failed = resolver.resolve("latest")
    right_after = resolver.resolve("latest")
    # 検証
    assert (failed, right_after) == (expected, expected)
    assert fetch.calls == len(results)
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 1


def test_resolve_same_version_not_checked() -> None:
    """問い合わせたバージョンが保持しているバージョンと同じなら jsDelivr を確認しない（正常系）。"""
    # 準備
    fetch = CountingFetch([VERSION_A])
    check = CountingCheck()
    clock = Clock(1000.0)
    resolver = MdmarkRefResolver(fetch=fetch, check=check, monotonic=clock)
    # 実行
    first = resolver.resolve("latest")
    clock.now = 1150.0
    second = resolver.resolve("latest")
    # 検証
    assert (first, second) == (VERSION_A, VERSION_A)
    assert fetch.calls == 2
    assert check.refs == [VERSION_A]


def test_fetch_develop_version(start_fake_server: StartFakeServer) -> None:
    """200 の本文の dist-tags.develop を返却し、Accept と User-Agent を付ける（正常系）。"""
    # 準備
    registry = start_fake_server(FakeResponse(200, DIST_TAGS_BODY))
    # 実行
    version = fetch_develop_version()
    # 検証
    assert version == VERSION_A
    assert registry.paths == ["/@shuhei_nishikawa/mdmark"]
    assert registry.accepts == ["application/vnd.npm.install-v1+json"]
    assert registry.user_agents == ["mindstella"]


def test_fetch_develop_version_rate_limited(
    start_fake_server: StartFakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """429 と Retry-After は retry_at を持つ例外にする（異常系）。"""
    # 準備
    start_fake_server(FakeResponse(429, b"", {"Retry-After": "60"}))
    monkeypatch.setattr(
        mdmark_ref.time, "time", fake_like(mdmark_ref.time.time)(lambda: 1_700_000_000.0)
    )
    # 実行・検証
    with pytest.raises(
        RefLookupError, match="mdmark の develop のバージョンを問い合わせられません"
    ) as exc_info:
        fetch_develop_version()
    assert exc_info.value.retry_at == 1_700_000_060.0


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(FakeResponse(500, b"error"), id="server_error"),
        pytest.param(FakeResponse(404, b'{"error": "Not found"}'), id="not_found"),
        pytest.param(FakeResponse(200, b"develop"), id="not_json"),
        pytest.param(
            FakeResponse(200, b'{"dist-tags": {"latest": "0.15.0"}}'), id="no_develop_tag"
        ),
        pytest.param(FakeResponse(200, b'{"dist-tags": {"develop": "develop"}}'), id="not_version"),
    ],
)
def test_fetch_develop_version_invalid(
    start_fake_server: StartFakeServer, response: FakeResponse
) -> None:
    """500・404・JSON でない本文・dist-tags.develop が無いか形式に合わない本文は retry_at の無い例外にする（異常系）。"""
    # 準備
    start_fake_server(response)
    # 実行・検証
    with pytest.raises(
        RefLookupError, match="mdmark の develop のバージョンを問い合わせられません"
    ) as exc_info:
        fetch_develop_version()
    assert exc_info.value.retry_at is None


def test_fetch_develop_version_when_unreachable(
    free_port: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """誰も待ち受けないポートへは retry_at の無い例外にする（異常系）。"""
    # 準備
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(mdmark_ref, "NPM_REGISTRY_BASE_URL", f"http://127.0.0.1:{free_port}")
    # 実行・検証
    with pytest.raises(
        RefLookupError, match="mdmark の develop のバージョンを問い合わせられません"
    ) as exc_info:
        fetch_develop_version()
    assert exc_info.value.retry_at is None


@pytest.mark.parametrize(("tag", "expected"), [("v0.13.0", "0.13.0"), ("v0.1.0", "0.1.0")])
def test_tag_to_version(tag: str, expected: str) -> None:
    """タグの v を除く（正常系）。"""
    # 実行・検証
    assert tag_to_version(tag) == expected


@pytest.mark.parametrize("tag", ["0.13.0", "vscode-v0.1.0", "latest"])
def test_tag_to_version_invalid(tag: str) -> None:
    """形式に合わないタグは例外にする（異常系）。"""
    # 実行・検証
    with pytest.raises(ValueError, match="mdmark のバージョンのタグの形式ではありません"):
        tag_to_version(tag)


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.15.0-develop.g1bfec6d", "1bfec6d"),
        ("0.15.0-develop.f303255", "f303255"),
        ("0.16.0", "v0.16.0"),
        ("develop", "develop"),
    ],
)
def test_source_ref(version: str, expected: str) -> None:
    """ref の形ごとに GitHub に実在する ref にする（正常系）。"""
    # 実行・検証
    assert source_ref(version) == expected


@pytest.mark.parametrize("status", [200, 206])
def test_check_dist_served(start_fake_server: StartFakeServer, status: int) -> None:
    """200 と 206 なら例外を送出せず、バージョンの dist/index.js を Range: bytes=0-0 の GET で要求する（正常系）。"""
    # 準備
    jsdelivr = start_fake_server(FakeResponse(status, b"/"))
    # 実行
    check_dist_served(VERSION_A)
    # 検証
    assert jsdelivr.paths == [f"/npm/@shuhei_nishikawa/mdmark@{VERSION_A}/dist/index.js"]
    assert jsdelivr.ranges == ["bytes=0-0"]


def test_check_dist_served_when_not_served(start_fake_server: StartFakeServer) -> None:
    """403 は retry_at の無い例外にする（異常系）。"""
    # 準備
    start_fake_server(FakeResponse(403, b"Package size exceeded the configured limit of 150 MB"))
    # 実行・検証
    with pytest.raises(RefLookupError, match="jsDelivr が配らない: HTTP 403") as exc_info:
        check_dist_served(VERSION_A)
    assert exc_info.value.retry_at is None


def test_resolve_ref_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """2 回呼んでも同じ解決器の保持を使用する（正常系）。"""
    # 準備
    fetch = CountingFetch([VERSION_A, VERSION_B])
    monkeypatch.setattr(mdmark_ref, "fetch_develop_version", fetch)
    monkeypatch.setattr(mdmark_ref, "check_dist_served", CountingCheck())
    monkeypatch.setattr(mdmark_ref, "_resolver", None)
    # 実行
    first = mdmark_ref.resolve_ref("latest")
    second = mdmark_ref.resolve_ref("latest")
    # 検証
    assert (first, second) == (VERSION_A, VERSION_A)
    assert fetch.calls == 1


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        pytest.param("v0.17.0", True, id="next-minor"),
        pytest.param("v0.16.1", True, id="next-patch"),
        pytest.param("v1.0.0", True, id="major"),
        pytest.param("v0.16.0", False, id="last-unsupported"),
        pytest.param("v0.13.0", False, id="older"),
        pytest.param("v0.9.10", False, id="numeric-not-string"),
        pytest.param("latest", False, id="latest"),
        pytest.param("0.17.0", False, id="without-v"),
    ],
)
def test_is_supported_tag(tag: str, *, expected: bool) -> None:
    """`v0.16.0` より後のタグのみを受け付ける（正常系）。"""
    # 実行・検証
    assert mdmark_ref.is_supported_tag(tag) is expected
