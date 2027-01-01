"""wiring.py（機能が定義した関数の型と契約への、ほかの機能の実装の割り当て）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING, override

import pytest

from context_fixtures import FakeContext
from fakes import fake_like, ignoring_args
from mindstella.features import favorites
from mindstella.features.checks.types import CommentTarget
from mindstella.features.migration import migrator
from mindstella.features.sessions import sessions
from mindstella.features.sessions.claude_input.claude_input import InputTargets
from mindstella.features.sessions.claude_input.response_records import (
    BackgroundTask,
    ResponseRecord,
    write_response_record,
)
from mindstella.integrations.claude_code.claude_pane import InputTarget
from mindstella.server import wiring
from mindstella.shared import store, versions
from mindstella.shared.errors import ApiError, SchemaMismatchError, WorkspaceNewerError
from mindstella.shared.state import LaunchOptions, SessionState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fixture_types import (
        MakeComment,
        MakeItem,
        MakeWorkspace,
        WriteComments,
    )
    from mindstella.features.sessions.claude_input.response_state import InputOutcome

WORKSPACE_ID = "mindstella-x-1"

SESSION = SessionState(
    session="S-0123456789ab", status="running", started_at="2026-11-15T00:00:00+00:00"
)


def _target(cwd: Path) -> InputTarget:
    """ペイン %3 のセッションの宛先を作る。"""
    return InputTarget(
        socket="/tmp/tmux-1000/default",
        pane="%3",
        config_dir=cwd,
        cwd=cwd,
        claude_pid=100,
        claude_started_at="start",
    )


class _FixedTargets(InputTargets):
    """どのワークスペースにも同じ宛先を返却し、決めた結果で入力する台帳。"""

    def __init__(self, target: InputTarget | str | None, outcome: InputOutcome) -> None:
        """返却する宛先と入力の結果を持つ。"""
        super().__init__()
        self._fixed = target
        self._outcome: InputOutcome = outcome
        # 入力した文
        self.texts: list[str] = []

    @override
    def target_of(self, root: Path) -> InputTarget | str | None:
        """持っている宛先を返却する。"""
        return self._fixed

    @override
    def enter_text(self, root: Path, text: str) -> InputOutcome:
        """入力した文を記録し、決めた結果を返却する。"""
        self.texts.append(text)
        return self._outcome


def test_load_comment_targets(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """レビュー中のコメントの ID と向けた項目を返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", target="D-1"))
    # 実行
    targets = wiring.load_comment_targets(root)
    # 検証
    assert targets == [CommentTarget(place="C-1", target="D-1")]


def test_load_comment_targets_when_broken(make_workspace: MakeWorkspace) -> None:
    """スキーマに合わなければ例外を送出する（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"comments.yaml": "seq: 1\n"})
    # 実行・検証
    with pytest.raises(SchemaMismatchError):
        wiring.load_comment_targets(root)


def test_load_draft_targets(make_workspace: MakeWorkspace, make_item: MakeItem) -> None:
    """下書きの位置と向けた項目を返却する（正常系）。"""
    # 準備
    root = make_workspace(
        make_item("D-1"),
        raw_files={
            "drafts.yaml": (
                "items:\n  - thread: TH-1\n    body: 返信\n    updated: '2026-10-01T00:00:00+00:00'\n"
                "  - target: D-1\n    body: 本文\n    updated: '2026-10-01T00:00:00+00:00'\n"
            )
        },
    )
    # 実行
    targets = wiring.load_draft_targets(root)
    # 検証
    assert targets == [
        CommentTarget(place="items[0]", target=None),
        CommentTarget(place="items[1]", target="D-1"),
    ]


def test_find_referrers(
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    make_comment: MakeComment,
    write_comments: WriteComments,
) -> None:
    """項目に向けたレビュー中のコメントを含めて返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    write_comments(root, make_comment("C-1", target="D-1"))
    # 実行
    lines = wiring.find_referrers(store.load_workspace(root), "D-1")
    # 検証
    assert lines == ["comments.yaml: C-1: target"]


@pytest.mark.parametrize(
    ("registered", "expected"),
    [pytest.param(True, True, id="registered"), pytest.param(False, False, id="not_registered")],
)
def test_remove_favorite(
    make_workspace: MakeWorkspace, make_item: MakeItem, *, registered: bool, expected: bool
) -> None:
    """お気に入りから除外し、登録があったかを返却する（正常系）。"""
    # 準備
    root = make_workspace(make_item("D-1"))
    favorites.set_favorite(root, item_id="D-1", favorite=registered)
    # 実行
    removed = wiring.remove_favorite(root, "D-1")
    # 検証
    assert removed is expected
    assert favorites.load_favorites(root) == []


@pytest.mark.parametrize(
    ("record", "expected"),
    [
        pytest.param(None, False, id="no_record"),
        pytest.param(
            ResponseRecord(
                session=SESSION.session, last_end=None, background_tasks=(), session_crons=()
            ),
            False,
            id="no_tasks",
        ),
        pytest.param(
            ResponseRecord(
                session=SESSION.session,
                last_end=None,
                background_tasks=(
                    BackgroundTask(id="b1", name="調査", started_at="2026-11-15T00:00:00+00:00"),
                ),
                session_crons=(),
            ),
            True,
            id="running",
        ),
    ],
)
def test_has_background_work(
    tmp_path: Path, record: ResponseRecord | None, *, expected: bool
) -> None:
    """応答の記録にバックグラウンドタスクがあるかを返却する（正常系）。"""
    # 準備
    write_response_record(tmp_path, WORKSPACE_ID, record)
    # 実行
    result = wiring.has_background_work(tmp_path, WORKSPACE_ID, SESSION)
    # 検証
    assert result is expected


@pytest.mark.parametrize("outcome", ["delivered", "unconfirmed"])
def test_notice_entry(tmp_path: Path, outcome: InputOutcome) -> None:
    """文を入力できれば理由を返却しない（正常系）。"""
    # 準備
    targets = _FixedTargets(_target(tmp_path), outcome)
    # 実行
    reason = wiring.notice_entry(targets)(tmp_path, "通知")
    # 検証
    assert reason is None
    assert targets.texts == ["通知"]


@pytest.mark.parametrize(
    "target", [pytest.param(None, id="none"), pytest.param("blocked", id="blocked")]
)
def test_notice_entry_when_no_target(tmp_path: Path, target: str | None) -> None:
    """宛先が無いか貼れない状態なら、入力せず理由も返却しない（正常系）。"""
    # 準備
    targets = _FixedTargets(target, "delivered")
    # 実行
    reason = wiring.notice_entry(targets)(tmp_path, "通知")
    # 検証
    assert reason is None
    assert targets.texts == []


def test_notice_entry_when_failed(tmp_path: Path) -> None:
    """入力できなければ、ペインの ID と結果を返却する（異常系）。"""
    # 準備
    targets = _FixedTargets(_target(tmp_path), "failed")
    # 実行
    reason = wiring.notice_entry(targets)(tmp_path, "通知")
    # 検証
    assert reason == "%3（failed）"


def test_migrate(
    tmp_path: Path,
    make_workspace: MakeWorkspace,
    make_item: MakeItem,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """適用する手順が無ければ、前回の中身を作り直さない（正常系）。"""
    # 準備
    version = versions.read_plugin_version()
    recorded = f"{version}\n{migrator.count_steps(version)}\n"
    root = make_workspace(make_item("D-1"), raw_files={"mindstella-version.ini": recorded})
    rebased: list[Path] = []
    monkeypatch.setattr(
        wiring,
        "rebase_snapshot",
        fake_like(wiring.rebase_snapshot)(lambda root, state_root: rebased.append(root)),
    )
    # 実行
    outcome = wiring.MigrationGateway(tmp_path / "state").migrate(root)
    # 検証
    assert outcome.steps == []
    assert rebased == []


def test_migrate_when_newer(tmp_path: Path, make_workspace: MakeWorkspace) -> None:
    """プラグインより新しいバージョンの記録は移し替えない（異常系）。"""
    # 準備
    root = make_workspace(raw_files={"mindstella-version.ini": "v99.0.0\n0\n"})
    # 実行・検証
    with pytest.raises(WorkspaceNewerError):
        wiring.MigrationGateway(tmp_path / "state").migrate(root)


def test_validate_options(tmp_path: Path) -> None:
    """確認した起動の指定を返却する（正常系）。"""
    # 準備
    gateway = wiring.SessionGateway(FakeContext(state_root=tmp_path))
    # 実行
    options = gateway.validate_options({"mcpServers": {}}, [], [])
    # 検証
    assert options == LaunchOptions(mcp_config={"mcpServers": {}}, plugin_dirs=[])


def test_validate_options_when_invalid(tmp_path: Path) -> None:
    """構造が違えば 422 の例外を送出する（異常系）。"""
    # 準備
    gateway = wiring.SessionGateway(FakeContext(state_root=tmp_path))
    # 実行・検証
    with pytest.raises(ApiError) as caught:
        gateway.validate_options({}, "並びでない", [])
    assert caught.value.status == 422


def test_is_alive(tmp_path: Path) -> None:
    """セッションの記録が無ければ偽を返却する（正常系）。"""
    # 準備
    gateway = wiring.SessionGateway(FakeContext(state_root=tmp_path))
    # 実行・検証
    assert gateway.is_alive(WORKSPACE_ID) is False


def test_is_alive_when_crashed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """落ちていれば、落ちたことを通知する（異常系）。"""
    # 準備
    ctx = FakeContext(state_root=tmp_path)
    notified: list[tuple[object, str, str]] = []

    def _notify(context: object, workspace_id: str, reason: str) -> None:
        """通知の引数を記録する。"""
        notified.append((context, workspace_id, reason))

    def _crashed(*_args: object, on_crashed: Callable[[], object]) -> bool:
        """落ちていることにする。"""
        on_crashed()
        return False

    monkeypatch.setattr(sessions, "is_alive", _crashed)
    monkeypatch.setattr(sessions, "notify_stopped", _notify)
    # 実行
    alive = wiring.SessionGateway(ctx).is_alive(WORKSPACE_ID)
    # 検証
    assert alive is False
    assert notified == [(ctx, WORKSPACE_ID, "crashed")]


def test_list_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """セッションの管理が返却した状態をそのまま返却する（正常系）。"""
    # 準備
    listed: dict[str, object] = {"sessions": [], "close_pending": False}
    monkeypatch.setattr(sessions, "list_sessions", ignoring_args(lambda: listed))
    # 実行
    body = wiring.SessionGateway(FakeContext(state_root=tmp_path)).list_sessions(WORKSPACE_ID)
    # 検証
    assert body == {"sessions": [], "close_pending": False}
