"""記録の取得（GET /api/records）の結合テスト。"""

from __future__ import annotations

import gzip
import http.client
import json
import re
import time
from http import HTTPStatus
from typing import TYPE_CHECKING, cast
from urllib.parse import urlsplit

import yaml

from external_source_fixtures import EXT_BODY, EXT_PROMPT_PATH, MakeExternalWorld, external_item
from json_values import as_dict, as_dicts, as_list, as_str, as_strs
from project_index_fixtures import FAKE_DOC_BODY, FAKE_DOC_PATH, StartSlowProjectIndex
from record_write_helpers import write_tool
from session_fixtures import wait_until
from workspace_fixtures import (
    DEFAULT_TIMESTAMP,
    PROJECT_INDEX_PORT_ENV,
    RECORD_DIR,
    STATE_SESSION_PATH,
    McpServer,
    workspace_id_of,
    write_yaml,
)

from .history_helpers import DECISION_ITEM, add_item, commit, read_history, read_items, update_item
from .http_helpers import (
    HTTP_TIMEOUT_SEC,
    EventStream,
    HttpResult,
    http_request,
    request_together,
    workspace_path,
)
from .mdmark_ref_helpers import FAKE_DEVELOP_VERSION, fake_jsdelivr, fake_npm_registry
from .preset_helpers import eq, ne, tags, with_presets
from .transcriber_helpers import bind_closed_port, wait_overrides

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from .fixture_types import (
        CallTool,
        MakeItem,
        MakeWorkspace,
        StartMdmarkRefServer,
        StartServer,
    )

# mdmark のバージョンの問い合わせの結果が記録に入るまで待つ上限秒数
REF_SETTLED_WITHIN_SEC = 10.0

# 書き換えの通知を待つ上限秒数
CHANGED_WITHIN_SEC = 10

# 書き換えた中身の応答になるまで、記録を取得し直す間隔の秒数
REFETCH_SEC = 0.05

# 検討事項 D-1 の本文
DECISION_BODY = "## 経緯\n\n種類ごとに分ける案を考えた。\n"


def _stamped(item: dict[str, object]) -> dict[str, object]:
    """項目に、history.yaml の行の作成日時・更新日時（make_workspace の既定の日時）を合わせた構造を返却する。"""
    return {**item, "created": DEFAULT_TIMESTAMP, "updated": DEFAULT_TIMESTAMP}



def test_normal(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
    valid_settings: dict[str, object],
) -> None:
    """全ての種類と本文と導いた値を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("T-1"),
        make_item("R-1"),
        make_item("A-1"),
        make_item("G-1"),
        make_item("N-1"),
        make_item("L-1"),
        bodies={"D-1.mark.md": DECISION_BODY, "A-1.mark.md": "資料の本文\n"},
    )
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    assert records["settings"] == valid_settings
    assert records["decisions"] == [{**_stamped(make_item("D-1", body="../docs/D-1.mark.md")), "file_path": f"{root}/docs/D-1.mark.md"}]
    assert records["tasks"] == [{**_stamped(make_item("T-1")), "file_path": f"{root}/{RECORD_DIR}/tasks.yaml"}]
    assert records["research"] == [{**_stamped(make_item("R-1")), "file_path": f"{root}/{RECORD_DIR}/research.yaml"}]
    assert records["docs"] == [{**_stamped(make_item("A-1")), "file_path": f"{root}/docs/A-1.mark.md"}]
    assert records["terms"] == [{**_stamped(make_item("G-1")), "file_path": f"{root}/{RECORD_DIR}/terms.yaml"}]
    assert records["notes"] == [{**_stamped(make_item("N-1")), "file_path": f"{root}/{RECORD_DIR}/notes.yaml"}]
    assert records["logs"] == [{**_stamped(make_item("L-1")), "file_path": f"{root}/{RECORD_DIR}/logs.yaml"}]
    assert as_dict(records["bodies"])["../docs/D-1.mark.md"] == DECISION_BODY
    # 前提を持たない未決定の D-1 は着手できる。次の候補・ゴール・進捗は返却しない
    assert records["derived"] == {"ready": ["D-1"]}
    assert records["timeouts"] == {
        "library_sec": 30.0,
        "file_check_sec": 60.0,
        "post_reveal_sec": 10.0,
        "recording_sec": 10.0,
    }


def test_normal_when_file_path(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    tmp_path: Path,
) -> None:
    """項目ごとに、本文のファイルか項目を持つ種類の YAML のファイルの絶対パスを返却し、シンボリックリンクを解決しない（正常系）。"""
    # 準備（ワークスペースはシンボリックリンクを経由したパスで指定する）
    real = make_workspace(
        make_item("D-1", body="../docs/D-1.mark.md"),
        make_item("T-1"),
        bodies={"D-1.mark.md": DECISION_BODY},
    )
    root = tmp_path / "link"
    root.symlink_to(real, target_is_directory=True)
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    assert as_dicts(records["decisions"])[0]["file_path"] == f"{root}/docs/D-1.mark.md"
    assert as_dicts(records["tasks"])[0]["file_path"] == f"{root}/{RECORD_DIR}/tasks.yaml"


def test_normal_when_history(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
) -> None:
    """変更履歴とまとまりを、項目に記載したまま返却する（正常系）。"""
    # 準備
    root = make_workspace()
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "足す")
    update_item(call_tool, root, "D-1", {"answer": "種類ごとに分ける"})
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    # 項目は history.yaml の行を合わせた構造で返る
    rows = read_history(root)
    assert records["decisions"] == [
        {**item, **rows[as_str(item["id"])], "file_path": f"{root}/{RECORD_DIR}/decisions.yaml"} for item in read_items(root, "decisions.yaml")
    ]
    assert len(as_list(as_dicts(records["decisions"])[0]["history"])) == 1
    assert [entry["summary"] for entry in as_dicts(as_dict(records["changes"])["sets"])] == ["足す"]
    assert as_dicts(as_dict(records["changes"])["sets"])[0]["added"] == ["D-1"]
    assert as_dict(as_dict(records["changes"])["pending"])["changed"] == ["D-1"]


def test_normal_when_rewritten(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    call_tool: CallTool,
    serve_preview: Callable[[Path], str],
) -> None:
    """ツールで書き換えると、次に読み込んだ記録に書き換えが入っている（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    first = http_request(url, "/api/records").json()
    new_decision = {
        "title": "新しい問い",
        "status": "未決定",
        "options": [{"key": "A", "content": "案 A"}],
    }
    # 実行
    added = write_tool(call_tool, "add", workspace=str(root), kind="decisions", item=new_decision)
    second = http_request(url, "/api/records").json()
    # 検証
    assert added.is_error is False
    assert [item["id"] for item in as_dicts(second["decisions"])] == ["D-1", "D-2"]
    assert as_str(second["built_at"]) >= as_str(first["built_at"])


def test_error_when_schema_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """手で崩した YAML があると、合わない箇所を返却する（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", status="完了"))
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 422
    assert result.headers["content-type"].startswith("application/problem+json")
    detail_lines = as_str(result.json()["detail"]).splitlines()
    assert any(line.startswith("decisions.yaml: items[0].status:") for line in detail_lines)


def _fetch_until(url: str, updated: Callable[[HttpResult], bool]) -> HttpResult:
    """書き換えた中身の応答になるまで記録を取得し直す（書き換えを見つけるまでは、保持した応答が返る）。上限を過ぎたらテストを止める。"""
    deadline = time.monotonic() + CHANGED_WITHIN_SEC
    while not updated(result := http_request(url, "/api/records")):
        assert time.monotonic() < deadline, f"書き換えが応答に入りません: {result.status}"
        time.sleep(REFETCH_SEC)
    return result


def test_normal_when_fixed_after_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """1 つのファイルを崩して戻しても、保持した読み込みと検証の結果を取り違えない（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"), make_item("T-1", status="未着手"))
    url = serve_preview(root)
    path = root / RECORD_DIR / "tasks.yaml"
    original = path.read_bytes()
    # 実行
    first = http_request(url, "/api/records")
    write_yaml(path, {"items": [make_item("T-1", status="不明")]})
    broken = _fetch_until(url, lambda result: result.status == HTTPStatus.UNPROCESSABLE_ENTITY)
    path.write_bytes(original)
    fixed = _fetch_until(url, lambda result: result.status == HTTPStatus.OK)
    write_yaml(path, {"items": [make_item("T-1", status="未着手", title="書き換えた題")]})
    renamed = _fetch_until(url, lambda result: as_dicts(result.json()["tasks"])[0]["title"] == "書き換えた題")
    # 検証
    assert first.status == 200
    assert renamed.status == 200
    detail_lines = as_str(broken.json()["detail"]).splitlines()
    assert any(line.startswith("tasks.yaml: items[0].status:") for line in detail_lines)
    assert as_dicts(first.json()["tasks"])[0]["status"] == "未着手"
    assert as_dicts(fixed.json()["tasks"])[0]["status"] == "未着手"
    assert as_dicts(fixed.json()["tasks"])[0]["title"] == "T-1の題"


def test_normal_when_config_invalid(
    make_workspace: MakeWorkspace,
    serve_preview: Callable[[Path], str],
    valid_settings: dict[str, object],
) -> None:
    """配信中に config.yaml を崩しても、最後に検査に通った設定で記録を返却し、合わない箇所を添える（正常系）。"""
    # 準備
    root = make_workspace(settings={**valid_settings, "display": {"visible_kinds": ["decisions"]}})
    url = serve_preview(root)
    write_yaml(
        root / RECORD_DIR / "config.yaml",
        {**valid_settings, "display": {"visible_kinds": ["rainbow"]}},
    )
    before = (root / RECORD_DIR / "config.yaml").read_bytes()
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    assert as_dict(as_dict(records["settings"])["display"])["visible_kinds"] == ["decisions"]
    assert any(
        line.startswith("config.yaml: display.visible_kinds")
        for line in as_strs(records["settings_problem"])
    )
    assert (root / RECORD_DIR / "config.yaml").read_bytes() == before


def test_normal_when_html_body(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
) -> None:
    """HTML の本文は原文を `bodies` に、行のマーカーを追加したものを `marked_bodies` に返却する（正常系）。"""
    # 準備
    markdown_body = "資料の本文\n"
    html_body = (
        "<!doctype html>\n<style>p { color: red; }</style>\n"
        '<p\n  class="lead">一覧の画面</p>\n'
    )
    root = make_workspace(
        make_item("A-1"),
        make_item("A-2", body="../docs/A-2.html"),
        bodies={"A-1.mark.md": markdown_body, "A-2.html": html_body},
    )
    url = serve_preview(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    assert as_dict(records["bodies"])["../docs/A-1.mark.md"] == markdown_body
    assert as_dict(records["bodies"])["../docs/A-2.html"] == html_body
    assert list(as_dict(records["marked_bodies"])) == ["../docs/A-2.html"]
    marked = as_str(as_dict(records["marked_bodies"])["../docs/A-2.html"])
    # 複数行にまたがる開きタグのマーカーは、中身が始まる行（開きタグが閉じる行）と、閉じタグが始まる行
    assert '<p data-line="4" data-line-end="4"' in marked
    # `<style>` の中には行のマーカーを追加しない
    assert "<style>p { color: red; }</style>" in marked
    # 行のマーカーを取り除くと原文に戻る
    assert re.sub(r' data-line(?:-end)?="\d+"', "", marked) == html_body


def test_normal_when_mdmark_ref(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """設定が latest のとき、npm registry の dist-tags.develop が指す完全なバージョンを mdmark_ref に返却する（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    jsdelivr = fake_jsdelivr()
    registry.start()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(registry.base_url, jsdelivr.base_url)
        settings = {**valid_settings, "mdmark": {"version": "latest"}}
        served = server.call("preview_url", workspace=str(make_workspace(settings=settings)))
        assert served.is_error is False, served.text
        assert served.data is not None
        # 実行
        result = http_request(str(served.data["url"]), "/api/records")
        again = http_request(str(served.data["url"]), "/api/records")
    finally:
        registry.stop()
        jsdelivr.stop()
    # 検証
    assert result.status == HTTPStatus.OK
    records = result.json()
    assert records["mdmark_ref"] == FAKE_DEVELOP_VERSION
    assert as_dict(as_dict(records["settings"])["mdmark"])["version"] == "latest"
    assert again.json()["mdmark_ref"] == FAKE_DEVELOP_VERSION
    assert registry.paths == ["/@shuhei_nishikawa/mdmark"]
    assert registry.accepts == ["application/vnd.npm.install-v1+json"]


def test_normal_when_npm_registry_slow(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """問い合わせが終わらなければ、記録の取得を待たせずに develop を返却し、終わった後の取得で新規のバージョンを返却する（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    registry.is_held = True
    jsdelivr = fake_jsdelivr()
    registry.start()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(registry.base_url, jsdelivr.base_url, wait_overrides(mdmark__version_wait=1.0))
        settings = {**valid_settings, "mdmark": {"version": "latest"}}
        served = server.call("preview_url", workspace=str(make_workspace(settings=settings)))
        assert served.is_error is False, served.text
        assert served.data is not None
        url = str(served.data["url"])
        # 実行
        first = http_request(url, "/api/records")
        is_answered_first = registry.released.is_set()
        registry.released.set()
        # 問い合わせと配布の確認が終わるまでは、更新前の値が返る
        second = wait_until(
            lambda: (records := http_request(url, "/api/records").json())["mdmark_ref"] != "develop" and records,
            timeout=REF_SETTLED_WITHIN_SEC,
        )
    finally:
        registry.released.set()
        registry.stop()
        jsdelivr.stop()
    # 検証
    assert first.status == HTTPStatus.OK
    assert is_answered_first is False
    assert first.json()["mdmark_ref"] == "develop"
    assert as_dict(second)["mdmark_ref"] == FAKE_DEVELOP_VERSION
    assert registry.paths == ["/@shuhei_nishikawa/mdmark"]


# 設定の mdmark のバージョンに指すタグと、そのタグの npm のバージョン
MDMARK_TAG = "v0.17.0"
MDMARK_TAG_VERSION = "0.17.0"

# 設定の mdmark のバージョンに指す、受け付けない最後のタグ
UNSUPPORTED_TAG = "v0.16.0"


def _records(server: McpServer, root: Path) -> HttpResult:
    """ワークスペースを配って `/api/records` を GET した結果を返却する。"""
    served = server.call("preview_url", workspace=str(root))
    assert served.is_error is False, served.text
    assert served.data is not None
    return http_request(str(served.data["url"]), "/api/records")


def test_normal_when_npm_registry_unreachable(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """npm registry に問い合わせられないときは、`develop` を mdmark_ref に返却する（正常系）。"""
    # 準備
    held = bind_closed_port()
    jsdelivr = fake_jsdelivr()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(f"http://127.0.0.1:{held.getsockname()[1]}", jsdelivr.base_url)
        root = make_workspace(settings={**valid_settings, "mdmark": {"version": "latest"}})
        # 実行
        result = _records(server, root)
    finally:
        held.close()
        jsdelivr.stop()
    # 検証
    assert result.status == HTTPStatus.OK
    assert result.json()["mdmark_ref"] == "develop"
    warnings = [line for line in server.stderr_text().splitlines() if "mdmark の ref を問い合わせられない" in line]
    assert len(warnings) == 1, server.stderr_text()


def test_normal_when_mdmark_version_tag(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """設定の mdmark のバージョンがタグのときは、npm registry に問い合わせずにタグから v を除いたバージョンを mdmark_ref に返却する（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    jsdelivr = fake_jsdelivr()
    registry.start()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(registry.base_url, jsdelivr.base_url)
        root = make_workspace(settings={**valid_settings, "mdmark": {"version": MDMARK_TAG}})
        # 実行
        result = _records(server, root)
    finally:
        registry.stop()
        jsdelivr.stop()
    # 検証
    assert result.status == HTTPStatus.OK
    assert result.json()["mdmark_ref"] == MDMARK_TAG_VERSION
    assert registry.paths == []


def test_normal_when_mdmark_version_unsupported(
    make_workspace: MakeWorkspace,
    valid_settings: dict[str, object],
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """設定の mdmark のバージョンが受け付けないタグのときは、latest と同じく dist-tags.develop が指すバージョンを返却する（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    jsdelivr = fake_jsdelivr()
    registry.start()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(registry.base_url, jsdelivr.base_url)
        root = make_workspace(settings={**valid_settings, "mdmark": {"version": UNSUPPORTED_TAG}})
        # 実行
        result = _records(server, root)
    finally:
        registry.stop()
        jsdelivr.stop()
    # 検証
    assert result.status == HTTPStatus.OK
    records = result.json()
    assert records["mdmark_ref"] == FAKE_DEVELOP_VERSION
    assert as_dict(as_dict(records["settings"])["mdmark"])["version"] == UNSUPPORTED_TAG
    warnings = [line for line in server.stderr_text().splitlines() if f"{UNSUPPORTED_TAG} は受け付けないタグ" in line]
    assert len(warnings) == 1, server.stderr_text()


def test_normal_when_dist_not_served(
    make_workspace: MakeWorkspace,
    start_mdmark_ref_server: StartMdmarkRefServer,
) -> None:
    """npm registry が返却した完全なバージョンを jsDelivr が配らないときは、`develop` を mdmark_ref に返却する（正常系）。"""
    # 準備
    registry = fake_npm_registry()
    jsdelivr = fake_jsdelivr(HTTPStatus.FORBIDDEN)
    registry.start()
    jsdelivr.start()
    try:
        server = start_mdmark_ref_server(registry.base_url, jsdelivr.base_url)
        root = make_workspace()
        # 実行
        result = _records(server, root)
    finally:
        registry.stop()
        jsdelivr.stop()
    # 検証
    assert result.status == HTTPStatus.OK
    assert result.json()["mdmark_ref"] == "develop"
    warnings = [line for line in server.stderr_text().splitlines() if "jsDelivr が配らない" in line]
    assert len(warnings) == 1, server.stderr_text()


def _raw_get(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    """記録の取得を圧縮したまま 1 回読み、ステータス・ヘッダー（小文字）・本文の bytes を返却する。"""
    parts = urlsplit(url)
    assert parts.hostname is not None
    connection = http.client.HTTPConnection(parts.hostname, parts.port, timeout=HTTP_TIMEOUT_SEC)
    try:
        connection.request("GET", workspace_path(url, "/api/records"), headers=headers)
        response = connection.getresponse()
        body = response.read()
        return response.status, {name.lower(): value for name, value in response.getheaders()}, body
    finally:
        connection.close()


def test_normal_when_revalidated(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """圧縮して返却し、同じ ETag の再検証には 304 を返却し、保持した応答を使用する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1", body="../docs/D-1.mark.md"), bodies={"D-1.mark.md": DECISION_BODY})
    url = serve_preview(root)
    # 実行
    first_status, first_headers, first_body = _raw_get(url, {"Accept-Encoding": "gzip"})
    second_status, second_headers, second_body = _raw_get(
        url, {"Accept-Encoding": "gzip", "If-None-Match": first_headers["etag"]}
    )
    body_path = root / "docs" / "D-1.mark.md"
    body_path.chmod(0)
    try:
        third_status, _, third_body = _raw_get(url, {})
    finally:
        body_path.chmod(0o644)
    # 検証
    assert first_status == HTTPStatus.OK
    assert first_headers["content-encoding"] == "gzip"
    assert first_headers["vary"] == "Accept-Encoding"
    assert first_headers["cache-control"] == "no-cache"
    first = as_dict(cast("object", json.loads(gzip.decompress(first_body))))
    assert as_dict(first["bodies"])["../docs/D-1.mark.md"] == DECISION_BODY
    assert second_status == HTTPStatus.NOT_MODIFIED
    assert second_body == b""
    assert second_headers["etag"] == first_headers["etag"]
    assert third_status == HTTPStatus.OK
    third = as_dict(cast("object", json.loads(third_body)))
    assert third["bodies"] == first["bodies"]
    assert third["built_at"] == first["built_at"]


def test_normal_when_cache_invalidated(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    serve_preview: Callable[[Path], str],
    open_events: Callable[[str], EventStream],
) -> None:
    """ワークスペースを書き換えると保持した応答を捨て、次の要求で ETag の違う応答を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    url = serve_preview(root)
    _, first_headers, _ = _raw_get(url, {})
    stream = open_events(url)
    decisions = as_dict(cast("object", yaml.safe_load((root / RECORD_DIR / "decisions.yaml").read_text(encoding="utf-8"))))
    as_list(decisions["items"]).append(make_item("D-2"))
    write_yaml(root / RECORD_DIR / "decisions.yaml", decisions)
    assert stream.wait_for_changed(CHANGED_WITHIN_SEC) is True
    # 実行
    status, headers, body = _raw_get(url, {"If-None-Match": first_headers["etag"]})
    # 検証
    assert status == HTTPStatus.OK
    assert [item["id"] for item in as_dicts(as_dict(cast("object", json.loads(body)))["decisions"])] == ["D-1", "D-2"]
    assert headers["etag"] != first_headers["etag"]


def test_normal_when_presets(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    valid_settings: dict[str, object],
    serve_preview: Callable[[Path], str],
) -> None:
    """設定のプリセットと、種類をまたいだプリセットごとの件数を返却する（正常系）。"""
    # 準備
    presets: list[dict[str, object]] = [
        {"name": "画面の設計", "filter": {"and": [eq("画面"), ne("廃止")]}},
        {"name": "古い分類", "filter": eq("廃止したタグ")},
    ]
    root = make_workspace(
        make_item("A-1", tags=tags("画面")),
        make_item("A-2", tags=tags("画面", "廃止")),
        make_item("D-1", tags=tags("画面")),
        settings=with_presets(valid_settings, *presets),
    )
    url = serve_preview(root)
    # 実行
    records = http_request(url, "/api/records").json()
    # 検証
    assert as_dict(records["settings"])["presets"] == presets
    assert records["preset_counts"] == {"画面の設計": 2, "古い分類": 0}


# 今回の差分の始まりとして書き込んでおく連番と日時
TURN_SEQ = 3
TURN_AT = "2026-11-28T05:50:00+00:00"


def _workspace_with_two_sets(make_workspace: MakeWorkspace, call_tool: CallTool, name: str) -> Path:
    """まとまり V-1・V-2 を持つワークスペースを作る。"""
    root = make_workspace(name=name)
    add_item(call_tool, root, "decisions", DECISION_ITEM)
    commit(call_tool, root, "1 回目")
    update_item(call_tool, root, "D-1", {"title": "書き換えた問い"})
    commit(call_tool, root, "2 回目")
    return root


def test_normal_when_turn_point(
    make_workspace: MakeWorkspace,
    call_tool: CallTool,
    mcp_server: McpServer,
    serve_preview: Callable[[Path], str],
) -> None:
    """turn_point.json の連番と日時を changes に入れ、無ければ 0 と null を返却する（正常系）。"""
    # 準備（1 つ目は turn_point.json が無く、2 つ目は配信の前に書き込んでおく）
    without_point = _workspace_with_two_sets(make_workspace, call_tool, "始まりなし")
    with_point = _workspace_with_two_sets(make_workspace, call_tool, "始まりあり")
    assert mcp_server.state_home is not None
    state_dir = mcp_server.state_home.joinpath(*STATE_SESSION_PATH, workspace_id_of(with_point))
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "turn_point.json").write_text(
        json.dumps({"turn_seq": TURN_SEQ, "at": TURN_AT}), encoding="utf-8"
    )
    # 実行
    first = as_dict(http_request(serve_preview(without_point), "/api/records").json()["changes"])
    second = as_dict(http_request(serve_preview(with_point), "/api/records").json()["changes"])
    # 検証
    assert (first["turn_seq"], first["turn_at"]) == (0, None)
    assert (second["turn_seq"], second["turn_at"]) == (TURN_SEQ, TURN_AT)


def _rename_doc(root: Path, item_id: str, title: str) -> None:
    """docs.yaml の資料のタイトルを書き換える。"""
    path = root / RECORD_DIR / "docs.yaml"
    loaded = as_dict(cast("object", yaml.safe_load(path.read_text(encoding="utf-8"))))
    loaded["items"] = [{**item, "title": title} if item["id"] == item_id else item for item in as_dicts(loaded["items"])]
    write_yaml(path, loaded)


def test_normal_when_external_doc(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """外部の資料は配信元から取得した本文を `external_docs` に返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1"))
    url = world.preview_url(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    records = result.json()
    external = as_dict(as_dict(records["external_docs"])["A-1"])
    assert (external["status"], external["missing"], external["body"]) == ("ok", None, EXT_BODY)
    assert "uncommittable" not in external
    doc = next(item for item in as_dicts(records["docs"]) if item["id"] == "A-1")
    assert "external" in doc
    assert "body" not in doc
    assert "A-1" not in as_dict(records["bodies"])


def test_normal_when_converted_external_doc(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """本文を持たない YAML の文書は、配信元の変換の結果を本文にして `body_format: converted` で返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", EXT_PROMPT_PATH))
    markdown = world.fetch_doc(EXT_PROMPT_PATH)["markdown"]
    url = world.preview_url(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    external = as_dict(as_dict(result.json()["external_docs"])["A-1"])
    assert (external["status"], external["body_format"], external["marked_body"]) == ("ok", "converted", None)
    assert isinstance(markdown, str)
    assert external["body"] == markdown


def test_normal_when_external_doc_without_body(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """登録した後に配信元の変換が失敗するようになった文書は、`status: no_body` と変換の失敗の理由を返却する（正常系）。"""
    # 準備
    world = make_external_world(converter_fails=True)
    root = make_workspace(external_item("A-1", EXT_PROMPT_PATH))
    conversion_error = as_dict(world.fetch_doc(EXT_PROMPT_PATH)["conversionError"])
    url = world.preview_url(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    external = as_dict(as_dict(result.json()["external_docs"])["A-1"])
    assert (external["status"], external["body"], external["body_format"]) == ("no_body", None, None)
    # 変換の失敗は位置を持たないため、変換の失敗の理由は detail そのもの
    assert conversion_error.get("file") is None
    assert external["conversion_error"] == as_str(conversion_error["detail"])


def test_normal_when_external_doc_missing(make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace) -> None:
    """外部の資料が指す文書が無ければ `missing` を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1", "content/scripts/none.mark.md"))
    url = world.preview_url(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    external = as_dict(as_dict(result.json()["external_docs"])["A-1"])
    assert (external["status"], external["missing"], external["body"]) == ("missing", "doc", None)


def test_normal_when_project_index_unreachable(
    make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace
) -> None:
    """project-index に届かなければ、同じ配信元の外部の資料を全て `unreachable` にして返却する（正常系）。"""
    # 準備
    world = make_external_world(start_pi=False)
    root = make_workspace(external_item("A-1"), external_item("A-2", "content/scripts/s2.mark.md"))
    url = world.preview_url(root)
    # 実行
    result = http_request(url, "/api/records")
    # 検証
    assert result.status == 200
    externals = as_dict(result.json()["external_docs"])
    assert [(as_dict(externals[item_id])["status"], as_dict(externals[item_id])["body"]) for item_id in ("A-1", "A-2")] == [
        ("unreachable", None),
        ("unreachable", None),
    ]


def test_normal_when_external_doc_reused(
    make_external_world: MakeExternalWorld,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    open_events: Callable[[str], EventStream],
) -> None:
    """ワークスペースのファイルだけを書き換えたときは、外部の資料を project-index へ問い合わせ直さずに保持した結果を返却する（正常系）。"""
    # 準備
    world = make_external_world()
    root = make_workspace(external_item("A-1"), make_item("A-2"), bodies={"A-2.mark.md": "資料の本文\n"})
    url = world.preview_url(root)
    first = http_request(url, "/api/records").json()
    events = open_events(url)
    world.stop_project_index()
    _rename_doc(root, "A-2", "書き換えたタイトル")
    assert events.wait_for_changed(CHANGED_WITHIN_SEC) is True
    # 実行
    second = http_request(url, "/api/records")
    # 検証
    assert second.status == 200
    records = second.json()
    assert next(item["title"] for item in as_dicts(records["docs"]) if item["id"] == "A-2") == "書き換えたタイトル"
    assert as_dict(as_dict(records["external_docs"])["A-1"])["status"] == "ok"
    assert as_dict(as_dict(records["external_docs"])["A-1"])["body"] == as_dict(as_dict(first["external_docs"])["A-1"])["body"]


def test_normal_when_unreachable_external_doc_retried(
    make_external_world: MakeExternalWorld, make_workspace: MakeWorkspace
) -> None:
    """`unreachable` を含む応答は保持せず、ワークスペースを書き換えなくても次の取得で外部の資料を取り直す（正常系）。"""
    # 準備
    world = make_external_world(start_pi=False)
    root = make_workspace(external_item("A-1"))
    url = world.preview_url(root)
    first = http_request(url, "/api/records")
    world.start_project_index()
    # 実行
    second = http_request(url, "/api/records", headers={"If-None-Match": first.headers["etag"]})
    # 検証
    assert as_dict(as_dict(first.json()["external_docs"])["A-1"])["status"] == "unreachable"
    assert second.status == 200
    assert as_dict(as_dict(second.json()["external_docs"])["A-1"])["status"] == "ok"
    assert second.headers["etag"] != first.headers["etag"]


def test_normal_when_concurrent_requests(
    start_slow_project_index: StartSlowProjectIndex, start_server: StartServer, make_workspace: MakeWorkspace
) -> None:
    """応答を保持していない間に同時に届いた要求は、1 回の組み立ての結果を分け合う（正常系）。"""
    # 準備
    fake = start_slow_project_index(doc_delay_sec=1)
    server = start_server(extra_env={PROJECT_INDEX_PORT_ENV: str(fake.port)})
    served = server.call("preview_url", workspace=str(make_workspace(external_item("A-1", FAKE_DOC_PATH))))
    assert served.data is not None, served.text
    # 実行
    results = request_together(as_str(served.data["url"]), "/api/records", 5)
    # 検証
    assert [result.status for result in results] == [200] * 5
    assert len({result.headers["etag"] for result in results}) == 1
    assert as_dict(as_dict(results[0].json()["external_docs"])["A-1"])["body"] == FAKE_DOC_BODY
    assert (fake.doc_requests, fake.write_docs_requests) == (1, 0)
