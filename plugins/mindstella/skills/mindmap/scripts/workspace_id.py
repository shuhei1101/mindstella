"""ワークスペースのフォルダから ID を作り、記録の設定から ID を参照する。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import cast

import yaml
from kinds import SETTINGS_FILE, records_root

# ワークスペースの ID の頭
_ID_PREFIX = "mindstella"

# ワークスペースの ID に入れる、パスのハッシュの桁数
_HASH_DIGITS = 6

# フォルダ名のうち、tmux のセッションの名前に使用できないため `-` に置き換える文字
_UNSAFE_NAME_CHARS = ".:"


def workspace_id_for(folder: Path) -> str:
    """`mindstella-{フォルダ名}-{ハッシュ}` を返却する。"""
    resolved = folder.resolve()
    name = resolved.name
    for char in _UNSAFE_NAME_CHARS:
        name = name.replace(char, "-")
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:_HASH_DIGITS]
    return f"{_ID_PREFIX}-{name}-{digest}"


def workspace_id_of(folder: Path) -> str:
    """記録の設定の id を返却する。記録か id が無ければフォルダから振る。"""
    return recorded_id(folder) or workspace_id_for(folder)


def recorded_id(folder: Path) -> str | None:
    """記録の設定の id を返却する。記録か id が無ければ `None`。"""
    path = records_root(folder) / SETTINGS_FILE
    if not path.is_file():
        return None
    loaded: object = yaml.safe_load(path.read_text(encoding="utf-8"))
    value = cast("dict[object, object]", loaded).get("id") if isinstance(loaded, dict) else None
    return str(value) if value else None
