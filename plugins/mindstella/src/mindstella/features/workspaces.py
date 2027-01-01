"""ワークスペースを作る・開き、project-index の配信元に登録し、クローズにする。"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import yaml

from mindstella.features.change_detection import change_detection
from mindstella.features.history import history, read_point
from mindstella.features.migration import migrator
from mindstella.features.migration.migration_ops import describe_step
from mindstella.features.records import settings_update
from mindstella.features.sessions import sessions
from mindstella.features.threads import threads
from mindstella.features.tools import commands
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import (
    ProjectIndexError,
    find_source_row,
    is_closed,
    workspace_folder,
)
from mindstella.shared import state, workspace_rule
from mindstella.shared.errors import (
    ApiError,
    MindmapError,
    RootFolderExistsError,
    RuleUnreadableError,
    SchemaMismatchError,
    StepFailedError,
    WorkspaceNewerError,
)
from mindstella.shared.kinds import LEGACY_SETTINGS_FILE, SETTINGS_FILE, records_root
from mindstella.shared.plugin_paths import PLUGIN_ROOT
from mindstella.shared.readme import README_FILE
from mindstella.shared.record_types import FlowSource, Settings
from mindstella.shared.server_context import ResidentContext
from mindstella.shared.state import LaunchOptions
from mindstella.shared.store import (
    as_dict,
    as_str,
    is_dict,
    is_list,
    load_workspace,
    workspace_lock,
)
from mindstella.shared.workspace_id import recorded_id, workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mindstella.shared.versions import Version

logger = logging.getLogger("mindstella.workspaces")

# project-index に登録するエージェントフローの配信元の ID
AGENT_FLOWS_SOURCE = "mindstella-agent-flows"

# エージェントフローの配信元の設定（プラグインのフォルダから）
AGENT_FLOWS_CONFIG = Path("content") / "agent-flows" / "project-index.yaml"

# 配信元の行の config（記録を配信元として配る設定）のファイル名
SOURCE_CONFIG_FILE = "project-index.yaml"

# グローバルの設定のファイルの行の作業範囲の外部のキー（project-index の API の応答のキーは camelCase）
FILE_OUTSIDE_READ_KEY = "outside_read"


# 設定の書き換え（PATCH /workspaces/{id}）の本文が持てるキー
_UPDATE_KEYS = ("settings", "flow", "mcp_config", "plugin_dirs", "system_prompt_files")

# 追加の MCP の記録が無いときに、指定しなかった追加の MCP の値
_EMPTY_MCP_CONFIG: dict[str, object] = {"mcpServers": {}}


@dataclass(frozen=True, slots=True, kw_only=True)
class MigrationOutcome:
    """記録を今の形式へ移し替えた結果。"""

    # 移し替える前のバージョン。記録に無ければ None
    from_version: str | None
    to_version: str
    # 適用した手順の説明。空なら移し替えていない
    steps: list[str]
    # 移せずに記録から消えた値
    not_carried: list[dict[str, str]]
    # 値が要るキーに入れた仮の値
    provisional: list[dict[str, str]]
    # 引き継がずに残したファイル
    kept_files: list[dict[str, str]]
    # 書き直したスキーマの複製と配信の設定
    source_files: list[str]


class RecordMigration(Protocol):
    """ワークスペースの管理が使用する、記録の移し替え。"""

    def migrate(self, folder: Path) -> MigrationOutcome:
        """記録の鍵を取って今の形式へ移し替え、移し替えの書き換えを変更として記録しないようにする。"""
        ...

    def count_steps(self, version: Version) -> int:
        """新規の記録に適用済みとして記録する、バージョンの手順の数を返却する。"""
        ...


class SessionControl(Protocol):
    """ワークスペースの管理が使用する、MindStella のセッションの確認。"""

    def validate_options(
        self, mcp_config: object, plugin_dirs: object, system_prompt_files: object
    ) -> LaunchOptions:
        """起動の指定を確認して返却する（誤っていれば ApiError を送出する）。"""
        ...

    def is_alive(self, workspace_id: str) -> bool:
        """セッションが起動中かを返却する。落ちていれば、止まったことを通知する。"""
        ...

    def list_sessions(self, workspace_id: str) -> dict[str, object]:
        """ワークスペースの最後のセッションの状態を返却する。"""
        ...


class WorkspaceContext(ResidentContext, Protocol):
    """ワークスペースの管理が受ける常駐サーバーの文脈。記録の移し替えと、セッションの確認を加える。"""

    @property
    def record_migration(self) -> RecordMigration:
        """記録の移し替え。"""
        ...

    @property
    def session_control(self) -> SessionControl:
        """セッションの確認。"""
        ...


class WorkspaceLocks:
    """ワークスペースごと・フォルダごとの依頼の順番の鍵。ワークスペースの管理とセッションの管理が 1 つを共有する。"""

    def __init__(self) -> None:
        """空の鍵の表で始める。"""
        self._guard = threading.Lock()
        self._workspaces: dict[str, threading.Lock] = {}
        self._folders: dict[str, threading.Lock] = {}

    def for_workspace(self, workspace_id: str) -> threading.Lock:
        """ワークスペースの ID の鍵を返却する（無ければ作る）。"""
        with self._guard:
            return self._workspaces.setdefault(workspace_id, threading.Lock())

    def for_folder(self, folder: Path) -> threading.Lock:
        """フォルダの鍵を返却する（無ければ作る）。"""
        with self._guard:
            return self._folders.setdefault(str(folder), threading.Lock())


def check_flow(pi_port: int, flow: Mapping[str, object], folder: Path) -> None:
    """進め方の文書を、配信元の scope・文書の一覧・文書の取得の 3 段階で確認する。"""
    source_id = as_str(flow["source"])
    doc_id = as_str(flow["doc"])
    row = find_source_row(_settings(pi_port), source_id)
    scope = row.get("scope") if row is not None else None
    read = scope.get("read") if is_dict(scope) else None
    patterns = [str(pattern) for pattern in read] if is_list(read) else []
    # 1. 配信元の scope.read にワークスペースのフォルダが含まれない: 参照できない
    if row is None or not project_index.scope_includes(patterns, folder.resolve()):
        raise ApiError(
            422,
            "flow",
            f"配信元 {source_id} の scope に {folder} が含まれないため、進め方の文書を参照できません",
        )
    try:
        path = project_index.find_doc_path(pi_port, source_id, doc_id)
        # 2. 文書の一覧に ID が無い
        if path is None:
            raise ApiError(
                422, "flow", f"配信元 {source_id} に文書 {doc_id} がありません（missing）"
            )
        # 3. 文書を取得できない
        if not project_index.doc_exists(pi_port, source_id, path, doc_id):
            raise ApiError(
                422,
                "flow",
                f"配信元 {source_id} の文書 {doc_id}（{path}）を取得できません（missing）",
            )
    except ProjectIndexError as error:
        raise ApiError(502, "source", error.detail) from error


def create_workspace(request: dict[str, object], ctx: WorkspaceContext) -> tuple[int, dict[str, object]]:
    """記録を作るか開き、配信元の行と ID の一覧を登録して、ワークスペースの ID と画面の URL を返却する。"""
    folder, flow, mcp_config, plugin_dirs, system_prompt_files, claude_md_imports = _parse_request(request)
    # 許可するフォルダの下か（何も書き込む前に確認する）
    settings = _settings(ctx.pi_port)
    allowed = project_index.read_allowed_dirs(Path(str(settings.get("settingsPath"))))
    if not any(folder == base or folder.is_relative_to(base) for base in allowed):
        raise ApiError(
            403,
            "folder",
            f"許可するフォルダの外です: {folder}（端末の設定の mindstella.allowed_dirs に親のフォルダを書いてください）",
        )
    records = records_root(folder)
    options = sessions.validate_options(mcp_config, plugin_dirs, system_prompt_files)
    check_claude_md_imports(folder, claude_md_imports)
    migration: dict[str, object] | None = None
    source_files: list[str] = []

    with ctx.locks.for_folder(folder):
        legacy = (folder / SETTINGS_FILE).exists() or (folder / LEGACY_SETTINGS_FILE).exists()
        exists = (records / SETTINGS_FILE).is_file() or legacy
        workspace_id = workspace_id_of(folder)
        # 記録がある: 起動時の移し替えが済むまで待つ（失敗していれば移し替えのエラーにする）
        if exists:
            ctx.migration_gate.wait(workspace_id, folder=folder)
        with ctx.locks.for_workspace(workspace_id):
            # 記録がある: 開く前に今の形式へ移し替える
            if exists:
                migration, source_files = migrate_workspace(ctx, folder)
            # 記録を作る前に README があったか（記録が無いときの巻き戻しで、利用者の README を削除しない）
            readme_existed = (folder / README_FILE).exists()
            # 記録が無いときだけ、進め方の文書を確認してから記録を作る
            if not exists:
                if flow is not None:
                    check_flow(ctx.pi_port, flow, folder)
                try:
                    commands.run_init(folder, _default_settings(workspace_id, folder, flow))
                except RootFolderExistsError as error:
                    # 直下に利用者の docs/・files/ がある: 何も作らずに 409 にする
                    raise ApiError(409, "root_folder", str(error)) from error
            recorded = state.read_launch(ctx.state_root, workspace_id) is None
            if recorded:
                state.write_launch(ctx.state_root, workspace_id, options)
            try:
                result, row_sent = _register_source(
                    ctx, workspace_id, folder, created=not exists, recorded=recorded
                )
                # スキーマの複製か配信の設定を書き直したが行を送信していない: project-index に再読み込みさせる
                if source_files and not row_sent:
                    project_index.reload_sources(ctx.pi_port)
            except ProjectIndexError as error:
                remaining = _rollback(
                    ctx,
                    workspace_id,
                    folder,
                    created=not exists,
                    recorded=recorded,
                    readme_written=not exists and not readme_existed,
                )
                logger.error(  # noqa: TRY400
                    "mindstella.workspace.create_failed",
                    extra={
                        "workspace_id": workspace_id,
                        "stage": "source",
                        "status": error.status,
                        "reason": error.detail,
                    },
                )
                detail = (
                    error.detail
                    if not remaining
                    else f"{error.detail}（消せなかったもの: {', '.join(remaining)}）"
                )
                raise ApiError(502, "source", detail) from error
            state.add_id(ctx.state_root, workspace_id)
            # 取り込むファイルの指定がある: result によらず CLAUDE.local.md の先頭へ無い行だけを追加する
            if claude_md_imports:
                _add_claude_md_imports(folder, claude_md_imports)
            # 移し替えが CLAUDE.md を改名した後に、原本へのリンクにする
            workspace_rule.link_workspace_rule(
                folder, workspace_id=workspace_id, repository=ctx.home.repository_path
            )
            ensure_agent_flows_source(ctx, allowed)
    url = commands.run_preview_url(folder, ctx.previews)["url"]
    if result != "already_open":
        logger.info(
            "mindstella.workspace.created",
            extra={
                "workspace_id": workspace_id,
                "result": result,
                "launch_options_recorded": recorded,
            },
        )
    body = {
        "id": workspace_id,
        "url": url,
        "result": result,
        "launch_options_recorded": recorded,
        "migration": migration,
    }
    return (201 if result == "created" else 200), body


def check_claude_md_imports(folder: Path, imports: list[str]) -> None:
    """取り込むファイルがあるかと、指定があるときに直下の CLAUDE.local.md を参照できるかを確認する。"""
    if not imports:
        return
    for path in imports:
        if not Path(os.path.expanduser(path)).is_file():
            raise ApiError(422, "claude_md_imports", f"{path}: ファイルがありません")
    try:
        workspace_rule.read_rule(folder, workspace_rule.LOCAL_RULE_TARGET)
    except RuleUnreadableError as error:
        raise ApiError(422, "claude_md_imports", str(error)) from error


def _add_claude_md_imports(folder: Path, imports: list[str]) -> None:
    """CLAUDE.local.md へ取り込みの行を追加する。書き込めなければ記録を残したまま 500。"""
    try:
        workspace_rule.update_local_rule_imports(folder, imports)
    except (OSError, RuleUnreadableError) as error:
        raise ApiError(
            500,
            "claude_md_imports",
            f"{workspace_rule.rule_path(folder, workspace_rule.LOCAL_RULE_TARGET)} に取り込みの行を書き込めません（{error}）。"
            "同じ指定でもう一度作成を呼ぶと、取り込みの行を追加します",
        ) from error


def ensure_agent_flows_source(ctx: WorkspaceContext, allowed_dirs: list[Path]) -> None:
    """project-index に配信元 `mindstella-agent-flows` の行が無ければ追加する（失敗してもワークスペースの作成は止めない）。"""
    try:
        # 行がある: 何もしない
        if find_source_row(project_index.get_settings(ctx.pi_port), AGENT_FLOWS_SOURCE) is not None:
            return
        read = [path for base in allowed_dirs for path in (str(base), f"{base}/**")]
        project_index.add_source(
            ctx.pi_port,
            {
                "id": AGENT_FLOWS_SOURCE,
                "config": str(PLUGIN_ROOT / AGENT_FLOWS_CONFIG),
                "scope": {"read": read},
                "outside_read": True,
            },
        )
    except ProjectIndexError as error:
        logger.warning(
            "mindstella.agent_flows.register_failed",
            extra={"status": error.status, "reason": error.detail},
        )


def migrate_workspace(ctx: WorkspaceContext, folder: Path) -> tuple[dict[str, object] | None, list[str]]:
    """記録を今の形式へ移し替え、移し替えたら報告を状態のフォルダに残し、応答の構造と書き直したスキーマの複製・配信の設定を返却する。"""
    try:
        with workspace_lock(folder, threading.Lock(), require=migrator.require_migratable):
            report = migrator.migrate(folder)
            # 手順を適用した: 同じ鍵の中で前回の中身を作り直し、移し替えの書き換えを変更として記録しない
            if report.steps:
                change_detection.rebase_snapshot(folder, ctx.state_root)
    except WorkspaceNewerError as error:
        raise ApiError(409, "version", str(error)) from error
    except (StepFailedError, SchemaMismatchError) as error:
        detail = "\n".join([str(error), *error.lines])
        raise ApiError(422, "migration", detail) from error
    # 適用する手順が無かった: 移し替えていない
    if not report.steps:
        return None, report.source_files
    read_point.save_migration_report(
        folder,
        {
            "not_carried": report.not_carried,
            "provisional": report.provisional,
            "kept_files": report.kept_files,
        },
        state_root=ctx.state_root,
    )
    response: dict[str, object] = {
        "from_version": None if report.workspace_version is None else str(report.workspace_version),
        "to_version": str(report.recorded or report.plugin_version),
        "steps": [f"{step.version} #{step.index}: {describe_step(step)}" for step in report.steps],
        "not_carried": report.not_carried,
        "kept_files": report.kept_files,
    }
    return response, report.source_files


def close_workspace(workspace_id: str, ctx: WorkspaceContext) -> dict[str, object]:
    """MindStella のセッションが無いワークスペースの配信元の行を outside_read: false にし、クローズ待ちにする。"""
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
    with ctx.locks.for_workspace(workspace_id):
        # 停止・再起動の途中: 処理が終わるまで、ペインの有無によらず行を変えない
        current = state.read_session(ctx.state_root, workspace_id)
        if current is not None and current.status in sessions.IN_PROGRESS_STATUSES:
            raise ApiError(
                409,
                "session",
                f"MindStella のセッションが {current.status} の途中のため、クローズにできません",
            )
        # MindStella のセッションが起動中: 行を変えない
        if sessions.is_alive(
            ctx.state_root,
            workspace_id,
            ctx.tmux,
            ctx.proc,
            on_crashed=lambda: sessions.notify_stopped(ctx, workspace_id, "crashed"),
        ):
            raise ApiError(
                409, "session", "MindStella のセッションが動いているため、クローズにできません"
            )
        try:
            project_index.patch_source(ctx.pi_port, workspace_id, {"outside_read": False})
        except ProjectIndexError as error:
            logger.error(  # noqa: TRY400
                "mindstella.workspace.close_failed",
                extra={
                    "workspace_id": workspace_id,
                    "status": error.status,
                    "reason": error.detail,
                },
            )
            raise ApiError(502, "source", error.detail) from error
        state.update_session(
            ctx.state_root,
            workspace_id,
            lambda current: None if current is None else current.replace(close_pending=True),
        )
    logger.info("mindstella.workspace.closed", extra={"workspace_id": workspace_id})
    return {"id": workspace_id, "closed": True}


def reopen_workspace(workspace_id: str, ctx: WorkspaceContext) -> dict[str, object]:
    """クローズ済みなら配信元の行を outside_read: true に戻し、どちらもクローズ待ちを解く。"""
    with ctx.locks.for_workspace(workspace_id):
        # 鍵を取ってから ID の一覧を確認する（同時の削除の後なら 404）
        if workspace_id not in state.read_ids(ctx.state_root):
            raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
        try:
            row = find_source_row(_settings(ctx.pi_port), workspace_id)
            # 配信元の行が無い: 開き直す先が無い
            if row is None:
                raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
            reopened = is_closed(row)
            # クローズ済み: 行を戻す（失敗したらクローズ待ちを解かない）
            if reopened:
                project_index.patch_source(ctx.pi_port, workspace_id, {"outside_read": True})
        except ProjectIndexError as error:
            raise ApiError(502, "source", error.detail) from error
        _clear_close_pending(ctx, workspace_id)
    logger.info(
        "mindstella.workspace.reopened",
        extra={"workspace_id": workspace_id, "reopened": reopened},
    )
    return {"id": workspace_id, "reopened": reopened, "closed": False}


def delete_workspace(workspace_id: str, ctx: WorkspaceContext) -> dict[str, object]:
    """クローズしたワークスペースの配信元の行・配信・状態の記録・ID の一覧の行をこの順に削除する。記録のフォルダは残す。"""
    with ctx.locks.for_workspace(workspace_id):
        # 鍵を取ってから ID の一覧を確認する（同時の削除の 2 つ目は 404）
        if workspace_id not in state.read_ids(ctx.state_root):
            raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
        try:
            row = find_source_row(_settings(ctx.pi_port), workspace_id)
            # 行があるがクローズしていない: 何も変えない
            if row is not None and not is_closed(row):
                raise ApiError(
                    409, "not_closed", "クローズしていないワークスペースは削除できません。先にクローズしてください"
                )
            # 行がありクローズ済み: 行を削除する（行が無ければ前の削除で消えたものとして続ける）
            if row is not None:
                project_index.delete_source(ctx.pi_port, workspace_id)
        except ProjectIndexError as error:
            raise ApiError(502, "source", error.detail) from error
        # 状態のフォルダを削除する前に、書き直さないよう配信と変更の検知を止める
        ctx.previews.stop_workspace(workspace_id)
        try:
            state.delete_workspace_state(ctx.state_root, workspace_id)
        except OSError as error:
            logger.exception(
                "mindstella.workspace.delete_failed", extra={"workspace_id": workspace_id}
            )
            raise ApiError(500, "state", f"状態のフォルダを消せません: {error}") from error
        # ID の一覧の行は最後に削除する（途中で失敗したら同じ削除をもう一度受けられる）
        state.remove_id(ctx.state_root, workspace_id)
    logger.info("mindstella.workspace.deleted", extra={"workspace_id": workspace_id})
    return {"id": workspace_id, "deleted": True}


def update_workspace(workspace_id: str, request: dict[str, object], ctx: WorkspaceContext) -> dict[str, object]:
    """指定した設定のキー・進め方の文書を config.yaml に、追加の MCP・プラグインを launch.json に書き換える。"""
    _check_update_request(request)
    with ctx.locks.for_workspace(workspace_id):
        # 鍵を取ってから ID の一覧を確認する（同時の削除の後なら 404）
        if workspace_id not in state.read_ids(ctx.state_root):
            raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
        try:
            row = find_source_row(_settings(ctx.pi_port), workspace_id)
        except ProjectIndexError as error:
            raise ApiError(502, "source", error.detail) from error
        if row is None:
            raise ApiError(404, "workspace", f"配信元の行がありません: {workspace_id}")
        folder = workspace_folder(row)
        if not (records_root(folder) / SETTINGS_FILE).is_file():
            raise ApiError(409, "records", f"記録のフォルダがありません: {folder}")
        launch_changed, launch = _stage_launch(ctx, workspace_id, request)
        flow = request.get("flow")
        # 進め方の文書はプロセス全体の書き込みの鍵の外で確認する（project-index を呼ぶため）
        if is_dict(flow):
            check_flow(ctx.pi_port, flow, folder)
        with workspace_lock(folder, ctx.write_lock):
            changed = _write_settings(ctx, workspace_id, folder, request, launch_changed, launch)
    logger.info(
        "mindstella.workspace.updated", extra={"workspace_id": workspace_id, "changed": changed}
    )
    return {"id": workspace_id, "changed": changed}


def _check_update_request(request: dict[str, object]) -> None:
    """書き換えの本文のキーと値の構造を確認する。"""
    if not any(key in request for key in _UPDATE_KEYS):
        raise ApiError(
            400, "body", f"{'・'.join(_UPDATE_KEYS)} のどれか 1 つ以上を指定してください"
        )
    unknown = sorted(set(request) - set(_UPDATE_KEYS))
    if unknown:
        raise ApiError(400, "body", f"知らないキーがあります: {', '.join(unknown)}")
    if "settings" in request:
        settings = request["settings"]
        if not is_dict(settings) or not settings:
            raise ApiError(400, "body", "settings は 1 つ以上のキーを持つオブジェクトにしてください")
    if "flow" in request:
        flow = request["flow"]
        if flow is not None and not (
            is_dict(flow)
            and set(flow) == {"source", "doc"}
            and all(isinstance(value, str) and value for value in flow.values())
        ):
            raise ApiError(
                400, "body", "flow は source・doc の文字列を持つオブジェクトか null にしてください"
            )
    if "mcp_config" in request and not is_dict(request["mcp_config"]):
        raise ApiError(400, "body", "mcp_config はオブジェクトにしてください")
    if "plugin_dirs" in request:
        plugin_dirs = request["plugin_dirs"]
        if not is_list(plugin_dirs) or not all(
            isinstance(value, str) for value in plugin_dirs
        ):
            raise ApiError(400, "body", "plugin_dirs は文字列の並びにしてください")
    if "system_prompt_files" in request:
        _parse_system_prompt_files(request["system_prompt_files"])


def _stage_launch(
    ctx: WorkspaceContext, workspace_id: str, request: dict[str, object]
) -> tuple[list[str], LaunchOptions | None]:
    """指定した追加の MCP・プラグイン・追加のシステムプロンプトを今の記録に重ねて確認し、変わったキーと書き込む記録を返却する。"""
    if not {"mcp_config", "plugin_dirs", "system_prompt_files"} & set(request):
        return [], None
    current = state.read_launch(ctx.state_root, workspace_id)
    base = current or LaunchOptions(mcp_config=dict(_EMPTY_MCP_CONFIG), plugin_dirs=[], system_prompt_files=[])
    mcp_config = request.get("mcp_config", base.mcp_config)
    plugin_dirs = request.get("plugin_dirs", base.plugin_dirs)
    system_prompt_files = request.get("system_prompt_files", base.system_prompt_files)
    options = sessions.validate_options(mcp_config, plugin_dirs, system_prompt_files)
    changed = [
        key
        for key, before, after in (
            ("mcp_config", base.mcp_config, options.mcp_config),
            ("plugin_dirs", base.plugin_dirs, options.plugin_dirs),
            ("system_prompt_files", base.system_prompt_files, options.system_prompt_files),
        )
        if key in request and (current is None or before != after)
    ]
    # 記録が無いときは、値が同じでも記録を作る
    if current is None or changed:
        return changed, options
    return [], None


def _write_settings(
    ctx: WorkspaceContext,
    workspace_id: str,
    folder: Path,
    request: dict[str, object],
    launch_changed: list[str],
    launch: LaunchOptions | None,
) -> list[str]:
    """設定のキーと進め方の文書を適用して config.yaml を書き込み、続けて launch.json を書き込む。"""
    workspace = load_workspace(folder)
    original = workspace.settings
    try:
        if "settings" in request:
            staged = settings_update.stage_settings(workspace, as_dict(request["settings"]))
            merged, changed = staged.settings, list(staged.changed)
        else:
            merged, changed = original.copy(), []
        if "flow" in request:
            flow = request["flow"]
            if flow is None:
                merged.pop("flow", None)
            else:
                source = as_dict(flow)
                merged["flow"] = FlowSource(source=as_str(source["source"]), doc=as_str(source["doc"]))
            if merged.get("flow") != original.get("flow"):
                changed.append("flow")
    except MindmapError as error:
        raise ApiError(422, "settings", _error_detail(error)) from error
    wrote_config = merged != original
    if wrote_config:
        try:
            settings_update.save_settings(workspace, merged)
        except OSError as error:
            logger.exception(
                "mindstella.workspace.update_failed",
                extra={"workspace_id": workspace_id, "file": SETTINGS_FILE, "config_restored": None},
            )
            raise ApiError(500, "write", f"{SETTINGS_FILE} を書けません: {error}") from error
        except MindmapError as error:
            raise ApiError(422, "settings", _error_detail(error)) from error
    if launch is not None:
        try:
            state.write_launch(ctx.state_root, workspace_id, launch)
        except OSError as error:
            restored = _restore_settings(folder, original) if wrote_config else None
            logger.exception(
                "mindstella.workspace.update_failed",
                extra={
                    "workspace_id": workspace_id,
                    "file": state.LAUNCH_FILE,
                    "config_restored": restored,
                },
            )
            raise ApiError(500, "write", f"{state.LAUNCH_FILE} を書けません: {error}") from error
    return changed + launch_changed


def _error_detail(error: MindmapError) -> str:
    """設定の更新のエラーを、メッセージと合わない箇所の行を改行でつないだ本文にする。"""
    return "\n".join([str(error), *error.lines])


def _restore_settings(folder: Path, original: Settings) -> bool:
    """launch.json を書き込めなかったとき、config.yaml を書き換える前の設定に戻す。戻せたら真。"""
    try:
        settings_update.save_settings(load_workspace(folder), original)
    except (OSError, MindmapError):
        return False
    return True


def _clear_close_pending(ctx: WorkspaceContext, workspace_id: str) -> None:
    """MindStella のセッションの状態があれば、クローズ待ちを解く。"""
    state.update_session(
        ctx.state_root,
        workspace_id,
        lambda current: None if current is None else current.replace(close_pending=False),
    )


def workspace_status(workspace_id: str, ctx: WorkspaceContext) -> dict[str, object]:
    """ワークスペースと MindStella のセッションの状態をまとめて返却する。何も書き込まず、鍵も取らない。"""
    # 1. ID の一覧に無い: 知らないワークスペース
    if workspace_id not in state.read_ids(ctx.state_root):
        raise ApiError(404, "workspace", f"ワークスペースがありません: {workspace_id}")
    warnings: list[dict[str, str]] = []
    body: dict[str, object] = {
        "id": workspace_id,
        "status": None,
        "title": None,
        "url": None,
        "closed": None,
        "unseen_ai_posts": None,
        "awaiting_user_posts": None,
        "updated": None,
    }
    # 2. グローバルの設定のファイルから配信元の行を引く
    row, settings_warning = _file_row(ctx.settings_file, workspace_id)
    if settings_warning is not None:
        warnings.append(settings_warning)
    # 3〜5. 行があれば、クローズ済みか・記録の中身・画面の URL を集める
    if row is not None:
        folder = workspace_folder(row)
        body["closed"] = row.get(FILE_OUTSIDE_READ_KEY) is False
        body["url"] = ctx.previews.url_of(folder)
        body.update(_records_status(folder, warnings))
    # 6. MindStella のセッションの状態と、追加の MCP・プラグインの記録があるか
    listed = sessions.list_sessions(workspace_id, ctx)
    body["sessions"] = listed["sessions"]
    body["close_pending"] = listed["close_pending"]
    body["specified_account"] = listed["specified_account"]
    body["launch_options_recorded"] = state.read_launch(ctx.state_root, workspace_id) is not None
    # 7. ワークスペースの状態（行を参照できなければ分からない）
    if body["closed"] is True:
        body["status"] = "closed"
    elif body["closed"] is False:
        body["status"] = "stopped" if body["close_pending"] else "active"
    body["warnings"] = warnings
    return body


def list_workspaces(ctx: WorkspaceContext, *, include_closed: bool) -> dict[str, object]:
    """ID の一覧の順に、配信元の行があるワークスペースの ID・題名・画面の URL・クローズ済みかを返却する。何も書き込まない。"""
    try:
        rows = project_index.read_source_rows(ctx.settings_file)
    except ProjectIndexError as error:
        # グローバルの設定のファイルを参照できない: 空の並びと警告
        return {"workspaces": [], "warnings": [{"stage": "settings", "detail": error.detail}]}
    by_id = {row.get("id"): row for row in rows if is_dict(row)}
    listed: list[dict[str, object]] = []
    for workspace_id in state.read_ids(ctx.state_root):
        row = by_id.get(workspace_id)
        # 配信元の行が無い: 一覧に含めない
        if row is None:
            continue
        closed = row.get(FILE_OUTSIDE_READ_KEY) is False
        # クローズ済みで、含める指定が無い: 除く
        if closed and not include_closed:
            continue
        folder = workspace_folder(row)
        listed.append(
            {
                "id": workspace_id,
                "title": _load_title(folder)[0],
                "url": ctx.previews.url_of(folder),
                "closed": closed,
            }
        )
    return {"workspaces": listed, "warnings": []}


def _file_row(
    settings_file: Path, workspace_id: str
) -> tuple[dict[str, object] | None, dict[str, str] | None]:
    """グローバルの設定のファイルからワークスペースの行を返却する。参照できなければ行の代わりに settings の警告を返却する。"""
    try:
        rows = project_index.read_source_rows(settings_file)
    except ProjectIndexError as error:
        return None, {"stage": "settings", "detail": error.detail}
    for row in rows:
        if is_dict(row) and row.get("id") == workspace_id:
            return row, None
    return None, {
        "stage": "settings",
        "detail": f"グローバルの設定のファイルに配信元の行がありません: {settings_file}（{workspace_id}）",
    }


def _records_status(folder: Path, warnings: list[dict[str, str]]) -> dict[str, object]:
    """記録から題名・未読の 2 つの数・最後の更新の日時を集める。参照できない分は None にして warnings に追加する。"""
    # 記録のフォルダが無い: 記録の項目は全て分からない
    if not (records_root(folder) / SETTINGS_FILE).is_file():
        warnings.append({"stage": "records", "detail": f"記録のフォルダがありません: {folder}"})
        return {}
    title, title_error = _load_title(folder)
    collected: dict[str, object] = {"title": title}
    # 記録の設定が読み込めない: 題名は分からないが、スレッドと変更履歴は続けて数える
    if title_error is not None:
        warnings.append({"stage": "records", "detail": title_error})
    try:
        unseen_ai, awaiting, last_post = threads.status_counts(folder)
        last_item = history.last_updated(folder)
    except SchemaMismatchError as error:
        # スレッドか変更履歴が読み込めない: 題名だけを返却する
        reason = "、".join(error.lines) or str(error)
        warnings.append({"stage": "records", "detail": f"{error}: {reason}"})
        return collected
    collected["unseen_ai_posts"] = unseen_ai
    collected["awaiting_user_posts"] = awaiting
    # 日時は UTC のタイムゾーン付き ISO 8601 で統一されているので、文字列の大小で新しい方を選ぶ
    collected["updated"] = max(
        (stamp for stamp in (last_item, last_post) if stamp is not None), default=None
    )
    return collected


def _load_title(folder: Path) -> tuple[str | None, str | None]:
    """記録の設定の title と、読み込めなかった理由を返却する。記録か title が無ければ title は None。"""
    path = records_root(folder) / SETTINGS_FILE
    if not path.is_file():
        return None, None
    try:
        data = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as error:
        # 読み込めないか YAML として壊れている: 題名を None にして理由を返却する
        reason = " ".join(str(error).split())
        return None, f"記録の設定を読めません: {path}（{reason}）"
    title = data.get("title") if is_dict(data) else None
    return (title if isinstance(title, str) else None), None


def _parse_request(
    request: object,
) -> tuple[Path, dict[str, str] | None, object, object, list[str], list[str]]:
    """本文から folder・flow・mcp_config・plugin_dirs・system_prompt_files・claude_md_imports を取り出す。構造が違えば 400。

    mcp_config・plugin_dirs の構造は `sessions.validate_options` が確認する。
    """
    if not is_dict(request):
        raise ApiError(400, "body", "本文は JSON のオブジェクトにしてください")
    raw_folder = request.get("folder")
    if not isinstance(raw_folder, str) or not Path(raw_folder).is_absolute():
        raise ApiError(400, "body", "folder は絶対パスにしてください")
    raw_flow = request.get("flow")
    source = raw_flow.get("source") if is_dict(raw_flow) else None
    doc = raw_flow.get("doc") if is_dict(raw_flow) else None
    if raw_flow is not None and not (isinstance(source, str) and isinstance(doc, str)):
        raise ApiError(400, "body", "flow は {source, doc} の文字列のオブジェクトにしてください")
    flow = {"source": source, "doc": doc} if isinstance(source, str) and isinstance(doc, str) else None
    plugin_dirs = request.get("plugin_dirs")
    return (
        Path(raw_folder).resolve(),
        flow,
        request.get("mcp_config"),
        [] if plugin_dirs is None else plugin_dirs,
        _parse_system_prompt_files(request.get("system_prompt_files")),
        _parse_claude_md_imports(request.get("claude_md_imports")),
    )


def _parse_system_prompt_files(raw: object) -> list[str]:
    """system_prompt_files を取り出す。省略は空の並び。文字列の並びでないか / でも ~/ でも始まらない要素があれば 400。"""
    if raw is None:
        return []
    if not is_list(raw):
        raise ApiError(400, "body", f"{raw}: system_prompt_files はパスの並びにしてください")
    for path in raw:
        if not isinstance(path, str) or not path.startswith(("/", "~/")):
            raise ApiError(
                400,
                "body",
                f"{path}: system_prompt_files は / で始まる絶対パスか ~/ で始まるパスにしてください",
            )
    return [as_str(path) for path in raw]


def _parse_claude_md_imports(raw: object) -> list[str]:
    """claude_md_imports を取り出す。省略は空の並び。文字列の並びでないか、取り込みの行に使用できない要素があれば 400。"""
    if raw is None:
        return []
    if not is_list(raw):
        raise ApiError(400, "claude_md_imports", f"{raw}: claude_md_imports はパスの並びにしてください")
    for path in raw:
        if not isinstance(path, str) or not workspace_rule.is_import_path(path):
            raise ApiError(
                400,
                "claude_md_imports",
                f"{path}: / か ~/ で始まり、空白と \\ を含まないパスにしてください",
            )
    return [as_str(path) for path in raw]


def _default_settings(
    workspace_id: str, folder: Path, flow: dict[str, str] | None
) -> dict[str, object]:
    """記録の無いフォルダに書き込む既定の設定を返却する。"""
    settings: dict[str, object] = {"id": workspace_id}
    if flow is not None:
        settings["flow"] = {"source": flow["source"], "doc": flow["doc"]}
    settings.update(
        {
            "summary": folder.name,
        }
    )
    return settings


def _register_source(
    ctx: WorkspaceContext, workspace_id: str, folder: Path, *, created: bool, recorded: bool
) -> tuple[str, bool]:
    """配信元の行を追加するか戻し、作成の結果（created・opened・reopened・already_open）と、行を書き換えて配信元を再読み込みさせたかを返却する。"""
    existing = find_source_row(_settings(ctx.pi_port), workspace_id)
    # 行が無い: 追加する（同じ内容の行が同時に追加されていれば、追加済みとして続ける）
    if existing is None:
        added = project_index.add_source(ctx.pi_port, _source_row(workspace_id, folder))
        # 同じ ID で中身の違う行がある: 別のフォルダの行とみなして止める
        if added == "exists_different":
            raise ProjectIndexError(409, f"配信元 {workspace_id} の行が別の内容で登録されています")
        # 追加したときだけ、project-index がその配信元を読み込む
        return ("created" if created else "opened"), added == "added"
    changes: dict[str, object] = {}
    row_folder = workspace_folder(existing).resolve()
    # 行が別のフォルダを指す: 移したなら行を今回のフォルダへ変え、コピーしたなら止める
    if row_folder != folder:
        if recorded_id(row_folder) == workspace_id:
            raise ApiError(
                409, "duplicate", f"同じ ID のワークスペースの記録が別のフォルダにあります: {row_folder}"
            )
        source_row = _source_row(workspace_id, folder)
        changes = {"config": source_row["config"], "scope": source_row["scope"]}
    else:
        # 行が今回のフォルダの改名前の配信の設定を指す: 重なりを確認せずに今の設定へ付け替える
        config = existing.get("config")
        # project-index は config を並びで保存する: 先頭の要素を行の config とする
        first = (config[0] if config else None) if is_list(config) else config
        if isinstance(first, str) and first.endswith(_LEGACY_SOURCE_CONFIG_SUFFIX):
            source_row = _source_row(workspace_id, folder)
            changes = {"config": source_row["config"], "scope": source_row["scope"]}
    # クローズ済みの行: outside_read を戻してクローズ待ちを解く
    if is_closed(existing):
        project_index.patch_source(ctx.pi_port, workspace_id, {**changes, "outside_read": True})
        _clear_close_pending(ctx, workspace_id)
        return "reopened", True
    if changes:
        project_index.patch_source(ctx.pi_port, workspace_id, changes)
        return "opened", True
    # 行はあるが、今回の指定を記録したか ID の一覧に無い: 開き直した
    if recorded or workspace_id not in state.read_ids(ctx.state_root):
        return "opened", False
    return "already_open", False


# 改名前の配信の設定（.mindstella/dev-docs.yaml）を指す行の config の末尾
_LEGACY_SOURCE_CONFIG_SUFFIX = "/.mindstella/dev-docs.yaml"


def _source_row(workspace_id: str, folder: Path) -> dict[str, object]:
    """配信元の行を作る。"""
    paths = [str(folder), f"{folder}/**"]
    return {
        "id": workspace_id,
        "config": f"{folder}/{records_root(folder).name}/{SOURCE_CONFIG_FILE}",
        "scope": {"read": paths, "write": list(paths)},
        "outside_read": True,
    }


def _rollback(
    ctx: WorkspaceContext,
    workspace_id: str,
    folder: Path,
    *,
    created: bool,
    recorded: bool,
    readme_written: bool,
) -> list[str]:
    """この依頼で作った記録・直下の README・状態の記録を削除し、削除できなかったパスを返却する。"""
    targets: list[Path] = []
    if created:
        targets.append(records_root(folder))
    # 作成の前に README が無かった: この依頼で書き込んだ README も削除する
    if readme_written:
        targets.append(folder / README_FILE)
    if recorded:
        targets.append(state.workspace_dir(ctx.state_root, workspace_id) / state.LAUNCH_FILE)
    remaining: list[str] = []
    for target in targets:
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
        except OSError:
            logger.exception(
                "mindstella.workspace.rollback_failed",
                extra={"workspace_id": workspace_id, "path": str(target)},
            )
            remaining.append(str(target))
    return remaining


def _settings(pi_port: int) -> dict[str, object]:
    """project-index の端末の設定を読み込む。つながらなければ 502。"""
    try:
        return project_index.get_settings(pi_port)
    except ProjectIndexError as error:
        raise ApiError(502, "source", error.detail) from error
