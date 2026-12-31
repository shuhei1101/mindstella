"""起動のコマンド（`bin/mindstella`）が呼ぶ、プラグインのフォルダの検索と MindStella の API の呼び出しの手助け。

使用方法（起動のコマンドが仮想環境の Python で起動する）:
# `claude plugin list --json` の出力を標準入力へ引き渡し、インストールした今のバージョンのフォルダを 1 行出す
{python_path} entrypoints/launch.py --find-plugin
# ワークスペースと MindStella のセッションを作り、画面の URL とつなぐペインを 1 行ずつ出す
{python_path} entrypoints/launch.py --start {ワークスペースのフォルダ} [--flow {配信元の ID}#{文書の ID}] [--mcp-config {ファイル}] [--plugin-dir {フォルダ}]...
# 常駐サーバーの状態を出す
{python_path} entrypoints/launch.py --server-status
# MindStella のセッション 1 件の MCP の再接続を依頼し、結果を出す（省くと環境変数の自身のセッション）
{python_path} entrypoints/launch.py --reconnect-mcp [{ワークスペースのフォルダか ID}]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, TypeGuard, cast

from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from http.client import HTTPResponse

# `claude plugin list --json` の要素の `id` で引く値
PLUGIN_ID = "mindstella@mindstella"

# 標準エラーに出す行の頭
_MESSAGE_PREFIX = "[mindstella] "
_ERROR_PREFIX = "[mindstella] エラー: "

# プラグインがインストールされていないときに案内するコマンド
_INSTALL_GUIDE = (
    "インストールするには: claude plugin marketplace add shuhei1101/mindstella"
    " && claude plugin install mindstella@mindstella"
)

# 常駐サーバーの状態の経路
_STATUS_PATH = "/_admin/status"

# 状態の GET を打ち切る秒数の環境変数
_STATUS_TIMEOUT_ENV = "MINDSTELLA_SERVER_STATUS_TIMEOUT"

# 時間をおいて再実行する案内
_RETRY_GUIDE = "時間をおいて、もう一度実行してください"

# 代理を通さずに 127.0.0.1 へつなぐ開き方
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# MindStella の API を呼ぶ関数の型（ポート・メソッド・パス・本文・打ち切りの秒数）
Request = Callable[..., tuple[int, dict[str, object]]]


class PluginNotInstalledError(Exception):
    """`claude plugin list --json` に `PLUGIN_ID` が無い。"""


class _StatusError(Exception):
    """応答を待つ上限を取得するための、常駐サーバーの状態を取得できない。"""


def find_plugin_dir(listing: list[dict[str, object]]) -> Path:
    """`claude plugin list --json` の一覧から、インストールした mindstella の今のバージョンのフォルダを引く。"""
    for plugin in listing:
        if plugin.get("id") == PLUGIN_ID:
            return Path(str(plugin["installPath"]))
    msg = f"プラグイン {PLUGIN_ID} がインストールされていません"
    raise PluginNotInstalledError(msg)


def api_request(
    port: int,
    method: str,
    path: str,
    body: dict[str, object] | None,
    timeout: float,
) -> tuple[int, dict[str, object]]:
    """`http://127.0.0.1:{port}{path}` へ JSON を送信し、ステータスと JSON の本文を返却する（パスの ASCII でない文字は百分率で符号化する）。"""
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{urllib.parse.quote(path, safe='/?=&%')}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        method=method,
        headers={"Content-Type": "application/json", "Host": f"127.0.0.1:{port}"},
    )
    try:
        with cast("HTTPResponse", _OPENER.open(request, timeout=timeout)) as response:
            return response.status, _parse(response.read())
    except urllib.error.HTTPError as error:
        # 200 番台でない応答: problem+json の本文を返却する
        return error.code, _parse(error.read())


class _CliArgs(argparse.Namespace):
    """argparse で解析したコマンドの引数。"""

    folder: str
    flow: str | None
    mcp_config: str | None
    plugin_dir: list[str]


def run_start(
    argv: list[str],
    *,
    environ: Mapping[str, str],
    stdout: TextIO,
    stderr: TextIO,
    request: Request = api_request,
) -> int:
    """ワークスペースと MindStella のセッションを作り、画面の URL とつなぐペインを 1 行ずつ出す。"""
    parser = argparse.ArgumentParser(
        prog="mindstella", description="ワークスペースで MindStella のセッションを起動する"
    )
    parser.add_argument("folder", help="ワークスペースのフォルダ")
    parser.add_argument("--flow", help="進め方の文書（{配信元の ID}#{文書の ID}）")
    parser.add_argument("--mcp-config", help="追加の MCP の定義の JSON のファイル")
    parser.add_argument(
        "--plugin-dir", action="append", default=[], help="追加のプラグインのフォルダ（何度でも）"
    )
    args = parser.parse_args(argv, namespace=_CliArgs())
    port = int(environ.get("MINDSTELLA_PORT") or MINDSTELLA_DEFAULT_PORT)

    try:
        body = _workspace_body(args)
    except (OSError, ValueError) as error:
        print(f"{_ERROR_PREFIX}{error}", file=stderr)
        return 1
    try:
        timeout = _request_limits(port, environ, request)["create_session_sec"]
    except _StatusError as error:
        print(
            f"{_ERROR_PREFIX}{error}。ワークスペースも MindStella のセッションも作成していません",
            file=stderr,
        )
        print(_RETRY_GUIDE, file=stderr)
        return 1
    try:
        status, created = request(port, "POST", "/workspaces", body, timeout)
        # ワークスペースを作れない: 理由を出す
        if status not in (HTTPStatus.OK, HTTPStatus.CREATED):
            print(f"{_ERROR_PREFIX}{created.get('detail') or created}", file=stderr)
            return 1
        workspace_id = str(created["id"])
        url = str(created.get("url") or "")
        print(f"{_MESSAGE_PREFIX}ワークスペース: {workspace_id}", file=stderr)
        config_dir = environ.get("CLAUDE_CONFIG_DIR") or None
        session_body = {
            "claude_config_dir": str(Path(config_dir).absolute()) if config_dir else None
        }
        path = f"/workspaces/{workspace_id}/sessions"
        status, session = request(port, "POST", path, session_body, timeout)
    except OSError as error:
        # 上限までに応答が無い: 作成は続いているため、再実行でつなげる
        if isinstance(getattr(error, "reason", None) or error, TimeoutError):
            print(f"{_ERROR_PREFIX}常駐サーバーの応答がありません（時間切れ: {timeout:g} 秒）", file=stderr)
            print(
                "記録の移し替えの途中の可能性があります。もう一度実行すると、作成済みの MindStella のセッションへつなぎます",
                file=stderr,
            )
            return 1
        print(f"{_ERROR_PREFIX}常駐サーバーへつながりません（ポート {port}）: {error}", file=stderr)
        return 1
    # 既にある: そのペインへつなぐ
    if status == HTTPStatus.CONFLICT and session.get("stage") == "exists":
        print(
            f"{_MESSAGE_PREFIX}既にある MindStella のセッションへつなぎます: {session.get('session')}",
            file=stderr,
        )
    # 作れない: 理由と画面の URL を出す
    elif status != HTTPStatus.CREATED:
        print(f"{_ERROR_PREFIX}{session.get('detail') or session}", file=stderr)
        print(f"画面: {url}", file=stderr)
        return 1
    else:
        print(f"{_MESSAGE_PREFIX}MindStella のセッション: {session.get('session')}", file=stderr)
        print(f"{_MESSAGE_PREFIX}起動したアカウント: {session.get('account')}", file=stderr)
    print(url, file=stdout)
    print(session.get("pane"), file=stdout)
    return 0


def run_server_status(
    environ: Mapping[str, str], stdout: TextIO, *, request: Request = api_request
) -> int:
    """常駐サーバーの状態（ポート・バージョン・プラグインのフォルダ・配信）を出す。待ち受けていなければ 1。"""
    port = int(environ.get("MINDSTELLA_PORT") or MINDSTELLA_DEFAULT_PORT)
    try:
        limit = wait_limits.env_sec(environ, _STATUS_TIMEOUT_ENV)
    except wait_limits.WaitLimitError as error:
        print(f"{_ERROR_PREFIX}{error}", file=sys.stderr)
        return 1
    try:
        status, body = request(port, "GET", _STATUS_PATH, None, limit)
    except OSError as error:
        reason = wait_limits.failure_reason(error, wait_limits.describe_env(limit, _STATUS_TIMEOUT_ENV))
        print(
            f"{_ERROR_PREFIX}常駐サーバーが待ち受けていません（ポート {port}）: {reason}",
            file=sys.stderr,
        )
        return 1
    if status != HTTPStatus.OK:
        print(
            f"{_ERROR_PREFIX}常駐サーバーの状態を読めません（ポート {port}・ステータス {status}）",
            file=sys.stderr,
        )
        return 1
    print(f"ポート: {body.get('port', port)}", file=stdout)
    print(f"バージョン: {body.get('version')}", file=stdout)
    print(f"プラグインのフォルダ: {body.get('plugin_root')}", file=stdout)
    listed = body.get("previews")
    previews = listed if _is_list(listed) else []
    print(f"配信: {len(previews)} 件", file=stdout)
    for preview in previews:
        if _is_dict(preview):
            print(f"  {preview.get('workspace')} {preview.get('url')}", file=stdout)
    return 0


def run_reconnect_mcp(
    argv: list[str],
    *,
    environ: Mapping[str, str],
    stdout: TextIO,
    stderr: TextIO,
    request: Request = api_request,
) -> int:
    """対象の MindStella のセッションの MCP の再接続を依頼し、結果を出す。確認できなければ 1、対象が無ければ 2。"""
    # Bash のツールの時間切れより前に終えるための、全体の待ちの期限
    deadline = time.monotonic() + wait_limits.HOOK_TOTAL_SEC
    port = int(environ.get("MINDSTELLA_PORT") or MINDSTELLA_DEFAULT_PORT)
    workspace_id = environ.get("MINDSTELLA_WORKSPACE") or ""
    session_id = environ.get("MINDSTELLA_SESSION") or ""
    # MindStella のセッションの外で、指定が無い: 対象を決められない
    if not argv and (not workspace_id or not session_id):
        print(
            f"{_ERROR_PREFIX}MindStella のセッションの外では、ワークスペースを指定してください",
            file=stderr,
        )
        return 2
    try:
        limits = _request_limits(port, environ, request)
    except _StatusError as error:
        print(f"{_ERROR_PREFIX}{error}。入力していません", file=stderr)
        print(_RETRY_GUIDE, file=stderr)
        return 1

    def limit_of(name: str) -> float:
        """応答を待つ秒数を、全体の残り時間に収めて返却する。"""
        return min(limits[name], max(deadline - time.monotonic(), 0.0))

    # ワークスペースの指定がある: 最後の MindStella のセッションを対象にする
    if argv:
        workspace_id = _workspace_id_from(argv[0])
        try:
            session_id = _last_session(port, workspace_id, request, limit_of("list_sessions_sec"))
        except (OSError, HTTPException) as error:
            print(
                f"{_ERROR_PREFIX}MindStella のセッションの一覧を取得できないため、入力していません: {error}",
                file=stderr,
            )
            print(_RETRY_GUIDE, file=stderr)
            return 1
        except _RejectedError as error:
            print(f"{_ERROR_PREFIX}{error}", file=stderr)
            return 1
    path = f"/workspaces/{workspace_id}/sessions/{session_id}/reconnect-mcp"
    timeout = limit_of("reconnect_mcp_sec")
    try:
        status, body = request(port, "POST", path, None, timeout)
    except (OSError, HTTPException) as error:
        reason = wait_limits.failure_reason(error, f"{timeout:g} 秒")
        print(
            f"{_ERROR_PREFIX}常駐サーバーから応答が無いため、入力済みかを確認できません: {reason}", file=stderr
        )
        print("ツールを使用できるかを確認し、使用できない場合はもう一度実行してください", file=stderr)
        return 1
    if status != HTTPStatus.OK:
        print(f"{_ERROR_PREFIX}{_detail_of(status, body)}", file=stderr)
        return 1
    return _print_reconnect_result(body, stdout, stderr)


class _RejectedError(Exception):
    """常駐サーバーが要求を断ったか、対象の MindStella のセッションが無い。"""


def _request_limits(port: int, environ: Mapping[str, str], request: Request) -> dict[str, float]:
    """常駐サーバーの状態の応答から、応答を待つ上限の秒数を取得する。取得できなければ _StatusError。"""
    try:
        limit = wait_limits.env_sec(environ, _STATUS_TIMEOUT_ENV)
    except wait_limits.WaitLimitError as error:
        raise _StatusError(str(error)) from error
    try:
        status, body = request(port, "GET", _STATUS_PATH, None, limit)
    except (OSError, HTTPException) as error:
        reason = wait_limits.failure_reason(error, wait_limits.describe_env(limit, _STATUS_TIMEOUT_ENV))
        msg = f"常駐サーバーの状態を取得できません（ポート {port}）: {reason}"
        raise _StatusError(msg) from error
    if status != HTTPStatus.OK:
        msg = f"常駐サーバーの状態を取得できません（ポート {port}・ステータス {status}）"
        raise _StatusError(msg)
    listed = body.get("request_limits")
    given = (
        {name: float(value) for name, value in listed.items() if isinstance(value, (int, float))}
        if _is_dict(listed)
        else {}
    )
    if given.keys() >= wait_limits.REQUEST_WAITS.keys():
        return given
    # 値を返却しないか、名前が足りない古いコードの常駐サーバー: 足りない分を既定値から計算する
    try:
        return {**wait_limits.request_limits(wait_limits.resolve({})), **given}
    except config_defaults.InvalidDefaultsError as error:
        msg = f"応答を待つ上限を計算できません: {error}"
        raise _StatusError(msg) from error


def _workspace_id_from(value: str) -> str:
    """フォルダならそのワークスペースの ID を、フォルダでなければ値を ID として返却する。"""
    folder = Path(value).expanduser()
    return workspace_id_of(folder) if folder.is_dir() else value


def _last_session(port: int, workspace_id: str, request: Request, timeout: float) -> str:
    """ワークスペースの最後の MindStella のセッションの ID を返却する。"""
    status, body = request(port, "GET", f"/workspaces/{workspace_id}/sessions", None, timeout)
    if status != HTTPStatus.OK:
        raise _RejectedError(_detail_of(status, body))
    listed = body.get("sessions")
    first = listed[0] if _is_list(listed) and listed else None
    if not _is_dict(first):
        msg = f"MindStella のセッションがありません: {workspace_id}"
        raise _RejectedError(msg)
    return str(first["id"])


def _detail_of(status: int, body: dict[str, object]) -> str:
    """断られた理由を返却する。理由が無い応答は、経路を持たない古いバージョンの常駐サーバーとみなす。"""
    detail = body.get("detail")
    if detail:
        return str(detail)
    return (
        f"常駐サーバーが理由の無いステータス {status} を返却しました。"
        "常駐サーバーのバージョンが古い場合は、mindstella server restart で再起動してください"
    )


def _print_reconnect_result(body: dict[str, object], stdout: TextIO, stderr: TextIO) -> int:
    """再接続の結果を出し、終了コードを返却する。"""
    line, hint = body.get("line"), body.get("hint")
    match body.get("result"):
        case "reconnected":
            print(f"MCP サーバーに再接続しました: {line}", file=stdout)
            return 0
        # 接続が切れたサーバーが無い: 再接続したことと区別する
        case "not_needed":
            print(f"再接続が必要な MCP サーバーはありませんでした: {line}", file=stdout)
            print(hint, file=stdout)
            return 0
        case _:
            print(f"{_ERROR_PREFIX}MCP サーバーへの再接続を確認できませんでした", file=stderr)
            if line:
                print(line, file=stderr)
            print(hint, file=stderr)
            return 1


def run_launch(
    argv: list[str] | None = None,
    *,
    stdin: TextIO | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """--find-plugin・--start・--server-status・--reconnect-mcp のどれかを実行する。"""
    raw = sys.argv[1:] if argv is None else argv
    env = os.environ if environ is None else environ
    # 先頭の引数で動きを分ける（--start の残りは run_start が読み込む）
    if raw[:1] == ["--start"]:
        return run_start(raw[1:], environ=env, stdout=sys.stdout, stderr=sys.stderr)
    if raw[:1] == ["--server-status"]:
        return run_server_status(env, sys.stdout)
    if raw[:1] == ["--reconnect-mcp"]:
        return run_reconnect_mcp(raw[1:], environ=env, stdout=sys.stdout, stderr=sys.stderr)
    parser = argparse.ArgumentParser(description="起動のコマンドの手助け")
    parser.add_argument(
        "--find-plugin",
        action="store_true",
        required=True,
        help="インストールした今の版のフォルダを出す",
    )
    parser.parse_args(raw)

    source = sys.stdin if stdin is None else stdin
    try:
        listing = cast("object", json.loads(source.read()))
    except ValueError:
        listing = None
    # 読み込めないか、配列でない
    if not _is_list(listing):
        print(f"{_ERROR_PREFIX}claude plugin list --json の出力を読めません", file=sys.stderr)
        return 1
    try:
        plugin_dir = find_plugin_dir([row for row in listing if _is_dict(row)])
    except PluginNotInstalledError as error:
        # プラグインが無い: 案内を出して、何も書き込まない
        print(f"{_ERROR_PREFIX}{error}", file=sys.stderr)
        print(_INSTALL_GUIDE, file=sys.stderr)
        return 1
    print(plugin_dir)
    return 0


def _workspace_body(args: _CliArgs) -> dict[str, object]:
    """引数から『ワークスペースの作成』の本文を作る。"""
    body: dict[str, object] = {
        "folder": str(Path(args.folder).expanduser().absolute()),
        "plugin_dirs": [str(Path(value).expanduser().absolute()) for value in args.plugin_dir],
    }
    if args.flow is not None:
        source, separator, doc = args.flow.partition("#")
        if not separator or not source or not doc:
            msg = f"--flow は {{配信元の ID}}#{{文書の ID}} にしてください: {args.flow}"
            raise ValueError(msg)
        body["flow"] = {"source": source, "doc": doc}
    if args.mcp_config is not None:
        body["mcp_config"] = cast("object", json.loads(
            Path(args.mcp_config).expanduser().read_text(encoding="utf-8")
        ))
    return body


def _parse(raw: bytes) -> dict[str, object]:
    """本文を JSON のオブジェクトとして読み込む。読み込めなければ空のオブジェクト。"""
    try:
        value: object = cast("object", json.loads(raw)) if raw else {}
    except ValueError:
        return {}
    return value if _is_dict(value) else {}


def _is_dict(value: object) -> TypeGuard[dict[str, object]]:
    """値がキーを全て文字列で持つ辞書か。JSON から読み込んだ値を `object` のまま絞り込む。"""
    return _is_object_dict(value) and all(isinstance(key, str) for key in value)


def _is_object_dict(value: object) -> TypeGuard[dict[object, object]]:
    """値が辞書か。キーと値を `object` のまま絞り込む。"""
    return isinstance(value, dict)


def _is_list(value: object) -> TypeGuard[list[object]]:
    """値が配列か。要素を `object` のまま絞り込む。"""
    return isinstance(value, list)
