"""待ちの上限をテストの間だけ差し替える補助。"""

from __future__ import annotations

from typing import TYPE_CHECKING

import wait_limits

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pytest


def set_waits(monkeypatch: pytest.MonkeyPatch, waits: Mapping[str, float]) -> None:
    """名前を指定した待ちの上限を範囲の検証なしで差し替え、テストの後に元の値へ戻す（空なら、テストが変えた値を戻すだけ）。"""
    current = {name: wait_limits.sec(name) for name in wait_limits.DEFAULT_SEC}
    monkeypatch.setattr(wait_limits, "_current", {**current, **waits})


def set_env_waits(monkeypatch: pytest.MonkeyPatch, waits: Mapping[str, float]) -> None:
    """環境変数で受ける待ちの上限の既定値を差し替え、テストの後に元の値へ戻す。"""
    monkeypatch.setattr(wait_limits, "ENV_WAITS", {**wait_limits.ENV_WAITS, **waits})
