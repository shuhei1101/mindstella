"""MindStella のセッションを tmux のペインで起動し、一覧・停止と、フックが送信する出来事の記録を行う。"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, cast
from weakref import WeakValueDictionary

import yaml

from mindstella.features.sessions import api_error_policy, resume, session_info, stop_guard
from mindstella.features.sessions.claude_input import (
    first_message_records,
    input_records,
    response_failure_records,
    response_records,
)
from mindstella.integrations import notify
from mindstella.integrations.claude_balancer import BALANCER_CLIENT, NO_ACCOUNT_EXIT
from mindstella.integrations.claude_code import claude_pane, claude_screen
from mindstella.integrations.claude_code.claude_pane import new_buffer_name
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import ProjectIndexError
from mindstella.shared import config_defaults, prompt_files, state, threads, wait_limits
from mindstella.shared.errors import ApiError, ArgumentError, SchemaMismatchError
from mindstella.shared.history import read_point
from mindstella.shared.history.history import load_changes, pending_view
from mindstella.shared.inject_session import process_started_at
from mindstella.shared.kinds import SETTINGS_FILE, records_root
from mindstella.shared.plugin_paths import PROMPTS_DIR
from mindstella.shared.preview_url import run_preview_url
from mindstella.shared.records import open_tasks
from mindstella.shared.records.doc_completion import log_completion_skipped
from mindstella.shared.state import IN_PROGRESS_STATUSES, LaunchOptions, SessionState
from mindstella.shared.store import (
    as_dict,
    as_list,
    as_str,
    is_dict,
    is_list,
    load_workspace,
    now_utc,
    workspace_lock,
)
from mindstella.shared.workspace_rule import link_workspace_rule

if TYPE_CHECKING:
    from collections.abc import Callable

    from mindstella.features.sessions.claude_input.input_records import InputRecord
    from mindstella.features.sessions.claude_input.response_records import ResponseRecord
    from mindstella.features.sessions.claude_input.response_state import ResponsePhase
    from mindstella.features.sessions.stop_guard import StopBlock
    from mindstella.features.sessions.types import SessionContext
    from mindstella.integrations.claude_code.claude_screen import PaneScreen
    from mindstella.shared.server_context import (
        ProcessStartReader,
        TmuxCommandRunner,
    )

logger = logging.getLogger("mindstella.sessions")

# ユーザー配下のプラグインの MCP と重なるため、追加の MCP に使用できない名前
RESERVED_MCP_NAMES = {"mindstella", "project-index"}

# 全てのワークスペースに入れる土台のシステムプロンプトのプロンプトファイル
BASE_SYSTEM_PROMPT_FILE = PROMPTS_DIR / "session-system-prompt.yaml"

# プラグインのフォルダが持つ定義のファイル
PLUGIN_MANIFEST = Path(".claude-plugin") / "plugin.json"

# session.json とペインの終わり方を読み込む間隔
READY_POLL_SEC = 0.5

# 停止を待つ間に session.json を読み込む間隔
STOP_POLL_SEC = 1.0

# 失敗のときに detail に入れるペインの最後の行数
PANE_TAIL_LINES = 20

# シェルがシグナルで終わったコマンドの終了コードに足す値（終了コード = 128 + シグナルの番号）
_SIGNAL_EXIT_BASE = 128

# /exit の入力
_EXIT_INPUT = "/exit"

# あるとみなす状態
_ALIVE_STATUSES = ("running", "stopping")

# 動作中の停止のスレッドを強制の停止へ切り替える合図（MindStella のセッションの ID → 合図）。
# 強い参照はスレッドだけが持つため、スレッドが終わると登録も消える。登録と参照はワークスペースごとの鍵の中で行う
_FORCE_REQUESTS: WeakValueDictionary[str, threading.Event] = WeakValueDictionary()

# 追加の MCP を書き込む一時ファイルの名前（状態のフォルダのワークスペースのフォルダの下）
_MCP_CONFIG_FILE = "mcp-config.json"

# .claude.json.lock フォルダの更新時刻がこの秒数より前なら取り残しとみなして削除する（claude-balancer と同じ値）
TRUST_LOCK_STALE_SEC = 10.0

# .claude.json.lock フォルダを作り直す間隔（claude-balancer と同じ値）
TRUST_LOCK_POLL_SEC = 0.05

# claude-balancer が無い端末で、起動の前に .claude.json のワークスペースの行で true にするキー
TRUST_KEYS = (
    "hasTrustDialogAccepted",
    "hasClaudeMdExternalIncludesApproved",
    "hasClaudeMdExternalIncludesWarningShown",
)

# tmux へ引き渡さない常駐サーバーの環境変数の名前の頭
_SERVER_ENV_PREFIX = "MINDSTELLA_"

# 出来事の記録の結果（記録した・状態に無い MindStella のセッション・子の Claude の出来事）
EventOutcome = Literal["recorded", "unknown_session", "child_claude"]

# 受ける出来事
_EVENT_NAMES = (
    "session_start",
    "session_end",
    "prompt_submit",
    "stop",
    "stop_failure",
    "interrupt",
)

# 応答の始まりか終わりの出来事
_RESPONSE_EVENTS = ("prompt_submit", "stop", "stop_failure", "interrupt")

# 見回る間隔を上書きする環境変数
CRASH_WATCH_INTERVAL_ENV = "MINDSTELLA_CRASH_WATCH_INTERVAL"

# 作成・再起動の応答の warnings に入れる値（launch.json が無い）
LAUNCH_RECORD_MISSING = "launch_record_missing"

# 画面の状態の警告: project-index へつながらず、クローズしたかを判定できなかった
SOURCE_UNREACHABLE = "source_unreachable"

# restart_reason に入る値
RESTART_REASONS = ("api", "rate_limit", "comment", "usage_threshold")

# 切り替え先のアカウントを借りられず前の指定で起動したときの last_error の段階
ACCOUNT_SWITCH_STAGE = "account_switch"

# 指定したアカウントを解除する契機（ホームの設定の account.release_on_limit が真のとき）
_LIMIT_REASONS = ("rate_limit", "usage_threshold")

# release_on_limit が偽で、指定したアカウントが利用上限に達したときの last_error の理由
_SPECIFIED_ACCOUNT_LIMITED = "指定したアカウントが利用上限に達した"

# 最後の書き込みを待たずに止める契機
_NO_WAIT_REASONS = ("rate_limit",)

# 起動に失敗したときに restart_failed を通知する契機（rate_limit・comment は止まったことを通知済み）
_FAILURE_NOTIFIED_REASONS = ("api",)

# stop_failure の error のうち、利用上限
_RATE_LIMIT_ERROR = "rate_limit"

# まとめていない変更をまとめるときの説明
_COMMIT_SUMMARIES = {
    "before_stop": "MindStella のセッションを止める前の、まとめていない変更",
    "crashed": "MindStella のセッションが落ちていたため、まとめていない変更を記録する",
    "forced": "MindStella のセッションを強制で止めたため、まとめていない変更を記録する",
    "response_end": "commit を呼ばずに終えた応答の書き換え",
}


@dataclass(frozen=True, slots=True, kw_only=True)
class EventResult:
    """フックが送信した出来事を記録した結果。"""

    outcome: EventOutcome
    # 応答の終了を止める場合に、AI に伝える文（止めなければ None）
    block_reason: str | None


@dataclass(frozen=True, slots=True, kw_only=True)
class ResponseCheck:
    """MindStella のセッションの、応答の途中の判定とペインの画面。"""

    # 応答の段階（終わりのフックが届かなかった場合は idle にした後の値）
    phase: ResponsePhase
    # ペインの画面。参照できなければ None
    screen: PaneScreen | None
    # ペインと Claude Code のプロセスがあるか（確認できない場合は、終わったと断定しない）
    alive: bool


class TmuxRunner:
    """利用者の既定のソケットの tmux を子プロセスで呼ぶ。"""

    def run(
        self, args: list[str], stdin: bytes | None = None, *, timeout: float | None = None
    ) -> tuple[int, str]:
        """引数の並びで tmux を呼び、終了コードと標準出力を返却する。

        常駐サーバーの `MINDSTELLA_*` は引き渡さない（このとき tmux のサーバーが立つと、ペインがその値を受け継ぐため）。
        MindStella のセッションに引き渡す値は `respawn-pane -e` で引き渡す。
        """
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(_SERVER_ENV_PREFIX)
        }
        completed = subprocess.run(
            ["tmux", *args],
            input=stdin,
            env=env,
            capture_output=True,
            timeout=wait_limits.sec("tmux.command") if timeout is None else timeout,
            check=False,
        )
        return completed.returncode, completed.stdout.decode("utf-8", errors="replace").strip()


class ProcessInspector:
    """PID の起動時刻を読み込む。"""

    def started_at(self, pid: int) -> str | None:
        """PID の起動時刻の文字列を返却する。プロセスが無ければ None。"""
        return process_started_at(pid)


def new_session_id() -> str:
    """`S-` に続く 12 桁の 16 進を返却する。"""
    return f"S-{secrets.token_hex(6)}"


def build_command(
    options: LaunchOptions | None,
    mcp_config_file: Path | None,
    balancer: str | None,
    claude_config_dir: str | None,
    *,
    resume_id: str | None = None,
    system_prompt_file: Path,
) -> list[str]:
    """ペインで動かすコマンドの引数の並びを作る。"""
    claude = ["claude"]
    if mcp_config_file is not None:
        claude += ["--mcp-config", str(mcp_config_file)]
    for folder in options.plugin_dirs if options is not None else []:
        claude += ["--plugin-dir", folder]
    claude += ["--append-system-prompt-file", str(system_prompt_file)]
    # 引き継ぐ会話がある: その会話から再開する
    if resume_id:
        claude += ["--resume", resume_id]
    # claude-balancer がある: アカウントを借りて起動する
    if balancer is not None:
        # アカウントの指定がある: そのアカウントを借りる
        account = ["--account", claude_config_dir] if claude_config_dir else []
        return [balancer, "exec", "--client", BALANCER_CLIENT, *account, "--", *claude]
    return claude


def build_env(
    session_id: str,
    workspace_id: str,
    port: int,
    flow: dict[str, str] | None,
    claude_config_dir: str | None,
    *,
    has_balancer: bool,
    balancer_url: str | None = None,
    venv_dir: str = sys.prefix,
) -> dict[str, str]:
    """MindStella のセッションに引き渡す環境変数を作る。"""
    env = {
        "MINDSTELLA_SESSION": session_id,
        "MINDSTELLA_WORKSPACE": workspace_id,
        "MINDSTELLA_PORT": str(port),
        # フックが子プロセスの起動に使用する、常駐サーバーを動かしている仮想環境のフォルダ
        "MINDSTELLA_VENV": venv_dir,
        # フックはホームの設定を参照できないため、待ちの上限を引き渡す
        "MINDSTELLA_HOOK_POST_TIMEOUT": f"{wait_limits.sec('hook.post'):g}",
        "MINDSTELLA_HOOK_RESUME_TIMEOUT": f"{wait_limits.sec('hook.resume'):g}",
        "MINDSTELLA_HOOK_PROMPT_TIMEOUT": f"{wait_limits.sec('hook.prompt'):g}",
        # Claude Code が SessionEnd のフックを打ち切る時刻を、終了を待つ上限の中に収める
        "CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": str(
            round(wait_limits.sec("session.exit") * 1000 / (1 + wait_limits.MARGIN))
        ),
    }
    if flow is not None:
        env["MINDSTELLA_FLOW"] = f"{flow['source']}#{flow['doc']}"
    # claude-balancer が無い: 依頼の設定のフォルダのアカウントで起動する
    if not has_balancer and claude_config_dir:
        env["CLAUDE_CONFIG_DIR"] = claude_config_dir
    # ホームの設定に claude-balancer の待ち受け先がある: ペインの claude-balancer にも同じ先を使用させる
    if balancer_url:
        env["CLAUDE_BALANCER_URL"] = balancer_url
    return env


def resume_id_for(current: SessionState | None, folder: Path, *, system_prompt_hash: str) -> str | None:
    """記録した会話の記録のファイルがあり、重ねたシステムプロンプトが前回と同じなら、その Claude Code の session_id を返却する。"""
    if current is None or not current.claude_session_id or not current.claude_config_dir:
        return None
    # 重ねたシステムプロンプトが変わった（記録が無いときを含む）: 前の会話は変わる前のシステムプロンプトで続くため引き継がない
    if current.system_prompt_hash != system_prompt_hash:
        return None
    transcript = claude_pane.main_transcript(
        Path(current.claude_config_dir), folder.resolve(), current.claude_session_id
    )
    return None if transcript is None else current.claude_session_id


def check_launch_options(options: LaunchOptions) -> str | None:
    """追加の MCP とプラグインを読み込めるかを確認し、読み込めなければ理由を返却する。"""
    try:
        validate_options(options.mcp_config, options.plugin_dirs, [])
    except ApiError as error:
        return f"{error.stage}: {error.detail}"
    return None


def is_alive(
    root: Path,
    workspace_id: str,
    tmux: TmuxCommandRunner,
    proc: ProcessStartReader,
    *,
    on_crashed: Callable[[], object] | None = None,
) -> bool:
    """ペインと Claude Code のプロセスがあるかを返却し、無ければ running の状態だけを crashed にして on_crashed を呼ぶ。

    stopping は書き換えない（止めるスレッドが結果を記録して通知する）。
    """
    current = state.read_session(root, workspace_id)
    if current is None or current.status not in _ALIVE_STATUSES:
        return False
    reason = _dead_reason(current, tmux, proc)
    if reason is None:
        return True
    session_id = current.session
    marked: list[bool] = []

    def mark(latest: SessionState | None) -> SessionState | None:
        """同じ MindStella のセッションがまだ running のときだけ crashed にする。"""
        if latest is None or latest.session != session_id or latest.status != "running":
            return latest
        marked.append(True)
        return latest.replace(status="crashed", responding=False)

    state.update_session(root, workspace_id, mark)
    # 停止の途中か、確認する間に別の状態に変わった: 書き換えていないので記録も通知もしない
    if not marked:
        return False
    logger.warning(
        "mindstella.session.crashed",
        extra={"workspace_id": workspace_id, "session_id": session_id, "reason": reason},
    )
    # running から落ちた: 異常終了を通知する
    if on_crashed is not None:
        on_crashed()
    return False


def notify_stopped(
    ctx: SessionContext, workspace_id: str, reason: notify.StopReason
) -> threading.Thread | None:
    """ワークスペースの名前と画面の URL を参照する関数を添えて、停止を通知する。"""
    return notify.notify_stopped(
        workspace_id, reason, lambda: describe_workspace(ctx, workspace_id)
    )


def update_folder_trust(account: str | None, folder: Path) -> None:
    """起動するアカウントの .claude.json の projects.{フォルダ} で、信頼と取り込みの承認の 3 つのキーを true にする。"""
    path = (Path(account) if account else Path.home()) / ".claude.json"
    # ファイルが無い（リンク先の無いシンボリックリンクを含む）: 作らずに初期設定を案内する
    if not path.exists():
        launch = f"CLAUDE_CONFIG_DIR={account} claude" if account else "claude"
        raise ApiError(
            502,
            "trust",
            f"{path} がありません。`{launch}` を起動して初期設定を済ませてから、もう一度起動してください",
        )
    lock = path.with_name(".claude.json.lock")
    _acquire_trust_lock(lock, path)
    try:
        _write_trust_keys(path.resolve(), str(folder.resolve()))
    finally:
        # 抜けるときにロックを解く（既に無ければ解けたものとして扱う）
        with contextlib.suppress(FileNotFoundError):
            lock.rmdir()


def _acquire_trust_lock(lock: Path, path: Path) -> None:
    """.claude.json.lock フォルダを作ってロックを取る。取り残しは削除し、取れなければ待ちの上限で 502。"""
    deadline = time.monotonic() + wait_limits.sec("claude_config.lock")
    while True:
        try:
            lock.mkdir()
            return
        except FileExistsError:
            pass
        try:
            stale = time.time() - lock.stat().st_mtime > TRUST_LOCK_STALE_SEC
        except FileNotFoundError:
            # 確認の間に消えた: すぐ取り直す
            continue
        # 取り残しのロック: 削除して取り直す
        if stale:
            with contextlib.suppress(FileNotFoundError):
                lock.rmdir()
            continue
        if time.monotonic() >= deadline:
            limit = wait_limits.describe("claude_config.lock")
            raise ApiError(502, "trust", f"{path} のロックを取れません（{lock} が残っています。時間切れ: {limit}）")
        time.sleep(TRUST_LOCK_POLL_SEC)


def _write_trust_keys(target: Path, key: str) -> None:
    """実体の .claude.json の projects.{key} の 3 つのキーを true にし、ほかのキーを残して差し替える。"""
    try:
        data = cast("object", json.loads(target.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError) as error:
        raise ApiError(502, "trust", f"{target} を参照できません（{error}）") from error
    projects = data.setdefault("projects", {}) if is_dict(data) else None
    if not is_dict(projects):
        raise ApiError(502, "trust", f"{target} の最上位か projects がオブジェクトではありません")
    row = projects.setdefault(key, {})
    if not is_dict(row):
        raise ApiError(502, "trust", f"{target} の projects.{key} がオブジェクトではありません")
    # 3 つとも既に true: 書き換えない
    if all(row.get(name) is True for name in TRUST_KEYS):
        return
    for name in TRUST_KEYS:
        row[name] = True
    # 同じフォルダの一時ファイルへ記載してから差し替え、途中で止まっても .claude.json を壊さない
    fd, temp_name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
        os.replace(temp_name, target)
    except OSError as error:
        Path(temp_name).unlink(missing_ok=True)
        raise ApiError(502, "trust", f"{target} に書き込めません（{error}）") from error


def validate_options(mcp_config: object, plugin_dirs: object, system_prompt_files: object) -> LaunchOptions:
    """追加の MCP の構造と予約の名前、プラグインのフォルダの定義、追加のシステムプロンプトのファイルを確認する。"""
    config = mcp_config if is_dict(mcp_config) else None
    # 追加の MCP がある: mcpServers のオブジェクトで、予約の名前を持たない
    if mcp_config is not None:
        servers = config.get("mcpServers") if config is not None else None
        if not is_dict(servers):
            raise ApiError(
                422,
                "mcp_config",
                "mcp_config は mcpServers のオブジェクトを持つ JSON にしてください",
            )
        reserved = sorted(RESERVED_MCP_NAMES & set(servers))
        if reserved:
            raise ApiError(
                422,
                "mcp_config",
                f"mcp_config に使えない MCP の名前があります: {', '.join(reserved)}",
            )
    if not is_list(plugin_dirs) or not all(isinstance(value, str) for value in plugin_dirs):
        raise ApiError(422, "plugin_dirs", "plugin_dirs は文字列の並びにしてください")
    dirs = [str(value) for value in plugin_dirs]
    # 各プラグインのフォルダ: 定義のファイルを JSON のオブジェクトとして読み込める
    for value in dirs:
        manifest = Path(value) / PLUGIN_MANIFEST
        try:
            loaded = cast("object", json.loads(manifest.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            raise ApiError(422, "plugin_dirs", f"{manifest} を読めません: {error}") from error
        if not is_dict(loaded):
            raise ApiError(422, "plugin_dirs", f"{manifest} が JSON のオブジェクトではありません")
    prompt_files = [_expand_account(str(value)) for value in as_list(system_prompt_files)]
    # 各追加のシステムプロンプト: UTF-8 として参照できる
    for value in prompt_files:
        try:
            Path(value).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ApiError(422, "system_prompt_files", f"{value} を参照できません: {error}") from error
    return LaunchOptions(mcp_config=config, plugin_dirs=dirs, system_prompt_files=prompt_files)


def compose_system_prompt(options: LaunchOptions | None, *, base_file: Path = BASE_SYSTEM_PROMPT_FILE) -> str:
    """土台のシステムプロンプトの後ろへ、追加のシステムプロンプトのファイルを並びの順に空行で区切って重ねる。"""
    texts = [prompt_files.render_context({}, prompt_file=base_file)]
    for value in options.system_prompt_files if options is not None else []:
        try:
            texts.append(Path(value).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as error:
            raise ApiError(422, "system_prompt", f"{value} を参照できません: {error}") from error
    return "\n\n".join(texts)


def prepare_system_prompt(root: Path, workspace_id: str, options: LaunchOptions | None) -> tuple[Path, str]:
    """重ねたシステムプロンプトを保存し、保存したファイルのパスと本文の SHA-256 の 16 進を返却する。"""
    text = compose_system_prompt(options)
    try:
        path = state.write_system_prompt(root, workspace_id, text)
    except OSError as error:
        target = state.workspace_dir(root, workspace_id) / state.SYSTEM_PROMPT_FILE
        raise ApiError(502, "system_prompt", f"{target} に保存できません: {error}") from error
    return path, hashlib.sha256(text.encode("utf-8")).hexdigest()


def create_session(
    workspace_id: str, claude_config_dir: str | None, ctx: SessionContext
) -> tuple[int, dict[str, object]]:
    """MindStella のセッションを tmux のペインで起動し、SessionStart の登録を待って返却する。"""
    _require_known(ctx, workspace_id)
    with ctx.locks.for_workspace(workspace_id):
        row = _find_workspace_row(ctx, workspace_id)
        if row is None:
            raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
        if project_index.is_closed(row):
            raise ApiError(
                409, "closed", "ワークスペースはクローズ済みです。作成し直してから起動してください"
            )
        current = state.read_session(ctx.state_root, workspace_id)
        # 停止・再起動の途中: 処理が終わるまで、ペインの有無によらず断る
        if current is not None and current.status in IN_PROGRESS_STATUSES:
            raise ApiError(
                409,
                current.status,
                f"MindStella のセッションは {current.status} の途中です",
                session=current.session,
                pane=f"{workspace_id}:0.0",
            )
        # 生きている MindStella のセッションがある: そのペインを返却する
        if current is not None and is_alive(
            ctx.state_root,
            workspace_id,
            ctx.tmux,
            ctx.proc,
            on_crashed=lambda: notify_stopped(ctx, workspace_id, "crashed"),
        ):
            raise ApiError(
                409,
                "exists",
                "MindStella のセッションが既にあります",
                session=current.session,
                pane=f"{workspace_id}:0.0",
            )
        folder = project_index.workspace_folder(row)
        session_id = new_session_id()
        pane = f"{workspace_id}:0.0"
        balancer = shutil.which("claude-balancer")
        options = state.read_launch(ctx.state_root, workspace_id)
        warnings = [] if options is not None else [LAUNCH_RECORD_MISSING]
        # 依頼にアカウントがある: ~ を展開した絶対パスを account.json に記録する。無ければ記録した指定を使用する
        if claude_config_dir:
            specified: str | None = _expand_account(claude_config_dir)
            state.set_specified_account(ctx.state_root, workspace_id, specified)
        else:
            specified = state.read_specified_account(ctx.state_root, workspace_id)
        system_prompt_file, system_prompt_hash = prepare_system_prompt(ctx.state_root, workspace_id, options)
        # claude-balancer が無い: 起動するアカウントの .claude.json に信頼と取り込みの承認をペインの前に記録する
        if balancer is None:
            update_folder_trust(specified, folder)
        command = build_command(
            options,
            _write_mcp_config(ctx.state_root, workspace_id, options),
            balancer,
            specified,
            resume_id=resume_id_for(current, folder, system_prompt_hash=system_prompt_hash),
            system_prompt_file=system_prompt_file,
        )
        env = build_env(
            session_id, workspace_id, ctx.port, _read_flow(folder), specified, has_balancer=balancer is not None,
            balancer_url=ctx.home.balancer_url,
        )
        # 鍵の中で読み込んだ書き換える前の記録（起動に失敗した場合に戻す）
        previous: list[SessionState | None] = []

        def begin(latest: SessionState | None) -> SessionState:
            """書き換える前の記録を保持し、新規の MindStella のセッションにする。"""
            previous.append(latest)
            return SessionState(
                session=session_id,
                status="running",
                pane=pane,
                started_at=now_utc(),
                specified_account=specified,
            )

        state.update_session(ctx.state_root, workspace_id, begin)
        try:
            # 生きていないのに同じ名前の tmux のセッションが残っている: 閉じてから作る
            if _run_tmux(ctx.tmux, ["has-session", "-t", f"={workspace_id}"])[0] == 0:
                _run_tmux(ctx.tmux, ["kill-session", "-t", f"={workspace_id}"])
            # Claude Code が起動時に CLAUDE.md を読み込むため、ペインを作る前に原本へのリンクにする
            link_workspace_rule(folder, workspace_id=workspace_id, repository=ctx.home.repository_path)
            _launch(ctx.tmux, workspace_id, folder, env, command, _exit_file(ctx, workspace_id))
            _wait_ready(ctx, workspace_id)
            registered = state.update_session(
                ctx.state_root,
                workspace_id,
                lambda latest: None if latest is None else latest.replace(system_prompt_hash=system_prompt_hash),
            )
            account = registered.claude_config_dir if registered else None
            # フックが登録したペイン（`TMUX_PANE`）へ貼る。無ければセッションの今のペイン
            _paste_first_input(
                ctx, workspace_id, session_id, (registered.pane if registered else None) or _window(workspace_id)
            )
        except Exception as error:
            # 起動できなかった: ペインを閉じて session.json を書き換える前の記録に戻す（記録が無かった場合は削除する）
            _close_after_failure(ctx.tmux, workspace_id)
            state.update_session(ctx.state_root, workspace_id, lambda _current: previous[0])
            # 予期しない例外は、呼び出し元が記録する
            if isinstance(error, ApiError):
                logger.error(  # noqa: TRY400
                    "mindstella.session.start_failed",
                    extra={"workspace_id": workspace_id, "stage": error.stage, "detail": error.detail},
                )
            raise
    url = run_preview_url(folder, ctx.previews)["url"]
    logger.info(
        "mindstella.session.started",
        extra={
            "workspace_id": workspace_id,
            "session_id": session_id,
            "balancer": balancer is not None,
        },
    )
    return 201, {
        "session": session_id,
        "pane": pane,
        "url": url,
        "account": account,
        "warnings": warnings,
    }


def list_sessions(workspace_id: str, ctx: SessionContext) -> dict[str, object]:
    """ワークスペースの最後の MindStella のセッション 1 つの状態を返却する。落ちていれば crashed として返却し、状態は書き換えない。"""
    _require_known(ctx, workspace_id)
    current = state.read_session(ctx.state_root, workspace_id)
    specified = state.read_specified_account(ctx.state_root, workspace_id)
    if current is None:
        return {"sessions": [], "close_pending": False, "specified_account": specified}
    status = current.status
    pane = current.pane if current.status in _ALIVE_STATUSES else None
    # 起動中と記録されているのにペインかプロセスが無い: 落ちたとして返却する（記録と通知は見回りが行う）
    if current.status == "running" and _dead_reason(current, ctx.tmux, ctx.proc) is not None:
        status = "crashed"
        pane = None
    entry = {
        "id": current.session,
        "status": status,
        "responding": current.responding,
        "pending_write": current.pending_write,
        "pane": pane,
        "last_error": current.last_error,
        "account": current.claude_config_dir,
    }
    return {
        "sessions": [entry],
        "close_pending": current.close_pending,
        "specified_account": specified,
    }


def screen_session_status(workspace_id: str, ctx: SessionContext, folder: Path) -> dict[str, object]:
    """画面の状態のバーと、セッションの情報に出す状態を組み立てる。何も書き込まず、停止の通知も呼ばない。"""
    # 配信だけを起動した（MindStella の API で作っていない）ワークスペース: MindStella のセッションを作っていないのと同じ
    if workspace_id not in state.read_ids(ctx.state_root):
        return {
            "status": "none",
            "last_error": None,
            "waiting": 0,
            "warnings": [],
            "account": None,
            "specified_account": None,
            "closed": False,
            "background_tasks": [],
            "session_crons": [],
            "unidentified": False,
            **session_info.info_values(
                None,
                None,
                status="none",
                workspace_id=workspace_id,
                folder=folder,
                responses=ctx.input_targets.responses,
            ),
        }
    listed = list_sessions(workspace_id, ctx)
    sessions = as_list(listed["sessions"])
    entry = as_dict(sessions[0]) if sessions else None
    warnings: list[str] = []
    try:
        row = project_index.find_workspace_row(ctx.pi_port, workspace_id)
    except ProjectIndexError:
        # project-index へつながらない: クローズしたかを判定できない
        row = None
        warnings.append(SOURCE_UNREACHABLE)
    waiting = 0
    # 配信元の行がある: 取り込み待ちの利用者の書き込みを数える（読み込めなければ 0）
    if row is not None:
        try:
            waiting = threads.status_counts(project_index.workspace_folder(row))[1]
        except SchemaMismatchError:
            waiting = 0
    # MindStella のセッションがあり、追加の MCP とプラグインの記録が無い
    if entry is not None and state.read_launch(ctx.state_root, workspace_id) is None:
        warnings.insert(0, LAUNCH_RECORD_MISSING)
    status = "none" if entry is None else as_str(entry["status"])
    current = state.read_session(ctx.state_root, workspace_id)
    record = (
        None
        if current is None
        else response_records.read_response_record(ctx.state_root, workspace_id, current)
    )
    return {
        "status": status,
        "last_error": None if entry is None else entry["last_error"],
        "waiting": waiting,
        "warnings": warnings,
        "account": None if entry is None else entry["account"],
        "specified_account": listed["specified_account"],
        "closed": row is not None and project_index.is_closed(row),
        **_waiting_values(ctx, workspace_id, current, record, is_running=status == "running"),
        **session_info.info_values(
            current,
            record,
            status=status,
            workspace_id=workspace_id,
            folder=folder,
            responses=ctx.input_targets.responses,
        ),
    }


def _waiting_values(
    ctx: SessionContext,
    workspace_id: str,
    current: SessionState | None,
    record: ResponseRecord | None,
    *,
    is_running: bool,
) -> dict[str, object]:
    """待っている作業と、止まった理由を特定できないかを返却する。応答の途中と、起動中でない間は空と偽。"""
    if not is_running or current is None or current.responding:
        return {"background_tasks": [], "session_crons": [], "unidentified": False}
    watched = input_records.read_input_record(ctx.state_root, workspace_id, current)
    return {
        "background_tasks": [
            {"id": task.id, "name": task.name, "started_at": task.started_at}
            for task in (() if record is None else record.background_tasks)
        ],
        "session_crons": [
            {"id": cron.id, "prompt": cron.prompt, "schedule": cron.schedule, "next_at": cron.next_at}
            for cron in (() if record is None else record.session_crons)
        ],
        "unidentified": watched is not None and "unidentified" in watched.notified,
    }


def stop_session(
    workspace_id: str,
    session_id: str,
    ctx: SessionContext,
    *,
    force: bool,
    spawn: Callable[[Callable[[], None]], None] | None = None,
) -> tuple[int, dict[str, object]]:
    """停止をすぐに受け付けてクローズ待ちにし、別のスレッドで最後の書き込みを待ってから止める。"""
    _require_known(ctx, workspace_id)
    with ctx.locks.for_workspace(workspace_id):
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None or current.session != session_id:
            raise ApiError(404, "session", f"MindStella のセッションがありません: {session_id}")
        # 再起動の途中: 強制でも断る
        if current.status == "restarting":
            raise ApiError(409, "restarting", "MindStella のセッションは restarting の途中です")
        # 停止の途中: 動作中のスレッドに任せ、強制なら強制の停止へ切り替えさせる
        if current.status == "stopping":
            running = _FORCE_REQUESTS.get(session_id)
            if force and running is not None:
                running.set()
            return 202, {"session": session_id, "status": "stopping"}
        # 既に止まっている: 停止済みを返却する
        if current.status == "stopped":
            return 200, {"session": session_id, "status": "stopped"}
        # 落ちている: 止める工程を飛ばし、まとめていない変更を記録して停止済みにする
        if not is_alive(
            ctx.state_root,
            workspace_id,
            ctx.tmux,
            ctx.proc,
            on_crashed=lambda: notify_stopped(ctx, workspace_id, "crashed"),
        ):
            _commit_pending(ctx, workspace_id, "crashed")
            _mark_stopped(ctx, workspace_id, session_id)
            logger.info(
                "mindstella.session.stopped",
                extra={
                    "workspace_id": workspace_id,
                    "session_id": session_id,
                    "forced": force,
                    "crashed": True,
                },
            )
            return 200, {"session": session_id, "status": "stopped"}
        forced = threading.Event()
        if force:
            forced.set()
        _FORCE_REQUESTS[session_id] = forced
        state.update_session(
            ctx.state_root,
            workspace_id,
            lambda latest: (
                None if latest is None else latest.replace(status="stopping", close_pending=True)
            ),
        )
    (spawn or _start_thread)(lambda: _stop_in_background(ctx, workspace_id, session_id, forced))
    return 202, {"session": session_id, "status": "stopping"}


def record_event(session_id: str, event: dict[str, object], ctx: SessionContext) -> EventResult:
    """フックが送信した出来事を session.json に記録し、結果を返却する。子の Claude の出来事では何も変えない。"""
    kind = event.get("event")
    if kind not in _EVENT_NAMES:
        raise ApiError(400, "event", f"event は {', '.join(_EVENT_NAMES)} のどれかにしてください")
    workspace_id = _find_workspace_of(ctx.state_root, session_id)
    while True:
        current = None if workspace_id is None else state.read_session(ctx.state_root, workspace_id)
        if workspace_id is None or current is None or current.session != session_id:
            logger.warning(
                "mindstella.session.event_unknown", extra={"session_id": session_id, "event": kind}
            )
            return EventResult(outcome="unknown_session", block_reason=None)
        # 子の Claude の出来事: 応答の始まりを待つ記録を含めて、何も変えずに終える
        if _is_child_claude(ctx, workspace_id, current, event):
            logger.info(
                "mindstella.session.child_claude_ignored event=%s registered_pid=%s pid=%s",
                kind,
                current.pid,
                event.get("pid"),
                extra={
                    "workspace_id": workspace_id,
                    "session_id": session_id,
                    "event": kind,
                    "registered_pid": current.pid,
                    "pid": event.get("pid"),
                    "pane": event.get("pane"),
                },
            )
            return EventResult(outcome="child_claude", block_reason=None)
        applied = _apply_event(ctx, workspace_id, current, kind, event)
        if applied is not None:
            return applied
        # 判定の後に登録が変わった: 今の登録で判定からやり直す


def _is_child_claude(
    ctx: SessionContext, workspace_id: str, current: SessionState, event: dict[str, object]
) -> bool:
    """出来事を送信した Claude Code が、登録済みの Claude Code と別のプロセスかを返却する。判定できなければ偽。"""
    # 登録を待つ間（起動・再起動の途中）: 起動したペインから届いた出来事のみを起動元とみなす
    if not current.claude_session_id and current.pid is None:
        try:
            code, pane = ctx.tmux.run(["display-message", "-p", "-t", _window(workspace_id), "#{pane_id}"])
        except (subprocess.TimeoutExpired, OSError) as error:
            # 確認できない: 起動元の登録を失わないよう、起動元とみなす
            logger.warning(
                "mindstella.session.pane_check_failed",
                extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
            )
            return False
        # 無いペインでも終了コード 0 で空の出力を返却することがある
        return code != 0 or not pane or pane != event.get("pane")
    registered = (current.pid, current.pid_started_at)
    sender = (event.get("pid"), event.get("pid_started_at"))
    # どちらかの PID か起動時刻が無い（比べられない）か、同じプロセス: 起動元とみなす
    if current.pid is None or None in registered or None in sender or registered == sender:
        return False
    # 登録済みのプロセスが動作中: 送信元は子の Claude。終わっていれば、落ちた後に再開した起動元とみなす
    return ctx.proc.started_at(current.pid) == current.pid_started_at


def _apply_event(
    ctx: SessionContext,
    workspace_id: str,
    judged: SessionState,
    kind: str,
    event: dict[str, object],
) -> EventResult | None:
    """起動元の出来事を記録し、続く通知・再起動・公開を始める。判定に使用した登録が変わっていれば、何も変えずに None を返却する。"""
    session_id = judged.session
    responses = ctx.input_targets.responses
    # 見回りが、書き換えた後の記録を古い時刻で判定しないよう、書き換える前に時刻を記録する
    if kind in _RESPONSE_EVENTS:
        responses.event_received(session_id)
    # 会話の記録とスレッドを参照するため、session.json の鍵を取る前に判定する
    block = _find_stop_block(ctx, workspace_id, judged, event) if kind == "stop" else None
    # 鍵の中で読み込んだ書き換える前の status（登録が変わっていれば空のまま）
    previous: list[str] = []
    # 鍵の中でも止められることを確認した、終了を止める内容
    blocked: list[StopBlock] = []
    # 応答の始まりが、待っている作業によるものか
    by_waiting: list[bool] = []

    def change(current: SessionState | None) -> SessionState | None:
        """登録が判定した時点と同じときだけ、出来事ごとに書き換える。"""
        if current is None or _registration_of(current) != _registration_of(judged):
            return current
        previous.append(current.status)
        # 終了を止める: 応答が続くため、応答の終わりとして記録しない（判定の間に止め始めていれば、終わりとして記録する）
        if block is not None and current.status == "running" and not current.close_pending:
            blocked.append(block)
            return current.replace(responding=True)
        record = response_records.read_response_record(ctx.state_root, workspace_id, current)
        by_waiting.append(
            kind == "prompt_submit" and response_records.is_started_by_waiting(record, event)
        )
        now = datetime.now(UTC)
        next_response = response_records.next_record(record, session_id, kind, event, now=now)
        resuming = _record_failure(
            ctx, workspace_id, current, kind, event, (record, next_response), by_waiting=by_waiting[-1]
        )
        updated_record = response_records.with_current_work(
            next_response, kind, event, responding=current.responding, now=now, resuming=resuming
        )
        # 応答が終わったことを session.json で知った側が参照するため、先に書き込む
        if updated_record != record:
            response_records.write_response_record(ctx.state_root, workspace_id, updated_record)
        return _changed_by_event(current, kind, event)

    # 起動した: 登録を見た見回りが止めないよう、登録を書き込む前から、続けて貼る起動メッセージの応答を待つ
    launched = kind == "session_start" and event.get("source") in response_records.LAUNCH_SOURCES
    if launched:
        responses.input_confirmed(session_id, "other")
    updated = state.update_session(ctx.state_root, workspace_id, change)
    # 判定の後に登録が変わった: 始めた待ちを取り消す
    if updated is None or not previous:
        if launched:
            responses.input_cancelled(session_id)
        return None
    if blocked:
        logger.info(
            "mindstella.session.stop_blocked",
            extra={
                "workspace_id": workspace_id,
                "session_id": session_id,
                "comments": blocked[0].comments,
                "choices": blocked[0].choices,
            },
        )
        return EventResult(outcome="recorded", block_reason=blocked[0].reason)
    _record_response(
        ctx, workspace_id, updated, kind, event, launched=launched, by_waiting=by_waiting == [True]
    )
    # 停止の依頼なしに running から止まった: Claude Code の終了を通知する
    # （stopping からは止めるスレッドが通知する）
    if (
        kind == "session_end"
        and event.get("reason") not in response_records.CONTINUING_END_REASONS
        and previous == ["running"]
    ):
        notify_stopped(ctx, workspace_id, "session_ended")
    # 起動中に利用上限・圧縮が来た: 応答を返却した後に再起動する
    reason = _restart_reason_of(kind, event)
    if reason is not None and previous == ["running"]:
        _start_thread(lambda: request_restart(workspace_id, reason, ctx))
    # 応答の終わり: commit を呼ばずに終えた応答の書き換えをまとめて公開する
    if kind in ("stop", "stop_failure"):
        # 失敗で終わった応答と、バックグラウンドタスクの動作中は、作業の途中のため、資料の自動の完成を判定しない
        judges = kind == "stop" and not event.get("background_tasks")
        _start_thread(lambda: _commit_pending(ctx, workspace_id, "response_end", complete_docs=judges))
    return EventResult(outcome="recorded", block_reason=None)


def _record_failure(
    ctx: SessionContext,
    workspace_id: str,
    current: SessionState,
    kind: str,
    event: dict[str, object],
    responses: tuple[ResponseRecord | None, ResponseRecord | None],
    *,
    by_waiting: bool,
) -> bool:
    """途切れた応答の再開の状況を書き込み、再開を待っているか、再開の文による応答の始まりかを返却する。

    `session.json` の鍵の中で呼ぶ。`responses` は、出来事の前と後の応答の記録。
    """
    root = ctx.state_root
    message = api_error_policy.resume_message()
    record = response_failure_records.read_response_failure_record(root, workspace_id, current)
    updated = response_failure_records.next_for_event(
        record, current, kind, event, resume_message=message, by_waiting=by_waiting
    )
    # 応答が終わったことを session.json で知った側が参照するため、先に書き込む
    if updated != record:
        response_failure_records.write_response_failure_record(root, workspace_id, updated)
    if kind == "prompt_submit":
        head = event.get("prompt_head")
        return isinstance(head, str) and head.startswith(message)
    before, after = responses
    # 会話の切り替え: 切り替える前の状況で、再開を待っていたかを判定する
    response = before if kind == "session_start" else after
    return response_failure_records.will_resume(
        record if kind == "session_start" else updated,
        None if response is None else response.last_end,
        max_attempts=api_error_policy.resume_limits(os.environ).max_attempts,
    )


def _find_stop_block(
    ctx: SessionContext, workspace_id: str, current: SessionState, event: dict[str, object]
) -> StopBlock | None:
    """届いた通知のコメントを取り込まずに応答を終えようとしていれば、終了を止める内容を返却する。"""
    if not stop_guard.may_block(current, event):
        return None
    try:
        # 通知を入力していない: 配信元の行と会話の記録を参照しない
        if input_records.read_input_record(ctx.state_root, workspace_id, current) is None:
            return None
        row = _find_workspace_row(ctx, workspace_id)
        if row is None:
            return None
        folder = project_index.workspace_folder(row)
        ctx.input_targets.resolve_prompt_id(folder)
        record = input_records.read_input_record(ctx.state_root, workspace_id, current)
        return stop_guard.find_block_reason(folder, record)
    except Exception:
        # 判定できない: 応答の終了の記録を優先し、止めずに終える
        logger.warning(
            "mindstella.session.stop_check_failed",
            extra={"workspace_id": workspace_id, "session_id": current.session},
            exc_info=True,
        )
        return None


def _registration_of(current: SessionState) -> tuple[object, ...]:
    """子の Claude の判定に使用する登録の値を返却する。"""
    return (current.session, current.claude_session_id, current.pid, current.pid_started_at)


def _changed_by_event(current: SessionState, kind: str, event: dict[str, object]) -> SessionState:
    """出来事ごとに書き換えた状態を返却する。"""
    # 停止・再起動の途中の終了: 状態を変えない（停止・再起動のスレッドが書き換える）
    if kind == "session_end" and current.status in IN_PROGRESS_STATUSES:
        return current.replace(responding=False)
    # 起動・clear・compact・fork: Claude Code の session_id とプロセスを新しい値に更新する
    if kind == "session_start":
        return current.replace(
            claude_session_id=str(event.get("claude_session_id") or "")
            or current.claude_session_id,
            pid=event.get("pid", current.pid),
            pid_started_at=event.get("pid_started_at", current.pid_started_at),
            pane=event.get("pane") or current.pane,
            socket=event.get("socket") or current.socket,
            claude_config_dir=event.get("claude_config_dir") or current.claude_config_dir,
            balancer_account=event.get("balancer_account"),
        )
    # 終了: clear・resume のほかは停止済み
    if kind == "session_end":
        if event.get("reason") in response_records.CONTINUING_END_REASONS:
            return current
        return current.replace(status="stopped", responding=False)
    # 応答の始まりと終わり
    return current.replace(responding=kind == "prompt_submit")


def _record_response(
    ctx: SessionContext,
    workspace_id: str,
    current: SessionState,
    kind: str,
    event: dict[str, object],
    *,
    launched: bool,
    by_waiting: bool,
) -> None:
    """応答の始まりと割り込みを、応答の途中の判定と入力の状況に記録する（`session.json` を書き換えた後に呼ぶ）。"""
    # 応答の始まり（会話の切り替え・終了も、入力した応答を待つのをやめる。起動は、起動メッセージの応答を待ち続ける）
    # 待っている作業による始まりでは、確定した入力の応答を待ち続ける
    started = None
    if kind in ("prompt_submit", "session_start", "session_end") and not launched and not by_waiting:
        started = ctx.input_targets.responses.response_started(current.session)
    _record_first_message(ctx, workspace_id, current, kind, event)
    if kind == "prompt_submit":
        _change_input_record(
            ctx,
            workspace_id,
            current,
            lambda record: replace(
                record,
                # 通知を確定した後の始まり: 通知が届いた
                last_input=replace(
                    record.last_input, delivered=record.last_input.delivered or started == "notice"
                ),
                # 応答が始まった: 止まった理由を特定できない表示を消す
                notified=record.notified - {"unidentified"},
            ),
        )
    # 利用者の割り込み: 止めた応答の ID を残す（通知の応答を止めたかの判定に使用する）
    prompt_id = event.get("prompt_id")
    if kind == "interrupt" and event.get("source") == "user" and isinstance(prompt_id, str):
        _change_input_record(
            ctx,
            workspace_id,
            current,
            lambda record: replace(record, interrupted_prompt_id=prompt_id),
        )


def _record_first_message(
    ctx: SessionContext,
    workspace_id: str,
    current: SessionState,
    kind: str,
    event: dict[str, object],
) -> None:
    """起動メッセージの到達と割り込みを記録する。新規の送信があれば、状況を変える前に入力の状況を初期化する。"""
    root = ctx.state_root
    record = first_message_records.read_first_message_record(root, workspace_id, current)
    # 起動メッセージの応答の出来事でない
    if record is None or first_message_records.next_for_event(record, kind, event) == record:
        return
    try:
        row = _find_workspace_row(ctx, workspace_id)
        # 記録の参照には時間がかかるため、session.json の鍵を取る前に求める
        sends = () if row is None else input_records.pending_sends(project_index.workspace_folder(row))
    except Exception:
        # 送信を参照できない: 起動メッセージの状況の記録を優先する
        logger.warning(
            "mindstella.session.sends_read_failed",
            extra={"workspace_id": workspace_id, "session_id": current.session},
            exc_info=True,
        )
    else:
        # 割り込みの前の送信を、割り込みの後の新規の送信と区別するため、先に記録する
        input_records.update_input_record(
            root,
            workspace_id,
            current,
            lambda latest: (
                input_records.reset_for_sends(latest, current, sends)
                if input_records.has_new_send(latest, sends)
                else latest
            ),
        )
    first_message_records.update_first_message_record(
        root,
        workspace_id,
        current,
        lambda latest: (
            None if latest is None else first_message_records.next_for_event(latest, kind, event)
        ),
    )


def _change_input_record(
    ctx: SessionContext,
    workspace_id: str,
    current: SessionState,
    change: Callable[[InputRecord], InputRecord],
) -> None:
    """入力の状況があれば書き換える。無ければ作らない。"""
    input_records.update_input_record(
        ctx.state_root,
        workspace_id,
        current,
        lambda record: None if record is None else change(record),
    )


def _restart_reason_of(kind: str, event: dict[str, object]) -> str | None:
    """出来事から再起動の契機を返却する。再起動しないなら None。"""
    if kind == "stop_failure" and event.get("error") == _RATE_LIMIT_ERROR:
        return "rate_limit"
    return None


def restart_session(
    workspace_id: str,
    session_id: str | None,
    reason: str,
    ctx: SessionContext,
    *,
    force: bool,
    account: str | None = None,
    resume: bool | None = None,
) -> tuple[int, dict[str, object]]:
    """再起動を受け付け、止めて起動する工程を別のスレッドで始める。"""
    if reason not in RESTART_REASONS:
        raise ApiError(
            400, "reason", f"reason は {', '.join(RESTART_REASONS)} のどれかにしてください"
        )
    _require_known(ctx, workspace_id)
    with ctx.locks.for_workspace(workspace_id):
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None or (session_id is not None and current.session != session_id):
            raise ApiError(
                404, "session", f"MindStella のセッションがありません: {session_id or workspace_id}"
            )
        row = _find_workspace_row(ctx, workspace_id)
        if row is None:
            raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
        if project_index.is_closed(row):
            raise ApiError(409, "closed", "ワークスペースはクローズ済みです")
        if current.status in IN_PROGRESS_STATUSES:
            raise ApiError(
                409, current.status, f"MindStella のセッションは {current.status} の途中です"
            )
        if reason == "comment" and current.close_pending:
            raise ApiError(409, "close_pending", "MindStella のセッションはクローズ待ちです")
        switch: tuple[str | None, str] | None = None
        # 切り替え先のアカウントがある: フォルダがあれば、切り替えの前の指定を控えてから書き換える
        if account is not None:
            switched = _expand_account(account)
            if not os.path.isdir(switched):
                raise ApiError(
                    422, "account", f"アカウントの設定のフォルダがありません: {switched}"
                )
            switch = (state.read_specified_account(ctx.state_root, workspace_id), switched)
            state.set_specified_account(ctx.state_root, workspace_id, switched)
        folder = project_index.workspace_folder(row)
        options = state.read_launch(ctx.state_root, workspace_id)
        warnings = [] if options is not None else [LAUNCH_RECORD_MISSING]
        target = current.session
        state.update_session(
            ctx.state_root,
            workspace_id,
            lambda latest: (
                None
                if latest is None
                else latest.replace(
                    status="restarting",
                    restart_reason=reason,
                    close_pending=False if reason == "api" else latest.close_pending,
                )
            ),
        )
    logger.info(
        "mindstella.session.restart_requested",
        extra={"workspace_id": workspace_id, "session_id": target, "reason": reason},
    )
    _start_thread(
        lambda: _restart_in_background(
            ctx, workspace_id, target, folder, current, reason, force=force, switch=switch, resume=resume
        )
    )
    return 202, {"session": target, "status": "restarting", "warnings": warnings}


def request_restart(workspace_id: str, reason: str, ctx: SessionContext) -> bool:
    """内部の契機で再起動する。再起動を始めたか、既に再起動の途中なら True。"""
    current = state.read_session(ctx.state_root, workspace_id)
    if current is None:
        return False
    if current.status == "restarting":
        return True
    if reason == "comment" and current.close_pending:
        return False
    try:
        restart_session(workspace_id, None, reason, ctx, force=False)
    except ApiError as error:
        logger.warning(
            "mindstella.session.restart_refused",
            extra={"workspace_id": workspace_id, "reason": reason, "stage": error.stage},
        )
        return error.stage == "restarting"
    return True


def wait_until_running(workspace_id: str, ctx: SessionContext) -> bool:
    """session.json が restarting でなくなるまで待ち、running なら True を返却する。"""
    limit = (
        wait_limits.sec("session.response")
        + wait_limits.sec("claude_balancer.release")
        + wait_limits.sec("session.ready")
    )
    started = time.monotonic()
    while True:
        current = state.read_session(ctx.state_root, workspace_id)
        if current is None:
            return False
        if current.status != "restarting":
            return current.status == "running"
        if time.monotonic() - started >= limit:
            return False
        time.sleep(READY_POLL_SEC)


def watch_crashes_once(ctx: SessionContext) -> int:
    """running の MindStella のセッションが落ちていれば crashed にして通知し、その数を返却する。"""
    count = 0
    for workspace_id in state.read_ids(ctx.state_root):
        try:
            current = state.read_session(ctx.state_root, workspace_id)
            if current is None or current.status != "running":
                continue
            if not is_alive(
                ctx.state_root,
                workspace_id,
                ctx.tmux,
                ctx.proc,
                on_crashed=lambda workspace_id=workspace_id: notify_stopped(
                    ctx, workspace_id, "crashed"
                ),
            ):
                count += 1
        except Exception:
            logger.exception(
                "mindstella.session.watch_failed", extra={"workspace_id": workspace_id}
            )
    return count


def reconcile_interrupted(ctx: SessionContext) -> int:
    """前の常駐サーバーの終了で残った停止・再起動の途中の記録を running か crashed にし、crashed にした数を返却する。

    停止・再起動のスレッドが無い、待ち受けの前にだけ呼ぶ。
    """
    count = 0
    for workspace_id in state.read_ids(ctx.state_root):
        try:
            current = state.read_session(ctx.state_root, workspace_id)
            if current is None or current.status not in IN_PROGRESS_STATUSES:
                continue
            ended = _is_pane_ended(ctx, workspace_id, current)
            _record_reconciled(ctx, workspace_id, current, ended=ended)
            # 落ちていた: 途中だった処理の失敗を通知する
            if ended:
                count += 1
                notify_stopped(
                    ctx, workspace_id, "stop_failed" if current.status == "stopping" else "restart_failed"
                )
        except Exception:
            logger.exception(
                "mindstella.session.watch_failed", extra={"workspace_id": workspace_id}
            )
    return count


def _is_pane_ended(ctx: SessionContext, workspace_id: str, current: SessionState) -> bool:
    """残った途中の記録のペインかプロセスが終わったかを返却し、終わっていなければ remain-on-exit を解除する。"""
    try:
        if _dead_reason(current, ctx.tmux, ctx.proc) is not None:
            return True
        # 起動の登録の前に終わったペインは、remain-on-exit で残っている
        target = _window(workspace_id)
        _code, dead = _run_tmux(ctx.tmux, ["display-message", "-p", "-t", target, "#{pane_dead}"])
        if dead.strip() == "1":
            return True
        # 以降に終わったことを見回りが検知できるよう、終わったペインを閉じさせる
        _run_tmux(ctx.tmux, ["set-option", "-w", "-t", target, "remain-on-exit", "off"])
    except (_TmuxTimeoutError, OSError) as error:
        # 確認できない: 終わったと断定しない（落ちていれば、落ちたことの見回りが crashed にする）
        logger.warning(
            "mindstella.session.pane_check_failed",
            extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
        )
    return False


def _record_reconciled(ctx: SessionContext, workspace_id: str, current: SessionState, *, ended: bool) -> None:
    """残った途中の記録を、終わっていれば crashed、終わっていなければ running に書き換える。"""
    status = "crashed" if ended else "running"
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda latest: (
            None
            if latest is None
            else latest.replace(
                status=status, restart_reason=None, responding=latest.responding and not ended
            )
        ),
    )
    logger.info(
        "mindstella.session.interrupted_reconciled",
        extra={
            "workspace_id": workspace_id,
            "session_id": current.session,
            "previous": current.status,
            "status": status,
        },
    )


def start_crash_watch(ctx: SessionContext, stop: threading.Event) -> threading.Thread:
    """間隔ごとに watch_crashes_once を呼ぶ daemon のスレッドを始める。"""
    interval = float(
        os.environ.get(CRASH_WATCH_INTERVAL_ENV)
        or config_defaults.defaults().watch_intervals[CRASH_WATCH_INTERVAL_ENV]
    )

    def loop() -> None:
        """stop が立つまで見回る。"""
        while not stop.wait(interval):
            watch_crashes_once(ctx)

    thread = threading.Thread(target=loop, name="mindstella-crash-watch", daemon=True)
    thread.start()
    return thread


def _restart_in_background(
    ctx: SessionContext,
    workspace_id: str,
    session_id: str,
    folder: Path,
    before: SessionState,
    reason: str,
    *,
    force: bool,
    switch: tuple[str | None, str] | None = None,
    resume: bool | None = None,
) -> None:
    """生きていれば止め、記録した指定と会話で再起動する。失敗は crashed と last_error にする。

    `switch` は切り替えの前と後のアカウントの指定、`resume` は前の会話を引き継ぐか（`None` は記録から判定する）。
    """
    stage = "wait"
    try:
        alive = before.status == "running" and _dead_reason(before, ctx.tmux, ctx.proc) is None
        if alive:
            # 応答の途中なら終了を待つ（上限を過ぎたら再起動しない）
            waits = not force and reason not in _NO_WAIT_REASONS
            if waits and not _wait_last_write(ctx, workspace_id, session_id):
                return
            # 利用枠の切り替えは急がないため、待っている作業を中断せず、次の利用枠の見回りに任せる
            if reason == "usage_threshold" and _cancel_while_waiting(ctx, workspace_id, session_id):
                return
            stage = "exit"
            _exit_claude(ctx, workspace_id)
            _wait_exec_exit(ctx, workspace_id)
        elif _run_tmux(ctx.tmux, ["has-session", "-t", f"={workspace_id}"])[0] == 0:
            _run_tmux(ctx.tmux, ["kill-session", "-t", f"={workspace_id}"])
        if reason == "rate_limit":
            notify_stopped(ctx, workspace_id, "rate_limited")
        elif reason == "usage_threshold":
            notify_stopped(ctx, workspace_id, "usage_threshold")
        stage = "account"
        if reason in _LIMIT_REASONS:
            _release_specified_account(ctx, workspace_id, session_id, reason)
        # 記録したアカウントの指定で起動するため、session.json へ写す
        _set_specified_account(
            ctx,
            workspace_id,
            session_id,
            state.read_specified_account(ctx.state_root, workspace_id),
        )
        stage = "launch_options"
        options = state.read_launch(ctx.state_root, workspace_id)
        if options is not None:
            problem = check_launch_options(options)
            if problem is not None:
                raise ApiError(422, "launch_options", problem)
        stage = "system_prompt"
        system_prompt = prepare_system_prompt(ctx.state_root, workspace_id, options)
        _relaunch(
            ctx,
            workspace_id,
            session_id,
            folder,
            options,
            reason,
            system_prompt,
            switch=switch,
            resume=resume,
        )
        logger.info(
            "mindstella.session.restarted",
            extra={"workspace_id": workspace_id, "session_id": session_id, "reason": reason},
        )
    except ApiError as error:
        _fail_restart(ctx, workspace_id, session_id, reason, f"{error.stage}: {error.detail}")
    except Exception as error:
        logger.exception(
            "mindstella.session.restart_failed",
            extra={"workspace_id": workspace_id, "session_id": session_id, "stage": stage},
        )
        _fail_restart(ctx, workspace_id, session_id, reason, f"{stage}: {error}")


def _cancel_while_waiting(ctx: SessionContext, workspace_id: str, session_id: str) -> bool:
    """バックグラウンド待ちなら、再起動の途中の記録を running に戻して、取りやめたかを返却する。"""
    current = state.read_session(ctx.state_root, workspace_id)
    if current is None or not response_records.is_waiting(
        response_records.read_response_record(ctx.state_root, workspace_id, current)
    ):
        return False
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda latest: (
            latest
            if latest is None or latest.session != session_id
            else latest.replace(status="running", restart_reason=None)
        ),
    )
    logger.info(
        "mindstella.session.restart_skipped",
        extra={"workspace_id": workspace_id, "session_id": session_id},
    )
    return True


def _wait_exec_exit(ctx: SessionContext, workspace_id: str) -> None:
    """claude-balancer exec が終わって tmux のセッションが閉じるのを待ち、上限を過ぎたら閉じる。"""
    deadline = time.monotonic() + wait_limits.sec("claude_balancer.release")
    while _run_tmux(ctx.tmux, ["has-session", "-t", f"={workspace_id}"])[0] == 0:
        if time.monotonic() >= deadline:
            logger.warning(
                "exec が終わらないため、tmux のセッションを閉じます: %s（時間切れ: %s）",
                workspace_id,
                wait_limits.describe("claude_balancer.release"),
            )
            _run_tmux(ctx.tmux, ["kill-session", "-t", f"={workspace_id}"])
            return
        time.sleep(STOP_POLL_SEC)


def _relaunch(
    ctx: SessionContext,
    workspace_id: str,
    session_id: str,
    folder: Path,
    options: LaunchOptions | None,
    reason: str,
    system_prompt: tuple[Path, str],
    *,
    switch: tuple[str | None, str] | None = None,
    resume: bool | None = None,
) -> None:
    """同じ MindStella のセッションの ID で起動し、準備ができたら running に戻して重ねたシステムプロンプトのハッシュを記録する。

    `system_prompt` は `prepare_system_prompt` が保存したファイルのパスとハッシュ。
    """
    current = state.read_session(ctx.state_root, workspace_id)
    last_error: str | None = None
    try:
        _launch_again(ctx, workspace_id, session_id, folder, options, current, system_prompt, resume=resume)
    except ApiError as error:
        specified = current.specified_account if current else None
        if error.stage != "account" or not specified:
            raise
        # 切り替えたアカウントを貸せなかった: 設定によらず前の指定に戻して 1 回だけ再起動する
        if switch is not None:
            previous, switched = switch
            logger.warning(
                "mindstella.session.account_switch_failed",
                extra={"workspace_id": workspace_id, "session_id": session_id, "reason": reason},
            )
            _set_specified_account(ctx, workspace_id, session_id, previous)
            last_error = (
                f"{ACCOUNT_SWITCH_STAGE}: {switched}を借りられなかったため、"
                f"前の指定で起動した: {error.detail}"
            )
        # 指定したアカウントを貸せなかった: 解除してよければ、指定を解除して 1 回だけ再起動する
        elif ctx.home.release_on_limit:
            logger.warning(
                "mindstella.session.specified_account_released",
                extra={"workspace_id": workspace_id, "session_id": session_id, "reason": reason},
            )
            _set_specified_account(ctx, workspace_id, session_id, None)
        else:
            raise
        current = state.read_session(ctx.state_root, workspace_id)
        _launch_again(ctx, workspace_id, session_id, folder, options, current, system_prompt, resume=resume)
    registered = state.read_session(ctx.state_root, workspace_id)
    _paste_first_input(
        ctx, workspace_id, session_id, (registered.pane if registered else None) or _window(workspace_id)
    )
    # 結果の記録は、ほかの操作を全て終えた後の最後の書き換えにする
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda latest: (
            latest
            if latest is None or latest.session != session_id
            else latest.replace(
                status="running",
                restart_reason=None,
                last_error=last_error,
                pending_write=False,
                system_prompt_hash=system_prompt[1],
            )
        ),
    )


def _launch_again(
    ctx: SessionContext,
    workspace_id: str,
    session_id: str,
    folder: Path,
    options: LaunchOptions | None,
    current: SessionState | None,
    system_prompt: tuple[Path, str],
    *,
    resume: bool | None = None,
) -> None:
    """記録した指定・会話・指定したアカウントで起動し、SessionStart の登録を待つ。失敗したら登録を戻す。

    `resume` が偽なら会話を引き継がず、それ以外は記録と重ねたシステムプロンプトのハッシュから引き継ぐ会話を決める。
    """
    system_prompt_file, system_prompt_hash = system_prompt
    resume_id = (
        None if resume is False else resume_id_for(current, folder, system_prompt_hash=system_prompt_hash)
    )
    balancer = shutil.which("claude-balancer")
    command = build_command(
        options,
        _write_mcp_config(ctx.state_root, workspace_id, options),
        balancer,
        current.specified_account if current else None,
        resume_id=resume_id,
        system_prompt_file=system_prompt_file,
    )
    # claude-balancer が無いときに Claude Code へ入れる設定のフォルダ（入れないので既定のアカウント）
    launch_account = None
    env = build_env(
        session_id, workspace_id, ctx.port, _read_flow(folder), launch_account, has_balancer=balancer is not None,
        balancer_url=ctx.home.balancer_url,
    )
    # claude-balancer が無い: 起動するアカウントの .claude.json に信頼と取り込みの承認をペインの前に記録する
    if balancer is None:
        update_folder_trust(launch_account, folder)
    # 準備の判定に使用するため、登録を空けて起動する（失敗したら戻す）
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda latest: (
            None
            if latest is None
            else latest.replace(
                claude_session_id=None, pid=None, pid_started_at=None, pane=f"{workspace_id}:0.0"
            )
        ),
    )
    # Claude Code が起動時に CLAUDE.md を読み込むため、ペインを作る前に原本へのリンクにする
    with ctx.locks.for_workspace(workspace_id):
        link_workspace_rule(folder, workspace_id=workspace_id, repository=ctx.home.repository_path)
    try:
        _launch(ctx.tmux, workspace_id, folder, env, command, _exit_file(ctx, workspace_id))
        _wait_ready(ctx, workspace_id)
    except ApiError:
        _close_after_failure(ctx.tmux, workspace_id)
        claude_session_id = current.claude_session_id if current else None
        state.update_session(
            ctx.state_root,
            workspace_id,
            lambda latest: (
                None if latest is None else latest.replace(claude_session_id=claude_session_id)
            ),
        )
        raise


def _release_specified_account(ctx: SessionContext, workspace_id: str, session_id: str, reason: str) -> None:
    """利用上限・しきい値の契機で、指定したアカウントを解除するか、再起動せずに止める。"""
    current = state.read_session(ctx.state_root, workspace_id)
    # アカウントを指定していない: 自動で選ぶので何もしない
    if current is None or not current.specified_account:
        return
    # 解除してよい: 指定を解除して自動で選んだアカウントで再起動する
    if ctx.home.release_on_limit:
        _set_specified_account(ctx, workspace_id, session_id, None)
        logger.info(
            "mindstella.session.specified_account_released",
            extra={"workspace_id": workspace_id, "session_id": session_id, "reason": reason},
        )
        return
    # 解除しない設定で利用上限に達した: 指定したアカウントでは続けられないため止めたままにする
    if reason == "rate_limit":
        raise ApiError(503, "account", _SPECIFIED_ACCOUNT_LIMITED)


def _set_specified_account(
    ctx: SessionContext, workspace_id: str, session_id: str, specified: str | None
) -> None:
    """account.json と session.json の specified_account を同じ鍵の中で書き換える。"""
    state.set_specified_account(ctx.state_root, workspace_id, specified)


def _expand_account(account: str) -> str:
    """`~` を展開した絶対パスを返却する。"""
    return os.path.abspath(os.path.expanduser(account))


def _fail_restart(
    ctx: SessionContext, workspace_id: str, session_id: str, reason: str, last_error: str
) -> None:
    """再起動の失敗を crashed と last_error に記録し、契機により通知する。"""
    _close_after_failure(ctx.tmux, workspace_id)
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda latest: (
            None
            if latest is None
            else latest.replace(
                status="crashed", responding=False, restart_reason=None, last_error=last_error
            )
            if latest.session == session_id
            else latest
        ),
    )
    logger.error(
        "mindstella.session.restart_failed",
        extra={"workspace_id": workspace_id, "session_id": session_id, "detail": last_error},
    )
    if reason in _FAILURE_NOTIFIED_REASONS:
        notify_stopped(ctx, workspace_id, "restart_failed")


# 再開の状況の本文の `source` に受ける値
_RESUME_SOURCES = ("startup", "resume", "clear", "compact")


def resume_status(session_id: str, body: dict[str, object], ctx: SessionContext) -> dict[str, object]:
    """`session` のワークスペースの再開の状況を、ワークスペースごとの鍵の中でまとめる（何も書き込まない）。"""
    source = body.get("source")
    if source not in _RESUME_SOURCES:
        raise ApiError(
            400, "source", f"source は {', '.join(_RESUME_SOURCES)} のどれかにしてください"
        )
    workspace_id, folder = _session_workspace(ctx, session_id)
    with ctx.locks.for_workspace(workspace_id):
        return resume.summarize_resume(folder, source, state_root=ctx.state_root)


def advance_read_point(session_id: str, body: dict[str, object], ctx: SessionContext) -> dict[str, object]:
    """`session` のワークスペースの前回参照した時点を、ワークスペースごとの鍵の中で進める。"""
    until_seq = body.get("until_seq")
    # 整数でない（真偽値も受けない）
    if isinstance(until_seq, bool) or not isinstance(until_seq, int):
        raise ApiError(400, "until_seq", "until_seq は整数にしてください")
    workspace_id, folder = _session_workspace(ctx, session_id)
    with ctx.locks.for_workspace(workspace_id):
        try:
            read_seq = read_point.advance_read_seq(folder, until_seq, state_root=ctx.state_root)
        except ArgumentError as error:
            raise ApiError(400, "until_seq", str(error)) from error
    return {"read_seq": read_seq}


def _session_workspace(ctx: SessionContext, session_id: str) -> tuple[str, Path]:
    """MindStella のセッションを持つワークスペースの ID とフォルダを返却する。無ければ 404。"""
    workspace_id = _find_workspace_of(ctx.state_root, session_id)
    row = (
        _find_workspace_row(ctx, workspace_id)
        if workspace_id is not None
        else None
    )
    if workspace_id is None or row is None:
        raise ApiError(404, "session", f"MindStella のセッションがありません: {session_id}")
    return workspace_id, project_index.workspace_folder(row)


def describe_workspace(ctx: SessionContext, workspace_id: str) -> tuple[str, str | None] | None:
    """通知に記載するワークスペースの名前（設定の summary、空ならフォルダの名前）と画面の URL を返却する。"""
    row = _find_workspace_row(ctx, workspace_id)
    # 配信元の行が無い: 通知しない
    if row is None:
        return None
    folder = project_index.workspace_folder(row)
    return (workspace_title(folder), ctx.previews.url_of(folder))


def workspace_title(folder: Path) -> str:
    """記録の設定の summary を返却する。空・参照できないときはフォルダの名前を返却する。"""
    try:
        loaded = cast("object", yaml.safe_load((records_root(folder) / SETTINGS_FILE).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError):
        # 設定が無い・参照できない・YAML として壊れている: フォルダの名前にする
        return folder.name
    summary = loaded.get("summary") if is_dict(loaded) else None
    name = str(summary).strip() if summary else ""
    return name or folder.name


def _find_workspace_row(ctx: SessionContext, workspace_id: str) -> dict[str, object] | None:
    """配信元の行のうち、ワークスペースの ID の行を返却する。project-index へつながらなければ 502。"""
    try:
        return project_index.find_workspace_row(ctx.pi_port, workspace_id)
    except ProjectIndexError as error:
        raise ApiError(502, "source", error.detail) from error


def _require_known(ctx: SessionContext, workspace_id: str) -> None:
    """ID の一覧に無いワークスペースは 404。"""
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")


def _dead_reason(current: SessionState, tmux: TmuxCommandRunner, proc: ProcessStartReader) -> str | None:
    """落ちた理由（ペインが無い・PID が無い・起動時刻が違う）を返却する。生きていれば None。"""
    if not current.pane:
        return "pane_missing"
    code, out = _run_tmux(tmux, ["display-message", "-p", "-t", current.pane, "#{pane_pid}"])
    # 同じ tmux のサーバーにほかのセッションがあると、無いペインでも終了コード 0 で空の出力を返却する
    if code != 0 or not out.strip().isdigit():
        return "pane_missing"
    # SessionStart の前でプロセスを知らない: ペインだけで判定する
    if current.pid is None:
        return None
    started = proc.started_at(current.pid)
    if started is None:
        return "process_missing"
    if current.pid_started_at is not None and started != current.pid_started_at:
        return "process_replaced"
    return None


def _read_flow(folder: Path) -> dict[str, str] | None:
    """ワークスペースの設定の進め方の文書を返却する。"""
    loaded = cast("object", yaml.safe_load((records_root(folder) / SETTINGS_FILE).read_text(encoding="utf-8")))
    flow = loaded.get("flow") if is_dict(loaded) else None
    source = flow.get("source") if is_dict(flow) else None
    doc = flow.get("doc") if is_dict(flow) else None
    return {"source": source, "doc": doc} if isinstance(source, str) and isinstance(doc, str) else None


def _write_mcp_config(root: Path, workspace_id: str, options: LaunchOptions | None) -> Path | None:
    """追加の MCP があれば一時ファイルに書き込んでそのパスを返却する。"""
    if options is None or not options.mcp_config:
        return None
    path = state.workspace_dir(root, workspace_id) / _MCP_CONFIG_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(options.mcp_config, ensure_ascii=False), encoding="utf-8")
    return path


def wrap_exit_record(command: list[str], exit_file: Path) -> list[str]:
    """コマンドを、終わったら終了コード（シグナルで終わった場合は 128 + 番号）をファイルに書いてから同じ終了コードで終わるシェルで包む。"""
    # ペインの端末はシェルが終わった後に閉じるため、ペインが終わったと分かった時点でファイルは書き終わっている
    script = '"$@"; code=$?; printf "%s\\n" "$code" > "$0"; exit "$code"'
    return ["sh", "-c", script, str(exit_file), *command]


def _exit_file(ctx: SessionContext, workspace_id: str) -> Path:
    """ペインのコマンドの終了コードを書き出すファイルを返却する。"""
    return state.workspace_dir(ctx.state_root, workspace_id) / state.PANE_EXIT_FILE


def _read_exit_file(path: Path) -> int | None:
    """書き出した終了コードを返却する。無い・数でなければ None。"""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def _launch(
    tmux: TmuxCommandRunner,
    workspace_id: str,
    folder: Path,
    env: dict[str, str],
    command: list[str],
    exit_file: Path,
) -> None:
    """コマンドの無いペインを作り、remain-on-exit を起動してから、終了コードを書き出すシェルで包んだコマンドを動かす。"""
    # 前回の終了コードを今回のものと取り違えないよう、起動する前に削除する
    exit_file.parent.mkdir(parents=True, exist_ok=True)
    exit_file.unlink(missing_ok=True)
    target = _window(workspace_id)
    steps = [
        ["new-session", "-d", "-s", workspace_id, "-c", str(folder)],
        ["set-option", "-w", "-t", target, "remain-on-exit", "on"],
        [
            "respawn-pane",
            "-k",
            "-t",
            target,
            "-c",
            str(folder),
            *[part for key, value in env.items() for part in ("-e", f"{key}={value}")],
            *wrap_exit_record(command, exit_file),
        ],
    ]
    for step in steps:
        code, out = _run_tmux(tmux, step)
        if code != 0:
            raise ApiError(
                502, "launch", f"tmux {step[0]} が終了コード {code} で終わりました: {out}"
            )


def _window(workspace_id: str) -> str:
    """ワークスペースの ID の tmux のセッションの今のウィンドウ（とペイン）を指す `-t` の値を返却する。"""
    # `=` で名前の完全一致にし、末尾の `:` でウィンドウ・ペインを指す（`=` だけではペインに該当しない）
    return f"={workspace_id}:"


def _wait_ready(ctx: SessionContext, workspace_id: str) -> None:
    """SessionStart の登録か、ペインのコマンドの終了を上限まで待つ。"""
    deadline = time.monotonic() + wait_limits.sec("session.ready")
    while True:
        current = state.read_session(ctx.state_root, workspace_id)
        # 登録が入った: 準備ができた
        # 登録が入った: 準備ができたので、以降はペインのコマンドが終わればセッションごと閉じる
        if current is not None and current.claude_session_id:
            _run_tmux(ctx.tmux, ["set-option", "-w", "-t", _window(workspace_id), "remain-on-exit", "off"])
            return
        _code, out = _run_tmux(
            ctx.tmux,
            [
                "display-message",
                "-p",
                "-t",
                _window(workspace_id),
                "#{pane_dead}:#{pane_dead_status}:#{pane_dead_signal}",
            ],
        )
        # 終了コードとシグナルは片方が空になるため、空白ではなく `:` で区切る
        words = [*out.strip().split(":"), "", ""]
        # ペインのコマンドが先に終わった: 終了コードかシグナルで分ける
        if words[0] == "1":
            exit_code = int(words[1]) if words[1].lstrip("-").isdigit() else None
            signal = words[2] if words[2].isdigit() else None
            # 包んだシェルが書き出した終了コードを tmux の値より優先する（tmux は負荷の下で終了コードを空のまま残すことがある）
            recorded = _read_exit_file(_exit_file(ctx, workspace_id))
            if recorded is not None:
                # 128 を超える値: 128 を引いた番号のシグナルで終わった
                exit_code, signal = (None, str(recorded - _SIGNAL_EXIT_BASE)) if recorded > _SIGNAL_EXIT_BASE else (recorded, None)
            # 終わったと分かった直後は終了コードもシグナルもまだ入っていないことがある: 上限までは入るのを待つ
            if exit_code is None and signal is None and time.monotonic() < deadline:
                time.sleep(READY_POLL_SEC)
                continue
            _code, tail = _run_tmux(
                ctx.tmux, ["capture-pane", "-p", "-t", _window(workspace_id), "-S", f"-{PANE_TAIL_LINES}"]
            )
            if signal is not None:
                raise ApiError(
                    502, "launch", f"Claude Code がシグナル {signal} で終わりました:\n{tail}"
                )
            if exit_code == NO_ACCOUNT_EXIT:
                raise ApiError(
                    503, "account", f"claude-balancer がアカウントを貸せませんでした:\n{tail}"
                )
            raise ApiError(
                502, "launch", f"Claude Code が終了コード {exit_code} で終わりました:\n{tail}"
            )
        if time.monotonic() >= deadline:
            raise ApiError(
                504,
                "ready",
                f"MindStella のセッションの準備ができませんでした。時間切れ: {wait_limits.describe('session.ready')}",
            )
        time.sleep(READY_POLL_SEC)


def check_response(ctx: SessionContext, workspace_id: str, current: SessionState) -> ResponseCheck:
    """記録と画面から、応答の途中かを判定する。応答の終わりのフックが届かなかった場合は、記録を修正する。"""
    screen: PaneScreen | None = None
    try:
        alive = readable = _dead_reason(current, ctx.tmux, ctx.proc) is None
    except (_TmuxTimeoutError, OSError) as error:
        # 確認できない: 終わったと断定せずに、画面を参照できないものとして扱う
        alive, readable = True, False
        logger.warning(
            "mindstella.session.pane_check_failed",
            extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
        )
    if readable and current.pane is not None:
        found = claude_pane.read_screen(
            current.socket or claude_pane.default_socket(),
            current.pane,
            deadline=time.monotonic() + wait_limits.sec("claude_input.paste"),
        )
        screen = None if isinstance(found, str) else found
    phase = ctx.input_targets.responses.observe(
        current.session,
        # 画面を参照している間に応答が始まることがあるため、今の記録を参照する
        recorded=lambda: state.is_responding(ctx.state_root, workspace_id, current.session),
        showing=None if screen is None else claude_screen.is_responding(screen),
    )
    if phase != "end_missed":
        return ResponseCheck(phase=phase, screen=screen, alive=alive)
    logger.warning(
        "mindstella.session.end_hook_missed",
        extra={"workspace_id": workspace_id, "session_id": current.session},
    )

    def finish(latest: SessionState | None) -> SessionState | None:
        """応答の終わりを記録し、待っている作業が無ければ、今の作業を取り除く。"""
        if latest is None or latest.session != current.session:
            return latest
        record = response_records.read_response_record(ctx.state_root, workspace_id, latest)
        if record is not None:
            response_records.write_response_record(
                ctx.state_root, workspace_id, response_records.without_finished_work(record)
            )
        return latest.replace(responding=False)

    state.update_session(ctx.state_root, workspace_id, finish)
    return ResponseCheck(phase="idle", screen=screen, alive=alive)


def _paste_first_input(
    ctx: SessionContext, workspace_id: str, session_id: str, pane: str
) -> None:
    """起動メッセージを貼る。届いたかの記録を始め、応答の始まりが届くまでを、応答の途中と判定させる。"""
    first_message_records.start_first_message(ctx.state_root, workspace_id, session_id)
    responses = ctx.input_targets.responses
    responses.input_confirmed(session_id, "other")
    try:
        _paste(ctx.tmux, pane, first_message_records.FIRST_MESSAGE)
    except BaseException:
        # 入力できなかった: 応答は始まらない
        responses.input_cancelled(session_id)
        raise


def _paste(tmux: TmuxCommandRunner, pane: str, text: str) -> None:
    """tmux のモードを解除してから、文字列をブラケットペーストでペインへ貼り、Enter で確定する。"""
    # モードの途中は Enter が届かない（途中でなければ何も起きない）
    _call_tmux(tmux, ["copy-mode", "-q", "-t", pane])
    name = new_buffer_name()
    timed_out = False
    try:
        _call_tmux(tmux, ["load-buffer", "-b", name, "-"], text.encode("utf-8"))
        try:
            _call_tmux(tmux, ["paste-buffer", "-p", "-d", "-b", name, "-t", pane])
        except _TmuxTimeoutError:
            # 貼られた可能性がある: 確定されない文字列を残さないよう、Enter へ進む
            logger.warning("mindstella.session.paste_timeout", extra={"pane": pane})
            timed_out = True
    except ApiError:
        _delete_buffer(tmux, name, timeout=wait_limits.sec("claude_input.enter"))
        raise
    started = time.monotonic()
    try:
        _call_tmux(tmux, ["send-keys", "-t", pane, "Enter"])
    finally:
        # 貼り付けが終わったかが分からない: 確定と合わせた上限までに、残ったバッファを削除する
        if timed_out:
            _delete_buffer(tmux, name, timeout=wait_limits.sec("claude_input.enter") - (time.monotonic() - started))


class _TmuxTimeoutError(ApiError):
    """tmux のコマンドが時間内に終わらない。"""


def _run_tmux(
    tmux: TmuxCommandRunner, args: list[str], stdin: bytes | None = None
) -> tuple[int, str]:
    """tmux のコマンドを呼び、終了コードと標準出力を返却する。時間切れは、上限値と設定のキーを示す ApiError にする。"""
    try:
        return tmux.run(args, stdin)
    except subprocess.TimeoutExpired as error:
        raise _TmuxTimeoutError(502, "launch", f"tmux {args[0]} が終わりません。時間切れ: {wait_limits.describe('tmux.command')}") from error


def _close_after_failure(tmux: TmuxCommandRunner, workspace_id: str) -> None:
    """起動に失敗した tmux のセッションを閉じる。閉じられなければ記録し、呼び出し元の状態の復元を続けさせる。"""
    try:
        _run_tmux(tmux, ["kill-session", "-t", f"={workspace_id}"])
    except (_TmuxTimeoutError, OSError) as error:
        logger.warning(
            "mindstella.session.close_failed",
            extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
        )


def _call_tmux(tmux: TmuxCommandRunner, args: list[str], stdin: bytes | None = None) -> None:
    """tmux のコマンドを呼び、失敗したら ApiError を送出する。"""
    code, out = _run_tmux(tmux, args, stdin)
    if code != 0:
        raise ApiError(502, "launch", f"tmux {args[0]} が終了コード {code} で終わりました: {out}")


def _delete_buffer(tmux: TmuxCommandRunner, name: str, *, timeout: float) -> None:
    """貼り付けのバッファを削除する。削除できなければ記録し、結果を変えない。"""
    reason = "残りの時間がありません"
    if timeout > 0:
        try:
            code, _ = tmux.run(["delete-buffer", "-b", name], timeout=timeout)
        except (subprocess.TimeoutExpired, OSError) as error:
            reason = str(error)
        else:
            if code == 0:
                return
            reason = f"終了コード {code}"
    logger.warning(
        "mindstella.session.buffer_delete_failed buffer=%s reason=%s",
        name,
        reason,
        extra={"buffer": name, "reason": reason},
    )


def _start_thread(body: Callable[[], object]) -> None:
    """止める・再起動する処理を別のスレッドで走らせる（返却する値は使用しない）。"""
    threading.Thread(target=body, name="mindstella-stop", daemon=True).start()


def _stop_in_background(
    ctx: SessionContext, workspace_id: str, session_id: str, forced: threading.Event
) -> None:
    """最後の書き込みを待ってから止める。`forced` が立てば強制の停止へ切り替える。失敗したら状態を戻して last_error に入れる。"""
    stage = "wait"
    try:
        # 通常の停止: 合図は工程ごとに参照し、立っていれば残りの工程を飛ばす
        if not forced.is_set() and not _wait_last_write(ctx, workspace_id, session_id, forced=forced):
            return
        if not forced.is_set():
            stage = "commit"
            _commit_pending(ctx, workspace_id, "before_stop")
        if not forced.is_set():
            stage = "exit"
            _exit_claude(ctx, workspace_id, forced=forced)
        # 強制で止めるかをここで確定する（以降に届いた合図では変えない）
        force = forced.is_set()
        stage = "term"
        if force:
            _terminate(ctx, workspace_id)
        _run_tmux(ctx.tmux, ["kill-session", "-t", f"={workspace_id}"])
        if force:
            stage = "commit"
            _commit_pending(ctx, workspace_id, "forced")
        stage = "state"
        previous = _mark_stopped(ctx, workspace_id, session_id)
        # 停止の途中の状態から止め終えた: 停止の依頼か強制停止を通知する
        if previous == "stopping":
            notify_stopped(ctx, workspace_id, "force_stopped" if force else "stop_requested")
        logger.info(
            "mindstella.session.stopped",
            extra={
                "workspace_id": workspace_id,
                "session_id": session_id,
                "forced": force,
                "crashed": False,
            },
        )
    except Exception as error:
        logger.exception(
            "mindstella.session.stop_failed",
            extra={"workspace_id": workspace_id, "session_id": session_id, "stage": stage},
        )
        _restore_after_failure(ctx, workspace_id, session_id, f"{stage}: {error}")


def _wait_last_write(
    ctx: SessionContext, workspace_id: str, session_id: str, *, forced: threading.Event | None = None
) -> bool:
    """応答の終了か `forced` の合図を上限まで待つ。上限を過ぎたら pending_write を真にして running に戻し、False を返却する。"""
    limit = wait_limits.sec("session.response")
    started = time.monotonic()
    while True:
        # 強制の停止へ切り替える: 待つのをやめる
        if forced is not None and forced.is_set():
            return True
        current = state.read_session(ctx.state_root, workspace_id)
        # 別の MindStella のセッションに変わった・消えた: 止めない
        if current is None or current.session != session_id:
            return False
        check = check_response(ctx, workspace_id, current)
        # 画面を参照できない間は、応答中の表示が無いことを確認できていないため待つ（終わっていれば待たない）
        if check.phase == "idle" and (check.screen is not None or not check.alive):
            return True
        if time.monotonic() - started >= limit:
            with ctx.locks.for_workspace(workspace_id):
                # 上限と同時に強制の依頼を受け付けた: running に戻さずに切り替える
                if forced is not None and forced.is_set():
                    return True
                state.update_session(
                    ctx.state_root,
                    workspace_id,
                    lambda latest: (
                        latest
                        if latest is None or latest.session != session_id
                        else latest.replace(pending_write=True, status="running", restart_reason=None)
                    ),
                )
            logger.warning(
                "mindstella.session.stop_wait_exceeded limit=%s",
                wait_limits.describe("session.response"),
                extra={"workspace_id": workspace_id, "session_id": session_id, "waited_sec": limit},
            )
            return False
        time.sleep(STOP_POLL_SEC)


def _exit_claude(ctx: SessionContext, workspace_id: str, *, forced: threading.Event | None = None) -> None:
    """ペインへ /exit を貼り、上限までに終わらなければ SIGTERM を送信する。`forced` の合図が立てば、待つのをやめて戻る。"""
    current = state.read_session(ctx.state_root, workspace_id)
    if current is None or current.pane is None:
        return
    _paste(ctx.tmux, current.pane, _EXIT_INPUT)
    if current.pid is None:
        return
    deadline = time.monotonic() + wait_limits.sec("session.exit")
    while time.monotonic() < deadline:
        if ctx.proc.started_at(current.pid) != current.pid_started_at:
            return
        # 強制の停止へ切り替える: 呼び出し元が SIGTERM を送信する
        if forced is not None and forced.is_set():
            return
        time.sleep(STOP_POLL_SEC)
    os.kill(current.pid, signal.SIGTERM)


def _terminate(ctx: SessionContext, workspace_id: str) -> None:
    """待たずに Claude Code のプロセスへ SIGTERM を送信する。"""
    current = state.read_session(ctx.state_root, workspace_id)
    if current is None or current.pid is None:
        return
    # 同じプロセスがまだ動いているときだけ送信する（再利用された PID に送信しない）
    if ctx.proc.started_at(current.pid) == current.pid_started_at:
        os.kill(current.pid, signal.SIGTERM)


def _commit_pending(
    ctx: SessionContext, workspace_id: str, reason: str, *, complete_docs: bool = False
) -> None:
    """まとめていない変更か公開していないスレッドの書き込みがあるか、資料の自動の完成を判定するなら、理由を説明に入れてまとめて公開する。"""
    row = _find_workspace_row(ctx, workspace_id)
    if row is None:
        return
    folder = project_index.workspace_folder(row)
    pending = pending_view(load_workspace(folder), load_changes(folder))
    changed = any(pending.get(key) for key in ("added", "changed", "removed"))
    # まとめる変更も公開するものも無く、資料の判定もしない
    if not changed and not complete_docs and not threads.has_unpublished(folder):
        return
    try:
        with workspace_lock(folder, ctx.write_lock):
            ctx.commit_records(
                folder,
                _COMMIT_SUMMARIES[reason],
                complete_docs=complete_docs and _all_tasks_closed(folder),
            )
    except Exception as error:
        # 応答の後のまとめは、失敗しても応答の終わりの記録を止めない
        if reason != "response_end":
            raise
        logger.warning(
            "mindstella.session.response_commit_failed",
            extra={"workspace_id": workspace_id, "reason": str(error)},
        )


def _all_tasks_closed(folder: Path) -> bool:
    """未着手・進行中のタスクが残っていないかを返却する。タスクを読み込めなければ理由を記録し、残っているものとする。"""
    try:
        # 残っていれば、作業の途中で応答が終わった
        return not open_tasks.open_task_lines(folder)
    except SchemaMismatchError as error:
        log_completion_skipped(folder, error)
        return False


def _mark_stopped(ctx: SessionContext, workspace_id: str, session_id: str) -> str | None:
    """停止済みを記録し（クローズ待ちのまま）、鍵の中で読み込んだ書き換える前の status を返却する。"""
    previous: list[str] = []

    def mark(latest: SessionState | None) -> SessionState | None:
        """同じ MindStella のセッションのときだけ停止済みにする（別のものなら変えない）。"""
        if latest is None or latest.session != session_id:
            return latest
        previous.append(latest.status)
        return latest.replace(status="stopped", responding=False, close_pending=True)

    state.update_session(ctx.state_root, workspace_id, mark)
    return previous[0] if previous else None


def _restore_after_failure(ctx: SessionContext, workspace_id: str, session_id: str, reason: str) -> None:
    """止める間の失敗の後、生きていれば running・落ちていれば crashed に戻し、理由を残す。"""
    try:
        alive = is_alive(ctx.state_root, workspace_id, ctx.tmux, ctx.proc)
    except (_TmuxTimeoutError, OSError) as error:
        # 確認できない: 終わったと断定せずに running へ戻す（落ちていれば、落ちたことの見回りが crashed にする）
        alive = True
        logger.warning(
            "mindstella.session.pane_check_failed",
            extra={"workspace_id": workspace_id, "error_type": type(error).__name__},
        )
    restored: list[bool] = []

    def restore(latest: SessionState | None) -> SessionState | None:
        """同じ MindStella のセッションのときだけ戻す（別のものなら変えない）。"""
        if latest is None or latest.session != session_id:
            return latest
        restored.append(True)
        return latest.replace(
            status="running" if alive else "crashed",
            responding=latest.responding and alive,
            last_error=reason,
        )

    state.update_session(ctx.state_root, workspace_id, restore)
    # 止める間に落ちた: 停止処理の失敗を通知する（生きていて running に戻したときは通知しない）
    if restored and not alive:
        notify_stopped(ctx, workspace_id, "stop_failed")


def _find_workspace_of(root: Path, session_id: str) -> str | None:
    """MindStella のセッションの ID を持つワークスペースの ID を返却する。"""
    for workspace_id in state.read_ids(root):
        current = state.read_session(root, workspace_id)
        if current is not None and current.session == session_id:
            return workspace_id
    return None
