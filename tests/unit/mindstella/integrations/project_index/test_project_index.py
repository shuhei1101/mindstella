"""project_index.py（project-index の端末の設定の API と読み取り API の呼び出し）の単体テスト。"""

from __future__ import annotations

import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, override

import pytest
import yaml
from mcp.types import CallToolResult, TextContent

import port_helpers
from fakes import fake_like, ignoring_args
from json_values import as_dict
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import (
    DocMissingError,
    ProjectIndexError,
    ProjectIndexUnreachableError,
)
from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# 1 つの要求への応答（ステータスと JSON の本文）
Reply = tuple[int, dict[str, object]]


class FakeProjectIndex:
    """受けた要求を記録し、メソッドとパスごとに決めた応答を順に返却する HTTP のサーバー。"""

    def __init__(self, replies: dict[tuple[str, str], list[Reply]]) -> None:
        """応答の並びを持ち、空きポートで待ち受ける。"""
        self.replies = replies
        self.requests: list[tuple[str, str, object]] = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            """決めた応答を返却する。"""

            def _reply(self) -> None:
                """本文を読み込んで記録し、応答を返却する。"""
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                body = json.loads(raw) if raw else None
                fake.requests.append((self.command, self.path, body))
                queue = fake.replies.get((self.command, self.path.split("?")[0])) or [(404, {})]
                status, payload = queue.pop(0) if len(queue) > 1 else queue[0]
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PATCH = do_PUT = do_DELETE = _reply

            @override
            def log_message(self, format: str, *args: object) -> None:
                """記録を出さない。"""

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        """待ち受けを閉じる。"""
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def fake_pi() -> Iterator[Callable[[dict[tuple[str, str], list[Reply]]], FakeProjectIndex]]:
    """応答を決めた偽の project-index を作る関数を返却し、テストの後に閉じる。"""
    servers: list[FakeProjectIndex] = []

    def make(replies: dict[tuple[str, str], list[Reply]]) -> FakeProjectIndex:
        """偽の project-index を起動する。"""
        server = FakeProjectIndex(replies)
        servers.append(server)
        return server

    yield make
    for server in servers:
        server.close()


def _unused_port() -> int:
    """待ち受けていないポートを返却する。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = server.server_address[1]
    server.server_close()
    return port


def test_get_settings(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """応答の JSON をそのまま返却する。"""
    payload: dict[str, object] = {"settingsPath": "/s.yaml", "sources": [], "version": "v1"}
    server = fake_pi({("GET", "/settings/sources"): [(200, payload)]})
    assert project_index.get_settings(server.port) == payload


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        pytest.param((201, {"result": "added"}), "added", id="added"),
        pytest.param((409, {"result": "exists", "same": True}), "exists_same", id="same"),
        pytest.param(
            (409, {"result": "exists", "same": False}), "exists_different", id="different"
        ),
    ],
)
def test_add_source(reply: Reply, expected: str, fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """201・409 の same で結果を分け、本文を {source: row, expectedVersion} で送信する（正常系）。"""
    # 準備
    server = fake_pi(
        {("GET", "/settings/sources"): [(200, {"version": "v1"})], ("POST", "/settings/sources"): [reply]}
    )
    row: dict[str, object] = {"id": "w", "config": "/w/.mindstella/dev-docs.yaml"}
    # 実行
    result = project_index.add_source(server.port, row)
    # 検証
    assert result == expected
    assert server.requests[-1][2] == {"source": row, "expectedVersion": "v1"}


def test_add_source_version_conflict(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """内容のバージョンの不一致は 1 回だけ再取得して再送信する（正常系）。"""
    # 準備
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"}), (200, {"version": "v2"})],
            ("POST", "/settings/sources"): [(409, {"current": "v2"}), (201, {"result": "added"})],
        }
    )
    row: dict[str, object] = {"id": "w", "config": "/w/.mindstella/dev-docs.yaml"}
    # 実行
    result = project_index.add_source(server.port, row)
    # 検証
    assert result == "added"
    gets = [path for method, path, _body in server.requests if method == "GET"]
    posts = [body for method, _path, body in server.requests if method == "POST"]
    assert len(gets) == 2
    assert posts == [
        {"source": row, "expectedVersion": "v1"},
        {"source": row, "expectedVersion": "v2"},
    ]


def test_add_source_version_conflict_twice(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """内容のバージョンの不一致が 2 回続けば ProjectIndexError（異常系）。"""
    # 準備
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"})],
            ("POST", "/settings/sources"): [(409, {"current": "v2"})],
        }
    )
    # 実行・検証
    with pytest.raises(ProjectIndexError) as caught:
        project_index.add_source(server.port, {"id": "w"})
    assert caught.value.status == 409


def test_add_source_error(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """422・500 と、待ち受けていないポートは ProjectIndexError を送出する。"""
    for status in (422, 500):
        server = fake_pi(
            {
                ("GET", "/settings/sources"): [(200, {"version": "v1"})],
                ("POST", "/settings/sources"): [(status, {"detail": "x"})],
            }
        )
        with pytest.raises(ProjectIndexError) as caught:
            project_index.add_source(server.port, {"id": "w"})
        assert caught.value.status == status
    with pytest.raises(ProjectIndexError) as caught:
        project_index.add_source(_unused_port(), {"id": "w"})
    assert caught.value.status is None


def test_patch_source(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """バージョンを付けて送信し、409 なら 1 回だけバージョンを引き直して再送信する。"""
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"}), (200, {"version": "v2"})],
            ("PATCH", "/settings/sources/w"): [(409, {"current": "v2"}), (200, {"version": "v3"})],
        }
    )
    project_index.patch_source(server.port, "w", {"outside_read": False})
    patches = [body for method, _path, body in server.requests if method == "PATCH"]
    assert patches == [
        {"expectedVersion": "v1", "source": {"outside_read": False}},
        {"expectedVersion": "v2", "source": {"outside_read": False}},
    ]


def test_patch_source_conflict_twice(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """2 回続けて 409 なら status が 409 の ProjectIndexError を送出する。"""
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"})],
            ("PATCH", "/settings/sources/w"): [(409, {})],
        }
    )
    with pytest.raises(ProjectIndexError) as caught:
        project_index.patch_source(server.port, "w", {"outside_read": False})
    assert caught.value.status == 409


@pytest.mark.parametrize("status", [pytest.param(409, id="conflict"), pytest.param(503, id="server_error")])
def test_patch_source_when_log_failures_disabled(
    fake_pi: Callable[..., FakeProjectIndex], tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    """記録しない指定では、失敗しても記録せずに送出する（異常系）。"""
    # 準備
    settings_path = tmp_path / "settings.yaml"
    _write_settings(settings_path)
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1", "settingsPath": str(settings_path)})],
            ("PATCH", "/settings/sources/w"): [(status, {})],
        }
    )
    caplog.set_level("INFO")
    # 実行・検証
    with pytest.raises(ProjectIndexError, match="を返しました（PATCH ") as caught:
        project_index.patch_source(server.port, "w", {"outside_read": False}, log_failures=False)
    assert caught.value.status == status
    assert caplog.records == []


def test_patch_source_when_unreachable(caplog: pytest.LogCaptureFixture) -> None:
    """つながらなければ ProjectIndexUnreachableError で、記録しない指定では記録しない（異常系）。"""
    # 準備
    port = _unused_port()
    caplog.set_level("INFO")
    # 実行・検証
    with pytest.raises(ProjectIndexUnreachableError, match="つながりません"):
        project_index.patch_source(port, "w", {"outside_read": False}, log_failures=False)
    assert caplog.records == []


def test_delete_source(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """バージョンを付けて送信し、409 なら 1 回だけ引き直して再送信する（正常系）。"""
    # 準備
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"}), (200, {"version": "v2"})],
            ("DELETE", "/settings/sources/w"): [(409, {"current": "v2"}), (200, {"version": "v3"})],
        }
    )
    # 実行
    result = project_index.delete_source(server.port, "w")
    # 検証
    assert result is True
    deletes = [path for method, path, _body in server.requests if method == "DELETE"]
    assert deletes == [
        "/settings/sources/w?expectedVersion=v1",
        "/settings/sources/w?expectedVersion=v2",
    ]


def test_delete_source_missing(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """行が無ければ偽を返却する（正常系）。"""
    # 準備
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1"})],
            ("DELETE", "/settings/sources/w"): [(404, {})],
        }
    )
    # 実行
    result = project_index.delete_source(server.port, "w")
    # 検証
    assert result is False


@pytest.mark.parametrize(
    ("replies", "expected"),
    [
        pytest.param([(409, dict[str, object]())], 409, id="conflict_twice"),
        pytest.param([(500, dict[str, object]())], 500, id="server_error"),
    ],
)
def test_delete_source_error(
    replies: list[Reply], expected: int, fake_pi: Callable[..., FakeProjectIndex]
) -> None:
    """409 が 2 回・500 は ProjectIndexError を送出する（異常系）。"""
    # 準備
    server = fake_pi(
        {("GET", "/settings/sources"): [(200, {"version": "v1"})], ("DELETE", "/settings/sources/w"): replies}
    )
    # 実行・検証
    with pytest.raises(ProjectIndexError) as caught:
        project_index.delete_source(server.port, "w")
    assert caught.value.status == expected


@pytest.mark.parametrize(
    ("docs", "expected"),
    [
        pytest.param([{"id": "flow-1", "path": "docs/flow.yaml"}], "docs/flow.yaml", id="found"),
        pytest.param([{"id": "other", "path": "docs/o.yaml"}], None, id="missing"),
    ],
)
def test_find_doc_path(
    docs: list[dict[str, str]], expected: str | None, fake_pi: Callable[..., FakeProjectIndex]
) -> None:
    """一覧から文書の ID でパスを引く。"""
    server = fake_pi({("GET", "/sources/aituber/docs"): [(200, {"documents": docs})]})
    assert project_index.find_doc_path(server.port, "aituber", "flow-1") == expected


@pytest.mark.parametrize(
    ("status", "expected"), [pytest.param(200, True, id="200"), pytest.param(404, False, id="404")]
)
def test_doc_exists(status: int, *, expected: bool, fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """200 は真、404 は偽を返却する。"""
    server = fake_pi({("GET", "/sources/aituber/docs/docs/flow.yaml"): [(status, {})]})
    assert project_index.doc_exists(server.port, "aituber", "docs/flow.yaml", "flow-1") is expected


@pytest.mark.parametrize(
    ("patterns", "folder", "expected"),
    [
        pytest.param(["/a/**"], "/a/b", True, id="glob"),
        pytest.param(["/a"], "/a", True, id="exact"),
        pytest.param(["/a"], "/a/b", False, id="exact-child"),
        pytest.param([], "/a", False, id="empty"),
    ],
)
def test_scope_includes(patterns: list[str], folder: str, *, expected: bool) -> None:
    """/** はその下に、/** の無いパスはそのフォルダだけに該当する。"""
    assert project_index.scope_includes(patterns, Path(folder)) is expected


def test_read_allowed_dirs(tmp_path: Path) -> None:
    """キーがあれば絶対パスの並び、キーもファイルも無ければ空の並びを返却する。"""
    settings = tmp_path / "settings.yaml"
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    settings.write_text(
        f"mindstella:\n  allowed_dirs:\n    - {allowed}\nsources: []\n", encoding="utf-8"
    )
    assert project_index.read_allowed_dirs(settings) == [allowed.resolve()]
    settings.write_text("sources: []\n", encoding="utf-8")
    assert project_index.read_allowed_dirs(settings) == []
    assert project_index.read_allowed_dirs(tmp_path / "none.yaml") == []


# 端末の設定のファイルの配信元の行
SETTINGS_ROWS = [
    {"id": "a", "config": ["/a/dev-docs.yaml"], "scope": {"read": ["/a/**"]}},
    {"config": ["/b/project-index.yaml"], "outside_read": False},
]


def _write_settings(path: Path) -> None:
    """配信元の行を持つ端末の設定のファイルを書き込む。"""
    path.write_text(
        yaml.safe_dump({"sources": SETTINGS_ROWS, "mindstella": {"allowed_dirs": []}}),
        encoding="utf-8",
    )


def test_reload_sources(fake_pi: Callable[..., FakeProjectIndex], tmp_path: Path) -> None:
    """ファイルの行を送信し、409 なら 1 回だけ再取得する（正常系）。"""
    # 準備
    settings_path = tmp_path / "settings.yaml"
    _write_settings(settings_path)
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [
                (200, {"version": "v1", "settingsPath": str(settings_path)}),
                (200, {"version": "v2", "settingsPath": str(settings_path)}),
            ],
            ("PUT", "/settings/sources"): [(409, {"current": "v2"}), (200, {"version": "v3"})],
        }
    )
    # 実行
    project_index.reload_sources(server.port)
    # 検証
    puts = [body for method, _path, body in server.requests if method == "PUT"]
    assert puts == [
        {"expectedVersion": "v1", "sources": SETTINGS_ROWS},
        {"expectedVersion": "v2", "sources": SETTINGS_ROWS},
    ]


@pytest.mark.parametrize(
    ("direct_commit", "expected"),
    [
        pytest.param(
            {"direct_commit": {"scope": ["/**"], "on_conflict": {"command": ["x.sh"]}}},
            {"direct_commit": {"scope": ["/**"]}},
            id="scope_and_on_conflict",
        ),
        pytest.param(
            {"direct_commit": {"on_conflict": {"command": ["x.sh"]}}}, {"direct_commit": {}}, id="on_conflict_only"
        ),
        pytest.param({}, {}, id="no_direct_commit"),
    ],
)
def test_reload_sources_when_on_conflict(
    fake_pi: Callable[..., FakeProjectIndex],
    tmp_path: Path,
    direct_commit: dict[str, object],
    expected: dict[str, object],
) -> None:
    """on_conflict だけを除いて送信する（正常系）。"""
    # 準備
    row: dict[str, object] = {"id": "a", "config": ["/a/project-index.yaml"], "outside_read": False}
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(yaml.safe_dump({"sources": [{**row, **direct_commit}]}), encoding="utf-8")
    before = settings_path.read_bytes()
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1", "settingsPath": str(settings_path)})],
            ("PUT", "/settings/sources"): [(200, {"version": "v2"})],
        }
    )
    # 実行
    project_index.reload_sources(server.port)
    # 検証
    puts = [body for method, _path, body in server.requests if method == "PUT"]
    assert puts == [{"expectedVersion": "v1", "sources": [{**row, **expected}]}]
    assert settings_path.read_bytes() == before
    assert project_index.read_source_rows(settings_path) == [{**row, **direct_commit}]


def test_reload_sources_when_conflict_twice(
    fake_pi: Callable[..., FakeProjectIndex], tmp_path: Path
) -> None:
    """2 回続けて 409 なら ProjectIndexError（異常系）。"""
    # 準備
    settings_path = tmp_path / "settings.yaml"
    _write_settings(settings_path)
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [
                (200, {"version": "v1", "settingsPath": str(settings_path)})
            ],
            ("PUT", "/settings/sources"): [(409, {})],
        }
    )
    # 実行・検証
    with pytest.raises(ProjectIndexError) as caught:
        project_index.reload_sources(server.port)
    assert caught.value.status == 409


def test_reload_sources_when_settings_unreadable(
    fake_pi: Callable[..., FakeProjectIndex], tmp_path: Path
) -> None:
    """端末の設定のファイルが無ければ送信しない（異常系）。"""
    # 準備
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [
                (200, {"version": "v1", "settingsPath": str(tmp_path / "missing.yaml")})
            ],
            ("PUT", "/settings/sources"): [(200, {"version": "v2"})],
        }
    )
    # 実行・検証
    with pytest.raises(ProjectIndexError):
        project_index.reload_sources(server.port)
    assert [method for method, _path, _body in server.requests if method == "PUT"] == []


@pytest.mark.parametrize("status", [pytest.param(409, id="conflict"), pytest.param(503, id="server_error")])
def test_reload_sources_when_log_failures_disabled(
    fake_pi: Callable[..., FakeProjectIndex], tmp_path: Path, caplog: pytest.LogCaptureFixture, status: int
) -> None:
    """記録しない指定では、失敗しても記録せずに送出する（異常系）。"""
    # 準備
    settings_path = tmp_path / "settings.yaml"
    _write_settings(settings_path)
    server = fake_pi(
        {
            ("GET", "/settings/sources"): [(200, {"version": "v1", "settingsPath": str(settings_path)})],
            ("PUT", "/settings/sources"): [(status, {})],
        }
    )
    caplog.set_level("INFO")
    # 実行・検証
    with pytest.raises(ProjectIndexError, match="を返しました（PUT ") as caught:
        project_index.reload_sources(server.port, log_failures=False)
    assert caught.value.status == status
    assert caplog.records == []


def test_reload_sources_when_unreachable(caplog: pytest.LogCaptureFixture) -> None:
    """つながらなければ ProjectIndexUnreachableError で、記録しない指定では記録しない（異常系）。"""
    # 準備
    port = _unused_port()
    caplog.set_level("INFO")
    # 実行・検証
    with pytest.raises(ProjectIndexUnreachableError, match="つながりません"):
        project_index.reload_sources(port, log_failures=False)
    assert caplog.records == []


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param(
            {"PROJECT_INDEX_CONFIG": "/x/s.yaml", "XDG_CONFIG_HOME": "/c", "HOME": "/h"},
            Path("/x/s.yaml"),
            id="project-index-config",
        ),
        pytest.param(
            {"XDG_CONFIG_HOME": "/c", "HOME": "/h"},
            Path("/c/project-index/settings.yaml"),
            id="xdg-config-home",
        ),
        pytest.param({"HOME": "/h"}, Path("/h/.config/project-index/settings.yaml"), id="home"),
    ],
)
def test_settings_file(environ: dict[str, str], expected: Path) -> None:
    """環境変数の優先順で場所を決める（正常系）。"""
    # 実行
    path = project_index.settings_file(environ)
    # 検証
    assert path == expected


def test_read_source_rows(tmp_path: Path) -> None:
    """sources の並びを返却する（正常系）。"""
    # 準備
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        yaml.safe_dump({"sources": [{"id": "a", "outside_read": False}]}), encoding="utf-8"
    )
    # 実行
    rows = project_index.read_source_rows(settings_path)
    # 検証
    assert rows == [{"id": "a", "outside_read": False}]


@pytest.mark.parametrize(
    ("written_name", "text"),
    [
        pytest.param("other.yaml", "sources: []\n", id="missing"),
        pytest.param("settings.yaml", "sources: [", id="broken"),
        pytest.param("settings.yaml", "sources:\n  a: 1\n", id="not-list"),
    ],
)
def test_read_source_rows_error(tmp_path: Path, written_name: str, text: str) -> None:
    """読み込めなければ ProjectIndexError（異常系）。"""
    # 準備
    (tmp_path / written_name).write_text(text, encoding="utf-8")
    settings_path = tmp_path / "settings.yaml"
    # 実行・検証
    with pytest.raises(ProjectIndexError, match=re.escape(str(settings_path))):
        project_index.read_source_rows(settings_path)


def _tool_result(text: str, *, is_error: bool) -> CallToolResult:
    """本文 1 つの MCP のツールの結果を作る。"""
    return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)


# create の ID が既にある文書と重なったときの write_docs のエラーの本文
ID_CONFLICT = "ValidationFailedError: 検査に通らない操作があります: 1 件\nviolations:\n- index: 0\n  path: operations[0].id\n  rule: G-1 は既にあります\n"

# ID が既にある create を引数の誤りで断った write_docs のエラーの本文
ID_CONFLICT_ARGUMENT = "InvalidArgumentError: 引数が正しくありません: 1 件\nviolations:\n- fix: 別の ID にしてください\n  index: 0\n  path: operations[0].id\n  rule: G-1 は既にあります\n"

# update の引数の違反（タグが文字列の配列でない）の write_docs のエラーの本文
TAGS_ARGUMENT = "InvalidArgumentError: 引数が正しくありません: 1 件\nviolations:\n- index: 0\n  path: operations[0].set.tags\n  rule: tags は名前（文字列）の配列で指定します\n"

# update のスキーマの違反の write_docs のエラーの本文
SCHEMA_VIOLATION = "ValidationFailedError: 検査に通らない操作があります: 1 件\nviolations:\n- index: 0\n  path: operations[0].meaning\n  rule: 1 is not of type 'string'\n"


def test_list_terms(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """用語とバージョンを続きまで集める（正常系）。"""
    # 準備
    calls: list[tuple[str, dict[str, object]]] = []
    pages = [
        {"items": [{"id": "G-1", "version": "v1", "body": "id: G-1\ntitle: 眠気\nmeaning: 眠くする\n"}], "next_cursor": "c1"},
        {"items": [{"id": "G-2", "version": "v2", "body": "id: G-2\ntitle: 加速\nmeaning: 速くする\n"}], "next_cursor": None},
    ]

    def _call(port: int, name: str, arguments: dict[str, object]) -> CallToolResult:
        calls.append((name, arguments))
        return _tool_result(json.dumps(pages.pop(0), ensure_ascii=False), is_error=False)

    monkeypatch.setattr(project_index, "_call_tool", _call)
    # 実行
    terms = project_index.list_terms(18786, "mindstella-x-1", tmp_path)
    # 検証
    assert [(term.item["id"], term.item["title"], term.version) for term in terms] == [("G-1", "眠気", "v1"), ("G-2", "加速", "v2")]
    assert [name for name, _ in calls] == ["search_docs", "search_docs"]
    assert "cursor" not in calls[0][1]
    assert calls[1][1]["cursor"] == "c1"


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        pytest.param(_tool_result("{}", is_error=False), "written", id="written"),
        pytest.param(_tool_result("VersionMismatchError: G-1 のバージョンが違います", is_error=True), "conflict", id="version"),
        pytest.param(_tool_result("DocumentNotFoundError: G-9 がありません", is_error=True), "conflict", id="not_found"),
        pytest.param(_tool_result(ID_CONFLICT, is_error=True), "conflict", id="id_conflict"),
        pytest.param(_tool_result(ID_CONFLICT_ARGUMENT, is_error=True), "conflict", id="id_conflict_argument"),
    ],
)
def test_write_docs(result: CallToolResult, expected: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """書き込みと重なりを見分ける（正常系）。"""
    # 準備
    calls: list[tuple[str, dict[str, object]]] = []
    operations: list[dict[str, object]] = [{"op": "create", "kind": "terms", "id": "G-1", "data": {"id": "G-1", "title": "眠気", "meaning": "眠くする"}}]
    monkeypatch.setattr(project_index, "_call_tool", fake_like(project_index._call_tool)(lambda port, name, arguments: calls.append((name, arguments)) or result))
    # 実行
    outcome = project_index.write_docs(18786, "mindstella-x-1", tmp_path, operations)
    # 検証
    assert outcome == expected
    assert calls == [("write_docs", {"source": "mindstella-x-1", "cwd": str(tmp_path), "operations": operations})]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param(SCHEMA_VIOLATION, id="schema"),
        pytest.param(TAGS_ARGUMENT, id="argument"),
        pytest.param("SourceNotWritableError: 書き込めない配信元です", id="not_writable"),
    ],
)
def test_write_docs_error(text: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """重なりでないエラーは ProjectIndexError（異常系）。"""
    # 準備
    monkeypatch.setattr(project_index, "_call_tool", ignoring_args(lambda: _tool_result(text, is_error=True)))
    # 実行・検証
    with pytest.raises(ProjectIndexError, match=text.splitlines()[0][:20]):
        project_index.write_docs(18786, "mindstella-x-1", tmp_path, [{"op": "update", "id": "G-1", "expected_version": "v1", "set": {}}])


def test_call_tool_when_unreachable() -> None:
    """待ち受けていないポートは ProjectIndexError（異常系）。"""
    # 準備
    port = _unused_port()
    # 実行・検証
    with pytest.raises(ProjectIndexError, match="つながりません") as raised:
        project_index._call_tool(port, "write_docs", {"source": "x", "operations": []})
    assert raised.value.status is None


def _call_write_docs(port: int) -> object:
    """文書の MCP のツールを 1 回呼ぶ。"""
    return project_index._call_tool(port, "write_docs", {})


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(project_index.get_settings, id="request"),
        pytest.param(_call_write_docs, id="call_tool"),
    ],
)
def test_request_when_not_accepted(call: Callable[[int], object], monkeypatch: pytest.MonkeyPatch) -> None:
    """接続が受理されなければ、応答の上限まで待たずに、接続の上限の設定のキーを理由に含める（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"local_service.connect": 0.2, "project_index.request": 25.0})
    started = time.monotonic()
    # 実行・検証
    with (
        port_helpers.unaccepted_port() as port,
        pytest.raises(ProjectIndexError, match=r"local_service\.connect\.timeout_sec"),
    ):
        call(port)
    assert time.monotonic() - started < 10


def test_get_doc(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """ブランチを付けて文書を取得する（正常系）。"""
    # 準備
    server = fake_pi({("GET", "/sources/ext/docs/docs/a.md"): [(200, {"id": "a", "body": "本文"})]})
    # 実行
    doc = project_index.get_doc(server.port, "ext", "docs/a.md", ref="develop")
    # 検証
    assert doc == {"id": "a", "body": "本文"}
    assert [(method, path) for method, path, _body in server.requests] == [
        ("GET", "/sources/ext/docs/docs/a.md?ref=develop")
    ]


@pytest.mark.parametrize(
    ("reply", "expected_type", "expected_missing", "expected_value"),
    [
        pytest.param((404, {"missing": "source", "value": "ext"}), DocMissingError, "source", "ext", id="source"),
        pytest.param((404, {"missing": "ref", "value": "feature"}), DocMissingError, "ref", "feature", id="ref"),
        pytest.param((404, {"missing": "doc", "value": "docs/a.md"}), DocMissingError, "doc", "docs/a.md", id="doc"),
        pytest.param(None, ProjectIndexError, None, None, id="unreachable"),
    ],
)
def test_get_doc_when_missing(
    fake_pi: Callable[..., FakeProjectIndex],
    reply: Reply | None,
    expected_type: type[ProjectIndexError],
    expected_missing: str | None,
    expected_value: str | None,
) -> None:
    """404 の `missing` を例外に持つ（異常系）。"""
    # 準備（None は待ち受けていないポート）
    port = _unused_port() if reply is None else fake_pi({("GET", "/sources/ext/docs/docs/a.md"): [reply]}).port
    # 実行・検証
    with pytest.raises(expected_type) as raised:
        project_index.get_doc(port, "ext", "docs/a.md", ref="feature")
    assert getattr(raised.value, "missing", None) == expected_missing
    assert getattr(raised.value, "value", None) == expected_value


@pytest.mark.parametrize(
    ("ref", "expected_path"),
    [
        pytest.param("develop", "/sources/ext/docs?ref=develop", id="ref"),
        pytest.param(None, "/sources/ext/docs", id="default_ref"),
    ],
)
def test_list_docs(
    fake_pi: Callable[..., FakeProjectIndex], ref: str | None, expected_path: str
) -> None:
    """ブランチを付けて一覧を取得する（正常系）。"""
    # 準備
    documents = [{"id": "D1", "path": "docs/a.md", "version": "v1", "name": "台本 1"}]
    server = fake_pi({("GET", "/sources/ext/docs"): [(200, {"documents": documents})]})
    # 実行
    listed = project_index.list_docs(server.port, "ext", ref=ref)
    # 検証
    assert listed == documents
    assert [path for _method, path, _body in server.requests] == [expected_path]


def test_branch_heads(fake_pi: Callable[..., FakeProjectIndex]) -> None:
    """ブランチごとの先頭の commit を返却する（正常系）。"""
    # 準備
    branches = [{"name": "develop", "commit": "aaa"}, {"name": "main", "commit": "bbb"}]
    server = fake_pi({("GET", "/sources/ext/refs"): [(200, {"branches": branches})]})
    # 実行
    heads = project_index.branch_heads(server.port, "ext")
    # 検証
    assert heads == {"develop": "aaa", "main": "bbb"}
    assert [path for _method, path, _body in server.requests] == ["/sources/ext/refs?commits=0"]


# 直コミットを許可していないブランチへの write_docs のエラーの本文
BRANCH_NOT_ALLOWED = "BranchNotAllowedError: 直コミットを許可していないブランチです"


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        pytest.param(_tool_result("{}", is_error=False), None, id="committable"),
        pytest.param(_tool_result(BRANCH_NOT_ALLOWED, is_error=True), BRANCH_NOT_ALLOWED, id="uncommittable"),
    ],
)
def test_check_direct_commit(
    result: CallToolResult, expected: str | None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """直コミットできるかを判定する（正常系）。"""
    # 準備
    calls: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(project_index, "_call_tool", fake_like(project_index._call_tool)(lambda port, name, arguments: calls.append((name, arguments)) or result))
    # 実行
    reason = project_index.check_direct_commit(
        18786, "ext", tmp_path, ref="develop", doc_id="D1", version="v1", body="x"
    )
    # 検証
    assert reason == expected
    assert [name for name, _arguments in calls] == ["write_docs"]
    arguments = calls[0][1]
    assert (arguments["source"], arguments["cwd"], arguments["dry_run"]) == ("ext", str(tmp_path), True)
    assert as_dict(arguments["commit"])["branch"] == "develop"
    assert arguments["operations"] == [
        {"op": "update", "id": "D1", "expected_version": "v1", "set": {"@body": "x"}}
    ]


def test_check_direct_commit_when_content(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """content は replace の操作で確認する（正常系）。"""
    # 準備
    calls: list[tuple[str, dict[str, object]]] = []

    def _call_tool(port: int, name: str, arguments: dict[str, object]) -> CallToolResult:
        calls.append((name, arguments))
        return _tool_result("{}", is_error=False)

    monkeypatch.setattr(project_index, "_call_tool", _call_tool)
    # 実行
    reason = project_index.check_direct_commit(
        18786, "ext", tmp_path, ref="develop", doc_id="D1", version="v1", content="id: D1"
    )
    # 検証
    assert reason is None
    assert [name for name, _arguments in calls] == ["write_docs"]
    assert calls[0][1]["operations"] == [
        {"op": "replace", "id": "D1", "expected_version": "v1", "content": "id: D1"}
    ]


@pytest.mark.parametrize(
    ("body", "content"),
    [
        pytest.param("x", "id: D1", id="both"),
        pytest.param(None, None, id="neither"),
    ],
)
def test_check_direct_commit_when_invalid_argument(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str | None, content: str | None
) -> None:
    """body と content のどちらか 1 つだけを受け付ける（異常系）。"""
    # 準備
    calls: list[str] = []

    def _call_tool(port: int, name: str, arguments: dict[str, object]) -> CallToolResult:
        calls.append(name)
        return _tool_result("{}", is_error=False)

    monkeypatch.setattr(project_index, "_call_tool", _call_tool)
    # 実行・検証
    with pytest.raises(ValueError, match="body"):
        project_index.check_direct_commit(
            18786, "ext", tmp_path, ref="develop", doc_id="D1", version="v1", body=body, content=content
        )
    assert calls == []


# ワークスペースの ID の配信元の行
WORKSPACE_ROW = {"id": "mindstella-a-123456", "config": "/w/a/.mindstella/project-index.yaml"}


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        pytest.param({"sources": [{"id": "a"}, {"id": "b", "outsideRead": True}]}, {"id": "b", "outsideRead": True}, id="found"),
        pytest.param({"version": "v1"}, None, id="no-sources"),
        pytest.param({"sources": ["b", None]}, None, id="no-dict-rows"),
    ],
)
def test_find_source_row(settings: dict[str, object], expected: dict[str, object] | None) -> None:
    """ID の行を返却し、無ければ None（正常系）。"""
    # 実行
    row = project_index.find_source_row(settings, "b")
    # 検証
    assert row == expected


@pytest.mark.parametrize(
    ("sources", "expected"),
    [
        pytest.param([{"id": "other"}, WORKSPACE_ROW], WORKSPACE_ROW, id="found"),
        pytest.param([{"id": "other"}], None, id="missing"),
    ],
)
def test_find_workspace_row(
    sources: list[dict[str, object]], expected: dict[str, object] | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ワークスペースの ID の行を返却し、無ければ None（正常系）。"""
    # 準備
    def fake_settings(_port: int) -> dict[str, object]:
        """sources を持つ端末の設定を返却する。"""
        return {"version": "v1", "sources": sources}

    monkeypatch.setattr(project_index, "get_settings", fake_settings)
    # 実行
    row = project_index.find_workspace_row(18786, "mindstella-a-123456")
    # 検証
    assert row == expected


def test_find_workspace_row_when_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """つながらなければ ProjectIndexError をそのまま送出する（異常系）。"""

    # 準備
    def unreachable(_port: int) -> dict[str, object]:
        """project-index へつながらない。"""
        raise ProjectIndexError(None, "つながりません")

    monkeypatch.setattr(project_index, "get_settings", unreachable)
    # 実行・検証
    with pytest.raises(ProjectIndexError, match="つながりません") as caught:
        project_index.find_workspace_row(18786, "mindstella-a-123456")
    assert caught.value.status is None
