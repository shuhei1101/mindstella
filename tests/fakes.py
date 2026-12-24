"""テストで差し替える関数の型を、差し替える前の関数の型にそろえる。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable


def fake_like[F](original: F) -> Callable[[F], F]:
    """差し替える関数を `original` と同じ型として受け取って返却する関数を返却する。

    `monkeypatch.setattr` は値の型を決めないため、`fake_like(元の関数)(lambda ...)` で lambda の引数と戻り値の型を元の関数の型から決める。
    型を元の関数だけから決めるため、差し替える関数の型が合わないときは型検査が違反を出す。
    """

    def accept(fake: F) -> F:
        return fake

    return accept


def ignoring_args[R](result: Callable[[], R]) -> Callable[..., R]:
    """どの引数でも受け取って捨て、そのつど `result` を呼んだ値を返却する関数を返却する。

    引数を参照しない差し替え（`lambda *_args, **_kwargs: 値`）を、引数の型を決めずに記載する。
    """

    def call(*_args: object, **_kwargs: object) -> R:
        return result()

    return call
