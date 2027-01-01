"""workspaces.py（ワークスペースの作成とクローズ）の単体テスト。"""

from __future__ import annotations

import json
import logging
import re
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, cast, override

import pytest
import yaml

from context_fixtures import FakeContext, UnusedPreviews
from fakes import fake_like, ignoring_args
from json_values import as_dict, as_dicts, as_str
from mindstella.features import workspaces
from mindstella.features.migration import migrator
from mindstella.features.sessions import sessions
from mindstella.integrations.project_index import project_index
from mindstella.integrations.project_index.project_index import ProjectIndexError
from mindstella.shared import state, workspace_rule
from mindstella.shared.errors import ApiError, StepFailedError
from mindstella.shared.history import read_point
from mindstella.shared.home_settings import HomeSettings
from mindstella.shared.records import settings_update
from mindstella.shared.state import LaunchOptions, SessionState
from mindstella.shared.versions import parse_release_version
from mindstella.shared.workspace_id import workspace_id_for, workspace_id_of

if TYPE_CHECKING:
    from collections.abc import Callable

    from fixture_types import MakeWorkspace, PatchPluginVersion, SnapshotTree
    from mindstella.shared.record_types import Settings
    from mindstella.shared.store import Workspace

# 進め方の文書
FLOW = {"source": "aituber", "doc": "flow-1"}

# 追加の MCP の定義
MCP_CONFIG: dict[str, object] = {"mcpServers": {"aituber": {"command": "aituber-mcp"}}}

# 配信の URL
PREVIEW_URL = "http://127.0.0.1:9100/w/mindstella-x-1/"


class FakePreviews(UnusedPreviews):
    """配信を起動したことにして URL を返却する配信の台帳。"""

    @override
    def start(self, root: Path) -> tuple[str, bool]:
        """起動したことにする。"""
        return PREVIEW_URL, True

    def __init__(self) -> None:
        """止めた配信の ID を空で始める。"""
        self.stopped: list[str] = []

    @override
    def url_of(self, root: Path) -> str:
        """配っている URL を返却する。"""
        return PREVIEW_URL

    @override
    def stop_workspace(self, workspace_id: str) -> None:
        """止めたワークスペースの ID を記録する。"""
        self.stopped.append(workspace_id)


class FakeProjectIndex:
    """配信元の行を持ち、project_index の関数の代わりに回答する。"""

    def __init__(self, settings_path: Path) -> None:
        """空の行で始める。"""
        self.settings_path = settings_path
        self.rows: dict[str, dict[str, object]] = {}
        self.added: list[dict[str, object]] = []
        self.patched: list[tuple[str, dict[str, object]]] = []
        self.add_error: ProjectIndexError | None = None
        self.reloads = 0
        self.reload_error: ProjectIndexError | None = None
        self.patch_error: ProjectIndexError | None = None
        self.deleted: list[str] = []
        self.delete_error: ProjectIndexError | None = None

    def get_settings(self, port: int) -> dict[str, object]:
        """設定のファイルのパスと行を返却する。"""
        return {
            "settingsPath": str(self.settings_path),
            "version": "v1",
            "sources": list(self.rows.values()),
        }

    def add_source(self, port: int, row: dict[str, object]) -> str:
        """行を追加する。同じ ID があれば追加しない。"""
        if self.add_error is not None:
            raise self.add_error
        self.added.append(row)
        if row["id"] in self.rows:
            return "exists_same"
        self.rows[as_str(row["id"])] = {
            "id": row["id"],
            "config": [row["config"]],
            "scope": row["scope"],
            "outsideRead": row.get("outside_read", True),
        }
        return "added"

    def patch_source(self, port: int, source_id: str, changes: dict[str, object]) -> None:
        """行のキーを変える。"""
        if self.patch_error is not None:
            raise self.patch_error
        self.patched.append((source_id, changes))
        if "outside_read" in changes:
            self.rows[source_id]["outsideRead"] = changes["outside_read"]

    def delete_source(self, port: int, source_id: str) -> bool:
        """行を削除する。行が無ければ偽を返却する。"""
        if self.delete_error is not None:
            raise self.delete_error
        self.deleted.append(source_id)
        return self.rows.pop(source_id, None) is not None

    def reload_sources(self, port: int) -> None:
        """全ての配信元を再読み込みさせたことを数える。"""
        if self.reload_error is not None:
            raise self.reload_error
        self.reloads += 1


@pytest.fixture
def allowed(tmp_path: Path) -> Path:
    """許可するフォルダ。"""
    folder = tmp_path / "allowed"
    folder.mkdir()
    return folder


@pytest.fixture
def fake_pi(tmp_path: Path, allowed: Path, monkeypatch: pytest.MonkeyPatch) -> FakeProjectIndex:
    """許可するフォルダを書き込んだ設定のファイルと、偽の project-index の関数。"""
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        yaml.safe_dump({"mindstella": {"allowed_dirs": [str(allowed)]}, "sources": []}),
        encoding="utf-8",
    )
    fake = FakeProjectIndex(settings_path)
    monkeypatch.setattr(project_index, "get_settings", fake.get_settings)
    monkeypatch.setattr(project_index, "add_source", fake.add_source)
    monkeypatch.setattr(project_index, "patch_source", fake.patch_source)
    monkeypatch.setattr(project_index, "reload_sources", fake.reload_sources, raising=False)
    monkeypatch.setattr(project_index, "delete_source", fake.delete_source, raising=False)
    monkeypatch.setattr(workspaces, "check_flow", ignoring_args(lambda: None))
    monkeypatch.setattr(sessions, "is_alive", ignoring_args(lambda: False))
    return fake


@pytest.fixture
def ctx(tmp_path: Path) -> FakeContext:
    """起点が引き渡す値。"""
    return FakeContext(state_root=tmp_path / "state", previews=FakePreviews())


def _request(folder: Path, **changes: object) -> dict[str, object]:
    """作成の本文を作る。"""
    body: dict[str, object] = {
        "folder": str(folder),
        "flow": FLOW,
        "mcp_config": MCP_CONFIG,
        "plugin_dirs": [],
    }
    body.update(changes)
    return body


def _write_session(ctx: FakeContext, workspace_id: str, **changes: object) -> None:
    """MindStella のセッションの状態を書き込む。"""
    session = SessionState(session="S-0123456789ab", status="stopped", started_at="2026-11-15T00:00:00+00:00")
    state.update_session(ctx.state_root, workspace_id, lambda _current: replace(session, **changes))


def _flow_settings(folder: Path) -> dict[str, object]:
    """進め方の文書の配信元の行を持つ設定。"""
    return {
        "version": "v1",
        "sources": [{"id": "aituber", "scope": {"read": [str(folder), f"{folder}/**"]}}],
    }


def test_check_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """3 段階とも通れば例外を送出しない。"""
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: _flow_settings(tmp_path)))
    monkeypatch.setattr(project_index, "find_doc_path", ignoring_args(lambda: "docs/flow.yaml"))
    monkeypatch.setattr(project_index, "doc_exists", ignoring_args(lambda: True))
    workspaces.check_flow(8786, FLOW, tmp_path / "w")


@pytest.mark.parametrize(
    ("scope_folder", "doc_path", "exists"),
    [
        pytest.param("/elsewhere", "docs/flow.yaml", True, id="scope"),
        pytest.param(None, None, True, id="not-listed"),
        pytest.param(None, "docs/flow.yaml", False, id="not-found"),
    ],
)
def test_check_flow_error(
    scope_folder: str | None,
    doc_path: str | None,
    *,
    exists: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """どこかで止まれば ApiError 422（stage: flow）。"""
    folder = Path(scope_folder) if scope_folder else tmp_path
    monkeypatch.setattr(project_index, "get_settings", ignoring_args(lambda: _flow_settings(folder)))
    monkeypatch.setattr(project_index, "find_doc_path", ignoring_args(lambda: doc_path))
    monkeypatch.setattr(project_index, "doc_exists", ignoring_args(lambda: exists))
    with pytest.raises(ApiError) as caught:
        workspaces.check_flow(8786, FLOW, tmp_path / "w")
    assert caught.value.status == 422
    assert caught.value.stage == "flow"


def test_create_records(tmp_path: Path, ctx: FakeContext, valid_settings: dict[str, object], plugin_dir: Path) -> None:
    """記録のファイルを作り、プラグインのバージョンと適用済みの手順の数を記録する（正常系）。"""
    # 準備
    folder = tmp_path / "ws"
    version = (plugin_dir / "version.ini").read_text(encoding="utf-8").splitlines()[0]
    applied = migrator.count_steps(parse_release_version(version))
    # 実行
    workspaces._create_records(ctx, folder, valid_settings)
    # 検証
    assert (folder / "README.md").is_file()
    assert (folder / ".mindstella" / "config.yaml").is_file()
    assert (folder / ".mindstella" / "mindstella-version.ini").read_text(
        encoding="utf-8"
    ) == f"{version}\n{applied}\n"


def test_create_workspace(allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """記録の無いフォルダに作る。"""
    folder = allowed / "家計簿"
    status, body = workspaces.create_workspace(_request(folder), ctx)
    assert status == 201
    assert body["result"] == "created"
    assert body["launch_options_recorded"] is True
    assert body["url"] == PREVIEW_URL
    config = as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8"))))
    assert config["id"] == body["id"]
    assert config["flow"] == FLOW
    assert config["summary"] == "家計簿"
    assert state.read_launch(ctx.state_root, as_str(body["id"])) == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[]
    )
    assert state.read_ids(ctx.state_root) == [body["id"]]
    row = fake_pi.added[0]
    assert row["config"] == f"{folder.resolve()}/.mindstella/project-index.yaml"
    assert as_dict(row["scope"])["read"] == [str(folder.resolve()), f"{folder.resolve()}/**"]


def test_create_workspace_opened(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """記録があり launch.json が無ければ、今回の指定を記録して opened。"""
    folder = allowed / "家計簿"
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    state.delete_launch(ctx.state_root, as_str(created["id"]))
    fake_pi.rows.clear()
    config_before = (folder / ".mindstella" / "config.yaml").read_bytes()
    status, body = workspaces.create_workspace(_request(folder, flow=None), ctx)
    assert (status, body["result"], body["launch_options_recorded"]) == (200, "opened", True)
    assert (folder / ".mindstella" / "config.yaml").read_bytes() == config_before


def test_create_workspace_already_open(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """既に開いていれば何も変えない。"""
    folder = allowed / "家計簿"
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    status, body = workspaces.create_workspace(_request(folder, mcp_config=None), ctx)
    assert (status, body["result"], body["launch_options_recorded"]) == (200, "already_open", False)
    assert state.read_launch(ctx.state_root, as_str(created["id"])) == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[]
    )


def test_create_workspace_reopened(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """クローズ済みなら outside_read を戻し、クローズ待ちを解く。"""
    folder = allowed / "家計簿"
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    fake_pi.rows[as_str(created["id"])]["outsideRead"] = False
    _write_session(ctx, as_str(created["id"]), close_pending=True)
    status, body = workspaces.create_workspace(_request(folder), ctx)
    assert (status, body["result"]) == (200, "reopened")
    assert fake_pi.patched == [(created["id"], {"outside_read": True})]
    session = state.read_session(ctx.state_root, as_str(created["id"]))
    assert session is not None
    assert session.close_pending is False


def _moved(allowed: Path, ctx: FakeContext) -> tuple[str, Path, Path]:
    """前のフォルダに作ったワークスペースを移した先のフォルダへ移し、ID と 2 つのフォルダを返却する。"""
    before = allowed / "家計簿"
    after = allowed / "家計簿-移動後"
    _status, created = workspaces.create_workspace(_request(before), ctx)
    before.rename(after)
    return as_str(created["id"]), before.resolve(), after.resolve()


def _moved_changes(folder: Path) -> dict[str, object]:
    """移した先のフォルダへ変える配信元の行のキー。"""
    paths = [str(folder), f"{folder}/**"]
    return {
        "config": f"{folder}/.mindstella/project-index.yaml",
        "scope": {"read": paths, "write": list(paths)},
    }


def test_create_workspace_moved(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """配信元の行が記録の無い前のフォルダを指せば、行を移した先へ変える。"""
    # 準備
    workspace_id, before, after = _moved(allowed, ctx)
    assert workspace_id == workspace_id_for(before)
    # 実行
    status, body = workspaces.create_workspace(_request(after), ctx)
    # 検証
    assert (status, body["id"], body["result"]) == (200, workspace_id, "opened")
    assert fake_pi.patched == [(workspace_id, _moved_changes(after))]
    assert [row["id"] for row in fake_pi.added] == [workspace_id, workspaces.AGENT_FLOWS_SOURCE]


def _legacy_config_list(path: str) -> object:
    """project-index が保存する構造（並び）の config を返却する。"""
    return [path]


def _legacy_config_str(path: str) -> object:
    """文字列の config を返却する。"""
    return path


@pytest.mark.parametrize(
    "config_of",
    [pytest.param(_legacy_config_list, id="list"), pytest.param(_legacy_config_str, id="str")],
)
def test_create_workspace_legacy_config_retargeted(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, config_of: Callable[[str], object]
) -> None:
    """配信元の行が同じフォルダの改名前の設定を指せば、409 にせずに行を今の設定へ付け替える（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    workspace_id = as_str(created["id"])
    resolved = folder.resolve()
    fake_pi.rows[workspace_id]["config"] = config_of(f"{resolved}/.mindstella/dev-docs.yaml")
    added_before = list(fake_pi.added)
    # 実行
    status, body = workspaces.create_workspace(_request(folder), ctx)
    # 検証
    assert (status, body["id"], body["result"]) == (200, workspace_id, "opened")
    assert fake_pi.patched == [(workspace_id, _moved_changes(resolved))]
    assert fake_pi.added == added_before


def test_create_workspace_moved_closed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """移した先でクローズ済みの行は同じ依頼で outside_read も戻す。"""
    # 準備
    workspace_id, _before, after = _moved(allowed, ctx)
    fake_pi.rows[workspace_id]["outsideRead"] = False
    _write_session(ctx, workspace_id, close_pending=True)
    # 実行
    status, body = workspaces.create_workspace(_request(after), ctx)
    # 検証
    assert (status, body["result"]) == (200, "reopened")
    assert fake_pi.patched == [
        (workspace_id, {**_moved_changes(after), "outside_read": True})
    ]
    session = state.read_session(ctx.state_root, workspace_id)
    assert session is not None
    assert session.close_pending is False


def test_create_workspace_duplicate(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """行が指す別のフォルダに同じ ID の記録があれば 409。"""
    # 準備
    original = allowed / "家計簿"
    copied = allowed / "家計簿-コピー"
    workspaces.create_workspace(_request(original), ctx)
    copied.mkdir()
    shutil.copytree(original / ".mindstella", copied / ".mindstella")
    # 実行
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(copied), ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (409, "duplicate")
    assert str(original.resolve()) in caught.value.detail
    assert fake_pi.patched == []
    assert [row["id"] for row in fake_pi.added] == [
        workspace_id_for(original.resolve()),
        workspaces.AGENT_FLOWS_SOURCE,
    ]


def test_create_workspace_moved_patch_failed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """行の変更が失敗すれば 502 で記録は削除しない。"""
    # 準備
    workspace_id, _before, after = _moved(allowed, ctx)

    def failing_patch(_port: int, _source_id: str, _changes: dict[str, object]) -> None:
        raise ProjectIndexError(None, "つながりません")

    monkeypatch.setattr(project_index, "patch_source", failing_patch)
    # 実行
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(after), ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (502, "source")
    assert (after / ".mindstella" / "config.yaml").is_file()
    assert state.read_launch(ctx.state_root, workspace_id) is not None


def test_create_workspace_rollback(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """配信元の登録に失敗したら、作った記録とこの依頼で書き込んだ README を削除する。"""
    folder = allowed / "家計簿"
    fake_pi.add_error = ProjectIndexError(None, "つながりません")
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (502, "source")
    workspace_id = workspace_id_for(folder)
    assert not (folder / ".mindstella").exists()
    assert not (folder / "README.md").exists()
    assert state.read_launch(ctx.state_root, workspace_id) is None
    assert workspace_id not in state.read_ids(ctx.state_root)


def test_create_workspace_rollback_keeps_user_readme(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """作成の前からあった利用者の README は、巻き戻しで削除しない。"""
    folder = allowed / "家計簿"
    folder.mkdir()
    (folder / "README.md").write_text("利用者のメモ\n", encoding="utf-8")
    fake_pi.add_error = ProjectIndexError(None, "つながりません")
    with pytest.raises(ApiError):
        workspaces.create_workspace(_request(folder), ctx)
    assert (folder / "README.md").read_text(encoding="utf-8") == "利用者のメモ\n"


@pytest.mark.parametrize(
    "has_key", [pytest.param(True, id="other-folder"), pytest.param(False, id="no-key")]
)
def test_create_workspace_folder_not_allowed(
    *,
    has_key: bool, tmp_path: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """許可するフォルダの外は 403 で、何も書き込まない。"""
    other = tmp_path / "other"
    other.mkdir()
    content: dict[str, object] = {"sources": []}
    if has_key:
        content["mindstella"] = {"allowed_dirs": [str(other)]}
    fake_pi.settings_path.write_text(yaml.safe_dump(content), encoding="utf-8")
    folder = tmp_path / "allowed" / "家計簿"
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (403, "folder")
    assert not folder.exists()
    assert not ctx.state_root.exists()


@pytest.mark.parametrize(
    ("folder_name", "file_name"),
    [pytest.param("docs", "memo.md", id="docs"), pytest.param("files", "memo.png", id="files")],
)
def test_create_workspace_root_folder_exists(
    folder_name: str,
    file_name: str,
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
) -> None:
    """記録が無く直下に docs/ か files/ があれば 409 で、何も書き込まない（異常系）。"""
    # 準備
    folder = allowed / "家計簿"
    (folder / folder_name).mkdir(parents=True)
    (folder / folder_name / file_name).write_text("利用者のファイル\n", encoding="utf-8")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (409, "root_folder")
    assert f"{folder_name}/" in caught.value.detail
    assert not (folder / ".mindstella").exists()
    assert not (folder / "README.md").exists()
    assert (folder / folder_name / file_name).read_text(encoding="utf-8") == "利用者のファイル\n"
    assert fake_pi.added == []
    assert not ctx.state_root.exists()


def _legacy_folder(allowed: Path, version: str) -> Path:
    """バージョン version の記録を持ち、設定に削除したキー playbooks を持つワークスペースのフォルダを作る。"""
    folder = allowed / "家計簿"
    records = folder / ".mindstella"
    (records / "docs").mkdir(parents=True)
    (records / "config.yaml").write_text(
        "summary: 家計簿\nplaybooks: [システム開発]\nlinks: []\n", encoding="utf-8"
    )
    (records / "mindstella-version.ini").write_text(f"{version}\n", encoding="utf-8")
    return folder


def test_create_workspace_migrated(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """前のバージョンの記録は移し替えて開き、報告を残す（正常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = _legacy_folder(allowed, "v0.13.0")
    # 実行
    status, body = workspaces.create_workspace(_request(folder), ctx)
    # 検証
    assert (status, body["result"]) == (200, "opened")
    assert as_dict(body["migration"])["from_version"] == "v0.13.0"
    config = as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8"))))
    assert "playbooks" not in config
    assert read_point.load_migration_report(folder, state_root=ctx.state_root) is not None
    # 配信の検知を起動しない台帳でも、移し替えた後に前回の中身（rebase_snapshot の書き出し）がある
    assert (ctx.state_root / "workspaces" / as_str(body["id"]) / "snapshot" / "docs").is_dir()


def test_create_workspace_newer(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    patch_plugin_version: PatchPluginVersion,
    snapshot_tree: SnapshotTree,
) -> None:
    """記録のバージョンが新しければ 409（異常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = _legacy_folder(allowed, "v9.0.0")
    before = snapshot_tree(folder)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (409, "version")
    assert snapshot_tree(folder) == before
    assert fake_pi.added == []


def test_create_workspace_migration_failed(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    patch_plugin_version: PatchPluginVersion,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """移し替えが失敗したら 422（異常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = _legacy_folder(allowed, "v0.13.0")

    def _fail(*_args: object, **_kwargs: object) -> None:
        """手順の失敗の例外を送出する。"""
        msg = "v0.14.0 の手順 1（call）: 手順が失敗しました"
        raise StepFailedError(msg)

    monkeypatch.setattr(migrator, "migrate", _fail)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (422, "migration")
    assert fake_pi.added == []


def test_ensure_agent_flows_source(fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """行が無ければ追加する（正常系）。"""
    # 実行
    workspaces.ensure_agent_flows_source(ctx, [Path("/w")])
    # 検証
    assert len(fake_pi.added) == 1
    row = fake_pi.added[0]
    assert row["id"] == "mindstella-agent-flows"
    assert as_str(row["config"]).endswith("/agent-flows/project-index.yaml")
    assert as_dict(row["scope"])["read"] == ["/w", "/w/**"]
    assert "write" not in as_dict(row["scope"])


def test_ensure_agent_flows_source_when_exists(fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """行があれば何も送信しない（正常系）。"""
    # 準備
    fake_pi.rows["mindstella-agent-flows"] = {"id": "mindstella-agent-flows", "config": [], "scope": {}}
    # 実行
    workspaces.ensure_agent_flows_source(ctx, [Path("/w")])
    # 検証
    assert fake_pi.added == []


def test_ensure_agent_flows_source_when_failed(
    fake_pi: FakeProjectIndex, ctx: FakeContext, caplog: pytest.LogCaptureFixture
) -> None:
    """追加できなくても止めずに記録する（正常系）。"""
    # 準備
    fake_pi.add_error = ProjectIndexError(None, "つながりません")
    # 実行
    with caplog.at_level(logging.WARNING):
        workspaces.ensure_agent_flows_source(ctx, [Path("/w")])
    # 検証
    assert "mindstella.agent_flows.register_failed" in caplog.text


def _write_rule_file(base: Path, name: str) -> Path:
    """取り込むファイルを作ってパスを返却する。"""
    path = base / name
    path.write_text("# 共通の決まり\n", encoding="utf-8")
    return path


def _bytes_or_none(path: Path) -> bytes | None:
    """ファイルの中身を返却する。無ければ None。"""
    return path.read_bytes() if path.exists() else None


def test_create_workspace_claude_md_imports(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, tmp_path: Path
) -> None:
    """作成の後に CLAUDE.local.md へ取り込みの行を記載する（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    first = _write_rule_file(tmp_path, "共通1.md")
    second = _write_rule_file(tmp_path, "共通2.md")
    # 実行
    status, body = workspaces.create_workspace(
        _request(folder, claude_md_imports=[str(first), str(second)]), ctx
    )
    # 検証
    assert (status, body["result"]) == (201, "created")
    assert (folder / "CLAUDE.local.md").read_text(encoding="utf-8") == f"@{first}\n@{second}\n"
    assert not (folder / "CLAUDE.md").exists()


def test_create_workspace_claude_md_imports_already_open(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, tmp_path: Path
) -> None:
    """既に開いていても無い行だけを先頭へ追加する（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    first = _write_rule_file(tmp_path, "共通1.md")
    second = _write_rule_file(tmp_path, "共通2.md")
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    (folder / "CLAUDE.local.md").write_text(f"@{first}\n# ローカルルール\n", encoding="utf-8")
    # 実行
    status, body = workspaces.create_workspace(
        _request(folder, mcp_config=None, claude_md_imports=[str(first), str(second)]), ctx
    )
    # 検証
    assert (status, body["result"]) == (200, "already_open")
    assert (folder / "CLAUDE.local.md").read_text(encoding="utf-8") == (
        f"@{second}\n@{first}\n# ローカルルール\n"
    )
    assert state.read_launch(ctx.state_root, as_str(created["id"])) == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[]
    )


def _prepare_new(folder: Path, ctx: FakeContext) -> None:
    """記録の無いフォルダのままにする。"""


def _prepare_open_with_rule(folder: Path, ctx: FakeContext) -> None:
    """ワークスペースを作り、直下に CLAUDE.local.md を書き込む。"""
    workspaces.create_workspace(_request(folder), ctx)
    (folder / "CLAUDE.local.md").write_bytes("# ローカルルール\r\n".encode())


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({}, id="omitted"),
        pytest.param({"claude_md_imports": []}, id="empty"),
    ],
)
@pytest.mark.parametrize(
    ("prepare", "expected"),
    [
        pytest.param(_prepare_new, None, id="new"),
        pytest.param(_prepare_open_with_rule, "# ローカルルール\r\n".encode(), id="already_open"),
    ],
)
def test_create_workspace_without_claude_md_imports(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    changes: dict[str, object],
    prepare: Callable[[Path, FakeContext], None],
    expected: bytes | None,
) -> None:
    """省略と空の並びでは CLAUDE.local.md に触れない（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    prepare(folder, ctx)
    # 実行
    workspaces.create_workspace(_request(folder, **changes), ctx)
    # 検証
    assert _bytes_or_none(folder / "CLAUDE.local.md") == expected


@pytest.mark.parametrize(
    ("imports", "status", "received"),
    [
        pytest.param("/a.md", 400, "/a.md", id="not_list"),
        pytest.param(["a.md"], 400, "a.md", id="relative"),
        pytest.param([1], 400, "1", id="not_string"),
        pytest.param(["/a b.md"], 400, "/a b.md", id="blank"),
        pytest.param(
            ["/nonexistent-mindstella/無いファイル.md"],
            422,
            "/nonexistent-mindstella/無いファイル.md",
            id="missing_file",
        ),
    ],
)
def test_create_workspace_claude_md_imports_invalid(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    imports: object,
    status: int,
    received: str,
) -> None:
    """受けられない指定は 400、無いファイルは 422 で何も書かない（異常系）。"""
    # 準備
    folder = allowed / "家計簿"
    # 実行
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder, claude_md_imports=imports), ctx)
    # 検証
    assert (caught.value.status, caught.value.stage) == (status, "claude_md_imports")
    assert received in caught.value.detail
    assert not (folder / ".mindstella").exists()
    assert not (folder / "CLAUDE.local.md").exists()
    assert state.read_launch(ctx.state_root, workspace_id_of(folder.resolve())) is None
    assert fake_pi.added == []
    assert state.read_ids(ctx.state_root) == []


def test_create_workspace_claude_md_imports_write_failed(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CLAUDE.local.md への書き込みに失敗したら 500 で、作った記録は残す（異常系）。"""
    # 準備
    folder = allowed / "家計簿"
    rule = _write_rule_file(tmp_path, "共通.md")

    def fail(*_args: object) -> list[str]:
        """書き込めない。"""
        msg = "書き込めません"
        raise OSError(msg)

    monkeypatch.setattr(workspace_rule, "update_local_rule_imports", fail)
    # 実行
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder, claude_md_imports=[str(rule)]), ctx)
    # 検証
    workspace_id = workspace_id_of(folder.resolve())
    assert (caught.value.status, caught.value.stage) == (500, "claude_md_imports")
    assert str(folder.resolve() / "CLAUDE.local.md") in caught.value.detail
    assert "もう一度" in caught.value.detail
    assert (folder / ".mindstella" / "config.yaml").is_file()
    assert state.read_launch(ctx.state_root, workspace_id) is not None
    assert state.read_ids(ctx.state_root) == [workspace_id]
    assert fake_pi.added[0]["id"] == workspace_id


def _no_rule(folder: Path) -> None:
    """直下に CLAUDE.local.md を作らない。"""


def _readable_rule(folder: Path) -> None:
    """直下に参照できる CLAUDE.local.md を作る。"""
    (folder / "CLAUDE.local.md").write_text("# ローカルルール\n", encoding="utf-8")


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_no_rule, id="no_local_rule"),
        pytest.param(_readable_rule, id="readable_local_rule"),
    ],
)
def test_check_claude_md_imports(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepare: Callable[[Path], None]
) -> None:
    """ファイルがあれば何も送出しない（正常系）。"""
    # 準備
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    _write_rule_file(home, "共通.md")
    other = _write_rule_file(tmp_path, "別.md")
    folder = tmp_path / "w"
    folder.mkdir()
    prepare(folder)
    # 実行
    workspaces.check_claude_md_imports(folder, ["~/共通.md", str(other)])
    # 検証（例外が出ない）


def _missing_file(base: Path, folder: Path) -> list[str]:
    """無いファイルのパスを返却する。"""
    return [str(base / "無い.md")]


def _folder_path(base: Path, folder: Path) -> list[str]:
    """フォルダのパスを返却する。"""
    target = base / "フォルダ"
    target.mkdir()
    return [str(target)]


def _unreadable_rule(base: Path, folder: Path) -> list[str]:
    """参照できるファイルのパスを返却し、直下に UTF-8 でない CLAUDE.local.md を作る。"""
    (folder / "CLAUDE.local.md").write_bytes(b"\xff\xfe\x00broken")
    return [str(_write_rule_file(base, "共通.md"))]


@pytest.mark.parametrize(
    "prepare",
    [
        pytest.param(_missing_file, id="missing_file"),
        pytest.param(_folder_path, id="folder"),
        pytest.param(_unreadable_rule, id="unreadable_local_rule"),
    ],
)
def test_check_claude_md_imports_error(
    tmp_path: Path, prepare: Callable[[Path, Path], list[str]]
) -> None:
    """無いファイルと参照できない CLAUDE.local.md は 422（異常系）。"""
    # 準備
    folder = tmp_path / "w"
    folder.mkdir()
    imports = prepare(tmp_path, folder)
    # 実行
    with pytest.raises(ApiError) as caught:
        workspaces.check_claude_md_imports(folder, imports)
    # 検証
    assert (caught.value.status, caught.value.stage) == (422, "claude_md_imports")


# 原本の、mindstella のリポジトリの作業ツリーからのパス
RULE_SOURCE = "plugins/mindstella/content/workspace-rules.md"


def _repository(base: Path, *, with_original: bool = True) -> Path:
    """原本を持つリポジトリのフォルダを作り、原本のパスを返却する。"""
    original = base / "ms" / RULE_SOURCE
    original.parent.mkdir(parents=True)
    if with_original:
        original.write_text("原本\n", encoding="utf-8")
    return original


def _link_or_text(path: Path) -> str | None:
    """リンクなら向き先、ファイルなら中身を返却する。無ければ None。"""
    if path.is_symlink():
        return str(path.readlink())
    return path.read_text(encoding="utf-8") if path.exists() else None


def _prepare_open(folder: Path, ctx: FakeContext) -> None:
    """ワークスペースを作り、CLAUDE.md を持たない状態にする。"""
    workspaces.create_workspace(_request(folder), ctx)


def _prepare_user_file(folder: Path, ctx: FakeContext) -> None:
    """直下に、利用者の CLAUDE.md を書き込む。"""
    folder.mkdir()
    (folder / "CLAUDE.md").write_text("利用者の文\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("prepare", "with_import", "with_original", "expected"),
    [
        pytest.param(_prepare_new, True, True, ("created", "{original}", "@{rule}\n"), id="created"),
        pytest.param(_prepare_open, False, True, ("already_open", "{original}", None), id="already_open"),
        pytest.param(_prepare_new, False, False, ("created", None, None), id="original_missing"),
        pytest.param(_prepare_user_file, False, True, ("created", "利用者の文\n", None), id="user_file"),
    ],
)
def test_create_workspace_when_rule_source_configured(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    tmp_path: Path,
    prepare: Callable[[Path, FakeContext], None],
    expected: tuple[str, str | None, str | None],
    *,
    with_import: bool,
    with_original: bool,
) -> None:
    """どの結果でも、直下の CLAUDE.md を原本へのリンクにし、配置できなくても作成を続ける（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    rule = _write_rule_file(tmp_path, "共通.md")
    original = _repository(tmp_path, with_original=with_original)
    prepare(folder, ctx)
    ctx.home = HomeSettings(None, release_on_limit=True, repository_path=str(tmp_path / "ms"))
    imports = {"claude_md_imports": [str(rule)]} if with_import else {}
    # 実行
    _status, body = workspaces.create_workspace(_request(folder, **imports), ctx)
    # 検証
    result, claude, local = expected
    assert body["result"] == result
    assert _link_or_text(folder / "CLAUDE.md") == (claude and claude.format(original=original))
    assert _link_or_text(folder / "CLAUDE.local.md") == (local and local.format(rule=rule))
    assert not any("rule" in key or "link" in key for key in body)


def test_create_workspace_when_migrated_with_rule_source(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    patch_plugin_version: PatchPluginVersion,
) -> None:
    """移し替えで CLAUDE.local.md へ改名した後に、CLAUDE.md を原本へのリンクにする（正常系）。"""
    # 準備
    patch_plugin_version("v0.14.0")
    folder = make_workspace(name="allowed/家計簿", raw_files={"mindstella-version.ini": "v0.14.0\n18\n"})
    (folder / "CLAUDE.md").write_text("# ワークスペースルール\n\n本文\n", encoding="utf-8")
    original = _repository(tmp_path)
    ctx.home = HomeSettings(None, release_on_limit=True, repository_path=str(tmp_path / "ms"))
    # 実行
    _status, body = workspaces.create_workspace(_request(folder), ctx)
    # 検証
    assert _link_or_text(folder / "CLAUDE.local.md") == "# ワークスペースルール\n\n本文\n"
    assert _link_or_text(folder / "CLAUDE.md") == str(original)
    assert as_dict(body["migration"])["kept_files"] == []


def test_create_workspace_rollback_failed(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """巻き戻しの削除に失敗しても 502 を返却し、記録する。"""
    folder = allowed / "家計簿"
    fake_pi.add_error = ProjectIndexError(500, "壊れています")

    def fail(*_args: object, **_kwargs: object) -> None:
        """削除できない。"""
        msg = "busy"
        raise OSError(msg)

    monkeypatch.setattr(workspaces.shutil, "rmtree", fail)
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert caught.value.status == 502
    assert str(folder.resolve() / ".mindstella") in caught.value.detail
    assert "mindstella.workspace.rollback_failed" in caplog.messages


def test_close_workspace(allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """配信元の行を outside_read: false にし、クローズ待ちにする。"""
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    _write_session(ctx, as_str(created["id"]))
    assert workspaces.close_workspace(as_str(created["id"]), ctx) == {"id": created["id"], "closed": True}
    assert fake_pi.patched == [(created["id"], {"outside_read": False})]
    session = state.read_session(ctx.state_root, as_str(created["id"]))
    assert session is not None
    assert session.close_pending is True
    assert state.read_launch(ctx.state_root, as_str(created["id"])) is not None


def test_close_workspace_session_running(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """MindStella のセッションが生きていれば 409 で、行を変えない。"""
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    _write_session(ctx, as_str(created["id"]), status="running", pane=f"{created['id']}:0.0")
    monkeypatch.setattr(sessions, "is_alive", ignoring_args(lambda: True))
    with pytest.raises(ApiError) as caught:
        workspaces.close_workspace(as_str(created["id"]), ctx)
    assert (caught.value.status, caught.value.stage) == (409, "session")
    assert fake_pi.patched == []


@pytest.mark.parametrize("status", ["stopping", "restarting"])
def test_close_workspace_when_in_progress(
    status: str, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """停止・再起動の途中は、生死を判定せずに 409 で、行と記録を変えない（異常系）。"""
    # 準備
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    workspace_id = as_str(created["id"])
    _write_session(ctx, workspace_id, status=status)
    before = state.read_session(ctx.state_root, workspace_id)
    checked: list[bool] = []
    monkeypatch.setattr(sessions, "is_alive", ignoring_args(lambda: checked.append(True) or False))
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.close_workspace(workspace_id, ctx)
    assert (caught.value.status, caught.value.stage) == (409, "session")
    assert status in caught.value.detail
    assert checked == []
    assert fake_pi.patched == []
    assert state.read_session(ctx.state_root, workspace_id) == before


def test_close_workspace_unknown(ctx: FakeContext) -> None:
    """ID の一覧に無いワークスペースは 404。"""
    with pytest.raises(ApiError) as caught:
        workspaces.close_workspace("mindstella-x-000000", ctx)
    assert caught.value.status == 404


def _closed(allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext) -> str:
    """クローズしたワークスペースを作り、ID を返却する。"""
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    fake_pi.rows[as_str(created["id"])]["outsideRead"] = False
    _write_session(ctx, as_str(created["id"]), close_pending=True)
    return as_str(created["id"])


def test_reopen_workspace(allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """クローズ済みなら行を戻してクローズ待ちを解く（正常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    # 実行
    result = workspaces.reopen_workspace(workspace_id, ctx)
    # 検証
    assert result == {"id": workspace_id, "reopened": True, "closed": False}
    assert fake_pi.patched == [(workspace_id, {"outside_read": True})]
    session = state.read_session(ctx.state_root, workspace_id)
    assert session is not None
    assert session.close_pending is False


def test_reopen_workspace_not_closed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """クローズしていなければクローズ待ちだけ解く（正常系）。"""
    # 準備
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    _write_session(ctx, as_str(created["id"]), close_pending=True)
    # 実行
    result = workspaces.reopen_workspace(as_str(created["id"]), ctx)
    # 検証
    assert result == {"id": created["id"], "reopened": False, "closed": False}
    assert fake_pi.patched == []
    session = state.read_session(ctx.state_root, as_str(created["id"]))
    assert session is not None
    assert session.close_pending is False


def test_reopen_workspace_error_when_unknown(fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """ID の一覧に無いワークスペースは 404（異常系）。"""
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.reopen_workspace("mindstella-x-000000", ctx)
    assert (caught.value.status, caught.value.stage) == (404, "workspace")


def test_reopen_workspace_error_when_row_missing(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """配信元の行が無いワークスペースは 404（異常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    del fake_pi.rows[workspace_id]
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.reopen_workspace(workspace_id, ctx)
    assert (caught.value.status, caught.value.stage) == (404, "workspace")


def test_reopen_workspace_error_when_patch_failed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """project-index の失敗は 502 で、クローズ待ちを解かない（異常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    fake_pi.patch_error = ProjectIndexError(500, "壊れた")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.reopen_workspace(workspace_id, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "source")
    session = state.read_session(ctx.state_root, workspace_id)
    assert session is not None
    assert session.close_pending is True


def test_delete_workspace(allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """クローズ済みなら行・状態・ID の一覧の行を削除する（正常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    # 実行
    result = workspaces.delete_workspace(workspace_id, ctx)
    # 検証
    assert result == {"id": workspace_id, "deleted": True}
    assert fake_pi.deleted == [workspace_id]
    assert isinstance(ctx.previews, FakePreviews)
    assert ctx.previews.stopped == [workspace_id]

    assert not state.workspace_dir(ctx.state_root, workspace_id).exists()
    assert workspace_id not in state.read_ids(ctx.state_root)
    assert (allowed / "家計簿" / ".mindstella" / "config.yaml").is_file()


def test_delete_workspace_source_row_missing(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """行が無ければ残りだけ削除する（正常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    del fake_pi.rows[workspace_id]
    # 実行
    result = workspaces.delete_workspace(workspace_id, ctx)
    # 検証
    assert result == {"id": workspace_id, "deleted": True}
    assert fake_pi.deleted == []
    assert not state.workspace_dir(ctx.state_root, workspace_id).exists()
    assert workspace_id not in state.read_ids(ctx.state_root)


def test_delete_workspace_error_when_unknown(fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """ID の一覧に無いワークスペースは 404（異常系）。"""
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.delete_workspace("mindstella-x-000000", ctx)
    assert (caught.value.status, caught.value.stage) == (404, "workspace")


def test_delete_workspace_error_when_not_closed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """クローズしていなければ 409 で、何も変えない（異常系）。"""
    # 準備
    _status, created = workspaces.create_workspace(_request(allowed / "家計簿"), ctx)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.delete_workspace(as_str(created["id"]), ctx)
    assert (caught.value.status, caught.value.stage) == (409, "not_closed")
    assert fake_pi.deleted == []
    assert created["id"] in state.read_ids(ctx.state_root)


def test_delete_workspace_error_when_source_failed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """project-index の失敗は 502 で、状態のフォルダを変えない（異常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    fake_pi.delete_error = ProjectIndexError(500, "壊れた")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.delete_workspace(workspace_id, ctx)
    assert (caught.value.status, caught.value.stage) == (502, "source")
    assert state.workspace_dir(ctx.state_root, workspace_id).exists()
    assert workspace_id in state.read_ids(ctx.state_root)


def test_delete_workspace_error_when_state_failed(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """状態のフォルダを削除できなければ 500 で、ID の一覧の行を残す（異常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)

    def fail(*_args: object) -> None:
        msg = "消せない"
        raise OSError(msg)

    monkeypatch.setattr(state, "delete_workspace_state", fail, raising=False)
    caplog.set_level(logging.ERROR)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.delete_workspace(workspace_id, ctx)
    assert (caught.value.status, caught.value.stage) == (500, "state")
    assert workspace_id in state.read_ids(ctx.state_root)
    assert "mindstella.workspace.delete_failed" in caplog.messages


def test_delete_workspace_concurrent(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """鍵を取った時点で ID の一覧に無ければ 404（異常系）。"""
    # 準備
    workspace_id = _closed(allowed, fake_pi, ctx)
    results: list[object] = []

    def delete() -> None:
        try:
            results.append(workspaces.delete_workspace(workspace_id, ctx))
        except ApiError as error:
            results.append((error.status, error.stage))

    threads = [threading.Thread(target=delete) for _ in range(2)]
    # 実行
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 検証
    assert sorted(results, key=str) == sorted(
        [{"id": workspace_id, "deleted": True}, (404, "workspace")], key=str
    )
    assert fake_pi.deleted == [workspace_id]


def _plugin_dir(base: Path, name: str) -> str:
    """プラグインの定義を持つフォルダを作り、絶対パスを返却する。"""
    folder = base / name
    manifest = folder / sessions.PLUGIN_MANIFEST
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps({"name": name}), encoding="utf-8")
    return str(folder)


def _updatable(
    allowed: Path, ctx: FakeContext, *, plugin_dirs: list[str] | None = None
) -> tuple[str, Path]:
    """書き換えられるワークスペースを作り、ID と記録のフォルダを返却する。"""
    ctx.write_lock = threading.Lock()
    body = _request(allowed / "家計簿", plugin_dirs=plugin_dirs or [])
    _status, created = workspaces.create_workspace(body, ctx)
    return as_str(created["id"]), allowed / "家計簿"


def _config(folder: Path) -> dict[str, object]:
    """記録のフォルダの config.yaml を読み込む。"""
    return as_dict(cast("object", yaml.safe_load((folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8"))))


def _launch_text(ctx: FakeContext, workspace_id: str) -> str | None:
    """launch.json の中身を読み込む。無ければ None。"""
    path = state.workspace_dir(ctx.state_root, workspace_id) / state.LAUNCH_FILE
    return path.read_text(encoding="utf-8") if path.exists() else None


def test_update_workspace(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """4 つの指定を書き換え、変わったキーを返却する（正常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    plugin = _plugin_dir(tmp_path, "aituber")
    new_flow = {"source": "aituber", "doc": "flow-2"}
    new_mcp: dict[str, object] = {"mcpServers": {"voice": {"command": "voice-mcp"}}}
    # 実行
    result = workspaces.update_workspace(
        workspace_id,
        {
            "settings": {"summary": "台本の作成"},
            "flow": new_flow,
            "mcp_config": new_mcp,
            "plugin_dirs": [plugin],
        },
        ctx,
    )
    # 検証
    assert result == {
        "id": workspace_id,
        "changed": ["summary", "flow", "mcp_config", "plugin_dirs"],
    }
    config = _config(folder)
    assert config["summary"] == "台本の作成"
    assert config["flow"] == new_flow
    assert state.read_launch(ctx.state_root, workspace_id) == LaunchOptions(
        mcp_config=new_mcp, plugin_dirs=[plugin]
    )


def test_update_workspace_keeps_other_launch_key(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """プラグインだけを引き渡すと、追加の MCP の記録を残す（正常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = (folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8")
    plugin = _plugin_dir(tmp_path, "aituber")
    # 実行
    result = workspaces.update_workspace(workspace_id, {"plugin_dirs": [plugin]}, ctx)
    # 検証
    assert result["changed"] == ["plugin_dirs"]
    assert state.read_launch(ctx.state_root, workspace_id) == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[plugin]
    )
    assert (folder / ".mindstella" / "config.yaml").read_text(encoding="utf-8") == before


def test_update_workspace_launch_record_missing(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """launch.json が無ければ、指定しなかった方を空にして作る（正常系）。"""
    # 準備
    workspace_id, _folder = _updatable(allowed, ctx)
    state.delete_launch(ctx.state_root, workspace_id)
    plugin = _plugin_dir(tmp_path, "aituber")
    # 実行
    result = workspaces.update_workspace(workspace_id, {"plugin_dirs": [plugin]}, ctx)
    # 検証
    assert result["changed"] == ["plugin_dirs"]
    assert state.read_launch(ctx.state_root, workspace_id) == LaunchOptions(
        mcp_config={"mcpServers": {}}, plugin_dirs=[plugin]
    )


def test_update_workspace_flow_removed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """flow: null は確認せずに flow を削除する（正常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    called: list[object] = []
    monkeypatch.setattr(
        workspaces,
        "check_flow",
        fake_like(workspaces.check_flow)(lambda pi_port, flow, folder: called.append((pi_port, flow, folder))),
    )
    # 実行
    result = workspaces.update_workspace(workspace_id, {"flow": None}, ctx)
    # 検証
    assert result["changed"] == ["flow"]
    assert called == []
    assert "flow" not in _config(folder)


def test_update_workspace_unchanged(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """同じ値は書き込まず、changed が空（正常系）。"""
    # 準備
    plugin = _plugin_dir(tmp_path, "aituber")
    workspace_id, folder = _updatable(allowed, ctx, plugin_dirs=[plugin])
    config_path = folder / ".mindstella" / "config.yaml"
    launch_path = state.workspace_dir(ctx.state_root, workspace_id) / state.LAUNCH_FILE
    summary = _config(folder)["summary"]
    times = (config_path.stat().st_mtime_ns, launch_path.stat().st_mtime_ns)
    # 実行
    result = workspaces.update_workspace(
        workspace_id, {"settings": {"summary": summary}, "plugin_dirs": [plugin]}, ctx
    )
    # 検証
    assert result == {"id": workspace_id, "changed": []}
    assert (config_path.stat().st_mtime_ns, launch_path.stat().st_mtime_ns) == times


@pytest.mark.parametrize(
    "body",
    [
        pytest.param({}, id="empty"),
        pytest.param({"title": "x"}, id="unknown_key"),
        pytest.param({"settings": {}}, id="empty_settings"),
        pytest.param({"flow": "x"}, id="flow_not_object"),
        pytest.param({"mcp_config": []}, id="mcp_config_not_object"),
        pytest.param({"plugin_dirs": "x"}, id="plugin_dirs_not_list"),
    ],
)
def test_update_workspace_error_when_body_invalid(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, body: dict[str, object]
) -> None:
    """指定が無い・知らないキー・空の settings・構造の違う値は 400（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)
    launch = _launch_text(ctx, workspace_id)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(workspace_id, body, ctx)
    assert (caught.value.status, caught.value.stage) == (400, "body")
    assert _config(folder) == before
    assert _launch_text(ctx, workspace_id) == launch


def test_update_workspace_error_when_unknown(fake_pi: FakeProjectIndex, ctx: FakeContext) -> None:
    """ID の一覧に無いワークスペースは 404（異常系）。"""
    # 準備
    ctx.write_lock = threading.Lock()
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace("mindstella-x-000000", {"flow": None}, ctx)
    assert (caught.value.status, caught.value.stage) == (404, "workspace")


def test_update_workspace_error_when_records_missing(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """配信元の行のフォルダに記録が無ければ 409（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    (folder / ".mindstella" / "config.yaml").unlink()
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(workspace_id, {"flow": None}, ctx)
    assert (caught.value.status, caught.value.stage) == (409, "records")


def test_update_workspace_error_when_plugin_dir_unreadable(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """読み込めないプラグインのフォルダは 422 で、ほかの指定も書き込まない（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)
    launch = _launch_text(ctx, workspace_id)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id,
            {"settings": {"summary": "台本の作成"}, "plugin_dirs": [str(tmp_path / "無い")]},
            ctx,
        )
    assert (caught.value.status, caught.value.stage) == (422, "plugin_dirs")
    assert _config(folder) == before
    assert _launch_text(ctx, workspace_id) == launch


def test_update_workspace_error_when_settings_invalid(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """スキーマに合わない設定は 422 で、何も書き込まない（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)
    launch = _launch_text(ctx, workspace_id)
    plugin = _plugin_dir(tmp_path, "aituber")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id, {"settings": {"summary": ""}, "plugin_dirs": [plugin]}, ctx
        )
    assert (caught.value.status, caught.value.stage) == (422, "settings")
    assert re.search(r"^config\.yaml: summary", caught.value.detail, re.MULTILINE)
    assert _config(folder) == before
    assert _launch_text(ctx, workspace_id) == launch


def test_update_workspace_error_when_flow_unreadable(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """参照できない進め方の文書は 422 で、何も書き込まない（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)

    def _unreadable(*_args: object) -> None:
        raise ApiError(422, "flow", "進め方の文書を参照できません")

    monkeypatch.setattr(workspaces, "check_flow", _unreadable)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id, {"flow": {"source": "aituber", "doc": "無い"}}, ctx
        )
    assert (caught.value.status, caught.value.stage) == (422, "flow")
    assert _config(folder) == before


def test_update_workspace_error_when_launch_write_failed(
    tmp_path: Path,
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """launch.json を書き込めなければ config.yaml を戻して 500（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)
    plugin = _plugin_dir(tmp_path, "aituber")

    def _broken(*_args: object) -> None:
        msg = "書けません"
        raise OSError(msg)

    monkeypatch.setattr(state, "write_launch", _broken)
    # 実行・検証
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id, {"settings": {"summary": "台本の作成"}, "plugin_dirs": [plugin]}, ctx
        )
    assert (caught.value.status, caught.value.stage) == (500, "write")
    assert _config(folder) == before
    assert any(record.message == "mindstella.workspace.update_failed" for record in caplog.records)


def test_update_workspace_error_when_config_write_failed(
    tmp_path: Path,
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """config.yaml を書き込めなければ 500 で、launch.json を書き込まない（異常系）。"""
    # 準備
    workspace_id, _folder = _updatable(allowed, ctx)
    launch = _launch_text(ctx, workspace_id)
    plugin = _plugin_dir(tmp_path, "aituber")

    def _broken(*_args: object) -> list[str]:
        msg = "書けません"
        raise OSError(msg)

    monkeypatch.setattr(settings_update, "save_settings", _broken)
    # 実行・検証
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id, {"settings": {"summary": "台本の作成"}, "plugin_dirs": [plugin]}, ctx
        )
    assert (caught.value.status, caught.value.stage) == (500, "write")
    assert _launch_text(ctx, workspace_id) == launch
    assert any(record.message == "mindstella.workspace.update_failed" for record in caplog.records)


def test_update_workspace_error_when_rollback_failed(
    tmp_path: Path,
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """戻しも失敗したら、戻したかを偽にして 500（異常系）。"""
    # 準備
    workspace_id, _folder = _updatable(allowed, ctx)
    plugin = _plugin_dir(tmp_path, "aituber")
    real_save = settings_update.save_settings
    calls: list[int] = []

    def _first_only(workspace: Workspace, settings: Settings) -> list[str]:
        calls.append(1)
        # 1 回目（書き換え）は通し、2 回目（戻し）で失敗する
        if len(calls) == 1:
            return real_save(workspace, settings)
        msg = "戻せません"
        raise OSError(msg)

    def _broken(*_args: object) -> None:
        msg = "書けません"
        raise OSError(msg)

    monkeypatch.setattr(settings_update, "save_settings", _first_only)
    monkeypatch.setattr(state, "write_launch", _broken)
    # 実行・検証
    with caplog.at_level(logging.ERROR), pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id, {"settings": {"summary": "台本の作成"}, "plugin_dirs": [plugin]}, ctx
        )
    assert (caught.value.status, caught.value.stage) == (500, "write")
    failed = [r for r in caplog.records if r.message == "mindstella.workspace.update_failed"]
    assert failed
    assert getattr(failed[-1], "config_restored", None) is False


def _stale_schema(folder: Path) -> None:
    """スキーマの複製の docs.schema.json を別の中身にする。"""
    (folder / ".mindstella" / "schemas" / "docs.schema.json").write_text("{}\n", encoding="utf-8")


def test_create_workspace_schema_reloaded(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """スキーマの複製を書き直し、行を送信しないときは全ての配信元を再読み込みさせる（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    workspaces.create_workspace(_request(folder), ctx)
    _stale_schema(folder)
    fake_pi.added.clear()
    # 実行
    status, body = workspaces.create_workspace(_request(folder), ctx)
    # 検証
    assert (status, body["result"], body["migration"]) == (200, "already_open", None)
    assert fake_pi.reloads == 1
    assert (fake_pi.added, fake_pi.patched) == ([], [])


def test_create_workspace_schema_rewritten_row_added(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """行を追加するときは再読み込みを重ねて送信しない（正常系）。"""
    # 準備
    folder = allowed / "家計簿"
    _status, created = workspaces.create_workspace(_request(folder), ctx)
    _stale_schema(folder)
    del fake_pi.rows[as_str(created["id"])]
    fake_pi.added.clear()
    # 実行
    status, body = workspaces.create_workspace(_request(folder), ctx)
    # 検証
    assert (status, body["result"]) == (200, "opened")
    assert len(fake_pi.added) == 1
    assert fake_pi.reloads == 0


def test_create_workspace_schema_reload_failed(
    allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """再読み込みに失敗したら 502（異常系）。"""
    # 準備
    folder = allowed / "家計簿"
    workspaces.create_workspace(_request(folder), ctx)
    _stale_schema(folder)
    fake_pi.reload_error = ProjectIndexError(500, "読み直せません")
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder), ctx)
    assert (caught.value.status, caught.value.stage) == (502, "source")
    assert (folder / ".mindstella" / "config.yaml").is_file()


# 状態の取得のテストのワークスペースの ID
STATUS_ID = "mindstella-家計簿-3f2a9c"

# セッションの管理が返却する MindStella のセッション
RUNNING_SESSION = {
    "id": "S-0123456789ab",
    "status": "running",
    "responding": False,
    "pending_write": False,
    "pane": f"{STATUS_ID}:0.0",
    "last_error": None,
}


def _status_folder(tmp_path: Path, name: str, workspace_id: str) -> Path:
    """題名を持つ記録のフォルダを作る。"""
    folder = tmp_path / name
    (folder / ".mindstella").mkdir(parents=True)
    (folder / ".mindstella" / "config.yaml").write_text(
        yaml.safe_dump(
            {"id": workspace_id, "title": f"{name}の題名", "summary": name}, allow_unicode=True
        ),
        encoding="utf-8",
    )
    return folder


def _write_rows(settings_path: Path, rows: list[tuple[str, Path, bool]]) -> None:
    """グローバルの設定のファイルに配信元の行（ID・フォルダ・outside_read）を書き込む。"""
    settings_path.write_text(
        yaml.safe_dump(
            {
                "sources": [
                    {
                        "id": workspace_id,
                        "config": [f"{folder}/.mindstella/dev-docs.yaml"],
                        "outside_read": outside_read,
                    }
                    for workspace_id, folder, outside_read in rows
                ]
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )


def _snapshot(*roots: Path) -> dict[str, bytes]:
    """フォルダの下の全てのファイルの中身。"""
    return {
        str(path): path.read_bytes()
        for root in roots
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def status_ctx(tmp_path: Path) -> FakeContext:
    """グローバルの設定のファイルの場所を持つ、起点が引き渡す値。"""
    return FakeContext(
        state_root=tmp_path / "state", settings_file=tmp_path / "settings.yaml", previews=FakePreviews()
    )


@pytest.fixture
def listed_sessions(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """セッションの管理の一覧の代わりに返却する値（テストが close_pending を書き換える）。"""
    body: dict[str, object] = {"sessions": [RUNNING_SESSION], "close_pending": False, "specified_account": None}
    monkeypatch.setattr(sessions, "list_sessions", ignoring_args(lambda: dict(body)))
    return body


@pytest.fixture
def status_workspace(tmp_path: Path, status_ctx: FakeContext) -> Path:
    """ID の一覧・開いている配信元の行・記録・launch.json がそろったワークスペースのフォルダ。"""
    folder = _status_folder(tmp_path, "家計簿", STATUS_ID)
    state.add_id(status_ctx.state_root, STATUS_ID)
    state.write_launch(
        status_ctx.state_root, STATUS_ID, LaunchOptions(mcp_config=None, plugin_dirs=[])
    )
    _write_rows(status_ctx.settings_file, [(STATUS_ID, folder, True)])
    return folder


def test_workspace_status(
    status_workspace: Path,
    status_ctx: FakeContext,
    listed_sessions: dict[str, object],
    tmp_path: Path,
) -> None:
    """ワークスペースとセッションの状態をまとめて書き換えない（正常系）。"""
    # 準備
    before = _snapshot(tmp_path)
    # 実行
    body = workspaces.workspace_status(STATUS_ID, status_ctx)
    # 検証
    assert body["id"] == STATUS_ID
    assert body["status"] == "active"
    assert body["closed"] is False
    assert body["title"] == "家計簿の題名"
    assert body["url"] == PREVIEW_URL
    assert body["sessions"] == [RUNNING_SESSION]
    assert body["close_pending"] is False
    assert body["launch_options_recorded"] is True
    assert body["warnings"] == []
    assert _snapshot(tmp_path) == before


@pytest.mark.parametrize(
    ("outside_read", "close_pending", "expected"),
    [
        pytest.param(False, False, "closed", id="closed"),
        pytest.param(True, True, "stopped", id="stopped"),
        pytest.param(True, False, "active", id="active"),
    ],
)
def test_workspace_status_by_state(
    *,
    outside_read: bool,
    close_pending: bool,
    expected: str,
    status_workspace: Path,
    status_ctx: FakeContext,
    listed_sessions: dict[str, object],
) -> None:
    """closed と close_pending からワークスペースの状態を決める（正常系）。"""
    # 準備
    _write_rows(status_ctx.settings_file, [(STATUS_ID, status_workspace, outside_read)])
    listed_sessions["close_pending"] = close_pending
    # 実行
    body = workspaces.workspace_status(STATUS_ID, status_ctx)
    # 検証
    assert body["status"] == expected


def test_workspace_status_without_launch(
    status_workspace: Path, status_ctx: FakeContext, listed_sessions: dict[str, object]
) -> None:
    """launch.json が無ければ偽で、中身を返却しない（正常系）。"""
    # 準備
    state.delete_launch(status_ctx.state_root, STATUS_ID)
    # 実行
    body = workspaces.workspace_status(STATUS_ID, status_ctx)
    # 検証
    assert body["launch_options_recorded"] is False
    assert "mcp_config" not in body
    assert "plugin_dirs" not in body
    assert state.read_launch(status_ctx.state_root, STATUS_ID) is None


def _break_records(folder: Path, settings_file: Path, case: str) -> None:
    """記録・グローバルの設定のファイル・変更履歴のどれかを参照できなくする。"""
    if case == "records-missing":
        shutil.rmtree(folder / ".mindstella")
    elif case == "settings-broken":
        settings_file.write_text("sources: [", encoding="utf-8")
    elif case == "config-broken":
        (folder / ".mindstella" / "config.yaml").write_text("title: [", encoding="utf-8")
    else:
        (folder / ".mindstella" / "history.yaml").write_text("items: []\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("case", "stage", "detail_part", "expected"),
    [
        pytest.param(
            "records-missing",
            "records",
            "家計簿",
            {
                "status": "active",
                "closed": False,
                "unseen_ai_posts": None,
                "awaiting_user_posts": None,
                "updated": None,
            },
            id="records-missing",
        ),
        pytest.param(
            "settings-broken",
            "settings",
            "settings.yaml",
            {
                "status": None,
                "closed": None,
                "unseen_ai_posts": None,
                "awaiting_user_posts": None,
                "updated": None,
            },
            id="settings-broken",
        ),
        pytest.param(
            "history-mismatch",
            "records",
            "history.yaml",
            {
                "status": "active",
                "closed": False,
                "unseen_ai_posts": None,
                "awaiting_user_posts": None,
                "updated": None,
            },
            id="history-mismatch",
        ),
        pytest.param(
            "config-broken",
            "records",
            "config.yaml",
            {"status": "active", "title": None, "unseen_ai_posts": 0, "awaiting_user_posts": 0},
            id="config-broken",
        ),
    ],
)
def test_workspace_status_warnings(
    case: str,
    stage: str,
    detail_part: str,
    expected: dict[str, object],
    status_workspace: Path,
    status_ctx: FakeContext,
    listed_sessions: dict[str, object],
) -> None:
    """記録か設定を参照できなければ警告を付ける（異常系）。"""
    # 準備
    _break_records(status_workspace, status_ctx.settings_file, case)
    # 実行
    body = workspaces.workspace_status(STATUS_ID, status_ctx)
    # 検証
    assert [warning["stage"] for warning in as_dicts(body["warnings"])] == [stage]
    assert detail_part in as_str(as_dicts(body["warnings"])[0]["detail"])
    assert {key: body[key] for key in expected} == expected
    assert body["sessions"] == [RUNNING_SESSION]


def test_workspace_status_unknown(status_ctx: FakeContext) -> None:
    """ID の一覧に無ければ 404（異常系）。"""
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.workspace_status("mindstella-無い-000000", status_ctx)
    assert (caught.value.status, caught.value.stage) == (404, "workspace")


@pytest.fixture
def listed_workspaces(tmp_path: Path, status_ctx: FakeContext) -> None:
    """ID の一覧に 4 つ（開いている 2 つ・クローズ済み 1 つ・配信元の行が無い 1 つ）を書き込む。"""
    folders = {
        name: _status_folder(tmp_path, name, f"mindstella-{name}-000000")
        for name in ("a", "b", "c", "d")
    }
    for name in ("a", "b", "c", "d"):
        state.add_id(status_ctx.state_root, f"mindstella-{name}-000000")
    _write_rows(
        status_ctx.settings_file,
        [
            ("mindstella-a-000000", folders["a"], True),
            ("mindstella-b-000000", folders["b"], False),
            ("mindstella-c-000000", folders["c"], True),
        ],
    )


@pytest.mark.parametrize(
    ("include_closed", "expected"),
    [
        pytest.param(
            False,
            [("mindstella-a-000000", False), ("mindstella-c-000000", False)],
            id="open-only",
        ),
        pytest.param(
            True,
            [
                ("mindstella-a-000000", False),
                ("mindstella-b-000000", True),
                ("mindstella-c-000000", False),
            ],
            id="include-closed",
        ),
    ],
)
def test_list_workspaces(
    *,
    include_closed: bool,
    expected: list[tuple[str, bool]],
    listed_workspaces: None,
    status_ctx: FakeContext,
) -> None:
    """クローズ済みを除くか含める（正常系）。"""
    # 実行
    body = workspaces.list_workspaces(status_ctx, include_closed=include_closed)
    # 検証
    assert [(entry["id"], entry["closed"]) for entry in as_dicts(body["workspaces"])] == expected
    assert as_dicts(body["workspaces"])[0]["title"] == "aの題名"
    assert as_dicts(body["workspaces"])[0]["url"] == PREVIEW_URL
    assert body["warnings"] == []


def test_list_workspaces_settings_unreadable(status_ctx: FakeContext) -> None:
    """設定を参照できなければ空と警告（異常系）。"""
    # 準備
    state.add_id(status_ctx.state_root, STATUS_ID)
    # 実行
    body = workspaces.list_workspaces(status_ctx, include_closed=False)
    # 検証
    assert body["workspaces"] == []
    assert [warning["stage"] for warning in as_dicts(body["warnings"])] == ["settings"]


def test_create_workspace_system_prompt_files(
    tmp_path: Path,
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """追加のシステムプロンプトを展開した絶対パスで記録する（正常系）。"""
    # 準備
    home = tmp_path / "home"
    home.mkdir()
    (home / "p.md").write_text("追加の指示", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    folder = allowed / "家計簿"
    # 実行
    status, body = workspaces.create_workspace(_request(folder, system_prompt_files=["~/p.md"]), ctx)
    # 検証
    assert (status, body["result"]) == (201, "created")
    launch = state.read_launch(ctx.state_root, as_str(body["id"]))
    assert launch is not None
    assert launch.system_prompt_files == [f"{home}/p.md"]


@pytest.mark.parametrize(
    ("files", "status", "stage"),
    [
        pytest.param("/p.md", 400, "body", id="string"),
        pytest.param(["p.md"], 400, "body", id="relative"),
        pytest.param(["/nonexistent/p.md"], 422, "system_prompt_files", id="missing_file"),
    ],
)
def test_create_workspace_system_prompt_files_error(
    allowed: Path,
    fake_pi: FakeProjectIndex,
    ctx: FakeContext,
    files: object,
    status: int,
    stage: str,
) -> None:
    """追加のシステムプロンプトの指定の誤りは何も記載しない（異常系）。"""
    # 準備
    folder = allowed / "家計簿"
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.create_workspace(_request(folder, system_prompt_files=files), ctx)
    assert (caught.value.status, caught.value.stage) == (status, stage)
    assert not (folder / ".mindstella").exists()
    assert state.read_launch(ctx.state_root, workspace_id_of(folder.resolve())) is None
    assert fake_pi.added == []


def test_update_workspace_system_prompt_files(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """追加のシステムプロンプトだけを書き換え、ほかの記録を残す（正常系）。"""
    # 準備
    workspace_id, _folder = _updatable(allowed, ctx)
    path = state.workspace_dir(ctx.state_root, workspace_id) / state.LAUNCH_FILE
    path.write_text(json.dumps({"mcp_config": MCP_CONFIG, "plugin_dirs": []}), encoding="utf-8")
    prompt = tmp_path / "p.md"
    prompt.write_text("追加の指示", encoding="utf-8")
    # 実行
    result = workspaces.update_workspace(workspace_id, {"system_prompt_files": [str(prompt)]}, ctx)
    # 検証
    assert result["changed"] == ["system_prompt_files"]
    assert state.read_launch(ctx.state_root, workspace_id) == LaunchOptions(
        mcp_config=MCP_CONFIG, plugin_dirs=[], system_prompt_files=[str(prompt)]
    )


def test_update_workspace_error_when_system_prompt_file_missing(
    tmp_path: Path, allowed: Path, fake_pi: FakeProjectIndex, ctx: FakeContext
) -> None:
    """参照できない追加のシステムプロンプトは 422 で、ほかの指定も記載しない（異常系）。"""
    # 準備
    workspace_id, folder = _updatable(allowed, ctx)
    before = _config(folder)
    launch = _launch_text(ctx, workspace_id)
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        workspaces.update_workspace(
            workspace_id,
            {"settings": {"summary": "台本の作成"}, "system_prompt_files": [str(tmp_path / "無い.md")]},
            ctx,
        )
    assert (caught.value.status, caught.value.stage) == (422, "system_prompt_files")
    assert _config(folder) == before
    assert _launch_text(ctx, workspace_id) == launch
