"""dialog_allowance.py（許可の一覧との照合と、通知に記載する内容）の単体テスト。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from allowlist_helpers import invalid, item, valid
from mindstella.features.dialogs import dialog_allowance
from mindstella.features.dialogs.dialog_guard import CallTargets, GuardScope, TargetPath
from mindstella.features.dialogs.dialog_judge import AllowedPart, JudgeFailure, Judgement
from mindstella.features.dialogs.dialog_records import (
    AllowlistMatched,
    AllowlistNotice,
    MatchedOperation,
)

if TYPE_CHECKING:
    from mindstella.features.allowlist.allowlist import AllowedOperation

LIST_PATH = Path("/config/allowed-operations.yaml")
NO_TARGETS = CallTargets(paths=(), resolved=True)


@dataclass(frozen=True)
class _World:
    """ワークスペースと、一覧の場所にするフォルダがある一時フォルダ。"""

    root: Path

    def path(self, text: str) -> str:
        """`{ws}`・`{out}`・`{other}`・`{home}` を、一時フォルダのパスに置き換える。"""
        names = {"ws": "home/ws", "out": "home/shared", "other": "home/private", "home": "home"}
        return text.format(**{name: self.root / path for name, path in names.items()})

    @property
    def scope(self) -> GuardScope:
        """判定の基準。"""
        return GuardScope(workspace=Path(self.path("{ws}")), home=Path(self.path("{home}")), temp_folders=())

    def operation(self, place: str = "{out}") -> AllowedOperation:
        """場所を指定した項目を作る。"""
        return item(1, "共有の設定の編集", self.path(place))

    def judgement(
        self, *targets: str, allowed: tuple[tuple[str, tuple[str, ...], str], ...] = ()
    ) -> Judgement:
        """安全とした判断の結果を作る。"""
        return Judgement(
            verdict="safe",
            reason="理由",
            targets=tuple(self.path(target) for target in targets),
            all_targets_resolved=True,
            allowed=tuple(
                AllowedPart(id=name, targets=tuple(map(self.path, paths)), folder=self.path(folder))
                for name, paths, folder in allowed
            ),
        )


@pytest.fixture
def world(tmp_path: Path) -> _World:
    """ワークスペース・共有のフォルダ・対象外のフォルダと、対象外のフォルダを指すリンクを作る。"""
    created = _World(tmp_path.resolve())
    for name in ("{ws}", "{out}", "{other}"):
        Path(created.path(name)).mkdir(parents=True)
    Path(created.path("{out}/link")).symlink_to(created.path("{other}"))
    Path(created.path("{home}/alias")).symlink_to(created.path("{out}"))
    return created


ID = "AO-00000001"


@pytest.mark.parametrize(
    ("targets", "allowed", "place"),
    [
        pytest.param(("{out}/a",), ((ID, ("{out}/a",), "{ws}"),), "{out}", id="target"),
        pytest.param((), ((ID, (), "{out}"),), "{out}", id="folder"),
        pytest.param((), ((ID, (), "{out}/sub/"),), "{out}", id="sub-folder"),
        pytest.param(("{ws}/a",), ((ID, (), "{out}"),), "{out}", id="with-workspace"),
        pytest.param(("{out}/a",), ((ID, ("{out}/./a",), "/"),), "{home}/alias", id="linked-place"),
        pytest.param(("{ws}/a",), (), "{out}", id="no-allowed"),
    ],
)
def test_judgement_rejection(
    world: _World, targets: tuple[str, ...], allowed: tuple[tuple[str, tuple[str, ...], str], ...], place: str
) -> None:
    """一覧の場所の中にある部分と、残りの範囲の中の対象を許可する（正常系）。"""
    # 準備
    operations = [world.operation(place)]
    # 実行
    result = dialog_allowance.judgement_rejection(
        world.judgement(*targets, allowed=allowed), NO_TARGETS, world.scope, given=operations, current=operations
    )
    # 検証
    assert result is None


@pytest.mark.parametrize(
    ("targets", "allowed", "expected"),
    [
        pytest.param((), (("AO-00000009", (), "{out}"),), "一覧に無い", id="unknown-id"),
        pytest.param(("{other}/a",), ((ID, ("{other}/a",), "{out}"),), "場所の外", id="target-outside"),
        pytest.param(("{out}/link/a",), ((ID, ("{out}/link/a",), "{out}"),), "場所の外", id="linked-outside"),
        pytest.param((), ((ID, (), "{other}"),), "場所の外", id="folder-outside"),
        pytest.param((), ((ID, (), "shared"),), "絶対パス", id="folder-relative"),
        pytest.param((), ((ID, (), ""),), "絶対パス", id="folder-empty"),
        pytest.param(("a",), ((ID, ("a",), "{out}"),), "絶対パス", id="target-relative"),
        pytest.param(("{home}",), ((ID, ("{home}",), "{out}"),), "重要なパス", id="critical"),
        pytest.param((), ((ID, ("{ws}",), "{out}"),), "重要なパス", id="critical-only-allowed"),
        pytest.param(("{out}/a", "{other}/b"), ((ID, ("{out}/a",), "{ws}"),), "外にある", id="rest-outside"),
    ],
)
def test_judgement_rejection_when_not_matched(
    world: _World, targets: tuple[str, ...], allowed: tuple[tuple[str, tuple[str, ...], str], ...], expected: str
) -> None:
    """照合できない部分が 1 つでもあれば、理由を返却する（正常系）。"""
    # 準備
    operations = [world.operation()]
    # 実行
    result = dialog_allowance.judgement_rejection(
        world.judgement(*targets, allowed=allowed), NO_TARGETS, world.scope, given=operations, current=operations
    )
    # 検証
    assert expected in (result or "")


@pytest.mark.parametrize("change", ["removed", "operation", "places"])
def test_judgement_rejection_when_list_changed(world: _World, change: str) -> None:
    """判断の途中に変わった項目では許可しない（正常系）。"""
    # 準備
    given = world.operation()
    current = {
        "removed": [],
        "operation": [item(1, "別の操作", world.path("{out}"))],
        "places": [item(1, "共有の設定の編集", world.path("{out}"), "/work")],
    }[change]
    judgement = world.judgement(allowed=((ID, (), "{out}"),))
    # 実行
    result = dialog_allowance.judgement_rejection(
        judgement, NO_TARGETS, world.scope, given=[given], current=current
    )
    # 検証
    assert result is not None


@pytest.mark.parametrize(
    ("path", "resolved", "allowed", "expected"),
    [
        pytest.param("{other}/a", True, (), "外にある", id="outside"),
        pytest.param("{out}/a", True, ("{out}/a",), None, id="covered"),
        pytest.param("{home}", True, ("{home}",), "重要なパス", id="critical"),
        pytest.param(None, False, (), "確認できない", id="unresolved"),
    ],
)
def test_judgement_rejection_when_mechanical(
    world: _World, path: str | None, resolved: bool, allowed: tuple[str, ...], expected: str | None  # noqa: FBT001
) -> None:
    """機械的に特定した対象も、返却された対象と同じく判定する（正常系）。"""
    # 準備
    paths = tuple(TargetPath(path=world.path(text), kind="delete") for text in filter(None, [path]))
    operations = [world.operation()]
    judgement = world.judgement(allowed=((ID, allowed, "{out}"),))
    # 実行
    result = dialog_allowance.judgement_rejection(
        judgement, CallTargets(paths=paths, resolved=resolved), world.scope, given=operations, current=operations
    )
    # 検証
    assert (result is None) is (expected is None)
    assert (expected or "") in (result or "")


def test_matched_notice(world: _World) -> None:
    """該当した項目を、重なりを除いて返却する（正常系）。"""
    # 準備
    judgement = world.judgement(allowed=((ID, (), "{out}"), (ID, ("{out}/a",), "{out}")))
    # 実行
    result = dialog_allowance.matched_notice(judgement, [item(2, "別の操作"), world.operation()])
    # 検証
    assert result == AllowlistNotice(
        type="matched",
        matched=AllowlistMatched(operations=(MatchedOperation(id=ID, operation="共有の設定の編集"),)),
    )


def test_matched_notice_when_none(world: _World) -> None:
    """該当が無ければ None（正常系）。"""
    # 実行・検証
    assert dialog_allowance.matched_notice(world.judgement(), [world.operation()]) is None


def test_confirmation_notice(world: _World) -> None:
    """判断を取得でき、対象を特定できた操作では、追加の方法を示す（正常系）。"""
    # 実行
    result = dialog_allowance.confirmation_notice(
        world.judgement("{other}/a"), valid(), NO_TARGETS, world.scope
    )
    # 検証
    assert result == AllowlistNotice(type="addable")


@pytest.mark.parametrize(
    ("kind", "is_invalid", "expected"),
    [
        pytest.param("failure", False, None, id="failure"),
        pytest.param("failure", True, None, id="failure-invalid"),
        pytest.param("unresolved", False, None, id="unresolved"),
        pytest.param("unresolved", True, "file_invalid", id="unresolved-invalid"),
        pytest.param("critical", False, None, id="critical"),
        pytest.param("mechanical", False, None, id="critical-mechanical"),
        pytest.param("outside", True, "file_invalid", id="invalid"),
    ],
)
def test_confirmation_notice_when_not_addable(
    world: _World, kind: str, is_invalid: bool, expected: str | None  # noqa: FBT001
) -> None:
    """追加しても許可されない場合と、一覧を使用できない場合を分ける（正常系）。"""
    # 準備
    outside = world.judgement("{other}/a")
    outcome = {
        "failure": JudgeFailure(reason="時間切れ"),
        "unresolved": Judgement(
            verdict="unknown", reason="理由", targets=(), all_targets_resolved=False, allowed=()
        ),
        "critical": world.judgement("{home}"),
    }.get(kind, outside)
    targets = {
        "mechanical": CallTargets(paths=(TargetPath(path=world.path("{ws}"), kind="write"),), resolved=True)
    }.get(kind, NO_TARGETS)
    # 実行
    result = dialog_allowance.confirmation_notice(
        outcome, invalid() if is_invalid else valid(), targets, world.scope
    )
    # 検証
    assert (None if result is None else result.type) == expected


def _matched(count: int, operation: str = "a") -> AllowlistNotice:
    """該当した項目の記載を作る。"""
    operations = tuple(MatchedOperation(id=f"AO-{number}", operation=operation) for number in range(1, count + 1))
    return AllowlistNotice(type="matched", matched=AllowlistMatched(operations=operations))


@pytest.mark.parametrize(
    ("notice", "expected"),
    [
        pytest.param(None, (), id="none"),
        pytest.param(_matched(1), ("許可の一覧: AO-1（a）",), id="one"),
        pytest.param(
            _matched(5),
            ("許可の一覧: AO-1（a）", "許可の一覧: AO-2（a）", "許可の一覧: AO-3（a） ほか 2 件"),
            id="five",
        ),
        pytest.param(_matched(1, "あ" * 101), (f"許可の一覧: AO-1（{'あ' * 99}…）",), id="long"),
        pytest.param(
            AllowlistNotice(type="addable"),
            ("以後も許可する場合: 会話で「この操作を許可の一覧に追加して」と指示してください",),
            id="addable",
        ),
        pytest.param(
            AllowlistNotice(type="file_invalid"),
            ("許可の一覧を使用できません: /config/allowed-operations.yaml を修正してください",),
            id="invalid",
        ),
    ],
)
def test_notice_lines(notice: AllowlistNotice | None, expected: tuple[str, ...]) -> None:
    """記載の種類ごとの行を返却する（正常系）。"""
    # 実行・検証
    assert dialog_allowance.notice_lines(notice, LIST_PATH) == expected


def test_notice_lines_when_long_path() -> None:
    """長いパスを省略する（正常系）。"""
    # 実行
    lines = dialog_allowance.notice_lines(AllowlistNotice(type="file_invalid"), Path(f"/{'a' * 300}"))
    # 検証
    assert f"/{'a' * 198}… を" in lines[0]
