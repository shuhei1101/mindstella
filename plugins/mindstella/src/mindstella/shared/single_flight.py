"""同じキーの処理が実行中なら、新しく実行せずに終わるのを待って同じ結果を返却する。"""

from __future__ import annotations

import threading
from concurrent.futures import Future
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


class SingleFlight[K, V]:
    """キーごとに実行中の処理を 1 つ持つ。結果は保持せず、終わった処理は取り除く。"""

    def __init__(self) -> None:
        """実行中の処理が無いところから始める。"""
        self._running: dict[K, Future[V]] = {}
        # `_running` を触る間だけ取る鍵（処理の実行中は取らない）
        self._guard = threading.Lock()

    def run(self, key: K, call: Callable[[], V]) -> V:
        """同じキーの処理が実行中ならその結果を待って返却し、無ければ `call` を呼び出し元のスレッドで実行して返却する。"""
        own = Future[V]()
        with self._guard:
            running = self._running.get(key)
            if running is None:
                self._running[key] = own
        # 実行中の処理がある: 終わるのを待ち、同じ結果か例外を受け取る
        if running is not None:
            return running.result()
        try:
            result = call()
        except BaseException as error:
            self._finish(key)
            own.set_exception(error)
            raise
        # 終わった後に届いた呼び出しが新しく実行するよう、結果を入れる前に取り除く
        self._finish(key)
        own.set_result(result)
        return result

    def _finish(self, key: K) -> None:
        """終わった処理を取り除く。"""
        with self._guard:
            del self._running[key]
