"""ワークスペースのファイルのフォルダのパスの解決・Range の解釈・検証の値・返却する範囲の決定・分けた書き出し。"""

from __future__ import annotations

import email.utils
import re
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Literal
from urllib.parse import unquote

if TYPE_CHECKING:
    import os
    from collections.abc import Callable
    from pathlib import Path

# 記録のフォルダ `.mindstella/` の中のファイルのフォルダの名前
FILES_DIR = "files"

# 配信がファイルを返却するパスの頭
FILES_PATH = "/files/"

# 小文字の拡張子から検索する Content-Type（表に無い拡張子は _FILE_DEFAULT_TYPE）
FILE_TYPES: dict[str, str] = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}
_FILE_DEFAULT_TYPE = "application/octet-stream"

# ファイルから参照して応答へ書き出す 1 回のバイト数（配信が音声の本文を読み込む単位と同じ）
FILE_WRITE_CHUNK = 65536

# `/files/` の全ての応答（404 を含む）に付ける、直接開いたときにスクリプトを動かさないヘッダー
FILE_SECURITY_HEADERS: tuple[tuple[str, str], ...] = (
    ("X-Content-Type-Options", "nosniff"),
    ("Content-Security-Policy", "sandbox"),
)

# 200・206・304・416 に共通して付けるヘッダー（`Cache-Control` は要求のバージョンで分けるため含めない）
FILE_HEADERS: tuple[tuple[str, str], ...] = (
    ("Accept-Ranges", "bytes"),
    *FILE_SECURITY_HEADERS,
)

# `?v=` が今の `ETag` と合う要求に付ける `Cache-Control`（上書きすると URL が変わるため、同じ URL の中身は変わらない）
FILE_CACHE_IMMUTABLE = "public, max-age=31536000, immutable"

# `?v=` が無いか今の `ETag` と合わない要求に付ける `Cache-Control`（使用する前に検証の値で確かめさせる）
FILE_CACHE_REVALIDATE = "no-cache"

# 弱い `ETag` の頭
_WEAK_ETAG_PREFIX = "W/"

# `bytes=` より後ろの 1 つの範囲（先頭・末尾のどちらかが空でもよい）
_RANGE_PATTERN = re.compile(r"(\d*)-(\d*)")


@dataclass(frozen=True, slots=True, kw_only=True)
class FilePlan:
    """書き出す前に決めた、ステータス・ヘッダー・書き出すファイルの範囲。"""

    # 200 / 206 / 304 / 416
    status: int
    content_type: str
    # 書き出すファイル（解決済みの絶対パス）
    path: Path
    size: int
    # 書き出す最初のバイトの位置と、書き出すバイト数（304・416 はどちらも 0）
    start: int
    length: int
    # Content-Type と Content-Length のほかに付けるヘッダー
    headers: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class FileRequest:
    """配信が要求から取り出して `plan_file` へ指定する、応答を変える値の組。"""

    # `Range` の値
    range: str | None = None
    # クエリ `v` の値（パーセントエンコードを戻したもの。引用符を含む `ETag` の値）
    version: str | None = None
    if_none_match: str | None = None
    if_modified_since: str | None = None
    if_range: str | None = None


def resolve_file(files_dir: Path, sub_path: str) -> Path | None:
    """`/files/` より後ろのパスを、ファイルのフォルダの配下の通常のファイルに解決する。外部を指す・無い・フォルダなら None。"""
    decoded = unquote(sub_path)
    # 空のパスと NUL を含むパスはファイルを指さない
    if not decoded or "\0" in decoded:
        return None
    base = files_dir.resolve()
    # シンボリックリンクをたどった先で、フォルダの配下かを確認する
    target = (files_dir / decoded).resolve()
    if not target.is_relative_to(base):
        return None
    # 無い・フォルダは返却しない
    if not target.is_file():
        return None
    return target


def parse_range(header: str | None, size: int) -> tuple[int, int] | Literal["whole", "unsatisfiable"]:
    """`Range` の値とファイルの大きさから、返却する範囲（始めと終わり。どちらも含む）を求める。"""
    # Range が無い・バイト以外の単位は全体を返却する
    if header is None or not header.startswith("bytes="):
        return "whole"
    spec = header.removeprefix("bytes=")
    # 複数の範囲は受けず、全体を返却する
    if "," in spec:
        return "whole"
    matched = _RANGE_PATTERN.fullmatch(spec.strip())
    # 構造の合わない値（数字以外・両方が空）は全体を返却する
    if matched is None or (not matched[1] and not matched[2]):
        return "whole"
    first, last = matched[1], matched[2]
    if not first:
        # 末尾からの長さ: 長さ 0 と空のファイルは返却できる範囲が無い
        suffix = int(last)
        if size == 0 or suffix == 0:
            return "unsatisfiable"
        return (max(size - suffix, 0), size - 1)
    start = int(first)
    # 始めが終わりより後ろの値は全体を返却する
    if last and start > int(last):
        return "whole"
    # 始めがファイルの外部
    if start >= size:
        return "unsatisfiable"
    end = size - 1 if not last else min(int(last), size - 1)
    return (start, end)


def file_validators(stat: os.stat_result) -> tuple[str, str]:
    """ファイルの `stat` から `ETag`（更新日時のナノ秒と大きさの 16 進）と `Last-Modified` を返却する。"""
    etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    return etag, email.utils.formatdate(stat.st_mtime, usegmt=True)


def etag_matches(if_none_match: str, etag: str) -> bool:
    """`If-None-Match` のどれかが `*` か、`ETag` と弱い比較（両方の `W/` を除いて比べる）で一致するかを返却する。"""
    current = etag.removeprefix(_WEAK_ETAG_PREFIX)
    candidates = [value.strip() for value in if_none_match.split(",")]
    return any(value == "*" or value.removeprefix(_WEAK_ETAG_PREFIX) == current for value in candidates)


def is_not_modified(request: FileRequest, *, etag: str, mtime: float) -> bool:
    """要求が今のファイルを既に持っている（304 を返却する）かを返却する。"""
    # If-None-Match がある: それのみで判定し、If-Modified-Since は参照しない
    if request.if_none_match is not None:
        return etag_matches(request.if_none_match, etag)
    if request.if_modified_since is None:
        return False
    try:
        since = email.utils.parsedate_to_datetime(request.if_modified_since)
    except (TypeError, ValueError):
        # 読めない日付は無いものとして扱う
        return False
    # 更新日時を秒に切り捨てた値が指定の日時以前なら、持っているファイルは今のもの
    return int(mtime) <= since.timestamp()


def plan_file(path: Path, request: FileRequest) -> FilePlan:
    """解決したファイルと要求の条件（`Range`・検証の値・バージョン）から、200・206・304・416 のどれで何を書き出すかを決める。"""
    # 1. stat を 1 回参照し、検証の値と Content-Type を求める
    stat = path.stat()
    size = stat.st_size
    etag, last_modified = file_validators(stat)
    content_type = FILE_TYPES.get(path.suffix.lower(), _FILE_DEFAULT_TYPE)
    # 2. バージョンが今のファイルと合う要求のみ長期のキャッシュにする
    cache = FILE_CACHE_IMMUTABLE if request.version == etag else FILE_CACHE_REVALIDATE
    headers: tuple[tuple[str, str], ...] = (
        *FILE_HEADERS,
        ("Cache-Control", cache),
        ("ETag", etag),
        ("Last-Modified", last_modified),
    )
    # 3. 今のファイルを既に持っている: 本文を持たない 304
    if is_not_modified(request, etag=etag, mtime=stat.st_mtime):
        return FilePlan(
            status=HTTPStatus.NOT_MODIFIED,
            content_type=content_type,
            path=path,
            size=size,
            start=0,
            length=0,
            headers=headers,
        )
    # 4. If-Range が今の検証の値と合わない: Range が無いものとして全体を返却する
    range_header = request.range
    if request.if_range is not None and request.if_range not in (etag, last_modified):
        range_header = None
    # 5. 範囲を求める
    resolved = parse_range(range_header, size)
    if resolved == "whole":
        # 全体
        return FilePlan(
            status=HTTPStatus.OK,
            content_type=content_type,
            path=path,
            size=size,
            start=0,
            length=size,
            headers=headers,
        )
    if resolved == "unsatisfiable":
        # ファイルの範囲外: 本文を持たない 416（キャッシュさせない）
        return FilePlan(
            status=HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
            content_type=content_type,
            path=path,
            size=size,
            start=0,
            length=0,
            headers=(
                *FILE_HEADERS,
                ("Cache-Control", FILE_CACHE_REVALIDATE),
                ("ETag", etag),
                ("Last-Modified", last_modified),
                ("Content-Range", f"bytes */{size}"),
            ),
        )
    # 1 つの範囲
    start, end = resolved
    return FilePlan(
        status=HTTPStatus.PARTIAL_CONTENT,
        content_type=content_type,
        path=path,
        size=size,
        start=start,
        length=end - start + 1,
        headers=(*headers, ("Content-Range", f"bytes {start}-{end}/{size}")),
    )


def write_file(plan: FilePlan, write: Callable[[bytes], object]) -> None:
    """計画の範囲を FILE_WRITE_CHUNK ずつ参照して、指定した書き込みの関数へ指定する。"""
    if plan.length == 0:
        return
    remaining = plan.length
    with plan.path.open("rb") as stream:
        stream.seek(plan.start)
        while remaining > 0:
            chunk = stream.read(min(FILE_WRITE_CHUNK, remaining))
            # 書き出す途中でファイルが縮んだ
            if not chunk:
                return
            write(chunk)
            remaining -= len(chunk)
