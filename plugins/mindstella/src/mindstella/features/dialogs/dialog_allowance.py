"""救助エージェントが許可の一覧に該当すると判断した部分を、一覧と照合し、通知に記載する内容を決める。

一覧の読み込みは、常駐サーバーの起動の処理が指定する関数に任せる。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, assert_never

from mindstella.features.dialogs.dialog_guard import (
    CallTargets,
    GuardScope,
    TargetPath,
    is_critical_path,
    is_in_scope,
    target_rejection,
)
from mindstella.features.dialogs.dialog_judge import Judgement
from mindstella.features.dialogs.dialog_records import (
    AllowlistMatched,
    AllowlistNotice,
    MatchedOperation,
)
from mindstella.integrations.notify import fit_line
from mindstella.shared.path_scope import normalized_path

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    from mindstella.features.dialogs.dialog_guard import TargetKind
    from mindstella.features.dialogs.dialog_judge import AllowedPart, JudgeFailure

# 通知に記載する項目の件数・許可する操作の文字数・ファイルのパスの文字数の上限
SHOWN_OPERATIONS = 3
SHOWN_OPERATION_CHARS = 100
SHOWN_PATH_CHARS = 200


class PlaceView(Protocol):
    """照合に使用する、許可の一覧の場所の値。"""

    @property
    def path(self) -> str:
        """フォルダの絶対パス。"""
        ...


class OperationView(Protocol):
    """判断の材料と照合に使用する、許可の一覧の項目の値。"""

    @property
    def id(self) -> str:
        """項目の ID。"""
        ...

    @property
    def operation(self) -> str:
        """許可する操作。"""
        ...

    @property
    def places(self) -> Sequence[PlaceView]:
        """操作を許可する場所。"""
        ...

    @property
    def reason(self) -> str:
        """利用者が許可した理由。"""
        ...

    @property
    def added_on(self) -> str:
        """追加日。"""
        ...


class AllowlistView(Protocol):
    """確認画面への対応が、許可の一覧に求める値。"""

    @property
    def operations(self) -> Sequence[OperationView]:
        """項目。書式が誤っている場合は空。"""
        ...

    @property
    def error(self) -> str | None:
        """誤っている箇所と理由。使用できる場合は None。"""
        ...


# 今の許可の一覧を読み込む関数（例外を送出しない）
type LoadAllowlist = Callable[[], AllowlistView]


def judgement_rejection(
    judgement: Judgement,
    targets: CallTargets,
    scope: GuardScope,
    *,
    given: Sequence[OperationView],
    current: Sequence[OperationView],
) -> str | None:
    """対象と、一覧に該当した部分のどれかを許可できなければ、理由を返却する。

    `given` は救助エージェントに指定した項目、`current` は判断の後に読み込み直した項目。
    """
    # 重要なパスは、一覧より先に全ての対象で判定する
    critical = _critical_path(judgement, targets, scope)
    if critical is not None:
        return f"対象が重要なパスに該当する: {critical}"
    kinds: dict[str, TargetKind] = {normalized_path(item.path): item.kind for item in targets.paths}
    for part in judgement.allowed:
        reason = _part_rejection(part, kinds, scope, given=given, current=current)
        if reason is not None:
            return reason
    if not targets.resolved and not judgement.targets:
        return "削除の対象を確認できない"
    # 一覧で許可した対象を除いた残りに、一覧が無い場合と同じ判定を適用する
    covered = {normalized_path(path) for part in judgement.allowed for path in part.targets}
    rest = tuple(path for path in judgement.targets if normalized_path(path) not in covered)
    left = tuple(item for item in targets.paths if normalized_path(item.path) not in covered)
    return target_rejection(rest, CallTargets(paths=left, resolved=True), scope)


def matched_notice(judgement: Judgement, given: Sequence[OperationView]) -> AllowlistNotice | None:
    """許可した通知に記載する、該当した項目を返却する。該当が無ければ None。"""
    operations = {operation.id: operation.operation for operation in given}
    # 同じ項目に該当した部分が複数ある場合は、1 件にまとめる
    matched = dict.fromkeys(part.id for part in judgement.allowed if part.id in operations)
    if not matched:
        return None
    return AllowlistNotice(
        type="matched",
        matched=AllowlistMatched(
            operations=tuple(MatchedOperation(id=name, operation=operations[name]) for name in matched)
        ),
    )


def confirmation_notice(
    outcome: Judgement | JudgeFailure, allowlist: AllowlistView, targets: CallTargets, scope: GuardScope
) -> AllowlistNotice | None:
    """確認を求める通知に記載する、追加の方法か書式の誤りを返却する。どちらも記載しない場合は None。"""
    # 判断を取得できない: 一覧に追加すると許可されるかが分からない
    if not isinstance(outcome, Judgement):
        return None
    if allowlist.error is not None:
        return AllowlistNotice(type="file_invalid")
    # 対象を特定できない操作と重要なパスは、一覧に追加しても許可しない
    if not outcome.all_targets_resolved or _critical_path(outcome, targets, scope) is not None:
        return None
    return AllowlistNotice(type="addable")


def notice_lines(notice: AllowlistNotice | None, path: Path) -> tuple[str, ...]:
    """通知の本文に加える、許可の一覧についての行を返却する。`path` は一覧のファイル。"""
    if notice is None:
        return ()
    match notice.type:
        case "matched":
            operations = () if notice.matched is None else notice.matched.operations
            lines = [
                f"許可の一覧: {item.id}（{fit_line(item.operation, SHOWN_OPERATION_CHARS)}）"
                for item in operations[:SHOWN_OPERATIONS]
            ]
            if len(operations) > SHOWN_OPERATIONS:
                lines[-1] += f" ほか {len(operations) - SHOWN_OPERATIONS} 件"
            return tuple(lines)
        case "addable":
            return ("以後も許可する場合: 会話で「この操作を許可の一覧に追加して」と指示してください",)
        case "file_invalid":
            shown = fit_line(str(path), SHOWN_PATH_CHARS)
            return (f"許可の一覧を使用できません: {shown} を修正してください",)
        case _:
            assert_never(notice.type)


def _critical_path(judgement: Judgement, targets: CallTargets, scope: GuardScope) -> str | None:
    """救助エージェントが返却した対象と、機械的に特定した対象のうち、重要なパスに該当するものを返却する。"""

    def paths() -> Iterator[str]:
        """全ての対象のパスを返却する。"""
        yield from judgement.targets
        yield from (item.path for item in targets.paths)
        for part in judgement.allowed:
            yield from part.targets

    # 絶対パスでない対象は、この後の判定で断る
    return next((path for path in paths() if os.path.isabs(path) and is_critical_path(path, scope)), None)


def _part_rejection(
    part: AllowedPart,
    kinds: dict[str, TargetKind],
    scope: GuardScope,
    *,
    given: Sequence[OperationView],
    current: Sequence[OperationView],
) -> str | None:
    """一覧に該当した部分 1 つを、項目の場所と照合する。許可できなければ、理由を返却する。"""
    operation = _operation_by_id(given, part.id)
    if operation is None:
        return f"許可の一覧に無い項目: {part.id}"
    latest = _operation_by_id(current, part.id)
    if latest is None or _content_of(latest) != _content_of(operation):
        return f"判断の途中に、許可の一覧の項目が変更された: {part.id}"
    # 対象のファイルを持たない部分は、実行するフォルダで判定する
    places = [
        TargetPath(path=path, kind=kinds.get(normalized_path(path), "unknown")) for path in part.targets
    ] or [TargetPath(path=part.folder, kind="write")]
    for place in places:
        if not os.path.isabs(place.path):
            return f"許可の一覧に該当した部分が絶対パスではない: {place.path}"
        if not _is_in_places(place, operation, scope):
            return f"許可の一覧の項目 {part.id} の場所の外にある: {place.path}"
    return None


def _is_in_places(target: TargetPath, operation: OperationView, scope: GuardScope) -> bool:
    """対象が、シンボリックリンクを解決しても、項目の場所のどれかの中にあるかを返却する。"""
    return any(
        is_in_scope(target, GuardScope(workspace=Path(place.path), home=scope.home, temp_folders=()))
        for place in operation.places
    )


def _operation_by_id(operations: Sequence[OperationView], operation_id: str) -> OperationView | None:
    """ID の項目を返却する。無ければ None。"""
    return next((operation for operation in operations if operation.id == operation_id), None)


def _content_of(operation: OperationView) -> tuple[str, frozenset[str]]:
    """許可の範囲を決める、操作と場所を返却する。"""
    return operation.operation, frozenset(place.path for place in operation.places)
