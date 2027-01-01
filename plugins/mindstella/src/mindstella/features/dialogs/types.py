"""許可の確認画面への対応が、ほかの機能へ求める契約。"""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

from mindstella.shared.server_context import ResidentContext

if TYPE_CHECKING:
    import threading


class PaneLockSource(Protocol):
    """同じペインへの入力を重ねないための鍵を持つもの。"""

    def pane_lock(self, socket: str, pane: str) -> threading.Lock:
        """ペインの鍵を返却する。"""
        ...


class DialogContext(ResidentContext, Protocol):
    """確認画面への対応が受ける常駐サーバーの文脈。ペインの鍵と、通知に記載する値の取得を加える。"""

    @property
    def input_targets(self) -> PaneLockSource:
        """ペインの鍵を持つもの。"""
        ...

    def describe_workspace(self, workspace_id: str) -> tuple[str, str | None] | None:
        """通知に記載するワークスペースの名前と画面の URL を返却する。配信元の行が無ければ None。"""
        ...
