"""適用済みの変換のスクリプトが `kinds` の名前で import する値を、移動後のモジュールから再公開する。"""

from mindstella.shared.kinds import (
    BODY_DIR,
    HISTORY_FILE,
    KINDS,
    RECORD_DIR,
    SETTINGS_FILE,
)

__all__ = [
    "BODY_DIR",
    "HISTORY_FILE",
    "KINDS",
    "RECORD_DIR",
    "SETTINGS_FILE",
]
