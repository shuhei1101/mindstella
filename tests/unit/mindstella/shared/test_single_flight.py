"""single_flight.py（同じキーの処理の 1 回化）の単体テスト。"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TYPE_CHECKING

import pytest

from mindstella.shared.single_flight import SingleFlight

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

# スレッドの合図と結果を待つ上限秒数
WAIT_TIMEOUT_SEC = 10.0

# 後から呼んだスレッドが、実行中の処理の結果を待ち始めるまで置く秒数
JOIN_WAIT_SEC = 0.2


class _GatedCall:
    """合図が来るまで止まり、呼ばれた回数を数える処理。"""

    def __init__(self, result: Callable[[], str]) -> None:
        """終えるときに呼ぶ関数を受け取る。"""
        self.entered = threading.Event()
        self.release = threading.Event()
        self.count = 0
        self._result = result

    def __call__(self) -> str:
        """呼ばれたことを数えて合図を待ち、決めた結果を返却する。"""
        self.count += 1
        self.entered.set()
        self.release.wait(WAIT_TIMEOUT_SEC)
        return self._result()


def _raise_value_error() -> str:
    """決めた理由の ValueError を送出する。"""
    msg = "失敗しました"
    raise ValueError(msg)


@pytest.fixture
def pool() -> Iterator[ThreadPoolExecutor]:
    """重なった呼び出しを動かすスレッドの集まりを返却し、テストの後に終えるのを待つ。"""
    with ThreadPoolExecutor(max_workers=5) as executor:
        yield executor


def _overlap(
    pool: ThreadPoolExecutor, flight: SingleFlight[str, str], call: _GatedCall, waiting: int
) -> list[Future[str]]:
    """1 つ目の呼び出しが処理に入ってから、同じキーで `waiting` 個を重ね、処理を進める。"""
    first = pool.submit(flight.run, "k", call)
    assert call.entered.wait(WAIT_TIMEOUT_SEC)
    others = [pool.submit(flight.run, "k", call) for _ in range(waiting)]
    # 重ねた呼び出しが待ち始めるまで置いてから進める
    time.sleep(JOIN_WAIT_SEC)
    call.release.set()
    return [first, *others]


def test_single_flight_when_concurrent(pool: ThreadPoolExecutor) -> None:
    """重なった呼び出しは 1 回の結果を分け合う（正常系）。"""
    # 準備
    flight = SingleFlight[str, str]()
    call = _GatedCall(lambda: "結果")
    # 実行
    futures = _overlap(pool, flight, call, waiting=4)
    results = [future.result(WAIT_TIMEOUT_SEC) for future in futures]
    # 検証
    assert call.count == 1
    assert results == ["結果"] * 5


def _overlapping_keys(pool: ThreadPoolExecutor, flight: SingleFlight[str, str], call: _GatedCall) -> None:
    """1 つ目が処理に入っている間に、違うキーで呼ぶ。"""
    first = pool.submit(flight.run, "a", call)
    assert call.entered.wait(WAIT_TIMEOUT_SEC)
    second = pool.submit(flight.run, "b", call)
    time.sleep(JOIN_WAIT_SEC)
    call.release.set()
    first.result(WAIT_TIMEOUT_SEC)
    second.result(WAIT_TIMEOUT_SEC)


def _same_key_after_end(pool: ThreadPoolExecutor, flight: SingleFlight[str, str], call: _GatedCall) -> None:
    """1 つ目が終わった後に、同じキーで呼ぶ。"""
    call.release.set()
    flight.run("a", call)
    flight.run("a", call)


@pytest.mark.parametrize(
    "run_twice",
    [
        pytest.param(_overlapping_keys, id="different_key"),
        pytest.param(_same_key_after_end, id="after_end"),
    ],
)
def test_single_flight_when_different_key(
    pool: ThreadPoolExecutor,
    run_twice: Callable[[ThreadPoolExecutor, SingleFlight[str, str], _GatedCall], None],
) -> None:
    """キーが違えば別に実行し、終わった後は実行し直す（正常系）。"""
    # 準備
    call = _GatedCall(lambda: "結果")
    # 実行
    run_twice(pool, SingleFlight[str, str](), call)
    # 検証
    assert call.count == 2


def test_single_flight_when_raises(pool: ThreadPoolExecutor) -> None:
    """失敗は待っていた呼び出しにも伝え、次の呼び出しで実行し直す（異常系）。"""
    # 準備
    flight = SingleFlight[str, str]()
    call = _GatedCall(_raise_value_error)
    # 実行
    futures = _overlap(pool, flight, call, waiting=1)
    errors = [future.exception(WAIT_TIMEOUT_SEC) for future in futures]
    third = flight.run("k", lambda: "結果")
    # 検証
    assert call.count == 1
    assert [type(error) for error in errors] == [ValueError, ValueError]
    assert [str(error) for error in errors] == ["失敗しました", "失敗しました"]
    assert third == "結果"
