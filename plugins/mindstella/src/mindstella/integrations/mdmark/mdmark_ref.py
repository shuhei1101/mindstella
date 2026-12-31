"""ワークスペースの設定の mdmark のバージョンを、画面が読み込む jsDelivr の npm のバージョン（ref）に解決する。

`latest`（と未設定）は npm registry に mdmark の `dist-tags.develop` が指す完全なバージョンを問い合わせ、
jsDelivr がその配布物を配ることを確認してから、常駐サーバーの中で保持する。
"""

from __future__ import annotations

import http.client
import json
import logging
import re
import threading
import time
from http import HTTPStatus
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

from mindstella.shared import wait_limits

if TYPE_CHECKING:
    from collections.abc import Callable

_logger = logging.getLogger("mdmark_ref")

# 問い合わせる npm registry の基点（問い合わせるたびに読み込む。結合テストは偽のサーバーに差し替える）
NPM_REGISTRY_BASE_URL = "https://registry.npmjs.org"

# 問い合わせ・取得する mdmark の npm のパッケージ名
MDMARK_NPM_PACKAGE = "@shuhei_nishikawa/mdmark"

# 完全なバージョンを問い合わせる dist-tag。問い合わせられず、前に問い合わせたバージョンも無いときの ref にもする
MDMARK_DEVELOP_TAG = "develop"

# dist-tags.develop の値が完全なバージョン（{X}.{Y}.{Z} に任意のプレリリースの -{識別子}）かを確認する正規表現
NPM_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?")

# 設定の mdmark.version のタグ（v{X}.{Y}.{Z}）から npm のバージョンを取り出す正規表現
MDMARK_TAG = re.compile(r"v([0-9]+\.[0-9]+\.[0-9]+)")

# develop のビルドのバージョン（{X}.{Y}.{Z}-develop.g{短縮 SHA}。g を持たない形式も受け付ける）から配布物の commit の短縮 SHA を取り出す正規表現
DEVELOP_BUILD_VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+-develop\.g?([0-9a-f]+)")

# 設定の mdmark.version のタグのうち、このバージョンより後のもののみを受け付ける（ボードを要素の高さに収める <mdmark-view> の fill を持たない最後のタグ）
SUPPORTED_TAG_AFTER = (0, 16, 0)

# 設定の `mdmark.version` のうち、dist-tags.develop が指す完全なバージョンに解決する値
MDMARK_LATEST = "latest"

# 問い合わせたバージョンと、問い合わせられなかったことを保持し、その間は問い合わせない秒数
# （npm registry の上限が非公開のため、GitHub の API に問い合わせていたときの値を保ち、develop の新規ビルドを読み込むまでの遅れを変えない）
REF_HOLD_SEC = 150

# 問い合わせたバージョンの配布物を jsDelivr が配るかを確認する基点（確認するたびに読み込む。結合テストは偽のサーバーに差し替える）
JSDELIVR_BASE_URL = "https://cdn.jsdelivr.net"

# jsDelivr が配布物を配っていることを示すステータス
_SERVED_STATUSES = (HTTPStatus.OK, HTTPStatus.PARTIAL_CONTENT)

# 例外のメッセージの頭
_LOOKUP_FAILED = "mdmark の develop のバージョンを問い合わせられません"


class RefLookupError(Exception):
    """npm registry に mdmark の develop のバージョンを問い合わせられなかった（jsDelivr が配らない場合を含む）。"""

    def __init__(self, reason: str, *, retry_at: float | None) -> None:
        super().__init__(f"{_LOOKUP_FAILED}: {reason}")
        # 問い合わせられなかった理由（標準エラーの 1 行に使用する）
        self.reason = reason
        # 上限を超えた応答（429）の Retry-After が示した、問い合わせ直せる時刻（UNIX 時刻の秒）。示さないときは None
        self.retry_at = retry_at


class MdmarkRefResolver:
    """設定の mdmark のバージョンを ref に解決し、`latest` の問い合わせの結果を `REF_HOLD_SEC` 保持する。

    問い合わせは別のスレッドで続け、呼び出しは、問い合わせを始めてから上限までの間のみ結果を待つ。配信の要求ごとのスレッドから呼ばれるので、保持をロックで守る。
    """

    def __init__(
        self,
        *,
        fetch: Callable[[], str] | None = None,
        check: Callable[[str], None] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
    ) -> None:
        self._fetch = fetch_develop_version if fetch is None else fetch
        self._check = check_dist_served if check is None else check
        self._monotonic = monotonic
        self._wall = wall
        # 前に問い合わせた完全なバージョン
        self._held_ref: str | None = None
        # 保持の期限（monotonic の値）。この時刻より前は問い合わせない
        self._held_until = 0.0
        # 実行中の問い合わせの終了を知らせる合図（無ければ None）と、結果を待つ期限と、待たずに返却したことを記録したか
        self._running: threading.Event | None = None
        self._wait_until = 0.0
        self._is_late_reported = False
        self._lock = threading.Lock()

    def resolve(self, version: str | None, *, wait_for_result: bool = False) -> str:
        """設定の mdmark のバージョンを ref にする。`wait_for_result` が真なら、問い合わせの終了まで待つ。"""
        # 受け付けるタグを指定している: 問い合わせずに v を除いたバージョンにする
        if version is not None and version != MDMARK_LATEST:
            if is_supported_tag(version):
                return tag_to_version(version)
            # 受け付けないタグ: latest と同じく develop のバージョンにする
            _logger.warning("mdmark の %s は受け付けないタグのため、develop のバージョンを使います", version)
        with self._lock:
            # 保持している間: 前の結果（問い合わせられなかったときは前のバージョンか develop）を返却する
            if self._monotonic() < self._held_until:
                return self._held_ref or MDMARK_DEVELOP_TAG
            running = self._running
            # 実行中の問い合わせが無い: 別のスレッドで始める
            if running is None:
                running = threading.Event()
                self._running = running
                self._wait_until = time.monotonic() + wait_limits.sec("mdmark.version_wait")
                self._is_late_reported = False
                threading.Thread(
                    target=self._lookup, args=(running,), name="mindstella-mdmark-ref", daemon=True
                ).start()
            # 問い合わせ 1 件につき期限は 1 つ: 期限の後の呼び出しは待たない
            remaining = max(self._wait_until - time.monotonic(), 0.0)
        finished = running.wait(None if wait_for_result else remaining)
        with self._lock:
            ref = self._held_ref or MDMARK_DEVELOP_TAG
            # 上限までに終わらない: 問い合わせを続けたまま、前のバージョンか develop を使用する
            if not finished and not self._is_late_reported:
                self._is_late_reported = True
                _logger.warning(
                    "mdmark の ref の問い合わせが終わらないため %s を使います（%s）",
                    ref,
                    wait_limits.describe("mdmark.version_wait"),
                )
            return ref

    def is_settled(self, version: str | None, ref: str) -> bool:
        """`ref` が `version` を解決した最新の結果で、実行中の問い合わせで変わる可能性が無いかを返却する。"""
        # 受け付けるタグ: 問い合わせずに ref が決まる
        if version is not None and version != MDMARK_LATEST and is_supported_tag(version):
            return True
        with self._lock:
            return self._running is None and ref == (self._held_ref or MDMARK_DEVELOP_TAG)

    def _lookup(self, finished: threading.Event) -> None:
        """develop のバージョンを問い合わせて配布を確認し、結果と保持の期限を記録して、待っている呼び出しへ知らせる。"""
        try:
            try:
                fetched = self._fetch()
                # 保持しているバージョンと違う: jsDelivr が配ることを確認してから切り替える
                if fetched != self._held_ref:
                    self._check(fetched)
            except RefLookupError as error:
                self._hold_failure(error)
            else:
                with self._lock:
                    self._held_ref = fetched
                    self._held_until = self._monotonic() + REF_HOLD_SEC
        finally:
            with self._lock:
                self._running = None
            finished.set()

    def _hold_failure(self, error: RefLookupError) -> None:
        """問い合わせられなかったことを保持する。上限を超えた応答が示した時刻が遅ければ、その時刻まで問い合わせない。"""
        with self._lock:
            _logger.warning(
                "mdmark の ref を問い合わせられないため %s を使います: %s",
                self._held_ref or MDMARK_DEVELOP_TAG,
                error.reason,
            )
            now = self._monotonic()
            held_until = now + REF_HOLD_SEC
            if error.retry_at is not None:
                held_until = max(held_until, now + (error.retry_at - self._wall()))
            self._held_until = held_until


def _connect(base_url: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    """基点の URL に接続し、接続と 1 回の読み取りをそれぞれ timeout 秒まで待つ接続と、基点のパス（末尾の `/` を除く）を返却する。"""
    parts = urlsplit(base_url)
    connection_class = (
        http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    )
    connection = connection_class(parts.netloc, timeout=timeout)
    try:
        connection.connect()
    except BaseException:
        connection.close()
        raise
    return connection, parts.path.rstrip("/")


def fetch_develop_version() -> str:
    """npm registry の `GET /{MDMARK_NPM_PACKAGE}` で `dist-tags.{MDMARK_DEVELOP_TAG}` の完全なバージョンを返却する。"""
    connection: http.client.HTTPConnection | None = None
    try:
        connection, base_path = _connect(
            NPM_REGISTRY_BASE_URL, wait_limits.sec("npm_registry.request")
        )
        connection.request(
            "GET",
            f"{base_path}/{MDMARK_NPM_PACKAGE}",
            headers={"Accept": "application/vnd.npm.install-v1+json", "User-Agent": "mindstella"},
        )
        response = connection.getresponse()
        body = response.read().decode("utf-8", errors="replace")
        # 上限を超えた: 問い合わせ直せる時刻を添える
        if response.status == HTTPStatus.TOO_MANY_REQUESTS:
            msg = f"HTTP {response.status}"
            raise RefLookupError(
                msg, retry_at=_retry_at(response.getheader("Retry-After"))
            )
        # 200 以外: 問い合わせられないとする
        if response.status != HTTPStatus.OK:
            msg = f"HTTP {response.status}"
            raise RefLookupError(msg, retry_at=None)
        return _develop_version_of(body)
    except (OSError, http.client.HTTPException) as error:
        raise RefLookupError(_failure_text(error, "npm_registry.request"), retry_at=None) from error
    finally:
        if connection is not None:
            connection.close()


def _develop_version_of(body: str) -> str:
    """npm registry の応答の本文から `dist-tags.{MDMARK_DEVELOP_TAG}` の完全なバージョンを取り出す。"""
    try:
        loaded = cast("object", json.loads(body))
    except json.JSONDecodeError as error:
        msg = f"JSON ではない本文: {body[:40]}"
        raise RefLookupError(msg, retry_at=None) from error
    # JSON のオブジェクトの値は検証の前の object のまま参照する
    dist_tags = (
        cast("dict[object, object]", loaded).get("dist-tags") if isinstance(loaded, dict) else None
    )
    version = (
        cast("dict[object, object]", dist_tags).get(MDMARK_DEVELOP_TAG)
        if isinstance(dist_tags, dict)
        else None
    )
    # dist-tags.develop が無いか完全なバージョンの形式でない: 問い合わせられないとする
    if not isinstance(version, str) or NPM_VERSION.fullmatch(version) is None:
        msg = f"dist-tags.{MDMARK_DEVELOP_TAG} が完全なバージョンではありません: {version!r}"
        raise RefLookupError(
            msg,
            retry_at=None,
        )
    return version


def tag_to_version(tag: str) -> str:
    """設定の `mdmark.version` のタグ（`v{X}.{Y}.{Z}`）を npm のバージョン（`{X}.{Y}.{Z}`）にする。"""
    matched = MDMARK_TAG.fullmatch(tag)
    # 形式に合わない: 設定のスキーマが検査済みのため、届くのは呼び出し側の誤り
    if matched is None:
        msg = f"mdmark のバージョンのタグの形式ではありません: {tag}"
        raise ValueError(msg)
    return matched.group(1)


def is_supported_tag(tag: str) -> bool:
    """設定の `mdmark.version` のタグが `SUPPORTED_TAG_AFTER` より後かを返却する。"""
    matched = MDMARK_TAG.fullmatch(tag)
    if matched is None:
        return False
    major, minor, patch = (int(part) for part in matched.group(1).split("."))
    return (major, minor, patch) > SUPPORTED_TAG_AFTER


def source_ref(version: str) -> str:
    """mdmark の ref を、配る書き出しのライセンス表示の入手先に実在する GitHub の ref にする。"""
    develop_build = DEVELOP_BUILD_VERSION.fullmatch(version)
    # develop のビルド: 配布物の commit の短縮 SHA
    if develop_build is not None:
        return develop_build.group(1)
    # プレリリースを持たないバージョン: タグ（v{X}.{Y}.{Z}）
    if NPM_VERSION.fullmatch(version) is not None and "-" not in version:
        return f"v{version}"
    # それ以外（develop）: そのまま
    return version


def check_dist_served(ref: str) -> None:
    """jsDelivr が `ref` の mdmark の `dist/index.js` を配るかを、`Range: bytes=0-0` の GET で確認する。

    200 か 206 でなければ `RefLookupError` を送出する。応答の頭だけを読み込み、本文は読み込まない。
    """
    connection: http.client.HTTPConnection | None = None
    try:
        connection, base_path = _connect(
            JSDELIVR_BASE_URL, wait_limits.sec("jsdelivr.request")
        )
        connection.request(
            "GET",
            f"{base_path}/npm/{MDMARK_NPM_PACKAGE}@{ref}/dist/index.js",
            headers={"Range": "bytes=0-0", "User-Agent": "mindstella"},
        )
        status = connection.getresponse().status
        # 200・206 以外: jsDelivr がまだ配らないとする
        if status not in _SERVED_STATUSES:
            msg = f"jsDelivr が配らない: HTTP {status}"
            raise RefLookupError(msg, retry_at=None)
    except (OSError, http.client.HTTPException) as error:
        raise RefLookupError(_failure_text(error, "jsdelivr.request"), retry_at=None) from error
    finally:
        if connection is not None:
            connection.close()


def _failure_text(error: BaseException, name: str) -> str:
    """通信の失敗の種類と理由を返却する。時間切れなら、上限の秒数と設定のキーを添える。"""
    return f"{type(error).__name__}: {wait_limits.failure_reason(error, wait_limits.describe(name))}"


def _retry_at(retry_after: str | None) -> float | None:
    """`Retry-After`（秒）から、問い合わせ直せる時刻を返却する。"""
    # Retry-After が秒: いまからその秒後
    if retry_after is not None and retry_after.strip().isdigit():
        return time.time() + int(retry_after.strip())
    return None


# 常駐サーバーに 1 つの解決器（初めて呼ばれたときに作る）
_resolver: MdmarkRefResolver | None = None
_resolver_lock = threading.Lock()


def resolve_ref(version: str | None) -> str:
    """常駐サーバーに 1 つの解決器で、設定の mdmark のバージョンを ref にする（配信と配る書き出しが同じ保持を使用する）。"""
    return _shared_resolver().resolve(version)


def resolve_ref_for_export(version: str | None) -> str:
    """`resolve_ref` と同じ解決器で、問い合わせの終了まで待って ref にする。"""
    return _shared_resolver().resolve(version, wait_for_result=True)


def is_ref_settled(version: str | None, ref: str) -> bool:
    """`resolve_ref` と同じ解決器で、`ref` が最新の結果で、実行中の問い合わせで変わる可能性が無いかを返却する。"""
    return _shared_resolver().is_settled(version, ref)


def _shared_resolver() -> MdmarkRefResolver:
    """常駐サーバーに 1 つの解決器を返却する。"""
    global _resolver
    with _resolver_lock:
        # 解決器が無い: 作る時点のモジュールの fetch_develop_version・check_dist_served を指定して作る
        if _resolver is None:
            _resolver = MdmarkRefResolver(fetch=fetch_develop_version, check=check_dist_served)
        return _resolver
