"""常駐サーバーの起動時の照合。待ち受けの前に ID の一覧を作り直して状態を照合し、待ち受けと並行してエージェントフローの配信元の行を確認し、ID の一覧のワークスペースを配り始める。"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import yaml

from mindstella.features.sessions import sessions
from mindstella.features.workspaces import AGENT_FLOWS_CONFIG, AGENT_FLOWS_SOURCE, migrate_workspace
from mindstella.integrations import notify
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import (
    ProjectIndexError,
    ProjectIndexUnreachableError,
    find_source_row,
    workspace_folder,
)
from mindstella.shared import prompt_files, state
from mindstella.shared.errors import (
    ApiError,
    MindmapError,
    SchemaMismatchError,
    WorkspaceIdConflictError,
    WorkspaceNotFoundError,
    WriteFailedError,
)
from mindstella.shared.kinds import SETTINGS_FILE, records_root
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.readme import write_readme
from mindstella.shared.store import is_dict, is_list
from mindstella.shared.workspace_id import workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from mindstella.shared.server_context import ResidentContext

logger = logging.getLogger("mindstella.startup")

# 配信元の行をワークスペースの行と見分ける config の末尾
WORKSPACE_CONFIG_SUFFIX = "/.mindstella/project-index.yaml"

# 記録の形式の移行で配信の設定を改名する前のワークスペースの行の config の末尾（この行もワークスペースの行として見分ける）
LEGACY_WORKSPACE_CONFIG_SUFFIX = "/.mindstella/dev-docs.yaml"

# エージェントフローの配信元の行を確認するスレッドの名前
_AGENT_FLOWS_THREAD_NAME = "mindstella-agent-flows-check"

# ID の一覧のワークスペースを配り始めるスレッドの名前
_SERVE_REGISTERED_THREAD_NAME = "mindstella-serve-registered"

# 値が 1 のとき隔てた起動にする環境変数の名前
ISOLATED_ENV = "MINDSTELLA_ISOLATED"

# 隔てた起動で監視する起動元のプロセスの ID を指定する環境変数の名前
PARENT_PID_ENV = "MINDSTELLA_PARENT_PID"

# 起動元が動いているかを確認する間隔の秒数
PARENT_WATCH_INTERVAL_SEC = 1.0

# 起動元を監視するスレッドの名前
_PARENT_WATCH_THREAD_NAME = "mindstella-parent-watch"

# 親プロセスが終わって引き取られた先（init）のプロセスの ID
_INIT_PID = 1


# project-index への書き込みに失敗してから、最初に再試行するまでの秒数（失敗するたびに 2 倍にする）
PROJECT_INDEX_RETRY_FIRST_SEC = 1.0

# 書き込みを再試行する間隔の最大の秒数
PROJECT_INDEX_RETRY_MAX_SEC = 30.0

# ワークスペースごとに移し替えて配り始めるスレッドの名前の頭
_SERVE_ONE_THREAD_NAME = "mindstella-serve-one"


@dataclass(slots=True)
class ServeResults:
    """ワークスペースごとのスレッドが配り始めた数・移し替えた結果の source_files・行を付け替えるワークスペースを追加する入れ物。"""

    # 配り始めたワークスペースの数
    served: int = 0
    # 移し替えた結果の source_files をつなげた並び
    source_files: list[str] = field(default_factory=list[str])
    # 改名前の配信の設定を指す行を持つワークスペースの ID とフォルダ
    legacy_rows: list[tuple[str, Path]] = field(default_factory=list[tuple[str, Path]])
    # served・source_files・legacy_rows への追加を守る鍵
    lock: threading.Lock = field(default_factory=threading.Lock)


@dataclass(frozen=True, slots=True, kw_only=True)
class ParentTarget:
    """隔てた起動で監視する起動元のプロセスの ID と決め方。"""

    # 起動元のプロセスの ID。source が ppid のときは常駐サーバーが起動したときの親プロセスの ID
    pid: int
    # env は PARENT_PID_ENV の値、ppid は起動したときの親プロセス
    source: Literal["env", "ppid"]


class InvalidParentPidError(Exception):
    """隔てた起動で PARENT_PID_ENV の値が 1 以上の整数でない。"""

    def __init__(self, value: str) -> None:
        """受けた値を持たせる。"""
        super().__init__(f"{PARENT_PID_ENV} は 1 以上の整数で指定してください: {value!r}")
        self.value = value


def is_isolated(environ: Mapping[str, str]) -> bool:
    """環境変数 ISOLATED_ENV の値が 1 なら真を返却する（未指定・1 以外の値は偽）。"""
    return environ.get(ISOLATED_ENV) == "1"


def resolve_parent(
    environ: Mapping[str, str], *, getppid: Callable[[], int] = os.getppid
) -> ParentTarget | None:
    """隔てた起動で監視する起動元を決める。普段の起動と、親プロセスが 1 のときは監視しない。"""
    # 普段の起動: PARENT_PID_ENV を参照せずに監視しない
    if not is_isolated(environ):
        return None
    value = environ.get(PARENT_PID_ENV)
    # 起動元のプロセスの ID の指定がある: その ID を監視する
    if value is not None:
        try:
            pid = int(value)
        except ValueError:
            raise InvalidParentPidError(value) from None
        # 1 未満の値: プロセスの ID ではない
        if pid < 1:
            raise InvalidParentPidError(value)
        return ParentTarget(pid=pid, source="env")
    ppid = getppid()
    # 親プロセスが既に終わって init に引き取られている: 監視しない
    if ppid == _INIT_PID:
        return None
    return ParentTarget(pid=ppid, source="ppid")


def is_parent_alive(
    target: ParentTarget,
    *,
    getppid: Callable[[], int] = os.getppid,
    kill: Callable[[int, int], None] = os.kill,
) -> bool:
    """起動元が動いていれば真を返却する。"""
    # 親プロセスを監視する: 親が変わったら（init へ引き取られたら）止まったとみなす
    if target.source == "ppid":
        return getppid() == target.pid
    try:
        # シグナル 0 は送信せずに、プロセスがあるかだけを確かめる
        kill(target.pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # 別のユーザーのプロセスとして動いている: 動いているとみなす
        return True
    return True


def start_parent_watch(
    target: ParentTarget,
    stop: threading.Event,
    on_exit: Callable[[], None],
    *,
    is_alive: Callable[[ParentTarget], bool] = is_parent_alive,
) -> threading.Thread:
    """起動元が止まったら記録して on_exit を 1 回呼んで終える daemon のスレッドを始めて返却する。"""

    def _watch() -> None:
        """合図がセットされるまで、間隔ごとに起動元が動いているかを確認する。"""
        while not stop.wait(PARENT_WATCH_INTERVAL_SEC):
            # 起動元が止まった: 常駐サーバーを終え始めて監視をやめる
            if not is_alive(target):
                logger.info("mindstella.startup.parent_exited pid=%s source=%s", target.pid, target.source)
                on_exit()
                return

    thread = threading.Thread(target=_watch, name=_PARENT_WATCH_THREAD_NAME, daemon=True)
    thread.start()
    return thread


def reconcile_before_listen(ctx: ResidentContext) -> None:
    """前のバージョンの決まりが残っていれば記録し、ID の一覧が無ければ作り直し、状態の照合を 1 回して戻る。どれに失敗しても例外を送出しない。"""
    # 1. 使用しなくなった決まりが共通のファイルに残っていれば、記載先を案内する（ファイルは変えない）
    old_rules = prompt_files.common_file_path(os.environ, prompt_files.OLD_RULES_FILE)
    if prompt_files.has_old_rules(old_rules):
        logger.warning(
            "mindstella.startup.old_rules_remain path=%s guide=%s",
            old_rules,
            f"使用されないため、同じフォルダの {prompt_files.SESSION_PROMPTS_FILE} か {prompt_files.TURN_PROMPTS_FILE} に記載してください",
            extra={"path": str(old_rules)},
        )
    # 2. ID の一覧の作り直し（失敗しても照合へ進む。隔てた起動では project-index を呼ばないよう飛ばす）
    if is_isolated(os.environ):
        logger.info("mindstella.startup.isolated_skipped", extra={"step": "rebuild_ids"})
    else:
        try:
            rebuild_ids_if_missing(ctx)
        except Exception as error:
            logger.exception(
                "mindstella.startup.rebuild_failed",
                extra={"error_type": type(error).__name__, "reason": str(error)},
            )
    # 3. 状態の照合（残った停止・再起動の途中の記録を running か crashed にし、落ちた MindStella のセッションを crashed にして通知する）
    try:
        count = sessions.reconcile_interrupted(ctx) + sessions.watch_crashes_once(ctx)
    except (yaml.YAMLError, ValueError) as error:
        # ID の一覧が読み込めない: 照合を飛ばして 4 へ進む（ファイルの中身の誤りで、理由の文に位置があるため traceback を付けない）
        logger.error("mindstella.startup.ids_unreadable", extra={"reason": str(error)})  # noqa: TRY400
    except Exception as error:
        # そのほかの失敗（workspaces.yaml を読み込めない など）: 照合を飛ばして 4 へ進む
        logger.exception(
            "mindstella.startup.reconcile_failed",
            extra={"error_type": type(error).__name__, "reason": str(error)},
        )
    else:
        logger.info("mindstella.startup.reconciled", extra={"crashed": count})
    # 4. ID の一覧の全ての ID を移し替え待ちにする（隔てた起動は移し替えないので待たせない）
    if is_isolated(os.environ):
        return
    try:
        ctx.migration_gate.arm(state.read_ids(ctx.state_root))
    except Exception as error:  # noqa: BLE001
        # ID の一覧を読めない: 移し替え待ちにしない（移し替える ID も無い。理由は照合の記録と同じなので、トレースバックは記録しない）
        logger.error(  # noqa: TRY400
            "mindstella.startup.gate_skipped",
            extra={"error_type": type(error).__name__, "reason": str(error)},
        )


def rebuild_ids_if_missing(ctx: ResidentContext) -> int | None:
    """`workspaces.yaml` が無いときだけ、グローバルの設定のファイルの配信元の行のうちワークスペースの行の ID で作る。"""
    # 一覧がある: 突き合わせず、グローバルの設定のファイルも参照しない
    if state.ids_exist(ctx.state_root):
        return None
    try:
        rows = project_index.read_source_rows(ctx.settings_file)
    except ProjectIndexError as error:
        # 参照できない: 空の一覧を作らない
        logger.warning("mindstella.startup.rebuild_skipped", extra={"reason": error.detail})
        return None
    ids = workspace_ids(rows)
    # 参照している間に『ワークスペースの作成』が一覧を作った: 書き換えない
    if not state.create_ids_if_missing(ctx.state_root, ids):
        return None
    logger.info("mindstella.startup.ids_rebuilt", extra={"count": len(ids)})
    return len(ids)


def workspace_ids(rows: list[object]) -> list[str]:
    """配信元の行のうち、config の末尾が WORKSPACE_CONFIG_SUFFIX か LEGACY_WORKSPACE_CONFIG_SUFFIX の行の id をファイルの並び順で返却する。"""
    ids: list[str] = []
    for row in rows:
        # 辞書でない行・id が文字列でない行・config が文字列でない行: ワークスペースの行でない
        if not is_dict(row):
            continue
        source_id = row.get("id")
        config = _row_config(row)
        if not isinstance(source_id, str) or config is None:
            continue
        # ワークスペースの記録を配る設定を指す行だけを、重ならないように並べる（クローズ済みも含める）
        is_workspace = config.endswith((WORKSPACE_CONFIG_SUFFIX, LEGACY_WORKSPACE_CONFIG_SUFFIX))
        if is_workspace and source_id not in ids:
            ids.append(source_id)
    return ids


def retry_project_index[T](
    step: Literal["agent_flows", "source_retarget", "source_reload"],
    send: Callable[[], T],
    stop: threading.Event,
) -> T | None:
    """project-index への書き込みを、通るか常駐サーバーが止まるまで、間隔を延ばしながら呼び直す。止まれば None。

    つながらない・5xx・再取得した後の 409 だけを再試行し、ほかの ProjectIndexError はそのまま送出する。
    send は、繰り返しても結果が変わらない書き込みにする。
    """
    # 最初に失敗した時刻（失敗していなければ None）
    failed_at: float | None = None
    interval = PROJECT_INDEX_RETRY_FIRST_SEC
    while not stop.is_set():
        try:
            result = send()
        except ProjectIndexError as error:
            if not _is_retryable(error):
                raise
            # 最初の失敗だけを記録する
            if failed_at is None:
                failed_at = time.monotonic()
                logger.warning(
                    "mindstella.startup.project_index_waiting step=%s reason=%s", step, error.detail
                )
            stop.wait(interval)
            interval = min(interval * 2, PROJECT_INDEX_RETRY_MAX_SEC)
            continue
        # 再試行して通った
        if failed_at is not None:
            logger.info(
                "mindstella.startup.project_index_responded step=%s waited_sec=%.1f",
                step,
                time.monotonic() - failed_at,
            )
        return result
    return None


def _is_retryable(error: ProjectIndexError) -> bool:
    """project-index が応答すれば通る見込みのある失敗かを返却する。"""
    if isinstance(error, ProjectIndexUnreachableError):
        return True
    status = error.status
    return status is not None and (
        status == HTTPStatus.CONFLICT or status >= HTTPStatus.INTERNAL_SERVER_ERROR
    )


def _find_row(ctx: ResidentContext, source_id: str) -> dict[str, object] | None:
    """グローバルの設定のファイルから、ID の配信元の行を返却する。参照できなければ ProjectIndexError。"""
    return find_source_row({"sources": project_index.read_source_rows(ctx.settings_file)}, source_id)


def check_agent_flows_source(ctx: ResidentContext, stop: threading.Event) -> bool:
    """エージェントフローの配信元の行が今のプラグインを指していなければ、通るまで再試行して config を書き換え、書き換えたかを返却する。"""
    current = str(PLUGIN_ROOT / AGENT_FLOWS_CONFIG)

    def send() -> bool:
        """行を引き直し、今のプラグインを指していなければ書き換える。"""
        row = _find_row(ctx, AGENT_FLOWS_SOURCE)
        # 行が無い: 追加するのは『ワークスペースの作成』なので何もしない
        if row is None:
            return False
        before = _row_config(row)
        # 今のプラグインを指している: 書き換えない
        if before == current:
            return False
        # config だけを書き換える（409 のときの 1 回の再取得は patch_source が行う）
        project_index.patch_source(
            ctx.pi_port, AGENT_FLOWS_SOURCE, {"config": current}, log_failures=False
        )
        logger.info(
            "mindstella.startup.agent_flows_updated", extra={"before": before, "after": current}
        )
        return True

    try:
        return retry_project_index("agent_flows", send, stop) or False
    except ProjectIndexError as error:
        logger.warning(
            "mindstella.startup.agent_flows_skipped",
            extra={"status": error.status, "reason": error.detail},
        )
        return False


def start_agent_flows_check(ctx: ResidentContext, stop: threading.Event) -> threading.Thread | None:
    """check_agent_flows_source を 1 回だけ呼ぶ daemon のスレッドを始めて返却する。隔てた起動では始めずに None を返却する。"""
    if is_isolated(os.environ):
        logger.info("mindstella.startup.isolated_skipped", extra={"step": "agent_flows_check"})
        return None
    thread = threading.Thread(
        target=check_agent_flows_source, args=(ctx, stop), name=_AGENT_FLOWS_THREAD_NAME, daemon=True
    )
    thread.start()
    return thread


def serve_registered(ctx: ResidentContext, stop: threading.Event) -> int | None:
    """状態の ID の一覧のワークスペースを移し替えてから配り始め、その後に project-index へ書き込む。配り始めた数を返却する。

    ID の一覧かグローバルの設定のファイルを参照できなければ None を返却する。書き込みは、通るか stop が立つまで再試行する。
    """
    try:
        results = _serve_registered(ctx)
    finally:
        # 例外を含めてどこで終わっても、待っている呼び出しを止めたままにしない（書き込みの再試行も待たせない）
        ctx.migration_gate.release_all()
    if results is None:
        return None
    logger.info("mindstella.startup.serve_registered", extra={"count": results.served})
    # 改名前の配信の設定を指す行を、1 件ずつ付け替える
    for workspace_id, root in results.legacy_rows:
        _retarget_legacy_source(ctx, workspace_id, root, stop)
    # スキーマの複製・配信の設定を書き直したワークスペースがある: 全ての配信元を 1 回だけ再読み込みさせる
    if results.source_files:
        try:
            retry_project_index(
                "source_reload",
                lambda: project_index.reload_sources(ctx.pi_port, log_failures=False),
                stop,
            )
        except ProjectIndexError as error:
            logger.warning(
                "mindstella.startup.source_reload_failed status=%s reason=%s",
                error.status,
                error.detail,
                extra={"status": error.status, "reason": error.detail},
            )
    return results.served


def _serve_registered(ctx: ResidentContext) -> ServeResults | None:
    """serve_registered の、移し替えて配り始めるまで。project-index は呼ばない。"""
    # 1. 状態の ID の一覧
    try:
        ids = state.read_ids(ctx.state_root)
    except (yaml.YAMLError, ValueError) as error:
        # ID の一覧を読めない: 配り始めずに終える（スレッドの外へ例外を送出しない）
        logger.warning("mindstella.startup.serve_registered_skipped", extra={"reason": str(error)})
        return None
    # 2. グローバルの設定のファイルの配信元の行
    try:
        rows = project_index.read_source_rows(ctx.settings_file)
    except ProjectIndexError as error:
        logger.warning(
            "mindstella.startup.serve_registered_skipped",
            extra={"reason": f"{error.detail}（画面を開くと配る）"},
        )
        return None
    results = ServeResults()
    threads: list[threading.Thread] = []
    # 3. ワークスペースごとのスレッドで、移し替えてから配り始める（互いの移し替えと配り始めを待たない）
    for workspace_id in ids:
        row = find_source_row({"sources": rows}, workspace_id)
        # 配信元の行が無い ID は飛ばす（移し替えるフォルダが分からないので、移し替え待ちを解く）
        if row is None:
            ctx.migration_gate.finish(workspace_id)
            continue
        thread = threading.Thread(
            target=_serve_one,
            args=(ctx, workspace_id, row, workspace_folder(row), results),
            name=f"{_SERVE_ONE_THREAD_NAME}-{workspace_id}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()
    return results


def _serve_one(ctx: ResidentContext, workspace_id: str, row: dict[str, object], root: Path, results: ServeResults) -> None:
    """1 つのワークスペースを移し替え、配り始めて直下の README を書き直す。改名前の配信の設定を指す行は、後で付け替えるために集める。"""
    try:
        source_files = migrate_registered(ctx, workspace_id, root)
        # 移し替えに失敗した: 配らず、README も書き換えない
        if source_files is None:
            return
        with results.lock:
            results.source_files.extend(source_files)
        # 行が改名前の配信の設定を指す: 全てを配り始めた後に付け替える
        config = _row_config(row)
        if config is not None and config.endswith(LEGACY_WORKSPACE_CONFIG_SUFFIX):
            with results.lock:
                results.legacy_rows.append((workspace_id, root))
        try:
            url, started = ctx.previews.start(root)
        except (MindmapError, OSError) as error:
            logger.warning("ワークスペースを配れない: %s %s（%s）", workspace_id, root, error)
            return
        if not started:
            return
        with results.lock:
            results.served += 1
        # 配り始めたときは、run_preview_url と同じく README のプレビューのセクションをその URL にする
        try:
            write_readme(root, preview_url=url)
        except WriteFailedError as error:
            logger.warning("README を書けなかった: %s（%s）", root, error)
    except Exception:
        # 想定していない例外: 記録してスレッドの外へ送出しない
        logger.exception("mindstella.startup.serve_one_failed workspace_id=%s folder=%s", workspace_id, root)
    finally:
        # どこで終わっても、そのワークスペースの移し替え待ちを解く
        ctx.migration_gate.finish(workspace_id)


def _retarget_legacy_source(
    ctx: ResidentContext, workspace_id: str, root: Path, stop: threading.Event
) -> None:
    """フォルダが改名済み（project-index.yaml があり dev-docs.yaml が無い）なら、通るまで再試行して行の config を今の設定へ付け替える。"""
    records = root / ".mindstella"
    if not (records / "project-index.yaml").is_file() or (records / "dev-docs.yaml").exists():
        return

    def send() -> None:
        """行を引き直し、改名前の配信の設定を指していれば付け替える。"""
        row = _find_row(ctx, workspace_id)
        config = None if row is None else _row_config(row)
        # 待っている間に付け替わったか行が無くなった: 送信しない
        if config is None or not config.endswith(LEGACY_WORKSPACE_CONFIG_SUFFIX):
            return
        project_index.patch_source(
            ctx.pi_port,
            workspace_id,
            {"config": f"{root}{WORKSPACE_CONFIG_SUFFIX}"},
            log_failures=False,
        )

    try:
        retry_project_index("source_retarget", send, stop)
    except ProjectIndexError as error:
        logger.warning(
            "mindstella.startup.source_retarget_failed workspace_id=%s status=%s reason=%s",
            workspace_id,
            error.status,
            error.detail,
            extra={"workspace_id": workspace_id, "status": error.status, "reason": error.detail},
        )


def migrate_registered(ctx: ResidentContext, workspace_id: str, root: Path) -> list[str] | None:
    """ID の一覧のワークスペースの記録を移し替え、移し替え待ちを終える。書き直した配信元のファイルを返却し、失敗したら None。"""
    # 1. エラーの文言に記載するフォルダを記録する
    ctx.migration_gate.set_folder(workspace_id, root)
    # 2. 記録を移し替える
    try:
        migration, source_files = migrate_workspace(ctx, root)
    except WorkspaceNotFoundError:
        # フォルダが無い・ワークスペースでない: 移し替えの失敗にせず、配り始めの失敗として記録させる
        ctx.migration_gate.finish(workspace_id)
        return []
    except MindmapError as error:
        # 手順・スキーマの検証・書き込みの失敗: 失敗を記録して通知し、配らない
        cause = error.__cause__ if isinstance(error, ApiError) and error.__cause__ is not None else error
        logger.exception(
            "mindstella.startup.migration_failed workspace_id=%s folder=%s error_type=%s reason=%s",
            workspace_id,
            root,
            type(cause).__name__,
            error,
            extra={
                "workspace_id": workspace_id,
                "folder": str(root),
                "error_type": type(cause).__name__,
                "reason": str(error),
            },
        )
        ctx.migration_gate.fail(workspace_id, str(error))
        notify.notify_migration_failed(sessions.workspace_title(root), str(error))
        return None
    # 3. 手順を適用した
    if migration is not None:
        steps = migration.get("steps")
        count = len(steps) if is_list(steps) else 0
        logger.info(
            "mindstella.startup.migrated workspace_id=%s count=%s",
            workspace_id,
            count,
            extra={"workspace_id": workspace_id, "count": count},
        )
    # 4. 移し替え待ちを終える
    ctx.migration_gate.finish(workspace_id)
    return source_files


def resume_serving(ctx: ResidentContext, workspace_id: str) -> bool:
    """配っていないワークスペースの ID の配信を再開する。配り始めたか既に配っていれば真、再開できなければ偽を返却する。

    どれに失敗しても例外を送出しない。
    """
    try:
        _resume(ctx, workspace_id)
    except (ApiError, OSError, yaml.YAMLError, ValueError) as error:
        logger.warning(
            "mindstella.preview.resume_skipped workspace_id=%s reason=%s",
            workspace_id,
            error,
            extra={"workspace_id": workspace_id, "reason": str(error)},
        )
        return False
    return True


def _resume(ctx: ResidentContext, workspace_id: str) -> bool:
    """`serve_registered` と同じく移し替えてから配り始め、直下の README を書き直す。この呼び出しで配り始めたかを返却する。

    再開できない理由ごとの ApiError を送出する。
    """
    # 1. 同じ ID への同時の要求で配り始めるのを 1 回にする
    with ctx.locks.for_workspace(workspace_id):
        # 2〜5. 再開できるかの確認
        root = _resumable_folder(ctx, workspace_id)
        # 6. 先に取った要求が配り始めた
        if ctx.previews.url_of(root) is not None:
            return False
        # 7. 移し替えてから配り始める
        source_files = migrate_registered(ctx, workspace_id, root)
        if source_files is None:
            # 移し替えの失敗は移し替え待ちに記録されている: 同じ 409 を送出させる
            ctx.migration_gate.wait(workspace_id)
            raise ApiError(409, "migration", f"記録を移し替えられません: {root}")
        url, started = _start_preview(ctx, root)
        if not started:
            return False
        try:
            write_readme(root, preview_url=url)
        except WriteFailedError as error:
            logger.warning("README を書けなかった: %s（%s）", root, error)
        if source_files:
            # 要求を待たせないよう、1 回だけ送信する
            try:
                project_index.reload_sources(ctx.pi_port)
            except ProjectIndexError as error:
                logger.warning(
                    "mindstella.startup.source_reload_failed",
                    extra={"status": error.status, "reason": error.detail},
                )
    # 8. 配信を再開した
    logger.info(
        "mindstella.preview.resumed workspace_id=%s",
        workspace_id,
        extra={"workspace_id": workspace_id},
    )
    return True


def _start_preview(ctx: ResidentContext, root: Path) -> tuple[str, bool]:
    """配信の台帳で配り始める。配れない理由を ApiError にする。"""
    try:
        return ctx.previews.start(root)
    except SchemaMismatchError as error:
        # 合わない箇所（`config.yaml: {キーのパス}: {理由}` の行）も理由に含める
        raise ApiError(422, "settings", "\n".join([str(error), *error.lines])) from error
    except WorkspaceIdConflictError as error:
        raise ApiError(409, "duplicate", str(error)) from error
    except WorkspaceNotFoundError as error:
        raise ApiError(404, "workspace", str(error)) from error


def restore_preview(ctx: ResidentContext, workspace_id: str) -> dict[str, object]:
    """配っていなければ配り始め、外の入口の登録が無ければ起動時のフックを呼び直して、画面の URL を返却する。

    移し替え待ちは、呼ぶ側の経路が先に待つ。
    """
    # 1. 状態の ID の一覧に無い
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
    # 2. 配っていなければ配り始める（配っていれば、グローバルの設定のファイルを参照しない）
    started = ctx.previews.url_of_id(workspace_id) is None and _resume(ctx, workspace_id)
    # 3. この要求で配り始めた: 起動時のフックの結果を待つ。配っていた: 登録を確認する
    registration = (
        ctx.previews.wait_start_hook(workspace_id)
        if started
        else ctx.previews.ensure_registered(workspace_id)
    )
    # 4. 待っている間に配るのをやめた
    url = ctx.previews.url_of_id(workspace_id)
    if url is None:
        raise ApiError(404, "workspace", f"ワークスペースを配っていません: {workspace_id}")
    return {"id": workspace_id, "url": url, "started": started, "registration": registration}


def _resumable_folder(ctx: ResidentContext, workspace_id: str) -> Path:
    """配信を再開できるワークスペースのフォルダを返却する（_resume の 2〜5）。再開できなければ ApiError。"""
    # 2. 状態の ID の一覧に無い
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ID の一覧にありません: {workspace_id}")
    # 3. 起動したときの配り始めが進んでいる間は、その ID の移し替えが終わるまで待つ
    ctx.migration_gate.wait(workspace_id)
    # 4. グローバルの設定のファイルから配信元の行を引く
    try:
        row = _find_row(ctx, workspace_id)
    except ProjectIndexError as error:
        raise ApiError(500, "source", error.detail) from error
    if row is None:
        raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
    # 5. フォルダか記録が無い・記録の ID（id が無い記録はフォルダから振る ID）が要求の ID と一致しない
    root = workspace_folder(row)
    try:
        matched = (records_root(root) / SETTINGS_FILE).is_file() and (
            workspace_id_of(root) == workspace_id
        )
    except (yaml.YAMLError, OSError) as error:
        raise ApiError(422, "settings", f"記録の設定が読めません: {root}（{error}）") from error
    if not matched:
        raise ApiError(404, "workspace", f"フォルダか記録が無いか、記録の ID が一致しません: {root}")
    return root


def start_serve_registered(ctx: ResidentContext, stop: threading.Event) -> threading.Thread | None:
    """serve_registered を 1 回だけ呼ぶ daemon のスレッドを始めて返却する（待ち受けを始めるのを待たせない）。

    隔てた起動では始めずに None を返却する。
    """
    if is_isolated(os.environ):
        logger.info("mindstella.startup.isolated_skipped", extra={"step": "serve_registered"})
        return None
    thread = threading.Thread(
        target=serve_registered, args=(ctx, stop), name=_SERVE_REGISTERED_THREAD_NAME, daemon=True
    )
    thread.start()
    return thread


def _row_config(row: dict[str, object]) -> str | None:
    """行の config を返却する。並びなら先頭の要素、文字列でなければ None。"""
    config = row.get("config")
    # 複数の配信の設定を並べた行: 先頭の要素を行の config とする
    first = (config[0] if config else None) if is_list(config) else config
    return first if isinstance(first, str) else None
