"""1 つのワークスペースについて、記録の応答の組み立てと、変更の検知の比較と記録を、同時に実行させない。"""

from __future__ import annotations

import contextlib
import threading
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from collections.abc import Generator

# 画面がつながっている間に、比較が、組み立ての始まりを待つ上限の秒数（書き換えの通知の間隔に余裕 50% を加えた値）
BUILD_START_WAIT_SEC = 0.375


class BuildGate:
    """組み立てか比較のどちらか 1 つのみが動く状態と、書き換えの通知の接続の数を持つ。"""

    def __init__(self, *, wait_sec: float = BUILD_START_WAIT_SEC) -> None:
        """どちらも動いておらず、接続の無い状態で始める。"""
        # 状態を読み書きする鍵と、待っている側を起こす合図
        self._condition = threading.Condition()
        # 今動いている側（どちらも動いていなければ None）
        self._owner: Literal["build", "compare"] | None = None
        # 組み立てを始めた回数
        self._builds = 0
        # 書き換えの通知の接続の数
        self._connections = 0
        self._wait_sec = wait_sec

    @contextlib.contextmanager
    def building(self) -> Generator[None]:
        """組み立ての間、比較とほかの組み立てを待たせる。"""
        with self._condition:
            self._take("build")
            # 組み立ての始まりを待っている比較に知らせる
            self._builds += 1
            self._condition.notify_all()
        try:
            yield
        finally:
            self._leave()

    @contextlib.contextmanager
    def released(self) -> Generator[None]:
        """組み立ての中で、project-index へ問い合わせる間のみ排他を解除する（組み立てているスレッドが呼ぶ）。"""
        self._leave()
        try:
            yield
        finally:
            # 問い合わせの間に始まった比較と、ほかの組み立てが終わるまで待ってから、組み立てに戻る
            with self._condition:
                self._take("build")

    @contextlib.contextmanager
    def comparing(self, *, wait_build: bool) -> Generator[None]:
        """比較と記録の間、組み立てを待たせる。`wait_build` が真で画面がつながっていれば、先に組み立ての始まりを上限まで待つ。"""
        with self._condition:
            # 画面が書き換えの通知を受けて記録を取得し直す: 組み立てを先に始めさせる
            if wait_build and self._connections > 0 and self._owner != "build":
                builds = self._builds
                self._condition.wait_for(lambda: self._builds != builds, timeout=self._wait_sec)
            self._take("compare")
        try:
            yield
        finally:
            self._leave()

    @contextlib.contextmanager
    def connected(self) -> Generator[None]:
        """書き換えの通知の接続がある間、接続の数に数える。"""
        with self._condition:
            self._connections += 1
        try:
            yield
        finally:
            with self._condition:
                self._connections -= 1

    def _take(self, owner: Literal["build", "compare"]) -> None:
        """どちらも動いていない状態になるまで待ち、動いている側を `owner` にする（鍵は呼ぶ側が取る）。"""
        self._condition.wait_for(lambda: self._owner is None)
        self._owner = owner

    def _leave(self) -> None:
        """どちらも動いていない状態に戻し、待っている側を起こす。"""
        with self._condition:
            self._owner = None
            self._condition.notify_all()
