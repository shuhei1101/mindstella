"""build_gate.py（記録の応答の組み立てと変更の検知の排他）の単体テスト。"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from typing import TYPE_CHECKING

import pytest

from mindstella.features.change_detection.build_gate import BuildGate

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# スレッドの合図と結果を待つ上限秒数
WAIT_TIMEOUT_SEC = 10.0

# 中に入れないことを確認するまで置く秒数
BLOCKED_WAIT_SEC = 0.2

# 組み立てが始まるのを待つ上限を、待ったかどうかを見分けられる長さにした秒数
LONG_WAIT_SEC = 5.0

# 待たずに始まったとみなす秒数
IMMEDIATE_SEC = 1.0


class _Section:
    """排他の中に入ったことを知らせ、合図が来るまで中にとどまる処理。"""

    def __init__(self, enter: Callable[[], AbstractContextManager[None]]) -> None:
        """排他に入るコンテキストマネージャーを作る関数を受け取る。"""
        self.entered = threading.Event()
        self.leave = threading.Event()
        self._enter = enter

    def __call__(self) -> float:
        """中に入って合図を待ち、入った時刻を返却する。"""
        with self._enter():
            entered_at = time.monotonic()
            self.entered.set()
            assert self.leave.wait(WAIT_TIMEOUT_SEC)
        return entered_at


def _passing(enter: Callable[[], AbstractContextManager[None]]) -> _Section:
    """中に入ったらすぐに抜ける処理を作る。"""
    section = _Section(enter)
    section.leave.set()
    return section


def _comparing(gate: BuildGate, *, wait_build: bool = False) -> Callable[[], AbstractContextManager[None]]:
    """比較の排他に入る関数を作る。"""
    return lambda: gate.comparing(wait_build=wait_build)


@pytest.fixture
def pool() -> Iterator[ThreadPoolExecutor]:
    """重なった処理を動かすスレッドの集まりを返却し、テストの後に終えるのを待つ。"""
    with ThreadPoolExecutor(max_workers=4) as executor:
        yield executor


@pytest.mark.parametrize(
    "build_first", [pytest.param(False, id="compare_first"), pytest.param(True, id="build_first")]
)
def test_building_when_comparing(pool: ThreadPoolExecutor, *, build_first: bool) -> None:
    """組み立てと比較は同時に動かない（正常系）。"""
    # 準備
    gate = BuildGate()
    enters = {True: gate.building, False: _comparing(gate)}
    first = _Section(enters[build_first])
    second = _passing(enters[not build_first])
    # 実行
    first_run = pool.submit(first)
    assert first.entered.wait(WAIT_TIMEOUT_SEC)
    second_run = pool.submit(second)
    entered_early = second.entered.wait(BLOCKED_WAIT_SEC)
    first.leave.set()
    # 検証
    assert entered_early is False
    assert second_run.result(WAIT_TIMEOUT_SEC) > first_run.result(WAIT_TIMEOUT_SEC)


def test_building_when_raises() -> None:
    """組み立てが失敗しても、次の比較を始められる（異常系）。"""
    # 準備
    gate = BuildGate()
    msg = "組み立てられません"
    # 実行・検証
    with pytest.raises(ValueError, match=msg), gate.building():
        raise ValueError(msg)
    started_at = time.monotonic()
    with gate.comparing(wait_build=False):
        waited = time.monotonic() - started_at
    assert waited < IMMEDIATE_SEC


class _ReleasingBuild:
    """組み立ての中で排他を解除し、解除の終わりと組み立ての終わりをそれぞれ合図で待つ処理。"""

    def __init__(self, gate: BuildGate) -> None:
        """排他を受け取り、合図を作る。"""
        self.released = threading.Event()
        self.answer = threading.Event()
        self.resumed = threading.Event()
        self.finish = threading.Event()
        self._gate = gate

    def __call__(self) -> float:
        """解除して応答を待ち、組み立てに戻ってから終わりの合図を待つ。組み立てを終える直前の時刻を返却する。"""
        with self._gate.building():
            with self._gate.released():
                self.released.set()
                assert self.answer.wait(WAIT_TIMEOUT_SEC)
            self.resumed.set()
            assert self.finish.wait(WAIT_TIMEOUT_SEC)
            return time.monotonic()


def test_released(pool: ThreadPoolExecutor) -> None:
    """問い合わせの間は比較でき、問い合わせの後は比較が終わるまで組み立てを続けない（正常系）。"""
    # 準備
    gate = BuildGate()
    build = _ReleasingBuild(gate)
    build.finish.set()
    compare = _Section(_comparing(gate))
    # 実行
    build_run = pool.submit(build)
    assert build.released.wait(WAIT_TIMEOUT_SEC)
    compare_run = pool.submit(compare)
    compared = compare.entered.wait(WAIT_TIMEOUT_SEC)
    build.answer.set()
    resumed_early = build.resumed.wait(BLOCKED_WAIT_SEC)
    compare.leave.set()
    # 検証
    assert compared is True
    assert resumed_early is False
    assert build_run.result(WAIT_TIMEOUT_SEC) > compare_run.result(WAIT_TIMEOUT_SEC)


def test_released_when_other_build_starts(pool: ThreadPoolExecutor) -> None:
    """問い合わせの間に別の組み立てが始まった場合は、終わるまで待ち、両方が終わるまで比較を始めない（正常系）。"""
    # 準備
    gate = BuildGate()
    first = _ReleasingBuild(gate)
    second = _Section(gate.building)
    compare = _passing(_comparing(gate))
    # 実行
    first_run = pool.submit(first)
    assert first.released.wait(WAIT_TIMEOUT_SEC)
    second_run = pool.submit(second)
    assert second.entered.wait(WAIT_TIMEOUT_SEC)
    first.answer.set()
    resumed_early = first.resumed.wait(BLOCKED_WAIT_SEC)
    second.leave.set()
    second_run.result(WAIT_TIMEOUT_SEC)
    assert first.resumed.wait(WAIT_TIMEOUT_SEC)
    compare_run = pool.submit(compare)
    compared_early = compare.entered.wait(BLOCKED_WAIT_SEC)
    first.finish.set()
    # 検証
    assert resumed_early is False
    assert compared_early is False
    assert compare_run.result(WAIT_TIMEOUT_SEC) >= first_run.result(WAIT_TIMEOUT_SEC)


def test_comparing_when_build_starts(pool: ThreadPoolExecutor) -> None:
    """画面がつながっている間は、組み立てが始まるのを待ってから、その終了後に始める（正常系）。"""
    # 準備
    gate = BuildGate(wait_sec=LONG_WAIT_SEC)
    compare = _passing(_comparing(gate, wait_build=True))
    build = _Section(gate.building)
    started_at = time.monotonic()
    # 実行
    with gate.connected():
        compare_run = pool.submit(compare)
        compared_before_build = compare.entered.wait(BLOCKED_WAIT_SEC)
        pool.submit(build)
        assert build.entered.wait(WAIT_TIMEOUT_SEC)
        compared_while_building = compare.entered.wait(BLOCKED_WAIT_SEC)
        build.leave.set()
        entered_at = compare_run.result(WAIT_TIMEOUT_SEC)
    # 検証
    assert compared_before_build is False
    assert compared_while_building is False
    assert entered_at - started_at < LONG_WAIT_SEC


def _never_connected(_gate: BuildGate) -> AbstractContextManager[None]:
    """接続を作らない。"""
    return nullcontext()


def _still_connected(gate: BuildGate) -> AbstractContextManager[None]:
    """比較の間、接続を 1 本にする。"""
    return gate.connected()


def _closed_connection(gate: BuildGate) -> AbstractContextManager[None]:
    """接続を 1 本作って閉じてから、接続の無い状態にする。"""
    with gate.connected():
        pass
    return nullcontext()


@pytest.mark.parametrize(
    ("connection", "wait_build"),
    [
        pytest.param(_never_connected, True, id="not_connected"),
        pytest.param(_still_connected, False, id="wait_build_false"),
        pytest.param(_closed_connection, True, id="closed"),
    ],
)
def test_comparing_when_not_waiting(
    connection: Callable[[BuildGate], AbstractContextManager[None]], *, wait_build: bool
) -> None:
    """待たない条件では、組み立てが始まらなくてもすぐに始める（正常系）。"""
    # 準備
    gate = BuildGate(wait_sec=LONG_WAIT_SEC)
    # 実行
    with connection(gate):
        started_at = time.monotonic()
        with gate.comparing(wait_build=wait_build):
            waited = time.monotonic() - started_at
    # 検証
    assert waited < IMMEDIATE_SEC


def test_comparing_when_wait_expires() -> None:
    """組み立てが始まらなければ、上限の後に始める（正常系）。"""
    # 準備
    gate = BuildGate(wait_sec=0.1)
    # 実行
    with gate.connected():
        started_at = time.monotonic()
        with gate.comparing(wait_build=True):
            waited = time.monotonic() - started_at
    # 検証
    assert waited >= 0.1


def test_comparing_when_build_running(pool: ThreadPoolExecutor) -> None:
    """組み立ての途中なら、次の組み立てが始まるのを待たない（正常系）。"""
    # 準備
    gate = BuildGate(wait_sec=LONG_WAIT_SEC)
    build = _Section(gate.building)
    compare = _passing(_comparing(gate, wait_build=True))
    # 実行
    with gate.connected():
        pool.submit(build)
        assert build.entered.wait(WAIT_TIMEOUT_SEC)
        compare_run = pool.submit(compare)
        compared_early = compare.entered.wait(BLOCKED_WAIT_SEC)
        finished_at = time.monotonic()
        build.leave.set()
        entered_at = compare_run.result(WAIT_TIMEOUT_SEC)
    # 検証
    assert compared_early is False
    assert entered_at - finished_at < IMMEDIATE_SEC
