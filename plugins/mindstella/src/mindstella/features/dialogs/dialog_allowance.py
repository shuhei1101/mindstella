"""救助エージェントが許可の一覧に該当すると判断した部分を、一覧と照合し、通知に記載する内容を決める。

一覧の読み込みは、常駐サーバーの起動の処理が指定する関数に任せる。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from mindstella.features.dialogs.dialog_guard import CallTargets, GuardScope
    from mindstella.features.dialogs.dialog_judge import JudgeFailure, Judgement
    from mindstella.features.dialogs.dialog_records import AllowlistNotice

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
    raise NotImplementedError


def matched_notice(judgement: Judgement, given: Sequence[OperationView]) -> AllowlistNotice | None:
    """許可した通知に記載する、該当した項目を返却する。該当が無ければ None。"""
    raise NotImplementedError


def confirmation_notice(
    outcome: Judgement | JudgeFailure, allowlist: AllowlistView, targets: CallTargets, scope: GuardScope
) -> AllowlistNotice | None:
    """確認を求める通知に記載する、追加の方法か書式の誤りを返却する。どちらも記載しない場合は None。"""
    raise NotImplementedError


def notice_lines(notice: AllowlistNotice | None, path: Path) -> tuple[str, ...]:
    """通知の本文に加える、許可の一覧についての行を返却する。`path` は一覧のファイル。"""
    raise NotImplementedError
