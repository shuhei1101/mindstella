"""project-index の端末の設定の API と読み取り API を呼ぶ。"""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeGuard, cast

import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mindstella.integrations.local_service import (
    ResponseLimit,
    build_mcp_client,
    build_open_request,
    failure_reason,
)
from mindstella.integrations.project_index.glossary_tables import TERMS_KIND, TermRecord
from mindstella.shared import wait_limits
from mindstella.shared.store import as_dict, as_item, as_str_or_none, is_dict, is_list

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mcp.types import CallToolResult

logger = logging.getLogger("mindstella.project_index")

# 直コミットの可否を確かめる dry_run の write_docs に指定するコミットのメッセージ（書き込まないので残らない）
_COMMIT_CHECK_MESSAGE = "mindstella: check"

# 文書の取得・一覧の 404 の `missing` のうち、DocMissingError にするもの
_MISSING_KINDS = frozenset({"source", "ref", "doc"})

# 端末の設定の配信元の行の API
_SOURCES_PATH = "/settings/sources"

# 配信元の行の、外から参照できるかのキー（`GET /settings/sources` の応答）
_OUTSIDE_READ_KEY = "outsideRead"

# バージョンが古いときのステータス
CONFLICT = HTTPStatus.CONFLICT

# 文書の MCP のツールがエラーを返却したときのステータス（つながらないときの None と分ける）
_TOOL_ERROR = HTTPStatus.UNPROCESSABLE_ENTITY

# 同じ ID の行があるときの `result`
_EXISTS_RESULT = "exists"

# 端末の設定のファイルで、許可するフォルダを持つキー
_SETTINGS_KEY = "mindstella"
_ALLOWED_DIRS_KEY = "allowed_dirs"

# scope のパスの後ろに付く、その下の全てに該当する glob
_RECURSIVE_SUFFIX = "/**"

# 文書の MCP（search_docs・write_docs）の Streamable HTTP の接続先のパス
MCP_PATH = "/mcp"

# write_docs が断ったとき、ほかの書き込みと重なったとみなすエラーの名前（_ID_VIOLATION_ERRORS は create の id の違反だけのとき）
CONFLICT_ERRORS = frozenset({"VersionMismatchError", "DocumentNotFoundError", "ValidationFailedError", "InvalidArgumentError"})

# 違反の一覧を持ち、違反が全て create の id のときだけ重なりとみなすエラーの名前（ID が既にある create は InvalidArgumentError で断られる）
_ID_VIOLATION_ERRORS = frozenset({"ValidationFailedError", "InvalidArgumentError"})

# write_docs の違反のパス（`operations[0].id`）
_VIOLATION_PATH = re.compile(r"^\s*path:\s*operations\[(\d+)\]\.(\S+)\s*$", re.MULTILINE)

# 1 回の要求の応答を待つ上限の名前
_RESPONSE_LIMIT: ResponseLimit = "project_index.request"

# 代理を通さずに 127.0.0.1 へつなぐ開き方
_OPEN_REQUEST = build_open_request()


class ProjectIndexError(Exception):
    """project-index へつながらない・想定していないステータスを返却した。"""

    def __init__(self, status: int | None, detail: str) -> None:
        """ステータス（つながらないときは None）と理由を持つ。"""
        super().__init__(detail)
        self.status = status
        self.detail = detail


class ProjectIndexUnreachableError(ProjectIndexError):
    """project-index へつながらないか、打ち切る秒数までに応答が無い（status は None）。"""


class DocMissingError(ProjectIndexError):
    """project-index の文書の取得・一覧が 404 を返却し、配信元・ブランチ・文書のどれかが無い。"""

    def __init__(self, *, missing: Literal["source", "ref", "doc"], value: str) -> None:
        """無いもの（404 の本文の `missing`）と、無かった値を持つ。"""
        super().__init__(HTTPStatus.NOT_FOUND, f"{missing} がありません: {value}")
        self.missing: Literal["source", "ref", "doc"] = missing
        self.value = value


def get_settings(port: int, *, log_failures: bool = True) -> dict[str, object]:
    """`GET /settings/sources` の応答（`settingsPath`・`sources[]`・`version`）を返却する。"""
    status, body = _request(port, "GET", _SOURCES_PATH, log_failures=log_failures)
    # 200 でない: 読み込めない
    if status != HTTPStatus.OK:
        msg = "GET"
        raise _failed(msg, _SOURCES_PATH, status, body, log_failures=log_failures)
    return body


def find_source_row(settings: dict[str, object], source_id: str) -> dict[str, object] | None:
    """端末の設定（`get_settings` の戻り値）の行のうち、ID の行を返却する。"""
    rows = settings.get("sources")
    for row in rows if is_list(rows) else []:
        if is_dict(row) and row.get("id") == source_id:
            return row
    return None


def find_workspace_row(pi_port: int, workspace_id: str) -> dict[str, object] | None:
    """project-index の配信元の行のうち、ワークスペースの ID の行を返却する（つながらなければ ProjectIndexError をそのまま送出する）。"""
    return find_source_row(get_settings(pi_port), workspace_id)


def workspace_folder(row: dict[str, object]) -> Path:
    """配信元の行の config（`{フォルダ}/.mindstella/project-index.yaml`。移し替えの前の `dev-docs.yaml` も同じ）からワークスペースのフォルダを返却する。"""
    config = row.get("config")
    first = config[0] if is_list(config) else config
    return Path(str(first)).parent.parent


def is_closed(row: dict[str, object]) -> bool:
    """配信元の行がクローズ済み（outside_read が偽）かを返却する。"""
    return row.get(_OUTSIDE_READ_KEY) is False


def add_source(
    port: int, row: dict[str, object]
) -> Literal["added", "exists_same", "exists_different"]:
    """今のバージョンを引いて配信元の行を 1 行追加する。同じ ID の行があれば、内容が同じかを返却する。バージョンが古ければ 1 回だけ引き直して再送信する。"""
    status, body = _post_source(port, row)
    # バージョンが古い（同じ ID の行があるのではない 409）: 引き直して再送信する
    if status == CONFLICT and body.get("result") != _EXISTS_RESULT:
        logger.warning("mindstella.project_index.version_conflict", extra={"source_id": row.get("id")})
        status, body = _post_source(port, row)
    # 追加した
    if status == HTTPStatus.CREATED:
        return "added"
    # 同じ ID の行がある: 内容が同じかで分ける
    if status == CONFLICT and body.get("result") == _EXISTS_RESULT:
        return "exists_same" if body.get("same") else "exists_different"
    msg = "POST"
    raise _failed(msg, _SOURCES_PATH, status, body)


def _post_source(port: int, row: dict[str, object]) -> tuple[int, dict[str, object]]:
    """今のバージョンを引き、`expectedVersion` を添えて行の追加を送信する。"""
    version = get_settings(port).get("version")
    return _request(port, "POST", _SOURCES_PATH, {"source": row, "expectedVersion": version})


def patch_source(
    port: int, source_id: str, changes: dict[str, object], *, log_failures: bool = True
) -> None:
    """今のバージョンを引いて行を変える。バージョンが古ければ 1 回だけ引き直して再送信する。"""
    path = f"{_SOURCES_PATH}/{urllib.parse.quote(source_id, safe='')}"
    for attempt in range(2):
        version = get_settings(port, log_failures=log_failures).get("version")
        status, body = _request(
            port, "PATCH", path, {"expectedVersion": version, "source": changes},
                log_failures=log_failures,
        )
        # 変えた
        if status == HTTPStatus.OK:
            return
        # 1 回目のバージョンが古い: 引き直して再送信する
        if status == CONFLICT and attempt == 0:
            if log_failures:
                logger.warning(
                    "mindstella.project_index.version_conflict", extra={"source_id": source_id}
                )
            continue
        msg = "PATCH"
        raise _failed(msg, path, status, body, log_failures=log_failures)


def delete_source(port: int, source_id: str) -> bool:
    """今のバージョンを引いて行を削除する。バージョンが要更新なら 1 回だけ引き直して再送信する。行が無ければ偽を返却する。"""
    path = f"{_SOURCES_PATH}/{urllib.parse.quote(source_id, safe='')}"
    for attempt in range(2):
        version = get_settings(port).get("version")
        query = urllib.parse.urlencode({"expectedVersion": version})
        status, body = _request(port, "DELETE", f"{path}?{query}")
        # 削除した
        if status == HTTPStatus.OK:
            return True
        # 行が無い: 前の削除で消えたものとして偽を返却する
        if status == HTTPStatus.NOT_FOUND:
            return False
        # 1 回目のバージョンが要更新: 引き直して再送信する
        if status == CONFLICT and attempt == 0:
            logger.warning(
                "mindstella.project_index.version_conflict", extra={"source_id": source_id}
            )
            continue
        msg = "DELETE"
        raise _failed(msg, path, status, body)
    msg = "DELETE"
    raise _failed(msg, path, CONFLICT, {})


def reload_sources(port: int, *, log_failures: bool = True) -> None:
    """端末の設定のファイルの行から `direct_commit.on_conflict` だけを除いて `PUT /settings/sources` に送信し、全ての配信元を再読み込みさせる。

    `GET /settings/sources` の応答の行は状態を含む camelCase の構造で `PUT` の要求の行と違うので、
    行は応答ではなく `settingsPath` のファイルから読み込む。バージョンが古ければ 1 回だけ引き直して再送信する。
    `on_conflict` は、送信すると拒まれ、省くとファイルの値が保たれる。
    """
    for attempt in range(2):
        settings = get_settings(port, log_failures=log_failures)
        rows = [_without_on_conflict(row) for row in read_source_rows(Path(str(settings.get("settingsPath"))))]
        status, body = _request(
            port,
            "PUT",
            _SOURCES_PATH,
            {"expectedVersion": settings.get("version"), "sources": rows},
            log_failures=log_failures,
        )
        # 再読み込みさせた
        if status == HTTPStatus.OK:
            return
        # 1 回目のバージョンが古い: 引き直して再送信する
        if status == CONFLICT and attempt == 0:
            if log_failures:
                logger.warning("mindstella.project_index.version_conflict", extra={"source_id": None})
            continue
        msg = "PUT"
        raise _failed(msg, _SOURCES_PATH, status, body, log_failures=log_failures)


def _without_on_conflict(row: object) -> object:
    """配信元の行のコピーから `direct_commit.on_conflict` を除く。持たない行はそのまま返却する。"""
    direct_commit = row.get("direct_commit") if is_dict(row) else None
    if not is_dict(row) or not is_dict(direct_commit):
        return row
    return {**row, "direct_commit": {key: value for key, value in direct_commit.items() if key != "on_conflict"}}


def settings_file(environ: Mapping[str, str]) -> Path:
    """端末の設定のファイルの場所を、project-index と同じ環境変数の優先順で返却する。"""
    # PROJECT_INDEX_CONFIG があれば、その場所を使用する
    explicit = environ.get("PROJECT_INDEX_CONFIG")
    if explicit:
        return Path(explicit)
    # 無ければ XDG_CONFIG_HOME（未設定なら ~/.config）の下の project-index/settings.yaml
    config_home = environ.get("XDG_CONFIG_HOME") or str(
        Path(environ.get("HOME") or Path.home()) / ".config"
    )
    return Path(config_home) / "project-index" / "settings.yaml"


def read_source_rows(settings_path: Path) -> list[object]:
    """端末の設定のファイルの `sources` の並びを返却する。読み込めないか並びでなければ ProjectIndexError。"""
    try:
        data = cast("object", yaml.safe_load(settings_path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as error:
        raise ProjectIndexError(
            None, f"端末の設定のファイルを読めません: {settings_path}（{error}）"
        ) from error
    rows = data.get("sources") if is_dict(data) else None
    # sources が並びでない: 送信しない
    if not is_list(rows):
        raise ProjectIndexError(None, f"端末の設定のファイルの sources が並びではありません: {settings_path}")
    return rows


def find_doc_path(port: int, source: str, doc_id: str) -> str | None:
    """配信元の文書の一覧から、`doc_id` の文書のパスを返却する。無ければ `None`。"""
    for doc in list_docs(port, source):
        if doc.get("id") == doc_id:
            return str(doc.get("path"))
    return None


def get_doc(port: int, source: str, path: str, *, ref: str) -> dict[str, object]:
    """指定のブランチの文書 1 件（`id`・`body` を含む応答）を返却する。"""
    route = (
        f"/sources/{urllib.parse.quote(source, safe='')}/docs/{urllib.parse.quote(path)}"
        f"?{urllib.parse.urlencode({'ref': ref})}"
    )
    status, body = _request(port, "GET", route)
    if status == HTTPStatus.OK:
        return body
    msg = "GET"
    raise _missing_or_failed(msg, route, status, body)


def list_docs(port: int, source: str, *, ref: str | None = None) -> list[dict[str, object]]:
    """配信元の文書の一覧の行（`id`・`path`・`version`・`name`）を返却する。`ref` が None なら既定のブランチ。"""
    route = f"/sources/{urllib.parse.quote(source, safe='')}/docs"
    # ブランチの指定: クエリに付ける
    if ref is not None:
        route += f"?{urllib.parse.urlencode({'ref': ref})}"
    status, body = _request(port, "GET", route)
    if status != HTTPStatus.OK:
        msg = "GET"
        raise _missing_or_failed(msg, route, status, body)
    documents = body.get("documents")
    return [doc for doc in documents if is_dict(doc)] if is_list(documents) else []


def branch_heads(port: int, source: str) -> dict[str, str]:
    """配信元のブランチの名前から、先頭の commit の SHA への辞書を返却する。"""
    route = f"/sources/{urllib.parse.quote(source, safe='')}/refs?{urllib.parse.urlencode({'commits': 0})}"
    status, body = _request(port, "GET", route)
    if status != HTTPStatus.OK:
        msg = "GET"
        raise _failed(msg, route, status, body)
    branches = body.get("branches")
    return {
        str(branch["name"]): str(branch["commit"])
        for branch in (branches if is_list(branches) else [])
        if is_dict(branch) and branch.get("name") and branch.get("commit")
    }


def check_direct_commit(
    port: int,
    source: str,
    cwd: Path,
    *,
    ref: str,
    doc_id: str,
    version: str,
    body: str | None = None,
    content: str | None = None,
) -> str | None:
    """同じ本文（`body`）か同じファイルの中身（`content`）を記載する write_docs を dry_run で呼び、直コミットできれば None、できなければ断った理由を返却する。"""
    # body と content のちょうど 1 つで操作を決める
    if (body is None) == (content is None):
        msg = "body と content のうちちょうど 1 つを指定してください"
        raise ValueError(msg)
    operation: dict[str, object] = (
        {"op": "update", "id": doc_id, "expected_version": version, "set": {"@body": body}}
        if body is not None
        else {"op": "replace", "id": doc_id, "expected_version": version, "content": content}
    )
    result = _call_tool(
        port,
        "write_docs",
        {
            "source": source,
            "cwd": str(cwd),
            "dry_run": True,
            "commit": {"branch": ref, "message": _COMMIT_CHECK_MESSAGE},
            "operations": [operation],
        },
    )
    return _result_text(result) if result.is_error else None


def doc_exists(port: int, source: str, path: str, doc_id: str) -> bool:
    """文書 1 件が 200 なら真、404 なら偽を返却する。"""
    route = (
        f"/sources/{urllib.parse.quote(source, safe='')}/docs/{urllib.parse.quote(path)}"
        f"?{urllib.parse.urlencode({'id': doc_id})}"
    )
    status, body = _request(port, "GET", route)
    if status == HTTPStatus.OK:
        return True
    if status == HTTPStatus.NOT_FOUND:
        return False
    msg = "GET"
    raise _failed(msg, route, status, body)


def scope_includes(patterns: list[str], folder: Path) -> bool:
    """`scope.read` の並び（パスか `/**` の付いた glob）に、フォルダが該当するかを返却する。"""
    target = str(folder)
    for pattern in patterns:
        # その下の全て: パターンの頭のフォルダかその下
        if pattern.endswith(_RECURSIVE_SUFFIX):
            base = pattern[: -len(_RECURSIVE_SUFFIX)]
            if target == base or target.startswith(base + "/"):
                return True
        # glob の記号を持つ: そのまま照らす
        elif any(mark in pattern for mark in "*?["):
            if fnmatch.fnmatchcase(target, pattern):
                return True
        # ただのパス: そのフォルダだけ
        elif target == pattern:
            return True
    return False


def read_allowed_dirs(settings_path: Path) -> list[Path]:
    """端末の設定のファイルの `mindstella.allowed_dirs` を返却する。キーもファイルも無ければ空の並び。"""
    try:
        text = settings_path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    data = cast("object", yaml.safe_load(text))
    section = data.get(_SETTINGS_KEY) if is_dict(data) else None
    values = section.get(_ALLOWED_DIRS_KEY) if is_dict(section) else None
    # キーが無いか並びでない: どのフォルダも許可しない
    if not is_list(values):
        return []
    return [Path(str(value)).expanduser().resolve() for value in values]


def _request(
    port: int,
    method: str,
    path: str,
    body: dict[str, object] | None = None,
    *,
    log_failures: bool = True,
) -> tuple[int, dict[str, object]]:
    """JSON を送信し、ステータスと JSON の本文を返却する。つながらなければ ProjectIndexUnreachableError。"""
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with _OPEN_REQUEST(request, timeout=wait_limits.sec(_RESPONSE_LIMIT)) as response:
            return response.status, _parse(response.read())
    except urllib.error.HTTPError as error:
        # 200 番台でない応答: ステータスと本文を返却する
        return error.code, _parse(error.read())
    except (urllib.error.URLError, OSError) as error:
        # つながらない・打ち切った
        reason = failure_reason(error, _RESPONSE_LIMIT)
        if log_failures:
            logger.warning(
                "mindstella.project_index.request_failed",
                extra={"method": method, "path": path, "status": None, "reason": reason},
            )
        raise ProjectIndexUnreachableError(
            None, f"project-index へつながりません（ポート {port}・{method} {path}）: {reason}"
        ) from error


def _is_missing_kind(value: object) -> TypeGuard[Literal["source", "ref", "doc"]]:
    """404 の `missing` が、配信元・ブランチ・文書のどれかか。"""
    return value in _MISSING_KINDS


def _missing_or_failed(method: str, path: str, status: int, body: dict[str, object]) -> ProjectIndexError:
    """404 で `missing` が配信元・ブランチ・文書なら DocMissingError、それ以外は想定していないステータスの ProjectIndexError を作る。"""
    missing = body.get("missing")
    # 配信元・ブランチ・文書が無い
    if status == HTTPStatus.NOT_FOUND and _is_missing_kind(missing):
        return DocMissingError(missing=missing, value=str(body.get("value") or ""))
    return _failed(method, path, status, body)


def _parse(raw: bytes) -> dict[str, object]:
    """本文を JSON のオブジェクトとして読み込む。読み込めなければ空のオブジェクト。"""
    try:
        value: object = cast("object", json.loads(raw)) if raw else {}
    except ValueError:
        return {}
    return value if is_dict(value) else {}


def _failed(
    method: str, path: str, status: int, body: dict[str, object], *, log_failures: bool = True
) -> ProjectIndexError:
    """想定していないステータスの ProjectIndexError を作り、記録する（log_failures が偽なら記録しない）。"""
    reason = str(body.get("detail") or body.get("title") or body)
    if log_failures:
        logger.warning(
            "mindstella.project_index.request_failed",
            extra={"method": method, "path": path, "status": status, "reason": reason},
        )
    return ProjectIndexError(
        status, f"project-index が {status} を返しました（{method} {path}）: {reason}"
    )


def list_terms(port: int, source: str, cwd: Path) -> list[TermRecord]:
    """文書の MCP の search_docs で、配信元の用語集の全ての用語を用語ごとのバージョンと共に返却する。"""
    records: list[TermRecord] = []
    cursor: str | None = None
    while True:
        arguments: dict[str, object] = {
            "source": source,
            "cwd": str(cwd),
            "filter": {"field": "kind", "op": "eq", "values": [TERMS_KIND]},
            "view": "full",
            "format": "json",
            "repeat_seen": True,
        }
        if cursor is not None:
            arguments["cursor"] = cursor
        result = _call_tool(port, "search_docs", arguments)
        text = _result_text(result)
        # ツールがエラーを返却した: 照合できない
        if result.is_error:
            raise ProjectIndexError(_TOOL_ERROR, text)
        page = as_dict(cast("object", json.loads(text)))
        docs = page.get("items")
        for doc in docs if is_list(docs) else []:
            if not is_dict(doc):
                continue
            raw_values = doc.get("values")
            values = raw_values if is_dict(raw_values) else doc
            item = cast("object", yaml.safe_load(str(values.get("body") or doc.get("body") or "")))
            if is_dict(item):
                records.append(
                    TermRecord(
                        item=as_item(item, "terms"),
                        version=str(values.get("version") or doc.get("version")),
                    )
                )
        cursor = as_str_or_none(page.get("next_cursor"))
        # 続きが無い: 全ての用語を集め終えた
        if not cursor:
            return records


def write_docs(port: int, source: str, cwd: Path, operations: list[dict[str, object]]) -> Literal["written", "conflict"]:
    """文書の MCP の write_docs を 1 回呼び、書き込んだら written、ほかの書き込みと重なって断られたら conflict を返却する。"""
    result = _call_tool(port, "write_docs", {"source": source, "cwd": str(cwd), "operations": operations})
    # 書き込んだ
    if not result.is_error:
        return "written"
    text = _result_text(result)
    name = text.split(":", 1)[0].strip()
    # 重なりのエラー: 次の回に照合し直す
    if name in CONFLICT_ERRORS and (name not in _ID_VIOLATION_ERRORS or _only_create_id_violations(text, operations)):
        return "conflict"
    raise ProjectIndexError(_TOOL_ERROR, text)


def _only_create_id_violations(text: str, operations: list[dict[str, object]]) -> bool:
    """write_docs の違反が全て create の操作の id のときだけ真を返却する。"""
    violations = cast("list[tuple[str, str]]", _VIOLATION_PATH.findall(text))
    return bool(violations) and all(
        key == "id" and int(index) < len(operations) and operations[int(index)].get("op") == "create"
        for index, key in violations
    )


def _result_text(result: CallToolResult) -> str:
    """ツールの結果の本文をつないで返却する。"""
    return "".join(getattr(content, "text", "") for content in result.content)


def _call_tool(port: int, name: str, arguments: dict[str, object]) -> CallToolResult:
    """project-index の文書の MCP へつなぎ、ツールを 1 回呼ぶ（変更の検知のスレッドから同期で呼ぶ）。"""

    async def call() -> CallToolResult:
        async with (
            asyncio.timeout(wait_limits.sec(_RESPONSE_LIMIT)),
            build_mcp_client(_RESPONSE_LIMIT) as http_client,
            streamable_http_client(f"http://127.0.0.1:{port}{MCP_PATH}", http_client=http_client) as (
                read_stream,
                write_stream,
                *_,
            ),
            ClientSession(read_stream, write_stream) as session,
        ):
            await session.initialize()
            return await session.call_tool(name, arguments)

    try:
        return asyncio.run(call())
    except (OSError, TimeoutError, ExceptionGroup) as error:
        # つながらない・打ち切った
        reason = failure_reason(error, _RESPONSE_LIMIT)
        logger.warning(
            "mindstella.project_index.request_failed",
            extra={"method": "MCP", "path": name, "status": None, "reason": reason},
        )
        raise ProjectIndexError(None, f"project-index へつながりません（ポート {port}・MCP {name}）: {reason}") from error
