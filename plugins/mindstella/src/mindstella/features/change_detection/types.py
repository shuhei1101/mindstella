"""変更の検知が、ほかの機能へ求める関数の型。"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from mindstella.shared.state import SessionState

# 状態のフォルダ・ワークスペースの ID・セッションの状態から、バックグラウンドタスクが動作中かを返却する
type HasBackgroundWork = Callable[[Path, str, SessionState], bool]

# ワークスペースのセッションのペインへ文を入力し、入力できなければ、ペインの ID と結果を含む理由を返却する
# （宛先が無い場合と、入力した場合は None）
type EnterNotice = Callable[[Path, str], str | None]
