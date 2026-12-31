"""account_usage.py（使用中のアカウントの利用枠）の単体テスト。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from context_fixtures import FakeContext
from mindstella.features.sessions import account_usage
from mindstella.features.sessions.usage_watch import BalancerUnavailableError
from mindstella.shared import state
from mindstella.shared.errors import ApiError
from mindstella.shared.state import SessionState

if TYPE_CHECKING:
    from pathlib import Path

WORKSPACE = "ws-1"

FIVE_HOUR = {"utilization": 24.0, "resetsAt": "2026-12-31T20:00:00Z"}
SEVEN_DAY = {"utilization": 27, "resetsAt": None}


def _context(tmp_path: Path, **changes: object) -> FakeContext:
    """アカウント A を使用中のセッションを持つ文脈を作る。"""
    session = SessionState(
        session="S-1",
        status="running",
        started_at="2026-12-31T05:00:00+00:00",
        balancer_account="A",
    )
    state.add_id(tmp_path, WORKSPACE)
    state.update_session(tmp_path, WORKSPACE, lambda _current: session.replace(**changes))
    return FakeContext(state_root=tmp_path)


def _rows(_url: str) -> list[dict[str, object]]:
    """A・B の行を返却する。"""
    return [
        {"account": "B", "fiveHour": {"utilization": 99.0, "resetsAt": None}, "sevenDay": None},
        {"account": "A", "fiveHour": FIVE_HOUR, "sevenDay": SEVEN_DAY},
    ]


def _not_called(url: str) -> list[dict[str, object]]:
    """呼ばれない。"""
    msg = f"問い合わせないテストです: {url}"
    raise AssertionError(msg)


@pytest.mark.parametrize(
    "status", [pytest.param("running", id="running"), pytest.param("restarting", id="restarting")]
)
def test_screen_account_usage(tmp_path: Path, status: str) -> None:
    """使用中のアカウントの 2 つの利用枠のみを返却する（正常系）。"""
    # 実行
    result = account_usage.screen_account_usage(
        WORKSPACE, _context(tmp_path, status=status), fetch=_rows
    )
    # 検証
    assert result == {
        "five_hour": {"used_percentage": 24.0, "resets_at": "2026-12-31T20:00:00Z"},
        "seven_day": {"used_percentage": 27.0, "resets_at": None},
    }


def test_screen_account_usage_when_account_not_listed(tmp_path: Path) -> None:
    """一覧に使用中のアカウントが無ければ、どちらも None（正常系）。"""
    # 実行
    result = account_usage.screen_account_usage(
        WORKSPACE, _context(tmp_path, balancer_account="C"), fetch=_rows
    )
    # 検証
    assert result == {"five_hour": None, "seven_day": None}


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"balancer_account": None}, id="no_account"),
        pytest.param({"status": "stopped"}, id="stopped"),
    ],
)
def test_screen_account_usage_when_no_target(tmp_path: Path, changes: dict[str, object]) -> None:
    """対象のアカウントが無ければ、問い合わせない（正常系）。"""
    # 実行
    result = account_usage.screen_account_usage(
        WORKSPACE, _context(tmp_path, **changes), fetch=_not_called
    )
    # 検証
    assert result == {"five_hour": None, "seven_day": None}


def test_screen_account_usage_when_no_session(tmp_path: Path) -> None:
    """セッションが無ければ、問い合わせない（正常系）。"""
    # 実行
    result = account_usage.screen_account_usage(
        WORKSPACE, FakeContext(state_root=tmp_path), fetch=_not_called
    )
    # 検証
    assert result == {"five_hour": None, "seven_day": None}


def _unavailable(_url: str) -> list[dict[str, object]]:
    """claude-balancer へ接続できない。"""
    msg = "接続できません"
    raise BalancerUnavailableError(msg)


def test_screen_account_usage_when_unavailable(tmp_path: Path) -> None:
    """取得できなければ、理由を持つ 502 にする（異常系）。"""
    # 準備
    ctx = _context(tmp_path)
    # 実行・検証
    with pytest.raises(ApiError, match="接続できません") as caught:
        account_usage.screen_account_usage(WORKSPACE, ctx, fetch=_unavailable)
    assert caught.value.status == 502


@pytest.mark.parametrize(
    ("row", "expected"),
    [
        pytest.param(
            {"fiveHour": FIVE_HOUR},
            {"used_percentage": 24.0, "resets_at": "2026-12-31T20:00:00Z"},
            id="value",
        ),
        pytest.param(
            {"fiveHour": {"utilization": 0}}, {"used_percentage": 0.0, "resets_at": None}, id="zero"
        ),
        pytest.param({"fiveHour": None}, None, id="null"),
        pytest.param({}, None, id="missing"),
        pytest.param({"fiveHour": {"utilization": None}}, None, id="no_utilization"),
    ],
)
def test_window_values(row: dict[str, object], expected: dict[str, object] | None) -> None:
    """値の無い利用枠を 0% にせず、None にする（正常系）。"""
    # 実行・検証
    assert account_usage.window_values(row, "fiveHour") == expected
