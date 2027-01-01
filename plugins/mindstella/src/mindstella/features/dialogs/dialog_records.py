"""許可の確認画面についての判断の進み具合（`permission-dialog.json`）を、型を付けて読み書きする。

画面とプロセスは扱わない。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Literal, cast

from mindstella.shared import state
from mindstella.shared.store import as_dict, as_dicts, as_int, as_list, as_str

if TYPE_CHECKING:
    from pathlib import Path

# 判断の進み具合
DialogStatus = Literal["judging", "selected", "confirmation_requested"]


@dataclass(frozen=True, slots=True, kw_only=True)
class DialogId:
    """確認画面の識別。全ての値が同じなら、同じ確認画面とする。"""

    fingerprint: str
    # 一致する呼び出しの ID（文字列の順）
    tool_use_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class JudgeProcess:
    """救助エージェントのプロセス。"""

    # PID（プロセスグループの ID を兼ねる）
    pid: int
    pid_started_at: str


@dataclass(frozen=True, slots=True, kw_only=True)
class MatchedOperation:
    """許可の根拠にした、許可の一覧の項目。"""

    id: str
    operation: str


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowlistMatched:
    """許可した通知に記載する項目。"""

    # 1 件以上
    operations: tuple[MatchedOperation, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class AllowlistNotice:
    """通知に記載する、許可の一覧についての内容。"""

    # 該当した項目・追加の方法・書式の誤り
    type: Literal["matched", "addable", "file_invalid"]
    # type が matched の場合のみ持つ
    matched: AllowlistMatched | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DialogNotice:
    """利用者への通知。"""

    operation: str
    # 許可した理由か、確認を求める理由
    reason: str
    # 送信を終えたか
    finished: bool
    # 許可の一覧についての記載（無ければ None）
    allowlist: AllowlistNotice | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class DialogRecord:
    """確認画面の記録。"""

    # MindStella のセッションの ID
    session: str
    dialog: DialogId
    status: DialogStatus
    # judging の間のプロセス
    judge: JudgeProcess | None = None
    # selected・confirmation_requested の間の通知
    notice: DialogNotice | None = None


def read_dialog_record(root: Path, workspace_id: str) -> DialogRecord | None:
    """`permission-dialog.json` を読み込む。無ければ None。"""
    return _record_of(state.read_permission_dialog(root, workspace_id))


def write_dialog_record(root: Path, workspace_id: str, record: DialogRecord) -> None:
    """前の記録によらず、記録を書き込む。"""
    state.update_permission_dialog(root, workspace_id, lambda _data: asdict(record))


def change_dialog_record(
    root: Path, workspace_id: str, expected: DialogRecord, updated: DialogRecord | None
) -> bool:
    """今の記録が同じ画面のものである場合のみ、書き換えるか、None なら削除する。書き換えたかを返却する。"""
    changed = False

    def change(data: dict[str, object] | None) -> dict[str, object] | None:
        """同じ画面の記録なら置き換え、違えば今の中身を返却する。"""
        nonlocal changed
        latest = _record_of(data)
        if latest is None or (latest.session, latest.dialog) != (expected.session, expected.dialog):
            return data
        changed = True
        return None if updated is None else asdict(updated)

    state.update_permission_dialog(root, workspace_id, change)
    return changed


def _record_of(data: dict[str, object] | None) -> DialogRecord | None:
    """`permission-dialog.json` の辞書を記録にする。"""
    if data is None:
        return None
    dialog = as_dict(data["dialog"])
    judge, notice = data.get("judge"), data.get("notice")
    return DialogRecord(
        session=as_str(data["session"]),
        dialog=DialogId(
            fingerprint=as_str(dialog["fingerprint"]),
            tool_use_ids=tuple(as_str(value) for value in as_list(dialog["tool_use_ids"])),
        ),
        # 書き込むのはこのモジュールのみで、値は進み具合のどれかになる
        status=cast("DialogStatus", data["status"]),
        judge=None if judge is None else _judge_of(as_dict(judge)),
        notice=None if notice is None else _notice_of(as_dict(notice)),
    )


def _judge_of(data: dict[str, object]) -> JudgeProcess:
    """`judge` の辞書をプロセスにする。"""
    return JudgeProcess(pid=as_int(data["pid"]), pid_started_at=as_str(data["pid_started_at"]))


def _notice_of(data: dict[str, object]) -> DialogNotice:
    """`notice` の辞書を通知にする。"""
    return DialogNotice(
        operation=as_str(data["operation"]),
        reason=as_str(data["reason"]),
        finished=data["finished"] is True,
        allowlist=None if data.get("allowlist") is None else _allowlist_of(as_dict(data["allowlist"])),
    )


def _allowlist_of(data: dict[str, object]) -> AllowlistNotice:
    """`allowlist` の辞書を、許可の一覧についての記載にする。"""
    matched = data.get("matched")
    return AllowlistNotice(
        # 書き込むのはこのモジュールのみで、値は種類のどれかになる
        type=cast('Literal["matched", "addable", "file_invalid"]', data["type"]),
        matched=None
        if matched is None
        else AllowlistMatched(
            operations=tuple(
                MatchedOperation(id=as_str(row["id"]), operation=as_str(row["operation"]))
                for row in as_dicts(as_dict(matched)["operations"])
            )
        ),
    )
