"""適用済みの変換のスクリプトが `tag_text` の名前で import する値を、移動後のモジュールから再公開する。"""

from mindstella.shared.tag_text import (
    normalize_tag,
    tag_name,
)

__all__ = [
    "normalize_tag",
    "tag_name",
]
