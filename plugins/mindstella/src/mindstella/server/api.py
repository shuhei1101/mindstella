"""ワークスペースの作成・一覧・状態の取得・クローズと、MindStella のセッションの作成・一覧・停止、フックの出来事の受け取りの HTTP の経路。"""

from __future__ import annotations

import functools
import json
import logging
from http import HTTPStatus
from typing import TYPE_CHECKING, cast

from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from mindstella.features import workspaces
from mindstella.features.claude_input import mcp_reconnect
from mindstella.features.sessions import sessions
from mindstella.server import startup
from mindstella.shared.errors import ApiError
from mindstella.shared.store import is_dict

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from starlette.requests import Request

    from mindstella.shared.server_context import ResidentContext

logger = logging.getLogger("mindstella.api")

# problem+json の media type
_PROBLEM_MEDIA_TYPE = "application/problem+json"

# 端末の中とみなすホスト名
_LOCAL_HOSTS = ("127.0.0.1", "localhost")

# DELETE の force を真とみなす値
_TRUE_VALUES = ("1", "true", "yes")

# GET /workspaces の include_closed が受ける値と、その真偽
_INCLUDE_CLOSED_VALUES = {"true": True, "false": False}


def build_routes(ctx: ResidentContext) -> list[Route]:
    """MindStella の API の経路を返却する。"""

    async def create_workspace(request: Request) -> Response:
        """ワークスペースを作る。"""
        body = await _json_body(request, required=True)
        status, result = await run_in_threadpool(workspaces.create_workspace, body, ctx)
        return JSONResponse(result, status_code=status)

    async def list_workspaces(request: Request) -> Response:
        """ワークスペースの一覧を返却する。"""
        raw = request.query_params.get("include_closed", "false")
        # true・false のどちらでもない: 要求の誤り
        if raw not in _INCLUDE_CLOSED_VALUES:
            raise ApiError(400, "request", "include_closed は true か false にしてください")
        result = await run_in_threadpool(
            workspaces.list_workspaces, ctx, include_closed=_INCLUDE_CLOSED_VALUES[raw]
        )
        return JSONResponse(result)

    async def workspace_status(request: Request) -> Response:
        """ワークスペースと MindStella のセッションの状態を返却する。"""
        result = await run_in_threadpool(
            workspaces.workspace_status, cast("str", request.path_params["id"]), ctx
        )
        return JSONResponse(result)

    async def create_session(request: Request) -> Response:
        """MindStella のセッションを作る。"""
        body = await _json_body(request, required=False)
        config_dir = body.get("claude_config_dir")
        if config_dir is not None and not isinstance(config_dir, str):
            raise ApiError(400, "body", "claude_config_dir は文字列にしてください")
        status, result = await run_in_threadpool(
            sessions.create_session, cast("str", request.path_params["id"]), config_dir, ctx
        )
        return JSONResponse(result, status_code=status)

    async def list_sessions(request: Request) -> Response:
        """MindStella のセッションの一覧を返却する。"""
        result = await run_in_threadpool(sessions.list_sessions, cast("str", request.path_params["id"]), ctx)
        return JSONResponse(result)

    async def stop_session(request: Request) -> Response:
        """MindStella のセッションを止める。"""
        force = request.query_params.get("force", "").lower() in _TRUE_VALUES
        status, result = await run_in_threadpool(
            sessions.stop_session,
            cast("str", request.path_params["id"]),
            cast("str", request.path_params["session"]),
            ctx,
            force=force,
        )
        return JSONResponse(result, status_code=status)

    async def restart_session(request: Request) -> Response:
        """MindStella のセッションを再起動する。"""
        force = request.query_params.get("force", "").lower() in _TRUE_VALUES
        body = await _json_body(request, required=False)
        account = body.get("account")
        resume = body.get("resume")
        if account is not None and (not isinstance(account, str) or not account):
            raise ApiError(422, "request", "account は空でない文字列か null にしてください")
        if resume is not None and not isinstance(resume, bool):
            raise ApiError(422, "request", "resume は真偽か null にしてください")
        status, result = await run_in_threadpool(
            functools.partial(
                sessions.restart_session,
                cast("str", request.path_params["id"]),
                cast("str", request.path_params["session"]),
                "api",
                ctx,
                force=force,
                account=account,
                resume=resume,
            )
        )
        return JSONResponse(result, status_code=status)

    async def reconnect_mcp(request: Request) -> Response:
        """MindStella のセッションの MCP の再接続を依頼する（結果を待つので、スレッドで呼ぶ）。"""
        result = await run_in_threadpool(
            mcp_reconnect.reconnect_mcp,
            cast("str", request.path_params["id"]),
            cast("str", request.path_params["session"]),
            ctx,
        )
        return JSONResponse(result)

    async def close_workspace(request: Request) -> Response:
        """ワークスペースをクローズにする。"""
        result = await run_in_threadpool(workspaces.close_workspace, cast("str", request.path_params["id"]), ctx)
        return JSONResponse(result)

    async def reopen_workspace(request: Request) -> Response:
        """ワークスペースを開き直す。"""
        result = await run_in_threadpool(workspaces.reopen_workspace, cast("str", request.path_params["id"]), ctx)
        return JSONResponse(result)

    async def restore_preview(request: Request) -> Response:
        """画面を開ける状態に戻す（フックの終わりを待つので、スレッドで呼ぶ）。"""
        result = await run_in_threadpool(startup.restore_preview, ctx, cast("str", request.path_params["id"]))
        return JSONResponse(result)

    async def delete_workspace(request: Request) -> Response:
        """ワークスペースを削除する。"""
        result = await run_in_threadpool(workspaces.delete_workspace, cast("str", request.path_params["id"]), ctx)
        return JSONResponse(result)

    async def update_workspace(request: Request) -> Response:
        """ワークスペースの設定を書き換える。"""
        body = await _json_body(request, required=True)
        result = await run_in_threadpool(
            workspaces.update_workspace, cast("str", request.path_params["id"]), body, ctx
        )
        return JSONResponse(result)

    async def record_event(request: Request) -> Response:
        """フックが送信した出来事を記録する。"""
        body = await _json_body(request, required=True)
        result = await run_in_threadpool(
            sessions.record_event, cast("str", request.path_params["session"]), body, ctx
        )
        return JSONResponse(
            {
                "recorded": result.outcome == "recorded",
                "child_claude": result.outcome == "child_claude",
                "block_reason": result.block_reason,
            }
        )

    async def resume_status(request: Request) -> Response:
        """再開の状況を返却する。"""
        body = await _json_body(request, required=True)
        result = await run_in_threadpool(
            sessions.resume_status, cast("str", request.path_params["session"]), body, ctx
        )
        return JSONResponse(result)

    async def advance_read_point(request: Request) -> Response:
        """前回参照した時点を進める。"""
        body = await _json_body(request, required=True)
        result = await run_in_threadpool(
            sessions.advance_read_point, cast("str", request.path_params["session"]), body, ctx
        )
        return JSONResponse(result)

    def guarded(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        """Host を確認してから呼び、ApiError を problem+json にする。"""

        async def endpoint(request: Request) -> Response:
            """経路の起点。"""
            try:
                check_host(request, ctx.port)
                workspace_id = cast("str | None", request.path_params.get("id"))
                # 経路がワークスペースの ID を持つ: 起動時の移し替えが済むまで待つ
                if workspace_id is not None:
                    await run_in_threadpool(ctx.migration_gate.wait, workspace_id)
                return await handler(request)
            except ApiError as error:
                return problem_response(error)
            except Exception:
                logger.exception(
                    "mindstella.api.unexpected_error",
                    extra={"method": request.method, "path": request.url.path},
                )
                return problem_response(
                    ApiError(
                        500,
                        "internal",
                        "常駐サーバーの中でエラーが起きました（server.log を見てください）",
                    )
                )

        return endpoint

    return [
        Route("/workspaces", guarded(create_workspace), methods=["POST"]),
        Route("/workspaces", guarded(list_workspaces), methods=["GET"]),
        Route("/workspaces/{id}", guarded(workspace_status), methods=["GET"]),
        Route("/workspaces/{id}/sessions", guarded(create_session), methods=["POST"]),
        Route("/workspaces/{id}/sessions", guarded(list_sessions), methods=["GET"]),
        Route("/workspaces/{id}/sessions/{session}", guarded(stop_session), methods=["DELETE"]),
        Route(
            "/workspaces/{id}/sessions/{session}/restart",
            guarded(restart_session),
            methods=["POST"],
        ),
        Route(
            "/workspaces/{id}/sessions/{session}/reconnect-mcp",
            guarded(reconnect_mcp),
            methods=["POST"],
        ),
        Route("/workspaces/{id}/close", guarded(close_workspace), methods=["POST"]),
        Route("/workspaces/{id}/reopen", guarded(reopen_workspace), methods=["POST"]),
        Route("/workspaces/{id}/preview", guarded(restore_preview), methods=["POST"]),
        Route("/workspaces/{id}", guarded(delete_workspace), methods=["DELETE"]),
        Route("/workspaces/{id}", guarded(update_workspace), methods=["PATCH"]),
        Route("/_admin/sessions/{session}/events", guarded(record_event), methods=["POST"]),
        Route("/_admin/sessions/{session}/resume", guarded(resume_status), methods=["POST"]),
        Route(
            "/_admin/sessions/{session}/read_point", guarded(advance_read_point), methods=["POST"]
        ),
    ]


def check_host(request: Request, port: int) -> None:
    """Host が端末の中の値で、Origin があるときも同じ値かを確認する。"""
    hosts = {f"{name}:{port}" for name in _LOCAL_HOSTS}
    origins = {f"http://{host}" for host in hosts}
    host = request.headers.get("host")
    origin = request.headers.get("origin")
    if host not in hosts or (origin is not None and origin not in origins):
        logger.warning("mindstella.api.host_rejected", extra={"host": host, "origin": origin})
        raise ApiError(403, "host", "端末の中（127.0.0.1・localhost）からの要求だけを受けます")


def problem_response(error: ApiError) -> JSONResponse:
    """ApiError を application/problem+json の応答にする。"""
    content: dict[str, object] = {
        "type": "about:blank",
        "title": HTTPStatus(error.status).phrase,
        "status": error.status,
        "detail": error.detail,
        "stage": error.stage,
        **error.extra,
    }
    return JSONResponse(content, status_code=error.status, media_type=_PROBLEM_MEDIA_TYPE)


async def _json_body(request: Request, *, required: bool) -> dict[str, object]:
    """本文を JSON のオブジェクトとして読み込む。空の本文は required でなければ空のオブジェクト。"""
    raw = await request.body()
    if not raw and not required:
        return {}
    try:
        value = cast("object", json.loads(raw))
    except ValueError as error:
        raise ApiError(400, "body", f"本文を JSON として読めません: {error}") from error
    if not is_dict(value):
        raise ApiError(400, "body", "本文は JSON のオブジェクトにしてください")
    return value
