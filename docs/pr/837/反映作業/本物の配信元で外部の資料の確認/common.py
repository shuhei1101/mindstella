"""本物の配信元で外部の資料の確認: 疎通確認・実行・確認・切り戻しが共有する値と処理。"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# 常駐サーバーのモジュールを配置するフォルダ（作業ディレクトリはリポジトリの直下）
SCRIPTS_DIR = Path.cwd() / "plugins" / "mindstella" / "skills" / "mindmap" / "scripts"
SERVER_SCRIPT = SCRIPTS_DIR / "server.py"

# 登録する外部の文書（aituber の develop の公開ドキュメント。管理用の YAML で配信する文書）
SOURCE = "aituber"
REF = "develop"
DOC_PATH = "docs/guide/仕組み.md"

# MindStella のセッションの代わりに直コミットで追加し、確認の後に削除する段落
MARK_LINE = "> MindStella #837 の外部の資料の確認で追加した行（確認の後に削除する）"

# 確認用のワークスペース・一時の常駐サーバーの状態と設定のフォルダ・実行の結果のファイル
WORKSPACE = Path("/home/shuhei2441/repo/tmp/mindstella-837-external-check")
STATE_DIR = Path("/home/shuhei2441/repo/tmp/mindstella-837-external-check-state")
RESULT_FILE = Path("/home/shuhei2441/repo/tmp/mindstella-837-external-check-result.json")

# project-index のポート（常駐サーバーと同じく PROJECT_INDEX_PORT、無ければ既定）
PROJECT_INDEX_PORT_ENV = "PROJECT_INDEX_PORT"
DEFAULT_PROJECT_INDEX_PORT = 8786

# 一時の常駐サーバーが待ち受けるまで待つ上限秒数・止まるまで待つ上限秒数・確認の間隔
SERVER_START_TIMEOUT_SEC = 30
SERVER_STOP_TIMEOUT_SEC = 10
POLL_SEC = 0.5

# 直コミットの後、画面へ反映するまで待つ上限秒数（見回りの間隔 10 秒の 3 回分。マージ前の確認の 3 回目の実行の実測は 25.8 秒）
REFLECT_TIMEOUT_SEC = 30

# 配信元の行を足した直後の、project-index の再読み込みを待つ上限秒数（再読み込みの直後の初回の write_docs の実測 17.2 秒の 10 倍）
SOURCE_RELOAD_TIMEOUT_SEC = 180.0

# HTTP の要求・MCP のツールの呼び出し 1 回の上限秒数
HTTP_TIMEOUT_SEC = 30


def import_modules() -> Any:
    """作業ディレクトリの常駐サーバーの project_index を読み込んで返却する。"""
    sys.path.insert(0, str(SCRIPTS_DIR))
    import project_index

    return project_index


def pi_port() -> int:
    """project-index のポートを返却する。"""
    return int(os.environ.get(PROJECT_INDEX_PORT_ENV) or DEFAULT_PROJECT_INDEX_PORT)


def find_row(project_index: Any) -> dict[str, Any] | None:
    """文書の一覧から、本文のパスが DOC_PATH の行を返却する。無ければ None。"""
    rows = project_index.list_docs(pi_port(), SOURCE, ref=REF)
    return next((row for row in rows if (row.get("bodyPath") or row.get("path")) == DOC_PATH), None)


def read_body(project_index: Any) -> str:
    """DOC_PATH の今の本文を返却する。"""
    return str(project_index.get_doc(pi_port(), SOURCE, DOC_PATH, ref=REF)["body"])


def write_body(project_index: Any, body: str, message: str, *, dry_run: bool) -> str | None:
    """DOC_PATH の本文を直コミットで書き換える（dry_run は書き換えずに検査だけ）。通れば None、断られたらエラーの本文を返却する。"""
    row = find_row(project_index)
    # 一覧に無い: 書き換えられない
    if row is None:
        return f"文書の一覧にありません: {DOC_PATH}"
    # 常駐サーバーの project-index への 1 回の打ち切り（10 秒）は、配信元の再読み込みの直後の初回の write_docs（実測 9.5〜17.2 秒）に足りないため延ばす
    project_index.REQUEST_TIMEOUT_SEC = SOURCE_RELOAD_TIMEOUT_SEC
    result = project_index._call_tool(
        pi_port(),
        "write_docs",
        {
            "source": SOURCE,
            "cwd": str(WORKSPACE.parent),
            "dry_run": dry_run,
            "commit": {"branch": REF, "message": message},
            "operations": [
                {"op": "update", "id": row["id"], "expected_version": row["version"], "set": {"@body": body}}
            ],
        },
    )
    return project_index._result_text(result) if result.is_error else None


def wait_source_reload(project_index: Any, body: str) -> None:
    """配信元の行を足した・消した後の project-index の配信元の再読み込みを、書き換えない write_docs で待ち切る。"""
    write_body(project_index, body, "check", dry_run=True)


def with_mark(body: str) -> str:
    """本文の末尾に MARK_LINE の段落を追加した本文を返却する。"""
    return f"{body.rstrip(chr(10))}\n\n{MARK_LINE}\n"


def without_mark(body: str) -> str:
    """本文から MARK_LINE の段落を削除した本文を返却する。"""
    return body.replace(f"\n\n{MARK_LINE}\n", "\n")


def free_port() -> int:
    """空きポートを返却する。"""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_server(port: int) -> subprocess.Popen[bytes]:
    """作業ディレクトリの常駐サーバーを一時の状態・設定のフォルダで起動し、待ち受けるまで待つ。"""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    # 空のワークスペースの一覧: 起動時に project-index の配信元から一覧を作り直して本物のワークスペースを配り始めないようにする
    ids_file = STATE_DIR / "state" / "mindstella" / "workspaces.yaml"
    ids_file.parent.mkdir(parents=True, exist_ok=True)
    if not ids_file.exists():
        ids_file.write_text("ids: []\n", encoding="utf-8")
    env = {
        **os.environ,
        "MINDSTELLA_PORT": str(port),
        "XDG_STATE_HOME": str(STATE_DIR / "state"),
        "XDG_CONFIG_HOME": str(STATE_DIR / "config"),
        PROJECT_INDEX_PORT_ENV: str(pi_port()),
    }
    log = STATE_DIR / "server.log"
    with log.open("ab") as output:
        process = subprocess.Popen(
            [sys.executable, str(SERVER_SCRIPT)], env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT
        )
    deadline = time.monotonic() + SERVER_START_TIMEOUT_SEC
    while time.monotonic() < deadline:
        # 先に終わった: ログの場所を添えて止める
        if process.poll() is not None:
            raise RuntimeError(f"常駐サーバーが終わりました（{log}）")
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/_admin/status", timeout=1).close()
            return process
        except OSError:
            time.sleep(POLL_SEC)
    stop_server(process)
    raise RuntimeError(f"常駐サーバーが待ち受けません（{log}）")


def stop_server(process: subprocess.Popen[bytes]) -> None:
    """一時の常駐サーバーを止める。"""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=SERVER_STOP_TIMEOUT_SEC)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def call_tool(port: int, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """一時の常駐サーバーの MCP のツールを呼び、構造化の結果を返却する。エラーなら RuntimeError を送出する。"""
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    async def _run() -> Any:
        async with (
            streamable_http_client(f"http://127.0.0.1:{port}/mcp") as (read_stream, write_stream, *_),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            return await asyncio.wait_for(session.call_tool(name, arguments), HTTP_TIMEOUT_SEC)

    result = asyncio.run(_run())
    text = "".join(part.text for part in result.content if part.type == "text")
    # ツールがエラーを返却した
    if result.is_error:
        raise RuntimeError(f"{name}: {text}")
    return result.structured_content or json.loads(text or "{}")


def http_json(url: str, *, body: dict[str, Any] | None = None) -> dict[str, Any]:
    """配信の API を呼び、JSON の応答を返却する。本文があれば配信の origin を付けて POST する。"""
    parsed = urllib.parse.urlsplit(url)
    headers = {"Accept": "application/json"}
    data = None
    # 書き込み: 本文と origin を付ける
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode()
        headers["Content-Type"] = "application/json"
        headers["Origin"] = f"{parsed.scheme}://{parsed.netloc}"
    request = urllib.request.Request(url, data=data, method="GET" if body is None else "POST", headers=headers)
    with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_SEC) as response:
        return json.loads(response.read() or b"{}")
