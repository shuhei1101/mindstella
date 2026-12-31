"""常駐する mindstella の MCP サーバー。ワークスペースを読み書きするツールを登録し、`127.0.0.1` の HTTP で待ち受ける。

常駐サーバーの起動の確認（`ensure_server.py`）が書き込んだ systemd --user のユニットが `{仮想環境の Python} entrypoints/server.py` を起動する。
プレビューの配信、ワークスペースと MindStella のセッションの API、常駐サーバーの状態と停止も同じプロセスに持つ。
記録は `logging` で標準エラーへ書き込む。
"""

import json
import logging
import os
import signal
import socket
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, cast

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent
from pydantic import Field
from sse_starlette.sse import AppStatus
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse

from mindstella.features import external_docs, favorites, workspaces
from mindstella.features.claude_input import mcp_reconnect
from mindstella.features.claude_input.claude_input import InputTargets, Session, parse_session
from mindstella.features.claude_md.claude_md import FindClaudeMd, claude_md_finder
from mindstella.features.dialogs import dialog_rescue
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.features.preview.serve import (
    LISTEN_HOST,
    PREVIEW_PREFIX,
    PreviewEndpoint,
    PreviewRegistry,
    SessionAccess,
    load_external_access,
)
from mindstella.features.records import presets
from mindstella.features.sessions import input_watch, sessions, usage_watch
from mindstella.features.tools import commands
from mindstella.features.tools.tool_inputs import AdoptItem, ReplyItem, StatusItem, UpdateItem
from mindstella.integrations import notify
from mindstella.integrations.project_index import project_index
from mindstella.integrations.transcription.transcriber_registry import (
    InvalidTranscriberError,
    load_transcriber,
)
from mindstella.server import api, server_log, startup, stop_after_response
from mindstella.shared import config_defaults, state, wait_limits
from mindstella.shared.errors import (
    ApiError,
    ArgumentError,
    MindmapError,
    NotMindStellaSessionError,
    SchemaMismatchError,
)
from mindstella.shared.home_settings import (
    HomeSettings,
    InvalidSettingsError,
    home_settings_path,
    load_home_settings,
)
from mindstella.shared.kinds import KINDS
from mindstella.shared.ports import MINDSTELLA_DEFAULT_PORT
from mindstella.shared.server_context import ResidentContext
from mindstella.shared.store import (
    LEGACY_HINT,
    as_item,
    read_kind_items,
    require_workspace,
    workspace_lock,
)
from mindstella.shared.versions import PLUGIN_VERSION_FILE, read_plugin_version
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from mindstella.features.checks.body_check import BodyInspection

# MCP サーバーの名前（`server_status` の `name`）。Claude Code の中のツールの名前は `mcp__plugin_mindstella_mindstella__{ツール}` になる
SERVER_NAME = "mindstella"

# 登録するツールの名前の並び
TOOL_NAMES = (
    "next_id",
    "update_settings",
    "create_preset",
    "update_preset",
    "delete_preset",
    "set_favorite",
    "register_external_doc",
    "unregister_external_doc",
    "adopt",
    "edit_option",
    "changes_since_read",
    "user_choices",
    "commit",
    "pending",
    "check",
    "export",
    "preview_url",
    "readme",
    "threads",
    "thread",
    "new_thread",
    "reply",
    "set_thread_status",
    "update_thread",
    "workspaces",
    "workspace",
    "create_workspace",
    "create_session",
    "sessions",
    "stop_session",
    "restart_session",
    "reconnect_mcp",
    "close_workspace",
    "reopen_workspace",
    "delete_workspace",
    "update_workspace",
    "server_status",
    "server_stop",
)

# MindStella のセッションの呼び出しだけを受け付けるツール
MINDSTELLA_SESSION_TOOLS = ("commit", "new_thread", "reply", "set_thread_status", "update_thread")

# MCP の初期化の応答の `instructions`
INSTRUCTIONS = (
    "記録の検索・書き込み・削除・関連のたどりは、project-index の search_docs・write_docs・"
    "delete_docs・trace_related で行う（source はワークスペースの ID）。"
    "項目を足す前に next_id でその種類の ID を取る。"
    "commit とスレッドの書き込み（new_thread・reply・set_thread_status・update_thread）は、"
    "そのワークスペースの MindStella のセッションだけが呼べる。"
    "記録の進め方は、project-index の配信元 mindstella-agent-flows のエージェントフローに従う。"
)

# 待ち受けのポートを読み込む環境変数の名前
PORT_ENV = "MINDSTELLA_PORT"

# ポートの値の範囲
PORT_MIN = 1
PORT_MAX = 65535

# Streamable HTTP で待ち受けるパス（プラグインの `.mcp.json` の URL のパス）
MCP_PATH = "/mcp"

# `server_status` と同じ JSON を返却する GET のパス（`ensure_server.py` の同じ名前の定数と合わせる）
STATUS_PATH = "/_admin/status"

# 終わり始めてから、返却している途中のレスポンスとつながったままの MCP の通り道を待つ秒数
SHUTDOWN_GRACE_SEC = 2

# project-index のポートを引き渡す環境変数
_PI_PORT_ENV = "PROJECT_INDEX_PORT"

# 常駐サーバーの停止の上限の環境変数（ユニットの TimeoutStopSec と同じ値を持つ）
_STOP_TIMEOUT_ENV = "MINDSTELLA_SERVER_STOP_TIMEOUT"

# 停止の上限のうち、終了時のフックと通知の待ちに使用する割合
_STOP_WAIT_RATIO = 2 / 3

# `MindmapError` でない例外をツールのエラーにするときの文言
UNEXPECTED_ERROR = "予期しないエラー（{type}）: {message}"

# ツールの引数の型（入力のスキーマに説明が載る）
type _WorkspaceArg = Annotated[str, Field(description="ワークスペースのフォルダのパス")]
type _ItemIdArg = Annotated[str, Field(description="項目の ID（例 D-1）")]
type _SessionArg = Annotated[
    dict[str, object] | None,
    Field(description="ツールを呼んだセッションの値（PreToolUse のフックが入れる）"),
]

type _WorkspaceIdArg = Annotated[
    str, Field(description="ワークスペースの ID（create_workspace が返す id）")
]


# 配信の経路で受けるメソッド
PREVIEW_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE"]

logger = logging.getLogger("server")


class ExternalWatchTrigger(Protocol):
    """ツールが外部の資料の見回りを 1 回分依頼する相手の契約。"""

    def run_now(self, root: Path) -> None:
        """ワークスペースの外部の資料を、間隔を待たずに見回る。"""
        ...


class ToolContext(ResidentContext, Protocol):
    """MCP のツールが受ける常駐サーバーの文脈。常駐サーバーの文脈に、外部の資料の見回りを加える。"""

    @property
    def external_watch(self) -> ExternalWatchTrigger:
        """外部の資料の見回り。"""
        ...


class HttpAppSource(Protocol):
    """`main` が待ち受けるアプリを作る MCP サーバーの契約（`MCPServer` が満たす）。"""

    def streamable_http_app(self, *, streamable_http_path: str, host: str) -> Starlette:
        """Streamable HTTP で待ち受けるアプリを作る。"""
        ...


class HttpRunner(Protocol):
    """`main` が動かす HTTP のサーバーの契約（`uvicorn.Server` が満たす）。"""

    should_exit: bool

    def run(self, sockets: list[socket.socket] | None = None) -> None:
        """渡したソケットで待ち受け、終わるまで戻らない。"""
        ...


class ServerBuilder(Protocol):
    """`main` が MCP サーバーを組み立てる関数の契約（`build_server` が満たす）。"""

    def __call__(
        self,
        *,
        previews: PreviewRegistry,
        write_lock: threading.Lock,
        status: Callable[[], dict[str, object]],
        context: ToolContext,
    ) -> HttpAppSource:
        """ツールを登録した MCP サーバーを作る。"""
        ...


@dataclass(frozen=True)
class ServerContext:
    """ワークスペースの管理・セッションの管理・MindStella の API に引き渡す値。`main` が 1 つ作る。"""

    port: int
    pi_port: int
    state_root: Path
    # 配信元の行を直接読むグローバルの設定のファイル（project-index の端末の設定）
    settings_file: Path
    locks: workspaces.WorkspaceLocks
    previews: PreviewRegistry
    plugin_root: Path
    tmux: sessions.TmuxRunner
    proc: sessions.ProcessInspector
    write_lock: threading.Lock
    # mindstella のホームの設定（起動時に 1 回読む）
    home: HomeSettings
    # 外部の資料の見回り（`main` が作って始め、`commit` のツールが 1 回分を依頼する）
    external_watch: external_docs.ExternalWatcher
    # 移し替え待ち（`main` が 1 つ作り、起動時の照合が移し替え待ちにする）
    migration_gate: MigrationGate
    # ペインへの入力の宛先と鍵（配信の台帳と同じもの）
    input_targets: InputTargets


class InvalidPortError(Exception):
    """`MINDSTELLA_PORT` が 1〜65535 の整数でない。"""

    def __init__(self, value: str) -> None:
        """環境変数の値を持つ。"""
        super().__init__(f"{PORT_ENV} の値 {value} は誤りです。1〜65535 の整数を渡してください")
        self.value = value


class PortInUseError(Exception):
    """`MINDSTELLA_PORT` のポートで待ち受けられない。"""

    def __init__(self, port: int) -> None:
        """待ち受けようとしたポートを持つ。"""
        super().__init__(
            f"ポート {port} は別のプロセスが使っています。{PORT_ENV} で別のポートを渡してください"
        )
        self.port = port


def main(
    build: ServerBuilder | None = None,
    *,
    make_server: Callable[[Starlette], HttpRunner] | None = None,
    environ: Mapping[str, str] | None = None,
) -> int:
    """待ち受けのポートを取り、MCP サーバーを HTTP で動かし、終わり方を受けたら終了時のフックを呼んで配信を止めて終える。"""
    source = os.environ if environ is None else environ
    server_log.configure_logging(source)
    # 待ち受けを始める前にポートを取り、使用されていれば止まる
    try:
        port = read_port(source)
        listening = bind_socket(port)
    except (InvalidPortError, PortInUseError) as error:
        # 想定した止まり方なので、トレースバックは残さない
        logger.error("常駐サーバーを待ち受けられません: %s", error)  # noqa: TRY400
        return 1

    # 隔てた起動で監視する起動元を決める（指定が誤っていれば待ち受けずに止まる）
    try:
        parent = startup.resolve_parent(source)
    except startup.InvalidParentPidError as error:
        listening.close()
        logger.error("mindstella.startup.parent_pid_invalid value=%s", error.value)  # noqa: TRY400
        return 1

    # 固定の既定値を読み込む（読み込めない・キーが無いか型が違えば待ち受けずに止まる）
    try:
        defaults = config_defaults.defaults()
    except config_defaults.InvalidDefaultsError as error:
        listening.close()
        logger.error("常駐サーバーを待ち受けられません: %s", error)  # noqa: TRY400
        return 1

    # 文字起こしの実装を環境変数で選ぶ（誤っていれば待ち受けずに止まる）
    try:
        transcriber = load_transcriber(source)
    except InvalidTranscriberError as error:
        listening.close()
        logger.error(  # noqa: TRY400
            "常駐サーバーを待ち受けられません: %s（設定『サーバー』の許す値を渡してください）",
            error,
        )
        return 1

    # ホームの設定を読み込む（読み込めない・値が誤っていれば待ち受けずに止まる）
    try:
        home = load_home_settings(home_settings_path(source), environ=source)
        # 停止の上限は、ユニットの Environment= から参照する
        stop_timeout = wait_limits.env_sec(source, _STOP_TIMEOUT_ENV)
    except (InvalidSettingsError, wait_limits.WaitLimitError) as error:
        listening.close()
        logger.error(  # noqa: TRY400
            "常駐サーバーを待ち受けられません: %s（設定『サーバー』の許す値を記載してください）",
            error,
        )
        return 1
    # 待ちを始める前に、このプロセスで使用する秒数を確定する
    wait_limits.configure(home.waits)

    write_lock = threading.Lock()
    state_root = state.state_root(source)
    # ペインへの入力の宛先と鍵（配信の台帳と、MCP の再接続が同じものを使用する）
    input_targets = InputTargets(
        state_root=state_root,
        workspace_id=workspace_id_of,
        restarter=lambda root: _restart_for_comment(root, context),
        # 再起動の途中に届いたコメントは、準備ができるのを待ってから入力する
        waiter=lambda root: sessions.wait_until_running(workspace_id_of(root), context),
    )
    previews = PreviewRegistry(
        write_lock,
        port=port,
        external=load_external_access(
            source, public_host=home.public_host(), skip_hooks=startup.is_isolated(source)
        ),
        transcriber=transcriber,
        input_targets=input_targets,
        state_root=state_root,
        public_url=home.public_url,
        project_index_port=int(source.get(_PI_PORT_ENV) or defaults.project_index_port),
        # 画面の状態のバーからの状態の取得・再起動・開き直し（公開 URL で開いた画面からも呼ぶ）
        sessions=SessionAccess(
            status=lambda workspace_id: sessions.screen_session_status(workspace_id, context),
            restart=lambda workspace_id, account, resume: sessions.restart_session(
                workspace_id, None, "api", context, force=False, account=account, resume=resume
            ),
            reopen=lambda workspace_id: workspaces.reopen_workspace(workspace_id, context),
        ),
    )
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    plugin_root = PLUGIN_VERSION_FILE.parent
    version = str(read_plugin_version())
    pi_port = int(source.get(_PI_PORT_ENV) or defaults.project_index_port)
    # 型を宣言する（上の lambda が参照するため、型の推論が循環しないようにする）
    context: ServerContext = ServerContext(
        port=port,
        pi_port=pi_port,
        state_root=state_root,
        settings_file=project_index.settings_file(source),
        locks=workspaces.WorkspaceLocks(),
        previews=previews,
        plugin_root=plugin_root,
        tmux=sessions.TmuxRunner(),
        proc=sessions.ProcessInspector(),
        write_lock=write_lock,
        home=home,
        external_watch=external_docs.ExternalWatcher(
            targets=previews.external_targets,
            on_changed=previews.external_changed,
            heads=lambda source_id: project_index.branch_heads(pi_port, source_id),
            interval=external_docs.watch_interval(),
        ),
        migration_gate=MigrationGate(),
        input_targets=input_targets,
    )
    # 配っていないワークスペースの ID への要求で、配信を再開する関数を台帳へ指定する
    previews.set_resumer(lambda workspace_id: startup.resume_serving(context, workspace_id))

    def status() -> dict[str, object]:
        """今の常駐サーバーの状態を作る。"""
        return build_status(
            previews, port=port, started_at=started_at, plugin_root=plugin_root, version=version
        )

    # 停止を依頼された時刻（シグナルで終えるときは空のまま）
    stop_requested: list[float] = []

    def request_stop() -> None:
        """HTTP のサーバーに終わり始めるよう頼む。"""
        stop_requested.append(time.monotonic())
        http_server.should_exit = True

    mcp_server = (build or build_server)(
        previews=previews,
        write_lock=write_lock,
        status=status,
        context=context,
    )
    app = mcp_server.streamable_http_app(streamable_http_path=MCP_PATH, host=LISTEN_HOST)
    # server_stop の結果を送信し終えてから終わり始める
    app.add_middleware(stop_after_response.StopAfterResponse, begin_stop=request_stop)
    http_server = (make_server or _make_http_server)(app)
    # 待ち受けの前に、ID の一覧を作り直し、前の常駐サーバーの間に落ちた MindStella のセッションを照合する
    startup.reconcile_before_listen(context)
    # 落ちた MindStella のセッションを見回る（終えるときに止める）
    stop_watch = threading.Event()
    sessions.start_crash_watch(context, stop_watch)
    # 使用中のアカウントの利用枠を見回る（claude-balancer が無ければ始めない）
    usage_watch.start_usage_watch(context, stop_watch)
    # 取り込んでいない送信があるのに動いていない MindStella のセッションを見回る
    input_watch.start_input_watch(
        context, stop_watch, dialogs=dialog_rescue.DialogRescuer(context)
    )
    # 待ち受けと並行して、エージェントフローの配信元の行を今のプラグインへ向け直す
    startup.start_agent_flows_check(context, stop_watch)
    # 待ち受けと並行して、ID の一覧のワークスペースを配り始める
    startup.start_serve_registered(context, stop_watch)
    # 外の入口の登録の見回り（確認用のフックが無いときと、隔てた起動では始まらない）
    previews.start_registration_watch(stop_watch)
    # 隔てた起動: 起動元が止まったら常駐サーバーの停止と同じく終え始める
    if parent is not None:
        startup.start_parent_watch(parent, stop_watch, request_stop)
    # 外部の資料のブランチの先頭の commit を見回る（終えるときに止める）
    context.external_watch.start(stop_watch)
    logger.info(
        "常駐サーバーが待ち受けを始めた（ポート %s、バージョン %s、PID %s）",
        port,
        version,
        os.getpid(),
    )
    # uvicorn は終わり終えてから受けたシグナルを元のハンドラーへ再送信するので、SIGTERM を SystemExit にして finally まで進める
    previous_sigterm = signal.signal(signal.SIGTERM, _exit_on_sigterm)
    try:
        # 走っている間の SIGTERM・SIGINT のエンドポイントは uvicorn が配置し、受けると should_exit を真にする
        http_server.run(sockets=[listening])
    finally:
        # シグナルで終えたときと run が例外で戻ったときも、起動した配信を止める（終了時のフックもここで呼ぶ）
        signal.signal(signal.SIGTERM, previous_sigterm)
        stop_watch.set()
        # systemd が強制終了する前に終えるよう、停止を始めてからの待ちを停止の上限の 3 分の 2 に収める
        stop_started = stop_requested[0] if stop_requested else time.monotonic()
        previews.stop_all(deadline=stop_started + stop_timeout * _STOP_WAIT_RATIO)
        listening.close()
        logger.info("常駐サーバーを終えた")
    return 0


def _restart_for_comment(root: Path, context: ResidentContext) -> bool:
    """落ちていればコメントの契機で MindStella のセッションを再起動し、準備ができたかを返却する。"""
    workspace_id = workspace_id_of(root)
    try:
        alive = sessions.is_alive(
            context.state_root,
            workspace_id,
            context.tmux,
            context.proc,
            on_crashed=lambda: sessions.notify_stopped(context, workspace_id, "crashed"),
        )
    except (ApiError, OSError) as error:
        # 確認できない: 保存済みのコメントの送信を失敗にせず、スレッドに残す
        logger.warning(
            "mindstella.session.pane_check_failed",
            extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
        )
        return False
    # running で生きている（貼れなかったのは別の理由）: 再起動しない
    if alive:
        return False
    if not sessions.request_restart(workspace_id, "comment", context):
        return False
    return sessions.wait_until_running(workspace_id, context)


def _exit_on_sigterm(signum: int, frame: object) -> None:
    """uvicorn が再送信した SIGTERM を、終了コード 0 の SystemExit にする。"""
    raise SystemExit(0)


def _make_http_server(app: Starlette) -> uvicorn.Server:
    """アプリを動かす uvicorn の HTTP のサーバーを作る（記録の設定は `logging` のものを使用する）。"""
    # 終了の合図で MCP の応答のストリームが送信の前に閉じるのを防ぎ、SHUTDOWN_GRACE_SEC まで待たせる
    AppStatus.disable_automatic_graceful_drain()
    return uvicorn.Server(
        uvicorn.Config(app, log_config=None, timeout_graceful_shutdown=SHUTDOWN_GRACE_SEC)
    )


def read_port(environ: Mapping[str, str]) -> int:
    """`MINDSTELLA_PORT` を読み込み、待ち受けのポートにする（無いか空なら既定のポート）。"""
    value = environ.get(PORT_ENV) or ""
    if not value:
        return MINDSTELLA_DEFAULT_PORT
    try:
        port = int(value)
    except ValueError:
        raise InvalidPortError(value) from None
    if not PORT_MIN <= port <= PORT_MAX:
        raise InvalidPortError(value)
    return port


def bind_socket(port: int) -> socket.socket:
    """`LISTEN_HOST` のポートに bind したソケットを返却する（使用されていれば PortInUseError）。"""
    listening = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        listening.bind((LISTEN_HOST, port))
    except OSError as error:
        listening.close()
        raise PortInUseError(port) from error
    return listening


def build_status(
    previews: PreviewRegistry, *, port: int, started_at: str, plugin_root: Path, version: str
) -> dict[str, object]:
    """`server_status` と `GET /_admin/status` が返却する常駐サーバーの状態を作る。"""
    return {
        "name": SERVER_NAME,
        "version": version,
        "port": port,
        "pid": os.getpid(),
        "started_at": started_at,
        "plugin_root": str(plugin_root),
        "previews": previews.listing(),
        "request_limits": wait_limits.request_limits(
            {name: wait_limits.sec(name) for name in config_defaults.WAIT_NAMES}
        ),
    }


def run_server_stop(
    previews: PreviewRegistry, *, request_stop: Callable[[], None]
) -> dict[str, object]:
    """止める配信を結果にし、この応答を送信し終えたら終わり始めるよう頼む。"""
    stopping = previews.listing()
    request_stop()
    logger.info("server_stop を受けた（応答を返した後に終わり始める）")
    return {"stopping": True, "previews": stopping}


def build_server(
    *,
    previews: PreviewRegistry,
    write_lock: threading.Lock,
    status: Callable[[], dict[str, object]],
    context: ToolContext,
) -> MCPServer:
    """`TOOL_NAMES` のツールを登録した MCP サーバーを作る。"""
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    # ツールの `status` が同じ名前を覆うので、常駐サーバーの状態を作る関数は別の名前で持つ
    server_state = status

    def locate(workspace: str, session: dict[str, object] | None) -> Path:
        """workspace をセッションの作業フォルダから絶対パスにし、セッションがあればその宛先を書き換えて、移し替えが済むまで待つ。"""
        parsed = parse_session(session)
        root = resolve_workspace(workspace, parsed)
        if parsed is not None:
            previews.remember_session(root, parsed)
        # 起動時の移し替えが済むまで待つ（上限を超えた・失敗したワークスペースは ApiError）
        context.migration_gate.wait(workspace_id_of(root), folder=root)
        return root

    def find_claude_md(root: Path) -> FindClaudeMd:
        """ワークスペースのセッションに適用されている CLAUDE.md を検索する関数を作る。"""
        return claude_md_finder(
            root=root.resolve(), state_root=context.state_root, workspace_id=workspace_id_of(root)
        )

    def migrated[T](workspace_id: str, run: Callable[[], T]) -> Callable[[], T]:
        """ワークスペースの ID の移し替えが済むまで待ってから run を呼ぶ処理を返却する（ApiError は call_tool がツールのエラーにする）。"""

        def call() -> T:
            """移し替えを待ってから呼ぶ。"""
            context.migration_gate.wait(workspace_id)
            return run()

        return call

    def read(
        workspace: str,
        session: dict[str, object] | None,
        run: Callable[[Path], Mapping[str, object]],
        *,
        render: Callable[[dict[str, object]], str] | None = None,
    ) -> CallToolResult:
        """ワークスペースを読み込むだけのツールの処理を、鍵を取らずに呼ぶ。render は結果を本文の文字にする関数。"""
        try:
            root = locate(workspace, session)
        except (ArgumentError, ApiError) as error:
            return error_result(error)
        return call_tool(lambda: dict(run(root)), write_lock=write_lock, render=render)


    def write(
        workspace: str,
        session: dict[str, object] | None,
        run: Callable[[Path], dict[str, object]],
        *,
        create: bool = False,
        require: Callable[[Path], None] = require_workspace,
        tool: str | None = None,
        prepare: Callable[[Path], None] | None = None,
    ) -> CallToolResult:
        """ワークスペースを書き換えるツールの処理を、書き換えの鍵を取って呼ぶ。tool を引き渡すと MindStella のセッションに限る。prepare は鍵を取る前に呼ぶ。"""
        try:
            root = locate(workspace, session)
            # MindStella のセッションに限るツール: 違うセッションの呼び出しは何も書き込まない
            if tool is not None:
                require_mindstella_session(context, root, parse_session(session), tool)
        except (ArgumentError, ApiError, NotMindStellaSessionError) as error:
            return error_result(error)

        def run_and_discard(path: Path) -> dict[str, object]:
            """ツールの処理を呼び、書き込んだファイルを開いている画面の次の記録の取得で再読み込みさせる。"""
            payload = run(path)
            previews.discard_records(path)
            return payload

        return call_tool(
            lambda: run_and_discard(root),
            write_lock=write_lock,
            lock_root=root,
            lock_create=create,
            lock_require=require,
            before_lock=None if prepare is None else lambda: prepare(root),
        )

    @server.tool(
        name="next_id",
        description="項目を project-index の write_docs で書き込む前に、種類ごとの次の ID を返す。返した ID は予約として常駐サーバーが持ち、並行して取った ID と重ならない",
    )
    def next_id(
        workspace: _WorkspaceArg,
        kind: Annotated[
            str,
            Field(description=f"足す項目の種類（{'・'.join(KINDS)}）"),
        ],
        count: Annotated[int, Field(description="続けて取る ID の数（1〜50）")] = 1,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return read(workspace, session, lambda root: commands.run_next_id(root, kind, count=count))

    @server.tool(
        name="update_settings",
        description="設定（題名・話し合いの概要・関連する場所・保持する回数・表示の既定・文字起こし・mdmark の版・圧縮の後に注入する文書）を書き換える",
    )
    def update_settings(
        workspace: _WorkspaceArg,
        settings: Annotated[
            dict[str, object],
            Field(
                description="置き換える設定のキーと値。description・links・history_limit・display・transcription・compact_docs・feedback_check は null で消す"
            ),
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(workspace, session, lambda root: commands.run_update_settings(root, settings))

    @server.tool(
        name="create_preset",
        description="タグの式に名前を付けた絞り込みのプリセットを設定の末尾に追加し、該当する項目の件数を返す",
    )
    def create_preset(
        workspace: _WorkspaceArg,
        name: Annotated[str, Field(description="プリセットの名前（1〜40 字。ほかのプリセットと重ならない）")],
        filter: Annotated[
            dict[str, object],
            Field(
                description="タグの式。条件 {field: tags, op: eq|ne, values: [タグ], match: any|all} か and・or・not の束（3 レイヤーまで）"
            ),
        ],
        description: Annotated[str | None, Field(description="何を開くプリセットかを 1 文で")] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace,
            session,
            lambda root: presets.create_preset(root, name=name, description=description, expr=filter),
        )

    @server.tool(
        name="update_preset",
        description="名前で指したプリセットの名前・説明・タグの式・並び順のうち指定したものを置き換え、該当する項目の件数を返す",
    )
    def update_preset(
        workspace: _WorkspaceArg,
        name: Annotated[str, Field(description="書き換えるプリセットの今の名前")],
        new_name: Annotated[str | None, Field(description="変更後の名前")] = None,
        description: Annotated[str | None, Field(description="変更後の説明。空の文字列で説明を消す")] = None,
        filter: Annotated[dict[str, object] | None, Field(description="変更後のタグの式")] = None,
        position: Annotated[int | None, Field(description="移す先の並び順（1 始まり）")] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        changes = presets.PresetChanges(new_name=new_name, description=description, expr=filter, position=position)
        return write(workspace, session, lambda root: presets.update_preset(root, name=name, changes=changes))

    @server.tool(name="delete_preset", description="名前で指したプリセットを設定から消す")
    def delete_preset(
        workspace: _WorkspaceArg,
        name: Annotated[str, Field(description="消すプリセットの名前")],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(workspace, session, lambda root: presets.delete_preset(root, name=name))

    @server.tool(
        name="set_favorite",
        description="AI が、ID で指した項目をワークスペースのお気に入り（favorites.yaml）に登録・解除する。書き込んだら開いている画面へ知らせる。",
    )
    def set_favorite(
        workspace: _WorkspaceArg,
        id: Annotated[
            str,
            Field(description="登録・解除する項目の ID。登録は記録にある ID に限り、解除は記録に無い ID も受け付ける"),
        ],
        favorite: Annotated[bool, Field(description="true で登録、false で解除")],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace, session, lambda root: favorites.set_favorite(root, item_id=id, favorite=favorite)
        )

    @server.tool(
        name="register_external_doc",
        description="ほかの project-index の配信元のブランチの文書を、本文のファイルを持たない外部の資料としてワークスペースに登録する。登録済みの文書は書き込まずにその ID を返す。AI が直コミットできない文書も登録し、その理由を返す",
    )
    def register_external_doc(
        workspace: _WorkspaceArg,
        source: Annotated[str, Field(description="登録する文書の配信元の ID（project-index の端末の設定の sources[].id）")],
        ref: Annotated[str, Field(description="文書を取得するブランチ。本文の取得・見回り・直コミットの先をこのブランチに限る")],
        path: Annotated[str, Field(description="配信元の直下からの文書のパス（拡張子は問わない。Markdown・HTML でない文書は配信元の変換の結果を本文にする）")],
        session: _SessionArg = None,
    ) -> CallToolResult:
        try:
            root = locate(workspace, session)
        except (ArgumentError, ApiError) as error:
            return error_result(error)

        def run() -> dict[str, object]:
            # project-index への問い合わせは鍵の外で済ませ、docs.yaml の書き込みだけ鍵を取る
            payload = external_docs.register_external_doc(
                root,
                source=source,
                ref=ref,
                path=path,
                port=context.pi_port,
                lock=lambda: workspace_lock(root, write_lock),
            )
            _discard_external(root, external_docs.ExternalRef(source=source, ref=ref, path=path))
            return payload

        return call_tool(run, write_lock=write_lock)

    @server.tool(
        name="unregister_external_doc",
        description="外部の資料の登録を解除し、docs.yaml とお気に入りからその資料の行を削除する。配信元の文書は変えない。本文の資料は削除しない",
    )
    def unregister_external_doc(
        workspace: _WorkspaceArg,
        id: Annotated[str, Field(description="登録を解除する外部の資料の ID")],
        session: _SessionArg = None,
    ) -> CallToolResult:
        try:
            root = locate(workspace, session)
        except (ArgumentError, ApiError) as error:
            return error_result(error)

        def run() -> dict[str, object]:
            # 削除する前に外部の文書の指定を控え、削除した後にその取得の結果を捨てる
            item = next((row for row in read_kind_items(root, "docs") if row.get("id") == id), None)
            ref = None if item is None else external_docs.ExternalRef.of(as_item(item, "docs"))
            payload = external_docs.unregister_external_doc(root, item_id=id)
            if ref is not None:
                _discard_external(root, ref)
            return payload

        return call_tool(run, write_lock=write_lock, lock_root=root)

    def _discard_external(root: Path, ref: external_docs.ExternalRef) -> None:
        """外部の資料の取得の結果と、開いている画面の記録の応答を捨てる。"""
        previews.discard_external(root, ref)
        previews.discard_records(root)

    @server.tool(
        name="adopt",
        description="検討事項ごとに採用する案を 1 つに切り替え、状態を決定済みにする（1 回で 100 件まで。無い件は件ごとの error で返す）",
    )
    def adopt(
        workspace: _WorkspaceArg,
        items: Annotated[
            list[AdoptItem], Field(description="切り替える検討事項と案の並び（1〜100 件）")
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(workspace, session, lambda root: commands.run_adopt(root, items))

    @server.tool(
        name="edit_option",
        description="検討事項の案を記号で指して、1 つ足す・中身と推奨の印を直す・消す。指さない案はそのまま残る",
    )
    def edit_option(
        workspace: _WorkspaceArg,
        id: _ItemIdArg,
        action: Annotated[
            Literal["add", "update", "remove"],
            Field(description="add は末尾に足す、update は指した案を直す、remove は指した案を消す"),
        ],
        key: Annotated[
            str, Field(description="案の記号。add では足す案、update・remove では指す案")
        ],
        option: Annotated[
            dict[str, object] | None,
            Field(
                description="add・update の案の中身（content・pros・cons・note・reason・recommended）。recommended は true で推奨の印を立て（ほかの案の印は外れる）、false か null で外す。update は null のキーを消す。remove では渡さない"
            ),
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace, session, lambda root: commands.run_edit_option(root, id, action, key, option)
        )

    @server.tool(
        name="changes_since_read",
        description="AI が最後に読んだ時点より後に足した・変えた項目を、変わったキーと読んだ時点の値つきで返し、読んだ時点を今に進める",
    )
    def changes_since_read(workspace: _WorkspaceArg, session: _SessionArg = None) -> CallToolResult:
        return write(workspace, session, commands.run_changes_since_read)

    @server.tool(
        name="user_choices",
        description="利用者がプレビューで案を選んで送信した検討事項（選んだ案・送信した日時）を、送信した日時の古い順に返す",
    )
    def user_choices(workspace: _WorkspaceArg, session: _SessionArg = None) -> CallToolResult:
        return read(workspace, session, commands.run_user_choices)

    @server.tool(
        name="commit",
        description=(
            "まだまとめていない書き換えを、日時と一言の説明を付けた 1 つのまとまりにする。"
            "変えた Markdown の本文に、プレビューで記載の警告が出る箇所があれば、まとめずに箇所と修正方法を返す"
        ),
    )
    def commit(
        workspace: _WorkspaceArg,
        summary: Annotated[
            str, Field(description="このまとまりで何をしたかの一言の説明（1〜200 文字）")
        ],
        session: _SessionArg = None,
        *,
        hand_back: Annotated[
            bool,
            Field(
                description="手番を利用者へ返す直前の commit なら true。成功したら作業の完了を通知する"
            ),
        ] = False,
        force: Annotated[
            bool,
            Field(
                description=(
                    "本文の記載の警告を残してまとめるなら true。本文が正しく、点検の誤りと確認できたときだけ指定する。"
                    "強制したことと残した警告を記録する。タスクとスレッドの確認は省かない"
                )
            ),
        ] = False,
    ) -> CallToolResult:
        inspections: list[BodyInspection] = []

        def prepare(root: Path) -> None:
            """鍵を取る前に本文を点検し、結果を鍵の中の処理へ引き渡す。"""
            inspections.append(
                commands.prepare_commit(root, summary, state_root=context.state_root)
            )

        result = write(
            workspace,
            session,
            lambda root: commands.run_commit(
                root, summary, hand_back=hand_back, inspection=inspections[0], force=force
            ),
            tool="commit",
            prepare=prepare,
        )
        # まとまりにできた: 鍵を放した後に外部の資料を見回り、AI の直コミットを間隔を待たずに画面へ反映する
        if not result.is_error:
            context.external_watch.run_now(locate(workspace, session))
        # 手番を返却する commit が成功した: 鍵を放した後に作業の完了を通知する
        if hand_back and not result.is_error:
            workspace_id = workspace_id_of(locate(workspace, session))
            notify.notify_work_done(
                workspace_id, lambda: sessions.describe_workspace(context, workspace_id)
            )
        return result

    @server.tool(
        name="pending",
        description="まだまとめていない変更（足した項目・変えた項目とキー・削除した項目）を返す",
    )
    def pending(workspace: _WorkspaceArg, session: _SessionArg = None) -> CallToolResult:
        return read(workspace, session, commands.run_pending)

    @server.tool(name="check", description="スキーマ違反・参照切れ・本文のずれを洗い出す")
    def check(workspace: _WorkspaceArg, session: _SessionArg = None) -> CallToolResult:
        return read(workspace, session, lambda root: commands.run_check(root, port=context.pi_port))

    @server.tool(name="export", description="見るだけの 1 枚の HTML（配る書き出し）を書き出す")
    def export(
        workspace: _WorkspaceArg,
        out: Annotated[str, Field(description="書き出す HTML のパス（.html で終わる）")],
        session: _SessionArg = None,
    ) -> CallToolResult:
        try:
            out_path = resolve_workspace(out, parse_session(session), argument="out")
        except ArgumentError as error:
            return error_result(error)
        return read(workspace, session, lambda root: commands.run_export(root, out_path))

    @server.tool(
        name="preview_url", description="プレビューを配る URL を返す（無ければ配信を立てる）"
    )
    def preview_url(
        workspace: _WorkspaceArg,
        diff: Annotated[
            str | None, Field(description="差分を開くまとまりの ID（`commit` の `id`。例 V-3）")
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return read(
            workspace,
            session,
            lambda root: commands.run_preview_url(root, previews=previews, diff=diff),
        )

    @server.tool(
        name="readme",
        description="直下の README.md を、起動・接続のコマンドと配っているプレビューの URL で書き直す",
    )
    def readme(workspace: _WorkspaceArg, session: _SessionArg = None) -> CallToolResult:
        return read(workspace, session, lambda root: commands.run_readme(root, previews=previews))

    @server.tool(
        name="threads",
        description="スレッドを状態・タグ・AI の未読・取り込み待ちで絞り、本文を含めないキーだけを返す（読むだけ。seen は利用者の既読、keep は残す指定）",
    )
    def threads(
        workspace: _WorkspaceArg,
        status: Annotated[
            Literal["open", "closed", "all"] | None,
            Field(
                description="返す状態。省略は、awaiting が偽ならオープンだけ、真ならオープンとクローズの両方"
            ),
        ] = None,
        tag: Annotated[str | None, Field(description="このタグを持つスレッドだけ")] = None,
        *,
        ai_unread: Annotated[
            bool, Field(description="真なら AI の未読の書き込みを持つスレッドだけ")
        ] = False,
        awaiting: Annotated[
            bool,
            Field(description="真なら AI が取り込んでいない利用者の書き込みを持つスレッドだけ"),
        ] = False,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return read(
            workspace,
            session,
            lambda root: commands.run_threads(root, status, tag, ai_unread=ai_unread, awaiting=awaiting),
        )

    @server.tool(
        name="thread",
        description="指定したスレッドの書き込みと状態の記録を返し、返した書き込みを AI の既読にする（1 回で 100 件まで。取り込み済みにはしない）",
    )
    def thread(
        workspace: _WorkspaceArg,
        ids: Annotated[
            list[str], Field(description="スレッドの ID の並び（1〜100 件。例 TH-1）")
        ],
        *,
        unread_only: Annotated[
            bool, Field(description="真なら AI の未読の書き込みだけ、偽なら全ての書き込み")
        ] = True,
        session: _SessionArg = None,
    ) -> CallToolResult:
        try:
            root = locate(workspace, session)
        except (ArgumentError, ApiError) as error:
            return error_result(error)
        return call_tool(
            lambda: commands.run_thread(
                root, ids, unread_only=unread_only,
                lock=lambda: workspace_lock(root, write_lock),
                port=context.pi_port,
                find_claude_md=find_claude_md(root),
            ),
            write_lock=write_lock,
        )

    @server.tool(
        name="new_thread",
        description="AI から利用者へ返事を求めるスレッドを立てる（最初の書き込みは AI の本文）",
    )
    def new_thread(
        workspace: _WorkspaceArg,
        body: Annotated[str, Field(description="最初の書き込みの本文（1〜10000 文字）")],
        summary: Annotated[str, Field(description="スレッドの要約（1〜400 文字）")],
        tags: Annotated[list[str] | None, Field(description="付けるタグ")] = None,
        target: Annotated[
            str | None,
            Field(
                description="向ける項目の ID か、適用されている CLAUDE.md の向け先（`local-rule`・`workspace-rule`・`claude-md:{絶対パス}`）"
            ),
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace,
            session,
            lambda root: commands.run_new_thread(
                root, body, summary, tags, target, find_claude_md=find_claude_md(root)
            ),
            tool="new_thread",
        )

    @server.tool(
        name="reply",
        description="オープンのスレッドごとに AI の返信を足し、要約を書き直し、既読にした利用者の書き込みを取り込み済みにする（1 回で 100 件まで。返信できない件は件ごとの error で返す）",
    )
    def reply(
        workspace: _WorkspaceArg,
        items: Annotated[
            list[ReplyItem], Field(description="返信するスレッドと本文の並び（1〜100 件）")
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace, session, lambda root: commands.run_reply(root, items), tool="reply"
        )

    @server.tool(
        name="set_thread_status",
        description="AI がスレッドごとに、クローズにする・オープンに戻す・オープンのまま残すと決める（1 回で 100 件まで。拒まれた件は件ごとの error で返す）",
    )
    def set_thread_status(
        workspace: _WorkspaceArg,
        items: Annotated[
            list[StatusItem], Field(description="状態を変えるスレッドの並び（1〜100 件）")
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace,
            session,
            lambda root: commands.run_set_thread_status(root, items),
            tool="set_thread_status",
        )

    @server.tool(
        name="update_thread",
        description="スレッドごとに要約とタグを書き換え、既読にした利用者の書き込みを取り込み済みにする（1 回で 100 件まで。クローズのスレッドも書き換える）",
    )
    def update_thread(
        workspace: _WorkspaceArg,
        items: Annotated[
            list[UpdateItem], Field(description="書き換えるスレッドの並び（1〜100 件）")
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return write(
            workspace,
            session,
            lambda root: commands.run_update_thread(root, items),
            tool="update_thread",
        )

    @server.tool(
        name="workspaces",
        description="クローズしていないワークスペースの ID・題名・画面の URL を、何も書き換えずに返す",
    )
    def list_workspaces(
        *,
        include_closed: Annotated[
            bool, Field(description="真ならクローズしたワークスペースも含める")
        ] = False,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return call_tool(
            lambda: workspaces.list_workspaces(context, include_closed=include_closed), write_lock=write_lock
        )

    @server.tool(
        name="workspace",
        description="ワークスペースと MindStella のセッションの状態を、何も書き換えずに返す",
    )
    def workspace_status(
        workspace_id: _WorkspaceIdArg, session: _SessionArg = None
    ) -> CallToolResult:
        return call_tool(
            migrated(workspace_id, lambda: workspaces.workspace_status(workspace_id, context)),
            write_lock=write_lock,
        )

    @server.tool(
        name="create_workspace",
        description=(
            "許可するフォルダの下に、ワークスペースの記録を作るか残っている記録を開き、"
            "project-index の配信元に登録して、ワークスペースの ID と画面の URL を返す"
        ),
    )
    def create_workspace(
        folder: Annotated[
            str, Field(description="ワークスペースのフォルダの絶対パス。無ければ作る")
        ],
        flow: Annotated[
            dict[str, str] | None,
            Field(
                description="進め方の文書 {source: 配信元の ID, doc: 文書の ID}。記録が無いフォルダにだけ記録する"
            ),
        ] = None,
        mcp_config: Annotated[
            dict[str, object] | None,
            Field(description="Claude Code の --mcp-config に渡す JSON（{mcpServers: {...}}）"),
        ] = None,
        plugin_dirs: Annotated[
            list[str] | None,
            Field(description="Claude Code の --plugin-dir に渡すフォルダの絶対パス"),
        ] = None,
        system_prompt_files: Annotated[
            list[str] | None,
            Field(
                description=(
                    "MindStella のセッションの土台のシステムプロンプトの後ろへ、並びの順に重ねるファイルのパス"
                    "（/ で始まる絶対パスか ~/ で始まるパス）"
                )
            ),
        ] = None,
        claude_md_imports: Annotated[
            list[str] | None,
            Field(
                description=(
                    "直下の CLAUDE.local.md（ローカルルール）の先頭へ @ で取り込むファイルのパス（/ で始まる絶対パスか ~/ で始まるパス。空白と \\ は使用できない）。"
                    "まだ無い行だけを追加し、ほかの行は変えない"
                )
            ),
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        request: dict[str, object] = {
            "folder": folder,
            "flow": flow,
            "mcp_config": mcp_config,
            "plugin_dirs": plugin_dirs or [],
            "system_prompt_files": system_prompt_files or [],
            "claude_md_imports": claude_md_imports or [],
        }
        return call_tool(
            lambda: workspaces.create_workspace(request, context)[1], write_lock=write_lock
        )

    @server.tool(
        name="create_session",
        description=(
            "ワークスペースの MindStella のセッションを tmux のペインの中で起動し、準備ができてから、"
            "MindStella のセッションの ID・tmux のペイン・画面の URL を返す"
        ),
    )
    def create_session(
        workspace_id: _WorkspaceIdArg,
        claude_config_dir: Annotated[
            str | None,
            Field(description="claude-balancer が無い端末で使う Claude Code の設定のフォルダ"),
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return call_tool(
            migrated(
                workspace_id,
                lambda: sessions.create_session(workspace_id, claude_config_dir, context)[1],
            ),
            write_lock=write_lock,
        )

    @server.tool(
        name="sessions",
        description="ワークスペースの最後の MindStella のセッション 1 つの状態を返す。停止の完了はこれで確かめる",
    )
    def list_sessions(workspace_id: _WorkspaceIdArg, session: _SessionArg = None) -> CallToolResult:
        return call_tool(
            migrated(workspace_id, lambda: sessions.list_sessions(workspace_id, context)),
            write_lock=write_lock,
        )

    @server.tool(
        name="stop_session",
        description=(
            "停止の依頼をすぐに受け付けて返し、クローズ待ちにしてから、最後の書き込みが終わるのを待って"
            " MindStella のセッションを止める"
        ),
    )
    def stop_session(
        workspace_id: _WorkspaceIdArg,
        session_id: Annotated[
            str, Field(description="MindStella のセッションの ID（S- で始まる）")
        ],
        *,
        force: Annotated[bool, Field(description="真なら応答の終わりを待たずに止める")] = False,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return call_tool(
            migrated(
                workspace_id,
                lambda: sessions.stop_session(workspace_id, session_id, context, force=force)[1],
            ),
            write_lock=write_lock,
        )

    @server.tool(
        name="restart_session",
        description=(
            "起動し直しの依頼をすぐに受け付けて返し、MindStella のセッションを同じ ID のまま止めて、"
            "システムプロンプトを重ね直して起動し直す。前の会話は、resume が偽でなく、重ねたシステムプロンプトが前回と同じときだけ引き継ぐ"
        ),
    )
    def restart_session(
        workspace_id: _WorkspaceIdArg,
        session_id: Annotated[
            str, Field(description="MindStella のセッションの ID（S- で始まる）")
        ],
        *,
        force: Annotated[bool, Field(description="真なら応答の終わりを待たずに止める")] = False,
        resume: Annotated[
            bool | None,
            Field(description="偽なら前の会話を引き継がず新規の会話で起動する。省くと会話の記録があれば引き継ぐ"),
        ] = None,
        session: _SessionArg = None,
    ) -> CallToolResult:
        return call_tool(
            migrated(
                workspace_id,
                lambda: sessions.restart_session(
                    workspace_id, session_id, "api", context, force=force, resume=resume
                )[1],
            ),
            write_lock=write_lock,
        )

    @server.tool(
        name="reconnect_mcp",
        description=(
            "MindStella のセッションの Claude Code で、接続が切れた MCP サーバーへの接続をやり直し、結果を返す。"
            "会話とプロセスはそのまま残る。ほかの MCP サーバーのツールを使用できないときに使用する。"
            "自動の再接続の途中のサーバーは対象に含まれない"
        ),
    )
    def reconnect_mcp(
        workspace_id: _WorkspaceIdArg,
        session_id: Annotated[
            str, Field(description="MindStella のセッションの ID（S- で始まる）")
        ],
        session: _SessionArg = None,
    ) -> CallToolResult:
        return call_tool(
            migrated(
                workspace_id, lambda: mcp_reconnect.reconnect_mcp(workspace_id, session_id, context)
            ),
            write_lock=write_lock,
        )

    @server.tool(
        name="close_workspace",
        description="MindStella のセッションが無いワークスペースの配信元の行を outside_read: false にしてクローズにする",
    )
    def close_workspace(workspace_id: _WorkspaceIdArg, session: _SessionArg = None) -> CallToolResult:
        return call_tool(
            migrated(workspace_id, lambda: workspaces.close_workspace(workspace_id, context)),
            write_lock=write_lock,
        )

    @server.tool(
        name="reopen_workspace",
        description="クローズしたワークスペースの配信元の行を outside_read: true に戻し、クローズ待ちを解く。クローズしていなければクローズ待ちだけを解く",
    )
    def reopen_workspace(
        workspace_id: _WorkspaceIdArg, session: _SessionArg = None
    ) -> CallToolResult:
        return call_tool(
            migrated(workspace_id, lambda: workspaces.reopen_workspace(workspace_id, context)),
            write_lock=write_lock,
        )

    @server.tool(
        name="delete_workspace",
        description="クローズしたワークスペースの配信元の行と状態のフォルダの記録を削除する。記録のフォルダは残す",
    )
    def delete_workspace(
        workspace_id: _WorkspaceIdArg, session: _SessionArg = None
    ) -> CallToolResult:
        return call_tool(
            migrated(workspace_id, lambda: workspaces.delete_workspace(workspace_id, context)),
            write_lock=write_lock,
        )

    @server.tool(
        name="update_workspace",
        description=(
            "ワークスペースの設定のキー・進め方の文書・追加の MCP・プラグイン・追加のシステムプロンプトを書き換える。"
            "起動中の MindStella のセッションには反映せず、起動し直し（restart_session）か次の作成から有効になる"
        ),
    )
    def update_workspace(
        workspace_id: _WorkspaceIdArg,
        settings: Annotated[
            dict[str, object] | None,
            Field(description="置き換える設定のキー（update_settings と同じキー）"),
        ] = None,
        flow: Annotated[
            dict[str, str] | None,
            Field(description="進め方の文書 {source: 配信元の ID, doc: 文書の ID}"),
        ] = None,
        mcp_config: Annotated[
            dict[str, object] | None,
            Field(description="Claude Code の --mcp-config に渡す JSON（{mcpServers: {...}}）"),
        ] = None,
        plugin_dirs: Annotated[
            list[str] | None,
            Field(description="Claude Code の --plugin-dir に渡すフォルダの絶対パス"),
        ] = None,
        system_prompt_files: Annotated[
            list[str] | None,
            Field(
                description=(
                    "MindStella のセッションの土台のシステムプロンプトの後ろへ、並びの順に重ねるファイルのパス"
                    "（/ で始まる絶対パスか ~/ で始まるパス）。空にするときは []"
                )
            ),
        ] = None,
        *,
        remove_flow: Annotated[
            bool, Field(description="真のとき進め方の文書を外す（flow と同時には指定できない）")
        ] = False,
        session: _SessionArg = None,
    ) -> CallToolResult:
        # SDK は省いた引数に既定値を入れて引き渡すので、null でない引数だけを本文にする
        given = {
            "settings": settings,
            "flow": flow,
            "mcp_config": mcp_config,
            "plugin_dirs": plugin_dirs,
            "system_prompt_files": system_prompt_files,
        }
        request: dict[str, object] = {key: value for key, value in given.items() if value is not None}

        def run() -> dict[str, object]:
            if remove_flow:
                if flow is not None:
                    raise ApiError(400, "body", "flow と remove_flow は同時に指定できません")
                request["flow"] = None
            return workspaces.update_workspace(workspace_id, request, context)

        return call_tool(migrated(workspace_id, run), write_lock=write_lock)

    @server.tool(
        name="server_status",
        description="常駐サーバーの待ち受けのポート・バージョン・プロセスと、配信しているワークスペースごとのポートを返す",
    )
    def server_status(session: _SessionArg = None) -> CallToolResult:
        return call_tool(server_state, write_lock=write_lock)

    @server.tool(
        name="server_stop",
        description="常駐サーバーを止める。配っているワークスペースごとに終了時のフックを呼び、プロセスを終える",
    )
    def server_stop(ctx: Context, session: _SessionArg = None) -> CallToolResult:
        def request_stop() -> None:
            """このツールの呼び出しを受けた HTTP の要求の応答の後に、停止を依頼する。"""
            request = ctx.request_context.request
            # HTTP の要求を通らない呼び出しは、応答の後に止められない
            if request is None:
                msg = "server_stop は HTTP の要求からだけ呼べます"
                raise RuntimeError(msg)
            stop_after_response.request_stop(cast("Request", request).scope)

        return call_tool(
            lambda: run_server_stop(previews, request_stop=request_stop), write_lock=write_lock
        )

    # MindStella の API の経路を、MCP と同じ待ち受けに追加する
    for route in api.build_routes(context):
        methods = sorted((route.methods or set()) - {"HEAD"})
        server.custom_route(route.path, methods=methods)(route.endpoint)

    # 全てのワークスペースの画面と、画面が呼ぶ経路を、MCP と同じ待ち受けに追加する
    endpoint = PreviewEndpoint(previews)
    for path in (f"{PREVIEW_PREFIX}/{{workspace}}", f"{PREVIEW_PREFIX}/{{workspace}}/{{rest:path}}"):
        server.custom_route(path, methods=PREVIEW_METHODS)(endpoint.__call__)

    @server.custom_route(STATUS_PATH, methods=["GET"])
    async def admin_status(request: Request) -> JSONResponse:
        """常駐サーバーの状態を JSON で返却する（起動の確認が待ち受けているかを見分ける）。"""
        return JSONResponse(server_state())

    return server


def call_tool(
    handler: Callable[[], dict[str, object]],
    *,
    write_lock: threading.Lock,
    lock_root: Path | None = None,
    lock_create: bool = False,
    lock_require: Callable[[Path], None] = require_workspace,
    render: Callable[[dict[str, object]], str] | None = None,
    before_lock: Callable[[], None] | None = None,
) -> CallToolResult:
    """ツールの処理を呼び、結果を構造化の結果（render を引き渡したときは本文だけ）に、エラーをツールのエラーにする。"""
    try:
        # 時間のかかる確認: ほかの書き込みを止めないよう、鍵を取る前に済ませる
        if before_lock is not None:
            before_lock()
        if lock_root is not None:
            # 書き換えるツール: 読み込む前から書き込み終えるまで鍵を持つ
            with workspace_lock(lock_root, write_lock, create=lock_create, require=lock_require):
                payload = handler()
        else:
            payload = handler()
    except MindmapError as error:
        return error_result(error)
    except Exception as error:
        # 想定していない例外: トレースバックは記録に残し、利用者には文言だけ返却する
        logger.exception("ツールの予期しないエラー")
        message = UNEXPECTED_ERROR.format(type=type(error).__name__, message=error)
        return error_result(MindmapError(message))
    if render is not None:
        return text_result(render(payload))
    return ok_result(payload)


def text_result(text: str) -> CallToolResult:
    """文字を、構造化の結果を持たない本文だけの結果にする。"""
    return CallToolResult(content=[TextContent(type="text", text=text)])


def ok_result(payload: dict[str, object]) -> CallToolResult:
    """辞書を、構造化の結果と同じ JSON の本文を持つ結果にする。"""
    text = json.dumps(payload, ensure_ascii=False)
    return CallToolResult(content=[TextContent(type="text", text=text)], structured_content=payload)


def error_result(error: MindmapError) -> CallToolResult:
    """`MindmapError` を、`エラー: {内容}` で始まる本文のツールのエラーにする。"""
    lines = [f"エラー: {error}", *error.lines]
    # 前のバージョンの形式のスキーマ違反: 移し替えのスキルを案内する
    if isinstance(error, SchemaMismatchError) and error.legacy:
        lines.append(LEGACY_HINT)
    return CallToolResult(content=[TextContent(type="text", text="\n".join(lines))], is_error=True)


def require_mindstella_session(
    context: ResidentContext, root: Path, session: Session | None, tool: str

) -> None:
    """呼んだセッションが、そのワークスペースの MindStella のセッションかを確認し、違えば例外を送出する。"""
    recorded = state.read_session(context.state_root, workspace_id_of(root))
    # MindStella のセッションが無い・ID を持たない・呼んだセッションが無い・ID が違う
    if (
        recorded is None
        or recorded.claude_session_id is None
        or session is None
        or session.claude_session_id != recorded.claude_session_id
    ):
        raise NotMindStellaSessionError(tool)


def resolve_workspace(path: str, session: Session | None, *, argument: str = "workspace") -> Path:
    """ツールに引き渡されたパスを、セッションの作業フォルダを基準にした絶対パスにする。"""
    expanded = Path(path).expanduser()
    if expanded.is_absolute():
        return expanded
    # 相対パスでセッションが無い: 常駐サーバーの作業フォルダは使用しない
    if session is None:
        raise ArgumentError(
            argument,
            "相対パスはセッションの作業フォルダが無いと読めません。絶対パスで渡してください",
        )
    return session.cwd / expanded
