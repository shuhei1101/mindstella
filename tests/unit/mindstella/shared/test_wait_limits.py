"""wait_limits.py（待ちの上限の既定値・検証・入れ子の計算）の単体テスト。"""

from __future__ import annotations

import urllib.error

import pytest

from mindstella.shared import wait_limits
from mindstella.shared.wait_limits import WaitLimitError
from wait_helpers import set_defaults, set_waits


def test_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    """指定が無ければ既定値にし、外側は内側から計算した値との長い方にする（正常系）。"""
    # 準備
    set_defaults(monkeypatch, waits={"tmux.command": 20.0, "claude_balancer.release": 120.0})
    # 実行
    result = wait_limits.resolve({})
    # 検証
    assert result["tmux.command"] == 20.0
    assert result["claude_balancer.release"] == 120.0
    assert result["claude_input.stall"] == 90.0
    assert result["mdmark.commit_check"] == 30.0


@pytest.mark.parametrize(
    ("inner", "outer", "expected"),
    [
        pytest.param({"claude_input.confirm": 30}, "claude_input.stall", 120.0, id="stall"),
        pytest.param({"session.exit": 600}, "claude_balancer.release", 900.0, id="release"),
        pytest.param({"mdmark.text_check": 600}, "mdmark.commit_check", 915.0, id="commit_check"),
    ],
)
def test_resolve_when_inner_extended(inner: dict[str, object], outer: str, expected: float) -> None:
    """内側を延長すると、外側も延びる（正常系）。"""
    # 実行
    result = wait_limits.resolve(inner)
    # 検証
    assert result[outer] == expected


def test_resolve_when_overridden() -> None:
    """上書きの環境変数は範囲を検証しない（正常系）。"""
    # 実行
    result = wait_limits.resolve({}, {"MINDSTELLA_INPUT_STALL_TIMEOUT": "2"})
    # 検証
    assert result["claude_input.stall"] == 2.0


@pytest.mark.parametrize(
    ("name", "value"),
    [
        pytest.param("tmux.command", 9.9, id="too_small"),
        pytest.param("tmux.command", 86401, id="too_large"),
        pytest.param("tmux.command", "10", id="string"),
        pytest.param("tmux.command", True, id="bool"),
        pytest.param("tmux.command", float("nan"), id="nan"),
        pytest.param("mdmark.version_wait", 0.9, id="own_minimum"),
        pytest.param("local_service.connect", 0.9, id="connect_minimum"),
        pytest.param("claude_input.stall", 59, id="below_inner"),
        pytest.param("hook.resume", 380, id="hook_total"),
    ],
)
def test_resolve_when_invalid(name: str, value: object) -> None:
    """範囲の外・型の違い・内側の合計を下回る値は断る（異常系）。"""
    # 実行・検証
    with pytest.raises(WaitLimitError, match=f"{name}.timeout_sec"):
        wait_limits.resolve({name: value})


def test_resolve_when_own_minimum() -> None:
    """接続の上限は、共通の最小の秒数より短い値を受け付ける（正常系）。"""
    # 実行
    result = wait_limits.resolve({"local_service.connect": 1})
    # 検証
    assert result["local_service.connect"] == 1.0


def test_configure(monkeypatch: pytest.MonkeyPatch) -> None:
    """設定した値を返却し、文言に含める（正常系）。"""
    # 準備（テストの後に元の値へ戻す）
    set_waits(monkeypatch, {})
    # 実行
    wait_limits.configure(wait_limits.resolve({"tmux.command": 20}))
    # 検証
    assert wait_limits.sec("tmux.command") == 20.0
    assert wait_limits.describe("tmux.command") == "20 秒（設定のキー: tmux.command.timeout_sec）"


def test_sec_when_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """設定する前は、最初の呼び出しの時点の既定値から計算する（正常系）。"""
    # 準備
    monkeypatch.setattr(wait_limits, "_current", None)
    set_defaults(monkeypatch, waits={"tmux.command": 40.0})
    # 実行
    result = wait_limits.sec("tmux.command")
    # 検証
    assert result == 40.0


def test_describe_env() -> None:
    """上限の秒数と環境変数の名前を含める（正常系）。"""
    # 実行
    result = wait_limits.describe_env(10.0, "MINDSTELLA_GIT_TIMEOUT")
    # 検証
    assert result == "10 秒（環境変数: MINDSTELLA_GIT_TIMEOUT）"


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        pytest.param(TimeoutError("timed out"), "時間切れ: 10 秒", id="read_timeout"),
        pytest.param(urllib.error.URLError(TimeoutError("timed out")), "時間切れ: 10 秒", id="connect_timeout"),
        pytest.param(urllib.error.URLError("refused"), "refused", id="unreachable"),
        pytest.param(ValueError("壊れた応答"), "壊れた応答", id="other"),
    ],
)
def test_failure_reason(error: Exception, expected: str) -> None:
    """時間切れのときだけ上限を添える（正常系）。"""
    # 実行
    result = wait_limits.failure_reason(error, "10 秒")
    # 検証
    assert result == expected


@pytest.mark.parametrize(
    ("specified", "expected"),
    [
        pytest.param({}, (127.5, 15.0, 210.0), id="default"),
        pytest.param({"session.ready": 120}, (217.5, 15.0, 210.0), id="ready_extended"),
        pytest.param({"migration.wait": 1200}, (127.5, 15.0, 210.0), id="migration_not_included"),
    ],
)
def test_request_limits(specified: dict[str, object], expected: tuple[float, float, float]) -> None:
    """内側の合計に余裕を加える（正常系）。"""
    # 実行
    result = wait_limits.request_limits(wait_limits.resolve(specified))
    # 検証
    assert (result["create_session_sec"], result["list_sessions_sec"], result["reconnect_mcp_sec"]) == expected


@pytest.mark.parametrize(
    ("hook", "expected"), [pytest.param(30.0, 90.0, id="default"), pytest.param(60.0, 180.0, id="extended")]
)
def test_registration_wait_sec(monkeypatch: pytest.MonkeyPatch, hook: float, expected: float) -> None:
    """フックの上限から計算する（正常系）。"""
    # 準備
    set_waits(monkeypatch, {"preview.hook": hook})
    # 実行・検証
    assert wait_limits.registration_wait_sec() == expected


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({}, 30.0, id="missing"),
        pytest.param({"MINDSTELLA_SERVER_START_TIMEOUT": ""}, 30.0, id="empty"),
        pytest.param({"MINDSTELLA_SERVER_START_TIMEOUT": "120"}, 120.0, id="specified"),
    ],
)
def test_env_sec(environ: dict[str, str], expected: float) -> None:
    """環境変数があればその値にする（正常系）。"""
    # 実行
    result = wait_limits.env_sec(environ, "MINDSTELLA_SERVER_START_TIMEOUT")
    # 検証
    assert result == expected


@pytest.mark.parametrize("value", ["9", "86401", "abc", "nan"])
def test_env_sec_when_invalid(value: str) -> None:
    """範囲の外と数値でない値は断る（異常系）。"""
    # 実行・検証
    with pytest.raises(WaitLimitError, match="MINDSTELLA_GIT_TIMEOUT は 10 から 86400 まで"):
        wait_limits.env_sec({"MINDSTELLA_GIT_TIMEOUT": value}, "MINDSTELLA_GIT_TIMEOUT")


@pytest.mark.parametrize(
    ("environ", "expected"),
    [
        pytest.param({}, 1.0, id="default"),
        pytest.param({"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "20000"}, 10.0, id="extended"),
        pytest.param({"CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS": "300000"}, 10.0, id="long"),
    ],
)
def test_session_end_sec(environ: dict[str, str], expected: float) -> None:
    """Claude Code の上限から求めた値と、送信の上限の短い方にする（正常系）。"""
    # 実行
    result = wait_limits.session_end_sec(environ)
    # 検証
    assert result == pytest.approx(expected)


def test_resolve_when_unanswered_overridden() -> None:
    """確認画面の判断を始めるまでの秒数を、環境変数で上書きする（正常系）。"""
    # 実行
    result = wait_limits.resolve({}, {"MINDSTELLA_PERMISSION_DIALOG_UNANSWERED_TIMEOUT": "2"})
    # 検証
    assert result["permission_dialog.unanswered"] == 2.0
