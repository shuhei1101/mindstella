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

if TYPE_CHECKING:
    from collections.abc import Callable

_logger = logging.getLogger(__name__)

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

# 1 回の問い合わせで接続を待つ秒数（npm registry を 1,000 回測った接続の p99.9 0.056 秒 + 余裕 50% を秒に切り上げ）
CONNECT_TIMEOUT_SEC = 1

# 接続した後、応答を読み込み終えるまでの 1 回の読み取りを待つ秒数（同じ実測の読み取りの p99.9 0.091 秒 + 余裕 50% を秒に切り上げ）
READ_TIMEOUT_SEC = 1

# 問い合わせたバージョンの配布物を jsDelivr が配るかを確認する基点（確認するたびに読み込む。結合テストは偽のサーバーに差し替える）
JSDELIVR_BASE_URL = "https://cdn.jsdelivr.net"

# jsDelivr の確認で接続を待つ秒数（Range の GET を 1,000 回測った接続の p99.9 0.038 秒 + 余裕 50% を秒に切り上げ）
DIST_CONNECT_TIMEOUT_SEC = 1

# jsDelivr の確認で、接続した後に応答の頭を読み込み終えるまでを待つ秒数（同じ実測の読み取りの p99.9 1.30 秒 + 余裕 50%）
DIST_READ_TIMEOUT_SEC = 2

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

    配信の要求ごとのスレッドから呼ばれるので、問い合わせと保持をロックで守る。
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
        self._lock = threading.Lock()

    def resolve(self, version: str | None) -> str:
        """設定の mdmark のバージョンを ref にする。"""
        # 受け付けるタグを指定している: 問い合わせずに v を除いたバージョンにする
        if version is not None and version != MDMARK_LATEST:
            if is_supported_tag(version):
                return tag_to_version(version)
            # 受け付けないタグ: latest と同じく develop のバージョンにする
            _logger.warning("mdmark の %s は受け付けないタグのため、develop のバージョンを使います", version)
        with self._lock:
            now = self._monotonic()
            # 保持している間: 前の結果（問い合わせられなかったときは前のバージョンか develop）を返却する
            if now < self._held_until:
                return self._held_ref or MDMARK_DEVELOP_TAG
            try:
                fetched = self._fetch()
                # 保持しているバージョンと違う: jsDelivr が配ることを確認してから切り替える
                if fetched != self._held_ref:
                    self._check(fetched)
            except RefLookupError as error:
                # 問い合わせられない: 失敗も保持し、上限を超えた応答が示した時刻が遅ければその時刻まで問い合わせない
                _logger.warning(
                    "mdmark の ref を問い合わせられないため %s を使います: %s",
                    self._held_ref or MDMARK_DEVELOP_TAG,
                    error.reason,
                )
                held_until = now + REF_HOLD_SEC
                if error.retry_at is not None:
                    held_until = max(held_until, now + (error.retry_at - self._wall()))
                self._held_until = held_until
                return self._held_ref or MDMARK_DEVELOP_TAG
            self._held_ref = fetched
            self._held_until = now + REF_HOLD_SEC
            return fetched


def _connect(base_url: str, connect_timeout: float, read_timeout: float) -> tuple[
    http.client.HTTPConnection, str
]:
    """基点の URL に接続し、読み取りの待ちを短くした接続と、基点のパス（末尾の `/` を除く）を返却する。"""
    parts = urlsplit(base_url)
    connection_class = (
        http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    )
    connection = connection_class(parts.netloc, timeout=connect_timeout)
    try:
        connection.connect()
    except BaseException:
        connection.close()
        raise
    if connection.sock is not None:
        connection.sock.settimeout(read_timeout)
    return connection, parts.path.rstrip("/")


def fetch_develop_version() -> str:
    """npm registry の `GET /{MDMARK_NPM_PACKAGE}` で `dist-tags.{MDMARK_DEVELOP_TAG}` の完全なバージョンを返却する。"""
    connection: http.client.HTTPConnection | None = None
    try:
        connection, base_path = _connect(
            NPM_REGISTRY_BASE_URL, CONNECT_TIMEOUT_SEC, READ_TIMEOUT_SEC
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
        msg = f"{type(error).__name__}: {error}"
        raise RefLookupError(msg, retry_at=None) from error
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
            JSDELIVR_BASE_URL, DIST_CONNECT_TIMEOUT_SEC, DIST_READ_TIMEOUT_SEC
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
        msg = f"{type(error).__name__}: {error}"
        raise RefLookupError(msg, retry_at=None) from error
    finally:
        if connection is not None:
            connection.close()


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
    global _resolver
    with _resolver_lock:
        # 解決器が無い: 作る時点のモジュールの fetch_develop_version・check_dist_served を指定して作る
        if _resolver is None:
            _resolver = MdmarkRefResolver(fetch=fetch_develop_version, check=check_dist_served)
        resolver = _resolver
    return resolver.resolve(version)
