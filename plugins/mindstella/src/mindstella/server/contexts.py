"""待ち受ける側が受け取る常駐サーバーの文脈。機能ごとの文脈を 1 つにまとめる。"""

from __future__ import annotations

from typing import Protocol

from mindstella.features.dialogs.types import DialogContext
from mindstella.features.sessions.types import SessionContext
from mindstella.features.workspaces import WorkspaceContext


class AppContext(SessionContext, DialogContext, WorkspaceContext, Protocol):
    """MindStella の API・起動時の処理・MCP のツールが受ける文脈（server の ServerContext が満たす）。"""
