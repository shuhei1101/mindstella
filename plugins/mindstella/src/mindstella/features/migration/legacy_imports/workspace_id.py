"""適用済みの変換のスクリプトが `workspace_id` の名前で import する値を、移動後のモジュールから再公開する。"""

from mindstella.shared.workspace_id import (
    workspace_id_for,
)

__all__ = [
    "workspace_id_for",
]
