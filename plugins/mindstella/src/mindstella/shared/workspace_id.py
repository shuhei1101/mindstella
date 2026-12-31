"""ワークスペースのフォルダから ID を作り、記録の設定から ID を参照する。"""

from __future__ import annotations

import hashlib
import re
from typing import TYPE_CHECKING, cast

import yaml

from mindstella.shared.kinds import SETTINGS_FILE, records_root

if TYPE_CHECKING:
    from pathlib import Path

# ワークスペースの ID の頭
_ID_PREFIX = "mindstella"

# ワークスペースの ID に入れる、パスのハッシュの桁数
_HASH_DIGITS = 6

# フォルダ名のうち、`-` にまとめる文字の並び（project-index の配信元の ID は `^[a-z0-9-]+$` に限る）
_UNSAFE_NAME_PATTERN = re.compile(r"[^a-z0-9]+")


def workspace_id_for(folder: Path) -> str:
    """`mindstella-{フォルダ名}-{ハッシュ}` を返却する。"""
    resolved = folder.resolve()
    name = _UNSAFE_NAME_PATTERN.sub("-", resolved.name.lower()).strip("-")
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:_HASH_DIGITS]
    return "-".join(part for part in (_ID_PREFIX, name, digest) if part)


def workspace_id_of(folder: Path) -> str:
    """記録の設定の id を返却する。記録か id が無ければフォルダから振る。"""
    return recorded_id(folder) or workspace_id_for(folder)


def recorded_id(folder: Path) -> str | None:
    """記録の設定の id を返却する。記録か id が無ければ `None`。"""
    path = records_root(folder) / SETTINGS_FILE
    if not path.is_file():
        return None
    loaded = cast("object", yaml.safe_load(path.read_text(encoding="utf-8")))
    value = cast("dict[object, object]", loaded).get("id") if isinstance(loaded, dict) else None
    return str(value) if value else None
