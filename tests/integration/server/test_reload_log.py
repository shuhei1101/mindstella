"""読み込み直しの記録の受け付け（POST /api/reload-log）の結合テスト。"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import pytest

from json_values import as_str

from .http_helpers import EventStream, HttpResult, http_request

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from workspace_fixtures import McpServer

    from .fixture_types import LockDirs, MakeItem, MakeWorkspace, SnapshotTree

# 読み込み直しの記録の受け付けのパス
RELOAD_LOG_PATH = "/api/reload-log"

# 記録のファイルの状態のフォルダからのパス（`mindstella/workspaces/{ID}/reload-log.jsonl`）
STATE_DIR = "mindstella"
WORKSPACES_DIR = "workspaces"
RELOAD_LOG_FILE = "reload-log.jsonl"

# 1 回の送信の大きさの上限（NFR-40）・記録 1 件の大きさの上限（NFR-41）・記録のファイルの大きさの上限（NFR-43）
REQUEST_LIMIT = 52428
ENTRY_LIMIT = 1024
FILE_LIMIT = 5242880

# 記録のファイルを埋める 1 行の大きさ（改行を含む）
FILL_LINE_SIZE = 100

# 書き換えの通知が届かないことを待つ秒数
NO_CHANGED_WITHIN_SEC = 2

# 開いた回 P の ID
PAGE_ID = "3f2a9c1e-8b7d-4c2a-9e1f-0a1b2c3d4e5f"


def _entry(seq: int, **overrides: object) -> dict[str, object]:
    """開いた回 P の連番 seq の記録を返却する。"""
    entry: dict[str, object] = {
        "page_id": PAGE_ID,
        "seq": seq,
        "at": "2026-12-03T05:50:00.123Z",
        "event": "pagehide",
        "phase": "recording",
        "recording_id": "9b1d2e3f-4a5b-4c6d-8e7f-0a1b2c3d4e5f",
        "detail": {"persisted": False},
    }
    entry.update(overrides)
    return entry


def _sized_entry(seq: int, size: int) -> dict[str, object]:
    """`JSON.stringify` と同じ詰めた JSON の UTF-8 が size バイトになる記録を返却する。"""
    base = _entry(seq, detail={"pad": ""})
    pad = size - len(json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return _entry(seq, detail={"pad": "x" * pad})


def _post(url: str, body: str | bytes, content_type: str = "application/json", **headers: str) -> HttpResult:
    """記録を POST する。"""
    return http_request(url, RELOAD_LOG_PATH, method="POST", headers={"Content-Type": content_type, **headers}, body=body)


def _post_entries(url: str, entries: list[dict[str, object]], **headers: str) -> HttpResult:
    """記録の並びを JSON で POST する。"""
    return _post(url, json.dumps({"entries": entries}, ensure_ascii=False), **headers)


def _log_path(server: McpServer, url: str) -> Path:
    """配信の URL のワークスペースの記録のファイルのパスを返却する。"""
    assert server.state_home is not None
    workspace_id = urlsplit(url).path.split("/")[2]
    return server.state_home / STATE_DIR / WORKSPACES_DIR / workspace_id / RELOAD_LOG_FILE


def _read_lines(path: Path) -> list[dict[str, object]]:
    """記録のファイルの行を読み込む。"""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write_lines(path: Path, entries: list[dict[str, object]]) -> None:
    """記録のファイルに行を書き込む。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(entry, separators=(",", ":")) + "\n" for entry in entries), encoding="utf-8")


def _fill_to_limit(path: Path) -> str:
    """記録のファイルを上限まで 100 バイトの行で埋め、1 行目を返却する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps({"page_id": "fill", "seq": index, "pad": ""}, separators=(",", ":"))
        for index in range(1, FILE_LIMIT // FILL_LINE_SIZE + 1)
    ]
    # 改行を含めて 100 バイトになるように pad を詰める
    padded = [line.replace('"pad":""', '"pad":"' + "x" * (FILL_LINE_SIZE - 1 - len(line)) + '"') + "\n" for line in lines]
    path.write_text("".join(padded), encoding="utf-8")
    return padded[0].rstrip("\n")


def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
    snapshot_tree: SnapshotTree,
    mcp_server: McpServer,
) -> None:
    """記録を重複を除いて追記する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    log = _log_path(mcp_server, url)
    _write_lines(log, [{**_entry(1), "received_at": "2026-12-03T05:49:00+00:00"}])
    before = snapshot_tree(root)
    stream = open_events(url)
    # 実行
    result = _post_entries(url, [_entry(1), _entry(2), _entry(3)])
    # 検証
    assert result.status == 200
    assert result.json() == {"appended": 2, "duplicates": 1, "truncated": 0, "rejected": 0}
    lines = _read_lines(log)
    assert [(line["page_id"], line["seq"]) for line in lines] == [(PAGE_ID, 1), (PAGE_ID, 2), (PAGE_ID, 3)]
    assert "received_at" in lines[1]
    assert "received_at" in lines[2]
    assert stream.wait_for_changed(NO_CHANGED_WITHIN_SEC) is False
    assert snapshot_tree(root) == before


def test_normal_when_text_plain(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """`text/plain` の本文も JSON として受け付ける（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post(url, json.dumps({"entries": [_entry(1)]}), content_type="text/plain;charset=UTF-8")
    # 検証
    assert result.status == 200
    assert result.json()["appended"] == 1
    assert len(_read_lines(_log_path(mcp_server, url))) == 1


def test_normal_when_entry_too_large(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """NFR-41 を超える記録は `detail` を置き換えて追記する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    fits = _sized_entry(1, ENTRY_LIMIT)
    over = _sized_entry(2, ENTRY_LIMIT + 1)
    # 実行
    result = _post_entries(url, [fits, over])
    # 検証
    assert result.status == 200
    assert result.json()["appended"] == 2
    assert result.json()["truncated"] == 1
    lines = _read_lines(_log_path(mcp_server, url))
    assert lines[0]["detail"] == fits["detail"]
    assert lines[1]["detail"] == {"truncated": True}


def test_normal_when_file_over_limit(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """NFR-43 を超えたら先頭の行から削除する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    log = _log_path(mcp_server, url)
    first_before = _fill_to_limit(log)
    # 実行
    result = _post_entries(url, [_entry(1)])
    # 検証
    assert result.status == 200
    assert log.stat().st_size <= FILE_LIMIT
    text = log.read_text(encoding="utf-8").splitlines()
    assert (json.loads(text[-1])["page_id"], json.loads(text[-1])["seq"]) == (PAGE_ID, 1)
    assert text[0] != first_before


@pytest.mark.parametrize(
    "body",
    [
        pytest.param("[]", id="array"),
        pytest.param('{"entries": []}', id="empty_entries"),
        pytest.param('{"entries": "x"}', id="entries_not_list"),
    ],
)
def test_error_when_value_invalid(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer, body: str
) -> None:
    """本文全体の構造が合わないと何も追記しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post(url, body)
    # 検証
    assert result.status == 400
    assert result.json()["detail"] != ""
    assert not _log_path(mcp_server, url).exists()


def test_error_when_origin_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """別のサイトのページからは追記しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post_entries(url, [_entry(1)], Origin="https://attacker.example")
    # 検証
    assert result.status == 403
    assert not _log_path(mcp_server, url).exists()


@pytest.mark.parametrize(
    ("size", "status"),
    [
        pytest.param(REQUEST_LIMIT, 200, id="at_limit"),
        pytest.param(REQUEST_LIMIT + 1, 413, id="over_limit"),
    ],
)
def test_error_when_request_too_large(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    mcp_server: McpServer,
    size: int,
    status: int,
) -> None:
    """NFR-40 を超える本文は受信せずに断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    body = json.dumps({"entries": [_entry(1)]}).encode("utf-8")
    # JSON の末尾の空白で size バイトに詰める
    padded = body + b" " * (size - len(body))
    # 実行
    result = _post(url, padded)
    # 検証
    assert result.status == status
    assert _log_path(mcp_server, url).exists() is (status == 200)


def test_error_when_content_type_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """JSON でも `text/plain` でもない本文は受信せずに断る（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    # 実行
    result = _post(url, json.dumps({"entries": [_entry(1)]}), content_type="application/x-www-form-urlencoded")
    # 検証
    assert result.status == 415
    assert not _log_path(mcp_server, url).exists()


def test_error_when_write_fails(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    mcp_server: McpServer,
    lock_dirs: LockDirs,
) -> None:
    """記録のファイルを書き込めないと理由を返却し、ほかの API は変わらない（異常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    log = _log_path(mcp_server, url)
    log.parent.mkdir(parents=True, exist_ok=True)
    lock_dirs(log.parent)
    # 実行
    result = _post_entries(url, [_entry(1)])
    records = http_request(url, "/api/records")
    # 検証
    assert result.status == 500
    assert str(log) in as_str(result.json()["detail"])
    assert records.status == 200


def test_normal_when_some_entries_invalid(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str], mcp_server: McpServer
) -> None:
    """値の合わない記録だけを除いて追記する（正常系）。"""
    # 準備
    root = make_workspace(make_item("A-1"))
    url = serve_preview(root)
    missing_seq = {key: value for key, value in _entry(2).items() if key != "seq"}
    with_body = _entry(3, body="コメントの本文")
    # 実行
    result = _post_entries(url, [_entry(1), missing_seq, with_body])
    # 検証
    assert result.status == 200
    assert result.json()["appended"] == 1
    assert result.json()["rejected"] == 2
    lines = _read_lines(_log_path(mcp_server, url))
    assert [line["seq"] for line in lines] == [1]
    log_text = mcp_server.stderr_text()
    assert "mindstella.serve.reload_log_rejected index=1 keys=['at', 'detail', 'event', 'page_id', 'phase', 'recording_id']" in log_text
    assert "mindstella.serve.reload_log_rejected index=2 keys=['at', 'body', 'detail', 'event', 'page_id', 'phase', 'recording_id', 'seq']" in log_text
    assert "コメントの本文" not in log_text
