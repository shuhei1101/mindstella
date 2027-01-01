"""待ちの上限をテストの間だけ差し替える補助。"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from mindstella.shared import config_defaults, wait_limits
from mindstella.shared.config_defaults import WAIT_NAMES, WATCH_INTERVAL_NAMES, ConfigDefaults

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pytest

# テストで使用する既定値（配布する既定値のファイルの値が変わっても、テストの期待値が変わらないようにする）
TEST_DEFAULTS = ConfigDefaults(
    waits={
        **dict.fromkeys(WAIT_NAMES, 10.0),
        "claude_input.response_start": 30.0,
        "claude_config.lock": 15.0,
        "session.ready": 60.0,
        "mcp_reconnect.notice": 30.0,
        "mcp_reconnect.result": 60.0,
    },
    watch_intervals=dict.fromkeys(WATCH_INTERVAL_NAMES, 3600.0),
    balancer_url="http://127.0.0.1:50001",
    release_on_limit=True,
    resume_initial_wait_sec=60.0,
    resume_max_attempts=5,
    project_index_port=50002,
    transcriber="voice-paste",
    transcriber_url="http://127.0.0.1:50003",
)


def apply_test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """設定の固定の既定値と、このプロセスで使用する待ちの上限を、テストの間だけ TEST_DEFAULTS から求めた値にする。"""
    set_defaults(monkeypatch)
    monkeypatch.setattr(wait_limits, "_current", wait_limits.resolve({}))


def set_defaults(
    monkeypatch: pytest.MonkeyPatch,
    *,
    waits: Mapping[str, float] | None = None,
    watch_intervals: Mapping[str, float] | None = None,
    release_on_limit: bool = True,
) -> None:
    """設定の固定の既定値を、テストの間だけ TEST_DEFAULTS に指定した値を重ねたものにする。"""
    values = replace(
        TEST_DEFAULTS,
        waits={**TEST_DEFAULTS.waits, **(waits or {})},
        watch_intervals={**TEST_DEFAULTS.watch_intervals, **(watch_intervals or {})},
        release_on_limit=release_on_limit,
    )
    monkeypatch.setattr(config_defaults, "defaults", lambda: values)


def break_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """既定値のファイルを読み込めない状態を、テストの間だけ作る。"""

    def _raise() -> ConfigDefaults:
        msg = "/p/config/defaults.yaml: YAML として読み込めません"
        raise config_defaults.InvalidDefaultsError(msg)

    monkeypatch.setattr(config_defaults, "defaults", _raise)


def set_waits(monkeypatch: pytest.MonkeyPatch, waits: Mapping[str, float]) -> None:
    """名前を指定した待ちの上限を範囲の検証なしで差し替え、テストの後に元の値へ戻す（空なら、テストが変えた値を戻すだけ）。"""
    current = {name: wait_limits.sec(name) for name in WAIT_NAMES}
    monkeypatch.setattr(wait_limits, "_current", {**current, **waits})


def set_env_waits(monkeypatch: pytest.MonkeyPatch, waits: Mapping[str, float]) -> None:
    """環境変数で受ける待ちの上限の既定値を差し替え、テストの後に元の値へ戻す。"""
    monkeypatch.setattr(wait_limits, "ENV_WAITS", {**wait_limits.ENV_WAITS, **waits})
