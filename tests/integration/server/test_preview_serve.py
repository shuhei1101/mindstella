"""プレビューの配信（GET /w/{workspace}/）の結合テスト。"""

from __future__ import annotations

import re
import shutil
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import quote, urlsplit

import yaml

from external_access_helpers import read_settled_hook_lines, recording_hook
from json_values import as_dict, as_dicts, as_list, as_str
from session_fixtures import SOURCE_DIR, SessionWorld, wait_until
from workspace_fixtures import (
    KIND_FILES,
    PORT_ENV,
    RECORD_DIR,
    McpServer,
    write_yaml,
)

from .http_helpers import http_request

if TYPE_CHECKING:
    from collections.abc import Callable

    from .fixture_types import MakeItem, MakeWorkspace, StartServer

# 許可するホスト名を引き渡す環境変数と、許可するホスト名
ALLOWED_HOSTS_ENV = "MINDSTELLA_ALLOWED_HOSTS"
ALLOWED_HOST = "preview.example.test"

# 画面のパス（ワークスペースの経路より後ろ）
PAGE_PATH = "/"

# どのワークスペースにも該当しない ID
UNKNOWN_WORKSPACE_ID = "mindstella-unknown-000000"

# 画面の本文に出てはいけない `config.yaml` の中身の目印（設定の題名）
SETTINGS_MARK = "要件出しのスキル mindmap を設計する"

# 画面の本文が読み込む JavaScript と CSS の相対の参照（`./assets/`）
SCRIPT_SRC_PATTERN = re.compile(r'<script type="module"[^>]*src="\./(assets/[^"]+\.js)"')
STYLESHEET_HREF_PATTERN = re.compile(r'<link rel="stylesheet"[^>]*href="\./(assets/[^"]+\.css)"')

# 配信が読み込む画面のビルドの出力のフォルダを差し替えて常駐サーバーを起動するスクリプト
MISSING_SPA_SERVER_SCRIPT = textwrap.dedent(
    """\
    import sys

    sys.path.insert(0, {source_dir!r})
    from mindstella.features.preview import serve

    serve.SPA_DIR = {spa_dir!r}
    from mindstella.server import server

    sys.exit(server.main())
    """
)


def _port(url: str) -> int:
    """配信の URL のポートを返却する。"""
    port = urlsplit(url).port
    assert port is not None
    return port


def _asset_path(pattern: re.Pattern[str], html: str) -> str:
    """画面の本文から、パターンに該当する静的なファイルの相対の参照をワークスペースの経路の下のパスにして返却する。"""
    match = pattern.search(html)
    assert match is not None, html[:500]
    return f"/{match.group(1)}"


def test_normal(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """`/w/{workspace}/` で React の画面の `index.html` を返却する（正常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1")))
    # 実行
    result = http_request(url, PAGE_PATH, headers={"Host": f"127.0.0.1:{_port(url)}"})
    # 検証
    assert result.status == HTTPStatus.OK
    assert result.headers["content-type"] == "text/html; charset=utf-8"
    assert result.headers["cache-control"] == "no-store"
    assert 'id="root"' in result.text
    assert SCRIPT_SRC_PATTERN.search(result.text) is not None


def test_normal_when_asset(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """ビルドの出力の静的なファイルを拡張子に合う Content-Type で返却する（正常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1")))
    html = http_request(url, PAGE_PATH).text
    # 実行
    script = http_request(url, _asset_path(SCRIPT_SRC_PATTERN, html))
    stylesheet = http_request(url, _asset_path(STYLESHEET_HREF_PATTERN, html))
    # 検証
    assert script.status == HTTPStatus.OK
    assert script.headers["content-type"] == "text/javascript; charset=utf-8"
    assert stylesheet.status == HTTPStatus.OK
    assert stylesheet.headers["content-type"] == "text/css; charset=utf-8"


def test_normal_when_old_path(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """前の画面の URL は、search を残して `/w/{workspace}/` へリダイレクトする（正常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1")))
    base = urlsplit(url).path.rstrip("/")
    # 実行（リダイレクトは辿らずに、1 回ずつ GET する）
    bare = http_request(url, base)
    old_page = http_request(url, "/mindstella.html")
    old_spa = http_request(url, "/spa/?tab=decisions&id=D-1")
    # 検証
    assert (bare.status, bare.headers["location"]) == (HTTPStatus.FOUND, f"{base}/")
    assert (old_page.status, old_page.headers["location"]) == (HTTPStatus.FOUND, f"{base}/")
    assert (old_spa.status, old_spa.headers["location"]) == (
        HTTPStatus.FOUND,
        f"{base}/?tab=decisions&id=D-1",
    )


def test_error_when_host_mismatch(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """Host が端末の中の名前でなければ画面を返却しない（異常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1")))
    script_path = _asset_path(SCRIPT_SRC_PATTERN, http_request(url, PAGE_PATH).text)
    host = {"Host": f"attacker.example:{_port(url)}"}
    # 実行
    page = http_request(url, PAGE_PATH, headers=host)
    script = http_request(url, script_path, headers=host)
    # 検証
    assert page.status == HTTPStatus.FORBIDDEN
    assert "<html" not in page.text.lower()
    assert script.status == HTTPStatus.FORBIDDEN
    assert "import" not in script.text


def test_error_when_path_unknown(
    make_workspace: MakeWorkspace, make_item: MakeItem, serve_preview: Callable[[Path], str]
) -> None:
    """決めたパス以外は 404 を返却する（異常系）。"""
    # 準備
    url = serve_preview(make_workspace(make_item("D-1")))
    # 実行（`..` を正規化せずに送信する）
    unknown = http_request(url, "/config.yaml")
    outside = http_request(url, "/assets/../config.yaml")
    # 検証
    for result in (unknown, outside):
        assert result.status == HTTPStatus.NOT_FOUND
        assert SETTINGS_MARK not in result.text


def test_normal_when_host_allowed(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer
) -> None:
    """許可したホスト名の Host は、起点のポートを問わず画面を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    server = start_server(extra_env={ALLOWED_HOSTS_ENV: ALLOWED_HOST})
    url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    # 実行
    plain = http_request(url, PAGE_PATH, headers={"Host": ALLOWED_HOST})
    with_port = http_request(url, PAGE_PATH, headers={"Host": "PREVIEW.example.test:8443"})
    other = http_request(url, PAGE_PATH, headers={"Host": "other.example.test"})
    # 検証
    for result in (plain, with_port):
        assert result.status == HTTPStatus.OK
        assert result.headers["content-type"] == "text/html; charset=utf-8"
    assert other.status == HTTPStatus.FORBIDDEN
    assert "<html" not in other.text.lower()


def test_error_when_workspace_not_served(session_world: SessionWorld) -> None:
    """配っていないワークスペースの経路は 404 を返却する（異常系）。"""
    # 準備（A を作成し、B を作成してから削除する。B のフォルダは残す）
    world = session_world
    world.start()
    id_a = str(world.create_workspace("話し合いA")["id"])
    id_b = str(world.create_workspace("話し合いB")["id"])
    # 経路の ID はパーセントエンコードして送信する
    path_a = f"/w/{quote(id_a)}"
    path_b = f"/w/{quote(id_b)}"
    assert world.api("POST", f"/workspaces/{id_b}/close")[0] == 200
    assert world.api("DELETE", f"/workspaces/{id_b}")[0] == 200
    origin = f"http://127.0.0.1:{world.port}"
    # 実行
    results = [
        http_request(origin, f"/w/{UNKNOWN_WORKSPACE_ID}{PAGE_PATH}"),
        http_request(origin, f"{path_b}{PAGE_PATH}"),
        http_request(origin, f"{path_b}/api/records"),
    ]
    # 検証
    for result in results:
        assert result.status == HTTPStatus.NOT_FOUND
        assert result.headers["content-type"].startswith("application/problem+json")
        assert '"decisions"' not in result.text
    assert http_request(origin, f"{path_a}{PAGE_PATH}").status == HTTPStatus.OK


def test_error_when_index_missing(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    start_server: StartServer,
) -> None:
    """ビルドの出力のフォルダに `index.html` が無いとき、画面を返却しない（異常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    empty_spa_dir = tmp_path / "spa-empty"
    empty_spa_dir.mkdir()
    wrapper = tmp_path / "missing_spa_server.py"
    wrapper.write_text(
        MISSING_SPA_SERVER_SCRIPT.format(
            source_dir=str(SOURCE_DIR), spa_dir=str(empty_spa_dir)
        ),
        encoding="utf-8",
    )
    server = start_server(script=wrapper)
    url = as_str(as_dict(server.call("preview_url", workspace=str(root)).data)["url"])
    # 実行
    result = http_request(url, PAGE_PATH)
    # 検証
    assert result.status == HTTPStatus.INTERNAL_SERVER_ERROR
    assert result.headers["content-type"].startswith("application/problem+json")


# ホームの設定に記載する画面の公開 URL の基底と、そのホスト名
PUBLIC_URL = "https://preview.example.test"
PUBLIC_HOST = "preview.example.test"


def test_normal_when_public_url_host(
    make_workspace: MakeWorkspace, make_item: MakeItem, start_server: StartServer, tmp_path: Path
) -> None:
    """preview.public_url のホスト名を Host に持つ要求を受け付ける（正常系）。"""
    # 準備
    settings = tmp_path / "config" / "mindstella" / "settings.yaml"
    settings.parent.mkdir(parents=True, exist_ok=True)
    settings.write_text(f"preview:\n  public_url: {PUBLIC_URL}\n", encoding="utf-8")
    server = start_server(extra_env={"XDG_CONFIG_HOME": str(tmp_path / "config"), ALLOWED_HOSTS_ENV: ""})
    result = server.call("preview_url", workspace=str(make_workspace(make_item("D-1"))))
    assert result.is_error is False, result.text
    assert result.data is not None
    path = urlsplit(str(result.data["url"])).path
    local = f"http://127.0.0.1:{server.port}"
    # 実行
    response = http_request(local, path, headers={"Host": PUBLIC_HOST})
    # 検証
    assert response.status == HTTPStatus.OK
    assert 'id="root"' in response.text


# 配信の開始のフックを指定する環境変数
START_HOOK_ENV = "MINDSTELLA_PREVIEW_START_HOOK"

# 起動したときの配り始めを、グローバルの設定のファイルを参照できずに飛ばしたことを示すイベント名
SERVE_REGISTERED_SKIPPED_EVENT = "mindstella.startup.serve_registered_skipped"

# 配っていないワークスペースの 404 の detail
NOT_SERVED_DETAIL = "配っていないワークスペースです"


def _listed_urls(world: SessionWorld) -> dict[str, object]:
    """`GET /workspaces` のワークスペースの ID と `url` の対応を返却する。"""
    status, body = world.api("GET", "/workspaces")
    assert status == HTTPStatus.OK, body
    return {as_str(entry["id"]): entry.get("url") for entry in as_dicts(body["workspaces"])}


def _restart_while_settings_missing(
    world: SessionWorld, server: McpServer, extra_env: dict[str, str] | None = None
) -> McpServer:
    """グローバルの設定のファイルを別の名前へ移した間に、同じポートで常駐サーバーを起動し直す。

    起動したときの配り始めを飛ばしたことを確かめてから、ファイルを元の名前へ戻す。
    """
    port = server.port
    server.stop()
    moved = world.pi.settings_path.with_suffix(".moved")
    world.pi.settings_path.rename(moved)
    env = world.server_env(extra_env)
    env[PORT_ENV] = str(port)
    restarted = McpServer(python=sys.executable, env=env, cwd=world.root)
    world.servers.append(restarted)
    world.port = port
    wait_until(lambda: SERVE_REGISTERED_SKIPPED_EVENT in restarted.stderr_text())
    moved.rename(world.pi.settings_path)
    return restarted


def _workspace_folder(world: SessionWorld, workspace_id: str) -> Path:
    """配信元の行の config からワークスペースのフォルダを返却する。"""
    config = as_list(world.pi.rows[workspace_id]["config"])
    return Path(str(config[0])).parent.parent


def test_normal_when_serving_resumed(
    session_world: SessionWorld, tmp_path: Path, make_item: MakeItem
) -> None:
    """起動したときに配れなかった ID の一覧のワークスペースを、`/w/{workspace}/` への要求で配り始めて画面を返却する（正常系）。"""
    # 準備
    world = session_world
    server = world.start()
    workspace_id = str(world.create_workspace("話し合いA")["id"])
    write_yaml(
        _workspace_folder(world, workspace_id) / RECORD_DIR / KIND_FILES["D"],
        {"items": [make_item("D-1")]},
    )
    before_url = _listed_urls(world)[workspace_id]
    assert isinstance(before_url, str), before_url
    record = tmp_path / "start-hook.txt"
    restarted = _restart_while_settings_missing(
        world, server, {START_HOOK_ENV: recording_hook(record)}
    )
    after_restart = _listed_urls(world)[workspace_id]
    origin = f"http://127.0.0.1:{world.port}"
    page = f"/w/{quote(workspace_id)}{PAGE_PATH}"
    # 実行
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(http_request, origin, page)
        second = pool.submit(http_request, origin, page)
        results = [first.result(), second.result()]
    records = http_request(origin, f"/w/{quote(workspace_id)}/api/records")
    # 検証
    assert after_restart is None
    assert [result.status for result in results] == [HTTPStatus.OK, HTTPStatus.OK], (
        restarted.stderr_text()
    )
    assert all('id="root"' in result.text for result in results)
    assert _listed_urls(world)[workspace_id] == before_url
    assert records.status == HTTPStatus.OK
    assert [item["id"] for item in as_dicts(records.json()["decisions"])] == ["D-1"]
    assert len(read_settled_hook_lines(record, count=1)) == 1


def test_error_when_serving_not_resumable(session_world: SessionWorld) -> None:
    """ID の一覧にあるが配信を再開できないワークスペース（フォルダが無い・記録の ID が違う・配信元の行が無い）は 404 を返却する（異常系）。"""
    # 準備
    world = session_world
    server = world.start()
    removed_id, replaced_id, unregistered_id, other_id = (
        str(world.create_workspace(name)["id"])
        for name in ("話し合いC", "話し合いD", "話し合いE", "話し合いF")
    )
    other_config = _workspace_folder(world, other_id) / ".mindstella" / "config.yaml"
    replaced_config = _workspace_folder(world, replaced_id) / ".mindstella" / "config.yaml"
    other_settings = as_dict(cast("object", yaml.safe_load(other_config.read_text(encoding="utf-8"))))
    assert other_settings["id"] == other_id
    shutil.rmtree(_workspace_folder(world, removed_id))
    replaced_config.write_text(other_config.read_text(encoding="utf-8"), encoding="utf-8")
    unregistered_row = world.pi.rows.pop(unregistered_id)
    world.pi.save()
    restarted = _restart_while_settings_missing(world, server)
    origin = f"http://127.0.0.1:{world.port}"
    # 実行
    results = {
        workspace_id: (
            http_request(origin, f"/w/{quote(workspace_id)}{PAGE_PATH}"),
            http_request(origin, f"/w/{quote(workspace_id)}/api/records"),
        )
        for workspace_id in (removed_id, replaced_id, unregistered_id)
    }
    # 検証
    for page, records in results.values():
        for result in (page, records):
            assert result.status == HTTPStatus.NOT_FOUND, restarted.stderr_text()
            assert result.headers["content-type"].startswith("application/problem+json")
            assert as_dict(result.json())["detail"] == NOT_SERVED_DETAIL
            assert '"decisions"' not in result.text
    listed = _listed_urls(world)
    assert [listed.get(workspace_id) for workspace_id in (removed_id, replaced_id)] == [None, None]
    assert unregistered_id not in listed or listed[unregistered_id] is None
    assert unregistered_row["id"] == unregistered_id
