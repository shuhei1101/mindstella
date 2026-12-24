"""ワークスペースのテキストの取得（GET /text/{path}）の結合テスト。"""

from __future__ import annotations

import http.client
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

from .http_helpers import HTTP_TIMEOUT_SEC, workspace_path

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import MakeItem, MakeWorkspace

# 取り込みのマーカーを持つ docs/ の部品の本文
OVERVIEW_TEXT = '# 部品の概要\n\n日本語の本文。\n\n<!-- include: {"path": "../../files/prompt.txt"} -->\n'

# files/ のテキストの本文（日本語の 5 行）
PROMPT_TEXT = "1 行目の指示\n2 行目の指示\n3 行目の指示\n4 行目の指示\n5 行目の指示\n"

# 画像のファイルの中身（png の頭のバイトを持ち、UTF-8 として読めない）
SHOT_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24

# ワークスペースの外部に配置するファイルの中身の目印
OUTSIDE_MARK = b"outside-secret"

# 大きさの上限（text_serve.py の TEXT_MAX_BYTES と同じ値。常駐サーバーは別のプロセスのため差し替えられない）
TEXT_MAX_BYTES = 1048576


@dataclass(frozen=True)
class RawResult:
    """本文をバイト列のまま持つ HTTP の応答。ヘッダー名は小文字で引く。"""

    status: int
    headers: dict[str, str]
    body: bytes


def _get(base_url: str, path: str, headers: dict[str, str] | None = None) -> RawResult:
    """配信の URL のワークスペースの経路の下のパスを、正規化せずに 1 回 GET し、本文をバイト列で返却する。"""
    parts = urlsplit(base_url)
    assert parts.hostname is not None
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=HTTP_TIMEOUT_SEC)
    try:
        connection.request("GET", workspace_path(base_url, path), headers=headers or {})
        response = connection.getresponse()
        return RawResult(
            status=response.status,
            headers={name.lower(): value for name, value in response.getheaders()},
            body=response.read(),
        )
    finally:
        connection.close()


def _port(url: str) -> int:
    """配信の URL のポートを返却する。"""
    port = urlsplit(url).port
    assert port is not None
    return port


def _put(root: Path, relative: str, data: bytes) -> None:
    """ワークスペースの直下からの relative のファイルを配置する。"""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_normal(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """docs/・files/ の下のテキストのファイルの本文を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _put(root, "docs/parts/overview.mark.md", OVERVIEW_TEXT.encode("utf-8"))
    _put(root, "files/prompt.txt", PROMPT_TEXT.encode("utf-8"))
    url = serve_preview(root)
    # 実行
    overview = _get(url, "/text/docs/parts/overview.mark.md")
    prompt = _get(url, "/text/files/prompt.txt")
    # 検証
    assert overview.status == 200
    assert overview.headers["content-type"] == "text/plain; charset=utf-8"
    assert overview.headers["content-security-policy"] == "sandbox"
    assert overview.headers["cache-control"] == "no-cache"
    assert overview.body.decode("utf-8") == OVERVIEW_TEXT
    assert prompt.status == 200
    assert prompt.headers["content-type"] == "text/plain; charset=utf-8"
    assert prompt.headers["content-security-policy"] == "sandbox"
    assert prompt.headers["cache-control"] == "no-cache"
    assert prompt.body.decode("utf-8") == PROMPT_TEXT


@pytest.mark.parametrize(
    "path",
    [
        pytest.param("/text/docs/missing.md", id="missing"),
        pytest.param("/text/.mindstella/decisions.yaml", id="records"),
        pytest.param("/text/docs/../.mindstella/decisions.yaml", id="parent"),
        pytest.param("/text/docs/%2e%2e/%2e%2e/outside.txt", id="encoded_parent"),
        pytest.param("/text/docs/outside.md", id="symlink"),
        pytest.param("/text/README.md", id="root_file"),
        pytest.param("/text/docs/", id="folder"),
    ],
)
def test_error_when_not_found_or_outside(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], path: str
) -> None:
    """無いファイルと、docs/・files/ の配下の外部を指すパスは 404 を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    outside = root.parent / "outside.txt"
    outside.write_bytes(OUTSIDE_MARK)
    (root / "docs").mkdir(exist_ok=True)
    (root / "docs" / "outside.md").symlink_to(outside)
    readme = b"readme-secret"
    (root / "README.md").write_bytes(readme)
    url = serve_preview(root)
    # 実行（`..` は正規化せずにそのまま送信する）
    result = _get(url, path)
    # 検証
    assert result.status == 404
    assert result.headers["content-type"].startswith("application/problem+json")
    assert b"items:" not in result.body
    assert OUTSIDE_MARK not in result.body
    assert readme not in result.body


def test_error_when_not_text(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """UTF-8 として読めないファイルは 404 を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _put(root, "files/shot.png", SHOT_BYTES)
    url = serve_preview(root)
    # 実行
    not_text = _get(url, "/text/files/shot.png")
    missing = _get(url, "/text/files/missing.png")
    # 検証
    assert not_text.status == 404
    assert not_text.headers["content-type"].startswith("application/problem+json")
    assert SHOT_BYTES not in not_text.body
    assert json.loads(not_text.body)["type"] != json.loads(missing.body)["type"]


def test_error_when_too_large(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """大きさの上限を超えるファイルは読まずに 413 を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _put(root, "files/large.txt", b"a" * (TEXT_MAX_BYTES + 1))
    url = serve_preview(root)
    # 実行
    result = _get(url, "/text/files/large.txt")
    # 検証
    assert result.status == 413
    assert result.headers["content-type"].startswith("application/problem+json")
    assert b"aaaa" not in result.body


def test_error_when_host_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """Host が端末の中の名前でなければ本文を返却しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    _put(root, "files/prompt.txt", PROMPT_TEXT.encode("utf-8"))
    url = serve_preview(root)
    # 実行
    result = _get(url, "/text/files/prompt.txt", {"Host": f"attacker.example:{_port(url)}"})
    # 検証
    assert result.status == 403
    assert PROMPT_TEXT.encode("utf-8") not in result.body
