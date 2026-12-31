"""migration_gate.py（移し替え待ち）の単体テスト。"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mindstella.features.migration.migration_gate import MigrationGate
from mindstella.shared.errors import ApiError

from wait_helpers import set_waits

if TYPE_CHECKING:
    from collections.abc import Callable

# 別のスレッドで移し替えを終えるまでの秒数
FINISH_DELAY_SEC = 0.05


def _call_later(delay_sec: float, action: Callable[[], object]) -> threading.Thread:
    """delay_sec 秒後に action を呼ぶスレッドを起動して返却する。"""

    def _run() -> None:
        """待ってから呼ぶ。"""
        time.sleep(delay_sec)
        action()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    return thread


def test_wait() -> None:
    """移し替え待ちでない ID はすぐ戻る（正常系）。"""
    # 準備
    gate = MigrationGate()
    gate.arm(["A"])
    # 実行
    gate.wait("B")
    # 検証（例外を送出せずに戻る）


def test_wait_when_finished() -> None:
    """移し替えが終わるまで待ってから戻る（正常系）。"""
    # 準備
    gate = MigrationGate()
    gate.arm(["A"])
    started = time.monotonic()
    thread = _call_later(FINISH_DELAY_SEC, lambda: gate.finish("A"))
    # 実行
    gate.wait("A")
    elapsed = time.monotonic() - started
    thread.join()
    # 検証
    assert elapsed >= FINISH_DELAY_SEC


def test_wait_when_released() -> None:
    """移し替え待ちを解いたら戻る（正常系）。"""
    # 準備
    gate = MigrationGate()
    gate.arm(["A"])
    thread = _call_later(FINISH_DELAY_SEC, gate.release_all)
    # 実行
    gate.wait("A")
    thread.join()
    # 検証（例外を送出せずに戻る）


def test_wait_when_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """上限を超えたら 503（異常系）。"""
    # 準備
    set_waits(monkeypatch, {"migration.wait": 0.05})
    gate = MigrationGate()
    gate.arm(["A"])
    gate.set_folder("A", Path("/w/a"))
    # 実行・検証
    with pytest.raises(ApiError, match="記録を移し替えています") as caught:
        gate.wait("A")
    assert (caught.value.status, caught.value.stage) == (503, "migration_pending")
    assert caught.value.detail == (
        "記録を移し替えています。しばらくしてから呼び直してください: /w/a"
        "（時間切れ: 0.05 秒（設定のキー: migration.wait.timeout_sec））"
    )


def test_wait_when_failed() -> None:
    """移し替えに失敗したワークスペースはすぐ 409（異常系）。"""
    # 準備
    gate = MigrationGate()
    gate.arm(["A"])
    gate.fail("A", "手順 9 に失敗しました")
    gate.release_all()
    # 実行・検証
    with pytest.raises(ApiError, match="記録の移し替えに失敗しています") as caught:
        gate.wait("A")
    assert (caught.value.status, caught.value.stage) == (409, "migration")
    assert caught.value.detail == "記録の移し替えに失敗しています: 手順 9 に失敗しました"


def _keep(_gate: MigrationGate) -> None:
    """移し替え待ちのまま変えない。"""


def _finish(gate: MigrationGate) -> None:
    """A の移し替えを終える。"""
    gate.finish("A")


def _fail(gate: MigrationGate) -> None:
    """A の移し替えに失敗する。"""
    gate.fail("A", "手順 9 に失敗しました")


@pytest.mark.parametrize(
    ("change", "workspace_id", "expected"),
    [
        pytest.param(_keep, "A", False, id="armed"),
        pytest.param(_finish, "A", True, id="finished"),
        pytest.param(_fail, "A", False, id="failed"),
        pytest.param(_keep, "B", True, id="unknown"),
    ],
)
def test_is_ready(
    change: Callable[[MigrationGate], object], workspace_id: str, *, expected: bool
) -> None:
    """待たずに状態を返却する（正常系）。"""
    # 準備
    gate = MigrationGate()
    gate.arm(["A"])
    change(gate)
    # 実行
    result = gate.is_ready(workspace_id)
    # 検証
    assert result is expected
