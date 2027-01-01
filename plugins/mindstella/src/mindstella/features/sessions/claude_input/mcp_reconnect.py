"""指定した MindStella のセッション 1 件のペインへ `/mcp reconnect all` を入力し、Claude Code が出す結果を返却する。"""

from __future__ import annotations

import logging
import re
import subprocess
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from mindstella.features.sessions.claude_input import claude_input
from mindstella.integrations.claude_code import claude_pane, claude_screen
from mindstella.integrations.claude_code.claude_pane import InputTarget
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import ProjectIndexError
from mindstella.shared import state, wait_limits
from mindstella.shared.errors import ApiError

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.features.sessions.types import SessionContext
    from mindstella.integrations.claude_code.claude_screen import PaneScreen

logger = logging.getLogger("mindstella.mcp_reconnect")

# ペインへ貼る Claude Code のコマンド
RECONNECT_COMMAND = "/mcp reconnect all"

# 管理画面を閉じるために Esc を送信する回数の上限（一覧と詳細の 2 階層に、1 回の余裕を加える）
MAX_ESCAPES = 3

# 結果と、前の通知が消えたかを参照する間隔（秒）
RESULT_POLL_SEC = 0.25

# Esc の後に管理画面を参照する間隔（秒）
PANEL_POLL_SEC = 0.05

# 再接続の結果
type ReconnectOutcome = Literal["reconnected", "not_needed", "failed", "unconfirmed"]

# 結果ごとの、次の対応の案内（reconnected は持たない）
HINTS: dict[ReconnectOutcome, str] = {
    "not_needed": (
        "自動の再接続の途中のサーバーは対象に含まれません。"
        "ツールをまだ使用できない場合は、時間をおいてもう一度実行してください"
    ),
    "failed": "再接続できないサーバーがあります。サーバーの起動を確認してから、もう一度実行してください",
    "unconfirmed": (
        "入力しましたが、結果を確認できませんでした。"
        "ツールを使用できるかを確認し、使用できない場合はもう一度実行してください"
    ),
}

# 再接続できた数と対象の数を持つ結果の行
_COUNTS = re.compile(r"Reconnected (\d+) of (\d+)")

# 再接続が必要なサーバーが無い結果の行の頭
_NOT_NEEDED = "No MCP servers need reconnecting"

# 会話の記録の、コマンドの出力
_COMMAND_OUTPUT = re.compile(r"<local-command-stdout>(.*?)</local-command-stdout>", re.DOTALL)

# 失敗のうち、tmux・端末の設定のファイルの失敗のステータス（記録する）
_BAD_GATEWAY = 502


@dataclass(frozen=True, slots=True, kw_only=True)
class ReconnectResult:
    """Claude Code が出した結果の行 1 つを読み込んだ値。"""

    result: ReconnectOutcome
    # 再接続できたサーバーの数と、対象のサーバーの数（行に無ければ None）
    reconnected: int | None = None
    total: int | None = None
    # 結果の行（unconfirmed では None）
    line: str | None = None


def reconnect_mcp(
    workspace_id: str,
    session_id: str,
    ctx: SessionContext,
    *,
    run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run,  # pyright: ignore[reportExplicitAny] subprocess.run を差し替える引数で、文字列で受ける確認とバイト列で受ける貼り付けの両方へ同じ run を引き渡す
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, object]:
    """対象の MindStella のセッションへ `/mcp reconnect all` を入力し、結果を返却する。"""
    timeout = wait_limits.sec("mcp_reconnect.result")
    try:
        target = _resolve_target(workspace_id, session_id, ctx)
        lock = ctx.input_targets.reconnect_lock(target.socket, target.pane)
        # 同じペインの再接続の途中: 待たせない
        if not lock.acquire(blocking=False):
            raise ApiError(409, "reconnecting", f"MCP の再接続の途中です: {session_id}")
        try:
            sizes = _enter_when_ready(target, ctx, run=run, clock=clock, sleep=sleep)
            found = _wait_result(target, sizes, timeout=timeout, ctx=ctx, clock=clock, sleep=sleep)
        finally:
            lock.release()
    except ApiError as error:
        # API とツールの起点は記録しないため、環境の失敗だけをここで残す
        if error.status == _BAD_GATEWAY:
            logger.warning(
                "mindstella.mcp_reconnect.failed",
                extra={
                    "workspace_id": workspace_id,
                    "session_id": session_id,
                    "stage": error.stage,
                    "reason": error.detail,
                },
            )
        raise
    logger.info(
        "mindstella.mcp_reconnect.finished",
        extra={
            "workspace_id": workspace_id,
            "session_id": session_id,
            "result": found.result,
            "reconnected": found.reconnected,
            "total": found.total,
        },
    )
    return {
        "session": session_id,
        "result": found.result,
        "reconnected": found.reconnected,
        "total": found.total,
        "line": found.line,
        "hint": HINTS.get(found.result),
    }


def _resolve_target(workspace_id: str, session_id: str, ctx: SessionContext) -> InputTarget:
    """状態のフォルダの記録から、対象のペインと Claude Code のプロセスを決める。"""
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
    current = state.read_session(ctx.state_root, workspace_id)
    if current is None or current.session != session_id:
        raise ApiError(404, "session", f"MindStella のセッションがありません: {session_id}")
    if current.status != "running":
        raise ApiError(
            409,
            "not_running",
            f"MindStella のセッションは起動中ではありません（{current.status}）",
            session_status=current.status,
        )
    if current.close_pending:
        raise ApiError(409, "close_pending", "MindStella のセッションはクローズ待ちです")
    # 停止中の project-index への再接続にも使用するため、サーバーへ問い合わせずに設定のファイルを読み込む
    try:
        rows = project_index.read_source_rows(ctx.settings_file)
    except ProjectIndexError as error:
        raise ApiError(502, "source", error.detail) from error
    row = project_index.find_source_row({"sources": rows}, workspace_id)
    if row is None:
        raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
    target = claude_input.mindstella_session_target(
        ctx.state_root, workspace_id, cwd=project_index.workspace_folder(row)
    )
    # ペインかプロセスの記録が無い
    if not isinstance(target, InputTarget):
        raise ApiError(409, "process_ended", "Claude Code のプロセスの記録がありません")
    return target


def _enter_when_ready(
    target: InputTarget,
    ctx: SessionContext,
    *,
    run: Callable[..., subprocess.CompletedProcess[Any]],  # pyright: ignore[reportExplicitAny] reconnect_mcp の run をそのまま受ける
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> dict[Path, int]:
    """前の結果の通知が無くなってから入力し、入力の前の会話の記録の大きさを返却する。"""
    pane_lock = ctx.input_targets.pane_lock(target.socket, target.pane)
    # 前の通知を最初に見つけた時刻から求めた、待つ期限
    deadline: float | None = None
    while True:
        # 画面の確認から Enter の送信までを、コメントの入力と混ぜない
        with pane_lock:
            screen = _prepare_screen(target, ctx, run=run, clock=clock, sleep=sleep)
            # 前の通知が無い: これから出る通知は今回の結果になる
            if parse_result_line(claude_screen.row_above_input(screen)) is None:
                sizes = claude_input.snapshot_sizes(claude_pane.transcript_dirs(target))
                _enter_command(target, ctx, run=run, clock=clock)
                return sizes
        if deadline is None:
            deadline = clock() + wait_limits.sec("mcp_reconnect.notice")
        if clock() >= deadline:
            raise ApiError(
                409,
                "screen",
                "前の再接続の結果の通知が消えないため、入力しませんでした"
                f"（時間切れ: {wait_limits.describe('mcp_reconnect.notice')}）",
            )
        sleep(RESULT_POLL_SEC)


def _prepare_screen(
    target: InputTarget,
    ctx: SessionContext,
    *,
    run: Callable[..., subprocess.CompletedProcess[Any]],  # pyright: ignore[reportExplicitAny] reconnect_mcp の run をそのまま受ける
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> PaneScreen:
    """入力できる画面にして返却する。入力できない場合は理由を ApiError で送出する。"""
    ended = claude_pane.is_session_alive(
        target, deadline=clock() + wait_limits.sec("claude_input.paste"), run=run, clock=clock
    )
    # 時間切れ: 終わったかどうかが分からない
    if ended == claude_pane.TIMEOUT_REASON:
        raise ApiError(502, "paste", f"Claude Code が動いているかを確認できませんでした: {ended}（{wait_limits.describe('claude_input.paste')}）")
    if ended is not None:
        raise ApiError(409, "process_ended", f"Claude Code が終了しています: {ended}")
    screen = _read_screen(target, ctx)
    # tmux のモードの途中: 貼った文字列だけが届き、Enter が届かないため解除する
    if screen.in_mode:
        _call_tmux(target, ctx, ["copy-mode", "-q", "-t", target.pane])
        screen = _read_screen(target, ctx)
    screen = _close_panel(target, screen, ctx, clock=clock, sleep=sleep)
    box = claude_screen.input_box(screen)
    if box is None:
        raise ApiError(409, "screen", "入力できない画面が出ているため、入力しませんでした")
    if claude_screen.typed_text(screen, box):
        raise ApiError(
            409, "input_not_empty", "入力欄に書きかけの文字があるため、入力しませんでした"
        )
    return screen


def _close_panel(
    target: InputTarget,
    screen: PaneScreen,
    ctx: SessionContext,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> PaneScreen:
    """`/mcp` の管理画面が出ている間だけ、Esc を 1 回ずつ送信して閉じる。"""
    for _ in range(MAX_ESCAPES):
        panel = claude_screen.mcp_panel(screen)
        if panel is None:
            return screen
        _call_tmux(target, ctx, ["send-keys", "-t", target.pane, "Escape"])
        deadline = clock() + wait_limits.sec("mcp_reconnect.panel")
        screen = _read_screen(target, ctx)
        # 描画の遅れの間に Esc を重ねると応答を止めるため、画面が変わるまで次を送信しない
        while claude_screen.mcp_panel(screen) == panel:
            if clock() >= deadline:
                raise ApiError(
                    409,
                    "screen",
                    "MCP の管理画面を閉じられないため、入力しませんでした"
                    f"（時間切れ: {wait_limits.describe('mcp_reconnect.panel')}）",
                )
            sleep(PANEL_POLL_SEC)
            screen = _read_screen(target, ctx)
    # 上限まで送信しても、別の階層の管理画面が出ている
    if claude_screen.mcp_panel(screen) is not None:
        raise ApiError(409, "screen", "MCP の管理画面を閉じられないため、入力しませんでした")
    return screen


def _enter_command(
    target: InputTarget,
    ctx: SessionContext,
    *,
    run: Callable[..., subprocess.CompletedProcess[Any]],  # pyright: ignore[reportExplicitAny] reconnect_mcp の run をそのまま受ける
    clock: Callable[[], float],
) -> None:
    """`/mcp reconnect all` を貼り、Enter で確定する。"""
    reason = claude_pane.paste_to_pane(
        target,
        RECONNECT_COMMAND,
        deadline=clock() + wait_limits.sec("claude_input.paste"),
        run=run,
        clock=clock,
    )
    if reason is not None:
        raise ApiError(
            502,
            "paste",
            f"{RECONNECT_COMMAND} を入力できませんでした（{reason}）。"
            "入力欄に文字列が残っている場合があります",
        )


def _wait_result(
    target: InputTarget,
    sizes: dict[Path, int],
    *,
    timeout: float,
    ctx: SessionContext,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> ReconnectResult:
    """入力の後に出る結果を、画面の通知と会話の記録から上限まで待つ。"""
    deadline = clock() + timeout
    while True:
        # 応答の途中の結果は通知だけに、途中でない場合は会話の記録だけに出る
        found = _find_notice(target, ctx) or _find_command_output(target, sizes)
        if found is not None:
            return found
        if clock() >= deadline:
            return ReconnectResult(result="unconfirmed")
        sleep(RESULT_POLL_SEC)


def _find_notice(target: InputTarget, ctx: SessionContext) -> ReconnectResult | None:
    """入力欄の上の通知から結果を読み込む。"""
    try:
        screen = _read_screen(target, ctx)
    except ApiError as error:
        # 入力は済んでいるため、会話の記録の参照を続ける
        logger.info("入力の後の画面を参照できません（%s）", error.detail)
        return None
    return parse_result_line(claude_screen.row_above_input(screen))


def _find_command_output(target: InputTarget, sizes: dict[Path, int]) -> ReconnectResult | None:
    """入力の後に会話の記録へ追記されたコマンドの出力から結果を読み込む。"""
    for record in claude_input.read_appended(claude_pane.transcript_dirs(target), sizes):
        for output in _COMMAND_OUTPUT.finditer(claude_input.message_text(record)):
            found = parse_result_line(output[1])
            if found is not None:
                return found
    return None


def _read_screen(target: InputTarget, ctx: SessionContext) -> PaneScreen:
    """ペインの状態と装飾つきの描画を、1 回の tmux の呼び出しで参照する（カーソルと描画の時点をそろえる）。"""
    output = _call_tmux(
        target,
        ctx,
        [
            *("display-message", "-p", "-t", target.pane, claude_screen.PANE_STATE_FORMAT),
            ";",
            *("capture-pane", "-p", "-e", "-t", target.pane),
        ],
    )
    try:
        return claude_screen.parse_screen(output)
    except ValueError as error:
        raise ApiError(502, "paste", f"ペインの画面を参照できませんでした: tmux: {error}") from error


def _call_tmux(target: InputTarget, ctx: SessionContext, args: list[str]) -> str:
    """対象のソケットの tmux を呼び、標準出力を返却する。失敗は 502 にする。"""
    try:
        code, output = ctx.tmux.run(["-S", target.socket, *args])
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ApiError(502, "paste", f"ペインの画面を操作できませんでした: tmux {args[0]}: {error}") from error
    if code != 0:
        raise ApiError(502, "paste", f"ペインの画面を操作できませんでした: tmux {args[0]}: 終了コード {code}")
    return output


def parse_result_line(text: str) -> ReconnectResult | None:
    """Claude Code が出した 1 行を、再接続の結果として読み込む。結果の行でなければ None。"""
    line = text.strip()
    counts = _COUNTS.match(line)
    # 1 件も再接続できない場合も `Reconnected 0 of 1` と出るため、2 つの数で判定する
    if counts is not None:
        reconnected, total = int(counts[1]), int(counts[2])
        return ReconnectResult(
            result="reconnected" if reconnected == total else "failed",
            reconnected=reconnected,
            total=total,
            line=line,
        )
    if line.startswith(_NOT_NEEDED):
        return ReconnectResult(result="not_needed", line=line)
    if "Failed to reconnect" in line or ("MCP server" in line and "not found" in line):
        return ReconnectResult(result="failed", line=line)
    return None
